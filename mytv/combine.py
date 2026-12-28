"""Puts IPTV lists together: other lists of MyTV, files and addresses. A channel that is already there is skipped."""
import contextlib
import secrets
import threading
import urllib.parse
from pathlib import Path

from . import db, flags, iptv


class CombineError(Exception):
    pass


@contextlib.contextmanager
def _alone(*pids: int):
    """No refresh of these lists in the meantime."""
    got = []
    try:
        for pid in sorted(set(pids)):
            lock = iptv._locks.setdefault(pid, threading.Lock())
            if not lock.acquire(timeout=20):
                raise CombineError("This list is still being read. Try again in a minute.")
            got.append(lock)
        yield
    finally:
        for lock in got:
            lock.release()


def subscription(pl: dict) -> bool:
    """A login has its own limit of streams at once, so its channels can't share a list with others."""
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(pl["url"]).query))
    return pl.get("type") == "xtream" or bool(pl.get("told_streams")) or bool(q.get("username") and q.get("password"))


def _list(pid: int) -> dict:
    return db.one("SELECT * FROM playlists WHERE id=?", pid) or _no("This list is gone.")


def _no(text: str):
    raise CombineError(text)


def _mixable(pl: dict) -> dict:
    return _no(f"{pl['name']} is a subscription with its own number of streams, so it stays a separate list.") if subscription(pl) else pl


def _addresses(pid: int) -> set[str]:
    return {iptv.address(r["url"]) for r in db.all("SELECT url FROM channels WHERE playlist_id=?", pid)}


def about(pid: int) -> dict:
    """For the Edit window: what is in this list, and which others could go into it."""
    pl, mine = _list(pid), _addresses(pid)
    count = {r["part"]: r["n"] for r in db.all("SELECT part,COUNT(*) n FROM channels WHERE playlist_id=? GROUP BY part", pid)}
    parts = [{"id": p["id"], "name": p["name"], "file": p["url"].startswith("file:"), "count": count.get(p["id"], 0)}
             for p in db.all("SELECT * FROM playlist_parts WHERE playlist_id=? ORDER BY pos,id", pid)]
    others = []
    for o in db.all("SELECT * FROM playlists WHERE id!=? ORDER BY name COLLATE NOCASE", pid):
        if not subscription(o):
            theirs = _addresses(o["id"])
            others.append({"id": o["id"], "name": o["name"], "count": len(theirs), "double": len(theirs & mine)})
    others.sort(key=lambda o: -o["double"])  # the ones that are most likely meant to be together first
    return {"id": pid, "name": pl["name"], "epg_url": pl["epg_url"] or "", "own": count.get(0, 0), "parts": parts, "others": others, "subscription": subscription(pl)}


def merge(pid: int, others: list[int]) -> dict:
    """The channels of the other lists move into this one, with everyone's favourites, reminders and recordings. The other lists go away."""
    others = [o for o in dict.fromkeys(others) if o != pid]
    if not others:
        raise CombineError("Choose at least one list.")
    with _alone(pid, *others):
        _mixable(_list(pid))
        todo = [_mixable(_list(o)) for o in others]
        double = 0
        with db.tx() as c:
            for o in todo:
                oid = o["id"]
                pos = c.execute("SELECT COALESCE(MAX(pos),0)+1 n FROM playlist_parts WHERE playlist_id=?", (pid,)).fetchone()["n"]
                c.execute("UPDATE playlist_parts SET playlist_id=?, pos=pos+?, flag=COALESCE(flag,?) WHERE playlist_id=?", (pid, pos, o["flag"], oid))
                part = c.execute("INSERT INTO playlist_parts(playlist_id,pos,name,url,epg_url,user_agent,flag) VALUES(?,?,?,?,?,?,?)",
                                 (pid, pos, o["name"], o["url"], o["epg_url"], o["user_agent"], o["flag"])).lastrowid
                last = c.execute("SELECT COALESCE(MAX(position),-1)+1 n FROM channels WHERE playlist_id=?", (pid,)).fetchone()["n"]
                c.execute("UPDATE channels SET key='p'||?||':'||key, part=? WHERE playlist_id=? AND part=0", (part, part, oid))
                c.execute("UPDATE channels SET playlist_id=?, position=position+? WHERE playlist_id=?", (pid, last, oid))
                # the guide comes along; a guide channel that both have is kept once
                c.execute("DELETE FROM programmes WHERE playlist_id=? AND epg_id IN (SELECT epg_id FROM programmes WHERE playlist_id=?)", (oid, pid))
                c.execute("UPDATE programmes SET playlist_id=? WHERE playlist_id=?", (pid, oid))
                double += iptv._drop_doubles(c, pid)
                c.execute("DELETE FROM playlists WHERE id=?", (oid,))
            _count(c, pid)
    return {"double": double, "channels": db.val("SELECT channel_count FROM playlists WHERE id=?", pid)}


def _count(c, pid: int):
    c.execute("UPDATE playlists SET channel_count=(SELECT COUNT(*) FROM channels WHERE playlist_id=?),"
              "programme_count=(SELECT COUNT(*) FROM programmes WHERE playlist_id=?) WHERE id=?", (pid, pid, pid))


def add(pid: int, name: str, content: str = "", url: str = "") -> dict:
    """Reads a file or address and adds the channels that are not in the list yet."""
    pl, url = _mixable(_list(pid)), url.strip()
    if content:
        channels, guides, skipped = iptv.parse_m3u(content)
    elif url.startswith(("http://", "https://")):
        _mixable({"url": url, "name": name or "This address"})
        channels, guides, skipped = iptv._from_m3u({"url": url, "user_agent": pl["user_agent"]})
    else:
        raise CombineError("Choose a file, or enter an address that starts with http:// or https://")
    name = name.strip()[:80] or urllib.parse.urlsplit(url).hostname or "List"
    if not channels:
        raise CombineError(f"{name} only has films and series, no live channels." if skipped else f"There are no channels in {name}. Is it an M3U file?")
    found = len(channels)
    with _alone(pid):
        have = _addresses(pid)
        new = len({iptv.address(ch["url"]) for ch in channels} - have)
        if new:
            if content:
                file = f"{secrets.token_hex(8)}.m3u"
                (db.PLAYLISTS / file).write_text(content, "utf-8")
                url = "file:" + file
            part = db.run("INSERT INTO playlist_parts(playlist_id,pos,name,url,user_agent,flag) VALUES(?,(SELECT COALESCE(MAX(pos),0)+1 FROM playlist_parts WHERE playlist_id=?),?,?,?,?)", pid, pid, name, url, pl["user_agent"], flags.guess(name)).lastrowid
            iptv._store_channels(pid, [*((p, None) for p in (0, *(r["id"] for r in db.all("SELECT id FROM playlist_parts WHERE playlist_id=? AND id!=? ORDER BY pos,id", pid, part)))), (part, channels)])
    if new and guides:
        iptv.refresh_soon(pid)  # for its TV guide
    return {"name": name, "found": found, "added": new, "double": found - new}


def split(pid: int, part: int) -> int:
    """A list that was put into this one becomes a list of its own again."""
    with _alone(pid):
        p = _part(pid, part)
        with db.tx() as c:
            new = c.execute("INSERT INTO playlists(name,type,url,epg_url,user_agent,flag) VALUES(?,'m3u',?,?,?,?)", (p["name"], p["url"], p["epg_url"], p["user_agent"], p["flag"])).lastrowid
            c.execute("UPDATE channels SET playlist_id=?, part=0, key=substr(key,?) WHERE playlist_id=? AND part=?", (new, len(f"p{part}:") + 1, pid, part))
            c.execute("INSERT INTO programmes(playlist_id,epg_id,start,stop,title,subtitle,descr,category,ep) SELECT ?,epg_id,start,stop,title,subtitle,descr,category,ep FROM programmes "
                      "WHERE playlist_id=? AND epg_id IN (SELECT epg_id FROM channels WHERE playlist_id=?)", (new, pid, new))
            c.execute("DELETE FROM playlist_parts WHERE id=?", (part,))
            _count(c, pid)
            _count(c, new)
    for p in (pid, new):
        iptv.refresh_soon(p)  # channels that were skipped as double come back
    return new


def take_out(pid: int, part: int):
    with _alone(pid):
        p = _part(pid, part)
        with db.tx() as c:
            c.execute("DELETE FROM channels WHERE playlist_id=? AND part=?", (pid, part))
            c.execute("DELETE FROM playlist_parts WHERE id=?", (part,))
            _count(c, pid)
        forget(p["url"])
    iptv.refresh_soon(pid)


def _part(pid: int, part: int) -> dict:
    return db.one("SELECT * FROM playlist_parts WHERE id=? AND playlist_id=?", part, pid) or _no("This is not in the list any more.")


def forget(url: str):
    if url.startswith("file:"):
        (db.PLAYLISTS / Path(url[5:]).name).unlink(missing_ok=True)
