"""Conversazioni e turni Copilot Studio tramite Direct Line."""

import asyncio
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

from cryptography.fernet import InvalidToken

from bureau.core.providers import LocalizedDirectLineError
from bureau.core.service_result import LocalizedError
from .directline import DirectLineError


def conversation_token(db, chat_id, *, cipher, request, read_secret, start):
    user_id = f"dl_{chat_id}"
    row = db.execute(
        "SELECT directline_conversation_id, directline_token_enc "
        "FROM chats WHERE id = ? AND provider = 'studio'",
        (chat_id,),
    ).fetchone()
    if row is None:
        raise LocalizedDirectLineError("provider.studio.error.chatNotFound")
    if row["directline_conversation_id"] and row["directline_token_enc"]:
        try:
            old_token = cipher().decrypt(
                row["directline_token_enc"].encode("ascii")
            ).decode("utf-8")
        except (ValueError, UnicodeDecodeError, InvalidToken) as exc:
            raise LocalizedDirectLineError(
                "provider.studio.error.tokenUnreadable"
            ) from exc
        refreshed = request("tokens/refresh", "POST", old_token)
        token = refreshed.get("token")
        if not isinstance(token, str) or not token:
            raise LocalizedDirectLineError("provider.studio.error.invalidToken")
        conversation_id = row["directline_conversation_id"]
    else:
        secret = read_secret()
        generated = request(
            "tokens/generate",
            "POST",
            secret,
            {"user": {"id": user_id}},
        )
        token = generated.get("token")
        if not isinstance(token, str) or not token:
            raise LocalizedDirectLineError("provider.studio.error.invalidToken")
        conversation_id, token = start(
            db, chat_id, token
        )
    encrypted_token = cipher().encrypt(
        token.encode("utf-8")
    ).decode("ascii")
    db.execute(
        "UPDATE chats SET directline_conversation_id = ?, directline_token_enc = ? "
        "WHERE id = ?",
        (conversation_id, encrypted_token, chat_id),
    )
    db.commit()
    return conversation_id, token, user_id


def start_conversation(db, chat_id, token, *, request, cipher):
    started = request("conversations", "POST", token)
    conversation_id = started.get("conversationId")
    token = started.get("token", token)
    if not isinstance(conversation_id, str) or not conversation_id:
        raise LocalizedDirectLineError(
            "provider.studio.error.invalidConversation"
        )
    encrypted_token = cipher().encrypt(
        token.encode("utf-8")
    ).decode("ascii")
    db.execute(
        "UPDATE chats SET directline_conversation_id = ?, directline_token_enc = ? "
        "WHERE id = ?",
        (conversation_id, encrypted_token, chat_id),
    )
    db.commit()
    return conversation_id, token


async def stream(chat_id, prompt, *, run_db, cipher, read_secret, request, timeout, sse):
    async def send_request(path, method, token, body=None):
        return await asyncio.to_thread(request, path, method, token, body)

    async def save_token(conversation_id, token):
        def persist(db):
            encrypted = cipher().encrypt(token.encode("utf-8")).decode("ascii")
            db.execute(
                "UPDATE chats SET directline_conversation_id = ?, directline_token_enc = ? "
                "WHERE id = ?",
                (conversation_id, encrypted, chat_id),
            )
        await run_db(persist)

    async def start(token):
        started = await send_request("conversations", "POST", token)
        conversation_id = started.get("conversationId")
        token = started.get("token", token)
        if not isinstance(conversation_id, str) or not conversation_id:
            raise LocalizedDirectLineError("provider.studio.error.invalidConversation")
        if not isinstance(token, str) or not token:
            raise LocalizedDirectLineError("provider.studio.error.invalidToken")
        await save_token(conversation_id, token)
        return conversation_id, token

    async def conversation():
        def read_row(db):
            return db.execute(
                "SELECT directline_conversation_id, directline_token_enc "
                "FROM chats WHERE id = ? AND provider = 'studio'", (chat_id,),
            ).fetchone()
        row = await run_db(read_row)
        if row is None:
            raise LocalizedDirectLineError("provider.studio.error.chatNotFound")
        user_id = f"dl_{chat_id}"
        if row["directline_conversation_id"] and row["directline_token_enc"]:
            def decrypt():
                try:
                    return cipher().decrypt(
                        row["directline_token_enc"].encode("ascii")
                    ).decode("utf-8")
                except (ValueError, UnicodeDecodeError, InvalidToken) as exc:
                    raise LocalizedDirectLineError(
                        "provider.studio.error.tokenUnreadable"
                    ) from exc
            old_token = await asyncio.to_thread(decrypt)
            refreshed = await send_request("tokens/refresh", "POST", old_token)
            token = refreshed.get("token")
            if not isinstance(token, str) or not token:
                raise LocalizedDirectLineError("provider.studio.error.invalidToken")
            conversation_id = row["directline_conversation_id"]
            await save_token(conversation_id, token)
        else:
            secret = await asyncio.to_thread(read_secret)
            generated = await send_request(
                "tokens/generate", "POST", secret, {"user": {"id": user_id}},
            )
            token = generated.get("token")
            if not isinstance(token, str) or not token:
                raise LocalizedDirectLineError("provider.studio.error.invalidToken")
            conversation_id, token = await start(token)
        return conversation_id, token, user_id

    def save_user_message(db):
        db.execute(
            "INSERT INTO studio_messages (chat_id, role, content, ts) "
            "VALUES (?, 'user', ?, ?)",
            (chat_id, prompt, datetime.now(timezone.utc).isoformat()),
        )
        db.execute(
            "UPDATE chats SET title = CASE WHEN title = 'Chat Copilot Studio' "
            "THEN ? ELSE title END WHERE id = ?",
            (prompt[:60] or "Chat Copilot Studio", chat_id),
        )

    await run_db(save_user_message)
    try:
        conversation_id, token, user_id = await conversation()
        try:
            activities = await send_request(
                f"conversations/{conversation_id}/activities", "GET", token
            )
        except DirectLineError as exc:
            if exc.status_code != 404:
                raise
            # Tokens created before explicit start may carry a conversation ID
            # that the service has not opened yet.
            conversation_id, token = await start(token)
            activities = await send_request(
                f"conversations/{conversation_id}/activities", "GET", token
            )
        watermark = activities.get("watermark")
        await send_request(
            f"conversations/{conversation_id}/activities",
            "POST",
            token,
            {"type": "message", "from": {"id": user_id}, "text": prompt},
        )
        deadline = time.monotonic() + timeout
        replies = []
        while time.monotonic() < deadline:
            query = f"conversations/{conversation_id}/activities"
            if watermark is not None:
                query += "?" + urlencode({"watermark": watermark})
            activities = await send_request(query, "GET", token)
            watermark = activities.get("watermark", watermark)
            for activity in activities.get("activities", []):
                if (
                    isinstance(activity, dict)
                    and activity.get("type") == "message"
                    and (activity.get("from") or {}).get("id") != user_id
                    and isinstance(activity.get("text"), str)
                    and activity["text"].strip()
                ):
                    replies.append(activity["text"].strip())
            if replies:
                reply = "\n\n".join(replies)
                ts = datetime.now(timezone.utc).isoformat()
                def save_reply(db):
                    db.execute(
                        "INSERT INTO studio_messages (chat_id, role, content, ts) "
                        "VALUES (?, 'bot', ?, ?)",
                        (chat_id, reply, ts),
                    )
                await run_db(save_reply)
                yield sse({
                    "type": "done", "reply": reply, "model": "Copilot Studio",
                    "usage": None, "chat_id": chat_id, "ts": ts,
                    "pending_plan": False,
                })
                return
            yield ": attesa\n\n"
            await asyncio.sleep(1)
        raise LocalizedDirectLineError("provider.studio.error.responseTimeout")
    except DirectLineError as exc:
        localized = isinstance(exc, LocalizedError)
        yield sse({
            "type": "error",
            "error": exc.message if localized else str(exc),
            "chat_id": chat_id,
            **({"_bureau_localize_error": True} if localized else {}),
        })


async def prompt_text(prompt, *, read_secret, request, timeout):
    async def send_request(path, method, token, body=None):
        return await asyncio.to_thread(request, path, method, token, body)

    secret = await asyncio.to_thread(read_secret)
    user_id = f"dl_autoname_{uuid.uuid4().hex}"
    generated = await send_request(
        "tokens/generate", "POST", secret, {"user": {"id": user_id}},
    )
    if not isinstance(generated, dict):
        raise LocalizedDirectLineError("provider.studio.error.invalidResponse")
    token = generated.get("token")
    if not isinstance(token, str) or not token:
        raise LocalizedDirectLineError("provider.studio.error.invalidToken")
    started = await send_request("conversations", "POST", token)
    if not isinstance(started, dict):
        raise LocalizedDirectLineError("provider.studio.error.invalidResponse")
    conversation_id = started.get("conversationId")
    token = started.get("token", token)
    if not isinstance(conversation_id, str) or not conversation_id:
        raise LocalizedDirectLineError(
            "provider.studio.error.invalidConversation"
        )
    if not isinstance(token, str) or not token:
        raise LocalizedDirectLineError("provider.studio.error.invalidToken")
    activities = await send_request(
        f"conversations/{conversation_id}/activities", "GET", token
    )
    if not isinstance(activities, dict):
        raise LocalizedDirectLineError("provider.studio.error.invalidActivities")
    activity_list = activities.get("activities", [])
    if not isinstance(activity_list, list):
        raise LocalizedDirectLineError("provider.studio.error.invalidActivities")
    watermark = activities.get("watermark")
    await send_request(
        f"conversations/{conversation_id}/activities", "POST", token,
        {"type": "message", "from": {"id": user_id}, "text": prompt},
    )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        query = f"conversations/{conversation_id}/activities"
        if watermark is not None:
            query += "?" + urlencode({"watermark": watermark})
        activities = await send_request(query, "GET", token)
        if not isinstance(activities, dict):
            raise LocalizedDirectLineError("provider.studio.error.invalidActivities")
        activity_list = activities.get("activities", [])
        if not isinstance(activity_list, list):
            raise LocalizedDirectLineError("provider.studio.error.invalidActivities")
        watermark = activities.get("watermark", watermark)
        replies = [
            activity["text"].strip()
            for activity in activity_list
            if (
                isinstance(activity, dict)
                and activity.get("type") == "message"
                and (activity.get("from") or {}).get("id") != user_id
                and isinstance(activity.get("text"), str)
                and activity["text"].strip()
            )
        ]
        if replies:
            return "\n\n".join(replies)
        await asyncio.sleep(1)
    raise LocalizedDirectLineError("provider.studio.error.titleTimeout")
