import isolated_env
import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from starlette.testclient import TestClient

from bureau.core.config import Config
from bureau.web.error_codes import (
    DECLARED_ERROR_CODES, ERROR_CODES, error_code_for,
)
from bureau.web.app import create_app


class ApplicationFactoryTests(unittest.TestCase):
    def test_entrypoint_does_not_retry_listener_failure(self):
        import app as entrypoint

        config = SimpleNamespace(
            tls_dir="tls", tls_port=7891, tls_cert_file=None, tls_key_file=None,
        )
        application = object()
        with patch.object(entrypoint.Config, "from_environment", return_value=config), \
                patch.object(entrypoint, "create_app", return_value=application), \
                patch.object(entrypoint.logging, "basicConfig"), \
                patch.object(entrypoint, "start_https_listener", side_effect=OSError("test")) as start:
            with self.assertRaisesRegex(OSError, "test"):
                entrypoint.main()
        start.assert_called_once_with(application, "tls", 7891, cert_file=None, key_file=None)

    def test_importing_factory_does_not_create_user_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            environment = {
                **os.environ,
                "HOME": str(home),
                "USERPROFILE": str(home),
                "LOCALAPPDATA": str(home / "LocalAppData"),
            }
            result = subprocess.run(
                [sys.executable, "-c", "import bureau.web.app"],
                cwd=Path(__file__).resolve().parents[1],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / ".bureau").exists())
            self.assertFalse((home / "LocalAppData").exists())

    def test_factory_initializes_isolated_database_and_routes(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            config = Config.from_environment(
                environ={"LOCALAPPDATA": str(home / "LocalAppData")},
                home=home,
            )
            app = isolated_env.create_test_app(config=config)
            self.assertFalse(config.db_path.exists())
            with TestClient(app, base_url=isolated_env.BASE_URL,
                            headers=isolated_env.REQUEST_HEADERS) as client:
                runtime = app.state.runtime
                host = runtime.ASYNC_HOST
                self.assertIs(runtime.sdk_manager.connection.host, host)
                self.assertIs(runtime.claude_manager.host, host)
                self.assertEqual(client.get("/login.html").status_code, 200)
                self.assertEqual(app.state.config, config)
                runtime.init_db()
                with runtime.DATABASE_SCOPE.open():
                    self.assertEqual(
                        runtime.get_db().execute("PRAGMA user_version").fetchone()[0], 10,
                    )
                    self.assertEqual(
                        runtime.get_db().execute(
                            "SELECT key FROM bureau_settings WHERE key IN "
                            "('autoname_runner', 'commit_message_runner')"
                        ).fetchall(),
                        [],
                    )
                isolated_env.login(client)
                response = client.post("/api/command", json={"command": None})
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "command.invalid_request")

    def test_provider_modules_are_isolated_between_factories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            registries = []
            for name in ("first", "second"):
                home = root / name
                home.mkdir()
                config = Config.from_environment(
                    environ={"LOCALAPPDATA": str(home / "LocalAppData")},
                    home=home,
                )
                with TestClient(create_app(config)) as browser:
                    registries.append(browser.app.state.services["bureau.providers"].registry)
            first, second = registries
            self.assertIsNot(first, second)
            self.assertIsNot(first.module("copilot"), second.module("copilot"))
            self.assertEqual(first.module("copilot").provider_id, "copilot")
            self.assertEqual(second.module("copilot").provider_id, "copilot")

    def test_runtime_hosts_use_their_own_server_lifespan_loop(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first_app, second_app = (
                isolated_env.create_test_app(home=root / name)
                for name in ("first", "second")
            )
            with TestClient(second_app) as second_client, TestClient(first_app) as first_client:
                first, second = first_app.state.runtime, second_app.state.runtime
                first_loop = first.sdk_manager.run(
                    lambda: asyncio.sleep(0, result=asyncio.get_running_loop())
                )
                self.assertIs(
                    first_loop,
                    first.claude_manager.run(
                        lambda: asyncio.sleep(0, result=asyncio.get_running_loop())
                    ),
                )
                second_loop = second.sdk_manager.run(
                    lambda: asyncio.sleep(0, result=asyncio.get_running_loop())
                )
                self.assertIsNot(first_loop, second_loop)
                self.assertIs(first_client.portal.call(asyncio.get_running_loop), first_loop)
                self.assertIs(second_client.portal.call(asyncio.get_running_loop), second_loop)
            self.assertFalse(first.ASYNC_HOST.started)
            self.assertFalse(second.ASYNC_HOST.started)

    def test_failed_lifespan_can_restart_with_a_fresh_runtime(self):
        from bureau.services.logging import LoggingService

        with tempfile.TemporaryDirectory() as home:
            app = isolated_env.create_test_app(home=home)
            routes = list(app.routes)
            with patch.object(LoggingService, "apply_level", side_effect=RuntimeError("test")):
                with self.assertRaisesRegex(RuntimeError, "test"):
                    with TestClient(app):
                        self.fail("avvio riuscito dopo un errore di inizializzazione")
            self.assertEqual(list(app.routes), routes)
            with TestClient(app, base_url=isolated_env.BASE_URL) as browser:
                self.assertEqual(browser.get("/login.html").status_code, 200)
                self.assertTrue(app.state.runtime.ASYNC_HOST.started)
            self.assertFalse(app.state.runtime.ASYNC_HOST.started)

    def test_disabled_provider_modules_are_not_imported_for_settings_or_statistics(self):
        script = """
import logging
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from starlette.testclient import TestClient
from werkzeug.security import generate_password_hash
from bureau.core.config import Config
from bureau.core.db import connect_db
from bureau.core.migrations import (
    apply_migrations, migrate_schema_1, migrate_schema_2, migrate_schema_3,
    migrate_schema_4,
)
from bureau.web.app import create_app

with tempfile.TemporaryDirectory() as temporary:
    home = Path(temporary)
    config = Config.from_environment(
        environ={"LOCALAPPDATA": str(home / "LocalAppData")}, home=home,
    )
    config.config_dir.mkdir(parents=True)
    config.auth_file.write_text(generate_password_hash("test"), encoding="utf-8")
    apply_migrations(config.db_path, [
        lambda db: migrate_schema_1(db, logging.getLogger("test")),
        migrate_schema_2, migrate_schema_3, migrate_schema_4,
    ])
    with closing(connect_db(config.db_path)) as db, db:
        db.executemany(
            "INSERT INTO bureau_settings (key, value) VALUES (?, '0')",
            [(f"provider_enabled_{provider}",) for provider in (
                "copilot", "studio", "claude", "codex", "antigravity",
            )],
        )
    app = create_app(config)
    with TestClient(app, base_url="https://testserver") as client:
        assert not app.state.runtime.ACTIVE_PROVIDER_IDS
        assert client.get("/login.html").status_code == 200
        assert client.post("/api/login", json={"password": "test"}).status_code == 200
        assert len(client.get("/api/providers").json()["providers"]) == 5
        settings = client.get("/api/providers/settings")
        assert settings.status_code == 200
        assert not any(settings.json()["providers"].values())
        assert all(
            status["state"] == "disabled"
            for status in settings.json()["module_status"].values()
        )
        assert client.get("/api/statistics/local").status_code == 503
    imported = [
        name for name in sys.modules
        if name.startswith("providers.") and name != "providers.registry"
    ]
    assert imported == [], imported
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_only_selected_provider_module_is_loaded_at_bootstrap(self):
        script = """
import logging
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from starlette.testclient import TestClient
from bureau.core.config import Config
from bureau.core.db import connect_db
from bureau.core.migrations import (
    apply_migrations, migrate_schema_1, migrate_schema_2, migrate_schema_3,
    migrate_schema_4,
)
from bureau.web.app import create_app

selected = sys.argv[1]
providers = ("copilot", "studio", "claude", "codex", "antigravity")
with tempfile.TemporaryDirectory() as temporary:
    home = Path(temporary)
    config = Config.from_environment(
        environ={"LOCALAPPDATA": str(home / "LocalAppData")}, home=home,
    )
    config.config_dir.mkdir(parents=True)
    apply_migrations(config.db_path, [
        lambda db: migrate_schema_1(db, logging.getLogger("test")),
        migrate_schema_2, migrate_schema_3, migrate_schema_4,
    ])
    with closing(connect_db(config.db_path)) as db, db:
        db.executemany(
            "INSERT INTO bureau_settings (key, value) VALUES (?, ?)",
            [(f"provider_enabled_{provider}", "1" if provider == selected else "0")
             for provider in providers],
        )
    app = create_app(config)
    with TestClient(app):
        registry = app.state.runtime.PROVIDER_REGISTRY
        assert [provider for provider in registry.ids() if registry.module(provider)] == [selected]
    unexpected = [
        name for name in sys.modules
        if any(
            name == f"providers.{provider}"
            or name.startswith(f"providers.{provider}.")
            for provider in providers if provider != selected
        )
    ]
    assert not unexpected, unexpected
"""
        providers = ("copilot", "studio", "claude", "codex", "antigravity")
        for provider in providers:
            with self.subTest(provider=provider):
                result = subprocess.run(
                    [sys.executable, "-c", script, provider],
                    cwd=Path(__file__).resolve().parents[1],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_error_code_registry_is_unique_and_routes_map_to_declared_codes(self):
        self.assertEqual(len(DECLARED_ERROR_CODES), len(set(DECLARED_ERROR_CODES)))
        self.assertEqual(set(DECLARED_ERROR_CODES), ERROR_CODES)
        for endpoint, status in (
            ("chat.get_chat", 404), ("jobs.get_chat_job", 409),
            ("transfers.receive_chat_transfer_route", 413),
        ):
            with self.subTest(endpoint=endpoint):
                self.assertIn(error_code_for(endpoint, status), ERROR_CODES)
