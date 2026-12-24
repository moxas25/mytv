#!/bin/bash
# Until version 2 MyTV was called Kijkkast. install.sh uses this to take over a TV box from before that:
# "before" stops the old program, "after" moves its accounts, settings and recordings and removes the rest.
set -euo pipefail
OLD=/var/lib/kijkkast NEW=/var/lib/mytv
[ -d "$OLD" ] || exit 0

if [ "$1" = before ]; then
  echo "Taking over the settings of Kijkkast"
  systemctl disable -q --now kijkkast-screen.service kijkkast.service 2>/dev/null || true
  systemctl stop 'kijkkast-nas@*.service' 'kijkkast-usb@*.service' 2>/dev/null || true
  exit 0
fi

if [ -d "$OLD/data" ] && [ ! -e "$NEW/data/mytv.db" ] && [ ! -e "$NEW/data/kijkkast.db" ]; then
  rmdir "$NEW/data"
  mv "$OLD/data" "$NEW/data"
  [ ! -d "$OLD/browser" ] || [ -e "$NEW/browser" ] || mv "$OLD/browser" "$NEW/browser"  # the choices of this screen
fi
chown -R mytv:mytv "$NEW"
if id kijkkast >/dev/null 2>&1; then
  find /srv/media -user kijkkast -exec chown -h mytv {} +
  find /srv/media -group kijkkast -exec chgrp -h mytv {} +
  find /srv/media -type d -group mytv -exec chmod g+s {} +
fi
rm -f /etc/systemd/system/kijkkast.service /etc/systemd/system/kijkkast-screen.service \
  '/etc/systemd/system/kijkkast-usb@.service' '/etc/systemd/system/kijkkast-nas@.service' \
  /etc/udev/rules.d/90-kijkkast-usb.rules /etc/pam.d/kijkkast-screen /etc/polkit-1/rules.d/50-kijkkast.rules \
  /etc/chromium/policies/managed/kijkkast.json /etc/opt/chrome/policies/managed/kijkkast.json \
  /etc/wireplumber/wireplumber.conf.d/50-kijkkast-tv.conf /etc/default/grub.d/kijkkast.cfg
rm -rf /opt/kijkkast
if [ ! -d "$OLD/data" ]; then
  userdel kijkkast 2>/dev/null || true
  rm -rf "$OLD"
fi
