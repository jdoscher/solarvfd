#!/usr/bin/env bash
# Install solarvfd for the current desktop user on a Raspberry Pi OS (labwc) box.
# Re-runnable. Run from the app dir: ./scripts/install.sh
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$HOME/.config/solarvfd"
UNIT_DIR="$HOME/.config/systemd/user"

command -v chromium >/dev/null || { echo "chromium missing: sudo apt-get install -y chromium" >&2; exit 1; }

mkdir -p "$CONF" "$UNIT_DIR" "$HOME/.config/autostart"
if [ ! -f "$CONF/solarvfd.env" ]; then
  umask 077
  cat > "$CONF/solarvfd.env" <<'EOF'
# Home Assistant base URL (no path) and a long-lived token for a read-only HA user
HA_URL=http://homeassistant.local:8123
HA_TOKEN=
# Microinverter AC rating in watts (the % bars are measured against this)
SOLARVFD_RATED_W=300
SOLARVFD_PORT=8077
# Replay a captured snapshot instead of live data (relative to the app dir), e.g. fixtures/day.json
#SOLARVFD_FIXTURE=
EOF
  umask 022
fi
chmod 600 "$CONF/solarvfd.env"
[ -f "$CONF/names.json" ] || echo '{}' > "$CONF/names.json"

cat > "$UNIT_DIR/solarvfd.service" <<EOF
[Unit]
Description=solarvfd data server
After=network-online.target

[Service]
WorkingDirectory=$APP
ExecStart=/usr/bin/python3 -m solarvfd.server
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF

cat > "$HOME/.config/autostart/solarvfd.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=solarvfd
Exec=$APP/scripts/kiosk.sh
X-GNOME-Autostart-enabled=true
EOF

chmod +x "$APP/scripts/"*.sh
systemctl --user daemon-reload
systemctl --user enable solarvfd.service
systemctl --user restart solarvfd.service
# keep the server up without a login session too (harmless if sudo isn't available)
sudo -n loginctl enable-linger "$USER" 2>/dev/null || true
echo "installed: server on 127.0.0.1:$(grep -oP '^SOLARVFD_PORT=\K.*' "$CONF/solarvfd.env" || echo 8077); kiosk starts at login"
