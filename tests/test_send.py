"""M3U files that don't come from the browser itself: from a USB drive, and from a phone that is the remote."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from fastapi.testclient import TestClient  # noqa: E402

from mytv import app, db, iptv, pair  # noqa: E402

ONE = '#EXTM3U\n#EXTINF:-1 group-title="Maroc",2M\nhttp://a/2m.m3u8\n'
TWO = ONE + '#EXTINF:-1,Médi 1\nhttp://a/medi.m3u8\n'


class Send(unittest.TestCase):
    def setUp(self):
        db.init()
        for t in ("playlists", "users", "remote_screens"):
            db.run(f"DELETE FROM {t}")
        pair._screens.clear()
        self.boss, self.kid = app._new_user("Mo", "geheim1", True), app._new_user("Sam", "geheim2", False)
        self.c = TestClient(app.app)
        self.c.post("/api/login", json={"name": "Mo", "password": "geheim1"})
        self.usb = Path(tempfile.mkdtemp())
        (self.usb / "Maroc.m3u").write_text(TWO, "utf-8")
        (self.usb / "old.M3U8").write_bytes(TWO.encode("latin-1"))
        (self.usb / "secret.txt").write_text(ONE)
        (self.usb / "page.m3u").write_text("<html>")
        (self.usb / "films").mkdir()

    def phone(self, uid):
        _key, s = pair.open_code(None, "p1", "TV")
        s.uid, s.seen = uid, __import__("time").monotonic()
        key, _ = pair.join(s.pin, "x", "iPhone")
        return s, {"X-Remote-Key": key}

    def test_usb(self):
        r = self.c.get("/api/folders", params={"path": str(self.usb), "lists": True}).json()
        self.assertEqual(([f["name"] for f in r["folders"]], [f["name"] for f in r["files"]]), (["films"], ["Maroc.m3u", "old.M3U8", "page.m3u"]))
        self.assertEqual(self.c.get("/api/folders", params={"path": str(self.usb)}).json()["files"], [])
        add = lambda file, **kw: self.c.post("/api/playlists", json={"type": "m3u", "path": str(self.usb / file), **kw})
        pid = add("Maroc.m3u").json()["id"]
        self.assertEqual(db.val("SELECT name FROM playlists WHERE id=?", pid), "Maroc")
        (self.usb / "Maroc.m3u").unlink()  # the drive goes, the list stays
        iptv.refresh(pid)
        self.assertEqual(add("old.M3U8", name="Old").status_code, 200)
        for wrong in ("secret.txt", "page.m3u", "gone.m3u", "films"):
            self.assertEqual(add(wrong).status_code, 400, wrong)
        self.assertEqual(db.val("SELECT COUNT(*) FROM playlists"), 2)

    def test_into_a_list(self):
        pid = self.c.post("/api/playlists", json={"type": "m3u", "name": "M", "content": ONE}).json()["id"]
        iptv.refresh(pid)
        r = self.c.post(f"/api/playlists/{pid}/parts", json={"path": str(self.usb / "old.M3U8")}).json()
        self.assertEqual((r["name"], r["added"], r["double"]), ("old", 1, 1))
        self.assertIn("Médi 1", [c["name"] for c in db.all("SELECT name FROM channels")])

    def test_phone(self):
        s, h = self.phone(self.boss)
        guest = TestClient(app.app)  # a phone without an account of its own
        r = guest.post("/api/remote/playlist", headers=h, json={"name": "Maroc", "content": TWO})
        self.assertEqual((r.status_code, r.json()), (200, {"name": "Maroc", "added": 2}))
        told = s.todo[-1][2]
        self.assertEqual((told["do"], told["from"], told["result"]["added"]), ("added", "iPhone", 2))
        self.assertTrue(guest.get("/api/remote/lists", headers=h).json()["can_add"])
        pid = db.val("SELECT id FROM playlists")
        r = guest.post("/api/remote/playlist", headers=h, json={"name": "again", "content": TWO, "into": pid})
        self.assertEqual((r.json()["added"], r.json()["double"]), (0, 2))
        self.assertEqual(guest.post("/api/remote/playlist", headers=h, json={"name": "x", "content": "<html>"}).status_code, 400)
        self.assertEqual(guest.post("/api/remote/playlist", json={"name": "x", "content": ONE}).status_code, 404)
        self.assertEqual(db.val("SELECT COUNT(*) FROM playlists"), 1)

    def test_only_for_an_administrator(self):
        s, h = self.phone(self.kid)
        n = s.n
        self.assertFalse(self.c.get("/api/remote/lists", headers=h).json()["can_add"])
        self.assertEqual(self.c.post("/api/remote/playlist", headers=h, json={"name": "x", "content": ONE}).status_code, 403)
        s.uid = None
        self.assertEqual(self.c.post("/api/remote/playlist", headers=h, json={"name": "x", "content": ONE}).status_code, 409)
        self.assertEqual((s.n, db.val("SELECT COUNT(*) FROM playlists")), (n, 0))


if __name__ == "__main__":
    unittest.main()
