"""Offline tests. Real mission XML is optional. All notebooks are temporary."""

import json
import math
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import foraging


def snapshot(x=1000, z=1000, name="nasdara", **vitals):
    return {"world": {"map_id": name}, "uptime": 100,
            "npc": {"pos_x": x, "pos_z": z, "energy": 5000, "water": 5000, **vitals},
            "nearby": [], "inventory": []}


def target(plan):
    return plan["target_x"], plan["target_z"]


def step(plan):
    return plan["x"], plan["z"]


class ForagingTests(unittest.TestCase):
    def setUp(self):
        context = tempfile.TemporaryDirectory()
        self.addCleanup(context.cleanup)
        root = Path(context.name)
        bridge_dir = root / "profiles" / "IsuSurvivor"
        self.first = SimpleNamespace(npc_id="viktor", dir=bridge_dir)
        self.second = SimpleNamespace(npc_id="birgit", dir=str(bridge_dir))
        self.mission = root / "mpmissions" / "dayzOffline.nasdara"
        self.mission.mkdir(parents=True)

    def mission_sites(self, *sites):
        (self.mission / "mapgroupproto.xml").write_text(
            '<prototype><group name="Land_House"><usage name="Village"/>'
            '<container><category name="food"/></container></group>'
            '<group name="Land_Shed"><container><category name="tools"/></container></group>'
            '</prototype>', encoding="utf-8")
        (self.mission / "mapgrouppos.xml").write_text(
            '<map>' + ''.join(f'<group name="{name}" pos="{x} 23 {z}"/>'
                              for name, x, z in sites) + '</map>', encoding="utf-8")

    def test_map_header_fallback_aliases_limits_and_runtime_override(self):
        for name, size in (("ChernarusPlus", 15360), ("Livonia", 12800),
                           ("Sakhal", 15360), ("Badlands", 16384)):
            s = snapshot(name=name)
            self.assertEqual(foraging.bound_target(s, -65, 50000), (8, size - 8))
            s["world"]["size_m"] = 3000.0
            self.assertEqual(foraging.bound_target(s, 4000, 1000), (2992, 1000))
            self.assertEqual(foraging.bound_target(s, math.nan, math.inf), (1000, 1000))
        self.assertIsNone(foraging.suggest(self.first, snapshot(name="../../invalid")))

    def test_food_capable_building_not_shed_tower_or_out_of_bounds_site(self):
        self.mission_sites(("Land_House", 1180, 1000), ("Land_Shed", 1080, 1000),
                           ("Land_WaterTower", 1000, 1060), ("Land_House", 1000, -50))
        p = foraging.suggest(self.first, snapshot(water=200), now=1000)
        self.assertEqual((p["kind"], target(p)), ("settlement", (1180, 1000)))
        self.assertLessEqual(math.dist((1000, 1000), step(p)), 110)
        json.dumps(p, allow_nan=False)

    def test_water_priority_and_pump_hint_is_not_a_confirmed_sighting(self):
        self.mission_sites(("Land_House", 1090, 1000), ("Land_Misc_Well_Pump_Blue", 1350, 1000))
        p = foraging.suggest(self.first, snapshot(water=200), now=1000)
        self.assertEqual((p["kind"], target(p)), ("pump", (1350, 1000)))
        s = snapshot(energy=200)
        s["nearby"] = [
            {"kind": "item", "item_kind": "food", "classname": "Pear", "x": 1015, "z": 1010,
             "food_safe": 0, "quantity": 120},
            {"kind": "item", "item_kind": "food", "classname": "Apple", "x": 1030, "z": 1010,
             "food_safe": 1, "quantity": 120}]
        p = foraging.suggest(self.first, s, now=1010)
        self.assertEqual((p["kind"], target(p)), ("food", (1030, 1010)))

    def test_shared_food_and_pump_expire_and_do_not_leak_between_worlds(self):
        s = snapshot()
        s["nearby"] = [
            {"kind": "water", "x": 1050, "z": 1000},
            {"kind": "garden", "harvestable": True, "x": 1000, "z": 1030},
            {"kind": "item", "item_kind": "drink", "classname": "Canteen",
             "x": 1000, "z": 1010, "liquid_safe": 0, "quantity": 150}]
        foraging.observe(self.first, s, now=1000)
        p = foraging.suggest(self.second, snapshot(1200, 1000, water=200), now=1010)
        self.assertEqual((p["kind"], target(p)), ("water", (1050, 1000)))
        self.assertEqual(foraging.suggest(self.second, snapshot(1200, 1000, name="enoch"),
                                          now=1020)["kind"], "sector")
        self.assertEqual(foraging.suggest(self.second, snapshot(1200, 1000, energy=200),
                                          now=1030)["kind"], "food")
        self.assertEqual(foraging.suggest(self.second, snapshot(1200, 1000, water=200),
                                          now=3000)["kind"], "sector")

    def test_sensor_drink_safety_and_server_restart(self):
        s = snapshot()
        s["nearby"] = [{"kind": "item", "item_kind": "drink", "classname": "Canteen",
                        "x": 1010, "z": 1000, "liquid_safe": 1, "quantity": 200}]
        foraging.observe(self.first, s, now=1000)
        peer = snapshot(1200, 1000, water=100)
        self.assertEqual(foraging.suggest(self.second, peer, now=1010)["kind"], "drink")
        peer["uptime"] = 1
        self.assertEqual(foraging.suggest(self.second, peer, now=1020)["kind"], "sector")

    def test_picked_up_food_disappears_from_shared_reports_after_full_scan(self):
        s = snapshot()
        s["nearby"] = [{"kind": "item", "item_kind": "food", "classname": "Pear",
                        "x": 1010, "z": 1000, "food_safe": 1, "quantity": 120}]
        foraging.observe(self.first, s, now=1000)
        peer = snapshot(1200, 1000, energy=200)
        self.assertEqual(foraging.suggest(self.second, peer, now=1002)["kind"], "food")
        s["nearby"] = [{"kind": "item", "classname": "Rope"}] * 30
        foraging.observe(self.first, s, now=1010)
        self.assertEqual(foraging.suggest(self.second, peer, now=1012)["kind"], "food")
        s["nearby"] = []
        foraging.observe(self.first, s, now=1020)
        self.assertEqual(foraging.suggest(self.second, peer, now=1022)["kind"], "sector")

    def test_battle_royale_never_reads_or_writes_coop_notebooks(self):
        import tactics

        s = snapshot()
        s["nearby"] = [{"kind": "water", "x": 1050, "z": 1000}]
        foraging.observe(self.first, s, now=1000)
        actor = snapshot(1200, 1000, water=200, br_mode=0)
        coop = foraging.suggest(self.second, actor, now=1010)
        self.assertEqual(coop["kind"], "water")
        for flag in (1, True):
            with self.subTest(flag=flag), patch.object(foraging, "_read", side_effect=AssertionError), \
                    patch.object(foraging, "_save", side_effect=AssertionError), \
                    patch.object(foraging, "_neighbours", side_effect=AssertionError):
                actor["npc"]["br_mode"] = flag
                actor["nearby"] = []
                self.assertEqual(foraging.suggest(self.second, actor, now=1020)["kind"], "sector")
                actor["nearby"] = [{"kind": "garden", "harvestable": True, "x": 1210, "z": 1000}]
                foraging.observe(self.second, actor, now=1030)
                plan = foraging.suggest(self.second, actor, now=1040)
                self.assertEqual(plan["kind"], "food")
                foraging.finish(self.second, actor, plan, False, now=1050)
                actor["npc"]["alive"] = 1
                self.second.read_state = lambda: actor
                self.second.run = lambda *args, **kwargs: {"status": "done"}
                with patch.object(tactics, "loot_area", return_value={"haul": []}):
                    self.assertIn("Nahrung", tactics.explore_step(self.second))

    def test_committed_long_route_and_shared_search_areas(self):
        self.mission_sites(("Land_House", 1900, 1000), ("Land_House", 1000, 1900))
        s = snapshot()
        p = foraging.suggest(self.first, s, max_step=160, now=1000)
        q = foraging.suggest(self.second, s, max_step=160, now=1001)
        self.assertNotEqual(target(p), target(q))
        for i in range(1, 5):
            s["npc"].update(pos_x=p["x"], pos_z=p["z"])
            foraging.finish(self.first, s, p, True, now=1000 + i * 50)
            p = foraging.suggest(self.first, s, max_step=160, now=1001 + i * 50)
            self.assertNotEqual(target(p), target(q))
            self.assertEqual(p["kind"], "settlement")
            self.assertLessEqual(math.dist(step(p), (s["npc"]["pos_x"], s["npc"]["pos_z"])), 160)

    def test_simultaneous_reservations_resolve_without_swapping_back(self):
        self.mission_sites(("Land_House", 1180, 1000), ("Land_House", 1600, 1000))
        s = snapshot()
        with patch.object(foraging, "_neighbours", return_value=[]):
            for actor in (self.first, self.second):
                self.assertEqual(target(foraging.suggest(actor, s, now=1000)), (1180, 1000))
        for now in (1001, 1002):
            self.assertEqual(target(foraging.suggest(self.second, s, now=now)), (1180, 1000))
            self.assertEqual(target(foraging.suggest(self.first, s, now=now)), (1600, 1000))

    def test_survival_tick_follows_long_route_until_real_food_is_seen(self):
        import survival
        from test_survival import FakeBridge, ground, state

        self.mission_sites(("Land_House", 2100, 1000))
        s = state(energy=200)
        s["world"] = {"map_id": "nasdara", "size_m": 16384.0}
        bridge = FakeBridge(s, str(self.first.dir))
        path = str(self.first.dir / "memory.json")
        x, now = 1000, 1000
        for _ in range(12):
            result = survival.survival_tick(bridge, "Scout", path, False, now, allow_supply_trip=True)
            if result.get("action") == "pickup":
                break
            self.assertEqual(result["goal"], "forage")
            leg = survival.load_memory(path)["pending"]["forage"]
            self.assertEqual(target(leg), (2100, 1000))
            self.assertGreater(leg["x"], x)
            x = leg["x"]
            now += 45
            bridge.advance(pos_x=x)
            if 2100 - x <= 40:
                s["nearby"] = [ground("Apple", distance=4, x=x + 4, z=1000, food_safe=1, quantity=80)]
        self.assertGreater(len(bridge.sent), 6)
        self.assertEqual(bridge.sent[-1], ("pickup", {"text": "Apple"}))

    def test_extreme_weather_prefers_directed_supply_trip_over_random_walk(self):
        import survival
        from test_survival import state

        self.mission_sites(("Land_House", 2000, 1000))
        for heat in (-.9, .9):
            s = state(water=1100, heat_comfort=heat)
            s["world"] = {"map_id": "nasdara"}
            memory = survival._new_memory()
            choice = survival.choose_action(s, memory, 1000, allow_explore=False,
                                             bridge=self.first, allow_supply_trip=True)
            self.assertEqual(choice["goal"], "forage")
            self.assertEqual(choice["forage"]["kind"], "settlement")
            self.assertNotIn("action", survival.choose_action(s, memory, 1000, allow_explore=False,
                                                               bridge=self.first, allow_supply_trip=False))
            s["nearby"] = [{"kind": "tent", "tent_state": "open", "distance": 8, "x": 1000, "z": 1008}]
            self.assertEqual(survival.choose_action(s, memory, 1000, bridge=self.first)["goal"], "shelter_route")

    def test_direct_player_order_during_indexing_is_not_overwritten(self):
        import survival
        from test_survival import FakeBridge, state

        self.mission_sites(("Land_House", 2000, 1000))
        start = state(water=1100)
        start["world"] = {"map_id": "nasdara"}
        bridge = FakeBridge(start, str(self.first.dir))
        stopped = dict(start, command={"id": "player_halt", "action": "stop", "status": "done"})
        with patch.object(bridge, "read_state", side_effect=[start, stopped]):
            result = survival.survival_tick(bridge, "Scout", str(self.first.dir / "memory.json"),
                                            False, 1000, allow_supply_trip=True)
        self.assertEqual(result["status"], "busy")
        self.assertFalse(bridge.sent)

    def test_empty_site_is_avoided_by_peers_then_revisited_after_expiry(self):
        self.mission_sites(("Land_House", 1090, 1000))
        p = foraging.suggest(self.first, snapshot(), now=1000)
        foraging.finish(self.first, snapshot(*step(p)), p, True, now=1010)
        self.assertEqual(foraging.suggest(self.second, snapshot(), now=1100)["kind"], "sector")
        self.assertEqual(foraging.suggest(self.second, snapshot(), now=1750)["kind"], "settlement")

    def test_stalled_leg_changes_bearing_even_when_done_is_reported(self):
        self.mission_sites(("Land_House", 2100, 1000), ("Land_House", 2170, 1020))
        s = snapshot()
        p = foraging.suggest(self.first, s, now=1000)
        self.assertEqual(p["kind"], "settlement")
        foraging.finish(self.first, s, p, True, now=1020)
        reroute = foraging.suggest(self.first, s, now=1025)
        self.assertEqual(reroute["kind"], "sector")
        self.assertLess(reroute["x"] - 1000, 110 * .85)
        self.assertNotEqual(step(p), step(reroute))

    def test_bad_xml_and_bad_notebook_keep_search_within_anchor_and_world(self):
        (self.mission / "mapgrouppos.xml").write_text('<broken>', encoding="utf-8")
        (self.mission / "mapgroupproto.xml").write_text('<broken>', encoding="utf-8")
        path = foraging._notebook(self.first, snapshot())
        path.parent.mkdir(parents=True)
        path.write_text('{broken', encoding="utf-8")
        s = snapshot(10, 10)
        p = foraging.suggest(self.first, s, max_step=160, anchor=(10, 10), radius=80, now=1000)
        self.assertEqual(p["kind"], "sector")
        self.assertGreaterEqual(min(step(p)), 8)
        self.assertLessEqual(math.dist(step(p), (10, 10)), 80.001)
        self.assertIsNone(foraging.suggest(self.first, s, max_step=0, now=1010))


class InstalledMissionsTests(unittest.TestCase):
    @unittest.skipUnless(foraging.MPMISSIONS.is_dir(), "No local DayZ missions")
    def test_installed_maps_and_real_nasdara_border_spawn(self):
        camps = {"chernarusplus": (4233.7, 8512.2), "enoch": (7900, 6700),
                 "sakhal": (7680, 7800), "nasdara": (9657.7, 279.2)}
        for name, camp in camps.items():
            folder = foraging.MPMISSIONS / ("dayzOffline." + name)
            if not (folder / "areaflags.map").is_file():
                continue
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                with (folder / "areaflags.map").open("rb") as stream:
                    stream.seek(8)
                    width, height = struct.unpack("<II", stream.read(8))
                self.assertEqual((width, height), (foraging.MAP_SIZES[name],) * 2)
                bridge = SimpleNamespace(npc_id="viktor", dir=tmp)
                s = snapshot(*camp, name=name)
                s["world"]["size_m"] = float(width)
                plan = foraging.suggest(bridge, s, max_step=160)
                self.assertEqual(plan["kind"], "settlement")
                self.assertLessEqual(math.dist(camp, step(plan)), 160.001)
                self.assertLess(math.dist(step(plan), target(plan)), math.dist(camp, target(plan)))
                if name == "nasdara":
                    self.assertGreater(plan["z"], camp[1])
                    self.assertGreater(math.dist(camp, target(plan)), 2000)


if __name__ == "__main__":
    unittest.main()
