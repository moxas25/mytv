"""Who may start on a screen, and with what."""
import os
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
try:
    from fastapi.testclient import TestClient
except (ImportError, RuntimeError):  # needs httpx, which MyTV itself does not
    TestClient = None
from mytv import app, db  # noqa: E402


@unittest.skipUnless(TestClient, "needs httpx")
class Screens(unittest.TestCase):
    def test_who(self):
        with TestClient(app.app) as tv, TestClient(app.app) as other, mock.patch.object(app, "at_the_tv", lambda r: r.headers.get("x-tv") == "1"):
            tv.headers["x-tv"] = "1"
            tv.post("/api/setup", json={"name": "Mo", "password": "geheim1"})
            self.assertEqual(tv.post("/api/login", json={"name": "Mo", "password": "geheim1"}).status_code, 200)
            self.assertEqual(tv.get("/api/who").status_code, 403)  # not a known screen yet
            tv.post("/api/users", json={"name": "Zus", "password": "geheim3"})
            self.assertEqual(tv.post("/api/screen", json={"ask": True}).status_code, 200)
            mo, zus = tv.get("/api/who").json()
            self.assertTrue(mo["open"] and not zus["open"])
            self.assertEqual(tv.post("/api/who", json={"id": zus["id"]}).status_code, 400)
            self.assertEqual(tv.post("/api/who", json={"id": zus["id"], "password": "geheim3"}).status_code, 200)
            self.assertFalse(tv.get("/api/who").json()[1]["open"])  # "don't ask again" was off
            self.assertEqual(tv.get("/api/users").status_code, 403)  # Zus manages nothing
            tv.post("/api/who", json={"id": zus["id"], "password": "geheim3", "remember": True})
            self.assertTrue(tv.get("/api/who").json()[1]["open"])
            self.assertEqual(other.get("/api/who").status_code, 403)
            self.assertEqual(other.post("/api/who", json={"id": mo["id"]}).status_code, 403)
            # any other device: a cookie that ends with the browser, no way in without a password, also when it says it is that screen
            self.assertNotIn("max-age", other.post("/api/login", json={"name": "Mo", "password": "geheim1"}).headers["set-cookie"].lower())
            self.assertIn("max-age", other.post("/api/stay", json={"on": True}).headers["set-cookie"].lower())  # marked as a TV
            self.assertNotIn("max-age", other.post("/api/stay", json={"on": False}).headers["set-cookie"].lower())
            self.assertEqual(TestClient(app.app).post("/api/stay", json={"on": True}).status_code, 401)
            self.assertIn("max-age", tv.post("/api/who", json={"id": mo["id"]}).headers["set-cookie"].lower())
            self.assertEqual(other.post("/api/screen", json={"ask": True}).status_code, 403)
            self.assertEqual(other.post("/api/screen", json={}).json(), {"ask": False, "start": None, "open": False, "people": []})
            self.assertFalse(any(p["open"] for p in other.get("/api/who").json()))
            self.assertEqual(other.post("/api/who", json={"id": mo["id"]}).status_code, 400)
            other.post("/api/who", json={"id": mo["id"], "password": "geheim1", "remember": True})
            self.assertEqual(other.post("/api/who", json={"id": mo["id"]}).status_code, 400)
            other.cookies.set("kk_screen", tv.cookies["kk_screen"])
            self.assertEqual(other.post("/api/who", json={"id": mo["id"]}).status_code, 400)
            self.assertEqual(tv.post("/api/setup", json={"name": "Dief", "password": "geheim9"}).status_code, 403)  # only the first time
            self.assertEqual(tv.post("/api/me/look", json={"theme": "red;}"}).status_code, 400)
            self.assertEqual(tv.post("/api/me/look", json={"theme": "#000000,#ffffff"}).status_code, 200)
