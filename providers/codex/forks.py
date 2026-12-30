"""Native Codex forks and turn boundaries."""

import hashlib
import json
import re
from collections import Counter

from bureau.core.image_commands import image_command_display
from bureau.core.providers import valid_session_id
from bureau.core.service_result import LocalizedRuntimeError
from .config import INTERACTIVE_CONFIG
from .models import codex_timestamp


def valid_event_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.:-]{1,256}", value))


def rewind_points(manager, chat_id):
    if chat_id in manager.pending_threads:
        return {"points": [], "history_revision": None}
    revision = hashlib.sha256()
    previous = None
    points = []
    users = Counter()
    turns = Counter()
    for turn in manager.pages("thread/turns/list", {
        "threadId": chat_id, "sortDirection": "asc", "itemsView": "full",
    }):
        revision.update(json.dumps(turn, sort_keys=True, separators=(",", ":")).encode())
        turn_id = turn.get("id")
        if valid_event_id(turn_id):
            turns[turn_id] += 1
        if turn.get("status") not in {"completed", "interrupted", "failed"}:
            return {"points": [], "history_revision": None}
        messages = [item for item in turn["items"] if item["type"] == "userMessage"]
        users.update(item["id"] for item in messages if valid_event_id(item.get("id")))
        # A steer inside a turn has no independent fork boundary.
        if previous and messages and valid_event_id(messages[0].get("id")):
            text = "\n".join(
                part["text"] for part in messages[0]["content"] if part["type"] == "text"
            )
            if text.strip():
                started = turn.get("startedAt")
                points.append({
                    "event_id": messages[0]["id"], "fork_boundary": previous,
                    "timestamp": codex_timestamp(started) if started is not None else None,
                    "user_message": image_command_display(text),
                    "can_restore_files": False, "turn_changed_files": False,
                    "file_count": 0, "lines_added": 0, "lines_removed": 0,
                })
        previous = turn_id if valid_event_id(turn_id) else None
    return {
        "points": [point for point in points
                   if users[point["event_id"]] == turns[point["fork_boundary"]] == 1],
        "history_revision": revision.hexdigest(),
    }


def fork_thread(manager, chat_id, **options):
    result = manager.call("thread/fork", {
        "threadId": chat_id, "excludeTurns": True, "config": INTERACTIVE_CONFIG, **options,
    })
    thread = result.get("thread") if isinstance(result, dict) else None
    new_id = thread.get("id") if isinstance(thread, dict) else None
    if (not valid_session_id(new_id) or new_id == chat_id
            or thread.get("forkedFromId", chat_id) != chat_id):
        raise LocalizedRuntimeError("api.chat.copy.failed")
    with manager.lock:
        manager.loaded.add(new_id)
    return new_id
