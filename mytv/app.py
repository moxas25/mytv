"""The web server: accounts, library, live TV and settings."""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import string
import sys
import threading
import time
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, address as home_name, artwork, box, combine, db, ff, flags, intro, iptv, metadata, mover, nudge, opensubs, pair, recorder, scanner, share, storage, streaming

log = logging.getLogger("mytv")
WEB = Path(__file__).resolve().parent.parent / "web"
SCREEN = "kk_screen"
COOKIE, OLD_COOKIE = "mytv", "kijkkast"  # the second one is from before version 2


def _schedule():
    """Looks for new files every half hour and refreshes playlists twice a day."""
    db.run("UPDATE playlists SET status='ok' WHERE status NOT IN ('ok','error')")
    last_scan, tried = 0, {}
    while True:
        try:
            if time.time() - last_scan > 1800:
                last_scan = time.time()
                scanner.scan()
                share.sync()
            for p in db.all("SELECT id FROM playlists WHERE status IN ('ok','error') AND COALESCE(refreshed,0) < ?", int(time.time()) - 12 * 3600):
                if time.time() - tried.get(p["id"], 0) > 3600:  # don't hammer a provider that says no
                    tried[p["id"]] = time.time()
                    iptv.refresh(p["id"])
            recorder.plan_series()
        except Exception:
            log.exception("Scheduled work")
        time.sleep(300)


@asynccontextmanager
async def lifespan(_app):
    db.init()
    pair.load()
    share.init()
    streaming.start_housekeeping()
    recorder.init()
    storage.start()
    intro.start()
    threading.Thread(target=_schedule, daemon=True).start()
    threading.Thread(target=ff.best_encoder, daemon=True).start()
    beat = asyncio.create_task(box.heartbeat())
    yield
    beat.cancel()
    recorder.close()
    streaming.stop_all()


app = FastAPI(title="MyTV", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(streaming.PlayError)
async def _play_error(_r, e):
    return JSONResponse({"detail": str(e)}, 422)


@app.exception_handler(box.BoxError)
async def _box_error(_r, e):
    return JSONResponse({"detail": str(e)}, 422)


@app.exception_handler(artwork.ArtError)
@app.exception_handler(opensubs.SubsError)
@app.exception_handler(recorder.RecordError)
@app.exception_handler(combine.CombineError)
@app.exception_handler(iptv.SourceError)
@app.exception_handler(mover.MoveError)
async def _plain_error(_r, e):
    return JSONResponse({"detail": str(e)}, 422)


@app.exception_handler(share.ShareError)
async def _share_error(_r, e):
    return JSONResponse({"detail": str(e)}, 422)


def bad(message, code=400):
    raise HTTPException(code, message)


# ---- accounts -------------------------------------------------------------

def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def check_pw(pw: str, stored: str) -> bool:
    salt, h = stored.split("$")
    return hmac.compare_digest(hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex(), h)


def _token_hash(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def _cookie(request: Request) -> str | None:
    return request.cookies.get(COOKIE) or request.cookies.get(OLD_COOKIE)


def user(request: Request) -> dict:
    t = _cookie(request)
    u = t and db.one("SELECT u.id,u.name,u.is_admin,u.avatar,u.theme FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", _token_hash(t))
    if not u:
        bad("Sign in first.", 401)
    return u


def admin(u: dict = Depends(user)) -> dict:
    if not u["is_admin"]:
        bad("Only an administrator can do this.", 403)
    return u


def _sign_in(request: Request, response: Response, uid: int):
    """Only the TV box remembers who was signed in, and screens marked as a TV (see /api/stay). Other devices sign in again when they open MyTV (see `opened` in web/lib.js)."""
    t = secrets.token_urlsafe(32)
    db.run("INSERT INTO sessions VALUES(?,?,?)", _token_hash(t), uid, int(time.time()))
    response.set_cookie(COOKIE, t, max_age=365 * 86400 if at_the_tv(request) else None, httponly=True, samesite="lax")


@app.post("/api/stay")
def stay(request: Request, response: Response, on: bool = Body(embed=True), _=Depends(user)):
    """This screen is used as a TV: it stays signed in for a year, counted from the last time it was opened."""
    response.set_cookie(COOKIE, _cookie(request), max_age=365 * 86400 if on or at_the_tv(request) else None, httponly=True, samesite="lax")
    return {"ok": True}


def _new_user(name, pw, is_admin) -> int:
    name = (name or "").strip()
    if not 1 <= len(name) <= 40:
        bad("Choose a name of up to 40 characters.")
    if len(pw or "") < 6:
        bad("Choose a password of at least 6 characters.")
    if db.val("SELECT 1 FROM users WHERE name=?", name):
        bad("That name is already taken.")
    return db.run("INSERT INTO users(name,pw,is_admin,created) VALUES(?,?,?,?)", name, hash_pw(pw), int(is_admin), int(time.time())).lastrowid


def at_the_tv(request: Request) -> bool:
    """Is this the screen of the TV box itself? Then turning it off and wifi work without signing in,
    like the buttons on a TV: without wifi there may be no other way to get in."""
    return box.ON and bool(request.client) and request.client.host == "127.0.0.1" and request.url.hostname == "localhost"


def box_user(request: Request):
    if not box.ON:
        bad("This only works on a TV box.", 404)
    if not at_the_tv(request):
        admin(user(request))


# ---- screens: who is watching here -----------------------------------------

AVATARS = "🦊🐼🦁🐯🐸🐵🐨🐰🦄🐙🦉🐳🐝🦋🌙🌈🔥⭐🚀⚽🎮🎧🎬🍿🍕🌵👑💎"


def _screen(request: Request) -> dict | None:
    """The screen this comes from, when someone set it up in Settings. It proves itself with its own cookie."""
    t = request.cookies.get(SCREEN)
    return db.one("SELECT * FROM screens WHERE token=?", _token_hash(t)) if t else None


def _is_open(request: Request, screen: dict, uid: int) -> bool:
    """May this person in without a password? Only at the TV box itself."""
    return at_the_tv(request) and bool(db.val("SELECT 1 FROM screen_open WHERE screen_id=? AND user_id=?", screen["id"], uid))


def this_screen(request: Request) -> dict:
    return _screen(request) or bad("Turn this on in Settings first.", 403)


def _screen_info(request: Request, s: dict | None, u: dict | None = None) -> dict:
    if not s or not at_the_tv(request):
        return {"ask": False, "start": None, "open": False, "people": []}
    return {"ask": bool(s["ask"]), "start": s["user_id"], "open": bool(u and _is_open(request, s, u["id"])),
            "people": db.all("SELECT u.id,u.name FROM screen_open o JOIN users u ON u.id=o.user_id WHERE o.screen_id=? ORDER BY u.id", s["id"])}


@app.post("/api/screen")
def set_screen(request: Request, response: Response, ask: bool | None = Body(None), start: int | None = Body(None), open: bool | None = Body(None), u=Depends(user)):
    """Settings of the screen someone is looking at. Whoever is signed in here can already watch here, so may also start here."""
    here = at_the_tv(request)
    if not here and (ask, start, open) != (None, None, None):
        bad("Only the TV box can start without signing in.", 403)
    if not u["is_admin"] and (ask, start) != (None, None):
        bad("Only an administrator can choose how the TV starts.", 403)
    s = _screen(request)
    if not s:
        t = secrets.token_urlsafe(32)
        sid = db.run("INSERT INTO screens(token,user_id) VALUES(?,?)", _token_hash(t), u["id"]).lastrowid
        if here:
            db.run("INSERT INTO screen_open VALUES(?,?)", sid, u["id"])
        response.set_cookie(SCREEN, t, max_age=3650 * 86400, httponly=True, samesite="lax")
        s = db.one("SELECT * FROM screens WHERE id=?", sid)
    if ask is not None:
        db.run("UPDATE screens SET ask=? WHERE id=?", int(ask), s["id"])
    if start is not None:
        if start != u["id"] and not _is_open(request, s, start):
            bad("This person first has to sign in on this screen once.")
        db.run("UPDATE screens SET user_id=? WHERE id=?", start, s["id"])
        if start == u["id"]:
            db.run("INSERT OR IGNORE INTO screen_open VALUES(?,?)", s["id"], start)
    if open is not None:
        db.run("INSERT OR IGNORE INTO screen_open VALUES(?,?)" if open else "DELETE FROM screen_open WHERE screen_id=? AND user_id=?", s["id"], u["id"])
    return _screen_info(request, db.one("SELECT * FROM screens WHERE id=?", s["id"]), u)


@app.get("/api/who")
def who_list(request: Request, s=Depends(this_screen)):
    people = db.all("SELECT u.id,u.name,u.avatar,u.is_admin,(o.user_id IS NOT NULL) open FROM users u LEFT JOIN screen_open o ON o.user_id=u.id AND o.screen_id=? ORDER BY u.id", s["id"])
    return people if at_the_tv(request) else [p | {"open": 0} for p in people]


@app.post("/api/who")
def who(request: Request, response: Response, id: int = Body(), password: str = Body(""), remember: bool = Body(False), s=Depends(this_screen)):
    u = db.one("SELECT * FROM users WHERE id=?", id) or bad("This person does not exist any more.", 404)
    if not _is_open(request, s, id):
        _check_login(request, u, password, "That password is not right.")
        if remember and at_the_tv(request):
            db.run("INSERT OR IGNORE INTO screen_open VALUES(?,?)", s["id"], id)
    if t := _cookie(request):
        db.run("DELETE FROM sessions WHERE token=?", _token_hash(t))
    _sign_in(request, response, id)
    return {"ok": True}


@app.post("/api/who/add")
def who_add(request: Request, name: str = Body(), password: str = Body(), admin_id: int = Body(), admin_password: str = Body(), _s=Depends(this_screen)):
    a = db.one("SELECT * FROM users WHERE id=? AND is_admin=1", admin_id) or bad("Choose an administrator.")
    _check_login(request, a, admin_password, "The password of the administrator is not right.")
    return {"id": _new_user(name, password, False)}


@app.post("/api/me/look")
def my_look(avatar: str | None = Body(None), theme: str | None = Body(None), u=Depends(user)):
    """My picture and my colors. An empty text goes back to the normal ones."""
    if avatar is not None:
        if avatar and avatar not in AVATARS:
            bad("Choose one of the pictures.")
        db.run("UPDATE users SET avatar=? WHERE id=?", avatar or None, u["id"])
    if theme is not None:
        if theme and not re.fullmatch(r"#[0-9a-f]{6},#[0-9a-f]{6}", theme):
            bad("This is not a color.")
        db.run("UPDATE users SET theme=? WHERE id=?", theme or None, u["id"])
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    here = at_the_tv(request)
    if not db.val("SELECT COUNT(*) FROM users"):
        return {"setup": True, "tv": here, "box": here}
    try:
        u = user(request)
        return {"user": u, "version": __version__, "tv": here, "box": here or bool(box.ON and u["is_admin"]), "screen": _screen_info(request, _screen(request), u), "avatars": list(AVATARS)}
    except HTTPException:
        return {"user": None, "tv": here, "box": here, "screen": _screen_info(request, _screen(request))}


@app.get("/api/ping")
def ping():
    return {"id": home_name.RUN_ID}


@app.get("/api/settings/address")
def get_address(request: Request, _=Depends(admin)):
    """The name of this MyTV at home, and whether it works right now."""
    name = db.setting("address", "")
    if not name:
        return {"name": "", "ok": True, "why": None, "suggestion": home_name.suggestion()}
    out = home_name.check(name, *home_name.seen(request))
    db.set_setting("address_ok", out["ok"])
    return out | {"name": name}


@app.post("/api/settings/address")
def set_address(request: Request, name: str = Body(embed=True), _=Depends(admin)):
    if not name.strip():
        db.set_setting("address", "")
        return {"name": "", "ok": True, "why": None}
    try:
        home_name.parse(name)
    except ValueError as e:
        bad(str(e))
    out = home_name.check(name.strip(), *home_name.seen(request))
    db.set_setting("address", out["name"])
    db.set_setting("address_ok", out["ok"])
    return out


@app.get("/api/address")
def address(request: Request):
    """Where other devices at home find this MyTV. Shown in the corner of the screen."""
    if not at_the_tv(request):
        user(request)
    if os.environ.get("MYTV_HOST") in ("127.0.0.1", "localhost"):
        return {"address": None}  # only this computer can get in
    return {"address": home_name.current(*home_name.seen(request))}


_setup_lock = threading.Lock()


@app.post("/api/setup")
def setup(request: Request, response: Response, name: str = Body(), password: str = Body()):
    with _setup_lock:
        if db.val("SELECT COUNT(*) FROM users"):
            bad("This server already has an administrator.", 403)
        _sign_in(request, response, _new_user(name, password, True))
    return {"ok": True}


_failed: dict[str, list[float]] = {}


def _check_login(request: Request, u: dict | None, password: str, wrong: str):
    who = request.client.host if request.client else "?"
    tries = [t for t in _failed.get(who, []) if t > time.time() - 300]
    if len(tries) >= 10:
        bad("Too many wrong passwords. Wait five minutes and try again.", 429)
    if not u or not check_pw(password, u["pw"]):
        _failed[who] = [*tries, time.time()]
        bad(wrong, 400)
    _failed.pop(who, None)


@app.post("/api/login")
def login(request: Request, response: Response, name: str = Body(), password: str = Body()):
    u = db.one("SELECT * FROM users WHERE name=?", name.strip())
    _check_login(request, u, password, "Wrong name or password.")
    _sign_in(request, response, u["id"])
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    if t := _cookie(request):
        db.run("DELETE FROM sessions WHERE token=?", _token_hash(t))
    response.delete_cookie(COOKIE)
    response.delete_cookie(OLD_COOKIE)
    return {"ok": True}


@app.post("/api/password")
def change_password(request: Request, current: str = Body(), new: str = Body(), u=Depends(user)):
    if not check_pw(current, db.val("SELECT pw FROM users WHERE id=?", u["id"])):
        bad("Your current password is not right.")
    if len(new) < 6:
        bad("Choose a password of at least 6 characters.")
    db.run("UPDATE users SET pw=? WHERE id=?", hash_pw(new), u["id"])
    db.run("DELETE FROM sessions WHERE user_id=? AND token!=?", u["id"], _token_hash(_cookie(request)))
    s = _screen(request)
    db.run("DELETE FROM screen_open WHERE user_id=? AND screen_id!=?", u["id"], s["id"] if s else 0)  # other screens ask for the new one
    return {"ok": True}


@app.get("/api/users")
def users(_=Depends(admin)):
    return db.all("SELECT id,name,is_admin FROM users ORDER BY id")


@app.post("/api/users")
def add_user(name: str = Body(), password: str = Body(), is_admin: bool = Body(False), _=Depends(admin)):
    return {"id": _new_user(name, password, is_admin)}


@app.delete("/api/users/{uid}")
def delete_user(uid: int, u=Depends(admin)):
    if uid == u["id"]:
        bad("You can't remove your own account.")
    artwork.drop_saver(uid)
    db.run("DELETE FROM collections WHERE user_id=?", uid)
    db.run("DELETE FROM users WHERE id=?", uid)
    return {"ok": True}


# ---- library --------------------------------------------------------------

CARD = """SELECT i.id,i.kind,i.title,i.year,i.season,i.episode,i.duration,i.parent_id,i.rating,i.added,i.genres,i.place,
  COALESCE(i.own_poster,i.poster,'')!='' AS poster, COALESCE(i.own_backdrop,i.backdrop,'')!='' AS backdrop, i.pv, s.pv AS show_pv,
  (i.thumb IS NOT NULL AND i.thumb!='') AS thumb, (i.logo IS NOT NULL AND i.logo!='') AS logo, s.title AS show_title,
  COALESCE(s.own_backdrop,s.backdrop,'')!='' AS show_backdrop,
  COALESCE(p.position,0) AS position, COALESCE(p.watched,0) AS watched, COALESCE(p.updated,0) AS seen_at, (f.item_id IS NOT NULL) AS fav, (w.item_id IS NOT NULL) AS listed
  FROM items i LEFT JOIN items s ON s.id=i.parent_id
  LEFT JOIN progress p ON p.item_id=i.id AND p.user_id=:u LEFT JOIN item_favs f ON f.item_id=i.id AND f.user_id=:u
  LEFT JOIN watchlist w ON w.item_id=i.id AND w.user_id=:u """


def _fresh(u) -> dict[int, list[int]]:
    """New episodes of the shows that someone follows: added after they began to watch it, or after they made it a favourite.
    What came in together with the show itself is not new."""
    out: dict[int, list[int]] = {}
    sql = """SELECT e.id,e.parent_id FROM items e JOIN items s ON s.id=e.parent_id LEFT JOIN progress p ON p.item_id=e.id AND p.user_id=:u
      LEFT JOIN (SELECT x.parent_id,MIN(y.updated) t FROM progress y JOIN items x ON x.id=y.item_id WHERE y.user_id=:u AND x.kind='episode' GROUP BY x.parent_id) b ON b.parent_id=s.id
      WHERE e.kind='episode' AND e.added>:since AND e.added>s.added+3600 AND COALESCE(p.watched,0)=0 AND COALESCE(p.position,0)=0
      AND (e.added>b.t OR EXISTS(SELECT 1 FROM item_favs f WHERE f.item_id=s.id AND f.user_id=:u)) ORDER BY e.season,e.episode"""
    for r in db.conn().execute(sql, {"u": u["id"], "since": int(time.time()) - 30 * 86400}):
        out.setdefault(r["parent_id"], []).append(r["id"])
    return out


def _continue(u) -> list[dict]:
    """What to go on with, the last one watched first: films that are not finished, and for every show the episode to watch now."""
    hidden = {r["item_id"]: r["at"] for r in db.all("SELECT item_id,at FROM cont_hidden WHERE user_id=?", u["id"])}
    found = [(c["seen_at"], c["id"], c) for c in cards("WHERE i.kind NOT IN ('show','episode') AND p.watched=0 AND p.position>30 ORDER BY p.updated DESC LIMIT 30", u)]
    for s in db.all("SELECT e.parent_id id, MAX(p.updated) t FROM progress p JOIN items e ON e.id=p.item_id WHERE p.user_id=? AND e.kind='episode' GROUP BY e.parent_id ORDER BY t DESC LIMIT 30", u["id"]):
        found.append((s["t"], s["id"], None))
    out = []
    for t, key, c in sorted(found, key=lambda x: -x[0]):
        if hidden.get(key, 0) >= t or len(out) == 20 or not (c := c or _next_episode(key, u)):
            continue
        out.append({**c, "seen_at": t, "why": "resume" if c["position"] else "new" if c.get("fresh") else "next"})
    return out


def cards(where, u, **kw):
    rows = [dict(r) for r in db.conn().execute(CARD + where, {"u": u["id"], **kw})]
    new = _fresh(u) if any(r["parent_id"] or r["kind"] == "show" for r in rows) else {}
    for r in rows:
        if r["kind"] in ("show", "episode"):
            ids = new.get(r["id"] if r["kind"] == "show" else r["parent_id"], ())
            r["fresh"] = len(ids) if r["kind"] == "show" else int(r["id"] in ids)
        r["genres"] = json.loads(r["genres"] or "[]")
        if r["kind"] == "show":
            c = db.one("SELECT COUNT(*) n, COUNT(p.item_id) w, MIN(e.id) first FROM items e LEFT JOIN progress p "
                       "ON p.item_id=e.id AND p.user_id=? AND p.watched=1 WHERE e.parent_id=?", u["id"], r["id"])
            r.update(episodes=c["n"], left=c["n"] - c["w"], watched=int(c["n"] == c["w"]), first_episode=c["first"])
    return rows


def _next_episode(show_id, u, after=None):
    """The episode to play next: after `after`, or after the last one this person watched."""
    order = "ORDER BY (i.season=0), i.season, i.episode LIMIT 1"
    if after is None:
        after = db.one("SELECT e.season,e.episode,p.watched,e.id FROM progress p JOIN items e ON e.id=p.item_id WHERE p.user_id=? "
                       "AND e.parent_id=? ORDER BY p.updated DESC LIMIT 1", u["id"], show_id)
        if after and not after["watched"]:
            return next(iter(cards("WHERE i.id=:i", u, i=after["id"])), None)
    if not after:
        return next(iter(cards(f"WHERE i.parent_id=:s {order}", u, s=show_id)), None)
    return next(iter(cards(f"WHERE i.parent_id=:s AND i.season>0 AND (i.season>:a OR (i.season=:a AND i.episode>:e)) {order}",
                           u, s=show_id, a=after["season"], e=after["episode"])), None)


def _banner(u) -> list[dict]:
    """What the big picture at the top of Home shows: things you have not seen yet, with a good picture and new first."""
    rows = cards("WHERE i.kind IN ('movie','show') AND COALESCE(p.watched,0)=0 ORDER BY COALESCE(i.own_backdrop,i.backdrop,'')!='' DESC, i.added DESC, i.id DESC LIMIT 14", u)
    rows = [r for r in rows if not r["watched"]][:6]
    for r in rows:
        r["overview"] = db.val("SELECT overview FROM items WHERE id=?", r["id"])
        ep = _next_episode(r["id"], u) if r["kind"] == "show" else None
        r["play"] = {"id": ep["id"], "label": f"Play S{ep['season']} E{ep['episode']}"} if ep else {"id": r["id"], "label": "Resume" if r["position"] else "Play"}
    return rows


def _by_genre(u) -> list[dict]:
    """A row for each of the genres you have most of."""
    names = [r["name"] for r in db.all("SELECT g.value name, COUNT(*) n FROM items i, json_each(i.genres) g WHERE i.kind IN ('movie','show') AND i.genres LIKE '[%' "
                                       "GROUP BY g.value HAVING n>=5 ORDER BY n DESC LIMIT 5")]
    return [{"name": n, "items": cards("WHERE i.kind IN ('movie','show') AND i.genres LIKE '[%' AND EXISTS(SELECT 1 FROM json_each(i.genres) WHERE value=:g) ORDER BY RANDOM() LIMIT 24", u, g=n)} for n in names]


def _by_place(u) -> list[dict]:
    """A row for each category: the folders that films and shows are in."""
    rows = db.all("SELECT MIN(place) place, COUNT(*) n FROM items WHERE kind IN ('movie','show') AND place!='' GROUP BY place COLLATE NOCASE HAVING n>1 ORDER BY n DESC LIMIT 10")
    return [{"name": r["place"].split("/")[-1], "place": r["place"], "items": cards("WHERE i.kind IN ('movie','show') AND i.place=:p COLLATE NOCASE ORDER BY i.title COLLATE NOCASE LIMIT 24", u, p=r["place"])}
            for r in sorted(rows, key=lambda r: r["place"].lower())]


@app.get("/api/home")
def home(u=Depends(user)):
    cont = _continue(u)
    new = []
    for ids in _fresh(u).values():
        first = cards("WHERE i.id=:i", u, i=ids[0])[0]
        new.append({**first, "count": len(ids)})
    new.sort(key=lambda c: -c["added"])
    favs = _channels(u, fav=True, limit=30)
    recent = _channels(u, recent=True, limit=12)
    on_now = favs + [c for c in recent if c["id"] not in {f["id"] for f in favs}]
    if not on_now:
        on_now = _channels(u, limit=12)
    return {"continue": cont, "new": new, "channels": on_now, "banner": _banner(u), "genres": _by_genre(u), "places": _by_place(u),
            "movies": cards("WHERE i.kind='movie' ORDER BY i.added DESC, i.id DESC LIMIT 24", u),
            "shows": cards("WHERE i.kind='show' ORDER BY (SELECT MAX(added) FROM items e WHERE e.parent_id=i.id) DESC LIMIT 24", u),
            "recordings": cards("WHERE i.kind='recording' ORDER BY i.added DESC LIMIT 24", u),
            "watchlist": _watchlist(u, 24, False), "collections": _collections(u),
            "favs": cards("WHERE f.item_id IS NOT NULL ORDER BY i.title COLLATE NOCASE", u),
            "libraries": db.val("SELECT COUNT(*) FROM libraries WHERE kind IN ('movies','shows') OR EXISTS(SELECT 1 FROM shared) OR EXISTS(SELECT 1 FROM recordings)"), "playlists": db.val("SELECT COUNT(*) FROM playlists")}


SORTS = {"title": "i.title COLLATE NOCASE", "added": "i.added DESC, i.id DESC", "year": "i.year DESC, i.title", "rating": "i.rating DESC, i.title"}


@app.get("/api/browse/{kind}")
def browse(kind: str, sort: str = "title", u=Depends(user)):
    if kind not in ("movie", "show", "all"):
        bad("Unknown kind.", 404)
    return cards(f"WHERE (i.kind=:k OR (:k='all' AND i.kind IN ('movie','show'))) ORDER BY {SORTS.get(sort, SORTS['title'])}", u, k=kind)


@app.get("/api/search")
def search(q: str, only: str = "", u=Depends(user)):
    q = q.strip()
    if not q:
        return {"items": [], "channels": [], "programmes": []}
    like = "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"
    now = int(time.time())
    kinds = {"movie": "AND i.kind='movie'", "show": "AND i.kind IN ('show','episode')"}.get(only)
    if kinds:
        return {"items": cards(f"WHERE i.title LIKE :q ESCAPE '\\' {kinds} ORDER BY i.kind='episode', i.title LIMIT 60", u, q=like), "channels": [], "programmes": []}
    return {"items": [] if only == "live" else cards("WHERE i.title LIKE :q ESCAPE '\\' ORDER BY i.kind='episode', i.title LIMIT 60", u, q=like),
            "channels": _channels(u, q=q, limit=40),
            "programmes": db.all(f"SELECT g.title,g.subtitle,g.start,g.stop,c.id channel_id,c.name channel,c.logo,{flags.OF_CHANNEL} flag FROM programmes g JOIN channels c "
                                 "ON c.playlist_id=g.playlist_id AND c.epg_id=g.epg_id WHERE g.title LIKE ? ESCAPE '\\' AND g.stop>? "
                                 "ORDER BY g.start LIMIT 40", like, now)}


def _item(iid) -> dict:
    return db.one("SELECT * FROM items WHERE id=?", iid) or bad("This title is not in the library any more.", 404)


@app.get("/api/items/{iid}")
def item(iid: int, u=Depends(user)):
    it = _item(iid)
    out = cards("WHERE i.id=:i", u, i=iid)[0]
    out.update(overview=it["overview"], genres=json.loads(it["genres"] or "[]"))
    if it["kind"] in ("movie", "show"):
        out["art_from"] = {w: artwork.source(it, w) for w in artwork.WHICH}
    if it["kind"] == "show":
        out["list"] = cards("WHERE i.parent_id=:i ORDER BY (i.season=0), i.season, i.episode", u, i=iid)
        texts = {r["id"]: r["overview"] for r in db.all("SELECT id,overview FROM items WHERE parent_id=?", iid)}
        for e in out["list"]:
            e["overview"] = texts.get(e["id"])
        out["next"] = _next_episode(iid, u) or (out["list"][0] if out["list"] else None)
        have, today = {(e["season"], e["episode"]) for e in out["list"]}, time.strftime("%Y-%m-%d")
        rest = [e for e in db.all("SELECT season,episode,title,air FROM show_eps WHERE show_id=? ORDER BY season,episode", iid) if (e["season"], e["episode"]) not in have]
        out["missing"] = [e for e in rest if e["air"] and e["air"] < today]
        out["coming"] = min((e for e in rest if e["air"] and e["air"] >= today), key=lambda e: e["air"], default=None)
        if out["next"]:
            intro.want(_item(out["next"]["id"]))
    else:
        p = json.loads(it["probe"])
        out.update(video=p["video"], audio=[{**a, "language": scanner.LANGS.get(a["lang"], a["lang"])} for a in p["audio"]],
                   subs=[{"label": s["label"], "lang": s["lang"], "found": s.get("found")} for s in scanner.subtitles(it)], size=it["size"], file=Path(it["path"]).name)
        if it["kind"] == "episode":
            out["next"] = _next_episode(it["parent_id"], u, it)
            out["prefs"] = db.one("SELECT audio,subs FROM show_prefs WHERE user_id=? AND show_id=?", u["id"], it["parent_id"]) or {"audio": None, "subs": None}
            out["intro"] = _intro(it)
    out["continuing"] = any((c["parent_id"] if c["kind"] == "episode" else c["id"]) == iid for c in _continue(u))
    return out


def _intro(it) -> dict | None:
    """Where the opening of an episode is. None: still looking."""
    if it["kind"] != "episode":
        return {"start": None, "end": None}
    return None if it["intro_state"] is None else {"start": it["intro_start"], "end": it["intro_end"]}


@app.get("/api/items/{iid}/intro")
def item_intro(iid: int, _=Depends(user)):
    it = _item(iid)
    intro.want(it)
    return {"intro": _intro(it)}


@app.post("/api/items/{iid}/prefs")
def item_prefs(iid: int, audio: str | None = Body(None), subs: str | None = Body(None), u=Depends(user)):
    """The language someone chose while watching an episode, for the whole show."""
    it = _item(iid)
    if it["kind"] != "episode":
        bad("Only for episodes.")
    db.run("INSERT INTO show_prefs VALUES(?,?,?,?) ON CONFLICT(user_id,show_id) DO UPDATE SET audio=COALESCE(excluded.audio,audio),subs=COALESCE(excluded.subs,subs)",
           u["id"], it["parent_id"], audio and audio[:200], None if subs is None else subs[:200])
    return {"ok": True}


@app.post("/api/items/{iid}/hide")
def item_hide(iid: int, u=Depends(user)):
    """Takes a film or show off "Continue watching". Watching it again brings it back."""
    it = _item(iid)
    db.run("INSERT INTO cont_hidden VALUES(?,?,?) ON CONFLICT(user_id,item_id) DO UPDATE SET at=excluded.at", u["id"], it["parent_id"] if it["kind"] == "episode" else iid, int(time.time()))
    return {"ok": True}


@app.get("/api/history")
def history(before: int | None = None, u=Depends(user)):
    """What someone watched, the last one first."""
    rows = cards("WHERE p.played IS NOT NULL AND p.played<:b AND i.kind!='show' ORDER BY p.played DESC LIMIT 60", u, b=before or 1 << 40)
    when = {r["item_id"]: r["played"] for r in db.all("SELECT item_id,played FROM progress WHERE user_id=? AND played IS NOT NULL", u["id"])}
    return [{**r, "played": when[r["id"]]} for r in rows]


@app.delete("/api/history")
def forget_all(u=Depends(user)):
    db.run("UPDATE progress SET played=NULL WHERE user_id=?", u["id"])
    return {"ok": True}


@app.delete("/api/history/{iid}")
def forget(iid: int, u=Depends(user)):
    db.run("UPDATE progress SET played=NULL WHERE user_id=? AND item_id=?", u["id"], iid)
    return {"ok": True}


@app.get("/api/items/{iid}/image/{which}")
def image(iid: int, which: str, small: bool = False, _=Depends(user)):
    if which not in ("poster", "backdrop", "thumb", "logo"):
        bad("Unknown image.", 404)
    it = _item(iid)
    p = it[which]
    if (own := it.get(artwork.WHICH.get(which))) and os.path.exists(own):
        p = own
    if not p or not os.path.exists(p):
        bad("No image.", 404)
    if small and which == "backdrop":  # rows with many large pictures are heavy for a mini PC
        s = db.IMAGES / f"small-{iid}-{int(os.path.getmtime(p))}.jpg"
        if not s.exists():
            tmp = s.with_suffix(f".{secrets.token_hex(4)}.jpg")
            ff.run(["-loglevel", "error", "-y", "-i", str(p), "-frames:v", "1", "-vf", "scale=560:-2", "-q:v", "4", str(tmp)], timeout=30)
            if tmp.exists():
                tmp.replace(s)
        p = s if s.exists() else p
    return FileResponse(p, headers={"Cache-Control": "private, max-age=3600"})


async def _picture(request: Request) -> bytes:
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > artwork.MOST:
            bad("This picture is too big. The limit is 30 MB.", 413)
    return bytes(data)


def _dressable(iid: int, which: str) -> int:
    if which not in artwork.WHICH:
        bad("Unknown image.", 404)
    if _item(iid)["kind"] not in ("movie", "show"):
        bad("Only films and shows have a poster and a banner.")
    return iid


def _art_now(iid: int) -> dict:
    it = _item(iid)
    return {"pv": it["pv"], "art_from": {w: artwork.source(it, w) for w in artwork.WHICH}}


@app.put("/api/items/{iid}/art/{which}", dependencies=[Depends(admin)])
async def art_upload(iid: int, which: str, request: Request):
    await asyncio.to_thread(_dressable, iid, which)
    await asyncio.to_thread(artwork.save, iid, which, await _picture(request))
    return await asyncio.to_thread(_art_now, iid)


@app.post("/api/items/{iid}/art/{which}", dependencies=[Depends(admin)])
def art_link(iid: int, which: str, url: str = Body(embed=True)):
    _dressable(iid, which)
    artwork.save(iid, which, artwork.fetch(url))
    return _art_now(iid)


@app.delete("/api/items/{iid}/art/{which}", dependencies=[Depends(admin)])
def art_remove(iid: int, which: str):
    artwork.remove(_dressable(iid, which), which)
    return _art_now(iid)


@app.get("/api/items/{iid}/file")
def item_file(iid: int, _=Depends(user)):
    it = _item(iid)
    if it["kind"] == "show" or not os.path.exists(it["path"]):
        bad("The file is not there any more.", 404)
    types = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm"}
    return FileResponse(it["path"], media_type=types.get(Path(it["path"]).suffix.lower(), "application/octet-stream"))


@app.get("/api/items/{iid}/subs/{n}.vtt")
def subs(iid: int, n: int, offset: float = 0, _=Depends(user)):
    text = scanner.subtitle_vtt(_item(iid), n, offset)
    if text is None:
        bad("These subtitles can't be read.", 404)
    return PlainTextResponse(text, media_type="text/vtt")


@app.post("/api/items/{iid}/play")
def play(iid: int, start: float = Body(0), audio: int | None = Body(None), quality: str = Body("original"),
         force: bool = Body(False), caps: dict = Body({}), old: str | None = Body(None), _=Depends(user)):
    it = _item(iid)
    if it["kind"] == "show":
        bad("Choose an episode to play.")
    return streaming.play_file(it, start, audio, quality, force, caps, old)


@app.post("/api/items/{iid}/progress")
def progress(iid: int, position: float = Body(embed=True), u=Depends(user)):
    it = _item(iid)
    d = it["duration"] or 0
    done = d > 0 and position >= d * 0.92
    db.run("INSERT INTO progress(user_id,item_id,position,watched,updated,played) VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,item_id) DO UPDATE SET position=excluded.position,"
           "watched=MAX(excluded.watched, CASE WHEN excluded.position>30 THEN 0 ELSE watched END),updated=excluded.updated,played=excluded.played",
           u["id"], iid, 0 if done else max(0, position), int(done), int(time.time()), int(time.time()))
    return {"watched": done}


@app.post("/api/items/{iid}/watched")
def watched(iid: int, watched: bool = Body(embed=True), u=Depends(user)):
    it = _item(iid)
    ids = [r["id"] for r in db.all("SELECT id FROM items WHERE parent_id=?", iid)] if it["kind"] == "show" else [iid]
    for i in ids:
        if watched:
            db.run("INSERT INTO progress(user_id,item_id,position,watched,updated) VALUES(?,?,0,1,?) ON CONFLICT(user_id,item_id) DO UPDATE SET position=0,watched=1,updated=excluded.updated",
                   u["id"], i, int(time.time()))
        else:
            db.run("DELETE FROM progress WHERE user_id=? AND item_id=?", u["id"], i)
    return {"ok": True}


@app.post("/api/items/{iid}/fav")
def fav_item(iid: int, on: bool = Body(embed=True), u=Depends(user)):
    _item(iid)
    db.run("INSERT OR IGNORE INTO item_favs VALUES(?,?)" if on else "DELETE FROM item_favs WHERE user_id=? AND item_id=?", u["id"], iid)
    return {"ok": True}


# ---- watchlist and collections

def _watchlist(u, limit=1000, all_of_it=True):
    """Newest first. On Home, what is already watched makes room."""
    rest = "" if all_of_it else " AND NOT (i.kind='movie' AND COALESCE(p.watched,0))"
    return cards(f"WHERE w.item_id IS NOT NULL{rest} ORDER BY w.added DESC, i.id DESC LIMIT {limit}", u)


@app.get("/api/watchlist")
def watchlist(u=Depends(user)):
    return _watchlist(u)


@app.post("/api/items/{iid}/list")
def list_item(iid: int, on: bool = Body(embed=True), u=Depends(user)):
    if _item(iid)["kind"] not in ("movie", "show"):
        bad("Only films and shows can be on your watchlist.")
    if on:
        db.run("INSERT OR IGNORE INTO watchlist VALUES(?,?,?)", u["id"], iid, int(time.time()))
    else:
        db.run("DELETE FROM watchlist WHERE user_id=? AND item_id=?", u["id"], iid)
    return {"ok": True}


IN_COLLECTION = {"added": "ci.added, i.id", "year": "i.year IS NULL, i.year, i.title COLLATE NOCASE", "title": "i.title COLLATE NOCASE"}


def _collection(cid: int, u) -> dict:
    """Everyone has their own. Those of someone else do not exist for you, also not for an administrator."""
    return db.one("SELECT * FROM collections WHERE id=? AND user_id=?", cid, u["id"]) or bad("This collection is gone.", 404)


def _in(c: dict, u, limit=1000) -> list[dict]:
    ids = [r["id"] for r in db.all(f"SELECT i.id FROM collection_items ci JOIN items i ON i.id=ci.item_id WHERE ci.collection_id=? ORDER BY {IN_COLLECTION.get(c['sort'], IN_COLLECTION['added'])} LIMIT ?", c["id"], limit)]
    found = {r["id"]: r for r in cards(f"WHERE i.id IN ({','.join(map(str, ids))})", u)} if ids else {}
    return [found[i] for i in ids]


def _collections(u) -> list[dict]:
    """For the overview: the name, how many, and four to show."""
    count = {r["collection_id"]: r["n"] for r in db.all("SELECT collection_id,COUNT(*) n FROM collection_items GROUP BY collection_id")}
    return [{"id": c["id"], "name": c["name"], "count": count.get(c["id"], 0), "items": _in(c, u, 4)} for c in db.all("SELECT * FROM collections WHERE user_id=? ORDER BY name COLLATE NOCASE", u["id"])]


def _name(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:80] or bad("Give the collection a name.")


@app.get("/api/collections")
def collections(item: int | None = None, u=Depends(user)):
    out = _collections(u)
    if item is not None:
        have = {r["collection_id"] for r in db.all("SELECT collection_id FROM collection_items WHERE item_id=?", item)}
        out = [{**c, "has": c["id"] in have} for c in out]
    return out


@app.post("/api/collections")
def new_collection(name: str = Body(), item: int | None = Body(None), u=Depends(user)):
    name = _name(name)
    if db.val("SELECT 1 FROM collections WHERE name=? COLLATE NOCASE AND user_id=?", name, u["id"]):
        bad("There already is a collection with this name.")
    cid = db.run("INSERT INTO collections(name,user_id,created) VALUES(?,?,?)", name, u["id"], int(time.time())).lastrowid
    if item is not None:
        collection_put(cid, [item], True, u)
    return {"id": cid}


@app.get("/api/collections/{cid}")
def collection(cid: int, u=Depends(user)):
    c = _collection(cid, u)
    return {"id": cid, "name": c["name"], "sort": c["sort"], "items": _in(c, u)}


@app.post("/api/collections/{cid}")
def change_collection(cid: int, name: str | None = Body(None), sort: str | None = Body(None), u=Depends(user)):
    _collection(cid, u)
    if name is not None:
        name = _name(name)
        if db.val("SELECT 1 FROM collections WHERE name=? COLLATE NOCASE AND id!=? AND user_id=?", name, cid, u["id"]):
            bad("There already is a collection with this name.")
        db.run("UPDATE collections SET name=? WHERE id=?", name, cid)
    if sort in IN_COLLECTION:
        db.run("UPDATE collections SET sort=? WHERE id=?", sort, cid)
    return {"ok": True}


@app.post("/api/collections/{cid}/items")
def collection_put(cid: int, items: list[int] = Body(), on: bool = Body(), u=Depends(user)):
    _collection(cid, u)
    for iid in items[:1000]:
        if on and _item(iid)["kind"] in ("movie", "show"):
            db.run("INSERT OR IGNORE INTO collection_items VALUES(?,?,?)", cid, iid, int(time.time()))
        elif not on:
            db.run("DELETE FROM collection_items WHERE collection_id=? AND item_id=?", cid, iid)
    return {"ok": True}


@app.delete("/api/collections/{cid}")
def drop_collection(cid: int, u=Depends(user)):
    _collection(cid, u)
    db.run("DELETE FROM collections WHERE id=?", cid)
    return {"ok": True}


SAVERS = ("films", "own", "both")


@app.get("/api/saver")
def saver(u=Depends(user)):
    """What someone's screensaver shows, and their own pictures."""
    return {"source": db.val("SELECT saver FROM users WHERE id=?", u["id"]) or "films", "pics": [r["id"] for r in db.all("SELECT id FROM saver_pics WHERE user_id=? ORDER BY id DESC", u["id"])]}


@app.post("/api/saver")
def set_saver(source: str = Body(embed=True), u=Depends(user)):
    if source not in SAVERS:
        bad("Unknown choice.")
    db.run("UPDATE users SET saver=? WHERE id=?", source, u["id"])
    return {"ok": True}


@app.put("/api/saver")
async def saver_upload(request: Request, u=Depends(user)):
    data = await _picture(request)
    return {"id": await asyncio.to_thread(artwork.add_saver, u["id"], data)}


@app.get("/api/saver/{pid}")
def saver_picture(pid: int, small: bool = False, u=Depends(user)):
    f = db.val("SELECT file FROM saver_pics WHERE id=? AND user_id=?", pid, u["id"])
    p = f and db.SAVER / (f"small-{f}" if small else f)
    if not p or not p.exists():
        bad("This picture is gone.", 404)
    return FileResponse(p, headers={"Cache-Control": "private, max-age=86400"})


@app.delete("/api/saver/{pid}")
def saver_drop(pid: int, u=Depends(user)):
    artwork.drop_saver(u["id"], pid)
    return {"ok": True}


@app.get("/api/backdrops")
def backdrops(_=Depends(user)):
    """The banners, for the screensaver."""
    return db.all("SELECT id,title,year,pv FROM items WHERE kind IN ('movie','show') AND COALESCE(own_backdrop,backdrop,'')!='' ORDER BY RANDOM() LIMIT 40")


# ---- subtitles from OpenSubtitles

def _playable(iid: int) -> dict:
    it = _item(iid)
    if it["kind"] not in ("movie", "episode"):
        bad("Choose a film or an episode.")
    return it


@app.get("/api/opensubs")
def opensubs_ready(_=Depends(user)):
    return {"ready": bool(db.setting("os_key", "")), "languages": opensubs.LANGS}


@app.get("/api/items/{iid}/findsubs")
def find_subs(iid: int, lang: str, _=Depends(admin)):
    it = _playable(iid)
    have = {r["file_id"] for r in db.all("SELECT file_id FROM found_subs WHERE item_id=?", iid)}
    return [{**s, "have": s["file_id"] in have} for s in opensubs.search(it, lang)]


@app.post("/api/items/{iid}/findsubs")
def get_subs(iid: int, file_id: int = Body(), lang: str = Body(), _=Depends(admin)):
    it = _playable(iid)
    got = opensubs.fetch(it, file_id, lang)
    subs = [{"label": s["label"], "lang": s["lang"], "found": s.get("found")} for s in scanner.subtitles(it)]
    return {"subs": subs, "at": next((i for i, s in enumerate(subs) if s["found"] == got["id"]), -1), "left": got["left"]}


@app.delete("/api/findsubs/{sid}")
def drop_subs(sid: int, _=Depends(admin)):
    opensubs.remove(sid)
    return {"ok": True}


@app.post("/api/settings/opensubs")
def save_opensubs(key: str = Body(""), name: str = Body(""), password: str = Body(""), _=Depends(admin)):
    key, name = key.strip() or db.setting("os_key", ""), name.strip()
    password = password or (db.setting("os_pass", "") if name == db.setting("os_user", "") else "")
    if not key:
        bad("Enter your key.")
    if name and not password:
        bad("Enter the password of your OpenSubtitles account too, or leave the name empty.")
    opensubs.check(key, name, password)
    for k, v in (("os_key", key), ("os_user", name), ("os_pass", password if name else "")):
        db.set_setting(k, v)
    return {"ok": True}


@app.delete("/api/settings/opensubs")
def forget_opensubs(_=Depends(admin)):
    for k in ("os_key", "os_user", "os_pass"):
        db.set_setting(k, "")
    return {"ok": True}


# ---- reminders

@app.get("/api/reminders")
def reminders(u=Depends(user)):
    now = int(time.time())
    db.run("DELETE FROM reminders WHERE stop<?", now)
    return {"now": now, "list": db.all("SELECT r.id,r.channel_id,r.title,r.start,r.stop,c.name AS channel FROM reminders r JOIN channels c ON c.id=r.channel_id WHERE r.user_id=? ORDER BY r.start", u["id"])}


@app.post("/api/reminders")
def remind(channel_id: int = Body(), title: str = Body(), start: int = Body(), stop: int = Body(), u=Depends(user)):
    if not db.val("SELECT 1 FROM channels WHERE id=?", channel_id):
        bad("This channel is gone.", 404)
    if not start < stop or stop < time.time():
        bad("This programme is already over.")
    if db.val("SELECT COUNT(*) FROM reminders WHERE user_id=?", u["id"]) >= 200:
        bad("You have 200 reminders. Remove some first.")
    db.run("INSERT OR IGNORE INTO reminders(user_id,channel_id,title,start,stop) VALUES(?,?,?,?,?)", u["id"], channel_id, title[:200], start, stop)
    return {"ok": True}


@app.delete("/api/reminders/{rid}")
def forget_reminder(rid: int, u=Depends(user)):
    db.run("DELETE FROM reminders WHERE id=? AND user_id=?", rid, u["id"])
    return {"ok": True}


@app.post("/api/items/{iid}/match")
def rematch(iid: int, title: str = Body(), year: int | None = Body(None), _=Depends(admin)):
    if not title.strip():
        bad("Enter a title.")
    if _item(iid)["kind"] in ("shared", "recording"):
        bad("Move this video to Films or Shows first.")
    if _item(iid)["kind"] == "episode":
        bad("Change the title on the show instead.")
    db.run("UPDATE items SET title=?,year=? WHERE id=?", title.strip(), year, iid)
    if not db.setting("tmdb_key"):
        return {"found": None}
    try:
        found = metadata.match(_item(iid))
    except metadata.KeyRejected:
        bad("TMDB does not accept your key. Check it in Settings.")
    except OSError:
        bad("TMDB is not reachable right now. The new title is saved.")
    if found:
        scanner.scan_soon()  # fetches episode names for shows
    return {"found": found}


# ---- live TV --------------------------------------------------------------

def _channels(u, group=None, q=None, fav=False, recent=False, offset=0, limit=60, folder=None):
    where, args = [], []
    if folder:
        where.append("c.playlist_id=?")
        args.append(folder)
    if group:
        where.append("c.grp=?")
        args.append(group)
    for word in (q or "").split():
        where.append("c.name LIKE ? ESCAPE '\\'")
        args.append("%" + re.sub(r"([%_\\])", r"\\\1", word) + "%")
    if fav:
        where.append("f.channel_id IS NOT NULL")
    if recent:
        where.append("r.channel_id IS NOT NULL")
    order = "r.watched DESC" if recent else "c.playlist_id, c.position"
    rows = db.all(f"SELECT c.id,c.name,c.number,c.grp,c.logo,c.epg_id,c.playlist_id,{flags.OF_CHANNEL} flag,(f.channel_id IS NOT NULL) fav FROM channels c "
                  f"LEFT JOIN channel_favs f ON f.channel_id=c.id AND f.user_id=? LEFT JOIN channel_recent r ON r.channel_id=c.id AND r.user_id=? "
                  f"{'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY {order} LIMIT ? OFFSET ?",
                  u["id"], u["id"], *args, min(limit, 200), offset)
    now = int(time.time())
    for c in rows:
        pid, epg = c.pop("playlist_id"), c.pop("epg_id")
        p = db.all("SELECT title,subtitle,descr,start,stop FROM programmes WHERE playlist_id=? AND epg_id=? AND stop>? ORDER BY start LIMIT 2",
                   pid, epg, now) if epg else []
        c["now"] = p[0] if p and p[0]["start"] <= now else None
        c["next"] = (p[1] if len(p) > 1 else None) if c["now"] else (p[0] if p else None)
    return rows


@app.get("/api/live/groups")
def groups(folder: int | None = None, _=Depends(user)):
    return flags.categories(folder)


@app.get("/api/live/folders")
def live_folders(_=Depends(user)):
    """One folder for every IPTV list in Settings."""
    return flags.folders()


@app.post("/api/live/folders/flag")
def set_folder_flag(id: int = Body(), flag: str | None = Body(None), _=Depends(admin)):
    if flag and flag not in flags.all_flags():
        bad("This flag does not exist.")
    flags.put_folder(id, flag)
    return {"ok": True}


@app.post("/api/live/folders/flags")
def fill_folder_flags(_=Depends(admin)):
    return {"filled": flags.fill("folders")}


@app.post("/api/live/groups/flag")
def set_flag(name: str = Body(), flag: str | None = Body(None), _=Depends(admin)):
    if flag and flag not in flags.all_flags():
        bad("This flag does not exist.")
    flags.put(name, flag)
    return {"ok": True}


@app.post("/api/live/groups/flags")
def fill_flags(_=Depends(admin)):
    return {"filled": flags.fill("categories")}


@app.get("/flags/{code}.svg")
def flag(code: str):
    svg = flags.all_flags().get(code) or bad("Not found.", 404)
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/api/flags")
def flag_codes(_=Depends(user)):
    return list(flags.all_flags())


@app.get("/api/live/channels")
def channels(group: str | None = None, q: str | None = None, fav: bool = False, folder: int | None = None, offset: int = 0, limit: int = 60, u=Depends(user)):
    return _channels(u, group, q, fav, offset=offset, limit=limit, folder=folder)


@app.get("/api/live/guide")
def guide(start: int, hours: int = 4, group: str | None = None, fav: bool = False, folder: int | None = None, offset: int = 0, limit: int = 40, u=Depends(user)):
    rows = _channels(u, group, None, fav, offset=offset, limit=limit, folder=folder)
    end = start + min(hours, 24) * 3600
    for c in rows:
        c["programmes"] = db.all("SELECT g.title,g.subtitle,g.ep,g.descr,g.category,g.start,g.stop FROM programmes g JOIN channels c ON c.playlist_id=g.playlist_id "
                                 "AND c.epg_id=g.epg_id WHERE c.id=? AND g.stop>? AND g.start<? ORDER BY g.start", c["id"], start, end)
    return rows


@app.get("/api/live/last")
def last_channel(u=Depends(user)):
    """The channel this person watched last, for screens that start with live TV."""
    return {"id": db.val("SELECT channel_id FROM channel_recent WHERE user_id=? ORDER BY watched DESC LIMIT 1", u["id"])}


@app.get("/api/live/channels/{cid}")
def channel(cid: int, u=Depends(user)):
    c = db.one(f"SELECT c.id,c.name,c.number,c.grp,c.logo,c.playlist_id,c.epg_id,{flags.OF_CHANNEL} flag FROM channels c WHERE c.id=?", cid) or bad("This channel is gone.", 404)
    pid, epg = c.pop("playlist_id"), c.pop("epg_id")
    c["programmes"] = db.all("SELECT title,subtitle,ep,descr,start,stop FROM programmes WHERE playlist_id=? AND epg_id=? AND stop>? ORDER BY start LIMIT 12",
                             pid, epg, int(time.time()))
    c["fav"] = bool(db.val("SELECT 1 FROM channel_favs WHERE user_id=? AND channel_id=?", u["id"], cid))
    return c


@app.post("/api/live/channels/{cid}/play")
def play_channel(cid: int, quality: str = Body("original"), force: bool = Body(False), caps: dict = Body({}),
                 old: str | None = Body(None), u=Depends(user)):
    if old:  # let go of the previous channel first: many subscriptions allow one stream at a time
        streaming.stop(old)
    ch = db.one("SELECT * FROM channels WHERE id=?", cid) or bad("This channel is gone. Refresh the playlist in Settings.", 404)
    out = streaming.play_channel(ch, quality, force, caps)
    db.run("INSERT INTO channel_recent VALUES(?,?,?) ON CONFLICT(user_id,channel_id) DO UPDATE SET watched=excluded.watched", u["id"], cid, int(time.time()))
    return out


@app.post("/api/live/channels/{cid}/fav")
def fav_channel(cid: int, on: bool = Body(embed=True), u=Depends(user)):
    if on and not db.val("SELECT 1 FROM channels WHERE id=?", cid):
        bad("This channel is gone.", 404)
    db.run("INSERT OR IGNORE INTO channel_favs VALUES(?,?)" if on else "DELETE FROM channel_favs WHERE user_id=? AND channel_id=?", u["id"], cid)
    return {"ok": True}


# ---- recordings -----------------------------------------------------------

@app.get("/api/recordings")
def recordings(u=Depends(user)):
    return {**recorder.listing(u), "moving": mover.moving}


@app.get("/api/recordings/marks")
def recording_marks(_=Depends(user)):
    return recorder.marks()


@app.post("/api/recordings")
def record(channel_id: int = Body(), start: int = Body(), stop: int = Body(), title: str = Body(""), subtitle: str | None = Body(None),
           descr: str | None = Body(None), guide: bool = Body(False), ep: str | None = Body(None), u=Depends(admin)):
    ch = db.one("SELECT * FROM channels WHERE id=?", channel_id) or bad("This channel is gone.", 404)
    return recorder.plan(ch, u["id"], start, stop, title[:200], subtitle, descr, guide, ep if ep and re.fullmatch(r"S\d{2,4}E\d{2,4}", ep) else None)


def _recording(rid) -> dict:
    return db.one("SELECT * FROM recordings WHERE id=?", rid) or bad("This recording is gone.", 404)


@app.post("/api/recordings/{rid}/stop")
def record_stop(rid: int, _=Depends(admin)):
    recorder.stop(_recording(rid)["id"])
    return {"ok": True}


@app.delete("/api/recordings/{rid}")
def record_delete(rid: int, _=Depends(admin)):
    recorder.delete(_recording(rid))
    return {"ok": True}


@app.get("/api/series")
def series(u=Depends(user)):
    return recorder.series_list(u)


@app.post("/api/series")
def follow_series(channel_id: int = Body(), title: str = Body(), u=Depends(admin)):
    ch = db.one("SELECT * FROM channels WHERE id=?", channel_id) or bad("This channel is gone.", 404)
    return recorder.follow(ch, u["id"], title[:200])


@app.delete("/api/series/{sid}")
def unfollow_series(sid: int, _=Depends(admin)):
    db.one("SELECT 1 FROM series WHERE id=?", sid) or bad("This show is not recorded any more.", 404)
    recorder.unfollow(sid)
    return {"ok": True}


# ---- moving to films or shows ---------------------------------------------

def _movable(iid) -> dict:
    it = _item(iid)
    if it["kind"] not in ("shared", "recording"):
        bad("Only shared videos and recordings can be moved.")
    return it


@app.get("/api/items/{iid}/move")
def move_options(iid: int, _=Depends(admin)):
    return {"guess": mover.suggest(_movable(iid)), "shows": [r["title"] for r in db.all("SELECT title FROM items WHERE kind='show' ORDER BY title")],
            "libraries": db.all("SELECT id,name,kind,path FROM libraries WHERE kind IN ('movies','shows') ORDER BY id")}


@app.post("/api/items/{iid}/move")
def move_item(iid: int, library_id: int = Body(), title: str = Body(), year: int | None = Body(None), season: int | None = Body(None),
              episode: int | None = Body(None), name: str = Body(""), _=Depends(admin)):
    lib = db.one("SELECT * FROM libraries WHERE id=? AND kind IN ('movies','shows')", library_id) or bad("Choose a folder.")
    mover.start(_movable(iid), lib, title, year, season, episode, name)
    return {"ok": True}


# ---- streams --------------------------------------------------------------

@app.get("/api/stream/{vid}/{name}")
async def stream(vid: str, name: str, _=Depends(user)):
    s = streaming.touch(vid)
    if not s:
        bad("This stream has ended.", 404)
    if name == "index.m3u8":
        try:
            text = s.playlist_text()
        except OSError:
            bad("Not ready yet.", 404)
        return Response(text, media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})
    m = re.fullmatch(r"s(\d{5})\.(ts|m4s)|init\.mp4", name)
    if not m:
        bad("Not found.", 404)
    if m[1]:
        s.last_seg = int(m[1])
    path = s.dir / name
    for _i in range(50):
        if path.exists():
            break
        await asyncio.sleep(0.1)
    else:
        bad("This part is gone.", 404)
    return FileResponse(path, media_type="video/mp2t" if name.endswith(".ts") else "video/mp4", headers={"Cache-Control": "no-store"})


@app.post("/api/stream/{vid}/alive")
def alive(vid: str, _=Depends(user)):
    return {"alive": bool(streaming.touch(vid))}


@app.post("/api/stream/{vid}/stop")
def stop_stream(vid: str, _=Depends(user)):
    streaming.stop(vid)
    return {"ok": True}


# ---- sharing --------------------------------------------------------------

def sender(request: Request) -> int:
    """Someone who may send files: an administrator, or a phone with the key from the QR code of one."""
    owner = share.key_owner(request.headers.get("x-share-key"))
    if owner is not None and db.val("SELECT is_admin FROM users WHERE id=?", owner):
        return owner
    try:
        return admin(user(request))["id"]
    except HTTPException as e:
        if e.status_code == 403:
            raise
        bad("This link has expired. Open Share on the TV again and scan the new code.", 401)


@app.get("/api/share")
def share_list(u=Depends(user)):
    share.sync(every=15)
    return {**share.listing(u), "moving": mover.moving}


@app.post("/api/share/link")
def share_link(request: Request, u=Depends(admin)):
    key = share.new_key(u["id"])
    urls = [f"{base}/share.html#{key}" for base in home_name.ways_in(*home_name.seen(request))]
    return {"urls": urls, "only_here": os.environ.get("MYTV_HOST") in ("127.0.0.1", "localhost"), "folder": str(share.DIR)}


@app.get("/api/share/hello")
def share_hello(uid: int = Depends(sender)):
    return {"name": db.val("SELECT name FROM users WHERE id=?", uid)}


@app.post("/api/share/send")
def share_begin(name: str = Body(), size: int = Body(), uid: int = Depends(sender)):
    return share.begin(name, size, uid)


@app.get("/api/share/send/{sid}")
def share_state(sid: str, _=Depends(sender)):
    return share.state(sid)


@app.put("/api/share/send/{sid}")
async def share_piece(sid: str, offset: int, request: Request):
    await asyncio.to_thread(sender, request)
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > share.PIECE:
            bad("This piece is too big.", 413)
    return await asyncio.to_thread(share.receive, sid, offset, bytes(data))


@app.delete("/api/share/send/{sid}")
def share_cancel(sid: str, _=Depends(sender)):
    share.cancel(sid)
    return {"ok": True}


def _shared(sid) -> dict:
    return db.one("SELECT * FROM shared WHERE id=?", sid) or bad("This file is not shared any more.", 404)


@app.get("/api/share/{sid}/{which}")
def share_file(sid: int, which: str, _=Depends(user)):
    s = _shared(sid)
    path = {"file": s["path"], "thumb": s["thumb"]}.get(which)
    if not path or s["kind"] == "video" and which == "file" or not os.path.exists(path):
        bad("The file is not there any more.", 404)
    return FileResponse(path, media_type=share.TYPES.get(Path(path).suffix.lower(), "application/octet-stream"), headers={"Cache-Control": "private, max-age=3600"})


@app.delete("/api/share/{sid}")
def share_delete(sid: int, _=Depends(admin)):
    share.remove(_shared(sid))
    return {"ok": True}


# ---- TV box ---------------------------------------------------------------

@app.post("/api/box/power")
def box_power(action: str = Body(embed=True), _=Depends(box_user)):
    box.power(action)
    return {"ok": True}


@app.get("/api/box/busy")
def box_busy(_=Depends(box_user)):
    """What would be cut off by turning the box off."""
    soon = db.one("SELECT title,channel,start FROM recordings WHERE status='planned' AND begin<? ORDER BY start", int(time.time()) + 12 * 3600)
    return {"recording": recorder.now_busy(), "soon": soon}


@app.get("/api/box/network")
def box_network(_=Depends(box_user)):
    return box.network()


@app.get("/api/box/wifi")
def box_wifi(fresh: bool = True, _=Depends(box_user)):
    return box.scan(fresh)


@app.post("/api/box/wifi")
def box_join(ssid: str = Body(), password: str = Body(""), hidden: bool = Body(False), _=Depends(box_user)):
    box.join(ssid, password, hidden)
    return box.network()


@app.delete("/api/box/wifi/{uuid}")
def box_forget(uuid: str, _=Depends(box_user)):
    box.forget(uuid)
    return {"ok": True}


@app.post("/api/box/alive")
def box_alive(request: Request):
    if at_the_tv(request):
        box.screen_alive()
    return {"ok": True}


@app.get("/api/box/screen")
def box_screen(request: Request):
    if not at_the_tv(request):
        bad("Not found.", 404)
    return {"age": box.screen_age()}


# ---- settings -------------------------------------------------------------

@app.get("/api/status")
def status(_=Depends(user)):
    return {"scan": scanner.state, "playlists": db.all("SELECT id,status,error,channel_count,programme_count,refreshed FROM playlists")}


@app.get("/api/settings")
def settings(_=Depends(admin)):
    key = db.setting("tmdb_key", "")
    libs = db.all("SELECT l.*, (SELECT COUNT(*) FROM items i WHERE i.library_id=l.id AND i.kind!='show') count FROM libraries l WHERE kind IN ('movies','shows') ORDER BY id")
    for lib in libs:
        lib["missing"] = not (storage.online[lib["path"]] if lib["path"] in storage.online else storage.there(lib["path"]))
    pls = db.all("SELECT id,name,type,url,username,epg_url,user_agent,refreshed,status,error,channel_count,programme_count,max_streams,told_streams,(SELECT COUNT(*) FROM playlist_parts x WHERE x.playlist_id=playlists.id) parts FROM playlists ORDER BY id")
    for p in pls:  # addresses often contain the login
        p["url"] = "Uploaded file" if p["url"].startswith("file:") else re.sub(r"((?:username|password|token|key)=)[^&]+", r"\1•••", p["url"], flags=re.I)
    enc = ff.best_encoder()
    return {"libraries": libs, "playlists": pls, "tmdb": bool(key), "opensubs": bool(db.setting("os_key", "")), "os_user": db.setting("os_user", ""), "language": db.setting("language", "en-US"),
            "encoder": ff.ENCODER_NAMES[enc], "recordings": str(recorder.folder()), "watching": len(streaming.viewers), "version": __version__}


@app.post("/api/settings")
def save_settings(tmdb_key: str | None = Body(None), language: str | None = Body(None), recordings: str | None = Body(None), _=Depends(admin)):
    if recordings is not None:
        path = Path(recordings.strip().strip('"'))
        if not path.is_absolute() or not path.is_dir():
            bad("This folder does not exist on the server.")
        path = path.resolve()
        for lib in db.all("SELECT * FROM libraries WHERE kind IN ('movies','shows')"):
            if path == Path(lib["path"]) or Path(lib["path"]) in path.parents:
                bad(f"This folder is inside {lib['name']}. Choose another one, so recordings don't mix with your collection.")
        try:
            (path / ".mytv").touch()
            (path / ".mytv").unlink()
        except OSError:
            bad("MyTV may not write in this folder.")
        if recorder.now_busy():
            bad("Wait until the current recording is finished.")
        db.set_setting("recordings", str(path))
    if language and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", language):
        db.set_setting("language", language)
    if tmdb_key is not None:
        old = db.setting("tmdb_key", "")
        db.set_setting("tmdb_key", tmdb_key.strip())
        if tmdb_key.strip():
            try:
                if not metadata.check_key():
                    db.set_setting("tmdb_key", old)
                    bad("TMDB does not accept this key.")
            except OSError:
                db.set_setting("tmdb_key", old)
                bad("TMDB is not reachable right now, so the key was not saved.")
            db.run("UPDATE items SET meta_state=0 WHERE meta_state=2")
            scanner.scan_soon()
    return {"ok": True}


@app.get("/api/folders")
def folders(path: str = "", lists: bool = False, _=Depends(admin)):
    """Lets an administrator pick a folder on the server from any device. With `lists` also the M3U files in it."""
    if not path:  # the places to start from
        if sys.platform == "win32":
            named = {d["path"]: d["name"] for d in storage.drives()}
            roots = [(r, named.get(r, r)) for r in [str(Path.home()), *(f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\"))]]
        elif home_name.CONTAINER:
            roots = [("/media", "Films and shows (/media)"), ("/", "The whole container")]
        else:
            roots = [("/srv/media", "This TV box") if box.ON and os.path.isdir("/srv/media") else (str(Path.home()), str(Path.home()))]
            roots += [(d["path"], d["name"]) for d in storage.drives()] + ([] if box.ON else [("/", "The whole computer")])
        roots += [(n["path"], f"{n['name']} on {n['host']}") for n in storage.nas() if n["connected"]]
        return {"path": "", "parent": None, "folders": [{"name": n, "path": r} for r, n in roots], "files": []}
    if path.startswith(("\\\\", "/srv/nas")) and not storage.there(path, 10):
        bad("This folder can't be opened. Is the NAS on?")
    p = Path(path)
    try:
        seen = [(e.name, e.is_dir()) for e in os.scandir(p) if not e.name.startswith((".", "$"))]
        names = sorted((n for n, d in seen if d), key=str.lower)
        files = sorted((n for n, d in seen if not d and n.lower().endswith(iptv.LIST_FILES)), key=str.lower) if lists else []
    except OSError:
        bad("This folder can't be opened.")
    top = p.parent == p or p.parent in (storage.USB, storage.NAS) or str(p) == "/srv/media"
    return {"path": str(p), "parent": "" if top else str(p.parent),
            "folders": [{"name": n, "path": str(p / n)} for n in names], "files": [{"name": n, "path": str(p / n)} for n in files]}


@app.get("/api/storage")
def storage_list(_=Depends(admin)):
    return storage.listing()


@app.post("/api/nas/shares")
def nas_shares(address: str = Body(), username: str = Body(""), password: str = Body(""), _=Depends(admin)):
    try:
        return storage.shares(address, username.strip(), password)
    except storage.StorageError as e:
        bad(str(e))


@app.post("/api/nas")
def nas_add(host: str = Body(), share: str = Body(), username: str = Body(""), password: str = Body(""), _=Depends(admin)):
    try:
        return storage.add(host, share, username.strip(), password)
    except storage.StorageError as e:
        bad(str(e))


@app.delete("/api/nas/{nid}")
def nas_remove(nid: int, _=Depends(admin)):
    storage.remove(nid)
    return {"ok": True}


@app.post("/api/libraries")
def add_library(name: str = Body(), kind: str = Body(), path: str = Body(), _=Depends(admin)):
    path = path.strip().strip('"')
    if kind not in ("movies", "shows"):
        bad("Choose films or shows.")
    if not os.path.isdir(path):
        bad("This folder does not exist on the server.")
    path = str(Path(path).resolve())
    for lib in [*db.all("SELECT * FROM libraries WHERE kind!='recordings'"), {"name": "the recordings", "path": str(recorder.folder())}]:
        a, b = Path(path), Path(lib["path"])
        if a == b or a in b.parents or b in a.parents:
            bad(f"This folder overlaps with {lib['name']}. Give each library its own folder.")
    lid = db.run("INSERT INTO libraries(name,kind,path) VALUES(?,?,?)", name.strip() or kind.title(), kind, path).lastrowid
    scanner.scan_soon()
    return {"id": lid}


@app.delete("/api/libraries/{lid}")
def remove_library(lid: int, _=Depends(admin)):
    db.run("DELETE FROM libraries WHERE id=? AND kind IN ('movies','shows')", lid)
    return {"ok": True}


@app.post("/api/scan")
def scan(_=Depends(admin)):
    scanner.scan_soon()
    return {"ok": True}


def _list_file(path: str) -> str:
    """An M3U file on this computer, for example on a USB drive. It is copied, so the drive can go away."""
    p = Path(path)
    if not path.lower().endswith(iptv.LIST_FILES):
        bad("Choose an M3U file.")
    if path.startswith(("\\\\", "/srv/nas")) and not storage.there(str(p.parent), 10):
        bad("This file can't be opened. Is the NAS on?")
    try:
        if p.stat().st_size > iptv.LIST_MAX:
            bad("This file is too big for a list of channels.")
        raw = p.read_bytes()
    except OSError:
        bad("This file can't be opened. Is the drive still plugged in?")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _new_file_list(name: str, content: str, epg_url: str = "", user_agent: str = "") -> int:
    """A list from a file. A file without channels is refused right away."""
    name = name.strip()[:80] or "Live TV"
    channels, _guides, skipped = iptv.parse_m3u(content)
    if not any(c["url"] for c in channels):
        bad(f"{name} only has films and series, no live channels." if skipped else f"There are no channels in {name}. Is it an M3U file?")
    file = f"{secrets.token_hex(8)}.m3u"
    (db.PLAYLISTS / file).write_text(content, "utf-8")
    pid = db.run("INSERT INTO playlists(name,type,url,epg_url,user_agent,flag) VALUES(?,'m3u',?,?,?,?)", name, "file:" + file, epg_url.strip(), user_agent.strip(), flags.guess(name)).lastrowid
    iptv.refresh_soon(pid)
    return pid


@app.post("/api/playlists")
def add_playlist(name: str = Body(""), type: str = Body(), url: str = Body(""), username: str = Body(""), password: str = Body(""),
                 epg_url: str = Body(""), user_agent: str = Body(""), content: str = Body(""), path: str = Body(""), _=Depends(admin)):
    url = url.strip()
    if type == "m3u" and (content or path):
        return {"id": _new_file_list(name or Path(path).stem, content or _list_file(path), epg_url, user_agent)}
    if type == "xtream":
        if not (url and username and password):
            bad("Enter the server address, username and password.")
        url = iptv.xtream_base(url)
    elif type == "m3u":
        if not url.startswith(("http://", "https://")):
            bad("Enter a playlist address that starts with http:// or https://, or choose a file.")
    else:
        bad("Choose a kind of source.")
    name = name.strip()[:80] or urllib.parse.urlsplit(url).hostname or "Live TV"
    pid = db.run("INSERT INTO playlists(name,type,url,username,password,epg_url,user_agent,flag) VALUES(?,?,?,?,?,?,?,?)", name, type, url,
                 username.strip(), password, epg_url.strip(), user_agent.strip(), flags.guess(name)).lastrowid
    iptv.refresh_soon(pid)
    return {"id": pid}


@app.post("/api/playlists/{pid}/refresh")
def refresh_playlist(pid: int, _=Depends(admin)):
    iptv.refresh_soon(pid)
    return {"ok": True}


@app.post("/api/playlists/{pid}/name")
def playlist_name(pid: int, name: str = Body(embed=True), _=Depends(admin)):
    db.run("UPDATE playlists SET name=? WHERE id=?", name.strip()[:80] or bad("Enter a name."), pid)
    return {"ok": True}


@app.get("/api/playlists/{pid}")
def about_playlist(pid: int, _=Depends(admin)):
    return combine.about(pid)


@app.post("/api/playlists/{pid}/guide")
def playlist_guide(pid: int, epg_url: str = Body(embed=True), _=Depends(admin)):
    if epg_url.strip() and not epg_url.strip().startswith(("http://", "https://")):
        bad("The address of the TV guide must start with http:// or https://")
    db.run("UPDATE playlists SET epg_url=? WHERE id=?", epg_url.strip(), pid)
    iptv.refresh_soon(pid)
    return {"ok": True}


@app.post("/api/playlists/{pid}/merge")
def merge_playlists(pid: int, others: list[int] = Body(embed=True, max_length=200), _=Depends(admin)):
    return combine.merge(pid, others)


@app.post("/api/playlists/{pid}/parts")
def add_to_playlist(pid: int, name: str = Body(""), content: str = Body(""), url: str = Body(""), path: str = Body(""), _=Depends(admin)):
    """A file or an address: its channels go into this list, except the ones that are already there."""
    return combine.add(pid, name or Path(path).stem, content or (_list_file(path) if path else ""), url)


@app.post("/api/playlists/{pid}/parts/{part}/split")
def split_playlist(pid: int, part: int, _=Depends(admin)):
    return {"id": combine.split(pid, part)}


@app.delete("/api/playlists/{pid}/parts/{part}")
def take_out_of_playlist(pid: int, part: int, _=Depends(admin)):
    combine.take_out(pid, part)
    return {"ok": True}


@app.post("/api/playlists/{pid}/streams")
def playlist_streams(pid: int, max_streams: int = Body(embed=True), _=Depends(admin)):
    """0 = what the provider says."""
    db.run("UPDATE playlists SET max_streams=? WHERE id=?", max(0, min(max_streams, 20)), pid)
    return {"ok": True}


@app.delete("/api/playlists/{pid}")
def remove_playlist(pid: int, _=Depends(admin)):
    for r in db.all("SELECT url FROM playlists WHERE id=? UNION ALL SELECT url FROM playlist_parts WHERE playlist_id=?", pid, pid):
        combine.forget(r["url"])
    db.run("DELETE FROM playlists WHERE id=?", pid)
    return {"ok": True}


# ---- web page -------------------------------------------------------------

# ---- a phone as remote

REMOTE = "x-remote-key"  # each screen and each phone has its own, and it only opens what follows


@app.exception_handler(pair.No)
async def no_pair(_request: Request, e: pair.No):
    return JSONResponse({"detail": str(e)}, e.status)


def someone(request: Request):
    """Screens where someone is signed in, and screens that people choose their name on."""
    if not (at_the_tv(request) or _screen(request)):
        user(request)


def _phone_link(request: Request) -> str | None:
    seen = home_name.seen(request)
    ways = [w["scan"] for w in [home_name.current(*seen)] if w] or home_name.ways_in(*seen)
    return ways[0] if ways else None


def _uid(request: Request) -> int | None:
    """Who is signed in here, if anyone."""
    t = _cookie(request)
    return db.val("SELECT user_id FROM sessions WHERE token=?", _token_hash(t)) if t else None


def _screen_name(request: Request) -> str:
    return "TV" if at_the_tv(request) else pair.device(request.headers.get("user-agent", ""))


@app.post("/api/remote/hello")
async def remote_hello(request: Request, page: str = Body(embed=True, max_length=40)):
    """A screen opens. From here on a phone can find it, and the phones it had still work."""
    key = request.headers.get(REMOTE)
    if not pair.known(key):
        someone(request)
    if not (got := pair.hello(key, page, _screen_name(request))):
        return {"busy": True}
    return {"key": got[0], "phones": got[1].people()}


@app.post("/api/remote/open")
async def remote_open(request: Request, page: str = Body(embed=True, max_length=40)):
    if not pair.known(request.headers.get(REMOTE)):
        someone(request)
    key, s = pair.open_code(request.headers.get(REMOTE), page, _screen_name(request))
    base = await asyncio.to_thread(_phone_link, request)
    return {"key": key, "pin": s.pin, "seconds": pair.CODE_FOR, "phones": s.people(), "address": base,
            "link": f"{base}/remote.html#{s.link}" if base else None, "only_here": os.environ.get("MYTV_HOST") in ("127.0.0.1", "localhost")}


@app.post("/api/remote/hide")
async def remote_hide(request: Request):
    pair.screen(request.headers.get(REMOTE)).hide_code()


@app.get("/api/remote/keys")
async def remote_keys(request: Request, page: str, after: int = -1):
    return await pair.keys(request.headers.get(REMOTE), page, after, _uid(request), unquote(request.headers.get("x-remote-title", ""))[:80], _screen_ip(request))


@app.post("/api/remote/state")
async def remote_state(request: Request, page: str = Body(max_length=40), state: dict = Body()):
    if len(json.dumps(state)) > 8000:
        bad("Too much.", 413)
    pair.set_state(request.headers.get(REMOTE), page, state)


@app.post("/api/remote/bye")
async def remote_bye(request: Request, page: str = Body(embed=True, max_length=40)):
    pair.bye(request.headers.get(REMOTE), page)


@app.post("/api/remote/nudge")
def remote_nudge(request: Request, key: str = Body(embed=True)):
    """Full screen from a phone: press a key for the screen, when that is this same computer."""
    s = pair.screen(request.headers.get(REMOTE))
    if key not in nudge.KEYS:
        bad("Unknown key.")
    ok = bool(s.phones) and nudge.possible(request.client.host if request.client else None, (request.scope.get("server") or [None])[0])
    return {"ok": ok and nudge.press(key)}


@app.post("/api/remote/drop")
async def remote_drop(request: Request, id: str = Body(embed=True)):
    pair.leave(pair.screen(request.headers.get(REMOTE)), id)


@app.post("/api/remote/join")
async def remote_join(request: Request, code: str = Body(embed=True, max_length=60)):
    key, s = pair.join(code, request.client.host if request.client else "?", pair.device(request.headers.get("user-agent", "")))
    return {"key": key, "name": s.name}


def _near(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text.strip().removeprefix("::ffff:"))
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or (ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10"))  # the last one is Tailscale


def _screen_ip(request: Request) -> str:
    """Where a screen is, to recognize it by. A container often only sees the address of Docker itself, which says nothing."""
    if home_name.CONTAINER:
        last = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        return last[:45] if last and _near(last) else ""
    return request.client.host if request.client else ""


@app.get("/api/remote/near")
async def remote_near(request: Request):
    uid = _uid(request) or bad("Sign in first.", 401)
    lan = await asyncio.to_thread(share.addresses)
    return pair.near(uid, request.headers.get(REMOTE), lan[0] if lan and not home_name.CONTAINER else "")


@app.post("/api/remote/take")
async def remote_take(request: Request, id: str = Body(embed=True, max_length=40)):
    key, s = pair.take(_uid(request), id, pair.device(request.headers.get("user-agent", "")))
    return {"key": key, "name": s.name}


@app.post("/api/remote/ask")
async def remote_ask(request: Request, id: str = Body(embed=True, max_length=40)):
    _uid(request) or bad("Sign in first.", 401)
    pair.ask(request.client.host if request.client else "?", id, pair.device(request.headers.get("user-agent", "")))


@app.get("/api/remote/look")
async def remote_look(request: Request, v: int = -1, here: bool = False):
    return await pair.look(request.headers.get(REMOTE), v, here)


@app.post("/api/remote/send")
async def remote_send(request: Request, todo: list = Body(embed=True)):
    pair.send(request.headers.get(REMOTE), todo)


def _watcher(request: Request) -> dict:
    """Who is signed in on the screen that a phone controls. The phone sees the channels of that person."""
    s, _p = pair.phone(request.headers.get(REMOTE))
    return db.one("SELECT * FROM users WHERE id=?", s.uid) if s.uid and s.here() else bad("Sign in on the TV first.", 409)


@app.get("/api/remote/channels")
async def remote_channels(request: Request, group: str | None = None, q: str | None = None, fav: bool = False, folder: int | None = None, offset: int = 0):
    u = _watcher(request)
    rows = await asyncio.to_thread(_channels, u, group, q, fav, offset=max(0, offset), limit=60, folder=folder)
    return [{k: c[k] for k in ("id", "name", "grp", "logo", "flag", "now", "next")} for c in rows]


@app.get("/api/remote/lists")
async def remote_lists(request: Request):
    """To choose from: the folders and categories of the channels."""
    u = _watcher(request)
    folders, groups, favs = await asyncio.gather(asyncio.to_thread(flags.folders), asyncio.to_thread(flags.categories, None), asyncio.to_thread(db.val, "SELECT COUNT(*) FROM channel_favs WHERE user_id=?", u["id"]))
    return {"folders": [{"id": f["id"], "name": f["name"], "count": f["count"]} for f in folders], "groups": [{"name": g["name"], "count": g["count"]} for g in groups if g["name"]], "favs": favs, "can_add": bool(u["is_admin"])}


@app.post("/api/remote/playlist")
async def remote_playlist(request: Request, name: str = Body("", max_length=200), content: str = Body(max_length=iptv.LIST_MAX), into: int | None = Body(None)):
    """An M3U file from the phone. It counts as done by the person on the screen, so that has to be an administrator."""
    if not _watcher(request)["is_admin"]:
        bad("Only an administrator can add channels. Sign in as one on the TV.", 403)
    s, p = pair.phone(request.headers.get(REMOTE))
    if into:
        r = await asyncio.to_thread(combine.add, into, name, content)
    else:
        pid = await asyncio.to_thread(_new_file_list, name, content)
        for _ in range(60):  # until the channels are there, so that both screens can show them
            if n := await asyncio.to_thread(db.val, "SELECT COUNT(*) FROM channels WHERE playlist_id=?", pid):
                break
            await asyncio.sleep(0.1)
        r = {"name": name.strip()[:80] or "Live TV", "added": n or 0}
    s.tell_screen({"do": "added", "into": into, "from": p["name"], "result": r})
    return r


@app.post("/api/remote/leave")
async def remote_leave(request: Request):
    s, p = pair.phone(request.headers.get(REMOTE))
    pair.leave(s, p["id"])


@app.middleware("http")
async def headers(request: Request, call_next):
    r = await call_next(request)
    if not request.url.path.startswith("/api/"):
        r.headers.setdefault("Cache-Control", "no-cache")
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "SAMEORIGIN"
    r.headers["Referrer-Policy"] = "same-origin"  # other sites see nothing
    return r


app.mount("/", StaticFiles(directory=WEB, html=True))
