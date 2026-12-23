"""Short, coordinated search legs for the DayZ runner and explore_step.

The local mission describes *possible* food spawns, never actual supplies.
Only current sensors can confirm loot or a usable pump. Each survivor writes
its own small, map-specific notebook next to the file bridge. Peers read these
files as hints. An unavailable notebook or mission never blocks movement.
"""

from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
import xml.etree.ElementTree as ET
import zlib

from bridge import DEFAULT_PROFILE


MPMISSIONS = Path(DEFAULT_PROFILE).parent / "mpmissions"
# Fallback for old snapshots. Verified against the width and height in each
# mission's areaflags.map header. The running world's size always wins.
MAP_SIZES = {"chernarusplus": 15360, "enoch": 12800, "sakhal": 15360, "nasdara": 16384}
ALIASES = {"chernarus": "chernarusplus", "livonia": "enoch", "badlands": "nasdara"}
EDGE = 8.0
CELL = 60
CLAIM_SECONDS = 180
AREA_SECONDS = {"empty": 600, "blocked": 300, "found": 180}
FIND_SECONDS = {"water": 1800, "food": 150, "drink": 150}
REASONS = {"settlement": "Gebäude mit möglichen Vorräten absuchen",
           "pump": "Kartierten Brunnen vor Ort prüfen",
           "water": "Gesichteten Brunnen aufsuchen",
           "drink": "Gemeldetes Getränk suchen",
           "food": "Gemeldete Nahrung suchen",
           "sector": "Ungeprüften Bereich absuchen"}


def _number(value, fallback=0.0):
    try:
        value = float(value)
        return value if math.isfinite(value) else fallback
    except (TypeError, ValueError):
        return fallback


def _world(state):
    world = state.get("world") or {}
    name = str(world.get("map_id") or "").lower().strip()
    name = ALIASES.get(name, name)
    size = _number(world.get("size_m"))
    if size <= 2 * EDGE:
        size = MAP_SIZES.get(name, 0)
    return name, size


def _point(row, prefix=""):
    x = _number(row.get(prefix + "x"), None)
    z = _number(row.get(prefix + "z"), None)
    return (x, z) if x is not None and z is not None else None


def valid_destination(state, x, z):
    """Manual goals may use the shore, but never a point outside the world."""
    _, size = _world(state)
    if not size:
        return all(_number(v, None) is not None for v in (x, z))
    return all(0 <= _number(v, -1) < size for v in (x, z))


def bound_target(state, x, z):
    """Keep automatic waypoints inland of the map boundary, including corners."""
    _, size = _world(state)
    origin = _point(state.get("npc") or {}, "pos_") or (EDGE, EDGE)
    return tuple(min(size - EDGE if size else math.inf, max(EDGE, _number(v, origin[i])))
                 for i, v in enumerate((x, z)))


def _cell(x, z):
    return f"{int(x // CELL)}:{int(z // CELL)}"


def _mission(bridge, name):
    # A custom profiles directory may be outside the DayZ server installation.
    root = Path(getattr(bridge, "dir", None) or ".").parent.parent / "mpmissions"
    if not root.is_dir():
        root = MPMISSIONS
    return root / ("dayzOffline." + name)


@lru_cache(maxsize=8)
def _read_sites(directory, stamp):
    """Index civilian food-capable groups by cell once per mission revision.

    Use a real building's coordinate, not the centroid of a town or coastline.
    A mapped pump is only a search hint, not a sensor-confirmed water source.
    """
    food = {}
    for group in ET.parse(directory / "mapgroupproto.xml").iter("group"):
        if not any(c.get("name", "").lower() == "food" for c in group.iter("category")):
            continue
        usage = {u.get("name", "").lower() for u in group.iter("usage")}
        if usage & {"military", "militaryeast", "militarywest", "underground", "contaminatedarea"}:
            continue
        name = group.get("name", "").lower()
        if name.startswith(("land_wreck", "land_boat")):
            continue
        food[name] = 18 if usage & {"village", "town", "farm"} else 0

    cells, pumps = {}, []
    for group in ET.parse(directory / "mapgrouppos.xml").iter("group"):
        name = group.get("name", "").lower()
        xyz = group.get("pos", "").split()
        if len(xyz) != 3:
            continue
        x, z = _number(xyz[0], None), _number(xyz[2], None)
        if x is None or z is None:
            continue
        if "well_pump" in name:
            pumps.append(("pump", x, z, 0))
        elif name in food:
            cells.setdefault(_cell(x, z), []).append((food[name], x, z))
    for buildings in cells.values():
        value, x, z = max(buildings)
        pumps.append(("settlement", x, z, value + min(48, len(buildings) * 8)))
    return tuple(pumps)


def _sites(bridge, name):
    if name not in MAP_SIZES:
        return ()
    directory = _mission(bridge, name)
    try:
        stamp = tuple((directory / file).stat().st_mtime_ns
                      for file in ("mapgrouppos.xml", "mapgroupproto.xml"))
        return _read_sites(directory, stamp)
    except (OSError, ET.ParseError, ValueError, LookupError):
        return ()


def _notebook(bridge, state):
    # MCP explore_step also runs in free-for-all rounds. Never expose or
    # update co-op sightings, visited cells or reservations there.
    if (state.get("npc") or {}).get("br_mode"):
        return None
    name, _ = _world(state)
    owner = str(getattr(bridge, "npc_id", ""))
    if (name not in MAP_SIZES or not getattr(bridge, "dir", None)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", owner)):
        return None
    return Path(bridge.dir) / "foraging" / name / (owner + ".json")


def _recent(entry, now, lifetime):
    # A peer can publish between this tick's timestamp and the directory read.
    return (lifetime > 0 and isinstance(entry, dict)
            and -2 <= now - _number(entry.get("at"), -math.inf) < lifetime)


def _read(path, state, now):
    blank = {"areas": {}, "finds": {}}
    if path is None:
        return blank
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return blank
    if (not _recent(data, now, max(FIND_SECONDS.values()))
            or _number(state.get("uptime"), math.inf) + 5 < _number(data.get("uptime"))):
        return blank
    for key, lifetimes in (("areas", AREA_SECONDS), ("finds", FIND_SECONDS)):
        if isinstance(data.get(key), dict):
            blank[key] = {k: v for k, v in data[key].items()
                          if isinstance(v, dict) and _point(v)
                          and _recent(v, now, lifetimes.get(str(v.get("kind")), 0))}
    claim = data.get("claim")
    if (_recent(claim, now, CLAIM_SECONDS) and _point(claim)
            and str(claim.get("kind")) in REASONS):
        blank["claim"] = claim
    return blank


def _save(path, book, state, now):
    if path is None:
        return
    book.update(at=now, uptime=state.get("uptime"))
    for key, limit in (("areas", 128), ("finds", 64)):
        if len(book[key]) > limit:
            ordered = sorted(book[key].items(), key=lambda row: _number(row[1]["at"]))
            book[key] = dict(ordered[-limit:])
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False, suffix=".tmp") as stream:
            tmp = Path(stream.name)
            json.dump(book, stream, ensure_ascii=False, allow_nan=False)
        os.replace(tmp, path)
    except (OSError, ValueError):
        if tmp:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def _sightings(state, now):
    # Local import keeps tactics -> foraging -> survival -> tactics acyclic
    # during module initialization. Reuse the exact same food safety checks.
    from survival import _ground_supply, _opens_can, _usable
    can_open = any(_usable(i) and _opens_can(i) for i in state.get("inventory") or [])
    found = {}
    for e in state.get("nearby") or []:
        point = _point(e)
        if not point or point != bound_target(state, *point):
            continue
        if e.get("kind") == "water":
            kind = "water"
        elif e.get("kind") == "garden" and e.get("harvestable") in (True, 1):
            kind = "food"
        elif e.get("kind") == "item" and not e.get("near"):
            kind = {"water_supply": "drink", "food_supply": "food"}.get(_ground_supply(e, can_open))
            if not kind:
                continue
        else:
            continue
        x, z = point
        key = f"{kind}:{round(x / 5)}:{round(z / 5)}"
        found[key] = {"kind": kind, "x": x, "z": z, "at": now}
    return found


def _refresh(book, state, now):
    """Retract picked-up supplies when a complete close-range scan no longer sees them."""
    found = _sightings(state, now)
    nearby = state.get("nearby")
    origin = _point(state.get("npc") or {}, "pos_")
    # IsuBridge caps the scan at 40 entities, including at most 30 loose items.
    if (origin and isinstance(nearby, list) and len(nearby) < 40
            and sum(e.get("kind") == "item" for e in nearby) < 30):
        for key, entry in list(book["finds"].items()):
            if key not in found and math.dist(origin, _point(entry)) <= 25:
                del book["finds"][key]
    book["finds"].update(found)
    return found


def observe(bridge, state, now=None):
    """Publish fresh sightings without reserving or issuing an action."""
    now = time.time() if now is None else now
    path = _notebook(bridge, state)
    if path is None:
        return
    book = _read(path, state, now)
    count = len(book["finds"])
    if _refresh(book, state, now) or count != len(book["finds"]):
        _save(path, book, state, now)


def _neighbours(path, state, now):
    if path:
        try:
            for other in path.parent.glob("*.json"):
                if other != path:
                    yield {**_read(other, state, now), "owner": other.stem}
        except OSError:
            pass


def _step(origin, target, distance):
    scale = min(1.0, distance / max(.01, math.dist(origin, target)))
    return tuple(a + (b - a) * scale for a, b in zip(origin, target))


def suggest(bridge, state, *, max_step=110, anchor=None, radius=None, now=None):
    """Reserve a site and return one serializable movement leg, or None.

    Prefer direct evidence, then a group of food-capable civilian buildings.
    A survivor keeps the same distant target across successful short legs.
    """
    now = time.time() if now is None else now
    name, size = _world(state)
    npc = state.get("npc") or {}
    origin = _point(npc, "pos_")
    if not size or not origin or _number(max_step) <= 0:
        return None
    anchor = anchor or origin
    radius = _number(radius, math.inf)
    max_step = float(max_step)
    path = _notebook(bridge, state)
    book = _read(path, state, now) if path else {"areas": {}, "finds": {}}
    found = _refresh(book, state, now)
    peers = list(_neighbours(path, state, now)) if path else []
    claims = [(_point(b["claim"]), b["owner"]) for b in peers if "claim" in b]
    areas = {}
    for other in [*peers, book]:
        for key, area in other["areas"].items():
            if key not in areas or _number(area["at"]) > _number(areas[key]["at"]):
                areas[key] = area
    # A different house in the same distant town can send the next leg
    # straight into the same obstruction. Exclude that approach locally.
    blocked_angles = []
    for area in areas.values():
        stuck = _point(area, "stuck_")
        if area["kind"] == "blocked" and stuck and math.dist(origin, stuck) < 40:
            bx, bz = _point(area)
            blocked_angles.append(math.atan2(bx - stuck[0], bz - stuck[1]))
    previous = book.get("claim")
    heading = math.radians(zlib.crc32(str(getattr(bridge, "npc_id", "")).encode()) % 360)
    thirsty = _number(npc.get("water"), 5000) <= 2600
    hungry = _number(npc.get("energy"), 5000) <= 2900
    choices = []

    def valid(point):
        x, z = point
        return (EDGE <= x <= size - EDGE and EDGE <= z <= size - EDGE
                and math.dist(anchor, point) <= radius + 1e-6)

    def consider(kind, x, z, bonus, *, live=False):
        point = x, z
        continuing = bool(previous and previous["kind"] == kind and _point(previous) == point)
        if (hungry and not thirsty and kind in ("water", "drink", "pump")
                or thirsty and not hungry and kind == "food"):
            continuing = False
        distance = math.dist(origin, point)
        if not valid(point) or distance <= 8:
            return
        zone = areas.get(_cell(x, z), {}).get("kind")
        if zone == "blocked" or (zone and not live and not continuing):
            return
        if not live and not continuing and kind != "sector" and distance < (70 if kind in ("water", "pump") else 30):
            return  # already inside sensing range, no fresh confirmation
        if kind in ("water", "pump") and not thirsty and distance > 200:
            return
        # Do not let a distant hint lure the whole group to one building.
        # Several thirsty survivors can share a confirmed pump.
        angle = math.atan2(x - origin[0], z - origin[1])
        if any(math.cos(angle - bad) > .85 for bad in blocked_angles):
            return
        score = bonus - distance + 55 * math.cos(angle - heading)
        if kind != "water" and claims:
            separation = min(math.dist(point, c) for c, _ in claims)
            if separation < CELL:
                # If two processes reserved simultaneously, one keeps its
                # course by stable id. Both reselecting would cause oscillation.
                if not continuing or any(owner < path.stem and math.dist(point, c) < CELL
                                         for c, owner in claims):
                    return
            score -= max(0, 230 - separation)
        if kind in ("water", "drink", "pump") and thirsty:
            score += 650
        elif kind == "food" and hungry:
            score += 450
        if continuing:
            score += 5000
        if live:
            score += 6000
        choices.append((score, kind, x, z))

    if previous and previous["kind"] in ("settlement", "pump"):
        consider(previous["kind"], *_point(previous), 0)
    # A claim never extends the lifetime of a disappearing supply report.
    for source in [book, *peers]:
        for key, info in source["finds"].items():
            consider(info["kind"], *_point(info), 180, live=key in found)
    if not choices or max(choices)[0] < 1000:
        for site in _sites(bridge, name):
            consider(*site)
    if not choices:
        # No usable mission data, or every reachable site already visited.
        for i in range(12):
            angle = heading + i * math.pi / 6
            length = min(radius, max_step)
            consider("sector", origin[0] + math.sin(angle) * length,
                     origin[1] + math.cos(angle) * length, 0)
    if not choices:
        return None
    _, kind, x, z = max(choices)
    target = (x, z)
    # Stop in sensor range instead of walking into a wall at a house centre.
    clearance = 16 if kind == "settlement" else 4 if kind != "sector" else 0
    step = _step(origin, target, min(max_step, max(4, math.dist(origin, target) - clearance)))
    if not valid(step) or math.dist(origin, step) < 3:
        return None
    book["claim"] = {"x": x, "z": z, "kind": kind, "at": now}
    if path:
        _save(path, book, state, now)
    return {"x": step[0], "z": step[1], "kind": kind, "reason": REASONS[kind],
            "target_x": x, "target_z": z, "start_x": origin[0], "start_z": origin[1],
            "map_id": name}


def finish(bridge, state, suggestion, success, now=None):
    """Measure progress even on 'done'. A blocked leg retires the route."""
    now = time.time() if now is None else now
    name, _ = _world(state)
    path = _notebook(bridge, state)
    origin = _point(suggestion, "start_")
    target = _point(suggestion, "target_")
    step = _point(suggestion)
    current = _point(state.get("npc") or {}, "pos_")
    if not path or suggestion.get("map_id") != name or not all((origin, target, step, current)):
        return
    book = _read(path, state, now)
    found = _refresh(book, state, now)
    progress = math.dist(origin, step) - math.dist(current, step)
    blocked = not success or progress < min(3, math.dist(origin, step) / 2)
    reached = math.dist(current, target) <= 30
    if blocked or reached:
        if _point(book.get("claim", {})) == target:
            book.pop("claim")
        status = "blocked" if blocked else ("found" if found else "empty")
        area = {"kind": status, "at": now, "x": target[0], "z": target[1]}
        if blocked:
            area.update(stuck_x=current[0], stuck_z=current[1])
        book["areas"][_cell(*target)] = area
    elif math.dist(current, target) > CELL * 1.5:
        # Also avoid immediately retracing a long, empty approach.
        book["areas"][_cell(*current)] = {"kind": "found" if found else "empty",
                                          "at": now, "x": current[0], "z": current[1]}
    _save(path, book, state, now)
