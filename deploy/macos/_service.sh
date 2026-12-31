# shellcheck shell=bash
# Sourced by the scripts in this directory, which run on the Bash 3.2 shipped with macOS.
BUREAU_LABEL=io.github.alterbang.bureau
BUREAU_DOMAIN="gui/$(id -u)"
BUREAU_TARGET="$BUREAU_DOMAIN/$BUREAU_LABEL"
BUREAU_PLIST="$HOME/Library/LaunchAgents/$BUREAU_LABEL.plist"
BUREAU_LOG="$HOME/Library/Logs/Bureau/bureau.log"
BUREAU_PORT_FILE="$HOME/.bureau/bureau_tls_port"

service_error() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

require_regular_user() {
    [[ $(id -u) -ne 0 ]] || service_error "Run this script as the Bureau user, not with sudo."
}

# Sets job_state (unregistered, stopped, waiting or running), job_pid and job_directory.
# "waiting" means loaded in launchd without a process, as between crash restarts.
read_bureau_job() {
    local description result=0
    job_state=unregistered job_pid='' job_directory=''
    if [[ -e $BUREAU_PLIST || -L $BUREAU_PLIST ]]; then
        [[ -f $BUREAU_PLIST && ! -L $BUREAU_PLIST ]] ||
            service_error "$BUREAU_PLIST is not a regular file."
        job_directory=$(plutil -extract WorkingDirectory raw -o - "$BUREAU_PLIST") ||
            service_error "Could not read $BUREAU_PLIST."
        job_state=stopped
    fi
    description=$(launchctl print "$BUREAU_TARGET" 2>/dev/null) || result=$?
    case "$result" in
        0) ;;
        113) return 0 ;;
        *) service_error "Could not read the state of $BUREAU_LABEL (launchctl exit code $result)." ;;
    esac
    [[ $job_state == stopped ]] ||
        service_error "$BUREAU_LABEL is loaded without $BUREAU_PLIST; no service changes made."
    job_pid=$(sed -n $'s/^\tpid = \\([0-9][0-9]*\\)$/\\1/p' <<< "$description")
    if [[ -n $job_pid ]]; then job_state=running; else job_state=waiting; fi
}

require_bureau_owner() {
    read_bureau_job
    [[ $job_state != unregistered ]] ||
        service_error "Bureau is not registered; run deploy/macos/install.sh."
    [[ $job_directory == "$REPO_DIR" ]] ||
        service_error "$BUREAU_LABEL belongs to another checkout ($job_directory); no service changes made."
}

require_gui_session() {
    launchctl print "$BUREAU_DOMAIN" >/dev/null 2>&1 ||
        service_error "Sign in to the Mac desktop as $(id -un) first: Bureau runs in that session."
}

read_bureau_port() {
    local saved
    BUREAU_PORT=7891
    if [[ -e $BUREAU_PORT_FILE || -L $BUREAU_PORT_FILE ]]; then
        [[ -f $BUREAU_PORT_FILE ]] && saved=$(cat -- "$BUREAU_PORT_FILE") ||
            service_error "Could not read $BUREAU_PORT_FILE."
        saved=${saved%$'\r'}
        [[ $saved =~ ^[0-9]{1,5}$ ]] && (( 10#$saved >= 1 && 10#$saved <= 65535 )) ||
            service_error "Invalid HTTPS port in $BUREAU_PORT_FILE (expected 1 to 65535)."
        BUREAU_PORT=$((10#$saved))
    fi
}

require_bureau_port_free() {
    local port=$1 sockets
    # Unlike lsof, netstat also shows other users' listeners without root.
    sockets=$(netstat -an -p tcp) ||
        service_error "Could not check the Bureau HTTPS port."
    ! awk -v suffix=".$port" '
        $NF == "LISTEN" && substr($4, length($4) - length(suffix) + 1) == suffix { found = 1 }
        END { exit !found }
    ' <<< "$sockets" ||
        service_error "Port $port is already in use; check the listener before proceeding."
}

unload_bureau_job() {
    local result=0 attempt original_pid=$job_pid
    launchctl bootout "$BUREAU_TARGET" || result=$?
    read_bureau_job
    # Some systems report an error but still unload the job once its process ends.
    # 36: operation in progress.
    if [[ $result -ne 0 && $result -ne 36 && -n $job_pid && $job_pid == "$original_pid" ]]; then
        echo "launchctl bootout failed ($result); asking the Bureau process to exit..."
        kill -TERM "$job_pid" || true
    fi
    # launchd may still be stopping the process (ExitTimeOut is 60).
    for (( attempt = 0; attempt < 70; attempt++ )); do
        [[ $job_state != stopped ]] || return 0
        # A new process means that launchd restarted Bureau instead of unloading it.
        [[ -z $job_pid || $job_pid == "$original_pid" ]] || break
        sleep 1
        read_bureau_job
    done
    service_error "launchd did not unload $BUREAU_LABEL (bootout exit code $result); it is still $job_state."
}
