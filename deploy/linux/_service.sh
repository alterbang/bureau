# shellcheck shell=bash
BUREAU_UNIT=bureau.service
BUREAU_UNIT_FILE=/etc/systemd/system/bureau.service
BUREAU_PORT_FILE="$HOME/.bureau/bureau_tls_port"

service_error() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

read_bureau_unit() {
    local properties key value
    properties=$(systemctl show \
        --property=LoadState,ActiveState,WorkingDirectory,FragmentPath,User "$BUREAU_UNIT") ||
        service_error "Could not read the state of $BUREAU_UNIT."
    unit_load='' unit_active='' unit_directory='' unit_fragment='' unit_user=''
    while IFS='=' read -r key value; do
        case "$key" in
            LoadState) unit_load=$value ;;
            ActiveState) unit_active=$value ;;
            WorkingDirectory) unit_directory=$value ;;
            FragmentPath) unit_fragment=$value ;;
            User) unit_user=$value ;;
        esac
    done <<< "$properties"
    [[ -n $unit_load && -n $unit_active ]] ||
        service_error "Incomplete systemd state for $BUREAU_UNIT."
}

require_bureau_owner() {
    read_bureau_unit
    [[ $unit_load == loaded ]] ||
        service_error "$BUREAU_UNIT is not loaded ($unit_load)."
    [[ $unit_directory == "$REPO_DIR" && $unit_user == "$(id -un)" ]] ||
        service_error "$BUREAU_UNIT belongs to another checkout or user; no service changes made."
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
    local port=$1 listeners
    listeners=$(ss -H -ltn "sport = :$port") ||
        service_error "Could not check the Bureau HTTPS port."
    [[ -z $listeners ]] ||
        service_error "Port $port is already in use; check the listener before proceeding."
}

require_removable_bureau_unit() {
    require_bureau_owner
    [[ $unit_fragment == "$BUREAU_UNIT_FILE" && ! -L $BUREAU_UNIT_FILE ]] ||
        service_error "Refusing to remove a unit not installed at $BUREAU_UNIT_FILE."
}
