import isolated_env
import asyncio
import ast
import json
import re
import shutil
import sqlite3
import string
import tempfile
import threading
import unittest
import uuid
from contextlib import closing
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bureau.core.service_result import LocalizedRuntimeError, localized_message
from bureau.services.locales import LocaleService
from bureau.web.http import localize_error_fields
from providers.registry import BUILTIN_PROVIDERS


ROOT = Path(__file__).resolve().parents[1]


class LocaleServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.core = self.root / "core"
        self.provider = self.root / "provider"
        self.core.mkdir()
        self.provider.mkdir()
        (self.core / "it.json").write_text(json.dumps({
            "hello": "Ciao {name}",
            "items": {"one": "{count} elemento", "other": "{count} elementi"},
        }), encoding="utf-8")
        (self.core / "en.json").write_text(json.dumps({
            "hello": "Hello {name}",
            "items": {"one": "{count} item", "other": "{count} items"},
        }), encoding="utf-8")
        (self.provider / "it.json").write_text(
            json.dumps({"provider.sample.label": "Esempio"}), encoding="utf-8",
        )
        (self.provider / "en.json").write_text(
            json.dumps({"provider.sample.label": "Sample"}), encoding="utf-8",
        )
        self.service = LocaleService(self.core, [self.provider])

    def test_discovers_languages_negotiates_regional_tags_and_composes_modules(self):
        self.assertEqual(self.service.available_languages(), ("en", "it"))
        self.assertEqual(self.service.accept_language("fr-CA, it-IT;q=0.8"), "it")
        self.assertEqual(self.service.accept_language("en-US,en;q=0.9"), "en")
        self.assertEqual(self.service.accept_language("fr;q=0.7"), "en")
        self.assertEqual(self.service.accept_language("*;q=1, it;q=0.5"), "en")
        self.assertEqual(self.service.accept_language("en;q=0, *;q=1"), "it")
        self.assertEqual(self.service.accept_language("*;q=0, it;q=0.5"), "it")
        self.assertEqual(
            self.service.catalog("it")["provider.sample.label"], "Esempio",
        )

    def test_translation_requires_exact_parameters_and_fails_for_missing_keys(self):
        self.assertEqual(
            self.service.translate("hello", "en", {"name": "Bureau"}),
            "Hello Bureau",
        )
        self.assertEqual(
            self.service.translate("items", "it", {"count": 1}), "1 elemento",
        )
        self.assertEqual(
            self.service.translate("items", "it", {"count": 3}), "3 elementi",
        )
        with self.assertRaisesRegex(ValueError, "parametri"):
            self.service.translate("hello", "en", {})
        with self.assertRaisesRegex(KeyError, "chiave di traduzione"):
            self.service.translate("missing", "en")
        with self.assertRaisesRegex(TypeError, "parametri"):
            self.service.translate("hello", "en", [])

    def test_nested_localized_messages_are_resolved_in_error_parameters(self):
        response = localize_error_fields(
            {
                "error": localized_message(
                    "hello",
                    {"name": localized_message("hello", {"name": "Bureau"})},
                ),
            },
            lambda key, parameters: self.service.translate(
                key, "en", parameters,
            ),
        )
        self.assertEqual(response, {"error": "Hello Hello Bureau"})

    def test_discovers_a_new_language_without_code_changes(self):
        (self.core / "zz.json").write_text(
            json.dumps({
                "hello": "Hallo {name}",
                "items": {"one": "{count} item", "other": "{count} items"},
            }), encoding="utf-8",
        )
        (self.provider / "zz.json").write_text(
            json.dumps({"provider.sample.label": "Sample ZZ"}), encoding="utf-8",
        )
        self.assertIn("zz", self.service.available_languages())
        self.assertEqual(
            self.service.translate("hello", "zz", {"name": "Bureau"}),
            "Hallo Bureau",
        )
        self.assertEqual(self.service.catalog("zz")["provider.sample.label"], "Sample ZZ")

    def test_provider_directories_may_be_absent_and_collisions_are_rejected(self):
        without_provider = LocaleService(self.core, [self.root / "missing"])
        self.assertEqual(without_provider.catalog("en")["hello"], "Hello {name}")
        (self.provider / "en.json").write_text(
            json.dumps({"hello": "Collision"}), encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.service.catalog("en")

    def test_duplicate_keys_inside_a_catalogue_are_rejected(self):
        (self.core / "en.json").write_text(
            '{"hello":"Hello","hello":"Hi"}', encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "duplicata"):
            self.service.catalog("en")

    def test_concurrent_first_access_persists_one_supported_language(self):
        db_path = self.root / "bureau.db"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("CREATE TABLE bureau_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        barrier = threading.Barrier(8)
        results = []
        failures = []

        def initialize(index):
            try:
                with closing(sqlite3.connect(db_path, timeout=5)) as db, db:
                    db.row_factory = sqlite3.Row
                    barrier.wait()
                    results.append(self.service.initialize_instance_language(
                        db, "it-IT" if index % 2 else "en-US",
                    ))
            except BaseException as exc:
                failures.append(exc)

        threads = [
            threading.Thread(target=initialize, args=(index,)) for index in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(failures, [])
        self.assertEqual(len(set(results)), 1)
        with closing(sqlite3.connect(db_path)) as db, db:
            row = db.execute(
                "SELECT value FROM bureau_settings WHERE key = 'language'"
            ).fetchone()
        self.assertEqual(row[0], results[0])


class LocaleRoutesTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.backend = isolated_env.create_test_backend(self, home=self.home.name)
        self.client = isolated_env.test_client(
            self.backend, base_url="https://localhost",
        )

    def test_sse_translates_only_generated_attachment_title(self):
        async def collect(language):
            async def events():
                yield self.backend.sse({
                    "type": "chat_created", "chat_id": "one",
                    "title": localized_message("chat.attachment.title"),
                    "_bureau_localize_title": True,
                })
                yield self.backend.sse({
                    "type": "chat_created", "chat_id": "two",
                    "title": "File allegato",
                })

            return [
                json.loads(event.removeprefix("data: ").strip())
                async for event in self.backend.localize_sse_events(events(), language)
            ]

        english = asyncio.run(collect("en"))
        italian = asyncio.run(collect("it"))
        self.assertEqual(english[0]["title"], "Attached file")
        self.assertEqual(italian[0]["title"], "File allegato")
        self.assertNotIn("_bureau_localize_title", english[0])
        self.assertEqual(english[1]["title"], "File allegato")

    def test_sdk_startup_errors_remain_localizable_in_job_events(self):
        from providers.claude.stream import stream_async as claude_stream
        from providers.copilot.stream import stream_async as copilot_stream

        def fail():
            raise LocalizedRuntimeError("api.statistics.copilotUnavailable")

        async def collect():
            copilot = copilot_stream(
                None, "", "chat", "auto", False, (),
                manager=SimpleNamespace(connection=SimpleNamespace(start=fail)),
                run_db=None, mark_auto_model_response=None, latest_message_usage=None,
                cleanup_job_files=lambda _: None, sse=self.backend.sse,
                logger=self.backend.LOGGER, job_id="job",
            )
            claude = claude_stream(
                SimpleNamespace(is_new=True, chat_id="chat"), "", (),
                manager=SimpleNamespace(start=fail), run_db=None,
                job_id="job", sse=self.backend.sse, logger=self.backend.LOGGER,
            )
            return [
                json.loads(event.removeprefix("data: ").strip())
                for stream in (copilot, claude) async for event in stream
            ]

        events = asyncio.run(collect())
        self.assertEqual(len(events), 2)
        for event in events:
            self.assertEqual(
                event["error"], localized_message("api.statistics.copilotUnavailable"),
            )

    def test_public_catalog_uses_accept_language_without_saving_anonymous_choice(self):
        response = self.client.get(
            "/api/locales", headers={"Accept-Language": "it-IT,it;q=0.9"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["language"], "it")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        with self.backend.DATABASE_SCOPE.open():
            saved = self.backend.get_db().execute(
                "SELECT value FROM bureau_settings WHERE key = 'language'"
            ).fetchone()
        self.assertIsNone(saved)

    def test_metadata_and_image_errors_follow_instance_language(self):
        isolated_env.login(self.client)
        chat_id = str(uuid.uuid4())
        english = self.client.put(
            f"/api/chats/{chat_id}/pin", json={"pinned": "invalid"},
        )
        self.assertEqual(english.status_code, 400)
        self.assertEqual(english.json()["error"], "Invalid pin value")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.put(
            f"/api/chats/{chat_id}/pin", json={"pinned": "invalid"},
        )
        self.assertEqual(italian.status_code, 400)
        self.assertEqual(italian.json()["error"], "Valore pin non valido")
        self.assertEqual(english.json()["code"], italian.json()["code"])
        image = self.client.get(f"/api/chats/{chat_id}/images/missing.png")
        self.assertEqual(image.status_code, 404)
        self.assertEqual(image.json()["error"], "Immagine non trovata")

    def test_skill_validation_error_uses_instance_language(self):
        isolated_env.login(self.client)
        english = self.client.post("/api/skills/add", json={"source": ""})
        self.assertEqual(english.status_code, 400)
        self.assertEqual(english.json()["error"], "Invalid skill source")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.post("/api/skills/add", json={"source": ""})
        self.assertEqual(italian.status_code, 400)
        self.assertEqual(italian.json()["error"], "Origine della skill non valida")
        self.assertEqual(english.json()["code"], italian.json()["code"])

    def test_attachment_validation_error_follows_instance_language(self):
        isolated_env.login(self.client)
        english = self.client.post(
            "/api/chat/stream", data={"message": "test"},
            files={"files": ("empty.txt", b"")},
        )
        self.assertEqual(english.status_code, 400)
        self.assertEqual(english.json()["error"], "Empty file")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.post(
            "/api/chat/stream", data={"message": "test"},
            files={"files": ("empty.txt", b"")},
        )
        self.assertEqual(italian.status_code, 400)
        self.assertEqual(italian.json()["error"], "File vuoto")
        self.assertEqual(english.json()["code"], italian.json()["code"])

    def test_transfer_host_validation_follows_instance_language(self):
        isolated_env.login(self.client)
        chat_id = str(uuid.uuid4())
        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", "t" * 64):
            english = self.client.post(
                f"/api/chats/{chat_id}/send", json={"host": "https://example.org"},
            )
            self.client.put("/api/language", json={"language": "it"})
            italian = self.client.post(
                f"/api/chats/{chat_id}/send", json={"host": "https://example.org"},
            )
        self.assertEqual(english.status_code, 400)
        self.assertEqual(italian.status_code, 400)
        self.assertIn("without a scheme or port", english.json()["error"])
        self.assertIn("senza schema o porta", italian.json()["error"])
        self.assertEqual(english.json()["code"], italian.json()["code"])

    def test_manifest_uses_persisted_language_or_anonymous_accept_language(self):
        description = self.backend.LOCALE_SERVICE.translate("manifest.description", "it")
        manifest = self.client.get(
            "/manifest.webmanifest", headers={"Accept-Language": "it-IT"},
        )
        self.assertEqual(manifest.json()["description"], description)
        self.assertEqual(manifest.headers["Cache-Control"], "no-store")
        self.client.post(
            "/api/login", json={"password": isolated_env.TEST_PASSWORD},
            headers={"Accept-Language": "it-IT"},
        )
        manifest = self.client.get(
            "/manifest.webmanifest", headers={"Accept-Language": "en-US"},
        )
        self.assertEqual(manifest.json()["description"], description)

    def test_first_login_persists_preference_and_change_is_authenticated_and_validated(self):
        response = self.client.post(
            "/api/login", json={"password": isolated_env.TEST_PASSWORD},
            headers={"Accept-Language": "it-IT"},
        )
        self.assertEqual(response.status_code, 200, response.json())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertEqual(
                db.execute(
                    "SELECT value FROM bureau_settings WHERE key = 'language'"
                ).fetchone()["value"], "it",
            )
        response = self.client.get(
            "/api/locales", headers={"Accept-Language": "en-US"},
        )
        self.assertEqual(response.json()["language"], "it")

        changed = self.client.put(
            "/api/language", json={"language": "en-US"},
        )
        self.assertEqual(changed.status_code, 200, changed.json())
        self.assertEqual(changed.json()["language"], "en")
        invalid = self.client.put("/api/language", json={"language": "fr"})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(
            self.client.get("/api/locales").json()["language"], "en",
        )
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM bureau_settings WHERE key = 'language'")
            db.commit()
        initialized = self.client.get(
            "/api/locales", headers={"Accept-Language": "it-IT"},
        )
        self.assertEqual(initialized.json()["language"], "it")
        second_backend = isolated_env.create_test_backend(
            self, home=self.home.name,
        )
        second_client = isolated_env.test_client(
            second_backend, base_url="https://localhost",
        )
        self.assertEqual(
            second_client.get(
                "/api/locales", headers={"Accept-Language": "en-US"},
            ).json()["language"],
            "it",
        )

    def test_provider_catalog_labels_follow_instance_language(self):
        isolated_env.login(self.client)
        english = self.client.get("/api/providers").json()["providers"]
        codex = next(item for item in english if item["id"] == "codex")
        self.assertEqual(codex["label"], "OpenAI Codex")
        self.assertEqual(codex["mode_labels"]["ask"], "Ask (read-only)")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get("/api/providers").json()["providers"]
        codex = next(item for item in italian if item["id"] == "codex")
        self.assertEqual(codex["mode_labels"]["ask"], "Ask (sola lettura)")

    def test_missing_sdk_errors_follow_instance_language(self):
        isolated_env.login(self.client)
        copilot = self.backend.PROVIDER_REGISTRY.adapter("copilot")
        claude = self.backend.PROVIDER_REGISTRY.adapter("claude")
        with (
            patch.object(copilot, "package_version", side_effect=PackageNotFoundError),
            patch.object(claude, "package_version", side_effect=PackageNotFoundError),
        ):
            english = self.client.get("/api/claude/settings").json()
            creation = self.client.post("/api/new-chat", json={"provider": "claude"})
            self.client.put("/api/language", json={"language": "it"})
            italian = self.client.get("/api/claude/settings").json()
        self.assertIn("SDK is not installed", english["copilot_error"])
        self.assertIn("SDK non installato", italian["copilot_error"])
        self.assertIn("Claude Agent SDK is not installed", english["sdk_error"])
        self.assertIn("Claude Agent SDK non installato", italian["sdk_error"])
        self.assertEqual(creation.status_code, 409)
        self.assertEqual(creation.json()["error"], english["sdk_error"])

    def test_runtime_failures_remain_localizable_in_provider_status(self):
        isolated_env.login(self.client)
        copilot = self.backend.PROVIDER_REGISTRY.adapter("copilot")
        claude = self.backend.PROVIDER_REGISTRY.adapter("claude")
        with (
            patch.object(copilot, "package_version", return_value="1"),
            patch.object(claude, "package_version", return_value="1"),
            patch.object(self.backend, "copilot_cli_version", return_value="1"),
            patch.object(self.backend.sdk_manager, "failure", localized_message(
                "provider.copilot.error.unreconciled",
            )),
            patch.object(self.backend.claude_manager, "failure", localized_message(
                "provider.claude.error.closeUnconfirmed",
            )),
        ):
            english = self.client.get("/api/claude/settings").json()
            self.client.put("/api/language", json={"language": "it"})
            italian = self.client.get("/api/claude/settings").json()
        self.assertIn("restart the service", english["copilot_error"])
        self.assertIn("restart the service", english["sdk_error"])
        self.assertIn("riavvia il servizio", italian["copilot_error"])
        self.assertIn("riavvia il servizio", italian["sdk_error"])

    def test_provider_catalog_uses_declared_translation_keys(self):
        isolated_env.login(self.client)
        registry = self.backend.PROVIDER_REGISTRY
        provider = next(
            item for item in registry.public_catalog() if item["id"] == "codex"
        )
        provider["mode_labels"] = {"custom": "provider.codex.ask_mode"}
        provider["labels"]["custom_label"] = "provider.codex.short_label"
        with patch.object(registry, "public_catalog", return_value=[provider]):
            response = self.client.get("/api/providers")
        self.assertEqual(response.status_code, 200)
        item = response.json()["providers"][0]
        self.assertEqual(item["mode_labels"]["custom"], "Ask (read-only)")
        self.assertEqual(item["labels"]["custom_label"], "Codex")

    def test_login_and_catalog_do_not_require_provider_modules(self):
        registry = self.backend.PROVIDER_REGISTRY
        with patch.object(registry, "module", return_value=None):
            anonymous = self.client.get(
                "/api/locales", headers={"Accept-Language": "it-IT"},
            )
            login = self.client.post(
                "/api/login", json={"password": isolated_env.TEST_PASSWORD},
                headers={"Accept-Language": "it-IT"},
            )
            catalog = self.client.get("/api/providers")
        self.assertEqual(anonymous.status_code, 200)
        self.assertEqual(anonymous.json()["language"], "it")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(catalog.status_code, 200)
        self.assertTrue(catalog.json()["providers"])

    def test_missing_provider_status_does_not_require_its_catalog(self):
        isolated_env.login(self.client)
        registry = self.backend.PROVIDER_REGISTRY
        locale_service = self.backend.LOCALE_SERVICE
        without_providers = tuple(
            path for path in locale_service.provider_directories
            if path.parent.name not in {"claude", "codex"}
        )
        with (
            patch.object(registry, "module", return_value=None),
            patch.object(locale_service, "provider_directories", without_providers),
        ):
            claude = self.client.get("/api/claude/settings")
            codex = self.client.get("/api/codex/settings")
        self.assertEqual(claude.status_code, 200)
        self.assertEqual(claude.json()["sdk_error"], "Claude module is unavailable")
        self.assertEqual(codex.status_code, 200)
        self.assertEqual(codex.json()["error"], "Codex provider module is unavailable")

    def test_saved_job_messages_are_localized_on_read_without_rewriting_external_text(self):
        response = self.client.post(
            "/api/login", json={"password": isolated_env.TEST_PASSWORD},
            headers={"Accept-Language": "it-IT"},
        )
        self.assertEqual(response.status_code, 200)
        chat_id, bureau_job, legacy_job, external_job = (
            str(uuid.uuid4()) for _ in range(4)
        )
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at) VALUES (?, ?, ?)",
                (chat_id, "Test", "2026-01-01"),
            )
            for job_id, result in (
                (bureau_job, {
                    "type": "error", "chat_id": chat_id,
                    "error_key": "job.interrupted", "error_params": {},
                    "code": "job.failed",
                }),
                (legacy_job, {
                    "type": "error", "chat_id": chat_id,
                    "error": (
                        "elaborazione interrotta dal riavvio del server; "
                        "controlla la cronologia prima di riprovare"
                    ),
                    "code": "job.failed",
                }),
                (external_job, {
                    "type": "error", "chat_id": chat_id,
                    "error": "Provider output: connection refused",
                    "code": "job.failed",
                }),
            ):
                db.execute(
                    "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, result) "
                    "VALUES (?, ?, 'error', 1, ?)",
                    (job_id, chat_id, json.dumps(result)),
                )
            progress = {
                "content": "Provider output: server restart",
                "tools": [{
                    "label": localized_message("api.chat.modePermissionsMismatch"),
                    "message": "External diagnostic",
                }],
                "thoughts": [],
            }
            db.execute(
                "UPDATE chat_jobs SET progress = ? WHERE id = ?",
                (json.dumps(progress), bureau_job),
            )
            db.commit()
        italian = self.client.get(f"/api/chat/jobs/{bureau_job}").json()
        self.assertIn("riavvio", italian["result"]["error"])
        self.assertEqual(
            italian["progress"]["tools"][0]["label"],
            "Modalità e autorizzazioni chat non corrispondono",
        )
        legacy_italian = self.client.get(f"/api/chat/jobs/{legacy_job}").json()
        self.assertIn("riavvio", legacy_italian["result"]["error"])
        self.client.put("/api/language", json={"language": "en"})
        english = self.client.get(f"/api/chat/jobs/{bureau_job}").json()
        self.assertIn("server restart", english["result"]["error"])
        self.assertEqual(
            english["progress"]["tools"][0]["label"],
            "Chat mode and permissions do not match",
        )
        self.assertEqual(english["progress"]["content"], progress["content"])
        self.assertEqual(
            english["progress"]["tools"][0]["message"], "External diagnostic",
        )
        legacy_english = self.client.get(f"/api/chat/jobs/{legacy_job}").json()
        self.assertIn("server restart", legacy_english["result"]["error"])
        external = self.client.get(f"/api/chat/jobs/{external_job}").json()
        self.assertEqual(external["result"]["error"], "Provider output: connection refused")
        with self.backend.DATABASE_SCOPE.open():
            raw_rows = self.backend.get_db().execute(
                "SELECT result FROM chat_jobs WHERE id IN (?, ?) ORDER BY id",
                (bureau_job, legacy_job),
            ).fetchall()
        self.assertEqual(len(raw_rows), 2)
        self.assertTrue(any("error_key" in row["result"] for row in raw_rows))
        self.assertTrue(any("riavvio del server" in row["result"] for row in raw_rows))
        restarted_backend = isolated_env.create_test_backend(
            self, home=self.home.name,
        )
        restarted_client = isolated_env.test_client(
            restarted_backend, base_url="https://localhost",
        )
        restarted_client.post(
            "/api/login", json={"password": isolated_env.TEST_PASSWORD},
            headers={"Accept-Language": "it-IT"},
        )
        after_restart = restarted_client.get(
            f"/api/chat/jobs/{bureau_job}",
        ).json()
        self.assertIn("server restart", after_restart["result"]["error"])
        self.assertEqual(after_restart["progress"], english["progress"])
        with restarted_backend.DATABASE_SCOPE.open():
            saved = restarted_backend.get_db().execute(
                "SELECT result, progress FROM chat_jobs WHERE id = ?", (bureau_job,),
            ).fetchone()
        self.assertIn('"error_key": "job.interrupted"', saved["result"])
        self.assertEqual(json.loads(saved["progress"]), progress)


class RepositoryCatalogTests(unittest.TestCase):
    def test_catalog_checks_reject_missing_unused_and_wrong_parameters(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("bureau", "providers", "static"):
                shutil.copytree(
                    ROOT / name, root / name,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
            shutil.copy2(ROOT / "service_updates.py", root / "service_updates.py")
            catalogs = {
                language: root / "bureau" / "locales" / f"{language}.json"
                for language in ("en", "it")
            }
            originals = {language: path.read_text(encoding="utf-8")
                         for language, path in catalogs.items()}
            with patch(f"{__name__}.ROOT", root):
                checker = RepositoryCatalogTests()
                missing = json.loads(originals["en"])
                del missing["api.invalidJson"]
                catalogs["en"].write_text(json.dumps(missing), encoding="utf-8")
                with self.assertRaises(AssertionError):
                    checker.test_checked_in_catalogues_have_matching_keys_and_placeholders()
                catalogs["en"].write_text(originals["en"], encoding="utf-8")

                for language, path in catalogs.items():
                    unused = json.loads(originals[language])
                    unused["test.unused.key"] = "unused"
                    path.write_text(json.dumps(unused), encoding="utf-8")
                with self.assertRaises(AssertionError):
                    checker.test_checked_in_catalogues_have_matching_keys_and_placeholders()
                for language, path in catalogs.items():
                    path.write_text(originals[language], encoding="utf-8")

                source = root / "bureau" / "web" / "http.py"
                text = source.read_text(encoding="utf-8")
                old = 'localized_message("api.invalidJson")'
                self.assertEqual(text.count(old), 1)
                source.write_text(
                    text.replace(old, 'localized_message("api.invalidJson", {"wrong": 1})'),
                    encoding="utf-8",
                )
                with self.assertRaises(AssertionError):
                    checker.test_static_python_message_parameters_match_catalog()

    def test_static_python_message_parameters_match_catalog(self):
        service = LocaleService(
            ROOT / "bureau" / "locales",
            sorted((ROOT / "providers").glob("*/locales")),
        )
        catalog = service.catalog("en")
        functions = {
            "localized_message", "localized_api_error", "LocalizedValueError",
            "LocalizedRuntimeError", "LocalizedTimeoutError", "LocalizedProviderError",
            "LocalizedStatisticsSessionBusy",
            "LocalizedDirectLineError", "LocalizedGitHubAuthError",
            "LocalizedCopilotUsageError", "LocalizedUpdatePreconditionError", "translate",
        }
        for directory in (ROOT / "bureau", ROOT / "providers", ROOT / "service_updates.py"):
            for path in ([directory] if directory.is_file() else directory.rglob("*.py")):
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in ast.walk(tree):
                    if (
                        not isinstance(node, ast.Call)
                        or not isinstance(node.func, ast.Name)
                        or node.func.id not in functions
                        or not node.args
                        or not isinstance(node.args[0], ast.Constant)
                        or not isinstance(node.args[0].value, str)
                    ):
                        continue
                    key = node.args[0].value
                    with self.subTest(path=path, line=node.lineno, key=key):
                        self.assertIn(key, catalog)
                        parameters = next(
                            (item.value for item in node.keywords
                             if item.arg == "parameters"),
                            None,
                        )
                        if (
                            parameters is None and len(node.args) > 1
                            and node.func.id != "localized_api_error"
                        ):
                            parameters = node.args[1]
                        if parameters is not None and not isinstance(parameters, ast.Dict):
                            continue
                        if parameters is not None and any(
                            not isinstance(item, ast.Constant)
                            or not isinstance(item.value, str)
                            for item in parameters.keys
                        ):
                            continue
                        actual = (
                            {item.value for item in parameters.keys}
                            if parameters is not None else set()
                        )
                        value = catalog[key]
                        values = value.values() if isinstance(value, dict) else [value]
                        expected = {
                            name for text in values
                            for _, name, _, _ in string.Formatter().parse(text)
                            if name
                        }
                        self.assertEqual(actual, expected)

    def test_checked_in_catalogues_have_matching_keys_and_placeholders(self):
        provider_roots = sorted((ROOT / "providers").glob("*/locales"))
        service = LocaleService(ROOT / "bureau" / "locales", provider_roots)
        catalogs = {
            language: service.catalog(language)
            for language in service.available_languages()
        }
        self.assertTrue({"en", "it"} <= set(catalogs))
        for language, catalog in catalogs.items():
            self.assertEqual(set(catalogs["en"]), set(catalog), language)
        for language in ("en", "it"):
            self.assertGreaterEqual(
                len(catalogs[language]["chat.thinkingPhrases"].split("|")), 50,
                language,
            )
        for key in catalogs["en"]:
            reference = catalogs["en"][key]
            reference_values = reference.values() if isinstance(reference, dict) else [reference]
            reference_parameters = [
                set(re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", value))
                for value in reference_values
            ]
            self.assertTrue(all(
                parameters == reference_parameters[0] for parameters in reference_parameters
            ), key)
            for language, catalog in catalogs.items():
                value = catalog[key]
                self.assertEqual(isinstance(value, dict), isinstance(reference, dict), key)
                values = value.values() if isinstance(value, dict) else [value]
                for text in values:
                    self.assertEqual(
                        set(re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", text)),
                        reference_parameters[0], f"{language}: {key}",
                    )

        source = "\n".join(
            path.read_text(encoding="utf-8")
            for directory in (ROOT / "bureau", ROOT / "providers", ROOT / "static")
            for path in directory.rglob("*")
            if path.is_file() and path.suffix in {".py", ".js", ".html"}
            and "locales" not in path.parts
        )
        source += "\n" + (ROOT / "service_updates.py").read_text(encoding="utf-8")
        references = set(re.findall(
            r'data-i18n="([^"]+)"', source,
        ))
        for attributes in re.findall(r'data-i18n-attr="([^"]+)"', source):
            references.update(
                value.split("=", 1)[1].strip()
                for value in attributes.split(";")
                if "=" in value
            )
        references.update(re.findall(
            r'(?:bureauI18n|LOCALE_SERVICE|i18n)\.t(?:ranslate)?\(\s*["\']([^"\']+)["\']',
            source,
        ))
        references.update(re.findall(
            r'(?:localized_message|localized_api_error|LocalizedValueError|'
            r'LocalizedRuntimeError|LocalizedTimeoutError|LocalizedProviderError|'
            r'LocalizedDirectLineError|LocalizedStatisticsSessionBusy|PushDeliveryError|'
            r'LocalizedGitHubAuthError|LocalizedCopilotUsageError|LocalizedUpdatePreconditionError)'
            r'\(\s*["\']([^"\']+)["\']',
            source,
        ))
        references.update(re.findall(
            r'["\'](?:error_key|warning_key)["\']\s*:\s*["\']([^"\']+)["\']',
            source,
        ))
        references.update(re.findall(
            r'\blabelKey:\s*["\']([^"\']+)["\']',
            source,
        ))
        for provider in BUILTIN_PROVIDERS:
            if provider.label_key:
                references.add(provider.label_key)
            references.update(value for _, value in provider.labels)
            references.update(value for _, value in provider.mode_labels)
            references.update(
                schema["label"] for _, schema in provider.settings_schema
                if "label" in schema
            )
        references.update({
            "settings.task.autoname", "settings.task.commit_message",
        })
        self.assertLessEqual(
            references, set(catalogs["en"]),
            f"riferimenti senza traduzione: {sorted(references - set(catalogs['en']))}",
        )
        generated_references = {
            "settings.task.autoname": "settings.task.{task_name}",
            "settings.task.commit_message": "settings.task.{task_name}",
            "rewind.warning.preview": '"warning_key": "rewind.warning.preview"',
        }
        for key in catalogs["en"]:
            with self.subTest(key=key):
                self.assertTrue(
                    generated_references.get(key, key) in source,
                    f"chiave inutilizzata o non referenziata: {key}",
                )


if __name__ == "__main__":
    unittest.main()
