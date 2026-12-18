"""Lettura della cronologia nativa Codex."""

from .models import codex_timestamp
from bureau.core.image_commands import image_command_display


def read_messages(chat_id, manager):
    if chat_id in manager.pending_threads:
        return []
    messages = []
    for turn in manager.pages("thread/turns/list", {
        "threadId": chat_id, "sortDirection": "asc", "itemsView": "full",
    }):
        for item in turn["items"]:
            if item["type"] == "imageGeneration":
                completed = turn.get("completedAt")
                image = manager.generated_image(
                    chat_id, item, codex_timestamp(completed) if completed else None,
                )
                if image:
                    messages.append(image)
                continue
            if item["type"] not in {"userMessage", "agentMessage"}:
                continue
            user = item["type"] == "userMessage"
            text = ("\n".join(part["text"] for part in item["content"] if part["type"] == "text")
                    if user else item["text"])
            if text:
                timestamp = turn.get("startedAt") if user else turn.get("completedAt")
                messages.append({
                    "role": "user" if user else "bot",
                    "content": image_command_display(text) if user else text,
                    "event_id": item["id"], "ts": codex_timestamp(timestamp) if timestamp else None,
                    "model": None, "usage": None, "auto_model": False,
                })
    return messages
