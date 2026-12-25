"""Posters, descriptions and episode names from The Movie Database (optional, needs a free key)."""
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from . import db

log = logging.getLogger("mytv")
API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p"


class KeyRejected(Exception):
    pass


def _get(path, **params):
    key = db.setting("tmdb_key", "")
    headers = {"Accept": "application/json"}
    if len(key) > 40:  # the long "read access token"; the short one is the classic API key
        headers["Authorization"] = f"Bearer {key}"
    else:
        params["api_key"] = key
    params.setdefault("language", db.setting("language", "en-US"))
    url = f"{API}{path}?{urllib.parse.urlencode({k: v for k, v in params.items() if v})}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise KeyRejected from None
        if e.code == 404:
            return {}
        raise


def _image(path, size, name, ext=".jpg"):
    if not path:
        return None
    out = db.IMAGES / f"{name}{ext}"
    try:
        with urllib.request.urlopen(f"{IMG}/{size}{path}", timeout=20) as r:
            out.write_bytes(r.read())
        return str(out)
    except OSError:
        return None


def check_key() -> bool:
    try:
        return bool(_get("/configuration"))
    except KeyRejected:
        return False


def match(item: dict) -> bool:
    kind = "tv" if item["kind"] == "show" else "movie"
    year_param = {"first_air_date_year" if kind == "tv" else "year": item["year"]}
    hits = _get(f"/search/{kind}", query=item["title"], **year_param).get("results") or []
    if not hits and item["year"]:
        hits = _get(f"/search/{kind}", query=item["title"]).get("results") or []
    if not hits:
        db.run("UPDATE items SET meta_state=2 WHERE id=?", item["id"])
        return False
    name = "name" if kind == "tv" else "title"
    exact = [h for h in hits if (h.get(name) or "").lower() == item["title"].lower()]
    lang = (db.setting("language") or "en-US")[:2]
    d = _get(f"/{kind}/{(exact or hits)[0]['id']}", append_to_response="images", include_image_language=f"{lang},en,null")
    marks = [i for i in (d.get("images") or {}).get("logos", []) if i.get("file_path", "").endswith(".png")]
    mark = next((i for want in (lang, "en", None) for i in marks if i.get("iso_639_1") == want), None)
    logo = _image(mark["file_path"], "w500", f"logo-{item['id']}", ".png") if mark else None
    date = d.get("first_air_date" if kind == "tv" else "release_date") or ""
    poster = _image(d.get("poster_path"), "w500", f"poster-{item['id']}") or item["poster"]
    backdrop = _image(d.get("backdrop_path"), "w1280", f"backdrop-{item['id']}") or item["backdrop"]
    db.run("UPDATE items SET title=?,year=?,overview=?,genres=?,rating=?,poster=?,backdrop=?,logo=?,pv=?,tmdb_id=?,meta_state=1,eps_checked=NULL WHERE id=?",
           d.get(name) or item["title"], int(date[:4]) if date[:4].isdigit() else item["year"], d.get("overview"),
           json.dumps([g["name"] for g in d.get("genres", [])]), d.get("vote_average") or None, poster, backdrop, logo, int(time.time() * 1000),
           d["id"], item["id"])
    if kind == "tv":
        db.run("UPDATE items SET meta_state=0 WHERE parent_id=?", item["id"])
    return True


def _episodes(show):
    for s in db.all("SELECT DISTINCT season FROM items WHERE parent_id=? AND meta_state=0", show["id"]):
        info = {e["episode_number"]: e for e in _get(f"/tv/{show['tmdb_id']}/season/{s['season']}").get("episodes", [])}
        for ep in db.all("SELECT id,episode,title,thumb FROM items WHERE parent_id=? AND season=? AND meta_state=0", show["id"], s["season"]):
            e = info.get(ep["episode"]) or {}
            still = _image(e.get("still_path"), "w500", f"still-{ep['id']}")
            db.run("UPDATE items SET title=?,overview=?,thumb=?,meta_state=? WHERE id=?", e.get("name") or ep["title"],
                   e.get("overview"), still or ep["thumb"], 1 if e else 2, ep["id"])


def _all_episodes(show):
    """Which episodes exist and when they are on, to show what is missing."""
    d = _get(f"/tv/{show['tmdb_id']}")
    rows = []
    for s in d.get("seasons") or []:
        if s.get("season_number"):  # not the specials
            for e in _get(f"/tv/{show['tmdb_id']}/season/{s['season_number']}").get("episodes") or []:
                rows.append((show["id"], s["season_number"], e["episode_number"], e.get("name"), e.get("air_date") or None))
    with db.tx() as c:
        if rows:
            c.execute("DELETE FROM show_eps WHERE show_id=?", (show["id"],))
            c.executemany("INSERT OR REPLACE INTO show_eps VALUES(?,?,?,?,?)", rows)
        # A show that has ended hardly changes.
        c.execute("UPDATE items SET eps_checked=? WHERE id=?", (int(time.time()) + (27 * 86400 if d.get("status") in ("Ended", "Canceled") else 0), show["id"]))


def fill(state):
    if not db.setting("tmdb_key"):
        return
    try:
        todo = db.all("SELECT * FROM items WHERE kind IN('movie','show') AND meta_state=0")
        for i, item in enumerate(todo):
            state.update(text="Looking up posters and descriptions", done=i + 1, total=len(todo))
            match(item)
        for show in db.all("SELECT * FROM items WHERE kind='show' AND meta_state=1 AND id IN "
                           "(SELECT parent_id FROM items WHERE meta_state=0)"):
            _episodes(show)
        for show in db.all("SELECT * FROM items WHERE kind='show' AND meta_state=1 AND tmdb_id IS NOT NULL AND COALESCE(eps_checked,0)<?", int(time.time()) - 2 * 86400):
            _all_episodes(show)
    except KeyRejected:
        log.warning("TMDB does not accept the key")
    except OSError as e:
        log.warning("TMDB is not reachable: %s", e)
