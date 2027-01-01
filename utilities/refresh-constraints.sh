#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ ! -x .venv/bin/python ]]; then
    echo "Errore: creare prima il virtualenv .venv con Python 3.11 o superiore." >&2
    exit 1
fi

temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT

.venv/bin/python -m venv "$temporary/venv"
"$temporary/venv/bin/python" -m pip install --upgrade -r requirements.txt
{
    printf '%s\n' '# Registro delle versioni Python verificate; rigenerare con utilities/refresh-constraints.sh.'
    # Intel Macs keep the last cryptography release that ships wheels for them.
    "$temporary/venv/bin/python" -m pip freeze | awk '
        /^cryptography==/ {
            print $0 "; sys_platform != '"'darwin'"' or platform_machine != '"'x86_64'"'"
            print "# Last release with wheels for Intel Macs."
            print "cryptography==48.0.1; sys_platform == '"'darwin'"' and platform_machine == '"'x86_64'"'"
            next
        }
        /^rpds-py==/ {
            print $0 "; python_version >= '"'3.12'"'"
            print "# Last release for Python 3.11."
            print "rpds-py==2026.9.1; python_version < '"'3.12'"'"
            next
        }
        { print }
    '
} > constraints.txt

if git ls-files --error-unmatch constraints.txt >/dev/null 2>&1; then
    git diff -- constraints.txt
else
    git diff --no-index -- /dev/null constraints.txt || [[ $? -eq 1 ]]
fi
