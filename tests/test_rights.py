"""What someone who is not an administrator can't do. Every address of the server is on one of the lists here, so a new one is never forgotten."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from fastapi.testclient import TestClient  # noqa: E402

from mytv import app, db  # noqa: E402

# Changes that only touch the person who makes them, or the screen in front of them.
OWN = {"POST /api/stay", "POST /api/screen", "POST /api/me/look", "POST /api/password", "POST /api/items/{iid}/prefs", "POST /api/items/{iid}/hide",
       "DELETE /api/history", "DELETE /api/history/{iid}", "POST /api/items/{iid}/play", "POST /api/items/{iid}/progress", "POST /api/items/{iid}/watched",
       "POST /api/items/{iid}/fav", "POST /api/items/{iid}/list", "POST /api/collections", "POST /api/collections/{cid}", "POST /api/collections/{cid}/items",
       "DELETE /api/collections/{cid}", "POST /api/saver", "PUT /api/saver", "DELETE /api/saver/{pid}", "POST /api/reminders", "DELETE /api/reminders/{rid}",
       "POST /api/live/channels/{cid}/play", "POST /api/live/channels/{cid}/fav", "POST /api/stream/{vid}/alive", "POST /api/stream/{vid}/stop"}
# These have their own check: a password, the key of a phone, or standing at the TV box.
OTHER = re.compile(r"/api/(who|who/add|setup|login|logout|remote/.*|box/.*)$")


class Rights(unittest.TestCase):
    def setUp(self):
        db.init()
        db.run("DELETE FROM users")
        app._new_user("Mo", "geheim1", True)
        app._new_user("Kid", "geheim2", False)

    def tearDown(self):
        db.run("DELETE FROM users")

    def test_a_normal_person_changes_nothing_for_others(self):
        with TestClient(app.app) as kid:
            self.assertEqual(kid.post("/api/login", json={"name": "Kid", "password": "geheim2"}).status_code, 200)
            seen = 0
            for route in app.app.routes:
                for m in getattr(route, "methods", None) or ():
                    name = f"{m} {route.path}"
                    if m in ("GET", "HEAD") or not route.path.startswith("/api/") or name in OWN or OTHER.search(route.path):
                        continue
                    seen += 1
                    r = kid.request(m, params={"offset": 0}, url=re.sub(r"\{which\}", "poster", re.sub(r"\{\w+\}", "1", route.path)), json={"name": "x", "size": 5, "channel_id": 1, "start": 1, "stop": 2, "title": "x", "file_id": 1, "lang": "en"})
                    self.assertIn(r.status_code, (403,), name)
            self.assertGreater(seen, 25)
            for p in ("settings", "users", "folders", "storage", "settings/address", "items/1/findsubs?lang=en", "items/1/move"):
                self.assertEqual(kid.get("/api/" + p).status_code, 403, p)
            for p in ("recordings", "series", "share", "collections", "home"):
                self.assertEqual(kid.get("/api/" + p).status_code, 200, p)


if __name__ == "__main__":
    unittest.main()
