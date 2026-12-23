"""One hour of *synthetic* free scouting with the real survival controller.

Run directly to print per-survivor measurements, or via unittest discovery.
No live server, saved games, provider, or installed mission files required.
Only the camp and search coordinates come from the project and missions.
No guaranteed in-game loot, reachable paths, weather or threats are inferred.
"""

from collections import Counter
from contextlib import nullcontext
import json
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import foraging
import survival
import tactics


HOUR = 3600
STEP = 5
SPEED = 3.0  # straight-line jog, m/s

# Camp positions from test_foraging.py. Nearest pump (if indexed) and 16
# nearby food-capable cells from the installed mapgrouppos/mapgroupproto
# via foraging._sites, rounded to 0.1 m. These are building hints only.
MAPS = {
    "chernarusplus": ((4233.7, 8512.2), (3738.8, 8957.8), [
        (3980.7, 8815.0), (3932.9, 8782.4), (4575.1, 8237.7), (3934.4, 8832.6),
        (3896.0, 8801.6), (3833.0, 8727.3), (4436.5, 8072.2), (3874.0, 8846.0),
        (4075.6, 8977.7), (3828.9, 8816.7), (3840.0, 8837.8), (3888.0, 8908.4),
        (3907.5, 8930.5), (3672.4, 8556.5), (3777.0, 8843.2), (3835.1, 8911.9)]),
    "enoch": ((7900, 6700), (9054.5, 4440.4), [
        (8310.4, 6845.4), (8368.5, 6729.6), (7426.3, 6506.4), (8390.3, 6861.8),
        (7396.5, 6581.5), (8448.6, 6837.3), (8444.6, 6883.8), (7331.5, 6579.9),
        (8474.1, 6821.5), (7416.6, 6365.4), (8433.3, 6962.0), (7347.2, 6480.0),
        (7478.3, 6277.2), (8477.4, 6883.9), (7415.7, 6325.9), (8487.7, 6917.6)]),
    "sakhal": ((7680, 7800), None, [
        (7721.5, 7785.7), (7658.2, 7751.4), (7731.4, 7834.4), (7625.6, 7830.9),
        (7660.1, 7877.0), (7619.8, 7734.6), (7581.9, 7812.9), (7671.9, 7691.2),
        (7577.8, 7761.4), (7709.6, 7690.8), (7798.9, 7798.8), (7799.8, 7808.0),
        (7776.6, 7872.1), (7730.9, 7916.9), (7581.5, 7882.2), (7808.6, 7770.8)]),
    "nasdara": ((9657.7, 279.2), None, [
        (10885.6, 2233.6), (10976.7, 2272.0), (10987.2, 2285.0), (10965.9, 2307.7),
        (11044.3, 2352.1), (11094.5, 2455.0), (11151.7, 2458.0), (11165.0, 2453.0),
        (11148.0, 2496.2), (8991.4, 2880.2), (11210.4, 2488.9), (11214.3, 2543.5),
        (11627.1, 2205.6), (9250.5, 3019.1), (11268.4, 2559.5), (11293.4, 2578.7)]),
}


class Fixture:
    def __init__(self, root, name):
        self.name = name
        self.camp, self.pump, sites = MAPS[name]
        # A tiny, private mission exercises the normal XML index and claims.
        folder = root / "mpmissions" / ("dayzOffline." + name)
        folder.mkdir(parents=True)
        (folder / "mapgroupproto.xml").write_text(
            '<prototype><group name="House"><usage name="Village"/>'
            '<category name="food"/></group></prototype>', encoding="utf-8")
        groups = [f'<group name="House" pos="{x} 0 {z}"/>' for x, z in sites]
        if self.pump:
            groups.append(f'<group name="Well_Pump" pos="{self.pump[0]} 0 {self.pump[1]}"/>')
        (folder / "mapgrouppos.xml").write_text("<map>" + "".join(groups) + "</map>", encoding="utf-8")

        # A shared, finite high-supply scenario. No respawning, no starter kit.
        # Every fourth building has only a spoiled fruit and unsafe water.
        food, drink = ("Figs", "SodaCan_Takola") if name == "nasdara" else ("BoxCerealCrunchin", "SodaCan_Spite")
        self.stock = []
        for i, (x, z) in enumerate(sites):
            safe = i % 4 != 0
            base = dict(kind="item", x=x, z=z, health=100, quantity=300)
            self.stock.append(dict(base, classname=food if safe else "Pear", item_kind="food",
                                   food_safe=safe, food_stage=0 if safe else 6))
            self.stock.append(dict(base, classname=drink if safe else "WaterBottle", item_kind="drink",
                                   liquid_safe=safe))

    def scan(self, pos):
        nearby = []
        if self.pump and math.dist(pos, self.pump) <= 100:
            nearby.append(dict(kind="water", x=self.pump[0], z=self.pump[1],
                               distance=math.dist(pos, self.pump)))
        for item in self.stock:
            distance = math.dist(pos, (item["x"], item["z"]))
            if distance <= 40:
                nearby.append(dict(item, distance=distance))
        return nearby


class SyntheticBridge:
    def __init__(self, root, world, owner):
        self.dir = root / "profiles" / "IsuSurvivor"
        self.npc_id = owner
        self.memory = str(root / owner / "survival_learning.json")
        self.world = world
        self.pos = world.camp
        self.target = None
        self.command = {"id": "0", "status": "idle"}
        self.inventory = []
        self.stomach = []
        self.vitals = {"water": 2600., "energy": 2900.}
        self.health = 100.
        self.elapsed = 0
        self.distance = 0.
        self.first = {}
        self.verified = Counter()
        self.absorbed = Counter()

    def read_state(self):
        npc = dict(spawned=True, name=self.npc_id, alive=self.health > 0, health=self.health,
                   blood=5000, pos_x=self.pos[0], pos_z=self.pos[1], heat_comfort=0,
                   stomach_volume=sum(q for _, _, q in self.stomach), **self.vitals)
        return dict(seq=self.elapsed + 1, uptime=self.elapsed, bridge_version="0.12.0",
                    world={"map_id": self.world.name}, npc=npc, command=self.command.copy(),
                    inventory=[i.copy() for i in self.inventory], nearby=self.world.scan(self.pos))

    def send(self, action, timeout, **params):
        # One command per decision. Effects appear only in the next snapshot.
        self.command = dict(id=str(self.elapsed + 1), action=action, status="done")
        if action == "move_to":
            self.target = (params["x"], params["z"])
            if not foraging.valid_destination(self.read_state(), *self.target):
                raise AssertionError(f"Outside map: {self.target}")
            self.command["status"] = "running"
        elif action == "pickup":
            item = min((i for i in self.world.stock if i["classname"] == params["text"]),
                       key=lambda i: math.dist(self.pos, (i["x"], i["z"])))
            if math.dist(self.pos, (item["x"], item["z"])) > 8:
                raise AssertionError(f"Remote pickup: {item}")
            if not (item.get("food_safe") or item.get("liquid_safe")):
                raise AssertionError(f"Unsafe pickup: {item}")
            self.world.stock.remove(item)
            self.inventory.append(dict(item, kind=item["item_kind"]))
            self.first.setdefault(item["item_kind"], self.elapsed)
        elif action in ("eat", "drink", "drink_well"):
            quantity = 150
            if action == "drink_well":
                if not self.world.pump or math.dist(self.pos, self.world.pump) > 4:
                    raise AssertionError("Out of range of pump")
                self.first.setdefault("drink", self.elapsed)
            else:
                item = next(i for i in self.inventory if i["classname"] == params["text"])
                if item["kind"] != ("food" if action == "eat" else "drink"):
                    raise AssertionError(f"Wrong consumption action: {item}")
                quantity = min(150, item["quantity"])
                item["quantity"] -= quantity
                if not item["quantity"]:
                    self.inventory.remove(item)
            vital = "energy" if action == "eat" else "water"
            self.stomach.append((self.elapsed + 30, vital, quantity))
        else:
            raise AssertionError(f"Unexpected command: {action}")
        return self.command["id"]

    def advance(self):
        # Unobstructed 2D movement; the clock continues during long commands.
        seconds_moving = 0.
        if self.target:
            remaining = math.dist(self.pos, self.target)
            step = min(remaining, SPEED * STEP)
            if step == remaining:
                self.pos, self.target = self.target, None
                self.command["status"] = "done"
            else:
                self.pos = tuple(a + (b - a) * step / remaining for a, b in zip(self.pos, self.target))
            seconds_moving = step / SPEED
            self.distance += step
        self.elapsed += STEP
        # 5 s approximation of IsuMetabolism at neutral temperature: basal
        # 0.01/s plus jog 0.3/s. Synthetic digestion gives 1 unit per unit
        # after 30 s; no DayZ nutrition or stomach implementation runs here.
        for key, value in self.vitals.items():
            self.vitals[key] = max(0., value - (.01 * STEP + .3 * seconds_moving) * (1 + value / 5000))
            if value <= 300 and not any(k == key for _, k, _ in self.stomach):
                self.health -= .05 * STEP
        while self.stomach and self.stomach[0][0] <= self.elapsed:
            _, vital, quantity = self.stomach.pop(0)
            self.vitals[vital] += quantity
            self.absorbed[vital] += quantity


class Notebook:
    """Keep the per-NPC JSON in RAM. The real reader still expires peer observations."""
    def __init__(self, owner, books):
        self.stem = owner
        self.parent = SimpleNamespace(glob=lambda pattern: books.values())
        self.data = "{}"

    def read_text(self, encoding):
        return self.data

    def save(self, book, state, now):
        self.data = json.dumps(dict(book, at=now, uptime=state["uptime"]), allow_nan=False)


def simulate(name, *, empty=False):
    # One thread with one clock. Replace file locks and storage only; each
    # NPC still has an independent memory and reads the other three notebooks.
    memories, books = {}, {}
    with (tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp,
          patch.object(tactics, "DROP_LEDGER", ""),
          patch.object(survival, "_memory_lock", lambda path: nullcontext(True)),
          patch.object(survival, "load_memory", lambda path: memories.get(path) or survival._new_memory()),
          patch.object(survival, "_save", memories.__setitem__),
          patch.object(foraging, "_notebook", lambda bridge, state: books[bridge.npc_id]),
          patch.object(foraging, "_save", Notebook.save)):
        root = Path(tmp)
        world = Fixture(root, name)
        if empty:
            world.stock.clear()
            world.pump = None
        group = [SyntheticBridge(root, world, f"npc{i}") for i in range(1, 5)]
        for actor in group:
            books[actor.npc_id] = Notebook(actor.npc_id, books)
        for elapsed in range(0, HOUR, STEP):
            for actor in group:
                # Poll at decision points. There are no emergencies or
                # player commands that would interrupt an active leg.
                if not actor.target:
                    outcome = survival.survival_tick(actor, actor.npc_id, actor.memory, allow_explore=True,
                                                     now=10000 + elapsed)
                    if outcome["status"] not in ("started", "idle", "handoff"):
                        raise AssertionError((name, actor.npc_id, elapsed, outcome))
                    episode = outcome.get("learning") or {}
                    if episode.get("verified"):
                        actor.verified[episode["action"]] += 1
                        actor.verified[episode["goal"]] += 1
                actor.advance()
        if __name__ == "__main__":
            for actor in group:
                levels = {k: round(v) for k, v in actor.vitals.items()}
                print("synthetic", name, "empty" if empty else "stocked", actor.npc_id,
                      f"{actor.distance:.0f}m", "first_supply_s", actor.first,
                      "absorbed", dict(actor.absorbed), "final", levels)
        return group


class SurvivalHourTests(unittest.TestCase):
    def test_four_empty_survivors_per_map(self):
        self.assertEqual(MAPS.keys(), foraging.MAP_SIZES.keys())
        for name in MAPS:
            for actor in simulate(name):
                with self.subTest(world=name, npc=actor.npc_id):
                    self.assertEqual(actor.elapsed, HOUR)
                    self.assertEqual(actor.health, 100)
                    self.assertEqual(set(actor.first), {"food", "drink"})
                    self.assertGreater(actor.verified["forage"], 0)
                    self.assertGreater(actor.verified["pickup"], 0)
                    self.assertGreater(actor.verified["eat"], 0)
                    self.assertGreater(actor.verified["drink"] + actor.verified["drink_well"], 0)
                    for vital in ("energy", "water"):
                        self.assertGreater(actor.absorbed[vital], 0)
                        self.assertGreater(actor.vitals[vital], 700)

    def test_map_hints_without_sensor_evidence_supply_nothing(self):
        # Surviving an hour on starting vitals alone is possible. Require
        # actual inventory and consumption evidence in the positive test.
        for actor in simulate("nasdara", empty=True):
            with self.subTest(npc=actor.npc_id):
                self.assertEqual(actor.elapsed, HOUR)
                self.assertGreater(actor.verified["forage"], 0)
                self.assertEqual(actor.verified["pickup"], 0)
                self.assertFalse(actor.first)
                self.assertFalse(actor.absorbed)
                self.assertLess(actor.vitals["water"], 2600)
                self.assertLess(actor.vitals["energy"], 2900)


if __name__ == "__main__":
    unittest.main()
