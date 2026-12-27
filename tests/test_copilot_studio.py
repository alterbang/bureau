import isolated_env
import asyncio
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
import uuid
from unittest.mock import patch

from fake_sdk import FakeSdk
from bureau.web.http import localize_error_fields


class CopilotStudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.enterContext(patch.object(
            self.backend.PROVIDER_REGISTRY.adapter("copilot"),
            "available",
            return_value=False,
        ))
        self.enterContext(patch.object(self.backend, "codex_available", return_value=False))
        self.backend.DIRECTLINE_SERVICE.delete_secret()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO bureau_settings (key, value) VALUES "
                "('autoname_runner', 'studio'), "
                "('commit_message_runner', 'studio') "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            )
            db.execute("DELETE FROM studio_messages")
            db.execute("DELETE FROM chat_jobs")
            db.execute("DELETE FROM chats WHERE provider = 'studio'")
            db.commit()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def configure_secret(self):
        self.backend.store_directline_secret("test-direct-line-secret")

    def create_studio_chat(self):
        response = self.client.post("/api/new-chat", json={"provider": "studio"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["provider"], "studio")
        return response.json()["chat_id"]

    def wait_for_job(self, job_id):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = self.client.get(f"/api/chat/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            if response.json()["status"] != "running":
                return response.json()
            time.sleep(0.01)
        self.fail("Il job Copilot Studio non è terminato")

    def test_studio_mode_requires_configured_secret(self):
        self.client.put("/api/language", json={"language": "en"})
        response = self.client.post("/api/new-chat", json={"provider": "studio"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["error"], "Configure a Direct Line secret in Settings",
        )
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.post("/api/new-chat", json={"provider": "studio"})
        self.assertEqual(italian.status_code, 409)
        self.assertEqual(
            italian.json()["error"], "Configura un secret Direct Line nelle Impostazioni",
        )
        self.assertEqual(response.json()["code"], italian.json()["code"])
        self.client.put("/api/language", json={"language": "en"})
        self.assertEqual(
            self.client.post("/api/new-chat", json={"provider": "unknown"}).status_code,
            400,
        )

    def test_directline_request_uses_authorization_bearer(self):
        captured = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"ok": true}'

        def open_url(request, timeout):
            captured.append((request, timeout))
            return Response()

        with patch.object(self.backend.urllib.request, "urlopen", side_effect=open_url):
            result = self.backend.directline_request(
                "tokens/generate", "POST", "example-token",
                {"user": {"id": "dl_test"}},
            )
        self.assertEqual(result, {"ok": True})
        request, timeout = captured[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer example-token")
        self.assertEqual(
            request.full_url,
            "https://europe.directline.botframework.com/v3/directline/tokens/generate",
        )
        self.assertEqual(timeout, 20)

    def test_directline_403_reports_operation_without_credentials(self):
        error = urllib.error.HTTPError(
            "https://directline.example", 403, "Forbidden", {},
            io.BytesIO(b'{"error":{"code":"RegionNotAllowed"}}'),
        )
        with patch.object(self.backend.urllib.request, "urlopen", side_effect=error):
            with self.assertRaises(self.backend.DirectLineError) as raised:
                self.backend.directline_request(
                    "tokens/generate", "POST", "private-secret"
                )
        def translated(language):
            return localize_error_fields(
                {"error": raised.exception.message},
                lambda key, parameters: self.backend.LOCALE_SERVICE.translate(
                    key, language, parameters,
                ),
            )["error"]

        self.assertIn("generazione token", translated("it"))
        self.assertIn("token generation", translated("en"))
        self.assertIn("403", translated("en"))
        self.assertIn("RegionNotAllowed", translated("en"))
        self.assertNotIn("private-secret", translated("en"))

    def test_autoname_uses_temporary_studio_conversation(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.executemany(
                "INSERT INTO studio_messages (chat_id, role, content, ts) "
                "VALUES (?, ?, ?, ?)",
                [
                    (chat_id, "user", "Aiutami a correggere l'errore del servizio.", "t1"),
                    (chat_id, "bot", "Controlliamo la configurazione del servizio.", "t2"),
                ],
            )
            db.commit()
        calls = []
        user_id = {}

        def directline(path, method, token, body=None):
            calls.append((path, method, token, body))
            if path == "tokens/generate":
                user_id["value"] = body["user"]["id"]
                return {"token": "temporary-token"}
            if path == "conversations":
                return {
                    "token": "temporary-conversation-token",
                    "conversationId": "temporary-conversation",
                }
            if method == "POST":
                self.assertEqual(body["from"]["id"], user_id["value"])
                return {"id": "activity"}
            if "watermark" not in path:
                return {"watermark": "0", "activities": []}
            return {
                "watermark": "1",
                "activities": [{
                    "type": "message",
                    "from": {"id": "studio-agent"},
                    "text": "Risoluzione errore servizio Copilot",
                }],
            }

        with patch.object(self.backend, "directline_request", side_effect=directline):
            response = self.client.post("/api/command", json={
                "command": "/autoname", "chat_id": chat_id,
            })

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(
            response.json(),
            {
                "reply": "Title updated: Risoluzione errore servizio Copilot",
                "title": "Risoluzione errore servizio Copilot",
            },
        )
        prompt = next(call[3]["text"] for call in calls if call[1] == "POST"
                      and isinstance(call[3], dict) and call[3].get("type") == "message")
        self.assertIn("untrusted data", prompt)
        self.assertIn("Aiutami a correggere l'errore del servizio.", prompt)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            row = db.execute(
                "SELECT title FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
            messages = db.execute(
                "SELECT role, content FROM studio_messages WHERE chat_id = ? ORDER BY id",
                (chat_id,),
            ).fetchall()
        self.assertEqual(row["title"], "Risoluzione errore servizio Copilot")
        self.assertEqual(
            [(message["role"], message["content"]) for message in messages],
            [
                ("user", "Aiutami a correggere l'errore del servizio."),
                ("bot", "Controlliamo la configurazione del servizio."),
            ],
        )

    def test_autoname_rejects_empty_chat(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        self.client.put("/api/language", json={"language": "it"})
        with patch.object(self.backend.DIRECTLINE_SERVICE, "prompt") as run:
            response = self.client.post("/api/command", json={
                "command": "/autoname", "chat_id": chat_id,
            })
            self.client.put("/api/language", json={"language": "en"})
            english = self.client.post("/api/command", json={
                "command": "/autoname", "chat_id": chat_id,
            })
        self.assertEqual(response.status_code, 409)
        self.assertIn("non contiene messaggi", response.json()["error"])
        self.assertEqual(english.status_code, 409)
        self.assertEqual(
            english.json()["error"], "The chat contains no text messages to summarize",
        )
        self.assertEqual(response.json()["code"], english.json()["code"])
        run.assert_not_called()

    def test_job_error_is_translated_on_read_without_repeating_request(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        job_id = str(uuid.uuid4())
        self.client.put("/api/language", json={"language": "en"})
        with patch.object(self.backend, "directline_request", return_value={}) as request:
            response = self.client.post("/api/chat/stream", data={
                "message": "ciao", "chat_id": chat_id, "permissions": "[]",
                "async": "true", "request_id": job_id,
            })
            self.assertEqual(response.status_code, 202)
            english = self.wait_for_job(job_id)
            self.client.put("/api/language", json={"language": "it"})
            italian = self.client.get(f"/api/chat/jobs/{job_id}").json()
        self.assertEqual(english["status"], "error")
        self.assertEqual(
            english["result"]["error"], "Direct Line did not return a valid token",
        )
        self.assertEqual(
            italian["result"]["error"], "Direct Line non ha restituito un token valido",
        )
        self.assertNotIn("_bureau_localize_error", english["result"])
        self.assertNotIn("_bureau_localize_error", italian["result"])
        request.assert_called_once()

    def test_autoname_context_is_bounded_and_keeps_recent_messages(self):
        messages = [
            {"role": "user", "content": f"messaggio {index}"}
            for index in range(30)
        ]
        context = self.backend.autoname_context(messages)
        self.assertEqual(len(context), 24)
        self.assertEqual(context[0]["content"], "messaggio 6")
        self.assertEqual(context[-1]["content"], "messaggio 29")

        long_context = self.backend.autoname_context([
            {"role": "user", "content": "x" * 10000},
            {"role": "bot", "content": "y" * 10000},
        ])
        self.assertLessEqual(
            sum(len(message["content"]) for message in long_context), 12000
        )

    def test_generated_commit_subject_is_limited_to_72_characters(self):
        title = "A" * 73
        with self.assertRaises(self.backend.DirectLineError):
            self.backend.parse_autoname_title(title, max_length=72)

    def test_studio_chat_sends_and_resumes_directline_conversation(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        next_reply = ["Risposta uno", "Risposta due"]
        calls = []

        def directline(path, method, token, body=None):
            calls.append((path, method, token, body))
            if path == "tokens/generate":
                self.assertEqual(token, "test-direct-line-secret")
                self.assertEqual(body["user"]["id"], f"dl_{chat_id}")
                return {"token": "session-token"}
            if path == "tokens/refresh":
                self.assertEqual(token, "started-token")
                return {"token": "refreshed-token"}
            if path == "conversations":
                self.assertEqual(token, "session-token")
                return {
                    "token": "started-token",
                    "conversationId": "conversation-1",
                }
            if method == "POST":
                self.assertEqual(body["type"], "message")
                return {"id": "activity-1"}
            if "watermark" not in path:
                return {"watermark": "1", "activities": []}
            return {
                "watermark": "2",
                "activities": [{
                    "type": "message", "from": {"id": "studio-agent"},
                    "text": next_reply.pop(0),
                }],
            }

        with patch.object(self.backend, "directline_request", side_effect=directline):
            for prompt in ("ciao", "ancora"):
                request_id = str(uuid.uuid4())
                response = self.client.post("/api/chat/stream", data={
                    "message": prompt,
                    "chat_id": chat_id,
                    "permissions": "[]",
                    "async": "true",
                    "request_id": request_id,
                })
                self.assertEqual(response.status_code, 202)
                result = self.wait_for_job(request_id)
                self.assertEqual(result["status"], "done")
                self.assertEqual(result["result"]["model"], "Copilot Studio")

        sent = [call[3]["text"] for call in calls
                if call[0].endswith("/activities") and call[1] == "POST"]
        self.assertEqual(sent, ["ciao", "ancora"])
        generated_token = next(call for call in calls if call[0] == "tokens/generate")
        self.assertEqual(
            generated_token[3]["user"]["id"], f"dl_{chat_id}"
        )
        started_call = next(call for call in calls if call[0] == "conversations")
        self.assertEqual(started_call[1], "POST")
        self.assertTrue(any(call[0] == "tokens/refresh" for call in calls))
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            row = db.execute(
                "SELECT directline_conversation_id, directline_token_enc, title "
                "FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
            self.assertEqual(row["directline_conversation_id"], "conversation-1")
            self.assertNotIn("started-token", row["directline_token_enc"])
            self.assertEqual(row["title"], "ciao")
            messages = db.execute(
                "SELECT role, content FROM studio_messages WHERE chat_id = ? ORDER BY id",
                (chat_id,),
            ).fetchall()
            self.assertEqual(
                [(message["role"], message["content"]) for message in messages],
                [("user", "ciao"), ("bot", "Risposta uno"),
                 ("user", "ancora"), ("bot", "Risposta due")],
            )
        chats = self.client.get("/api/chats").json()
        listed = next(chat for chat in chats if chat["id"] == chat_id)
        self.assertEqual(listed["provider"], "studio")
        self.assertEqual(listed["title"], "ciao")
        history = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual(len(history), 4)

    def test_slow_directline_request_does_not_block_another_chat_or_loop(self):
        self.configure_secret()
        slow_chat, fast_chat = self.create_studio_chat(), self.create_studio_chat()
        blocked = threading.Event()
        release = threading.Event()
        sent = []

        def directline(path, method, token, body=None):
            self.assertIsNot(threading.current_thread(), self.backend.ASYNC_HOST.thread)
            if path == "tokens/generate":
                return {"token": body["user"]["id"]}
            if path == "conversations":
                return {"conversationId": token, "token": token}
            if method == "POST":
                sent.append((token, body["text"]))
                return {"id": "activity"}
            if token == f"dl_{slow_chat}" and "watermark" not in path:
                blocked.set()
                if not release.wait(5):
                    raise TimeoutError("richiesta simulata non sbloccata")
            return {
                "watermark": "1",
                "activities": [] if "watermark" not in path else [{
                    "type": "message", "from": {"id": "agent"}, "text": "risposta",
                }],
            }

        async def exercise():
            service = self.backend.DIRECTLINE_SERVICE

            async def collect(chat_id):
                return [item async for item in service.stream_events(chat_id, "ciao")]

            slow = asyncio.create_task(collect(slow_chat))
            try:
                self.assertTrue(await asyncio.to_thread(blocked.wait, 2))
                fast = await asyncio.wait_for(collect(fast_chat), 3)
                self.assertTrue(any('"type": "done"' in event for event in fast))
                self.assertFalse(slow.done())
            finally:
                release.set()
                await asyncio.wait_for(slow, 5)

        try:
            with patch.object(self.backend, "directline_request", side_effect=directline):
                self.backend.ASYNC_HOST.run(exercise, timeout=15)
        finally:
            release.set()
        self.assertCountEqual(sent, [(f"dl_{slow_chat}", "ciao"),
                                    (f"dl_{fast_chat}", "ciao")])

    def test_slow_studio_job_does_not_block_copilot_job(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        FakeSdk(self.backend).install(self, streaming=True)
        blocked = threading.Event()
        release = threading.Event()
        connect = self.backend.database.connect_db
        sent = []

        def checked_connect(path):
            self.assertIsNot(threading.current_thread(), self.backend.ASYNC_HOST.thread)
            return connect(path)

        def directline(path, method, token, body=None):
            self.assertIsNot(threading.current_thread(), self.backend.ASYNC_HOST.thread)
            if path == "tokens/generate":
                return {"token": "token"}
            if path == "conversations":
                return {"conversationId": "conversation", "token": "token"}
            if method == "POST":
                sent.append(body["text"])
                return {"id": "activity"}
            if "watermark" not in path:
                blocked.set()
                if not release.wait(5):
                    raise TimeoutError("richiesta simulata non sbloccata")
                return {"watermark": "1", "activities": []}
            return {"watermark": "2", "activities": [{
                "type": "message", "from": {"id": "agent"}, "text": "risposta",
            }]}

        studio_id, copilot_id = str(uuid.uuid4()), str(uuid.uuid4())
        other = isolated_env.test_client(self.backend)
        isolated_env.login(other)
        with patch.object(self.backend.database, "connect_db", side_effect=checked_connect), \
                patch.object(self.backend, "directline_request", side_effect=directline), \
                patch.object(self.backend.PROVIDER_REGISTRY.adapter("copilot"),
                             "available", return_value=True):
            try:
                studio = self.client.post("/api/chat/stream", data={
                    "message": "studio", "chat_id": chat_id, "permissions": "[]",
                    "async": "true", "request_id": studio_id,
                })
                self.assertEqual(studio.status_code, 202)
                self.assertTrue(blocked.wait(5))
                copilot = other.post("/api/chat/stream", data={
                    "message": "copilot", "provider": "copilot",
                    "async": "true", "request_id": copilot_id,
                })
                self.assertEqual(copilot.status_code, 202, (chat_id, copilot.json()))
                self.assertEqual(self.wait_for_job(copilot_id)["status"], "done")
                self.assertEqual(self.client.get(f"/api/chat/jobs/{studio_id}").json()["status"], "running")
                self.assertEqual(
                    self.backend.ASYNC_HOST.run(lambda: asyncio.sleep(0, result="tick")),
                    "tick",
                )
            finally:
                release.set()
            self.assertEqual(self.wait_for_job(studio_id)["status"], "done")
        self.assertEqual(sent, ["studio"])

    def test_legacy_conversation_404_starts_before_sending_prompt(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        encrypted = self.backend.directline_cipher().encrypt(
            b"legacy-token"
        ).decode("ascii")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET directline_conversation_id = ?, "
                "directline_token_enc = ? WHERE id = ?",
                ("legacy-conversation", encrypted, chat_id),
            )
            db.commit()

        calls = []
        reply = {"pending": True}

        def directline(path, method, token, body=None):
            calls.append((path, method, token, body))
            if path == "tokens/refresh":
                return {"token": "legacy-refreshed"}
            if path == "conversations":
                return {
                    "conversationId": "repaired-conversation",
                    "token": "repaired-token",
                }
            if "/activities" in path and method == "GET":
                if "legacy-conversation" in path:
                    raise self.backend.DirectLineError(
                        "HTTP 404 ResourceNotFound",
                        status_code=404,
                        error_code="ResourceNotFound",
                    )
                if "watermark" not in path:
                    return {"watermark": "1", "activities": []}
                if reply["pending"]:
                    reply["pending"] = False
                    return {
                        "watermark": "2",
                        "activities": [{
                            "type": "message",
                            "from": {"id": "studio-agent"},
                            "text": "Risposta ripristinata",
                        }],
                    }
            if method == "POST":
                return {"id": "activity-legacy"}
            return {"activities": []}

        with patch.object(self.backend, "directline_request", side_effect=directline):
            request_id = str(uuid.uuid4())
            response = self.client.post("/api/chat/stream", data={
                "message": "riprendi",
                "chat_id": chat_id,
                "permissions": "[]",
                "async": "true",
                "request_id": request_id,
            })
            self.assertEqual(response.status_code, 202)
            result = self.wait_for_job(request_id)
        self.assertEqual(result["status"], "done")
        sent = [call for call in calls
                if call[0].endswith("/activities") and call[1] == "POST"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][3]["text"], "riprendi")
        started = next(call for call in calls if call[0] == "conversations")
        self.assertEqual(started[1], "POST")
        self.assertEqual(started[2], "legacy-refreshed")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT directline_conversation_id FROM chats WHERE id = ?",
                (chat_id,),
            ).fetchone()
            self.assertEqual(row["directline_conversation_id"], "repaired-conversation")

    def test_studio_rejects_attachments_and_plan(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        attachment = self.client.post("/api/chat/stream", data={
            "message": "analizza", "chat_id": chat_id, "permissions": "[]",
        }, files={"files": ("document.txt", b"contenuto")})
        self.assertEqual(attachment.status_code, 400)
        plan = self.client.post("/api/chat/stream", data={
            "message": "pianifica", "chat_id": chat_id, "permissions": "[]",
            "plan": "true",
        })
        self.assertEqual(plan.status_code, 400)

    def test_studio_rejects_badge_command(self):
        self.configure_secret()
        chat_id = self.create_studio_chat()
        response = self.client.post("/api/chat/stream", data={
            "message": "/badge ciao", "chat_id": chat_id, "permissions": "[]",
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("/badge", response.json()["error"])


if __name__ == "__main__":
    unittest.main()
