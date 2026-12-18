import isolated_env
import io
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.responses import Response
from starlette.testclient import TestClient

class AccessLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        app = isolated_env.create_test_app(home=cls.home.name)

        @app.get("/__test/status/{code}")
        def _status(code: int):
            return Response(status_code=code)

        cls.client = cls.enterClassContext(TestClient(
            app, base_url=isolated_env.BASE_URL, headers=isolated_env.REQUEST_HEADERS,
        ))
        cls.backend = app.state.runtime
        isolated_env.login(cls.client)

    def setUp(self):
        self.logger = logging.getLogger("bureau.access")
        self.loggers = [logging.getLogger(), self.backend.LOGGER, self.logger]
        self.previous_levels = [logger.level for logger in self.loggers]
        self.previous_propagate = self.logger.propagate
        self.stream = io.StringIO()
        self.handler = logging.StreamHandler(self.stream)
        self.logger.addHandler(self.handler)
        self.logger.propagate = False
        self.addCleanup(self.restore_logger)

    def restore_logger(self):
        self.logger.removeHandler(self.handler)
        for logger, level in zip(self.loggers, self.previous_levels):
            logger.setLevel(level)
        self.logger.propagate = self.previous_propagate

    def test_access_log_levels_follow_http_status(self):
        for level, status, logged in (
            (logging.ERROR, 200, False),
            (logging.ERROR, 404, True),
            (logging.ERROR, 500, True),
            (logging.WARNING, 404, True),
            (logging.WARNING, 200, False),
            (logging.INFO, 200, True),
        ):
            with self.subTest(level=level, status=status):
                self.logger.setLevel(level)
                self.stream.seek(0)
                self.stream.truncate()
                response = self.client.get(f"/__test/status/{status}")
                self.assertEqual(response.status_code, status)
                self.assertEqual(bool(self.stream.getvalue()), logged)

    def test_log_level_setting_controls_the_access_logger(self):
        self.backend.apply_log_level("warning")
        self.assertEqual(self.logger.level, logging.WARNING)
        self.backend.apply_log_level("error")
        self.assertEqual(self.logger.level, logging.ERROR)


if __name__ == "__main__":
    unittest.main()
