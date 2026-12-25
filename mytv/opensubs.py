"""Finds subtitles on OpenSubtitles.com. It needs a free API key; an account on top of that allows more downloads per day."""
import json
import logging
import os
import re
import secrets
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, db, scanner

log = logging.getLogger("mytv")
API = "https://api.opensubtitles.com/api/v1"
AGENT = f"MyTV v{__version__}"
LANGS = {"ar": "Arabic", "bg": "Bulgarian", "zh-cn": "Chinese (simplified)", "zh-tw": "Chinese (traditional)", "hr": "Croatian", "cs": "Czech", "da": "Danish", "nl": "Dutch", "en": "English",
         "fi": "Finnish", "fr": "French", "de": "German", "el": "Greek", "he": "Hebrew", "hi": "Hindi", "hu": "Hungarian", "id": "Indonesian", "it": "Italian", "ja": "Japanese", "ko": "Korean",
         "no": "Norwegian", "fa": "Persian", "pl": "Polish", "pt-pt": "Portuguese", "pt-br": "Portuguese (Brazil)", "ro": "Romanian", "ru": "Russian", "sr": "Serbian", "es": "Spanish",
         "sv": "Swedish", "th": "Thai", "tr": "Turkish", "uk": "Ukrainian", "vi": "Vietnamese"}
_token: tuple[str, float] | None = None
_lock = threading.Lock()


class SubsError(Exception):
    """Something wrong with OpenSubtitles, worded for the person using the app."""


def _call(path: str, body: dict | None = None, token: str | None = None, key: str | None = None, **params) -> dict:
    key = key or db.setting("os_key", "")
    if not key:
        raise SubsError("Add a key from OpenSubtitles in Settings first.")
    # Their server answers with a redirect unless everything is in order and in lower case.
    query = urllib.parse.urlencode(sorted((k, str(v).lower()) for k, v in params.items() if v not in (None, "")))
    req = urllib.request.Request(f"{API}{path}{'?' + query if query else ''}", data=None if body is None else json.dumps(body).encode(),
                                 headers={"Api-Key": key, "User-Agent": AGENT, "Accept": "application/json", **({"Content-Type": "application/json"} if body is not None else {}),
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            said = json.load(e)
        except (ValueError, OSError):
            said = {}
        if e.code == 401 and path == "/login":
            raise SubsError("OpenSubtitles does not accept this user name or password.") from None
        if e.code in (401, 403):
            raise SubsError("OpenSubtitles does not accept the key. Check it in Settings.") from None
        if e.code == 406:
            when = said.get("reset_time")
            raise SubsError(f"You had all your downloads for today.{f' You can go on in {when}.' if isinstance(when, str) and len(when) < 60 else ''}") from None
        if e.code == 429:
            raise SubsError("Too many questions to OpenSubtitles at once. Try again in a moment.") from None
        raise SubsError(f"OpenSubtitles has a problem right now ({e.code}). Try again later.") from None
    except (OSError, ValueError):
        raise SubsError("Can't reach OpenSubtitles. Check your internet connection.") from None


def check(key: str, user: str, password: str):
    """Try a key and, if there is one, an account."""
    global _token
    _token = None
    _call("/subtitles", key=key, query="the matrix", languages="en")  # a real question, because some others also work without a key
    if user:
        _login(key, user, password)


def _login(key=None, user=None, password=None) -> str | None:
    global _token
    user = user or db.setting("os_user", "")
    if not user:
        return None
    with _lock:
        if not _token or time.time() > _token[1]:
            r = _call("/login", {"username": user, "password": password or db.setting("os_pass", "")}, key=key)
            _token = (r.get("token") or "", time.time() + 12 * 3600)
        return _token[0] or None


def movie_hash(path: str) -> str | None:
    """How OpenSubtitles recognises a file: its size plus the first and the last 64 KB."""
    try:
        size = os.path.getsize(path)
        if size < 131072:
            return None
        total = size
        with open(path, "rb") as f:
            for at in (0, size - 65536):
                f.seek(at)
                total += sum(struct.unpack("<8192Q", f.read(65536)))
        return f"{total & 0xFFFFFFFFFFFFFFFF:016x}"
    except (OSError, struct.error):
        return None


def search(item: dict, lang: str) -> list[dict]:
    if lang not in LANGS:
        raise SubsError("Choose a language.")
    ask = {"languages": lang, "moviehash": movie_hash(item["path"])}
    if item["kind"] == "episode":
        show = db.one("SELECT title,tmdb_id FROM items WHERE id=?", item["parent_id"])
        ask |= {"season_number": item["season"], "episode_number": item["episode"]} | ({"parent_tmdb_id": show["tmdb_id"]} if show["tmdb_id"] else {"query": show["title"]})
    else:
        ask |= {"tmdb_id": item["tmdb_id"]} if item["tmdb_id"] else {"query": item["title"], "year": item["year"]}
    out = []
    for d in _call("/subtitles", **ask).get("data") or []:
        a = d.get("attributes") or {}
        files = a.get("files") or []
        if len(files) != 1 or not isinstance(files[0].get("file_id"), int):
            continue  # cut in parts, for a film on two discs
        out.append({"file_id": files[0]["file_id"], "name": str(a.get("release") or files[0].get("file_name") or "Subtitles")[:200], "downloads": a.get("download_count") or 0,
                    "match": bool(a.get("moviehash_match")), "deaf": bool(a.get("hearing_impaired")), "machine": bool(a.get("ai_translated") or a.get("machine_translated")), "trusted": bool(a.get("from_trusted"))})
    out.sort(key=lambda s: (not s["match"], s["machine"], -s["downloads"]))
    return out[:40]


def fetch(item: dict, file_id: int, lang: str) -> dict:
    """Download one and keep it with the film."""
    if lang not in LANGS:
        raise SubsError("Choose a language.")
    if had := db.one("SELECT * FROM found_subs WHERE item_id=? AND file_id=?", item["id"], file_id):
        return {"left": None, "id": had["id"]}
    r = _call("/download", {"file_id": file_id}, token=_login())
    link = str(r.get("link") or "")
    if not link.startswith(("https://", "http://")):
        raise SubsError("OpenSubtitles did not give the file. Choose another one.")
    try:
        with urllib.request.urlopen(urllib.request.Request(link, headers={"User-Agent": AGENT}), timeout=30) as f:
            raw = f.read(5_000_001)
    except (OSError, ValueError):
        raise SubsError("The download was cut off. Try again.") from None
    text = scanner._decode(raw)
    if len(raw) > 5_000_000 or not re.search(r"\d\d?:\d\d[.,]\d+\s*-->", text):
        raise SubsError("This file has no subtitles that MyTV can read. Choose another one.")
    db.FOUND.mkdir(parents=True, exist_ok=True)
    name = f"{item['id']}-{lang}-{secrets.token_hex(4)}.srt"
    (db.FOUND / name).write_text(text, encoding="utf-8")
    sid = db.run("INSERT INTO found_subs(item_id,file_id,lang,file,added) VALUES(?,?,?,?,?)", item["id"], file_id, lang, name, int(time.time())).lastrowid
    return {"left": r.get("remaining") if isinstance(r.get("remaining"), int) else None, "id": sid}


def remove(sid: int):
    if s := db.one("SELECT * FROM found_subs WHERE id=?", sid):
        db.run("DELETE FROM found_subs WHERE id=?", sid)
        (db.FOUND / s["file"]).unlink(missing_ok=True)
