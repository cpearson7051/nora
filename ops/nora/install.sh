#!/usr/bin/env bash
# Run Nora as a systemd user service (`nora serve`) and print how to connect the app.
# While the service runs, plain `nora` in a terminal refuses to start (one Nora at a time).
# Uninstall: systemctl --user disable --now nora && rm ~/.config/systemd/user/nora.service
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"

if [[ ! -x "$root/.venv/bin/nora" ]]; then
    echo "No $root/.venv/bin/nora: set up the virtualenv first (see README.md)." >&2
    exit 1
fi
mkdir -p "$HOME/.config/systemd/user"
sed "s|@NORA_DIR@|$root|g" "$here/nora.service" > "$HOME/.config/systemd/user/nora.service"
systemctl --user daemon-reload
systemctl --user enable nora.service
systemctl --user restart nora.service
sleep 3
systemctl --user --no-pager status nora.service | head -5
echo
"$root/.venv/bin/nora" token
