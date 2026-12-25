"""Posters and banners that someone chose. They stay apart from the ones from TMDB, and always go first."""
import base64
import binascii
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import db, ff

WHICH = {"poster": "own_poster", "backdrop": "own_backdrop"}
WIDEST = {"poster": 1000, "backdrop": 1920}
MOST = 30 * 1024 * 1024
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"  # many sites refuse anything else


class ArtError(Exception):
    """Something wrong with a picture, worded for the person using the app."""


def kind_of(data: bytes) -> str | None:
    """What it really is, whatever its name says. Only pictures may go to ffmpeg, which would also follow playlists."""
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis", b"heic", b"heix", b"mif1"):
        return ".avif"
    if data[:2] == b"BM":
        return ".bmp"
    return None


def fetch(url: str) -> bytes:
    url = url.strip()
    if url.startswith("data:image/"):  # what "copy image address" gives for small pictures
        try:
            return base64.b64decode(url.split(";base64,", 1)[1], validate=True)
        except (IndexError, binascii.Error):
            raise ArtError("This link can't be read. Save the picture and upload it instead.") from None
    if not url.lower().startswith(("http://", "https://")):
        raise ArtError("The link must start with http:// or https://")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}), timeout=20) as r:
            data = r.read(MOST + 1)
            page = "html" in (r.headers.get("Content-Type") or "")
    except urllib.error.HTTPError as e:
        raise ArtError("There is no picture at this link." if e.code in (404, 410) else f"This website does not give the picture to MyTV ({e.code}). Save the picture and upload it instead.") from None
    except (OSError, ValueError):
        raise ArtError("Can't reach this link. Check it for typing mistakes.") from None
    if page and not kind_of(data):
        raise ArtError("This is the link of a page, not of a picture. Right-click the picture there and choose Copy image address.")
    return data


def save(iid: int, which: str, data: bytes):
    if len(data) > MOST:
        raise ArtError("This picture is too big. The limit is 30 MB.")
    if not (ext := kind_of(data)):
        raise ArtError("This is not a picture that MyTV can use. Choose a JPG, PNG or WebP.")
    mark = secrets.token_hex(4)
    raw, out = db.IMAGES / f"in-{mark}{ext}", db.IMAGES / f"own-{which}-{iid}-{mark}.jpg"
    try:
        raw.write_bytes(data)
        r = ff.run(["-loglevel", "error", "-y", "-i", str(raw), "-frames:v", "1", "-vf", f"scale='min({WIDEST[which]},iw)':-2:flags=area,format=yuvj420p", "-q:v", "2", str(out)], timeout=60)
        if r.returncode or not out.exists():
            out.unlink(missing_ok=True)
            raise ArtError("This picture can't be opened. It may be damaged. Try a JPG or PNG.")
    finally:
        raw.unlink(missing_ok=True)
    _put(iid, which, str(out))


def remove(iid: int, which: str):
    _put(iid, which, None)


def _put(iid: int, which: str, path: str | None):
    col = WHICH[which]
    old = db.val(f"SELECT {col} FROM items WHERE id=?", iid)
    db.run(f"UPDATE items SET {col}=?,pv=? WHERE id=?", path, int(time.time() * 1000), iid)
    if old:
        Path(old).unlink(missing_ok=True)
    for f in db.IMAGES.glob(f"small-{iid}-*"):
        f.unlink(missing_ok=True)


def source(it: dict, which: str) -> str:
    """Where the picture comes from that people see now."""
    if it[WHICH[which]]:
        return "own"
    if not it[which]:
        return "video"
    return "tmdb" if Path(it[which]).parent == db.IMAGES else "folder"
