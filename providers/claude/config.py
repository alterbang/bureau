"""Translation of Claude turn settings."""

# Safety cap for one CLI message. The SDK default (1 MiB) rejects ordinary
# images and large tool results; the API accepts 32 MB per request and the CLI
# can repeat a tool result twice in the same message.
MAX_MESSAGE_BYTES = 64 * 1024 * 1024


def claude_options(request, *, cli_bin):
    from claude_agent_sdk import ClaudeAgentOptions

    options = {
        "cwd": request.working_directory,
        "include_partial_messages": True,
        "include_hook_events": True,
        "forward_subagent_text": True,
        # The first result may only close a task left over from the previous turn, and
        # disconnecting there would drop this prompt and stop background subagents.
        "wait_for_background_agents": True,
        "enable_file_checkpointing": True,
        "setting_sources": ["user", "project", "local"],
        # Without a preset the SDK runs the CLI with an empty system prompt.
        "system_prompt": {"type": "preset", "preset": "claude_code"},
        "thinking": {"type": "adaptive", "display": "summarized"},
        "cli_path": cli_bin,
        "max_buffer_size": MAX_MESSAGE_BYTES,
    }
    if request.is_new:
        options["session_id"] = request.chat_id
    else:
        options["resume"] = request.chat_id
    if request.model != "auto":
        options["model"] = request.model
    if request.reasoning_effort:
        options["effort"] = request.reasoning_effort
    settings = request.turn_settings
    if settings.get("max_budget_usd") is not None:
        options["max_budget_usd"] = settings["max_budget_usd"]
    if settings.get("max_turns") is not None:
        options["max_turns"] = settings["max_turns"]
    if settings.get("fallback_model"):
        options["fallback_model"] = settings["fallback_model"]
    if settings.get("add_dirs"):
        options["add_dirs"] = list(settings["add_dirs"])
    # The CLI echoes user messages so steering can be confirmed by uuid.
    options["extra_args"] = {"replay-user-messages": None}
    # A plan waits for approval, not for another prompt.
    if request.suggestions and request.mode != "plan":
        options["extra_args"]["prompt-suggestions"] = "true"
    # Ask stays toolless as in Copilot; Agent delegates all permissions
    # to the runtime, like --allow-all. Accept edits and Auto let the CLI decide
    # which calls still need a person, and Bureau asks for those.
    if request.mode == "ask":
        options["tools"] = []
        options["permission_mode"] = "dontAsk"
    else:
        options["permission_mode"] = {
            "plan": "plan", "accept_edits": "acceptEdits", "auto": "auto",
        }.get(request.mode, "bypassPermissions")
        if request.mode == "plan":
            options["settings"] = '{"useAutoModeDuringPlan":false}'
            options["tools"] = ["Read", "Glob", "Grep", "WebSearch", "WebFetch",
                                "AskUserQuestion"]
            options["strict_mcp_config"] = True
            options["extra_args"]["append-system-prompt"] = (
                "Only investigate and plan. Do not implement changes or exit plan mode. "
                "Present the complete plan as your final response for the user to approve."
            )
        else:
            options["mcp_servers"] = dict(request.servers)
            if request.browser:
                options["extra_args"]["chrome"] = None
            if request.mode == "auto":
                options["ask_when_auto_mode_cannot_check"] = True
    return ClaudeAgentOptions(**options)
