"""Presentation of the slash commands reported by Claude Code."""

import re

PRIORITY = (
    "compact", "context", "code-review", "security-review", "simplify", "init",
    "usage", "goal", "verify", "run", "batch", "debug", "recap", "loop",
)
# /clear starts a session with another id, which Bureau rejects as foreign.
# The others are internal, retired, or only affect the terminal UI.
HIDDEN = frozenset({
    "clear", "agents", "extra-usage", "workflow-launch-exec", "heapdump",
    "focus", "color",
})
DESCRIPTION_LIMIT = 160


def claude_commands(server_info):
    """Return the usable commands as name/description pairs, most useful first."""
    entries = server_info.get("commands") if isinstance(server_info, dict) else None
    commands = {}
    for entry in entries if isinstance(entries, list) else ():
        name = entry.get("name") if isinstance(entry, dict) else None
        if (
            not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", name)
            or name.startswith("_") or name in HIDDEN or name in commands
        ):
            continue
        description = entry.get("description")
        commands[name] = (
            " ".join(description.split())[:DESCRIPTION_LIMIT]
            if isinstance(description, str) else ""
        )
    rank = {name: index for index, name in enumerate(PRIORITY)}
    return [
        {"name": f"/{name}", "description": commands[name]}
        for name in sorted(commands, key=lambda name: rank.get(name, len(rank)))
    ]
