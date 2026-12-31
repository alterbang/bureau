"""Claude request and data normalization."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import re


@dataclass(frozen=True)
class ClaudeChatRequest:
    chat_id: str
    is_new: bool
    model: str
    mode: str
    working_directory: str
    servers: tuple = ()
    images: tuple = ()
    reasoning_effort: str | None = None
    turn_settings: dict = field(default_factory=dict)
    browser: bool = False
    suggestions: bool = False


CLAUDE_REASONING_EFFORTS = ("low", "medium", "high", "xhigh", "max")
@dataclass(frozen=True)
class ClaudeFilePreview:
    """The SDK restores files but does not list them before a rewind."""

    available: bool
    file_count: int | None = None
    files: tuple = ()
    reason: str | None = None


# Non-image binary attachments the Claude API accepts as document blocks.
CLAUDE_DOCUMENT_TYPES = {".pdf": "application/pdf"}


def claude_live_message_usage(raw_usage, turn_cost):
    usage = {}
    if isinstance(raw_usage, dict):
        counts = [
            raw_usage.get("input_tokens"),
            raw_usage.get("cache_read_input_tokens"),
            raw_usage.get("cache_creation_input_tokens"),
        ]
        if all(type(value) is int and value >= 0 for value in counts):
            denominator = sum(counts)
            if denominator:
                usage["cached_percent"] = 100 * counts[1] / denominator
    if turn_cost is not None:
        usage["cost_usd"] = turn_cost
    return usage or None


def _token_count(value):
    return type(value) is int and value >= 0


def claude_context_usage(raw):
    """Validated context usage; categories cover only tokens in use."""
    if not isinstance(raw, dict):
        return None
    current, limit = raw.get("totalTokens"), raw.get("maxTokens")
    if not _token_count(current) or not _token_count(limit) or not limit or current > limit:
        return None
    categories = raw.get("categories")
    return {
        "current_tokens": current,
        "token_limit": limit,
        "categories": [
            {"name": item["name"], "tokens": item["tokens"]}
            for item in (categories if isinstance(categories, list) else [])
            # Deferred tools, the compaction buffer and free space are not in use.
            if isinstance(item, dict) and item.get("kind") == "used"
            and isinstance(item.get("name"), str) and _token_count(item.get("tokens"))
        ],
    }


CLAUDE_LIMIT_WINDOWS = ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet")


def claude_usage_limits(info, updated_at):
    """Plan limits from a rate limit event, or None when it reports no usage."""
    raw = info.raw if isinstance(info.raw, dict) else {}
    windows = raw.get("unifiedWindows")
    if not isinstance(windows, dict):
        # Without the per-window summary only the window that triggered the event is known.
        windows = {info.rate_limit_type: {
            "utilization": info.utilization, "resetsAt": info.resets_at,
        }}
    result = []
    for window_id in CLAUDE_LIMIT_WINDOWS:
        window = windows.get(window_id)
        if not isinstance(window, dict):
            continue
        used, resets_at = window.get("utilization"), window.get("resetsAt")
        if (
            type(used) not in (int, float) or not math.isfinite(used) or used < 0
            or type(resets_at) not in (int, float) or not math.isfinite(resets_at)
        ):
            continue
        result.append({
            "id": window_id, "used_percent": round(used * 100), "resets_at": resets_at,
        })
    return {"windows": result, "updated_at": updated_at} if result else None


def claude_iso_from_ms(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")


def claude_message_text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n\n".join(block["text"] for block in content
                       if isinstance(block, dict) and block.get("type") == "text"
                       and isinstance(block.get("text"), str) and block["text"].strip())


_COMMAND_TAGS = re.compile(
    r"\s*(?:<command-(?:name|message|args)>.*?</command-(?:name|message|args)>\s*)+", re.S,
)
_COMMAND_OUTPUT = re.compile(
    r"\s*<local-command-(stdout|stderr)>(.*)</local-command-\1>\s*", re.S,
)
_ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")
_TASK_NOTIFICATION = re.compile(r"<task-notification>(.*?)</task-notification>", re.S)
_TASK_FIELD = re.compile(r"<([a-z][\w-]*)>(.*?)</\1>", re.S)
_TASK_INTERNAL_FIELDS = {"task-id", "tool-use-id", "task-type", "usage"}
_TASK_STATUSES = {
    "completed": "provider.claude.history.taskStatus.completed",
    "failed": "provider.claude.history.taskStatus.failed",
    "stopped": "provider.claude.history.taskStatus.stopped",
    "killed": "provider.claude.history.taskStatus.stopped",
}


def claude_command_text(text):
    """Return a slash command as typed, undoing the tags Claude stores it with."""
    name = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
    if name is None or not _COMMAND_TAGS.fullmatch(text):
        return text
    arguments = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
    return f"{name[1].strip()} {arguments[1].strip() if arguments else ''}".strip()


def claude_command_output(text):
    """Return the output of a local command, or None for any other text."""
    match = _COMMAND_OUTPUT.fullmatch(text) if isinstance(text, str) else None
    return _ANSI_STYLE.sub("", match[2]).strip() if match else None


def claude_task_notification(text, translate):
    """Return task notifications as Markdown, leaving unrecognized text as is."""
    def render(match):
        status = output_file = ""
        parts = []
        for name, value in _TASK_FIELD.findall(match[1]):
            value = value.strip()
            for entity, character in (("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&")):
                value = value.replace(entity, character)
            if not value or name in _TASK_INTERNAL_FIELDS:
                continue
            if name == "status":
                key = _TASK_STATUSES.get(value)
                status = translate(key) if key else value
            elif name == "output-file":
                output_file = value
            else:
                parts.append(value)
        if status:
            parts.insert(0, f"**{status}**")
        if output_file:
            label = translate("provider.claude.history.taskOutput")
            parts.append(f"{label}: `{output_file}`")
        return "\n\n".join(parts) or match[0]

    return _TASK_NOTIFICATION.sub(render, text).strip()


def claude_session_title(info):
    title = re.sub(r"\s+", " ", info.custom_title or info.summary or "").strip()
    return title[:120]
