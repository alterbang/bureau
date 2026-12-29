"""Adaptation of modular Copilot turns to Bureau job events."""

import asyncio
import sqlite3

from bureau.core.async_host import iterate_sync
from bureau.core.service_result import LocalizedError, localized_message


def stream(args, prompt, chat_id, model, plan, attachments,
           *, manager, run_db, mark_auto_model_response, latest_message_usage,
           cleanup_job_files, sse, logger, auto_model=False, job_id=None):
    return iterate_sync(manager.connection.host, stream_async(
        args, prompt, chat_id, model, plan, attachments, manager=manager,
        run_db=run_db, mark_auto_model_response=mark_auto_model_response,
        latest_message_usage=latest_message_usage, cleanup_job_files=cleanup_job_files,
        sse=sse, logger=logger, auto_model=auto_model, job_id=job_id,
    ))


async def stream_async(args, prompt, chat_id, model, plan, attachments,
                       *, manager, run_db, mark_auto_model_response, latest_message_usage,
                       cleanup_job_files, sse, logger, auto_model=False, job_id=None):
    events = None
    reply, used_model, timestamp, error = None, None, None, None
    command_output = None
    cancelled = False
    generated_image = False
    try:
        await asyncio.to_thread(manager.connection.start)
        events = manager.stream_events(args, prompt, job_id=job_id)
        async for event in events:
            if event["type"] == "sdk.message":
                reply, used_model, timestamp = event["content"], event["model"], event["ts"]
            elif event["type"] == "sdk.command.result":
                command_output = event["content"]
            elif event["type"] == "sdk.turn.accepted":
                yield sse({"type": "sdk.turn.accepted",
                           "message_id": event["message_id"]})
            elif event["type"] == "sdk.cancelled":
                cancelled = True
            elif event["type"] == "sdk.error":
                error = event["error"]
            else:
                if event["type"] == "tool.image" and event["image"].get("generation"):
                    generated_image = True
                yield sse(event)
        if cancelled:
            yield sse({"type": "cancelled", "chat_id": chat_id})
            return
        if not error and command_output is not None:
            yield sse({
                "type": "done", "reply": command_output, "chat_id": chat_id,
                "chat_model": model, "native_command": True,
            })
            return
        if not error and not isinstance(reply, str):
            if generated_image:
                reply = ""
            else:
                error = localized_message("provider.copilot.error.noResponse")
        if error:
            if isinstance(error, dict) and set(error) == {
                "$bureau_message", "parameters",
            }:
                yield sse({
                    "type": "error",
                    "error": error,
                    "chat_id": chat_id,
                    "usage": None,
                    "_bureau_localize_error": job_id is None,
                })
                return
            raise RuntimeError(error)
        def finish_chat(db):
            if auto_model:
                mark_auto_model_response(db, chat_id, timestamp)
            # Auto resta Auto per preservare livello Fusion e sconto.
            db.execute("UPDATE chats SET model = COALESCE(model, ?), pending_plan = ? WHERE id = ?",
                       ("auto" if model == "auto" else used_model or model,
                        "1" if plan else None, chat_id))
            return db.execute(
                "SELECT model FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()["model"]

        chat_model = await run_db(finish_chat)
        message_usage = await asyncio.to_thread(latest_message_usage, chat_id)
        yield sse({"type": "done", "reply": reply.strip(), "model": used_model,
                   "chat_model": chat_model,
                   "usage": message_usage, "chat_id": chat_id,
                   "ts": timestamp, "auto_model": auto_model,
                   "message_usage": message_usage, "pending_plan": plan})
    except (OSError, RuntimeError, ImportError, sqlite3.Error) as exc:
        logger.error("Runner SDK non disponibile: %s", exc)
        localized = isinstance(exc, LocalizedError)
        yield sse({
            "type": "error", "error": exc.message if localized else str(exc),
            "chat_id": chat_id, "usage": None,
            **({"_bureau_localize_error": True} if localized and job_id is None else {}),
        })
    finally:
        if events is not None:
            await events.aclose()
        await asyncio.to_thread(cleanup_job_files, attachments)
