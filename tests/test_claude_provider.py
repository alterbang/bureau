import isolated_env
import asyncio
import base64
import gzip
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch


# Modulo claude_agent_sdk simulato: i test non avviano il runtime reale.
@dataclass
class TextBlock:
    text: str


@dataclass
class ThinkingBlock:
    thinking: str
    signature: str = ""


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict


@dataclass
class ToolResultBlock:
    tool_use_id: str
    content: object = None
    is_error: bool = False


@dataclass
class UserMessage:
    content: list
    uuid: str | None = None


@dataclass
class TaskStartedMessage:
    task_id: str
    description: str
    status: str = "running"


@dataclass
class TaskProgressMessage:
    task_id: str
    description: str
    last_tool_name: str = None


@dataclass
class TaskUpdatedMessage:
    task_id: str
    status: str
    patch: dict = field(default_factory=dict)


@dataclass
class TaskNotificationMessage:
    task_id: str
    status: str
    summary: str


@dataclass
class HookEventMessage:
    subtype: str
    hook_event_name: str
    data: dict = field(default_factory=dict)
    uuid: str = None


@dataclass
class RateLimitInfo:
    raw: dict = field(default_factory=dict)
    rate_limit_type: str = None
    utilization: float = None
    resets_at: int = None


@dataclass
class RateLimitEvent:
    rate_limit_info: RateLimitInfo


@dataclass
class SystemMessage:
    subtype: str
    data: dict


@dataclass
class AssistantMessage:
    content: list
    model: str
    parent_tool_use_id: str = None
    message_id: str = None
    uuid: str = None


@dataclass
class StreamEvent:
    uuid: str
    session_id: str
    event: dict
    parent_tool_use_id: str = None


@dataclass
class ResultMessage:
    subtype: str
    is_error: bool
    session_id: str
    total_cost_usd: float = None
    usage: dict = None
    result: str = None
    errors: list = None
    terminal_reason: str = None


@dataclass
class PermissionResultAllow:
    updated_input: dict


@dataclass
class PermissionResultDeny:
    message: str


@dataclass
class SessionInfo:
    session_id: str
    summary: str
    last_modified: int
    custom_title: str = None
    cwd: str = None
    created_at: int = None


@dataclass
class SessionMessage:
    type: str
    uuid: str
    session_id: str
    message: dict = field(default_factory=dict)
    parent_tool_use_id: str = None


class FakeOptions:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class FakeClient:
    script = []
    # Messages of the reads after the first one, in order.
    later_scripts = []
    created = []
    prompts = []
    stopped_tasks = []
    mcp_status = {"mcpServers": [{
        "name": "files", "status": "failed", "error": "connection failed",
        "config": {"headers": {"secret": "not for the UI"}},
    }]}
    mcp_toggles = []
    mcp_reconnections = []
    rewinds = []
    rewind_error = None

    def __init__(self, options, on_suggestion=None):
        self.options = options
        self.on_suggestion = on_suggestion
        self.reads = 0
        FakeClient.created.append(options)

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def query(self, prompt):
        if isinstance(prompt, str):
            FakeClient.prompts.append(prompt)
        else:
            FakeClient.prompts.extend([message async for message in prompt])

    async def receive_response(self):
        self.reads += 1
        script = FakeClient.script if self.reads == 1 else (
            FakeClient.later_scripts.pop(0) if FakeClient.later_scripts else []
        )
        for message in script:
            await asyncio.sleep(0)
            if callable(message):
                await message(self.options)
                continue
            yield message

    async def interrupt(self):
        pass

    async def get_server_info(self):
        return {"models": [
            {"value": "default"}, {"value": "opus", "displayName": "Opus Test"},
            {"value": "sonnet"},
            {"value": "opus[1m]"}, {"value": "haiku"},
        ], "commands": [
            {"name": "pdf", "description": "Work with\n PDF files"},
            {"name": "clear", "description": "New session"},
            {"name": "__internal"}, {"name": "bad name"}, None,
            {"name": "context", "description": "x" * 500},
            {"name": "compact"}, {"name": "pdf", "description": "Duplicate"},
        ]}

    async def get_context_usage(self):
        return {"totalTokens": 7, "maxTokens": 100}

    async def stop_task(self, task_id):
        FakeClient.stopped_tasks.append(task_id)

    async def get_mcp_status(self):
        return FakeClient.mcp_status

    async def toggle_mcp_server(self, server_name, enabled):
        FakeClient.mcp_toggles.append((server_name, enabled))

    async def reconnect_mcp_server(self, server_name):
        FakeClient.mcp_reconnections.append(server_name)

    async def rewind_files(self, user_message_id):
        if FakeClient.rewind_error is not None:
            raise FakeClient.rewind_error
        FakeClient.rewinds.append(user_message_id)


fake_sdk = types.ModuleType("claude_agent_sdk")
fake_sdk.ClaudeAgentOptions = FakeOptions
fake_sdk.ClaudeSDKError = RuntimeError
fake_sdk.ResultMessage = ResultMessage
fake_sdk.ClaudeSDKClient = FakeClient
fake_sdk.PermissionResultAllow = PermissionResultAllow
fake_sdk.PermissionResultDeny = PermissionResultDeny
fake_sdk.sessions = {}
fake_sdk.messages = {}
fake_sdk.subagents = {}
fake_sdk.deleted = []
fake_sdk.renamed = []
fake_sdk.list_sessions = lambda: list(fake_sdk.sessions.values())
fake_sdk.get_session_info = lambda session_id: fake_sdk.sessions.get(session_id)
fake_sdk.get_session_messages = lambda session_id: fake_sdk.messages.get(session_id, [])
fake_sdk.list_subagents = lambda session_id, directory=None: fake_sdk.subagents.get(session_id, [])
fake_sdk.get_subagent_messages = lambda session_id, agent_id, directory=None: (
    fake_sdk.subagents.get((session_id, agent_id), [])
)
fake_sdk.rename_session = lambda session_id, title: fake_sdk.renamed.append((session_id, title))
fake_sdk.delete_session = lambda session_id: fake_sdk.deleted.append(session_id)
fake_sdk.project_key_for_directory = lambda directory: "project-key"
fake_sdk.tool = lambda name, description, schema: lambda handler: (name, handler)
fake_sdk.create_sdk_mcp_server = lambda name, tools: dict(tools)
fake_types = types.ModuleType("claude_agent_sdk.types")
for item in (TextBlock, ThinkingBlock, ToolUseBlock, SystemMessage, AssistantMessage,
             ToolResultBlock, UserMessage, TaskStartedMessage, TaskProgressMessage,
             TaskUpdatedMessage, TaskNotificationMessage, HookEventMessage,
             StreamEvent, ResultMessage, RateLimitEvent):
    setattr(fake_types, item.__name__, item)
fake_sdk.types = fake_types
fake_types.TERMINAL_TASK_STATUSES = frozenset({
    "completed", "failed", "stopped", "killed",
})


class ClaudeProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = patch.dict(sys.modules, {
            "claude_agent_sdk": fake_sdk, "claude_agent_sdk.types": fake_types,
        })
        cls.modules.start()

    @classmethod
    def tearDownClass(cls):
        cls.modules.stop()

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.projects = Path(self.home.name) / "claude-projects"
        self.backend = isolated_env.create_test_backend(self,
            home=self.home.name, claude_projects_dir=self.projects,
        )
        self.projects.mkdir(parents=True, exist_ok=True)
        for item in (
            patch.object(self.backend, "claude_status", return_value=("0.2.182", None)),
            patch.object(self.backend, "codex_available", return_value=False),
        ):
            item.start()
            self.addCleanup(item.stop)
        fake_sdk.sessions.clear()
        fake_sdk.messages.clear()
        fake_sdk.subagents.clear()
        fake_sdk.deleted.clear()
        fake_sdk.renamed.clear()
        FakeClient.created.clear()
        FakeClient.prompts.clear()
        FakeClient.stopped_tasks.clear()
        FakeClient.mcp_toggles.clear()
        FakeClient.mcp_reconnections.clear()
        FakeClient.script = []
        self.backend.claude_manager.models = None
        self.backend.claude_manager.session_costs.clear()
        self.backend.COMPONENTS["bureau.jobs"].transient_results.clear()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            for table in ("chat_jobs", "chats", "mcp_servers"):
                db.execute(f"DELETE FROM {table}")
            db.commit()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def test_service_prompt_disables_tools_and_session_persistence(self):
        async def query(*, prompt, options):
            self.assertEqual(prompt, "diff")
            self.assertEqual(options.tools, [])
            self.assertTrue(options.strict_mcp_config)
            self.assertIn("no-session-persistence", options.extra_args)
            yield ResultMessage("success", False, "temporary", result="Update title")

        with patch.object(fake_sdk, "query", query, create=True):
            module = self.backend.PROVIDER_REGISTRY.module("claude")
            self.assertEqual(module.prompt("diff"), "Update title")

    def test_claude_transfer_validation_import_and_rollback_are_module_operations(self):
        module = self.backend.PROVIDER_REGISTRY.module("claude")
        chat_id = str(uuid.uuid4())
        transcript = b'{"type":"user","cwd":"/source"}\n'
        destination = self.projects / "destination"
        self.assertEqual(module.validate_transfer_transcript(transcript), transcript)
        rewritten = module.rewrite_transfer_transcript(transcript, destination)
        self.assertEqual(
            json.loads(rewritten.decode().strip())["cwd"], str(destination),
        )
        imported = module.receive_transfer(
            chat_id, "Trasferita", transcript, destination, None,
        )
        self.assertTrue(imported.is_file())
        self.assertEqual(
            json.loads(imported.read_text(encoding="utf-8").strip())["cwd"],
            str(destination),
        )
        module.rollback_transfer_import(imported)
        self.assertFalse(imported.exists())
        with self.assertRaises((ValueError, json.JSONDecodeError)):
            module.validate_transfer_transcript(b"non-json\n")

    def test_rewritten_transcripts_keep_the_compact_title_format(self):
        # The SDK title reader lets `"customTitle": "..."` win over a later
        # `"customTitle":"..."`, so a spaced entry would hide every rename.
        from providers.claude import history

        module = self.backend.PROVIDER_REGISTRY.module("claude")
        source = Path(self.home.name).resolve()
        target = source / "altrove"
        transcript = (json.dumps({"type": "user", "cwd": str(source)}) + "\n" + json.dumps(
            {"type": "custom-title", "customTitle": "Vecchio titolo"},
        ) + "\n").encode()
        compact = b'"customTitle":"Vecchio titolo"'
        self.assertIn(compact, module.rewrite_transfer_transcript(transcript, target))

        copied_id = str(uuid.uuid4())
        project = self.projects / "-origine"
        project.mkdir()
        forked = project / f"{copied_id}.jsonl"
        forked.write_bytes(transcript)
        with patch.object(fake_sdk, "fork_session", create=True,
                          return_value=types.SimpleNamespace(session_id=copied_id)), \
                patch.object(fake_sdk, "project_key_for_directory",
                             return_value="-altrove", create=True):
            history.fork_to_directory(
                "origine", source, target, "Copia",
                valid_session=lambda _value: True,
                session_file=lambda _value: forked,
                projects_dir=self.projects,
                logger=self.backend.LOGGER,
            )
        copied = self.projects / "-altrove" / f"{copied_id}.jsonl"
        self.assertIn(compact, copied.read_bytes())

    def test_chat_turn_settings_are_validated_and_persisted(self):
        chat_id = self.create_chat()
        directory = Path(self.home.name) / "extra"
        directory.mkdir()
        payload = {
            "max_budget_usd": 12.5,
            "max_turns": 8,
            "fallback_model": "claude-sonnet-4-5",
            "add_dirs": [str(directory)],
        }
        response = self.client.put(
            f"/api/chats/{chat_id}/turn-settings", json=payload,
        )
        self.assertEqual(response.status_code, 200)
        settings = response.json()["settings"]
        self.assertEqual(settings["max_budget_usd"], 12.5)
        self.assertEqual(settings["max_turns"], 8)
        self.assertEqual(settings["fallback_model"], "claude-sonnet-4-5")
        self.assertEqual(settings["add_dirs"], [str(directory.resolve())])
        self.assertEqual(
            self.client.get(f"/api/chats/{chat_id}/turn-settings").json()["settings"],
            settings,
        )
        invalid = dict(payload, max_turns=True)
        self.assertEqual(self.client.put(
            f"/api/chats/{chat_id}/turn-settings", json=invalid,
        ).status_code, 400)
        self.assertEqual(self.client.put(
            f"/api/chats/{chat_id}/turn-settings",
            json=dict(payload, add_dirs=[str(directory / "missing")]),
        ).status_code, 400)

    def test_turn_settings_translate_to_sdk_options(self):
        from providers.claude.config import claude_options
        from providers.claude.models import ClaudeChatRequest

        options = claude_options(ClaudeChatRequest(
            chat_id="chat", is_new=True, model="auto", mode="agent",
            working_directory=self.home.name,
            turn_settings={
                "max_budget_usd": 5.5, "max_turns": 3,
                "fallback_model": "claude-haiku-4-5",
                "add_dirs": [self.home.name],
            },
        ), cli_bin="claude")
        self.assertEqual(options.max_budget_usd, 5.5)
        self.assertEqual(options.max_turns, 3)
        self.assertEqual(options.fallback_model, "claude-haiku-4-5")
        self.assertEqual(options.add_dirs, [self.home.name])

    def test_live_mcp_operations_do_not_expose_config_or_change_saved_config(self):
        chat_id = self.create_chat()
        self.write_session(chat_id, [("user", "2026-01-01T10:00:00.000Z")])
        status = self.client.get(f"/api/chats/{chat_id}/mcp-status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["mcp_servers"], [{
            "name": "files", "status": "failed", "error": "connection failed",
        }])
        toggle = self.client.put(
            f"/api/chats/{chat_id}/mcp-servers/files/toggle",
            json={"enabled": False},
        )
        self.assertEqual(toggle.status_code, 200)
        self.assertEqual(FakeClient.mcp_toggles, [("files", False)])
        reconnect = self.client.post(
            f"/api/chats/{chat_id}/mcp-servers/files/reconnect",
        )
        self.assertEqual(reconnect.status_code, 200)
        self.assertEqual(FakeClient.mcp_reconnections, ["files"])
        with self.backend.DATABASE_SCOPE.open():
            saved = self.backend.get_db().execute(
                "SELECT mcp_servers FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()["mcp_servers"]
        self.assertEqual(saved, "[]")

    def create_chat(self):
        response = self.client.post("/api/new-chat", json={"provider": "claude"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["provider"], "claude")
        return response.json()["chat_id"]

    def test_init_db_removes_archived_claude_usage(self):
        chat_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "CREATE TABLE claude_turn_usage "
                "(chat_id TEXT, message_uuid TEXT, session_cost_usd REAL)"
            )
            db.execute(
                "INSERT INTO claude_turn_usage VALUES (?, ?, ?)",
                (chat_id, "message", 1.25),
            )
            db.execute(
                "INSERT INTO chat_jobs "
                "(id, chat_id, status, owner_pid, runner, result) "
                "VALUES (?, ?, 'done', 1, 'claude', ?)",
                (job_id, chat_id, json.dumps({
                    "type": "done", "usage": {"cost_usd": 1.25},
                    "message_usage": {"cached_percent": 80}, "model": "claude-test",
                })),
            )
            db.commit()
        self.backend.init_db()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            tables = {
                row["name"] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            stored = json.loads(db.execute(
                "SELECT result FROM chat_jobs WHERE id = ?", (job_id,)
            ).fetchone()["result"])
        self.assertNotIn("claude_turn_usage", tables)
        self.assertNotIn("usage", stored)
        self.assertNotIn("message_usage", stored)
        self.assertEqual(stored["model"], "claude-test")

    def write_session(self, chat_id, entries):
        project = self.projects / "-progetto"
        project.mkdir(exist_ok=True)
        with (project / f"{chat_id}.jsonl").open("w", encoding="utf-8") as transcript:
            for entry_uuid, timestamp in entries:
                transcript.write(json.dumps({"uuid": entry_uuid, "timestamp": timestamp}) + "\n")

    def send(self, chat_id, message="ciao", mode="agent", permissions='["all"]', *,
             files=None, **extra):
        request_id = str(uuid.uuid4())
        response = self.client.post("/api/chat/stream", data={
            "message": message, "chat_id": chat_id, "permissions": permissions,
            "mode": mode, "async": "true", "request_id": request_id, **extra,
        }, files=files)
        return request_id, response

    def wait_for_job(self, job_id):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = self.client.get(f"/api/chat/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            if response.json()["status"] != "running":
                return response.json()
            time.sleep(0.01)
        self.fail("Il job Claude non è terminato")

    def test_new_chat_requires_available_sdk(self):
        with patch.object(self.backend, "claude_status",
                          return_value=(None, "Claude Agent SDK non installato")):
            response = self.client.post("/api/new-chat", json={"provider": "claude"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("Claude Agent SDK", response.json()["error"])
        chat_id = self.create_chat()
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT provider, mode FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
        self.assertEqual((row["provider"], row["mode"]), ("claude", "agent"))

    def test_job_normalizes_stream_tools_thoughts_and_records_cost(self):
        chat_id = self.create_chat()
        FakeClient.script = [
            SystemMessage("init", {
                "session_id": chat_id, "slash_commands": ["compact"],
                "skills": ["review"], "tools": ["Read"],
            }),
            StreamEvent("e1", chat_id, {"type": "message_start", "message": {"id": "msg_1"}}),
            StreamEvent("e2", chat_id, {"type": "content_block_delta",
                                        "delta": {"type": "thinking_delta", "thinking": "Penso"}}),
            AssistantMessage([ThinkingBlock("Penso al piano")], "claude-test",
                             message_id="msg_1", uuid="a1"),
            AssistantMessage([ToolUseBlock("t1", "Bash", {"command": "ls"})], "claude-test",
                             message_id="msg_1", uuid="a2"),
            AssistantMessage([TextBlock("interno")], "claude-test",
                             parent_tool_use_id="t9", uuid="sub"),
            StreamEvent("e3", chat_id, {"type": "content_block_delta",
                                        "delta": {"type": "text_delta", "text": "Fatto"}}),
            AssistantMessage([TextBlock("Fatto")], "claude-test", message_id="msg_2", uuid="a3"),
            ResultMessage("success", False, chat_id, total_cost_usd=0.25, result="Fatto",
                          usage={"input_tokens": 10, "cache_read_input_tokens": 30,
                                 "cache_creation_input_tokens": 10, "output_tokens": 5}),
        ]
        job_id, response = self.send(chat_id)
        self.assertEqual(response.status_code, 202)
        job = self.wait_for_job(job_id)
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["runner"], "claude")
        self.assertEqual(job["result"]["reply"], "Fatto")
        self.assertEqual(job["result"]["model"], "claude-test")
        self.assertEqual(job["result"]["usage"], {"cost_usd": 0.25})
        self.assertEqual(job["result"]["message_usage"], {
            "cost_usd": 0.25, "cached_percent": 60,
        })
        self.assertEqual(job["result"]["message_uuid"], "a3")
        self.assertEqual(job["progress"]["content"], "Fatto")
        self.assertEqual(job["progress"]["thoughts"],
                         [{"id": "msg_1-thinking", "content": "Penso al piano"}])
        self.assertEqual(job["progress"]["tools"][0]["data"]["toolName"], "Bash")
        self.assertEqual(job["progress"]["context"], {
            "current_tokens": 7, "token_limit": 100,
        })
        metadata = self.backend.PROVIDER_REGISTRY.module("claude").session_metadata(chat_id)
        self.assertEqual(metadata, {
            "tools": ["Read"], "slash_commands": ["compact"], "skills": ["review"],
            "commands": [
                {"name": "/compact", "description": ""},
                {"name": "/context", "description": "x" * 160},
                {"name": "/pdf", "description": "Work with PDF files"},
            ],
        })
        options = FakeClient.created[0]
        self.assertEqual(options.session_id, chat_id)
        self.assertEqual(options.permission_mode, "bypassPermissions")
        self.assertNotIn("model", options.__dict__)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            stored = json.loads(db.execute(
                "SELECT result FROM chat_jobs WHERE id = ?", (job_id,)
            ).fetchone()["result"])
            tables = {
                row["name"] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        self.assertNotIn("usage", stored)
        self.assertNotIn("message_usage", stored)
        self.assertNotIn("claude_turn_usage", tables)

    def test_tool_results_match_shared_contract_and_truncate_content(self):
        from providers.claude.models import ClaudeChatRequest

        chat_id = self.create_chat()
        FakeClient.script = [
            AssistantMessage([ToolUseBlock("tool-1", "Read", {"file_path": "a.txt"})],
                             "claude-test"),
            UserMessage([ToolResultBlock("tool-1", "x" * 10001)]),
            ResultMessage("success", False, chat_id, result="ok"),
        ]
        emitted = []
        request = ClaudeChatRequest(
            chat_id=chat_id, is_new=True, model="auto", mode="agent",
            working_directory=self.home.name,
        )
        self.backend.claude_manager.run(lambda: self.backend.claude_manager.execute(
            request, "leggi", emitted.append, job_id=str(uuid.uuid4()),
        ))
        self.assertEqual(emitted[0], {
            "type": "tool.execution_start", "data": {
                "toolName": "Read", "toolCallId": "tool-1",
                "arguments": {"file_path": "a.txt"},
            },
        })
        self.assertEqual(emitted[1]["type"], "tool.execution_complete")
        self.assertEqual(emitted[1]["data"]["toolCallId"], "tool-1")
        self.assertEqual(emitted[1]["data"]["toolName"], "Read")
        self.assertTrue(emitted[1]["data"]["success"])
        self.assertEqual(len(emitted[1]["data"]["result"]), 10001)
        self.assertEqual(emitted[1]["data"]["result"][-1], "…")
        self.assertIn({"type": "sdk.context", "context": {
            "current_tokens": 7, "token_limit": 100,
        }}, emitted)

    def test_background_task_events_and_stop_operation(self):
        from providers.claude.models import ClaudeChatRequest

        chat_id = self.create_chat()
        FakeClient.script = [
            TaskStartedMessage("task-1", "Esegui test"),
            TaskProgressMessage("task-1", "Esegui test", "Bash"),
            TaskUpdatedMessage("task-1", "completed"),
            TaskNotificationMessage("task-1", "completed", "Test completati"),
            HookEventMessage("hook_started", "PreToolUse", uuid="hook-1"),
            HookEventMessage("hook_response", "PreToolUse",
                             {"output": "ok"}, uuid="hook-2"),
            ResultMessage("success", False, chat_id, result="ok"),
        ]
        emitted = []
        request = ClaudeChatRequest(
            chat_id=chat_id, is_new=True, model="auto", mode="agent",
            working_directory=self.home.name,
        )
        self.backend.claude_manager.run(lambda: self.backend.claude_manager.execute(
            request, "esegui", emitted.append, job_id=str(uuid.uuid4()),
        ))
        self.assertEqual(
            [event["type"] for event in emitted if event["type"].startswith("claude.task.")],
            [
                "claude.task.started", "claude.task.progress",
                "claude.task.updated", "claude.task.notification",
            ],
        )
        self.assertEqual(
            [event["type"] for event in emitted if event["type"].startswith("tool.execution_")],
            ["tool.execution_start", "tool.execution_complete"],
        )
        manager = self.backend.claude_manager
        job_id = str(uuid.uuid4())
        manager.clients[job_id] = FakeClient(FakeOptions())
        manager.background_tasks[job_id] = {"task-2": {"status": "running"}}
        response, status = self.backend.PROVIDER_REGISTRY.module("claude").stop_task(
            job_id, "task-2",
        )
        self.assertEqual(status, 202)
        self.assertEqual(FakeClient.stopped_tasks, ["task-2"])

        async def stopped_before_reply(_client, task_id):
            manager.background_tasks[job_id].pop(task_id)

        with patch.object(FakeClient, "stop_task", new=stopped_before_reply):
            _, status = self.backend.PROVIDER_REGISTRY.module("claude").stop_task(
                job_id, "task-2",
            )
        self.assertEqual(status, 202)
        manager.clients.pop(job_id)
        manager.background_tasks.pop(job_id)

    def test_job_tasks_keep_their_name_until_an_explicit_update(self):
        chat_id = self.create_chat()
        FakeClient.script = [
            TaskStartedMessage("task-1", "Esegui test"),
            TaskProgressMessage("task-1", "Running npm test", "Bash"),
            TaskNotificationMessage("task-1", "completed", "Report consegnato"),
            TaskStartedMessage("task-2", "Attesa"),
            TaskUpdatedMessage("task-2", "running", {"description": "Attesa lunga"}),
            ResultMessage("success", False, chat_id, result="ok"),
        ]
        job = self.wait_for_job(self.send(chat_id)[0])
        self.assertEqual(job["progress"]["tasks"], [
            {"task_id": "task-1", "description": "Esegui test", "status": "completed",
             "last_tool_name": "Bash"},
            {"task_id": "task-2", "description": "Attesa lunga", "status": "running"},
        ])

    def test_background_results_do_not_replace_the_answer(self):
        chat_id = self.create_chat()
        leftover = ResultMessage("success", False, chat_id, total_cost_usd=0, result="")
        answer = ResultMessage(
            "success", False, chat_id, total_cost_usd=0.1, result="Risposta",
            usage={"input_tokens": 10, "cache_read_input_tokens": 10,
                   "cache_creation_input_tokens": 0},
        )
        for script, reply in (
            # Un task del turno precedente si chiude prima del nuovo messaggio.
            ([TaskNotificationMessage("old", "stopped", "Interrotto"), leftover, answer],
             "Risposta"),
            ([answer, TaskNotificationMessage("shell", "completed", "Finito"), leftover],
             "Risposta"),
            ([answer, ResultMessage("success", False, chat_id, result="Esito del subagent",
                                    usage=answer.usage)],
             "Esito del subagent"),
        ):
            with self.subTest(reply=reply, first=type(script[0]).__name__):
                FakeClient.script = script
                job = self.wait_for_job(self.send(chat_id)[0])
                self.assertEqual(job["status"], "done", job)
                self.assertEqual(job["result"]["reply"], reply)
                self.assertEqual(job["result"]["message_usage"]["cached_percent"], 50)

    def test_interrupt_while_only_background_agents_run_cancels_the_job(self):
        from providers.claude.models import ClaudeChatRequest

        manager = self.backend.claude_manager
        chat_id, job_id = self.create_chat(), str(uuid.uuid4())

        async def interrupt(options):
            manager.interrupt_requested.add(job_id)

        FakeClient.script = [
            ResultMessage("success", False, chat_id, result="Avviati"), interrupt,
        ]
        emitted = []
        self.addCleanup(manager.interrupt_requested.discard, job_id)
        manager.run(lambda: manager.execute(ClaudeChatRequest(
            chat_id=chat_id, is_new=True, model="auto", mode="agent",
            working_directory=self.home.name,
        ), "esegui", emitted.append, job_id=job_id))
        self.assertEqual(emitted[-1]["type"], "claude.cancelled")

    def test_steer_sent_after_the_answer_is_read_in_its_own_turn(self):
        from providers.claude.models import ClaudeChatRequest

        manager = self.backend.claude_manager
        chat_id, job_id, request_id = self.create_chat(), str(uuid.uuid4()), str(uuid.uuid4())

        async def steer(options):
            sdk_id = await manager.steer_turn(job_id, request_id, "aggiungi")
            FakeClient.later_scripts = [[
                UserMessage([], uuid=sdk_id),
                ResultMessage("success", False, chat_id, result="Aggiunto"),
            ]]

        FakeClient.script = [
            ResultMessage("success", False, chat_id, result="Avviati"), steer,
        ]
        emitted = []
        manager.run(lambda: manager.execute(ClaudeChatRequest(
            chat_id=chat_id, is_new=True, model="auto", mode="agent",
            working_directory=self.home.name,
        ), "esegui", emitted.append, job_id=job_id))
        self.assertEqual(
            [event["reply"] for event in emitted if event["type"] == "claude.result"],
            ["Avviati", "Aggiunto"],
        )

    def test_runtime_errors_and_foreign_sessions_are_explicit(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("error_during_execution", True, chat_id,
                                           errors=["limite raggiunto"])]
        job = self.wait_for_job(self.send(chat_id)[0])
        self.assertEqual(job["status"], "error")
        self.assertIn("limite raggiunto", job["result"]["error"])
        FakeClient.script = [SystemMessage("init", {"session_id": str(uuid.uuid4())})]
        job = self.wait_for_job(self.send(chat_id)[0])
        self.assertEqual(job["status"], "error")
        self.assertIn("different session", job["result"]["error"])

    def test_internal_errors_are_retranslated_without_retry(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("failure", True, chat_id)]
        job_id, _ = self.send(chat_id)
        english = self.wait_for_job(job_id)
        self.assertEqual(english["result"]["error"], "Claude terminated with an error (failure)")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get(f"/api/chat/jobs/{job_id}").json()
        self.assertEqual(italian["result"]["error"], "Claude ha terminato con errore (failure)")
        self.assertEqual(len(FakeClient.prompts), 1)

    def test_interrupted_turn_is_cancelled(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("error_during_execution", True, chat_id,
                                           terminal_reason="aborted_streaming")]
        job = self.wait_for_job(self.send(chat_id)[0])
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(job["abort_state"], "confirmed")

    def test_abort_disconnects_a_claude_turn_without_a_terminal_result(self):
        chat_id = self.create_chat()
        closed = asyncio.Event()

        async def stalled_response(_options):
            await closed.wait()

        async def disconnect(_client):
            closed.set()

        FakeClient.script = [stalled_response]
        with patch.object(FakeClient, "disconnect", disconnect):
            job_id, response = self.send(chat_id)
            self.assertEqual(response.status_code, 202)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if job_id in self.backend.claude_manager.clients:
                    break
                time.sleep(0.01)
            else:
                self.fail("Il client Claude non è diventato attivo")
            aborted = self.client.post(
                f"/api/chat/jobs/{job_id}/abort", json={},
                headers={"X-Bureau-Request": "1"},
            )
            self.assertEqual(aborted.status_code, 202, aborted.json())
            job = self.wait_for_job(job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(job["abort_state"], "confirmed")
        self.assertNotIn(chat_id, self.backend.claude_manager.active)

    def test_modes_map_to_claude_permissions_and_reject_unsupported(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
        self.wait_for_job(self.send(chat_id, mode="ask", permissions="[]")[0])
        self.assertEqual(FakeClient.created[-1].tools, [])
        self.assertEqual(FakeClient.created[-1].permission_mode, "dontAsk")
        for mode, permission_mode in (("accept_edits", "acceptEdits"), ("auto", "auto")):
            self.wait_for_job(self.send(chat_id, mode=mode)[0])
            self.assertEqual(FakeClient.created[-1].permission_mode, permission_mode)
            self.assertTrue(callable(FakeClient.created[-1].can_use_tool))
        _, response = self.send(chat_id, mode="approve")
        self.assertEqual(response.status_code, 400)
        _, response = self.send(chat_id, mode="edit", permissions='["shell","write"]')
        self.assertEqual(response.status_code, 400)
        _, response = self.send(chat_id, mode="autopilot")
        self.assertEqual(response.status_code, 400)
        _, response = self.send(chat_id, plan="true")
        self.assertEqual(response.status_code, 400)

    def test_accept_edits_and_auto_ask_for_calls_the_cli_does_not_allow(self):
        for mode in ("accept_edits", "auto"):
            with self.subTest(mode=mode):
                self.check_mode_asks_for_unapproved_calls(mode)

    def check_mode_asks_for_unapproved_calls(self, mode):
        manager = self.backend.claude_manager

        class Turn:
            answer = "Nega"

            def __init__(self):
                self.questions = []
                self.delivered = []

            async def ask(
                self, question, choices, multi, descriptions, *,
                allow_freeform=True, choice_labels=None,
            ):
                self.questions.append((
                    question, choices, multi, descriptions, allow_freeform,
                    choice_labels,
                ))
                return self.answer, "interaction"

            async def deliver(self, ids):
                self.delivered.extend(ids)

        turn = Turn()
        read = manager.run(lambda: manager._handle_tool(
            turn, mode, "Read", {"file_path": "a.txt"}, None,
        ))
        self.assertIsInstance(read, PermissionResultAllow)
        self.assertEqual(turn.questions, [])
        denied = manager.run(lambda: manager._handle_tool(
            turn, mode, "Write", {"file_path": "a.txt"}, None,
        ))
        self.assertIsInstance(denied, PermissionResultDeny)
        self.assertEqual(denied.message, "User denied Write.")
        self.assertEqual(turn.delivered, ["interaction"])
        self.assertFalse(turn.questions[-1][4])
        self.assertEqual(turn.questions[-1][1], ["allow", "deny"])
        self.assertEqual(turn.questions[-1][5], {
            "allow": "job.interaction.allow", "deny": "job.interaction.deny",
        })
        turn.answer = "allow"
        allowed = manager.run(lambda: manager._handle_tool(
            turn, mode, "mcp__files__write", {"path": "a.txt"}, None,
        ))
        self.assertIsInstance(allowed, PermissionResultAllow)
        self.assertEqual(len(turn.questions), 2)

    def test_claude_options_translate_each_mode(self):
        from providers.claude.config import claude_options
        from providers.claude.models import ClaudeChatRequest

        def options(mode):
            return claude_options(ClaudeChatRequest(
                chat_id="chat", is_new=True, model="auto", mode=mode,
                working_directory=self.home.name,
                servers=(("files", {"command": "files-mcp"}),),
            ), cli_bin="claude")

        for mode in ("ask", "agent", "plan", "accept_edits", "auto"):
            self.assertEqual(options(mode).max_buffer_size, 64 * 1024 * 1024)

        ask = options("ask")
        self.assertEqual((ask.permission_mode, ask.tools), ("dontAsk", []))
        self.assertNotIn("mcp_servers", ask.__dict__)

        agent = options("agent")
        self.assertEqual(agent.permission_mode, "bypassPermissions")
        self.assertEqual(agent.mcp_servers, {"files": {"command": "files-mcp"}})
        self.assertEqual(agent.extra_args, {"replay-user-messages": None})

        plan = options("plan")
        self.assertEqual(plan.permission_mode, "plan")
        self.assertIn("AskUserQuestion", plan.tools)
        self.assertTrue(plan.strict_mcp_config)
        self.assertEqual(plan.extra_args["replay-user-messages"], None)
        self.assertIn("append-system-prompt", plan.extra_args)
        self.assertNotIn("mcp_servers", plan.__dict__)

        accept_edits, auto = options("accept_edits"), options("auto")
        self.assertEqual(accept_edits.permission_mode, "acceptEdits")
        self.assertNotIn("ask_when_auto_mode_cannot_check", accept_edits.__dict__)
        self.assertEqual(auto.permission_mode, "auto")
        self.assertTrue(auto.ask_when_auto_mode_cannot_check)
        for mode_options in (accept_edits, auto):
            self.assertEqual(mode_options.mcp_servers, {"files": {"command": "files-mcp"}})
            self.assertEqual(mode_options.extra_args, {"replay-user-messages": None})
            self.assertNotIn("tools", mode_options.__dict__)
        for mode_options in (ask, agent, plan, accept_edits, auto):
            self.assertEqual(
                mode_options.system_prompt, {"type": "preset", "preset": "claude_code"},
            )
            self.assertTrue(mode_options.include_hook_events)
            self.assertTrue(mode_options.forward_subagent_text)
            self.assertTrue(mode_options.wait_for_background_agents)
            self.assertTrue(mode_options.enable_file_checkpointing)

    def test_claude_manifest_declares_modes_and_live_operations(self):
        from providers.registry import BUILTIN_PROVIDERS

        claude = next(provider for provider in BUILTIN_PROVIDERS if provider.id == "claude")
        self.assertEqual(claude.modes, ("ask", "agent", "plan", "accept_edits", "auto"))
        self.assertEqual(claude.mode_labels, (
            ("accept_edits", "provider.claude.accept_edits_mode"),
            ("auto", "provider.claude.auto_mode"),
        ))
        self.assertTrue({
            "background_tasks", "live_mcp", "turn_settings", "steering", "queue",
            "binary_files",
        } <= claude.capabilities)
        self.assertTrue({
            "stop_task", "mcp_status", "toggle_mcp_server", "reconnect_mcp_server",
            "get_turn_settings", "update_turn_settings", "steer_turn",
            "preview_rewind", "restore_files",
        } <= claude.operations)

    def test_usage_status_reports_context_categories_and_plan_limits(self):
        from unittest import mock

        chat_id = self.create_chat()
        self.backend.claude_manager.usage_limits = None
        url = f"/api/chats/{chat_id}/usage-status"
        self.assertEqual(self.client.get(url).json(), {
            "context": None, "suggestion": None,
        })
        limits_url = "/api/statistics/claude/limits"
        self.assertEqual(self.client.get(limits_url).json(), {"usage_limits": None})
        FakeClient.script = [
            RateLimitEvent(RateLimitInfo({"unifiedWindows": {
                "seven_day": {"utilization": 0.12, "resetsAt": 2000},
                "five_hour": {"utilization": 0.41, "resetsAt": 1000},
                "seven_day_opus": {"utilization": None, "resetsAt": 2000},
                "unknown": {"utilization": 0.5, "resetsAt": 2000},
            }})),
            # Senza dati d'uso l'evento non cancella l'ultimo valore noto.
            RateLimitEvent(RateLimitInfo()),
            ResultMessage("success", False, chat_id, result="ok"),
        ]
        usage = {"totalTokens": 7, "maxTokens": 100, "categories": [
            {"name": "Messages", "tokens": 5, "kind": "used"},
            {"name": "System tools (deferred)", "tokens": 9, "kind": "deferred"},
            {"name": "Free space", "tokens": 93, "kind": "free"},
            {"name": "Broken", "tokens": True, "kind": "used"},
        ]}
        with mock.patch.object(FakeClient, "get_context_usage",
                               new=mock.AsyncMock(return_value=usage)):
            job = self.wait_for_job(self.send(chat_id)[0])
        self.assertEqual(job["status"], "done", job)
        status = self.client.get(url).json()
        self.assertEqual(status["context"], {
            "current_tokens": 7, "token_limit": 100,
            "categories": [{"name": "Messages", "tokens": 5}],
        })
        self.assertEqual(self.client.get(limits_url).json()["usage_limits"]["windows"], [
            {"id": "five_hour", "used_percent": 41, "resets_at": 1000},
            {"id": "seven_day", "used_percent": 12, "resets_at": 2000},
        ])
        self.assertEqual(self.client.get(
            f"/api/chats/{uuid.uuid4()}/usage-status",
        ).status_code, 404)

    def test_usage_limits_fall_back_to_the_reported_window(self):
        from providers.claude.models import claude_usage_limits

        self.assertEqual(
            claude_usage_limits(RateLimitInfo({}, "five_hour", 0.8, 1000), 5),
            {"windows": [{"id": "five_hour", "used_percent": 80, "resets_at": 1000}],
             "updated_at": 5},
        )
        self.assertIsNone(claude_usage_limits(RateLimitInfo({}, "five_hour", None, 1000), 5))

    def test_context_usage_is_emitted_only_for_valid_values(self):
        from unittest import mock
        from providers.claude.models import ClaudeChatRequest

        manager = self.backend.claude_manager
        chat_id = self.create_chat()
        invalid_usages = [
            {"totalTokens": 7, "maxTokens": 0},
            {"totalTokens": 101, "maxTokens": 100},
            {"totalTokens": True, "maxTokens": 100},
            {"totalTokens": 7},
            "not a dict",
        ]
        for usage in invalid_usages:
            with self.subTest(usage=usage):
                FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
                emitted = []
                with mock.patch.object(FakeClient, "get_context_usage",
                                       new=mock.AsyncMock(return_value=usage)):
                    manager.run(lambda: manager.execute(
                        ClaudeChatRequest(
                            chat_id=chat_id, is_new=True, model="auto", mode="agent",
                            working_directory=self.home.name,
                        ),
                        "contesto", emitted.append, job_id=str(uuid.uuid4()),
                    ))
                self.assertEqual([e["type"] for e in emitted if e["type"] == "sdk.context"], [])
                self.assertEqual(emitted[-1]["type"], "claude.result")

    def test_context_usage_failure_is_logged_without_failing_the_turn(self):
        from unittest import mock
        from providers.claude.models import ClaudeChatRequest

        manager = self.backend.claude_manager
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
        emitted = []
        with mock.patch.object(FakeClient, "get_context_usage",
                               new=mock.AsyncMock(side_effect=RuntimeError("boom"))):
            with self.assertLogs(manager.logger, "ERROR"):
                manager.run(lambda: manager.execute(
                    ClaudeChatRequest(
                        chat_id=chat_id, is_new=True, model="auto", mode="agent",
                        working_directory=self.home.name,
                    ),
                    "contesto", emitted.append, job_id=str(uuid.uuid4()),
                ))
        self.assertNotIn("sdk.context", [e["type"] for e in emitted])
        self.assertEqual(emitted[-1]["type"], "claude.result")

    def test_steering_is_confirmed_by_cli_echo_and_unechoed_steers_are_uncertain(self):
        from providers.claude.models import ClaudeChatRequest
        from bureau.core.service_result import LocalizedRuntimeError

        manager = self.backend.claude_manager
        chat_id, job_id = self.create_chat(), str(uuid.uuid4())
        confirmed_request, unconfirmed_request = str(uuid.uuid4()), str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            for request_id in (confirmed_request, unconfirmed_request):
                db.execute(
                    "INSERT INTO job_steers (id, chat_id, job_id, content_hash, status, "
                    "created_at, updated_at) VALUES (?, ?, ?, 'hash', 'sending', 0, 0)",
                    (request_id, chat_id, job_id),
                )
            db.commit()
        sent = {}

        async def steer(options):
            sent["confirmed"] = await manager.steer_turn(job_id, confirmed_request, "primo")
            sent["unconfirmed"] = await manager.steer_turn(job_id, unconfirmed_request, "secondo")
            # The CLI replays the steer with the uuid chosen by Bureau.
            FakeClient.script[2] = UserMessage([], uuid=sent["confirmed"])

        FakeClient.prompts = []
        FakeClient.script = [
            AssistantMessage([ToolUseBlock("tool-1", "Bash", {"command": "sleep 1"})],
                             "claude-test"),
            steer,
            UserMessage([]),
            ResultMessage("success", False, chat_id, result="ok"),
        ]
        emitted = []
        request = ClaudeChatRequest(
            chat_id=chat_id, is_new=True, model="auto", mode="agent",
            working_directory=self.home.name,
        )
        manager.run(lambda: manager.execute(request, "esegui", emitted.append, job_id=job_id))
        self.assertEqual(emitted[-1]["type"], "claude.result")
        steer_prompts = [prompt for prompt in FakeClient.prompts if isinstance(prompt, dict)]
        self.assertEqual(
            [(prompt["uuid"], prompt["message"]["content"]) for prompt in steer_prompts],
            [(sent["confirmed"], "primo"), (sent["unconfirmed"], "secondo")],
        )
        with self.backend.DATABASE_SCOPE.open():
            statuses = {
                row["id"]: row["status"] for row in self.backend.get_db().execute(
                    "SELECT id, status FROM job_steers WHERE job_id = ?", (job_id,),
                )
            }
        self.assertEqual(statuses, {
            confirmed_request: "observed", unconfirmed_request: "uncertain",
        })
        with self.assertRaises(LocalizedRuntimeError):
            manager.run(lambda: manager.steer_turn(job_id, str(uuid.uuid4()), "tardi"))

    def test_first_checkpointed_prompt_is_the_file_rewind_boundary(self):
        from providers.claude.models import ClaudeChatRequest

        manager = self.backend.claude_manager
        chat_id = self.create_chat()
        first, second = str(uuid.uuid4()), str(uuid.uuid4())

        def run_turn(prompt_uuid):
            FakeClient.script = [
                UserMessage([], uuid=prompt_uuid),
                ResultMessage("success", False, chat_id, result="ok"),
            ]
            manager.run(lambda: manager.execute(
                ClaudeChatRequest(
                    chat_id=chat_id, is_new=False, model="auto", mode="agent",
                    working_directory=self.home.name,
                ),
                "primo", lambda event: None, job_id=str(uuid.uuid4()),
            ))

        def boundary():
            with self.backend.DATABASE_SCOPE.open():
                return self.backend.get_db().execute(
                    "SELECT claude_files_from FROM chats WHERE id = ?", (chat_id,),
                ).fetchone()["claude_files_from"]

        self.assertIsNone(boundary())
        run_turn(first)
        self.assertEqual(boundary(), first)
        run_turn(second)
        self.assertEqual(boundary(), first)

    def seed_checkpointed_chat(self):
        chat_id = self.create_chat()
        before, boundary_prompt, answer, last = [str(uuid.uuid4()) for _ in range(4)]
        timestamp = "2026-01-01T10:00:00Z"
        self.write_session(chat_id, [
            (before, timestamp), (answer, timestamp),
            (boundary_prompt, timestamp), (last, timestamp),
        ])
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Original", 1767261600000, cwd=str(Path.cwd()))
        fake_sdk.messages[chat_id] = [
            SessionMessage("user", before, chat_id, {"content": "before"}),
            SessionMessage("assistant", answer, chat_id, {"content": [{"type": "text", "text": "answer"}]}),
            SessionMessage("user", boundary_prompt, chat_id, {"content": "checkpointed"}),
            SessionMessage("user", last, chat_id, {"content": "last"}),
        ]
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET claude_files_from = ? WHERE id = ?", (boundary_prompt, chat_id))
            db.commit()
        fork_id = str(uuid.uuid4())
        calls = []

        def fork(session_id, up_to_message_id):
            calls.append((session_id, up_to_message_id))
            self.write_session(fork_id, [(str(uuid.uuid4()), timestamp)])
            fake_sdk.sessions[fork_id] = SessionInfo(fork_id, "Fork", 1767261600000, cwd=str(Path.cwd()))
            fake_sdk.messages[fork_id] = []
            return types.SimpleNamespace(session_id=fork_id)

        return {
            "chat_id": chat_id, "before": before, "boundary": boundary_prompt,
            "answer": answer, "last": last, "fork_id": fork_id, "calls": calls, "fork": fork,
        }

    def file_rewind_request(self, chat_id, event_id):
        preview = self.client.post(f"/api/chats/{chat_id}/rewind/preview", json={
            "event_id": event_id, "mode": "conversation-and-files",
        })
        self.assertEqual(preview.status_code, 200, preview.text)
        return {
            "request_id": str(uuid.uuid4()), "event_id": event_id,
            "revision": preview.json()["revision"], "mode": "conversation-and-files",
        }

    def test_file_rewind_is_limited_to_checkpointed_points_and_restores_before_fork(self):
        seeded = self.seed_checkpointed_chat()
        chat_id, before, boundary = seeded["chat_id"], seeded["before"], seeded["boundary"]
        FakeClient.rewinds, FakeClient.rewind_error = [], None
        with patch.object(fake_sdk, "fork_session", seeded["fork"], create=True):
            points = self.client.get(f"/api/chats/{chat_id}/rewind-points").json()["points"]
            self.assertEqual(
                [(p["event_id"], p["can_restore_files"]) for p in points],
                [(before, False), (boundary, True), (seeded["last"], True)],
            )
            too_early = self.client.post(f"/api/chats/{chat_id}/rewind/preview", json={
                "event_id": before, "mode": "conversation-and-files",
            })
            self.assertEqual(too_early.status_code, 409)
            preview = self.client.post(f"/api/chats/{chat_id}/rewind/preview", json={
                "event_id": boundary, "mode": "conversation-and-files",
            })
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertTrue(preview.json()["files_available"])
            self.assertEqual(FakeClient.rewinds, [])
            result = self.client.post(f"/api/chats/{chat_id}/rewind", json={
                "request_id": str(uuid.uuid4()), "event_id": boundary,
                "revision": preview.json()["revision"], "mode": "conversation-and-files",
            })
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(FakeClient.rewinds, [boundary])
            self.assertEqual(seeded["calls"], [(chat_id, seeded["answer"])])
            self.assertEqual(result.json()["result"]["new_chat_id"], seeded["fork_id"])

    def test_failed_file_rewind_is_explicit_and_keeps_the_conversation(self):
        seeded = self.seed_checkpointed_chat()
        chat_id = seeded["chat_id"]
        FakeClient.rewinds, FakeClient.rewind_error = [], RuntimeError("cli rewind failed")
        with patch.object(fake_sdk, "fork_session", seeded["fork"], create=True):
            request = self.file_rewind_request(chat_id, seeded["boundary"])
            failed = self.client.post(f"/api/chats/{chat_id}/rewind", json=request)
            FakeClient.rewind_error = None
            self.assertEqual(failed.status_code, 503, failed.text)
            self.assertEqual(seeded["calls"], [])
            self.assertEqual(FakeClient.rewinds, [])
            self.assertEqual(len(self.client.get(f"/api/chats/{chat_id}").json()), 4)

    def test_steering_is_gated_by_the_chat_provider_capability(self):
        manager = self.backend.claude_manager
        claude_chat, other_chat = self.create_chat(), self.create_chat()
        jobs = {}
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET provider = 'antigravity' WHERE id = ?", (other_chat,))
            for name, chat_id in (("claude", claude_chat), ("antigravity", other_chat)):
                jobs[name] = str(uuid.uuid4())
                db.execute(
                    "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, runner, runtime_generation) "
                    "VALUES (?, ?, 'running', ?, ?, ?)",
                    (jobs[name], chat_id, os.getpid(), name, manager.generation),
                )
            db.commit()
        responses = {
            name: self.client.post(f"/api/chat/jobs/{job_id}/steer", json={
                "request_id": str(uuid.uuid4()), "text": "guida",
            }) for name, job_id in jobs.items()
        }
        # Claude reaches the runtime check; Antigravity is refused by capability.
        self.assertEqual(responses["claude"].status_code, 409)
        self.assertEqual(responses["antigravity"].status_code, 409)
        self.assertNotEqual(responses["claude"].json()["error"], responses["antigravity"].json()["error"])

    def start_queue_turn(self, chat_id, release, mode="agent"):
        async def wait(_options):
            while not release.is_set():
                await asyncio.sleep(0.01)

        FakeClient.script = [
            UserMessage([], uuid="prompt-uuid"), wait,
            AssistantMessage([TextBlock("ok")], "claude-test"),
            ResultMessage("success", False, chat_id, result="ok"),
        ]
        permissions = list(self.backend.CHAT_MODE_PERMISSIONS[mode])
        response = self.client.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": "primo", "mode": mode, "async": "true",
            "permissions": json.dumps(permissions), "request_id": str(uuid.uuid4()),
        })
        self.assertEqual(response.status_code, 202, response.text)
        job_id = response.json()["job_id"]
        self.wait_until(lambda: job_id in self.backend.claude_manager.clients)
        return job_id

    def wait_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "condition not reached")
            time.sleep(0.01)

    def enqueue(self, chat_id, text):
        item_id = str(uuid.uuid4())
        response = self.client.post(f"/api/chats/{chat_id}/queue", json={
            "request_id": item_id, "text": text,
        })
        self.assertEqual(response.status_code, 202, response.text)
        return item_id

    def queue_statuses(self, chat_id):
        items = self.client.get(f"/api/chats/{chat_id}/queue").json()["items"]
        return [item["status"] for item in items]

    def test_queued_messages_run_in_order_with_the_saved_settings(self):
        chat_id, release = self.create_chat(), threading.Event()
        self.addCleanup(release.set)
        self.start_queue_turn(chat_id, release)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET reasoning_effort = 'high' WHERE id = ?", (chat_id,))
            db.commit()
        items = [self.enqueue(chat_id, "secondo"), self.enqueue(chat_id, "terzo")]
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET reasoning_effort = 'low' WHERE id = ?", (chat_id,))
            db.commit()
        self.assertEqual(self.queue_statuses(chat_id), ["queued", "queued"])
        release.set()
        self.wait_until(lambda: self.queue_statuses(chat_id) == ["completed", "completed"])
        self.assertEqual(FakeClient.prompts, ["primo", "secondo", "terzo"])
        self.assertEqual([options.effort for options in FakeClient.created[-2:]], ["high", "high"])
        queue = self.client.get(f"/api/chats/{chat_id}/queue").json()["items"]
        self.assertEqual([item["message_id"] for item in queue], ["prompt-uuid"] * 2)
        with self.backend.DATABASE_SCOPE.open():
            runner = self.backend.get_db().execute(
                "SELECT runner FROM chat_jobs WHERE id = ?", (items[0],),
            ).fetchone()["runner"]
        self.assertEqual(runner, "claude")

    def test_failed_queued_turn_is_marked_failed_after_acceptance(self):
        chat_id, release = self.create_chat(), threading.Event()
        self.addCleanup(release.set)
        self.start_queue_turn(chat_id, release)
        self.enqueue(chat_id, "secondo")
        FakeClient.script = [
            UserMessage([], uuid="second-uuid"),
            ResultMessage("error", True, chat_id, errors=["limit"]),
        ]
        release.set()
        self.wait_until(lambda: self.queue_statuses(chat_id) == ["failed"])

    def test_abort_cancels_undelivered_queue(self):
        chat_id, release = self.create_chat(), threading.Event()
        self.addCleanup(release.set)
        job_id = self.start_queue_turn(chat_id, release)
        self.enqueue(chat_id, "secondo")
        FakeClient.script[-1].terminal_reason = "aborted_streaming"
        response = self.client.post(f"/api/chat/jobs/{job_id}/abort", json={})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(self.queue_statuses(chat_id), ["cancelled"])

    def test_queue_waits_for_a_pending_plan(self):
        chat_id, release = self.create_chat(), threading.Event()
        self.addCleanup(release.set)
        job_id = self.start_queue_turn(chat_id, release, mode="plan")
        self.enqueue(chat_id, "secondo")
        release.set()
        self.wait_until(
            lambda: self.client.get(f"/api/chat/jobs/{job_id}").json()["status"] == "done",
        )
        self.backend.dispatch_next_queued_chat(chat_id)
        self.assertEqual(self.queue_statuses(chat_id), ["queued"])
        self.assertEqual(FakeClient.prompts, ["primo"])
        self.assertEqual(self.client.post("/api/chat/plan/cancel", json={}).status_code, 200)
        self.wait_until(lambda: self.queue_statuses(chat_id) == ["completed"])
        self.assertEqual(FakeClient.prompts, ["primo", "secondo"])

    def test_history_projects_transcript_without_archived_usage(self):
        chat_id = self.create_chat()
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Riassunto", 1_700_000_000_000,
                                                 custom_title="Titolo", cwd="/tmp")
        self.write_session(chat_id, [
            ("u1", "2026-01-01T10:00:00.000Z"), ("b1", "2026-01-01T10:00:01.000Z"),
            ("u2", "2026-01-01T10:01:00.000Z"), ("b2", "2026-01-01T10:01:01.000Z"),
            ("u3", "2026-01-01T10:02:00.000Z"), ("b3", "2026-01-01T10:02:01.000Z"),
            ("u4", "2026-01-01T10:03:00.000Z"), ("b4", "2026-01-01T10:03:01.000Z"),
        ])
        assistant = lambda text, thinking=None: {"model": "claude-test", "content": (
            [{"type": "thinking", "thinking": thinking}] if thinking else []
        ) + [{"type": "text", "text": text}]}
        fake_sdk.messages[chat_id] = [
            SessionMessage("user", "u1", chat_id, {"content": "primo"}),
            SessionMessage("assistant", "b1", chat_id, assistant("uno", "rifletto")),
            SessionMessage("user", "u2", chat_id, {"content": [{"type": "text", "text": "secondo"}]}),
            SessionMessage("assistant", "b2", chat_id, assistant("due")),
            SessionMessage("user", "u3", chat_id, {"content": "dalla CLI"}),
            SessionMessage("assistant", "b3", chat_id, assistant("tre")),
            SessionMessage("user", "u4", chat_id, {"content": "quarto"}),
            SessionMessage("user", "tool", chat_id, {"content": [
                {"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}),
            SessionMessage("assistant", "b4", chat_id, assistant("quattro")),
        ]
        response = self.client.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200)
        messages = response.json()
        self.assertEqual([message["role"] for message in messages],
                         ["user", "thought", "bot", "user", "bot", "user", "bot", "user", "bot"])
        self.assertEqual(messages[0]["ts"], "2026-01-01T10:00:00.000Z")
        bots = [message for message in messages if message["role"] == "bot"]
        self.assertTrue(all("usage" not in message for message in bots))
        self.assertTrue(all(message["model"] == "claude-test" for message in bots))
        self.assertEqual(self.client.get("/api/statistics/claude/local").status_code, 404)

    def test_sent_files_are_downloadable_live_and_in_history(self):
        chat_id = self.create_chat()
        work = Path(self.home.name) / "lavoro"
        work.mkdir()
        (work / "relazione è.txt").write_text("contenuto", encoding="utf-8")
        (Path(self.home.name) / "segreto.txt").write_text("no", encoding="utf-8")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET working_directory = ? WHERE id = ?", (str(work), chat_id))
            db.commit()
        results = {}

        async def send(options):
            handler = options.mcp_servers["bureau"]["send_file"]
            for key, path in (("ok", "relazione è.txt"), ("outside", "../segreto.txt"),
                              ("missing", "assente.txt"), ("directory", "."), ("invalid", None)):
                results[key] = await handler({"path": path})

        FakeClient.script = [send, ResultMessage("success", False, chat_id, result="ok")]
        job = self.wait_for_job(self.send(chat_id, mode="accept_edits")[0])
        self.assertEqual(FakeClient.created[-1].disallowed_tools, ["PushNotification"])
        self.assertEqual(
            {key for key, result in results.items() if result.get("is_error")},
            {"outside", "missing", "directory", "invalid"},
        )
        [file] = job["progress"]["files"]
        self.assertEqual((file["name"], file["size"]), ("relazione è.txt", 9))
        # La copia non segue le modifiche successive dell'originale.
        (work / "relazione è.txt").write_text("cambiato", encoding="utf-8")
        response = self.client.get(file["url"])
        self.assertEqual((response.status_code, response.text), (200, "contenuto"))
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertEqual(response.headers["content-type"], "application/octet-stream")
        self.assertEqual(self.client.get(
            f"/api/chats/{chat_id}/files/{'0' * 32}").status_code, 404)

        fork_id = str(uuid.uuid4())
        call = {"content": [{"type": "tool_use", "id": "t1", "name": "mcp__bureau__send_file",
                             "input": {"path": "relazione è.txt"}}]}
        result = {"content": [{"type": "tool_result", "tool_use_id": "t1",
                               "content": results["ok"]["content"]}]}
        for session_id in (chat_id, fork_id):
            fake_sdk.sessions[session_id] = SessionInfo(session_id, "File", 1_700_000_000_000)
            self.write_session(session_id, [("a1", "2026-01-01T10:00:00.000Z"),
                                            ("u1", "2026-01-01T10:00:01.000Z")])
            fake_sdk.messages[session_id] = [
                SessionMessage("assistant", "a1", session_id, call),
                SessionMessage("user", "u1", session_id, result),
            ]
            messages = self.backend.read_claude_chat(session_id)["messages"]
            self.assertEqual([(item["role"], item["file"]) for item in messages], [("file", file)])
        # Un file inviato da un subagent non compare nel transcript principale.
        fake_sdk.messages[chat_id] = []
        messages = self.backend.read_claude_chat(chat_id)["messages"]
        self.assertEqual([item["file"] for item in messages], [file])
        self.assertEqual(self.client.delete(
            f"/api/chats/{chat_id}", headers={"X-Bureau-Request": "1"}).status_code, 200)
        self.assertEqual(self.client.get(file["url"]).status_code, 404)
        messages = self.backend.read_claude_chat(fork_id)["messages"]
        self.assertEqual(messages[0]["file"], {"name": file["name"], "url": file["url"]})

    def test_browser_is_offered_only_when_enabled_and_outside_ask_and_plan(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
        headers = {"X-Bureau-Request": "1"}

        def offered(mode, permissions='["all"]'):
            self.wait_for_job(self.send(chat_id, mode=mode, permissions=permissions)[0])
            return "chrome" in FakeClient.created[-1].extra_args

        self.assertEqual(self.client.get("/api/claude/browser").json(), {"enabled": False})
        self.assertFalse(offered("agent"))
        self.assertEqual(self.client.put(
            "/api/claude/browser", json={"enabled": "1"}, headers=headers).status_code, 400)
        self.assertEqual(self.client.put(
            "/api/claude/browser", json={"enabled": True}, headers=headers).json(),
            {"enabled": True})
        self.assertTrue(offered("agent"))
        self.assertFalse(offered("ask", "[]"))
        self.assertFalse(offered("plan"))

    def test_suggestion_follows_the_turn_until_the_next_one(self):
        manager = self.backend.claude_manager
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
        clients, closed, published = [], [], []

        def client(options, on_suggestion, _logger):
            clients.append(FakeClient(options, on_suggestion))
            return clients[-1]

        async def disconnect(instance):
            closed.append(instance)

        def status():
            return self.client.get(f"/api/chats/{chat_id}/usage-status").json()["suggestion"]

        def run(mode="agent"):
            job = self.wait_for_job(self.send(chat_id, mode=mode)[0])
            self.assertEqual(job["status"], "done", job)

        async def suggest(text):
            task = manager.suggestion_tasks[chat_id]
            clients[-1].on_suggestion(text)
            await task

        with patch("providers.claude.runtime.suggestion_client", new=client), \
                patch.object(FakeClient, "disconnect", new=disconnect), \
                patch.object(manager, "publish_suggestion",
                             new=lambda *values: published.append(values)):
            run()
            self.assertEqual(clients[-1].options.extra_args["prompt-suggestions"], "true")
            # Il turno è concluso, ma il client attende il suggerimento.
            self.assertEqual((closed, status()), ([], None))
            manager.run(lambda: suggest(" esegui i test "))
            self.assertEqual(status(), "esegui i test")
            self.assertEqual(published, [(chat_id, "esegui i test")])
            self.assertEqual(closed, clients)
            run()
            self.assertIsNone(status())
            # Un nuovo turno chiude il client ancora in attesa.
            run()
            self.assertEqual(closed, clients[:2])
            manager.run(lambda: manager.settle(chat_id))
            self.assertEqual(closed, clients)
            run("plan")
            self.assertEqual(len(clients), 3)
            self.client.put("/api/claude/suggestions", json={"enabled": False},
                            headers={"X-Bureau-Request": "1"})
            chat_id = self.create_chat()
            FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
            run()
            self.assertEqual(len(clients), 3)

    def test_bureau_tools_are_limited_to_operating_modes(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
        for mode, permissions, offered in (
            ("ask", "[]", False), ("agent", '["all"]', True), ("auto", '["all"]', True),
        ):
            with self.subTest(mode=mode):
                job = self.wait_for_job(self.send(chat_id, mode=mode, permissions=permissions)[0])
                self.assertEqual(job["status"], "done", job)
                servers = getattr(FakeClient.created[-1], "mcp_servers", {})
                self.assertEqual("bureau" in servers, offered)

    def test_notify_tool_reports_delivery_and_limits(self):
        from providers.claude.models import ClaudeChatRequest
        from providers.claude.tools import MAX_NOTIFICATIONS, bureau_server

        delivered, reachable = [], [False]

        def push(chat_id, message):
            if reachable[0]:
                delivered.append(message)
            return reachable[0]

        async def exercise():
            notify = bureau_server(
                ClaudeChatRequest("chat", True, "auto", "agent", self.home.name),
                None, share_file=None, push_message=push, logger=self.backend.LOGGER,
            )["notify"]
            first = [await notify({"message": " "}), await notify({"message": "ciao"})]
            reachable[0] = True
            return first, [await notify({"message": "ciao"}) for _ in range(MAX_NOTIFICATIONS)]

        first, later = asyncio.run(exercise())
        self.assertTrue(all(result["is_error"] for result in first))
        self.assertEqual(len(delivered), MAX_NOTIFICATIONS - 1)
        self.assertTrue(later[-1]["is_error"])

    def test_history_distinguishes_task_notifications_from_user_messages(self):
        chat_id = self.create_chat()
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Riassunto", 1_700_000_000_000)
        self.write_session(chat_id, [("b1", "2026-01-01T10:00:00Z"),
                                     ("u1", "2026-01-01T10:00:02Z")])
        path = self.projects / "-progetto" / f"{chat_id}.jsonl"
        with path.open("a", encoding="utf-8") as transcript:
            transcript.write(json.dumps({
                "uuid": "notification", "timestamp": "2026-01-01T10:00:01Z",
                "origin": {"kind": "task-notification"}, "promptSource": "system",
            }) + "\n")
        text = (
            "<task-notification>\n<task-id>shell-1</task-id>\n"
            "<tool-use-id>toolu_1</tool-use-id>\n<output-file>/tmp/shell-1.output</output-file>\n"
            "<status>stopped</status>\n<summary>Command \"a 2&gt;&amp;1\" ended</summary>\n"
            "<note>Check the output.</note>\n</task-notification>"
        )
        details = 'Command "a 2>&1" ended\n\nCheck the output.\n\nOutput: `/tmp/shell-1.output`'
        fake_sdk.messages[chat_id] = [
            SessionMessage("assistant", "b1", chat_id, {"content": [
                {"type": "text", "text": "Attendo il risultato."}]}),
            SessionMessage("user", "notification", chat_id, {"content": text}),
            SessionMessage("user", "u1", chat_id, {"content": text}),
        ]

        response = self.client.get(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200)
        messages = response.json()
        self.assertEqual([message["role"] for message in messages], ["bot", "status", "user"])
        self.assertEqual(messages[1]["status_title"], "Claude task notification")
        self.assertEqual(messages[1]["content"], f"**Stopped**\n\n{details}")
        self.assertEqual(messages[1]["ts"], "2026-01-01T10:00:01Z")
        self.assertEqual(messages[2]["content"], text)
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual(italian[1]["status_title"], "Notifica attività Claude")
        self.assertEqual(italian[1]["content"], f"**Interrotta**\n\n{details}")
        self.assertEqual(italian[2]["content"], text)

    def test_task_notification_text_keeps_unrecognized_content(self):
        from providers.claude.models import claude_task_notification

        def render(text):
            return claude_task_notification(text, lambda key: key.rsplit(".", 1)[-1])

        self.assertEqual(render("Plain text"), "Plain text")
        empty = "<task-notification>\n</task-notification>"
        self.assertEqual(render(empty), empty)
        self.assertEqual(
            render("<task-notification>\n<status>paused</status>\n<event>Line</event>\n"
                   "</task-notification>\nRead the output."),
            "**paused**\n\nLine\nRead the output.",
        )

    def test_history_shows_slash_commands_with_their_local_output(self):
        chat_id = self.create_chat()
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Comandi", 1_700_000_000_000)
        self.write_session(chat_id, [("u1", "2026-01-01T10:00:00Z")])
        path = self.projects / "-progetto" / f"{chat_id}.jsonl"
        with path.open("a", encoding="utf-8") as transcript:
            for uuid_, content in (
                ("o1", "<local-command-stdout>\x1b[1mSession\x1b[22m: 64%\nWeek: 15%"
                       "</local-command-stdout>"),
                ("o2", "<local-command-stdout></local-command-stdout>"),
            ):
                transcript.write(json.dumps({
                    "uuid": uuid_, "parentUuid": "u1", "type": "system",
                    "subtype": "local_command", "content": content,
                    "timestamp": "2026-01-01T10:00:01Z",
                }) + "\n")
        quoted = "Cosa vuol dire <command-name>/usage</command-name>?"
        fake_sdk.messages[chat_id] = [
            SessionMessage("user", "u1", chat_id, {"content": (
                "<command-name>/usage</command-name>\n"
                "   <command-message>usage</command-message>\n"
                "   <command-args></command-args>")}),
            SessionMessage("user", "u2", chat_id, {"content": (
                "<command-message>code-review</command-message>\n"
                "<command-name>/code-review</command-name>\n"
                "<command-args>high\nsolo auth</command-args>")}),
            SessionMessage("user", "u3", chat_id, {"content":
                "<local-command-stderr>Errore</local-command-stderr>"}),
            SessionMessage("user", "u4", chat_id, {"content": quoted}),
        ]

        messages = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual([(item["role"], item["content"]) for item in messages], [
            ("user", "/usage"), ("bot", "Session: 64%\nWeek: 15%"),
            ("user", "/code-review high\nsolo auth"), ("bot", "Errore"),
            ("user", quoted),
        ])
        self.assertEqual(messages[1]["ts"], "2026-01-01T10:00:01Z")

    def test_history_groups_subagent_messages_with_parent_tool(self):
        chat_id = self.create_chat()
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Subagent", 1_700_000_000_000)
        self.write_session(chat_id, [("tool-parent", "2026-01-01T10:00:00Z")])
        fake_sdk.messages[chat_id] = [
            SessionMessage("assistant", "tool-parent", chat_id, {"content": [
                {"type": "tool_use", "id": "agent-call", "name": "Agent",
                 "input": {"description": "Review"}},
            ]}),
        ]
        fake_sdk.subagents[chat_id] = ["agent-1"]
        fake_sdk.subagents[(chat_id, "agent-1")] = [
            SessionMessage("assistant", "agent-message", chat_id, {"content": [
                {"type": "text", "text": "Review completed"},
            ]}, parent_tool_use_id="agent-call"),
        ]
        messages = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual([message["role"] for message in messages], ["tool", "subagent"])
        self.assertEqual(messages[0]["data"]["toolName"], "Agent")
        self.assertEqual(messages[1]["parent_tool_use_id"], "agent-call")
        self.assertEqual(messages[1]["content"], "Review completed")

    def test_sidebar_rename_delete_and_cwd_lock(self):
        chat_id = str(uuid.uuid4())
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Dalla CLI", 1_700_000_000_000,
                                                 cwd="/tmp", created_at=1_690_000_000_000)
        self.write_session(chat_id, [("u1", "2026-01-01T10:00:00.000Z")])
        with patch.object(self.backend, "native_sessions", return_value=[]):
            chats = self.client.get("/api/chats").json()
        claude_chat = next(chat for chat in chats if chat["id"] == chat_id)
        self.assertEqual((claude_chat["provider"], claude_chat["title"]), ("claude", "Dalla CLI"))
        self.assertEqual(claude_chat["cwd"], "/tmp")
        isolated_env.select_chat(self.client, chat_id)
        response = self.client.post("/api/command", json={"command": "/cwd /tmp", "chat_id": chat_id})
        self.assertEqual(response.status_code, 409)
        browse = f"/api/directories?chat_id={chat_id}"
        self.assertIs(self.client.get(browse).json()["can_change"], False)
        with patch.object(self.backend.PROVIDER_REGISTRY.module("claude"),
                          "directory_change_allowed", return_value=True, create=True):
            self.assertIs(self.client.get(browse).json()["can_change"], True)
        response = self.client.put(f"/api/chats/{chat_id}/title", json={"title": "Nuovo"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_sdk.renamed, [(chat_id, "Nuovo")])
        response = self.client.delete(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_sdk.deleted, [chat_id])
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.get_db().execute(
                "SELECT 1 FROM chats WHERE id = ?", (chat_id,)).fetchone())

    def test_last_message_date_ignores_records_added_by_resuming(self):
        project = self.projects / "project-key"
        project.mkdir(parents=True, exist_ok=True)
        message = {"type": "assistant", "timestamp": "2023-11-01T10:00:00.000Z"}
        # Larger than a block, so the message is not in the last one read.
        service = [{"type": "cost-state", "data": "x" * 70_000},
                   {"type": "system", "timestamp": "2023-11-05T10:00:00.000Z"}]
        expected = {}
        for entries, date in (([message, *service], "2023-11-01T10:00:00.000Z"),
                              (service, "2023-11-14T22:13:20.000Z")):
            chat_id = str(uuid.uuid4())
            expected[chat_id] = date
            fake_sdk.sessions[chat_id] = SessionInfo(
                chat_id, "Vecchia", 1_700_000_000_000, cwd="/tmp")
            (project / f"{chat_id}.jsonl").write_text(
                "".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
        with patch.object(self.backend, "native_sessions", return_value=[]):
            chats = {item["id"]: item for item in self.client.get("/api/chats").json()}
        for chat_id, date in expected.items():
            self.assertEqual(chats[chat_id]["last_message_at"], date)
            self.assertEqual(self.backend.read_claude_chat(chat_id)["last_message_at"], date)

    def test_directory_is_read_from_transcript_when_sdk_misses_it(self):
        chat_id = str(uuid.uuid4())
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Immagine", 1_700_000_000_000)
        project = self.projects / "project-key"
        project.mkdir(parents=True, exist_ok=True)
        (project / f"{chat_id}.jsonl").write_text("\n".join((
            json.dumps({"type": "queue-operation"}),
            json.dumps({"type": "user", "message": {"content": "x" * 70_000}, "cwd": "/tmp"}),
        )) + "\n", encoding="utf-8")
        with patch.object(self.backend, "native_sessions", return_value=[]):
            chats = self.client.get("/api/chats").json()
        self.assertEqual(next(item for item in chats if item["id"] == chat_id)["cwd"], "/tmp")
        module = self.backend.PROVIDER_REGISTRY.module("claude")
        self.assertEqual(module.notification_metadata(chat_id)["cwd"], "/tmp")
        self.assertEqual(module.copy_details(chat_id, None)[0], "/tmp")
        self.assertEqual(self.backend.read_claude_chat(chat_id)["cwd"], "/tmp")

    def test_untitled_native_session_leaves_display_fallback_to_ui(self):
        chat_id = str(uuid.uuid4())
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "", 1_700_000_000_000)
        with patch.object(self.backend, "native_sessions", return_value=[]):
            chats = self.client.get("/api/chats").json()
        chat = next(item for item in chats if item["id"] == chat_id)
        self.assertEqual(chat["title"], "")
        self.assertEqual(
            self.backend.PROVIDER_REGISTRY.module("claude")
            .notification_metadata(chat_id)["title"], "",
        )
        fake_sdk.sessions[chat_id].custom_title = "Senza titolo"
        with patch.object(self.backend, "native_sessions", return_value=[]):
            chats = self.client.get("/api/chats").json()
        self.assertEqual(
            next(item for item in chats if item["id"] == chat_id)["title"],
            "Senza titolo",
        )

    def test_copy_forks_claude_chat_into_another_working_directory(self):
        self.check_copy_into_another_directory()

    def test_copy_works_after_source_directory_was_moved(self):
        self.check_copy_into_another_directory(source_exists=False)

    def check_copy_into_another_directory(self, source_exists=True):
        # Non "bureau": su filesystem case-insensitive coincide con la cartella dati Bureau.
        source = Path(self.home.name) / "origine-copia"
        target = Path(self.home.name) / "origine-copia-ui"
        if source_exists:
            source.mkdir()
        target.mkdir()
        chat_id = self.create_chat()
        fake_sdk.sessions[chat_id] = SessionInfo(
            chat_id, "Titolo", 1_700_000_000_000, cwd=str(source),
        )
        original_dir = self.projects / "-bureau"
        original_dir.mkdir()
        original_path = original_dir / f"{chat_id}.jsonl"
        original_path.write_text(json.dumps({
            "type": "user", "uuid": "source-message", "cwd": str(source),
            "message": {"content": "richiesta"},
        }) + "\n", encoding="utf-8")
        copied_id = str(uuid.uuid4())

        def fake_fork(session_id, directory, title):
            self.assertEqual((session_id, directory, title), (chat_id, str(source), "Titolo"))
            (original_dir / f"{copied_id}.jsonl").write_text(
                json.dumps({
                    "type": "user", "uuid": "fork-message", "cwd": str(source),
                    "message": {"content": "richiesta"},
                }) + "\n",
                encoding="utf-8",
            )
            return types.SimpleNamespace(session_id=copied_id)

        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET title = 'Titolo', working_directory = ?, "
                "permissions = '[\"all\"]', mode = 'agent', model = 'opus' "
                "WHERE id = ?",
                (str(source), chat_id),
            )
            db.commit()
        with patch.object(fake_sdk, "fork_session", side_effect=fake_fork, create=True), \
                patch.object(fake_sdk, "project_key_for_directory",
                             side_effect=lambda _directory: "-bureau-ui", create=True):
            response = self.client.post(
                f"/api/chats/{chat_id}/copy",
                json={"cwd": "../origine-copia-ui" if source_exists else str(target)},
            )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual((response.json()["chat_id"], response.json()["cwd"]),
                         (copied_id, str(target)))
        self.assertTrue(original_path.is_file())
        self.assertFalse((original_dir / f"{copied_id}.jsonl").exists())
        copied_path = self.projects / "-bureau-ui" / f"{copied_id}.jsonl"
        self.assertNotIn(b"\r\n", copied_path.read_bytes())
        copied_entries = [json.loads(line) for line in copied_path.read_text().splitlines()]
        self.assertEqual(copied_entries[0]["cwd"], str(target))
        with self.backend.DATABASE_SCOPE.open():
            copied = self.backend.get_db().execute(
                "SELECT title, provider, working_directory, permissions, model, mode "
                "FROM chats WHERE id = ?", (copied_id,),
            ).fetchone()
        self.assertEqual(tuple(copied), (
            "Titolo", "claude", str(target), '["all"]', "opus", "agent",
        ))

    def test_copy_claude_in_current_directory_sets_distinct_native_title(self):
        chat_id = self.create_chat()
        directory = Path(self.home.name).resolve()
        project = self.projects / "-same-directory"
        project.mkdir()
        original = project / f"{chat_id}.jsonl"
        original.write_text('{"type":"user","message":{"content":"ciao"}}\n')
        fake_sdk.sessions[chat_id] = SessionInfo(
            chat_id, "Titolo originale", 1_700_000_000_000, cwd=str(directory),
        )
        copied_id = str(uuid.uuid4())

        def fake_fork(session_id, directory, title):
            self.assertEqual(session_id, chat_id)
            self.assertEqual(title, "Copy: Titolo originale")
            (project / f"{copied_id}.jsonl").write_text(original.read_text())
            return types.SimpleNamespace(session_id=copied_id)

        with patch.object(fake_sdk, "fork_session", side_effect=fake_fork, create=True), \
                patch.object(fake_sdk, "project_key_for_directory",
                             return_value="-same-directory", create=True):
            response = self.client.post(
                f"/api/chats/{chat_id}/copy", json={"cwd": "."},
            )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["title"], "Copy: Titolo originale")
        self.assertEqual(response.json()["cwd"], str(directory))
        self.assertTrue(original.is_file())
        self.assertTrue((project / f"{copied_id}.jsonl").is_file())

    def test_fork_to_directory_accepts_aliased_session_path(self):
        # Regressione: session_file può restituire un alias (nome breve 8.3,
        # symlink, "..") del file creato sotto la radice progetti risolta.
        from providers.claude import history

        directory = Path(self.home.name).resolve()
        project = self.projects / "-alias"
        project.mkdir()
        copied_id = str(uuid.uuid4())
        copied = project / f"{copied_id}.jsonl"
        copied.write_bytes(b'{"type":"user"}\n')
        aliased = self.projects / "-alias" / ".." / "-alias" / f"{copied_id}.jsonl"

        with patch.object(fake_sdk, "fork_session", create=True,
                          return_value=types.SimpleNamespace(session_id=copied_id)), \
                patch.object(fake_sdk, "project_key_for_directory",
                             return_value="-alias", create=True):
            result = history.fork_to_directory(
                "origine", directory, directory, "Copia",
                valid_session=lambda _value: True,
                session_file=lambda _value: aliased,
                projects_dir=self.projects,
                logger=self.backend.LOGGER,
            )
        self.assertEqual(result, copied_id)
        self.assertEqual(copied.read_bytes(), b'{"type":"user"}\n')

    def test_receive_transferred_claude_chat_rewrites_working_directory(self):
        token = "claude-transfer-secret-" + "x" * 40
        chat_id = str(uuid.uuid4())
        original_directory = str(Path(self.home.name) / "origine")
        transcript = "\n".join(json.dumps(entry) for entry in (
            {
                "type": "user", "uuid": "user-1", "sessionId": chat_id,
                "cwd": original_directory,
                "message": {"role": "user", "content": "Ciao"},
            },
            {
                "type": "assistant", "uuid": "assistant-1", "sessionId": chat_id,
                "cwd": original_directory,
                "message": {"role": "assistant", "content": "Salve"},
            },
        )) + "\n"
        payload = {
            "version": 3, "provider": "claude", "chat_id": chat_id,
            "title": "Chat Claude",
            "source_host": "sender",
        }
        metadata = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        target_directory = str(self.backend.CONFIG_DIR.resolve() / "bureau@sender")
        token_patch = patch.object(
            self.backend.CHAT_TRANSFER_SERVICE, "token_env", token,
        )
        project_key_patch = patch.object(
            fake_sdk, "project_key_for_directory", return_value="-destinazione",
            create=True,
        )
        with token_patch, project_key_patch:
            response = self.client.post(
                "https://bureau.example/api/chat-transfers", content=gzip.compress(transcript.encode()),
                headers={**{"Authorization": f"Bearer {token}",
                         "X-Bureau-Transfer-Metadata": metadata}, "Content-Type": "application/gzip"},
            )
        self.assertEqual(response.status_code, 201, response.json())
        imported_path = self.projects / "-destinazione" / f"{chat_id}.jsonl"
        imported = [json.loads(line) for line in imported_path.read_text().splitlines()]
        self.assertEqual([entry["cwd"] for entry in imported], [target_directory] * 2)
        self.assertEqual(
            [entry["message"]["content"] for entry in imported],
            ["Ciao", "Salve"],
        )
        self.assertFalse((imported_path.parent / chat_id).exists())
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT provider, working_directory, mode FROM chats WHERE id = ?",
                (chat_id,),
            ).fetchone()
        self.assertEqual(tuple(row), ("claude", target_directory, "agent"))

    def test_send_claude_chat_transfers_fork_and_removes_temporary_source_copy(self):
        self.check_send_from_directory(Path(self.home.name).resolve())

    def test_send_claude_chat_works_after_source_directory_was_moved(self):
        self.check_send_from_directory(Path(self.home.name).resolve() / "spostata")

    def check_send_from_directory(self, source_directory):
        chat_id = self.create_chat()
        project = self.projects / "-progetto"
        project.mkdir(exist_ok=True)
        original_path = project / f"{chat_id}.jsonl"
        original_path.write_text(json.dumps({
            "type": "user", "uuid": "original", "cwd": str(source_directory),
            "message": {"role": "user", "content": "Ciao"},
        }) + "\n", newline="\n")
        fake_sdk.sessions[chat_id] = SessionInfo(
            chat_id, "Chat originale", 1_700_000_000_000, cwd=str(source_directory),
        )
        staging_id = str(uuid.uuid4())
        staging_transcript = json.dumps({
            "type": "user", "uuid": "fork", "sessionId": staging_id,
            "cwd": str(source_directory),
            "message": {"role": "user", "content": "Ciao"},
        }) + "\n"

        def fake_fork(session_id, directory, title):
            self.assertEqual((session_id, directory, title), (
                chat_id, str(source_directory), "Chat originale",
            ))
            (project / f"{staging_id}.jsonl").write_text(staging_transcript, newline="\n")
            return types.SimpleNamespace(session_id=staging_id)

        def fake_delete(session_id, directory=None):
            fake_sdk.deleted.append(session_id)
            (project / f"{session_id}.jsonl").unlink()

        with patch.object(
            self.backend.CHAT_TRANSFER_SERVICE, "token_env", "c" * 64,
        ), \
                patch.object(self.backend, "send_chat_transfer_request",
                             return_value={"chat_id": staging_id}) as send, \
                patch.object(fake_sdk, "fork_session", side_effect=fake_fork, create=True), \
                patch.object(fake_sdk, "delete_session", side_effect=fake_delete):
            response = self.client.post(
                f"/api/chats/{chat_id}/send", json={"host": "destinazione.example"},
            )
        self.assertEqual(response.status_code, 200, response.json())
        host, payload, transcript = send.call_args.args
        self.assertEqual(host, "destinazione.example")
        self.assertEqual(payload["provider"], "claude")
        self.assertEqual(payload["chat_id"], staging_id)
        self.assertEqual(transcript, staging_transcript.encode())
        self.assertEqual(fake_sdk.deleted, [staging_id])
        self.assertTrue(original_path.is_file())
        self.assertFalse((project / f"{staging_id}.jsonl").exists())

    def test_copy_rejects_studio_chats_and_missing_directories(self):
        cli_chat = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) "
                "VALUES (?, 'Studio', '2026-01-01T00:00:00Z', 'studio')", (cli_chat,),
            )
            db.commit()
        response = self.client.post(
            f"/api/chats/{cli_chat}/copy", json={"cwd": str(self.home.name)},
        )
        self.assertEqual(response.status_code, 409)

        chat_id = self.create_chat()
        self.write_session(chat_id, [("u1", "2026-01-01T10:00:00.000Z")])
        fake_sdk.sessions[chat_id] = SessionInfo(
            chat_id, "Chat", 1_700_000_000_000, cwd=str(Path.cwd()),
        )
        response = self.client.post(
            f"/api/chats/{chat_id}/copy", json={"cwd": "/directory/inesistente"},
        )
        self.assertEqual(response.status_code, 400)

    def test_model_catalog_and_images(self):
        response = self.client.post("/api/command", json={"command": "/model", "provider": "claude"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["models"], ["auto", "opus", "sonnet", "haiku"])
        options = response.json()["model_options"]
        self.assertEqual(options["opus"]["label"], "Opus Test")
        self.assertNotIn("label", options["sonnet"])
        self.assertEqual(
            [item["name"] for item in response.json()["commands"]],
            ["/compact", "/context", "/pdf"],
        )
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
        job_id, response = self.send(chat_id, files={"files": ("foto.png", b"\x89PNG")})
        self.assertEqual(response.status_code, 202)
        self.wait_for_job(job_id)
        content = FakeClient.prompts[-1]["message"]["content"]
        self.assertEqual(content[0]["source"]["media_type"], "image/png")
        self.assertEqual(content[-1], {"type": "text", "text": "ciao"})
        job_id, response = self.send(chat_id, files={"files": ("doc.pdf", b"%PDF")})
        self.assertEqual(response.status_code, 202)
        self.wait_for_job(job_id)
        content = FakeClient.prompts[-1]["message"]["content"]
        self.assertEqual(content[0]["type"], "document")
        self.assertEqual(content[0]["source"]["media_type"], "application/pdf")
        _, response = self.send(chat_id, files={"files": ("foto.avif", b"AVIF")})
        self.assertEqual(response.status_code, 400)

    def test_reasoning_effort_is_validated_persisted_and_sent_to_sdk(self):
        catalog = self.client.post(
            "/api/command", json={"command": "/model", "provider": "claude"},
        ).json()
        self.assertIn("xhigh", catalog["model_options"]["auto"]["supported_reasoning_efforts"])
        chat_id = self.create_chat()
        response = self.client.put(
            f"/api/chats/{chat_id}/reasoning-effort", json={"reasoning_effort": "xhigh"},
        )
        self.assertEqual(response.status_code, 200)
        FakeClient.script = [ResultMessage("success", False, chat_id, result="ok")]
        job_id, response = self.send(chat_id)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait_for_job(job_id)["status"], "done")
        self.assertEqual(FakeClient.created[-1].effort, "xhigh")
        _, response = self.send(chat_id, reasoning_effort="invalid")
        self.assertEqual(response.status_code, 400)
        response = self.client.put(
            f"/api/chats/{chat_id}/reasoning-effort", json={"reasoning_effort": None},
        )
        self.assertEqual(response.status_code, 200)

    def test_plan_requires_approval_and_runs_in_agent_mode_after_approval(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="Plan")]
        job_id, response = self.send(chat_id, mode="plan")
        self.assertEqual(response.status_code, 202)
        job = self.wait_for_job(job_id)
        self.assertTrue(job["result"]["pending_plan"])
        self.assertEqual(FakeClient.created[-1].permission_mode, "plan")
        self.assertTrue(FakeClient.created[-1].strict_mcp_config)
        self.assertNotIn("Write", FakeClient.created[-1].tools)
        self.assertNotIn("ExitPlanMode", FakeClient.created[-1].tools)
        _, blocked = self.send(chat_id)
        self.assertEqual(blocked.status_code, 409)
        job_id = str(uuid.uuid4())
        response = self.client.post("/api/chat/plan/approve", json={
            "chat_id": chat_id, "async": True, "request_id": job_id,
        })
        self.assertEqual(response.status_code, 202)
        job = self.wait_for_job(job_id)
        self.assertFalse(job["result"]["pending_plan"])
        self.assertEqual(FakeClient.created[-1].permission_mode, "bypassPermissions")

    def test_interrupted_plan_approval_clears_pending_plan_and_allows_next_message(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="Plan")]
        plan_id, _ = self.send(chat_id, mode="plan")
        self.assertEqual(self.wait_for_job(plan_id)["status"], "done")

        closed = asyncio.Event()

        async def stalled_response(_options):
            await closed.wait()

        async def disconnect(_client):
            closed.set()

        FakeClient.script = [stalled_response]
        with patch.object(FakeClient, "disconnect", disconnect):
            approval_id = str(uuid.uuid4())
            approved = self.client.post("/api/chat/plan/approve", json={
                "chat_id": chat_id, "async": True, "request_id": approval_id,
            })
            self.assertEqual(approved.status_code, 202, approved.json())
            with self.backend.DATABASE_SCOPE.open():
                row = self.backend.get_db().execute(
                    "SELECT pending_plan FROM chats WHERE id = ?", (chat_id,),
                ).fetchone()
            self.assertIsNone(row["pending_plan"])
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if approval_id in self.backend.claude_manager.clients:
                    break
                time.sleep(0.01)
            else:
                self.fail("Il client di approvazione Claude non è diventato attivo")
            aborted = self.client.post(
                f"/api/chat/jobs/{approval_id}/abort", json={},
                headers={"X-Bureau-Request": "1"},
            )
            self.assertEqual(aborted.status_code, 202, aborted.json())
            self.assertEqual(self.wait_for_job(approval_id)["status"], "cancelled")

        FakeClient.script = [ResultMessage("success", False, chat_id, result="Ripreso")]
        next_id, response = self.send(chat_id, "analizza gli allegati")
        self.assertEqual(response.status_code, 202, response.json())
        self.assertEqual(self.wait_for_job(next_id)["status"], "done")

    def test_empty_plan_does_not_block_chat(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="")]
        job_id, response = self.send(chat_id, mode="plan")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait_for_job(job_id)["status"], "error")
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT pending_plan FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
        self.assertFalse(row["pending_plan"])

    def test_plan_can_be_cancelled_without_starting_agent(self):
        chat_id = self.create_chat()
        FakeClient.script = [ResultMessage("success", False, chat_id, result="Plan")]
        job_id, response = self.send(chat_id, mode="plan")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait_for_job(job_id)["status"], "done")
        self.assertEqual(self.client.get(f"/api/chats/{chat_id}").status_code, 200)
        response = self.client.post("/api/chat/plan/cancel")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(FakeClient.created), 1)
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT pending_plan FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
        self.assertFalse(row["pending_plan"])

    def test_claude_question_is_delivered_through_job_interactions(self):
        chat_id = self.create_chat()
        replies = []
        async def question(options):
            replies.append(await options.can_use_tool("AskUserQuestion", {
                "questions": [{"question": "Choose", "options": [
                    {"label": "A", "description": "First"}, {"label": "B"},
                ], "multiSelect": True}, {"question": "Why?", "options": [
                    {"label": "Other"},
                ], "multiSelect": False}],
            }, None))
        FakeClient.script = [question, ResultMessage("success", False, chat_id, result="ok")]
        job_id, response = self.send(chat_id)
        self.assertEqual(response.status_code, 202)
        deadline = time.monotonic() + 5
        interaction = None
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/chat/jobs/{job_id}").json()
            interaction = next((item for item in job["interactions"] if item["status"] == "pending"), None)
            if interaction:
                break
            time.sleep(0.01)
        self.assertIsNotNone(interaction)
        self.assertEqual(interaction["payload"]["choice_descriptions"]["A"], "First")
        response = self.client.post(
            f"/api/chat/jobs/{job_id}/interactions/{interaction['id']}/resolve",
            json={"action": "answer", "answer": ["A", "B"], "freeform": False},
        )
        self.assertEqual(response.status_code, 200, response.text)
        second = None
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/chat/jobs/{job_id}").json()
            second = next((item for item in job["interactions"]
                           if item["status"] == "pending"), None)
            if second:
                break
            time.sleep(0.01)
        self.assertIsNotNone(second)
        first = next(item for item in job["interactions"] if item["id"] == interaction["id"])
        self.assertEqual(first["status"], "resolving")
        self.assertIsNone(first["delivered_at"])
        response = self.client.post(
            f"/api/chat/jobs/{job_id}/interactions/{second['id']}/resolve",
            json={"action": "answer", "answer": "Custom text", "freeform": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        job = self.wait_for_job(job_id)
        self.assertEqual(job["status"], "done")
        self.assertTrue(all(item["status"] == "resolved" for item in job["interactions"]))
        self.assertEqual(replies[0].updated_input["answers"], {
            "Choose": ["A", "B"], "Why?": "Custom text",
        })

    def test_question_failure_cannot_be_reported_as_success(self):
        chat_id = self.create_chat()
        async def invalid_question(options):
            try:
                await options.can_use_tool("AskUserQuestion", {"questions": []}, None)
            except RuntimeError:
                pass
        FakeClient.script = [
            invalid_question, ResultMessage("success", False, chat_id, result="ok"),
        ]
        job_id, response = self.send(chat_id)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait_for_job(job_id)["status"], "error")

    def test_rewind_forks_at_previous_message_and_preserves_original(self):
        chat_id = self.create_chat()
        first, answer, second = [str(uuid.uuid4()) for _ in range(3)]
        timestamp = "2026-01-01T10:00:00Z"
        self.write_session(chat_id, [(first, timestamp), (answer, timestamp), (second, timestamp)])
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Original", 1767261600000, cwd=str(Path.cwd()))
        fake_sdk.messages[chat_id] = [
            SessionMessage("user", first, chat_id, {"content": "first"}),
            SessionMessage("assistant", answer, chat_id, {"content": [{"type": "text", "text": "answer"}]}),
            SessionMessage("user", second, chat_id, {"content": "second"}),
        ]
        fork_id = str(uuid.uuid4())
        calls = []
        def fork(session_id, up_to_message_id):
            calls.append((session_id, up_to_message_id))
            self.write_session(fork_id, [(str(uuid.uuid4()), timestamp)])
            fake_sdk.sessions[fork_id] = SessionInfo(fork_id, "Fork", 1767261600000, cwd=str(Path.cwd()))
            fake_sdk.messages[fork_id] = []
            return types.SimpleNamespace(session_id=fork_id)

        with patch.object(fake_sdk, "fork_session", fork, create=True):
            points = self.client.get(f"/api/chats/{chat_id}/rewind-points")
            self.assertEqual(points.status_code, 200, points.text)
            self.assertEqual([p["event_id"] for p in points.json()["points"]], [first, second])
            files_preview = self.client.post(f"/api/chats/{chat_id}/rewind/preview", json={
                "event_id": second, "mode": "conversation-and-files",
            })
            self.assertEqual(files_preview.status_code, 409)
            stale = self.client.post(f"/api/chats/{chat_id}/rewind/preview", json={
                "event_id": second, "mode": "conversation",
            }).json()
            with (self.projects / "-progetto" / f"{chat_id}.jsonl").open("a") as transcript:
                transcript.write("\n")
            stale_result = self.client.post(f"/api/chats/{chat_id}/rewind", json={
                "request_id": str(uuid.uuid4()), "event_id": second,
                "revision": stale["revision"], "mode": "conversation",
            })
            self.assertEqual(stale_result.status_code, 409)
            self.assertEqual(calls, [])
            preview = self.client.post(f"/api/chats/{chat_id}/rewind/preview", json={
                "event_id": second, "mode": "conversation",
            })
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertTrue(preview.json()["fork"])
            request_id = str(uuid.uuid4())
            request = {
                "request_id": request_id, "event_id": second,
                "revision": preview.json()["revision"], "mode": "conversation",
            }
            result = self.client.post(f"/api/chats/{chat_id}/rewind", json=request)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["result"]["new_chat_id"], fork_id)
            self.assertEqual(calls, [(chat_id, answer)])
            self.assertEqual(self.client.post(f"/api/chats/{chat_id}/rewind", json=request).status_code, 200)
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(self.client.get(f"/api/chats/{chat_id}").json()), 3)

    def test_rewind_first_message_creates_empty_draft(self):
        chat_id = self.create_chat()
        first = str(uuid.uuid4())
        timestamp = "2026-01-01T10:00:00Z"
        self.write_session(chat_id, [(first, timestamp)])
        fake_sdk.sessions[chat_id] = SessionInfo(chat_id, "Original", 1767261600000, cwd=str(Path.cwd()))
        fake_sdk.messages[chat_id] = [SessionMessage("user", first, chat_id, {"content": "first"})]
        preview = self.client.post(f"/api/chats/{chat_id}/rewind/preview", json={
            "event_id": first, "mode": "conversation",
        })
        self.assertEqual(preview.status_code, 200, preview.text)
        result = self.client.post(f"/api/chats/{chat_id}/rewind", json={
            "request_id": str(uuid.uuid4()), "event_id": first,
            "revision": preview.json()["revision"], "mode": "conversation",
        })
        self.assertEqual(result.status_code, 200, result.text)
        fork_id = result.json()["result"]["new_chat_id"]
        self.assertEqual(self.client.get(f"/api/chats/{fork_id}").json(), [])
        with patch.object(self.backend, "native_sessions", return_value=[]):
            self.assertIn(fork_id, [item["id"] for item in self.client.get("/api/chats").json()])
        FakeClient.script = [ResultMessage("success", False, fork_id, result="ok")]
        job_id, response = self.send(fork_id)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait_for_job(job_id)["status"], "done")
        self.assertEqual(FakeClient.created[-1].session_id, fork_id)


if __name__ == "__main__":
    unittest.main()
