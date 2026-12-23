"""Offline regressions for native dispatch, billing, Fable 5.1 and observation."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import bridge
import run_agent


class RunnerIntegrationTests(unittest.TestCase):
    def test_native_spawn_never_uses_claude(self):
        with tempfile.TemporaryDirectory() as folder:
            persona = Path(folder) / "persona.md"
            persona.write_text("Survivor {NAME}", encoding="utf-8")
            with patch.object(run_agent, "PERSONA_FILE", str(persona)), \
                 patch.object(run_agent, "AGENT_HOME", folder), \
                 patch.object(run_agent, "spawn_provider") as native, \
                 patch.object(run_agent.subprocess, "Popen") as claude:
                for model in ("codex/default", "gemini-cli/default", "mistral/mistral-small-latest",
                              "moonshot/kimi-k2.6", "deepseek/deepseek-flash", "deepseek/deepseek-v4-pro"):
                    result = run_agent.spawn_claude("mcp.json", model, turn_limit=4)
                    self.assertIs(result, native.return_value)
                    self.assertEqual(native.call_args.args[1], model)
                    self.assertIn("Survivor", native.call_args.args[2])
                    self.assertEqual(native.call_args.kwargs["turn_limit"], 4)
                claude.assert_not_called()

    def test_always_adaptive_models_and_credential_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            persona = Path(folder) / "persona.md"
            persona.write_text("Survivor", encoding="utf-8")
            (Path(folder) / "journal").mkdir()
            with patch.object(run_agent, "PERSONA_FILE", str(persona)), \
                 patch.object(run_agent, "AGENT_HOME", folder), \
                 patch.object(run_agent, "AGENT_THINKING", 0), \
                 patch.dict(os.environ, {"MAX_THINKING_TOKENS": "0", "ANTHROPIC_API_KEY": "example",
                                         "DEEPSEEK_API_KEY": "unrelated", "MISTRAL_API_KEY": "unrelated"}, clear=True), \
                 patch.object(run_agent.subprocess, "Popen") as popen:
                for selector, expected in (("api/fable-5.1", "claude-fable-5-1"),
                                           ("fable-5.2", "claude-fable-5-2"),
                                           ("api/opus", "claude-opus-5-6"), ("opus", "opus")):
                    with self.subTest(selector=selector):
                        run_agent.spawn_claude("mcp.json", selector)
                        args, kwargs = popen.call_args
                        kwargs["stderr"].close()
                        self.assertIn(expected, args[0])
                        self.assertEqual(args[0][args[0].index("--effort") + 1], "low")
                        self.assertNotIn("MAX_THINKING_TOKENS", kwargs["env"])
                        self.assertNotIn("DEEPSEEK_API_KEY", kwargs["env"])
                        self.assertNotIn("MISTRAL_API_KEY", kwargs["env"])
                        self.assertEqual("ANTHROPIC_API_KEY" in kwargs["env"], selector.startswith("api/"))

    def test_only_resolved_hunger_or_thirst_can_clear_before_dispatch(self):
        events = ["DURST: Wasser nur noch 800.", "HUNGER: Energie nur noch 61.",
                  "CHAT von Test", "DU BLUTEST", "GEFAHR: Ereignis"]
        self.assertEqual(run_agent._pending_needs(events, {}), events)
        self.assertEqual(run_agent._pending_needs(events, {"npc": {"water": 860, "energy": None}}), events)
        self.assertEqual(run_agent._pending_needs(events, {"npc": {"water": 925}}), events[1:])
        self.assertEqual(run_agent._pending_needs(events, {"npc": {"water": 950, "energy": 1150}}), events[2:])

    def test_local_wait_is_bounded_and_releases_on_handoff(self):
        for step in ({"status": "idle", "wait_for_digestion": True}, {"status": "started"}):
            self.assertEqual(run_agent._routine_hold_seconds(step, 5), 5)
            self.assertEqual(run_agent._routine_hold_seconds(step, 30), 10)
        for status in ("handoff", "error", "idle", "stale"):
            self.assertEqual(run_agent._routine_hold_seconds({"status": status}, 5), 0)

    def test_aliases_and_unknown_provider(self):
        self.assertEqual(run_agent.resolve_backend("fable-5.1")[0], "claude-fable-5-1")
        self.assertEqual(run_agent.resolve_backend("api/fable-5-1")[0], "claude-fable-5-1")
        self.assertEqual(run_agent.resolve_backend("codex/gpt-6-astra")[2], "native/codex")
        with self.assertRaises(ValueError):
            run_agent.resolve_backend("typo/some-model")

    def test_missing_api_key_fails_before_touching_game(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / "Überlebender"
            home.mkdir()
            stop_flag = home / "stop.flag"
            stop_flag.write_text("keep", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True), \
                 patch.object(run_agent.sys, "argv", ["run_agent.py", "--home", str(home),
                                                       "--model", "mistral/mistral-small-latest"]), \
                 patch.object(run_agent.sys, "stderr", io.StringIO()), \
                 patch.object(run_agent, "Bridge") as game, \
                 patch.object(run_agent, "spawn_provider") as native, \
                 patch.object(run_agent.subprocess, "Popen") as process:
                for _ in range(2):
                    with self.assertRaises(SystemExit) as error:
                        run_agent.main()
                    self.assertEqual(error.exception.code, 2)
                game.assert_not_called()
                native.assert_not_called()
                process.assert_not_called()
            entries = (home / "journal/startup_errors.log").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(entries), 2, "Each failed start must append its own line")
            for entry in entries:
                self.assertRegex(entry, r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}')
                self.assertIn('model="mistral/mistral-small-latest"', entry)
                self.assertIn("MISTRAL_API_KEY is missing", entry)
            self.assertEqual(stop_flag.read_text(encoding="utf-8"), "keep")

    def test_invalid_cli_override_logs_in_effective_default_home(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / "agent_homes/birgit"
            nonexistent = str(Path(folder) / "private-launch-path" / "codex.exe")
            with patch.dict(os.environ, {"ISU_CODEX_CLI": nonexistent}, clear=True), \
                 patch.object(run_agent.sys, "argv", ["run_agent.py", "--npc-id", "birgit",
                                                       "--model", "codex/gpt-6-astra"]), \
                 patch.object(run_agent.sys, "stderr", io.StringIO()), \
                 patch.object(run_agent, "agent_home_dir", return_value=str(home)) as resolve_home, \
                 patch.object(run_agent, "Bridge") as game, \
                 patch.object(run_agent.subprocess, "Popen") as process:
                with self.assertRaises(SystemExit) as error:
                    run_agent.main()
                self.assertEqual(error.exception.code, 2)
                resolve_home.assert_called_once_with("birgit")
                game.assert_not_called()
                process.assert_not_called()
            entry = (home / "journal/startup_errors.log").read_text(encoding="utf-8")
            self.assertEqual(len(entry.splitlines()), 1)
            self.assertIn('model="codex/gpt-6-astra"', entry)
            self.assertIn("configured codex CLI executable does not exist", entry)
            self.assertNotIn("private-launch-path", entry)

    def test_startup_log_failure_preserves_original_validation_error(self):
        with tempfile.TemporaryDirectory() as folder:
            # A file where the journal directory should be forces an OSError.
            journal = Path(folder) / "journal"
            journal.write_text("keep", encoding="utf-8")
            stderr = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), \
                 patch.object(run_agent.sys, "argv", ["run_agent.py", "--home", folder,
                                                       "--model", "mistral/mistral-small-latest"]), \
                 patch.object(run_agent.sys, "stderr", stderr), \
                 patch.object(run_agent, "Bridge") as game, \
                 patch.object(run_agent.subprocess, "Popen") as process:
                with self.assertRaises(SystemExit) as error:
                    run_agent.main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn("MISTRAL_API_KEY is missing", stderr.getvalue())
                game.assert_not_called()
                process.assert_not_called()
            self.assertEqual(journal.read_text(encoding="utf-8"), "keep")

    def test_unknown_cost_is_not_reported_as_free(self):
        process = Mock(stdout=io.StringIO(json.dumps({
            "type": "result", "duration_ms": 1500, "num_turns": 2,
            "subtype": "success",
        }) + "\n"))
        journal = Mock()
        reader = run_agent.BrainReader(process, journal, run_agent.TokenTracker())
        reader.run()
        message = journal.log.call_args_list[0].args[0]
        self.assertIn("Kosten nicht gemeldet", message)
        self.assertNotIn("0.0000 USD", message)

    def test_cli_auth_error_never_reaches_nameplate(self):
        # Nachgestellt aus journal_20261016_023801.log: die CLI meldet den
        # abgelaufenen Login als "<synthetic>"-Assistant-Text + Error-Result.
        err = "Failed to authenticate: OAuth session expired and could not be refreshed"
        lines = [
            {"type": "assistant", "message": {"model": "<synthetic>", "role": "assistant",
                                              "content": [{"type": "text", "text": err}]}},
            {"type": "result", "subtype": "success", "is_error": True, "result": err,
             "duration_ms": 500, "num_turns": 1, "total_cost_usd": 0},
        ]
        process = Mock(stdout=io.StringIO("".join(json.dumps(x) + "\n" for x in lines)))
        journal = Mock()
        reader = run_agent.BrainReader(process, journal, run_agent.TokenTracker())
        with patch.object(run_agent, "_set_nameplate_intent") as nameplate:
            reader.run()
        shown = [c.args[0] for c in nameplate.call_args_list]
        self.assertNotIn(err, shown)
        self.assertIn(run_agent.AUTH_NAMEPLATE, shown)
        self.assertEqual(reader.auth_error, err)
        self.assertEqual(reader.recent, [])
        logged = " ".join(c.args[0] for c in journal.log.call_args_list)
        self.assertIn("[SYSTEM] " + err, logged)


class ObservationTests(unittest.TestCase):
    def state(self):
        return {"npc": {"spawned": True, "alive": True, "health": 100},
                "inventory": [{"classname": f"Item{i}", "quantity": 1, "kind": "other"}
                              for i in range(21)],
                "nearby": [{"classname": "GardenPlot", "kind": "garden", "harvestable": True}]}

    def test_full_observation_really_shows_all_inventory(self):
        state = self.state()
        full, _ = bridge.format_observation(state, compact=False)
        compact, _ = bridge.format_observation(state, compact=True)
        self.assertIn("Item20", full)
        self.assertNotIn("Item20", compact)
        self.assertIn("ERNTEREIF", full)

    def test_ground_food_safety_and_sealed_cans(self):
        state = self.state()
        can = {"classname": "BakedBeansCan", "quantity": 0, "kind": "food", "is_sealed": True}
        state["inventory"] = [can]
        state["nearby"] = [
            {"classname": "Pear", "kind": "item", "item_kind": "food", "food_safe": 0, "food_stage": 6},
            {"classname": "SodaCan_Cola", "kind": "item", "item_kind": "drink", "liquid_safe": True, "quantity": 0}]
        text, _ = bridge.format_observation(state)
        self.assertIn("verschlossen", text)
        self.assertNotIn("x0", text)
        self.assertIn("VERDORBEN, NICHT SICHER ESSBAR", text)
        self.assertIn("{drink} (leer)", text)
        before = bridge.inventory_signature(state)
        can["is_sealed"] = False
        self.assertNotEqual(before, bridge.inventory_signature(state))

    def test_food_change_invalidates_delta_and_is_visible(self):
        state = self.state()
        food = {"classname": "WolfSteakMeat", "quantity": 100, "kind": "food", "food_stage": 1}
        state["inventory"] = [food]
        old = bridge.inventory_signature(state)
        food["food_stage"] = 2
        self.assertNotEqual(old, bridge.inventory_signature(state))
        text, _ = bridge.format_observation(state)
        self.assertIn("gebraten", text)
        food.update(kind="drink", liquid_safe=False, frozen=True)
        text, _ = bridge.format_observation(state)
        self.assertIn("NICHT SICHER TRINKBAR", text)
        self.assertIn("GEFROREN", text)


if __name__ == "__main__":
    unittest.main()
