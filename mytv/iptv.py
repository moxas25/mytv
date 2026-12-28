"""IPTV sources: M3U playlists, Xtream Codes logins and XMLTV guides."""
import gzip
import json
import logging
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from . import db, ff

log = logging.getLogger("mytv")
UA = "VLC/3.0.20 LibVLC/3.0.20"
VOD = re.compile(r"/(movie|movies|series|vod)/|\.(mp4|mkv|avi|mov|m4v|wmv|flv|webm)(\?|$)", re.I)


class SourceError(Exception):
    """A problem with a source, worded for the person using the app."""


def _open(url: str, ua: str | None, what: str):
    if not url.startswith(("http://", "https://")):
        raise SourceError(f"The address of the {what} must start with http:// or https://")
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua or UA}), timeout=45)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SourceError(f"The provider refused the {what}. Check your login and that your subscription is active.") from None
        if e.code == 404:
            raise SourceError(f"There is no {what} at this address. Check it for typing mistakes.") from None
        raise SourceError(f"The provider answered with an error ({e.code}) for the {what}. Try again later.") from None
    except (OSError, ValueError):
        raise SourceError(f"Can't reach the {what}. Check the address and your internet connection.") from None


def _download(url: str, ua, what) -> Path:
    tmp = tempfile.NamedTemporaryFile(dir=db.DATA, delete=False, suffix=".part")
    try:
        with tmp, _open(url, ua, what) as r:
            while chunk := r.read(1 << 20):
                tmp.write(chunk)
        return Path(tmp.name)
    except SourceError:
        Path(tmp.name).unlink(missing_ok=True)
        raise
    except OSError:
        Path(tmp.name).unlink(missing_ok=True)
        raise SourceError(f"The download of the {what} was cut off. Try again.") from None


# ---- M3U ------------------------------------------------------------------

_ATTR = re.compile(r'([\w-]+)="([^"]*)"')


LIST_FILES = (".m3u", ".m3u8")
LIST_MAX = 60_000_000  # bytes; the biggest lists of providers are around 40 MB


def parse_m3u(text: str, base: str = "") -> tuple[list[dict], list[str], int]:
    """Returns (live channels, guide addresses, number of films and series left out)."""
    lines = text.lstrip("\ufeff").splitlines()
    if any(l.startswith(("#EXT-X-TARGETDURATION", "#EXT-X-STREAM-INF")) for l in lines[:50]):
        # The address is one channel, not a list of channels.
        name = Path(urllib.parse.urlparse(base).path).stem or "Channel"
        return [{"name": name, "url": base, "grp": "", "logo": "", "tvg_id": "", "number": "", "headers": {}}], [], 0
    channels, guides, skipped = [], [], 0
    info, headers, grp = None, {}, ""
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTM3U"):
            attrs = dict(_ATTR.findall(line))
            for k in ("url-tvg", "x-tvg-url", "tvg-url"):
                guides += [u.strip() for u in attrs.get(k, "").split(",") if u.strip().startswith("http")]
        elif line.startswith("#EXTINF"):
            matches = list(_ATTR.finditer(line))
            attrs = {m[1].lower(): m[2].strip() for m in matches}
            rest = line[matches[-1].end():] if matches else line
            name = rest.split(",", 1)[1].strip() if "," in rest else ""
            info = {"name": name or attrs.get("tvg-name") or "Channel", "grp": attrs.get("group-title", ""),
                    "logo": attrs.get("tvg-logo", ""), "tvg_id": attrs.get("tvg-id", ""),
                    "number": attrs.get("tvg-chno") or attrs.get("channel-number") or ""}
            headers, grp = {}, ""
            if attrs.get("http-user-agent") or attrs.get("user-agent"):
                headers["User-Agent"] = attrs.get("http-user-agent") or attrs["user-agent"]
        elif line.startswith("#EXTGRP:"):
            grp = line[8:].strip()
        elif line.startswith("#EXTVLCOPT:"):
            k, _, v = line[11:].partition("=")
            name = {"http-user-agent": "User-Agent", "http-referrer": "Referer", "http-origin": "Origin"}.get(k.strip().lower())
            if name and v:
                headers[name] = v.strip()
        elif not line.startswith("#"):
            url, _, extra = line.partition("|")
            for k, v in urllib.parse.parse_qsl(extra):
                headers[{"user-agent": "User-Agent", "referer": "Referer", "referrer": "Referer"}.get(k.lower(), k)] = v
            if base and "://" not in url:
                url = urllib.parse.urljoin(base, url)
            if info is None:
                info = {"name": Path(urllib.parse.urlparse(url).path).stem or "Channel", "grp": "", "logo": "", "tvg_id": "", "number": ""}
            if not url.lower().startswith(ff.LIVE_SCHEMES):
                info = None
                continue
            if VOD.search(url):
                skipped += 1
            else:
                clean = {k: re.sub(r"[\r\n]", "", v) for k, v in headers.items() if re.fullmatch(r"[\w-]+", k)}
                channels.append({**info, "grp": info["grp"].split(";")[0] or grp, "url": url, "headers": clean})
            info = None
    return channels, list(dict.fromkeys(guides)), skipped


def _told_streams(base: str, user: str, pw: str, ua) -> int | None:
    """How many streams at once the provider allows, when it tells."""
    try:
        with _open(f"{base}/player_api.php?{urllib.parse.urlencode({'username': user, 'password': pw})}", ua, "login") as r:
            return int(json.loads(r.read(200_000))["user_info"]["max_connections"]) or None
    except (SourceError, OSError, ValueError, KeyError, TypeError):
        return None


def _from_m3u(pl) -> tuple[list[dict], list[str], int]:
    src = pl["url"]
    if src.startswith("file:"):  # uploaded in the app
        path, base = db.PLAYLISTS / Path(src[5:]).name, ""
        if not path.exists():
            raise SourceError("The uploaded playlist file is gone. Add it again.")
        text = path.read_bytes()
    else:
        tmp = _download(src, pl["user_agent"], "playlist")
        text, base = tmp.read_bytes(), src
        tmp.unlink()
    text = text.decode("utf-8", "replace")
    if "#EXT" not in text[:4000] and "://" not in text[:4000]:
        raise SourceError("This address did not return an M3U playlist.")
    return parse_m3u(text, base)


# ---- Xtream Codes ---------------------------------------------------------

def xtream_base(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = "http://" + url
    p = urllib.parse.urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _from_xtream(pl):
    base, user, pw = xtream_base(pl["url"]), pl["username"] or "", pl["password"] or ""

    def api(**kw):
        q = urllib.parse.urlencode({"username": user, "password": pw, **kw})
        with _open(f"{base}/player_api.php?{q}", pl["user_agent"], "login") as r:
            try:
                return json.loads(r.read())
            except ValueError:
                raise SourceError("This server does not answer like an Xtream Codes server. Check the address.") from None

    me = api()
    info = me.get("user_info") if isinstance(me, dict) else None
    if not info or str(info.get("auth", 1)) == "0":
        raise SourceError("The provider does not accept this username and password.")
    if info.get("status") and str(info["status"]).lower() not in ("active", "trial"):
        raise SourceError(f"Your provider says this subscription is: {info['status']}.")
    cats = {str(c["category_id"]): c.get("category_name") or "" for c in api(action="get_live_categories") or []}
    q = urllib.parse.quote
    channels = [{"name": (s.get("name") or "Channel").strip(), "grp": cats.get(str(s.get("category_id")), ""),
                 "logo": s.get("stream_icon") or "", "tvg_id": s.get("epg_channel_id") or "", "number": str(s.get("num") or ""),
                 "key": str(s["stream_id"]), "headers": {},
                 "url": f"{base}/live/{q(user, safe='')}/{q(pw, safe='')}/{s['stream_id']}.ts"}
                for s in api(action="get_live_streams") or []]
    return channels, [f"{base}/xmltv.php?{urllib.parse.urlencode({'username': user, 'password': pw})}"], 0


# ---- guide ----------------------------------------------------------------

def normal_name(s: str) -> str:
    """'NL: NPO 1 FHD' and 'NPO1' -> 'npo1', to link channels to guides that use other ids."""
    s = re.sub(r"^\s*[|\[(]?\s*[A-Z]{2,3}\s*[|\])]?\s*[:|\-\])]\s*", "", s)
    s = re.sub(r"\b(4k|uhd|fhd|hd|sd|hevc|h\.?26[45]|1080p?|720p?|raw|backup)\b|[ᴴᴰᶠᵁ⁴ᴷ]", " ", s, flags=re.I)
    return re.sub(r"[^\w+]", "", s).lower()


def xmltv_time(s: str) -> int:
    m = re.match(r"\s*(\d{8})(\d{2})?(\d{2})?(\d{2})?\s*([+-]\d{4})?", s or "")
    if not m:
        raise ValueError(s)
    t = datetime.strptime(m[1] + (m[2] or "00") + (m[3] or "00") + (m[4] or "00"), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    off = m[5] or "+0000"
    secs = (int(off[1:3]) * 60 + int(off[3:5])) * 60 * (-1 if off[0] == "-" else 1)
    return int(t.timestamp()) - secs


def episode_number(el) -> str | None:
    """'0.2.0/1' or 'S1 E3' in the guide -> 'S01E03'"""
    for n in el.findall("episode-num"):
        text = (n.text or "").strip()
        if n.get("system") == "xmltv_ns":
            p = [x.split("/")[0].strip() for x in text.split(".")]
            if len(p) > 1 and p[0].isdigit() and p[1].isdigit():
                return f"S{int(p[0]) + 1:02d}E{int(p[1]) + 1:02d}"
        elif m := re.search(r"S\s*(\d{1,4})\s*,?\s*(?:E|Ep\.?)\s*(\d{1,4})", text, re.I):
            return f"S{int(m[1]):02d}E{int(m[2]):02d}"
    return None


def read_xmltv(path: Path, channels: list[dict], now: float | None = None):
    """Match the guide to `channels`. Returns ({channel id: guide id}, programme rows)."""
    now = now or time.time()
    lo, hi = now - 6 * 3600, now + 8 * 86400
    with open(path, "rb") as f:
        zipped = f.read(2) == b"\x1f\x8b"
    ids, names, links, wanted, rows, seen = set(), {}, {}, None, [], set()

    def link():
        for c in channels:
            tid = (c["tvg_id"] or "").lower()
            e = tid if tid in ids else names.get(normal_name(c["name"])) or (names.get(normal_name(c["tvg_id"])) if tid else None)
            if e:
                links[c["id"]] = e
        return set(links.values())

    with (gzip.open if zipped else open)(path, "rb") as f:
        root = None
        for event, el in ET.iterparse(f, events=("start", "end")):
            if event == "start":
                if root is None:
                    root = el
                continue
            if el.tag == "channel":
                cid = (el.get("id") or "").lower()
                ids.add(cid)
                for d in el.findall("display-name"):
                    if d.text and (n := normal_name(d.text)):
                        names.setdefault(n, cid)
                root.clear()
            elif el.tag == "programme":
                if wanted is None:
                    wanted = link()
                cid = (el.get("channel") or "").lower()
                if cid in wanted:
                    try:
                        start, stop = xmltv_time(el.get("start")), xmltv_time(el.get("stop"))
                    except ValueError:
                        start = stop = 0
                    if stop > lo and start < hi and stop > start and (cid, start) not in seen:
                        seen.add((cid, start))
                        rows.append((cid, start, stop, el.findtext("title") or "No title", el.findtext("sub-title"),
                                     el.findtext("desc"), el.findtext("category"), episode_number(el)))
                root.clear()
    if wanted is None:
        link()
    return links, rows


# ---- refresh --------------------------------------------------------------

_locks: dict[int, threading.Lock] = {}


def _status(pid, status, error=None):
    db.run("UPDATE playlists SET status=?, error=? WHERE id=?", status, error, pid)


def refresh(pid: int):
    lock = _locks.setdefault(pid, threading.Lock())
    if not lock.acquire(blocking=False):
        return
    try:
        pl = db.one("SELECT * FROM playlists WHERE id=?", pid)
        if not pl:
            return
        _status(pid, "Reading channels")
        parts = db.all("SELECT * FROM playlist_parts WHERE playlist_id=? ORDER BY pos,id", pid)
        sources, guides, note = [], [], None
        for src in (pl, *parts):
            part = 0 if src is pl else src["id"]
            try:
                channels, found, skipped = (_from_xtream if src.get("type") == "xtream" else _from_m3u)(src)
                if not channels:
                    raise SourceError("This playlist only has films and series, no live channels." if skipped
                                      else "There are no channels in this playlist.")
            except SourceError as e:
                if not parts:
                    raise
                sources.append((part, None))  # what it had stays, the others go on
                note = f"{src['name']}: {e} Its channels stay as they were."
                continue
            sources.append((part, channels))
            own = [u.strip() for u in (src["epg_url"] or "").split(",") if u.strip()]
            guides += [(u, src["user_agent"]) for u in own or found]
        if all(c is None for _, c in sources):
            raise SourceError(note)
        _store_channels(pid, sources)
        base, user, pw = pl["url"], pl["username"], pl["password"]
        if pl["type"] == "m3u":  # most m3u addresses hold the same login as an Xtream server
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(base).query))
            user, pw = q.get("username"), q.get("password")
        if user and pw:
            db.run("UPDATE playlists SET told_streams=? WHERE id=?", _told_streams(xtream_base(base), user, pw, pl["user_agent"]), pid)
        if guides:
            _status(pid, "Reading the TV guide")
            note = _store_guide(pid, list(dict.fromkeys(guides))) or note
        db.run("UPDATE playlists SET refreshed=? WHERE id=?", int(time.time()), pid)
        _status(pid, "ok", note)
    except SourceError as e:
        _status(pid, "error", str(e))
    except Exception:
        log.exception("Refresh of playlist %s failed", pid)
        _status(pid, "error", "Something went wrong while reading this playlist. The log has the details.")
    finally:
        lock.release()


def address(url: str) -> str:
    """Two channels with the same address are the same channel, whatever their names are."""
    p = urllib.parse.urlsplit(url.strip())
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query, ""))


def _replace(c, old: int, new: int):
    """A double channel goes away: what people kept of it now belongs to the one that stays."""
    for table in ("channel_favs", "reminders"):
        c.execute(f"UPDATE OR IGNORE {table} SET channel_id=? WHERE channel_id=?", (new, old))
    c.execute("INSERT INTO channel_recent SELECT user_id,?,watched FROM channel_recent WHERE channel_id=? "
              "ON CONFLICT(user_id,channel_id) DO UPDATE SET watched=MAX(watched,excluded.watched)", (new, old))
    for table in ("recordings", "series"):
        c.execute(f"UPDATE {table} SET channel_id=? WHERE channel_id=?", (new, old))


def _drop_doubles(c, pid: int) -> int:
    """Keeps the first of every address. Returns how many went away."""
    first, gone = {}, 0
    for r in c.execute("SELECT id,url FROM channels WHERE playlist_id=? ORDER BY position,id", (pid,)).fetchall():
        a = address(r["url"])
        if a in first:
            _replace(c, r["id"], first[a])
            c.execute("DELETE FROM channels WHERE id=?", (r["id"],))
            gone += 1
        else:
            first[a] = r["id"]
    return gone


def _store_channels(pid, sources) -> int:
    """`sources`: [(part, its channels, or None to leave them as they are)]. Returns how many were double."""
    keys, pos = set(), 0
    with db.tx() as c:
        for part, channels in sources:
            if channels is None:
                for r in c.execute("SELECT id,key FROM channels WHERE playlist_id=? AND part=? ORDER BY position", (pid, part)).fetchall():
                    c.execute("UPDATE channels SET position=? WHERE id=?", (pos, r["id"]))
                    keys.add(r["key"])
                    pos += 1
                continue
            counts: dict[str, int] = {}
            for ch in channels:
                key = ch.get("key") or f"{ch['tvg_id']}|{ch['name'].lower()}"
                counts[key] = counts.get(key, 0) + 1
                if counts[key] > 1:
                    key += f"#{counts[key]}"
                if part:
                    key = f"p{part}:{key}"
                keys.add(key)
                c.execute("INSERT INTO channels(playlist_id,part,key,name,position,number,grp,logo,tvg_id,url,headers) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                          "ON CONFLICT(playlist_id,key) DO UPDATE SET name=excluded.name, position=excluded.position, number=excluded.number,"
                          "grp=excluded.grp, logo=excluded.logo, tvg_id=excluded.tvg_id, headers=excluded.headers,"
                          "probe=CASE WHEN url=excluded.url THEN probe END, url=excluded.url",
                          (pid, part, key, ch["name"], pos, ch["number"], ch["grp"] or "Other", ch["logo"], ch["tvg_id"], ch["url"], json.dumps(ch["headers"])))
                pos += 1
        now = {address(r["url"]): r["id"] for r in c.execute("SELECT id,key,url FROM channels WHERE playlist_id=? ORDER BY position DESC", (pid,)).fetchall() if r["key"] in keys}
        for r in c.execute("SELECT id,key,url FROM channels WHERE playlist_id=?", (pid,)).fetchall():
            if r["key"] not in keys:  # gone from the list, or only its name changed
                if (new := now.get(address(r["url"]))):
                    _replace(c, r["id"], new)
                c.execute("DELETE FROM channels WHERE id=?", (r["id"],))
        double = _drop_doubles(c, pid)
        c.execute("UPDATE playlists SET channel_count=(SELECT COUNT(*) FROM channels WHERE playlist_id=playlists.id) WHERE id=?", (pid,))
    return double


def _store_guide(pid, guides) -> str | None:
    """`guides`: [(address, user agent)]"""
    channels = db.all("SELECT id,name,tvg_id FROM channels WHERE playlist_id=?", pid)
    links, rows, problem = {}, [], None
    for url, ua in guides:
        path = None
        try:
            path = _download(url, ua, "TV guide")
            l, r = read_xmltv(path, [c for c in channels if c["id"] not in links])
            links.update(l)
            rows += r
        except SourceError as e:
            problem = str(e)
        except (ET.ParseError, OSError, EOFError):
            problem = "The TV guide is not a valid XMLTV file."
        finally:
            if path:
                path.unlink(missing_ok=True)
    if not rows:
        return "Channels work, but there is no TV guide. " + (problem or "None of the guide's channels match this playlist.")
    with db.tx() as c:
        c.execute("DELETE FROM programmes WHERE playlist_id=?", (pid,))
        c.execute("UPDATE channels SET epg_id=NULL WHERE playlist_id=?", (pid,))
        c.executemany("UPDATE channels SET epg_id=? WHERE id=?", [(e, i) for i, e in links.items()])
        c.executemany("INSERT INTO programmes(playlist_id,epg_id,start,stop,title,subtitle,descr,category,ep) VALUES(?,?,?,?,?,?,?,?,?)", [(pid, *r) for r in rows])
        c.execute("UPDATE playlists SET programme_count=? WHERE id=?", (len(rows), pid))
    return problem


def refresh_soon(pid: int):
    _status(pid, "Waiting to start")
    threading.Thread(target=refresh, args=(pid,), daemon=True).start()
