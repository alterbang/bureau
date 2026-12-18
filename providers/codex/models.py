"""Codex session requests and metadata."""

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class CodexChatRequest:
    chat_id: str
    model: str
    mode: str
    working_directory: str
    images: tuple = ()


def codex_timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def codex_chat_metadata(thread):
    return {
        "id": thread["id"], "title": thread.get("name") or thread.get("preview") or "Chat Codex",
        "created_at": codex_timestamp(thread["createdAt"]),
        "last_message_at": codex_timestamp(thread["updatedAt"]),
        "cwd": thread["cwd"],
    }
