import isolated_env
import asyncio
import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import aclosing
from pathlib import Path
from unittest.mock import patch

from bureau.core.service_result import localized_message
from fake_sdk import FakeSdk


class AsyncChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.enterContext(patch.object(self.backend, "codex_available", return_value=False))
        FakeSdk(self.backend, delay=0.4).install(self, streaming=True)
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def start(self, *, files=None, **extra):
        job_id = str(uuid.uuid4())
        data = {"message": "ciao", "async": "true", "request_id": job_id, **extra}
        response = self.client.post("/api/chat/stream", data=data, files=files)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["job_id"], job_id)
        return job_id, response.json()["chat_id"]

    def wait(self, job_id, client=None):
        client = client or self.client
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = client.get(f"/api/chat/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            if response.json()["status"] != "running":
                return response.json()
            time.sleep(0.02)
        self.fail("Il lavoro non e' terminato")

    def test_stream_job_survives_closed_response_and_browser_change(self):
        job_id, chat_id = self.start(files={"files": ("test.txt", b"contenuto")})
        other = isolated_env.test_client(self.backend)
        isolated_env.login(other)
        result = self.wait(job_id, other)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["result"]["reply"], "Risposta")
        self.assertTrue(result["result"]["auto_model"])
        self.assertEqual(result["result"]["usage"], {"ai_credits": 1})
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT unread FROM chat_jobs WHERE id = ?", (job_id,),
            ).fetchone()["unread"], 1)
            marked = self.backend.get_db().execute(
                "SELECT count(*) FROM auto_model_responses WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()[0]
        self.assertEqual(marked, 1)
        self.assertEqual([m["role"] for m in other.get(f"/api/chats/{chat_id}").json()],
                         ["user", "bot"])
        self.assertFalse(list(self.backend.UPLOAD_DIR.glob("*")))
        self.assertEqual(other.get(f"/api/chat/jobs/{job_id}").json(), result)

    def test_live_sse_error_uses_the_persisted_language(self):
        self.client.put("/api/language", json={"language": "en"})

        async def marked_stream(*args, **kwargs):
            yield self.backend.sse({
                "type": "error",
                "error": localized_message("provider.copilot.error.timeout"),
                "_bureau_localize_error": True,
            })

        with patch.object(
            self.backend, "dispatch_copilot_stream", side_effect=marked_stream,
        ):
            response = self.client.post(
                "/api/chat/stream", data={"message": "ciao"},
            )
        self.assertEqual(response.status_code, 200)
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        self.assertEqual(events[-1]["error"], "Timeout: the response was too slow")
        self.assertNotIn("_bureau_localize_error", events[-1])

    def test_closing_localized_stream_closes_original_stream(self):
        closed = []

        async def original():
            try:
                yield self.backend.sse({"type": "progress"})
            finally:
                closed.append(True)

        async def exercise():
            stream = self.backend.localize_sse_events(original(), "en")
            await anext(stream)
            await stream.aclose()

        self.backend.ASYNC_HOST.run(exercise)
        self.assertEqual(closed, [True])

    def test_sse_localizes_nested_message_parameters(self):
        async def original():
            yield self.backend.sse({
                "type": "error",
                "error": localized_message("provider.studio.error.httpCode", {
                    "action": localized_message("provider.studio.action.tokenGenerate"),
                    "status": 403,
                    "code": "RegionNotAllowed",
                }),
                "_bureau_localize_error": True,
            })

        async def exercise():
            return [event async for event in
                    self.backend.localize_sse_events(original(), "en")]

        events = self.backend.ASYNC_HOST.run(exercise)
        payload = json.loads(events[0].removeprefix("data: ").strip())
        self.assertEqual(
            payload["error"],
            "Direct Line: access denied during token generation "
            "(HTTP 403, code RegionNotAllowed)",
        )

    def test_selected_model_is_available_in_running_job_progress(self):
        async def fake_stream(*args, **kwargs):
            yield self.backend.sse({"type": "sdk.model.selected", "model": "gpt-test"})
            await asyncio.sleep(0.2)
            yield self.backend.sse({
                "type": "done", "reply": "ok", "model": "gpt-test",
                "chat_id": args[2], "usage": None,
            })

        with patch.object(self.backend, "run_copilot_stream_async", side_effect=fake_stream):
            job_id, _ = self.start()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                status = self.client.get(f"/api/chat/jobs/{job_id}").json()
                if status["progress"].get("model"):
                    break
                time.sleep(0.02)
            self.assertEqual(status["progress"].get("model"), "gpt-test")
            self.wait(job_id)

    def test_auto_selection_is_persisted_before_native_history_lists_effective_model(self):
        job_id, chat_id = self.start(model="auto")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT model FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
        self.assertEqual(row["model"], "auto")

        result = self.wait(job_id)
        self.assertEqual(result["status"], "done")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT model FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
        self.assertEqual(row["model"], "auto")
        listed = {
            chat["id"]: chat for chat in self.client.get("/api/chats").json()
        }
        self.assertEqual(listed[chat_id]["model"], "auto")

    def test_idempotent_submission_and_busy_chat(self):
        entered = threading.Event()
        release = threading.Event()

        def run(*args):
            entered.set()
            release.wait(5)
            return "ok", "gpt-test", None

        async def fake_stream(*args, **kwargs):
            await asyncio.to_thread(run)
            yield self.backend.sse({
                "type": "done", "reply": "ok", "model": "gpt-test",
                "chat_id": args[2], "usage": None,
            })

        with patch.object(self.backend, "run_copilot_stream_async", side_effect=fake_stream) as invocation:
            job_id, chat_id = self.start()
            self.assertTrue(entered.wait(2))
            try:
                duplicate = self.client.post("/api/chat/stream", data={
                    "async": "true", "request_id": job_id, "message": "ciao"
                })
                self.assertEqual(duplicate.status_code, 202)
                self.assertEqual(duplicate.json()["chat_id"], chat_id)
                self.assertEqual(self.client.post("/api/chat/stream", data={
                    "async": "true", "request_id": str(uuid.uuid4()),
                    "chat_id": chat_id, "message": "secondo",
                }).status_code, 409)
                self.assertEqual(self.client.delete(f"/api/chats/{chat_id}").status_code, 409)
                self.assertEqual(invocation.call_count, 1)
            finally:
                release.set()
                self.wait(job_id)

    def test_distinct_chats_can_run_concurrently_and_are_marked_running(self):
        release = threading.Event()
        both_started = threading.Event()
        started = set()
        stream = self.backend.sdk_manager.stream_events

        async def held_stream(request, *args, **kwargs):
            async with aclosing(stream(request, *args, **kwargs)) as events:
                async for event in events:
                    if event["type"] == "tool.execution_start":
                        started.add(request.chat_id)
                        if len(started) == 2:
                            both_started.set()
                        if not await asyncio.to_thread(release.wait, 15):
                            raise TimeoutError("Lavori concorrenti non sbloccati")
                    yield event

        with patch.object(self.backend.sdk_manager, "stream_events", side_effect=held_stream):
            try:
                first_id, first_chat = self.start()
                second_chat_id = str(uuid.uuid4())
                second_id, returned_chat = self.start(chat_id=second_chat_id)
                self.assertNotEqual(first_chat, returned_chat)
                self.assertTrue(both_started.wait(10))

                response = self.client.get("/api/chats")
                self.assertEqual(response.status_code, 200)
                chats = {chat["id"]: chat for chat in response.json()}
                self.assertTrue(chats[first_chat]["running"])
                self.assertTrue(chats[second_chat_id]["running"])
                self.assertEqual(chats[first_chat]["job_id"], first_id)
                self.assertEqual(chats[second_chat_id]["job_id"], second_id)
            finally:
                release.set()
            self.assertEqual(self.wait(first_id)["status"], "done")
            self.assertEqual(self.wait(second_id)["status"], "done")

    def test_scheduling_failure_after_commit_marks_job_error(self):
        job_id = str(uuid.uuid4())
        host = self.backend.ASYNC_HOST
        with patch.object(host, "submit", side_effect=RuntimeError("host non disponibile")):
            response = self.client.post("/api/chat/stream", data={
                "message": "ciao", "async": "true", "request_id": job_id,
            })
        self.assertEqual(response.status_code, 500)
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT status, result FROM chat_jobs WHERE id = ?", (job_id,),
            ).fetchone()
        self.assertEqual(row["status"], "error")
        self.assertEqual(json.loads(row["result"])["code"], "job.failed")

    def test_shutdown_waits_for_task_and_records_interrupted_job(self):
        entered = threading.Event()
        closed = threading.Event()
        with tempfile.TemporaryDirectory() as home:
            backend = isolated_env.create_test_backend(self, home=home)
            FakeSdk(backend).install(self, streaming=True)
            client = isolated_env.test_client(backend)
            isolated_env.login(client)

            async def waiting_stream(*args, **kwargs):
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    closed.set()
                yield backend.sse({"type": "done"})

            job_id = str(uuid.uuid4())
            try:
                with patch.object(backend, "run_copilot_stream_async", side_effect=waiting_stream):
                    response = client.post("/api/chat/stream", data={
                        "message": "ciao", "async": "true", "request_id": job_id,
                    })
                    self.assertEqual(response.status_code, 202)
                    self.assertTrue(entered.wait(5))
                    self.assertFalse(any(
                        thread.name == f"copilot-{job_id}"
                        for thread in threading.enumerate()
                    ))
                    self.assertEqual(
                        backend.ASYNC_HOST.run(lambda: asyncio.sleep(0, result="tick")),
                        "tick",
                    )
                    backend.shutdown_runtime()
                self.assertTrue(closed.is_set())
                self.assertFalse(backend.ASYNC_HOST.started)
                self.assertFalse(backend.COMPONENTS["bureau.jobs"].task_futures)
                with backend.DATABASE_SCOPE.open():
                    row = backend.get_db().execute(
                        "SELECT status, result, abort_state FROM chat_jobs WHERE id = ?",
                        (job_id,),
                    ).fetchone()
                self.assertEqual(row["status"], "error")
                self.assertEqual(
                    json.loads(row["result"])["error_key"], "job.shutdown",
                )
                self.assertNotEqual(row["abort_state"], "confirmed")
            finally:
                backend.shutdown_runtime()

    def test_first_message_persists_agent_permissions(self):
        job_id, chat_id = self.start(permissions=json.dumps(["all"]))
        self.assertEqual(self.wait(job_id)["status"], "done")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT permissions FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
        self.assertEqual(json.loads(row["permissions"]), ["all"])

    def test_stream_progress_plan_and_async_approval_without_mode_flag(self):
        job_id, chat_id = self.start(
            stream=True, mode="plan", permissions=json.dumps(["all"]),
        )
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/chat/jobs/{job_id}").json()
            if job["progress"].get("content"):
                break
            time.sleep(0.01)
        self.assertEqual(job["status"], "running")
        self.assertEqual(job["progress"]["content"], "Parziale")
        self.assertEqual(job["progress"]["tools"][0]["data"]["name"], "read")
        self.assertTrue(self.wait(job_id)["result"]["pending_plan"])
        approval_id = str(uuid.uuid4())
        approved = self.client.post("/api/chat/plan/approve", json={
            "async": True, "request_id": approval_id, "chat_id": chat_id
        })
        self.assertEqual(approved.status_code, 202)
        self.assertEqual(self.wait(approval_id)["result"]["reply"], "Risposta")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT pending_plan FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
            self.assertIsNone(row["pending_plan"])
        self.assertEqual(self.client.delete(f"/api/chats/{chat_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/chat/jobs/{job_id}").status_code, 404)

    def test_stream_error_is_persisted_and_releases_chat(self):
        async def error_stream(*args, **kwargs):
            yield self.backend.sse({
                "type": "error", "chat_id": args[2],
                "error": "timeout: risposta troppo lenta",
            })

        with patch.object(self.backend, "run_copilot_stream_async", side_effect=error_stream):
            job_id, chat_id = self.start()
            result = self.wait(job_id)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["result"]["error"], "timeout: risposta troppo lenta")
        self.assertEqual(result["result"]["code"], "job.failed")
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.running_chat_job(chat_id))

    def test_terminal_jobs_schedule_push_for_success_and_error(self):
        events = []
        changed = threading.Condition()

        def capture(kind, chat_id, job_id):
            with changed:
                events.append((kind, chat_id, job_id))
                changed.notify_all()

        async def stream(*args, **kwargs):
            yield self.backend.sse({
                "type": outcome, "chat_id": args[2], "reply": "ok",
                "error": "errore simulato",
            })

        with patch.object(
            self.backend.COMPONENTS["bureau.web_push"],
            "schedule_event", side_effect=capture,
        ), \
                patch.object(self.backend, "run_copilot_stream_async", side_effect=stream):
            expected = []
            for outcome in ("done", "error", "cancelled"):
                job_id, chat_id = self.start()
                self.assertEqual(self.wait(job_id)["status"], outcome)
                expected.append((outcome, chat_id, job_id))
                with changed:
                    self.assertTrue(changed.wait_for(lambda: expected[-1] in events, timeout=2))
                    self.assertEqual(events.count(expected[-1]), 1)
            with changed:
                self.assertEqual([event for event in events if event in expected], expected)

    def test_auth_validation_and_restart_detection(self):
        self.assertEqual(isolated_env.test_client(self.backend).get(
            f"/api/chat/jobs/{uuid.uuid4()}").status_code, 401)
        self.assertEqual(self.client.post("/api/chat/stream", data={
            "async": "true", "message": "ciao", "request_id": "invalid"
        }).status_code, 400)
        missing = self.client.get(f"/api/chat/jobs/{uuid.uuid4()}")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], "job.not_found")
        job_id, chat_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("INSERT INTO chat_jobs (id, chat_id, status, owner_pid) "
                       "VALUES (?, ?, 'running', ?)", (job_id, chat_id, os.getpid()))
            db.commit()
        with patch.object(
            self.backend.COMPONENTS["bureau.jobs"], "process_exists",
            return_value=False,
        ):
            result = self.client.get(f"/api/chat/jobs/{job_id}").json()
        self.assertEqual(result["status"], "error")
        self.assertIn("server restart", result["result"]["error"])
        self.assertEqual(result["result"]["code"], "job.failed")

    def test_stream_endpoint_is_primary_and_old_endpoint_is_removed(self):
        self.assertEqual(self.client.post("/api/chat", json={
            "message": "no longer supported"
        }).status_code, 405)
        result = self.client.post("/api/chat/stream", data={
            "message": "stream"
        })
        self.assertEqual(result.status_code, 200)
        events = [json.loads(line.removeprefix("data: "))
                  for line in result.text.splitlines()
                  if line.startswith("data: ")]
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["reply"], "Risposta")


if __name__ == "__main__":
    unittest.main()
