"""Translation of Claude turn settings."""


def claude_options(request, *, cli_bin):
    from claude_agent_sdk import ClaudeAgentOptions

    options = {
        "cwd": request.working_directory,
        "include_partial_messages": True,
        "setting_sources": ["user", "project", "local"],
        "thinking": {"type": "adaptive", "display": "summarized"},
        "cli_path": cli_bin,
    }
    if request.is_new:
        options["session_id"] = request.chat_id
    else:
        options["resume"] = request.chat_id
    if request.model != "auto":
        options["model"] = request.model
    if request.reasoning_effort:
        options["effort"] = request.reasoning_effort
    # Ask stays toolless as in Copilot; Agent delegates all permissions
    # to the runtime, like --allow-all.
    if request.mode == "ask":
        options["tools"] = []
        options["permission_mode"] = "dontAsk"
    else:
        options["permission_mode"] = "plan" if request.mode == "plan" else "bypassPermissions"
        if request.mode == "plan":
            options["settings"] = '{"useAutoModeDuringPlan":false}'
            options["tools"] = ["Read", "Glob", "Grep", "WebSearch", "WebFetch",
                                "AskUserQuestion"]
            options["strict_mcp_config"] = True
            options["extra_args"] = {"append-system-prompt": (
                "Only investigate and plan. Do not implement changes or exit plan mode. "
                "Present the complete plan as your final response for the user to approve."
            )}
        else:
            options["mcp_servers"] = dict(request.servers)
    return ClaudeAgentOptions(**options)
