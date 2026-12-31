#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
PYTHON="$REPO_DIR/.venv/bin/python"
# shellcheck source=deploy/macos/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_bureau_owner
read_bureau_port
disabled=$(launchctl print-disabled "$BUREAU_DOMAIN") ||
    service_error "Could not read the startup settings of $BUREAU_LABEL."
printf 'Startup: '
if grep -Eq "\"$BUREAU_LABEL\" => (disabled|true)" <<< "$disabled"; then
    echo disabled
else
    echo "at sign-in"
fi
printf 'Service: %s\n' "$job_state"
echo "URL: https://localhost:$BUREAU_PORT"
if [[ -x $PYTHON ]]; then
    "$PYTHON" "$REPO_DIR/utilities/provider_readiness.py"
fi
if git -C "$REPO_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    printf 'Revision: '
    git -C "$REPO_DIR" describe --tags --always
fi
echo "Logs: $BUREAU_LOG"
if [[ $job_state == running && -x $PYTHON ]]; then
    "$PYTHON" "$REPO_DIR/utilities/wait_for_service.py" --timeout 5
fi
