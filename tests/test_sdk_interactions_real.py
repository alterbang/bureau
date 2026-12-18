import isolated_env
"""Interazioni end-to-end opt-in: runtime reale, HOME e sessioni sacrificabili."""

import json
import os
import threading
import time
import unittest
import uuid

from test_sdk_compatibility import REAL_SDK_ENABLED, SdkCompatibilityTestCase


@unittest.skipUnless(REAL_SDK_ENABLED,
                     "Impostare BUREAU_TEST_REAL_SDK=1 per usare crediti Copilot")
class SdkRealInteractionTestCase(SdkCompatibilityTestCase):
    def start_job(self, prompt, permissions=(), plan=False, **extra):
        chat_id = self.new_chat(permissions)
        job_id = str(uuid.uuid4())
        response = self.client.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": prompt, "permissions": json.dumps(permissions),
            "async": "true", "request_id": job_id, "plan": str(plan).lower(), **extra,
        })
        self.assertEqual(response.status_code, 202, response.json())
        self.addCleanup(self.finish_job, job_id)
        return job_id, chat_id

    def finish_job(self, job_id):
        status = self.client.get(f"/api/chat/jobs/{job_id}").json()
        if status["status"] == "running":
            self.backend.sdk_manager.close()
        for thread in threading.enumerate():
            if thread.name == f"copilot-{job_id}":
                thread.join(30)
                self.assertFalse(thread.is_alive())

    def wait_state(self, job_id, predicate, timeout=120):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            response = self.client.get(f"/api/chat/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            status = response.json()
            if predicate(status):
                return status
            if status["status"] != "running":
                self.fail(f"Lavoro terminato prima dello stato atteso: {status}")
            time.sleep(0.05)
        self.fail(f"Stato atteso non raggiunto: {status}")

    def pending(self, job_id):
        status = self.wait_state(job_id, lambda state: any(
            item["status"] == "pending" for item in state["interactions"]
        ))
        return next(item for item in status["interactions"] if item["status"] == "pending")

    def resolve(self, job_id, item, decision, client=None):
        return (client or self.client).post(
            f"/api/chat/jobs/{job_id}/interactions/{item['id']}/resolve",
            json=decision, headers={"X-Bureau-Request": "1"},
        )

    def result(self, job_id):
        return self.wait_state(job_id, lambda state: state["status"] != "running")

    def user_messages(self, chat_id):
        path = self.backend.SESSION_STATE_DIR / chat_id / "events.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines()]
        return [
            event["data"]["content"] for event in events
            if event["type"] == "user.message" and not event.get("agentId")
        ]

    def assert_single_prompt(self, chat_id):
        messages = self.user_messages(chat_id)
        self.assertEqual(len(messages), 1)
        return messages


class SdkRealInteractionTests(SdkRealInteractionTestCase):
    def test_copy_real_preserves_history_and_uses_target_directory(self):
        source_id = self.new_chat()
        self.send(
            source_id,
            "Memorizza il codice BUREAU-COPIA-731. Rispondi solo MEMORIZZATO.",
        )
        original = self.backend.SESSION_STATE_DIR / source_id / "events.jsonl"
        original_content = original.read_bytes()
        target = self.project.parent / f"copia-{uuid.uuid4()}"
        target.mkdir()
        (target / "posizione-copia.txt").write_text("DIRECTORY-COPIA-829")
        response = self.client.post(
            f"/api/chats/{source_id}/copy", json={"cwd": str(target)},
        )
        self.assertEqual(response.status_code, 200, response.json())
        copied_id = response.json()["chat_id"]
        self.assertNotEqual(copied_id, source_id)
        history = self.client.get(f"/api/chats/{copied_id}")
        self.assertEqual(history.status_code, 200, history.json())
        self.assertTrue(any("BUREAU-COPIA-731" in m["content"] for m in history.json()))
        copied_folder = self.backend.SESSION_STATE_DIR / copied_id
        self.assertEqual(
            self.backend.read_session_metadata(copied_folder).get("cwd"), str(target),
        )
        events = self.send(
            copied_id,
            "Leggi il file relativo posizione-copia.txt nella directory corrente, "
            "senza cambiarla e senza modificare file. Rispondi col contenuto del file "
            "e col codice che ti ho chiesto di memorizzare.",
            permissions=("all",),
        )
        self.assertIn("BUREAU-COPIA-731", events[-1]["reply"])
        self.assertIn("DIRECTORY-COPIA-829", events[-1]["reply"])
        self.assertEqual(original.read_bytes(), original_content)
        chats = self.client.get("/api/chats")
        self.assertEqual(chats.status_code, 200, chats.json())
        copied = next(c for c in chats.json() if c["id"] == copied_id)
        self.assertEqual(copied["cwd"], str(target))

    def test_rewind_real_both_modes_on_sacrificial_session(self):
        chat_id = self.new_chat(("all",))
        target = self.project / "rewind-prova.txt"
        turns = [
            (
                "REWIND-BASE-731",
                "printf BASE > rewind-prova.txt",
                "BASE-CREATO",
                "BASE",
            ),
            (
                "REWIND-SECONDO-284",
                "printf SECONDO > rewind-prova.txt",
                "SECONDO-SCRITTO",
                "SECONDO",
            ),
            (
                "REWIND-TERZO-963",
                "printf TERZO > rewind-prova.txt",
                "TERZO-SCRITTO",
                "TERZO",
            ),
        ]
        for marker, command, reply, content in turns:
            prompt = (
                f"Usa una sola volta lo strumento shell per eseguire esattamente "
                f"`{command}` nella directory corrente. Non eseguire altri comandi "
                f"e non modificare altri file. Dopo rispondi solo {reply}. "
                f"Riferimento {marker}."
            )
            self.send(chat_id, prompt, permissions=("all",))
            self.assertEqual(target.read_text(), content)

        def point_for(target_chat_id, marker, mode):
            points = self.client.get(
                f"/api/chats/{target_chat_id}/rewind-points"
            )
            self.assertEqual(points.status_code, 200, points.json())
            point = next(
                item for item in points.json()["points"]
                if marker in item["user_message"]
            )
            preview = self.client.post(
                f"/api/chats/{target_chat_id}/rewind/preview",
                json={"event_id": point["event_id"], "mode": mode},
                headers={"X-Bureau-Request": "1"},
            )
            self.assertEqual(preview.status_code, 200, preview.json())
            request_id = str(uuid.uuid4())
            response = self.client.post(
                f"/api/chats/{target_chat_id}/rewind",
                json={
                    "request_id": request_id,
                    "event_id": point["event_id"],
                    "revision": preview.json()["revision"],
                    "mode": mode,
                },
                headers={"X-Bureau-Request": "1"},
            )
            self.assertEqual(response.status_code, 200, response.json())
            return response.json()

        conversation = point_for(chat_id, "REWIND-TERZO-963", "conversation")
        self.assertEqual(conversation["status"], "succeeded", conversation)
        self.assertTrue(conversation["result"]["conversation_truncated"])
        self.assertEqual(target.read_text(), "TERZO")
        messages = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertFalse(any(
            "REWIND-TERZO-963" in message["content"]
            for message in messages if message["role"] == "user"
        ))

        target.write_text("MODIFICATO-MANUALMENTE")
        files = point_for(
            chat_id, "REWIND-SECONDO-284", "conversation-and-files",
        )
        self.assertEqual(files["status"], "partial", files)
        self.assertTrue(files["result"]["conversation_truncated"])
        self.assertEqual(target.read_text(), "MODIFICATO-MANUALMENTE")
        self.assertEqual(files["result"]["skipped_files"][0]["reason"], "user-modified")
        messages = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertFalse(any(
            "REWIND-SECONDO-284" in message["content"]
            for message in messages if message["role"] == "user"
        ))

        file_chat_id = self.new_chat(("all",))
        file_target = self.project / "rewind-file-prova.txt"
        for marker, command, reply, content in (
            (
                "REWIND-FILE-BASE-574",
                "printf BASE > rewind-file-prova.txt",
                "FILE-BASE-CREATO",
                "BASE",
            ),
            (
                "REWIND-FILE-ULTIMO-825",
                "printf ULTIMO > rewind-file-prova.txt",
                "FILE-ULTIMO-SCRITTO",
                "ULTIMO",
            ),
        ):
            prompt = (
                f"Usa una sola volta lo strumento shell per eseguire esattamente "
                f"`{command}` nella directory corrente. Non eseguire altri comandi "
                f"e non modificare altri file. Dopo rispondi solo {reply}. "
                f"Riferimento {marker}."
            )
            self.send(file_chat_id, prompt, permissions=("all",))
            self.assertEqual(file_target.read_text(), content)
        restored = point_for(
            file_chat_id, "REWIND-FILE-ULTIMO-825", "conversation-and-files",
        )
        self.assertEqual(restored["status"], "succeeded", restored)
        self.assertEqual(file_target.read_text(), "BASE")

        cli_chat_id = str(uuid.uuid4())
        self.cli(
            cli_chat_id,
            "Rispondi solo CLI-REWIND-BASE-417. Riferimento CLI-REWIND-BASE-417.",
            is_new=True,
        )
        cli_rewind = point_for(
            cli_chat_id, "CLI-REWIND-BASE-417", "conversation",
        )
        self.assertEqual(cli_rewind["status"], "succeeded", cli_rewind)
        cli_messages = self.client.get(f"/api/chats/{cli_chat_id}").json()
        self.assertFalse(any(
            "CLI-REWIND-BASE-417" in message["content"]
            for message in cli_messages if message["role"] == "user"
        ))

        config = self.backend.CONFIG
        self.backend.sdk_manager.close()
        self.backend = isolated_env.create_test_backend(self, config=config)
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)
        self.addCleanup(self.backend.sdk_manager.close)
        reopened_history = self.client.get(f"/api/chats/{cli_chat_id}")
        self.assertEqual(reopened_history.status_code, 200, reopened_history.json())
        self.assertEqual(reopened_history.json(), [])

    def wait_for_tool_start(self, job_id):
        return self.wait_state(job_id, lambda state: any(
            item.get("type") == "tool.execution_start"
            for item in state["progress"].get("tools", [])
        ))

    def sleep_job_prompt(self, marker, seconds=25):
        return (
            "Nel repository temporaneo di prova, esegui una sola volta il comando "
            f"`sleep {seconds}` tramite lo strumento shell, senza altri comandi. "
            f"Quando termina, rispondi esattamente {marker}. Non modificare file."
        )

    def test_phase_two_real_abort_during_shell_tool(self):
        job_id, _chat_id = self.start_job(
            self.sleep_job_prompt("ABORT-FINE", 45), permissions=("all",),
        )
        self.wait_for_tool_start(job_id)
        response = self.client.post(
            f"/api/chat/jobs/{job_id}/abort", json={},
            headers={"X-Bureau-Request": "1"},
        )
        self.assertEqual(response.status_code, 202, response.json())
        result = self.result(job_id)
        self.assertEqual(result["status"], "cancelled", result)
        self.assertEqual(result["abort_state"], "confirmed", result)
        self.assert_single_prompt(result["chat_id"])

    def test_phase_two_real_steering_during_shell_tool(self):
        job_id, chat_id = self.start_job(
            self.sleep_job_prompt("STEERING-RADICE", 25), permissions=("all",),
        )
        self.wait_for_tool_start(job_id)
        request_id = str(uuid.uuid4())
        response = self.client.post(
            f"/api/chat/jobs/{job_id}/steer",
            json={
                "request_id": request_id,
                "text": "Dopo il comando, aggiungi anche il codice INDICAZIONE-REALE-817.",
            },
            headers={"X-Bureau-Request": "1"},
        )
        self.assertEqual(response.status_code, 202, response.json())
        self.assertEqual(response.json()["status"], "sent")
        self.assertTrue(response.json()["message_id"])
        result = self.result(job_id)
        self.assertEqual(result["status"], "done", result)
        self.assertIn("INDICAZIONE-REALE-817", result["result"]["reply"])
        messages = self.user_messages(chat_id)
        self.assertEqual(len(messages), 2)
        self.assertIn("STEERING-RADICE", messages[0])
        self.assertIn("INDICAZIONE-REALE-817", messages[1])
        steer = next(item for item in result["steers"] if item["id"] == request_id)
        self.assertEqual(steer["status"], "observed", steer)
        self.assertEqual(steer["sdk_id"], response.json()["message_id"])
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT root_message_id FROM job_steers WHERE id = ?", (request_id,),
            ).fetchone()
            root_id = self.backend.get_db().execute(
                "SELECT sdk_message_id FROM chat_jobs WHERE id = ?", (job_id,),
            ).fetchone()["sdk_message_id"]
        self.assertEqual(row["root_message_id"], root_id)

    def test_phase_two_real_queue_dispatches_in_fifo_order(self):
        job_id, chat_id = self.start_job(
            self.sleep_job_prompt("CODA-RADICE", 20), permissions=("all",),
        )
        self.wait_for_tool_start(job_id)
        queue_url = f"/api/chats/{chat_id}/queue"
        expected = ["CODA-REALE-UNO-618", "CODA-REALE-DUE-942"]
        queued_ids = []
        for code in expected:
            item_id = str(uuid.uuid4())
            response = self.client.post(
                queue_url, json={
                    "request_id": item_id,
                    "text": f"Rispondi esattamente con {code}, senza usare strumenti.",
                }, headers={"X-Bureau-Request": "1"},
            )
            self.assertEqual(response.status_code, 202, response.json())
            queued_ids.append(item_id)

        root = self.result(job_id)
        self.assertEqual(root["status"], "done", root)
        for item_id, code in zip(queued_ids, expected):
            result = self.wait_state(item_id, lambda state: state["status"] != "running")
            self.assertEqual(result["status"], "done", result)
            self.assertIn(code, result["result"]["reply"])

        queue = self.client.get(queue_url).json()["items"]
        completed = [item["id"] for item in queue if item["status"] == "completed"]
        self.assertEqual(completed, queued_ids)
        user_messages = self.user_messages(chat_id)
        self.assertEqual(len(user_messages), 3)
        self.assertIn("CODA-RADICE", user_messages[0])
        for index, code in enumerate(expected, start=1):
            self.assertIn(code, user_messages[index])

    def test_question_choices_and_freeform_in_ask(self):
        for freeform in (False, True):
            with self.subTest(freeform=freeform):
                prompt = (
                    "Devi usare adesso il tool ask_user una sola volta. "
                    "Domanda esatta: CODICE-PROVA? "
                    + ("Non fornire scelte: attendi una risposta libera. " if freeform else
                       "Offri esattamente le scelte ALFA e BETA, senza risposta libera. ")
                    + "Dopo la risposta ripeti il codice ricevuto e concludi. Non usare altri tool."
                )
                job_id, chat_id = self.start_job(prompt)
                item = self.pending(job_id)
                self.assertEqual(item["kind"], "question")
                self.assertTrue(item["sdk_id"])
                answer = "LIBERO-725" if freeform else item["payload"]["choices"][0]
                if freeform:
                    self.assertTrue(item["payload"]["allow_freeform"])
                response = self.resolve(job_id, item, {
                    "action": "answer", "answer": answer, "freeform": freeform,
                })
                self.assertEqual(response.status_code, 200, response.json())
                result = self.result(job_id)
                self.assertEqual(result["status"], "done", result)
                self.assertEqual(result["interactions"][0]["status"], "resolved")
                self.assertIsNotNone(result["interactions"][0]["delivered_at"])
                self.assertIsNotNone(result["interactions"][0]["confirmed_at"])
                self.assertIn(answer, result["result"]["reply"])
                self.assert_single_prompt(chat_id)
