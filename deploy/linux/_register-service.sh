#!/usr/bin/env bash
set -euo pipefail

error() {
    echo "Errore: $*" >&2
    exit 1
}

[[ ${EUID} -ne 0 ]] || error "Esegui lo script senza sudo, con l'utente che avvia Bureau."
[[ -f app.py && -x .venv/bin/python ]] || error "Esegui lo script dalla directory di Bureau, dopo aver creato il virtualenv."
[[ -f ${HOME}/.bureau/bureau_auth ]] || error "Configura prima la password di Bureau per l'utente corrente."
command -v systemctl >/dev/null || error "systemctl non trovato."
command -v sudo >/dev/null || error "sudo non trovato."

user=$(id -un)
user_home=$(getent passwd "$user" | cut -d: -f6)
[[ -n $user_home && -d $user_home && -d $HOME ]] || error "Home dell'utente non disponibile."
[[ $(cd "$HOME" && pwd -P) == "$(cd "$user_home" && pwd -P)" ]] ||
    error "HOME non coincide con la home dell'utente $user."
directory=$(pwd -P)
[[ ! $directory =~ [[:cntrl:]] && ! $directory =~ [[:space:]]$ ]] ||
    error "La directory non può contenere caratteri di controllo o terminare con spazi."

state=$(systemctl show --property=LoadState --value bureau.service) ||
    error "Impossibile verificare lo stato di systemd."
[[ $state == not-found ]] || error "bureau.service esiste già ($state): nessuna modifica effettuata."
[[ ! -e /etc/systemd/system/bureau.service && ! -L /etc/systemd/system/bureau.service ]] ||
    error "Il file /etc/systemd/system/bureau.service esiste già: nessuna modifica effettuata."

copilot=${COPILOT_BIN:-}
if [[ -n $copilot ]]; then
    [[ $copilot == /* && -x $copilot ]] || error "COPILOT_BIN must be an executable absolute path: $copilot"
else
    copilot=$(command -v copilot || true)
    if [[ -z $copilot && -x /home/linuxbrew/.linuxbrew/bin/copilot ]]; then
        copilot=/home/linuxbrew/.linuxbrew/bin/copilot
    fi
fi

IFS=: read -r -a path_entries <<< "$PATH"
for entry in "${path_entries[@]}"; do
    [[ $entry == /* ]] || error "Il PATH deve contenere solo directory assolute."
done
[[ :$PATH: != *::* ]] || error "Il PATH non può contenere directory vuote."

quote() {
    local value=$1
    [[ ! $value =~ [[:cntrl:]] ]] || error "I parametri non possono contenere caratteri di controllo."
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//%/%%}
    printf '"%s"' "$value"
}

exec_quote() {
    local value=${1//\$/\$\$}
    quote "$value"
}

write_environment() {
    if [[ -n $2 ]]; then
        printf 'Environment='
        quote "$1=$2"
        printf '\n'
    fi
}

unit=$(mktemp)
trap 'rm -f -- "$unit"' EXIT
{
    printf '[Unit]\nDescription=Bureau\nAfter=network-online.target\nWants=network-online.target\n\n'
    printf '[Service]\nType=simple\nUser=%s\nWorkingDirectory=%s' "$user" "${directory//%/%%}"
    printf '\nExecStart='
    quote "$directory/.venv/bin/python"
    printf ' '
    exec_quote "$directory/app.py"
    printf '\nKillMode=mixed\nRestart=on-failure\nRestartSec=5\nEnvironment="PYTHONUNBUFFERED=1"\n'
    printf 'Environment='
    quote "PATH=$PATH"
    printf '\n'
    write_environment COPILOT_BIN "$copilot"
    write_environment CLAUDE_BIN "${CLAUDE_BIN:-}"
    write_environment CODEX_BIN "${CODEX_BIN:-}"
    write_environment ANTIGRAVITY_BIN "${ANTIGRAVITY_BIN:-}"
    write_environment CLAUDE_CONFIG_DIR "${CLAUDE_CONFIG_DIR:-}"
    write_environment CODEX_HOME "${CODEX_HOME:-}"
    write_environment BUREAU_TLS_CERT "${BUREAU_TLS_CERT:-}"
    write_environment BUREAU_TLS_KEY "${BUREAU_TLS_KEY:-}"
    printf '\n[Install]\nWantedBy=multi-user.target\n'
} > "$unit"

# The temporary file is read by the user; the unit file is created by root.
# shellcheck disable=SC2024
sudo bash -c 'set -o noclobber; umask 022; cat > /etc/systemd/system/bureau.service' < "$unit" ||
    error "Impossibile creare bureau.service; controlla il file prima di riprovare."
sudo systemctl daemon-reload ||
    error "Unità creata, ma daemon-reload non riuscito; controlla systemd."
echo "Registered bureau.service for $user."
