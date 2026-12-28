"""Finds films and episodes in folders and works out what they are from their names."""
import json
import logging
import os
import re
import threading
import time
from collections import Counter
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
PACK = re.compile(r"^(.*?\w.*?)[ ._(-]+(?:s|season|seizoen|saison|staffel)[ ._-]?(\d{1,2})(?![\de])", re.I)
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


def _same(s: str) -> str:
    """For comparing names: only the words."""
    return " ".join(re.findall(r"\w+", _clean(s).lower()))


def _name(folder: str) -> str:
    return _same(parse_title(folder)[0])


def _season_of(folder: str) -> int | None:
    m = SEASON_DIR.match(folder.strip())
    return int(m[1]) if m else 0 if SPECIALS.match(folder.strip()) else None


def _find_show(folders: list[str], before: str) -> tuple[int, str | None, int | None]:
    """Which of the folders is the show? The ones above it are categories: Animated/Anime/Naruto/Season 1.
    Gives how many folders lead to the show and include it, its name when that is not the name of the folder, and the season."""
    end, name, season = len(folders), None, None
    while end and (SE.search(folders[end - 1]) or XE.search(folders[end - 1])):
        end -= 1  # a folder for just this episode
    for i in range(end - 1, -1, -1):
        season = _season_of(folders[i])
        if season is not None:
            end = i
            break
        if m := PACK.match(folders[i]):  # "Naruto Season 2", in a folder Naruto or in a category
            season = int(m[2])
            if i and _name(folders[i - 1]) == _name(m[1]):
                end = i
            else:
                end, name = i + 1, m[1]
            break
    if name or not end:
        return end, name, season
    text = f" {_same(before)} "
    for i in range(end, 0, -1):  # the deepest folder whose name is in the name of the file, so Show/Some arc/Show - 01 is right too
        if (n := _name(folders[i - 1])) and f" {n} " in text:
            return i, None, season
    return end, None, season


def _episode_name(stem: str, title: str) -> str:
    """Names of downloads often end in words that say nothing, sometimes cut off: "Episode 3 English Dubb"."""
    title = re.sub(r"(?:^|\s+)(?:english|eng)\s+(?:dub|sub)\w*$", "", title, flags=re.I)
    if stem.lower().startswith("watch "):
        title = re.sub(r"(?:^|\s+)english(?:\s+d\w{0,5})?$", "", title, flags=re.I)
        title = re.sub(r"(?:^|\s+)onl(?:i|in|ine)?(?:\s.*)?$", "", title, flags=re.I)
    return title.strip(" -()")


def parse_episode(rel: Path) -> dict | None:
    """Show name, season and episode from a path relative to the library folder. `dir` is the folder of the show, `place` the categories
    it is in, and `loose` says that the file is right in `dir`, without a season folder."""
    stem = rel.stem
    folders = list(rel.parts[:-1])
    m = SE.search(stem) or XE.search(stem)
    if m:
        numbers = int(m[1]), int(m[2])
        before, after = stem[:m.start()], stem[m.end():]
        n, name, _ = _find_show(folders, before)
    else:
        in_season = any(_season_of(f) is not None or PACK.match(f) for f in folders)
        m = re.search(r"(?:^|[ ._-])(?:e|ep|episode|aflevering|afl)[ ._-]*(\d{1,3})(?!\d)", stem, re.I) \
            or (re.search(r"^\s*(\d{1,3})(?![\dp])", stem) if in_season else None) \
            or (re.search(r" - (\d{1,3})(?![\dp])", stem))
        if not m:
            return None
        before, after = stem[:m.start()], stem[m.end():]
        n, name, season = _find_show(folders, before)
        if s := re.search(r"(?:^|[ ._-])(?:season|seizoen|saison|staffel)[ ._-]*(\d{1,2})(?!\d)", before, re.I):
            before = before[:s.start()]
            season = int(s[1]) if season is None else season
        numbers = 1 if season is None else season, int(m[1])
    show, year = parse_title(name or (folders[n - 1] if n else before))
    if not show:
        return None
    after = _clean(after)
    t = TAGS.search(after)
    title = _episode_name(stem, (after[:t.start()] if t else after).strip(" -()"))
    return {"show": show, "year": year, "season": numbers[0], "episode": numbers[1], "title": title,
            "dir": tuple(folders[:n]), "place": tuple(folders[:max(n - 1, 0)]), "loose": n == len(folders) and not name, "before": before}


def parse_episodes(rels: list[Path]) -> dict[Path, dict | None]:
    """All files of a library together, because a folder that holds other shows is a category, also for the loose files in it."""
    out = {rel: parse_episode(rel) for rel in rels}
    above = {i["place"][:n] for i in out.values() if i for n in range(1, len(i["place"]) + 1)}
    for i in out.values():
        if i and i["loose"] and i["dir"] in above:
            show, year = parse_title(i["before"])
            if show:
                i.update(show=show, year=year, place=i["dir"], dir=())
    return out


def film_place(rel: Path, title: str, alone: bool) -> tuple[tuple, bool]:
    """The categories of a film, and whether it has a folder of its own, which is not a category."""
    folders = rel.parts[:-1]
    if not folders:
        return (), False
    name, year = parse_title(folders[-1])
    a, b = _same(name), _same(title)
    own = a == b or a.startswith(b + " ") or (alone and bool(year or TAGS.search(_clean(folders[-1]))))
    return folders[:-1] if own else folders, own


def _before_2_15(rel: Path) -> tuple[str, str] | None:
    """How a file was read until 2.15: the first folder was always the show. To tell what may be sorted again."""
    stem, folders = rel.stem, rel.parts[:-1]
    in_season = bool(folders) and _season_of(folders[-1]) is not None
    m = SE.search(stem) or XE.search(stem) or re.search(r"(?:^|[ ._-])(?:e|ep|episode|aflevering|afl)[ ._-]*(\d{1,3})(?!\d)", stem, re.I) \
        or (re.search(r"^\s*(\d{1,3})(?![\dp])", stem) if in_season else None) or re.search(r" - (\d{1,3})(?![\dp])", stem)
    if not m:
        return None
    shows = [f for f in folders if _season_of(f) is None]
    after = _clean(stem[m.end():])
    t = TAGS.search(after)
    return parse_title(shows[0] if shows else stem[:m.start()])[0], (after[:t.start()] if t else after).strip(" -()")


# ---- scan -----------------------------------------------------------------

SORTED = "2"  # goes up when files that are already known should be read again by their name
_lock = threading.Lock()
state = {"scanning": False, "text": "", "done": 0, "total": 0}


def _walk(root: str, trouble=None):
    for folder, dirs, files in os.walk(root, onerror=trouble):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("."))
        for f in sorted(files):
            p = Path(folder) / f
            if p.suffix.lower() in VIDEO and not f.startswith(".") and not re.search(r"\bsample\b", p.stem, re.I):
                yield p


def _local_image(folder: Path, stem: str | None, kind: str, shared: bool = False) -> str | None:
    """`shared`: other films are in this folder too, so only a picture with the name of this one counts."""
    names = {"poster": ["poster", "folder", "cover"], "backdrop": ["fanart", "backdrop", "background"]}[kind]
    if stem:
        names = [f"{stem}-{n}" for n in names] + ([stem] if kind == "poster" else []) + ([] if shared else names)
    for n in names:
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            p = folder / (n + ext)
            if p.is_file():
                return str(p)
    return None


def show_id(lib, info: dict) -> int:
    row = db.one("SELECT id FROM items WHERE library_id=? AND kind='show' AND path=?", lib["id"],
                 f"show:{lib['id']}:{info['show'].lower()}")
    if row:
        return row["id"]
    folder = Path(lib["path"], *info["dir"]) if info.get("dir") else None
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
    shows = lib["kind"] == "shows"
    rels = {p: p.relative_to(root) for p in files}
    infos = parse_episodes(list(rels.values())) if shows else {}
    beside = Counter(p.parent for p in files)
    here = {str(p) for p in files}
    again = shows and db.setting(f"sorted:{lib['id']}") != SORTED  # the rules for names changed since last time
    gone = {} if trouble else {(os.path.basename(k), r["size"]): r for k, r in known.items() if k not in here}  # gone, or put in another folder

    def put(iid: int, info: dict):
        """This episode belongs to another show, or has another number."""
        db.run("UPDATE items SET parent_id=?,title=?,season=?,episode=?,meta_state=0,intro_state=NULL,intro_start=NULL,intro_end=NULL WHERE id=?",
               show_id(lib, info), info["title"] or f"Episode {info['episode']}", info["season"], info["episode"], iid)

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
        rel = rels[p]
        info = infos.get(rel)
        if not old and (was := gone.get((p.name, st.st_size))) and abs((was["mtime"] or 0) - st.st_mtime) < 2 and was["path"] in known \
                and not os.path.exists(was["path"]) and (info or not shows) and not db.val("SELECT 1 FROM items WHERE path=?", path):
            known.pop(was["path"])  # the same file in another folder: keep what everyone watched of it
            db.run("UPDATE items SET path=? WHERE id=?", path, was["id"])
            if shows:
                put(was["id"], info)
            continue
        if old and old["size"] == st.st_size and abs((old["mtime"] or 0) - st.st_mtime) < 2:
            if again and info and (was := _before_2_15(rel)):
                now = db.one("SELECT i.title,s.path AS show FROM items i JOIN items s ON s.id=i.parent_id WHERE i.id=?", old["id"])
                key = f"show:{lib['id']}:"
                if now and now["show"] == key + was[0].lower() and (now["show"] != key + info["show"].lower() or (was[1] == now["title"] != info["title"])):
                    put(old["id"], info)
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
        base = (path, st.st_size, st.st_mtime, probe["duration"], json.dumps(probe), int(time.time()))
        if shows:
            if not info:
                log.info("No season or episode number in: %s", path)
                continue
            db.run("INSERT INTO items(library_id,kind,parent_id,title,season,episode,path,size,mtime,duration,probe,added)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", lib["id"], "episode", show_id(lib, info),
                   info["title"] or f"Episode {info['episode']}", info["season"], info["episode"], *base)
        else:
            title, year = parse_title(p.stem)
            own = film_place(rel, title, beside[p.parent] == 1)[1]
            if not year and own:
                t2, y2 = parse_title(p.parent.name)
                if y2:
                    title, year = t2, y2
            poster = _local_image(p.parent, p.stem, "poster", not own) if len(rel.parts) > 1 else None
            backdrop = _local_image(p.parent, p.stem, "backdrop", not own) if len(rel.parts) > 1 else None
            db.run("INSERT INTO items(library_id,kind,title,year,poster,backdrop,path,size,mtime,duration,probe,added)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", lib["id"], "movie", title, year, poster, backdrop, *base)
    if trouble or not os.path.isdir(root) or (known and not os.listdir(root)):
        log.warning("Not all of %s could be read, so nothing is removed", lib["name"])
        return
    for gone in known.values():
        db.run("DELETE FROM items WHERE id=?", gone["id"])
    db.run("DELETE FROM items WHERE kind='show' AND library_id=? AND id NOT IN "
           "(SELECT parent_id FROM items WHERE parent_id IS NOT NULL)", lib["id"])
    _places(lib, rels, infos, beside)
    db.set_setting(f"sorted:{lib['id']}", SORTED)


def _places(lib, rels: dict, infos: dict, beside: Counter):
    """The categories: the folders above a show or a film."""
    by_path = {str(p): p for p in rels}
    found: dict[int, Counter] = {}
    for r in db.all("SELECT id,parent_id,title,path FROM items WHERE library_id=? AND kind!='show'", lib["id"]):
        if not (p := by_path.get(r["path"])):
            continue
        if lib["kind"] == "shows":
            place = info["place"] if (info := infos.get(rels[p])) else ()
        else:
            place = film_place(rels[p], r["title"], beside[p.parent] == 1)[0]
        found.setdefault(r["parent_id"] or r["id"], Counter())["/".join(place)] += 1
    for r in db.all("SELECT id,place FROM items WHERE library_id=? AND kind!='episode'", lib["id"]):
        if r["id"] in found and (place := found[r["id"]].most_common(1)[0][0]) != (r["place"] or ""):
            db.run("UPDATE items SET place=? WHERE id=?", place, r["id"])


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
