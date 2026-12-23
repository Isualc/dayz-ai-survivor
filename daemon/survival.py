"""Model-independent, nonblocking survival decisions and measured outcome memory.

Call survival_tick every few seconds while the LLM is idle. Each tick sends at
most ONE existing Mod command; subsequent snapshots, never prose from a model,
verify its outcome. No API calls, simulated loot or invented farming actions.
The memory is per survivor, bounded, atomic, and survives model/process changes.
"""

from collections import Counter
from contextlib import contextmanager
import json
import math
import os
import time

import tactics
import foraging
import coordination

VERSION = 1
PICKUP_REWARD_VERSION = 2
LOOT_REVISIT_SECONDS = 600
INVENTORY_RECHECK_SECONDS = 60
DIGEST_SECONDS = 30
PORTION = 150  # IsuBridge.CmdConsume / CmdDrinkWell
DRINK_KEEP = 500
FOOD_KEEP = 150
DRINK_TARGET = 2000
FOOD_TARGET = 600
WELL_MEMORY_SECONDS = 900
SEARCH_RADIUS = 240
SEARCH_STEPS = 6
MEDICINES = {"cholera": "TetracyclineAntibiotics",
             "influenza": "TetracyclineAntibiotics",
             "wound": "TetracyclineAntibiotics", "salmonella": "CharcoalTablets"}
PREDATORS = ("wolf", "bear", "canislupus", "ursus")
CAPABILITIES = {
    "implemented": ["bleeding", "threat_response", "food", "water", "clothing",
                    "heat", "disease_medication", "inventory", "loot", "hunt",
                    "animal_harvest", "ripe_crop_harvest", "cook", "exploration", "outcome_learning"],
    "limitations": [
        "Saeen und Pflanzenpflege fehlen; harvest_crops erntet ausschliesslich vorhandene reife Pflanzen.",
        "Herstellung nutzt bestehende recipes/craft-Tools; kein atomarer Craft-Mod-Befehl.",
        "Angeln ist im bestehenden fish-Tool simuliert; kein echter Angel-Mod-Befehl.",
        "Ohne food_stage/liquid_safe-Telemetrie bleiben Fleisch/Flascheninhalt ungeprueft.",
        "Lernen passt lokale Handlungswahl und Fehlerversuche an; keine Modellgewichte.",
    ],
}


def default_memory_path(bridge):
    from agent_paths import agent_home_dir
    return os.path.join(agent_home_dir(bridge.npc_id), "survival_learning.json")


def _new_memory():
    return {"version": VERSION, "stats": {}, "episodes": [], "pending": None,
            "places": {}, "visits": {}, "cooldowns": {}, "loot_targets": {},
            "search_steps": 0, "search_returning": False, "search_rest_until": 0,
            "search_sector": 0}


def load_memory(path):
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
        if not isinstance(data, dict) or data.get("version") != VERSION:
            return _new_memory()
        memory = _new_memory()
        memory.update(data)
        for key in ("stats", "places", "visits", "cooldowns", "loot_targets"):
            if not isinstance(memory.get(key), dict):
                memory[key] = {}
        if not isinstance(memory.get("episodes"), list):
            memory["episodes"] = []
        return memory
    except (OSError, ValueError):
        return _new_memory()


def _save(path, memory):
    # Keep long sessions small; statistics persist for the most recent contexts.
    memory["episodes"] = memory["episodes"][-160:]
    for key, limit in (("stats", 512), ("places", 128), ("visits", 256),
                       ("cooldowns", 256), ("loot_targets", 128)):
        memory[key] = dict(list(memory[key].items())[-limit:])
    tmp = path + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as stream:
        json.dump(memory, stream, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return kernel.GetLastError() == 5  # access denied: do not steal lease
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(ctypes.c_void_p(handle),
                        ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except ProcessLookupError:
        return False


@contextmanager
def _memory_lock(path):
    """Nonblocking cross-process exclusion (Runner and stdio MCP share memory)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    lock = path + ".lock"
    acquired = False
    try:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            # Only remove a crashed owner's lock. Never expire an active owner.
            try:
                with open(lock, encoding="ascii") as stream:
                    owner = int(stream.read())
                if not _pid_alive(owner):
                    os.unlink(lock)
            except (OSError, ValueError):
                pass
            yield False
            return
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(str(os.getpid()))
        acquired = True
        yield True
    finally:
        if acquired:
            try:
                os.unlink(lock)
            except FileNotFoundError:
                pass


def travel_active(bridge):
    if getattr(bridge, "survival_travel_active", False):
        return True
    path = os.path.join(bridge.dir, f"travel_active_{bridge.npc_id}.json")
    try:
        with open(path, encoding="utf-8") as stream:
            lease = json.load(stream)
        return _pid_alive(lease.get("pid"))
    except (OSError, ValueError, AttributeError):
        return False


def _number(value, default=0.0):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _flag(value, default=None):
    """DayZ serializes bools as both true/false and numeric 0/1, never strings."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return default


def _modern_bridge(state, minimum=(0, 9, 0)):
    try:
        version = tuple(int(p) for p in str(state.get("bridge_version", "0")).split(".")[:3])
        return version >= minimum
    except ValueError:
        return False


def _pos(npc):
    return (_number(npc.get("pos_x")), _number(npc.get("pos_z")))


def _cell(x, z):
    return f"{math.floor(x / 50)}:{math.floor(z / 50)}"


def _distance(npc, entity):
    return _number(entity.get("distance"), 999)


def _usable(item):
    return _number(item.get("health"), 100) > 5


def _matches(item, patterns):
    cn = str(item.get("classname", "")).lower()
    return any(pattern.lower() in cn for pattern in patterns)


def is_threat(entity):
    return entity.get("kind") == "infected" or (
        entity.get("kind") == "animal" and _matches(entity, PREDATORS))


def _sealed(item):
    # Older snapshots lack the flag. Vanilla uses Foo -> Foo_Opened and
    # reports zero quantity for several full, closed cans (e.g. BakedBeansCan).
    return _flag(item.get("is_sealed", item.get("sealed")), item.get("classname") in tactics.CANNED_FOOD)


def _opens_can(item):
    # Same tool classes as IsuBridge.HasCanOpeningTool.
    return item.get("classname") == "CanOpener" or _matches(
        item, ("Knife", "Machete", "Cleaver", "Screwdriver", "Hacksaw"))


def safe_food(item, *, can_open=False):
    if (not _usable(item) or _flag(item.get("frozen", False)) is not False
            or ("food_safe" in item and _flag(item["food_safe"]) is not True)
            or item.get("kind") in ("drink", "medicine", "medical")
            or _matches(item, tactics.MEDICAL_PATTERNS)):
        return False
    cn = item.get("classname", "")
    if cn in ("UnknownFoodCan", "UnknownFoodCan_Opened") or not tactics.edible_stage(cn, item.get("food_stage")):
        return False
    if cn in tactics.EDIBLE_MUSHROOMS and "food_safe" not in item:
        return False
    if _sealed(item):
        return can_open and cn in tactics.CANNED_FOOD
    if _number(item.get("quantity"), 1) <= 0:
        return False
    return tactics.is_food_class(cn) or tactics.is_cookable_food(cn)


def safe_drink(item):
    if not _usable(item) or _flag(item.get("frozen", False)) is not False or _number(item.get("quantity")) <= 0:
        return False
    if "liquid_safe" in item:
        return _flag(item["liquid_safe"]) is True and item.get("kind") == "drink"
    return tactics.is_packaged_drink(item.get("classname", ""))


def _ground_supply(item, can_open):
    """Classify food/drinks on sight. Return None for other loot, 'skip' for
    unsafe supplies. Never assume a loose bottle contains clean water."""
    cn = item.get("classname", "")
    kind = item.get("item_kind")
    if not kind:
        if tactics.is_packaged_drink(cn) or _flag(item.get("liquid_safe")) is True:
            kind = "drink"
        elif tactics.is_food_class(cn) or tactics.is_cookable_food(cn):
            kind = "food"
    if kind == "drink":
        drink = {**item, "kind": kind}
        if "liquid_safe" not in item and tactics.is_packaged_drink(cn):
            drink.setdefault("quantity", 1)
        if safe_drink(drink):
            return "water_supply"
        return "skip"
    if kind == "food":
        return "food_supply" if safe_food({**item, "kind": kind}, can_open=can_open) else "skip"
    return None


class Provisions:
    """One inventory pass per decision. Quantities are ml and food units."""

    def __init__(self, state):
        body = state.get("npc") or {}
        self.active = not body.get("br_mode")
        self.free = _number(body.get("cargo_free"), math.inf)
        if _number(body.get("cargo_total")) <= 0:
            self.free = math.inf  # older bridge or no equipped storage
        inv = state.get("inventory") or []
        self.opener = any(_usable(i) and _opens_can(i) for i in inv)
        self.drink = self.food = self.ready_food = 0
        self.gifts = []
        for item in inv:
            qty = _number(item.get("quantity"))
            if safe_drink(item):
                kind = "drink"
                self.drink += qty
            elif safe_food(item, can_open=self.opener):
                if _sealed(item):
                    # Several closed cans have zero measured quantity. Count
                    # one planned portion, never offer them to another NPC.
                    self.food += PORTION
                    continue
                kind = "food"
                self.food += qty
                self.ready_food += qty
            else:
                continue
            if (item.get("shareable") in (True, 1) and qty >= 50 and
                    not item.get("in_hands") and not item.get("worn") and item.get("classname")):
                self.gifts.append((kind, qty, item["classname"]))

    def allow_loot(self, item, *, required=False):
        """Keep the last few slots available for missing provisions."""
        if not self.active or required:
            return True
        supply = _ground_supply(item, self.opener)
        if supply in ("food_supply", "water_supply"):
            drink = supply == "water_supply"
            stock, minimum, limit = ((self.drink, DRINK_KEEP, DRINK_TARGET) if drink
                                     else (self.food, FOOD_KEEP, FOOD_TARGET))
            amount = PORTION if _sealed(item) else _number(item.get("quantity"), PORTION)
            if stock >= minimum and (stock + amount > limit or self.free <= 6):
                return False
            return True
        if supply == "skip":
            return False
        if self.free > 6 or (self.food >= FOOD_KEEP and self.drink >= DRINK_KEEP):
            return True
        return (_opens_can(item) and not self.opener) or _matches(item, tactics.MEDICAL_PATTERNS)

    def donation(self, state, memory, now):
        """Offer one real spare item. The server rechecks both inventories."""
        if not self.active or not self.gifts:
            return None
        body = state["npc"]
        if any(body.get(k) for k in ("bleeding", "fighting", "following", "in_vehicle", "unconscious")):
            return None
        for kind, stock, keep, vital, floor in (
                ("drink", self.drink, DRINK_KEEP, "water", 2200),
                ("food", self.ready_food, FOOD_KEEP, "energy", 2500)):
            if _number(body.get(vital)) < floor or stock <= keep:
                continue
            # CmdShareSupply takes the smallest eligible instance of a class.
            amounts = {}
            for category, qty, cn in self.gifts:
                if category == kind:
                    amounts[cn] = min(qty, amounts.get(cn, qty))
            candidates = [(abs(qty - keep), cn) for cn, qty in amounts.items() if stock - qty >= keep]
            if not candidates:
                continue
            _, cn = min(candidates)
            for peer in sorted(state.get("nearby", []), key=lambda e: _distance(body, e)):
                name = peer.get("name")
                if (peer.get("kind") != "ai" or not name or name == body.get("name")
                        or peer.get("needs_" + kind) not in (True, 1) or _distance(body, peer) > 12):
                    continue
                if now < _number(memory["cooldowns"].get(f"share:{name}:{kind}")):
                    continue
                what = "Getränk" if kind == "drink" else "Essen"
                plan = _plan("share_supply", "share", f"{what} an {name} abgeben", 30,
                             text=cn, target=name, item=kind)
                if _available(plan, state, memory, now):
                    return plan
        return None


def _counts(state):
    counts = Counter()
    for item in state.get("inventory", []):
        counts[item.get("classname", "")] += max(1, _number(item.get("quantity"), 1))
    return dict(counts)


def _snapshot(state):
    npc = state.get("npc", {})
    return {"seq": state.get("seq"), "uptime": state.get("uptime"),
            "command_id": state.get("command", {}).get("id"),
            "npc": {key: npc.get(key) for key in (
                "health", "blood", "water", "energy", "stomach_volume", "heat_comfort",
                "wet", "bleeding", "alive", "pos_x", "pos_z", "in_hands", "disease")},
            "counts": _counts(state), "inventory": state.get("inventory", []),
            "ground": sorted(f"{e.get('classname')}:{e.get('x')}:{e.get('z')}"
                             for e in state.get("nearby", []) if e.get("kind") == "item"),
            "threat_distance": min([_distance(npc, e) for e in state.get("nearby", [])
                                    if is_threat(e)] or [999])}


def _plan(action, goal, reason, priority=50, **params):
    return {"action": action, "goal": goal, "reason": reason,
            "priority": priority, "params": params}


def _key(plan, state):
    params = plan["params"]
    location = _cell(*_pos(state.get("npc", {})))
    target = params.get("text") or params.get("item") or ""
    if plan["action"] == "share_supply":
        target += "@" + params["target"]
    if "x" in params and "z" in params:
        target = _cell(params["x"], params["z"])
    return f"{plan['goal']}|{plan['action']}|{target}|{location}"


def _available(plan, state, memory, now):
    if plan.get("loot_target") and _loot_blocked(plan["loot_target"], memory, now):
        return False
    stat = memory["stats"].get(_key(plan, state), {})
    if _number(stat.get("retry_after")) > now:
        return False
    # Medication, digestion, etc. cooldowns apply across locations.
    if plan["goal"] in ("food", "water", "water_route") and _digesting(memory, plan["goal"], now):
        return False
    global_key = plan["goal"] + ":" + plan["params"].get("text", "")
    return _number(memory["cooldowns"].get(global_key)) <= now


def _digesting(memory, goal, now):
    # Switching from a well to a bottle (or an apple to a pear) must not
    # bypass digestion. Food and drink can still address independent needs.
    key = "water:" if goal == "water_route" else goal + ":"
    return _number(memory["cooldowns"].get(key)) > now


def _can_digest(npc):
    # Leave room for an entire mod portion. Vanilla's cholera/salmonella
    # modifiers can trigger vomiting from 200 volume, versus 1000 for STUFFED.
    agents = (npc.get("disease") or {}).get("agents") or {}
    sensitive = any(_number(agents.get(name)) > 0 for name in ("cholera", "salmonella"))
    limit = 200 if sensitive else 1000
    return _number(npc.get("stomach_volume")) + PORTION < limit


def carried_meal(state, memory=None, now=None):
    """Choose one carried portion without changing a follow order or route.

    The bridge caps a portion at 150. It selects by class, so never count
    an empty container or an unconfirmed bottle as a drink.
    """
    npc, cmd = state.get("npc") or {}, state.get("command") or {}
    if (_flag(npc.get("alive")) is not True
            or any(_flag(npc.get(key, False)) is not False for key in
                   ("br_mode", "unconscious", "in_vehicle", "bleeding", "fighting"))
            or cmd.get("action") == "stop" or cmd.get("id") == "player_halt"
            or cmd.get("status", "idle") not in ("idle", "done", "failed")
            or any(is_threat(e) and _distance(npc, e) < 25 for e in state.get("nearby") or [])):
        return None
    stomach = _number(npc.get("stomach_volume"), -1)
    if stomach < 0 or stomach >= 2 * PORTION or not _can_digest(npc):
        return None
    water, energy = _number(npc.get("water"), 5000), _number(npc.get("energy"), 5000)
    inv = state.get("inventory") or []
    can_open = any(_usable(item) and _opens_can(item) for item in inv)
    now = time.time() if now is None else now
    choices = []
    for item in inv:
        cn = item.get("classname")
        if not cn:
            continue
        qty = _number(item.get("quantity"))
        if water < 2200 and safe_drink(item):
            plan = _plan("drink", "water", "Unterwegs aus dem Vorrat trinken",
                         10 if water < 700 else 25, text=cn)
        elif (energy < 2500 and (qty > 0 or _sealed(item))
              and safe_food(item, can_open=can_open)):
            plan = _plan("eat", "food", "Unterwegs aus dem Vorrat essen",
                         11 if energy < 700 else 26, text=cn)
        else:
            continue
        if memory is not None and not _available(plan, state, memory, now):
            continue
        # Prefer an open, usable portion over a can that would need a tool.
        choices.append((plan["priority"], _sealed(item), -min(PORTION, qty), plan))
    return min(choices, key=lambda row: row[:3])[3] if choices else None


def _loot_target(item, npc):
    """Remember the observed object position, not the moving player's grid cell."""
    px, pz = _pos(npc)
    return {"classname": item.get("classname", ""),
            "x": _number(item.get("x"), px), "z": _number(item.get("z"), pz)}


def _loot_blocked(target, memory, now):
    for previous in memory.get("loot_targets", {}).values():
        if (previous.get("classname") == target["classname"]
                and _number(previous.get("retry_after")) > now
                and math.hypot(_number(previous.get("x")) - target["x"],
                               _number(previous.get("z")) - target["z"]) <= 8):
            return True
    return False


def _remember_loot(memory, target, now, reason, cooldown=LOOT_REVISIT_SECONDS):
    key = f"{target['classname']}|{round(target['x'])}:{round(target['z'])}"
    memory.setdefault("loot_targets", {})[key] = {
        **target, "retry_after": now + cooldown, "reason": reason}


def _pickup_plan(item, npc, inventory, goal, reason, priority):
    cn = item.get("classname", "")
    if not cn or item.get("parent") or item.get("in_hands") or item.get("worn"):
        return None
    # Near telemetry normally excludes inventory. Reject only a held copy
    # echoed at our feet; merely owning this class must not suppress supplies.
    held_copy = npc.get("in_hands") == cn or any(
        i.get("classname") == cn and _flag(i.get("in_hands")) is True for i in inventory)
    if held_copy and _distance(npc, item) <= 1.25:
        return None
    if _distance(npc, item) > 8:
        plan = _move(item, npc, "loot_route", "Zum sichtbaren Loot gehen", priority,
                     stop_distance=4)
    else:
        plan = _plan("pickup", goal, reason, priority, text=cn)
    if plan:
        plan["loot_target"] = _loot_target(item, npc)
    return plan


def _move(entity, npc, goal, reason, priority=50, stop_distance=2.5):
    tx, tz = _number(entity.get("x"), None), _number(entity.get("z"), None)
    if tx is None or tz is None:
        return None
    px, pz = _pos(npc)
    dx, dz = tx - px, tz - pz
    dist = math.hypot(dx, dz)
    factor = max(0, dist - stop_distance) / max(0.1, dist)
    # Short observable segments, to reconsider danger and needs every few seconds.
    factor = min(factor, 60.0 / max(0.1, dist))
    return _plan("move_to", goal, reason, priority, x=px + dx * factor, z=pz + dz * factor)


def _well_search(npc, memory, anchor, now, available):
    """Reacquire a recently seen well outside sensor range, never drink from memory."""
    candidates = []
    for place in memory.get("places", {}).values():
        age = now - _number(place.get("last_seen"), -math.inf)
        if place.get("kind") != "water" or not 0 <= age <= WELL_MEMORY_SECONDS:
            continue
        x, z = _number(place.get("x"), None), _number(place.get("z"), None)
        if x is None or z is None or math.dist(anchor, (x, z)) > SEARCH_RADIUS:
            continue
        distance = math.dist(_pos(npc), (x, z))
        key = "well_search:" + _cell(x, z)
        if not 100 < distance <= SEARCH_RADIUS or _number(memory["cooldowns"].get(key)) > now:
            continue
        p = _move(place, npc, "well_search", "Zuletzt gesehenen Brunnen wiederfinden",
                  80, stop_distance=75)
        if available(p):
            p.update(site_key=key, site_target=[x, z])
            candidates.append((distance, p))
    if candidates:
        return min(candidates, key=lambda row: row[0])[1]


def _clothing_plan(state, heat, priority, drops=()):
    inventory, npc = state.get("inventory", []), state.get("npc", {})
    worn = {i.get("slot"): i for i in inventory if i.get("kind") == "clothing" and i.get("worn")}
    candidates = [i for i in inventory if i.get("kind") == "clothing" and not i.get("worn")]
    # Bewusst abgelegte Kleidung (eigene Ablage, z.B. Wellies) bleibt liegen.
    candidates += [e for e in state.get("nearby", []) if e.get("item_kind") == "clothing"
                   and _distance(npc, e) <= 10 and not e.get("near")
                   and not tactics.is_own_drop(e, drops, npc)]
    best, gain = None, 0
    for item in candidates:
        if item.get("slot") not in tactics.CLOTHING_SLOTS or not _usable(item):
            continue
        current = worn.get(item["slot"], {})
        if heat > .6:
            delta = _number(current.get("warmth")) - _number(item.get("warmth"))
        else:
            delta = tactics._clothing_score(item, heat < -.15) - (
                tactics._clothing_score(current, heat < -.15) if current else -1)
        if delta > gain and item.get("classname") != current.get("classname"):
            best, gain = item, delta
    if best:
        return _plan("wear", "clothing", "Kleidung an Wetter und Stauraum anpassen",
                     priority, text=best["classname"])


def choose_action(state, memory, now, agent_name="", allow_explore=True, *,
                  bridge=None, allow_supply_trip=False):
    """Assess local actions before reserving any new search destination."""
    npc, inventory, nearby = state.get("npc", {}), state.get("inventory", []), state.get("nearby", [])
    available = lambda p: p is not None and _available(p, state, memory, now)
    inv = [i for i in inventory if _usable(i)]
    threats = [e for e in nearby if is_threat(e) and _distance(npc, e) < 25]
    near_threat = min([_distance(npc, e) for e in threats] or [999])
    # Eigene Ablagen (drop-Ledger): Auto-Loot lässt sie liegen, statt den
    # gerade weggeworfenen Ballast wieder einzusammeln (Viktor 08.09.).
    drops = tactics.load_drops(now=now)
    bleeding = _flag(npc.get("bleeding", False)) is True
    if bleeding:
        for name in ("BandageDressing", "Rag"):
            if not any(i.get("classname") == name and _number(i.get("quantity"), 1) > 0 for i in inv):
                continue
            p = _plan("treat_other", "bleeding", "Blutung sofort verbinden", 0,
                      target=agent_name or npc.get("name") or "", item=name)
            if available(p) and p["params"]["target"]:
                return p
        ground = [e for e in nearby if e.get("kind") == "item" and
                  e.get("classname") in ("BandageDressing", "Rag") and _usable(e)
                  and _number(e.get("quantity"), 1) > 0 and _distance(npc, e) <= 12]
        for e in sorted(ground, key=lambda e: _distance(npc, e)):
            p = _pickup_plan(e, npc, inventory, "bleeding_supply",
                             "Verband für aktive Blutung beschaffen", 1)
            if not memory.get("inventory_full") and available(p) and near_threat > 8:
                return p
        if not threats:
            return {"needs_llm": True, "reason": "Aktive Blutung: kein nutzbarer Verband erreichbar."}

    if threats:
        melee = tactics.pick_best_melee(inv)
        loaded = next((i for i in inv if tactics.classify_weapon(i.get("classname", "")) and
                       _number(i.get("quantity")) > 0), None)
        injured = _number(npc.get("health"), 100) < 45 or _number(npc.get("blood"), 5000) < 2500
        if bleeding or injured or len(threats) >= 3 or (not melee and not loaded):
            p = _plan("flee", "safety", "Abstand zu unmittelbarer Gefahr gewinnen", 2)
        elif _flag(npc.get("fighting", False)) is True:
            return {"reason": "Kampfsystem arbeitet; Lage weiter beobachten.", "needs_llm": False}
        else:
            preferred = loaded["classname"] if loaded and (
                len(threats) > 1 or any(e.get("kind") == "animal" for e in threats)) else melee
            preferred = preferred or (loaded["classname"] if loaded else "")
            if preferred and npc.get("in_hands") != preferred:
                p = _plan("equip", "safety", "Passende einsatzbereite Waffe ziehen", 2, text=preferred)
            else:
                p = _plan("engage", "safety", "Nahen Infizierten oder Raubtier abwehren", 2)
        if available(p):
            return p
        return {"reason": "Gefahrenreaktion scheiterte wiederholt; neue Taktik noetig.", "needs_llm": True}

    if _flag(npc.get("fighting", False)) is True:
        return {"reason": "Kampf aktiv; keine Routineaktion starten.", "needs_llm": False}
    heat = _number(npc.get("heat_comfort"))
    # Even when not hungry: never idle inside a damaging fire.
    fire = min((e for e in nearby if e.get("kind") == "fire_burning" and _distance(npc, e) < 5),
               key=lambda e: _distance(npc, e), default=None)
    raw = [i for i in inv if tactics.is_cookable_food(i.get("classname", ""))
           and not _matches(i, ("Human",)) and _number(i.get("quantity"), 1) > 0
           and i.get("food_stage") in (None, 1, "RAW", "raw")]
    if fire:
        # Cook once from its real 4-m range, then retreat on the following tick.
        cook = _plan("cook", "cook", "Rohes Fleisch am vorhandenen Feuer garen", 8)
        if raw and 2.5 < _distance(npc, fire) < 4 and available(cook):
            return cook
        px, pz = _pos(npc)
        dx, dz = px - _number(fire.get("x")), pz - _number(fire.get("z"))
        length = math.hypot(dx, dz)
        if length < .1:
            dx, dz, length = 1, 0, 1
        # move_to can complete up to 3 m short. Aim 8 m out to clear the
        # 5 m hazard zone without immediately issuing another retreat.
        return _plan("move_to", "heat_safety", "Aus der Hitze des Feuers zurücktreten", 4,
                     x=_number(fire.get("x")) + dx / length * 8,
                     z=_number(fire.get("z")) + dz / length * 8)

    water, energy = _number(npc.get("water"), 5000), _number(npc.get("energy"), 20000)
    stomach_ok = _can_digest(npc)
    can_open = any(_opens_can(i) for i in inv)
    needs_opener = not can_open and (
        any(_sealed(i) and safe_food(i, can_open=True) for i in inv)
        or any(e.get("kind") == "item" and _sealed(e) and _ground_supply(e, True) == "food_supply"
               and not e.get("near") and not tactics.is_own_drop(e, drops, npc) for e in nearby))
    wells = sorted((e for e in nearby if e.get("kind") == "water"),
                   key=lambda e: _distance(npc, e))
    at_well = bool(wells and _distance(npc, wells[0]) <= 4)
    waiting_at_well = water < 2200 and at_well and (not stomach_ok or _digesting(memory, "water", now))
    plans = []
    stock = Provisions(state)
    if (at_well and stock.drink < DRINK_TARGET and
            any(_flag(i.get("can_refill")) is True for i in inv)):
        plans.append(_plan("fill_container", "refill", "Sauberes Brunnenwasser für unterwegs abfüllen",
                           27, count=DRINK_TARGET - stock.drink))
    if not threats and not memory.get("pending"):
        gift = stock.donation(state, memory, now)
        if gift:
            plans.append(gift)
    if water < 2200 and stomach_ok:
        priority = 10 if water < 700 else 25
        if at_well:
            # Use free water first, keeping carried supplies for the road.
            plans.append(_plan("drink_well", "water", "Sauberes Brunnenwasser trinken", priority - 1))
        for item in inv:
            if safe_drink(item):
                plans.append(_plan("drink", "water", "Durst rechtzeitig stillen", priority, text=item["classname"]))
        for well in wells:
            if _distance(npc, well) <= 4:
                continue
            # move_to ends within 3 m of its target. A 2.5 m offset used to
            # leave survivors outside the well's 4 m interaction radius.
            p = _move(well, npc, "water_route", "Zum sichtbaren Brunnen gehen",
                      12 if water < 700 else 27, stop_distance=.5)
            if p:
                p["utility"] = -_distance(npc, well)
                plans.append(p)
    meals = [i for i in inv if safe_food(i, can_open=can_open)]
    if energy < 2500 and stomach_ok:
        for item in meals:
            p = _plan("eat", "food", "Konserve öffnen und essen" if _sealed(item)
                      else "Sichere Nahrung essen", 11 if energy < 700 else 26,
                      text=item["classname"])
            p["utility"] = -50 if _sealed(item) else 0
            plans.append(p)
    if energy < 3000 and not meals and not memory.get("inventory_full") and not _digesting(memory, "food", now):
        for garden in nearby:
            if _modern_bridge(state) and garden.get("kind") == "garden" and _flag(garden.get("harvestable")) is True:
                priority = 14 if energy < 700 else 31
                p = (_plan("harvest_crops", "crop_harvest", "Reife Pflanzen als Nahrung ernten", priority)
                     if _distance(npc, garden) <= 3 else
                     _move(garden, npc, "crop_route", "Zum erntereifen Garten gehen",
                           priority + 1, stop_distance=0))
                if p:
                    p["utility"] = -_distance(npc, garden)
                    plans.append(p)
    if heat < -.3 or heat > .6:
        p = _clothing_plan(state, heat, 15, drops)
        if p:
            plans.append(p)
    if heat < -.3 and _number(npc.get("health"), 100) >= 45:
        for fire in nearby:
            if fire.get("kind") == "fire_burning" and _distance(npc, fire) > 7:
                p = _move(fire, npc, "warm_route", "Mit Sicherheitsabstand am Feuer waermen", 18,
                          stop_distance=6)
                if p:
                    plans.append(p)
    disease = npc.get("disease") or {}
    missing_meds = set()
    for pathogen, amount in (disease.get("agents") or {}).items():
        med = MEDICINES.get(pathogen)
        if not med or _number(amount) <= 0 or not _modern_bridge(state):
            continue
        if any(i.get("classname") == med and _number(i.get("quantity"), 1) >= 1 for i in inv):
            plans.append(_plan("take_medicine", "medicine", f"Gemeldeten Erreger {pathogen} gezielt behandeln", 20, text=med))
        elif _number(memory["cooldowns"].get("medicine:" + med)) <= now:
            missing_meds.add(med)

    # Recovery from a confirmed full-inventory failure: only discard ruined,
    # unworn, empty items. Never bulk-store essential supplies or worn clothing.
    if memory.get("inventory_full"):
        for item in inventory:
            cn = item.get("classname", "")
            # Mod drop addresses a CLASSNAME, not an instance. Ambiguous
            # duplicates could drop the healthy or worn copy first. Unknown
            # containers have no cargo telemetry, so leave those to the LLM.
            simple = (item.get("kind") in ("food", "medicine", "ammo", "firearm") or
                      bool(tactics.classify_melee(cn)))
            ambiguous = any(other.get("classname") == cn and (
                _usable(other) or other.get("worn") or other.get("in_hands") or other.get("parent"))
                for other in inventory)
            attached = any(other.get("parent") == cn for other in inventory)
            if (not _usable(item) and not item.get("worn") and not item.get("in_hands")
                    and not item.get("parent") and not item.get("cargo_size")
                    and simple and not ambiguous and not attached):
                plans.append(_plan("drop", "inventory", "Ruinierte lose Ausruestung schafft Platz", 30,
                                   text=cn))

    # No long-lived inventory assumptions: every candidate is visible NOW.
    owned = Counter(i.get("classname") for i in inv
                    if i.get("kind") not in ("food", "drink") or safe_drink(i) or safe_food(i, can_open=True))
    for item in nearby:
        if memory.get("inventory_full"):
            break
        if item.get("kind") != "item" or item.get("item_kind") == "clothing":
            continue
        if item.get("near") and _distance(npc, item) > 5:
            continue
        if tactics.is_own_drop(item, drops, npc):
            continue
        cn = item.get("classname", "")
        supply = _ground_supply(item, can_open)
        if supply == "skip" or not stock.allow_loot(item, required=cn in missing_meds):
            continue
        if owned[cn] >= (3 if supply or _matches(item, tactics.MEDICAL_PATTERNS) else 2):
            continue
        priority, goal, reason = 60, "loot", "Nützliches sichtbares Loot einsammeln"
        score = tactics.score_ground_item(item, inventory)
        if supply:
            score = max(score, 65)
        if supply == "water_supply" and water < 2200:
            if waiting_at_well:
                continue  # distant pickups become loot_route, losing the original goal
            priority, goal = (12 if water < 700 else 28), supply
            reason = "Trinkvorrat beschaffen"
        elif supply == "food_supply" and energy < 3000:
            if meals and _digesting(memory, "food", now):
                continue
            priority, goal = (13 if energy < 700 else 29), supply
            reason = "Nahrung beschaffen"
        elif energy < 2500 and needs_opener and _opens_can(item) and _usable(item):
            priority, goal, score = (13 if energy < 700 else 29), "opener_supply", 60
            reason = "Werkzeug für die Konserve holen"
        elif cn in missing_meds and _usable(item) and _number(item.get("quantity"), 1) >= 1:
            priority, goal, reason = 21, "medicine_supply", "Passendes Medikament beschaffen"
        elif energy < 700 or water < 700:
            continue  # no detour for routine loot while a vital is critical
        if score <= 0:
            continue
        plan = _pickup_plan(item, npc, inventory, goal, reason, priority)
        if plan:
            plan["utility"] = score - _distance(npc, item) * .5
            plans.append(plan)
    p = _clothing_plan(state, heat, 45, drops)
    if p:
        plans.append(p)
    held = next((i for i in inv if i.get("in_hands")), {})
    if tactics.classify_weapon(held.get("classname", "")) and _number(held.get("quantity")) <= 0:
        if any(i.get("classname", "").startswith("AmmoBox_") for i in inv):
            plans.append(_plan("unpack_ammo", "ammo", "Vorhandene Munitionsschachtel oeffnen", 48))
        elif any(i.get("kind") == "ammo" and _number(i.get("quantity")) > 0 for i in inv):
            plans.append(_plan("reload", "reload", "Leere Waffe mit vorhandener Munition laden", 49))
    knife = any(_matches(i, ("Knife", "Machete", "Cleaver", "Hatchet", "Axe")) for i in inv)
    if energy < 3000 and knife:
        for corpse in nearby:
            if corpse.get("kind") == "animal_corpse" and _distance(npc, corpse) < 50:
                plans.append(_plan("harvest", "harvest", "Erlegte Beute als Nahrung zerlegen", 40,
                                   text=corpse["classname"]))
        if not raw and not any(safe_food(i) for i in inv):
            for prey in nearby:
                if prey.get("kind") != "animal" or is_threat(prey):
                    continue
                loaded = any(tactics.classify_weapon(i.get("classname", "")) and
                             _number(i.get("quantity")) > 0 for i in inv)
                if loaded or _matches(prey, ("Gallus", "Chicken", "Rabbit", "Lepus")):
                    if loaded and not (tactics.classify_weapon(held.get("classname", "")) and
                                       _number(held.get("quantity")) > 0):
                        plans.append(_plan("equip_best", "hunt_prepare", "Geladene Jagdwaffe vorbereiten", 41))
                    else:
                        plans.append(_plan("hunt", "hunt", "Sichtbares Wild für Nahrung jagen", 42,
                                           text=prey["classname"]))
    if raw:
        for fire in nearby:
            if fire.get("kind") == "fire_burning" and available(
                    _plan("cook", "cook", "", 35)):
                p = _move(fire, npc, "cook_route", "Fleisch am sichtbaren Feuer zubereiten", 35, stop_distance=3.5)
                if p:
                    plans.append(p)
            elif fire.get("kind") == "fire" and any(_matches(i, ("Matchbox", "PetrolLighter")) for i in inv):
                p = (_plan("light_fire", "fire", "Vorhandenes Lagerfeuer anzuenden", 35)
                     if _distance(npc, fire) <= 3 else
                     _move(fire, npc, "fire_route", "Zum vorhandenen Lagerfeuer gehen", 35,
                           stop_distance=0))
                if p:
                    plans.append(p)
    candidates = [p for p in plans if available(p)]
    if waiting_at_well:
        # A single 150 ml portion is rarely enough. Wait out digestion at the
        # well instead of wandering off, then walking back every 30 seconds.
        candidates = [p for p in candidates if p["priority"] <= 26]
        if not candidates:
            return {"needs_llm": False, "wait_for_digestion": True,
                    "reason": "Am Brunnen verdauen, dann Wasserstand prüfen."}
    if candidates:
        # Learning can choose the better of equally safe alternatives, but can
        # never rank hunting or loot ahead of survival priorities.
        def rank(plan):
            stat = memory["stats"].get(_key(plan, state), {})
            learned = max(-20, min(20, _number(stat.get("mean_reward")) * 5))
            if plan["action"] == "pickup" and stat.get("reward_version") != PICKUP_REWARD_VERSION:
                # Earlier versions rewarded Apple/Pear hand swaps. Keep the
                # historical record, but do not use it to rank fresh pickups.
                learned = 0
            return (plan["priority"], -(_number(plan.get("utility")) + learned))
        return min(candidates, key=rank)
    critical = [goal for goal, value in (("water", water), ("food", energy)) if value < 700]
    if critical and (not stomach_ok or all(_digesting(memory, goal, now) for goal in critical)):
        return {"needs_llm": False, "wait_for_digestion": True,
                "reason": "Portion verdauen, dann Vorräte und Zustand prüfen."}
    if memory.get("inventory_full"):
        return {"needs_llm": True, "reason": "Inventar voll: geschuetzte Ausruestung gezielt sortieren oder verstauen."}
    missing_water = water <= 2600 and not any(safe_drink(i) for i in inv)
    missing_food = energy <= 2900 and not meals
    needs_trip = allow_supply_trip and (missing_water or missing_food)
    if raw and not (missing_water and (allow_explore or needs_trip)):
        return {"needs_llm": True, "reason": "Rohes Fleisch vorhanden. Für ein Feuer Material und craft/cook_meal prüfen."}
    # Only route to actual reported shelter/entrance coordinates. A building
    # classname or remembered map stereotype does not establish a safe doorway.
    shelter_needed = heat < -.3 or heat > .6 or _number(npc.get("wet")) > .25 or _number(state.get("world", {}).get("rain")) > .2
    if (allow_explore or needs_trip) and shelter_needed:
        for place in sorted(nearby, key=lambda e: _distance(npc, e)):
            if place.get("kind") == "shelter" or (place.get("kind") == "tent" and place.get("tent_state") in ("open", "shelter")):
                entrance = place
            elif place.get("kind") == "building" and place.get("entrance_x") is not None and place.get("entrance_z") is not None:
                entrance = {"x": place["entrance_x"], "z": place["entrance_z"]}
            else:
                continue
            if math.hypot(_number(entrance.get("x")) - _pos(npc)[0],
                          _number(entrance.get("z")) - _pos(npc)[1]) <= 4:
                return {"needs_llm": False, "reason": "Am beobachteten Unterstand; Wetter und Zustand beobachten."}
            p = _move(entrance, npc, "shelter_route", "Zum beobachteten Unterstand gehen", 70)
            if available(p):
                return p
    extreme = heat < -.5 or heat > .8
    thermal_help = {"needs_llm": True, "reason": "Extreme Temperatur. Schutz suchen und Ausrüstung prüfen."}
    if extreme and not (needs_trip or (allow_explore and (missing_water or missing_food))):
        return thermal_help
    # In co-op a missing reserve justifies an independent supply run only
    # between orders. Free survivors can also scout with full provisions.
    if not allow_explore and not needs_trip:
        if (allow_supply_trip and not memory.get("pending") and bridge is not None
                and min(water, energy) >= 1500 and not threats
                and not any(e.get("kind") == "player" for e in nearby)):
            leg = coordination.return_leg(getattr(bridge, "npc_id", ""), state, now)
            if leg:
                x, z, name = leg
                back = _plan("move_to", "rejoin", f"Zur Gruppe bei {name} aufschließen", 80, x=x, z=z)
                if available(back):
                    return back
        return {"needs_llm": water < 700 or energy < 700,
                "reason": "Keine sichere Routineaktion sichtbar; autonome Erkundung ist aus."}
    if any(e.get("kind") == "player" and _distance(npc, e) < 30 for e in nearby):
        return {"needs_llm": True, "reason": "Mensch in der Naehe: Kontakt und Auftrag klaeren."}
    px, pz = _pos(npc)
    anchor = memory.get("anchor") or [px, pz]
    anchor_distance = math.hypot(px - anchor[0], pz - anchor[1])
    # A mapped settlement can be kilometres away. The six-step limit belongs
    # to the local fallback search, not to an advancing supply route.
    if bridge is not None and not memory.get("pending") and not memory.get("search_returning"):
        if water < 700 and not wells:
            p = _well_search(npc, memory, anchor, now, available)
            if p:
                return p
        route = foraging.suggest(bridge, state, max_step=120, now=now)
        if route and route["kind"] != "sector":
            p = _plan("move_to", "forage", route["reason"], 80, x=route["x"], z=route["z"])
            p["forage"] = route
            if available(p):
                return p
    if extreme:  # no viable destination, avoid a random search in extreme weather
        return thermal_help
    if not allow_explore:
        return {"needs_llm": True, "reason": "Kein erreichbarer Versorgungsort bekannt. Route mit der Gruppe klären."}
    if (memory.get("search_returning") or memory.get("search_steps", 0) >= SEARCH_STEPS
            or anchor_distance >= SEARCH_RADIUS):
        if anchor_distance <= 5:
            return {"needs_llm": True, "reason": "Suchkreis beendet; wieder am bekannten Ausgangspunkt."}
        p = _move({"x": anchor[0], "z": anchor[1]}, npc, "return",
                  "Suchkreis beendet: zum bekannten Ausgangspunkt zurueckkehren", 90)
        if available(p):
            return p
        return {"needs_llm": True, "reason": "Bekannter Rückweg blockiert; neue Route benötigt."}
    if _number(memory.get("search_rest_until")) > now:
        return {"needs_llm": False, "reason": "Nach Rueckkehr kurz Umgebung pruefen; naechster Suchsektor folgt."}
    if water < 700 and not wells:
        p = _well_search(npc, memory, anchor, now, available)
        if p:
            return p
    # Do not retry a blocked water_route under a different goal.
    for place in wells:
        if water < 2200 or _distance(npc, place) <= 5:
            continue
        if place.get("x") is None or place.get("z") is None:
            continue
        if math.hypot(_number(place["x"]) - anchor[0], _number(place["z"]) - anchor[1]) > SEARCH_RADIUS:
            continue
        site_key = "site:" + _cell(_number(place["x"]), _number(place["z"]))
        if _number(memory["cooldowns"].get(site_key)) > now:
            continue
        p = _move(place, npc, "explore_site", "Sichtbare Wasserstelle als Versorgungspunkt erkunden", 85,
                  stop_distance=4)
        if available(p):
            p["site_key"] = site_key
            p["site_target"] = [_number(place["x"]), _number(place["z"])]
            return p
    explore = []
    for order in range(8):
        n = (order + int(_number(memory.get("search_sector")))) % 8
        angle = math.radians(n * 45)
        tx, tz = px + math.sin(angle) * 60, pz + math.cos(angle) * 60
        if (tx < 0 or tz < 0 or math.hypot(tx - anchor[0], tz - anchor[1]) > 280
                or ((state.get("world") or {}).get("size_m")
                    and foraging.bound_target(state, tx, tz) != (tx, tz))):
            continue
        p = _plan("move_to", "explore", "Kurzer Suchbogen in wenig erkundetes Gebiet", 90, x=tx, z=tz)
        if available(p):
            stat = memory["stats"].get(_key(p, state), {})
            explore.append((_number(memory["visits"].get(_cell(tx, tz))) -
                            _number(stat.get("mean_reward")) * .1, order, p))
    if explore:
        return min(explore, key=lambda row: row[:2])[2]
    return {"needs_llm": True, "reason": "Bekannte Wege blockiert; neue Route planen."}


def _record_outcome(memory, pending, state, command, now):
    before, after = pending["before"], _snapshot(state)
    old, npc = before["npc"], after["npc"]
    goal, action = pending["goal"], pending["action"]
    detail = str(command.get("detail") or "")[:300]
    no_space = (action == "pickup" and command.get("status") == "failed"
                and any(phrase in detail.lower() for phrase in ("kein platz", "inventar voll", "inventory full")))
    opened_only = False
    cn = pending["params"].get("text") or pending["params"].get("item") or ""
    count_delta = _number(after["counts"].get(cn)) - _number(before["counts"].get(cn))
    deltas = {key: round(_number(npc.get(key)) - _number(old.get(key)), 3)
              for key in ("health", "blood", "water", "energy", "stomach_volume", "heat_comfort")
              if old.get(key) is not None and npc.get(key) is not None}
    verified = None
    evidence = "Kein nachweisbarer Zieleffekt im Snapshot."
    if action == "move_to":
        target = (pending["params"]["x"], pending["params"]["z"])
        progress = math.dist(_pos(old), target) - math.dist(_pos(npc), target)
        arrived = math.dist(_pos(npc), target) <= 3 and progress > .3
        verified, evidence = progress >= 3 or arrived, f"Zielannaeherung {progress:.1f} m"
    elif goal == "bleeding":
        verified = _flag(old.get("bleeding")) is True and _flag(npc.get("bleeding")) is False
        evidence = "Blutung gestoppt" if verified else "Blutung weiterhin gemeldet"
        if not verified and count_delta < 0:
            # The Mod closes one source at a time. A remaining second cut is
            # a reason for another dressing, not a 60-second failure backoff.
            verified = True
            evidence = "Verband verbraucht; weitere Blutung gemeldet, naechste Quelle versorgen"
    elif action == "pickup":
        # Munition/Magazine zählen seit dem Mod-Fix MVS-M1 echte Patronen:
        # verschießt oder lädt Expansion währenddessen, sinkt die Zahl, ohne
        # dass etwas verloren ging. Als verloren gilt so eine Klasse nur, wenn
        # sie ganz aus dem Inventar verschwindet.
        lost = [name for name, quantity in before["counts"].items()
                if name != cn and _number(after["counts"].get(name)) < _number(quantity)
                and not (name.startswith(("Ammo_", "Mag_"))
                         and _number(after["counts"].get(name)) > 0)]
        verified = count_delta > 0 and not lost and command.get("status") == "done"
        evidence = f"{cn}-Zuwachs {count_delta:.1f}; verlorene Inventarklassen: " + (", ".join(lost) or "keine")
        target = pending.get("loot_target") or {"classname": cn, "x": _pos(old)[0], "z": _pos(old)[1]}
        if not no_space:
            _remember_loot(memory, target, now, "aufgenommen" if verified else "kein Nettozuwachs",
                           cooldown=30 if verified else LOOT_REVISIT_SECONDS)
        # The old Mod could drop a held item to pick another one up. Never
        # chase that self-created ground loot and swap the same pair forever.
        for name in lost:
            dropped = next((e for e in state.get("nearby", [])
                            if e.get("kind") == "item" and e.get("classname") == name
                            and _distance(npc, e) <= 8), None)
            if dropped:
                _remember_loot(memory, _loot_target(dropped, npc), now, "beim Einsammeln verloren")
    elif action in ("harvest", "loot_corpse"):
        gain = sum(after["counts"].values()) - sum(before["counts"].values())
        verified, evidence = gain > 0, f"Inventarzuwachs {gain:.1f}"
    elif action == "share_supply":
        receiver, category = pending["params"]["target"], pending["params"]["item"]
        verified = command.get("status") == "done" and count_delta < 0
        evidence = f"{cn} an {receiver} übergeben" if verified else f"Übergabe an {receiver} nicht bestätigt"
        memory["cooldowns"][f"share:{receiver}:{category}"] = now + (120 if verified else 45)
    elif action == "fill_container":
        def reserve(snapshot):
            return sum(_number(i.get("quantity")) for i in snapshot["inventory"] if safe_drink(i))
        gained = reserve(after) - reserve(before)
        verified = command.get("status") == "done" and gained > 0
        evidence = f"Trinkvorrat um {gained:.0f} ml verändert"
    elif goal in ("food", "water"):
        vital = "energy" if goal == "food" else "water"
        verified = command.get("status") == "done" and (deltas.get(vital, 0) > 0
                    or deltas.get("stomach_volume", 0) > 0 or bool(cn and count_delta < 0))
        evidence = f"{vital}-Delta {deltas.get(vital, 0):.1f}; Magen-Delta {deltas.get('stomach_volume', 0):.1f}"
        # The mod can finish the first eat by only replacing a sealed can at
        # frame end. Validate the replacement and use the fresh name next tick.
        opened_only = (goal == "food" and cn in tactics.CANNED_FOOD and count_delta < 0
                       and after["counts"].get(cn + "_Opened", 0) > before["counts"].get(cn + "_Opened", 0)
                       and deltas.get("stomach_volume", 0) <= 0)
        if opened_only:
            verified, evidence = True, "Konserve geöffnet, Verzehr noch nicht bestätigt"
    elif goal == "medicine":
        verified = count_delta < 0
        evidence = "Medikamentverbrauch nachgewiesen; Heilung NICHT bestätigt" if verified else evidence
    elif action == "harvest_crops":
        gained_ground = set(after["ground"]) - set(before.get("ground", []))
        verified = bool(gained_ground) or sum(after["counts"].values()) > sum(before["counts"].values())
        evidence = f"Neue Ernte-Objekte sichtbar: {len(gained_ground)}" if verified else evidence
    elif action == "wear":
        verified = any(i.get("classname") == cn and i.get("worn") for i in state.get("inventory", []))
        evidence = "Kleidung am Körper bestätigt" if verified else evidence
    elif action in ("equip", "equip_best"):
        verified = bool(npc.get("in_hands")) and (npc.get("in_hands") == cn if cn else npc.get("in_hands") != old.get("in_hands"))
        evidence = "Handbelegung bestätigt" if verified else evidence
    elif action == "reload":
        held = npc.get("in_hands")
        ammo = lambda snap: sum(_number(i.get("quantity")) for i in snap["inventory"] if i.get("classname") == held)
        verified = ammo(after) > ammo(before)
        evidence = "Geladene Munition gestiegen" if verified else evidence
    elif action == "drop":
        verified, evidence = count_delta < 0, f"Inventardelta {count_delta:.1f}"
        if verified and command.get("status") == "done":
            # Eigene Ablage merken: Auto-Loot (hier UND in dayz_mcp) lässt sie liegen.
            tactics.remember_drop(cn, _pos(old)[0], _pos(old)[1], now=now)
    elif action == "cook":
        def cooked(snapshot):
            return sum(i.get("food_stage") in (2, 3, 4) for i in snapshot["inventory"])
        verified = cooked(after) > cooked(before) if any("food_stage" in i for i in after["inventory"]) else None
        evidence = "Gegarte FoodStage-Zustaende gestiegen" if verified else "Garen ohne FoodStage-Nachweis"
    elif action == "hunt":
        verified = any(e.get("kind") == "animal_corpse" and e.get("classname") == cn for e in state.get("nearby", []))
        evidence = "Passender Tierkadaver beobachtet" if verified else evidence
    elif action in ("engage", "flee"):
        verified = after["threat_distance"] > before["threat_distance"] + 10
        evidence = "Bedrohungsabstand gestiegen" if verified else evidence
    elif action == "light_fire":
        verified = any(e.get("kind") == "fire_burning" and e.get("distance", 999) < 5 for e in state.get("nearby", []))
        evidence = "Brennendes Feuer beobachtet" if verified else evidence
    if command.get("status") != "done":
        verified = False
    if action == "move_to" and pending.get("loot_target") and not verified:
        _remember_loot(memory, pending["loot_target"], now, "Lootweg nicht erreichbar")
    reward = (1 if verified is True else -.5 if verified is False else 0)
    reward += max(-5, min(1, deltas.get("health", 0) / 10 + deltas.get("blood", 0) / 500))
    if _flag(npc.get("alive")) is False:
        reward -= 10
    key = pending["key"]
    stat = memory["stats"].setdefault(key, {"attempts": 0, "verified": 0, "failures": 0,
                                           "streak": 0, "mean_reward": 0})
    stat["attempts"] += 1
    stat["verified"] += int(verified is True)
    stat["failures"] += int(verified is False)
    stat["streak"] = 0 if verified is True else stat["streak"] + 1
    if action == "pickup":
        if stat.get("reward_version") != PICKUP_REWARD_VERSION:
            stat["reward_version"] = PICKUP_REWARD_VERSION
            stat["reward_samples"] = 0
            stat["mean_reward"] = 0
        stat["reward_samples"] += 1
        samples = stat["reward_samples"]
    else:
        samples = stat["attempts"]
    stat["mean_reward"] += (reward - stat["mean_reward"]) / min(20, samples)
    stat["last_at"] = now
    stat["retry_after"] = now + (min(600, 30 * 2 ** min(stat["streak"], 4))
                                 if stat["streak"] and not no_space else 3)
    # Drug effect takes time; consuming more every tick is not treatment.
    if goal in ("medicine", "cook"):
        memory["cooldowns"][goal + ":" + cn] = now + (300 if goal == "medicine" else 30)
    if goal in ("food", "water") and verified and not opened_only:
        vital = "energy" if goal == "food" else "water"
        urgent = (_number(npc.get(vital), 5000) < 700 and _number(npc.get("stomach_volume"), 1000) < 300
                  and _can_digest(npc))
        memory["cooldowns"][goal + ":"] = now + (10 if urgent else DIGEST_SECONDS)
    if no_space:
        # Capacity belongs to this inventory, not this map location. A player,
        # consumption or another tool can free a slot between survival ticks.
        memory.update(inventory_full=True, inventory_size=len(after["inventory"]),
                      inventory_full_until=now + INVENTORY_RECHECK_SECONDS)
    elif action in ("drop", "pickup", "wear") and verified:
        memory["inventory_full"] = False
    if goal in ("explore", "explore_site", "well_search"):
        memory["search_steps"] = memory.get("search_steps", 0) + 1
    if goal == "rejoin" and not verified:
        memory["cooldowns"]["rejoin:"] = now + 120
    if goal in ("forage", "rejoin") and verified:
        memory.update(anchor=list(_pos(npc)), search_steps=0, search_returning=False)
    site_radius = 100 if goal == "well_search" else 6
    if pending.get("site_key") and (not verified or math.dist(_pos(npc), pending["site_target"]) <= site_radius):
        memory["cooldowns"][pending["site_key"]] = now + 300
    if goal == "return" and verified and math.dist(_pos(npc), memory.get("anchor") or _pos(old)) <= 5:
        memory["search_returning"] = False
        memory["search_steps"] = 0
        memory["search_rest_until"] = now + 45
        memory["search_sector"] = (int(_number(memory.get("search_sector"))) + 2) % 8
    if action in ("pickup", "harvest") and verified:
        memory["search_steps"] = 0
    if action == "move_to" and verified:
        cell = _cell(*_pos(npc))
        memory["visits"][cell] = memory["visits"].get(cell, 0) + 1
    episode = {"at": now, "goal": goal, "action": action, "target": cn,
               "status": command.get("status"), "verified": verified,
               "evidence": evidence, "delta": deltas, "reward": round(reward, 3),
               "detail": detail, "before_seq": before["seq"], "after_seq": after["seq"]}
    memory["episodes"].append(episode)
    memory["pending"] = None
    return episode


def _reset_local_state(memory):
    """Keep long-term outcomes, forget routes and temporary constraints from a previous life."""
    memory.update(anchor=None, search_steps=0, search_returning=False, search_rest_until=0,
                  places={}, visits={}, cooldowns={}, loot_targets={}, inventory_full=False)
    for stat in memory["stats"].values():
        stat.pop("retry_after", None)
        stat["streak"] = 0


def survival_tick(bridge, agent_name="", memory_path=None, allow_explore=True, now=None, *,
                  allow_supply_trip=False):
    """Short, nonblocking tick. Caller must serialize it against LLM dispatch.

    Returns status, reason, needs_llm and optionally action/command_id/learning.
    Never takes over an external action, following, a vehicle or active travel.
    A pending command belongs to this controller only if its id is in memory.
    """
    now = time.time() if now is None else now
    memory_path = memory_path or default_memory_path(bridge)
    # Drop-Ledger liegt neben dem Survival-Gedächtnis (ein Agent pro Prozess);
    # dayz_mcp setzt für seinen Prozess denselben Pfad über VOICE_OUTBOX.
    tactics.DROP_LEDGER = os.path.join(os.path.dirname(memory_path), "dropped_items.json")
    try:
        with _memory_lock(memory_path) as acquired:
            if not acquired:
                return {"status": "busy", "needs_llm": False, "reason": "Anderer Survival-Tick aktiv."}
            state = bridge.read_state() or {}
            if not state or state.get("seq") is None:
                return {"status": "unavailable", "needs_llm": False, "reason": "Kein gueltiger Server-Snapshot."}
            state_file = getattr(bridge, "state_file", None)
            if state_file and (not os.path.isfile(state_file) or now - os.path.getmtime(state_file) > 15):
                return {"status": "stale", "needs_llm": False, "reason": "Server-Snapshot ist veraltet."}
            memory = load_memory(memory_path)
            npc, cmd = state.get("npc", {}), state.get("command", {})
            snapshot_id = [state.get("seq"), state.get("uptime")]
            previous = memory.get("last_snapshot")
            map_id = (state.get("world") or {}).get("map_id")
            changed_map = bool(map_id and memory.get("map_id") != map_id)
            if map_id:
                memory["map_id"] = map_id
            if snapshot_id == previous and not changed_map:
                return {"status": "stale", "needs_llm": False, "reason": "Warte auf neuen Server-Tick."}
            memory["last_snapshot"] = snapshot_id
            learning = None
            pending = memory.get("pending")
            side = state.get("side_command") or {}
            rejected = (pending and side.get("id") == pending.get("command_id")
                        and side.get("status") == "failed")
            old_uptime = previous[1] if isinstance(previous, list) and len(previous) == 2 else None
            restarted = _number(state.get("uptime"), math.inf) < _number(old_uptime)
            if restarted or changed_map:
                if pending:
                    memory["episodes"].append({"at": now, "action": pending["action"],
                                               "status": "server_restarted", "verified": None})
                    memory["pending"] = pending = None
                _reset_local_state(memory)
            elif _flag(npc.get("alive")) is False:
                if pending:
                    learning = _record_outcome(memory, pending, state,
                                              {"status": "interrupted", "detail": "Tod"}, now)
                    pending = None
                _reset_local_state(memory)
            elif pending and cmd.get("id") == pending.get("command_id") and cmd.get("status") in ("done", "failed"):
                learning = _record_outcome(memory, pending, state, cmd, now)
                if pending.get("forage"):
                    foraging.finish(bridge, state, pending["forage"],
                                    cmd["status"] == "done" and learning["verified"], now=now)
                pending = None
            elif rejected or (pending and cmd.get("id") != pending.get("command_id") and
                              cmd.get("id") != pending["before"].get("command_id")):
                # Another tool took control. That is not evidence the action failed.
                memory["episodes"].append({"at": now, "action": pending["action"],
                                           "status": "superseded", "verified": None})
                memory["pending"] = None
                pending = None

            def finish(status, reason, needs_llm=False, **extra):
                _save(memory_path, memory)
                return {"status": status, "reason": reason, "needs_llm": needs_llm,
                        **({"learning": learning} if learning else {}), **extra}

            if rejected:
                # The bridge declined an expected_id operation on the side
                # channel. Leave the main slot alone, even if it is now idle.
                return finish("busy", "Auftrag gewechselt. Routineaktion wurde nicht ausgeführt.")

            for flag in ("alive", "bleeding", "unconscious", "in_vehicle", "following", "fighting"):
                if flag in npc and _flag(npc[flag]) is None:
                    return finish("unavailable", "Unklares Zustandsflag im Snapshot; keine Routineaktion.")
            if _flag(npc.get("alive")) is not True or _flag(npc.get("unconscious")) is True or _flag(npc.get("in_vehicle")) is True:
                return finish("inactive", "Tot, bewusstlos oder im Fahrzeug; keine Routineaktion.")
            foraging.observe(bridge, state, now)
            if travel_active(bridge):
                # Only the travel worker knows the gap between its own legs.
                return finish("busy", "Reise bleibt aktiv.")
            if cmd.get("action") == "stop" and not pending:
                return finish("busy", "Ausdruecklicher Halt bleibt aktiv bis zu einem neuen Auftrag.")
            if cmd.get("status") == "running" and not pending:
                return finish("busy", "Anderes Werkzeug fuehrt bereits eine Aktion aus.")

            def issue(decision, source, timeout=.2):
                if getattr(bridge, "cmd_file", None) and os.path.exists(bridge.cmd_file):
                    return finish("busy", "Mailbox ist belegt.")
                guard = {}
                if not pending and _modern_bridge(source, (0, 13, 0)) and cmd.get("id"):
                    guard["expected_id"] = cmd["id"]
                command_id = bridge.send(decision["action"], timeout=timeout, **decision["params"], **guard)
                if decision["goal"] == "return":
                    memory["search_returning"] = True
                memory["pending"] = {**decision, "command_id": command_id, "started_at": now,
                                     "before": _snapshot(source), "key": _key(decision, source)}
                return finish("started", decision["reason"], action=decision["action"], command_id=command_id,
                              goal=decision["goal"])

            if _flag(npc.get("following")) is True:
                # CmdConsume uses the main mailbox but leaves the eAI group
                # intact. Never run the ordinary loot or movement policy here.
                current = bridge.read_state() or {}
                if (not pending and (current.get("command") or {}).get("id") == cmd.get("id")
                        and _flag((current.get("npc") or {}).get("following")) is True):
                    portion = carried_meal(current, memory, now)
                    if portion and not travel_active(bridge):
                        return issue(portion, current, timeout=0)
                return finish("busy", "Folgeauftrag bleibt aktiv.")
            if memory.get("inventory_full") and (
                    now >= _number(memory.get("inventory_full_until"))
                    or len(state.get("inventory", [])) < _number(memory.get("inventory_size"))):
                # Legacy memory had a permanent inventory_full latch and no
                # timestamp. Reassess such stale snapshots on the first tick.
                memory["inventory_full"] = False
            if memory.get("anchor") is None:
                memory["anchor"] = list(_pos(npc))
            elif math.dist(memory["anchor"], _pos(npc)) > 350 and not pending:
                # A player or LLM moved to a new place; this becomes the local
                # search origin. Long supply trips advance the anchor separately.
                memory["anchor"] = list(_pos(npc))
                memory["search_steps"] = 0
                memory["search_returning"] = False
                memory["search_rest_until"] = 0
            for e in state.get("nearby", []):
                if e.get("kind") in ("water", "fire", "fire_burning"):
                    key = e.get("kind") + ":" + _cell(_number(e.get("x")), _number(e.get("z")))
                    memory["places"][key] = {"x": e.get("x"), "z": e.get("z"), "last_seen": now,
                                             "kind": e.get("kind")}
                    if e.get("kind") == "water" and _distance(npc, e) <= 5:
                        memory["cooldowns"]["site:" + _cell(_number(e.get("x")), _number(e.get("z")))] = now + 300
            decision = choose_action(state, memory, now, agent_name, allow_explore,
                                     bridge=bridge, allow_supply_trip=allow_supply_trip)
            if pending:
                if cmd.get("id") != pending.get("command_id") and now - pending["started_at"] > 10:
                    return finish("handoff", "Befehl noch nicht bestätigt; keine blinde Wiederholung.", True,
                                  action=pending["action"])
                if now - pending["started_at"] > 180:
                    # Do not report a timeout as a successful action or keep
                    # waiting forever. The LLM may inspect and stop/replan it.
                    return finish("handoff", "Eigene Aktion seit drei Minuten ohne Endergebnis; Lage pruefen und neu planen.", True,
                                  action=pending["action"])
                # Safety can interrupt only our own routine, never player commands.
                urgent = decision.get("action") and decision.get("priority", 99) <= 4
                if not urgent or decision.get("priority", 99) >= pending.get("priority", 99):
                    return finish("running", "Eigene Aktion läuft; auf Ergebnis warten.", action=pending["action"])
                memory["episodes"].append({"at": now, "action": pending["action"],
                                           "status": "safety_interrupted", "verified": None})
            if not decision.get("action"):
                if decision.get("wait_for_digestion"):
                    return finish("idle", decision["reason"], wait_for_digestion=True)
                return finish("handoff" if decision.get("needs_llm") else "idle",
                              decision["reason"], decision.get("needs_llm", False))
            if decision["goal"] in ("forage", "explore", "explore_site", "well_search", "shelter_route", "return", "rejoin"):
                # The first mission XML lookup takes time. Player RPCs can
                # change orders during that lookup without using cmd_file.
                blocked = tactics._explore_block(bridge, bridge.read_state() or {}, cmd.get("id") or "")
                if blocked:
                    return finish("busy", blocked)
            return issue(decision, state)
    except (OSError, TimeoutError, ValueError) as exc:
        return {"status": "error", "needs_llm": False, "reason": f"Survival-Tick: {exc}"}


def memory_summary(path):
    memory = load_memory(path)
    return {"attempts": sum(s.get("attempts", 0) for s in memory["stats"].values()),
            "verified_outcomes": sum(s.get("verified", 0) for s in memory["stats"].values()),
            "recent_outcomes": memory["episodes"][-8:], "places": memory["places"],
            "pending": {k: v for k, v in (memory.get("pending") or {}).items()
                        if k not in ("before",)}, "capabilities": CAPABILITIES}
