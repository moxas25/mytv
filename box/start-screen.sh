#!/bin/sh
# Starts the full-screen browser with the keyboard that was chosen when Linux was installed, such as AZERTY.
# shellcheck disable=SC1091
[ -r /etc/default/keyboard ] && . /etc/default/keyboard
export XKB_DEFAULT_LAYOUT="${XKBLAYOUT:-us}" XKB_DEFAULT_MODEL="${XKBMODEL:-pc105}" XKB_DEFAULT_VARIANT="${XKBVARIANT:-}" XKB_DEFAULT_OPTIONS="${XKBOPTIONS:-}"
exec /usr/bin/cage -s -- /bin/sh /opt/mytv/box/screen.sh
