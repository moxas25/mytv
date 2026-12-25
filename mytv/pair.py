"""A phone as the remote control of one screen.

A screen asks for a code. Whoever scans it, or types its PIN, may press the buttons of that one screen and nothing else:
the phone gets no account and can't see or control any other screen. Nothing of this is saved; it all ends when MyTV stops.
Everything here runs on the event loop of the server, so it needs no locks.
"""
import asyncio
import re
import secrets
import time
from collections import deque

CODE_FOR = 10 * 60      # seconds that a code works; it is also used up by the first phone
FORGET = 12 * 3600      # a screen that was away for longer has to be paired again
STALE = 4               # seconds: nobody wants an old key press to arrive late
WAIT = 20               # how long an answer may take when there is nothing to tell
MAX_SCREENS, MAX_PHONES, MAX_WRONG = 500, 8, 10

KEYS = {"ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Enter", "Back"}
PLACES = {"home", "search", "live", "library"}
PLAYER = {"toggle", "back10", "fwd10", "next", "mute", "up", "down", "louder", "softer"}


class No(Exception):
    def __init__(self, why: str, status: int):
        super().__init__(why)
        self.status = status


class Screen:
    def __init__(self, name: str):
        self.key, self.name = secrets.token_urlsafe(24), name
        self.pin = self.link = None
        self.code_ends = 0.0
        self.phones: dict[str, dict] = {}  # key of the phone -> {id, name}
        self.todo = deque(maxlen=200)      # (number, time, what)
        self.n = 0
        self.page = ""                     # the open page; a reload or a copy of the tab takes over
        self.waiting, self.seen = 0, time.monotonic()
        self.state, self.v = {}, 0
        self.bell, self.phone_bell = asyncio.Event(), asyncio.Event()

    def here(self) -> bool:
        return self.waiting > 0 or time.monotonic() - self.seen < STALE

    def people(self) -> list[dict]:
        return list(self.phones.values())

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


_screens: dict[str, Screen] = {}
_wrong: dict[str, list[float]] = {}


def device(agent: str) -> str:
    """What people call the thing they hold, from what its browser says."""
    for sign, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android.*Mobile", "Android phone"), ("Android", "Android tablet"), ("CrOS", "Chromebook"), ("Windows", "Windows PC"), ("Macintosh", "Mac"), ("Linux", "Linux PC")):
        if re.search(sign, agent or ""):
            return name
    return "Device"


def _tidy():
    now = time.monotonic()
    for k, s in list(_screens.items()):
        if not s.waiting and now - s.seen > (FORGET if s.phones else CODE_FOR * 2):
            del _screens[k]
            s.tell_phones()


def _live(s: Screen) -> bool:
    return bool(s.pin) and time.monotonic() < s.code_ends


def screen(key: str | None) -> Screen:
    if s := _screens.get(key or ""):
        return s
    raise No("This connection has ended.", 404)


def phone(key: str | None) -> tuple[Screen, dict]:
    for s in _screens.values():
        if p := s.phones.get(key or ""):
            return s, p
    raise No("This connection has ended. Ask the screen for a new code.", 404)


def open_code(key: str | None, page: str, name: str) -> Screen:
    """A new code for this screen. The one before stops working."""
    _tidy()
    s = _screens.get(key or "")
    if not s:
        if len(_screens) >= MAX_SCREENS:
            raise No("Too many screens are waiting for a phone. Try again later.", 429)
        s = Screen(name)
        _screens[s.key] = s
    s.page, s.seen = page, time.monotonic()
    taken = {x.pin for x in _screens.values() if _live(x)}
    while (pin := f"{secrets.randbelow(10 ** 6):06}") in taken:
        pass
    s.pin, s.link, s.code_ends = pin, secrets.token_urlsafe(18), time.monotonic() + CODE_FOR
    return s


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
    if len(s.phones) >= MAX_PHONES:
        raise No("This screen already has enough remotes. Disconnect one first.", 409)
    _wrong.pop(who, None)
    s.hide_code()
    key, same = secrets.token_urlsafe(24), sum(p["name"].startswith(name) for p in s.people())
    s.phones[key] = {"id": secrets.token_hex(4), "name": f"{name} {same + 1}" if same else name}
    s.tell_screen({"do": "joined", "name": s.phones[key]["name"]})
    return key, s


def leave(s: Screen, pid: str):
    for k, p in list(s.phones.items()):
        if p["id"] == pid:
            del s.phones[k]
            s.tell_screen({"do": "left", "name": p["name"]})
            s.tell_phones()


def clean(what) -> dict | None:
    """Only what is on the remote. Everything else is ignored."""
    if not isinstance(what, dict):
        return None
    v, do = what.get("v"), what.get("do")
    if not isinstance(v, (str, int, float)):
        return None
    if do == "key" and v in KEYS or do == "go" and v in PLACES or do == "play" and v in PLAYER:
        return {"do": do, "v": v}
    if do == "seek" and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e6:
        return {"do": do, "v": v}
    if do in ("text", "done") and isinstance(v, str) and len(v) <= 2000 and isinstance(what.get("id"), int):
        return {"do": do, "v": v, "id": what["id"]}
    return None


def send(key: str | None, all_of_it: list):
    s, _ = phone(key)
    if not s.here():
        raise No("The screen is off, or MyTV is closed there.", 409)
    for what in all_of_it[:50]:
        if good := clean(what):
            s.tell_screen(good)


async def keys(key: str | None, page: str, after: int) -> dict:
    """For the screen: what the phones pressed since number `after`. Waits until there is something."""
    s = screen(key)
    if after < 0:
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
            if after < 0 or after < s.n or now >= ends or s.key not in _screens:
                fresh = [w for n, t, w in s.todo if n > after >= 0 and (now - t < STALE or w["do"] in ("joined", "left"))]
                return {"n": s.n, "todo": fresh, "phones": s.people()}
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
    s, _ = phone(key)
    ends = time.monotonic() + WAIT
    while True:
        phone(key)
        bell, now = s.phone_bell, time.monotonic()
        if s.v != v or s.here() != here or now >= ends:
            return {"v": s.v, "here": s.here(), "name": s.name, "state": s.state}
        try:
            await asyncio.wait_for(bell.wait(), min(2, ends - now))
        except asyncio.TimeoutError:
            pass
