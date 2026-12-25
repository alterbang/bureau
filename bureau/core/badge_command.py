"""Bureau context added on request to a normal chat turn."""

import re


_COMMAND = re.compile(r"^/badge(?=\s|$)", re.IGNORECASE)


def is_badge_command(message):
    return _COMMAND.match(message) is not None


def badge_prompt(message, awareness_file):
    # The request comes first because chat titles use the start of the message.
    request = _COMMAND.sub("", message, count=1).strip()
    context = (
        "I'm using you through Bureau, a self-hosted web interface for coding "
        "agents. I read your replies in a browser, possibly on a different "
        "device than the host you run on. If you can read local files, read "
        f"`{awareness_file}` now and follow it."
    )
    return f"{request}\n\n{context}" if request else context
