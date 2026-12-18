import isolated_env
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
