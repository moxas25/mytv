"""USB drives and NAS (network) drives that hold films and shows.

USB: Windows gives a drive a letter by itself; on a TV box box/storage.py opens it in /srv/usb.
NAS: Windows connects to \\\\nas\\share itself. On a TV box only root may do that, so this writes down
what to connect to and starts mytv-nas@<id>.service, which runs box/storage.py.
"""
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from . import address, box, db, scanner

log = logging.getLogger("mytv")
WIN = sys.platform == "win32"
USB, NAS = Path("/srv/usb"), Path("/srv/nas")
SAID = Path("/run/mytv-storage")  # what box/storage.py says went wrong


class StorageError(Exception):
    pass


def can_nas() -> bool:
    return WIN or box.ON


# ---- is it there? ---------------------------------------------------------

_asking: dict[str, threading.Thread] = {}


def there(path: str, wait=3.0) -> bool:
    """os.path.isdir, for places that may not answer: a NAS that is off can take a minute."""
    t = _asking.get(path)
    if t and t.is_alive():
        return False
    out = []
    t = _asking[path] = threading.Thread(target=lambda: out.append(os.path.isdir(path)), daemon=True)
    t.start()
    t.join(wait)
    return bool(out and out[0])


# ---- Windows --------------------------------------------------------------

def _win_connect(remote: str, user: str, password: str):
    import ctypes
    from ctypes import wintypes as w

    class Resource(ctypes.Structure):
        _fields_ = [("scope", w.DWORD), ("type", w.DWORD), ("display", w.DWORD), ("usage", w.DWORD),
                    ("local", w.LPWSTR), ("remote", w.LPWSTR), ("comment", w.LPWSTR), ("provider", w.LPWSTR)]

    connect = ctypes.WinDLL("mpr").WNetAddConnection2W
    connect.argtypes, connect.restype = [ctypes.POINTER(Resource), w.LPCWSTR, w.LPCWSTR, w.DWORD], w.DWORD
    r = Resource(type=0 if remote.upper().endswith("IPC$") else 1, remote=remote)
    code = connect(ctypes.byref(r), password if user else None, user or None, 4)  # 4: only until you sign out of Windows
    if code in (0, 85, 1219):  # 1219: Windows already has a connection to this NAS under another name
        return
    raise StorageError({
        5: "The NAS does not let this user in.", 86: "The user name or password is not right.", 1326: "The user name or password is not right.",
        1327: "The NAS wants a user with a password.", 1331: "This user is switched off on the NAS.", 1909: "This user is locked on the NAS. Wait a while and try again.",
        1272: "Windows does not allow a NAS without a password. Enter a user name and password.",
        67: "There is no shared folder with this name.", 53: NO_ANSWER, 1203: NO_ANSWER, 1231: NO_ANSWER, 51: NO_ANSWER, 121: NO_ANSWER, 59: NO_ANSWER,
    }.get(code, f"Windows could not connect to this NAS (error {code})."))


def _win_shares(host: str) -> list[str]:
    import ctypes
    from ctypes import wintypes as w

    class Share(ctypes.Structure):
        _fields_ = [("name", w.LPWSTR), ("type", w.DWORD), ("remark", w.LPWSTR)]

    api = ctypes.WinDLL("netapi32")
    api.NetShareEnum.argtypes = [w.LPWSTR, w.DWORD, ctypes.POINTER(ctypes.c_void_p), w.DWORD, ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD), ctypes.c_void_p]
    api.NetShareEnum.restype = w.DWORD
    api.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    buf, n, total = ctypes.c_void_p(), w.DWORD(), w.DWORD()
    if api.NetShareEnum("\\\\" + host, 1, ctypes.byref(buf), 0xFFFFFFFF, ctypes.byref(n), ctypes.byref(total), None):
        return []
    try:
        rows = ctypes.cast(buf, ctypes.POINTER(Share))
        return [rows[i].name for i in range(n.value) if rows[i].type == 0]  # 0: a folder, not a printer or a hidden share
    finally:
        api.NetApiBufferFree(buf)


def _win_label(root: str) -> str:
    import ctypes
    name = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), name, 261, None, None, None, None, 0)
    return name.value if ok else ""


# ---- drives ---------------------------------------------------------------

def _space(path) -> dict:
    try:
        u = shutil.disk_usage(path)
        return {"size": u.total, "free": u.free}
    except OSError:
        return {"size": 0, "free": 0}


def drives() -> list[dict]:
    """Drives that are plugged in, without the one the computer itself runs from."""
    try:
        return _drives()
    except Exception:  # a drive pulled out at the wrong moment must not break the folder picker
        log.exception("Listing drives")
        return []


def _drives() -> list[dict]:
    out = []
    if address.CONTAINER:
        return out  # what is connected is decided outside, with volumes
    if WIN:
        import ctypes
        kind = ctypes.windll.kernel32.GetDriveTypeW
        home = os.environ.get("SystemDrive", "C:").upper()
        for p in psutil.disk_partitions():  # leaves out network drives and empty card readers
            root = p.mountpoint
            if root[:2].upper() == home or kind(ctypes.c_wchar_p(root)) not in (2, 3):
                continue
            out.append({"path": root, "name": f"{_win_label(root) or 'Drive'} ({root[:2]})", **_space(root)})
    elif box.ON:
        for p in sorted(USB.iterdir() if USB.is_dir() else [], key=lambda p: p.name.lower()):
            if os.path.ismount(p):
                out.append({"path": str(p), "name": p.name, **_space(p)})
    else:
        for p in psutil.disk_partitions():
            if p.mountpoint.startswith(("/media/", "/run/media/", "/mnt/", "/Volumes/")):
                out.append({"path": p.mountpoint, "name": Path(p.mountpoint).name, **_space(p.mountpoint)})
    return out


# ---- NAS ------------------------------------------------------------------

NO_ANSWER = "This NAS does not answer. Check the address, and that the NAS is on."
VAGUE = "Could not connect to this NAS."
state: dict[int, str | None] = {}  # id -> what is wrong; None when it is connected
_lock = threading.RLock()


def parse_host(text: str) -> tuple[str, str]:
    r"""'\\nas\Films', 'smb://nas/Films', 'nas' -> ('nas', 'Films' or '')"""
    s = re.sub(r"^(smb|cifs|file|https?):", "", text.strip().strip('"'), flags=re.I).replace("\\", "/").strip("/")
    s = s.rsplit("@", 1)[-1] if "@" in s.split("/")[0] else s
    host, _, share = s.partition("/")
    host = re.sub(r":\d+$", "", host)
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,251}[A-Za-z0-9])?", host):
        raise StorageError("Enter the address of the NAS, for example 192.168.1.20.")
    return host, share.split("/")[0]


def _check(user: str, password: str, share: str = "x"):
    if any(ord(c) < 32 for c in user + password + share):
        raise StorageError("The user name or password has a character that can't be used.")
    if not share.strip() or re.search(r'[/\\:*?"<>|]', share) or share in (".", ".."):
        raise StorageError("This is not the name of a shared folder.")


def path_of(n: dict) -> str:
    return f"\\\\{n['host']}\\{n['share']}" if WIN else str(NAS / n["folder"])


def _reach(host: str) -> str:
    """The address to use. Many a NAS is only known as name.local."""
    for name in (host, host + ".local") if "." not in host else (host,):
        try:
            for *_, addr in socket.getaddrinfo(name, 445, socket.AF_INET, socket.SOCK_STREAM):
                with socket.create_connection(addr, timeout=4):
                    return name
        except OSError:
            continue
    raise StorageError(NO_ANSWER)


def shares(address: str, user: str, password: str) -> dict:
    """Signs in to a NAS and tells which shared folders it has."""
    if not can_nas():
        raise StorageError("On this computer, connect the NAS in the system itself. Then choose the folder with Add a folder.")
    host, share = parse_host(address)
    _check(user, password)
    host = _reach(host)
    if WIN:
        _win_connect(f"\\\\{host}\\IPC$", user, password)
        found = _win_shares(host)
    else:
        env = {**os.environ, "LC_ALL": "C.UTF-8", "PASSWD": password}  # not as an argument: everyone can read those
        try:
            r = subprocess.run(["smbclient", "-g", "-L", f"//{host}", *(["-U", user] if user else ["-N"]), "-t", "10"],
                               capture_output=True, text=True, errors="replace", timeout=40, stdin=subprocess.DEVNULL, env=env)
        except FileNotFoundError:
            raise StorageError("NAS support is missing. Run the installer again.") from None
        except subprocess.TimeoutExpired:
            raise StorageError(NO_ANSWER) from None
        found = [l.split("|")[1] for l in r.stdout.splitlines() if l.startswith("Disk|") and l.count("|") >= 2]
        if r.returncode and not found:
            raise StorageError(explain(r.stdout + r.stderr))
    return {"host": host, "share": share, "shares": sorted((s for s in found if not s.endswith("$")), key=str.lower)}


def explain(text: str) -> str:
    s = text.upper()
    if any(x in s for x in ("LOGON_FAILURE", "WRONG_PASSWORD", "ERROR(13)", "PERMISSION DENIED", "ACCESS_DENIED", "ACCOUNT_RESTRICTION")):
        return "The NAS does not let this user in. Check the user name, the password and the rights on this folder."
    if "LOCKED_OUT" in s:
        return "This user is locked on the NAS. Wait a while and try again."
    if any(x in s for x in ("BAD_NETWORK_NAME", "ERROR(2)", "NO SUCH FILE")):
        return "There is no shared folder with this name."
    if any(x in s for x in ("PROTOCOL", "ERROR(95)", "NOT SUPPORTED")):
        return "This NAS only speaks an old, unsafe version (SMB 1). Turn on SMB 2 or 3 in the settings of the NAS."
    if any(x in s for x in ("UNREACHABLE", "TIMEOUT", "TIMED OUT", "REFUSED", "NO ROUTE", "ERROR(11", "HOST IS DOWN", "COULD NOT RESOLVE")):
        return NO_ANSWER
    return VAGUE


def _unit(verb: str, nid: int) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--no-ask-password", verb, f"mytv-nas@{int(nid)}.service"], capture_output=True, text=True, timeout=90)


def connect(n: dict):
    """Connects and leaves the result in `state`."""
    with _lock:
        if not db.val("SELECT 1 FROM nas WHERE id=?", n["id"]):
            return  # removed in the meantime
        try:
            if WIN:
                if not there(path_of(n), 8):
                    _win_connect(path_of(n), n["username"], n["password"])
                    if not there(path_of(n), 15):
                        raise StorageError("The NAS does not let this user in this folder.")
            elif not there(path_of(n), 8) or not os.path.ismount(path_of(n)):
                conf = db.DATA / "nas"
                conf.mkdir(mode=0o700, exist_ok=True)
                f = conf / f"{n['id']}.json"
                f.unlink(missing_ok=True)
                with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
                    json.dump({k: n[k] for k in ("host", "share", "folder", "username", "password")}, out)
                r = _unit("restart", n["id"])
                if r.returncode:
                    said = SAID / f"nas-{n['id']}"
                    if "authoriz" in r.stderr.lower() or "authentic" in r.stderr.lower() or "not found" in r.stderr.lower():
                        raise StorageError("NAS support is missing. Run the installer again.")
                    problem = explain(said.read_text("utf-8", "replace") if said.exists() else "")
                    if problem == VAGUE:
                        _reach(n["host"])  # says so when the NAS is off
                    raise StorageError(problem)
            state[n["id"]] = None
        except StorageError as e:
            state[n["id"]] = str(e)
        except (OSError, subprocess.TimeoutExpired):
            state[n["id"]] = NO_ANSWER


def add(host: str, share: str, user: str, password: str) -> dict:
    if not can_nas():
        raise StorageError("This computer can't do this.")
    host, _ = parse_host(host)
    share = share.strip()
    _check(user, password, share)
    if db.one("SELECT 1 x FROM nas WHERE host=? COLLATE NOCASE AND share=? COLLATE NOCASE", host, share):
        raise StorageError("This folder is already connected.")
    folder = base = re.sub(r"[^\w .()&+-]", "_", share).strip(" .")[:60] or "NAS"
    i = 2
    while db.val("SELECT 1 FROM nas WHERE folder=? COLLATE NOCASE", folder):
        folder, i = f"{base} {i}", i + 1
    nid = db.run("INSERT INTO nas(host,share,folder,username,password) VALUES(?,?,?,?,?)", host, share, folder, user, password).lastrowid
    n = db.one("SELECT * FROM nas WHERE id=?", nid)
    connect(n)
    if state[nid]:
        problem = state.pop(nid)
        _forget(n)
        raise StorageError(problem)
    return {"id": nid, "path": path_of(n)}


def _forget(n: dict):
    db.run("DELETE FROM nas WHERE id=?", n["id"])
    if not WIN and box.ON:
        try:
            _unit("stop", n["id"])
        except (OSError, subprocess.TimeoutExpired):
            log.warning("NAS %s could not be disconnected", n["id"])
        (db.DATA / "nas" / f"{n['id']}.json").unlink(missing_ok=True)


def remove(nid: int):
    n = db.one("SELECT * FROM nas WHERE id=?", nid)
    if not n:
        return
    with _lock:
        for lib in inside(path_of(n)):
            db.run("DELETE FROM libraries WHERE id=?", lib["id"])
        state.pop(nid, None)
        _forget(n)


def inside(path: str) -> list[dict]:
    """The libraries on this drive."""
    p = Path(path)
    return [l for l in db.all("SELECT id,name,path FROM libraries WHERE kind IN ('movies','shows')") if Path(l["path"]) == p or p in Path(l["path"]).parents]


def nas() -> list[dict]:
    out = []
    for n in db.all("SELECT * FROM nas ORDER BY id"):
        path = path_of(n)
        ok = n["id"] in state and state[n["id"]] is None
        out.append({"id": n["id"], "name": n["share"], "host": n["host"], "path": path, "connected": ok,
                    "problem": state.get(n["id"], "Connecting"), "used": len(inside(path))})
    return out


def listing() -> dict:
    return {"drives": [{**d, "used": len(inside(d["path"]))} for d in drives()], "nas": nas(), "can_nas": can_nas(), "container": address.CONTAINER}


# ---- watching -------------------------------------------------------------

online: dict[str, bool] = {}  # folder of a library -> can it be opened


def _look() -> bool:
    """Notices drives that come and go. True when a library is back."""
    global online
    back = False
    now = {}
    for path in {l["path"] for l in db.all("SELECT path FROM libraries WHERE kind IN ('movies','shows')")}:
        now[path] = there(path)
        back = back or (now[path] and online.get(path) is False)
    online = now
    return back


def _watch():
    tried = 0.0
    while True:
        try:
            if can_nas() and time.time() - tried > 30:
                tried = time.time()
                for n in db.all("SELECT * FROM nas"):
                    if state.get(n["id"], "") is not None or not there(path_of(n), 8) or (not WIN and not os.path.ismount(path_of(n))):
                        connect(n)
            if _look():
                log.info("A drive is back, looking for new files")
                scanner.scan_soon()
        except Exception:
            log.exception("Watching drives")
        time.sleep(4)


def start():
    threading.Thread(target=_watch, daemon=True).start()
