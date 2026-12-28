"""A phone as the remote control of one screen.

A screen asks for a code. Whoever scans it, or types its PIN, may press the buttons of that one screen and nothing else:
the phone gets no account and can't see or control any other screen. It stays the remote until someone disconnects it, also
after a restart, because a TV without a remote can be a TV that nobody can control. For the same reason there are two ways
back in without touching the screen: `take` for your own screens, and `ask`, which makes the screen you choose show a code.
Everything here runs on the event loop of the server, so it needs no locks.
"""
import asyncio
import hashlib
import re
import secrets
import time
from collections import deque

from . import db

CODE_FOR = 10 * 60      # seconds that a code works; it is also used up by the first phone
FORGET = 30 * 86400     # a phone or screen that was away for longer has to be paired again
STALE = 4               # seconds: nobody wants an old key press to arrive late
WAIT = 20               # how long an answer may take when there is nothing to tell
WAIT_PHONE = 10         # shorter for a phone, so that it is soon clear when one went away
MAX_SCREENS, MAX_PHONES, MAX_WRONG = 500, 8, 10

KEYS = {"ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Enter", "Back"}
PLACES = {"home", "search", "live", "library"}
PLAYER = {"toggle", "back10", "fwd10", "next", "mute", "up", "down", "louder", "softer", "mini", "full"}


class No(Exception):
    def __init__(self, why: str, status: int):
        super().__init__(why)
        self.status = status


class Screen:
    def __init__(self, hid: str, name: str):
        self.hid, self.name, self.sid = hid, name, secrets.token_hex(6)
        self.uid, self.title, self.ip = None, "", ""  # who is signed in there, what is on, and where it is
        self.used = False                  # a phone was its remote, so there may be nothing else to control it with
        self.pin = self.link = None
        self.code_ends = 0.0
        self.phones: dict[str, dict] = {}  # _hash(key of the phone) -> {id, name, looking, seen}
        self.todo = deque(maxlen=200)      # (number, time, what)
        self.n = int(time.time() * 1000)   # so that numbers keep going up after a restart
        self.page = ""                     # the open page; a reload or a copy of the tab takes over
        self.waiting, self.seen = 0, time.monotonic()
        self.state, self.v = {}, self.n
        self.bell, self.phone_bell = asyncio.Event(), asyncio.Event()

    def here(self) -> bool:
        return self.waiting > 0 or time.monotonic() - self.seen < STALE

    def people(self) -> list[dict]:
        return [{"id": p["id"], "name": p["name"], "here": _awake(p)} for p in self.phones.values()]

    def tell_screen(self, what: dict):
        self.n += 1
        self.todo.append((self.n, time.monotonic(), what))
        self.bell.set()
        self.bell = asyncio.Event()

    def tell_phones(self):
        self.v += 1
        self.phone_bell.set()
        self.phone_bell = asyncio.Event()

    def hide_code(self):
        self.pin = self.link = None


_screens: dict[str, Screen] = {}  # by _hash(key)
_wrong: dict[str, list[float]] = {}
_asked: dict[str, list[float]] = {}


def _hash(key: str | None) -> str:
    return hashlib.sha256((key or "").encode()).hexdigest()


def _awake(p: dict) -> bool:
    """Is someone looking at the remote on this phone?"""
    return p["looking"] > 0 or time.monotonic() - p["seen"] < STALE


def load():
    """What was connected before MyTV stopped."""
    old = int(time.time()) - FORGET
    db.run("DELETE FROM remote_phones WHERE seen<?", old)
    db.run("DELETE FROM remote_screens WHERE seen<? AND key NOT IN (SELECT screen FROM remote_phones)", old)
    _screens.clear()
    for r in db.all("SELECT * FROM remote_screens"):
        s = _screens[r["key"]] = Screen(r["key"], r["name"])
        s.used, s.seen = True, time.monotonic() - STALE
    for r in db.all("SELECT * FROM remote_phones"):
        _screens[r["screen"]].phones[r["key"]] = {"id": r["pid"], "name": r["name"], "looking": 0, "seen": -1e9, "saved": r["seen"]}


def _touch(s: Screen, hid: str, p: dict):
    """Note now and then that a phone is still in use."""
    p["seen"] = time.monotonic()
    if time.time() - p["saved"] > 3600:
        p["saved"] = int(time.time())
        db.run("UPDATE remote_phones SET seen=? WHERE key=?", p["saved"], hid)
        db.run("UPDATE remote_screens SET seen=? WHERE key=?", p["saved"], s.hid)


def device(agent: str) -> str:
    """What people call the thing they hold, from what its browser says."""
    for sign, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android.*Mobile", "Android phone"), ("Android", "Android tablet"), ("CrOS", "Chromebook"), ("Windows", "Windows PC"), ("Macintosh", "Mac"), ("Linux", "Linux PC")):
        if re.search(sign, agent or ""):
            return name
    return "Device"


def _tidy():
    now = time.monotonic()
    for k, s in list(_screens.items()):
        if not s.waiting and now - s.seen > (FORGET if s.used else CODE_FOR * 2):
            del _screens[k]
            db.run("DELETE FROM remote_screens WHERE key=?", k)
            s.tell_phones()


def _live(s: Screen) -> bool:
    return bool(s.pin) and time.monotonic() < s.code_ends


def screen(key: str | None) -> Screen:
    if s := _screens.get(_hash(key)):
        return s
    raise No("This connection has ended.", 404)


def phone(key: str | None) -> tuple[Screen, dict]:
    hid = _hash(key)
    for s in _screens.values():
        if p := s.phones.get(hid):
            return s, p
    raise No("This connection has ended. Ask the screen for a new code.", 404)


def known(key: str | None) -> bool:
    return _hash(key) in _screens


def hello(key: str | None, page: str, name: str) -> tuple[str, Screen] | None:
    """A screen opens MyTV. With the key from last time it is the same screen, so its phones still work.
    Nothing when another tab is that screen now."""
    _tidy()
    s = _screens.get(_hash(key)) if key else None
    if s and s.page not in ("", page) and s.here():
        return None
    if not s:
        if len(_screens) >= MAX_SCREENS:
            raise No("Too many screens are open. Try again later.", 429)
        key = secrets.token_urlsafe(24)
        s = _screens[_hash(key)] = Screen(_hash(key), name)
    s.page, s.seen = page, time.monotonic()
    return key, s


def open_code(key: str | None, page: str, name: str) -> tuple[str, Screen]:
    """A new code for this screen. The one before stops working."""
    key, s = hello(key, page, name) or hello(None, page, name)
    taken = {x.pin for x in _screens.values() if _live(x)}
    while (pin := f"{secrets.randbelow(10 ** 6):06}") in taken:
        pass
    s.pin, s.link, s.code_ends = pin, secrets.token_urlsafe(18), time.monotonic() + CODE_FOR
    return key, s


def join(code: str, who: str, name: str) -> tuple[str, Screen]:
    """A phone comes in with the PIN, or with the longer code from the QR picture."""
    now = time.monotonic()
    if len(_wrong) > 1000:
        _wrong.clear()
    tries = [t for t in _wrong.get(who, []) if now - t < 300]
    if len(tries) >= MAX_WRONG:
        raise No("Too many wrong codes. Wait five minutes and try again.", 429)
    code = re.sub(r"\s", "", code)
    s = next((s for s in _screens.values() if _live(s) and code and any(secrets.compare_digest(code.encode(), x.encode()) for x in (s.pin, s.link))), None)
    if not s:
        _wrong[who] = [*tries, now]
        raise No("This code is not right, or it has expired. Look at the screen for the code it shows now.", 400)
    _wrong.pop(who, None)
    return _let_in(s, name), s


def _let_in(s: Screen, name: str) -> str:
    if len(s.phones) >= MAX_PHONES:  # phones that lost their key stay behind, so the one that was away longest goes
        away = [(p["saved"], p["seen"], p["id"]) for p in s.phones.values() if not _awake(p)]
        if not away:
            raise No("This screen already has enough remotes. Disconnect one first.", 409)
        leave(s, min(away)[2], quiet=True)
    s.hide_code()
    key, names, now = secrets.token_urlsafe(24), {p["name"] for p in s.phones.values()}, int(time.time())
    name = next(n for n in (name, *(f"{name} {i}" for i in range(2, 99))) if n not in names)
    p = s.phones[_hash(key)] = {"id": secrets.token_hex(4), "name": name, "looking": 0, "seen": time.monotonic(), "saved": now}
    s.used = True
    db.run("INSERT INTO remote_screens VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET seen=excluded.seen", s.hid, s.name, now)
    db.run("INSERT INTO remote_phones VALUES(?,?,?,?,?)", _hash(key), s.hid, p["id"], name, now)
    s.tell_screen({"do": "joined", "name": name})
    return key


def near(uid: int | None, own_key: str | None, lan: str) -> list[dict]:
    """The open screens to choose from, your own first. Only your own tell what is on. `lan`: the address of this computer."""
    out = []
    for s in _screens.values():
        if s.here() and s.hid != _hash(own_key):
            own = bool(uid) and s.uid == uid
            ip = s.ip.removeprefix("::ffff:")
            out.append({"id": s.sid, "name": s.name, "ip": lan if ip in ("", "::1") or ip.startswith("127.") else ip, "mine": own,
                        "title": s.title if own else "", "busy": _busy(s)})
    return sorted(out, key=lambda s: (not s["mine"], s["name"], s["ip"]))


def _busy(s: Screen) -> bool:
    return any(_awake(p) for p in s.phones.values())


def take(uid: int | None, sid: str, name: str) -> tuple[str, Screen]:
    """Become the remote of one of your own screens, without a code."""
    s = next((s for s in _screens.values() if uid and s.uid == uid and s.sid == sid and s.here()), None)
    if not s:
        raise No("This screen is not open any more.", 404)
    return _let_in(s, name), s


def ask(who: str, sid: str, name: str):
    """Someone chose a screen: it shows a code for a minute, and only who can see that screen can go on."""
    now = time.monotonic()
    if len(_asked) > 1000:
        _asked.clear()
    tries = _asked[who] = [*(t for t in _asked.get(who, []) if now - t < 60), now]
    if len(tries) > 8:
        raise No("That was often enough. Wait a minute and try again.", 429)
    s = next((s for s in _screens.values() if s.sid == sid and s.here()), None)
    if not s:
        raise No("This screen is not open any more.", 404)
    if _busy(s):
        raise No("Someone is using a phone as its remote now. To add yours, choose the remote on that screen, then Another phone.", 409)
    s.tell_screen({"do": "code", "name": name})


def leave(s: Screen, pid: str, quiet=False):
    for k, p in list(s.phones.items()):
        if p["id"] == pid:
            del s.phones[k]
            db.run("DELETE FROM remote_phones WHERE key=?", k)
            if not quiet:
                s.tell_screen({"do": "left", "name": p["name"]})
            s.tell_phones()


def clean(what) -> dict | None:
    """Only what is on the remote. Everything else is ignored."""
    if not isinstance(what, dict):
        return None
    v, do = what.get("v"), what.get("do")
    if not isinstance(v, (str, int, float)):
        return None
    if do == "key" and v in KEYS or do == "go" and v in PLACES or do == "play" and v in PLAYER or do == "type" and v == 1:
        return {"do": do, "v": v}
    if do == "seek" and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e6:
        return {"do": do, "v": v}
    if do == "channel" and isinstance(v, int) and not isinstance(v, bool) and 0 < v < 2**53:
        part = what.get("list")
        return {"do": do, "v": v, "list": part if isinstance(part, str) and len(part) <= 300 else ""}
    if do in ("text", "done") and isinstance(v, str) and len(v) <= 2000 and isinstance(what.get("id"), int):
        return {"do": do, "v": v, "id": what["id"]}
    return None


def send(key: str | None, all_of_it: list):
    s, p = phone(key)
    _touch(s, _hash(key), p)
    if not s.here():
        raise No("The screen is off, or MyTV is closed there.", 409)
    for what in all_of_it[:50]:
        if good := clean(what):
            s.tell_screen(good)


async def keys(key: str | None, page: str, after: int, uid: int | None = None, title: str = "", ip: str = "") -> dict:
    """For the screen: what the phones pressed since number `after`. Waits until there is something."""
    s = screen(key)
    s.uid, s.title, s.ip = uid, title, ip
    if after < 0 or not s.page:  # no page: MyTV was restarted while this one stayed open
        s.page = page
        s.bell.set()
        s.bell = asyncio.Event()
        s.tell_phones()
    ends = time.monotonic() + WAIT
    s.waiting += 1
    try:
        while True:
            if s.page != page:
                raise No("MyTV was opened again in another tab.", 409)
            bell, now = s.bell, time.monotonic()
            if after != s.n or now >= ends or s.hid not in _screens:
                fresh = [w for n, t, w in s.todo if n > after >= 0 and (now - t < STALE or w["do"] in ("joined", "left", "code"))]
                return {"n": s.n, "todo": fresh, "phones": s.people(), "blank": not s.state}
            try:
                await asyncio.wait_for(bell.wait(), ends - now)
            except asyncio.TimeoutError:
                pass
    finally:
        s.waiting -= 1
        if s.page == page:
            s.seen = time.monotonic()


def bye(key: str | None, page: str):
    """The page on the screen closes."""
    s = screen(key)
    if s.page == page:
        s.page, s.seen = "", 0.0
        s.hide_code()
        s.bell.set()
        s.bell = asyncio.Event()


def set_state(key: str | None, page: str, state: dict):
    s = screen(key)
    if s.page == page:
        s.state = state
        s.tell_phones()


async def look(key: str | None, v: int, here: bool) -> dict:
    """For the phone: what the screen shows. Waits until that changes, or until the screen comes or goes."""
    s, p = phone(key)
    _touch(s, _hash(key), p)
    ends = time.monotonic() + WAIT_PHONE
    p["looking"] += 1
    try:
        while True:
            phone(key)
            bell, now = s.phone_bell, time.monotonic()
            if s.v != v or s.here() != here or now >= ends:
                return {"v": s.v, "here": s.here(), "name": s.name, "state": s.state}
            try:
                await asyncio.wait_for(bell.wait(), min(2, ends - now))
            except asyncio.TimeoutError:
                pass
    finally:
        p["looking"] -= 1
        p["seen"] = time.monotonic()
