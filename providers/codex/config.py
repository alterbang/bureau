"""Codex sandbox configuration."""

import re


# These overrides live for the entire thread, not just the selected turn.
INTERACTIVE_CONFIG = {"features.default_mode_request_user_input": True}


def codex_model_options(catalog):
    options = {}
    for item in catalog:
        model = item.get("model")
        if (item.get("hidden") or not isinstance(model, str) or model == "auto"
                or not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", model)):
            continue
        efforts = list(dict.fromkeys(
            effort["reasoningEffort"] for effort in item.get("supportedReasoningEfforts") or []
            if isinstance(effort, dict) and isinstance(effort.get("reasoningEffort"), str)
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,32}", effort["reasoningEffort"])
        ))
        default = item.get("defaultReasoningEffort")
        options[model] = {
            "supported_reasoning_efforts": efforts,
            "default_reasoning_effort": default if default in efforts else None,
        }
    if not options:
        raise RuntimeError("catalogo modelli Codex vuoto")
    return options


def codex_thread_options(mode, cwd, model="auto"):
    options = {
        "cwd": cwd, "approvalPolicy": "on-request" if mode == "on_request" else "never",
        "sandbox": {"ask": "read-only", "on_request": "read-only", "agent": "danger-full-access"}[mode],
    }
    if mode == "on_request":
        options["approvalsReviewer"] = "user"
    if model != "auto":
        options["model"] = model
    return options
