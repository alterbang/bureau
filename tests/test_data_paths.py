import isolated_env
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DataPathsTests(unittest.TestCase):
    def test_home_is_isolated_for_the_test_process(self):
        self.assertTrue(Path.home().resolve().is_relative_to(isolated_env.TEMP_HOME))

    def test_every_python_test_imports_isolation_first(self):
        for path in ROOT.joinpath("tests").glob("test_*.py"):
            with self.subTest(path=path.name):
                self.assertEqual(
                    path.read_text(encoding="utf-8").splitlines()[0],
                    "import isolated_env",
                )

    def run_app(self, home):
        env = {
            **os.environ,
            "HOME": str(home),
            "USERPROFILE": str(home),
            "LOCALAPPDATA": str(home / "local"),
        }
        return subprocess.run(
            [sys.executable, "-c",
             "from bureau.core.config import Config; "
             "from bureau.web.app import create_app; "
             "from starlette.testclient import TestClient; "
             "config = Config.from_environment(); "
             "print(config.config_dir); print(config.copilot_dir); "
             "print(config.session_state_dir)\n"
             "with TestClient(create_app(config)) as browser:\n"
             "    assert browser.get('/login.html').status_code == 200"],
            cwd=ROOT, env=env, text=True, capture_output=True, check=False,
        )

    def test_new_install_separates_bureau_and_copilot_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            result = self.run_app(home)
            self.assertEqual(result.returncode, 0, result.stderr)
            config = home / "local" / "Bureau" if sys.platform == "win32" else home / ".bureau"
            self.assertEqual(result.stdout.splitlines(), [
                str(config), str(home / ".copilot"), str(home / ".copilot" / "session-state")
            ])
            self.assertTrue((config / "bureau.db").is_file())

    def test_existing_database_and_native_sessions_remain_accessible(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            copilot = home / ".copilot"
            copilot.mkdir()
            (copilot / "session-state").mkdir()
            target = home / "local" / "Bureau" if sys.platform == "win32" else home / ".bureau"
            target.mkdir(parents=True)
            (target / "bureau_secret").write_text("chiave conservata")
            # "with connect()" fa solo commit: closing() chiude il file (Windows non
            # cancella file SQLite ancora aperti).
            with closing(sqlite3.connect(target / "bureau.db")) as db, db:
                db.execute("CREATE TABLE data_probe (value TEXT)")
                db.execute("INSERT INTO data_probe VALUES ('preserved')")
            result = self.run_app(home)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((target / "bureau_secret").read_text(), "chiave conservata")
            with closing(sqlite3.connect(target / "bureau.db")) as db:
                self.assertEqual(db.execute("SELECT value FROM data_probe").fetchone()[0],
                                 "preserved")
            self.assertTrue((copilot / "session-state").is_dir())


if __name__ == "__main__":
    unittest.main()
