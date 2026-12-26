"""Sharing: files sent from a phone's browser that show up on the TV.

A signed-in screen asks for a link with a key and shows it as a QR code. Whoever opens that
link can send files for two hours, and nothing else: no account, no looking around.
Files arrive in pieces, so a hiccup in the wifi does not mean starting a long video again.
"""
import logging
import os
import re
import secrets
import shutil
import socket
import threading
import time
from pathlib import Path

import psutil

from . import db, ff, scanner

log = logging.getLogger("mytv")
DIR = db.DATA / "shared"
INCOMING = DIR / ".incoming"
PHOTO = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".heic", ".heif"}
AUDIO = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wav"}
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif", ".avif": "image/avif",
         ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac", ".wav": "audio/wav"}
PIECE = 4 * 1024 * 1024
KEY_LIFE = 2 * 3600
SPARE = 2 * 1024**3  # disk space that sharing never uses up


class ShareError(Exception):
    pass


def init():
    INCOMING.mkdir(parents=True, exist_ok=True)
    for f in INCOMING.iterdir():  # left over from before a restart
        f.unlink(missing_ok=True)
    if not db.val("SELECT 1 FROM libraries WHERE kind='shared'"):
        db.run("INSERT INTO libraries(name,kind,path) VALUES('Shared','shared',?)", str(DIR))


# ---- links ----------------------------------------------------------------

_keys: dict[str, tuple[int, float]] = {}  # key -> (who made it, until when)


def new_key(user_id: int) -> str:
    now = time.time()
    for k, (uid, until) in list(_keys.items()):
        if until < now:
            del _keys[k]
        elif uid == user_id and until - now > KEY_LIFE / 2:
            return k
    k = secrets.token_urlsafe(9)
    _keys[k] = (user_id, now + KEY_LIFE)
    return k


def key_owner(key: str) -> int | None:
    uid, until = _keys.get(key or "", (None, 0))
    return uid if until > time.time() else None


def addresses() -> list[str]:
    """This computer's addresses at home, the most likely one first."""
    first = None
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # sends nothing; only asks which network card would be used
        first = s.getsockname()[0]
    except OSError:
        pass
    finally:
        s.close()
    found = [first] if first else []
    try:
        up = {n for n, st in psutil.net_if_stats().items() if st.isup}
        for name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if name in up and a.family == socket.AF_INET and a.address not in found and not a.address.startswith(("127.", "169.254.")):
                    found.append(a.address)
    except (OSError, psutil.Error):
        pass
    return found


# ---- receiving ------------------------------------------------------------

def kind_of(name: str) -> str | None:
    ext = Path(name).suffix.lower()
    return "photo" if ext in PHOTO else "audio" if ext in AUDIO else "video" if ext in scanner.VIDEO else None


def safe_name(name: str) -> str:
    """A name that every system accepts, and that can't point outside the folder."""
    name = re.split(r"[\\/]", name)[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    stem = stem.strip(" .")[:120] or "file"
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)", stem.split(".")[0], re.I):
        stem = "_" + stem
    return stem + ext.lower()


def free_path(folder: Path, name: str) -> Path:
    p, n = folder / name, 2
    while p.exists():
        p = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return p


def _free_path(name: str) -> Path:
    return free_path(DIR, name)


_uploads: dict[str, dict] = {}
_lock = threading.RLock()


def begin(name: str, size: int, user_id: int) -> dict:
    if not kind_of(name):
        raise ShareError("Only photos, videos and music can be shared.")
    if size <= 0:
        raise ShareError("This file is empty.")
    with _lock:
        tidy()
        waiting = [u for u in _uploads.values() if not u["done"]]
        if len(waiting) >= 50:
            raise ShareError("Too many files are being sent at the same time. Wait a moment.")
        if shutil.disk_usage(DIR).free - sum(u["size"] - u["got"] for u in waiting) - size < SPARE:
            raise ShareError("There is not enough space left on the computer for this file.")
        uid = secrets.token_urlsafe(12)
        path = INCOMING / uid
        path.touch()
        _uploads[uid] = {"id": uid, "name": safe_name(name), "size": size, "got": 0, "done": False, "error": None,
                         "path": path, "user_id": user_id, "t": time.time(), "lock": threading.Lock()}
        return state(uid)


def state(uid: str) -> dict:
    u = _uploads.get(uid)
    if not u:
        raise ShareError("This file has to be sent again.")
    return {"id": uid, "got": u["got"], "size": u["size"], "done": u["done"], "error": u["error"], "piece": PIECE}


def receive(uid: str, offset: int, data: bytes) -> dict:
    state(uid)
    u = _uploads[uid]
    with u["lock"]:
        if u["done"] or offset != u["got"]:
            return state(uid)  # a piece that already came in; the phone goes on from `got`
        if u["got"] + len(data) > u["size"]:
            raise ShareError("This file changed while it was being sent. Send it again.")
        with open(u["path"], "ab") as f:
            f.write(data)
        u["got"] += len(data)
        u["t"] = time.time()
        if u["got"] == u["size"]:
            try:
                with _lock:
                    path = _free_path(u["name"])
                    os.replace(u["path"], path)
                    _register(path, u["user_id"])
            except ShareError as e:
                u["error"] = str(e)
            except Exception:
                log.exception("Could not add shared file %s", u["name"])
                u["error"] = "Something went wrong with this file."
            u["done"] = True
    return state(uid)


def cancel(uid: str):
    u = _uploads.pop(uid, None)
    if u:
        with u["lock"]:
            u["path"].unlink(missing_ok=True)


def tidy():
    for uid, u in list(_uploads.items()):
        if time.time() - u["t"] > 3600:
            cancel(uid)


# ---- the folder -----------------------------------------------------------

def _photo_thumb(path: Path, out: Path) -> bool:
    r = ff.run(["-loglevel", "error", "-y", "-i", str(path), "-frames:v", "1",
                "-vf", "scale='min(640,iw)':-2:flags=area,format=yuvj420p", "-q:v", "4", str(out)], timeout=60)
    return r.returncode == 0 and out.exists()


def _register(path: Path, user_id: int | None):
    """Add a file in the folder to the app. Deletes it and explains why when it can't be shown."""
    kind, item_id, thumb = kind_of(path.name), None, ""
    if path.suffix.lower() in (".heic", ".heif"):  # iPhone photos, which most browsers can't show
        jpg = _free_path(path.stem + ".jpg")
        r = ff.run(["-loglevel", "error", "-y", "-i", str(path), "-frames:v", "1", "-pix_fmt", "yuvj420p", "-q:v", "2", str(jpg)], timeout=60)
        path.unlink(missing_ok=True)
        if r.returncode or not jpg.exists():
            jpg.unlink(missing_ok=True)
            raise ShareError("This iPhone photo can't be converted. On the iPhone choose Settings, Camera, Formats, Most Compatible.")
        path = jpg
    st = path.stat()
    now = int(time.time())
    if kind == "video":
        probe = ff.probe_file(str(path))
        if not probe:
            path.unlink(missing_ok=True)
            raise ShareError("This video can't be read.")
        lib = db.val("SELECT id FROM libraries WHERE kind='shared'")
        db.run("DELETE FROM items WHERE path=? AND kind='shared' AND id NOT IN (SELECT item_id FROM shared WHERE item_id IS NOT NULL)", str(path))
        item_id = db.run("INSERT INTO items(library_id,kind,title,path,size,mtime,duration,probe,added) VALUES(?,?,?,?,?,?,?,?,?)", lib, "shared", path.stem,
                         str(path), st.st_size, st.st_mtime, probe["duration"], ff.dumps(probe), now).lastrowid
        out = db.IMAGES / f"thumb-{item_id}.jpg"
        thumb = str(out) if ff.frame(str(path), probe["duration"] * 0.2, str(out)) else ""
        db.run("UPDATE items SET thumb=? WHERE id=?", thumb, item_id)
    sid = db.run("INSERT INTO shared(name,kind,path,size,item_id,user_id,added) VALUES(?,?,?,?,?,?,?)",
                 path.stem, kind, str(path), st.st_size, item_id, user_id, now).lastrowid
    if kind == "photo":
        out = db.IMAGES / f"shared-{sid}.jpg"
        thumb = str(out) if _photo_thumb(path, out) else ""
    db.run("UPDATE shared SET thumb=? WHERE id=?", thumb, sid)


_skip: set[tuple] = set()
leaving: set[str] = set()  # files that are being moved to Films or Shows
_synced = 0.0


def sync(every=0):
    """Pick up files that someone put in the folder, or took out of it, on the computer itself."""
    global _synced
    if time.time() - _synced < every:
        return
    with _lock:
        _synced = time.time()
        known = {r["path"]: r for r in db.all("SELECT * FROM shared")}
        for e in os.scandir(DIR):
            if e.path in leaving or not e.is_file() or known.pop(e.path, None) or not kind_of(e.name) or e.name.startswith("."):
                continue
            st = e.stat()
            mark = (e.path, st.st_size, st.st_mtime)
            if mark in _skip or time.time() - st.st_mtime < 5:
                continue
            if kind_of(e.name) == "video" and not ff.probe_file(e.path):
                _skip.add(mark)  # damaged or still being copied; never delete what someone put here by hand
                continue
            if e.name.lower().endswith((".heic", ".heif")):
                _skip.add(mark)
                continue
            _register(Path(e.path), None)
        for gone in known.values():
            _forget(gone)


def _forget(row):
    db.run("DELETE FROM shared WHERE id=?", row["id"])
    if row["item_id"]:
        db.run("DELETE FROM items WHERE id=?", row["item_id"])
    if row["thumb"]:
        Path(row["thumb"]).unlink(missing_ok=True)


def listing(user: dict) -> dict:
    rows = db.all("SELECT s.id,s.name,s.kind,s.size,s.item_id,s.added,s.user_id,(s.thumb!='') thumb,u.name who,i.duration,COALESCE(p.position,0) position "
                  "FROM shared s LEFT JOIN users u ON u.id=s.user_id LEFT JOIN items i ON i.id=s.item_id "
                  "LEFT JOIN progress p ON p.item_id=s.item_id AND p.user_id=? ORDER BY s.added DESC, s.id DESC LIMIT 500", user["id"])
    for r in rows:
        r["mine"] = bool(user["is_admin"])  # may change it
        r.pop("user_id")
    return {"items": rows, "coming": [{"name": u["name"], "got": u["got"], "size": u["size"]} for u in _uploads.values() if not u["done"] and time.time() - u["t"] < 60]}


def remove(row):
    try:
        Path(row["path"]).unlink(missing_ok=True)
    except PermissionError:
        raise ShareError("This file is being played right now. Stop it first, then delete it.") from None
    with _lock:
        _forget(row)
