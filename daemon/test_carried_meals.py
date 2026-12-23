"""Offline follow, travel and low-vital regressions using a private fake profile."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import run_agent
import survival
import tactics


def drink(name="Canteen", qty=340, **fields):
    return {"classname": name, "quantity": qty, "kind": "drink", "liquid_safe": 1, **fields}


def fruit(qty=110, **fields):
    return {"classname": "Apple", "quantity": qty, "kind": "food", "food_safe": 1, **fields}


class Bridge:
    npc_id = "offline"

    def __init__(self, path):
        self.dir = str(path)
        self.cmd_file = path / "commands_offline.json"
        self.sent = []
        self.state = {"npc": {"spawned": 1, "alive": 1, "following": 1, "br_mode": 0,
                              "water": 1192, "energy": 2626, "stomach_volume": 0,
                              "pos_x": 100., "pos_z": 100.},
                      "command": {"id": "player_follow", "action": "follow", "status": "done"},
                      "inventory": [drink(), fruit()], "nearby": [], "seq": 1, "uptime": 100}

    def read_state(self):
        return copy.deepcopy(self.state)

    def send(self, action, timeout=0, **kwargs):
        assert timeout == 0
        assert not self.cmd_file.exists()
        self.sent.append((action, kwargs))
        return str(len(self.sent))

    def advance(self, status="done", **fields):
        self.state["seq"] += 1
        self.state["uptime"] += 5
        self.state["npc"].update(fields)
        self.state["command"] = {"id": str(len(self.sent)), "action": self.sent[-1][0], "status": status}
        return self.state["command"].copy()

    def run(self, action, **kwargs):
        assert action == "move_to"
        self.sent.append((action, kwargs))
        return self.advance(pos_x=kwargs["x"], pos_z=kwargs["z"])

    def wait_status(self, cmd_id, timeout, stop_event):
        assert cmd_id == str(len(self.sent))
        assert self.sent[-1][0] in ("eat", "drink")
        return self.advance(stomach_volume=145)


class MealTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.bridge = Bridge(self.path)
        self.state = self.bridge.state
        self.npc = self.state["npc"]
        self.memory = str(self.path / "survival_learning.json")
        ledger = patch.object(tactics, "DROP_LEDGER", str(self.path / "drops.json"))
        ledger.start()
        self.addCleanup(ledger.stop)

    def tick(self, now=1000):
        return survival.survival_tick(self.bridge, memory_path=self.memory, now=now)

    def test_follow_drinks_without_departure_and_observes_cooldown(self):
        self.state["nearby"] = [{"kind": "water", "x": 180, "z": 100, "distance": 80}]
        self.assertEqual(self.tick()["action"], "drink")
        self.state["inventory"][0]["quantity"] -= 150
        self.bridge.advance(stomach_volume=140)
        result = self.tick(1005)
        self.assertTrue(result["learning"]["verified"])
        self.assertEqual(result["status"], "busy")
        self.assertEqual(self.bridge.sent, [("drink", {"text": "Canteen"})])
        self.bridge.advance(stomach_volume=10)
        self.assertEqual(self.tick(1036)["action"], "drink")
        self.assertTrue(self.npc["following"])

    def test_follow_eats_only_safe_carried_food(self):
        self.npc.update(water=2600, energy=490)
        self.state["inventory"] = [fruit(0), fruit(frozen=1), fruit(food_safe=0),
                                   {"classname": "SarmaCan", "quantity": 0, "kind": "food",
                                    "food_safe": 1, "is_sealed": 1}]
        self.state["nearby"] = [{"kind": "item", "classname": "Pear", "distance": 2}]
        self.assertEqual(self.tick()["status"], "busy")
        self.state["inventory"].append(fruit())
        self.state["seq"] += 1
        self.assertEqual(self.tick(1005)["action"], "eat")
        self.assertEqual(self.bridge.sent, [("eat", {"text": "Apple"})])

    def test_empty_unsafe_and_frozen_drinks_are_skipped(self):
        self.state["inventory"] = [drink(qty=0), drink(liquid_safe=0), drink(frozen=1)]
        self.assertIsNone(survival.carried_meal(self.state))
        self.state["inventory"].extend([drink("Canteen", 3), drink("WaterBottle", 490)])
        self.assertEqual(survival.carried_meal(self.state)["params"]["text"], "WaterBottle")

    def test_full_sensitive_or_busy_survivor_waits(self):
        for fields in ({"stomach_volume": 390}, {"stomach_volume": 60, "disease": {"agents": {"cholera": 1}}},
                       {"in_vehicle": 1}, {"unconscious": 1}, {"fighting": 1}, {"bleeding": 1},
                       {"alive": 0}, {"br_mode": 1}):
            with self.subTest(fields=fields), patch.dict(self.npc, fields):
                self.assertIsNone(survival.carried_meal(self.state))
        self.state["nearby"] = [{"kind": "infected", "distance": 6}]
        self.assertIsNone(survival.carried_meal(self.state))

    def test_runner_never_sends_during_travel_or_other_orders(self):
        self.bridge.survival_travel_active = True
        self.assertEqual(self.tick()["status"], "busy")
        self.bridge.survival_travel_active = False
        for cmd in ({"id": "player_goto", "action": "move_to", "status": "running"},
                    {"id": "player_halt", "action": "stop", "status": "done"}):
            self.state["seq"] += 1
            with patch.dict(self.state, command=cmd):
                self.assertEqual(self.tick()["status"], "busy")
        self.state["seq"] += 1
        self.bridge.cmd_file.write_text("pending", encoding="utf-8")
        self.assertEqual(self.tick()["status"], "busy")
        self.assertEqual(self.bridge.sent, [])

    def test_new_player_command_during_follow_check_wins(self):
        changed = self.bridge.read_state()
        changed["command"] = {"id": "player_goto", "action": "move_to", "status": "done"}
        with patch.object(self.bridge, "read_state", side_effect=[self.state, changed]):
            self.assertEqual(self.tick()["status"], "busy")
        self.assertEqual(self.bridge.sent, [])

    def test_follow_portion_conditioned_on_follow_id(self):
        self.state["bridge_version"] = "0.13.1"
        self.assertEqual(self.tick()["action"], "drink")
        self.assertEqual(self.bridge.sent[0][1].get("expected_id"), "player_follow")

    def test_follow_side_rejection_clears_pending_without_retry_or_failure(self):
        self.state["bridge_version"] = "0.13.0"
        attempted = self.tick()
        self.state["seq"] += 1
        self.state["side_command"] = {"id": attempted["command_id"], "action": "drink", "status": "failed"}
        self.assertEqual(self.tick(1005)["status"], "busy")
        self.assertEqual(len(self.bridge.sent), 1)
        summary = survival.memory_summary(self.memory)
        self.assertEqual(summary["pending"], {})
        self.assertEqual(summary["attempts"], 0)
        self.assertEqual(summary["recent_outcomes"][-1]["status"], "superseded")

    def watcher(self):
        with patch.object(run_agent, "load_roster_names", return_value=[]), \
                patch.object(run_agent, "load_roster_agents", return_value=[]), \
                patch.object(run_agent, "players_registry", None):
            return run_agent.EventWatcher(self.bridge)

    def test_need_warning_rearms_after_partial_recovery_and_repeats(self):
        watcher = self.watcher()
        self.npc["water"] = 892
        self.assertEqual(watcher._poll_needs(self.state, 10), ["DURST: Wasser nur noch 892."])
        self.assertEqual(watcher._poll_needs(self.state, 20), [])
        self.npc["water"] = 1007
        self.assertEqual(watcher._poll_needs(self.state, 30), [])
        self.npc["water"] = 890
        self.assertTrue(watcher._poll_needs(self.state, 80))
        self.assertEqual(watcher._poll_needs(self.state, 160), [])
        self.assertTrue(watcher._poll_needs(self.state, 201))
        self.npc["water"] = 260
        self.assertTrue(watcher._poll_needs(self.state, 250))

    def test_digesting_suppresses_only_matching_alert(self):
        watcher = self.watcher()
        self.npc.update(water=852, energy=790, stomach_volume=140)
        self.state["command"] = {"id": "sip", "action": "drink", "status": "done"}
        self.assertEqual(watcher._poll_needs(self.state, 0), ["HUNGER: Energie nur noch 790."])
        events = ["DURST: Wasser nur noch 852.", "HUNGER: Energie nur noch 790.", "CHAT von Test"]
        self.assertEqual(run_agent._pending_needs(events, self.state), events[1:])
        self.state["command"]["action"] = "eat"
        self.assertEqual(run_agent._pending_needs(events, self.state), [events[0], events[2]])
        self.npc["energy"] = 170
        self.assertEqual(run_agent._pending_needs(events, self.state), events)
        self.npc.update(energy=790, stomach_volume=0)
        self.assertTrue(watcher._poll_needs(self.state, 121))

    def test_br_still_has_one_shot_alert_until_recovered(self):
        watcher = self.watcher()
        self.npc.update(br_mode=1, water=510, energy=460, stomach_volume=130)
        self.state["command"].update(action="drink")
        self.assertEqual(len(watcher._poll_needs(self.state, 0)), 2)
        self.assertEqual(watcher._poll_needs(self.state, 300), [])
        self.npc.update(water=1200)
        watcher._poll_needs(self.state, 400)
        self.npc.update(water=700)
        self.assertEqual(watcher._poll_needs(self.state, 500), [])

    def test_digesting_remains_visible_briefly_after_next_travel_leg(self):
        watcher = self.watcher()
        self.npc.update(water=852, stomach_volume=140)
        self.state["command"] = {"id": "sip", "action": "drink", "status": "done"}
        self.assertEqual(watcher._poll_needs(self.state, 50), [])
        self.state["command"] = {"id": "leg", "action": "move_to", "status": "running"}
        self.assertEqual(watcher._poll_needs(self.state, 55), [])
        self.assertEqual(watcher._poll_needs(self.state, 66), ["DURST: Wasser nur noch 852."])

    def test_opening_a_can_alone_does_not_silence_hunger(self):
        watcher = self.watcher()
        self.npc.update(energy=580, stomach_volume=140)
        self.state["command"] = {"id": "can", "action": "eat", "status": "done",
                                 "detail": "Konserve geoeffnet - nochmal eat zum Verzehren"}
        self.assertEqual(watcher._poll_needs(self.state, 25), ["HUNGER: Energie nur noch 580."])


class TravelMeals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        spec = importlib.util.spec_from_file_location("travel_mcp", Path(__file__).with_name("dayz_mcp.py"))
        cls.mcp = importlib.util.module_from_spec(spec)
        argv = ["dayz_mcp.py", "--profile", tmp.name, "--outbox", os.path.join(tmp.name, "voice.jsonl")]
        with patch.object(sys, "argv", argv), patch.object(tactics, "LEARNED_FILE", ""), \
                patch.object(tactics, "DROP_LEDGER", ""):
            spec.loader.exec_module(cls.mcp)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.bridge = Bridge(self.path)
        self.bridge.state["npc"]["following"] = 0
        self.mcp.BRIDGE = self.bridge
        self.stop = threading.Event()

    def travel(self):
        self.mcp._travel_body(480, 100, self.stop)
        return [action for action, _ in self.bridge.sent]

    def test_consume_once_between_segments_and_keep_destination(self):
        self.assertEqual(self.travel(), ["move_to", "drink", "move_to", "move_to"])
        event = json.loads((self.path / "travel_event_offline.json").read_text(encoding="utf-8"))
        self.assertEqual((event["event"], event["x"], event["z"]), ("arrived", 480, 100))

    def test_travel_uses_food_without_any_side_trip(self):
        self.bridge.state["npc"].update(water=3100, energy=700)
        self.bridge.state["nearby"] = [{"kind": "item", "classname": "Pear", "distance": 1}]
        self.assertEqual(self.travel(), ["move_to", "eat", "move_to", "move_to"])

    def test_travel_portion_conditioned_on_completed_move_id(self):
        self.bridge.state["bridge_version"] = "0.13.0"
        self.assertEqual(self.travel(), ["move_to", "drink", "move_to", "move_to"])
        self.assertEqual(self.bridge.sent[1][1].get("expected_id"), "1")
        self.assertEqual(self.bridge.sent[2][1].get("expected_id"), "2")
        self.assertEqual(self.bridge.sent[3][1].get("expected_id"), "3")

    def test_short_final_leg_is_an_arrival_not_a_block(self):
        self.mcp._travel_body(278, 100, self.stop)
        self.assertEqual([x[0] for x in self.bridge.sent], ["move_to", "drink", "move_to"])
        event = json.loads((self.path / "travel_event_offline.json").read_text(encoding="utf-8"))
        self.assertEqual(event["event"], "arrived")

    def test_repeated_travel_and_confirmed_follow_do_not_restart(self):
        with patch.object(self.mcp, "_travel_thread", threading.current_thread()), \
                patch.object(self.mcp, "_travel_goal", (600, 100)), \
                patch.object(self.mcp, "_abort_travel") as abort:
            self.assertIn("bereits", self.mcp.travel_to(599, 100))
            self.bridge.state["npc"]["following"] = True
            self.bridge.state["command"]["detail"] = "folge Kamerad Igor"
            self.assertIn("bereits", self.mcp.follow("Igor"))
            abort.assert_not_called()
        self.assertEqual(self.bridge.sent, [])

    def test_busy_leg_is_never_replaced_on_timeout(self):
        with patch.object(self.bridge, "run", return_value={"status": "running", "id": "l1"}) as move, \
                patch.object(self.bridge, "wait_status", return_value={"status": "running", "id": "l1"}):
            self.travel()
            self.assertEqual(move.call_count, 1)
            self.assertTrue(self.stop.is_set())

    def test_server_rejects_portion_without_replacing_new_order(self):
        self.bridge.state["bridge_version"] = "0.13.0"

        def reject(cmd_id, **kwargs):
            self.bridge.state["command"] = {"id": "player_goto", "action": "move_to", "status": "running"}
            self.bridge.state["side_command"] = {"id": cmd_id, "status": "failed", "action": "drink"}
            return self.bridge.state["side_command"]

        with patch.object(self.bridge, "wait_status", side_effect=reject):
            self.assertEqual(self.travel(), ["move_to", "drink"])
        self.assertTrue(self.stop.is_set())
        self.assertEqual(self.bridge.state["command"]["id"], "player_goto")

    def test_no_br_meal(self):
        self.bridge.state["npc"].update(br_mode=1)
        self.assertEqual(self.travel(), ["move_to"] * 3)

    def test_mailbox_blocks_meal_and_next_leg(self):
        self.bridge.cmd_file.write_text("other", encoding="utf-8")
        self.assertEqual(self.travel(), ["move_to"])
        self.assertTrue(self.stop.is_set())

    def test_player_order_during_pause_prevents_new_move(self):
        def player_order(*args, **kwargs):
            self.bridge.state["command"] = {"id": "player_halt", "action": "stop", "status": "done"}
            return {"status": "interrupted"}

        with patch.object(self.bridge, "wait_status", side_effect=player_order):
            self.assertEqual(self.travel(), ["move_to", "drink"])
        self.assertTrue(self.stop.is_set())

    def test_travel_cancelled_during_meal_does_not_resume(self):
        def cancel(cmd_id, timeout, stop_event):
            stop_event.set()
            return {"status": "interrupted"}

        with patch.object(self.bridge, "wait_status", side_effect=cancel):
            self.assertEqual(self.travel(), ["move_to", "drink"])
        self.assertFalse((self.path / "travel_event_offline.json").exists())


if __name__ == "__main__":
    unittest.main()
