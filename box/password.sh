#!/bin/bash
# A new MyTV password on the TV box, also when nobody knows the old one:  sudo mytv-password
[ "$(id -u)" = 0 ] || exec sudo "$0" "$@"
cd /opt/mytv || exit 1
# As the user of the server, so that the files stay readable for it.
exec runuser -u mytv -- env MYTV_BOX=1 MYTV_DATA=/var/lib/mytv/data MYTV_FFMPEG=/usr/bin/ffmpeg .venv/bin/python run.py --password
