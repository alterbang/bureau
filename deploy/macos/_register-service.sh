#!/usr/bin/env bash
# Write the LaunchAgent for this checkout, capturing PATH and provider settings.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
PYTHON="$REPO_DIR/.venv/bin/python"
# shellcheck source=deploy/macos/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_regular_user
[[ -f $REPO_DIR/app.py && -x $PYTHON ]] || service_error "Create the Bureau virtualenv first."
[[ -s $HOME/.bureau/bureau_auth ]] || service_error "Set the Bureau password first."
read_bureau_job
case "$job_state" in
    unregistered) ;;
    stopped) require_bureau_owner ;;
    *) service_error "Stop Bureau before changing its registration." ;;
esac

mkdir -p -- "$(dirname -- "$BUREAU_PLIST")" "$(dirname -- "$BUREAU_LOG")"
"$PYTHON" - "$BUREAU_LABEL" "$BUREAU_PLIST" "$BUREAU_LOG" "$REPO_DIR" <<'PY' ||
import os
from pathlib import Path
import plistlib
import sys
import tempfile

label, plist, log, directory = sys.argv[1:]
path = os.environ["PATH"]
if any(not entry.startswith("/") for entry in path.split(":")):
    raise SystemExit("PATH must contain only absolute directories.")
environment = {"PATH": path, "PYTHONUNBUFFERED": "1"}
for name in (
    "COPILOT_BIN", "CLAUDE_BIN", "CODEX_BIN", "ANTIGRAVITY_BIN",
    "CLAUDE_CONFIG_DIR", "CODEX_HOME", "BUREAU_TLS_CERT", "BUREAU_TLS_KEY",
):
    if os.environ.get(name):
        environment[name] = os.environ[name]
job = {
    "Label": label,
    "ProgramArguments": [f"{directory}/.venv/bin/python", f"{directory}/app.py"],
    "WorkingDirectory": directory,
    "EnvironmentVariables": environment,
    "RunAtLoad": True,
    # Restart after failures only: Bureau exits with code 1 to be restarted.
    "KeepAlive": {"SuccessfulExit": False},
    "ThrottleInterval": 5,
    "ExitTimeOut": 60,
    "ProcessType": "Interactive",
    "StandardOutPath": log,
    "StandardErrorPath": log,
}
target = Path(plist)
descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
try:
    with os.fdopen(descriptor, "wb") as file:
        plistlib.dump(job, file)
    os.chmod(temporary, 0o644)
    os.replace(temporary, target)
except BaseException:
    os.unlink(temporary)
    raise
PY
    service_error "Could not write $BUREAU_PLIST."
echo "Registered $BUREAU_LABEL for $(id -un)."
