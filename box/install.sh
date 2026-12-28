#!/bin/bash
# Turns a mini PC with a fresh Debian 13 (without a desktop) into a TV box with MyTV.
#
#     sudo bash box/install.sh
#
# Run it again after an update of MyTV; it keeps your films, accounts and settings.
set -euo pipefail

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
stop() { printf '\n%s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || stop "Start this as administrator:  sudo bash box/install.sh   (or as root, without sudo)"
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
[ -f "$SRC/run.py" ] || stop "Run this from the mytv folder: the file run.py is missing."
# shellcheck disable=SC1091
. /etc/os-release
if [ -z "${MYTV_ANY_LINUX:-}" ]; then
  [ "${ID:-}" = debian ] && [ "${VERSION_ID:-0}" -ge 13 ] 2>/dev/null || stop "This needs Debian 13 or newer. This computer has ${PRETTY_NAME:-something else}."
  if systemctl is-enabled -q gdm3 sddm lightdm 2>/dev/null; then
    stop "This Debian has a desktop. Install Debian again and leave 'Debian desktop environment' unchecked."
  fi
fi
curl -sfI -m 15 https://pypi.org >/dev/null 2>&1 || wget -q --spider -T 15 https://pypi.org 2>/dev/null || [ -n "${MYTV_ANY_LINUX:-}" ] \
  || stop "There is no internet connection. Connect a network cable or wifi first."

say "1/6  Installing what MyTV needs"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
# shellcheck disable=SC2086  # the browser is two packages
apt-get install -y -q --no-install-recommends \
  python3 python3-venv ffmpeg curl ca-certificates cage ${MYTV_BROWSER:-chromium chromium-sandbox} \
  network-manager wpasupplicant wireless-regdb rfkill polkitd dbus-user-session libpam-systemd \
  pipewire pipewire-pulse pipewire-alsa wireplumber alsa-utils \
  libgl1-mesa-dri mesa-va-drivers fonts-noto-core fonts-noto-color-emoji \
  cifs-utils smbclient ntfs-3g libnss-mdns udev util-linux

say "2/6  Copying MyTV"
bash "$SRC/box/from-kijkkast.sh" before
id mytv >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/mytv --shell /usr/sbin/nologin mytv
for g in video render audio; do getent group $g >/dev/null && usermod -aG $g mytv; done
systemctl stop mytv-screen.service mytv.service 2>/dev/null || true
install -d /opt/mytv
if [ "$SRC" != /opt/mytv ]; then
  rm -rf /opt/mytv/mytv /opt/mytv/web /opt/mytv/box
  cp -r "$SRC/mytv" "$SRC/web" "$SRC/box" "$SRC/run.py" "$SRC/requirements.txt" "$SRC/README.md" /opt/mytv/
fi
chown -R root:root /opt/mytv
chmod -R u=rwX,go=rX /opt/mytv
chmod 755 /opt/mytv/box/screen.sh /opt/mytv/box/install.sh
[ -x /opt/mytv/.venv/bin/python ] || python3 -m venv /opt/mytv/.venv
# Debian's own ffmpeg is used, so the copy from pip is not needed.
grep -v imageio /opt/mytv/requirements.txt > /opt/mytv/requirements-box.txt
/opt/mytv/.venv/bin/pip install -q --disable-pip-version-check -r /opt/mytv/requirements-box.txt
install -d -o mytv -g mytv -m 750 /var/lib/mytv /var/lib/mytv/data
install -d -m 755 /srv/usb /srv/nas  # USB drives and NAS folders show up in here
install -d -o mytv -g mytv -m 2775 /srv/media /srv/media/Films /srv/media/Shows
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ]; then usermod -aG mytv "$SUDO_USER"; fi  # so you can copy films there

bash "$SRC/box/from-kijkkast.sh" after

say "3/6  Starting by itself"
B=/opt/mytv/box
install -m 644 $B/mytv.service $B/mytv-screen.service $B/mytv-usb@.service $B/mytv-nas@.service /etc/systemd/system/
install -D -m 644 $B/90-mytv-usb.rules /etc/udev/rules.d/90-mytv-usb.rules
udevadm control --reload 2>/dev/null || true
install -m 755 $B/password.sh /usr/local/bin/mytv-password
install -m 644 $B/pam.conf /etc/pam.d/mytv-screen
install -D -m 644 $B/polkit.rules /etc/polkit-1/rules.d/50-mytv.rules
install -D -m 644 $B/browser-policy.json /etc/chromium/policies/managed/mytv.json
install -D -m 644 $B/browser-policy.json /etc/opt/chrome/policies/managed/mytv.json
install -D -m 644 $B/sound.conf /etc/wireplumber/wireplumber.conf.d/50-mytv-tv.conf
systemctl daemon-reload || true
systemctl enable -q mytv.service mytv-screen.service NetworkManager.service
systemctl set-default -q graphical.target

say "4/6  Network"
python3 $B/network.py

say "5/6  A quiet start"
if [ -d /etc/default ] && command -v update-grub >/dev/null; then
  install -d /etc/default/grub.d
  cat > /etc/default/grub.d/mytv.cfg <<'G'
GRUB_TIMEOUT=0
GRUB_TIMEOUT_STYLE=hidden
GRUB_RECORDFAIL_TIMEOUT=0
GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=3 systemd.show_status=false vt.global_cursor_default=0"
G
  update-grub >/dev/null 2>&1 || echo "The start menu could not be changed; everything else works."
fi

say "6/6  Checking"
/opt/mytv/.venv/bin/python -c "import sys; sys.path.insert(0, '/opt/mytv'); import mytv.app" || stop "MyTV does not start. Send the text above to whoever helps you."

cat <<'T'

Done. Restart the mini PC with:   sudo reboot

After that you only see MyTV. Put films in /srv/media/Films and shows in /srv/media/Shows,
or plug in a USB drive or connect a NAS and choose the folders in Settings.

Forgot your MyTV password? Type here, or over SSH:   sudo mytv-password

If you ever need the ordinary Linux screen: Ctrl+Alt+F2. Back to MyTV: Ctrl+Alt+F1.
T
