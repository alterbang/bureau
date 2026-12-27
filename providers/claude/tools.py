"""Bureau tools offered to Claude through an in-process MCP server."""

import asyncio
import json


SERVER_NAME = "bureau"
SEND_FILE = f"mcp__{SERVER_NAME}__send_file"
NOTIFY = f"mcp__{SERVER_NAME}__notify"
TOOL_NAMES = frozenset({SEND_FILE, NOTIFY})
# The CLI's own push needs Remote Control, which SDK sessions do not have.
REPLACED_TOOLS = ("PushNotification",)
MAX_NOTIFICATIONS = 10


def _result(text, *, error=False):
    return {"content": [{"type": "text", "text": text}], **({"is_error": True} if error else {})}


def bureau_server(request, emit, *, share_file, push_message, logger):
    from claude_agent_sdk import create_sdk_mcp_server, tool

    sent = 0

    @tool(
        "send_file",
        "Give the user a file to download in the chat. The user is often on another device and "
        "cannot open local paths, so use it for files they asked for or will want to keep. "
        "The file must be inside the working directory.",
        {"path": str},
    )
    async def send_file(arguments):
        directories = [request.working_directory, *request.turn_settings.get("add_dirs", ())]
        try:
            shared = await asyncio.to_thread(
                share_file, request.chat_id, arguments.get("path"), directories,
            )
        except ValueError as exc:
            return _result(f"File not sent: {exc}.", error=True)
        except OSError as exc:
            logger.warning("File non condiviso per %s: %s", request.chat_id, exc)
            return _result("File not sent: it could not be read or copied.", error=True)
        emit({"type": "tool.file", "file": shared})
        return _result(json.dumps({"sent": shared["name"], "url": shared["url"]}))

    @tool(
        "notify",
        "Send a push notification to the user's devices. Bureau already notifies when the turn "
        "ends or asks a question: use it only when the user asked for it, or for something they "
        "need to know before then. Keep it under 200 characters.",
        {"message": str},
    )
    async def notify(arguments):
        nonlocal sent
        message = arguments.get("message")
        if not isinstance(message, str) or not message.strip():
            return _result("Notification not sent: empty message.", error=True)
        if sent >= MAX_NOTIFICATIONS:
            return _result("Notification not sent: limit for this turn reached.", error=True)
        sent += 1
        if not await asyncio.to_thread(push_message, request.chat_id, message):
            return _result(
                "Notification not sent: no device has push notifications enabled in Bureau.",
                error=True,
            )
        return _result("Notification queued for delivery.")

    return create_sdk_mcp_server(SERVER_NAME, tools=[send_file, notify])
