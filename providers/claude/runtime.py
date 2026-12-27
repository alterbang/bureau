"""Lifecycle management of Claude Agent SDK turns."""

import asyncio
import threading
import time
import uuid

from bureau.core.service_result import (
    LocalizedError, LocalizedRuntimeError, localized_message, raise_runtime_failure,
)
from .commands import claude_commands
from .interactions import ClaudeInteractionTurn
from .models import claude_context_usage, claude_usage_limits
from .suggestions import suggestion_client, valid_suggestion
from .tools import REPLACED_TOOLS, SERVER_NAME, TOOL_NAMES, bureau_server


INTERRUPT_RESPONSE_GRACE_SECONDS = 2
SUGGESTION_WAIT_SECONDS = 8


class ClaudeMcpServerNotFound(ValueError):
    pass


class ClaudeMcpBusy(RuntimeError):
    pass


def _tool_result_text(content, limit=10000):
    import json

    if isinstance(content, str):
        result = content
    elif isinstance(content, list):
        texts = [
            item["text"] for item in content
            if isinstance(item, dict) and item.get("type") == "text"
            and isinstance(item.get("text"), str)
        ]
        result = "\n".join(texts) if texts else json.dumps(
            content, ensure_ascii=False, default=str,
        )
    else:
        result = json.dumps(content, ensure_ascii=False, default=str)
    if len(result) > limit:
        result = result[:limit] + "…"
    return result


def has_tool_result(content):
    from claude_agent_sdk.types import ToolResultBlock

    return isinstance(content, list) and any(
        isinstance(block, ToolResultBlock) for block in content
    )


class ClaudeSdkManager:
    """Manages Claude clients on the instance host loop."""

    def __init__(
        self, *, cli_bin, options, job_id, logger, model_cache_seconds, host,
        run_db, notify, publish, human_request_timeout, human_job_timeout, interaction_text_limit,
        share_file=None, push_message=None, publish_suggestion=None,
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
        self.share_file = share_file
        self.push_message = push_message
        self.publish_suggestion = publish_suggestion
        self.suggestions = {}
        self.suggestion_tasks = {}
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
        self.background_tasks = {}
        self.mcp_active = set()
        self.session_metadata = {}
        # Last known values, never persisted: context per chat, limits per account.
        self.context_usage = {}
        self.usage_limits = None
        self.models = None
        self.commands = []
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

    async def service_prompt(self, cwd, prompt):
        from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

        options = ClaudeAgentOptions(
            cli_path=self.cli_bin(), cwd=cwd, tools=[], strict_mcp_config=True,
            max_turns=1, extra_args={"no-session-persistence": None},
        )
        result = None
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, ResultMessage):
                result = message
        if not result or not result.result:
            raise LocalizedRuntimeError("provider.claude.error.noResponse")
        if result.is_error or result.subtype != "success":
            raise RuntimeError(result.result)
        return result.result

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
        self.commands = claude_commands(info)
        self.models_loaded_at = time.monotonic()
        return self.models

    async def mcp_operation(
        self, chat_id, working_directory, servers, operation,
        server_name=None, enabled=None,
    ):
        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

        if chat_id in self.active or chat_id in self.mcp_active:
            raise ClaudeMcpBusy("Claude session is busy")
        self.mcp_active.add(chat_id)
        try:
            options = ClaudeAgentOptions(
                cli_path=self.cli_bin(), cwd=working_directory, resume=chat_id,
                setting_sources=["user", "project", "local"],
                mcp_servers=dict(servers),
            )
            client = ClaudeSDKClient(options)
            await client.connect()
            try:
                status = await client.get_mcp_status()
                if operation != "status":
                    entries = status.get("mcpServers") if isinstance(status, dict) else None
                    if not isinstance(entries, list) or not any(
                        isinstance(item, dict) and item.get("name") == server_name
                        for item in entries
                    ):
                        raise ClaudeMcpServerNotFound(
                            "MCP server is not configured for this session",
                        )
                    if operation == "toggle":
                        await client.toggle_mcp_server(server_name, enabled)
                    elif operation == "reconnect":
                        await client.reconnect_mcp_server(server_name)
                    else:
                        raise ValueError("Unknown MCP operation")
                    status = await client.get_mcp_status()
                if not isinstance(status, dict) or not isinstance(
                    status.get("mcpServers"), list,
                ):
                    raise RuntimeError("Claude returned invalid MCP status")
                return status
            finally:
                await client.disconnect()
        finally:
            self.mcp_active.discard(chat_id)

    async def settle(self, chat_id):
        """Drop the suggestion of the last turn and close the client waiting for it."""
        self.suggestions.pop(chat_id, None)
        task = self.suggestion_tasks.pop(chat_id, None)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def await_suggestion(self, chat_id, client, received):
        """Keep the client of a finished turn open until its suggestion arrives."""
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            text = valid_suggestion(await asyncio.wait_for(received, SUGGESTION_WAIT_SECONDS))
            if text:
                self.suggestions[chat_id] = text
                self.publish_suggestion(chat_id, text)
        except TimeoutError:
            pass
        finally:
            self.tasks.discard(task)
            if self.suggestion_tasks.get(chat_id) is task:
                del self.suggestion_tasks[chat_id]
            await client.disconnect()

    async def execute(self, request, prompt, emit, job_id=None):
        from claude_agent_sdk import ClaudeSDKClient
        from claude_agent_sdk.types import (
            AssistantMessage, HookEventMessage, RateLimitEvent, ResultMessage, StreamEvent,
            SystemMessage, TaskNotificationMessage, TaskProgressMessage,
            TaskStartedMessage, TaskUpdatedMessage, TextBlock, ThinkingBlock,
            ToolResultBlock, ToolUseBlock, UserMessage, TERMINAL_TASK_STATUSES,
        )

        if request.chat_id in self.active or request.chat_id in self.mcp_active:
            raise LocalizedRuntimeError("provider.claude.error.sessionBusy")
        self.active.add(request.chat_id)
        turn = ClaudeInteractionTurn(self, request.chat_id, job_id)
        try:
            await self.settle(request.chat_id)
            options = self.options(request)
            if job_id and request.mode != "ask":
                options.can_use_tool = lambda name, data, context: self.handle_tool(
                    turn, request.mode, name, data, context,
                )
                self.turns[job_id] = turn
            if job_id and self.share_file and request.mode not in ("ask", "plan"):
                options.mcp_servers = {**options.mcp_servers, SERVER_NAME: bureau_server(
                    request, emit, share_file=self.share_file,
                    push_message=self.push_message, logger=self.logger,
                )}
                options.disallowed_tools = [*REPLACED_TOOLS]
            client = suggestion = None
            if job_id and self.publish_suggestion and "prompt-suggestions" in options.extra_args:
                suggestion = asyncio.get_running_loop().create_future()
                client = suggestion_client(
                    options,
                    lambda text: suggestion.done() or suggestion.set_result(text), self.logger,
                )
            if client is None:
                client, suggestion = ClaudeSDKClient(options), None
            await client.connect()
            completed = False
            try:
                if job_id:
                    self.clients[job_id] = client
                if request.images:
                    content = [{
                        "type": "document" if media_type == "application/pdf" else "image",
                        "source": {"type": "base64", "media_type": media_type, "data": data},
                    } for media_type, data in request.images]
                    content.append({"type": "text", "text": prompt})

                    async def prompt_messages():
                        yield {"type": "user", "parent_tool_use_id": None,
                               "message": {"role": "user", "content": content}}

                    await client.query(prompt_messages())
                else:
                    await client.query(prompt)
                current_message = None
                thoughts = {}
                tool_names = {}
                if job_id:
                    self.background_tasks[job_id] = {}
                reply_uuid = reply_model = None
                reply, reply_usage = "", {}
                interrupted_before_result = False
                files_boundary_pending = True
                async for message in self.receive_messages(client, turn):
                    if turn.failure:
                        if isinstance(turn.failure, Exception):
                            raise turn.failure
                        raise_runtime_failure(turn.failure)
                    if isinstance(message, UserMessage) and getattr(message, "uuid", None) in turn.steers:
                        await self.observe_steer(turn, message.uuid)
                        continue
                    if (
                        isinstance(message, UserMessage) and files_boundary_pending
                        and getattr(message, "parent_tool_use_id", None) is None
                        and message.uuid and not has_tool_result(message.content)
                    ):
                        # The first prompt of a checkpointed turn is the file rewind point.
                        files_boundary_pending = False
                        emit({"type": "sdk.turn.accepted", "message_id": message.uuid})
                        await self.record_files_boundary(request.chat_id, message.uuid)
                    if isinstance(message, TaskStartedMessage):
                        if job_id:
                            self.background_tasks[job_id][message.task_id] = {
                                "description": message.description, "status": "running",
                            }
                        emit({"type": "claude.task.started", "task_id": message.task_id,
                              "description": message.description, "status": "running"})
                        continue
                    if isinstance(message, TaskProgressMessage):
                        emit({"type": "claude.task.progress", "task_id": message.task_id,
                              "description": message.description, "status": "running",
                              "last_tool_name": message.last_tool_name})
                        continue
                    if isinstance(message, TaskUpdatedMessage):
                        status = message.status or (
                            message.patch.get("status")
                            if isinstance(message.patch, dict) else None
                        )
                        status = getattr(status, "value", status)
                        if job_id and status in TERMINAL_TASK_STATUSES:
                            self.background_tasks.get(job_id, {}).pop(
                                message.task_id, None,
                            )
                        emit({"type": "claude.task.updated", "task_id": message.task_id,
                              "status": status, "description": (
                                  message.patch.get("description")
                                  if isinstance(message.patch, dict) else None
                              )})
                        continue
                    if isinstance(message, TaskNotificationMessage):
                        status = getattr(message.status, "value", message.status)
                        if job_id and status in TERMINAL_TASK_STATUSES:
                            self.background_tasks.get(job_id, {}).pop(
                                message.task_id, None,
                            )
                        emit({"type": "claude.task.notification", "task_id": message.task_id,
                              "status": status, "description": message.summary})
                        continue
                    if isinstance(message, HookEventMessage):
                        tool_id = (
                            message.data.get("tool_use_id")
                            if isinstance(message.data, dict) else None
                        ) or message.uuid or f"{message.hook_event_name}-{message.subtype}"
                        event_type = (
                            "tool.execution_start" if message.subtype == "hook_started"
                            else "tool.execution_complete"
                        )
                        hook_data = {
                            "toolName": f"Hook: {message.hook_event_name}",
                            "toolCallId": tool_id,
                        }
                        if event_type == "tool.execution_start":
                            hook_data["arguments"] = {"description": message.subtype}
                        else:
                            hook_data.update(
                                success=True,
                                result=str((message.data or {}).get("output", ""))[:10000]
                                if isinstance(message.data, dict) else "",
                            )
                        emit({"type": event_type, "data": hook_data})
                        continue
                    if isinstance(message, RateLimitEvent):
                        self.usage_limits = claude_usage_limits(
                            message.rate_limit_info, time.time(),
                        ) or self.usage_limits
                        continue
                    if isinstance(message, SystemMessage):
                        session_id = message.data.get("session_id")
                        if message.subtype == "init" and session_id != request.chat_id:
                            raise LocalizedRuntimeError("provider.claude.error.foreignSession")
                        if message.subtype == "init" and isinstance(message.data, dict):
                            self.session_metadata[request.chat_id] = {
                                key: message.data[key] for key in (
                                    "tools", "mcp_servers", "slash_commands", "skills",
                                    "plugins", "agents", "model", "permissionMode",
                                    "capabilities",
                                ) if key in message.data
                            }
                            commands = claude_commands(await client.get_server_info())
                            if commands:
                                self.session_metadata[request.chat_id]["commands"] = commands
                        continue
                    parent_tool_use_id = getattr(message, "parent_tool_use_id", None)
                    if parent_tool_use_id:
                        if isinstance(message, AssistantMessage):
                            agent_id = getattr(message, "agent_id", None) or parent_tool_use_id
                            for block in message.content:
                                if isinstance(block, TextBlock) and block.text.strip():
                                    emit({
                                        "type": "claude.subagent.message",
                                        "parent_tool_use_id": parent_tool_use_id,
                                        "agent_id": agent_id,
                                        "content": block.text,
                                    })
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
                                tool_names[block.id] = block.name
                                emit({"type": "tool.execution_start", "data": {
                                    "toolName": block.name, "toolCallId": block.id,
                                    "arguments": block.input if isinstance(block.input, dict) else {},
                                }})
                            elif isinstance(block, TextBlock) and block.text.strip():
                                reply_uuid, reply_model = message.uuid, message.model
                    elif isinstance(message, UserMessage):
                        # Replayed user prompts arrive with plain text content: only tool results matter here.
                        for block in (message.content if isinstance(message.content, list) else []):
                            if isinstance(block, ToolResultBlock):
                                emit({"type": "tool.execution_complete", "data": {
                                    "toolName": tool_names.pop(block.tool_use_id, None),
                                    "toolCallId": block.tool_use_id,
                                    "success": not bool(block.is_error),
                                    "result": _tool_result_text(block.content),
                                }})
                    elif isinstance(message, ResultMessage):
                        interrupted_before_result = job_id in self.interrupt_requested
                        completed = not message.is_error
                        try:
                            usage = claude_context_usage(await client.get_context_usage())
                            if usage:
                                self.context_usage[request.chat_id] = usage
                                emit({"type": "sdk.context", "context": {
                                    "current_tokens": usage["current_tokens"],
                                    "token_limit": usage["token_limit"],
                                }})
                        except Exception:
                            self.logger.exception(
                                "Impossibile leggere l'uso del contesto Claude per %s",
                                request.chat_id,
                            )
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
                            # A turn that only handles a finished task can end without text.
                            if message.result:
                                reply, reply_usage = message.result, message.usage or {}
                            emit({"type": "claude.result", "reply": reply,
                                  "message_uuid": reply_uuid, "model": reply_model,
                                  "session_cost_usd": message.total_cost_usd,
                                  "usage": reply_usage or message.usage or {}})
                if job_id in self.interrupt_requested and not interrupted_before_result:
                    # Also when only background subagents were still running.
                    emit({"type": "claude.cancelled"})
                if completed and suggestion and job_id not in self.interrupt_requested:
                    self.suggestion_tasks[request.chat_id] = asyncio.create_task(
                        self.await_suggestion(request.chat_id, client, suggestion),
                    )
                    client = None
            finally:
                if job_id:
                    self.clients.pop(job_id, None)
                if client is not None:
                    await self.disconnect_client(job_id, client)
        finally:
            try:
                if job_id:
                    await turn.close()
                    await self.close_steers(turn)
            finally:
                if job_id:
                    self.turns.pop(job_id, None)
                    self.background_tasks.pop(job_id, None)
                self.active.discard(request.chat_id)

    @staticmethod
    async def receive_messages(client, turn):
        """Read until Claude is idle, including the answers to late steers."""
        read_for = set()
        while True:
            async for message in client.receive_response():
                yield message
            # A steer sent after the answer ends the read: its own turn comes next.
            late = set(turn.steers) - read_for
            if not late or turn.abort_requested:
                return
            read_for |= late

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
            if mode in ("accept_edits", "auto"):
                if name in TOOL_NAMES or name in {"Read", "Glob", "Grep", "WebSearch", "WebFetch"}:
                    return PermissionResultAllow(updated_input=data)
                import json

                arguments = json.dumps(data, ensure_ascii=False, default=str)
                if len(arguments) > self.interaction_text_limit:
                    arguments = arguments[:self.interaction_text_limit] + "…"
                question = f"{name}: {arguments}"
                try:
                    answer, interaction_id = await turn.ask(
                        question, ["allow", "deny"], False, {},
                        allow_freeform=False,
                        choice_labels={
                            "allow": "job.interaction.allow",
                            "deny": "job.interaction.deny",
                        },
                    )
                except LocalizedRuntimeError as exc:
                    if exc.args and exc.args[0] == "provider.claude.interaction.expired":
                        return PermissionResultDeny(
                            message=f"Approval request for {name} expired; execution denied."
                        )
                    raise
                await turn.deliver([interaction_id])
                if answer == "allow":
                    return PermissionResultAllow(updated_input=data)
                return PermissionResultDeny(message=f"User denied {name}.")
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

    async def stop_background_task(self, job_id, task_id):
        client = self.clients.get(job_id)
        tasks = self.background_tasks.get(job_id, {})
        if client is None or task_id not in tasks:
            raise LocalizedRuntimeError("provider.claude.task.unavailable")
        await client.stop_task(task_id)
        # The terminal message may arrive, and remove the task, before the stop returns.
        if task_id in tasks:
            tasks[task_id]["status"] = "stopping"

    async def steer_turn(self, job_id, request_id, content):
        turn = self.turns.get(job_id)
        client = self.clients.get(job_id)
        if turn is None or turn.closed or turn.abort_requested or client is None:
            raise LocalizedRuntimeError("api.job.sdkNoLongerActive")
        # The uuid is chosen here so the CLI echo can confirm this exact message.
        sdk_id = str(uuid.uuid4())
        turn.steers[sdk_id] = request_id
        try:
            await client.query(self.steer_prompt(turn.chat_id, sdk_id, content))
        except Exception as exc:
            turn.steers.pop(sdk_id, None)
            self.logger.warning("Steering Claude non confermato per %s: %s", request_id, exc)
            await self.run_db(lambda db: self.set_steer_status(db, request_id, "uncertain"))
            raise LocalizedRuntimeError("provider.claude.error.steerUnavailable") from exc

        def mark_sent(db):
            db.execute(
                "UPDATE job_steers SET sdk_id = ?, status = 'sent', updated_at = ? "
                "WHERE id = ? AND status = 'sending'",
                (sdk_id, time.time(), request_id),
            )

        await self.run_db(mark_sent)
        return sdk_id

    async def record_files_boundary(self, chat_id, message_uuid):
        def write(db):
            db.execute(
                "UPDATE chats SET claude_files_from = COALESCE(claude_files_from, ?) "
                "WHERE id = ?",
                (message_uuid, chat_id),
            )

        await self.run_db(write)

    async def restore_files(self, chat_id, event_id, options):
        """Restore files to the state before event_id on a temporary resumed client."""
        from claude_agent_sdk import ClaudeSDKClient

        if chat_id in self.active or chat_id in self.mcp_active:
            raise LocalizedRuntimeError("provider.claude.error.sessionBusy")
        self.active.add(chat_id)
        try:
            await self.settle(chat_id)
            client = ClaudeSDKClient(options)
            await client.connect()
            try:
                await client.rewind_files(event_id)
            except Exception as exc:
                self.logger.exception("Ripristino file Claude non riuscito per %s", chat_id)
                raise LocalizedRuntimeError("provider.claude.error.rewindFiles") from exc
            finally:
                await client.disconnect()
        finally:
            self.active.discard(chat_id)

    async def observe_steer(self, turn, sdk_id):
        request_id = turn.steers.pop(sdk_id)

        def mark_observed(db):
            db.execute(
                "UPDATE job_steers SET status = 'observed', sdk_id = COALESCE(sdk_id, ?), "
                "updated_at = ? WHERE id = ? AND status IN ('sending', 'sent')",
                (sdk_id, time.time(), request_id),
            )

        await self.run_db(mark_observed)
        self.publish(turn.job_id)

    async def close_steers(self, turn):
        """Steers never echoed before the turn ended have an unknown outcome: no retry."""
        if not turn.steers:
            return
        pending = list(turn.steers.values())
        turn.steers.clear()

        def mark_uncertain(db):
            for request_id in pending:
                self.set_steer_status(db, request_id, "uncertain")

        await self.run_db(mark_uncertain)

    @staticmethod
    def set_steer_status(db, request_id, status):
        db.execute(
            "UPDATE job_steers SET status = ?, updated_at = ? "
            "WHERE id = ? AND status IN ('sending', 'sent')",
            (status, time.time(), request_id),
        )

    @staticmethod
    def steer_prompt(chat_id, sdk_id, content):
        async def messages():
            yield {"type": "user", "uuid": sdk_id, "session_id": chat_id,
                   "parent_tool_use_id": None,
                   "message": {"role": "user", "content": content}}

        return messages()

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
