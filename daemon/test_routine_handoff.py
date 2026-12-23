"""Offline tests for local decisions, wakeups and the supply journal."""

import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import run_agent as runner


class Handoffs(unittest.TestCase):
    def setUp(self):
        self.state = {"npc": {"water": 1400, "energy": 1830, "pos_x": 112, "pos_z": 210}}
        self.step = {"status": "handoff", "needs_llm": True, "reason": "Keine Route bekannt."}
        self.handoff = runner._RoutineHandoff(40)

    def observe(self):
        self.handoff.observe(self.step, self.state)

    def test_identical_request_waits_even_when_idle_timer_expires(self):
        now = 100
        self.observe()
        self.assertTrue(self.handoff.due(now, 500))
        for delay in (60, 120, 240, 300, 300):
            self.handoff.note_sent(now)
            for _ in range(10):
                self.observe()
            self.assertFalse(self.handoff.due(now + delay - 1, now + 40))
            now += delay
            self.assertTrue(self.handoff.due(now, now + 1000))

    def test_default_and_configured_idle_intervals(self):
        for idle, expected in ((180, 180), (900, 300)):
            handoff = runner._RoutineHandoff(idle)
            self.assertFalse(handoff.due(10, 11))
            handoff.observe(self.step, self.state)
            handoff.note_sent(100)
            handoff.observe(self.step, self.state)
            self.assertFalse(handoff.due(99 + expected, 101))
            self.assertTrue(handoff.due(100 + expected, 999))

    def test_jitter_does_not_count_but_cumulative_movement_does(self):
        self.observe()
        self.handoff.note_sent(100)
        for delta in (1, 5, 9):
            self.state["npc"]["pos_x"] += delta
            self.observe()
            self.assertEqual(self.handoff.due(110, 150), delta == 9)

    def test_different_reason_or_real_success_unblocks_request(self):
        self.observe()
        self.handoff.note_sent(100)
        self.step["reason"] = "Inventar voll."
        self.observe()
        self.assertTrue(self.handoff.due(101, 190))
        self.handoff.note_sent(101)
        self.handoff.observe({"status": "busy", "learning": {"verified": False}}, self.state)
        self.assertFalse(self.handoff.pending)
        self.observe()
        self.assertFalse(self.handoff.due(104, 190))
        self.handoff.observe({"status": "started", "learning": {"verified": True}}, self.state)
        self.observe()
        self.assertTrue(self.handoff.due(105, 190))

    def test_new_danger_preempts_and_persistent_danger_keeps_base_interval(self):
        for danger in ({"water": 0}, {"energy": 530}, {"bleeding": 1}, {"heat_comfort": -.8}):
            with self.subTest(danger=danger), patch.dict(self.state["npc"]):
                self.handoff = runner._RoutineHandoff(60)
                self.observe()
                self.handoff.note_sent(100)
                self.state["npc"].update(danger)
                self.observe()
                self.assertTrue(self.handoff.due(102, 190))
                for now in (102, 162):
                    self.handoff.note_sent(now)
                    self.observe()
                    self.assertTrue(self.handoff.due(now + 60, now + 180))

    def test_player_input_and_critical_events_keep_priority_during_backoff(self):
        self.observe()
        self.handoff.note_sent(100)
        self.observe()
        self.assertFalse(self.handoff.due(110, 130))
        self.assertTrue(runner._is_player_priority("FUNK von Julia: Bleib hier.", ["Igor"]))
        self.assertTrue(runner._is_critical("GEFAHR: Infizierter nur noch 8 m entfernt."))
        self.state["nearby"] = [{"kind": "infected", "distance": 8}]
        self.observe()
        self.assertTrue(self.handoff.due(110, 130))


class OrdersAndJournal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bridge = SimpleNamespace(npc_id="offline", dir=tmp.name, survival_travel_active=False)
        self.watcher = runner.EventWatcher.__new__(runner.EventWatcher)
        self.watcher.bridge = self.bridge
        self.state = {"npc": {"pos_x": 600, "pos_z": 550}}
        self.watcher.still_last_warn = 0

    @patch.object(runner.time, "monotonic", return_value=1000)
    def test_protected_orders_disarm_stationary_and_ordinary_wakeups(self, clock):
        for action in ("stop", "follow", "travel"):
            self.bridge.survival_travel_active = action == "travel"
            self.state["npc"]["following"] = int(action == "follow")
            self.state["command"] = {"action": "stop" if action == "stop" else "drink", "status": "done"}
            self.watcher.still_anchor = (600, 550)
            self.watcher.still_since = 1
            self.assertTrue(runner._routine_order(self.bridge, self.state))
            self.assertEqual(self.watcher._poll_stillstand(self.state, self.state["npc"]), [])
            buffered = ["STILLSTAND: seit 160 Sekunden", "CHAT von Julia: Hallo"]
            self.assertEqual(runner.format_buffered(buffered, {}, 1000, self.watcher), buffered[1:])

    @patch.object(runner.time, "monotonic", return_value=1000)
    def test_unassigned_idle_survivor_still_wakes(self, clock):
        self.watcher.still_anchor = (600, 550)
        self.watcher.still_since = 1
        self.assertFalse(runner._routine_order(self.bridge, self.state))
        with patch.object(runner, "_squad_lines", return_value=[]):
            events = self.watcher._poll_stillstand(self.state, self.state["npc"])
        self.assertTrue(events[0].startswith("STILLSTAND:"))

    def test_journal_counts_only_safe_stock_and_reports_cargo_and_follow(self):
        self.state["npc"].update(cargo_free=0, cargo_total=24, following=1)
        self.state["inventory"] = [
            {"classname": "WaterBottle", "kind": "drink", "quantity": 120, "liquid_safe": 1},
            {"classname": "Canteen", "kind": "drink", "quantity": 810, "liquid_safe": 0},
            {"classname": "Apple", "kind": "food", "quantity": 80, "food_safe": 1},
            {"classname": "Pear", "kind": "food", "quantity": 60, "food_safe": 0},
        ]
        line = runner._supply_reading(self.state)
        for field in ("[VERSORGUNG]", "cargo_free=0", "cargo_total=24", "following=1",
                      "drink_ml=120", "food=80", "ready_food=80"):
            self.assertIn(field, line)

    def test_share_confirmation_includes_recipient(self):
        journal = Mock()
        runner._log_supply_outcome(journal, {"action": "share_supply", "verified": True,
                                            "target": "Apple", "evidence": "Apple an Igor übergeben"})
        journal.log.assert_called_once_with("[VERSORGUNG] share_supply Apple bestätigt=True Apple an Igor übergeben")


if __name__ == "__main__":
    unittest.main()
