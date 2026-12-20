import asyncio
import json
import shutil
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from copilot.session_events import SessionEvent


class FakeSdk:
    def __init__(self, backend, delay=0, reply=None):
        self.backend = backend
        self.delay = delay
        self.reply = reply
        self.requests = []

    def install(self, test, streaming=False):
        def list_sessions():
            return [
                SimpleNamespace(session_id=folder.name, is_remote=False)
                for folder in self.backend.SESSION_STATE_DIR.glob("*")
                if folder.is_dir()
            ]

        def get_events(chat_id):
            path = self.backend.SESSION_STATE_DIR / chat_id / "events.jsonl"
            return [
                SessionEvent.from_dict({
                    "id": str(uuid.uuid4()), "timestamp": "2026-01-01T00:00:00Z",
                    **json.loads(line),
                })
                for line in path.read_text().splitlines() if line.strip()
            ]

        def delete_session(chat_id):
            shutil.rmtree(self.backend.SESSION_STATE_DIR / chat_id)

        patches = [
            patch.object(self.backend.sdk_manager.connection, "get_client", new=AsyncMock(
                side_effect=AssertionError("I test non devono avviare il runtime reale"),
            )),
            patch.object(self.backend, "run_sdk_operation",
                         side_effect=lambda operation, timeout=30, runner="sdk": asyncio.run(operation())),
            patch.object(self.backend.sdk_manager, "list_sessions",
                         new=AsyncMock(side_effect=list_sessions)),
            patch.object(self.backend.sdk_manager, "get_session_events",
                         new=AsyncMock(side_effect=get_events)),
            patch.object(self.backend.sdk_manager, "delete_session",
                         new=AsyncMock(side_effect=delete_session)),
        ]
        if streaming:
            patches.extend([
                patch.object(self.backend.sdk_manager.connection, "start"),
                patch.object(self.backend.sdk_manager, "stream_events", side_effect=self.stream),
                patch.object(self.backend, "latest_message_usage",
                             return_value={"ai_credits": 1}),
            ])
        for item in patches:
            item.start()
            test.addCleanup(item.stop)
        return self

    async def stream(self, request, prompt, job_id=None):
        self.requests.append(request)
        folder = self.backend.SESSION_STATE_DIR / request.chat_id
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)

        def persist(kind, data):
            with (folder / "events.jsonl").open("a") as output:
                output.write(json.dumps({"type": kind, "data": data}) + "\n")

        await asyncio.to_thread(persist, "user.message", {"content": prompt})
        yield {"type": "tool.execution_start", "data": {"name": "read"}}
        yield {"type": "assistant.message.delta", "content": "Parziale"}
        if self.delay:
            await asyncio.sleep(self.delay)
        content = self.reply(request, prompt) if self.reply else (
            "Piano" if request.plan else "Risposta"
        )
        if "thought" in prompt:
            reasoning = "Ho analizzato il file."
            if "fallback" not in prompt:
                yield {
                    "type": "assistant.reasoning.delta", "reasoning_id": "reason-1",
                    "content": "Analizzo il file",
                }
            await asyncio.to_thread(persist, "assistant.reasoning", {"content": reasoning})
            yield {"type": "assistant.reasoning", "content": reasoning}
        await asyncio.to_thread(persist, "assistant.message", {
            "messageId": str(uuid.uuid4()), "content": content, "model": "gpt-test",
        })
        yield {"type": "sdk.message", "content": content, "model": "gpt-test",
               "ts": "2026-01-01T00:00:00Z"}
