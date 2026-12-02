#!/usr/bin/env bash
# Remove WarpStream for the current user.
set -euo pipefail

DATA_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-${HOME}/.config}"
VENV_DIR="${DATA_HOME}/warpstream/venv"
BIN_DIR="${HOME}/.local/bin"

if [[ -x "${BIN_DIR}/warpstream" ]]; then
    "${BIN_DIR}/warpstream" uninstall "$@"
elif command -v warpstream >/dev/null 2>&1; then
    warpstream uninstall "$@"
else
    # The command is already gone; still stop the service so it cannot keep
    # running against a deleted virtual environment.
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user disable --now warpstream.service >/dev/null 2>&1 || true
        systemctl --user reset-failed warpstream.service >/dev/null 2>&1 || true
    fi
    rm -f "${CONFIG_HOME}/systemd/user/warpstream.service"
    rm -f "${CONFIG_HOME}/systemd/user/graphical-session.target.wants/warpstream.service"
    rm -f "${CONFIG_HOME}/autostart/warpstream.desktop"
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user daemon-reload >/dev/null 2>&1 || true
    fi
fi

rm -f "${BIN_DIR}/warpstream"
rm -rf "${VENV_DIR}"

echo "Removed WarpStream."
