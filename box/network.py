"""Hands the network over from the Debian installer's settings to NetworkManager.

Debian without a desktop writes the network, wifi password included, in /etc/network/interfaces,
and NetworkManager then leaves those cards alone. This moves them over; it takes effect at the next start.
"""
import os
import re
import shutil
import sys
import uuid
from pathlib import Path


def convert(text: str) -> tuple[str | None, list[tuple[str, str]]]:
    """Returns (new interfaces file or None to leave it, [(network name, password)])."""
    blocks = re.split(r"(?m)^(?=\s*(?:iface|auto|allow-\S+|source\S*|mapping)\s)", text)
    keep, wifi, moved = [], [], False
    for b in blocks:
        m = re.match(r"\s*(iface|auto|allow-\S+)\s+(\S+)(?:\s+(\S+)\s+(\S+))?", b)
        if not m or m[2] == "lo":
            keep.append(b)
            continue
        if m[1] == "iface" and m[4] not in ("dhcp", "auto"):
            return None, []  # a fixed address: someone chose that, so don't touch it
        moved = True
        ssid = re.search(r"(?m)^\s*wpa-ssid\s+(.+?)\s*$", b)
        psk = re.search(r"(?m)^\s*wpa-psk\s+(.+?)\s*$", b)
        if ssid:
            wifi.append((ssid[1].strip('"'), psk[1].strip('"') if psk else ""))
        else:
            open_net = re.search(r"(?m)^\s*wireless-essid\s+(.+?)\s*$", b)
            if open_net:
                wifi.append((open_net[1].strip('"'), ""))
    return ("".join(keep).rstrip() + "\n" if moved else None), wifi


def profile(ssid: str, password: str) -> str:
    raw = ";".join(str(b) for b in ssid.encode()) + ";"  # as bytes, so any name works
    sec = f"\n[wifi-security]\nkey-mgmt=wpa-psk\npsk={password.replace(chr(92), chr(92) * 2)}\n" if password else ""
    name = re.sub(r"[^\w .-]", "_", ssid) or "wifi"
    return (f"[connection]\nid={name}\nuuid={uuid.uuid4()}\ntype=wifi\n\n[wifi]\nmode=infrastructure\nssid={raw}\n{sec}"
            "\n[ipv4]\nmethod=auto\n\n[ipv6]\nmethod=auto\n")


def main(root="/"):
    f = Path(root, "etc/network/interfaces")
    if not f.exists():
        return
    new, wifi = convert(f.read_text())
    if new is None:
        print("Network: nothing to move.")
        return
    d = Path(root, "etc/NetworkManager/system-connections")
    d.mkdir(parents=True, exist_ok=True)
    for ssid, password in wifi:
        p = d / f"mytv-{uuid.uuid4().hex[:8]}.nmconnection"
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # holds the password: root only
        with os.fdopen(fd, "w") as out:
            out.write(profile(ssid, password))
        print(f"Network: wifi {ssid} moved.")
    backup = f.with_name("interfaces.before-mytv")
    if not backup.exists():
        shutil.copy2(f, backup)
        backup.chmod(0o600)
    f.write_text(new)
    print("Network: NetworkManager takes over at the next start.")


if __name__ == "__main__":
    main(*sys.argv[1:])
