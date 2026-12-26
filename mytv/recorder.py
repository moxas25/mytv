"""Records channels in the background, whether or not someone is watching.

A recording joins the same live stream that viewers use, so a channel that is being watched and
recorded still takes one connection at the provider. It keeps every piece of that stream, starts
a new part when the provider hangs up, and glues the parts together into one MP4 at the end.
"""
import logging
import re
import shutil
import sys
import threading
import time
from pathlib import Path

from . import box, db, ff, share, streaming

log = logging.getLogger("mytv")
SPARE = 2 * 1024**3
BEFORE, AFTER = 120, 300  # programmes rarely start and end when the guide says


class RecordError(Exception):
    pass


def folder() -> Path:
    chosen = db.setting("recordings")
    if chosen:
        return Path(chosen)
    return Path("/srv/media/Recordings") if box.ON and Path("/srv/media").is_dir() else db.DATA / "recordings"


def init():
    if not db.val("SELECT 1 FROM libraries WHERE kind='recordings'"):
        db.run("INSERT INTO libraries(name,kind,path) VALUES('Recordings','recordings','')")
    threading.Thread(target=_manage, daemon=True).start()


# ---- planning -------------------------------------------------------------

def plan(channel: dict, user_id: int, start: int, stop: int, title: str, subtitle="", descr="", guide=False, ep=None, series=None) -> dict:
    now = int(time.time())
    if stop <= now:
        raise RecordError("This programme is already over.")
    if not 60 <= stop - start <= 12 * 3600:
        raise RecordError("A recording can last from one minute to 12 hours.")
    if start > now + 30 * 86400:
        raise RecordError("Choose a moment within the next 30 days.")
    if db.val("SELECT 1 FROM recordings WHERE channel_id=? AND start=? AND status IN ('planned','busy')", channel["id"], start):
        raise RecordError("This is already going to be recorded.")
    try:
        folder().mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(folder()).free
    except OSError:
        raise RecordError("The folder for recordings can't be opened. Check it in Settings.") from None
    if free < SPARE * 2:
        raise RecordError("There is not enough space left for a recording.")
    begin, end = (start - BEFORE, stop + AFTER) if guide else (start, stop)
    rid = db.run("INSERT INTO recordings(channel_id,channel,user_id,title,subtitle,descr,start,stop,begin,until,status,created,ep,series_id) VALUES(?,?,?,?,?,?,?,?,?,?,'planned',?,?,?)",
                 channel["id"], channel["name"], user_id, title.strip() or channel["name"], subtitle, descr, start, stop, begin, end, now, ep, series).lastrowid
    return {"id": rid, "warning": _crowded(channel, start, stop, rid)}


def _crowded(channel, start, stop, rid) -> str | None:
    limit = streaming.limit_of(channel["playlist_id"])
    if not limit:
        return None
    others = db.all("SELECT DISTINCT r.channel_id, r.title FROM recordings r JOIN channels c ON c.id=r.channel_id WHERE c.playlist_id=? AND r.id!=? AND r.channel_id!=? "
                    "AND r.status IN ('planned','busy') AND r.start<? AND r.stop>?", channel["playlist_id"], rid, channel["id"], stop, start)
    if len(others) < limit:
        return None
    return (f"Your subscription allows {limit} stream{'s' if limit > 1 else ''} at the same time, and {others[0]['title']} is recorded then too. "
            "The last one starts when there is room.")


# ---- whole shows ----------------------------------------------------------

_series_lock = threading.Lock()


def follow(channel: dict, user_id: int, title: str) -> dict:
    """Record every episode of a show on this channel."""
    title = title.strip()
    if not title:
        raise RecordError("This programme has no name in the guide.")
    if db.val("SELECT 1 FROM series WHERE channel_id=? AND title=? COLLATE NOCASE", channel["id"], title):
        raise RecordError("Every episode of this show is already recorded.")
    if not channel["epg_id"]:
        raise RecordError("This channel has no TV guide, so MyTV can't know when the show is on.")
    sid = db.run("INSERT INTO series(channel_id,channel,user_id,title,created) VALUES(?,?,?,?,?)", channel["id"], channel["name"], user_id, title, int(time.time())).lastrowid
    plan_series()
    return {"id": sid, "planned": db.val("SELECT COUNT(*) FROM recordings WHERE series_id=? AND status IN ('planned','busy')", sid), "error": db.val("SELECT error FROM series WHERE id=?", sid)}


def unfollow(sid: int):
    """Stop with a show. What is recorded stays, what is still planned goes."""
    with _series_lock:
        db.run("DELETE FROM recordings WHERE series_id=? AND status='planned'", sid)
        db.run("DELETE FROM series WHERE id=?", sid)


def _key(p: dict, named: bool) -> str | None:
    """What tells one episode from another, so that a repeat is not recorded again."""
    return p["ep"] or (p["subtitle"].strip().lower() if named and p["subtitle"] else None)


def plan_series():
    """Looks through the guide for episodes of the shows that people want recorded."""
    with _series_lock:
        for s in db.all("SELECT * FROM series"):
            try:
                _plan_one(s)
            except RecordError as e:
                db.run("UPDATE series SET error=? WHERE id=?", str(e), s["id"])
            except Exception:
                log.exception("Planning %s", s["title"])


def _plan_one(s: dict):
    now = int(time.time())
    ch = s["channel_id"] and db.one("SELECT * FROM channels WHERE id=?", s["channel_id"])
    if not ch and (ch := db.one("SELECT * FROM channels WHERE name=?", s["channel"])):  # the playlist was removed and added again
        db.run("UPDATE series SET channel_id=? WHERE id=?", ch["id"], s["id"])
    if not ch:
        raise RecordError("The channel is gone from the playlist.")
    guide = db.all("SELECT * FROM programmes WHERE playlist_id=? AND epg_id=? AND stop>? AND start<? ORDER BY start", ch["playlist_id"], ch["epg_id"], now, now + 14 * 86400)
    if not guide:
        return  # being refreshed, or the provider has a bad day
    shows = [p for p in guide if p["title"].strip().lower() == s["title"].lower()]
    subs = [p["subtitle"].strip().lower() for p in shows if p["subtitle"]]
    named = not (len(subs) > 2 and len(set(subs)) == 1)  # the same text every time says nothing about the episode
    # The guide changes: what is not on at that time any more is planned again at the new time.
    for r in db.all("SELECT id,start,stop FROM recordings WHERE series_id=? AND status='planned' AND begin>? AND start<?", s["id"], now + 60, guide[-1]["stop"]):
        if not any(p["start"] == r["start"] and p["stop"] == r["stop"] for p in shows):
            db.run("DELETE FROM recordings WHERE id=? AND status='planned'", r["id"])
    skipped = db.all("SELECT start,ep FROM series_skip WHERE series_id=?", s["id"])
    have = {_key(r, named) for r in db.all("SELECT ep,subtitle FROM recordings WHERE title=? COLLATE NOCASE AND status!='failed'", s["title"])} | {x["ep"] for x in skipped}
    for r in db.all("SELECT e.season,e.episode FROM items e JOIN items i ON i.id=e.parent_id WHERE i.title=? COLLATE NOCASE", s["title"]):
        have.add(f"S{r['season']:02d}E{r['episode']:02d}")
    for p in shows:
        key = _key(p, named)
        if (key and key in have) or any(abs(x["start"] - p["start"]) < 60 for x in skipped) or p["stop"] - p["start"] > 12 * 3600 or p["stop"] - p["start"] < 60:
            continue
        if db.val("SELECT 1 FROM recordings WHERE channel_id=? AND ABS(start-?)<60", ch["id"], p["start"]):
            continue
        plan(ch, s["user_id"], p["start"], p["stop"], p["title"], p["subtitle"], p["descr"], True, p["ep"], s["id"])
        have.add(key)
    db.run("UPDATE series SET error=NULL WHERE id=?", s["id"])
    db.run("DELETE FROM series_skip WHERE series_id=? AND ep IS NULL AND start<?", s["id"], now - 86400)


def series_list(user: dict) -> list[dict]:
    rows = db.all("SELECT s.id,s.channel_id,s.channel,s.title,s.user_id,s.error,u.name who,(SELECT COUNT(*) FROM recordings r WHERE r.series_id=s.id AND r.status='planned') planned,"
                  "(SELECT COUNT(*) FROM recordings r WHERE r.series_id=s.id AND r.status='done') done FROM series s LEFT JOIN users u ON u.id=s.user_id ORDER BY s.title COLLATE NOCASE")
    for r in rows:
        r["mine"] = bool(user["is_admin"])  # may change it
        r.pop("user_id")
    return rows


def now_busy() -> list[dict]:
    return db.all("SELECT id,title,channel,channel_id,stop,until FROM recordings WHERE status IN ('busy','finishing') ORDER BY until")


# ---- recording ------------------------------------------------------------

_running: dict[int, threading.Event] = {}  # recording -> "stop now, but keep it"
_drop: set[int] = set()
_closing = threading.Event()


def _manage():
    awake = False
    while not _closing.is_set():
        try:
            now = time.time()
            for r in db.all("SELECT id,until,status FROM recordings WHERE status IN ('planned','busy','finishing') AND begin<=?", now):
                if r["id"] in _running:
                    continue
                if r["status"] == "planned" and r["until"] <= now:
                    _end(r["id"], "failed", "MyTV was not running at that time.")
                    continue
                _running[r["id"]] = threading.Event()
                threading.Thread(target=_record, args=(r["id"],), daemon=True).start()
            if bool(_running) != awake:
                awake = bool(_running)
                _keep_awake(awake)
        except Exception:
            log.exception("Recorder")
        _closing.wait(3)


def _keep_awake(on: bool):
    """Stops Windows from going to sleep in the middle of a recording."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def close():
    _closing.set()


def stop(rid: int):
    """Stop now and keep what there is."""
    if rid in _running:
        _running[rid].set()


def delete(row: dict):
    rid = row["id"]
    if row["series_id"] and row["status"] in ("planned", "busy"):
        db.run("INSERT OR IGNORE INTO series_skip(series_id,start,ep) SELECT id,?,? FROM series WHERE id=?", row["start"], row["ep"] or (row["subtitle"] or "").strip().lower() or None, row["series_id"])
    if rid in _running:
        _drop.add(rid)
        _running[rid].set()
        for _ in range(100):
            if rid not in _running:
                break
            time.sleep(0.1)
    if row["path"]:
        try:
            Path(row["path"]).unlink(missing_ok=True)
        except PermissionError:
            raise RecordError("This recording is being played right now. Stop it first, then delete it.") from None
        except OSError:
            pass
    if row["item_id"]:
        db.run("DELETE FROM items WHERE id=?", row["item_id"])
    db.run("DELETE FROM recordings WHERE id=?", rid)


def _end(rid, status, error=None):
    db.run("UPDATE recordings SET status=?, error=? WHERE id=?", status, error, rid)


def _parts(work: Path) -> list[Path]:
    return sorted(p for p in work.glob("part*.ts") if p.stat().st_size > 0)


def pieces(playlist: str) -> list[tuple[int, bool]]:
    """The finished pieces in a playlist: (number, True when the stream was cut just before it)."""
    out, cut = [], False
    for line in playlist.splitlines():
        if line.startswith("#EXT-X-DISCONTINUITY") and not line.startswith("#EXT-X-DISCONTINUITY-SEQUENCE"):
            cut = True
        elif m := re.fullmatch(r"s(\d{5,})\.ts", line.strip()):
            out.append((int(m[1]), cut))
            cut = False
    return out


def _record(rid: int):
    halt, vid, out = _running[rid], None, None
    try:
        r = db.one("SELECT * FROM recordings WHERE id=?", rid)
        root = folder()
        work = root / f".busy-{rid}"
        work.mkdir(parents=True, exist_ok=True)
        _end(rid, "busy")
        session, last, tries, error, seen, first = None, -1, 0, None, time.time(), None
        had = bool(_parts(work))  # going on after a restart
        while time.time() < r["until"] and not halt.is_set() and not _closing.is_set():
            if session is None or session.dead or streaming.touch(vid) is None:
                if session:
                    session.recordings.discard(rid)
                if out:
                    out.close()
                    out = None
                ch = db.one("SELECT * FROM channels WHERE id=?", r["channel_id"])
                if not ch:
                    error = "The channel is gone from the playlist."
                    break
                try:
                    session, vid, has_video = streaming.record_channel(ch, rid)
                    if not has_video:
                        error = "This is a radio channel. Only channels with a picture can be recorded."
                        break
                    last, tries, error, seen = -1, 0, None, time.time()
                    db.run("UPDATE recordings SET error=NULL WHERE id=?", rid)
                except streaming.PlayError as e:
                    session, error = None, str(e)
                    db.run("UPDATE recordings SET error=? WHERE id=?", error, rid)
                    tries += 1
                    halt.wait(min(5 * tries, 30))
                    continue
            try:
                todo = [(n, cut) for n, cut in pieces(session.playlist_text()) if n > last]
            except OSError:
                todo = []
            for n, cut in todo:
                f = session.dir / f"s{n:05d}.ts"
                try:
                    if last < 0 and f.stat().st_mtime < r["begin"]:  # someone was already watching before this began
                        continue
                    data = f.read_bytes()
                    first = first or f.stat().st_mtime
                except OSError:
                    continue
                if out is None or cut:
                    if out:
                        out.close()
                    out = open(work / f"part{len(list(work.glob('part*.ts'))):04d}.ts", "ab")
                out.write(data)
                last, seen = n, time.time()
            if out:
                out.flush()
            if time.time() - seen > 90:  # connected, but nothing comes in
                session.recordings.discard(rid)
                streaming.stop(vid)
                session = None
            if shutil.disk_usage(root).free < SPARE:
                error = "Stopped early, because the disk is nearly full."
                break
            halt.wait(2)
        if out:
            out.close()
            out = None
        if session:
            session.recordings.discard(rid)
        if vid:
            streaming.stop(vid)
            vid = None
        if _closing.is_set() and time.time() < r["until"]:
            return  # MyTV itself is stopping; go on after the restart
        if rid in _drop:
            shutil.rmtree(work, ignore_errors=True)
            return
        late = 0 if had or not first else first - max(r["start"], r["created"])
        if not error and late > 90:
            error = f"The first {round(late / 60)} min are missing, because there was no stream free or the channel did not answer."
        _finish(r, root, work, error)
    except Exception:
        log.exception("Recording %s", rid)
        _end(rid, "failed", "Something went wrong with this recording. The log has the details.")
    finally:
        if out:
            out.close()
        if vid:
            streaming.stop(vid)
        _drop.discard(rid)
        _running.pop(rid, None)


def _finish(r, root: Path, work: Path, error):
    parts = _parts(work)
    if not parts:
        shutil.rmtree(work, ignore_errors=True)
        return _end(r["id"], "failed", error or "The channel sent nothing.")
    db.run("UPDATE recordings SET status='finishing' WHERE id=?", r["id"])
    (work / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts), "utf-8")
    name = share.safe_name(f"{r['title']}{' ' + r['ep'] if r['ep'] else ''} ({time.strftime('%Y-%m-%d %H.%M', time.localtime(r['start']))}).mp4")
    tmp = work / "whole.mp4"
    res = ff.run(["-loglevel", "error", "-y", "-fflags", "+genpts+discardcorrupt", "-f", "concat", "-safe", "0", "-i", str(work / "list.txt"),
                  "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-movflags", "+faststart", str(tmp)], timeout=3 * 3600)
    probe = ff.probe_file(str(tmp)) if tmp.exists() else None
    if not probe:  # keep the raw stream rather than lose it
        log.warning("Could not join recording %s: %s", r["id"], res.stderr[-500:])
        tmp, name = work / "whole.ts", name[:-4] + ".ts"
        with open(tmp, "wb") as o:
            for p in parts:
                with open(p, "rb") as i:
                    shutil.copyfileobj(i, o, 1 << 20)
        probe = ff.probe_file(str(tmp))
        if not probe:
            shutil.rmtree(work, ignore_errors=True)
            return _end(r["id"], "failed", "The recording can't be read.")
    path = share.free_path(root, name)
    tmp.replace(path)
    shutil.rmtree(work, ignore_errors=True)
    st = path.stat()
    lib = db.val("SELECT id FROM libraries WHERE kind='recordings'")
    iid = db.run("INSERT INTO items(library_id,kind,title,path,size,mtime,duration,probe,overview,added) VALUES(?,?,?,?,?,?,?,?,?,?)", lib, "recording", r["title"],
                 str(path), st.st_size, st.st_mtime, probe["duration"], ff.dumps(probe), r["descr"], int(time.time())).lastrowid
    img = db.IMAGES / f"thumb-{iid}.jpg"
    db.run("UPDATE items SET thumb=? WHERE id=?", str(img) if ff.frame(str(path), probe["duration"] * 0.3, str(img)) else "", iid)
    db.run("UPDATE recordings SET status='done', error=?, path=?, item_id=? WHERE id=?", error, str(path), iid, r["id"])


# ---- lists ----------------------------------------------------------------

def listing(user: dict) -> dict:
    rows = db.all("SELECT r.id,r.channel_id,r.channel,r.title,r.subtitle,r.ep,r.series_id,r.descr,r.start,r.stop,r.until,r.status,r.error,r.item_id,r.user_id,u.name who,i.duration,i.size,"
                  "(i.thumb IS NOT NULL AND i.thumb!='') thumb,COALESCE(p.position,0) position,COALESCE(p.watched,0) watched FROM recordings r LEFT JOIN users u ON u.id=r.user_id "
                  "LEFT JOIN items i ON i.id=r.item_id LEFT JOIN progress p ON p.item_id=r.item_id AND p.user_id=? ORDER BY r.start", user["id"])
    for r in rows:
        r["mine"] = bool(user["is_admin"])  # may change it
        r.pop("user_id")
    try:
        free = shutil.disk_usage(folder() if folder().exists() else db.DATA).free
    except OSError:
        free = None
    return {"busy": [r for r in rows if r["status"] in ("busy", "finishing")], "planned": [r for r in rows if r["status"] == "planned"],
            "done": [r for r in reversed(rows) if r["status"] in ("done", "failed")], "free": free}


def marks() -> list[dict]:
    return db.all("SELECT id,channel_id,start,stop,status FROM recordings WHERE status IN ('planned','busy')")
