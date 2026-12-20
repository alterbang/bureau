"""Lifecycle management of Claude Agent SDK turns."""

import asyncio
import threading
import time
import uuid

from bureau.core.service_result import (
    LocalizedError, LocalizedRuntimeError, localized_message, raise_runtime_failure,
)
from .interactions import ClaudeInteractionTurn


INTERRUPT_RESPONSE_GRACE_SECONDS = 2


class ClaudeSdkManager:
    """Manages Claude clients on the instance host loop."""

    def __init__(
        self, *, cli_bin, options, job_id, logger, model_cache_seconds, host,
        run_db, notify, publish, human_request_timeout, human_job_timeout, interaction_text_limit,
    ):
        self.cli_bin = cli_bin
        self.options = options
        self.job_id = job_id
        self.logger = logger
        self.model_cache_seconds = model_cache_seconds
        self.host = host
        self.run_db = run_db
        self.notify = notify
        self.publish = publish
        self.human_request_timeout = human_request_timeout
        self.human_job_timeout = human_job_timeout
        self.interaction_text_limit = interaction_text_limit
        self.lock = threading.Lock()
        self.loop = None
        self.thread = None
        self.failure = None
        self.closing = False
        self.generation = str(uuid.uuid4())
        self.active = set()
        self.clients = {}
        self.disconnect_tasks = {}
        self.job_tasks = {}
        self.interrupt_requested = set()
        self.turns = {}
        self.tasks = set()
        self.models = None
        self.models_loaded_at = 0
        self.session_costs = {}
        self.session_costs_lock = threading.Lock()

    def start(self):
        with self.lock:
            if self.closing:
                raise LocalizedRuntimeError("provider.claude.error.closing")
            if self.failure:
                raise_runtime_failure(self.failure)
            if self.loop is not None:
                return
            self.host.start()
            loop, thread = self.host.loop, self.host.thread
            self.loop, self.thread = loop, thread

    def run(self, operation, timeout=60):
        self.start()
        return self.host.run(operation, timeout=timeout)

    async def disconnect_client(self, job_id, client):
        if not job_id:
            await client.disconnect()
            return
        task = self.disconnect_tasks.get(job_id)
        if task is None:
            task = asyncio.create_task(client.disconnect())
            self.disconnect_tasks[job_id] = task
        try:
            await asyncio.shield(task)
        finally:
            if task.done() and self.disconnect_tasks.get(job_id) is task:
                self.disconnect_tasks.pop(job_id, None)

    async def list_models(self):
        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

        if self.models is not None and time.monotonic() - self.models_loaded_at < self.model_cache_seconds:
            return self.models
        client = ClaudeSDKClient(ClaudeAgentOptions(cli_path=self.cli_bin()))
        await client.connect()
        try:
            info = await client.get_server_info()
        finally:
            await client.disconnect()
        models = info.get("models") if isinstance(info, dict) else None
        if not isinstance(models, list):
            raise LocalizedRuntimeError("provider.claude.error.modelsUnavailable")
        self.models = [item for item in models if isinstance(item, dict)]
        self.models_loaded_at = time.monotonic()
        return self.models

    async def execute(self, request, prompt, emit, job_id=None):
        from claude_agent_sdk import ClaudeSDKClient
        from claude_agent_sdk.types import (
            AssistantMessage, ResultMessage, StreamEvent, SystemMessage, TextBlock,
            ThinkingBlock, ToolUseBlock,
        )

        if request.chat_id in self.active:
            raise LocalizedRuntimeError("provider.claude.error.sessionBusy")
        self.active.add(request.chat_id)
        turn = ClaudeInteractionTurn(self, request.chat_id, job_id)
        try:
            options = self.options(request)
            if job_id and request.mode != "ask":
                options.can_use_tool = lambda name, data, context: self.handle_tool(
                    turn, request.mode, name, data, context,
                )
                self.turns[job_id] = turn
            client = ClaudeSDKClient(options)
            await client.connect()
            try:
                if job_id:
                    self.clients[job_id] = client
                if request.images:
                    content = [{"type": "image", "source": {
                        "type": "base64", "media_type": media_type, "data": data,
                    }} for media_type, data in request.images]
                    content.append({"type": "text", "text": prompt})

                    async def prompt_messages():
                        yield {"type": "user", "parent_tool_use_id": None,
                               "message": {"role": "user", "content": content}}

                    await client.query(prompt_messages())
                else:
                    await client.query(prompt)
                current_message = None
                thoughts = {}
                reply_uuid = reply_model = None
                received_result = False
                async for message in client.receive_response():
                    if turn.failure:
                        if isinstance(turn.failure, Exception):
                            raise turn.failure
                        raise_runtime_failure(turn.failure)
                    if isinstance(message, SystemMessage):
                        session_id = message.data.get("session_id")
                        if message.subtype == "init" and session_id != request.chat_id:
                            raise LocalizedRuntimeError("provider.claude.error.foreignSession")
                        continue
                    if getattr(message, "parent_tool_use_id", None):
                        # Subagent messages are not top-level assistant responses.
                        continue
                    if isinstance(message, StreamEvent):
                        event = message.event
                        if event.get("type") == "message_start":
                            current_message = (event.get("message") or {}).get("id")
                        delta = event.get("delta") or {}
                        if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                            emit({"type": "assistant.message.delta", "content": delta["text"]})
                        elif (delta.get("type") == "thinking_delta" and current_message
                              and isinstance(delta.get("thinking"), str)):
                            emit({"type": "assistant.reasoning.delta",
                                  "reasoning_id": f"{current_message}-thinking",
                                  "content": delta["thinking"]})
                    elif isinstance(message, AssistantMessage):
                        message_key = message.message_id or message.uuid or ""
                        for block in message.content:
                            if isinstance(block, ThinkingBlock) and block.thinking.strip():
                                thoughts[message_key] = (
                                    thoughts.get(message_key, "") + block.thinking
                                )
                                emit({"type": "assistant.reasoning",
                                      "reasoning_id": f"{message_key}-thinking",
                                      "content": thoughts[message_key]})
                            elif isinstance(block, ToolUseBlock):
                                emit({"type": "tool.execution_start", "data": {
                                    "toolName": block.name, "toolCallId": block.id,
                                    "arguments": block.input if isinstance(block.input, dict) else {},
                                }})
                            elif isinstance(block, TextBlock) and block.text.strip():
                                reply_uuid, reply_model = message.uuid, message.model
                    elif isinstance(message, ResultMessage):
                        received_result = True
                        if message.terminal_reason in ("aborted_streaming", "aborted_tools"):
                            emit({"type": "claude.cancelled"})
                        elif message.is_error:
                            detail = "; ".join(message.errors or []) or message.result
                            emit({"type": "claude.error",
                                  "error": detail or localized_message(
                                      "provider.claude.error.terminal",
                                      {"subtype": message.subtype},
                                  )})
                        else:
                            await turn.confirm()
                            emit({"type": "claude.result", "reply": message.result or "",
                                  "message_uuid": reply_uuid, "model": reply_model,
                                  "session_cost_usd": message.total_cost_usd,
                                  "usage": message.usage or {}})
                if job_id in self.interrupt_requested and not received_result:
                    emit({"type": "claude.cancelled"})
            finally:
                if job_id:
                    self.clients.pop(job_id, None)
                await self.disconnect_client(job_id, client)
        finally:
            try:
                if job_id:
                    await turn.close()
            finally:
                if job_id:
                    self.turns.pop(job_id, None)
                self.active.discard(request.chat_id)

    async def handle_tool(self, turn, mode, name, data, context):
        try:
            return await self._handle_tool(turn, mode, name, data, context)
        except Exception as exc:
            turn.fail(exc)
            raise

    async def _handle_tool(self, turn, mode, name, data, context):
        from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny

        if name != "AskUserQuestion":
            if mode == "plan" and name not in {"Read", "Glob", "Grep", "WebSearch", "WebFetch"}:
                return PermissionResultDeny(
                    message="Stay in plan mode and present the plan as your final response without implementing it."
                )
            return PermissionResultAllow(updated_input=data)
        questions = data.get("questions") if isinstance(data, dict) else None
        if not isinstance(questions, list) or not 1 <= len(questions) <= 10:
            raise LocalizedRuntimeError("provider.claude.interaction.invalid")
        answers = {}
        interaction_ids = []
        for item in questions:
            if not isinstance(item, dict):
                raise LocalizedRuntimeError("provider.claude.interaction.invalid")
            question, options = item.get("question"), item.get("options")
            multi = item.get("multiSelect", False)
            if (
                not isinstance(question, str) or not question.strip()
                or len(question) > self.interaction_text_limit
                or question in answers or not isinstance(multi, bool)
                or not isinstance(options, list) or not 1 <= len(options) <= 100
            ):
                raise LocalizedRuntimeError("provider.claude.interaction.invalid")
            choices = []
            descriptions = {}
            for option in options:
                label = option.get("label") if isinstance(option, dict) else None
                description = option.get("description", "") if isinstance(option, dict) else None
                if (
                    not isinstance(label, str) or not label.strip()
                    or len(label) > self.interaction_text_limit or label in choices
                    or not isinstance(description, str)
                    or len(description) > self.interaction_text_limit
                ):
                    raise LocalizedRuntimeError("provider.claude.interaction.invalid")
                choices.append(label)
                descriptions[label] = description
            answer, interaction_id = await turn.ask(question, choices, multi, descriptions)
            answers[question] = answer
            interaction_ids.append(interaction_id)
        await turn.deliver(interaction_ids)
        return PermissionResultAllow(updated_input={**data, "answers": answers})

    async def interrupt(self, job_id):
        client = self.clients.get(job_id)
        if client is None:
            raise RuntimeError("lavoro Claude non più attivo")
        try:
            await asyncio.wait_for(client.interrupt(), 10)
        except TimeoutError:
            self.interrupt_requested.add(job_id)
            self.logger.warning(
                "ACK interruzione Claude scaduto; chiusura del client per %s",
                job_id,
            )
            await self.disconnect_client(job_id, client)
            task = self.job_tasks.get(job_id)
            if task is None or task.done():
                self.interrupt_requested.discard(job_id)
            return
        self.interrupt_requested.add(job_id)
        task = self.job_tasks.get(job_id)
        if task is None or task.done():
            self.interrupt_requested.discard(job_id)
            return
        try:
            await asyncio.wait_for(
                asyncio.shield(task), INTERRUPT_RESPONSE_GRACE_SECONDS,
            )
        except TimeoutError:
            self.logger.warning(
                "Risposta terminale Claude non ricevuta; chiusura del client per %s",
                job_id,
            )
            await self.disconnect_client(job_id, client)

    async def stream_events(self, request, prompt, job_id=None):
        events = asyncio.Queue()

        async def work():
            task = asyncio.current_task()
            self.tasks.add(task)
            if job_id:
                self.job_tasks[job_id] = task
            try:
                await self.execute(request, prompt, events.put_nowait, job_id=job_id)
            except asyncio.CancelledError:
                if job_id in self.interrupt_requested:
                    events.put_nowait({"type": "claude.cancelled"})
                    return
                events.put_nowait({
                    "type": "claude.error",
                    "error": localized_message("provider.claude.error.interrupted"),
                })
                raise
            except Exception as exc:
                if job_id in self.interrupt_requested:
                    events.put_nowait({"type": "claude.cancelled"})
                    return
                # The SDK logs some errors only at debug level: make them explicit.
                self.logger.exception("Claude execution failed")
                events.put_nowait({
                    "type": "claude.error",
                    "error": exc.message if isinstance(exc, LocalizedError)
                    else str(exc) or localized_message("provider.claude.error.generic"),
                })
            finally:
                self.tasks.discard(task)
                if job_id:
                    if self.job_tasks.get(job_id) is task:
                        self.job_tasks.pop(job_id, None)
                    self.interrupt_requested.discard(job_id)
                events.put_nowait(_STREAM_FINISHED)

        task = asyncio.create_task(work())
        try:
            while True:
                event = await events.get()
                if event is _STREAM_FINISHED:
                    break
                yield event
            await task
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def stream(self, request, prompt):
        self.start()
        iterator = self.stream_events(request, prompt, job_id=self.job_id())
        try:
            while True:
                try:
                    yield self.host.run(iterator.__anext__, timeout=None)
                except StopAsyncIteration:
                    break
        finally:
            try:
                self.host.run(iterator.aclose, timeout=25)
            except TimeoutError:
                self.failure = localized_message("provider.claude.error.streamCloseUnconfirmed")
                self.logger.error("Interruzione Claude non confermata")

    def close(self):
        with self.lock:
            if self.loop is None:
                return
            self.closing = True
            try:
                async def shutdown():
                    pending = list(self.tasks)
                    for task in pending:
                        task.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)

                self.host.run(shutdown, timeout=40)
            except Exception:
                self.failure = localized_message("provider.claude.error.closeUnconfirmed")
                self.logger.exception("Chiusura Claude non confermata")
                raise
            else:
                self.loop = self.thread = None
                self.closing = False
                self.generation = str(uuid.uuid4())


_STREAM_FINISHED = object()
