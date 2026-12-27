"""Bureau context sent on request as a normal chat turn."""

import re


_COMMAND = re.compile(r"^/(?:badge|bureau)(?=\s|$)", re.IGNORECASE)

# The path is not fixed: chats may come from another Bureau installation.
_PROMPT = re.compile(
    r"Bureau badge: I'm using you through Bureau, .+ now and follow it\. "
    r"Then wait for my instructions\. "
    r"Reply in [^.\n]+ unless I write in another language\.", re.DOTALL,
)


def is_badge_command(message):
    return _COMMAND.match(message) is not None


def has_badge_arguments(message):
    return len(message.split(maxsplit=1)) > 1


def badge_prompt(awareness_file, language):
    # Chat titles may use the start of the message.
    return (
        "Bureau badge: I'm using you through Bureau, a self-hosted web interface "
        "for coding agents. I read your replies in a browser, possibly on a "
        "different device than the host you run on. If you can read local files, "
        f"read `{awareness_file}` now and follow it. Then wait for my instructions. "
        f"Reply in {language} unless I write in another language."
    )


def badge_display(text):
    return "/badge" if _PROMPT.fullmatch(text.strip()) else text


def is_badge_title(title):
    """Match native titles taken from the badge message, even if truncated."""
    return isinstance(title, str) and title.startswith(
        "Bureau badge: I'm using you through Bureau",
    )


def message_title(message, limit=60):
    """Build a chat title from the start of a message, without a model call."""
    title = re.sub(r"[\s\x00-\x1f\x7f]+", " ", message).strip()
    if len(title) <= limit:
        return title
    shortened = title[:limit - 1]
    if title[limit - 1] != " " and " " in shortened:
        shortened = shortened.rsplit(" ", 1)[0]
    return shortened.rstrip(" ,;:.-") + "…"
