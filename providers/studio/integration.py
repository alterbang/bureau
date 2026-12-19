"""Adattatore Bureau per Copilot Studio tramite Direct Line."""

import uuid
import json
from contextlib import aclosing
from dataclasses import dataclass

from bureau.core.providers import LocalizedDirectLineError
from bureau.core.service_result import localized_message


@dataclass(frozen=True)
class StudioChatRequest:
    chat_id: str


class StudioProvider:
    provider_id = "studio"
    default_mode = "agent"

    def __init__(self, *, get_db, configured, stream, stream_async, prompt, sse):
        self.get_db = get_db
        self.configured = configured
        self.stream_conversation = stream
        self.stream_conversation_async = stream_async
        self.generate_prompt = prompt
        self.sse = sse

    @property
    def generation(self):
        return None

    def close(self):
        pass

    def accepts_request(self, request):
        return isinstance(request, StudioChatRequest)

    def available(self):
        return True

    def list_chats(self, db, running_chat_ids, running_job_ids):
        rows = db.execute(
            """SELECT c.id, c.title, c.created_at, c.permissions,
                      MAX(m.ts) AS last_message_at
               FROM chats c LEFT JOIN studio_messages m ON m.chat_id = c.id
               WHERE c.provider = 'studio'
               GROUP BY c.id
               ORDER BY COALESCE(MAX(m.ts), c.created_at) DESC"""
        ).fetchall()
        return [
            {
                "id": row["id"], "title": row["title"], "created_at": row["created_at"],
                "last_message_at": row["last_message_at"] or row["created_at"],
                "permissions": json.loads(row["permissions"]), "mode": self.default_mode,
                "model": "Copilot Studio", "provider": self.provider_id, "usage": None,
                "pending_plan": False, "running": row["id"] in running_chat_ids,
                "job_id": running_job_ids.get(row["id"]), "mcp_servers": [],
                "tool_permissions": [], "cwd": None,
            }
            for row in rows
        ]

    def history(self, chat_id, working_directory=None):
        rows = self.get_db().execute(
            "SELECT role, content, ts FROM studio_messages "
            "WHERE chat_id = ? ORDER BY id", (chat_id,),
        ).fetchall()
        return [
            {"role": row["role"], "content": row["content"], "ts": row["ts"],
             "model": "Copilot Studio" if row["role"] == "bot" else None}
            for row in rows
        ]

    def autoname_messages(self, chat_id):
        rows = self.get_db().execute(
            "SELECT role, content FROM studio_messages "
            "WHERE chat_id = ? ORDER BY id DESC LIMIT 24", (chat_id,),
        ).fetchall()
        return list(reversed(rows))

    def create_chat(self, working_directory=None):
        if not self.configured():
            raise LocalizedDirectLineError(
                "provider.studio.validation.secret", status_code=409,
            )
        return str(uuid.uuid4())

    def persist_chat(self, db, chat_id, working_directory, created_at):
        db.execute(
            "INSERT INTO chats (id, title, created_at, provider, mode) "
            "VALUES (?, 'Chat Copilot Studio', ?, 'studio', ?)",
            (chat_id, created_at, self.default_mode),
        )
        db.commit()

    def normalize_mode(self, mode):
        return self.default_mode

    def validate_submission(
        self, *, plan, mode, permissions, async_request, selected_servers,
        requested_tools, attachments, image_types=None, has_uploads=False,
    ):
        if has_uploads:
            return 400, localized_message("provider.studio.validation.attachments")
        if plan:
            return 400, localized_message("provider.studio.validation.plan")
        if not self.configured():
            return 409, localized_message("provider.studio.validation.secret")
        return None

    def create_request(self, chat_id, model, mode, working_directory, attachments):
        return StudioChatRequest(chat_id)

    def stream(self, args, prompt):
        yield self.sse({
            "type": "chat_created", "chat_id": args.chat_id,
            "title": prompt[:60],
        })
        yield from self.stream_conversation(args.chat_id, prompt)

    async def stream_async(self, args, prompt, job_id):
        yield self.sse({
            "type": "chat_created", "chat_id": args.chat_id,
            "title": prompt[:60],
        })
        async with aclosing(self.stream_conversation_async(args.chat_id, prompt)) as events:
            async for event in events:
                yield event

    def prompt(self, prompt):
        return self.generate_prompt(prompt)

    def rename(self, chat_id, title):
        db = self.get_db()
        db.execute("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id))
        db.commit()

    def delete_session(self, chat_id):
        db = self.get_db()
        db.execute("DELETE FROM studio_messages WHERE chat_id = ?", (chat_id,))
        db.commit()
