"""Native Codex history and activity previews."""

from .models import codex_timestamp
from bureau.core.image_commands import image_command_display


def tool_activity(item):
    kind = item["type"]
    if kind not in {
        "commandExecution", "fileChange", "mcpToolCall", "dynamicToolCall", "webSearch",
        "collabAgentToolCall", "subAgentActivity", "imageView", "imageGeneration",
        "contextCompaction",
    }:
        return None
    # Keep tool output, patches and arbitrary MCP payloads out of the activity log.
    arguments = {
        key: item[key] for key in ("command", "query", "path") if item.get(key)
    }
    if kind == "fileChange":
        arguments["path"] = ", ".join(change["path"] for change in item["changes"])
    elif item.get("tool"):
        arguments["description"] = ".".join(filter(None, (item.get("server"), item["tool"])))
    elif kind == "subAgentActivity":
        arguments["description"] = item.get("agentPath")
    return {"toolName": kind, "toolCallId": item["id"], "arguments": arguments}


def read_messages(chat_id, manager, usage_by_turn=None):
    if chat_id in manager.pending_threads:
        return []
    messages = []
    for turn in manager.pages("thread/turns/list", {
        "threadId": chat_id, "sortDirection": "asc", "itemsView": "full",
    }):
        answer = None
        for item in turn["items"]:
            if item["type"] == "imageGeneration":
                completed = turn.get("completedAt")
                image = manager.generated_image(
                    chat_id, item, codex_timestamp(completed) if completed else None,
                )
                if image:
                    messages.append(image)
                continue
            activity = tool_activity(item)
            if activity:
                messages.append({
                    "role": "tool", "content": activity["toolName"], "data": activity,
                    "model": None, "ts": None, "event_id": item["id"],
                })
                continue
            if item["type"] == "reasoning":
                text = "\n\n".join(item.get("summary") or item.get("content") or []).strip()
                if text:
                    messages.append({
                        "role": "thought", "content": text, "model": None,
                        "ts": None, "event_id": item["id"],
                    })
                continue
            if item["type"] not in {"userMessage", "agentMessage", "plan"}:
                continue
            user = item["type"] == "userMessage"
            role = "plan" if item["type"] == "plan" else "user" if user else "bot"
            text = ("\n".join(part["text"] for part in item["content"] if part["type"] == "text")
                    if user else item["text"])
            if text:
                timestamp = turn.get("startedAt") if user else turn.get("completedAt")
                messages.append({
                    "role": role,
                    "content": image_command_display(text) if user else text,
                    **({"message_id": item["clientId"]} if user and item.get("clientId") else {}),
                    "event_id": item["id"], "ts": codex_timestamp(timestamp) if timestamp else None,
                    "model": None, "usage": None, "auto_model": False,
                })
                if role == "bot":
                    answer = messages[-1]
        if answer and usage_by_turn and turn.get("id") in usage_by_turn:
            answer["usage"], answer["model"] = usage_by_turn[turn["id"]]
    return messages
