#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
PYTHON="$REPO_DIR/.venv/bin/python"
# shellcheck source=deploy/linux/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_bureau_owner
[[ -x $PYTHON ]] || service_error "Bureau is not installed."
[[ $unit_active == inactive || $unit_active == failed ]] ||
    service_error "Bureau is $unit_active. Use Settings for a supervised update, or stop Bureau explicitly before updating offline."
read_bureau_port
require_bureau_port_free "$BUREAU_PORT"

result=0
"$PYTHON" "$REPO_DIR/utilities/update_release.py" || result=$?
[[ $result -eq 2 ]] || exit "$result"
