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
    "$temporary/venv/bin/python" -m pip freeze
} > constraints.txt

if git ls-files --error-unmatch constraints.txt >/dev/null 2>&1; then
    git diff -- constraints.txt
else
    git diff --no-index -- /dev/null constraints.txt || [[ $? -eq 1 ]]
fi
