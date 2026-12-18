import isolated_env
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PROCESS_INTEGRATION_ENABLED = os.environ.get("BUREAU_TEST_PROCESS_INTEGRATION") == "1"


class ProcessExistsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def test_current_process_exists(self):
        self.assertTrue(self.backend.process_exists(os.getpid()))

    @unittest.skipUnless(
        PROCESS_INTEGRATION_ENABLED,
        "Impostare BUREAU_TEST_PROCESS_INTEGRATION=1 per avviare un processo figlio",
    )
    def test_running_process_survives_the_check(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.assertTrue(self.backend.process_exists(child.pid))
            self.assertIsNone(child.poll())
        finally:
            child.kill()
            child.wait()

    @unittest.skipUnless(
        PROCESS_INTEGRATION_ENABLED,
        "Impostare BUREAU_TEST_PROCESS_INTEGRATION=1 per avviare un processo figlio",
    )
    def test_finished_process_does_not_exist(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        self.assertFalse(self.backend.process_exists(child.pid))

    @unittest.skipUnless(
        PROCESS_INTEGRATION_ENABLED,
        "Impostare BUREAU_TEST_PROCESS_INTEGRATION=1 per verificare marker di processo",
    )
    def test_session_is_running_ignores_stale_markers(self):
        stale = subprocess.Popen([sys.executable, "-c", "pass"])
        stale.wait()
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory)
            (session / f"inuse.{stale.pid}.lock").write_text("")
            self.assertFalse(self.backend.session_is_running(session))
            (session / f"inuse.{os.getpid()}.lock").write_text("")
            self.assertTrue(self.backend.session_is_running(session))


if __name__ == "__main__":
    unittest.main()
