#!/bin/bash
# The Tower Spine: this Pi's screen is the kitchen screen on the hologram tower (2560 x 720 touch bar,
# standing upright). It shows kitchen.html from the glass server on the NUC, through the NUC's "kitchen
# door" (192.168.1.23:8768, which answers only this Pi). Started by ~/.config/labwc/autostart.
# Waits for the NUC, then keeps Chromium open: if it closes or crashes it opens again.
URL="http://192.168.1.23:8768/kitchen.html"
PROFILE="$HOME/.spine-chromium"
LOG="$HOME/spine/kiosk.log"
pkill -f -- "--user-data-dir=$PROFILE" 2>/dev/null
while true; do
  [ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt 5000000 ] && mv "$LOG" "$LOG.old"
  until curl -s -o /dev/null -m 3 "$URL"; do sleep 5; done
  echo "$(date '+%F %T') opening $URL" >> "$LOG"
  # So Chromium never shows "restore pages?" after a power cut.
  sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"[^"]*"/"exit_type":"Normal"/' \
    "$PROFILE/Default/Preferences" 2>/dev/null
  chromium --kiosk --ozone-platform=wayland --user-data-dir="$PROFILE" \
    --no-first-run --noerrdialogs --disable-session-crashed-bubble --password-store=basic \
    --disable-features=Translate --disable-pinch --overscroll-history-navigation=0 \
    --check-for-update-interval=31536000 --disable-background-networking "$URL" >> "$LOG" 2>&1
  echo "$(date '+%F %T') chromium closed (exit $?)" >> "$LOG"
  sleep 3
done
