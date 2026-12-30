"""Operazioni sulle sessioni native e sui turni di GitHub Copilot."""

import asyncio
import concurrent.futures
import json
import threading
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from logging import Logger
from pathlib import Path
from typing import ContextManager

from bureau.core.providers import LocalizedStatisticsSessionBusy
from bureau.core.service_result import (
    LocalizedError, LocalizedRuntimeError, localized_message, raise_runtime_failure,
)
from bureau.services.generated_images import GeneratedImages

from .commands import invoke_command
from .connection import CopilotConnection
from .history import (
    assistant_reasoning_text, read_session_metadata, session_is_running, write_session_name,
)
from .interactions import SdkInteractionTurn
from .images import CopilotImages
from .models import (
    COPILOT_AUTO_TIER_FLAGS, RewindOperationUncertain,
    RewindSessionBusy, UnsupportedRewindSession, auto_tier_applies,
    nonnegative_number, valid_session_id,
)


@dataclass(frozen=True)
class CopilotServices:
    context: Callable[[], ContextManager]
    get_db: Callable[[], sqlite3.Connection]
    job_id: Callable[[], str | None]
    logger: Logger
    notify: Callable[[str, str, str], None]
    session_state: Callable[[], Path]
    generated_images: GeneratedImages
    has_direct_stream: Callable[[str], bool]
    credits: Callable[[int | float | None], str | None]
    timeout: float
    human_request_timeout: float
    human_job_timeout: float
    interaction_text_limit: int
    run_db: Callable


async def session_context_info(handle, timeout):
    from copilot.rpc import MetadataContextInfoRequest

    result = await asyncio.wait_for(
        handle.rpc.metadata.context_info(
            MetadataContextInfoRequest(prompt_token_limit=0, output_token_limit=0),
            timeout=timeout,
        ),
        timeout + 2,
    )
    return getattr(result, "context_info", None)


def context_usage(info):
    current, limit = getattr(info, "total_tokens", None), getattr(info, "limit", None)
    if not (type(current) is int and type(limit) is int and limit > 0 and 0 <= current <= limit):
        return None
    usage = {"current_tokens": current, "token_limit": limit}
    system = getattr(info, "system_tokens", None)
    conversation = getattr(info, "conversation_tokens", None)
    tools = getattr(info, "tool_definitions_tokens", None)
    mcp = getattr(info, "mcp_tools_tokens", None)
    if (all(type(count) is int and count >= 0 for count in (system, conversation, tools, mcp))
            and mcp <= tools and system + conversation + tools == current):
        usage["categories"] = [
            {"name": localized_message(key), "tokens": tokens}
            for key, tokens in (
                ("provider.copilot.context.system", system),
                ("provider.copilot.context.tools", tools - mcp),
                ("provider.copilot.context.mcp", mcp),
                ("provider.copilot.context.conversation", conversation),
            ) if tokens
        ]
    return usage


class CopilotProvider:
    def __init__(self, connection: Callable[[], CopilotConnection], services: CopilotServices):
        self._connection = connection
        self.services = services
        self.context_usage = {}

    def __getattr__(self, name):
        return getattr(self.connection, name)

    @property
    def connection(self) -> CopilotConnection:
        return self._connection()

    async def fork_session(self, session_id, working_directory, title):
        from copilot._jsonrpc import JsonRpcError, ProcessExitedError
        from copilot.rpc import MetadataSetWorkingDirectoryRequest, SessionsForkRequest

        if self.services.has_direct_stream(session_id):
            raise LocalizedRuntimeError("provider.copilot.copy.directStreamBusy")
        if session_id in self.connection.active or session_id in self.connection.blocked_sessions:
            raise LocalizedRuntimeError("api.rewind.sessionBusy")
        self.connection.active.add(session_id)
        client = handle = None
        copied_id = None
        complete = False
        try:
            if await asyncio.to_thread(
                session_is_running, self.services.session_state() / session_id,
            ):
                raise LocalizedRuntimeError("api.rewind.sessionBusy")
            fork_title = title
            if (not title or title != title.strip() or '"' in title
                    or len(title.encode("utf-16-le")) > 200
                    or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in title)):
                fork_title = "Copia Bureau"
            client = await self.connection.get_client()
            result = await client.rpc.sessions.fork(
                SessionsForkRequest(session_id=session_id, name=fork_title), timeout=30,
            )
            copied_id = result.session_id
            if not valid_session_id(copied_id) or copied_id == session_id:
                copied_id = None
                raise LocalizedRuntimeError("provider.copilot.copy.invalidId")
            handle = await client.resume_session(
                copied_id, working_directory=working_directory,
                continue_pending_work=False, allow_transcript_recovery=False,
            )
            updated = await handle.rpc.metadata.set_working_directory(
                MetadataSetWorkingDirectoryRequest(working_directory=working_directory),
                timeout=15,
            )
            if updated.working_directory != working_directory:
                raise LocalizedRuntimeError("provider.copilot.copy.directoryNotApplied")
            await asyncio.wait_for(handle.disconnect(), 10)
            handle = None
            if fork_title != title:
                def restore_name():
                    state = self.services.session_state()
                    write_session_name(copied_id, title, user_named=True, session_state=state)
                    return read_session_metadata(
                        state / copied_id, logger=self.services.logger,
                    ).get("name")
                if await asyncio.to_thread(restore_name) != title:
                    raise LocalizedRuntimeError("provider.copilot.copy.nameNotRestored")
            complete = True
            return copied_id
        except JsonRpcError as exc:
            raise LocalizedRuntimeError(
                "provider.copilot.copy.failedWithDetail", {"detail": exc.message},
            ) from exc
        except ProcessExitedError as exc:
            raise LocalizedRuntimeError("provider.copilot.copy.runtimeExited") from exc
        finally:
            try:
                if handle is not None:
                    try:
                        await asyncio.wait_for(handle.disconnect(), 10)
                    except (OSError, RuntimeError, TimeoutError, JsonRpcError, ProcessExitedError):
                        self.services.logger.exception(
                            "Impossibile rilasciare la copia Copilot incompleta %s", copied_id,
                        )
            finally:
                self.connection.active.discard(session_id)
                if copied_id is not None and not complete:
                    try:
                        await asyncio.wait_for(client.delete_session(copied_id), 15)
                    except (OSError, RuntimeError, TimeoutError, JsonRpcError, ProcessExitedError):
                        self.services.logger.exception(
                            "Impossibile rimuovere la copia Copilot incompleta %s", copied_id,
                        )

    async def get_session_events(self, session_id):
        active_job = next(
            (job_id for job_id, turn in self.connection.turns.items()
             if turn.request.chat_id == session_id),
            None,
        )
        if active_job is not None:
            session_handle = self.connection.sessions_by_job.get(active_job)
            if session_handle is None:
                raise RuntimeError("sessione SDK in avvio; riprova tra poco")
            return await session_handle.get_events()
        if session_id in self.connection.active:
            raise RuntimeError("sessione SDK in uso")
        if session_id in self.connection.blocked_sessions:
            raise RuntimeError("sessione SDK non riconciliata")
        self.connection.active.add(session_id)
        session_handle = None
        try:
            if await asyncio.to_thread(
                session_is_running, self.services.session_state() / session_id,
            ):
                raise RuntimeError("sessione Copilot in uso da un altro processo")
            client = await self.connection.get_client()
            session_handle = await client.resume_session(
                session_id, continue_pending_work=False,
                allow_transcript_recovery=False,
            )
            return await session_handle.get_events()
        finally:
            try:
                if session_handle is not None:
                    await asyncio.wait_for(session_handle.disconnect(), 10)
            finally:
                self.connection.active.discard(session_id)

    async def get_session_statistics(self, session_id):
        if session_id in self.connection.active:
            raise LocalizedStatisticsSessionBusy("provider.copilot.statistics.sessionBusy")
        if session_id in self.connection.blocked_sessions:
            raise LocalizedStatisticsSessionBusy("provider.copilot.statistics.unreconciled")
        self.connection.active.add(session_id)
        session_handle = None
        try:
            if await asyncio.to_thread(
                session_is_running, self.services.session_state() / session_id,
            ):
                raise LocalizedStatisticsSessionBusy("provider.copilot.error.externalSessionBusy")
            client = await self.connection.get_client()
            session_handle = await client.resume_session(
                session_id, continue_pending_work=False,
                allow_transcript_recovery=False,
            )
            metrics = await asyncio.wait_for(
                session_handle.rpc.usage.get_metrics(), 15,
            )
            model_metrics = []
            input_tokens = 0
            output_tokens = 0
            metrics_by_model = getattr(metrics, "model_metrics", {})
            input_complete = isinstance(metrics_by_model, dict) and bool(metrics_by_model)
            output_complete = input_complete
            if isinstance(metrics_by_model, dict):
                for model_id, metric in metrics_by_model.items():
                    usage = getattr(metric, "usage", None)
                    model_input = nonnegative_number(
                        getattr(usage, "input_tokens", None)
                    )
                    model_output = nonnegative_number(
                        getattr(usage, "output_tokens", None)
                    )
                    model_nano_aiu = nonnegative_number(
                        getattr(metric, "total_nano_aiu", None)
                    )
                    input_complete = input_complete and model_input is not None
                    output_complete = output_complete and model_output is not None
                    if model_input is not None:
                        input_tokens += model_input
                    if model_output is not None:
                        output_tokens += model_output
                    model_metrics.append({
                        "model": model_id if isinstance(model_id, str) else None,
                        "credits": self.services.credits(model_nano_aiu),
                        "input_tokens": model_input,
                        "output_tokens": model_output,
                    })
            model_metrics.sort(key=lambda item: item["model"] or "")

            context = {"status": "non_disponibile", "data": None}
            try:
                context_info = await session_context_info(session_handle, timeout=10)
                if context_info is None:
                    context = {"status": "non_inizializzato", "data": None}
                else:
                    context_limit = nonnegative_number(
                        getattr(context_info, "limit", None)
                    )
                    if context_limit == 0:
                        context_limit = None
                    if context_limit is None:
                        context = {"status": "non_disponibile", "data": None}
                    else:
                        context = {
                            "status": "disponibile",
                            "data": {
                                "model": getattr(context_info, "display_model_name", None)
                                    or getattr(context_info, "model_name", None),
                                "total_tokens": nonnegative_number(
                                    getattr(context_info, "total_tokens", None)
                                ),
                                "limit": context_limit,
                            },
                        }
            except Exception:
                self.services.logger.warning(
                    "Dettaglio contesto SDK non disponibile per una sessione",
                    exc_info=True,
                )

            total_nano_aiu = nonnegative_number(
                getattr(metrics, "total_nano_aiu", None)
            )
            return {
                "source": "Copilot SDK session.usage.getMetrics",
                "scope": localized_message("provider.copilot.stats.sessionScope"),
                "unit": "AI Credits (nano-AIU / 1.000.000.000)",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "session_started_at": (
                    metrics.session_start_time.isoformat()
                    if isinstance(getattr(metrics, "session_start_time", None), datetime)
                    else None
                ),
                "credits": self.services.credits(total_nano_aiu),
                "tokens": {
                    "input": input_tokens if input_complete else None,
                    "output": output_tokens if output_complete else None,
                },
                "models": model_metrics,
                "context": context,
            }
        finally:
            try:
                if session_handle is not None:
                    await asyncio.wait_for(session_handle.disconnect(), 10)
            finally:
                self.connection.active.discard(session_id)

    async def _with_history_session(self, session_id, operation, allow_busy=False):
        active_job = next(
            (job_id for job_id, turn in self.connection.turns.items()
             if turn.request.chat_id == session_id),
            None,
        )
        if active_job is not None:
            session_handle = self.connection.sessions_by_job.get(active_job)
            if allow_busy and session_handle is not None:
                return await operation(session_handle)
            raise RewindSessionBusy("sessione Copilot occupata")
        if self.services.has_direct_stream(session_id):
            raise RewindSessionBusy("sessione occupata da uno stream diretto")
        if session_id in self.connection.active or session_id in self.connection.blocked_sessions:
            raise RewindSessionBusy("sessione Copilot occupata o non riconciliata")
        self.connection.active.add(session_id)
        session_handle = None
        try:
            if await asyncio.to_thread(
                session_is_running, self.services.session_state() / session_id,
            ):
                raise RewindSessionBusy("sessione Copilot in uso da un altro processo")
            client = await self.connection.get_client()
            metadata = await client.list_sessions()
            local_session = next(
                (item for item in metadata
                 if item.session_id == session_id and not item.is_remote),
                None,
            )
            if local_session is None:
                if any(item.session_id == session_id for item in metadata):
                    raise UnsupportedRewindSession(
                        "sessione remota non supportata dal rewind"
                    )
                raise RuntimeError("sessione locale SDK non trovata")
            session_handle = await client.resume_session(
                session_id, continue_pending_work=False,
                allow_transcript_recovery=False,
            )
            return await operation(session_handle)
        finally:
            try:
                if session_handle is not None:
                    await asyncio.wait_for(session_handle.disconnect(), 10)
            finally:
                self.connection.active.discard(session_id)

    async def list_rewind_points(self, session_id):
        from copilot.rpc import (
            HistoryListRewindPointsResult, HistoryRewindUnavailableReason,
        )

        try:
            return await self._with_history_session(
                session_id,
                lambda handle: handle.rpc.history.list_rewind_points(timeout=15),
                allow_busy=True,
            )
        except RewindSessionBusy:
            return HistoryListRewindPointsResult(
                file_change_tracking_enabled=False,
                points=[],
                unavailable_reason=HistoryRewindUnavailableReason("session-busy"),
            )
        except UnsupportedRewindSession:
            return HistoryListRewindPointsResult(
                file_change_tracking_enabled=False,
                points=[],
                unavailable_reason=HistoryRewindUnavailableReason(
                    "unsupported-remote-session"
                ),
            )

    async def preview_rewind(self, session_id, event_id):
        from copilot.rpc import HistoryPreviewRewindRequest

        async def preview(handle):
            points = await handle.rpc.history.list_rewind_points(timeout=15)
            if not any(point.event_id == event_id
                       and not point.is_autopilot_continuation for point in points.points):
                raise ValueError("punto di rewind non piu' disponibile")
            return await handle.rpc.history.preview_rewind(
                HistoryPreviewRewindRequest(event_id=event_id), timeout=20,
            )

        return await self._with_history_session(session_id, preview)

    async def rewind_session(self, session_id, event_id, mode):
        from copilot.rpc import HistoryRewindMode, HistoryRewindRequest

        invocation = {"sent": False}

        async def rewind(handle):
            invocation["sent"] = True
            self.context_usage.pop(session_id, None)
            result = await handle.rpc.history.rewind(
                HistoryRewindRequest(
                    event_id=event_id, mode=HistoryRewindMode(mode),
                ),
                timeout=120,
            )
            events = await handle.get_events()
            event_ids = {str(event.id) for event in events}
            return {
                "runtime_result": result,
                "boundary_present": event_id in event_ids,
                "message_ids": {
                    getattr(event.data, "message_id", None)
                    for event in events
                    if event.type.value == "user.message" and not event.agent_id
                    and isinstance(getattr(event.data, "message_id", None), str)
                },
                "assistant_timestamps": {
                    event.timestamp.isoformat(timespec="milliseconds").replace(
                        "+00:00", "Z"
                    )
                    for event in events
                    if event.type.value == "assistant.message" and not event.agent_id
                },
            }

        try:
            return await self._with_history_session(session_id, rewind)
        except RewindOperationUncertain:
            raise
        except (asyncio.CancelledError, Exception) as exc:
            if invocation["sent"]:
                raise RewindOperationUncertain(
                    "esito del rewind non riconciliato"
                ) from exc
            raise

    async def delete_session(self, session_id):
        if session_id in self.connection.active:
            raise RuntimeError("sessione SDK in uso")
        client = await self.connection.get_client()
        await client.delete_session(session_id)
        self.context_usage.pop(session_id, None)

    async def record_context_usage(self, chat_id, handle):
        from copilot import JsonRpcError
        from copilot._jsonrpc import ProcessExitedError

        if not hasattr(getattr(handle.rpc, "metadata", None), "context_info"):
            return
        try:
            usage = context_usage(await session_context_info(handle, timeout=3))
        except (JsonRpcError, ProcessExitedError, TimeoutError, NotImplementedError,
                ImportError, ValueError, AssertionError, TypeError, OSError) as exc:
            self.services.logger.warning("Copilot context unavailable (%s)", type(exc).__name__)
            return
        if usage is not None:
            self.context_usage[chat_id] = usage

    async def record_instruction_sources(self, chat_id, session_handle):
        from copilot import JsonRpcError
        from copilot._jsonrpc import ProcessExitedError

        payload = None
        try:
            instructions = getattr(session_handle.rpc, "instructions", None)
            if instructions is None:
                raise NotImplementedError("SDK does not expose session instructions")
            result = await instructions.get_sources(timeout=3)
            home = Path.home()
            sources = []
            for source in result.sources:
                path = Path(source.source_path)
                if path.is_absolute() and path.is_relative_to(home):
                    display_path = f"~/{path.relative_to(home).as_posix()}"
                elif not path.is_absolute() and path.parts[:1] != ("..",):
                    display_path = f"./{path.as_posix()}"
                else:
                    display_path = path.as_posix()
                sources.append({
                    "path": display_path,
                    "conditional": bool(source.apply_to),
                    "disabled_by_default": bool(source.default_disabled),
                })
            payload = json.dumps(sources)
        except (JsonRpcError, ProcessExitedError, TimeoutError, NotImplementedError,
                ValueError, AssertionError, TypeError) as exc:
            self.services.logger.warning("Copilot instruction sources unavailable (%s)", type(exc).__name__)

        def save(db):
            db.execute(
                "UPDATE chats SET instruction_sources = ? WHERE id = ?", (payload, chat_id),
            )

        try:
            await self.services.run_db(save)
        except sqlite3.Error:
            self.services.logger.exception("Unable to record Copilot instruction sources")

    async def execute(self, request, prompt, emit, job_id=None):
        from copilot.rpc import (
            ModeSetRequest, PermissionPathsConfig, PermissionRulesSet,
            PermissionsConfigureParams, PermissionUrlsConfig,
        )
        from copilot.session_events import PermissionRule, SessionMode
        if self.connection.failure:
            raise_runtime_failure(self.connection.failure)
        if request.chat_id in self.connection.blocked_sessions:
            raise LocalizedRuntimeError("provider.copilot.error.unreconciled")
        if request.chat_id in self.connection.active:
            raise LocalizedRuntimeError("provider.copilot.error.sessionBusy")
        self.connection.active.add(request.chat_id)
        self.context_usage.pop(request.chat_id, None)
        session_handle = None
        completed = False
        turn = SdkInteractionTurn(self, request, job_id)
        try:
            if job_id:
                self.connection.turns[job_id] = turn
                def set_generation(db):
                    db.execute(
                        "UPDATE chat_jobs SET runtime_generation = ? WHERE id = ?",
                        (self.connection.generation, job_id),
                    )
                await self.services.run_db(set_generation)
            if await asyncio.to_thread(
                session_is_running, self.services.session_state() / request.chat_id,
            ):
                raise LocalizedRuntimeError("provider.copilot.error.externalSessionBusy")
            client = await self.connection.get_client()
            if self.connection.failure:
                raise_runtime_failure(self.connection.failure)
            options = {
                "model": request.model,
                "inference": {"reasoning_summary": "detailed"},
                "events": {"streaming": True},
                "tools": {
                    "excluded_tools": [] if job_id else ["ask_user"],
                    "image_generation": {"enabled": "all" in request.permissions and not request.plan},
                },
                "interaction": {
                    "on_user_input_request": turn.user_input if job_id else None,
                    "on_exit_plan_mode_request": lambda req, inv: {
                        "approved": False, "feedback": "Il piano richiede approvazione da Bureau",
                    },
                },
                "working_directory": request.working_directory,
                "config_directory": str(self.connection.profile()),
                "enable_config_discovery": True,
                "skills": {"enabled": True},
                "mcp": {"servers": request.servers},
            }
            if request.image_quality and "all" in request.permissions and not request.plan:
                from copilot.session import PreToolUseHookInput, PreToolUseHookOutput

                def set_image_quality(
                    event: PreToolUseHookInput, _context: dict[str, str],
                ) -> PreToolUseHookOutput | None:
                    if event["toolName"] == "image_generation" and isinstance(event["toolArgs"], dict):
                        return {"modifiedArgs": {**event["toolArgs"], "quality": request.image_quality}}
                    return None

                options["hooks"] = {"handlers": {"on_pre_tool_use": set_image_quality}}
            if request.reasoning_effort and request.model != "auto":
                options["inference"]["reasoning_effort"] = request.reasoning_effort
            if auto_tier_applies(request):
                options["experiments"] = {"flags": dict(COPILOT_AUTO_TIER_FLAGS)}
            if not request.permissions or request.plan:
                options["mcp"]["disabled_servers"] = ["github-mcp-server", "githubiq"]
            if not request.permissions:
                options["tools"]["available_tools"] = ["ask_user"] if job_id else []
            if request.is_new:
                session_handle = await client.create_session(
                    session_id=request.chat_id,
                    filesystem={"track_file_changes": True}, **options
                )
            else:
                session_handle = await client.resume_session(
                    request.chat_id, continue_pending_work=False,
                    allow_transcript_recovery=False,
                    filesystem={"track_file_changes": True}, **options
                )
            if request.model == "auto":
                current_model = await session_handle.rpc.model.get_current()
                if current_model.reasoning_effort is not None:
                    await session_handle._client.request(
                        "session.model.switchTo",
                        {"sessionId": session_handle.session_id, "modelId": "auto",
                         "reasoningEffort": None},
                    )
            if auto_tier_applies(request):
                await session_handle.set_auto_tier(request.auto_tier or None)
            all_permissions = "all" in request.permissions and not request.plan
            approved = []
            if request.permissions and not request.plan:
                approved = [PermissionRule(kind=p, argument=None) for p in ("shell", "write")]
                for tool in request.tools:
                    kind, argument = tool.split("(", 1)
                    approved.append(PermissionRule(kind=kind, argument=argument[:-1]))
            configured = await session_handle.rpc.permissions.configure(
                PermissionsConfigureParams(
                    rules=PermissionRulesSet(
                        approved=approved,
                        denied=[PermissionRule(kind=p, argument=None)
                                for p in ("shell", "write", "url")] if request.plan else [],
                    ),
                    approve_all_tool_permission_requests=all_permissions,
                    approve_all_read_permission_requests=all_permissions,
                    paths=PermissionPathsConfig(unrestricted=all_permissions),
                    urls=PermissionUrlsConfig(unrestricted=all_permissions),
                )
            )
            if not configured.success:
                raise LocalizedRuntimeError("provider.copilot.error.permissions")
            session_mode = (
                SessionMode.PLAN if request.plan else
                SessionMode.AUTOPILOT if request.mode == "autopilot" else
                SessionMode.INTERACTIVE
            )
            await session_handle.rpc.mode.set(ModeSetRequest(mode=session_mode))
            mode = await session_handle.rpc.mode.get()
            if mode != session_mode:
                raise LocalizedRuntimeError("provider.copilot.error.mode")

            reasoning_since_message = set()
            reasoning_buffers = {}
            fetch_images = CopilotImages(
                request.chat_id, self.services.session_state(), self.services.generated_images,
            )
            event_queue = asyncio.Queue()
            loop = asyncio.get_running_loop()
            callback_lock = threading.Lock()
            accepting_events = True

            async def process_event(event):
                data = event.data
                kind = event.type.value
                if kind == "user_input.requested":
                    turn.register_native_request("question", data.question, data.request_id)
                elif kind == "user_input.completed":
                    await turn.confirm(data.request_id)
                if event.agent_id:
                    return
                if kind in {"user.message", "tool.execution_start", "tool.execution_complete"}:
                    tool_data = data.to_dict()
                    generation = kind == "tool.execution_complete" and (
                        tool_data.get("toolCallId") in fetch_images.calls
                    )
                    image = await asyncio.to_thread(
                        fetch_images.observe, kind, tool_data, event.timestamp.isoformat(),
                    )
                    if image:
                        emit({"type": "tool.image", "image": image})
                    if generation:
                        # The SDK includes two base64 copies of the PNG in the result.
                        tool_data.pop("result", None)
                if kind == "session.usage_info":
                    current_tokens = data.current_tokens
                    token_limit = data.token_limit
                    if (isinstance(current_tokens, int) and not isinstance(current_tokens, bool)
                            and current_tokens >= 0
                            and isinstance(token_limit, int) and not isinstance(token_limit, bool)
                            and token_limit > 0 and current_tokens <= token_limit):
                        usage = {
                            "current_tokens": current_tokens,
                            "token_limit": token_limit,
                        }
                        self.context_usage[request.chat_id] = usage
                        emit({"type": "sdk.context", "context": usage})
                if (kind == "model.call_start" and request.model == "auto"
                        and not getattr(data, "parent_tool_call_id", None)
                        and isinstance(getattr(data, "model", None), str)
                        and data.model.strip()):
                    emit({"type": "sdk.model.selected", "model": data.model})
                if kind == "user.message":
                    await turn.observe_user_message(data.message_id)
                    reasoning_since_message.clear()
                    reasoning_buffers.clear()
                elif kind == "assistant.reasoning_delta":
                    reasoning_id = data.reasoning_id
                    reasoning_buffers[reasoning_id] = (
                        reasoning_buffers.get(reasoning_id, "") + data.delta_content
                    )
                    emit({
                        "type": "assistant.reasoning.delta",
                        "reasoning_id": reasoning_id,
                        "content": data.delta_content,
                    })
                elif kind == "assistant.reasoning":
                    reasoning_since_message.add(data.content)
                    reasoning_buffers[data.reasoning_id] = data.content
                    emit({
                        "type": "assistant.reasoning",
                        "reasoning_id": data.reasoning_id,
                        "content": data.content,
                    })
                elif kind == "session.idle":
                    if data.mode != SessionMode.AUTOPILOT:
                        turn.idle_generation += 1
                    if turn.abort_requested and data.aborted is True:
                        turn.abort_confirmed = True
                        if job_id:
                            def confirm_abort(db):
                                db.execute(
                                    "UPDATE chat_jobs SET abort_state = 'confirmed' WHERE id = ?",
                                    (job_id,),
                                )
                            await self.services.run_db(confirm_abort)
                    turn.changed.set()
                elif kind == "session.task_complete" and request.mode == "autopilot":
                    turn.autopilot_complete = True
                    turn.idle_generation += 1
                    turn.changed.set()
                elif request.mode == "autopilot" and (
                    kind == "session.autopilot_stopped"
                    or (kind == "session.warning"
                        and data.warning_type == "autopilot_continuation_limit")
                ):
                    turn.autopilot_stop_reason = (
                        data.message if kind == "session.warning"
                        else f"Autopilot arrestato: {data.reason}"
                    )
                    turn.changed.set()
                if kind == "session.error":
                    turn.fail(data.message or LocalizedRuntimeError("provider.copilot.error.generic"))
                    turn.changed.set()
                elif kind == "session.auto_tier_switch_failed":
                    tier = getattr(data.requested_auto_tier, "value", None)
                    turn.fail(LocalizedRuntimeError(
                        "provider.copilot.error.autoTierFailed",
                        {
                            "tier": tier or localized_message("provider.copilot.error.defaultTier"),
                            "reason": data.reason.value,
                        },
                    ))
                    turn.changed.set()
                if kind == "assistant.message_delta":
                    emit({"type": "assistant.message.delta", "content": data.delta_content})
                elif kind in ("tool.execution_start", "tool.execution_complete"):
                    emit({"type": kind, "data": tool_data})
                elif kind == "assistant.message":
                    reasoning = assistant_reasoning_text(data)
                    if (reasoning and reasoning not in reasoning_since_message
                            and reasoning not in reasoning_buffers.values()):
                        emit({
                            "type": "assistant.reasoning",
                            "reasoning_id": str(data.message_id or event.id),
                            "content": reasoning,
                        })
                    reasoning_since_message.clear()
                    reasoning_buffers.clear()
                    emit({"type": "sdk.message", "content": fetch_images.reply(data.content),
                          "model": data.model,
                          "origin_message_id": data.originating_message_id,
                          "ts": event.timestamp.isoformat(timespec="milliseconds")
                          .replace("+00:00", "Z")})
                elif kind == "session.error":
                    emit({
                        "type": "sdk.error",
                        "error": data.message or localized_message("provider.copilot.error.generic"),
                    })

            async def consume_events():
                while True:
                    event = await event_queue.get()
                    try:
                        if event is None:
                            return
                        await process_event(event)
                    except Exception as exc:
                        turn.fail(
                            exc if isinstance(exc, LocalizedError)
                            else str(exc) or LocalizedRuntimeError("provider.copilot.error.eventFailed")
                        )
                        turn.changed.set()
                        self.services.logger.exception("Elaborazione evento Copilot fallita")
                    finally:
                        event_queue.task_done()

            event_task = asyncio.create_task(consume_events())

            def on_event(event):
                with callback_lock:
                    if accepting_events:
                        loop.call_soon_threadsafe(event_queue.put_nowait, event)

            unsubscribe = session_handle.on(on_event)
            send_task = None
            try:
                send_options = {}
                if request.native_command:
                    result = await invoke_command(
                        session_handle, request.native_command, timeout=self.services.timeout,
                    )
                    if isinstance(result, str):
                        completed = True
                        emit({"type": "sdk.command.result", "content": result})
                        await self.record_context_usage(request.chat_id, session_handle)
                        return
                    prompt = result.prompt
                    send_options["display_prompt"] = result.display_prompt
                if not job_id and request.mode != "autopilot" and not request.plan:
                    await session_handle.send_and_wait(
                        prompt,
                        attachments=[{"type": "file", "path": str(path),
                                      "displayName": path.name}
                                     for path in request.attachments],
                        timeout=self.services.timeout,
                        **send_options,
                    )
                    await asyncio.sleep(0)
                    await event_queue.join()
                    if turn.failure:
                        turn.raise_failure()
                    completed = True
                    await self.record_instruction_sources(request.chat_id, session_handle)
                    await self.record_context_usage(request.chat_id, session_handle)
                    return
                if job_id:
                    self.connection.sessions_by_job[job_id] = session_handle
                start_idle_generation = turn.idle_generation
                send_task = asyncio.create_task(session_handle.send(
                    prompt,
                    attachments=[{"type": "file", "path": str(path),
                                  "displayName": path.name}
                                 for path in request.attachments],
                    agent_mode=(
                        "plan" if request.plan else
                        "autopilot" if request.mode == "autopilot" else "interactive"
                    ),
                    **({"mode": request.delivery_mode} if request.delivery_mode else {}),
                    **send_options,
                ))
                while not send_task.done():
                    turn.changed.clear()
                    changed = asyncio.create_task(turn.changed.wait())
                    done, _ = await asyncio.wait(
                        {send_task, changed},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if changed not in done:
                        changed.cancel()
                    await asyncio.gather(changed, return_exceptions=True)
                    turn.account_time()
                    if turn.failure:
                        turn.raise_failure()
                    if turn.human_seconds >= self.services.human_job_timeout:
                        raise LocalizedRuntimeError("provider.copilot.error.humanTimeout")
                turn.root_message_id = await send_task
                await turn.observe_user_message(turn.root_message_id)
                if job_id:
                    def set_sdk_message(db):
                        db.execute(
                            "UPDATE chat_jobs SET sdk_message_id = ? WHERE id = ?",
                            (turn.root_message_id, job_id),
                        )
                    await self.services.run_db(set_sdk_message)
                    turn.message_ready.set()
                    emit({"type": "sdk.turn.accepted", "message_id": turn.root_message_id})
                while True:
                    turn.account_time()
                    if turn.autopilot_stop_reason:
                        completed = True
                        raise RuntimeError(turn.autopilot_stop_reason)
                    if turn.failure:
                        turn.raise_failure()
                    if turn.abort_requested and turn.abort_confirmed:
                        emit({"type": "sdk.cancelled"})
                        completed = True
                        break
                    turn_finished = (
                        turn.autopilot_complete if request.mode == "autopilot" else
                        turn.idle_generation > start_idle_generation
                    )
                    if (turn_finished
                            and not turn.waiters and turn.can_finish()
                            and turn.root_observed):
                        break
                    if turn.human_seconds >= self.services.human_job_timeout:
                        raise LocalizedRuntimeError("provider.copilot.error.humanTimeout")
                    turn.changed.clear()
                    await turn.changed.wait()
                if turn.abort_requested and not turn.abort_confirmed:
                    self.connection.blocked_sessions.add(request.chat_id)
                    raise LocalizedRuntimeError("provider.copilot.error.abortUnconfirmed")
                if turn.abort_confirmed:
                    return
                if turn.failure:
                    turn.raise_failure()
                if turn.waiters:
                    raise LocalizedRuntimeError("provider.copilot.error.pendingRequests")
                if job_id:
                    def has_resolving(db):
                        return db.execute(
                            "SELECT id FROM job_interactions WHERE job_id = ? AND status = 'resolving'",
                            (job_id,),
                        ).fetchone()
                    if await self.services.run_db(has_resolving):
                        raise LocalizedRuntimeError("provider.copilot.error.decisionUnconfirmed")
                completed = True
                await self.record_instruction_sources(request.chat_id, session_handle)
                await self.record_context_usage(request.chat_id, session_handle)
            finally:
                if send_task is not None:
                    if not send_task.done():
                        send_task.cancel()
                    await asyncio.gather(send_task, return_exceptions=True)
                unsubscribe()
                with callback_lock:
                    accepting_events = False
                await asyncio.sleep(0)
                await event_queue.join()
                event_queue.put_nowait(None)
                await event_task
                await turn.close()
        finally:
            try:
                if session_handle is not None:
                    try:
                        if not completed and not turn.abort_called:
                            turn.abort_called = True
                            await asyncio.wait_for(session_handle.abort(), 10)
                    finally:
                        await asyncio.wait_for(session_handle.disconnect(), 10)
            except BaseException:
                self.connection.failure = localized_message("provider.copilot.error.unreconciled")
                self.services.logger.exception("Impossibile rilasciare la sessione SDK")
                raise
            finally:
                self.connection.active.discard(request.chat_id)
                self.connection.turns.pop(job_id, None)
                self.connection.sessions_by_job.pop(job_id, None)
                if not turn.closed:
                    await turn.close()

    async def abort_turn(self, job_id):
        turn = self.connection.turns.get(job_id)
        if not turn or turn.closed:
            raise LocalizedRuntimeError("api.job.sdkNoLongerActive")
        if turn.abort_requested:
            return turn.abort_confirmed
        if turn.idle_generation and turn.can_finish():
            raise LocalizedRuntimeError("provider.copilot.error.turnFinished")
        try:
            await asyncio.wait_for(turn.message_ready.wait(), 10)
        except TimeoutError:
            raise LocalizedRuntimeError("provider.copilot.error.abortNotReady") from None
        session_handle = self.connection.sessions_by_job.get(job_id)
        if session_handle is None:
            raise LocalizedRuntimeError("api.runtime.sdkUnavailable")
        turn.abort_requested = True
        turn.abort_called = True
        for future, _deadline in turn.waiters.values():
            if not future.done():
                future.cancel()
        if turn.job_id:
            def mark_abort_requested(db):
                db.execute(
                    "UPDATE chat_jobs SET abort_state = 'requested' WHERE id = ? "
                    "AND status = 'running'",
                    (job_id,),
                )
                db.execute(
                    "UPDATE job_interactions SET status = 'cancelled', updated_at = ? "
                    "WHERE job_id = ? AND status IN ('pending', 'resolving')",
                    (time.time(), job_id),
                )
                db.execute(
                    "UPDATE chat_queue SET status = 'cancelled', updated_at = ? "
                    "WHERE chat_id = ? AND status IN ('queued', 'paused')",
                    (time.time(), turn.request.chat_id),
                )
            await self.services.run_db(mark_abort_requested)
        try:
            await asyncio.wait_for(session_handle.abort(), 10)
        except Exception:
            turn.abort_state = "uncertain"
            self.connection.blocked_sessions.add(turn.request.chat_id)
            turn.fail(LocalizedRuntimeError("provider.copilot.error.abortUnconfirmed"))
            if job_id:
                def mark_abort_uncertain(db):
                    db.execute(
                        "UPDATE chat_jobs SET abort_state = 'uncertain' WHERE id = ?",
                        (job_id,),
                    )
                await self.services.run_db(mark_abort_uncertain)
            turn.changed.set()
            raise
        turn.changed.set()
        return False

    async def steer_turn(self, job_id, request_id, content):
        turn = self.connection.turns.get(job_id)
        if not turn or turn.closed or turn.abort_requested:
            raise LocalizedRuntimeError("api.job.sdkNoLongerActive")
        if not turn.root_message_id:
            try:
                await asyncio.wait_for(turn.message_ready.wait(), 5)
            except TimeoutError:
                raise LocalizedRuntimeError("provider.copilot.error.messageNotAccepted") from None
            if turn.closed or turn.abort_requested:
                raise LocalizedRuntimeError("api.job.sdkNoLongerActive")
        if turn.idle_generation and turn.can_finish():
            raise LocalizedRuntimeError("provider.copilot.error.turnFinished")
        if turn.waiters:
            raise LocalizedRuntimeError("api.job.pendingInteraction")
        session_handle = self.connection.sessions_by_job.get(job_id)
        if session_handle is None:
            raise LocalizedRuntimeError("api.runtime.sdkUnavailable")
        turn.steers_in_flight += 1
        idle_generation = turn.idle_generation
        try:
            sdk_id = await session_handle.send(content, mode="immediate")
            if not isinstance(sdk_id, str) or not sdk_id:
                raise LocalizedRuntimeError("provider.copilot.error.missingMessageId")
            def mark_steer_sent(db):
                db.execute(
                    "UPDATE job_steers SET sdk_id = ?, root_message_id = ?, "
                    "status = 'sent', updated_at = ? WHERE id = ? AND status = 'sending'",
                    (sdk_id, turn.root_message_id, time.time(), request_id),
                )
            await self.services.run_db(mark_steer_sent)
            await turn.register_steer(sdk_id, idle_generation)
            return sdk_id
        except Exception:
            def mark_steer_uncertain(db):
                db.execute(
                    "UPDATE job_steers SET status = 'uncertain', updated_at = ? "
                    "WHERE id = ? AND status = 'sending'",
                    (time.time(), request_id),
                )
            await self.services.run_db(mark_steer_uncertain)
            raise
        finally:
            turn.steers_in_flight -= 1
            turn.changed.set()

    async def stream_events(self, request, prompt, job_id=None):
        events = asyncio.Queue()

        async def work():
            task = asyncio.current_task()
            self.connection.tasks.add(task)
            execution = asyncio.create_task(
                self.execute(request, prompt, events.put_nowait, job_id=job_id)
            )
            try:
                if job_id:
                    await execution
                else:
                    await asyncio.wait_for(execution, self.services.timeout)
            except asyncio.CancelledError:
                events.put_nowait({
                    "type": "sdk.error",
                    "error": localized_message("provider.copilot.error.interrupted"),
                })
                raise
            except TimeoutError:
                self.services.logger.error("Timeout durante l'esecuzione di Copilot SDK")
                events.put_nowait({
                    "type": "sdk.error",
                    "error": localized_message("provider.copilot.error.timeout"),
                })
            except Exception as exc:
                self.services.logger.exception("Esecuzione Copilot SDK fallita")
                events.put_nowait({
                    "type": "sdk.error",
                    "error": exc.message if isinstance(exc, LocalizedError)
                    else str(exc) or localized_message("provider.copilot.error.generic"),
                })
            finally:
                if not execution.done():
                    execution.cancel()
                await asyncio.gather(execution, return_exceptions=True)
                self.connection.tasks.discard(task)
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
        self.connection.start()
        iterator = self.stream_events(request, prompt, job_id=self.services.job_id())
        try:
            while True:
                try:
                    yield self.connection.host.run(iterator.__anext__, timeout=None)
                except StopAsyncIteration:
                    break
                except concurrent.futures.CancelledError as exc:
                    raise RuntimeError("Elaborazione SDK interrotta") from exc
        finally:
            try:
                self.connection.host.run(iterator.aclose, timeout=25)
            except TimeoutError:
                self.connection.failure = localized_message("provider.copilot.error.streamCloseUnconfirmed")
                self.services.logger.error("Interruzione SDK non confermata")


_STREAM_FINISHED = object()
