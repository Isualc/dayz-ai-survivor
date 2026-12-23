"""Sensor, wake-up and speech regression tests using the Birgit scenario."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import bridge
import camp
import run_agent
from test_survival import ground, state


def observe(*objects):
    s = state(name="Birgit")
    s["nearby"] = list(objects)
    return s


def tent(status, **extra):
    return ground("LargeTent", "tent", 2, tent_state=status, **extra)


COLD = ground("Fireplace", "fire", 4)
FLAMES = ground("Fireplace", "fire_burning", 4)


class CampTests(unittest.TestCase):
    def test_birgit_cannot_assume_depot_or_fire_from_old_snapshot(self):
        old = observe(ground("LargeTent", cargo=2), COLD)
        text, _ = bridge.format_observation(old)
        self.assertIn("Aufbau und Eingang unbekannt", text)
        self.assertNotIn("enthaelt 2", text)
        self.assertIn("brennt nicht", text)
        for claim in ("Zelt steht noch", "Lager steht noch, ich schau nach den Vorräten.",
                      "Zelt offen, kein Feuer.", "Das Zelt ist leer", "Zelt ist offen", "Ich sehe ein Lagerfeuer"):
            self.assertTrue(camp.check(old, camp.claims(claim)), claim)

    def test_compact_scan_can_explain_packed_tent_outside_eight_rows(self):
        s = observe(*[ground("Crow", "animal", 1) for _ in range(9)], tent("packed"))
        text, _ = bridge.format_observation(s, compact=True)
        self.assertIn("verpackt am Boden", text)
        self.assertIn("Kein brennendes Feuer bestätigt", text)
        self.assertNotIn("Zelt steht", text)

    def test_closed_tent_does_not_confirm_access_or_content(self):
        s = observe(tent("closed", cargo=0))
        self.assertIn("geschlossen", camp.report(s))
        self.assertFalse(camp.check(s, camp.claims("Das Zelt steht.")))
        for text in ("Das Zelt ist offen.", "Das Zelt ist leer."):
            self.assertTrue(camp.check(s, camp.claims(text)))

    def test_open_tent_needs_separate_cargo_confirmation(self):
        for count, checked in ((0, 0), (0, 1), (2, 1)):
            s = observe(tent("open", cargo=count, cargo_checked=checked))
            self.assertFalse(camp.check(s, camp.claims("Zelt ist offen.")))
            self.assertEqual(bool(camp.check(s, camp.claims("Zelt ist leer."))), bool(count or not checked))
            self.assertEqual("Stauraum geprüft" in camp.report(s), bool(checked))

    def test_reject_stale_hearsay_and_other_places(self):
        s = observe(FLAMES, tent("open"))
        claims = camp.claims("Das Lagerfeuer brennt. Das Zelt steht offen.")
        self.assertEqual(claims, {"open", "pitched", "burning"})
        self.assertFalse(camp.check(s, claims, (1000, 1000)))
        self.assertTrue(camp.check(s, claims, (500, 500)))
        self.assertTrue(camp.check(None, claims))
        s["npc"]["alive"] = False
        self.assertTrue(camp.check(s, claims))
        with tempfile.TemporaryDirectory() as d:
            b = bridge.Bridge(d, "test")
            path = Path(b.state_file)
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(json.dumps(s), encoding="utf-8")
            self.assertEqual(b.recent_state(), s)
            os.utime(path, (time.time()-30, time.time()-30))
            self.assertIsNone(b.recent_state())

    def test_questions_plans_and_memory_pass(self):
        for text in ("Brennt das Feuer?", "Zelt steht, oder?", "Das Zelt ist nicht offen.", "Ich stelle das Zelt auf.",
                     "Ich werde das Lagerfeuer anzünden.", "Gestern saß ich am Feuer.",
                     "Ich prüfe, ob das Zelt steht.", "Ich sehe kein Lagerfeuer.", "Der Eingang ist offen."):
            self.assertFalse(camp.claims(text), text)

    def test_wakeup_uses_only_current_nearby_objects(self):
        s = observe(tent("packed"))
        self.assertIn("verpackt", camp.wake_hint(s, (1000, 1000), "Routine"))
        self.assertIn("Kein Zelt bestätigt", camp.wake_hint(observe(), (1000, 1000), "Zelt steht"))
        self.assertFalse(camp.wake_hint(observe(), (3000, 1000), "Routine"))
        self.assertIn("verpackt", camp.wake_hint(s, None, "Routine"))
        self.assertIn("Umgebung", camp.wake_hint(s, (3000, 1000), "Routine"))

    def test_wake_only_for_flames_with_companion(self):
        watcher = Mock(campfire_next=0, infected_warned=False, predator_warned=False,
                       cluster_warned=False, roster_names=["Viktor"])
        mate = ground("Hiker", "ai", name="Viktor")
        with patch.object(run_agent, "AGENT_BR", 0):
            for e in (COLD, ground("Fireplace"), tent("packed")):
                self.assertEqual(run_agent.EventWatcher._poll_campfire(watcher, observe(mate, e), "Birgit"), [])
            self.assertTrue(run_agent.EventWatcher._poll_campfire(watcher, observe(mate, FLAMES), "Birgit"))

    def test_no_default_camp_in_free_survival(self):
        with patch.object(run_agent, "AGENT_FREE", 1):
            self.assertFalse(run_agent.camp_sentence())


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        spec = importlib.util.spec_from_file_location("camp_test_mcp", Path(__file__).with_name("dayz_mcp.py"))
        cls.mcp = importlib.util.module_from_spec(spec)
        with patch.object(sys, "argv", ["dayz_mcp.py", "--profile", tmp.name, "--agent-name", "Birgit",
                                        "--camp", "1000", "1000", "--outbox", str(Path(tmp.name)/"test.jsonl")]):
            spec.loader.exec_module(cls.mcp)

    def test_no_unconfirmed_chat_voice_intent_or_tent_loot(self):
        m = self.mcp
        b = Mock()
        b.recent_state.return_value = observe(tent("packed"), COLD)
        with patch.object(m, "BRIDGE", b), patch.object(m, "_outbox") as voice, patch.object(m, "_abort_travel") as stop:
            self.assertIn("Nicht gesendet", m.say(text="Am Lager steht ein Zelt."))
            self.assertIn("Nicht gesendet", m.say_voice(text="Ich bin am Lagerfeuer."))
            self.assertIn("Nicht gesendet", m.intent("Zelt steht offen."))
            self.assertIn("Inhalt nicht geprüft", m.loot_container("LargeTent"))
            b.run.assert_not_called()
            voice.assert_not_called()
            stop.assert_not_called()

    def test_valid_claim_can_be_sent(self):
        m = self.mcp
        b = Mock()
        b.recent_state.return_value = observe(tent("open"), FLAMES)
        b.run.return_value = {"status": "done"}
        with patch.object(m, "BRIDGE", b), patch.object(m, "_discord_active", return_value=False):
            m.say("Am Lager brennt ein Feuer.")
            b.run.assert_called_once()

    def test_outside_map_never_interrupts_current_trip(self):
        m = self.mcp
        b = Mock()
        b.read_state.return_value = dict(observe(), world={"map_id": "nasdara", "size_m": 16384})
        with patch.object(m, "BRIDGE", b), patch.object(m, "_abort_travel") as stop:
            self.assertIn("außerhalb", m.move_to(9655, -65))
            self.assertIn("außerhalb", m.travel_to(16384, 100))
            stop.assert_not_called()
            b.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
