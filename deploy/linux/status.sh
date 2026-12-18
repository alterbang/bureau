#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
PYTHON="$REPO_DIR/.venv/bin/python"

# shellcheck source=deploy/linux/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_bureau_owner
read_bureau_port
printf 'Startup: '
if systemctl is-enabled --quiet "$BUREAU_UNIT"; then echo automatic; else echo disabled; fi
printf 'Service: %s\n' "$unit_active"
echo "URL: https://localhost:$BUREAU_PORT"
if [[ -x $PYTHON ]]; then
    "$PYTHON" "$REPO_DIR/utilities/provider_readiness.py"
fi
if git -C "$REPO_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    printf 'Revision: '
    git -C "$REPO_DIR" describe --tags --always
fi
echo "Logs: sudo journalctl -u bureau.service"
if [[ $unit_active == active && -x $PYTHON ]]; then
    "$PYTHON" "$REPO_DIR/utilities/wait_for_service.py" --timeout 5
fi
