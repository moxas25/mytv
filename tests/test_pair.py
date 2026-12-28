"""A phone as the remote of one screen."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import db, pair  # noqa: E402


class Pair(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init()
        db.run("DELETE FROM remote_screens")
        pair._screens.clear()
        pair._asked.clear()
        pair._wrong.clear()

    def no(self, status, fn, *a):
        with self.assertRaises(pair.No) as c:
            fn(*a)
        self.assertEqual(c.exception.status, status)

    async def test_each_phone_has_its_own_screen(self):
        (ak, a), (bk, b) = pair.open_code(None, "p1", "TV"), pair.open_code(None, "p2", "Windows PC")
        ka, _ = pair.join(a.pin, "x", "iPhone")
        kb, _ = pair.join(b.link, "y", "iPhone")
        na, nb = a.n, b.n
        pair.send(ka, [{"do": "key", "v": "Enter"}])
        self.assertEqual((await pair.keys(ak, "p1", na))["todo"], [{"do": "key", "v": "Enter"}])
        self.assertEqual(b.n, nb)
        self.no(404, pair.screen, ka)  # a phone can't act as a screen, and the other way around
        self.no(404, pair.phone, bk)
        pair.leave(a, a.phones[pair._hash(ka)]["id"])
        self.no(404, pair.send, ka, [])
        pair.send(kb, [])

    async def test_a_code_works_once_and_not_for_ever(self):
        sk, s = pair.open_code(None, "p", "TV")
        first = s.pin
        pair.open_code(sk, "p", "TV")
        if s.pin != first:
            self.no(400, pair.join, first, "x", "iPhone")
        pin, link = s.pin, s.link
        pair.join(pin[:3] + " " + pin[3:], "x", "iPhone")
        self.no(400, pair.join, pin, "x", "iPhone")
        self.no(400, pair.join, link, "x", "iPhone")
        pair.open_code(sk, "p", "TV")
        s.code_ends = 0
        self.no(400, pair.join, s.pin, "x", "iPhone")
        self.no(400, pair.join, "", "x", "iPhone")

    async def test_guessing(self):
        sk, s = pair.open_code(None, "p", "TV")
        for _ in range(pair.MAX_WRONG):
            self.no(400, pair.join, "nope", "x", "iPhone")
        self.no(429, pair.join, s.pin, "x", "iPhone")
        pair.join(s.pin, "someone else", "iPhone")

    async def test_only_the_buttons(self):
        for bad in ({"do": "key", "v": "F5"}, {"do": "go", "v": "settings"}, {"do": "go", "v": ["home"]}, {"do": "seek", "v": -1}, {"do": "seek", "v": True}, {"do": "text", "v": "a"}, {"do": "joined", "v": "x"}, "Enter", None, {"do": "text", "v": "a" * 2001, "id": 1}):
            self.assertIsNone(pair.clean(bad), bad)
        self.assertEqual(pair.clean({"do": "channel", "v": 7, "list": "g:News", "x": 1}), {"do": "channel", "v": 7, "list": "g:News"})
        self.assertEqual([pair.clean({"do": "channel", "v": v}) for v in ("7", -1, True, 1.5)], [None] * 4)
        self.assertEqual((pair.clean({"do": "type", "v": 1}), pair.clean({"do": "type", "v": "x"})), ({"do": "type", "v": 1}, None))
        self.assertEqual(pair.clean({"do": "text", "v": "Kort", "id": 3, "more": 1}), {"do": "text", "v": "Kort", "id": 3})

    async def test_waiting_and_taking_over(self):
        sk, s = pair.open_code(None, "p", "TV")
        k, _ = pair.join(s.pin, "x", "iPhone")
        first = await pair.keys(sk, "p", -1)
        self.assertEqual((first["todo"], len(first["phones"])), ([], 1))
        wait = asyncio.create_task(pair.keys(sk, "p", first["n"]))
        await asyncio.sleep(.01)
        self.assertFalse(wait.done())
        pair.send(k, [{"do": "play", "v": "toggle"}])
        self.assertEqual((await asyncio.wait_for(wait, 1))["todo"], [{"do": "play", "v": "toggle"}])
        old = asyncio.create_task(pair.keys(sk, "p", s.n))
        await asyncio.sleep(.01)
        await pair.keys(sk, "p-again", -1)
        with self.assertRaises(pair.No):
            await asyncio.wait_for(old, 1)
        look = asyncio.create_task(pair.look(k, s.v, True))
        await asyncio.sleep(.01)
        pair.set_state(sk, "p", {"title": "from the old page"})
        self.assertFalse(look.done())
        pair.set_state(sk, "p-again", {"title": "Film"})
        self.assertEqual((await asyncio.wait_for(look, 1))["state"], {"title": "Film"})
        pair.bye(sk, "p-again")
        self.assertFalse(s.here())
        self.no(409, pair.send, k, [{"do": "key", "v": "Enter"}])

    async def test_old_presses_are_dropped(self):
        sk, s = pair.open_code(None, "p", "TV")
        k, _ = pair.join(s.pin, "x", "iPhone")
        n = s.n
        pair.send(k, [{"do": "key", "v": "Enter"}])
        s.todo[-1] = (s.todo[-1][0], s.todo[-1][1] - 60, s.todo[-1][2])
        self.assertEqual((await pair.keys(sk, "p", n))["todo"], [])

    def test_device(self):
        self.assertEqual(pair.device("Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/130 Mobile Safari"), "Android phone")
        self.assertEqual(pair.device("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "Windows PC")

    async def test_it_stays_after_a_restart(self):
        sk, s = pair.open_code(None, "p", "Windows PC")
        k, _ = pair.join(s.pin, "x", "iPhone")
        n = (await pair.keys(sk, "p", -1))["n"]
        pair.load()  # MyTV starts again
        self.assertEqual(pair.phone(k)[1]["name"], "iPhone")
        self.no(409, pair.send, k, [{"do": "key", "v": "Enter"}])  # the screen is not back yet
        r = await pair.keys(sk, "p", n)  # the page stayed open and just goes on
        self.assertEqual((len(r["phones"]), r["blank"]), (1, True))
        pair.send(k, [{"do": "key", "v": "Enter"}])
        self.assertEqual((await pair.keys(sk, "p", r["n"]))["todo"], [{"do": "key", "v": "Enter"}])
        self.assertNotIn(k, str(db.all("SELECT * FROM remote_phones")))  # the key itself is not in the database
        pair.leave(pair.screen(sk), pair.phone(k)[1]["id"])
        pair.load()
        self.no(404, pair.phone, k)

    async def test_the_same_screen_in_a_new_tab(self):
        sk, s = pair.open_code(None, "p", "Windows PC")
        k, _ = pair.join(s.pin, "x", "iPhone")
        self.assertIsNone(pair.hello(sk, "second", "Windows PC"))  # the first tab is still there
        pair.bye(sk, "p")
        self.assertIs(pair.hello(sk, "second", "Windows PC")[1], s)
        pair.send(k, [])
        self.assertIsNot(pair.hello("made up", "third", "Windows PC")[1], s)

    async def test_your_own_screens(self):
        (ak, a), (bk, b) = pair.hello(None, "p1", "Windows PC"), pair.hello(None, "p2", "Mac")
        await pair.keys(ak, "p1", -1, 1, "Live TV", "127.0.0.1")
        await pair.keys(bk, "p2", -1, 2, "Secret film", "::ffff:192.168.1.30")
        pick = lambda uid, key: [(m["name"], m["ip"], m["title"], m["mine"]) for m in pair.near(uid, key, "192.168.1.20")]  # noqa: E731
        self.assertEqual(pick(1, None), [("Windows PC", "192.168.1.20", "Live TV", True), ("Mac", "192.168.1.30", "", False)])  # not what others watch
        self.assertEqual(pick(None, ak), [("Mac", "192.168.1.30", "", False)])
        self.no(404, pair.take, 1, b.sid, "iPhone")  # of someone else
        self.no(404, pair.take, None, a.sid, "iPhone")
        k, s = pair.take(1, a.sid, "iPhone")
        self.assertIs(s, a)
        pair.send(k, [])

    async def test_asking_for_a_code(self):
        (_, one), (_, two) = (pair.hello(None, f"p{i}", "Windows PC") for i in range(2))
        n = one.n, two.n
        pair.ask("x", one.sid, "iPhone")
        self.assertEqual((one.todo[-1][2], one.n, two.n), ({"do": "code", "name": "iPhone"}, n[0] + 1, n[1]))  # only the chosen one
        k = pair._let_in(one, "iPhone")
        self.no(409, pair.ask, "x", one.sid, "Android phone")  # nobody who has a remote is bothered
        pair.phone(k)[1]["seen"] = -1e9
        pair.ask("x", one.sid, "Android phone")
        self.no(404, pair.ask, "x", "gone", "iPhone")
        for _ in range(4):
            pair.ask("x", one.sid, "iPhone")
        self.no(429, pair.ask, "x", one.sid, "iPhone")

    async def test_old_phones_make_room(self):
        _, s = pair.hello(None, "p", "TV")
        first = pair._let_in(s, "iPhone")
        for _ in range(pair.MAX_PHONES - 1):
            pair._let_in(s, "iPhone")
        with self.assertRaises(pair.No):
            pair._let_in(s, "iPhone")
        pair.phone(first)[1]["seen"] = -1e9
        pair._let_in(s, "iPhone")
        self.assertEqual(len(s.phones), pair.MAX_PHONES)
        self.no(404, pair.phone, first)


if __name__ == "__main__":
    unittest.main()
