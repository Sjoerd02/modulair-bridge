#!/usr/bin/env bash
# Install or update the bridge on the Pi. Run from the copied source tree:
#   cd ~/modulair/src-daemon && ./deploy/install.sh
# Needs sudo only for the systemd unit.
set -euo pipefail

APP_DIR="$HOME/modulair"
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"

[ -f "$APP_DIR/.env" ] || { echo "missing $APP_DIR/.env" >&2; exit 1; }
chmod 600 "$APP_DIR/.env"

[ -x "$APP_DIR/venv/bin/python" ] || python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade "$SRC_DIR"

# Fill in the service user and app directory, then install the unit.
sed -e "s|@USER@|$(id -un)|g" -e "s|@APP_DIR@|$APP_DIR|g" "$SRC_DIR/deploy/modulair.service" \
  | sudo tee /etc/systemd/system/modulair.service >/dev/null
sudo chmod 644 /etc/systemd/system/modulair.service
sudo systemctl daemon-reload
sudo systemctl enable modulair.service
sudo systemctl restart modulair.service
systemctl --no-pager --lines=5 status modulair.service
