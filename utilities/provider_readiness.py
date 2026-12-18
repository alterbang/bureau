"""Report locally detected provider dependencies without starting an agent."""

import argparse
import importlib.metadata
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bureau.core.config import Config


def executable(value):
    if not value:
        return False
    if isinstance(value, Path):
        return value.is_file() and os.access(value, os.X_OK)
    return bool(shutil.which(value))


def package_installed(name):
    try:
        importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


def claude_cli(config):
    if config.claude_bin:
        return executable(config.claude_bin)
    if executable("claude"):
        return True
    try:
        package = importlib.metadata.distribution("claude-agent-sdk")
    except importlib.metadata.PackageNotFoundError:
        return False
    binary_name = "claude.exe" if os.name == "nt" else "claude"
    bundled = package.locate_file(Path("claude_agent_sdk") / "_bundled" / binary_name)
    return executable(bundled)


def detected_sdk_clis(config):
    """Find external CLIs without requiring their SDKs to be installed."""
    return [
        sdk for sdk, command in (
            ("copilot", config.copilot_bin),
            ("claude", config.claude_bin or "claude"),
        )
        if executable(command)
    ]


def providers(config: Config):
    studio_secret = config.directline_secret_file
    studio_key = config.directline_key_file
    return {
        "GitHub Copilot": bool(executable(config.copilot_bin) and package_installed("microsoft-copilot-sdk")),
        "Claude": bool(package_installed("claude-agent-sdk") and claude_cli(config)),
        "Codex": bool(executable(config.codex_bin)),
        "Antigravity": bool(executable(config.antigravity_bin)),
        "Copilot Studio": (
            studio_secret.is_file() and studio_secret.stat().st_size > 0
            and studio_key.is_file() and studio_key.stat().st_size > 0
        ),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--detect-sdk-clis", action="store_true")
    args = parser.parse_args()
    config = Config.from_environment()
    if args.detect_sdk_clis:
        for sdk in detected_sdk_clis(config):
            print(sdk)
        return 0
    ready = providers(config)
    for name, available in ready.items():
        print(f"  {name}: {'Detected' if available else 'Not detected'}")
    print("Provider detection does not verify CLI account authentication.")
    if not any(ready.values()):
        print(
            "\nWARNING: No supported provider is installed or configured.\n"
            "You must install and configure at least "
            "one provider before starting a chat. Copilot Studio can be "
            "configured in Settings."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
