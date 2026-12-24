#!/bin/sh
# Runs inside cage: opens MyTV full screen and keeps an eye on it. When this script ends,
# systemd starts everything on the TV again.
URL=http://localhost:8787
PROFILE=/var/lib/mytv/browser

for b in chromium google-chrome chromium-browser; do
  BROWSER=$(command -v "$b") && break
done
[ -n "$BROWSER" ] || { echo "No browser found"; sleep 30; exit 1; }

until curl -sf -o /dev/null -m 3 "$URL/api/me"; do sleep 1; done

mkdir -p "$PROFILE"
rm -f "$PROFILE"/Singleton*   # left behind when the power was cut
"$BROWSER" --kiosk --ozone-platform=wayland --user-data-dir="$PROFILE" \
  --autoplay-policy=no-user-gesture-required --password-store=basic \
  --no-first-run --no-default-browser-check --noerrdialogs --disable-infobars \
  --disable-session-crashed-bubble --hide-crash-restore-bubble \
  --disable-features=Translate,OverscrollHistoryNavigation --disable-pinch \
  --disk-cache-size=100000000 "$URL/" &
PID=$!
trap 'kill $PID 2>/dev/null' TERM INT

# The page reports every 20 seconds. A browser that is open but frozen, or shows a crashed page,
# goes silent. The first two minutes don't count, because a slow computer needs time to start.
n=0
while kill -0 $PID 2>/dev/null; do
  sleep 10
  n=$((n + 1))
  age=$(curl -sf -m 5 "$URL/api/box/screen" | tr -dc 0-9)
  if [ $n -gt 12 ] && [ "${age:-0}" -gt 90 ]; then
    echo "The screen has been silent for $age seconds, starting it again"
    kill $PID; sleep 2; kill -9 $PID 2>/dev/null
    exit 1
  fi
done
