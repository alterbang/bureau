"""Translation of Claude events into Bureau job events."""

import asyncio
import math
import sqlite3
from datetime import datetime, timezone

from bureau.core.async_host import iterate_sync
from bureau.core.service_result import LocalizedError, localized_message
from .models import claude_live_message_usage


def stream(request, prompt, attachments, *, manager, run_db, job_id, sse, logger):
    return iterate_sync(manager.host, stream_async(
        request, prompt, attachments, manager=manager, run_db=run_db,
        job_id=job_id, sse=sse, logger=logger,
    ))


async def stream_async(request, prompt, attachments, *, manager, run_db, job_id, sse, logger):
    result, error, cancelled = None, None, False
    was_new_session = request.is_new
    events = None
    try:
        await asyncio.to_thread(manager.start)
        events = manager.stream_events(request, prompt, job_id=job_id)
        async for event in events:
            if event["type"] == "claude.result":
                result = event
            elif event["type"] == "claude.error":
                error = event["error"]
            elif event["type"] == "claude.cancelled":
                cancelled = True
            else:
                yield sse(event)
        if cancelled:
            if job_id:
                def confirm_abort(db):
                    db.execute("UPDATE chat_jobs SET abort_state = 'confirmed' WHERE id = ?",
                               (job_id,))
                await run_db(confirm_abort)
            yield sse({"type": "cancelled", "chat_id": request.chat_id})
            return
        if not error and result is None:
            error = localized_message("provider.claude.error.noResponse")
        if not error and request.mode == "plan" and not result["reply"].strip():
            error = localized_message("provider.claude.error.noResponse")
        if error:
            if isinstance(error, dict) and set(error) == {
                "$bureau_message", "parameters",
            }:
                yield sse({
                    "type": "error",
                    "error": error,
                    "chat_id": request.chat_id,
                    "usage": None,
                    "_bureau_localize_error": job_id is None,
                })
                return
            raise RuntimeError(error)
        total_cost = result.get("session_cost_usd")
        turn_cost = None
        if (type(total_cost) in (int, float) and math.isfinite(total_cost)
                and total_cost >= 0):
            with manager.session_costs_lock:
                previous_cost = manager.session_costs.get(request.chat_id)
                if previous_cost is not None and total_cost >= previous_cost:
                    turn_cost = total_cost - previous_cost
                elif previous_cost is None and was_new_session:
                    turn_cost = total_cost
                elif previous_cost is not None:
                    turn_cost = total_cost
                manager.session_costs[request.chat_id] = total_cost
                if len(manager.session_costs) > 128:
                    del manager.session_costs[
                        next(iter(manager.session_costs))
                    ]
        message_usage = claude_live_message_usage(result.get("usage"), turn_cost)
        session_usage = (
            {"cost_usd": total_cost}
            if type(total_cost) in (int, float) and math.isfinite(total_cost) and total_cost >= 0
            else None
        )
        def persist_plan(db):
            db.execute(
                "UPDATE chats SET pending_plan = ? WHERE id = ?",
                ("1" if request.mode == "plan" else None, request.chat_id),
            )
        await run_db(persist_plan)
        yield sse({"type": "done", "reply": result["reply"].strip(), "model": result["model"],
                   "usage": session_usage, "chat_id": request.chat_id,
                   "ts": datetime.now(timezone.utc).isoformat(), "auto_model": False,
                   "message_uuid": result["message_uuid"],
                   "message_usage": message_usage, "pending_plan": request.mode == "plan",
                   "provider": "claude"})
    except (OSError, RuntimeError, ImportError, sqlite3.Error) as exc:
        logger.error("Runner Claude non disponibile: %s", exc)
        localized = isinstance(exc, LocalizedError)
        yield sse({
            "type": "error", "error": exc.message if localized else str(exc),
            "chat_id": request.chat_id, "usage": None,
            **({"_bureau_localize_error": True} if localized and job_id is None else {}),
        })
    finally:
        if events is not None:
            await events.aclose()
        def cleanup():
            for attachment in attachments:
                attachment.unlink(missing_ok=True)
        await asyncio.to_thread(cleanup)
