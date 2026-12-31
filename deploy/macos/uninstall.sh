#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
# shellcheck source=deploy/macos/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_regular_user
require_bureau_owner
printf 'This removes the Bureau LaunchAgent and %s/.venv.\n' "$REPO_DIR"
echo "The repository, chat data, credentials, certificates, settings, and logs are kept."
read -r -p "Type UNINSTALL to continue: " answer
[[ $answer == UNINSTALL ]] || { echo "Uninstall cancelled."; exit 0; }

venv="$REPO_DIR/.venv"
[[ ! -L $venv ]] || service_error "Refusing to remove a virtualenv symlink: $venv"
bash "$SCRIPT_DIR/stop.sh"
require_bureau_owner
rm -f -- "$BUREAU_PLIST"
[[ ! -d $venv ]] || rm -rf -- "$venv"
echo "Bureau service and virtual environment removed; data and repository preserved."
