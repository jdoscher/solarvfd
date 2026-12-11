#!/usr/bin/env bash
# kioskctl.sh on|off|restart|status|shot [file]  - control the solarvfd screen (run as the desktop user)
set -u
OFF="$HOME/.config/solarvfd/kiosk-off"
APP="$(cd "$(dirname "$0")/.." && pwd)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
kill_browser() { pkill -f -- "--user-data-dir=$HOME/.local/share/solarvfd/chromium" || true; }
case "${1:-status}" in
  off)     touch "$OFF"; kill_browser; echo "kiosk off (desktop visible)";;
  on)      rm -f "$OFF"
           if ! pgrep -f "[s]olarvfd/scripts/kiosk.sh" >/dev/null; then
             setsid -f "$APP/scripts/kiosk.sh" >/dev/null 2>&1 < /dev/null
           fi
           echo "kiosk on";;
  restart) systemctl --user restart solarvfd.service; kill_browser; echo "server restarted, browser relaunching";;
  shot)    f="${2:-/tmp/solarvfd-$(date +%H%M%S).png}"; grim "$f" && echo "$f";;
  status)  systemctl --user is-active solarvfd.service; pgrep -fa "[s]olarvfd/chromium" | head -1 | cut -c1-80; [ -f "$OFF" ] && echo "kiosk-off set";;
  *) echo "usage: $0 on|off|restart|status|shot [file]" >&2; exit 2;;
esac
