"""Codex sandbox configuration."""


def codex_thread_options(mode, cwd, model="auto"):
    options = {
        "cwd": cwd, "approvalPolicy": "never",
        "sandbox": {"ask": "read-only", "agent": "danger-full-access"}[mode],
    }
    if model != "auto":
        options["model"] = model
    return options
