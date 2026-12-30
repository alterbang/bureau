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
    reasoning_effort: str | None = None


def _nonnegative_integer(value):
    return type(value) is int and value >= 0


class TurnUsage:
    """Codex reports the last model call and cumulative thread counters."""

    def __init__(self):
        self.baseline = None
        self.message = None

    def update(self, usage):
        if not isinstance(usage, dict):
            return None
        last, total = usage.get("last"), usage.get("total")
        if not isinstance(last, dict):
            return None
        if isinstance(total, dict):
            fields = {
                "input_tokens": "inputTokens", "output_tokens": "outputTokens",
                "cached_input_tokens": "cachedInputTokens", "total_tokens": "totalTokens",
                "reasoning_output_tokens": "reasoningOutputTokens",
                "cache_write_input_tokens": "cacheWriteInputTokens",
            }
            if self.baseline is None:
                self.baseline = {
                    key: total[key] - last[key] for key in fields.values()
                    if _nonnegative_integer(total.get(key)) and _nonnegative_integer(last.get(key))
                    and total[key] >= last[key]
                }
            counts = {
                name: total[key] - self.baseline[key] for name, key in fields.items()
                if key in self.baseline and _nonnegative_integer(total.get(key))
                and total[key] >= self.baseline[key]
            }
            inputs, cached = counts.get("input_tokens"), counts.get("cached_input_tokens")
            if inputs is not None and cached is not None:
                if cached > inputs:
                    del counts["cached_input_tokens"]
                elif inputs:
                    counts["cached_percent"] = 100 * cached / inputs
            self.message = counts or None
        current, limit = last.get("totalTokens"), usage.get("modelContextWindow")
        if _nonnegative_integer(current) and _nonnegative_integer(limit) and limit and current <= limit:
            return {"current_tokens": current, "token_limit": limit}
        return None


def codex_usage_limits(data, updated_at):
    if not isinstance(data, dict):
        raise ValueError("Invalid Codex rate limits")
    buckets = data.get("rateLimitsByLimitId") or {"": data.get("rateLimits")}
    if not isinstance(buckets, dict):
        raise ValueError("Invalid Codex rate limit buckets")
    windows = []
    for key, bucket in buckets.items():
        if not isinstance(bucket, dict):
            continue
        for slot in ("primary", "secondary"):
            window = bucket.get(slot)
            if not isinstance(window, dict):
                continue
            used, reset = window.get("usedPercent"), window.get("resetsAt")
            if not _nonnegative_integer(used) or used > 100:
                continue
            if reset is not None and (not _nonnegative_integer(reset) or reset <= updated_at):
                continue
            minutes = window.get("windowDurationMins")
            if not _nonnegative_integer(minutes) or not minutes:
                minutes = None
            name = bucket.get("limitName") or key or bucket.get("limitId")
            windows.append({
                "id": {300: "five_hour", 10080: "seven_day"}.get(minutes, slot),
                "duration_minutes": minutes, "name": name if isinstance(name, str) else None,
                "used_percent": used, "resets_at": reset,
            })
    return {"windows": windows, "updated_at": updated_at}


def codex_timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def codex_chat_metadata(thread):
    return {
        "id": thread["id"], "title": thread.get("name") or thread.get("preview") or "Chat Codex",
        "created_at": codex_timestamp(thread["createdAt"]),
        "last_message_at": codex_timestamp(thread["updatedAt"]),
        "cwd": thread["cwd"],
    }
