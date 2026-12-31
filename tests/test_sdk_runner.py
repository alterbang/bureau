import isolated_env
import asyncio
import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import ExitStack, closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from copilot import CopilotSession
from copilot.rpc import (
    SlashCommandAgentPromptResult, SlashCommandInfo, SlashCommandKind, SlashCommandTextResult,
)
from copilot.session_events import SessionEvent, SessionMode


ROOT = Path(__file__).resolve().parents[1]
TIMESTAMP = "2026-10-21T12:34:56.123Z"


def sdk_event(kind, data, agent_id=None, event_id=None):
    return SessionEvent.from_dict({
        "id": event_id or str(uuid.uuid4()),
        "timestamp": TIMESTAMP, "type": kind,
        "data": data, "agentId": agent_id,
    })


class SdkRunnerTestCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix="bureau-sdk-test-")
        self.addCleanup(self.home.cleanup)
        self.backend = isolated_env.create_test_backend(self, home=self.home.name)
        self.backend.SESSION_STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.object(self.backend, "codex_available", return_value=False))
        self.patches.enter_context(patch.object(
            self.backend.PROVIDER_REGISTRY.adapter("antigravity").manager,
            "sessions", return_value=[],
        ))
        with closing(self.backend.sqlite3.connect(
            self.backend.CONFIG.copilot_dir / "session-store.db"
        )) as usage_db:
            usage_db.execute(
                "CREATE TABLE IF NOT EXISTS assistant_usage_events "
                "(session_id TEXT, created_at TEXT, total_nano_aiu INTEGER)"
            )
            usage_db.commit()
        self.manager = self.backend.sdk_manager
        self.addCleanup(self.manager.close)
        self.popen = self.patches.enter_context(patch.object(
            self.backend.subprocess, "Popen",
            side_effect=AssertionError("Il runner SDK non deve ripiegare sulla CLI"),
        ))
        self.sessions = {}
        self.release = threading.Event()
        self.release.set()
        self.entered = threading.Event()
        self.client = SimpleNamespace(
            start=AsyncMock(), stop=AsyncMock(),
            get_status=AsyncMock(return_value=SimpleNamespace(
                version="1.0.101", protocol_version=4,
            )),
            create_session=AsyncMock(side_effect=self.create_session),
            resume_session=AsyncMock(side_effect=self.resume_session),
            rpc=SimpleNamespace(
                commands=SimpleNamespace(list=AsyncMock()),
                skills=SimpleNamespace(discover=AsyncMock()),
            ),
        )
        self.get_client = self.patches.enter_context(patch.object(
            self.manager.connection, "get_client", new=AsyncMock(return_value=self.client)
        ))
        self.browser = self.authenticated_browser()
        self.job_ids = []
        self.addCleanup(self.finish_jobs)

    def authenticated_browser(self):
        browser = isolated_env.test_client(self.backend)
        isolated_env.login(browser)
        return browser

    def request(self, **changes):
        return self.backend.SdkChatRequest(**{
            "chat_id": str(uuid.uuid4()), "is_new": True, "model": "auto",
            "permissions": (), "attachments": (), "tools": (), "servers": {},
            "plan": False, "working_directory": str(ROOT), **changes,
        })

    async def create_session(self, session_id, **options):
        return self.make_session(session_id)

    async def resume_session(self, session_id, **options):
        return self.make_session(session_id)

    def make_session(self, chat_id):
        handle = Mock(spec=CopilotSession)
        async def abort():
            if not handle.on.call_args:
                return
            callback = handle.on.call_args.args[0]
            callback(sdk_event("session.idle", {
                "mode": "interactive", "aborted": True,
            }))
            task = getattr(handle, "process_task", None)
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        handle.abort = AsyncMock(side_effect=abort)
        handle.disconnect = AsyncMock()
        handle.session_id = chat_id
        handle.set_auto_tier = AsyncMock()
        handle._client = SimpleNamespace(request=AsyncMock())
        handle.rpc = SimpleNamespace(
            commands=SimpleNamespace(list=AsyncMock(), invoke=AsyncMock()),
            skills=SimpleNamespace(ensure_loaded=AsyncMock()),
            permissions=SimpleNamespace(configure=AsyncMock(
                return_value=SimpleNamespace(success=True)
            )),
            history=SimpleNamespace(
                list_rewind_points=AsyncMock(),
                preview_rewind=AsyncMock(),
                rewind=AsyncMock(),
            ),
            mode=SimpleNamespace(
                set=AsyncMock(), get=AsyncMock(return_value=SessionMode.INTERACTIVE)
            ),
            model=SimpleNamespace(
                list=AsyncMock(),
                get_current=AsyncMock(return_value=SimpleNamespace(reasoning_effort=None)),
            ),
        )
        unsubscribe = Mock()
        handle.on = Mock(return_value=unsubscribe)
        handle.unsubscribe = unsubscribe

        async def send(prompt, **kwargs):
            callback = handle.on.call_args.args[0]
            message_id = str(uuid.uuid4())
            callback(sdk_event("user.message", {
                "content": prompt, "messageId": message_id,
            }))
            callback(sdk_event("tool.execution_start", {
                "toolName": "read", "toolCallId": "tool-1",
                "arguments": {"path": "file.txt"},
            }))
            callback(sdk_event("assistant.message_delta", {
                "messageId": "message-1", "deltaContent": "Parziale",
            }))
            self.entered.set()
            while not self.release.is_set():
                await asyncio.sleep(0.005)
            callback(sdk_event("assistant.message", {
                "messageId": "message-1", "content": " Risposta ",
                "model": "gpt-test", "originatingMessageId": message_id,
            }))
            callback(sdk_event("session.idle", {"mode": "interactive"}))
            folder = self.backend.SESSION_STATE_DIR / chat_id
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / "events.jsonl").open("a") as stream:
                for kind, data in (
                    ("user.message", {"content": prompt, "messageId": message_id}),
                    ("assistant.message", {
                        "content": " Risposta ", "model": "gpt-test",
                        "originatingMessageId": message_id,
                    }),
                ):
                    stream.write(json.dumps({
                        "type": kind, "timestamp": TIMESTAMP, "data": data,
                    }) + "\n")
            return message_id

        handle.send_and_wait = AsyncMock(side_effect=send)
        async def sdk_send(prompt, **kwargs):
            message_id = str(uuid.uuid4())
            callback = handle.on.call_args.args[0]
            callback(sdk_event("user.message", {
                "content": prompt, "messageId": message_id,
            }))
            if kwargs.get("mode") == "immediate":
                return message_id

            async def process():
                scenario_task = getattr(handle, "scenario_task", None)
                if scenario_task:
                    try:
                        await scenario_task
                    except (asyncio.CancelledError, Exception):
                        pass
                callback(sdk_event("tool.execution_start", {
                    "toolName": "read", "toolCallId": "tool-1",
                    "arguments": {"path": "file.txt"},
                }))
                callback(sdk_event("assistant.message_delta", {
                    "messageId": "message-1", "deltaContent": "Parziale",
                }))
                self.entered.set()
                while not self.release.is_set():
                    await asyncio.sleep(0.005)
                callback(sdk_event("assistant.message", {
                    "messageId": "message-1", "content": " Risposta ",
                    "model": "gpt-test", "originatingMessageId": message_id,
                }))
                if kwargs.get("agent_mode") == "autopilot":
                    callback(sdk_event("session.idle", {"mode": "autopilot"}))
                    callback(sdk_event("session.task_complete", {
                        "success": True, "summary": "completato",
                    }))
                else:
                    callback(sdk_event("session.idle", {"mode": "interactive"}))
                folder = self.backend.SESSION_STATE_DIR / chat_id
                folder.mkdir(parents=True, exist_ok=True)
                with (folder / "events.jsonl").open("a") as stream:
                    for kind, data in (
                        ("user.message", {"content": prompt, "messageId": message_id}),
                        ("assistant.message", {
                            "content": " Risposta ", "model": "gpt-test",
                            "originatingMessageId": message_id,
                        }),
                    ):
                        stream.write(json.dumps({
                            "type": kind, "timestamp": TIMESTAMP, "data": data,
                        }) + "\n")

            handle.process_task = asyncio.create_task(process())
            return message_id

        handle.send = AsyncMock(side_effect=sdk_send)
        self.sessions[chat_id] = handle
        return handle

    def execute(self, request=None, prompt="ciao"):
        events = []
        asyncio.run(self.manager.execute(request or self.request(), prompt, events.append))
        return events

    def use_real_connection_client(self):
        self.manager.connection.get_client = self.backend.CopilotConnection.get_client.__get__(
            self.manager.connection,
        )

    def start_job(self, browser=None, *, files=None, **extra):
        job_id = str(uuid.uuid4())
        response = (browser or self.browser).post("/api/chat/stream", data={
            "message": "ciao", "async": "true", "request_id": job_id, **extra,
        }, files=files)
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["job_id"], job_id)
        self.job_ids.append(job_id)
        return job_id, response.json()["chat_id"]

    def wait_job(self, job_id, browser=None, queued=False):
        # Un elemento in coda diventa un lavoro solo al dispatch: fino ad allora 404.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = (browser or self.browser).get(f"/api/chat/jobs/{job_id}")
            if queued and response.status_code == 404:
                time.sleep(0.01)
                continue
            self.assertEqual(response.status_code, 200)
            if response.json()["status"] != "running":
                return response.json()
            time.sleep(0.01)
        self.fail("Il lavoro SDK non è terminato")

    def finish_jobs(self):
        self.release.set()
        for job_id in self.job_ids:
            self.wait_job(job_id)
            for thread in threading.enumerate():
                if thread.name == f"copilot-{job_id}":
                    thread.join(5)
                    self.assertFalse(thread.is_alive())

    def stream_result(self, request=None, **options):
        request = request or self.request()
        with self.backend.DATABASE_SCOPE.open():
            self.backend.get_db().execute(
                "INSERT INTO chats (id, title, created_at) VALUES (?, ?, ?)",
                (request.chat_id, "SDK", TIMESTAMP),
            )
            self.backend.get_db().commit()
            return [
                json.loads(event.removeprefix("data: "))
                for event in self.backend.run_copilot_stream(
                    request, "ciao", request.chat_id, request.model,
                    request.plan, list(request.attachments), **options,
                ) if event.startswith("data: ")
            ]

class SdkRunnerTests(SdkRunnerTestCase):
    def test_bridge_acquires_profile_lock_before_sdk_operation(self):
        connection = self.manager.connection
        self.assertIsNone(connection.owner_file)
        self.assertEqual(self.manager.run(lambda: asyncio.sleep(0, result="ok")), "ok")
        self.assertIsNotNone(connection.owner_file)
        competing = self.backend.CopilotConnection(
            profile=connection.profile, command=connection.command,
            logger=connection.logger, host=connection.host,
        )
        self.addCleanup(competing.close)
        with self.assertRaises(BlockingIOError):
            competing.run(lambda: asyncio.sleep(0))
        self.manager.close()
        self.assertEqual(competing.run(lambda: asyncio.sleep(0, result="ok")), "ok")
        competing.close()

    def test_failed_shutdown_keeps_profile_lock_until_shutdown_succeeds(self):
        connection = self.manager.connection
        self.manager.run(lambda: asyncio.sleep(0))
        competing = self.backend.CopilotConnection(
            profile=connection.profile, command=connection.command,
            logger=connection.logger, host=connection.host,
        )
        self.addCleanup(competing.close)
        with patch.object(connection.host, "run", side_effect=TimeoutError("timeout")):
            with self.assertRaises(TimeoutError):
                self.manager.close()
        self.assertFalse(connection.owner_file.closed)
        with self.assertRaises(BlockingIOError):
            competing.run(lambda: asyncio.sleep(0))
        self.manager.close()
        self.assertEqual(competing.run(lambda: asyncio.sleep(0, result="ok")), "ok")
        competing.close()

    def prepare_rewind_session(self, points=None, after_events=(), provider="cli"):
        chat_id = str(uuid.uuid4())
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        event = sdk_event("user.message", {
            "content": "Prompt di prova", "messageId": "native-message-1",
        })
        (folder / "events.jsonl").write_text(json.dumps({
            "id": str(event.id), "type": "user.message", "timestamp": TIMESTAMP,
            "data": {"content": "Prompt di prova", "messageId": "native-message-1"},
        }) + "\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, working_directory) "
                "VALUES (?, 'Rewind test', ?, ?)",
                (chat_id, TIMESTAMP, self.home.name),
            )
            db.execute("UPDATE chats SET provider = ? WHERE id = ?", (provider, chat_id))
            db.commit()
        point = SimpleNamespace(
            event_id=str(event.id), timestamp=TIMESTAMP,
            user_message="Prompt di prova", can_restore_files=True,
            turn_changed_files=True, file_count=1, lines_added=2,
            lines_removed=1, is_autopilot_continuation=False,
        )
        handle = self.make_session(chat_id)
        handle.rpc.history.list_rewind_points.return_value = SimpleNamespace(
            file_change_tracking_enabled=True,
            unavailable_reason=None,
            points=points if points is not None else [point],
        )
        handle.rpc.history.preview_rewind.return_value = SimpleNamespace(
            available=True, file_count=1, files=[
                SimpleNamespace(
                    path="file.txt", change_type=SimpleNamespace(value="modified"),
                    lines_added=2, lines_removed=1,
                ),
            ], reason=None,
        )
        from copilot.rpc import HistoryRewindOutcome
        handle.rpc.history.rewind.return_value = SimpleNamespace(
            outcome=HistoryRewindOutcome.SUCCESS,
            restored_files=["file.txt"], skipped_files=[],
            error=None, events_removed=2,
        )
        handle.get_events = AsyncMock(return_value=list(after_events))
        self.client.list_sessions = AsyncMock(return_value=[
            SimpleNamespace(session_id=chat_id, is_remote=False),
        ])
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        return chat_id, event, point, handle

    def test_fork_uses_native_rpc_and_persists_target_directory_without_prompts(self):
        source_id, copied_id = str(uuid.uuid4()), str(uuid.uuid4())
        fork = AsyncMock(return_value=SimpleNamespace(session_id=copied_id))
        self.client.rpc = SimpleNamespace(sessions=SimpleNamespace(fork=fork))
        handle = self.make_session(copied_id)
        change_directory = AsyncMock(return_value=SimpleNamespace(working_directory=str(ROOT)))
        handle.rpc.metadata = SimpleNamespace(set_working_directory=change_directory)
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        copied = asyncio.run(self.manager.fork_session(source_id, str(ROOT), "Copia"))
        self.assertEqual(copied, copied_id)
        params = fork.await_args.args[0]
        self.assertEqual((params.session_id, params.name), (source_id, "Copia"))
        self.client.resume_session.assert_awaited_once_with(
            copied_id, working_directory=str(ROOT), continue_pending_work=False,
            allow_transcript_recovery=False,
        )
        self.assertEqual(change_directory.await_args.args[0].working_directory, str(ROOT))
        handle.disconnect.assert_awaited_once()
        handle.send.assert_not_awaited()
        self.assertNotIn(source_id, self.manager.active)

    def test_fork_preserves_titles_rejected_by_copilot(self):
        from copilot._jsonrpc import JsonRpcError

        for title in ('Una chat "citata"', "A" * 101, "💡" * 51, "Chat\x07"):
            with self.subTest(title=repr(title)):
                source_id, copied_id = str(uuid.uuid4()), str(uuid.uuid4())
                folder = self.backend.SESSION_STATE_DIR / copied_id
                folder.mkdir(parents=True)
                (folder / "workspace.yaml").write_text("name: temporaneo\n")

                async def reject_invalid_name(params, timeout):
                    name = params.name
                    if ('"' in name or len(name.encode("utf-16-le")) > 200
                            or any(ord(char) < 32 or 127 <= ord(char) <= 159
                                   for char in name)):
                        raise JsonRpcError(-32603, "nome sessione non valido")
                    return SimpleNamespace(session_id=copied_id)

                fork = AsyncMock(side_effect=reject_invalid_name)
                self.client.rpc = SimpleNamespace(sessions=SimpleNamespace(fork=fork))
                handle = self.make_session(copied_id)
                handle.rpc.metadata = SimpleNamespace(
                    set_working_directory=AsyncMock(
                        return_value=SimpleNamespace(working_directory=str(ROOT))
                    )
                )
                self.client.resume_session.side_effect = None
                self.client.resume_session.return_value = handle

                copied = asyncio.run(self.manager.fork_session(source_id, str(ROOT), title))
                self.assertEqual(copied, copied_id)
                metadata = self.backend.read_session_metadata(folder)
                self.assertEqual(metadata["name"], title)
                self.assertEqual(metadata["user_named"], "true")
                handle.disconnect.assert_awaited_once()
                self.assertNotIn(source_id, self.manager.active)

    def test_fork_removes_copy_if_its_title_cannot_be_restored(self):
        source_id, copied_id = str(uuid.uuid4()), str(uuid.uuid4())
        self.client.rpc = SimpleNamespace(sessions=SimpleNamespace(
            fork=AsyncMock(return_value=SimpleNamespace(session_id=copied_id))
        ))
        self.client.delete_session = AsyncMock()
        handle = self.make_session(copied_id)
        handle.rpc.metadata = SimpleNamespace(
            set_working_directory=AsyncMock(
                return_value=SimpleNamespace(working_directory=str(ROOT))
            )
        )
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle

        with self.assertRaises(RuntimeError) as error:
            asyncio.run(self.manager.fork_session(source_id, str(ROOT), 'Chat "citata"'))
        self.assertEqual(error.exception.message["$bureau_message"],
                         "provider.copilot.copy.nameNotRestored")
        self.client.delete_session.assert_awaited_once_with(copied_id)
        self.assertNotIn(source_id, self.manager.active)

    def test_fork_cleans_failed_copy_and_rejects_busy_source(self):
        from copilot._jsonrpc import JsonRpcError

        source_id, copied_id = str(uuid.uuid4()), str(uuid.uuid4())
        fork = AsyncMock(return_value=SimpleNamespace(session_id=copied_id))
        self.client.rpc = SimpleNamespace(sessions=SimpleNamespace(fork=fork))
        self.client.delete_session = AsyncMock()
        self.client.resume_session.side_effect = JsonRpcError(-32603, "ripresa fallita")
        with self.assertRaises(RuntimeError) as error:
            asyncio.run(self.manager.fork_session(source_id, str(ROOT), "Copia"))
        self.assertEqual(error.exception.message["parameters"]["detail"], "ripresa fallita")
        self.client.delete_session.assert_awaited_once_with(copied_id)
        self.assertNotIn(source_id, self.manager.active)
        self.manager.active.add(source_id)
        with self.assertRaises(RuntimeError) as error:
            asyncio.run(self.manager.fork_session(source_id, str(ROOT), "Copia"))
        self.assertEqual(error.exception.message["$bureau_message"], "api.rewind.sessionBusy")
        self.assertEqual(fork.await_count, 1)
        self.manager.active.discard(source_id)

    def test_sdk_operation_timeout_cancels_pending_coroutine(self):
        operation = Mock()
        future = Mock()
        future.result.side_effect = TimeoutError
        future.done.return_value = False
        with patch.object(self.backend.ASYNC_HOST, "submit", return_value=future) as submit:
            with self.assertRaisesRegex(TimeoutError, "tempo scaduto"):
                self.backend.run_sdk_operation(operation, timeout=0.01)
        submit.assert_called_once_with(operation)
        future.cancel.assert_called_once_with()

    def test_manager_is_lazy_and_turn_detaches_without_deleting_session(self):
        self.assertIsNone(self.manager.loop)
        self.assertIsNone(self.manager.client)
        request = self.request()
        events = self.execute(request)
        handle = self.sessions[request.chat_id]
        handle.send_and_wait.assert_awaited_once_with(
            "ciao", attachments=[], timeout=self.backend.TIMEOUT_SECONDS
        )
        handle.disconnect.assert_awaited_once()
        handle.abort.assert_not_awaited()
        handle.unsubscribe.assert_called_once()
        self.assertNotIn(request.chat_id, self.manager.active)
        self.assertEqual(events[-1]["type"], "sdk.message")
        _, options = self.client.create_session.await_args
        self.assertEqual(options["inference"]["reasoning_summary"], "detailed")
        self.assertTrue((self.backend.SESSION_STATE_DIR / request.chat_id).is_dir())
        self.popen.assert_not_called()

    def test_completed_chat_exposes_context_without_resuming_or_counting_mcp_twice(self):
        info = SimpleNamespace(
            total_tokens=4200, limit=10000, system_tokens=500,
            conversation_tokens=3000, tool_definitions_tokens=700, mcp_tools_tokens=200,
        )
        metadata = SimpleNamespace(context_info=AsyncMock(
            return_value=SimpleNamespace(context_info=info),
        ))

        async def create(session_id, **options):
            handle = self.make_session(session_id)
            handle.rpc.metadata = metadata
            return handle

        self.client.create_session.side_effect = create
        job_id, chat_id = self.start_job()
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        url = f"/api/chats/{chat_id}/usage-status"
        context = self.browser.get(url).json()["context"]
        self.assertEqual(context["current_tokens"], 4200)
        self.assertEqual(context["token_limit"], 10000)
        self.assertEqual([item["tokens"] for item in context["categories"]], [500, 500, 200, 3000])
        self.assertTrue(all(isinstance(item["name"], str) for item in context["categories"]))
        self.assertEqual(self.browser.get(url).json()["context"], context)
        metadata.context_info.assert_awaited_once()
        self.client.resume_session.assert_not_awaited()

    def test_native_resume_does_not_require_bureau_metadata(self):
        chat_id = str(uuid.uuid4())
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        (folder / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "timestamp": TIMESTAMP,
            "data": {"content": "Dalla CLI"},
        }) + "\n")
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.get_db().execute(
                "SELECT id FROM chats WHERE id = ?", (chat_id,)
            ).fetchone())
        job_id, returned_chat = self.start_job(chat_id=chat_id)
        self.assertEqual(returned_chat, chat_id)
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        self.client.create_session.assert_not_awaited()
        self.client.resume_session.assert_awaited_once()
        args, options = self.client.resume_session.await_args
        self.assertEqual(args, (chat_id,))
        self.assertFalse(options["continue_pending_work"])
        self.assertFalse(options["allow_transcript_recovery"])
        self.assertEqual(options["inference"]["reasoning_summary"], "detailed")
        self.sessions[chat_id].send.assert_awaited_once()

    def test_same_session_rejected_before_second_send(self):
        request = self.request()
        self.release.clear()

        async def scenario():
            first = asyncio.create_task(self.manager.execute(request, "primo", Mock()))
            try:
                while not self.entered.is_set():
                    await asyncio.sleep(0.005)
                with self.assertRaises(RuntimeError) as error:
                    await self.manager.execute(request, "secondo", Mock())
                self.assertEqual(error.exception.message["$bureau_message"],
                                 "provider.copilot.error.sessionBusy")
            finally:
                self.release.set()
                await first

        asyncio.run(asyncio.wait_for(scenario(), 3))
        self.client.create_session.assert_awaited_once()
        self.sessions[request.chat_id].send_and_wait.assert_awaited_once()

    def test_external_native_lock_prevents_client_and_prompt(self):
        request = self.request()
        folder = self.backend.SESSION_STATE_DIR / request.chat_id
        folder.mkdir(parents=True)
        (folder / f"inuse.{os.getpid()}.lock").touch()
        with self.assertRaises(RuntimeError) as error:
            self.execute(request)
        self.assertEqual(error.exception.message["$bureau_message"],
                         "provider.copilot.error.externalSessionBusy")
        self.get_client.assert_not_awaited()
        self.assertFalse(self.manager.active)

    def test_native_permissions_ask_agent_autopilot_and_plan(self):
        cases = [
            ((), False, "ask", False, set(), set()),
            (("all",), False, "agent", True, {"shell", "write", "url"}, set()),
            (("all",), False, "autopilot", True, {"shell", "write", "url"}, set()),
            (("all",), True, "agent", False, set(), {"shell", "write", "url"}),
        ]
        for permissions, plan, mode_name, unrestricted, approved, denied in cases:
            with self.subTest(permissions=permissions, plan=plan, mode=mode_name):
                request = self.request(
                    permissions=permissions, plan=plan,
                    mode=mode_name,
                    tools=("url(example.com)",),
                )
                original_create = self.client.create_session.side_effect

                async def create(session_id, **options):
                    handle = await original_create(session_id, **options)
                    handle.rpc.mode.get.return_value = (
                        SessionMode.PLAN if plan else
                        SessionMode.AUTOPILOT if mode_name == "autopilot" else
                        SessionMode.INTERACTIVE
                    )
                    return handle

                self.client.create_session.side_effect = create
                try:
                    self.execute(request)
                finally:
                    self.client.create_session.side_effect = original_create
                options = self.client.create_session.await_args.kwargs
                self.assertEqual(options["config_directory"], str(self.backend.COPILOT_DIR))
                self.assertTrue(options["enable_config_discovery"])
                self.assertTrue(options["skills"]["enabled"])
                self.assertIn("ask_user", options["tools"]["excluded_tools"])
                self.assertEqual(options["tools"]["image_generation"]["enabled"], unrestricted)
                self.assertNotIn("on_permission_request", options)
                self.assertNotIn("hooks", options)
                if not permissions:
                    self.assertEqual(options["tools"]["available_tools"], [])
                if not permissions or plan:
                    self.assertEqual(options["mcp"]["disabled_servers"],
                                     ["github-mcp-server", "githubiq"])
                handle = self.sessions[request.chat_id]
                policy = handle.rpc.permissions.configure.await_args.args[0]
                self.assertEqual(policy.approve_all_tool_permission_requests, unrestricted)
                self.assertEqual(policy.approve_all_read_permission_requests, unrestricted)
                self.assertEqual(policy.paths.unrestricted, unrestricted)
                self.assertEqual(policy.urls.unrestricted, unrestricted)
                self.assertEqual({rule.kind for rule in policy.rules.approved}, approved)
                self.assertEqual({rule.kind for rule in policy.rules.denied}, denied)
                if approved:
                    self.assertIn(("url", "example.com"), [
                        (rule.kind, rule.argument) for rule in policy.rules.approved
                    ])
                self.assertEqual(handle.rpc.mode.set.await_args.args[0].mode,
                                 SessionMode.PLAN if plan else
                                 SessionMode.AUTOPILOT if mode_name == "autopilot" else
                                 SessionMode.INTERACTIVE)
                if mode_name == "autopilot":
                    self.assertEqual(
                        handle.send.await_args.kwargs["agent_mode"], "autopilot"
                    )
                    self.assertTrue(unrestricted)

    def test_autopilot_mode_waits_for_sdk_task_completion(self):
        async def create_autopilot(session_id, **options):
            handle = self.make_session(session_id)
            handle.rpc.mode.get.return_value = SessionMode.AUTOPILOT
            return handle

        self.client.create_session.side_effect = create_autopilot
        job_id, chat_id = self.start_job(
            mode="autopilot", permissions='["all"]',
        )
        result = self.wait_job(job_id)
        self.assertEqual(result["status"], "done")
        handle = self.sessions[chat_id]
        self.assertEqual(handle.rpc.mode.set.await_args.args[0].mode,
                         SessionMode.AUTOPILOT)
        self.assertEqual(handle.send.await_args.kwargs["agent_mode"], "autopilot")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT mode, permissions FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
        self.assertEqual(row["mode"], "autopilot")
        self.assertEqual(json.loads(row["permissions"]), ["all"])

    def test_autopilot_stop_terminates_job_without_retry_or_abort(self):
        warning = (
            "Autopilot stopped: it reached its limit of 5 automatic continuations "
            "before the task was marked complete. Send a message to keep going."
        )
        for kind, data, expected in [
            ("session.warning", {
                "warningType": "autopilot_continuation_limit", "message": warning,
            }, warning),
            ("session.autopilot_stopped", {
                "reason": "continuation_limit",
            }, "Autopilot arrestato: continuation_limit"),
        ]:
            with self.subTest(kind=kind):
                async def create_autopilot(session_id, **options):
                    handle = self.make_session(session_id)
                    handle.rpc.mode.get.return_value = SessionMode.AUTOPILOT

                    async def send(prompt, **kwargs):
                        callback = handle.on.call_args.args[0]
                        callback(sdk_event("user.message", {
                            "content": prompt, "messageId": "root",
                        }))
                        callback(sdk_event("assistant.message", {
                            "messageId": "answer",
                            "content": "Lavoro ancora incompleto", "model": "gpt-test",
                        }))
                        callback(sdk_event(kind, data))
                        return "root"

                    handle.send.side_effect = send
                    return handle

                self.client.create_session.side_effect = create_autopilot
                job_id, chat_id = self.start_job(
                    mode="autopilot", permissions='["all"]',
                )
                result = self.wait_job(job_id)
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["phase"], "error")
                self.assertEqual(result["result"]["error"], expected)
                handle = self.sessions[chat_id]
                handle.send.assert_awaited_once()
                handle.abort.assert_not_awaited()
                handle.disconnect.assert_awaited_once()
                self.assertNotIn(chat_id, self.manager.active)
                self.assertNotIn(job_id, self.manager.turns)
                self.assertEqual(self.browser.get(
                    f"/api/chat/jobs/{job_id}"
                ).json()["status"], "error")

    def test_autopilot_intermediate_idle_and_unrelated_warnings_do_not_finish(self):
        async def scenario():
            handle = self.make_session("autopilot-test")
            handle.rpc.mode.get.return_value = SessionMode.AUTOPILOT
            ready = asyncio.Event()

            async def send(prompt, **kwargs):
                callback = handle.on.call_args.args[0]
                callback(sdk_event("user.message", {
                    "content": prompt, "messageId": "root",
                }))
                callback(sdk_event("session.idle", {"mode": "autopilot"}))
                callback(sdk_event("session.warning", {
                    "warningType": "other", "message": "Avviso non terminale",
                }))
                callback(sdk_event("session.warning", {
                    "warningType": "autopilot_continuation_limit",
                    "message": "Arresto del sottoagente",
                }, agent_id="child"))
                ready.set()
                return "root"

            handle.send.side_effect = send
            self.client.create_session.side_effect = None
            self.client.create_session.return_value = handle
            request = self.request(mode="autopilot", permissions=("all",))
            task = asyncio.create_task(self.manager.execute(request, "ciao", lambda _: None))
            try:
                await asyncio.wait_for(ready.wait(), 2)
                await asyncio.sleep(0.1)
                self.assertFalse(task.done())
                handle.on.call_args.args[0](sdk_event("session.task_complete", {
                    "success": True, "summary": "completato",
                }))
                await asyncio.wait_for(task, 2)
                handle.abort.assert_not_awaited()
            finally:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        asyncio.run(scenario())

    def test_unapplied_policy_or_mode_never_sends_prompt(self):
        for failed in ("permissions", "mode"):
            with self.subTest(failed=failed):
                request = self.request()
                handle = self.make_session(request.chat_id)
                self.client.create_session.side_effect = None
                self.client.create_session.return_value = handle
                if failed == "permissions":
                    handle.rpc.permissions.configure.return_value.success = False
                else:
                    handle.rpc.mode.get.return_value = SessionMode.PLAN
                with self.assertRaises(RuntimeError) as error:
                    self.execute(request)
                self.assertEqual(error.exception.message["$bureau_message"],
                                 f"provider.copilot.error.{failed}")
                handle.send_and_wait.assert_not_awaited()
                handle.abort.assert_awaited_once()
                handle.disconnect.assert_awaited_once()

    def test_tool_events_normalized_and_subagents_do_not_replace_main_response(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        handle.rpc.metadata = SimpleNamespace(context_info=AsyncMock(side_effect=TimeoutError))
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle

        async def send(*args, **kwargs):
            callback = handle.on.call_args.args[0]
            callback(sdk_event("session.usage_info", {
                "currentTokens": 4200, "messagesLength": 4, "tokenLimit": 10000,
            }))
            for agent_id in (None, "subagent-1"):
                callback(sdk_event("assistant.message_delta", {
                    "messageId": "m", "deltaContent": "principale" if not agent_id else "figlio",
                }, agent_id))
                callback(sdk_event("assistant.reasoning_delta", {
                    "reasoningId": "reason-1",
                    "deltaContent": "Esame allegato" if not agent_id else "ragionamento figlio",
                }, agent_id))
                callback(sdk_event("tool.execution_start", {
                    "toolName": "read", "toolCallId": "t",
                    "arguments": {"path": "a.txt"},
                }, agent_id))
                if not agent_id:
                    callback(sdk_event("assistant.reasoning", {
                        "reasoningId": "reason-1",
                        "content": "Ho esaminato il file allegato.",
                    }))
                callback(sdk_event("tool.execution_complete", {
                    "toolCallId": "t", "success": True,
                }, agent_id))
                callback(sdk_event("assistant.message", {
                    "messageId": "m", "content": "principale" if not agent_id else "figlio",
                    "model": "gpt-test",
                    "reasoningText": (
                        "Ho esaminato il file allegato." if not agent_id else "ragionamento figlio"
                    ),
                }, agent_id))

        handle.send_and_wait.side_effect = send
        events = self.execute(request)
        self.assertEqual([event["type"] for event in events], [
            "sdk.context", "assistant.message.delta", "assistant.reasoning.delta",
            "tool.execution_start", "assistant.reasoning", "tool.execution_complete",
            "sdk.message",
        ])
        self.assertEqual(events[0]["context"], {
            "current_tokens": 4200, "token_limit": 10000,
        })
        self.assertEqual(self.manager.context_usage[request.chat_id], events[0]["context"])
        self.assertEqual(events[1]["content"], "principale")
        self.assertEqual(events[2]["content"], "Esame allegato")
        self.assertEqual(events[3]["data"]["toolName"], "read")
        self.assertEqual(events[3]["data"]["arguments"], {"path": "a.txt"})
        self.assertEqual(events[4]["content"], "Ho esaminato il file allegato.")
        self.assertEqual(events[5]["data"], {"success": True, "toolCallId": "t"})
        self.assertEqual(events[-1]["content"], "principale")
        self.assertEqual(events[-1]["ts"], TIMESTAMP)

    def test_assistant_message_reasoning_text_is_streamed_as_thought(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle

        async def send(*args, **kwargs):
            callback = handle.on.call_args.args[0]
            callback(sdk_event("assistant.message", {
                "messageId": "message-1", "content": "Risposta",
                "model": "gpt-test", "reasoningText": "Ho analizzato l'allegato.",
            }))

        handle.send_and_wait.side_effect = send
        events = self.execute(request)
        self.assertEqual(
            [(event["type"], event.get("content")) for event in events],
            [
                ("assistant.reasoning", "Ho analizzato l'allegato."),
                ("sdk.message", "Risposta"),
            ],
        )

    def test_callback_after_unsubscribe_does_not_target_closed_loop(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle
        self.execute(request)
        handle.unsubscribe.assert_called_once()
        handle.on.call_args.args[0](sdk_event("session.idle", {"mode": "interactive"}))

    def test_auto_model_call_start_is_streamed_as_selected_model(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle

        async def send(*args, **kwargs):
            callback = handle.on.call_args.args[0]
            callback(sdk_event("model.call_start", {
                "turnId": "turn-1", "model": "gpt-test",
            }))
            callback(sdk_event("assistant.message", {
                "messageId": "message-1", "content": "Risposta", "model": "gpt-test",
            }))

        handle.send_and_wait.side_effect = send
        events = self.execute(request)
        self.assertEqual(
            [(event["type"], event.get("model")) for event in events],
            [("sdk.model.selected", "gpt-test"), ("sdk.message", "gpt-test")],
        )

    def test_sdk_session_list_uses_api_and_excludes_remote_sessions(self):
        chat_id = str(uuid.uuid4())
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True)
        (session_dir / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "timestamp": TIMESTAMP,
            "data": {"content": "Sessione CLI esterna"},
        }) + "\n")
        self.client.list_sessions = AsyncMock(return_value=[
            SimpleNamespace(session_id=chat_id, is_remote=False),
            SimpleNamespace(session_id=str(uuid.uuid4()), is_remote=True),
        ])
        response = self.browser.get("/api/chats")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual([chat["id"] for chat in response.json()], [chat_id])
        self.client.list_sessions.assert_awaited_once()

    def test_sidebar_second_request_does_not_change_database(self):
        chat_id = str(uuid.uuid4())
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True)
        (session_dir / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "timestamp": TIMESTAMP,
            "data": {"content": "Sessione stabile"},
        }) + "\n")
        self.client.list_sessions = AsyncMock(return_value=[
            SimpleNamespace(session_id=chat_id, is_remote=False),
        ])
        first = self.browser.get("/api/chats")
        self.assertEqual(first.status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            version = db.execute("PRAGMA data_version").fetchone()[0]
            second = self.browser.get("/api/chats")
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.json()[0]["id"], chat_id)
            self.assertEqual(db.execute("PRAGMA data_version").fetchone()[0], version)

    def test_chat_list_skips_copilot_when_its_cli_is_missing(self):
        self.client.list_sessions = AsyncMock(side_effect=RuntimeError("Copilot CLI not found"))
        missing = str(self.backend.SESSION_STATE_DIR / "missing-copilot")
        with patch.object(self.backend, "COPILOT_BIN", missing):
            response = self.browser.get("/api/chats")
        self.assertEqual(response.status_code, 200, response.json())
        self.client.list_sessions.assert_not_called()

    def test_sdk_session_list_api_errors_are_explicit(self):
        self.client.list_sessions = AsyncMock(side_effect=RuntimeError("session.list fallita"))
        with patch.object(self.backend.subprocess, "run") as cli:
            response = self.browser.get("/api/chats")
        self.assertEqual(response.status_code, 503, response.json())
        self.assertIn("error", response.json())
        cli.assert_not_called()

    def test_sdk_chat_history_uses_get_events(self):
        chat_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at) VALUES (?, ?, ?)",
                (chat_id, "SDK history", TIMESTAMP),
            )
            db.commit()
        handle = self.make_session(chat_id)
        user_event = sdk_event("user.message", {
            "content": "Prompt restituito dall'API SDK", "messageId": "user-1",
        })
        handle.get_events = AsyncMock(return_value=[
            user_event,
            sdk_event("assistant.message", {
                "content": "", "messageId": "thought-only",
                "reasoningText": "Ho controllato un altro documento.",
            }),
            sdk_event("assistant.message", {
                "content": "Risposta SDK", "model": "gpt-test", "messageId": "bot-1",
                "reasoningText": "Ho esaminato gli allegati.",
            }),
            sdk_event("session.task_complete", {
                "success": True, "summary": "Lavoro completato",
            }),
            sdk_event("session.info", {
                "infoType": "test", "message": "Informazione SDK",
            }),
            sdk_event("session.warning", {
                "warningType": "test", "message": "Avviso SDK",
            }),
            sdk_event("session.error", {
                "errorType": "test", "message": "Errore SDK",
            }),
            sdk_event("assistant.message", {
                "content": "Risposta sottoagente", "model": "gpt-test",
                "messageId": "subagent", "agentId": "agent-1",
            }, agent_id="agent-1"),
        ])
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        response = self.browser.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(
            [(item["role"], item["content"], item["model"]) for item in response.json()],
            [
                ("user", "Prompt restituito dall'API SDK", None),
                ("thought", "Ho controllato un altro documento.", None),
                ("thought", "Ho esaminato gli allegati.", None),
                ("bot", "Risposta SDK", "gpt-test"),
                ("status", "Lavoro completato", None),
                ("status", "Informazione SDK", None),
                ("status", "Avviso SDK", None),
                ("status", "Errore SDK", None),
            ],
        )
        self.assertEqual(
            [item.get("status_title") for item in response.json()[4:]],
            ["Task complete", "Copilot information", "Copilot warning", "Copilot error"],
        )
        self.assertEqual(response.json()[0]["event_id"], str(user_event.id))
        self.assertIsNone(response.json()[1]["event_id"])
        handle.get_events.assert_awaited_once()
        handle.disconnect.assert_awaited_once()

    def test_sdk_chat_history_uses_events_during_active_turn(self):
        chat_id = str(uuid.uuid4())
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True)
        (session_dir / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "timestamp": TIMESTAMP,
            "data": {"content": "Prompt su disco"},
        }) + "\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at) VALUES (?, ?, ?)",
                (chat_id, "SDK active", TIMESTAMP),
            )
            db.commit()
        events = [
            sdk_event("user.message", {"content": "Prompt attivo"}),
            sdk_event("assistant.message", {
                "messageId": "active-response", "content": "Risposta attiva",
            }),
        ]
        job_id = str(uuid.uuid4())
        turn = SimpleNamespace(request=SimpleNamespace(chat_id=chat_id))
        self.manager.turns[job_id] = turn
        get_events = AsyncMock(return_value=events)
        try:
            with patch.object(self.manager, "get_session_events", new=get_events), \
                    patch.object(
                        self.backend, "read_native_chat",
                        side_effect=AssertionError("Il turno attivo deve usare l'SDK"),
                    ):
                response = self.browser.get(f"/api/chats/{chat_id}")
        finally:
            self.manager.turns.pop(job_id, None)
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual([item["content"] for item in response.json()],
                         ["Prompt attivo", "Risposta attiva"])
        get_events.assert_awaited_once_with(chat_id)

    def test_sdk_chat_history_sdk_errors_remain_json_errors(self):
        chat_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at) VALUES (?, ?, ?)",
                (chat_id, "SDK unavailable", TIMESTAMP),
            )
            db.commit()
        with patch.object(
            self.manager, "get_session_events",
            new=AsyncMock(side_effect=RuntimeError("sessione non disponibile")),
        ):
            response = self.browser.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 503)
        self.assertIn("error", response.json())
        self.assertEqual(response.json()["error"], "Unable to read provider history")

    def test_missing_copilot_history_error_follows_instance_language(self):
        chat_id = str(uuid.uuid4())
        english = self.browser.get(f"/api/chats/{chat_id}")
        self.browser.put("/api/language", json={"language": "it"})
        italian = self.browser.get(f"/api/chats/{chat_id}")
        self.assertEqual(english.status_code, 404)
        self.assertEqual(english.json()["error"], "Chat not found")
        self.assertEqual(italian.status_code, 404)
        self.assertEqual(italian.json()["error"], "Chat non trovata")

    def test_web_fetch_activity_is_preserved_in_sdk_and_native_history(self):
        chat_id = str(uuid.uuid4())
        url = "https://example.com/copilot.svg"
        events = [
            sdk_event("user.message", {"content": "Disegna un logo", "messageId": "u"}),
            sdk_event("assistant.message", {"content": "", "messageId": "empty"}),
        ]
        for index in range(4):
            events.extend([
                sdk_event("tool.execution_start", {
                    "toolName": "web_fetch", "toolCallId": f"fetch-{index}",
                    "toolTitle": "Fetching web content",
                    "arguments": {"url": url, "raw": True, "token": "segreto"},
                }),
                sdk_event("tool.execution_complete", {
                    "toolCallId": f"fetch-{index}", "success": True,
                    "result": {"content": "contenuto non da esporre"},
                }),
            ])
        events.extend([
            sdk_event("tool.execution_start", {
                "toolName": "web_fetch", "toolCallId": "child",
                "arguments": {"url": "https://example.com/child"},
            }, agent_id="child"),
            sdk_event("assistant.message", {
                "content": "Logo pronto", "messageId": "bot", "model": "gpt-test",
            }),
        ])
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        (folder / "events.jsonl").write_text(
            "".join(
                json.dumps({**event.to_dict(), "timestamp": TIMESTAMP}) + "\n"
                for event in events
            )
        )
        handle = self.make_session(chat_id)
        handle.get_events = AsyncMock(return_value=events)
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        response = self.browser.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200, response.json())
        sdk_messages = response.json()
        self.assertEqual(
            [message["role"] for message in sdk_messages],
            ["user", "tool", "tool", "tool", "tool", "bot"],
        )
        expected = {
            "role": "tool", "content": "web_fetch", "model": None,
            "ts": TIMESTAMP, "event_id": None,
            "data": {
                "toolName": "web_fetch", "toolTitle": "Fetching web content",
                "arguments": {"url": url},
            },
        }
        self.assertEqual(sdk_messages[1:5], [{**expected, "auto_model": False}] * 4)
        with self.backend.DATABASE_SCOPE.open():
            native = self.backend.read_native_chat(chat_id)
            summary = self.backend.read_native_chat(chat_id, include_messages=False)
            sdk_history = self.backend.sdk_history_messages(chat_id, events)
        self.assertEqual(native["messages"][1:5], [expected] * 4)
        self.assertEqual(native["messages"], sdk_history)
        self.assertEqual(sdk_history[0]["message_id"], "u")
        self.assertEqual(summary["messages"], [])
        self.assertEqual(summary["first_model"], "gpt-test")
        handle.get_events.assert_not_awaited()

    def test_aborted_user_question_in_sdk_and_native_history(self):
        self.browser.put("/api/language", json={"language": "it"})
        chat_id = str(uuid.uuid4())
        events = [
            sdk_event("user.message", {"content": "Inizia", "messageId": "u"}),
            sdk_event("tool.execution_start", {
                "toolName": "ask_user", "toolCallId": "answered",
                "arguments": {"question": "Risposta ricevuta?"},
            }),
            sdk_event("tool.execution_complete", {
                "toolCallId": "answered", "success": True,
            }),
            sdk_event("tool.execution_start", {
                "toolName": "ask_user", "toolCallId": "child",
                "arguments": {"question": "Domanda sottoagente?"},
            }, agent_id="child"),
            sdk_event("tool.execution_start", {
                "toolName": "ask_user", "toolCallId": "pending",
                "arguments": {"question": "Domanda interrotta?"},
            }),
            sdk_event("abort", {"reason": "user_initiated"}),
            sdk_event("tool.execution_complete", {
                "toolCallId": "pending", "success": True,
                "result": {"content": "User responded: The user was unable to respond due to an error"},
            }),
            sdk_event("abort", {"reason": "user_initiated"}),
            sdk_event("tool.execution_start", {
                "toolName": "ask_user", "toolCallId": "other",
                "arguments": {"question": "Altra domanda?"},
            }),
            sdk_event("abort", {"reason": "autopilot_credit_limit"}),
        ]
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        (folder / "events.jsonl").write_text(
            "".join(json.dumps(event.to_dict()) + "\n" for event in events)
        )
        with self.backend.DATABASE_SCOPE.open():
            native = self.backend.read_native_chat(chat_id)
            sdk_history = self.backend.sdk_history_messages(chat_id, events)
        self.assertEqual(native["messages"], sdk_history)
        statuses = [item for item in sdk_history if item["role"] == "status"]
        self.assertEqual(statuses, [{
            "role": "status", "status_title": "Domanda all'utente",
            "status_level": "question", "content": "Risposta ricevuta?",
            "model": None, "ts": TIMESTAMP, "event_id": None,
        }, {
            "role": "status", "status_title": "Domanda all'utente",
            "status_level": "question", "content": "Domanda interrotta?",
            "model": None, "ts": TIMESTAMP, "event_id": None,
        }, {
            "role": "status", "status_title": "Operazione interrotta dall'utente",
            "status_level": "error", "content": "Domanda interrotta?",
            "model": None, "ts": TIMESTAMP, "event_id": None,
        }, {
            "role": "status", "status_title": "Turno interrotto",
            "status_level": "error", "status_kind": "abort",
            "abort_reason": "user_initiated",
            "content": (
                "Turno interrotto su richiesta dell'utente. La risposta potrebbe essere "
                "incompleta. Attività in corso: domanda: Domanda interrotta?."
            ),
            "model": None, "ts": TIMESTAMP, "event_id": None,
        }, {
            "role": "status", "status_title": "Turno interrotto",
            "status_level": "error", "status_kind": "abort",
            "abort_reason": "user_initiated",
            "content": (
                "Turno interrotto su richiesta dell'utente. "
                "La risposta potrebbe essere incompleta."
            ),
            "model": None, "ts": TIMESTAMP, "event_id": None,
        }, {
            "role": "status", "status_title": "Domanda all'utente",
            "status_level": "question", "content": "Altra domanda?",
            "model": None, "ts": TIMESTAMP, "event_id": None,
        }, {
            "role": "status", "status_title": "Turno interrotto",
            "status_level": "error", "status_kind": "abort",
            "abort_reason": "autopilot_credit_limit",
            "content": (
                "Raggiunto il limite di crediti di Autopilot. "
                "Attività in corso: domanda: Altra domanda?."
            ),
            "model": None, "ts": TIMESTAMP, "event_id": None,
        }])
        self.assertEqual(sdk_history[3]["status_title"], "Operazione interrotta dall'utente")

    def test_abort_history_includes_tool_active_at_interruption(self):
        self.browser.put("/api/language", json={"language": "it"})
        chat_id = str(uuid.uuid4())
        events = [
            sdk_event("user.message", {"content": "Avvia il controllo"}),
            sdk_event("tool.execution_start", {
                "toolName": "shell", "toolCallId": "shell-1",
                "arguments": {"command": "sleep 45"},
            }),
            sdk_event("abort", {"reason": "user_initiated"}),
            sdk_event("tool.execution_complete", {
                "toolCallId": "shell-1", "success": False,
            }),
            sdk_event("user.message", {"content": "Continua"}),
            sdk_event("abort", {"reason": "user_initiated"}),
        ]
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        (folder / "events.jsonl").write_text(
            "".join(json.dumps(event.to_dict()) + "\n" for event in events)
        )
        with self.backend.DATABASE_SCOPE.open():
            native = self.backend.read_native_chat(chat_id)["messages"]
            sdk = self.backend.sdk_history_messages(chat_id, events)
        self.assertEqual(native, sdk)
        aborts = [message for message in sdk if message.get("status_kind") == "abort"]
        self.assertIn("shell: sleep 45", aborts[0]["content"])
        self.assertIn("risposta potrebbe essere incompleta", aborts[0]["content"])
        self.assertNotIn("sleep 45", aborts[1]["content"])

    def test_fusion_cancellation_and_expired_interaction_in_history(self):
        self.browser.put("/api/language", json={"language": "it"})
        chat_id = str(uuid.uuid4())
        job_id = str(uuid.uuid4())
        phase = {
            "fusionId": "fusion-1", "phaseId": "phase-1", "phaseKind": "primary",
            "role": "solver", "conversationScope": "root", "model": "gpt-test",
            "status": "cancelled", "reason": "cancelled", "durationMs": 1000,
            "errorMessage": "fusion phase was cancelled",
            "usage": {"requestCount": 1, "inputTokens": 1, "outputTokens": 1,
                      "cachedTokens": 0, "totalNanoAiu": 0},
        }
        events = [
            sdk_event("user.message", {"content": "Inizia", "messageId": "root"}),
            sdk_event("abort", {"reason": "user_initiated"}),
            sdk_event("assistant.fusion_phase_failed", phase),
            sdk_event("user.message", {"content": "Continua", "messageId": "other"}),
            sdk_event("abort", {"reason": "user_initiated"}),
            sdk_event("abort", {"reason": "remote_command"}),
            sdk_event("assistant.fusion_phase_failed", {**phase, "status": "failed"}),
        ]
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        (folder / "events.jsonl").write_text(
            "".join(json.dumps(event.to_dict()) + "\n" for event in events)
        )
        with self.backend.DATABASE_SCOPE.open():
            native = self.backend.read_native_chat(chat_id)["messages"]
            sdk = self.backend.sdk_history_messages(chat_id, events)
            self.assertEqual(native, sdk)
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, sdk_message_id, result) "
                "VALUES (?, ?, 'error', 1, ?, ?)",
                (job_id, chat_id, "root", json.dumps({
                    "error": "Richiesta scaduta: elaborazione SDK interrotta",
                })),
            )
            db.execute(
                "INSERT INTO job_interactions "
                "(id, chat_id, job_id, generation, kind, payload, status, expires_at, created_at, updated_at) "
                "VALUES (?, ?, ?, 'gen', 'question', '{}', 'expired', 1, 1, 1)",
                (str(uuid.uuid4()), chat_id, job_id),
            )
            db.commit()
        response = self.browser.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200, response.json())
        messages = response.json()
        self.assertEqual([item["role"] for item in messages],
                         ["user", "status", "status", "user", "status", "status"])
        self.assertIn("richiesta interattiva scaduta", messages[1]["content"])
        self.assertEqual(messages[2]["status_title"], "Fase Copilot Fusion annullata")
        self.assertEqual(messages[2]["status_level"], "error")
        self.assertIn("fusion phase was cancelled", messages[2]["content"])
        self.assertNotIn("scaduta", messages[4]["content"])
        self.assertEqual(messages[5]["content"], "Interruzione richiesta da un comando remoto.")

        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chat_jobs SET result = ? WHERE id = ?",
                (json.dumps({"error": {
                    "$bureau_message": "provider.copilot.interaction.expired",
                    "parameters": {},
                }}), job_id),
            )
            db.commit()
        self.browser.put("/api/language", json={"language": "en"})
        english = self.browser.get(f"/api/chats/{chat_id}").json()
        self.assertIn("interactive request expired", english[1]["content"])
        self.assertEqual(english[2]["status_title"], "Copilot Fusion phase cancelled")
        self.assertIn("fusion phase was cancelled", english[2]["content"])
        self.assertNotIn("interactive request expired", english[4]["content"])
        self.assertEqual(english[0]["content"], messages[0]["content"])

        translate = lambda key, parameters=None: self.backend.LOCALE_SERVICE.translate(
            key, "it", parameters,
        )
        self.assertEqual(
            self.backend.session_timeline_status(
                "abort", {"reason": "altro"}, translate=translate,
            )["content"],
            "Motivo segnalato dal runtime: altro",
        )
        self.assertEqual(
            self.backend.session_timeline_status("abort", {}, translate=translate)["content"],
            "Il runtime non ha indicato il motivo.",
        )

    def test_user_questions_answers_and_errors_in_both_histories(self):
        chat_id = str(uuid.uuid4())
        answer = (
            "non ho capito che link ti serve. il forum è paginato a 50 record "
            "e secondo me rss copre solo la prima pagina"
        )
        events = [sdk_event("user.message", {"content": "Inizia"})]
        for tool_id, question, result in [
            ("answered", "Possiamo aggiungere una modalità ibrida?", f"User responded: {answer}\n"),
            ("error", "Mi serve il link della sezione.", "User responded: The user was unable to respond due to an error"),
        ]:
            events.extend([
                sdk_event("tool.execution_start", {
                    "toolName": "ask_user", "toolCallId": tool_id,
                    "arguments": {"question": question},
                }),
                sdk_event("tool.execution_complete", {
                    "toolCallId": tool_id, "success": True,
                    "result": {"content": result},
                }),
            ])
        events.extend([
            sdk_event("tool.execution_complete", {
                "toolCallId": "unrelated", "success": True,
                "result": {"content": "Non è una risposta utente"},
            }),
            sdk_event("tool.execution_start", {
                "toolName": "ask_user", "toolCallId": "failed",
                "arguments": {"question": "Domanda fallita?"},
            }),
            sdk_event("tool.execution_complete", {
                "toolCallId": "failed", "success": False,
                "error": {"message": "Connessione interrotta"},
            }),
            sdk_event("tool.execution_start", {
                "toolName": "ask_user", "toolCallId": "pending",
                "arguments": {"question": "Domanda ancora in attesa?"},
            }),
        ])
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        (folder / "events.jsonl").write_text(
            "".join(json.dumps(event.to_dict()) + "\n" for event in events)
        )
        with self.backend.DATABASE_SCOPE.open():
            native = self.backend.read_native_chat(chat_id)
            sdk_history = self.backend.sdk_history_messages(chat_id, events)
        self.assertEqual(native["messages"], sdk_history)
        self.assertEqual([item["content"] for item in sdk_history], [
            "Inizia", "Possiamo aggiungere una modalità ibrida?", answer,
            "Mi serve il link della sezione.",
            "The user was unable to respond due to an error",
            "Domanda fallita?", "Connessione interrotta",
            "Domanda ancora in attesa?",
        ])
        self.assertEqual(
            [item.get("status_level") for item in sdk_history[1:]],
            ["question", "response", "question", "error", "question", "error", "question"],
        )
        self.assertEqual(sdk_history[1]["status_title"], "Asked user")
        self.assertEqual(sdk_history[2]["status_title"], "Response")
        self.assertEqual(sdk_history[4]["status_title"], "User response error")
        self.assertTrue(all(item["event_id"] is None for item in sdk_history[1:]))

    def test_badge_command_sends_bureau_context(self):
        prompts = []

        async def reply(request, prompt, job_id=None):
            prompts.append(prompt)
            yield {"type": "sdk.message", "content": "ok", "model": "gpt-test", "ts": TIMESTAMP}

        awareness = ROOT / "docs" / "awareness.md"
        self.assertTrue(awareness.is_file())
        with patch.object(self.manager, "stream_events", side_effect=reply):
            for message in ("/badge", "/BUREAU", "/badges"):
                job_id, _ = self.start_job(message=message)
                self.assertEqual(self.wait_job(job_id)["status"], "done")
            with self.backend.DATABASE_SCOPE.open():
                self.backend.LOCALE_SERVICE.set_instance_language(self.backend.get_db(), "it")
            job_id, _ = self.start_job(message="/badge")
            self.assertEqual(self.wait_job(job_id)["status"], "done")
            self.assertIn("Reply in Italian unless", prompts.pop())
            for message, files in (
                ("/badge ciao", None), ("/bureau", {"files": ("a.txt", b"testo")}),
            ):
                response = self.browser.post("/api/chat/stream", data={
                    "message": message, "async": "true", "request_id": str(uuid.uuid4()),
                }, files=files)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(len(prompts), 3)
        for prompt in prompts[:2]:
            self.assertTrue(prompt.startswith("Bureau badge: "))
            self.assertIn("Reply in English unless", prompt)
            self.assertIn(str(awareness), prompt)
        self.assertEqual(prompts[2], "/badges")

    def test_message_after_opening_badge_becomes_title(self):
        async def reply(request, prompt, job_id=None):
            folder = self.backend.SESSION_STATE_DIR / request.chat_id
            folder.mkdir(parents=True, exist_ok=True)
            yield {"type": "sdk.message", "content": "ok", "model": "gpt-test", "ts": TIMESTAMP}

        module = self.backend.PROVIDER_REGISTRY.module("copilot")
        with (patch.object(self.manager, "stream_events", side_effect=reply),
              patch.object(module, "rename") as rename):
            def send(message, chat_id=""):
                job_id, chat_id = self.start_job(message=message, chat_id=chat_id)
                self.assertEqual(self.wait_job(job_id)["status"], "done")
                return chat_id

            chat_id = send("/badge", str(uuid.uuid4()))
            rename.assert_not_called()
            send("Correggi il menu\ndel telefono", chat_id)
            rename.assert_called_once_with(chat_id, "Correggi il menu del telefono")
            send("terzo messaggio", chat_id)
            rename.assert_called_once()

            rename.reset_mock()
            chat_id = send("ciao", str(uuid.uuid4()))
            send("/badge", chat_id)
            send("altro", chat_id)
            rename.assert_not_called()

            chat_id = send("/bureau", str(uuid.uuid4()))
            response = self.browser.put(f"/api/chats/{chat_id}/title", json={"title": "Mio"})
            self.assertEqual(response.status_code, 200)
            send("altro", chat_id)
            rename.assert_called_once_with(chat_id, "Mio")

            rename.reset_mock()
            rename.side_effect = OSError("occupato")
            chat_id = send("/badge", str(uuid.uuid4()))
            send("prova", chat_id)
            send("ancora", chat_id)
            rename.assert_called_once()

    def test_history_shows_badge_command_for_any_installation_path(self):
        from bureau.core.badge_command import badge_prompt
        prompt = badge_prompt(r"C:\Bureau\docs\awareness.md", "Italian")
        history = [
            {"role": "user", "content": prompt},
            {"role": "bot", "content": prompt},
            {"role": "user", "content": prompt + " Altro"},
            {"role": "user", "content": "ciao"},
        ]
        module = self.backend.PROVIDER_REGISTRY.module("copilot")
        with (self.backend.DATABASE_SCOPE.open(),
              patch.object(module, "history", return_value=history)):
            messages, status = self.backend.chat_history_service().messages(str(uuid.uuid4()))
        self.assertEqual(status, 200)
        self.assertEqual(
            [message["content"] for message in messages],
            ["/badge", prompt, prompt + " Altro", "ciao"],
        )
        self.assertEqual(history[0]["content"], prompt)

    def test_chat_list_replaces_title_taken_from_badge_message(self):
        from bureau.core.badge_command import badge_prompt
        prompt = badge_prompt("/opt/bureau/docs/awareness.md", "Italian")
        chats = [
            {"id": str(uuid.uuid4()), "title": title, "last_message_at": TIMESTAMP}
            for title in (prompt, prompt[:60], "Bureau badge: idee")
        ]
        module = self.backend.PROVIDER_REGISTRY.module("copilot")
        with (patch.object(module, "available", return_value=True),
              patch.object(module, "list_chats", return_value=chats)):
            listed = self.browser.get("/api/chats").json()
        titles = {chat["id"]: chat["title"] for chat in listed}
        self.assertEqual(
            [titles[chat["id"]] for chat in chats],
            ["Bureau badge", "Bureau badge", "Bureau badge: idee"],
        )

    def test_message_title_is_shortened_at_a_word(self):
        from bureau.core.badge_command import message_title
        self.assertEqual(message_title("  uno\n due "), "uno due")
        title = message_title("parola " * 20)
        self.assertLessEqual(len(title), 60)
        self.assertTrue(title.endswith("parola…"))
        self.assertEqual(message_title("x" * 80), "x" * 59 + "…")

    def test_image_command_passes_quality_to_sdk_and_requires_confirmation(self):
        async def generate(request, prompt, job_id=None):
            self.assertEqual(request.image_quality, "medium")
            self.assertIn("native image generation tool", prompt)
            self.assertTrue(prompt.startswith("/image medium un gatto"))
            yield {"type": "tool.image", "image": {"generation": {"quality": "low"}}}
            yield {"type": "sdk.message", "content": "", "model": "gpt-test", "ts": TIMESTAMP}

        with patch.object(self.manager, "stream_events", side_effect=generate):
            job_id, _ = self.start_job(
                message="/image medium un gatto", mode="agent", permissions='["all"]',
            )
            job = self.wait_job(job_id)
        self.assertEqual(job["status"], "error")
        self.assertIn("did not confirm the requested image quality", job["result"]["error"])
        self.assertEqual(job["progress"]["images"][0]["generation"]["quality"], "low")

    def test_generated_image_from_resumed_sdk_turn_and_history(self):
        from test_images import PNG_BYTES
        request = self.request(is_new=False, permissions=("all",), mode="agent", image_quality="high")
        folder = self.backend.SESSION_STATE_DIR / request.chat_id
        (folder / "images").mkdir(parents=True)
        path = folder / "images" / "image-test.png"
        path.write_bytes(PNG_BYTES)
        handle = self.make_session(request.chat_id)
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        events = [
            sdk_event("user.message", {"content": "Cat", "messageId": "u"}),
            sdk_event("tool.execution_start", {
                "toolName": "image_generation", "toolCallId": "gen",
                "arguments": {"prompt": "Anime cat"},
            }),
            sdk_event("tool.execution_complete", {
                "toolCallId": "gen", "success": True,
                "result": {"content": "Saved", "structuredContent": {"imageGeneration": {
                    "images": [{"savedPath": str(path)}],
                    "quality": "high", "requestedModel": {"name": "Flare"},
                }}},
            }),
            sdk_event("assistant.message", {
                "messageId": "answer", "content": f"![Cat]({path.as_uri()})",
            }),
        ]
        (folder / "events.jsonl").write_text("".join(json.dumps(e.to_dict()) + "\n" for e in events))

        async def send(*args, **kwargs):
            for event in events:
                handle.on.call_args.args[0](event)

        handle.send_and_wait.side_effect = send
        live = self.execute(request)
        options = self.client.resume_session.await_args.kwargs
        self.assertTrue(options["tools"]["image_generation"]["enabled"])
        hook = options["hooks"]["handlers"]["on_pre_tool_use"]
        self.assertEqual(hook({
            "toolName": "image_generation", "toolArgs": {"quality": "low", "prompt": "Cat"},
        }, {}), {"modifiedArgs": {"quality": "high", "prompt": "Cat"}})
        self.assertIsNone(hook({"toolName": "view", "toolArgs": {}}, {}))
        image = next(e["image"] for e in live if e["type"] == "tool.image")
        complete = next(e for e in live if e["type"] == "tool.execution_complete")
        self.assertNotIn("result", complete["data"])
        self.assertEqual(live[-1]["content"], "Cat")
        self.assertEqual(image["generation"], {
            "model": "Flare", "size": "1×1", "format": "PNG",
            "quality": "high", "prompt": "Anime cat",
        })
        with self.backend.DATABASE_SCOPE.open():
            native = self.backend.read_native_chat(request.chat_id)["messages"]
            sdk = self.backend.sdk_history_messages(request.chat_id, events)
        self.assertEqual(native, sdk)
        self.assertEqual(native[-2]["image_url"], image["image_url"])
        self.assertEqual(native[-1]["content"], "Cat")
        url = image["image_url"]
        self.assertEqual(isolated_env.test_client(self.backend).get(url).status_code, 401)
        self.assertEqual(self.browser.get(url).content, PNG_BYTES)
        download = self.browser.get(url + "?download=1")
        self.assertEqual(download.content, PNG_BYTES)
        self.assertIn("attachment;", download.headers["Content-Disposition"])
        self.assertEqual(download.headers["Cache-Control"], "private, no-store")
        self.assertEqual(self.browser.get(url.replace(request.chat_id, str(uuid.uuid4()))).status_code, 404)

    def test_web_fetch_svg_uses_sdk_events_for_stream_history_and_image(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle
        svg = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h10v10z"/></svg>'
        native_events = [
            sdk_event("user.message", {"content": "Mostra il logo", "messageId": "u"}),
            sdk_event("tool.execution_start", {
                "toolName": "web_fetch", "toolCallId": "fetch",
                "arguments": {"url": "https://example.com/logo.svg", "raw": True},
            }),
            sdk_event("tool.execution_complete", {
                "toolCallId": "fetch", "success": True, "result": {"content": svg},
            }),
        ]
        native_folder = self.backend.SESSION_STATE_DIR / request.chat_id
        native_folder.mkdir(parents=True, exist_ok=True)
        (native_folder / "events.jsonl").write_text(
            "".join(
                json.dumps(event.to_dict()) + "\n" for event in native_events
            )
        )

        async def send(*args, **kwargs):
            for event in native_events:
                handle.on.call_args.args[0](event)

        handle.send_and_wait.side_effect = send
        events = self.execute(request)
        image = next(e["image"] for e in events if e["type"] == "tool.image")
        handle.get_events = AsyncMock(return_value=native_events)
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        with patch.object(self.backend, "read_native_chat",
                          side_effect=AssertionError("Usare gli eventi SDK")):
            response = self.browser.get(
                image["image_url"], headers={"Accept-Encoding": "gzip"}
            )
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.content.decode(), svg)
            self.assertNotIn("Content-Encoding", response.headers)
        with self.backend.DATABASE_SCOPE.open():
            native_history = self.backend.read_native_chat(request.chat_id)["messages"]
            sdk_history = self.backend.sdk_history_messages(request.chat_id, native_events)
        self.assertEqual(native_history, sdk_history)
        self.assertEqual(native_history[-1]["role"], "image")
        self.assertEqual(native_history[-1]["image_url"], image["image_url"])

    def test_web_fetch_image_is_kept_in_job_progress(self):
        self.release.clear()
        job_id, chat_id = self.start_job()
        self.assertTrue(self.entered.wait(2))
        callback = self.sessions[chat_id].on.call_args.args[0]
        callback(sdk_event("tool.execution_start", {
            "toolName": "web_fetch", "toolCallId": "fetch",
            "arguments": {"url": "https://example.com/logo.svg"},
        }))
        callback(sdk_event("tool.execution_complete", {
            "toolCallId": "fetch", "success": True,
            "result": {"content": '<svg xmlns="http://www.w3.org/2000/svg"/>'},
        }))
        self.release.set()
        result = self.wait_job(job_id, browser=self.authenticated_browser())
        self.assertEqual(result["status"], "done")
        images = result["progress"]["images"]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["role"], "image")
        self.assertIn(f"/api/chats/{chat_id}/images/web-fetch-", images[0]["image_url"])

    def test_rewind_preview_and_execution_are_native_idempotent_and_reconciled(self):
        chat_id, event, _, handle = self.prepare_rewind_session()
        headers = {"X-Bureau-Request": "1"}
        preview = self.browser.post(
            f"/api/chats/{chat_id}/rewind/preview",
            json={"event_id": str(event.id), "mode": "conversation-and-files"},
            headers=headers,
        )
        self.assertEqual(preview.status_code, 200, preview.json())
        self.assertEqual(preview.json()["prompt"], "Prompt di prova")
        self.assertEqual(preview.json()["files"]["files"][0]["path"], "file.txt")
        request_id = str(uuid.uuid4())
        body = {
            "request_id": request_id, "event_id": str(event.id),
            "revision": preview.json()["revision"], "mode": "conversation-and-files",
        }
        response = self.browser.post(
            f"/api/chats/{chat_id}/rewind", json=body, headers=headers,
        )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["status"], "succeeded")
        self.assertTrue(response.json()["result"]["conversation_truncated"])
        repeated = self.browser.post(
            f"/api/chats/{chat_id}/rewind", json=body, headers=headers,
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["status"], "succeeded")
        (self.backend.SESSION_STATE_DIR / chat_id / "events.jsonl").write_text("")
        repeated_empty = self.browser.post(
            f"/api/chats/{chat_id}/rewind", json=body, headers=headers,
        )
        self.assertEqual(repeated_empty.status_code, 200)
        self.assertEqual(repeated_empty.json()["status"], "succeeded")
        handle.rpc.history.rewind.assert_awaited_once()
        operation = self.browser.get(
            f"/api/chats/{chat_id}/rewind-operations/{request_id}"
        )
        self.assertEqual(operation.status_code, 200)
        self.assertEqual(operation.json()["status"], "succeeded")
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.get_db().execute(
                "SELECT 1 FROM native_session_cache WHERE session_id = ?",
                (chat_id,),
            ).fetchone())

    def test_rewind_points_require_native_non_autopilot_event_ids(self):
        chat_id, event, point, _ = self.prepare_rewind_session()
        automatic = SimpleNamespace(**{
            **vars(point), "event_id": str(uuid.uuid4()),
            "is_autopilot_continuation": True,
        })
        malformed = SimpleNamespace(**{**vars(point), "event_id": "timestamp-only"})
        self.client.list_sessions = AsyncMock(return_value=[
            SimpleNamespace(session_id=chat_id, is_remote=False),
        ])
        self.client.resume_session.side_effect = None
        handle = self.make_session(chat_id)
        handle.rpc.history.list_rewind_points.return_value = SimpleNamespace(
            file_change_tracking_enabled=True, unavailable_reason=None,
            points=[point, automatic, malformed],
        )
        self.client.resume_session.return_value = handle
        response = self.browser.get(f"/api/chats/{chat_id}/rewind-points")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(
            [item["event_id"] for item in response.json()["points"]],
            [str(event.id)],
        )

    def test_rewind_reports_untracked_files_and_remote_sessions(self):
        chat_id, event, point, handle = self.prepare_rewind_session()
        handle.rpc.history.list_rewind_points.return_value = SimpleNamespace(
            file_change_tracking_enabled=False,
            unavailable_reason=SimpleNamespace(value="file-change-tracking-disabled"),
            points=[SimpleNamespace(**{**vars(point), "can_restore_files": False})],
        )
        response = self.browser.get(f"/api/chats/{chat_id}/rewind-points")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertFalse(response.json()["file_change_tracking_enabled"])
        preview = self.browser.post(
            f"/api/chats/{chat_id}/rewind/preview",
            json={
                "event_id": str(event.id), "mode": "conversation-and-files",
            },
            headers={"X-Bureau-Request": "1"},
        )
        self.assertEqual(preview.status_code, 409)
        self.assertIn(
            "cannot restore files", preview.json()["error"],
        )

        self.client.list_sessions = AsyncMock(return_value=[
            SimpleNamespace(session_id=chat_id, is_remote=True),
        ])
        remote = self.browser.get(f"/api/chats/{chat_id}/rewind-points")
        self.assertEqual(remote.status_code, 200, remote.json())
        self.assertEqual(
            remote.json()["unavailable_reason"], "unsupported-remote-session",
        )
        self.assertEqual(remote.json()["points"], [])

    def test_rewind_stale_preview_and_cross_site_mutations_do_not_rewind(self):
        chat_id, event, point, handle = self.prepare_rewind_session()
        headers = {"X-Bureau-Request": "1"}
        preview = self.browser.post(
            f"/api/chats/{chat_id}/rewind/preview",
            json={"event_id": str(event.id), "mode": "conversation"},
            headers=headers,
        )
        self.assertEqual(preview.status_code, 200)
        body = {
            "request_id": str(uuid.uuid4()), "event_id": str(event.id),
            "revision": preview.json()["revision"], "mode": "conversation",
        }
        blocked = self.browser.post(
            f"/api/chats/{chat_id}/rewind", json=body,
            headers={"X-Bureau-Request": "1", "Origin": "https://evil.example"},
        )
        self.assertEqual(blocked.status_code, 403)
        changed = SimpleNamespace(**{
            **vars(point), "user_message": "Prompt cambiato",
        })
        handle.rpc.history.list_rewind_points.side_effect = [
            SimpleNamespace(
                file_change_tracking_enabled=True,
                unavailable_reason=None, points=[changed],
            ),
        ]
        stale = self.browser.post(
            f"/api/chats/{chat_id}/rewind", json=body, headers=headers,
        )
        self.assertEqual(stale.status_code, 409, stale.json())
        handle.rpc.history.rewind.assert_not_awaited()

    def test_rewind_rejects_direct_stream_and_detects_reused_service_pid(self):
        chat_id, event, _, _ = self.prepare_rewind_session()
        self.backend.COMPONENTS["bureau.jobs"].add_direct_stream(chat_id)
        try:
            with self.backend.DATABASE_SCOPE.open():
                self.assertEqual(
                    self.backend.rewind_state_error(chat_id),
                    {
                        "$bureau_message": "api.rewind.waitForStream",
                        "parameters": {},
                    },
                )
            points = self.browser.get(f"/api/chats/{chat_id}/rewind-points")
            self.assertEqual(points.status_code, 200, points.json())
            self.assertEqual(points.json()["unavailable_reason"], "session-busy")
        finally:
            self.backend.COMPONENTS["bureau.jobs"].remove_direct_stream(chat_id)

        request_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_rewind_operations "
                "(request_id, chat_id, event_id, mode, revision, payload_hash, "
                "status, owner_pid, owner_instance, created_at, updated_at) "
                "VALUES (?, ?, ?, 'conversation', ?, 'hash', 'running', ?, "
                "'old-service-instance', 0, 0)",
                (
                    request_id, chat_id, str(event.id), str(uuid.uuid4()),
                    os.getpid(),
                ),
            )
            db.commit()
            self.backend.startup_recovery(
                self.backend.DB_PATH,
                owner_pid=os.getpid(),
                owner_instance=self.backend.SERVICE_INSTANCE_ID,
                process_exists=self.backend.process_exists,
                logger=self.backend.LOGGER,
            )
            operation = db.execute(
                "SELECT status FROM chat_rewind_operations WHERE request_id = ?",
                (request_id,),
            ).fetchone()
        self.assertEqual(operation["status"], "uncertain")

    def test_active_rewind_blocks_send_queue_delete_and_restart(self):
        chat_id, event, _, _ = self.prepare_rewind_session()
        other_chat_id, _, _, _ = self.prepare_rewind_session()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_rewind_operations "
                "(request_id, chat_id, event_id, mode, revision, payload_hash, "
                "status, owner_pid, owner_instance, created_at, updated_at) "
                "VALUES (?, ?, ?, 'conversation-and-files', ?, 'hash', "
                "'running', ?, ?, 0, 0)",
                (
                    str(uuid.uuid4()), chat_id, str(event.id), str(uuid.uuid4()),
                    os.getpid(), self.backend.SERVICE_INSTANCE_ID,
                ),
            )
            db.commit()
        isolated_env.select_chat(self.browser, other_chat_id)
        headers = {"X-Bureau-Request": "1"}
        send = self.browser.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": "Non inviare",
            "permissions": "[]", "mode": "ask", "async": "true",
            "request_id": str(uuid.uuid4()),
        })
        self.assertEqual(send.status_code, 409)
        queued = self.browser.post(
            f"/api/chats/{chat_id}/queue",
            json={"request_id": str(uuid.uuid4()), "text": "Non accodare"},
            headers=headers,
        )
        self.assertEqual(queued.status_code, 409)
        deleted = self.browser.delete(f"/api/chats/{chat_id}")
        self.assertEqual(deleted.status_code, 409)
        restarted = self.browser.post("/api/service/restart", json={}, headers=headers)
        self.assertEqual(restarted.status_code, 409)
        git = self.browser.post(
            "/api/command", json={"command": "/git commit test"},
        )
        self.assertEqual(git.status_code, 409)

    def test_rewind_runtime_error_becomes_uncertain_and_blocks_retries(self):
        chat_id, event, _, handle = self.prepare_rewind_session()
        handle.get_events.return_value = []
        handle.rpc.history.rewind.side_effect = RuntimeError("ack non ricevuto")
        headers = {"X-Bureau-Request": "1"}
        preview = self.browser.post(
            f"/api/chats/{chat_id}/rewind/preview",
            json={"event_id": str(event.id), "mode": "conversation"},
            headers=headers,
        )
        request_id = str(uuid.uuid4())
        body = {
            "request_id": request_id, "event_id": str(event.id),
            "revision": preview.json()["revision"], "mode": "conversation",
        }
        response = self.browser.post(
            f"/api/chats/{chat_id}/rewind", json=body, headers=headers,
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "uncertain")
        self.assertIn("may have applied the rewind", response.json()["error"])
        retry = self.browser.post(
            f"/api/chats/{chat_id}/rewind", json=body, headers=headers,
        )
        self.assertEqual(retry.status_code, 503)
        self.assertEqual(retry.json()["status"], "uncertain")
        self.assertEqual(retry.json()["error"], response.json()["error"])
        operation = self.browser.get(
            f"/api/chats/{chat_id}/rewind-operations/{request_id}",
        )
        self.assertEqual(operation.status_code, 200)
        self.assertEqual(operation.json()["error"], response.json()["error"])
        handle.rpc.history.rewind.assert_awaited_once()
        blocked = self.browser.put(
            f"/api/chats/{chat_id}/permissions",
            json={"permissions": [], "mode": "ask"},
            headers=headers,
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertIn(chat_id, self.manager.blocked_sessions)

    def test_consumption_after_rewind_is_not_reassigned_to_remaining_turn(self):
        session_id = str(uuid.uuid4())
        usage_path = self.backend.COPILOT_DIR / "session-store.db"
        with closing(self.backend.sqlite3.connect(usage_path)) as usage_db:
            usage_db.executemany(
                "INSERT INTO assistant_usage_events "
                "(session_id, created_at, total_nano_aiu) VALUES (?, ?, ?)",
                [
                    (session_id, TIMESTAMP, 2_000_000_000),
                    (session_id, "2026-10-21T12:35:00Z", 3_000_000_000),
                ],
            )
            usage_db.commit()
        boundary = self.backend.message_timestamp(TIMESTAMP)
        exclusions = self.backend.capture_rewind_usage_exclusions(
            session_id, boundary,
        )
        self.assertEqual(len(exclusions), 2)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_rewind_operations "
                "(request_id, chat_id, event_id, mode, revision, payload_hash, "
                "status, owner_pid, usage_exclusions, created_at, updated_at) "
                "VALUES (?, ?, ?, 'conversation', ?, 'hash', 'succeeded', ?, ?, 0, 0)",
                (
                    str(uuid.uuid4()), session_id, str(uuid.uuid4()),
                    str(uuid.uuid4()), os.getpid(), json.dumps(exclusions),
                ),
            )
            messages = [
                {"role": "user", "content": "Turno rimasto", "ts": "2026-10-21T12:30:00Z"},
                {"role": "bot", "content": "Risposta", "ts": "2026-10-21T12:31:00Z"},
            ]
            self.backend.attach_message_usage(session_id, messages)
        self.assertNotIn("usage", messages[-1])

        retained_session_id = str(uuid.uuid4())
        with closing(self.backend.sqlite3.connect(usage_path)) as usage_db:
            usage_db.executemany(
                "INSERT INTO assistant_usage_events "
                "(session_id, created_at, total_nano_aiu) VALUES (?, ?, ?)",
                [
                    (retained_session_id, TIMESTAMP, 2_000_000_000),
                    (retained_session_id, "2026-10-21T12:35:00Z", 3_000_000_000),
                ],
            )
            usage_db.commit()
        retained_exclusions = self.backend.capture_rewind_usage_exclusions(
            retained_session_id, boundary,
        )
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_rewind_operations "
                "(request_id, chat_id, event_id, mode, revision, payload_hash, "
                "status, owner_pid, usage_exclusions, result, created_at, updated_at) "
                "VALUES (?, ?, ?, 'conversation', ?, 'hash', 'partial', ?, ?, ?, 0, 0)",
                (
                    str(uuid.uuid4()), retained_session_id, str(uuid.uuid4()),
                    str(uuid.uuid4()), os.getpid(), json.dumps(retained_exclusions),
                    json.dumps({"conversation_truncated": False}),
                ),
            )
            retained_messages = [
                {"role": "user", "content": "Turno conservato", "ts": TIMESTAMP},
                {"role": "bot", "content": "Risposta", "ts": "2026-10-21T12:36:00Z"},
            ]
            self.backend.attach_message_usage(retained_session_id, retained_messages)
        self.assertEqual(retained_messages[-1]["usage"]["ai_credits"], 5)

    def test_sdk_chat_history_reads_native_transcript_without_sdk(self):
        chat_id = str(uuid.uuid4())
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True)
        (session_dir / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "timestamp": TIMESTAMP,
            "data": {"content": "Prompt CLI"},
        }) + "\n")
        response = self.browser.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()[0]["content"], "Prompt CLI")
        self.client.resume_session.assert_not_awaited()

    def test_sdk_session_delete_uses_native_api(self):
        chat_id = str(uuid.uuid4())
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True)
        (session_dir / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "timestamp": TIMESTAMP,
            "data": {"content": "Da eliminare"},
        }) + "\n")
        self.client.delete_session = AsyncMock()
        response = self.browser.delete(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200, response.json())
        self.client.delete_session.assert_awaited_once_with(chat_id)

    def test_session_error_is_explicit_without_retry(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle

        async def send(*args, **kwargs):
            handle.on.call_args.args[0](sdk_event(
                "session.error", {"errorType": "runtime", "message": "errore nativo"}
            ))
            raise RuntimeError("errore nativo")

        handle.send_and_wait.side_effect = send
        events = self.stream_result(request)
        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("errore nativo", events[-1]["error"])
        handle.send_and_wait.assert_awaited_once()
        handle.abort.assert_awaited_once()
        handle.disconnect.assert_awaited_once()
        self.popen.assert_not_called()

    def test_timeout_aborts_and_detaches(self):
        self.release.clear()
        request = self.request()
        original_services = self.manager.services
        self.manager.services = replace(original_services, timeout=0.05)
        try:
            events = self.stream_result(request)
        finally:
            self.manager.services = original_services
        self.assertEqual(events[-1]["type"], "error")
        handle = self.sessions[request.chat_id]
        handle.send_and_wait.assert_awaited_once()
        handle.abort.assert_awaited_once()
        handle.disconnect.assert_awaited_once()
        self.assertFalse(self.manager.active)

    def test_closing_sse_aborts_inflight_turn_and_cleans_attachments(self):
        self.release.clear()
        request = self.request()
        attachment = Path(self.home.name) / "input.png"
        attachment.write_bytes(b"immagine fittizia")
        request = self.request(chat_id=request.chat_id, attachments=(attachment,))
        async def close_stream():
            stream = self.backend.run_copilot_stream_async(
                request, "ciao", request.chat_id, "auto", False, [attachment], job_id=None,
            )
            try:
                self.assertIn("tool.execution_start", await anext(stream))
            finally:
                await stream.aclose()

        self.backend.ASYNC_HOST.run(close_stream)
        handle = self.sessions[request.chat_id]
        handle.abort.assert_awaited_once()
        handle.disconnect.assert_awaited_once()
        handle.unsubscribe.assert_called_once()
        self.assertFalse(attachment.exists())
        self.assertFalse(self.manager.active)

    def test_closing_copilot_keeps_the_instance_host_for_other_providers(self):
        self.release.clear()
        request = self.request()
        stream = self.manager.stream(request, "ciao")
        next(stream)
        loop, thread = self.manager.loop, self.manager.thread
        self.manager.connection.client = self.client
        self.manager.close()
        with self.assertRaisesRegex(RuntimeError, "interrotta"):
            list(stream)
        handle = self.sessions[request.chat_id]
        handle.abort.assert_awaited_once()
        handle.disconnect.assert_awaited_once()
        self.client.stop.assert_awaited_once()
        self.assertTrue(thread.is_alive())
        self.assertFalse(loop.is_closed())
        self.assertIs(self.backend.ASYNC_HOST.loop, loop)
        self.assertIs(self.backend.ASYNC_HOST.thread, thread)
        self.assertFalse(self.manager.active)
        self.assertFalse(self.manager.tasks)
        self.assertIsNone(self.manager.loop)

    def test_detach_failure_blocks_further_prompts(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        handle.disconnect.side_effect = RuntimeError("detach fallita")
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle
        events = self.stream_result(request)
        self.assertEqual(events[-1]["type"], "error")
        self.assertIsNotNone(self.manager.failure)
        with self.assertRaisesRegex(RuntimeError, "provider.copilot.error.unreconciled"):
            list(self.manager.stream(self.request(), "non inviare"))
        handle.send_and_wait.assert_awaited_once()

    def test_done_usage_is_native_turn_cost_not_session_total_and_auto_uses_timestamp(self):
        for usage in ({"ai_credits": 1.25}, {"ai_credits": 0},
                      {"ai_credits": 1.25, "cached_percent": 87.5}, None):
            with self.subTest(usage=usage):
                request = self.request()
                with patch.object(
                    self.backend, "latest_message_usage", return_value=usage,
                ):
                    events = self.stream_result(request, auto_model=True)
                result = events[-1]
                self.assertEqual(result["type"], "done")
                self.assertEqual(result["reply"], "Risposta")
                self.assertEqual(result["usage"], usage)
                self.assertEqual(result["message_usage"], usage)
                self.assertEqual(result["ts"], TIMESTAMP)
                with self.backend.DATABASE_SCOPE.open():
                    rows = self.backend.get_db().execute(
                        "SELECT message_ts FROM auto_model_responses WHERE chat_id = ?",
                        (request.chat_id,),
                    ).fetchall()
                    self.assertEqual([row["message_ts"] for row in rows], [TIMESTAMP])
                    self.assertTrue(self.backend.is_auto_model_response(
                        self.backend.get_db(), request.chat_id, TIMESTAMP,
                    ))

    def test_missing_assistant_response_is_error_and_never_retried(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        handle.send_and_wait.side_effect = None
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle
        events = self.stream_result(request)
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(
            events[-1]["error"]["$bureau_message"],
            "provider.copilot.error.noResponse",
        )
        handle.send_and_wait.assert_awaited_once()
        self.popen.assert_not_called()

    def test_busy_session_error_keeps_localization_marker(self):
        request = self.request()
        self.manager.connection.active.add(request.chat_id)
        try:
            events = self.stream_result(request)
        finally:
            self.manager.connection.active.discard(request.chat_id)
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(
            events[-1]["error"]["$bureau_message"],
            "provider.copilot.error.sessionBusy",
        )
        self.client.create_session.assert_not_called()

    def test_invalid_sdk_question_preserves_localized_failure(self):
        from providers.copilot.interactions import SdkInteractionTurn

        request = self.request()
        turn = SdkInteractionTurn(self.manager, request, str(uuid.uuid4()))

        async def execute(*args, **kwargs):
            await turn.user_input({"question": "", "choices": []}, None)

        with patch.object(self.manager, "execute", side_effect=execute):
            events = self.stream_result(request)
        self.assertEqual(events[-1]["error"]["$bureau_message"],
                         "provider.copilot.interaction.invalidQuestion")
        self.assertEqual(turn.failure.message, events[-1]["error"])

    def test_async_idempotence_runner_snapshot_and_other_tab_recovery(self):
        self.release.clear()
        job_id, chat_id = self.start_job()
        self.assertTrue(self.entered.wait(2))
        other = self.authenticated_browser()
        duplicate = other.post("/api/chat/stream", data={
            "async": "true", "request_id": job_id, "message": "non reinviare",
        })
        self.assertEqual(duplicate.status_code, 202)
        self.assertEqual(duplicate.json(), {"job_id": job_id, "chat_id": chat_id})
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT runner, status FROM chat_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            self.assertEqual((row["runner"], row["status"]), ("sdk", "running"))
        busy = other.post("/api/chat/stream", data={
            "async": "true", "request_id": str(uuid.uuid4()),
            "chat_id": chat_id, "message": "secondo",
        })
        self.assertEqual(busy.status_code, 409)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            progress = other.get(f"/api/chat/jobs/{job_id}").json()["progress"]
            if progress["content"]:
                break
            time.sleep(0.01)
        self.assertEqual(progress["content"], "Parziale")
        self.assertEqual(progress["tools"][0]["data"]["toolName"], "read")
        self.assertEqual(
            self.browser.put("/api/language", json={"language": "it"}).status_code,
            200,
        )
        self.assertEqual(other.get("/api/locales").json()["language"], "it")
        self.assertEqual(other.get(f"/api/chat/jobs/{job_id}").json()["status"], "running")
        self.release.set()
        result = self.wait_job(job_id, other)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["result"]["reply"], "Risposta")
        duplicate = other.post("/api/chat/stream", data={
            "async": "true", "request_id": job_id, "message": "ancora",
        })
        self.assertEqual(duplicate.status_code, 202)
        self.assertEqual(other.get(f"/api/chat/jobs/{job_id}").json(), result)
        self.sessions[chat_id].send.assert_awaited_once()
        self.client.create_session.assert_awaited_once()

    def test_reasoning_progress_is_available_until_native_history_is_loaded(self):
        self.release.clear()
        job_id, chat_id = self.start_job()
        self.assertTrue(self.entered.wait(2))
        callback = self.sessions[chat_id].on.call_args.args[0]
        callback(sdk_event("assistant.reasoning_delta", {
            "reasoningId": "reason-1", "deltaContent": "Analizzo il file allegato",
        }))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            progress = self.browser.get(f"/api/chat/jobs/{job_id}").json()["progress"]
            if progress.get("thoughts"):
                break
            time.sleep(0.01)
        self.assertEqual(progress["thoughts"], [{
            "id": "reason-1", "content": "Analizzo il file allegato",
        }])
        callback(sdk_event("assistant.reasoning", {
            "reasoningId": "reason-1", "content": "Ho finito l'analisi dell'allegato.",
        }))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            progress = self.browser.get(f"/api/chat/jobs/{job_id}").json()["progress"]
            if progress["thoughts"][0]["content"].startswith("Ho finito"):
                break
            time.sleep(0.01)
        self.assertEqual(progress["thoughts"], [{
            "id": "reason-1", "content": "Ho finito l'analisi dell'allegato.",
        }])
        self.release.set()
        self.assertEqual(self.wait_job(job_id)["status"], "done")

    def test_async_distinct_chats_overlap_with_one_runtime_startup(self):
        self.release.clear()
        # Qui si esercita il vero get_client, non il mock usato negli altri test.
        self.use_real_connection_client()
        started = threading.Event()

        async def start():
            started.set()
            await asyncio.sleep(0.05)

        self.client.start.side_effect = start
        with patch("copilot.CopilotClient", return_value=self.client) as constructor:
            first_id, first_chat = self.start_job()
            second_id, second_chat = self.start_job(browser=self.authenticated_browser())
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and len(self.sessions) < 2:
                time.sleep(0.01)
            try:
                self.assertTrue(started.is_set())
                self.assertNotEqual(first_chat, second_chat)
                self.assertEqual(self.manager.active, {first_chat, second_chat})
                self.assertEqual(len(self.sessions), 2)
                constructor.assert_called_once()
                self.client.start.assert_awaited_once()
                self.client.get_status.assert_awaited_once()
                loop, thread = self.manager.loop, self.manager.thread
            finally:
                self.release.set()
            self.assertEqual(self.wait_job(first_id)["status"], "done")
            self.assertEqual(self.wait_job(second_id)["status"], "done")
            third_id, third_chat = self.start_job(browser=self.authenticated_browser())
            self.assertEqual(self.wait_job(third_id)["status"], "done")
            self.assertIs(self.manager.loop, loop)
            self.assertIs(self.manager.thread, thread)
            self.client.start.assert_awaited_once()
        for handle in self.sessions.values():
            handle.send.assert_awaited_once()
            handle.disconnect.assert_awaited_once()
        self.assertEqual(self.client.create_session.await_count, 3)

    def test_shutdown_marks_async_job_error_and_releases_chat(self):
        self.release.clear()
        job_id, chat_id = self.start_job()
        self.assertTrue(self.entered.wait(2))
        self.manager.connection.client = self.client
        self.manager.close()
        result = self.wait_job(job_id, self.authenticated_browser())
        self.assertEqual(result["status"], "error")
        self.assertIn("interrupted", result["result"]["error"])
        handle = self.sessions[chat_id]
        handle.send.assert_awaited_once()
        handle.abort.assert_awaited_once()
        handle.disconnect.assert_awaited_once()
        self.client.stop.assert_awaited_once()
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.running_chat_job(chat_id))

    def test_plan_and_idempotent_approval_use_native_modes_and_same_session(self):
        async def create_plan(session_id, **options):
            handle = self.make_session(session_id)
            handle.rpc.mode.get.return_value = SessionMode.PLAN
            return handle

        self.client.create_session.side_effect = create_plan
        plan_id, chat_id = self.start_job(plan="true", permissions='["all"]')
        result = self.wait_job(plan_id)
        self.assertEqual(result["status"], "done")
        self.assertTrue(result["result"]["pending_plan"])
        plan_handle = self.sessions[chat_id]
        self.assertIn("Prepara solo un piano", plan_handle.send.await_args.args[0])
        blocked = self.browser.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": "non approvato",
        })
        self.assertEqual(blocked.status_code, 409)
        approval_id = str(uuid.uuid4())
        self.job_ids.append(approval_id)
        approval = {
            "async": True, "request_id": approval_id, "chat_id": chat_id,
        }
        response = self.browser.post("/api/chat/plan/approve", json=approval)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait_job(approval_id)["status"], "done")
        duplicate = self.authenticated_browser().post(
            "/api/chat/plan/approve", json=approval,
        )
        self.assertEqual(duplicate.status_code, 202)
        self.client.create_session.assert_awaited_once()
        self.client.resume_session.assert_awaited_once()
        self.assertEqual(self.client.resume_session.await_args.args, (chat_id,))
        plan_handle.send.assert_awaited_once()
        approved_handle = self.sessions[chat_id]
        approved_handle.send.assert_awaited_once()
        self.assertIn("Approvo il piano", approved_handle.send.await_args.args[0])
        self.assertEqual(approved_handle.rpc.mode.set.await_args.args[0].mode,
                         SessionMode.INTERACTIVE)
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.get_db().execute(
                "SELECT pending_plan FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()["pending_plan"])

    def test_incompatible_protocol_or_start_failure_never_sends_prompt(self):
        self.use_real_connection_client()
        cases = (
            ("protocollo", "1.0.102", 3),
            ("avvio", "1.0.102", 4),
        )
        for failure, runtime, protocol in cases:
            with self.subTest(failure=failure):
                self.client.start.reset_mock(side_effect=True)
                self.client.stop.reset_mock()
                self.client.get_status.return_value = SimpleNamespace(
                    version=runtime, protocol_version=protocol,
                )
                if failure == "avvio":
                    self.client.start.side_effect = RuntimeError("avvio fallito")
                with patch("copilot.CopilotClient", return_value=self.client):
                    events = self.stream_result()
                self.assertEqual(events[-1]["type"], "error")
                self.assertIsNone(self.manager.client)
                self.client.create_session.assert_not_awaited()
                self.client.resume_session.assert_not_awaited()
                self.assertFalse(self.manager.active)
                self.client.start.assert_awaited_once()
                self.client.stop.assert_awaited_once()
        self.popen.assert_not_called()

    def test_chat_args_preserves_settings_and_filters_mcp_for_ask_and_plan(self):
        attachment = Path(self.home.name) / "input.png"
        servers = [
            {"name": "locale", "config_json": json.dumps({
                "command": "/usr/bin/tool", "args": ["--read"],
                "env": {"FLAG": "yes"},
            })},
            {"name": "remoto", "config_json": json.dumps({
                "type": "http", "url": "https://example.invalid/mcp",
                "headers": {"X-Test": "valore"}, "tools": ["read"],
            })},
        ]
        for permissions, plan in (([], False), (["write"], False), (["all"], True)):
            with self.subTest(permissions=permissions, plan=plan):
                request = self.backend.chat_args(
                    "chat", False, "gpt-test", permissions, [attachment],
                    ["url(example.com)"], servers, plan,
                    working_directory=str(ROOT),
                )
                self.assertIsInstance(request, self.backend.SdkChatRequest)
                self.assertFalse(request.is_new)
                self.assertEqual(request.model, "gpt-test")
                self.assertEqual(request.working_directory, str(ROOT))
                self.assertEqual(request.attachments, (attachment,))
                self.assertEqual(request.tools, ("url(example.com)",))
                self.assertEqual(request.servers, {
                    "locale": {
                        "type": "local", "tools": ["*"],
                        "command": "/usr/bin/tool", "args": ["--read"],
                        "env": {"FLAG": "yes"},
                    },
                    "remoto": json.loads(servers[1]["config_json"]),
                } if permissions and not plan else {})

    def test_api_settings_and_attachments_reach_sdk_once_then_are_cleaned(self):
        image = b"\x89PNG\r\n\x1a\n" + b"immagine"
        job_id, chat_id = self.start_job(
            model="gpt-test", permissions='["all"]',
            tool_permissions='["url(example.com)"]',
            files=[("files", ("foto.png", image)), ("files", ("nota.txt", b"testo allegato"))],
        )
        result = self.wait_job(job_id)
        self.assertEqual(result["status"], "done")
        options = self.client.create_session.await_args.kwargs
        self.assertEqual(options["model"], "gpt-test")
        self.assertEqual(options["working_directory"], str(ROOT))
        self.assertTrue(options["filesystem"]["track_file_changes"])
        handle = self.sessions[chat_id]
        handle.send.assert_awaited_once()
        args, kwargs = handle.send.await_args
        self.assertIn("testo allegato", args[0])
        self.assertEqual(len(kwargs["attachments"]), 1)
        self.assertEqual(kwargs["attachments"][0]["type"], "file")
        self.assertFalse(Path(kwargs["attachments"][0]["path"]).exists())
        self.assertFalse(list(self.backend.UPLOAD_DIR.glob("*")))
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT permissions, tool_permissions FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
            self.assertEqual(json.loads(row["permissions"]), ["all"])
            self.assertEqual(json.loads(row["tool_permissions"]), ["url(example.com)"])

    def test_abort_failure_blocks_next_turn_without_cli_fallback(self):
        request = self.request()
        handle = self.make_session(request.chat_id)
        handle.send_and_wait.side_effect = RuntimeError("invio fallito")
        handle.abort.side_effect = RuntimeError("abort fallito")
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle
        result = self.stream_result(request)[-1]
        self.assertEqual(result["type"], "error")
        self.assertIsNotNone(self.manager.failure)
        with self.assertRaisesRegex(RuntimeError, "provider.copilot.error.unreconciled"):
            list(self.manager.stream(self.request(), "non riprovare"))
        handle.send_and_wait.assert_awaited_once()
        self.popen.assert_not_called()

    def test_job_authentication_and_request_id_validation_do_not_start_sdk(self):
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.post("/api/chat/stream", data={
            "message": "ciao",
        }).status_code, 401)
        self.assertEqual(anonymous.get(f"/api/chat/jobs/{uuid.uuid4()}").status_code, 401)
        self.assertEqual(self.browser.get(
            f"/api/chat/jobs/{uuid.uuid4()}"
        ).status_code, 404)
        for job_id in (None, "", "id-non-valido"):
            with self.subTest(job_id=job_id):
                data = {"async": "true", "message": "ciao"}
                if job_id is not None:
                    data["request_id"] = job_id
                self.assertEqual(self.browser.post(
                    "/api/chat/stream", data=data,
                ).status_code, 400)
        self.assertIsNone(self.manager.loop)
        self.get_client.assert_not_awaited()

    def test_api_rejects_invalid_settings_before_any_sdk_start(self):
        invalid = (
            {"permissions": '["url"]'},
            {"permissions": "non-json"},
            {"tool_permissions": '["shell(;rm)"]'},
            {"mcp_servers": '["inesistente"]'},
            {"model": "modello non valido"},
            {"fleet": "false"},
        )
        for extra in invalid:
            with self.subTest(extra=extra):
                response = self.authenticated_browser().post(
                    "/api/chat/stream", data={"message": "ciao", **extra},
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        self.assertIsNone(self.manager.loop)
        self.get_client.assert_not_awaited()
        self.client.create_session.assert_not_awaited()

    def test_sdk_is_the_only_runner_and_settings_route_is_removed(self):
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO app_settings VALUES ('copilot_runner', 'cli')")
            db.commit()
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.get_db().execute(
                "SELECT name FROM sqlite_master WHERE name = 'app_settings'"
            ).fetchone())
        self.assertEqual(self.browser.get("/api/copilot/settings").status_code, 404)
        with patch.dict(os.environ, {"COPILOT_RUNNER": "cli"}):
            job_id, _ = self.start_job()
            self.assertEqual(self.wait_job(job_id)["status"], "done")
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT runner FROM chat_jobs WHERE id = ?", (job_id,),
            ).fetchone()["runner"], "sdk")
        self.client.create_session.assert_awaited_once()
        self.popen.assert_not_called()

    def test_settings_status_reports_both_sdks_and_active_commit(self):
        versions = {
            "microsoft-copilot-sdk": "2.0.1",
            "claude-agent-sdk": "0.2.182",
        }
        with (
            patch.object(self.backend, "package_version",
                         side_effect=versions.get),
            patch.object(self.backend, "sdk_status",
                         return_value=("1.0.105", None)),
            patch.object(self.backend, "claude_status",
                         return_value=("0.2.182", None)),
            patch.object(self.backend, "claude_auth_status",
                         return_value=({"loggedIn": True, "authMethod": "claude.ai",
                                        "apiProvider": "first-party"}, None)),
        ):
            response = self.browser.get("/api/claude/settings")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["copilot_sdk_version"], "2.0.1")
        self.assertEqual(response.json()["copilot_runtime_version"], "1.0.105")
        self.assertTrue(response.json()["copilot_available"])
        self.assertEqual(response.json()["sdk_version"], "0.2.182")
        self.assertTrue(response.json()["sdk_available"])
        self.assertNotIn("copilot_required_version", response.json())
        self.assertNotIn("required_version", response.json())
        self.assertEqual(response.json()["revision"], self.backend.SERVICE_REVISION)
        self.assertEqual(response.json()["revision_date"], self.backend.SERVICE_REVISION_DATE)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_settings_status_reports_missing_sdk_versions_and_errors(self):
        with (
            patch.object(self.backend, "package_version", return_value=None),
            patch.object(self.backend, "sdk_status",
                         return_value=(None, "Copilot SDK non installato")),
            patch.object(self.backend, "claude_status",
                         return_value=(None, "Claude SDK non installato")),
        ):
            response = self.browser.get("/api/claude/settings")
        self.assertFalse(response.json()["copilot_available"])
        self.assertEqual(response.json()["copilot_error"], "Copilot SDK non installato")
        self.assertFalse(response.json()["sdk_available"])
        self.assertEqual(response.json()["sdk_error"], "Claude SDK non installato")

    def test_commit_subject_uses_temporary_sdk_session_without_tools(self):
        handle = self.make_session("commit-temporaneo")
        handle.send_and_wait = AsyncMock(return_value=sdk_event(
            "assistant.message", {"messageId": "commit-1", "content": "Aggiorna il file"},
        ))
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle
        self.client.delete_session = AsyncMock()
        result = self.backend.PROVIDER_REGISTRY.module("copilot").prompt("diff staged")
        self.assertEqual(result, "Aggiorna il file")
        options = self.client.create_session.await_args.kwargs
        self.assertEqual(options["model"], "auto")
        self.assertFalse(Path(options["working_directory"]).exists())
        self.assertEqual(options["tools"]["available_tools"], [])
        self.assertEqual(options["mcp"]["disabled_servers"], ["github-mcp-server", "githubiq"])
        handle.send_and_wait.assert_awaited_once_with("diff staged", timeout=90)
        handle.abort.assert_not_awaited()
        handle.disconnect.assert_awaited_once()
        self.client.delete_session.assert_awaited_once_with("commit-temporaneo")
        self.popen.assert_not_called()

    def test_commit_subject_errors_cleanup_and_never_retry(self):
        self.client.create_session.side_effect = None
        self.client.delete_session = AsyncMock()
        for error in (
            TimeoutError("tempo scaduto"), RuntimeError("Copilot offline"),
            Exception("Session error: quota esaurita"), None,
        ):
            with self.subTest(error=error):
                handle = self.make_session("commit-fallito")
                handle.send_and_wait = AsyncMock(side_effect=error, return_value=None)
                self.client.create_session.return_value = handle
                self.client.delete_session.reset_mock()
                with self.assertRaises((TimeoutError, RuntimeError)):
                    self.backend.PROVIDER_REGISTRY.module("copilot").prompt("diff")
                handle.send_and_wait.assert_awaited_once()
                if error:
                    handle.abort.assert_awaited_once()
                else:
                    handle.abort.assert_not_awaited()
                handle.disconnect.assert_awaited_once()
                self.client.delete_session.assert_awaited_once_with("commit-fallito")
        self.popen.assert_not_called()

    def test_sdk_readiness_rejects_missing_packages_but_accepts_cli_updates(self):
        with patch.object(self.backend, "version",
                          side_effect=self.backend.PackageNotFoundError):
            self.assertEqual(
                self.backend.sdk_availability_error()["$bureau_message"],
                "provider.copilot.status.sdkMissing",
            )
        with (
            patch.object(self.backend, "version", return_value="99.0.0"),
            patch.object(self.backend, "copilot_cli_version", return_value="1.0.101"),
        ):
            self.assertIsNone(self.backend.sdk_availability_error())
        for cli in ("1.0.101", "1.0.1011", "1.0.102", "2.3.0"):
            with self.subTest(cli=cli), patch.object(
                self.backend.subprocess, "run", return_value=SimpleNamespace(
                    returncode=0, stdout=f"GitHub Copilot CLI {cli}.\n"
                )
            ):
                self.assertEqual(self.backend.copilot_cli_version(), cli)
                self.assertIsNone(self.backend.sdk_availability_error())
        with patch.object(self.backend.subprocess, "run", return_value=SimpleNamespace(
                returncode=1, stdout="")):
            self.assertIsNone(self.backend.copilot_cli_version())
            self.assertEqual(
                self.backend.sdk_availability_error()["$bureau_message"],
                "provider.copilot.status.versionUnavailable",
            )

    def test_claude_status_accepts_non_pinned_sdk_version(self):
        with patch.object(self.backend, "version", return_value="99.0.0"):
            self.assertEqual(
                self.backend.claude_status(),
                ("99.0.0", self.backend.claude_manager.failure),
            )

    def test_runtime_readiness_requires_protocol_not_exact_cli_version(self):
        self.use_real_connection_client()
        self.client.get_status.return_value = SimpleNamespace(
            version="1.0.102", protocol_version=4,
        )
        with patch("copilot.CopilotClient", return_value=self.client), \
                patch.object(self.backend, "version", return_value="99.0.0"):
            events = self.stream_result()
        self.assertEqual(events[-1]["type"], "done")

    def test_sdk_model_catalog_uses_sdk_and_preserves_auto_contract(self):
        self.client.list_models = AsyncMock(return_value=[
            SimpleNamespace(id="gpt-test", name="GPT Test",
                            supported_reasoning_efforts=["low", "high"],
                            default_reasoning_effort="medium"),
            SimpleNamespace(id="claude-test", name="Claude Test",
                            supported_reasoning_efforts=None,
                            default_reasoning_effort=None),
            SimpleNamespace(id="gpt-test"),
            SimpleNamespace(id="not valid"),
            SimpleNamespace(id=None),
        ])
        with patch.object(self.backend, "sdk_availability_error", return_value=None), \
             patch.object(self.backend.subprocess, "run") as cli:
            response = self.browser.post(
                "/api/command", json={"command": "/model"},
            )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["models"], ["auto", "gpt-test", "claude-test"])
        self.assertTrue(response.json()["reasoning_available"])
        self.assertEqual(response.json()["model_options"]["gpt-test"], {
            "name": "GPT Test", "supported_reasoning_efforts": ["low", "high"],
            "default_reasoning_effort": "medium",
        })
        self.client.list_models.assert_awaited_once()
        cli.assert_not_called()

    def test_sdk_model_catalog_errors_are_explicit_without_cli_fallback(self):
        self.client.list_models = AsyncMock(side_effect=RuntimeError("catalogo non disponibile"))
        with patch.object(self.backend, "sdk_availability_error", return_value=None), \
             patch.object(self.backend.subprocess, "run") as cli:
            response = self.browser.post(
                "/api/command", json={"command": "/model"},
            )
        self.assertEqual(response.status_code, 503, response.json())
        self.assertIn("error", response.json())
        cli.assert_not_called()


class CopilotProviderTests(SdkRunnerTestCase):
    def test_composer_command_catalog_discovers_only_usable_commands_in_the_pending_project(self):
        project = Path(self.home.name) / "project"
        project.mkdir()
        chat = self.browser.post("/api/new-chat", json={"cwd": str(project)})
        self.assertEqual(chat.status_code, 200, chat.text)
        chat_id = chat.json()["chat_id"]
        self.client.rpc.commands.list.return_value = SimpleNamespace(commands=[
            SlashCommandInfo(False, "Session usage", SlashCommandKind.BUILTIN, "usage"),
            SlashCommandInfo(False, "Enable permissions", SlashCommandKind.BUILTIN,
                             "allow-all", aliases=["all"]),
            SlashCommandInfo(False, "Research a topic", SlashCommandKind.BUILTIN, "research"),
            SlashCommandInfo(False, "Create a plan", SlashCommandKind.BUILTIN, "plan"),
        ])
        self.client.rpc.skills.discover.return_value = SimpleNamespace(skills=[
            SimpleNamespace(command_name=name, description="Project skill", enabled=enabled,
                            user_invocable=invocable)
            for name, enabled, invocable in (
                ("example:check", True, True), ("hidden", True, False),
                ("disabled", False, True), ("all", True, True), ("git", True, True),
            )
        ])
        response = self.browser.get(
            "/api/composer-commands", params={"provider": "copilot", "chat_id": chat_id},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["commands"], [
            {"name": "/plan", "description": "Create a plan"},
            {"name": "/research", "description": "Research a topic"},
            {"name": "/usage", "description": "Session usage"},
            {"name": "/example:check", "description": "Project skill", "skill": True},
        ])
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(self.client.rpc.skills.discover.await_args.args[0].project_paths, [str(project)])
        self.client.create_session.assert_not_awaited()

    def test_composer_command_catalog_reports_rpc_failure(self):
        from copilot import JsonRpcError

        self.browser.put("/api/language", json={"language": "en"})
        self.client.rpc.commands.list.side_effect = JsonRpcError(-32601, "Method not found")
        with self.assertLogs(self.backend.LOGGER, level="ERROR"):
            response = self.browser.get("/api/composer-commands", params={"provider": "copilot"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "Unable to load the provider commands")

    def test_composer_command_catalog_authenticates_and_validates_the_chat(self):
        url = "/api/composer-commands"
        self.assertEqual(isolated_env.test_client(self.backend).get(url).status_code, 401)
        bad_chat = self.browser.get(url, params={"provider": "copilot", "chat_id": "../other"})
        self.assertEqual(bad_chat.status_code, 400)
        missing_chat = self.browser.get(url, params={
            "provider": "copilot", "chat_id": str(uuid.uuid4()),
        })
        self.assertEqual(missing_chat.status_code, 404)
        self.client.rpc.skills.discover.assert_not_awaited()

    def test_composer_command_outputs_text_without_sending_a_model_prompt(self):
        original_create = self.client.create_session.side_effect

        async def create_session(*args, **kwargs):
            handle = await original_create(*args, **kwargs)
            handle.rpc.commands.invoke.return_value = SlashCommandTextResult(
                "\x1b[32mSession usage\x1b[0m",
            )
            return handle

        self.client.create_session.side_effect = create_session
        job_id, chat_id = self.start_job(message="/usage")
        job = self.wait_job(job_id)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["reply"], "Session usage")
        self.assertIs(job["result"]["native_command"], True)
        handle = self.sessions[chat_id]
        self.assertEqual(handle.rpc.commands.invoke.await_args.args[0].name, "usage")
        handle.send.assert_not_awaited()

    def test_composer_command_uses_native_prompt_and_keeps_chat_permissions(self):
        original_create = self.client.create_session.side_effect

        async def create_session(*args, **kwargs):
            handle = await original_create(*args, **kwargs)
            handle.rpc.commands.invoke.return_value = SlashCommandAgentPromptResult(
                display_prompt="/review tests", prompt="Review tests for regressions.",
            )
            return handle

        self.client.create_session.side_effect = create_session
        job_id, chat_id = self.start_job(message="/review tests", mode="ask", permissions="[]")
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        handle = self.sessions[chat_id]
        command = handle.rpc.commands.invoke.await_args.args[0]
        self.assertEqual((command.name, command.input), ("review", "tests"))
        self.assertEqual(handle.send.await_args.args, ("Review tests for regressions.",))
        self.assertEqual(handle.send.await_args.kwargs["display_prompt"], "/review tests")
        self.assertFalse(handle.rpc.permissions.configure.await_args.args[0]
                         .approve_all_tool_permission_requests)

    def test_composer_command_rejects_an_attachment_instead_of_ignoring_it(self):
        response = self.browser.post(
            "/api/chat/stream", data={"message": "/usage"},
            files={"files": ("notes.txt", b"test data", "text/plain")},
        )
        self.assertEqual(response.status_code, 400, response.text)
        self.client.create_session.assert_not_awaited()

    def test_composer_command_plan_uses_read_only_turn_without_changing_saved_mode(self):
        original_create = self.client.create_session.side_effect

        async def create_session(*args, **kwargs):
            handle = await original_create(*args, **kwargs)
            handle.rpc.mode.get.return_value = SessionMode.PLAN
            handle.rpc.commands.invoke.return_value = SlashCommandAgentPromptResult(
                display_prompt="/plan outline changes", prompt="Plan the changes.",
                mode=SessionMode.PLAN,
            )
            return handle

        self.client.create_session.side_effect = create_session
        job_id, chat_id = self.start_job(message="/plan outline changes", mode="agent", permissions='["all"]')
        job = self.wait_job(job_id)
        self.assertEqual(job["status"], "done")
        self.assertTrue(job["result"]["pending_plan"])
        handle = self.sessions[chat_id]
        self.assertEqual(handle.send.await_args.kwargs["agent_mode"], "plan")
        permissions = handle.rpc.permissions.configure.await_args.args[0]
        self.assertFalse(permissions.approve_all_tool_permission_requests)
        self.assertEqual({rule.kind for rule in permissions.rules.denied}, {"shell", "write", "url"})
        self.assertEqual(self.browser.get(f"/api/chats/{chat_id}").headers["X-Bureau-Mode"], "agent")

    def test_composer_command_routes_skills_only_when_advertised_by_the_current_session(self):
        original_create = self.client.create_session.side_effect

        async def create_session(*args, **kwargs):
            handle = await original_create(*args, **kwargs)
            handle.rpc.commands.list.return_value = SimpleNamespace(commands=[
                SlashCommandInfo(False, "Project skill", SlashCommandKind.SKILL, "project-check"),
            ])
            handle.rpc.commands.invoke.return_value = SlashCommandAgentPromptResult(
                display_prompt="/project-check docs", prompt="Run a project check on docs.",
            )
            return handle

        self.client.create_session.side_effect = create_session
        job_id, chat_id = self.start_job(message="/project-check docs", native_skill="true")
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        handle = self.sessions[chat_id]
        invoke = handle.rpc.commands.invoke.await_args.args[0]
        self.assertEqual((invoke.name, invoke.input), ("project-check", "docs"))
        self.assertEqual(handle.send.await_args.args, ("Run a project check on docs.",))

        job_id, chat_id = self.start_job(message="/removed-skill", native_skill="true")
        self.assertEqual(self.wait_job(job_id)["status"], "error")
        self.sessions[chat_id].rpc.commands.invoke.assert_not_awaited()
        self.sessions[chat_id].send.assert_not_awaited()

    def test_composer_command_cannot_mutate_settings_through_a_subcommand(self):
        for message in ("/session rename new title", "/skills remove a-skill", "/chronicle reindex"):
            with self.subTest(message=message):
                response = self.browser.post("/api/chat/stream", data={"message": message})
                self.assertEqual(response.status_code, 400, response.text)
        self.client.create_session.assert_not_awaited()

    def test_legacy_cli_alias_uses_modular_runtime_and_preserves_queue(self):
        self.use_real_connection_client()
        self.client.list_sessions = AsyncMock(side_effect=lambda: [
            SimpleNamespace(session_id=chat_id, is_remote=False) for chat_id in self.sessions
        ])
        self.release.clear()
        with patch("copilot.CopilotClient", return_value=self.client) as construct, \
                patch.object(self.manager, "execute", wraps=self.manager.execute) as modular:
            response = self.browser.post("/api/chat/stream", data={
                "provider": "cli", "message": "ciao", "async": "true",
                "request_id": str(uuid.uuid4()),
            })
            self.assertEqual(response.status_code, 202, response.text)
            job_id, chat_id = response.json()["job_id"], response.json()["chat_id"]
            item_id = str(uuid.uuid4())
            queued = self.browser.post(
                f"/api/chats/{chat_id}/queue",
                json={"request_id": item_id, "text": "Messaggio accodato"},
                headers={"X-Bureau-Request": "1"},
            )
            self.assertEqual(queued.status_code, 202, queued.text)
            self.release.set()
            self.assertEqual(self.wait_job(job_id)["status"], "done")
            self.assertEqual(self.wait_job(item_id, queued=True)["status"], "done")
            self.job_ids.append(item_id)
            self.assertEqual([call.args[0].chat_id for call in modular.await_args_list],
                             [chat_id, chat_id])
            self.assertEqual(modular.await_args.args[0].delivery_mode, "enqueue")
            chats = self.browser.get("/api/chats")
            self.assertEqual(chats.status_code, 200, chats.text)
            self.assertIn((chat_id, "copilot"),
                          [(chat["id"], chat["provider"]) for chat in chats.json()])
            construct.assert_called_once()
            self.client.start.assert_awaited_once()
            self.manager.close()
            self.client.stop.assert_awaited_once()

    def test_direct_stream_starts_modular_chat_without_reassigning_current_chat(self):
        existing_id = self.browser.post("/api/new-chat").json()["chat_id"]
        with patch.object(self.manager, "execute", wraps=self.manager.execute) as modular:
            response = self.browser.post("/api/chat/stream", data={
                "provider": "copilot", "message": "ciao", "mode": "ask",
            })
            self.assertEqual(response.status_code, 200)
            events = [json.loads(line.removeprefix("data: "))
                      for line in response.text.splitlines()
                      if line.startswith("data: ")]
            self.assertEqual(events[-1]["type"], "done", events)
            modular_id = events[-1]["chat_id"]
            self.assertNotEqual(modular_id, existing_id)
            self.assertEqual(modular.await_count, 1)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.assertEqual(self.backend.chat_provider(db, existing_id), "copilot")
            self.assertEqual(self.backend.chat_provider(db, modular_id), "copilot")

    def test_abort_of_modular_job_uses_modular_handler(self):
        self.release.clear()
        job_id, chat_id = self.start_job(provider="copilot")
        self.assertTrue(self.entered.wait(2))
        with patch.object(self.manager, "abort_turn", wraps=self.manager.abort_turn) as modular:
            response = self.browser.post(
                f"/api/chat/jobs/{job_id}/abort", json={},
                headers={"X-Bureau-Request": "1"},
            )
            self.assertEqual(response.status_code, 202, response.text)
            self.assertEqual(self.wait_job(job_id)["status"], "cancelled")
            modular.assert_awaited_once_with(job_id)
        self.sessions[chat_id].abort.assert_awaited_once()

    def test_abort_reports_localized_runtime_error_without_retry(self):
        from bureau.core.service_result import LocalizedRuntimeError

        self.browser.put("/api/language", json={"language": "en"})
        self.release.clear()
        job_id, _ = self.start_job(provider="copilot")
        self.assertTrue(self.entered.wait(2))
        with patch.object(
            self.manager, "abort_turn",
            side_effect=LocalizedRuntimeError("provider.copilot.error.turnFinished"),
        ) as abort:
            response = self.browser.post(f"/api/chat/jobs/{job_id}/abort", json={})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "Turn has already finished")
        self.assertEqual(response.json()["abort_state"], "uncertain")
        abort.assert_awaited_once()
        self.release.set()


class SdkAutoTierTests(SdkRunnerTestCase):
    def tier_catalog(self):
        from copilot.rpc import SessionModelList
        promo = {"billing": {"promo": {"discountPercent": 30}}}
        return SessionModelList.from_dict({"list": [], "auto": {
            "defaultTier": "balance",
            "tiers": [
                {"id": "balance", "displayName": "Standard", "description": "Bilanciato",
                 "type": "auto", "status": {"enabled": True, "pickerVisible": True}, **promo},
                {"id": "hydrafusion", "displayName": "High", "description": "Fusion",
                 "type": "fusion", "status": {"enabled": True}, **promo},
                {"id": "hydrafusion-max", "displayName": "Max", "description": "Max",
                 "type": "fusion", "status": {
                     "enabled": False, "message": "Non disponibile",
                     "reason": "model_pool_not_eligible",
                 }},
                {"id": "fast", "displayName": "Fast", "description": "Nascosto",
                 "type": "auto", "status": {"enabled": True, "pickerVisible": False}},
            ],
        }})

    def catalog_session(self, catalog):
        handle = self.make_session("catalogo")
        handle.rpc.model.list.return_value = catalog
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle
        self.client.delete_session = AsyncMock()
        self.patches.enter_context(patch.object(
            self.backend, "sdk_availability_error", return_value=None
        ))
        return handle

    def test_explicit_model_passes_reasoning_effort_to_sdk(self):
        request = self.request(model="gpt-test", reasoning_effort="high")
        self.execute(request)
        self.assertEqual(
            self.client.create_session.await_args.kwargs["inference"]["reasoning_effort"], "high"
        )
        self.sessions[request.chat_id].rpc.model.get_current.assert_not_awaited()

    def test_fusion_model_does_not_receive_manual_reasoning_effort(self):
        request = self.request(auto_tier="hydrafusion", reasoning_effort="high")
        self.execute(request)
        self.assertNotIn("reasoning_effort", self.client.create_session.await_args.kwargs["inference"])

    def test_auto_resume_clears_runtime_effort_before_switching_tier(self):
        request = self.request(is_new=False, auto_tier="hydrafusion")
        handle = self.make_session(request.chat_id)
        handle.rpc.model.get_current.return_value = SimpleNamespace(reasoning_effort="medium")
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        order = Mock()
        order.attach_mock(handle._client.request, "clear")
        order.attach_mock(handle.set_auto_tier, "tier")
        self.execute(request)
        self.assertEqual(order.mock_calls[:2], [
            unittest.mock.call.clear("session.model.switchTo", {
                "sessionId": request.chat_id, "modelId": "auto", "reasoningEffort": None,
            }),
            unittest.mock.call.tier("hydrafusion"),
        ])

    def test_auto_resume_clear_failure_stops_before_prompt(self):
        request = self.request(is_new=False, auto_tier="hydrafusion")
        handle = self.make_session(request.chat_id)
        handle.rpc.model.get_current.return_value = SimpleNamespace(reasoning_effort="medium")
        handle._client.request.side_effect = RuntimeError("reset fallito")
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        with self.assertRaisesRegex(RuntimeError, "reset fallito"):
            self.execute(request)
        handle.set_auto_tier.assert_not_awaited()
        handle.send_and_wait.assert_not_awaited()
        handle.disconnect.assert_awaited_once()

    def test_auto_without_explicit_tier_also_clears_runtime_effort(self):
        request = self.request(is_new=False)
        handle = self.make_session(request.chat_id)
        handle.rpc.model.get_current.return_value = SimpleNamespace(reasoning_effort="high")
        self.client.resume_session.side_effect = None
        self.client.resume_session.return_value = handle
        self.execute(request)
        handle._client.request.assert_awaited_once_with("session.model.switchTo", {
            "sessionId": request.chat_id, "modelId": "auto", "reasoningEffort": None,
        })
        handle.set_auto_tier.assert_not_awaited()

    def test_auto_without_effort_does_not_reset_model(self):
        request = self.request(auto_tier="hydrafusion")
        self.execute(request)
        self.sessions[request.chat_id]._client.request.assert_not_awaited()

    def test_reasoning_effort_route_checks_model_capabilities(self):
        self.client.list_models = AsyncMock(return_value=[SimpleNamespace(
            id="gpt-test", supported_reasoning_efforts=["low", "high"],
        )])
        chat_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            self.backend.get_db().execute(
                "INSERT INTO chats (id, title, created_at, provider, model) "
                "VALUES (?, 'Reasoning', ?, 'cli', 'gpt-test')",
                (chat_id, TIMESTAMP),
            )
            self.backend.get_db().commit()
        url = f"/api/chats/{chat_id}/reasoning-effort"
        response = self.browser.put(url, json={"reasoning_effort": "high"})
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["reasoning_effort"], "high")
        invalid = self.browser.put(url, json={"reasoning_effort": "max"})
        self.assertEqual(invalid.status_code, 400)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET model = 'auto' WHERE id = ?", (chat_id,))
            db.commit()
        reset = self.browser.put(url, json={"reasoning_effort": None})
        self.assertEqual(reset.status_code, 200, reset.json())
        self.assertIsNone(reset.json()["reasoning_effort"])

    def test_stream_validates_and_persists_reasoning_effort(self):
        self.client.list_models = AsyncMock(return_value=[SimpleNamespace(
            id="gpt-test", supported_reasoning_efforts=["low", "high"],
        )])
        invalid = self.browser.post("/api/chat/stream", data={
            "message": "ciao", "async": "true", "request_id": str(uuid.uuid4()),
            "model": "gpt-test", "reasoning_effort": "xhigh",
        })
        self.assertEqual(invalid.status_code, 400)
        job_id, chat_id = self.start_job(model="gpt-test", reasoning_effort="high")
        self.assertEqual(self.wait_job(job_id)["status"], "done")
        self.assertEqual(self.client.create_session.await_args.kwargs["inference"]["reasoning_effort"], "high")
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT reasoning_effort FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()["reasoning_effort"], "high")

    def test_tier_sets_flags_and_requests_switch(self):
        request = self.request(auto_tier="hydrafusion")
        self.execute(request)
        _, options = self.client.create_session.await_args
        self.assertEqual(options["experiments"]["flags"], self.backend.COPILOT_AUTO_TIER_FLAGS)
        self.sessions[request.chat_id].set_auto_tier.assert_awaited_once_with("hydrafusion")

    def test_default_after_tier_resets_switch(self):
        request = self.request(auto_tier="")
        self.execute(request)
        _, options = self.client.create_session.await_args
        self.assertIn("experiments", options)
        self.sessions[request.chat_id].set_auto_tier.assert_awaited_once_with(None)

    def test_never_tiered_or_explicit_model_keeps_legacy_options(self):
        for request in (self.request(), self.request(model="gpt-test", auto_tier="hydrafusion")):
            self.execute(request)
            _, options = self.client.create_session.await_args
            self.assertNotIn("experiments", options)
            self.sessions[request.chat_id].set_auto_tier.assert_not_awaited()

    def test_switch_failure_is_explicit(self):
        request = self.request(auto_tier="hydrafusion")
        handle = self.make_session(request.chat_id)
        self.client.create_session.side_effect = None
        self.client.create_session.return_value = handle

        original_send = handle.send_and_wait.side_effect

        async def send(*args, **kwargs):
            handle.on.call_args.args[0](sdk_event("session.auto_tier_switch_failed", {
                "reason": "policy_rejected", "requestedAutoTier": "hydrafusion",
                "effectiveAutoTier": "balance",
            }))
            return await original_send(*args, **kwargs)

        handle.send_and_wait.side_effect = send
        events = self.stream_result(request)
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(events[-1]["error"]["$bureau_message"],
                         "provider.copilot.error.autoTierFailed")
        self.assertEqual(events[-1]["error"]["parameters"],
                         {"tier": "hydrafusion", "reason": "policy_rejected"})

    def test_catalog_route_filters_hidden_tiers_and_deletes_session(self):
        handle = self.catalog_session(self.tier_catalog())
        response = self.browser.get("/api/copilot/auto-tiers")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(response.json()["default_tier"], "balance")
        self.assertEqual(
            [(t["id"], t["name"], t["enabled"], t["discount_percent"])
             for t in response.json()["tiers"]],
            [("balance", "Standard", True, 30), ("hydrafusion", "High", True, 30),
             ("hydrafusion-max", "Max", False, None)],
        )
        _, options = self.client.create_session.await_args
        self.assertEqual(options["model"], "auto")
        self.assertEqual(options["tools"], {"available_tools": []})
        self.assertEqual(options["experiments"]["flags"], self.backend.COPILOT_AUTO_TIER_FLAGS)
        handle.disconnect.assert_awaited_once()
        self.client.delete_session.assert_awaited_once_with("catalogo")
        self.assertEqual(self.browser.get("/api/copilot/auto-tiers").status_code, 200)
        self.client.create_session.assert_awaited_once()

    def test_catalog_route_errors_are_explicit(self):
        from copilot.rpc import SessionModelList
        self.catalog_session(SessionModelList.from_dict({"list": []}))
        response = self.browser.get("/api/copilot/auto-tiers")
        self.assertEqual(response.status_code, 503)
        self.assertIn("internal flags", response.json()["error"])
        self.client.delete_session.assert_awaited_once_with("catalogo")

    def chat_tier(self, chat_id):
        with self.backend.DATABASE_SCOPE.open():
            return self.backend.get_db().execute(
                "SELECT auto_tier FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()["auto_tier"]

    def test_stream_validates_and_persists_tier(self):
        response = self.browser.post("/api/chat/stream", data={
            "message": "ciao", "async": "true", "auto_tier": "../x",
            "request_id": str(uuid.uuid4()),
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Invalid Auto tier")
        job_id, chat_id = self.start_job(auto_tier="")
        self.wait_job(job_id)
        self.assertIsNone(self.chat_tier(chat_id))
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT model FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()["model"], "auto")
        self.client.create_session.assert_awaited_once()
        self.assertNotIn("experiments", self.client.create_session.await_args.kwargs)
        job_id, _ = self.start_job(chat_id=chat_id, auto_tier="hydrafusion")
        self.wait_job(job_id)
        self.assertEqual(self.chat_tier(chat_id), "hydrafusion")
        self.sessions[chat_id].set_auto_tier.assert_awaited_once_with("hydrafusion")
        job_id, _ = self.start_job(chat_id=chat_id)
        self.wait_job(job_id)
        self.sessions[chat_id].set_auto_tier.assert_awaited_once_with("hydrafusion")
        job_id, _ = self.start_job(chat_id=chat_id, auto_tier="")
        self.wait_job(job_id)
        self.assertEqual(self.chat_tier(chat_id), "")
        self.sessions[chat_id].set_auto_tier.assert_awaited_once_with(None)

    def test_chat_tier_route_keeps_never_tiered_chats_legacy(self):
        job_id, chat_id = self.start_job()
        self.wait_job(job_id)
        url = f"/api/chats/{chat_id}/auto-tier"
        self.assertEqual(self.browser.put(url, json={"auto_tier": ""}).status_code, 200)
        self.assertIsNone(self.chat_tier(chat_id))
        self.assertEqual(self.browser.put(url, json={"auto_tier": "a b"}).status_code, 400)
        self.assertEqual(self.browser.put(url, json={"auto_tier": "hydrafusion"}).json(),
                         {"auto_tier": "hydrafusion"})
        self.assertEqual(self.chat_tier(chat_id), "hydrafusion")
        self.client.list_sessions = AsyncMock(return_value=[
            SimpleNamespace(session_id=chat_id, is_remote=False),
        ])
        listed = {chat["id"]: chat for chat in self.browser.get("/api/chats").json()}
        self.assertEqual(listed[chat_id]["auto_tier"], "hydrafusion")
        self.browser.put(url, json={"auto_tier": ""})
        self.assertEqual(self.chat_tier(chat_id), "")
        missing = self.browser.put("/api/chats/inesistente/auto-tier", json={"auto_tier": ""})
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()
