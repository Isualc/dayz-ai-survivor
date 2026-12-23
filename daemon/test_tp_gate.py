"""tp-Absicherung (Folgeauftrag 08.11.): Anfragender wird an die Mod durchgereicht.

Die eigentliche Prüfung gegen admins.txt macht die Mod (IsuBridge.CmdTeleportPlayer);
hier laufen nur die zwei Daemon-Helfer: Absender aus dem Chat-Ereignis lesen und das
Bridge-Ergebnis in done / denied / retry übersetzen. "denied" gilt für "nicht freigegeben"
(Admin-Liste) und "nicht eindeutig" (mehrere Spieler mit demselben Namen, Runde 4 vom 08.11.).

Start: python -m unittest test_tp_gate -v   (im Ordner daemon)
"""
import unittest

import run_agent


class ChatEventSender(unittest.TestCase):
    def test_plain_chat(self):
        self.assertEqual(run_agent._chat_event_sender('CHAT von Rookie: "tp"'), "Rookie")

    def test_with_age_note(self):
        self.assertEqual(run_agent._chat_event_sender('CHAT von Rookie: (vor 12 s) "tp"'), "Rookie")

    def test_addressed_to_other(self):
        ev = 'CHAT von Rookie an Viktor (erwähnt dich nur): "tp"'
        self.assertEqual(run_agent._chat_event_sender(ev), "Rookie")

    def test_name_with_space(self):
        self.assertEqual(run_agent._chat_event_sender('CHAT von Hans Wurst: "tp"'), "Hans Wurst")

    def test_not_a_chat_event(self):
        self.assertEqual(run_agent._chat_event_sender("DU BIST GESTORBEN."), "")
        self.assertEqual(run_agent._chat_event_sender('FUNK von Rookie: "tp"'), "")

    def test_garbled(self):
        self.assertEqual(run_agent._chat_event_sender("CHAT von "), "")
        self.assertEqual(run_agent._chat_event_sender(""), "")


class TpOutcome(unittest.TestCase):
    def test_done(self):
        self.assertEqual(run_agent._tp_outcome({"status": "done", "detail": "Rookie -> npc"}), "done")

    def test_denied_by_mod(self):
        r = {"status": "failed", "detail": "Teleport nicht freigegeben (admins.txt): Gast"}
        self.assertEqual(run_agent._tp_outcome(r), "denied")

    def test_ambiguous_name_is_denied(self):
        # Mehrere Spieler heißen gleich (z. B. ein Gast mit dem Namen des Hosts): die Mod teleportiert
        # niemanden. Wiederholen ändert am Namensvetter nichts, also verwirft der Runner die Anfrage.
        r = {"status": "failed", "detail": "Teleport abgelehnt, Name nicht eindeutig: Isualc"}
        self.assertEqual(run_agent._tp_outcome(r), "denied")

    def test_no_allowed_player_online_is_retry(self):
        # Automatik ohne Namen: kein Admin online, die Mod loggt nichts und der Runner probiert es später wieder
        r = {"status": "failed", "detail": "kein freigegebener Spieler verbunden (admins.txt)"}
        self.assertEqual(run_agent._tp_outcome(r), "retry")

    def test_no_player_at_all_is_retry(self):
        r = {"status": "failed", "detail": "kein verbundener Spieler gefunden (filter: )"}
        self.assertEqual(run_agent._tp_outcome(r), "retry")

    def test_running_or_empty_is_retry(self):
        self.assertEqual(run_agent._tp_outcome({"status": "running"}), "retry")
        self.assertEqual(run_agent._tp_outcome({}), "retry")
        self.assertEqual(run_agent._tp_outcome({"status": "failed", "detail": None}), "retry")


if __name__ == "__main__":
    unittest.main()
