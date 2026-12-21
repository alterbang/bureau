import isolated_env
import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

from bureau.core.service_result import localized_message


SESSION_ID = "00000000-0000-4000-8000-000000000123"


def fake_acp():
    pending = None
    reversed_requests = []

    def send(message):
        print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)

    def update(kind, text):
        send({"method": "session/update", "params": {"sessionId": SESSION_ID, "update": {
            "sessionUpdate": kind, "content": {"type": "text", "text": text},
        }}})

    for line in sys.stdin:
        message = json.loads(line)
        if "method" not in message:
            if pending and message.get("id") == "permission":
                option = message.get("result", {}).get("outcome", {}).get("optionId")
                if option != "allow":
                    send({"id": pending, "error": {"message": "permesso non concesso"}})
                else:
                    send({"method": "session/update", "params": {"sessionId": SESSION_ID, "update": {
                        "sessionUpdate": "usage_update", "used": 12000, "size": 1048576,
                    }}})
                    update("agent_message_chunk", "Fatto")
                    send({"id": pending, "result": {
                        "stopReason": "end_turn",
                        "usage": {
                            "inputTokens": 2000,
                            "cachedReadTokens": 8000,
                            "cachedWriteTokens": 0,
                            "outputTokens": 50,
                        },
                    }})
                pending = None
            continue
        method, params = message["method"], message.get("params", {})
        if method == "session/cancel":
            if pending:
                send({"id": pending, "result": {"stopReason": "cancelled"}})
                pending = None
            continue
        if method == "test/no-response":
            continue
        if method == "test/exit":
            return
        if method == "test/reverse":
            reversed_requests.append(message)
            if len(reversed_requests) == 2:
                for request in reversed(reversed_requests):
                    send({"id": request["id"], "result": request["params"]["value"]})
                reversed_requests.clear()
            continue
        result = {}
        if method == "initialize":
            result = {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}
        elif method in {"session/new", "session/resume"}:
            result = {"sessionId": SESSION_ID, "models": {
                "currentModelId": "gemini-test",
                "availableModels": [{"modelId": "gemini-test", "name": "Gemini test"}],
            }}
        elif method == "session/list":
            result = {"sessions": [{"sessionId": SESSION_ID, "cwd": os.getcwd(),
                                    "title": "Sessione di prova", "updatedAt": "2026-01-01T00:00:00Z"}]}
        elif method == "session/load":
            update("user_message_chunk", "Ciao")
            update("agent_message_chunk", "Salve")
        elif method == "session/prompt":
            pending = message["id"]
            text = params["prompt"][0]["text"]
            if text == "service":
                update("agent_thought_chunk", "Thinking")
                update("agent_message_chunk", "A ")
                update("agent_message_chunk", "title")
                send({"id": pending, "result": {"stopReason": "end_turn"}})
                pending = None
                continue
            if text.startswith("/image\n\n[Bureau /image]") or (
                text.startswith("/image medium ") and "moderate detail" in text
            ):
                for event in [
                    {"sessionUpdate": "tool_call", "toolCallId": "gen", "name": "generate_image",
                     "rawInput": {"prompt": "Cat"}},
                    {"sessionUpdate": "tool_call_update", "toolCallId": "gen", "status": "completed",
                     "content": [{"type": "content", "content": {"type": "image",
                                  "data": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8uoAAAAASUVORK5CYII="}}]},
                ]:
                    send({"method": "session/update", "params": {"sessionId": SESSION_ID, "update": event}})
            if params["prompt"][0]["text"] == "attendi":
                continue
            if params["prompt"][0]["text"] == "permesso-non-valido":
                send({"id": "permission", "method": "session/request_permission", "params": {
                    "sessionId": SESSION_ID, "options": [],
                }})
                continue
            send({"id": "permission", "method": "session/request_permission", "params": {
                "sessionId": SESSION_ID, "toolCall": {"title": "Comando di prova"},
                "options": [{"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                            {"optionId": "deny", "name": "Deny", "kind": "reject_once"}],
            }})
            continue
        send({"id": message["id"], "result": result})


class AntigravityProviderTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.antigravity_dir = Path(self.home.name) / ".gemini" / "antigravity-cli"
        self.b = isolated_env.create_test_backend(self,
            home=self.home.name, antigravity_bin=sys.executable,
            antigravity_dir=self.antigravity_dir,
        )
        self.provider = self.b.create_antigravity_provider()
        self.b.PROVIDER_REGISTRY.replace_adapter("antigravity", self.provider)
        runtimes = self.b.COMPONENTS["bureau.providers"].runtimes
        previous_runtime = runtimes["antigravity"]
        runtimes["antigravity"] = self.provider.manager
        self.addCleanup(runtimes.__setitem__, "antigravity", previous_runtime)
        self.manager = self.provider.manager
        real_create_process = asyncio.create_subprocess_exec
        project_root = str(Path(__file__).resolve().parents[1])

        async def fake_process(*_command, **kwargs):
            kwargs.pop("env", None)
            environment = {
                **os.environ,
                "PYTHONPATH": os.pathsep.join(filter(None, (
                    project_root, os.environ.get("PYTHONPATH", ""),
                ))),
            }
            return await real_create_process(
                sys.executable, str(Path(__file__).resolve()), "--fake-acp",
                env=environment, **kwargs,
            )

        patcher = patch.object(
            asyncio, "create_subprocess_exec", side_effect=fake_process,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.provider.close)
        with self.b.DATABASE_SCOPE.open():
            db = self.b.get_db()
            db.execute("DELETE FROM chat_jobs")
            db.execute("DELETE FROM chats")
            db.commit()
        self.client = isolated_env.test_client(self.b)
        isolated_env.login(self.client)

    def create(self):
        response = self.client.post("/api/new-chat", json={"provider": "antigravity"})
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()["chat_id"]

    def submit(self, chat_id, text):
        job_id = str(uuid.uuid4())
        response = self.client.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": text, "mode": "agent", "permissions": '["all"]',
            "async": "true", "request_id": job_id,
        })
        self.assertEqual(response.status_code, 202, response.json())
        return job_id

    def wait(self, job_id, status):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/chat/jobs/{job_id}").json()
            if job["status"] == status:
                return job
            time.sleep(.02)
        self.fail(f"Lavoro non nello stato {status}: {job}")

    def test_service_prompt_cleans_up_on_success_and_permission_request(self):
        with patch("providers.antigravity.integration.subprocess.run") as clean:
            clean.return_value.stdout = "Deleted 1 conversation"
            self.assertEqual(self.provider.prompt("service"), "A title")
            with self.assertRaises(RuntimeError):
                self.provider.prompt("needs permission")
        self.assertEqual(clean.call_count, 2)
        for call in clean.call_args_list:
            self.assertEqual(call.args[0][1:], ["conversations", "clean", "--yes", SESSION_ID])

    def test_agent_permission_stream_and_history(self):
        chat_id = self.create()
        response = self.client.post(f"/api/chats/{chat_id}/permissions",
                                    json={"mode": "ask", "permissions": []})
        self.assertEqual(response.status_code, 405)
        response = self.client.put(f"/api/chats/{chat_id}/permissions",
                                   json={"mode": "ask", "permissions": []})
        self.assertEqual(response.status_code, 400)
        response = self.client.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": "no", "mode": "edit",
            "permissions": '["shell","write"]', "async": "true",
        })
        self.assertEqual(response.status_code, 400)
        job = self.wait(self.submit(chat_id, "ciao"), "done")
        self.assertEqual(job["runner"], "antigravity")
        self.assertEqual(job["result"]["reply"], "Fatto")
        self.assertEqual(job["result"]["model"], "gemini-test")
        self.assertFalse(job["result"]["auto_model"])
        self.assertEqual(job["result"]["message_usage"], {"cached_percent": 80.0})
        self.assertEqual(job["progress"]["context"], {"current_tokens": 12000, "token_limit": 1048576})
        response = self.client.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([(m["role"], m["content"]) for m in response.json()],
                         [("user", "Ciao"), ("bot", "Salve")])

    def test_generated_image_from_acp_tool_result(self):
        chat = self.create()
        for command in ("/image", "/image medium un gatto"):
            job = self.wait(self.submit(chat, command), "done")
            image, = job["progress"]["images"]
            self.assertEqual(image["generation"]["prompt"], "Cat")
            self.assertNotIn("quality", image["generation"])
            self.assertEqual(self.client.get(image["image_url"]).headers["Content-Type"], "image/png")

    def test_invalid_permission_job_is_localized_without_resending(self):
        chat_id = self.create()
        job_id = self.submit(chat_id, "permesso-non-valido")
        english = self.wait(job_id, "error")
        self.assertEqual(english["result"]["error"], "Invalid provider permission request")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get(f"/api/chat/jobs/{job_id}").json()
        self.assertEqual(
            italian["result"]["error"], "Richiesta di autorizzazione provider non valida",
        )
        self.assertIn(chat_id, self.manager.blocked_sessions)

    def test_permission_without_temporary_choice_is_rejected(self):
        async def verify():
            with patch.object(self.manager, "send_async", new=AsyncMock()) as send:
                with self.assertRaises(RuntimeError) as error:
                    await self.provider._grant_permission({
                        "id": "request", "params": {"options": [
                            {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
                        ]},
                    })
                send.assert_not_awaited()
                self.assertEqual(error.exception.message, localized_message(
                    "provider.antigravity.error.noTemporaryPermission",
                ))
        asyncio.run(verify())

    def test_history_attaches_transcript_metadata_and_handles_edge_cases(self):
        transcript_dir = Path(self.home.name) / ".gemini" / "antigravity-cli" / "brain" / SESSION_ID / ".system_generated" / "logs"
        transcript_dir.mkdir(parents=True, exist_ok=True)
        transcript_path = transcript_dir / "transcript.jsonl"
        entries = [
            {"type": "USER_INPUT", "created_at": "2026-11-28T18:50:00Z"},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-11-28T18:50:01Z",
             "model": "gemini-4-hydrogen-high", "input_tokens": 2000, "cache_read_tokens": 0},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-11-28T18:50:03Z",
             "model": "gemini-4-hydrogen-high", "input_tokens": 500, "cache_read_tokens": 7500},
            {"type": "USER_INPUT", "created_at": "2026-11-28T18:55:00Z"},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-11-28T18:55:02Z",
             "model": "claude-opus-4-6-thinking", "input_tokens": 1000, "cache_read_tokens": 9000},
        ]
        transcript_path.write_text("\n".join(json.dumps(item) for item in entries) + "\n", encoding="utf-8")
        messages = [
            {"role": "user", "content": "Uno", "ts": None, "event_id": None, "model": None},
            {"role": "thought", "content": "Penso", "ts": None, "event_id": None, "model": None},
            {"role": "bot", "content": "Prima", "ts": None, "event_id": None, "model": None},
            {"role": "bot", "content": "Seconda", "ts": None, "event_id": None, "model": None},
            {"role": "user", "content": "Due", "ts": None, "event_id": None, "model": None},
            {"role": "bot", "content": "Terza", "ts": None, "event_id": None, "model": None},
        ]
        self.provider.attach_usage(SESSION_ID, messages)
        self.assertEqual(messages[0]["ts"], "2026-11-28T18:50:00.000Z")
        self.assertEqual(messages[2]["model"], "gemini-4-hydrogen-high")
        self.assertIsNone(messages[2].get("usage"))
        self.assertEqual(messages[3]["ts"], "2026-11-28T18:50:03.000Z")
        self.assertEqual(messages[3]["model"], "gemini-4-hydrogen-high")
        self.assertEqual(messages[3]["usage"], {"cached_percent": 75.0})
        self.assertEqual(messages[4]["ts"], "2026-11-28T18:55:00.000Z")
        self.assertEqual(messages[5]["model"], "claude-opus-4-6-thinking")
        self.assertEqual(messages[5]["usage"], {"cached_percent": 90.0})

        misaligned = [{"role": "user", "content": "Solo uno", "ts": None, "event_id": None, "model": None},
                      {"role": "bot", "content": "Risposta", "ts": None, "event_id": None, "model": None}]
        self.provider.attach_usage(SESSION_ID, misaligned)
        self.assertIsNone(misaligned[1]["model"])
        self.assertIsNone(misaligned[1].get("usage"))

        invalid_entries = [
            {"type": "USER_INPUT", "created_at": "2026-11-28T18:50:00Z"},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-11-28T18:50:01Z",
             "model": "gemini-test", "input_tokens": True, "cache_read_tokens": 100},
        ]
        transcript_path.write_text("\n".join(json.dumps(item) for item in invalid_entries) + "\n", encoding="utf-8")
        invalid_msgs = [{"role": "user", "content": "Uno", "ts": None, "event_id": None, "model": None},
                        {"role": "bot", "content": "R", "ts": None, "event_id": None, "model": None}]
        self.provider.attach_usage(SESSION_ID, invalid_msgs)
        self.assertEqual(invalid_msgs[1]["model"], "gemini-test")
        self.assertIsNone(invalid_msgs[1].get("usage"))

        transcript_path.write_text(
            json.dumps({"type": "USER_INPUT", "created_at": "2026-11-28T19:00:00Z"}) + "\n"
            + json.dumps({
                "type": "PLANNER_RESPONSE", "created_at": "2026-11-28T19:00:04Z",
                "model": "gemini-test", "input_tokens": 1000, "cache_read_tokens": 3000,
            }) + "\n",
            encoding="utf-8",
        )
        chat_id = self.create()
        self.manager.loaded.discard(chat_id)
        self.manager.pending_threads.discard(chat_id)
        self.manager.models.clear()
        job = self.wait(self.submit(chat_id, "ciao"), "done")
        self.assertEqual(job["result"]["model"], "gemini-test")
        response = self.client.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["ts"], "2026-11-28T19:00:00.000Z")
        self.assertEqual(response.json()[1]["ts"], "2026-11-28T19:00:04.000Z")
        self.assertEqual(response.json()[1]["model"], "gemini-test")
        self.assertEqual(response.json()[1]["usage"], {"cached_percent": 75.0})

        transcript_path.unlink()

    def test_abort_confirmation(self):
        chat_id = self.create()
        job_id = self.submit(chat_id, "attendi")
        deadline = time.monotonic() + 5
        while chat_id not in self.manager.turns and time.monotonic() < deadline:
            time.sleep(.02)
        response = self.client.post(f"/api/chat/jobs/{job_id}/abort", json={})
        self.assertEqual(response.status_code, 202, response.json())
        job = self.wait(job_id, "cancelled")
        self.assertEqual(job["abort_state"], "confirmed")

    def test_closed_stream_cancels_and_blocks_uncertain_session(self):
        chat_id = self.create()
        manager = self.manager
        args = self.provider.create_request(chat_id, "auto", "agent", os.getcwd(), [])
        manager.start()

        async def close_pending():
            stream = manager.stream_events(args, "attendi", None)
            pending = asyncio.create_task(anext(stream))
            deadline = asyncio.get_running_loop().time() + 5
            while chat_id not in manager.turns:
                if asyncio.get_running_loop().time() >= deadline:
                    self.fail("turno Antigravity non avviato")
                await asyncio.sleep(.01)
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
            await stream.aclose()

        with patch.object(manager, "interrupt_async", wraps=manager.interrupt_async) as interrupt:
            manager.host.run(close_pending, timeout=10)
        interrupt.assert_awaited_once_with(chat_id)
        self.assertIn(chat_id, manager.blocked_sessions)
        with self.assertRaises(RuntimeError) as raised:
            next(manager.stream(args, "non reinviare", None))
        self.assertEqual(
            raised.exception.message["$bureau_message"],
            "provider.antigravity.error.uncertain",
        )

    def test_invalid_session_metadata_returns_error(self):
        with patch.object(self.manager, "sessions", return_value=[{}]), \
             patch.object(self.b, "native_sessions", return_value=[]), \
             patch.object(self.b, "claude_status", return_value=(None, "Non installato")), \
             patch.object(self.b, "codex_available", return_value=False):
            response = self.client.get("/api/chats")
        self.assertEqual(response.status_code, 503)
        self.assertIn("metadata", response.json()["error"])

    def test_timeout_cancels_and_blocks_uncertain_session(self):
        chat_id = self.create()
        manager = self.manager
        args = self.provider.create_request(chat_id, "auto", "agent", os.getcwd(), [])
        manager.human_timeout = lambda: 0.05
        with patch.object(manager, "interrupt_async", wraps=manager.interrupt_async) as interrupt:
            stream = manager.stream(args, "attendi", None)
            with self.assertRaises(TimeoutError) as raised:
                next(stream)
        self.assertEqual(
            raised.exception.message["$bureau_message"],
            "provider.antigravity.error.turnTimeout",
        )
        interrupt.assert_awaited_once_with(chat_id)
        self.assertIn(chat_id, manager.blocked_sessions)

    def test_job_timeout_changes_language_without_resubmission(self):
        chat_id = self.create()
        self.manager.human_timeout = lambda: 0.05
        self.client.put("/api/language", json={"language": "en"})
        job_id = self.submit(chat_id, "attendi")
        english = self.wait(job_id, "error")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get(f"/api/chat/jobs/{job_id}").json()
        self.assertEqual(
            english["result"]["error"], "Antigravity turn timed out; outcome is uncertain",
        )
        self.assertEqual(
            italian["result"]["error"],
            "Tempo massimo del turno Antigravity superato; esito incerto",
        )
        self.assertIn(chat_id, self.manager.blocked_sessions)

    def test_rpc_errors_identify_antigravity(self):
        manager = self.manager
        with self.assertRaises(RuntimeError) as unavailable:
            manager.send({"method": "test"})
        self.assertEqual(unavailable.exception.message, localized_message(
            "rpc.runtimeUnavailable", {"provider": "Antigravity"},
        ))
        with patch.object(manager, "send_async", new=AsyncMock()):
            with self.assertRaises(TimeoutError) as timeout:
                manager.call("test", {}, timeout=0, start=False)
        self.assertEqual(timeout.exception.message, localized_message(
            "rpc.timeout", {"provider": "Antigravity", "method": "test"},
        ))

    def test_async_rpc_out_of_order_cancellation_and_process_exit(self):
        manager = self.manager
        manager.start()

        async def run():
            first, second = await asyncio.gather(
                manager.call_async("test/reverse", {"value": "first"}),
                manager.call_async("test/reverse", {"value": "second"}),
            )
            cancelled = asyncio.create_task(manager.call_async("test/no-response", {}))
            await asyncio.sleep(0)
            cancelled.cancel()
            await asyncio.gather(cancelled, return_exceptions=True)
            self.assertFalse(manager.pending)
            pending = [
                asyncio.create_task(manager.call_async("test/no-response", {}))
                for _ in range(2)
            ]
            await asyncio.sleep(0)
            ending = asyncio.create_task(manager.call_async("test/exit", {}))
            results = await asyncio.gather(*pending, ending, return_exceptions=True)
            return first, second, results

        first, second, results = manager.host.run(run, timeout=10)
        self.assertEqual((first, second), ("first", "second"))
        self.assertTrue(all(isinstance(result, RuntimeError) for result in results))
        self.assertTrue(all(result.message == localized_message(
            "provider.antigravity.error.connectionLost",
        ) for result in results))
        self.assertFalse(manager.pending)

    def test_async_stream_translates_permission_and_events_on_host_loop(self):
        chat_id = self.create()
        args = self.provider.create_request(chat_id, "auto", "agent", self.home.name, [])

        async def collect():
            return [
                json.loads(event.removeprefix("data: ").strip())
                async for event in self.provider.stream_async(args, "ciao", "test-job")
            ]

        events = self.manager.host.run(collect, timeout=10)
        self.assertTrue(any(event["type"] == "assistant.message.delta" for event in events))
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["reply"], "Fatto")

    def test_process_exit_unblocks_pending_turn_and_rpc(self):
        chat_id = self.create()
        manager = self.manager
        args = self.provider.create_request(chat_id, "auto", "agent", self.home.name, [])

        async def run():
            stream = manager.stream_events(args, "attendi", "job")
            turn = asyncio.create_task(anext(stream))
            deadline = asyncio.get_running_loop().time() + 5
            while chat_id not in manager.turns:
                if asyncio.get_running_loop().time() >= deadline:
                    self.fail("turno Antigravity non avviato")
                await asyncio.sleep(.01)
            pending = asyncio.create_task(manager.call_async("test/no-response", {}))
            await asyncio.sleep(0)
            ending = asyncio.create_task(manager.call_async("test/exit", {}))
            results = await asyncio.gather(turn, pending, ending, return_exceptions=True)
            await stream.aclose()
            return results

        results = manager.host.run(run, timeout=10)
        self.assertTrue(all(isinstance(result, RuntimeError) for result in results))
        self.assertTrue(all(result.message == localized_message(
            "provider.antigravity.error.connectionLost",
        ) for result in results))
        self.assertIn(chat_id, manager.blocked_sessions)
        self.assertFalse(manager.pending)

    def test_catalog_and_imported_sessions(self):
        response = self.client.get("/api/providers")
        self.assertEqual(response.status_code, 200, response.json())
        provider = next(
            item for item in response.json()["providers"] if item["id"] == "antigravity"
        )
        self.assertEqual(provider["modes"], ["agent"])
        self.assertIn("model_catalog", provider["capabilities"])

        response = self.client.post("/api/command", json={"command": "/model",
                                                          "provider": "antigravity"})
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["models"], ["auto", "gemini-test"])
        with patch.object(self.b, "native_sessions", return_value=[]), \
             patch.object(self.b, "claude_status", return_value=(None, "Non installato")), \
             patch.object(self.b, "codex_available", return_value=False):
            response = self.client.get("/api/chats")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(next(c for c in response.json() if c["id"] == SESSION_ID)["mode"], "agent")


if __name__ == "__main__":
    if "--fake-acp" in sys.argv:
        fake_acp()
    else:
        unittest.main()
