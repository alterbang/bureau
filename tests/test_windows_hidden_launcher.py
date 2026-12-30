import isolated_env
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile
import unittest
import venv
from unittest.mock import patch


LAUNCHER = Path(__file__).resolve().parents[1] / "deploy/windows/run-hidden.py"


class HiddenLauncherTests(unittest.TestCase):
    def test_runs_supervisor_without_console_and_propagates_exit_code(self):
        main = runpy.run_path(str(LAUNCHER))["main"]
        with patch.dict(os.environ, {"SystemRoot": r"C:\Windows", "LOCALAPPDATA": "unused"}):
            with patch("sys.argv", ["run-hidden.py", "-File", "supervisor.ps1"]):
                with patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
                    with patch.object(subprocess, "call", return_value=7) as call:
                        self.assertEqual(main(), 7)
        call.assert_called_once_with(
            [str(Path(r"C:\Windows") / "System32/WindowsPowerShell/v1.0/powershell.exe"),
             "-File", "supervisor.ps1"],
            creationflags=0x08000000,
        )

    def test_runs_app_without_console_and_redirects_output(self):
        main = runpy.run_path(str(LAUNCHER))["main"]
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                with patch("sys.argv", ["run-hidden.py", "--app", "python.exe", "app.py"]):
                    with patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
                        with patch.object(subprocess, "call", return_value=0) as call:
                            self.assertEqual(main(), 0)
            self.assertTrue((Path(directory) / "Bureau/bureau-service.log").is_file())
            self.assertEqual(call.call_args.args[0], ["python.exe", "app.py"])
            self.assertEqual(call.call_args.kwargs["creationflags"], 0x08000000)
            self.assertEqual(call.call_args.kwargs["stderr"], subprocess.STDOUT)
            self.assertEqual(Path(call.call_args.kwargs["stdout"].name),
                             Path(directory) / "Bureau/bureau-service.log")

    def test_launch_failure_is_logged_and_propagated(self):
        main = runpy.run_path(str(LAUNCHER))["main"]
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"SystemRoot": r"C:\Windows", "LOCALAPPDATA": directory}):
                with patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
                    with patch.object(subprocess, "call", side_effect=OSError("launch failed")):
                        with self.assertRaisesRegex(OSError, "launch failed"):
                            main()
            self.assertIn("launch failed", (Path(directory) / "Bureau/bureau-service.log").read_text())


@unittest.skipUnless(sys.platform == "win32", "Windows supervisor only")
class SupervisorTests(unittest.TestCase):
    def test_app_exit_is_noticed_while_a_descendant_is_still_running(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            repo = Path(directory)
            venv.create(repo / ".venv", with_pip=False)
            pid_file = repo / "descendant.pid"
            (repo / "app.py").write_text(
                "import subprocess, sys\n"
                "from pathlib import Path\n"
                "child = subprocess.Popen(\n"
                "    [sys._base_executable, '-c', 'import time; time.sleep(90)'],\n"
                "    cwd=sys.base_prefix, stdin=subprocess.DEVNULL,\n"
                "    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
                "    creationflags=subprocess.CREATE_NO_WINDOW,\n"
                ")\n"
                "Path('descendant.pid').write_text(str(child.pid))\n",
                encoding="utf-8",
            )
            try:
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive",
                     "-ExecutionPolicy", "Bypass",
                     "-File", str(LAUNCHER.with_name("run-bureau.ps1")),
                     "-RepoPath", str(repo),
                     "-PythonExe", str(repo / ".venv/Scripts/python.exe")],
                    env={**os.environ, "LOCALAPPDATA": directory},
                    capture_output=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(pid_file.is_file())
            finally:
                if pid_file.is_file():
                    os.kill(int(pid_file.read_text()), signal.SIGTERM)


if __name__ == "__main__":
    unittest.main()
