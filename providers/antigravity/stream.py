"""Translation of ACP events into Bureau job events."""

import asyncio
from datetime import datetime, timezone

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError
from .models import antigravity_turn_usage
from .images import AcpImages


async def stream(args, prompt, *, manager, permission, run_db, job_id, sse, logger):
    reply, terminal = "", None
    events = None
    images = AcpImages(manager, args.chat_id)
    try:
        await asyncio.to_thread(manager.start)
        events = manager.stream_events(args, prompt, job_id)
        async for event in events:
            method, params = event.get("method"), event.get("params") or {}
            if method == "session/request_permission":
                await permission(event)
            elif "id" in event and method:
                await manager.send_async({"id": event["id"], "error": {
                    "code": -32601, "message": "Richiesta ACP non supportata da Bureau",
                }})
                raise LocalizedRuntimeError(
                    "provider.antigravity.error.unsupportedRequest", {"method": method},
                )
            elif method == "session/update":
                update = params.get("update") or {}
                kind = update.get("sessionUpdate")
                content = update.get("content") or {}
                if kind in {"tool_call", "tool_call_update"} or (
                    kind == "agent_message_chunk" and content.get("type") == "image"
                ):
                    for image in await asyncio.to_thread(images.observe, update):
                        yield sse({"type": "tool.image", "image": image})
                if kind == "agent_message_chunk" and content.get("type") == "text":
                    text = content.get("text", "")
                    reply += text
                    yield sse({"type": "assistant.message.delta", "content": text})
                elif kind == "agent_thought_chunk" and content.get("type") == "text":
                    yield sse({"type": "assistant.reasoning.delta",
                               "reasoning_id": update.get("messageId", "antigravity"),
                               "content": content.get("text", "")})
                elif kind == "tool_call":
                    yield sse({"type": "tool.execution_start", "data": {
                        "toolName": update.get("name") or update.get("title") or "tool",
                        "toolCallId": update.get("toolCallId"),
                        "arguments": update.get("rawInput") or {},
                    }})
                elif kind == "usage_update":
                    used = update.get("used")
                    size = update.get("size")
                    if (isinstance(used, int) and not isinstance(used, bool) and used >= 0
                            and isinstance(size, int) and not isinstance(size, bool)
                            and size > 0 and used <= size):
                        yield sse({"type": "sdk.context", "context": {
                            "current_tokens": used,
                            "token_limit": size,
                        }})
                elif kind == "current_model_update":
                    model_id = update.get("currentModelId") or update.get("modelId")
                    if isinstance(model_id, str) and model_id:
                        with manager.lock:
                            manager.models[args.chat_id] = model_id
            elif method == "bureau/result":
                terminal = params
                if "![" in reply:
                    for image in await asyncio.to_thread(images.from_text, reply):
                        yield sse({"type": "tool.image", "image": image})
        if not terminal:
            raise LocalizedRuntimeError("provider.antigravity.error.noResponse")
        if terminal.get("stopReason") == "cancelled":
            def confirm_abort(db):
                db.execute("UPDATE chat_jobs SET abort_state = 'confirmed' WHERE id = ?", (job_id,))
            await run_db(confirm_abort)
            yield sse({"type": "cancelled", "chat_id": args.chat_id})
            return
        if terminal.get("stopReason") != "end_turn":
            raise LocalizedRuntimeError(
                "provider.antigravity.error.turnStopped",
                {"reason": terminal.get("stopReason")},
            )
        with manager.lock:
            used_model = (
                manager.models.get(args.chat_id)
                if args.model == "auto" else args.model
            )
        message_usage = antigravity_turn_usage(terminal.get("usage"))
        yield sse({"type": "done", "reply": reply, "chat_id": args.chat_id,
                   "model": used_model,
                   "chat_model": args.model, "provider": "antigravity",
                   "ts": datetime.now(timezone.utc).isoformat(), "usage": message_usage,
                   "message_usage": message_usage, "auto_model": False, "pending_plan": False})
    except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
        with manager.lock:
            active = args.chat_id in manager.turns
            if active:
                manager.blocked_sessions.add(args.chat_id)
        if active:
            try:
                await manager.interrupt_async(args.chat_id)
            except (OSError, RuntimeError):
                logger.exception("Interruzione Antigravity non confermata")
        logger.error("Runner Antigravity non disponibile: %s", exc)
        localized = isinstance(exc, LocalizedError)
        yield sse({
            "type": "error", "chat_id": args.chat_id,
            "error": exc.message if localized else str(exc),
            **({"_bureau_localize_error": True} if localized else {}),
        })
    finally:
        if events is not None:
            await events.aclose()
