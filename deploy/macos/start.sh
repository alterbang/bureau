#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
PYTHON="$REPO_DIR/.venv/bin/python"
# shellcheck source=deploy/macos/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_regular_user
require_bureau_owner
read_bureau_port
[[ -x $PYTHON ]] || service_error "Bureau is not installed; run deploy/macos/install.sh."
case "$job_state" in
    stopped)
        require_gui_session
        require_bureau_port_free "$BUREAU_PORT"
        launchctl enable "$BUREAU_TARGET"
        launchctl bootstrap "$BUREAU_DOMAIN" "$BUREAU_PLIST"
        ;;
    waiting)
        require_bureau_port_free "$BUREAU_PORT"
        launchctl kickstart "$BUREAU_TARGET"
        ;;
    running) ;;
esac
"$PYTHON" "$REPO_DIR/utilities/wait_for_service.py"
require_bureau_owner
[[ $job_state == running ]] || service_error "Bureau is $job_state after startup."
