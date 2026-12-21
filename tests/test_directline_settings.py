import isolated_env
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from cryptography.fernet import Fernet


class DirectLineSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.backend.DIRECTLINE_SERVICE.delete_secret()
        self.backend.DIRECTLINE_SERVICE.secret_store.key_file.unlink(missing_ok=True)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "DELETE FROM bureau_settings WHERE key IN "
                "('autoname_runner', 'commit_message_runner', 'service_language')"
            )
            db.commit()
        self.client = isolated_env.test_client(self.backend, base_url="https://localhost")
        isolated_env.login(self.client)

    def test_secret_is_encrypted_and_never_returned(self):
        secret = "a-direct-line-secret-that-must-not-be-returned"
        response = self.client.post(
            "https://localhost/api/directline/settings",

            json={"secret": secret},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "configured": True})
        self.assertNotIn(secret, response.text)

        encrypted = self.backend.DIRECTLINE_SERVICE.secret_file.read_bytes()
        key = self.backend.DIRECTLINE_SERVICE.secret_store.key_file.read_bytes()
        self.assertNotIn(secret.encode(), encrypted)
        self.assertEqual(Fernet(key).decrypt(encrypted).decode(), secret)
        # I permessi POSIX non sono significativi su Windows.
        if os.name == "posix":
            self.assertEqual(
                self.backend.DIRECTLINE_SERVICE.secret_store.directory.stat().st_mode & 0o777,
                0o700,
            )
            self.assertEqual(
                self.backend.DIRECTLINE_SERVICE.secret_store.key_file.stat().st_mode & 0o777,
                0o600,
            )
            self.assertEqual(
                self.backend.DIRECTLINE_SERVICE.secret_file.stat().st_mode & 0o777,
                0o600,
            )

        status = self.client.get("/api/directline/settings")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json(), {"configured": True})
        self.assertEqual(status.headers["Cache-Control"], "private, no-store")
        self.assertNotIn(secret, status.text)

    def test_secret_write_and_removal_require_https(self):
        headers = {"Cookie": f"session={self.client.cookies['session']}"}
        write = self.client.post(
            "http://localhost/api/directline/settings",
            json={"secret": "secret-value"}, headers=headers,
        )
        remove = self.client.delete(
            "http://localhost/api/directline/settings", headers=headers,
        )
        self.assertEqual(write.status_code, 400)
        self.assertEqual(remove.status_code, 400)
        self.assertFalse(self.backend.DIRECTLINE_SERVICE.secret_file.exists())

    def test_invalid_secret_is_rejected(self):
        for payload in ({}, {"secret": "  "}, {"secret": "x" * 4097}, []):
            with self.subTest(payload_type=type(payload).__name__):
                response = self.client.post(
                    "https://localhost/api/directline/settings",

                    json=payload,
                )
                self.assertEqual(response.status_code, 400)
        self.assertFalse(self.backend.DIRECTLINE_SERVICE.secret_file.exists())

    def test_remove_secret_and_authentication(self):
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(
            anonymous.get("/api/directline/settings").status_code, 401
        )
        self.client.post(
            "https://localhost/api/directline/settings",

            json={"secret": "secret-value"},
        )
        response = self.client.delete(
            "https://localhost/api/directline/settings",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "configured": False})
        self.assertFalse(self.backend.DIRECTLINE_SERVICE.secret_file.exists())

    def test_autoname_runner_setting_is_authenticated_and_validated(self):
        response = self.client.get("/api/autoname/settings")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["runner"])
        providers = [
            {"id": "copilot", "label": "GitHub Copilot"},
            {"id": "studio", "label": "Copilot Studio"},
            {"id": "claude", "label": "Anthropic Claude"},
            {"id": "codex", "label": "OpenAI Codex"},
            {"id": "antigravity", "label": "Google Antigravity"},
        ]
        self.assertEqual(
            response.json()["tasks"],
            {
                "autoname": {
                    "label": "Title-generation provider",
                    "provider": None,
                    "providers": providers,
                },
                "commit_message": {
                    "label": "Commit-message provider",
                    "provider": None,
                    "providers": providers,
                },
            },
        )
        self.assertEqual(
            response.json()["service"],
            {
                "label": "Provider",
                "provider": None,
                "providers": providers,
                "language": None,
                "languages": ["en", "it"],
            },
        )
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")

        updated = self.client.put(
            "/api/autoname/settings",
            json={"task": "autoname", "provider": "studio"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            updated.json(),
            {"ok": True, "task": "autoname", "provider": "studio", "runner": "studio"},
        )

        updated_commit = self.client.put(
            "/api/autoname/settings",
            json={"task": "commit_message", "provider": "studio"},
        )
        self.assertEqual(updated_commit.status_code, 200)
        self.assertEqual(updated_commit.json()["task"], "commit_message")

        invalid = self.client.put(
            "/api/autoname/settings",
            json={"task": "autoname", "provider": "unknown"},
        )
        self.assertEqual(invalid.status_code, 400)
        invalid_task = self.client.put(
            "/api/autoname/settings",
            json={"task": "other", "provider": "studio"},
        )
        self.assertEqual(invalid_task.status_code, 400)
        self.assertEqual(self.client.get("/api/autoname/settings").json()["runner"], "studio")

        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/autoname/settings").status_code, 401)

    def test_service_task_setting_updates_both_task_providers(self):
        updated = self.client.put(
            "/api/autoname/settings",
            json={"task": "service", "provider": "studio"},
        )
        self.assertEqual(updated.status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            values = {
                row["key"]: row["value"]
                for row in db.execute(
                    "SELECT key, value FROM bureau_settings "
                    "WHERE key IN ('autoname_runner', 'commit_message_runner')"
                )
            }
        self.assertEqual(
            values,
            {
                "autoname_runner": "studio",
                "commit_message_runner": "studio",
            },
        )

        cleared = self.client.put(
            "/api/autoname/settings",
            json={"task": "service", "provider": None},
        )
        self.assertEqual(cleared.status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM bureau_settings "
                    "WHERE key IN ('autoname_runner', 'commit_message_runner')"
                ).fetchone()[0],
                0,
            )

    def test_service_task_requires_active_provider_and_can_be_unassigned(self):
        self.client.put(
            "/api/providers/settings",
            json={"provider": "studio", "enabled": False},
        )
        response = self.client.get("/api/autoname/settings")
        self.assertNotIn("studio", [p["id"] for p in response.json()["service"]["providers"]])
        unavailable = self.client.put(
            "/api/autoname/settings",
            json={"task": "autoname", "provider": "studio"},
        )
        self.assertEqual(unavailable.status_code, 400)

        self.client.put(
            "/api/providers/settings",
            json={"provider": "studio", "enabled": True},
        )
        self.client.put(
            "/api/autoname/settings",
            json={"task": "autoname", "provider": "studio"},
        )
        cleared = self.client.put(
            "/api/autoname/settings",
            json={"task": "autoname", "provider": None},
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertIsNone(self.client.get("/api/autoname/settings").json()["runner"])

    def test_commit_generation_requires_assigned_active_provider(self):
        service = self.backend.DIRECTLINE_SERVICE
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            with self.assertRaisesRegex(RuntimeError, "nessun provider assegnato"):
                service.generate_commit_message("diff", db)

            db.execute(
                "INSERT INTO bureau_settings (key, value) "
                "VALUES ('commit_message_runner', 'studio')"
            )
            db.execute(
                "INSERT INTO bureau_settings (key, value) "
                "VALUES ('provider_enabled_studio', '1')"
            )
            db.commit()
            with patch.object(
                service, "studio_prompt", return_value="Commit subject",
            ) as prompt:
                self.assertEqual(
                    service.generate_commit_message("diff", db),
                    "Commit subject",
                )
                prompt.assert_called_once()

            db.execute(
                "UPDATE bureau_settings SET value = '0' "
                "WHERE key = 'provider_enabled_studio'"
            )
            db.commit()
            with patch.object(service, "studio_prompt") as prompt:
                with self.assertRaisesRegex(RuntimeError, "è disattivato"):
                    service.generate_commit_message("diff", db)
                prompt.assert_not_called()

    def test_commit_generation_handles_fenced_subject_and_reports_invalid_output(self):
        service = self.backend.DIRECTLINE_SERVICE
        runner = Mock()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            with patch.object(service, "_service_task_module", return_value=runner):
                runner.prompt.return_value = "```text\nA short commit subject\n```"
                self.assertEqual(
                    service.generate_commit_message("diff", db),
                    "A short commit subject",
                )
                for response, key in (
                    ("", "api.git.generatedCommitInvalid"),
                    ("```\nfirst\nsecond\n```", "api.git.generatedCommitInvalid"),
                    ("A" * 73, "api.git.generatedCommitTooLong"),
                ):
                    with self.subTest(response=response):
                        runner.prompt.reset_mock()
                        runner.prompt.return_value = response
                        with self.assertRaises(self.backend.DirectLineError) as raised:
                            service.generate_commit_message("diff", db)
                        self.assertEqual(raised.exception.message["$bureau_message"], key)
                        runner.prompt.assert_called_once_with("diff")

    def test_service_prompts_follow_instance_language_and_are_sent_once(self):
        service = self.backend.DIRECTLINE_SERVICE
        messages = [
            {"role": "user", "content": "Add the language selector"},
            {"role": "bot", "content": "I will add it to settings."},
        ]
        runner = Mock()
        runner.prompt.return_value = "Add language selector"
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            for language, expected_phrase in (
                ("it", "in italiano"), ("en", "in English"),
            ):
                with self.subTest(language=language):
                    self.backend.LOCALE_SERVICE.set_instance_language(db, language)
                    runner.prompt.reset_mock()
                    with patch.object(
                        service, "autoname_messages", return_value=messages,
                    ), patch.object(
                        service, "_service_task_module", return_value=runner,
                    ), patch.object(service, "rename_autonamed_chat") as rename:
                        title = service.autoname(db, "chat-id", "studio")
                    self.assertEqual(title, "Add language selector")
                    sent_autoname = runner.prompt.call_args.args[0]
                    self.assertIn(expected_phrase, sent_autoname)
                    self.assertEqual(runner.prompt.call_count, 1)
                    rename.assert_called_once()

                    runner.prompt.reset_mock()
                    commit_prompt = self.backend.build_git_commit_prompt(
                        "Diff staged:\nchange", db,
                    )
                    with patch.object(
                        service, "_service_task_module", return_value=runner,
                    ):
                        service.generate_commit_message(commit_prompt, db)
                    self.assertIn(expected_phrase, commit_prompt)
                    self.assertIn("72", commit_prompt)
                    self.assertGreater(commit_prompt.rindex("72"), commit_prompt.index("Diff staged"))
                    runner.prompt.assert_called_once_with(commit_prompt)

    def test_service_language_independent_of_interface_and_persistent(self):
        self.assertEqual(self.client.put("/api/language", json={"language": "it"}).status_code, 200)
        response = self.client.put("/api/autoname/settings", json={
            "task": "service_language", "language": "en",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/autoname/settings").json()["service"]["language"], "en")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertEqual(self.backend.LOCALE_SERVICE.instance_language(db), "it")
            service = self.backend.DIRECTLINE_SERVICE
            runner = Mock()
            runner.prompt.return_value = "Title"
            with patch.object(service, "autoname_messages", return_value=[
                {"role": "user", "content": "ciao"},
            ]), patch.object(service, "_service_task_module", return_value=runner), patch.object(
                service, "rename_autonamed_chat",
            ):
                service.autoname(db, "chat", "studio")
            self.assertIn("in English", runner.prompt.call_args.args[0])
            self.assertIn("in English", self.backend.build_git_commit_prompt("diff", db))
            self.assertIn("in English", self.backend.build_git_release_prompt("v1.0.0", "", "change", db))
            self.assertIn("in English", self.backend.build_git_commit_revision_prompt('"draft"', '"shorter"', db))
            self.assertIn("in English", self.backend.build_git_release_revision_prompt('"draft"', '"shorter"', db))
        self.assertEqual(self.client.put("/api/autoname/settings", json={
            "task": "service_language", "language": "it",
        }).status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertIn("in italiano", self.backend.build_git_commit_prompt("diff", db))
            self.assertIn("in italiano", self.backend.build_git_release_prompt("v1.0.0", "", "change", db))
            self.assertIn("in italiano", self.backend.build_git_commit_revision_prompt('"draft"', '"shorter"', db))
            self.assertIn("in italiano", self.backend.build_git_release_revision_prompt('"draft"', '"shorter"', db))
            self.assertIn("Riepilogo", self.backend.build_git_commit_diff_context("diff", "summary", db))
        self.assertEqual(self.client.put("/api/autoname/settings", json={
            "task": "service_language", "language": "en",
        }).status_code, 200)
        invalid = self.client.put("/api/autoname/settings", json={
            "task": "service_language", "language": "xx",
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.client.put("/api/autoname/settings", json={
            "task": "service_language",
        }).status_code, 400)
        self.assertEqual(self.client.get("/api/autoname/settings").json()["service"]["language"], "en")
        self.assertEqual(self.client.put("/api/autoname/settings", json={
            "task": "service_language", "language": None,
        }).status_code, 200)
        self.assertIsNone(self.client.get("/api/autoname/settings").json()["service"]["language"])


if __name__ == "__main__":
    unittest.main()
