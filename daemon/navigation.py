"""Round-local movement checks shared by all DayZ model backends."""

import hashlib
import json
import math
from pathlib import Path
import re
import uuid

from bridge import _compass
from foraging import ALIASES, MAP_SIZES


AXES = "+Z = Norden, -Z = Süden, +X = Osten, -X = Westen"
_DIRECTIONS = {"NORDEN": "N", "NORD": "N", "NORTH": "N", "NE": "NO",
               "OSTEN": "O", "OST": "O", "EAST": "O", "E": "O", "SE": "SO",
               "SÜDEN": "S", "SÜD": "S", "SOUTH": "S", "WESTEN": "W", "WEST": "W",
               "NORDOSTEN": "NO", "SÜDOSTEN": "SO", "NORDWESTEN": "NW", "SÜDWESTEN": "SW"}
_CAMP = re.compile(r"\b(?:[a-zäöü-]*lager(?:platz|punkt)?|camp|basecamp|treffpunkt|rally)\b", re.I)
_POINT = re.compile(r"\bx\s*[=:]?\s*(\d+(?:\.\d+)?)\s*[,;/| ]*z\s*[=:]?\s*(\d+(?:\.\d+)?)"
                    r"|\b(\d{3,5}(?:\.\d+)?)\s*/\s*(\d{3,5}(?:\.\d+)?)\b", re.I)


def map_id(name):
    name = str(name or "").strip().lower()
    return ALIASES.get(name, name)


def round_id(name, generation):
    """Same world prefix until a server restart, new suffix on each runner launch."""
    world = hashlib.sha256(f"{map_id(name)}|{generation}".encode()).hexdigest()[:8]
    return world + "-" + uuid.uuid4().hex[:6]


def remembered_camps(home):
    """Only explicit camp coordinates in this survivor's own notes. Never modify them."""
    home = Path(home)
    points = set()
    for path in [home / "CLAUDE.md", *(home / "memory").glob("*.md")]:
        try:
            if not path.resolve().is_relative_to(home.resolve()):
                continue
            with path.open(encoding="utf-8-sig", errors="replace") as stream:
                for line in stream:
                    if _CAMP.search(line):
                        for x, z, a, b in _POINT.findall(line):
                            points.add((float(x or a), float(z or b)))
        except OSError:
            continue
    return points


def previous_camp(config):
    """Keep the caller's last co-op destination across launcher restarts."""
    try:
        args = json.loads(Path(config).read_text(encoding="utf-8"))["mcpServers"]["dayz"]["args"]
        i = args.index("--camp")
        x, z = float(args[i + 1]), float(args[i + 2])
        if math.isfinite(x) and math.isfinite(z):
            return x, z
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError):
        pass
    return None


def vector(state, point):
    """Horizontal displacement in metres. Never estimate from an absent origin."""
    npc = (state or {}).get("npc") or {}
    if not (npc.get("alive") and npc.get("spawned")):
        return None
    try:
        dx, dz = point[0] - float(npc["pos_x"]), point[1] - float(npc["pos_z"])
    except (KeyError, ValueError, TypeError):
        return None
    if math.isfinite(dx) and math.isfinite(dz):
        return math.hypot(dx, dz), _compass(dx, dz)
    return None


class RoundMap:
    def __init__(self, profile, name, mode, token, camp=None, *, fixed=False):
        self.path = Path(profile) / "IsuSurvivor" / "camp.txt"
        self.map_id, self.mode, self.token = map_id(name), mode, token
        self.point = tuple(camp) if camp and mode == "coop" else None
        self.fixed = fixed  # An explicit mission destination survives camp relocation.
        self.history = set()

    def current(self, state=None):
        world = (state or {}).get("world") or {}
        live = map_id(world.get("map_id"))
        if self.mode != "coop" or ((state or {}).get("npc") or {}).get("br_mode"):
            return None
        if live and self.map_id and live != self.map_id:
            if self.point:
                self.history.add(self.point)
            return None
        size = world.get("size_m")
        if not isinstance(size, (int, float)) or not (0 < size < math.inf):
            size = MAP_SIZES.get(live or self.map_id, math.inf)
        if not self.fixed and self.token:
            try:
                x, z = self.path.read_text(encoding="utf-8-sig").split()
                point = float(x), float(z)
                if all(0 <= v < size for v in point):
                    if self.point and self.point != point:
                        self.history.add(self.point)
                    self.point = point
            except (OSError, ValueError):
                pass  # The menu rewrites this two-line file in place.
        if self.point and all(0 <= v < size for v in self.point):
            return self.point
        return None

    def hint(self, state):
        point = self.current(state)
        if not point:
            return ""
        loc = f"Aktueller Treffpunkt x={point[0]:.0f} z={point[1]:.0f}"
        leg = vector(state, point)
        if not leg:
            return loc
        if leg[0] < 1:
            return loc + " (hier)"
        return f"{loc} ({leg[0]:.0f} m {leg[1]} Luftlinie)"

    def check(self, state, target, direction="", source=""):
        """Validate before replacing an active order. Never disclose a retired point."""
        leg = vector(state, target)
        if self.token and not leg:
            return "Keine aktuelle Position. Erst observe aufrufen."
        if direction and leg and leg[0] > 4:
            wanted = direction.strip().upper()
            if _DIRECTIONS.get(wanted, wanted) != leg[1]:
                return (f"Richtung passt nicht. Das Ziel liegt {leg[0]:.0f} m Richtung {leg[1]}. "
                        f"{AXES}. Erst Ziel korrigieren.")
        if source == "player":
            return ""
        current = self.current(state)
        if current and math.dist(target, current) <= 8:
            return ""
        if any(math.dist(target, old) <= 8 for old in self.history):
            # A currently observed, pitched tent can be visited in any mode.
            # This says nothing about ownership or the contents of the tent.
            for site in state.get("nearby") or []:
                if site.get("kind") == "tent" and site.get("tent_state") in ("open", "closed", "shelter"):
                    try:
                        tent = float(site["x"]), float(site["z"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    proximity = vector(state, tent)
                    if proximity and proximity[0] <= 100 and math.dist(target, tent) <= 8:
                        return ""
            here = self.hint(state) if current else "Kein vorgegebener Treffpunkt"
            return (f"Historischer Lagerpunkt. {here}. Erst aktuell bestätigen. "
                    "Nur bei einem ausdrücklichen Spielerziel source='player' verwenden.")
        return ""
