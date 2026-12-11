#!/usr/bin/env bash
# Full-screen Chromium on the solarvfd page. Started by the desktop autostart.
# Relaunches if Chromium exits; `touch ~/.config/solarvfd/kiosk-off` (or scripts/kioskctl.sh off) stops that.
PORT=$(grep -oP '^SOLARVFD_PORT=\K.*' "$HOME/.config/solarvfd/solarvfd.env" 2>/dev/null || echo 8077)
URL="http://127.0.0.1:$PORT/"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
PROFILE="$HOME/.local/share/solarvfd/chromium"
OFF="$HOME/.config/solarvfd/kiosk-off"
mkdir -p "$PROFILE"

for _ in $(seq 60); do curl -fs -o /dev/null "$URL" && break; sleep 1; done

while [ ! -f "$OFF" ]; do
  # a crash marks the profile "exited uncleanly" and Chromium shows a restore bubble; clear it
  sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"[^"]*"/"exit_type":"Normal"/' \
    "$PROFILE/Default/Preferences" 2>/dev/null || true
  chromium --kiosk --ozone-platform=wayland --password-store=basic --user-data-dir="$PROFILE" \
    --noerrdialogs --disable-infobars --disable-session-crashed-bubble --no-first-run \
    --disable-features=Translate --check-for-update-interval=31536000 \
    --disable-background-timer-throttling --disable-renderer-backgrounding \
    --disable-backgrounding-occluded-windows "$URL"
  sleep 3
done
