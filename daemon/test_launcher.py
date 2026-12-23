"""Windows launcher regression tests. All config files and processes are fixtures."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1] / "tools"
PS = shutil.which("powershell.exe")
CONFIG = ('// template = "dayzOffline.enoch";\r\n'
          'hostname = "Überleben";\r\n'
          'class Missions {\r\n  class DayZ {\r\n'
          '    template="dayzOffline.nasdara"; // active\r\n  };\r\n};\r\n')

# Run the launcher's config and start logic in a temporary project. Simulate
# a DayZ instance holding a real Windows read-only share on the server config.
HARNESS = r"""
param([string]$Scenario, [string]$Map)
$ErrorActionPreference = 'Stop'
$global:LASTEXITCODE = 0
$root = Join-Path $PSScriptRoot 'server'
$cfg = Join-Path $root 'serverDZ-isu.cfg'
$global:running = $Scenario -ne 'offline'
$global:lock = [IO.File]::Open($cfg, 'Open', 'Read', 'Read')
function Read-Host { return $Map }
function python { $global:LASTEXITCODE = 0 }
function Get-CimInstance {
    # Neither a different installation nor another config should be stopped.
    $exe = Join-Path $root 'DayZServer_x64.exe'
    $arg = '-config=serverDZ-isu.cfg'
    [pscustomobject]@{ ExecutablePath = $exe; CommandLine = $arg + '.other' }
    [pscustomobject]@{ ExecutablePath = $exe + '.other'; CommandLine = $arg }
    if ($global:running) {
        [pscustomobject]@{ ExecutablePath = $exe; CommandLine = $arg; ProcessId = -1 }
    }
}
function powershell {
    if ($args -like '*stop_server.ps1') {
        Write-Host 'TEST_STOP'
        if ($Scenario -eq 'timeout') { $global:LASTEXITCODE = 1; return }
        if ($Scenario -eq 'still-running') { return }
        $global:running = $false
        $global:lock.Dispose()
    } elseif ($args -like '*start_server.ps1') {
        Write-Host 'TEST_START'
    } else { throw 'Unexpected child process' }
    $global:LASTEXITCODE = 0
}
try {
    & (Join-Path $PSScriptRoot 'tools\start_game.ps1') -UiLanguage de
    $result = $LASTEXITCODE
} finally {
    $global:lock.Dispose()
}
exit $result
"""


@unittest.skipUnless(PS, "requires Windows PowerShell")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        tools = self.root / "tools"
        tools.mkdir()
        for name in ("isu_server_config.ps1", "ui_language.ps1"):
            shutil.copyfile(TOOLS / name, tools / name)
        launcher = (TOOLS / "start_game.ps1").read_text(encoding="utf-8-sig")
        # Stop before the bridge, microphone, supervisor and game client.
        launcher, marker, _ = launcher.partition("# 2) Auf die Bridge warten")
        self.assertTrue(marker)
        path_setting = next(s for s in launcher.splitlines() if s.startswith("$serverDir = "))
        launcher = launcher.replace(path_setting, "$serverDir = Join-Path $repo 'server'")
        (tools / "start_game.ps1").write_text(launcher, encoding="utf-8-sig")
        (self.root / "check.ps1").write_text(HARNESS, encoding="ascii")
        self.cfg = self.root / "server" / "serverDZ-isu.cfg"
        self.cfg.parent.mkdir()
        self.cfg.write_bytes(CONFIG.encode())
        self.active = self.root / "arena" / "active_map.txt"
        self.active.parent.mkdir()
        self.active.write_text("nasdara", encoding="ascii")
        self.camp = self.cfg.parent / "profiles" / "IsuSurvivor" / "camp.txt"
        self.camp.parent.mkdir(parents=True)
        self.camp.write_text("101\n202\n", encoding="ascii")
        (self.camp.parent / "admins.txt").touch()

    def launch(self, scenario, choice, expected=0):
        result = subprocess.run(
            [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(self.root / "check.ps1"), scenario, choice],
            cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
        log = result.stdout.decode(errors="replace")
        self.assertEqual(result.returncode, expected, log)
        return log

    def test_running_same_map_does_not_attempt_write_or_password_migration(self):
        data = (CONFIG + 'passwordAdmin = "isu2026";\r\n').encode()
        self.cfg.write_bytes(data)
        log = self.launch("running", "4")
        self.assertNotIn("TEST_STOP", log)
        self.assertNotIn("TEST_START", log)
        self.assertEqual(self.cfg.read_bytes(), data)
        self.assertFalse(list(self.cfg.parent.glob("*.bak-*")))
        self.assertEqual(self.camp.read_text(), "101\n202\n")

    def test_switch_waits_for_unlock_and_preserves_comments_and_encoding(self):
        log = self.launch("running", "3")
        self.assertLess(log.index("TEST_STOP"), log.index("TEST_START"))
        self.assertEqual(self.cfg.read_bytes(), CONFIG.replace("nasdara", "sakhal").encode())
        self.assertEqual(self.active.read_text().strip(), "sakhal")
        self.assertEqual(self.camp.read_text(), "7680\n7800\n")

    def test_unsuccessful_switch_preserves_map_camp_and_config(self):
        for scenario in ("timeout", "still-running", "offline"):
            with self.subTest(scenario=scenario):
                log = self.launch(scenario, "1", expected=1)
                self.assertEqual("TEST_STOP" in log, scenario != "offline")
                self.assertNotIn("TEST_START", log)
                self.assertEqual(self.active.read_text(), "nasdara")
                self.assertEqual(self.camp.read_text(), "101\n202\n")
                self.assertEqual(self.cfg.read_bytes(), CONFIG.encode())

    def test_missing_template_does_not_trigger_shutdown(self):
        self.cfg.write_bytes(b'// template = "dayzOffline.enoch";')
        log = self.launch("running", "1", expected=1)
        self.assertNotIn("TEST_STOP", log)
        self.assertNotIn("TEST_START", log)


if __name__ == "__main__":
    unittest.main()
