import isolated_env
import asyncio
import base64
import json
import os
import threading
import time
import uuid
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import test_sdk_runner as runner
from providers.copilot.interactions import SdkInteractionTurn


HEADERS = {"X-Bureau-Request": "1"}


class SdkInteractionTests(runner.SdkRunnerTestCase):
    def setUp(self):
        super().setUp()
        self.scenario = self.question
        self.answers = []
        self.sends = 0
        self.send_order = []
        self.choice_payload = {
            "question": "Quale ambiente <script>?",
            "choices": ["Prova", "Produzione"], "allowFreeform": True,
        }
        self.client.create_session.side_effect = self.interactive_session
        self.client.resume_session.side_effect = self.interactive_session

    async def interactive_session(self, session_id, **options):
        handle = self.make_session(session_id)
        original_send = handle.send.side_effect
        async def send(prompt, **kwargs):
            self.sends += 1
            self.send_order.append(prompt)
            if kwargs.get("mode") is None:
                handle.scenario_task = asyncio.create_task(
                    self.scenario(handle, options)
                )
            return await original_send(prompt, **kwargs)

        handle.send.side_effect = send
        return handle

    async def question(self, handle, options):
        callback = handle.on.call_args.args[0]
        sdk_id = str(uuid.uuid4())
        callback(runner.sdk_event("user_input.requested", {
            **self.choice_payload, "requestId": sdk_id,
        }))
        answer = await options["interaction"]["on_user_input_request"](
            self.choice_payload, {},
        )
        self.answers.append(answer)
        callback(runner.sdk_event("user_input.completed", {
            "requestId": sdk_id, **answer,
        }))

    def test_operation_confirmation_settings_endpoint_is_removed(self):
        chat_id = self.browser.post("/api/new-chat", json={"provider": "cli"}).json()["chat_id"]
        url = f"/api/chats/{chat_id}/interactions/settings"
        self.assertEqual(self.browser.get(url).status_code, 404)
        self.assertIn(self.browser.put(
            url, json={"confirm_operations": True}, headers=HEADERS,
        ).status_code, (404, 405))

    def test_abort_without_runtime_persists_uncertain_state(self):
        chat_id = self.browser.post(
            "/api/new-chat", json={"provider": "cli"},
        ).json()["chat_id"]
        job_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_jobs "
                "(id, chat_id, status, owner_pid, runner) "
                "VALUES (?, ?, 'running', ?, 'sdk')",
                (job_id, chat_id, os.getpid()),
            )
            db.commit()
        response = self.browser.post(
            f"/api/chat/jobs/{job_id}/abort", json={}, headers=HEADERS,
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["abort_state"], "uncertain")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT abort_state FROM chat_jobs WHERE id = ?", (job_id,),
            ).fetchone()
            self.assertEqual(row["abort_state"], "uncertain")
        self.assertIn(chat_id, self.manager.blocked_sessions)

    def test_steering_has_stable_sdk_id_and_waits_for_root_idle(self):
        async def no_question(_handle, _options):
            return None

        self.scenario = no_question
        self.release.clear()
        job_id, _chat_id = self.start_job(provider="copilot")
        self.assertTrue(self.entered.wait(2))
        request_id = str(uuid.uuid4())
        payload = {"request_id": request_id, "text": "Concentrati sui test"}
        url = f"/api/chat/jobs/{job_id}/steer"
        sent = self.browser.post(url, json=payload, headers=HEADERS)
        self.assertEqual(sent.status_code, 202, sent.json())
        self.assertEqual(sent.json()["status"], "sent")
        self.assertTrue(sent.json()["message_id"])
        repeated = self.browser.post(url, json=payload, headers=HEADERS)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["message_id"], sent.json()["message_id"])
        self.assertEqual(self.send_order, ["ciao", "Concentrati sui test"])
        with self.backend.DATABASE_SCOPE.open():
            steer = self.backend.get_db().execute(
                "SELECT status, sdk_id FROM job_steers WHERE id = ?", (request_id,),
            ).fetchone()
            self.assertEqual((steer["status"], steer["sdk_id"]),
                             ("observed", sent.json()["message_id"]))
        self.release.set()
        self.assertEqual(self.wait_job(job_id)["status"], "done")

    def test_question_resolves_through_modular_runtime(self):
        self.scenario = self.question
        job_id, _chat_id = self.start_job(provider="copilot")
        deadline = time.monotonic() + 2
        interaction = None
        while time.monotonic() < deadline:
            status = self.browser.get(f"/api/chat/jobs/{job_id}").json()
            interaction = next(
                (item for item in status.get("interactions", [])
                 if item["status"] == "pending"),
                None,
            )
            if interaction:
                break
            time.sleep(0.01)
        self.assertIsNotNone(interaction, status)
        resolved = self.browser.post(
            f"/api/chat/jobs/{job_id}/interactions/{interaction['id']}/resolve",
            json={"action": "answer", "answer": "Prova", "freeform": False},
            headers=HEADERS,
        )
        self.assertEqual(resolved.status_code, 200, resolved.json())
        self.release.set()
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        self.assertEqual(self.answers[-1]["answer"], "Prova")

    def test_question_answer_can_include_supported_image(self):
        self.choice_payload["imageAttachmentConstraints"] = {
            "allowedMimeTypes": ["image/png"],
            "maxBytesPerImage": 128,
            "maxCount": 2,
        }
        job_id, _chat_id = self.start_job(provider="copilot")
        deadline = time.monotonic() + 2
        interaction = None
        while time.monotonic() < deadline:
            status = self.browser.get(f"/api/chat/jobs/{job_id}").json()
            interaction = next(
                (item for item in status.get("interactions", [])
                 if item["status"] == "pending"),
                None,
            )
            if interaction:
                break
            time.sleep(0.01)
        self.assertIsNotNone(interaction, status)
        self.assertEqual(
            interaction["payload"]["image_attachment_constraints"],
            {
                "allowed_mime_types": ["image/png"],
                "max_bytes_per_image": 128,
                "max_count": 2,
            },
        )
        decision = {
            "action": "answer",
            "answer": "Eccolo, analizza l'immagine.",
            "freeform": True,
        }
        endpoint = (
            f"/api/chat/jobs/{job_id}/interactions/{interaction['id']}/resolve"
        )
        oversized = self.browser.post(
            endpoint,
            data={"decision": json.dumps(decision)},
            files={"files": ("large.png", b"x" * 129)},
            headers=HEADERS,
        )
        self.assertEqual(oversized.status_code, 400, oversized.json())
        unsupported = self.browser.post(
            endpoint,
            data={"decision": json.dumps(decision)},
            files={"files": ("notes.txt", b"testo")},
            headers=HEADERS,
        )
        self.assertEqual(unsupported.status_code, 400, unsupported.json())
        image = b"\x89PNG\r\n\x1a\nimmagine"
        resolved = self.browser.post(
            endpoint,
            data={"decision": json.dumps(decision)},
            files={"files": ("robot.png", image)},
            headers=HEADERS,
        )
        self.assertEqual(resolved.status_code, 200, resolved.json())
        self.release.set()
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        self.assertEqual(self.answers[-1]["attachments"], [{
            "type": "image",
            "data": base64.b64encode(image).decode("ascii"),
            "mimeType": "image/png",
            "displayName": "robot.png",
        }])
        with self.backend.DATABASE_SCOPE.open():
            saved = self.backend.get_db().execute(
                "SELECT decision FROM job_interactions WHERE id = ?",
                (interaction["id"],),
            ).fetchone()
        self.assertNotIn("data", saved["decision"])
        self.assertFalse(list(self.backend.UPLOAD_DIR.glob("*")))

    def test_question_confirmation_can_arrive_before_delivery_is_recorded(self):
        self.scenario = self.question
        job_id, _chat_id = self.start_job(provider="copilot")
        deadline = time.monotonic() + 2
        interaction = None
        while time.monotonic() < deadline:
            status = self.browser.get(f"/api/chat/jobs/{job_id}").json()
            interaction = next(
                (item for item in status.get("interactions", [])
                 if item["status"] == "pending"),
                None,
            )
            if interaction:
                break
            time.sleep(0.01)
        self.assertIsNotNone(interaction, status)
        turn = self.manager.connection.turns[job_id]
        deliver = turn.deliver

        async def confirm_before_delivery(interaction_id):
            await turn.confirm(interaction["sdk_id"])
            await deliver(interaction_id)

        turn.deliver = confirm_before_delivery
        resolved = self.browser.post(
            f"/api/chat/jobs/{job_id}/interactions/{interaction['id']}/resolve",
            json={"action": "answer", "answer": "Prova", "freeform": False},
            headers=HEADERS,
        )
        self.assertEqual(resolved.status_code, 200, resolved.json())
        self.release.set()
        result = self.wait_job(job_id)
        self.assertEqual(result["status"], "done", result)
        self.assertEqual(result["interactions"][0]["status"], "resolved")
        self.assertIsNotNone(result["interactions"][0]["delivered_at"])
        self.assertIsNotNone(result["interactions"][0]["confirmed_at"])

    def test_answer_can_arrive_immediately_after_question_commit(self):
        committed = threading.Event()
        release_insert = threading.Event()
        services = self.manager.services
        connect = self.backend.database.connect_db

        async def delayed(operation):
            result = await services.run_db(operation)
            if operation.__name__ == "insert":
                committed.set()
                await asyncio.to_thread(release_insert.wait)
            return result

        def checked_connect(path):
            self.assertIsNot(threading.current_thread(), self.backend.ASYNC_HOST.thread)
            return connect(path)

        self.manager.services = replace(services, run_db=delayed)
        try:
            with patch.object(self.backend.database, "connect_db", side_effect=checked_connect):
                job_id, _chat_id = self.start_job(provider="copilot")
                self.assertTrue(committed.wait(5))
                status = self.browser.get(f"/api/chat/jobs/{job_id}").json()
                interaction = status["interactions"][0]
                resolved = self.browser.post(
                    f"/api/chat/jobs/{job_id}/interactions/{interaction['id']}/resolve",
                    json={"action": "answer", "answer": "Prova", "freeform": False},
                    headers=HEADERS,
                )
                self.assertEqual(resolved.status_code, 200, resolved.json())
                release_insert.set()
                self.release.set()
                self.assertEqual(self.wait_job(job_id)["status"], "done")
                self.assertEqual(len(self.answers), 1)
        finally:
            release_insert.set()
            self.manager.services = services

    def test_close_waits_for_cancelled_question_insert(self):
        started = threading.Event()
        release_insert = threading.Event()
        services = self.manager.services
        job_id = str(uuid.uuid4())
        turn = SdkInteractionTurn(self.manager, SimpleNamespace(chat_id="chat"), job_id)

        async def delayed(operation):
            if operation.__name__ != "insert":
                return await services.run_db(operation)

            def insert(db):
                started.set()
                if not release_insert.wait(5):
                    raise TimeoutError("Inserimento non sbloccato")
                return operation(db)

            return await services.run_db(insert)

        turn.services = replace(services, run_db=delayed)

        async def exercise():
            question = asyncio.create_task(turn.ask("question", {}, sdk_id="sdk"))
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            question.cancel()
            closing = asyncio.create_task(turn.close())
            try:
                await asyncio.sleep(0.05)
                self.assertFalse(closing.done())
            finally:
                release_insert.set()
            result = await asyncio.gather(question, return_exceptions=True)
            self.assertIsInstance(result[0], asyncio.CancelledError)
            await closing

        try:
            self.backend.ASYNC_HOST.run(exercise(), timeout=10)
        finally:
            release_insert.set()
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT status FROM job_interactions WHERE job_id = ?", (job_id,),
            ).fetchone()
            self.assertEqual(row["status"], "interrupted")

    def test_queue_limit_fifo_cancel_and_explicit_resume(self):
        async def no_question(_handle, _options):
            return None

        self.scenario = no_question
        self.release.clear()
        job_id, chat_id = self.start_job(auto_tier="hydrafusion")
        self.assertTrue(self.entered.wait(2))
        with self.backend.DATABASE_SCOPE.open():
            self.backend.get_db().execute(
                "UPDATE chats SET reasoning_effort = 'high' WHERE id = ?", (chat_id,)
            )
            self.backend.get_db().commit()
        ids = [str(uuid.uuid4()) for _ in range(6)]
        queue_url = f"/api/chats/{chat_id}/queue"
        for index, item_id in enumerate(ids[:5]):
            response = self.browser.post(queue_url, json={
                "request_id": item_id, "text": f"Messaggio {index}",
            }, headers=HEADERS)
            self.assertEqual(response.status_code, 202, response.json())
        full = self.browser.post(queue_url, json={
            "request_id": ids[5], "text": "Sesto messaggio",
        }, headers=HEADERS)
        self.assertEqual(full.status_code, 409)
        self.assertEqual(len(self.browser.get(queue_url).json()["items"]), 5)
        with self.backend.DATABASE_SCOPE.open():
            saved = self.backend.get_db().execute(
                "SELECT request_json FROM chat_queue WHERE id = ?", (ids[0],)
            ).fetchone()["request_json"]
        self.assertEqual(json.loads(saved)["auto_tier"], "hydrafusion")
        self.assertEqual(json.loads(saved)["reasoning_effort"], "high")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chat_queue SET status = 'dispatching' WHERE id = ?",
                (ids[1],),
            )
            db.commit()
        dispatched = self.browser.post(
            f"{queue_url}/{ids[1]}/cancel", json={}, headers=HEADERS,
        )
        self.assertEqual(dispatched.status_code, 409)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chat_queue SET status = 'queued' WHERE id = ?",
                (ids[1],),
            )
            db.commit()
        cancelled = self.browser.post(
            f"{queue_url}/{ids[0]}/cancel", json={}, headers=HEADERS,
        )
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["status"], "cancelled")
        self.release.set()
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        for item_id in ids[1:5]:
            self.assertEqual(self.wait_job(item_id, queued=True)["status"], "done")
        self.assertEqual(
            self.send_order,
            ["ciao", "Messaggio 1", "Messaggio 2", "Messaggio 3", "Messaggio 4"],
        )
        queue = self.browser.get(queue_url).json()["items"]
        self.assertEqual(
            [item["id"] for item in queue if item["status"] == "completed"], ids[1:5],
        )

    def test_queue_schema_migration_assigns_stable_sequence(self):
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DROP TABLE chat_queue")
            db.execute(
                """CREATE TABLE chat_queue (
                    id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, content TEXT NOT NULL,
                    request_json TEXT NOT NULL, status TEXT NOT NULL,
                    owner_pid INTEGER NOT NULL, message_id TEXT,
                    created_at REAL NOT NULL, updated_at REAL NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX chat_queue_order ON chat_queue(chat_id, created_at, id)"
            )
            for item_id in ("z", "a"):
                db.execute(
                    "INSERT INTO chat_queue "
                    "(id, chat_id, content, request_json, status, owner_pid, "
                    "created_at, updated_at) VALUES (?, 'chat', ?, '{}', 'queued', ?, 1, 1)",
                    (item_id, item_id, os.getpid()),
                )
            db.commit()
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            rows = db.execute(
                "SELECT id, sequence FROM chat_queue ORDER BY sequence"
            ).fetchall()
            self.assertEqual([(row["id"], row["sequence"]) for row in rows], [
                ("a", 1), ("z", 2),
            ])
            columns = [
                row[2] for row in db.execute("PRAGMA index_info(chat_queue_order)")
            ]
            self.assertEqual(columns, ["chat_id", "sequence"])

    def test_migration_clears_legacy_operation_approvals(self):
        chat_id = self.browser.post("/api/new-chat", json={"provider": "cli"}).json()["chat_id"]
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "ALTER TABLE chats ADD COLUMN confirm_operations INTEGER NOT NULL DEFAULT 1"
            )
            # La riga esiste già dalla creazione della chat: resta con il valore legacy 1.
            db.execute(
                "INSERT OR IGNORE INTO chats (id, title, created_at, confirm_operations) "
                "VALUES (?, 'Legacy', ?, 1)",
                (chat_id, runner.TIMESTAMP),
            )
            db.execute(
                "INSERT INTO job_interactions "
                "(id, chat_id, job_id, generation, kind, payload, status, expires_at, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'permission', '{}', 'pending', ?, ?, ?)",
                (str(uuid.uuid4()), chat_id, str(uuid.uuid4()), "legacy",
                 time.time() + 60, time.time(), time.time()),
            )
            db.commit()
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertEqual(db.execute(
                "SELECT confirm_operations FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()["confirm_operations"], 0)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM job_interactions WHERE kind = 'permission'"
            ).fetchone()[0], 0)

    def test_migration_is_additive_and_repeatable(self):
        self.backend.init_db()
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertNotIn("confirm_operations", {
                row["name"] for row in db.execute("PRAGMA table_info(chats)")
            })
            self.assertIn("runtime_generation", {
                row["name"] for row in db.execute("PRAGMA table_info(chat_jobs)")
            })
            self.assertIsNone(db.execute(
                "SELECT name FROM sqlite_master WHERE name = 'messages'"
            ).fetchone())
