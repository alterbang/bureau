import isolated_env
import logging
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class LoggingSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.loggers = [
            logging.getLogger(), self.backend.LOGGER, logging.getLogger("bureau.access")
        ]
        self.previous_levels = [logger.level for logger in self.loggers]
        self.addCleanup(self.restore_levels)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE bureau_settings SET value='error' WHERE key='log_level'")
            db.commit()
        self.backend.apply_log_level("error")
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def restore_levels(self):
        for logger, level in zip(self.loggers, self.previous_levels):
            logger.setLevel(level)

    def test_default_and_persisted_level_applies_immediately_and_on_reload(self):
        self.assertEqual(self.client.get("/api/logging/settings").json()["level"], "error")
        self.assertFalse(self.backend.LOGGER.isEnabledFor(logging.WARNING))
        self.assertTrue(self.backend.LOGGER.isEnabledFor(logging.ERROR))
        response = self.client.put("/api/logging/settings", json={"level": "warning"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.backend.LOGGER.isEnabledFor(logging.WARNING))
        self.assertFalse(logging.getLogger("tls_support").isEnabledFor(logging.INFO))
        self.assertEqual(logging.getLogger("bureau.access").level, logging.WARNING)
        with self.backend.DATABASE_SCOPE.open():
            level = self.backend.load_log_level()
        self.backend.apply_log_level("error")
        self.backend.apply_log_level(level)
        self.assertTrue(self.backend.LOGGER.isEnabledFor(logging.WARNING))
        self.assertEqual(self.client.get("/api/logging/settings").json()["level"], "warning")
        self.client.put("/api/logging/settings", json={"level": "info"})
        self.assertTrue(logging.getLogger("tls_support").isEnabledFor(logging.INFO))

    def test_invalid_level_and_unauthenticated_requests_are_rejected(self):
        for value in (None, {}, [], "debug", 1):
            with self.subTest(value=value):
                result = self.client.put("/api/logging/settings", json={"level": value})
                self.assertEqual(result.status_code, 400)
                self.assertIn("error", result.json())
        self.assertEqual(self.client.get("/api/logging/settings").json()["level"], "error")
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/logging/settings").status_code, 401)
        self.assertEqual(anonymous.put(
            "/api/logging/settings", json={"level": "info"}
        ).status_code, 401)

    def test_persisted_level_is_restored_at_service_start(self):
        self.assertEqual(
            self.client.put("/api/logging/settings", json={"level": "info"}).status_code, 200
        )
        script = """
import logging
from bureau.core.config import Config
from bureau.web.app import create_app
from starlette.testclient import TestClient

with TestClient(create_app(Config.from_environment())):
    print(
        'LOG_LEVEL', logging.getLogger().level,
        logging.getLogger('bureau.access').level,
    )
"""
        env = os.environ.copy()
        env.update(
            HOME=self.home.name,
            USERPROFILE=self.home.name,
            LOCALAPPDATA=str(Path(self.home.name) / "LocalAppData"),
        )
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
            env=env, capture_output=True, text=True, timeout=30, check=True,
        )
        self.assertIn("LOG_LEVEL 20 20", result.stdout)


if __name__ == "__main__":
    unittest.main()
