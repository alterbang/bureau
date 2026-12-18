"""Manually update a clone to a confirmed stable release."""

import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from service_updates import apply_repository_update, inspect_update_repository, run_update_command


def _error_text(error):
    message = getattr(error, "message", error)
    if isinstance(message, dict) and "$bureau_message" in message:
        parameters = message.get("parameters") or {}
        return f"{message['$bureau_message']} {parameters}".strip()
    return str(error)


def _update_dependencies():
    sdk_requirements = {
        "microsoft-copilot-sdk": "copilot.txt",
        "claude-agent-sdk": "claude.txt",
    }
    files = {"base.txt"}
    for package, requirement in sdk_requirements.items():
        try:
            distribution(package)
        except PackageNotFoundError:
            continue
        files.add(requirement)
    try:
        distribution("github-copilot-sdk")
    except PackageNotFoundError:
        pass
    else:
        files.add("copilot.txt")
        run_update_command(
            ROOT,
            [sys.executable, "-m", "pip", "uninstall", "-y", "github-copilot-sdk"],
            600,
        )
    command = [sys.executable, "-m", "pip", "install"]
    for filename in sorted(files):
        command.extend(("-r", str(ROOT / "requirements" / filename)))
    command.extend(("-c", str(ROOT / "constraints.txt")))
    run_update_command(ROOT, command, 600)


def main():
    try:
        proposal = inspect_update_repository(ROOT)
    except RuntimeError as error:
        print(f"Release check failed: {_error_text(error)}", file=sys.stderr)
        return 1
    if proposal["state"] == "no_release":
        print("No stable published GitHub Release is available.")
        return 2
    if not proposal["available"]:
        print(
            f"No update available. Installed commit: {proposal['head']}; "
            f"latest stable release: {proposal['tag']}."
        )
        return 2
    if proposal["blocked"]:
        print(f"Update blocked: {_error_text(proposal['blocked'])}", file=sys.stderr)
        return 1

    branch = proposal["branch"] or "detached HEAD"
    print(f"Repository: {proposal['repository']}")
    print(f"Checkout: {branch}")
    print(f"From commit: {proposal['head']}")
    print(f"Stable release: {proposal['version']} ({proposal['tag']})")
    print(f"Target commit: {proposal['target']}")
    if proposal["notes"]:
        print("\nRelease notes:\n" + proposal["notes"])
    try:
        answer = input("\nApply this release and install dependencies? [y/N] ")
    except EOFError:
        print("\nNo confirmation received; nothing changed.")
        return 2
    if answer.strip().casefold() not in {"y", "yes"}:
        print("Update cancelled.")
        return 2

    try:
        apply_repository_update(ROOT, proposal)
        _update_dependencies()
    except RuntimeError as error:
        print(
            f"Update failed: {_error_text(error)}. Check the repository before restarting.",
            file=sys.stderr,
        )
        return 1
    print(f"Updated to {proposal['tag']} at {proposal['target']}. Restart Bureau manually.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
