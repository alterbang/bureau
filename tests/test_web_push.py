import isolated_env
import base64
import concurrent.futures
import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import http_ece
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from pywebpush import WebPushException

from bureau.core.service_result import localized_message
from bureau.services.web_push import WebPushService


ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"X-Bureau-Request": "1"}
BASE_URL = "https://localhost"


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


class WebPushTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.backend = isolated_env.create_test_backend(self, home=self.home.name)
        self.push_service = WebPushService(
            key_file=self.backend.CONFIG.push_key_file,
            get_db=self.backend.get_db,
            database_scope=self.backend.DATABASE_SCOPE.open,
            logger=self.backend.LOGGER,
            provider_registry=self.backend.PROVIDER_REGISTRY,
            copilot_providers=self.backend.COPILOT_PROVIDERS,
            read_native_chat=self.backend.read_native_chat,
            provider_supports=self.backend.provider_supports,
            human_request_timeout=self.backend.HUMAN_REQUEST_TIMEOUT,
            locale_service=self.backend.LOCALE_SERVICE,
        )
        self.addCleanup(self.push_service.executor.shutdown, wait=True)
        self.backend.COMPONENTS["bureau.web_push"] = self.push_service
        self.client = isolated_env.test_client(self.backend, base_url=BASE_URL)
        response = self.client.post(
            BASE_URL + "/api/login", json={"password": isolated_env.TEST_PASSWORD},
            headers={"Accept-Language": "it-IT"},
        )
        self.assertEqual(response.status_code, 200, response.json())
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        public = self.private_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
        )
        self.subscription = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/browser-token",
            "keys": {"p256dh": encode(public), "auth": encode(self.auth)},
        }

    def test_agent_message_reaches_active_subscriptions(self):
        chat_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            self.assertFalse(self.push_service.schedule_message(chat_id, "nessuno"))
        self.key()
        self.assertLess(self.register().status_code, 300)
        sent = []
        self.push_service.deliver_push = lambda subscription, payload, ttl: sent.append(payload)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) "
                "VALUES (?, 'Titolo', '2026-01-01', 'studio')", (chat_id,),
            )
            db.commit()
            self.assertTrue(self.push_service.schedule_message(chat_id, "Fatto\nil punto 1"))
        self.push_service.executor.shutdown(wait=True)
        self.assertEqual(sent[0]["type"], "message")
        self.assertEqual(sent[0]["body"], "Fatto il punto 1")
        self.assertIn("Titolo", sent[0]["title"])

    def key(self):
        response = self.client.get(BASE_URL + "/api/push/key")
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()["public_key"]

    def register(self, subscription=None, previous=None):
        return self.client.post(
            BASE_URL + "/api/push/subscriptions", headers=HEADERS,
            json={"subscription": subscription or self.subscription,
                  "previous_endpoint": previous},
        )

    def test_key_is_persistent_private_and_requires_authenticated_https(self):
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get(BASE_URL + "/api/push/key").status_code, 401)
        self.assertEqual(self.client.get(
            "http://localhost/api/push/key",
            headers={"Cookie": f"session={self.client.cookies['session']}"},
        ).status_code, 400)
        public = self.key()
        self.assertEqual(self.key(), public)
        private_file = self.push_service.key_file
        self.assertNotIn("PRIVATE", public)
        private_key = serialization.load_pem_private_key(private_file.read_bytes(), password=None)
        expected = private_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
        )
        self.assertEqual(public, encode(expected))
        if os.name == "posix":
            self.assertEqual(private_file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(private_file.parent.stat().st_mode & 0o777, 0o700)

    def test_registration_validates_crypto_endpoints_and_cross_site_requests(self):
        self.key()
        payload = {"subscription": self.subscription}
        self.assertEqual(self.client.post(
            BASE_URL + "/api/push/subscriptions", json=payload,
            headers={"X-Bureau-Request": ""},
        ).status_code, 403)
        self.assertEqual(self.client.post(
            BASE_URL + "/api/push/subscriptions",
            headers={**HEADERS, "Origin": "https://evil.invalid"}, json=payload,
        ).status_code, 403)
        self.assertEqual(self.client.post(
            "http://localhost/api/push/subscriptions", json=payload,
            headers={**HEADERS, "Cookie": f"session={self.client.cookies['session']}"},
        ).status_code, 400)
        for endpoint in (
            "http://fcm.googleapis.com/fcm/send/token",
            "https://127.0.0.1/admin",
            "https://fcm.googleapis.com.evil.invalid/token",
            "https://evil.invalid@fcm.googleapis.com/token",
            "https://fcm.googleapis.com:444/token",
            "https://fcm.googleapis.com/token#fragment",
        ):
            with self.subTest(endpoint=endpoint):
                bad = {**self.subscription, "endpoint": endpoint}
                self.assertEqual(self.register(bad).status_code, 400)
        for key in ("auth", "p256dh"):
            bad = {**self.subscription, "keys": {**self.subscription["keys"], key: "invalid"}}
            self.assertEqual(self.register(bad).status_code, 400)
        invalid_point = {**self.subscription, "keys": {
            **self.subscription["keys"], "p256dh": encode(b"\x04" + bytes(64)),
        }}
        self.assertEqual(self.register(invalid_point).status_code, 400)
        self.assertEqual(self.register().status_code, 200)

    def test_registration_replaces_old_endpoint_and_delete_is_idempotent(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        new = {**self.subscription, "endpoint": "https://fcm.googleapis.com/fcm/send/new-token"}
        self.assertEqual(self.register(new, self.subscription["endpoint"]).status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            rows = self.backend.get_db().execute(
                "SELECT endpoint FROM push_subscriptions"
            ).fetchall()
        self.assertEqual([row["endpoint"] for row in rows], [new["endpoint"]])
        for _ in range(2):
            response = self.client.request("DELETE",
                BASE_URL + "/api/push/subscriptions", headers=HEADERS,
                json={"endpoints": [new["endpoint"]]},
            )
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.post(
            BASE_URL + "/api/push/test", headers=HEADERS,
            json={"endpoint": new["endpoint"]},
        ).status_code, 404)

    def test_missing_private_key_does_not_silently_replace_existing_subscriptions(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        self.push_service.key_file.unlink()
        response = self.client.get(BASE_URL + "/api/push/key")
        self.assertEqual(response.status_code, 503)
        self.assertIn("Chiave push mancante", response.json()["error"])
        self.client.put(BASE_URL + "/api/language", json={"language": "en"})
        english = self.client.get(BASE_URL + "/api/push/key")
        self.assertEqual(english.status_code, 503)
        self.assertIn("Push key missing", english.json()["error"])
        self.assertEqual(response.json()["code"], english.json()["code"])
        self.assertFalse(self.push_service.key_file.exists())

    def test_real_encryption_and_test_push_use_correct_subscription(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        captured = {}

        def fake_post(_session, endpoint, **kwargs):
            captured.update({"endpoint": endpoint, **kwargs})
            response = requests.Response()
            response.status_code = 201
            response._content = b""
            return response

        with patch.object(requests.Session, "post", new=fake_post):
            response = self.client.post(
                BASE_URL + "/api/push/test", headers=HEADERS,
                json={"endpoint": self.subscription["endpoint"]},
            )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(captured["endpoint"], self.subscription["endpoint"])
        self.assertFalse(captured["allow_redirects"])
        self.assertEqual(captured["timeout"], 10)
        self.assertEqual(captured["headers"]["TTL"], "300")
        self.assertIn("vapid", captured["headers"]["Authorization"].lower())
        token = captured["headers"]["Authorization"].split("t=", 1)[1].split(",", 1)[0]
        header, claims, signature = token.split(".")
        decode = lambda value: base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        signed_claims = json.loads(decode(claims))
        self.assertEqual(signed_claims["aud"], "https://fcm.googleapis.com")
        self.assertEqual(signed_claims["sub"], "https://github.com/alterbang/bureau")
        signature = decode(signature)
        vapid_key = serialization.load_pem_private_key(
            self.push_service.key_file.read_bytes(), password=None,
        )
        vapid_key.public_key().verify(
            encode_dss_signature(
                int.from_bytes(signature[:32], "big"),
                int.from_bytes(signature[32:], "big"),
            ),
            f"{header}.{claims}".encode("ascii"), ec.ECDSA(hashes.SHA256()),
        )
        plaintext = http_ece.decrypt(
            captured["data"], private_key=self.private_key, auth_secret=self.auth,
            version="aes128gcm",
        )
        payload = json.loads(plaintext)
        self.assertEqual(payload["type"], "test")
        self.assertEqual(payload["title"], "Bureau")
        self.assertEqual(payload["body"], "Notifica push di prova.")
        self.assertTrue(payload["event_id"])

    def test_expired_subscription_is_inactive_until_replaced_or_removed(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        response = requests.Response()
        response.status_code = 410
        with patch.object(self.push_service, "webpush_sender", side_effect=WebPushException(
            "token privato", response=response,
        )), self.assertLogs(self.backend.LOGGER, level="ERROR") as logs:
            result = self.client.post(
                BASE_URL + "/api/push/test", headers=HEADERS,
                json={"endpoint": self.subscription["endpoint"]},
            )
        self.assertEqual(result.status_code, 410)
        self.assertEqual(
            result.json()["error"],
            "iscrizione scaduta; disattiva e riattiva le notifiche",
        )
        self.assertNotIn("token privato", " ".join(logs.output))
        self.client.put(BASE_URL + "/api/language", json={"language": "en"})
        registration = self.register()
        self.assertEqual(registration.status_code, 410)
        self.assertEqual(
            registration.json()["error"],
            "Push subscription expired; disable and re-enable notifications",
        )
        expired = self.client.post(
            BASE_URL + "/api/push/test", headers=HEADERS,
            json={"endpoint": self.subscription["endpoint"]},
        )
        self.assertEqual(expired.status_code, 410)
        self.assertEqual(expired.json()["error"], registration.json()["error"])
        self.client.put(BASE_URL + "/api/language", json={"language": "it"})
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid) VALUES (?, ?, 'done', ?)",
                (job_id, chat_id, os.getpid()),
            )
            db.commit()
        with patch.object(self.push_service, "deliver_push") as deliver:
            self.push_service.send_event("done", chat_id, job_id)
            deliver.assert_not_called()
        replacement = {
            **self.subscription, "endpoint": "https://fcm.googleapis.com/fcm/send/new-token",
        }
        self.assertEqual(self.register(replacement, self.subscription["endpoint"]).status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            rows = self.backend.get_db().execute(
                "SELECT endpoint, invalidated FROM push_subscriptions"
            ).fetchall()
        self.assertEqual([(row["endpoint"], row["invalidated"]) for row in rows],
                         [(replacement["endpoint"], 0)])

    def test_migration_preserves_existing_subscriptions_as_active(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("ALTER TABLE push_subscriptions RENAME TO push_subscriptions_new")
            db.execute(
                "CREATE TABLE push_subscriptions (endpoint TEXT PRIMARY KEY, "
                "p256dh TEXT NOT NULL, auth TEXT NOT NULL, "
                "created_at REAL NOT NULL, updated_at REAL NOT NULL)"
            )
            db.execute(
                "INSERT INTO push_subscriptions (endpoint, p256dh, auth, created_at, updated_at) "
                "SELECT endpoint, p256dh, auth, created_at, updated_at FROM push_subscriptions_new"
            )
            db.execute("DROP TABLE push_subscriptions_new")
            db.commit()
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT endpoint, invalidated FROM push_subscriptions"
            ).fetchone()
        self.assertEqual((row["endpoint"], row["invalidated"]),
                         (self.subscription["endpoint"], 0))

    def test_network_failure_is_reported_without_removing_subscription(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        with patch.object(self.push_service, "webpush_sender", side_effect=requests.Timeout(
            "endpoint segreto",
        )), self.assertLogs(self.backend.LOGGER, level="ERROR") as logs:
            result = self.client.post(
                BASE_URL + "/api/push/test", headers=HEADERS,
                json={"endpoint": self.subscription["endpoint"]},
            )
        self.assertEqual(result.status_code, 502)
        self.assertNotIn("endpoint segreto", " ".join(logs.output))
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT count(*) FROM push_subscriptions"
            ).fetchone()[0], 1)

    def test_terminal_job_sends_push_without_browser_polling(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True)
        (session_dir / "workspace.yaml").write_text(
            "name: webchat: Revisione push\ncwd: /altro/percorso\n", encoding="utf-8",
        )
        (session_dir / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "timestamp": "2026-01-01T10:00:00Z",
            "data": {"content": "Primo messaggio"},
        }) + "\n", encoding="utf-8")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, working_directory) VALUES (?, ?, ?, ?)",
                (chat_id, "Sessione Copilot", "2026-01-01", "/home/utente/progetto/"),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid) VALUES (?, ?, 'running', ?)",
                (job_id, chat_id, os.getpid()),
            )
            db.commit()
        sent = threading.Event()
        dispatched = threading.Event()
        captured = []

        def fake_post(_session, _endpoint, **kwargs):
            captured.append(kwargs["data"])
            sent.set()
            response = requests.Response()
            response.status_code = 201
            response._content = b""
            return response

        reply = "Fatto: modifiche applicate.\n\n" + "🙂" * 300

        async def events(_job_id):
            yield self.backend.sse({"type": "done", "chat_id": chat_id, "reply": reply})

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor, \
                patch.object(self.push_service, "executor", executor), \
                patch.object(
                    self.backend.COMPONENTS["bureau.jobs"],
                    "dispatch_queued_callback",
                    side_effect=lambda _chat_id: dispatched.set(),
                ), \
                patch.object(requests.Session, "post", new=fake_post):
            self.assertTrue(self.backend.launch_chat_job_worker(job_id, chat_id, events))
            self.assertTrue(sent.wait(3))
            self.assertTrue(dispatched.wait(3))
            executor.shutdown(wait=True)
        self.assertEqual(len(captured), 1)
        self.assertLessEqual(len(captured[0]), 4096)
        self.assertNotIn(b"modifiche applicate", captured[0])
        plaintext = http_ece.decrypt(
            captured[0], private_key=self.private_key, auth_secret=self.auth,
            version="aes128gcm",
        )
        payload = json.loads(plaintext)
        self.assertEqual(payload, {
            "type": "done", "chat_id": chat_id, "event_id": job_id,
            "title": "progetto · Revisione push",
            "body": ("Fatto: modifiche applicate. " + "🙂" * 300)[:239] + "…",
        })

    def test_only_current_interaction_and_terminal_job_are_sent(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        chat_id, job_id, interaction_id = (str(uuid.uuid4()) for _ in range(3))
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, working_directory) VALUES (?, ?, ?, ?)",
                (chat_id, "Revisione", "2026-01-01", "/home/utente/repo"),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid) VALUES (?, ?, 'running', ?)",
                (job_id, chat_id, os.getpid()),
            )
            db.execute(
                "INSERT INTO job_interactions "
                "(id, chat_id, job_id, generation, kind, payload, status, expires_at, created_at, updated_at) "
                "VALUES (?, ?, ?, 'gen', 'question', ?, 'pending', ?, ?, ?)",
                (interaction_id, chat_id, job_id,
                 json.dumps({"question": "Quale file?\nScegli una risposta."}),
                 time.time() + 60, time.time(), time.time()),
            )
            db.commit()
        with patch.object(self.push_service, "deliver_push") as deliver:
            self.push_service.send_event("question", chat_id, interaction_id)
            self.assertEqual(deliver.call_count, 1)
            self.assertEqual(deliver.call_args.args[1], {
                "type": "question", "chat_id": chat_id, "event_id": interaction_id,
                "title": "repo · Revisione",
                "body": "Domanda: Quale file? Scegli una risposta.",
            })
            self.assertGreater(deliver.call_args.args[2], 0)
            self.assertLessEqual(deliver.call_args.args[2], 60)
            with self.backend.DATABASE_SCOPE.open():
                db = self.backend.get_db()
                db.execute("UPDATE job_interactions SET expires_at = ? WHERE id = ?",
                           (time.time() - 1, interaction_id))
                db.commit()
            self.push_service.send_event("question", chat_id, interaction_id)
            self.assertEqual(deliver.call_count, 1)
            with self.backend.DATABASE_SCOPE.open():
                db = self.backend.get_db()
                db.execute("UPDATE job_interactions SET status = 'resolved' WHERE id = ?", (interaction_id,))
                db.execute(
                    "UPDATE chat_jobs SET status = 'error', result = ? WHERE id = ?",
                    (json.dumps({"error": "Connessione interrotta"}), job_id),
                )
                db.commit()
            self.push_service.send_event("question", chat_id, interaction_id)
            self.push_service.send_event("done", chat_id, job_id)
            self.assertEqual(deliver.call_count, 1)
            self.push_service.send_event("error", chat_id, job_id)
            self.assertEqual(deliver.call_count, 2)
            self.assertEqual(deliver.call_args.args[1]["type"], "error")
            self.assertEqual(
                deliver.call_args.args[1]["body"], "Errore: Connessione interrotta",
            )

    def test_existing_job_push_uses_language_persisted_at_send_time(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, working_directory) "
                "VALUES (?, 'Review', '2026-01-01', '/work/repo')",
                (chat_id,),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, result) "
                "VALUES (?, ?, 'done', ?, ?)",
                (job_id, chat_id, os.getpid(), json.dumps({"type": "done"})),
            )
            db.commit()
        with patch.object(self.push_service, "deliver_push") as deliver:
            self.push_service.send_event("done", chat_id, job_id)
            self.assertEqual(
                deliver.call_args.args[1]["body"],
                "Tocca per verificare il risultato.",
            )
            self.client.put("/api/language", json={"language": "en"})
            self.push_service.send_event("done", chat_id, job_id)
        payload = deliver.call_args.args[1]
        self.assertEqual(payload["title"], "repo · Review")
        self.assertEqual(payload["body"], "Tap to review the result.")
        self.assertNotIn("preview", payload)

    def test_push_resolves_persisted_error_marker_in_current_language(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        error = localized_message("provider.studio.error.httpCode", {
            "action": localized_message("provider.studio.action.tokenGenerate"),
            "status": 403,
            "code": "RegionNotAllowed",
        })
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) "
                "VALUES (?, 'Studio', '2026-01-01', 'studio')", (chat_id,),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, result) "
                "VALUES (?, ?, 'error', ?, ?)",
                (job_id, chat_id, os.getpid(), json.dumps({"error": error})),
            )
            db.commit()
        with patch.object(self.push_service, "deliver_push") as deliver:
            self.push_service.send_event("error", chat_id, job_id)
            italian = deliver.call_args.args[1]["body"]
            self.client.put("/api/language", json={"language": "en"})
            self.push_service.send_event("error", chat_id, job_id)
            english = deliver.call_args.args[1]["body"]
        self.assertEqual(
            italian, "Errore: Direct Line: accesso negato durante generazione token "
            "(HTTP 403, codice RegionNotAllowed)",
        )
        self.assertEqual(
            english, "Error: Direct Line: access denied during token generation "
            "(HTTP 403, code RegionNotAllowed)",
        )

    def test_push_uses_native_titles_and_sidebar_folders_for_each_provider(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        cases = [
            ("studio", "/ignorata", "Titolo Studio", "Copilot Studio · Titolo Studio"),
            ("claude", "/vecchia", "Chat Claude", "client · Titolo Claude"),
            ("codex", "/progetti/attuale", "Chat Codex", "attuale · Titolo Codex"),
            ("cli", None, "Titolo senza cartella", "Senza cartella · Titolo senza cartella"),
        ]
        jobs = []
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            for provider, cwd, title, expected in cases:
                chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
                db.execute(
                    "INSERT INTO chats (id, title, created_at, provider, working_directory) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (chat_id, title, "2026-01-01", provider, cwd),
                )
                db.execute(
                    "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, result) "
                    "VALUES (?, ?, 'done', ?, ?)",
                    (job_id, chat_id, os.getpid(), json.dumps({"reply": "Risposta"})),
                )
                jobs.append((chat_id, job_id, expected))
            db.commit()
        info = SimpleNamespace(custom_title="Titolo\nClaude", summary="Altro",
                               cwd="C:\\progetti\\client\\")
        thread = {"id": jobs[2][0], "name": "Titolo Codex", "preview": "Altro",
                  "createdAt": 1700000000, "updatedAt": 1700000010, "cwd": "/non-usata"}
        with patch("claude_agent_sdk.get_session_info", return_value=info), \
                patch.object(self.backend.codex_manager, "call", return_value={"thread": thread}) as call, \
                patch.object(self.push_service, "deliver_push") as deliver:
            for chat_id, job_id, expected in jobs:
                self.push_service.send_event("done", chat_id, job_id)
                self.assertEqual(deliver.call_args.args[1]["title"], expected)
                self.assertEqual(deliver.call_args.args[1]["body"], "Risposta")
            call.assert_called_once_with(
                "thread/read", {"threadId": jobs[2][0]}, timeout=5, start=False,
            )

    def test_push_preview_is_bounded_and_invalid_unicode_does_not_break_delivery(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) VALUES (?, ?, ?, 'studio')",
                (chat_id, "🙂" * 500, "2026-01-01"),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, result) "
                "VALUES (?, ?, 'done', ?, ?)",
                (job_id, chat_id, os.getpid(), json.dumps({"reply": "\ud800" + "🙂" * 10000})),
            )
            db.commit()
        with patch.object(self.push_service, "deliver_push") as deliver:
            self.push_service.send_event("done", chat_id, job_id)
        payload = deliver.call_args.args[1]
        self.assertEqual(payload["body"], "?" + "🙂" * 238 + "…")
        self.assertEqual(payload["title"], "Copilot Studio · " + "🙂" * 119 + "…")
        self.assertLess(len(json.dumps(payload, ensure_ascii=False).encode("utf-8")), 4096)

    def test_codex_metadata_failure_still_sends_response_with_stored_title(self):
        self.key()
        self.assertEqual(self.register().status_code, 200)
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider, working_directory) "
                "VALUES (?, 'Titolo salvato', ?, 'codex', '/progetti/repo')",
                (chat_id, "2026-01-01"),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, result) "
                "VALUES (?, ?, 'done', ?, ?)",
                (job_id, chat_id, os.getpid(), json.dumps({"reply": "Risposta"})),
            )
            db.commit()
        with patch.object(self.backend.codex_manager, "call", side_effect=RuntimeError("non disponibile")), \
                patch.object(self.push_service, "deliver_push") as deliver, \
                self.assertLogs(self.backend.LOGGER, level="WARNING"):
            self.push_service.send_event("done", chat_id, job_id)
        self.assertEqual(deliver.call_args.args[1]["title"], "repo · Titolo salvato")
        self.assertEqual(deliver.call_args.args[1]["body"], "Risposta")


if __name__ == "__main__":
    unittest.main()
