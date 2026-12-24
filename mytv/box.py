"""Things only a TV box needs: turning it off, wifi, and noticing that something hangs.

This is on when MYTV_BOX=1, which box/install.sh sets. On an ordinary computer all of it
stays off, so nobody can shut down your PC from a phone. The rights to do this come from
box/polkit.rules, not from running as root.
"""
import asyncio
import os
import re
import socket
import subprocess
import threading
import time

ON = os.environ.get("MYTV_BOX") == "1"


class BoxError(Exception):
    pass


# ---- power ----------------------------------------------------------------

def power(action: str):
    verb = {"off": "poweroff", "restart": "reboot"}.get(action)
    if not verb:
        raise BoxError("Unknown action.")
    # Check first, so that a refusal reaches the screen; then give the answer time to get there.
    r = subprocess.run(["busctl", "--json=short", "call", "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                        "CanPowerOff" if action == "off" else "CanReboot"], capture_output=True, text=True, timeout=10)
    if '"yes"' not in r.stdout:
        raise BoxError("This box does not let MyTV turn it off. Run the installer again.")
    threading.Timer(1.0, lambda: subprocess.run(["systemctl", "--no-ask-password", verb])).start()


# ---- network --------------------------------------------------------------

def _nmcli(*args, timeout=15) -> str:
    try:
        r = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"})
    except FileNotFoundError:
        raise BoxError("Wifi settings need NetworkManager. Run the installer again.") from None
    except subprocess.TimeoutExpired:
        raise BoxError("The wifi did not answer in time. Try again.") from None
    if r.returncode:
        raise BoxError(explain(r.stderr or r.stdout))
    return r.stdout


AWAY = "This network is out of reach. Look again for networks."


def explain(text: str) -> str:
    s = text.lower()
    if "secrets were required" in s or "psk" in s or "password" in s or "4-way handshake" in s:
        return "That password is not right."
    if "no network with ssid" in s:
        return AWAY
    if "no wi-fi device" in s:
        return "This computer has no wifi, or it is switched off."
    if "not authorized" in s or "insufficient privileges" in s:
        return "This box does not let MyTV change the network. Run the installer again."
    if "ip configuration could not be reserved" in s or "ip-config" in s:
        return "Connected, but the router gave no address. Restart the router and try again."
    if "timeout" in s or "timed out" in s:
        return "The network did not answer in time. Try again."
    return "Could not connect to this network. Check the password and try again."


def split(line: str) -> list[str]:
    r"""One line of `nmcli -t`: fields between colons, with \: and \\ inside a field."""
    return [re.sub(r"\\(.)", r"\1", f) for f in re.findall(r"(?:^|(?<=:))((?:\\.|[^:\\])*)(?=:|$)", line)]


def _rows(*args, timeout=15):
    return [split(l) for l in _nmcli("-t", *args, timeout=timeout).splitlines() if l]


def saved() -> dict[str, str]:
    """Wifi networks this box knows: {name of the network: id of the connection}."""
    out = {}
    for name, uuid, kind in _rows("-f", "NAME,UUID,TYPE", "connection", "show"):
        if kind == "802-11-wireless":
            ssid = _nmcli("-g", "802-11-wireless.ssid", "connection", "show", "uuid", uuid).rstrip("\n")
            out[re.sub(r"\\(.)", r"\1", ssid) or name] = uuid
    return out


def network() -> dict:
    out = {"wifi": False, "cable": False, "ssid": None, "address": None, "online": False}
    for dev, kind, state, conn in _rows("-f", "DEVICE,TYPE,STATE,CONNECTION", "device"):
        up = state.startswith("connected")
        if kind == "wifi":
            out["wifi"] = out["wifi"] or state != "unmanaged"
            if up:
                out["ssid"] = next((s for s, u in saved().items() if u in _nmcli("-g", "GENERAL.CON-UUID", "device", "show", dev)), conn)
        elif kind == "ethernet" and up and not dev.startswith(("veth", "docker")):
            out["cable"] = True
        if kind in ("wifi", "ethernet") and up and not out["address"]:
            out["address"] = _nmcli("-g", "IP4.ADDRESS", "device", "show", dev).split("/")[0].strip() or None
    out["online"] = _nmcli("-g", "CONNECTIVITY", "general", "status").strip() == "full"
    return out


def scan(fresh=True) -> list[dict]:
    """The networks nearby. With fresh=False only those seen before, which answers at once."""
    fields = ("-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan")
    if fresh:
        _nmcli("radio", "wifi", "on")
    rows = _rows(*fields, "yes" if fresh else "no", timeout=30)
    until = time.time() + (12 if fresh else 0)
    while len({r[1] for r in rows if r[1]}) < 3 and time.time() < until:
        time.sleep(2)  # some wifi cards report the first networks before they have looked everywhere
        rows = _rows(*fields, "no")
    known, found = saved(), {}
    for used, ssid, signal, security in rows:
        if not ssid:
            continue
        n = {"ssid": ssid, "signal": int(signal or 0), "on": used == "*", "locked": security not in ("", "--"),
             "work": "802.1X" in security, "uuid": known.get(ssid)}
        old = found.get(ssid)  # one network often has several access points
        if not old or n["on"] or (n["signal"] > old["signal"] and not old["on"]):
            found[ssid] = n
    away = [{"ssid": s, "signal": 0, "on": False, "locked": True, "work": False, "uuid": u} for s, u in known.items() if s not in found]
    return sorted(found.values(), key=lambda n: (not n["on"], -n["signal"])) + away


_joining = threading.Lock()


def join(ssid: str, password: str = "", hidden=False):
    if not ssid or len(ssid.encode()) > 32:
        raise BoxError("Enter the name of the network.")
    if password and not 8 <= len(password) <= 64:
        raise BoxError("A wifi password has at least 8 characters.")
    if not _joining.acquire(blocking=False):
        raise BoxError("Already connecting. Wait a moment.")
    try:
        before = saved()
        was = [r[0] for r in _rows("-f", "UUID,TYPE", "connection", "show", "--active") if r[1] == "802-11-wireless"]
        # nmcli writes a new password over the old one before it knows whether it works.
        old = _nmcli("-s", "-g", "802-11-wireless-security.psk", "connection", "show", "uuid", before[ssid]).rstrip("\n") if ssid in before and password else ""
        try:
            if ssid in before and not password:
                _nmcli("--wait", "40", "connection", "up", "uuid", before[ssid], timeout=50)
            else:
                args = ("--wait", "40", "device", "wifi", "connect", ssid, *(["password", password] if password else []), *(["hidden", "yes"] if hidden else []))
                try:
                    _nmcli(*args, timeout=50)
                except BoxError as e:
                    if e.args[0] != AWAY:
                        raise
                    scan()  # it may only have been overlooked
                    _nmcli(*args, timeout=50)
        except BoxError:
            for name, uuid in saved().items():  # don't keep a network with a wrong password
                if uuid not in before.values():
                    _quiet("connection", "delete", "uuid", uuid)
            if old:
                _quiet("connection", "modify", "uuid", before[ssid], "802-11-wireless-security.psk", re.sub(r"\\(.)", r"\1", old))
            if was:
                _quiet("--wait", "0", "connection", "up", "uuid", was[0])
            raise
    finally:
        _joining.release()


def _quiet(*args):
    try:
        _nmcli(*args)
    except BoxError:
        pass


def forget(uuid: str):
    if uuid not in saved().values():
        raise BoxError("This network is already forgotten.")
    _nmcli("connection", "delete", "uuid", uuid)


# ---- is everything still alive? -------------------------------------------

_screen = time.monotonic()


def screen_alive():
    global _screen
    _screen = time.monotonic()


def screen_age() -> int:
    """Seconds since the TV screen last said something. box/screen.sh restarts the browser when it stays silent."""
    return int(time.monotonic() - _screen)


def _notify(text: str):
    addr = os.environ.get("NOTIFY_SOCKET")
    if addr:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect("\0" + addr[1:] if addr.startswith("@") else addr)
            s.sendall(text.encode())


async def heartbeat():
    """Tells systemd that the server works. When this stops, systemd restarts it."""
    try:
        _notify("READY=1")
        while True:
            _notify("WATCHDOG=1")
            await asyncio.sleep(10)
    except OSError:
        pass
