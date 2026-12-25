"""Finds films and episodes in folders and works out what they are from their names."""
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from . import db, ff, metadata

log = logging.getLogger("mytv")

VIDEO = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm", ".ts", ".m2ts", ".wmv", ".mpg", ".mpeg", ".flv", ".ogv", ".3gp"}
SKIP_DIRS = {"extras", "featurettes", "behind the scenes", "deleted scenes", "trailers", "samples", "sample",
             "subs", "subtitles", "$recycle.bin", "system volume information", "@eadir", "#recycle", "@recycle", "#snapshot", "@recently-snapshot", "recycler", "found.000", "lost+found"}
TAGS = re.compile(
    r"\b(2160p|1080[pi]|720p|576p|480p|4k|uhd|hdr10?|dv|blu ?ray|bdrip|brrip|web ?-?dl|web ?-?rip|web|hdtv|dvd ?rip|"
    r"dvd|remux|x26[45]|h ?26[45]|hevc|avc|xvid|divx|aac\d?|ac3|e ?ac3|dts|truehd|atmos|proper|repack|extended|unrated|"
    r"remastered|multi|10bit|nlsubs?|internal|amzn|nf|dsnp)\b", re.I)
SE = re.compile(r"(?<![a-z0-9])s(\d{1,2})[ ._-]*e(\d{1,3})(?:[ ._-]*e?\d{1,3}(?![\dp]))?(?!\d)", re.I)
XE = re.compile(r"(?<!\d)(\d{1,2})x(\d{2,3})(?!\d)")
SEASON_DIR = re.compile(r"^(?:season|seizoen|saison|staffel|series|s)[ ._-]*(\d{1,2})$", re.I)
SPECIALS = re.compile(r"^(specials?|season 0+)$", re.I)
YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d|p)")


def _clean(s: str) -> str:
    s = re.sub(r"[\[{].*?[\]}]", " ", s)
    s = re.sub(r"[._]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -()")


def parse_title(name: str) -> tuple[str, int | None]:
    """'The.Matrix.1999.1080p.BluRay' -> ('The Matrix', 1999)"""
    s = _clean(name)
    year, cut = None, len(s)
    for m in YEAR.finditer(s):
        if m.start() > 0:  # a year at the very start is the title: "1917 2019"
            year, cut = int(m[1]), m.start()
    t = TAGS.search(s)
    if t and 0 < t.start() < cut:
        cut = t.start()
    title = s[:cut].strip(" -()") or s
    return title, year


def parse_episode(rel: Path) -> dict | None:
    """Show name, season and episode from a path relative to the library folder."""
    stem = rel.stem
    folders = list(rel.parts[:-1])
    season_from_dir = None
    if folders:
        m = SEASON_DIR.match(folders[-1].strip())
        if m:
            season_from_dir = int(m[1])
        elif SPECIALS.match(folders[-1].strip()):
            season_from_dir = 0
    m = SE.search(stem) or XE.search(stem)
    if m:
        season, ep = int(m[1]), int(m[2])
        before, after = stem[:m.start()], stem[m.end():]
    else:
        m = re.search(r"(?:^|[ ._-])(?:e|ep|episode|aflevering|afl)[ ._-]*(\d{1,3})(?!\d)", stem, re.I) \
            or (re.search(r"^\s*(\d{1,3})(?![\dp])", stem) if season_from_dir is not None else None) \
            or (re.search(r" - (\d{1,3})(?![\dp])", stem))
        if not m:
            return None
        season, ep = season_from_dir if season_from_dir is not None else 1, int(m[1])
        before, after = stem[:m.start()], stem[m.end():]
    show_dirs = [f for f in folders if not SEASON_DIR.match(f.strip()) and not SPECIALS.match(f.strip())]
    show, year = parse_title(show_dirs[0]) if show_dirs else parse_title(before)
    if not show:
        return None
    after = _clean(after)
    t = TAGS.search(after)
    title = (after[:t.start()] if t else after).strip(" -()")
    return {"show": show, "year": year, "season": season, "episode": ep, "title": title}


# ---- scan -----------------------------------------------------------------

_lock = threading.Lock()
state = {"scanning": False, "text": "", "done": 0, "total": 0}


def _walk(root: str, trouble=None):
    for folder, dirs, files in os.walk(root, onerror=trouble):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("."))
        for f in sorted(files):
            p = Path(folder) / f
            if p.suffix.lower() in VIDEO and not f.startswith(".") and not re.search(r"\bsample\b", p.stem, re.I):
                yield p


def _local_image(folder: Path, stem: str | None, kind: str) -> str | None:
    names = {"poster": ["poster", "folder", "cover"], "backdrop": ["fanart", "backdrop", "background"]}[kind]
    if stem:
        names = [f"{stem}-{n}" for n in names] + ([stem] if kind == "poster" else []) + names
    for n in names:
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            p = folder / (n + ext)
            if p.is_file():
                return str(p)
    return None


def show_id(lib, rel: Path, info: dict) -> int:
    row = db.one("SELECT id FROM items WHERE library_id=? AND kind='show' AND path=?", lib["id"],
                 f"show:{lib['id']}:{info['show'].lower()}")
    if row:
        return row["id"]
    folder = Path(lib["path"]) / rel.parts[0] if len(rel.parts) > 1 else None
    poster = _local_image(folder, None, "poster") if folder else None
    backdrop = _local_image(folder, None, "backdrop") if folder else None
    return db.run("INSERT INTO items(library_id,kind,title,year,path,poster,backdrop,added) VALUES(?,?,?,?,?,?,?,?)",
                  lib["id"], "show", info["show"], info["year"], f"show:{lib['id']}:{info['show'].lower()}",
                  poster, backdrop, int(time.time())).lastrowid


def _scan_library(lib):
    root = lib["path"]
    if not os.path.isdir(root):
        log.warning("Folder of library %s is not available, skipping", lib["name"])
        return
    # A drive can be pulled out and a NAS can go to sleep while we read. What we then can't see is not gone.
    trouble = []
    files = list(_walk(root, trouble.append))
    known = {r["path"]: r for r in db.all("SELECT id,path,size,mtime FROM items WHERE library_id=? AND kind!='show'", lib["id"])}
    if not files and known and not os.listdir(root):
        return  # looks like an unplugged drive; keep the library and everyone's progress
    state.update(text=f"Reading {lib['name']}", done=0, total=len(files))
    for i, p in enumerate(files):
        state["done"] = i + 1
        if i % 25 == 0 and not db.val("SELECT 1 FROM libraries WHERE id=?", lib["id"]):
            return  # removed while we were reading it
        path = str(p)
        old = known.pop(path, None)
        try:
            st = p.stat()
        except OSError:
            continue
        if old and old["size"] == st.st_size and abs((old["mtime"] or 0) - st.st_mtime) < 2:
            continue
        if not old and db.val("SELECT 1 FROM items WHERE path=?", path):
            continue  # just moved here
        probe = ff.probe_file(path)
        if not probe:
            log.info("Not a readable video: %s", path)
            if old and os.path.exists(path):
                db.run("DELETE FROM items WHERE id=?", old["id"])
            continue
        if old:
            db.run("UPDATE items SET size=?,mtime=?,duration=?,probe=?,thumb=NULL WHERE id=?", st.st_size, st.st_mtime,
                   probe["duration"], json.dumps(probe), old["id"])
            continue
        rel = p.relative_to(root)
        base = (path, st.st_size, st.st_mtime, probe["duration"], json.dumps(probe), int(time.time()))
        if lib["kind"] == "shows":
            info = parse_episode(rel)
            if not info:
                log.info("No season or episode number in: %s", path)
                continue
            db.run("INSERT INTO items(library_id,kind,parent_id,title,season,episode,path,size,mtime,duration,probe,added)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", lib["id"], "episode", show_id(lib, rel, info),
                   info["title"] or f"Episode {info['episode']}", info["season"], info["episode"], *base)
        else:
            title, year = parse_title(p.stem)
            if not year and len(rel.parts) > 1:
                t2, y2 = parse_title(p.parent.name)
                if y2:
                    title, year = t2, y2
            own_folder = len(rel.parts) > 1
            poster = _local_image(p.parent, p.stem, "poster") if own_folder else None
            backdrop = _local_image(p.parent, p.stem, "backdrop") if own_folder else None
            db.run("INSERT INTO items(library_id,kind,title,year,poster,backdrop,path,size,mtime,duration,probe,added)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", lib["id"], "movie", title, year, poster, backdrop, *base)
    if trouble or not os.path.isdir(root) or (known and not os.listdir(root)):
        log.warning("Not all of %s could be read, so nothing is removed", lib["name"])
        return
    for gone in known.values():
        db.run("DELETE FROM items WHERE id=?", gone["id"])
    db.run("DELETE FROM items WHERE kind='show' AND library_id=? AND id NOT IN "
           "(SELECT parent_id FROM items WHERE parent_id IS NOT NULL)", lib["id"])


def _thumbs():
    rows = db.all("SELECT id,path,duration FROM items WHERE kind!='show' AND thumb IS NULL")
    for i, r in enumerate(rows):
        state.update(text="Making previews", done=i + 1, total=len(rows))
        out = db.IMAGES / f"thumb-{r['id']}.jpg"
        if not os.path.exists(r["path"]):
            continue  # on a drive that isn't connected now; next time
        ok = False
        try:
            ok = ff.frame(r["path"], (r["duration"] or 0) * 0.2, str(out))
        except Exception as e:
            log.info("No preview for %s: %s", r["path"], e)
        db.run("UPDATE items SET thumb=? WHERE id=?", str(out) if ok else "", r["id"])


_again = threading.Event()


def scan():
    """Scan every library, in this thread. If a scan is going, that one starts over when it is done."""
    if not _lock.acquire(blocking=False):
        _again.set()
        return
    try:
        while True:
            _again.clear()
            state.update(scanning=True, text="Starting")
            for lib in db.all("SELECT * FROM libraries WHERE kind IN ('movies','shows')"):
                _scan_library(lib)
            _thumbs()
            metadata.fill(state)
            if not _again.is_set():
                break
    except Exception:
        log.exception("Scan failed")
    finally:
        state.update(scanning=False, text="", done=0, total=0)
        _lock.release()


def scan_soon():
    threading.Thread(target=scan, daemon=True).start()


# ---- subtitles ------------------------------------------------------------

LANGS = {"en": "English", "eng": "English", "nl": "Dutch", "nld": "Dutch", "dut": "Dutch", "fr": "French", "fre": "French",
         "fra": "French", "de": "German", "ger": "German", "deu": "German", "es": "Spanish", "spa": "Spanish",
         "it": "Italian", "ita": "Italian", "ar": "Arabic", "ara": "Arabic", "tr": "Turkish", "tur": "Turkish",
         "ru": "Russian", "rus": "Russian", "zh": "Chinese", "chi": "Chinese", "zho": "Chinese", "ja": "Japanese",
         "jpn": "Japanese", "pt": "Portuguese", "por": "Portuguese", "pl": "Polish", "pol": "Polish", "ko": "Korean",
         "kor": "Korean", "hi": "Hindi", "hin": "Hindi"}


def subtitles(item: dict) -> list[dict]:
    """Text subtitles: files next to the video first, then tracks inside it, then downloaded ones."""
    from . import opensubs
    p = Path(item["path"])
    out = []
    try:
        siblings = sorted(os.listdir(p.parent))
    except OSError:
        siblings = []
    for name in siblings:
        f = Path(name)
        if f.suffix.lower() in (".srt", ".vtt", ".ass", ".ssa") and f.stem.lower().startswith(p.stem.lower()):
            extra = f.stem[len(p.stem):]
            if extra and extra[0] not in " ._-":
                continue
            parts = [x for x in re.split(r"[ ._-]+", extra) if x]
            lang = next((LANGS[x.lower()] for x in parts if x.lower() in LANGS), "")
            label = lang or " ".join(parts) or "Subtitles"
            if any(x.lower() == "forced" for x in parts):
                label += " (forced)"
            out.append({"label": label, "lang": lang, "file": str(p.parent / name)})
    for s in json.loads(item["probe"] or "{}").get("subs", []):
        if s["text"]:
            label = LANGS.get(s["lang"], s["lang"]) or "Subtitles"
            if s["title"] and s["title"].lower() != label.lower():
                label += f", {s['title']}"
            out.append({"label": label, "lang": LANGS.get(s["lang"], s["lang"]), "stream": s["index"]})
    for s in db.all("SELECT id,lang,file FROM found_subs WHERE item_id=? ORDER BY id", item["id"]):  # last, so the others keep their number
        if (db.FOUND / s["file"]).is_file():
            lang = LANGS.get(s["lang"].split("-")[0]) or opensubs.LANGS.get(s["lang"], s["lang"])
            n = 1 + sum(o.get("found") is not None and o["lang"] == lang for o in out)
            out.append({"label": f"{lang}, downloaded{f' ({n})' if n > 1 else ''}", "lang": lang, "file": str(db.FOUND / s["file"]), "found": s["id"]})
    return out


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


_TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def _shift(vtt: str, offset: float) -> str:
    """Move every cue `offset` seconds earlier and drop the ones that are over."""
    def sec(m):
        return int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4].ljust(3, "0")) / 1000

    def fmt(t):
        ms = round(max(t, 0) * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"

    out = ["WEBVTT", ""]
    for block in re.split(r"\n\s*\n", vtt.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip("\n").split("\n")
        i = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if i is None:
            continue
        times = list(_TIME.finditer(lines[i]))
        if len(times) < 2:
            continue
        a, b = sec(times[0]) - offset, sec(times[1]) - offset
        if b <= 0:
            continue
        text = [re.sub(r"\{\\[^}]*\}", "", l) for l in lines[i + 1:]]
        out += [f"{fmt(a)} --> {fmt(b)}", *text, ""]
    return "\n".join(out)


_sub_lock = threading.Lock()


def subtitle_vtt(item: dict, n: int, offset: float) -> str | None:
    subs = subtitles(item)
    if not 0 <= n < len(subs):
        return None
    s = subs[n]
    if "file" in s and s["file"].lower().endswith((".srt", ".vtt")):
        return _shift(_decode(Path(s["file"]).read_bytes()), offset)
    if "file" in s:
        source, pick = s["file"], ["-map", "0:s:0"]
        cache = db.SUBS / f"{item['id']}-f{n}-{int(os.path.getmtime(source))}.vtt"
    else:
        source, pick = item["path"], ["-map", f"0:{s['stream']}"]
        cache = db.SUBS / f"{item['id']}-{s['stream']}-{int(item['mtime'])}.vtt"
    with _sub_lock:
        if not cache.exists():
            tmp = cache.with_suffix(".tmp")
            r = ff.run(["-loglevel", "error", "-y", "-i", source, *pick, "-c:s", "webvtt", "-f", "webvtt", str(tmp)], timeout=900)
            if r.returncode or not tmp.exists():
                return None
            tmp.replace(cache)
    return _shift(cache.read_text("utf-8", "replace"), offset)
