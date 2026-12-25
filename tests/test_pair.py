"""A phone as the remote of one screen."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import pair  # noqa: E402


class Pair(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        pair._screens.clear()
        pair._wrong.clear()

    def no(self, status, fn, *a):
        with self.assertRaises(pair.No) as c:
            fn(*a)
        self.assertEqual(c.exception.status, status)

    async def test_each_phone_has_its_own_screen(self):
        a, b = pair.open_code(None, "p1", "TV"), pair.open_code(None, "p2", "Windows PC")
        ka, _ = pair.join(a.pin, "x", "iPhone")
        kb, _ = pair.join(b.link, "y", "iPhone")
        na, nb = a.n, b.n
        pair.send(ka, [{"do": "key", "v": "Enter"}])
        self.assertEqual((await pair.keys(a.key, "p1", na))["todo"], [{"do": "key", "v": "Enter"}])
        self.assertEqual(b.n, nb)
        self.no(404, pair.screen, ka)  # a phone can't act as a screen, and the other way around
        self.no(404, pair.phone, b.key)
        pair.leave(a, a.phones[ka]["id"])
        self.no(404, pair.send, ka, [])
        pair.send(kb, [])

    async def test_a_code_works_once_and_not_for_ever(self):
        s = pair.open_code(None, "p", "TV")
        first = s.pin
        pair.open_code(s.key, "p", "TV")
        if s.pin != first:
            self.no(400, pair.join, first, "x", "iPhone")
        pin, link = s.pin, s.link
        pair.join(pin[:3] + " " + pin[3:], "x", "iPhone")
        self.no(400, pair.join, pin, "x", "iPhone")
        self.no(400, pair.join, link, "x", "iPhone")
        pair.open_code(s.key, "p", "TV")
        s.code_ends = 0
        self.no(400, pair.join, s.pin, "x", "iPhone")
        self.no(400, pair.join, "", "x", "iPhone")

    async def test_guessing(self):
        s = pair.open_code(None, "p", "TV")
        for _ in range(pair.MAX_WRONG):
            self.no(400, pair.join, "nope", "x", "iPhone")
        self.no(429, pair.join, s.pin, "x", "iPhone")
        pair.join(s.pin, "someone else", "iPhone")

    async def test_only_the_buttons(self):
        for bad in ({"do": "key", "v": "F5"}, {"do": "go", "v": "settings"}, {"do": "go", "v": ["home"]}, {"do": "seek", "v": -1}, {"do": "seek", "v": True}, {"do": "text", "v": "a"}, {"do": "joined", "v": "x"}, "Enter", None, {"do": "text", "v": "a" * 2001, "id": 1}):
            self.assertIsNone(pair.clean(bad), bad)
        self.assertEqual(pair.clean({"do": "text", "v": "Kort", "id": 3, "more": 1}), {"do": "text", "v": "Kort", "id": 3})

    async def test_waiting_and_taking_over(self):
        s = pair.open_code(None, "p", "TV")
        k, _ = pair.join(s.pin, "x", "iPhone")
        first = await pair.keys(s.key, "p", -1)
        self.assertEqual((first["todo"], len(first["phones"])), ([], 1))
        wait = asyncio.create_task(pair.keys(s.key, "p", first["n"]))
        await asyncio.sleep(.01)
        self.assertFalse(wait.done())
        pair.send(k, [{"do": "play", "v": "toggle"}])
        self.assertEqual((await asyncio.wait_for(wait, 1))["todo"], [{"do": "play", "v": "toggle"}])
        old = asyncio.create_task(pair.keys(s.key, "p", s.n))
        await asyncio.sleep(.01)
        await pair.keys(s.key, "p-again", -1)
        with self.assertRaises(pair.No):
            await asyncio.wait_for(old, 1)
        look = asyncio.create_task(pair.look(k, s.v, True))
        await asyncio.sleep(.01)
        pair.set_state(s.key, "p", {"title": "from the old page"})
        self.assertFalse(look.done())
        pair.set_state(s.key, "p-again", {"title": "Film"})
        self.assertEqual((await asyncio.wait_for(look, 1))["state"], {"title": "Film"})
        pair.bye(s.key, "p-again")
        self.assertFalse(s.here())
        self.no(409, pair.send, k, [{"do": "key", "v": "Enter"}])

    async def test_old_presses_are_dropped(self):
        s = pair.open_code(None, "p", "TV")
        k, _ = pair.join(s.pin, "x", "iPhone")
        n = s.n
        pair.send(k, [{"do": "key", "v": "Enter"}])
        s.todo[-1] = (s.todo[-1][0], s.todo[-1][1] - 60, s.todo[-1][2])
        self.assertEqual((await pair.keys(s.key, "p", n))["todo"], [])

    def test_device(self):
        self.assertEqual(pair.device("Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/130 Mobile Safari"), "Android phone")
        self.assertEqual(pair.device("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "Windows PC")


if __name__ == "__main__":
    unittest.main()
