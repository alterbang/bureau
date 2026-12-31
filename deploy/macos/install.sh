#!/usr/bin/env bash
# Compatible with the Bash 3.2 shipped with macOS.
set -euo pipefail

error() {
    echo "Error: $*" >&2
    exit 1
}

usage() {
    cat <<'EOF'
Usage: bash deploy/macos/install.sh [options]

Options:
  --providers LIST   Additional SDKs: copilot, claude, all; none disables auto-detection
  --port PORT        HTTPS port (1 to 65535; otherwise prompt)
  -h, --help         Show this help message
EOF
}

PROVIDERS=""
PORT=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --providers|--sdk)
            [[ $# -ge 2 ]] || error "Missing value for $1."
            PROVIDERS=$2
            shift 2
            ;;
        --providers=*|--sdk=*)
            PROVIDERS=${1#*=}
            shift
            ;;
        --port|--port=*)
            if [[ $1 == --port ]]; then
                [[ $# -ge 2 ]] || error "Missing value for --port."
                PORT=$2
                shift 2
            else
                PORT=${1#*=}
                shift
            fi
            [[ $PORT =~ ^[0-9]{1,5}$ ]] && (( 10#$PORT >= 1 && 10#$PORT <= 65535 )) ||
                error "HTTPS port must be an integer from 1 to 65535."
            PORT=$((10#$PORT))
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            error "Unknown option: $1"
            ;;
    esac
done

[[ $(uname -s) == Darwin ]] || error "This installer is for macOS."
[[ $(id -u) -ne 0 ]] || error "Run this script without sudo, as the user that will run Bureau."

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd -P)

if [[ -z $PORT ]]; then
    saved_port=7891
    port_file="$HOME/.bureau/bureau_tls_port"
    if [[ -e $port_file || -L $port_file ]]; then
        [[ -f $port_file ]] && saved_port=$(cat -- "$port_file") ||
            error "Could not read $port_file."
        saved_port=${saved_port%$'\r'}
        [[ $saved_port =~ ^[0-9]{1,5}$ ]] && (( 10#$saved_port >= 1 && 10#$saved_port <= 65535 )) ||
            error "Invalid HTTPS port in $port_file (expected 1 to 65535)."
        saved_port=$((10#$saved_port))
    fi
    while true; do
        printf 'HTTPS port (Enter for %s): ' "$saved_port"
        IFS= read -r answer || error "HTTPS port input was closed."
        if [[ -z $answer ]]; then
            PORT=$saved_port
            break
        fi
        if [[ $answer =~ ^[0-9]{1,5}$ ]] && (( 10#$answer >= 1 && 10#$answer <= 65535 )); then
            PORT=$((10#$answer))
            break
        fi
        echo "Enter an integer from 1 to 65535."
    done
    prompted_port=1
else
    prompted_port=0
fi

if [[ ! -f "$REPO_DIR/app.py" ]]; then
    current_directory=$(pwd -L)
    default_directory=${BUREAU_INSTALL_DIR:-"$HOME/.local/share/bureau"}
    while true; do
        printf 'Installation directory:\n  1. %s (default)\n  2. %s/bureau\n  3. Choose a directory\n' \
            "$default_directory" "${current_directory%/}"
        printf 'Choose 1, 2, or 3 (Enter for 1): '
        IFS= read -r choice || error "Installation directory input was closed."
        case "$choice" in
            ''|1) target=$default_directory; break ;;
            2) target="${current_directory%/}/bureau"; break ;;
            3)
                printf 'Installation directory path: '
                IFS= read -r target || error "Installation directory input was closed."
                if [[ -z ${target//[[:space:]]/} ]]; then
                    echo "Enter a directory path."
                    continue
                fi
                break
                ;;
            *) echo "Choose 1, 2, or 3." ;;
        esac
    done
    [[ $target == /* ]] || target="$current_directory/$target"
fi

# Without the developer tools, /usr/bin/git and /usr/bin/python3 are placeholders
# that only open an installation dialog.
git_path=$(command -v git || true)
if [[ -z $git_path ]] || { [[ $git_path == /usr/bin/git ]] && ! xcode-select -p >/dev/null 2>&1; }; then
    xcode-select --install >/dev/null 2>&1 || true
    error "Git is required. Complete the Command Line Tools installation that macOS opened (or run xcode-select --install), then rerun this script."
fi

suitable_python() {
    [[ $1 != /usr/bin/python3 && -x $1 ]] &&
        "$1" -c 'import ensurepip, sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1
}

find_python() {
    local name directory candidate
    for name in python3.13 python3.12 python3.11 python3.14 python3; do
        candidate=$(command -v "$name" || true)
        if [[ -n $candidate ]] && suitable_python "$candidate"; then
            printf '%s\n' "$candidate"
            return
        fi
        for directory in /opt/homebrew/bin /usr/local/bin \
            "/Library/Frameworks/Python.framework/Versions/${name#python}/bin"; do
            if suitable_python "$directory/$name"; then
                printf '%s\n' "$directory/$name"
                return
            fi
        done
    done
    return 1
}

if [[ -n ${PYTHON_BIN:-} ]]; then
    PYTHON_BIN=$(command -v "$PYTHON_BIN") && suitable_python "$PYTHON_BIN" ||
        error "PYTHON_BIN must be Python 3.11 or newer with venv support."
elif ! PYTHON_BIN=$(find_python); then
    command -v brew >/dev/null ||
        error "Python 3.11 or newer is required. Install it from https://www.python.org/downloads/macos/ and rerun this script."
    echo "Installing Python with Homebrew..."
    brew install python@3.13 || error "Python installation failed."
    PYTHON_BIN=$(find_python) || error "Python 3.11 or newer not found after installation."
fi

if [[ ! -f "$REPO_DIR/app.py" ]]; then
    target=$("$PYTHON_BIN" -c 'import os, sys; print(os.path.abspath(sys.argv[1]))' "$target") ||
        error "Invalid installation directory."
    repository=${BUREAU_REPOSITORY:-alterbang/bureau}
    [[ $repository =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] ||
        error "BUREAU_REPOSITORY must be an owner/name GitHub repository."
    install_options=()
    if [[ -n $PROVIDERS ]]; then install_options+=(--providers "$PROVIDERS"); fi
    if [[ -n $PORT ]]; then install_options+=(--port "$PORT"); fi
    if [[ -f "$target/app.py" ]]; then
        [[ -f "$target/deploy/macos/_service.sh" ]] ||
            error "This checkout predates the macOS installer: $target"
        exec bash "$target/deploy/macos/install.sh" ${install_options[@]+"${install_options[@]}"}
    fi
    [[ ! -e $target ]] || error "Install directory already exists and is not Bureau: $target"
    echo "Resolving the latest stable release of $repository..."
    tag=""
    if command -v gh >/dev/null; then
        tag=$(gh api "repos/$repository/releases/latest" --jq .tag_name 2>/dev/null || true)
    fi
    if [[ -z $tag ]]; then
        # curl uses the system certificates; python.org builds start without any.
        release=$(curl -fsSL --max-time 20 "https://api.github.com/repos/$repository/releases/latest") &&
            tag=$("$PYTHON_BIN" -c 'import json, sys; print(json.load(sys.stdin)["tag_name"])' <<< "$release") ||
            error "Could not read the latest stable GitHub Release. Check network and repository access."
    fi
    [[ $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] ||
        error "GitHub returned an unsupported stable release tag: $tag"
    mkdir -p -- "$(dirname -- "$target")"
    remote="https://github.com/$repository.git"
    # Fetch the tag explicitly: a branch of the same name is not a release.
    if ! { mkdir -- "$target" &&
        git -C "$target" init -q &&
        git -C "$target" remote add origin "$remote" &&
        git -C "$target" fetch --no-tags origin "refs/tags/$tag:refs/tags/$tag" &&
        git -C "$target" checkout --detach "refs/tags/$tag"; }; then
        error "Could not clone $repository at $tag. Check GitHub access."
    fi
    [[ -f "$target/deploy/macos/_service.sh" ]] ||
        error "$tag predates the macOS installer. Use a release that includes it."
    exec bash "$target/deploy/macos/install.sh" ${install_options[@]+"${install_options[@]}"}
fi

cd "$REPO_DIR"
[[ -f requirements/base.txt && -f constraints.txt ]] ||
    error "Required Bureau files not found in $REPO_DIR."

REQ_FILES=("$REPO_DIR/requirements/base.txt")
SELECTED_SDKS=()
AUTO_SDKS=1
if [[ -n $PROVIDERS ]]; then
    IFS=',' read -r -a raw_providers <<< "$PROVIDERS"
    for item in ${raw_providers[@]+"${raw_providers[@]}"}; do
        item=${item// /}
        [[ -n $item ]] || continue
        case "$item" in
            none|base)
                AUTO_SDKS=0
                ;;
            copilot|claude)
                SELECTED_SDKS+=("$item")
                ;;
            all)
                SELECTED_SDKS+=(copilot claude)
                ;;
            *)
                error "Unsupported provider SDK '$item'. Valid values: none, copilot, claude, all."
                ;;
        esac
    done
fi
if (( ! AUTO_SDKS && ${#SELECTED_SDKS[@]} )); then
    error "Provider SDK 'none' cannot be combined with other SDKs."
fi

VENV_PYTHON="$REPO_DIR/.venv/bin/python"
# shellcheck source=deploy/macos/_service.sh
source "$SCRIPT_DIR/_service.sh"
read_bureau_job
[[ $job_state == unregistered ]] || require_bureau_owner
read_bureau_port
https_port=${PORT:-$BUREAU_PORT}
case "$job_state" in
    running)
        [[ $https_port == "$BUREAU_PORT" ]] ||
            error "Stop Bureau before changing its HTTPS port."
        (( ${#SELECTED_SDKS[@]} == 0 )) ||
            error "Stop Bureau before modifying its installed SDKs."
        [[ -x $VENV_PYTHON ]] || error "The running service's virtualenv is missing."
        "$VENV_PYTHON" "$REPO_DIR/utilities/wait_for_service.py"
        "$VENV_PYTHON" "$REPO_DIR/utilities/provider_readiness.py"
        echo "HTTPS URL: https://localhost:$https_port"
        echo "Bureau is already running; dependencies and service settings were left unchanged."
        if (( AUTO_SDKS )); then
            echo "Stop Bureau and rerun the installer to detect and install SDKs."
        fi
        exit 0
        ;;
    waiting) error "Bureau is failing to start; check $BUREAU_LOG and stop it before reinstalling." ;;
    *) require_bureau_port_free "$https_port" ;;
esac

if [[ ! -x $VENV_PYTHON ]]; then
    echo "Creating virtual environment in $REPO_DIR/.venv..."
    "$PYTHON_BIN" -m venv "$REPO_DIR/.venv" ||
        error "Failed to create .venv."
fi
[[ -x $VENV_PYTHON ]] || error "Virtual environment interpreter not found: $VENV_PYTHON"

"$VENV_PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' ||
    error "The Python version in .venv must be 3.11 or newer."

if (( AUTO_SDKS )); then
    detected_sdks=$("$VENV_PYTHON" "$REPO_DIR/utilities/provider_readiness.py" --detect-sdk-clis) ||
        error "Provider CLI detection failed."
    while IFS= read -r sdk; do
        [[ -z $sdk ]] && continue
        [[ $sdk == copilot || $sdk == claude ]] || error "Unexpected detected SDK: $sdk"
        echo "Detected $sdk CLI; including its SDK."
        SELECTED_SDKS+=("$sdk")
    done <<< "$detected_sdks"
fi
for sdk in copilot claude; do
    for selected in ${SELECTED_SDKS[@]+"${SELECTED_SDKS[@]}"}; do
        if [[ $sdk == "$selected" ]]; then
            req="$REPO_DIR/requirements/${sdk}.txt"
            [[ -f $req ]] || error "Requirements file not found: $req"
            REQ_FILES+=("$req")
            break
        fi
    done
done

PIP_ARGS=()
for req in "${REQ_FILES[@]}"; do
    PIP_ARGS+=(-r "$req")
done

echo "Installing Bureau dependencies..."
"$VENV_PYTHON" -m pip install "${PIP_ARGS[@]}" -c "$REPO_DIR/constraints.txt" ||
    error "Dependency installation failed."

AUTH_DIR="${HOME}/.bureau"
AUTH_FILE="${AUTH_DIR}/bureau_auth"
mkdir -p "$AUTH_DIR"
chmod 700 "$AUTH_DIR"
if [[ -f $AUTH_FILE ]]; then
    [[ -s $AUTH_FILE ]] ||
        error "Password file exists but is empty: $AUTH_FILE. It was not overwritten."
    echo "Existing password preserved: $AUTH_FILE"
else
    echo "Create the Bureau login password. Input will not be echoed."
    "$VENV_PYTHON" - <<'PY' || error "Password setup failed."
from getpass import getpass
import os
from pathlib import Path
from werkzeug.security import generate_password_hash

auth_file = Path.home() / ".bureau" / "bureau_auth"
password = getpass("New Bureau password: ")
confirmation = getpass("Repeat password: ")
if not password:
    raise SystemExit("Password cannot be empty.")
if password != confirmation:
    raise SystemExit("Passwords do not match.")
try:
    password_hash = generate_password_hash(password)
    fd = os.open(auth_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    raise SystemExit("Password file already exists; not overwritten.")
with os.fdopen(fd, "w", encoding="utf-8") as auth:
    auth.write(password_hash + "\n")
print("Password hash saved.")
PY
fi

require_bureau_port_free "$https_port"
# Rewritten at every offline install to pick up the current PATH and CLI settings.
bash "$SCRIPT_DIR/_register-service.sh"
if [[ $PORT != "$BUREAU_PORT" || ( $prompted_port == 0 && ! -f $BUREAU_PORT_FILE ) ]]; then
    port_temp=$(mktemp "${BUREAU_PORT_FILE}.XXXXXX")
    if ! printf '%s\n' "$https_port" > "$port_temp" || ! mv -f -- "$port_temp" "$BUREAU_PORT_FILE"; then
        rm -f -- "$port_temp"
        error "Could not save the Bureau HTTPS port."
    fi
fi
bash "$SCRIPT_DIR/start.sh" ||
    error "Bureau service did not become ready; inspect: $BUREAU_LOG"

echo
echo "HTTPS URL: https://localhost:$https_port"
CA_CERT="${AUTH_DIR}/bureau_tls/ca.crt"
if [[ -f $CA_CERT ]]; then
    FINGERPRINT=$("$VENV_PYTHON" -c 'import hashlib, pathlib, ssl, sys; der=ssl.PEM_cert_to_DER_cert(pathlib.Path(sys.argv[1]).read_text()); print(hashlib.sha256(der).digest().hex(":").upper())' "$CA_CERT")
    if [[ -n $FINGERPRINT ]]; then
        echo "Local CA SHA-256 fingerprint: $FINGERPRINT"
    fi
else
    echo "No local CA file at $CA_CERT; use the issuer of the configured TLS certificate."
fi
echo "Service management: deploy/macos/{start,stop,status,update,uninstall}.sh"
"$VENV_PYTHON" "$REPO_DIR/utilities/provider_readiness.py"
echo "Bureau installation complete."
