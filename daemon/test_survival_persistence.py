"""Offline inventory roundtrips through the launcher's real command serializer."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from bridge import Bridge
import run_agent


class OfflineBridge(Bridge):
    """Consume only our temporary mailbox. No server, CLI or model calls."""

    def __init__(self, folder):
        super().__init__(folder, "test")
        self.npc = {}
        self.calls = []
        self.replies = {}

    def read_state(self):
        return {"npc": self.npc, "bridge_version": "0.12.0"}

    def wait_status(self, cmd_id, **kwargs):
        path = Path(self.cmd_file)
        cmd, = json.loads(path.read_text(encoding="utf-8"))["commands"]
        path.unlink()
        if cmd["id"] != cmd_id:
            raise AssertionError("Wrong mailbox command")
        self.calls.append(cmd)
        action = cmd["action"]
        if action == "adopt_nearest":
            return {"status": "failed"}
        if action == "spawn":
            self.npc = {"spawned": True, "alive": True, "in_hands": "Apple"}
        if self.replies.get(action):
            return self.replies[action].pop(0)
        return {"status": "done"}

    def commands(self, action):
        return [cmd for cmd in self.calls if cmd["action"] == action]


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent))
        self.file = Path(folder, "last_inventory.json")
        self.enterContext(patch.object(run_agent, "SNAPSHOT_FILE", str(self.file)))
        for field in ("LAST_RESTORE_LOST", "LAST_RESTORE_GROUND"):
            self.enterContext(patch.object(run_agent, field, []))
        self.bridge = OfflineBridge(folder)
        self.journal = Mock()

    def save(self, *items, **vitals):
        run_agent.save_inventory_snapshot({"npc": {"alive": True, **vitals}, "inventory": list(items)})
        return run_agent.load_inventory_snapshot()

    def test_restart_roundtrips_depleted_vitals_and_distinct_bottles(self):
        bottle = {"classname": "WaterBottle", "kind": "drink"}
        self.save({**bottle, "quantity": 0, "health": 55, "liquid_type": 0, "liquid_safe": False},
                  {**bottle, "quantity": 121.5, "health": 32, "liquid_type": 512, "agents": 4,
                   "liquid_safe": False, "temperature": -8.5, "frozen": True},
                  water=0, energy=37.75)
        self.assertTrue(run_agent.ensure_body(self.bridge, self.journal))
        empty, partial = [cmd["restored_item"] for cmd in self.bridge.commands("give_item")]
        self.assertEqual((empty["classname"], partial["classname"]), ("WaterBottle", "WaterBottle"))
        self.assertEqual((empty["quantity"], empty["liquid_type"]), (0, 0))
        self.assertEqual((partial["quantity"], partial["health"], partial["liquid_type"]), (121.5, 32, 512))
        self.assertEqual((partial["agents"], partial["temperature"], partial["frozen"]), (4, -8.5, True))
        self.assertIs(partial["liquid_safe"], False)
        vitals, = self.bridge.commands("restore_vitals")
        self.assertEqual((vitals["x"], vitals["z"]), (0, 37.75))
        self.assertEqual(self.bridge.calls[-1], vitals)

    def test_retry_and_ground_fallback_retain_exact_food_state(self):
        snapshot = self.save({"classname": "Apple", "kind": "food", "quantity": 7.5,
                              "food_stage": 6, "food_safe": False, "health": 0, "agents": 0},
                             {"classname": "Apple", "kind": "food", "quantity": 21,
                              "food_stage": 2, "food_safe": True, "health": 45})
        self.bridge.replies["give_item"] = [{"status": "failed"}, {"status": "done"},
                                            {"status": "done", "detail": "am Boden: Apple"}]
        self.bridge.npc["in_hands"] = "Apple"
        run_agent.restore_inventory(self.bridge, self.journal, snapshot)
        first, second, retry = [cmd["restored_item"] for cmd in self.bridge.commands("give_item")]
        self.assertEqual(first, retry)
        self.assertEqual(retry["classname"], "Apple")
        self.assertEqual((retry["quantity"], retry["health"], retry["food_stage"]), (7.5, 0, 6))
        self.assertIs(retry["food_safe"], False)
        self.assertEqual((second["food_stage"], second["quantity"]), (2, 21))
        self.assertEqual(run_agent.LAST_RESTORE_GROUND, ["Apple"])

    def test_sealed_can_and_open_food_survive_without_refill(self):
        self.save({"classname": "BakedBeansCan", "kind": "food", "quantity": 0, "is_sealed": True},
                  {"classname": "BakedBeansCan_Opened", "kind": "food", "quantity": 9.5, "is_sealed": False},
                  {"classname": "Map", "kind": "other", "quantity": 1})
        run_agent.ensure_body(self.bridge, self.journal)
        sealed, opened, other = self.bridge.commands("give_item")
        self.assertEqual(sealed["restored_item"]["quantity"], 0)
        self.assertIs(sealed["restored_item"]["is_sealed"], True)
        self.assertEqual(opened["text"], "BakedBeansCan_Opened")
        self.assertEqual(opened["restored_item"]["quantity"], 9.5)
        self.assertNotIn("restored_item", other)

    def test_legacy_and_partial_snapshots_preserve_defaults_for_unknown_values(self):
        self.file.write_text('["Apple"]', encoding="utf-8")
        self.assertEqual(run_agent.load_inventory_snapshot(), {"items": ["Apple"]})
        self.file.write_text(json.dumps({"items": ["Apple", {"classname": "Canteen", "kind": "drink"}]}),
                             encoding="utf-8")
        run_agent.ensure_body(self.bridge, self.journal)
        self.assertFalse(self.bridge.commands("restore_vitals"))
        self.assertEqual([cmd["text"] for cmd in self.bridge.commands("give_item")], ["Apple", "Canteen"])
        self.assertFalse(any("restored_item" in cmd for cmd in self.bridge.calls))
        snapshot = self.save({"classname": "SodaCan_Spite", "kind": "drink", "quantity": 9},
                             water=float("nan"), energy=1099)
        self.assertEqual(snapshot["vitals"], {"energy": 1099})
        self.assertEqual(snapshot["items"][0]["agents"], -1)
        run_agent._restore_vitals(self.bridge, self.journal, snapshot)
        cmd, = self.bridge.commands("restore_vitals")
        self.assertEqual((cmd["x"], cmd["z"]), (-1, 1099))

    def test_last_item_consumed_does_not_reappear_and_dead_or_incomplete_state_is_ignored(self):
        self.save({"classname": "Apple", "kind": "food", "quantity": 3}, water=13)
        snapshot = self.save(water=10, energy=0)
        self.assertEqual(snapshot["items"], [])
        self.assertEqual(snapshot["vitals"], {"water": 10, "energy": 0})
        run_agent.save_inventory_snapshot({"npc": {"alive": False, "water": 0}, "inventory": []})
        run_agent.save_inventory_snapshot({"npc": {"alive": True, "water": 300}})
        self.assertEqual(run_agent.load_inventory_snapshot(), snapshot)

    def test_respawn_keeps_inventory_but_uses_new_life_vitals(self):
        self.save({"classname": "Apple", "kind": "food", "quantity": 3}, water=0, energy=0)
        run_agent.ensure_body(self.bridge, self.journal, restore_vitals=False)
        self.assertEqual(len(self.bridge.commands("give_item")), 1)
        self.assertFalse(self.bridge.commands("restore_vitals"))

    def test_fresh_loadout_no_restore_and_existing_body_do_not_receive_snapshot(self):
        self.save({"classname": "Apple", "kind": "food", "quantity": 3}, water=0, energy=0)
        for options in ({"fresh": True, "loadout_default": "Fresh"}, {"restore": False}, {}):
            with self.subTest(options=options):
                bridge = OfflineBridge(str(self.file.parent))
                if not options:
                    bridge.npc = {"spawned": True, "alive": True}
                run_agent.ensure_body(bridge, self.journal, **options)
                self.assertFalse(bridge.commands("give_item"))
                self.assertFalse(bridge.commands("restore_vitals"))

    def test_server_restores_after_both_creation_paths_and_checks_safety(self):
        directory = Path(__file__).resolve().parents[1] / "mod/IsuSurvivor/scripts/5_Mission/IsuSurvivor"
        source = (directory / "isubridge.c").read_text(encoding="utf-8")
        protocol = (directory / "IsuProtocol.c").read_text(encoding="utf-8")
        self.assertIn("ref IsuItemInfo restored_item;", protocol)
        self.assertIn("info.agents = foodInfo.GetAgents();", source)
        self.assertIn('case "restore_vitals":', source)
        self.assertIn("m_Npc.GetStatWater().Set(cmd.x)", source)
        self.assertIn("m_Npc.GetStatEnergy().Set(cmd.z)", source)
        provision = source.split("private bool RestoreProvision(", 1)[1].split("private void CmdGiveItem(", 1)[0]
        self.assertIn('if (!saved || saved.classname == "")\n\t\t\treturn true;', provision)
        self.assertLess(provision.index('saved.classname != created.GetType()'), provision.index("SetQuantity("))
        for token in ("ChangeFoodStage", "SetLiquidType", "SetQuantity(saved.quantity, false)",
                      "SetHealth", "SetTemperatureDirect", "SetFrozen", "IsSafeFood", "IsSafeDrink"):
            self.assertIn(token, provision)
        self.assertGreater(provision.index("TransferAgents"), provision.index("SetQuantity("))
        give = source.split("private void CmdGiveItem(", 1)[1].split("private void CmdGiveWear(", 1)[0]
        self.assertGreater(give.index("RestoreProvision(created, cmd.restored_item)"), give.index("CreateObjectEx"))
        self.assertNotIn("restore_vitals", (Path(__file__).parent / "dayz_mcp.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
