"""Claude request and data normalization."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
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


def claude_session_title(info):
    title = re.sub(r"\s+", " ", info.custom_title or info.summary or "").strip()
    return title[:120]
