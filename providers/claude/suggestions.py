"""Predicted next prompts, sent by the CLI shortly after a turn ends."""

MAX_SUGGESTION_LENGTH = 500


def suggestion_client(options, on_suggestion, logger):
    """Client reporting prompt suggestions, a message the Python SDK discards.

    The SDK exposes no public hook for unknown messages, so its transport is
    extended. Returns None when its internals do not allow it.
    """
    from claude_agent_sdk import ClaudeSDKClient

    try:
        from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport
        from claude_agent_sdk.client import configure_can_use_tool

        class SuggestionTransport(SubprocessCLITransport):
            async def read_messages(self):
                async for message in super().read_messages():
                    if message.get("type") == "prompt_suggestion":
                        on_suggestion(message.get("suggestion"))
                    yield message

        async def no_prompt():
            return
            yield

        transport = SuggestionTransport(
            prompt=no_prompt(), options=configure_can_use_tool(options),
        )
    except (ImportError, TypeError, AttributeError) as exc:
        logger.warning("Suggerimenti Claude non disponibili con questo SDK: %s", exc)
        return None
    return ClaudeSDKClient(options, transport=transport)


def valid_suggestion(text):
    text = text.strip() if isinstance(text, str) else ""
    return text if 0 < len(text) <= MAX_SUGGESTION_LENGTH else None
