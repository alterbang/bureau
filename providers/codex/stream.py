"""Translation of Codex events into Bureau job events."""

import asyncio
from contextlib import aclosing
from datetime import datetime, timezone

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError
from .history import tool_activity
from .models import TurnUsage


async def stream(args, prompt, *, manager, run_db, job_id, sse, logger):
    reply, model, terminal = "", args.model, None
    turn_id, usage = None, TurnUsage()
    try:
        await asyncio.to_thread(manager.start)
        async with aclosing(manager.stream_events(args, prompt, job_id=job_id)) as events:
            async for event in events:
                method, params = event["method"], event.get("params") or {}
                if method == "turn/started":
                    turn_id = params["turn"]["id"]
                    manager.context_usage.pop(args.chat_id, None)
                    yield sse({"type": "sdk.turn.accepted", "message_id": turn_id})
                elif method == "thread/tokenUsage/updated" and turn_id and params.get("turnId") == turn_id:
                    context = usage.update(params.get("tokenUsage"))
                    if context:
                        manager.context_usage[args.chat_id] = context
                        yield sse({"type": "sdk.context", "context": context})
                elif method == "item/agentMessage/delta":
                    yield sse({"type": "assistant.message.delta", "content": params["delta"]})
                elif method in {"item/reasoning/summaryTextDelta", "item/reasoning/textDelta"}:
                    yield sse({"type": "assistant.reasoning.delta",
                               "reasoning_id": params["itemId"], "content": params["delta"]})
                elif method == "item/started":
                    activity = tool_activity(params["item"])
                    if activity:
                        yield sse({"type": "tool.execution_start", "data": activity})
                elif method == "item/completed" and params["item"]["type"] == "imageGeneration":
                    image = await asyncio.to_thread(
                        manager.generated_image, args.chat_id, params["item"],
                    )
                    if image:
                        yield sse({"type": "tool.image", "image": image})
                elif method == "item/completed" and params["item"]["type"] == "agentMessage":
                    reply = params["item"]["text"]
                elif method == "turn/completed":
                    terminal = params["turn"]
        if terminal is None:
            raise LocalizedRuntimeError("provider.codex.error.noResponse")
        if terminal["status"] == "interrupted":
            if job_id:
                def confirm_abort(db):
                    db.execute("UPDATE chat_jobs SET abort_state = 'confirmed' WHERE id = ?", (job_id,))
                await run_db(confirm_abort)
            yield sse({"type": "cancelled", "chat_id": args.chat_id})
            return
        if terminal["status"] != "completed":
            error = (terminal.get("error") or {}).get("message")
            if error:
                raise RuntimeError(error)
            raise LocalizedRuntimeError("provider.codex.error.turnFailed")
        thread = (await manager.call_async("thread/read", {"threadId": args.chat_id}))["thread"]
        model = thread.get("model") or (None if model == "auto" else model)
        yield sse({
            "type": "done", "reply": reply, "chat_id": args.chat_id, "model": model,
            "chat_model": args.model, "provider": "codex",
            "ts": datetime.now(timezone.utc).isoformat(), "usage": None,
            "turn_id": turn_id, "message_usage": usage.message,
            "auto_model": False, "pending_plan": False,
        })
    except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
        logger.error("Runner Codex non disponibile: %s", exc)
        localized = isinstance(exc, LocalizedError)
        yield sse({
            "type": "error", "chat_id": args.chat_id,
            "error": exc.message if localized else str(exc),
            **({"_bureau_localize_error": True} if localized else {}),
        })
