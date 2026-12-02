#!/usr/bin/env bash
# Remove WarpStream for the current user.
set -euo pipefail

DATA_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}"
VENV_DIR="${DATA_HOME}/warpstream/venv"
BIN_DIR="${HOME}/.local/bin"

if [[ -x "${BIN_DIR}/warpstream" ]]; then
    "${BIN_DIR}/warpstream" uninstall "$@"
elif command -v warpstream >/dev/null 2>&1; then
    warpstream uninstall "$@"
fi

rm -f "${BIN_DIR}/warpstream"
rm -rf "${VENV_DIR}"

echo "Removed WarpStream."
