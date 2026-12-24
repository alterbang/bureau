import isolated_env
import os
import shlex
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from importlib.metadata import PackageNotFoundError
from unittest.mock import patch

from bureau.services.settings import SettingsService
from providers.registry import BUILTIN_PROVIDERS, ProviderRegistry


class ProviderSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM bureau_settings WHERE key LIKE 'provider_enabled_%'")
            db.commit()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def test_defaults_persistence_and_all_disabled(self):
        expected = dict.fromkeys(("copilot", "studio", "claude", "codex", "antigravity"), True)
        response = self.client.get("/api/providers/settings")
        self.assertEqual(response.json()["providers"], expected)
        self.assertIn("no-store", response.headers["Cache-Control"])
        for provider in expected:
            response = self.client.put(
                "/api/providers/settings", json={"provider": provider, "enabled": False}
            )
            self.assertEqual(response.status_code, 200)
            expected[provider] = False
            self.assertEqual(response.json()["providers"], expected)
        self.assertEqual(self.client.get("/api/providers/settings").json()["providers"], expected)
        response = self.client.put(
            "/api/providers/settings", json={"provider": "claude", "enabled": True}
        )
        self.assertTrue(response.json()["providers"]["claude"])

    def test_update_requirements_follow_only_enabled_python_sdk_providers(self):
        requirement_files = self.backend.active_update_requirement_files
        self.assertEqual(
            requirement_files(),
            [
                "requirements/base.txt",
                "requirements/copilot.txt",
                "requirements/claude.txt",
            ],
        )
        for provider in ("copilot", "claude"):
            self.client.put(
                "/api/providers/settings",
                json={"provider": provider, "enabled": False},
            )
        self.assertEqual(requirement_files(), ["requirements/base.txt"])

    def test_provider_catalog_separates_short_and_settings_labels(self):
        response = self.client.get("/api/providers")
        self.assertEqual(response.status_code, 200)
        providers = {provider["id"]: provider for provider in response.json()["providers"]}
        self.assertEqual(
            set(providers), {"copilot", "studio", "claude", "codex", "antigravity"},
        )
        self.assertEqual(
            providers["copilot"]["modes"],
            ["ask", "agent", "plan", "autopilot"],
        )
        self.assertIn("plan", providers["copilot"]["capabilities"])
        self.assertIn("transfer", providers["copilot"]["capabilities"])
        self.assertEqual(
            [(providers[provider]["label"], providers[provider]["short_label"])
             for provider in ("claude", "codex", "antigravity")],
            [
                ("Anthropic Claude", "Claude"),
                ("OpenAI Codex", "Codex"),
                ("Google Antigravity", "Antigravity"),
            ],
        )
        self.assertIsNone(providers["copilot"]["short_label"])
        self.assertIsNone(providers["studio"]["short_label"])
        self.assertEqual(
            providers["codex"]["labels"]["provider.codex.label"], "OpenAI Codex",
        )
        self.assertEqual(
            providers["codex"]["settings_schema"]["enabled"]["type"], "boolean",
        )

    def test_provider_catalog_uses_authenticated_local_icons(self):
        providers = self.client.get("/api/providers").json()["providers"]
        anonymous = isolated_env.test_client(self.backend)
        for provider in providers:
            with self.subTest(provider=provider["id"]):
                icon_url = provider["icon"]
                self.assertEqual(icon_url, f"/api/providers/{provider['id']}/icon")
                response = self.client.get(icon_url)
                self.assertEqual(response.status_code, 200)
                content_type = response.headers["Content-Type"].split(";", 1)[0]
                if content_type == "image/svg+xml":
                    self.assertIn(b"<svg", response.content)
                else:
                    self.assertEqual(content_type, "image/x-icon")
                    self.assertTrue(response.content.startswith(b"\x00\x00\x01\x00"))
                response.close()
                anonymous_response = anonymous.get(icon_url)
                self.assertEqual(anonymous_response.status_code, 401)
                anonymous_response.close()
                mono_url = provider["mono_icon"]
                self.assertEqual(mono_url, f"/api/providers/{provider['id']}/mono-icon")
                response = self.client.get(mono_url)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"<svg", response.content)
                response.close()
                anonymous_response = anonymous.get(mono_url)
                self.assertEqual(anonymous_response.status_code, 401)
                anonymous_response.close()
        self.assertEqual(
            self.client.get("/api/providers/unknown/icon").status_code, 404,
        )

    def test_rejects_invalid_and_unauthenticated_requests(self):
        for payload in ({}, {"provider": "other", "enabled": True},
                        {"provider": [], "enabled": True},
                        {"provider": "copilot", "enabled": 1},
                        {"provider": "cli", "enabled": False}):
            with self.subTest(payload=payload):
                self.assertEqual(self.client.put("/api/providers/settings", json=payload).status_code, 400)
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/providers/settings").status_code, 401)
        self.assertEqual(anonymous.put("/api/providers/settings", json={}).status_code, 401)

    def test_corrupt_persisted_value_is_reported(self):
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("INSERT INTO bureau_settings VALUES ('provider_enabled_copilot', 'invalid')")
            db.commit()
        self.assertEqual(self.client.get("/api/providers/settings").status_code, 503)

    def test_activation_validation_fails_without_persisting_the_change(self):
        response = self.client.put(
            "/api/providers/settings",
            json={"provider": "claude", "enabled": False},
        )
        self.assertEqual(response.status_code, 200)
        settings = self.backend.COMPONENTS["bureau.settings"]
        with patch.object(
            settings, "activation_error",
            side_effect=lambda provider: (
                "dipendenza mancante" if provider == "claude" else None
            ),
        ):
            response = self.client.put(
                "/api/providers/settings",
                json={"provider": "claude", "enabled": True},
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("dipendenza mancante", response.json()["error"])
        self.assertFalse(
            self.client.get("/api/providers/settings").json()["providers"]["claude"]
        )
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(
                settings.get(self.backend.get_db(), "provider_enabled_claude"),
                "0",
            )

    def test_missing_sdk_error_uses_service_python_and_constraints(self):
        executable = str(Path(self.home.name) / "virtual env" / "python")
        with (
            patch.object(
                self.backend, "version",
                side_effect=PackageNotFoundError("claude-agent-sdk"),
            ),
            patch.object(self.backend.sys, "executable", executable),
        ):
            error = self.backend.provider_activation_error("claude")
        self.assertIn("claude-agent-sdk", error)
        self.assertIn("-r requirements/claude.txt -c constraints.txt", error)
        quoted_executable = (
            subprocess.list2cmdline([executable])
            if os.name == "nt" else shlex.quote(executable)
        )
        self.assertIn(f"{quoted_executable} -m pip install", error)

    def test_enabled_provider_without_a_loaded_module_is_unavailable(self):
        registry = ProviderRegistry(BUILTIN_PROVIDERS)
        settings = SettingsService(
            providers=registry.ids(), provider_registry=registry,
        )
        with self.backend.DATABASE_SCOPE.open():
            error = settings.provider_enabled_error(
                self.backend.get_db(), "claude",
            )
        self.assertEqual(error[1], 503)
        self.assertEqual(
            error[0]["$bureau_message"],
            "api.providers.moduleUnavailable",
        )

    def test_legacy_copilot_chats_and_setting_migrate_without_changing_session_files(self):
        chat_id = str(uuid.uuid4())
        session_dir = Path(self.home.name) / ".copilot" / "session-state" / chat_id
        session_dir.mkdir(parents=True)
        transcript = session_dir / "events.jsonl"
        transcript.write_bytes(b'{"type":"user.message","data":{"content":"storica"}}\n')
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) "
                "VALUES (?, 'Chat esistente', '2026-01-01', 'cli')",
                (chat_id,),
            )
            db.execute(
                "INSERT INTO bureau_settings (key, value) "
                "VALUES ('provider_enabled_cli', '0')",
            )
            db.commit()
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            chat = db.execute(
                "SELECT id, provider FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
            setting = db.execute(
                "SELECT value FROM bureau_settings WHERE key = 'provider_enabled_copilot'",
            ).fetchone()
            self.assertEqual((chat["id"], chat["provider"]), (chat_id, "copilot"))
            self.assertEqual(setting["value"], "0")
            self.assertIsNone(db.execute(
                "SELECT 1 FROM bureau_settings WHERE key = 'provider_enabled_cli'",
            ).fetchone())
        self.assertEqual(transcript.read_bytes(),
                         b'{"type":"user.message","data":{"content":"storica"}}\n')
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT provider FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()["provider"], "copilot")

    def test_disabled_provider_blocks_new_and_existing_chat_but_allows_history(self):
        for provider in ("copilot", "studio", "claude", "codex", "antigravity"):
            with self.subTest(provider=provider):
                chat_id = str(uuid.uuid4())
                with self.backend.DATABASE_SCOPE.open():
                    db = self.backend.get_db()
                    db.execute(
                        "INSERT INTO chats (id, title, created_at, provider) VALUES (?, ?, ?, ?)",
                        (chat_id, "Chat", "2026-01-01", provider),
                    )
                    db.commit()
                self.client.put(
                    "/api/providers/settings", json={"provider": provider, "enabled": False}
                )
                self.assertEqual(self.client.post(
                    "/api/new-chat", json={"provider": provider}
                ).status_code, 409)
                response = self.client.post("/api/chat/stream", data={
                    "chat_id": chat_id, "message": "Ciao",
                    "permissions": "[]", "mode": "ask",
                })
                self.assertEqual(response.status_code, 409)
                self.assertIn("Provider is disabled", response.json()["error"])
                if provider == "studio":
                    self.assertEqual(self.client.get(f"/api/chats/{chat_id}").status_code, 200)

    def test_disabling_copilot_pauses_queued_messages_without_stopping_running_job(self):
        chat_id, job_id, item_id = (str(uuid.uuid4()) for _ in range(3))
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) VALUES (?, 'Chat', '2026', 'copilot')",
                (chat_id,),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, runner) "
                "VALUES (?, ?, 'running', ?, 'sdk')", (job_id, chat_id, os.getpid())
            )
            db.executemany(
                "INSERT INTO chat_queue (id, chat_id, content, status, request_json, "
                "owner_pid, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(item_id, chat_id, "ciao", "queued", "{}", os.getpid(),
                  time.time(), time.time())],
            )
            db.commit()
        self.client.put("/api/providers/settings", json={"provider": "copilot", "enabled": False})
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertEqual(db.execute(
                "SELECT status FROM chat_jobs WHERE id=?", (job_id,)
            ).fetchone()["status"], "running")
            self.assertEqual(db.execute(
                "SELECT status FROM chat_queue WHERE id=?", (item_id,)
            ).fetchone()["status"], "paused")
            db.execute("UPDATE chat_queue SET status='queued' WHERE id=?", (item_id,))
            db.commit()
        jobs = self.backend.COMPONENTS["bureau.jobs"]
        with patch.object(jobs, "launch_worker") as launch:
            self.backend.dispatch_next_queued_chat(chat_id)
            launch.assert_not_called()
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT status FROM chat_queue WHERE id=?", (item_id,)
            ).fetchone()["status"], "paused")
        self.assertEqual(self.client.post(
            f"/api/chats/{chat_id}/queue/{item_id}/resume", json={}
        ).status_code, 409)
        self.assertEqual(self.client.post(
            f"/api/chats/{chat_id}/queue", json={"request_id": str(uuid.uuid4()), "text": "ciao"}
        ).status_code, 409)
        self.assertEqual(self.client.post(
            f"/api/chat/jobs/{job_id}/steer", json={"request_id": str(uuid.uuid4()), "text": "ciao"}
        ).status_code, 409)
        self.client.put("/api/providers/settings", json={"provider": "copilot", "enabled": True})
        self.assertEqual(self.client.post(
            f"/api/chats/{chat_id}/queue/{item_id}/resume", json={}
        ).status_code, 202)

    def test_disabled_provider_blocks_plan_approval(self):
        chat_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider, pending_plan) "
                "VALUES (?, 'Chat', '2026', 'copilot', 'piano')", (chat_id,),
            )
            db.commit()
        self.client.put("/api/providers/settings", json={"provider": "copilot", "enabled": False})
        response = self.client.post("/api/chat/plan/approve", json={"chat_id": chat_id})
        self.assertEqual(response.status_code, 409)
        self.assertIn("Provider is disabled", response.json()["error"])

    def test_job_acceptance_rechecks_provider_and_reactivation(self):
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) VALUES (?, 'Chat', '2026', 'studio')",
                (chat_id,),
            )
            db.commit()
        self.client.put("/api/providers/settings", json={"provider": "studio", "enabled": False})
        jobs = self.backend.COMPONENTS["bureau.jobs"]
        with self.backend.DATABASE_SCOPE.open(), patch.object(
            jobs, "launch_worker", return_value=True
        ) as launch:
            response, status = self.backend.create_chat_job(
                {"request_id": job_id}, chat_id, lambda: (), (), ()
            )
            self.assertEqual(status, 409)
            launch.assert_not_called()
        self.client.put("/api/providers/settings", json={"provider": "studio", "enabled": True})
        with self.backend.DATABASE_SCOPE.open(), patch.object(
            jobs, "launch_worker", return_value=True
        ) as launch:
            response, status = self.backend.create_chat_job(
                {"request_id": job_id}, chat_id, lambda: (), (), ()
            )
            self.assertEqual(status, 202)
            launch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
