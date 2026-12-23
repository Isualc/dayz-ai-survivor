from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

PS = shutil.which("powershell.exe")
TOOLS = Path(__file__).resolve().parents[1] / "tools"


@unittest.skipUnless(PS, "Windows PowerShell required")
class ShutdownTests(unittest.TestCase):
    def test_only_confirmed_exit_is_success(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            profiles = root / "profiles"
            profiles.mkdir()
            shutil.copyfile(TOOLS / "stop_server.ps1", root / "stop_server.ps1")
            (root / "isu_server_config.ps1").write_text("""
function Get-IsuServerProcess {
    param($ServerDir)
    if (!$script:stopped) {
        [pscustomobject]@{ ProcessId = 123; CreationDate = (Get-Date).AddMinutes(-1) }
    }
}
function taskkill.exe {
    $script:stopped = $true
    $global:LASTEXITCODE = 0
}
function Start-Sleep { param($Milliseconds, $Seconds) }
""", encoding="ascii")
            rpt = profiles / "DayZServer_test.RPT"
            success = "--- Termination successfully completed ---"
            for cfg, tail, expected in [
                ("serverDZ-isu.cfg", success, 0),
                ("other.cfg", success, 1),
                ("serverDZ-isu.cfg", "~DayZGame()", 1),
                ("serverDZ-isu.cfg", success + "\nException code: C0000005", 1),
                ("serverDZ-isu.cfg", "Minidump has been generated", 1),
            ]:
                with self.subTest(cfg=cfg, tail=tail):
                    rpt.write_text(f"== server -config={cfg}\n{tail}\n")
                    result = subprocess.run(
                        [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                         str(root / "stop_server.ps1"), "-ServerDir", str(root)],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
                    self.assertEqual(result.returncode, expected, result.stdout)
