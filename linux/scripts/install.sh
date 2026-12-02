#!/usr/bin/env bash
# Install WarpStream for the current user.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
LINUX_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
DATA_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}"
VENV_DIR="${DATA_HOME}/warpstream/venv"
BIN_DIR="${HOME}/.local/bin"

if ! command -v python3 >/dev/null 2>&1; then
    echo "error: python3 is required" >&2
    exit 1
fi

python3 - <<'PY'
import sys
if sys.version_info < (3, 11):
    sys.exit("error: WarpStream requires Python 3.11 or newer")
PY

echo "Creating virtual environment in ${VENV_DIR}"
python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/python" -m pip install --quiet --upgrade pip
"${VENV_DIR}/bin/python" -m pip install --quiet "${LINUX_DIR}"

mkdir -p "${BIN_DIR}"
ln -sf "${VENV_DIR}/bin/warpstream" "${BIN_DIR}/warpstream"

if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo "note: ${BIN_DIR} is not on your PATH"
fi

echo "Installing the systemd user service"
"${BIN_DIR}/warpstream" install

CONFIG_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/warpstream"
if [[ ! -f "${CONFIG_DIR}/config.toml" ]]; then
    mkdir -p "${CONFIG_DIR}"
    cp "${LINUX_DIR}/config.example.toml" "${CONFIG_DIR}/config.toml"
    echo "Wrote default config to ${CONFIG_DIR}/config.toml"
fi

echo
echo "Done. Check the setup with:"
echo "  ${BIN_DIR}/warpstream doctor"
echo
echo "Service status:"
echo "  systemctl --user status warpstream.service"
