#!/usr/bin/env bash
# Install (or update) the GPU watchdog as a systemd user service and start it.
# Uninstall: systemctl --user disable --now gpu-watchdog &&
#            rm ~/.local/bin/gpu-watchdog ~/.config/systemd/user/gpu-watchdog.service
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"

install -D -m 755 "$here/gpu-watchdog" "$HOME/.local/bin/gpu-watchdog"
install -D -m 644 "$here/gpu-watchdog.service" "$HOME/.config/systemd/user/gpu-watchdog.service"
systemctl --user daemon-reload
systemctl --user enable gpu-watchdog.service
systemctl --user restart gpu-watchdog.service
systemctl --user --no-pager status gpu-watchdog.service | head -5
