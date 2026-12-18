import isolated_env
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "deploy/linux/_register-service.sh"


@unittest.skipUnless(
    os.environ.get("BUREAU_TEST_INSTALL_SYSTEMD") == "1"
    and os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() != 0
    and shutil.which("bash") and shutil.which("getent"),
    "Impostare BUREAU_TEST_INSTALL_SYSTEMD=1 su Linux non root per eseguire l'installer.",
)
class InstallSystemdTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.project = self.base / "bureau con spazi % e $"
        self.project.mkdir()
        (self.project / "app.py").touch()
        python = self.project / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        python.chmod(0o755)
        self.fake_home = self.base / "home"
        self.fake_home.mkdir()
        (self.fake_home / ".bureau").mkdir()
        (self.fake_home / ".bureau/bureau_auth").touch()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.bash = shutil.which("bash")
        for tool in ("cat", "cut", "id", "mktemp", "rm"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.unit = self.base / "bureau.service"
        self.log = self.base / "commands"
        self.installer = self.base / "_register-service.sh"
        text = INSTALLER.read_text(encoding="utf-8")
        text = text.replace("/etc/systemd/system/bureau.service", str(self.unit))
        text = text.replace("/home/linuxbrew/.linuxbrew/bin/copilot", str(self.base / "missing-copilot"))
        self.installer.write_text(text, encoding="utf-8")
        self.command("getent", f'echo "user:x:1000:1000::{self.fake_home}:/bin/sh"\n')
        self.command("copilot", "exit 0\n")
        self.command(
            "systemctl",
            'echo "systemctl $*" >> "$TEST_LOG"\n'
            'case "$1" in show) echo "${TEST_STATE:-not-found}";; esac\n',
        )
        self.command(
            "sudo",
            'echo "sudo $*" >> "$TEST_LOG"\n'
            'case "$1 $2" in "bash -c") cat > "$TEST_UNIT";; '
            '"systemctl daemon-reload") exec systemctl daemon-reload;; *) exit 88;; esac\n',
        )
        self.env = {
            "HOME": str(self.fake_home),
            "PATH": str(self.bin),
            "TEST_LOG": str(self.log),
            "TEST_UNIT": str(self.unit),
            "CODEX_HOME": str(self.base / "codex % data"),
            "ANTHROPIC_API_KEY": "segreto-da-non-copiare",
        }
    def command(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)

    def run_installer(self):
        return subprocess.run(
            [self.bash, str(self.installer)], cwd=self.project, env=self.env,
            text=True, capture_output=True, check=False, timeout=10,
        )

    def test_installs_current_context_and_escapes_systemd_values(self):
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        unit = self.unit.read_text(encoding="utf-8")
        self.assertIn(f'WorkingDirectory={str(self.project).replace("%", "%%")}', unit)
        escaped = str(self.project).replace("%", "%%").replace("$", "$$")
        executable = str(self.project).replace("%", "%%")
        self.assertIn(f'ExecStart="{executable}/.venv/bin/python" "{escaped}/app.py"', unit)
        self.assertIn(f'Environment="COPILOT_BIN={self.bin}/copilot"', unit)
        self.assertIn(f'Environment="CODEX_HOME={self.base}/codex %% data"', unit)
        self.assertIn("Restart=on-failure", unit)
        self.assertNotIn("segreto-da-non-copiare", unit)
        if shutil.which("systemd-analyze"):
            result = subprocess.run(
                ["systemd-analyze", "verify", str(self.unit)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log.read_text(encoding="utf-8")
        self.assertIn("sudo systemctl daemon-reload", log)
        self.assertNotIn("enable", log)

    def test_existing_service_is_not_overwritten(self):
        self.env["TEST_STATE"] = "loaded"
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("esiste già", result.stderr)
        self.assertFalse(self.unit.exists())
        self.assertNotIn("sudo", self.log.read_text(encoding="utf-8"))

    def test_invalid_path_is_rejected(self):
        self.env["PATH"] += ":."
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("directory assolute", result.stderr)
        self.assertFalse(self.unit.exists())

    def test_existing_unit_file_is_not_overwritten(self):
        self.unit.write_text("configurazione precedente", encoding="utf-8")
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("esiste già", result.stderr)
        self.assertEqual(self.unit.read_text(encoding="utf-8"), "configurazione precedente")
        self.assertNotIn("sudo", self.log.read_text(encoding="utf-8"))

    def test_failed_reload_reports_partial_installation(self):
        self.command(
            "systemctl",
            'case "$1" in show) echo not-found;; daemon-reload) exit 1;; esac\n',
        )
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unità creata, ma daemon-reload non riuscito", result.stderr)
        self.assertTrue(self.unit.exists())

    def test_installs_without_copilot_cli(self):
        (self.bin / "copilot").unlink()
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        unit = self.unit.read_text(encoding="utf-8")
        self.assertNotIn("COPILOT_BIN", unit)


if __name__ == "__main__":
    unittest.main()
