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
require_removable_bureau_unit
printf 'This removes bureau.service and %s/.venv.\n' "$REPO_DIR"
echo "The repository, chat data, credentials, certificates, and settings are kept."
read -r -p "Type UNINSTALL to continue: " answer
[[ $answer == UNINSTALL ]] || { echo "Uninstall cancelled."; exit 0; }

venv="$REPO_DIR/.venv"
if [[ -L $venv ]]; then
    echo "Refusing to remove a virtualenv symlink: $venv" >&2
    exit 1
fi
bash "$SCRIPT_DIR/stop.sh"
require_removable_bureau_unit
sudo systemctl disable "$BUREAU_UNIT"
sudo rm -f -- "$BUREAU_UNIT_FILE"
sudo systemctl daemon-reload
[[ ! -d $venv ]] || rm -rf -- "$venv"
echo "Bureau service and virtual environment removed; data and repository preserved."
