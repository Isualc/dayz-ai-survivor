"""Reproduce the shared inventory, rally and two-writer cases in a private profile."""

import concurrent.futures
import json
import math
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import bridge
import coordination
import foraging
import orchestrator
import survival
import tactics
from test_survival import FakeBridge, state, ground, item


def beverage(amount=330, **extra):
    return item("SodaCan_Cola", "drink", amount, liquid_safe=1, shareable=1, **extra)


def meal(amount=125, **extra):
    return item("Apple", "food", amount, food_safe=1, shareable=1, **extra)


def peer(**extra):
    return dict(ground("Survivor", "ai", 4), name="Birgit", needs_drink=1, needs_food=1, **extra)


class ProvisionsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.object(tactics, "DROP_LEDGER", str(self.home / "drops.json")))
        self.s = state(cargo_total=30, cargo_free=25)
        self.s.update(bridge_version="0.13.1", nearby=[peer()])
        self.s["inventory"] = [beverage(), beverage(), beverage(), meal(), meal(), meal()]
        self.mem = survival._new_memory()

    def gift(self):
        return survival.Provisions(self.s).donation(self.s, self.mem, 1000)

    def test_share_only_surplus_and_only_with_needy_nearby_ally(self):
        self.assertEqual(self.gift()["params"], dict(target="Birgit", text="SodaCan_Cola", item="drink"))
        self.s["inventory"].pop(0)
        self.assertEqual(self.gift()["params"]["item"], "food")
        self.s["inventory"].pop()
        self.assertIsNone(self.gift())
        self.s["inventory"].append(beverage())
        for condition in (dict(distance=13), dict(needs_drink=0), dict(kind="player"), dict(name="")):
            with self.subTest(condition=condition):
                self.s["nearby"] = [{**peer(), **condition}]
                self.assertIsNone(self.gift())

    def test_disqualify_unsafe_and_unavailable_items(self):
        self.s["inventory"] = [beverage(500, in_hands=True), beverage(400, frozen=True),
                               meal(175, worn=True), meal(0), meal(230, frozen=True),
                               item("WaterBottle", "drink", 800, liquid_safe=0, shareable=True)]
        p = survival.Provisions(self.s)
        self.assertEqual((p.drink, p.ready_food, p.gifts), (500, 175, []))
        self.assertIsNone(self.gift())

    def test_choose_small_portion_of_the_same_class_like_the_server(self):
        self.s["inventory"] = [beverage(300), beverage(300), beverage(65)]
        self.assertEqual(self.gift()["params"]["item"], "drink")

    def test_own_needs_and_orders_take_precedence(self):
        for flag in ("following", "in_vehicle", "unconscious", "fighting", "br_mode", "bleeding"):
            with patch.dict(self.s["npc"], {flag: True}):
                self.assertIsNone(self.gift(), flag)
        self.s["npc"].update(water=1010, energy=1220)
        self.assertIsNone(self.gift())
        self.assertIn(survival.choose_action(self.s, self.mem, 1000)["action"], {"drink", "eat"})

    def test_prevent_overstock_while_reserving_space_for_missing_supplies(self):
        soda = ground("SodaCan_Cola", item_kind="drink", quantity=330, liquid_safe=1)
        apple = ground("Apple", item_kind="food", quantity=125, food_safe=1)
        self.s["inventory"] = [beverage(1700), meal(500)]
        p = survival.Provisions(self.s)
        self.assertFalse(p.allow_loot(soda))
        self.assertFalse(p.allow_loot(apple))
        self.s["npc"]["cargo_free"] = 5
        self.s["inventory"] = [beverage(800)]
        p = survival.Provisions(self.s)
        self.assertFalse(p.allow_loot(soda))
        self.assertFalse(p.allow_loot(ground("Compass")))
        self.assertTrue(p.allow_loot(apple))
        self.assertTrue(p.allow_loot(ground("BandageDressing")))
        self.assertTrue(p.allow_loot(soda, required=True))
        self.s["npc"]["br_mode"] = True
        self.assertTrue(survival.Provisions(self.s).allow_loot(soda))

    def test_fill_only_to_target(self):
        self.s["nearby"] = [ground("Well_Pump", "water", 2)]
        self.s["inventory"] = [beverage(1650), item("WaterBottle", "drink", 0, can_refill=1)]
        decision = survival.choose_action(self.s, self.mem, 1000)
        self.assertEqual((decision["action"], decision["params"]["count"]), ("fill_container", 350))

    def test_handoff_cooldown_requires_actual_inventory_change(self):
        for moved, delay in ((False, 45), (True, 120)):
            path = str(self.home / f"{moved}.json")
            b = FakeBridge(self.s, str(self.home))
            self.s["inventory"] = [beverage(), beverage(), beverage()]
            survival.survival_tick(b, "Viktor", path, False, now=1000)
            self.assertEqual(b.sent[0][0], "share_supply")
            self.assertEqual(b.sent[0][1]["expected_id"], self.s["command"]["id"])
            b.advance()
            if moved:
                self.s["inventory"].pop()
            survival.survival_tick(b, "Viktor", path, False, now=1002)
            data = survival.load_memory(path)
            self.assertEqual(data["episodes"][-1]["verified"], moved)
            self.assertEqual(data["cooldowns"]["share:Birgit:drink"], 1002 + delay)
            self.assertEqual(len(b.sent), 1)


class RallyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "squad.json"
        self.enterContext(patch.object(bridge, "SQUAD_STATE_FILE", self.file))
        self.enterContext(patch.object(tactics, "DROP_LEDGER", str(self.file.parent / "drops.json")))
        self.set_world("nasdara")

    def set_world(self, world):
        self.s = dict(state(), world=dict(map_id=world))
        self.rows = []
        for name, z in (("Viktor", 1000), ("Igor", 1300), ("Birgit", 1310)):
            snap = dict(state(name=name, pos_z=z), world=self.s["world"])
            self.rows.append(orchestrator.snapshot(name.lower(), snap, False, 50))
        self.write()

    def write(self, t=1000):
        self.file.write_text(json.dumps(dict(t=t, agents=self.rows)), encoding="utf-8")

    def test_all_worlds_same_leader_and_bounded_return(self):
        for world in foraging.MAP_SIZES:
            with self.subTest(world=world):
                self.set_world(world)
                group = coordination.meeting_point("viktor", self.s, now=1000)
                self.assertEqual((group["name"], group["distance"], group["direction"]), ("Birgit", 310, "N"))
                self.assertEqual(coordination.return_leg("viktor", self.s, 1000), (1000, 1120, "Birgit"))
                self.s["npc"].update(name="Birgit", pos_z=1310)
                self.assertIsNone(coordination.return_leg("birgit", self.s, 1000))
                self.s["npc"].update(name="Igor", pos_z=1300)
                self.assertIsNone(coordination.return_leg("igor", self.s, 1000))

    def test_only_fresh_observed_contacts_same_session(self):
        for change in (dict(map_id="enoch"), dict(br_mode=True), dict(alive=False), dict(online=False),
                       dict(uptime=9999), dict(x=20000), dict(in_vehicle=True), dict(unconscious=True),
                       dict(fighting=True), dict(combat_near=True), dict(threat={"dist": 8})):
            with self.subTest(change=change), patch.dict(self.rows[2], change):
                self.write()
                self.assertIsNone(coordination.meeting_point("viktor", self.s, now=1000))
        self.write(t=970)
        self.assertIsNone(coordination.meeting_point("viktor", self.s, now=1000))
        self.file.unlink()
        self.assertIsNone(coordination.meeting_point("viktor", self.s, now=1000))
        self.s["nearby"] = [peer()]
        self.assertEqual(coordination.meeting_point("viktor", self.s, local=True)["name"], "Birgit")
        self.s["npc"]["br_mode"] = True
        self.assertIsNone(coordination.meeting_point("viktor", self.s, local=True))

    def test_coop_only_between_orders_and_away_from_players(self):
        b = FakeBridge(self.s, str(self.file.parent))
        b.npc_id = "viktor"
        def action(enabled=True):
            return survival.choose_action(self.s, survival._new_memory(), 1000, "Viktor", False,
                                          bridge=b, allow_supply_trip=enabled).get("goal")
        self.assertEqual(action(), "rejoin")
        self.assertIsNone(action(False))
        self.s["command"]["id"] = "player_goto"
        self.assertIsNone(action())
        self.s["command"]["id"] = "finished"
        self.s["nearby"] = [ground("Human", "player", 50)]
        self.assertIsNone(action())

    def test_group_text_filters_out_other_maps_previous_session_and_future_records(self):
        def lines():
            return bridge.squad_lines("viktor", 1000, 1000, state=self.s)
        with patch.object(bridge.time, "time", return_value=1000):
            self.assertIn("Birgit 310 m N", lines())
            self.rows[1]["map_id"] = "sakhal"
            self.rows[2]["uptime"] = 900
            self.write()
            self.assertEqual(lines(), "")
            self.set_world("enoch")
            self.write(t=1400)
            self.assertEqual(lines(), "")

    def test_group_request_with_own_entry_only_falls_back_to_real_contacts(self):
        self.rows = self.rows[:1]
        self.write()
        self.s["nearby"] = [peer()]
        self.assertIsNone(coordination.meeting_point("viktor", self.s, now=1000))
        self.assertEqual(coordination.meeting_point("viktor", self.s, local=True, now=1000)["name"], "Birgit")

    def test_new_contact_location_overrides_previous_leg(self):
        self.rows[1].update(x=1340, z=1200, following=True)
        self.rows[2].update(x=1350, z=1200)
        self.write()
        x, z, name = coordination.return_leg("viktor", self.s, 1000)
        self.assertEqual(name, "Igor")
        self.assertAlmostEqual(math.hypot(x - 1000, z - 1000), 120)
        self.assertGreater(x, z)


class MailboxRaceTests(unittest.TestCase):
    def test_two_independent_writers_never_overwrite_an_unread_order(self):
        with tempfile.TemporaryDirectory() as home:
            senders = [bridge.Bridge(home, "test") for _ in range(2)]
            method = "rename" if os.name == "nt" else "link"
            original = getattr(os, method)
            ready = threading.Barrier(2)
            def publish(source, destination):
                ready.wait(timeout=4)
                return original(source, destination)
            def send(sender):
                try:
                    return sender.send("move_to", timeout=0, expected_id="before")
                except TimeoutError:
                    return None
            with patch.object(bridge.os, method, publish), concurrent.futures.ThreadPoolExecutor(2) as pool:
                results = list(pool.map(send, senders))
            path = Path(senders[0].cmd_file)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertCountEqual(results, [payload["commands"][0]["id"], None])
            self.assertFalse(list(path.parent.glob("*.tmp")))
