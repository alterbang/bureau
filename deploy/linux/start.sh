#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
PYTHON="$REPO_DIR/.venv/bin/python"
# shellcheck source=deploy/linux/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_bureau_owner
read_bureau_port
[[ -x $PYTHON ]] || { echo "Bureau is not installed; run deploy/linux/install.sh." >&2; exit 1; }
case "$unit_active" in
    inactive|failed)
        require_bureau_port_free "$BUREAU_PORT"
        sudo systemctl start "$BUREAU_UNIT"
        ;;
    active) ;;
    *) service_error "Cannot start while $BUREAU_UNIT is $unit_active." ;;
esac
"$PYTHON" "$REPO_DIR/utilities/wait_for_service.py"
require_bureau_owner
[[ $unit_active == active ]] || service_error "$BUREAU_UNIT is $unit_active after startup."
