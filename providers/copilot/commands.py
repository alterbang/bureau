"""Slash commands that the Bureau composer can run through the Copilot SDK."""

import asyncio
import re

from bureau.core.providers import SdkChatCommand
from bureau.core.service_result import LocalizedRuntimeError, LocalizedValueError


COMMANDS = (
    "compact", "context", "review", "plan", "research", "init", "usage",
    "blame", "security-review", "env", "list-dirs", "session", "skills", "chronicle",
)
AGENT_COMMANDS = frozenset({
    "review", "plan", "research", "init", "blame", "security-review", "chronicle",
})
SUBCOMMANDS = {
    "session": ("info", "checkpoints", "files", "plan"),
    "skills": ("list", "info"),
    "chronicle": ("tips", "standup", "cost-tips"),
}
NO_ARGUMENTS = frozenset({"context", "usage", "env", "list-dirs"})
REQUIRES_ARGUMENTS = frozenset({"plan", "research"})
BUREAU_COMMANDS = frozenset({"autoname", "badge", "bureau", "cwd", "git", "help", "image", "worktree"})
COMMAND_NAME = re.compile(r"[A-Za-z0-9._:-]{1,80}")
ANSI_CONTROL = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def parse_chat_command(message, *, has_attachments, skill=False):
    parts = message.split(maxsplit=1)
    name = parts[0][1:].lower() if parts and parts[0].startswith("/") else ""
    if skill and (not COMMAND_NAME.fullmatch(name) or name in BUREAU_COMMANDS or name in COMMANDS):
        raise LocalizedValueError("command.invalid")
    if not skill and name not in COMMANDS:
        return None
    if has_attachments:
        raise LocalizedValueError("provider.copilot.commands.attachments")
    arguments = parts[1] if len(parts) == 2 else ""
    if skill:
        return SdkChatCommand(name, arguments, skill=True)
    if name in REQUIRES_ARGUMENTS and not arguments:
        raise LocalizedValueError("provider.copilot.commands.argumentRequired", {"command": f"/{name}"})
    action = arguments.split(maxsplit=1)[0].lower() if arguments else ""
    if (arguments and name in NO_ARGUMENTS) or (name == "init" and action == "suppress"):
        raise LocalizedValueError("command.invalid")
    if name in SUBCOMMANDS:
        choices = SUBCOMMANDS[name]
        if action and action not in choices:
            raise LocalizedValueError(
                "provider.copilot.commands.allowedSubcommands",
                {"command": f"/{name}", "choices": ", ".join(choices)},
            )
        arguments = arguments or choices[0]
    return SdkChatCommand(name, arguments, plan=name == "plan")


def command_names(command):
    return {command.name.lower(), *(name.lower() for name in command.aliases or ())}


def describe(name, description, **extra):
    return {"name": f"/{name}", "description": " ".join(description.split())[:160], **extra}


async def list_commands(client, working_directory, config_directory):
    from copilot.rpc import RuntimeCommandCatalogRequest, SkillsDiscoverRequest, SlashCommandKind

    catalog, skills = await asyncio.gather(
        client.rpc.commands.list(RuntimeCommandCatalogRequest(include_unavailable=True), timeout=5),
        client.rpc.skills.discover(
            SkillsDiscoverRequest(project_paths=[working_directory], config_dir=config_directory),
            timeout=5,
        ),
    )
    builtins = {
        command.name: command for command in catalog.commands if command.kind == SlashCommandKind.BUILTIN
    }
    rows = []
    for name in COMMANDS:
        if name not in builtins:
            continue
        command = builtins[name]
        description = command.description
        if name in SUBCOMMANDS:
            description = f"{description.split('.')[0]} ({', '.join(SUBCOMMANDS[name])})"
        rows.append(describe(name, description))
    reserved = BUREAU_COMMANDS.union(*(command_names(command) for command in catalog.commands))
    seen = set(reserved)
    for skill in skills.skills:
        name = skill.command_name
        if (skill.enabled and skill.user_invocable and name and COMMAND_NAME.fullmatch(name)
                and name.lower() not in seen):
            rows.append(describe(name, skill.description, skill=True))
            seen.add(name.lower())
    return rows


async def invoke_command(session, command, *, timeout):
    from copilot.rpc import (
        CommandsInvokeRequest, SessionCommandsListRequest, SlashCommandAgentPromptResult,
        SlashCommandCompletedResult, SlashCommandKind, SlashCommandTextResult,
    )
    from copilot.session_events import SessionMode

    if command.skill:
        await session.rpc.skills.ensure_loaded(timeout=5)
        catalog = await session.rpc.commands.list(
            SessionCommandsListRequest(
                include_builtins=True, include_client_commands=True, include_skills=True,
            ),
            timeout=5,
        )
        matching = [item for item in catalog.commands if command.name in command_names(item)]
        if (len(matching) != 1 or matching[0].kind != SlashCommandKind.SKILL
                or matching[0].name.lower() != command.name):
            raise LocalizedRuntimeError("provider.copilot.commands.skillUnavailable")
    result = await session.rpc.commands.invoke(
        CommandsInvokeRequest(name=command.name, input=command.arguments or None),
        timeout=timeout,
    )
    if isinstance(result, SlashCommandAgentPromptResult):
        expected_mode = SessionMode.PLAN if command.plan else None
        if ((command.skill or command.name in AGENT_COMMANDS) and result.prompt
                and result.display_prompt and result.mode == expected_mode
                and not result.notice and not result.reservation_token and not result.runtime_settings_changed):
            return result
    elif isinstance(result, SlashCommandTextResult):
        if not (result.runtime_settings_changed or result.directory_granted
                or result.sandbox_session_change):
            return ANSI_CONTROL.sub("", result.text)
    elif isinstance(result, SlashCommandCompletedResult):
        if result.mode is None and not result.runtime_settings_changed:
            return result.message or ""
    raise LocalizedRuntimeError("provider.copilot.commands.unsupportedResult")
