"""Exploration must yield to explicit orders, including during route planning."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import foraging
import tactics


class FakeBridge:
    npc_id = "scout"

    def __init__(self, path):
        self.dir = path
        self.cmd_file = path / "commands_scout.json"
        self.state = {"npc": {"alive": 1, "pos_x": 100, "pos_z": 100},
                      "command": {"id": "spawn", "action": "spawn", "status": "done"},
                      "nearby": [], "inventory": []}
        self.calls = []

    def read_state(self):
        return self.state

    def run(self, action, **kwargs):
        self.calls.append(action)
        cmd = {"id": f"tool{len(self.calls)}", "action": action, "status": "done"}
        self.state["command"] = cmd
        if action == "pickup":
            self.state["nearby"].pop(0)
        return cmd

    def halt(self, *args):
        self.state["command"] = {"id": "player_halt", "action": "stop", "status": "done"}


class ExploreOrders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bridge = FakeBridge(Path(tmp.name))
        ledger = patch.object(tactics, "DROP_LEDGER", str(Path(tmp.name) / "drops.json"))
        ledger.start()
        self.addCleanup(ledger.stop)

    def explore(self):
        return tactics.explore_step(self.bridge, log=lambda _: None)

    def test_explicit_halt_and_running_commands_are_not_replaced(self):
        for cmd in ({"id": "player_halt", "action": "stop", "status": "done"},
                    {"id": "player_goto", "action": "move_to", "status": "running"},
                    {"id": "other", "action": "pickup", "status": "running"}):
            with self.subTest(cmd=cmd), patch.object(foraging, "suggest", side_effect=AssertionError):
                self.bridge.state["command"] = cmd
                self.explore()
                self.assertEqual(self.bridge.calls, [])

    def test_follow_vehicle_and_unconscious_prevent_exploration(self):
        for flag in ("following", "in_vehicle", "unconscious"):
            with self.subTest(flag=flag), patch.dict(self.bridge.state["npc"], {flag: 1}):
                self.explore()
                self.assertEqual(self.bridge.calls, [])

    def test_pending_mailbox_and_live_travel_lease_block_movement(self):
        self.bridge.cmd_file.write_text("{}", encoding="utf-8")
        self.explore()
        self.bridge.cmd_file.unlink()
        (self.bridge.dir / "travel_active_scout.json").write_text(
            json.dumps({"pid": os.getpid()}), encoding="utf-8")
        self.assertIn("Fernreise", self.explore())
        self.assertEqual(self.bridge.calls, [])

    def test_new_order_during_route_indexing_prevents_dispatch(self):
        def reassign(*args, **kwargs):
            self.bridge.state["command"] = {"action": "move_to", "id": "player_goto", "status": "done"}
            return {"x": 180, "z": 130}

        with patch.object(foraging, "suggest", side_effect=reassign):
            self.assertIn("Vorrang", self.explore())
        self.assertEqual(self.bridge.calls, [])

    def test_halt_after_move_prevents_automatic_loot(self):
        def move(*args, **kwargs):
            self.bridge.halt()
            return {"id": "move", "status": "done"}

        with patch.object(self.bridge, "run", side_effect=move), \
                patch.object(tactics, "loot_area", side_effect=AssertionError):
            self.assertIn("Halt", self.explore())

    def test_player_order_between_pickups_survives(self):
        self.bridge.state["nearby"] = [{"kind": "item", "classname": name, "distance": 1}
                                       for name in ("Apple", "Pear")]
        with patch.object(tactics.time, "sleep", side_effect=self.bridge.halt):
            text = self.explore()
        self.assertEqual(self.bridge.calls, ["move_to", "pickup"])
        self.assertIn("Halt", text)
        self.assertIn("Apple", text)

    def test_completed_non_stop_order_allows_new_search_and_multiple_pickups(self):
        self.bridge.state["command"] = {"action": "move_to", "id": "player_goto", "status": "done"}
        self.bridge.state["nearby"] = [{"kind": "item", "classname": name, "distance": 1}
                                       for name in ("Apple", "Pear")]
        with patch.object(tactics.time, "sleep"):
            self.assertIn("Apple, Pear", self.explore())
        self.assertEqual(self.bridge.calls, ["move_to", "pickup", "pickup"])

    def test_mcp_keeps_travel_even_before_lease_is_written(self):
        # Import with a private profile. dayz_mcp binds the CLI arguments
        # and the tactics paths at import time.
        spec = importlib.util.spec_from_file_location("explore_mcp", Path(__file__).with_name("dayz_mcp.py"))
        mcp = importlib.util.module_from_spec(spec)
        argv = ["dayz_mcp.py", "--profile", str(self.bridge.dir),
                "--outbox", str(self.bridge.dir / "voice.jsonl")]
        with patch.object(sys, "argv", argv), patch.object(tactics, "LEARNED_FILE", ""), \
                patch.object(tactics, "DROP_LEDGER", ""):
            spec.loader.exec_module(mcp)
        mcp.BRIDGE = self.bridge
        mcp._travel_goal = (1200, 1300)
        with patch.object(mcp, "_abort_travel", side_effect=AssertionError):
            self.assertIn("Fernreise", mcp.explore_step())
        self.assertEqual(self.bridge.calls, [])


if __name__ == "__main__":
    unittest.main()
