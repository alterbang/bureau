#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)
# shellcheck source=deploy/macos/_service.sh
source "$SCRIPT_DIR/_service.sh"
require_regular_user
require_bureau_owner
read_bureau_port
[[ $job_state == stopped ]] || unload_bureau_job
require_bureau_port_free "$BUREAU_PORT"
echo "Bureau is stopped. It starts again at the next sign-in, or with deploy/macos/start.sh."
