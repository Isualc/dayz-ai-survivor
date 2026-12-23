"""Offline tests of the common runner -> MCP navigation contract. No server."""

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import bridge
import navigation
import run_agent as runner
import tactics


def snapshot(name="nasdara", x=8799, z=1971, **fields):
    return {"world": {"map_id": name}, "npc": {"alive": True, "spawned": True,
            "pos_x": x, "pos_z": z, **fields}, "inventory": [], "nearby": []}


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.profile = self.root / "profiles"
        self.camp = self.profile / "IsuSurvivor" / "camp.txt"
        self.camp.parent.mkdir(parents=True)
        self.camp.write_text("9099\n2371\n", encoding="utf-8")
        self.enterContext(patch.multiple(runner, AGENT_HOME=str(self.root), CAMP_POS=(9654, 279),
                                         ROUND_MAP=None, AGENT_BR=0, AGENT_FREE=0))
        self.enterContext(patch.object(tactics, "LEARNED_FILE", ""))
        self.enterContext(patch.object(tactics, "DROP_LEDGER", ""))

    def config(self, mode="coop", state=None, fixed=False):
        runner.AGENT_FREE, runner.AGENT_BR = mode == "free", mode == "br"
        path = runner.build_mcp_config(str(self.profile), "offline", "", state=state or snapshot(),
                                       mission_rally=fixed)
        return json.loads(Path(path).read_text(encoding="utf-8"))["mcpServers"]["dayz"]["args"]

    def server(self, mode="coop"):
        argv = self.config(mode)
        spec = importlib.util.spec_from_file_location("navigation_test_mcp", argv[0])
        m = importlib.util.module_from_spec(spec)
        with patch.object(sys, "argv", argv):
            spec.loader.exec_module(m)
        self.enterContext(patch.object(m.BRIDGE, "read_state", return_value=snapshot()))
        self.enterContext(patch.object(m.BRIDGE, "has_recent_state", return_value=True))
        self.enterContext(patch.object(m.BRIDGE, "run", return_value={"status": "done"}))
        self.enterContext(patch.object(m, "_abort_travel"))
        self.enterContext(patch.object(m, "_chat_names", return_value=set()))
        self.enterContext(patch.object(m, "_squad_now", return_value=""))
        return m

    def test_round_identity_distinguishes_runner_and_world_restarts(self):
        first = navigation.round_id("livonia", "world-a")
        second = navigation.round_id("enoch", "world-a")
        self.assertNotEqual(first, second)
        self.assertEqual(first[:8], second[:8])
        self.assertNotEqual(first[:8], navigation.round_id("enoch", "world-b")[:8])
        self.assertNotEqual(first[:8], navigation.round_id("sakhal", "world-a")[:8])

    def test_map_and_axes_reach_briefing_mcp_and_observe_on_all_maps(self):
        for name, title in (("ChernarusPlus", "Chernarus"), ("Enoch", "Livonia"),
                            ("Sakhal", "Sakhal"), ("Nasdara", "Nasdara")):
            with self.subTest(name=name):
                state = snapshot(name)
                argv = self.config(state=state)
                brief = runner.map_briefing()
                self.assertIn(title, brief)
                self.assertIn(argv[argv.index("--round-id") + 1], brief)
                self.assertEqual(argv[argv.index("--map-id") + 1], name.lower())
                self.assertIn(navigation.AXES, brief)
                self.assertIn(navigation.AXES, bridge.format_observation(state)[0])
                self.assertIn("x9099 z2371", brief)
                self.assertIn("500 m NO", runner.ROUND_MAP.hint(state))

    def test_free_br_and_live_br_flag_do_not_publish_any_camp(self):
        self.config()  # prior co-op coordinates are private in other modes
        for mode, flag in (("free", False), ("br", False), ("coop", True)):
            with self.subTest(mode=mode), patch.object(Path, "read_text", wraps=Path.read_text) as read:
                # Check that a hidden camp is never even read.
                read.side_effect = AssertionError
                nav = navigation.RoundMap(self.profile, "enoch", mode, "test", (20, 40))
                self.assertIsNone(nav.current(snapshot("enoch", br_mode=flag)))
            argv = self.config(mode, snapshot(br_mode=flag))
            self.assertNotIn("--camp", argv)
            self.assertNotIn("--retired-camp", argv)
            self.assertFalse(runner.camp_sentence())
            self.assertNotIn("x9099", runner.map_briefing())
            self.assertNotIn("x9654", runner.map_briefing())

    def test_explicit_mission_rally_has_priority_over_camp(self):
        argv = self.config(fixed=True)
        self.assertIn("--mission-rally", argv)
        self.assertEqual(runner.ROUND_MAP.current(), (9654, 279))
        self.assertNotIn("x9099", runner.map_briefing())

    def test_relocation_retains_last_valid_point_during_menu_write(self):
        m = self.server()
        self.assertIn("500 m NO", m._observe_text())
        for bad in ("12000\n", "nan\n100", "16384\n101"):
            self.camp.write_text(bad, encoding="utf-8")
            self.assertEqual(m.ROUND_MAP.current(), (9099, 2371))
        self.camp.write_text("8800\n9000\n", encoding="utf-8")
        self.assertIn("x=8800 z=9000", m._observe_text())
        self.assertIn("x=8800 z=9000", m.travel_to(9099, 2371))
        self.assertIn("Historisch", m.move_to(9099, 2371))
        m._abort_travel.assert_not_called()
        m.BRIDGE.run.assert_not_called()

    def test_previous_coop_point_is_historical_even_after_runner_restart(self):
        self.config()
        self.camp.write_text("8800\n9000\n", encoding="utf-8")
        m = self.server()
        self.assertIn("Historisch", m.travel_to(9099, 2371))
        self.assertIn("Historisch", m.travel_to(9654, 279))
        self.assertIn("Angekommen", m.move_to(8800, 9000))

    def test_historical_free_target_requires_current_player_confirmation(self):
        note = self.root / "CLAUDE.md"
        note.write_text("Lager x=9654 z=279\nAnderer Ort x=1111 z=2222", encoding="utf-8")
        extra = self.root / "memory" / "last.md"
        extra.parent.mkdir()
        extra.write_text("Treffpunkt 11295/12159", encoding="utf-8")
        before = note.read_bytes(), extra.read_bytes()
        m = self.server("free")
        self.assertEqual(m.ROUND_MAP.history, {(9654, 279), (11295, 12159)})
        with patch.object(m.threading, "Thread") as thread:
            for fn in (m.move_to, m.travel_to):
                response = fn(9657.7, 279.2)
                self.assertIn("Historisch", response)
                self.assertNotIn("9099", response)
                self.assertNotIn("9654", response)
            m._abort_travel.assert_not_called()
            thread.assert_not_called()
            self.assertIn("Reise gestartet", m.travel_to(9654, 279, source="player"))
            thread.return_value.start.assert_called_once()
        self.assertEqual((note.read_bytes(), extra.read_bytes()), before)

    def test_wrong_north_rejected_before_interrupting_and_short_route_measured(self):
        m = self.server("free")
        for fn in (m.move_to, m.travel_to):
            self.assertIn("200 m Richtung S", fn(8799, 1771, direction="Norden"))
            self.assertIn("außerhalb", fn(-1, 2000, source="player"))
        m._abort_travel.assert_not_called()
        m.BRIDGE.run.assert_not_called()
        self.assertIn("200 m Richtung N", m.move_to(8799, 2171, direction="N"))
        m.BRIDGE.run.assert_called_once_with("move_to", x=8799, z=2171, timeout=50, interruptible=True)

    def test_only_live_pitched_tent_confirms_historical_location(self):
        m = self.server("free")
        point = 8799, 2000
        m.ROUND_MAP.history.add(point)
        tent = dict(kind="tent", tent_state="packed", x=8799, z=2000)
        m.BRIDGE.read_state.return_value["nearby"] = [tent]
        self.assertIn("Historisch", m.move_to(*point))
        m.BRIDGE.run.assert_not_called()
        tent["tent_state"] = "open"
        self.assertIn("29 m Richtung N", m.move_to(*point))

    def test_missing_and_stale_positions_never_start_or_replace_a_trip(self):
        m = self.server()
        m.BRIDGE.has_recent_state.return_value = False
        self.assertIn("veraltet", m.travel_to(100, 200))
        m.BRIDGE.has_recent_state.return_value = True
        m.BRIDGE.read_state.return_value = snapshot(x=None)
        self.assertIn("Keine aktuelle Position", m.move_to(100, 200))
        m.BRIDGE.read_state.return_value = snapshot()
        self.assertIn("keine Reise", m.travel_to(8800, 1971))
        m._abort_travel.assert_not_called()
        m.BRIDGE.run.assert_not_called()

    def test_live_map_change_or_br_prevents_stale_observation(self):
        m = self.server()
        m.BRIDGE.read_state.return_value = snapshot("sakhal")
        self.assertNotIn("Treffpunkt", m._observe_text(squad=False))
        self.assertIn("Historisch", m.move_to(9099, 2371))
        m.BRIDGE.read_state.return_value = snapshot(br_mode=True)
        self.assertNotIn("Treffpunkt", m._observe_text())
        m._squad_now.assert_not_called()


if __name__ == "__main__":
    unittest.main()
