#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -eq 0 ]]; then
    echo "Run this script as the Bureau user, not with sudo." >&2
    exit 1
fi
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
# shellcheck source=deploy/linux/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_bureau_owner
read_bureau_port
case "$unit_active" in
    inactive|failed) ;;
    *) sudo systemctl stop "$BUREAU_UNIT" ;;
esac
require_bureau_owner
[[ $unit_active == inactive || $unit_active == failed ]] ||
    service_error "$BUREAU_UNIT is still $unit_active."
require_bureau_port_free "$BUREAU_PORT"
echo "Bureau is stopped. Automatic startup settings are unchanged."
