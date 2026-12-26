"""Watchlist, collections, reminders and subtitles from OpenSubtitles."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from fastapi import HTTPException  # noqa: E402

from mytv import app, db, opensubs, scanner  # noqa: E402

SRT = "1\n00:00:01,000 --> 00:00:03,000\nHallo daar\n"


class Fake(BaseHTTPRequestHandler):
    asked, full, bad_key = [], False, False

    def log_message(self, *a): ...

    def say(self, code, what):
        raw = what.encode() if isinstance(what, str) else json.dumps(what).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        Fake.asked.append((self.path, dict(self.headers)))
        if self.path.startswith("/file"):
            return self.say(200, "<html>no</html>" if "html" in self.path else SRT)
        if Fake.bad_key or self.headers.get("Api-Key") != "good":
            return self.say(403, {"message": "You cannot consume this service"})
        f = lambda i, **k: {"attributes": {"release": f"Film {i}", "download_count": i, "files": [{"file_id": i, "file_name": "x.srt"}], **k}}  # noqa: E731
        self.say(200, {"data": [f(5), f(900, ai_translated=True), f(70), f(2, moviehash_match=True), {"attributes": {"files": [{"file_id": 8}, {"file_id": 9}]}}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.asked.append((self.path, dict(self.headers)))
        if self.path == "/login":
            return self.say(200, {"token": "tok"}) if body["password"] == "right" else self.say(401, {"message": "no"})
        if Fake.full:
            return self.say(406, {"message": "quota", "reset_time": "5 hours"})
        self.say(200, {"link": f"http://127.0.0.1:{self.server.server_port}/file{'.html' if body['file_id'] == 5 else ''}", "remaining": 19})


class Lists(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        opensubs.API = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def tearDown(self):
        for t in ("collections", "watchlist", "reminders", "found_subs", "items", "libraries", "playlists", "users"):
            db.run(f"DELETE FROM {t}")

    def setUp(self):
        self.tearDown()
        Fake.asked, Fake.full, Fake.bad_key, opensubs._token = [], False, False, None
        lib = db.run("INSERT INTO libraries(name,kind,path) VALUES('x','movies','/x')").lastrowid
        probe = json.dumps({"video": {}, "audio": [], "subs": []})
        self.films = [db.run("INSERT INTO items(library_id,kind,title,year,path,probe,added,size,mtime,duration) VALUES(?,?,?,?,?,?,1,1,1,60)", lib, "movie", t, y, f"/x/{t}.mkv", probe).lastrowid for t, y in (("B", 2001), ("A", 2010), ("C", 1990))]
        self.mo, self.kid = ({"id": db.run("INSERT INTO users(name,pw,is_admin,created) VALUES(?,?,?,1)", n, "x", a).lastrowid, "is_admin": a} for n, a in (("mo", 1), ("kid", 0)))

    def no(self, status, fn, *a, **k):
        with self.assertRaises(HTTPException) as c:
            fn(*a, **k)
        self.assertEqual(c.exception.status_code, status)

    def test_watchlist_is_for_one_person(self):
        app.list_item(self.films[0], True, self.mo)
        app.list_item(self.films[0], True, self.mo)
        self.assertEqual([c["title"] for c in app.watchlist(self.mo)], ["B"])
        self.assertEqual(app.watchlist(self.kid), [])
        app.watched(self.films[0], True, self.mo)
        self.assertEqual((len(app._watchlist(self.mo, 24, False)), len(app.watchlist(self.mo))), (0, 1))
        app.list_item(self.films[0], False, self.mo)
        self.assertEqual(app.watchlist(self.mo), [])

    def test_collections(self):
        cid = app.new_collection("  Ramadan   evenings ", None, self.kid)["id"]
        self.no(400, app.new_collection, "ramadan evenings", None, self.kid)
        self.no(400, app.new_collection, "  ", None, self.mo)
        app.new_collection("Ramadan evenings", None, self.mo)  # everyone has their own, so the name is free
        app.collection_put(cid, self.films, True, self.kid)
        order = lambda s: (app.change_collection(cid, None, s, self.kid), [c["title"] for c in app.collection(cid, self.kid)["items"]])[1]  # noqa: E731
        self.assertEqual((order("year"), order("title"), order("added")), (["C", "B", "A"], ["A", "B", "C"], ["B", "A", "C"]))
        other = app.new_collection("Of Mo", self.films[0], self.mo)["id"]
        for who, cid2 in ((self.kid, other), (self.mo, cid)):  # also an administrator does not see those of someone else
            self.no(404, app.collection, cid2, who)
            self.no(404, app.collection_put, cid2, self.films, True, who)
            self.no(404, app.change_collection, cid2, "Mine", None, who)
            self.no(404, app.drop_collection, cid2, who)
        self.assertEqual({c["name"]: (c["count"], c["has"]) for c in app.collections(self.films[0], self.kid)}, {"Ramadan evenings": (3, True)})
        app.drop_collection(cid, self.kid)
        self.assertEqual(db.val("SELECT COUNT(*) FROM items"), 3)

    def test_reminders(self):
        pl = db.run("INSERT INTO playlists(name,type,url) VALUES('p','m3u','x')").lastrowid
        ch = db.run("INSERT INTO channels(playlist_id,key,name,position,url) VALUES(?,?,?,1,'x')", pl, "k", "NPO 1").lastrowid
        now = int(time.time())
        app.remind(ch, "News", now + 60, now + 600, self.mo)
        app.remind(ch, "News", now + 60, now + 600, self.mo)
        self.no(400, app.remind, ch, "Old", now - 600, now - 60, self.mo)
        got = app.reminders(self.mo)["list"]
        self.assertEqual([(r["title"], r["channel"]) for r in got], [("News", "NPO 1")])
        app.forget_reminder(got[0]["id"], self.kid)
        self.assertEqual(len(app.reminders(self.mo)["list"]), 1)
        db.run("UPDATE reminders SET stop=?", now - 1)
        self.assertEqual(app.reminders(self.mo)["list"], [])

    def test_opensubtitles(self):
        with self.assertRaisesRegex(opensubs.SubsError, "Settings"):
            opensubs.search(app._item(self.films[0]), "nl")
        with self.assertRaisesRegex(opensubs.SubsError, "key"):
            app.save_opensubs("wrong", "", "", self.mo)
        with self.assertRaisesRegex(opensubs.SubsError, "password"):
            app.save_opensubs("good", "mo", "wrong", self.mo)
        self.assertFalse(db.setting("os_key", ""))
        app.save_opensubs("good", "mo", "right", self.mo)
        Fake.asked.clear()
        found = app.find_subs(self.films[0], "nl", self.mo)
        self.assertEqual([f["file_id"] for f in found], [2, 70, 5, 900])  # made for this file, by people, by a computer
        path = Fake.asked[0][0]
        self.assertEqual(path, "/subtitles?languages=nl&query=b&year=2001")  # sorted and in lower case
        self.assertTrue(Fake.asked[0][1]["User-Agent"].startswith("MyTV v"))
        r = app.get_subs(self.films[0], 70, "nl", self.mo)
        self.assertEqual((r["at"], r["left"], r["subs"][0]["lang"]), (0, 19, "Dutch"))
        self.assertEqual(next(h for p, h in Fake.asked if p == "/download")["Authorization"], "Bearer tok")
        self.assertIn("Hallo daar", scanner.subtitle_vtt(app._item(self.films[0]), 0, 0))
        self.assertTrue(app.find_subs(self.films[0], "nl", self.mo)[1]["have"])
        with self.assertRaisesRegex(opensubs.SubsError, "no subtitles"):
            app.get_subs(self.films[0], 5, "nl", self.mo)
        Fake.full = True
        with self.assertRaisesRegex(opensubs.SubsError, "5 hours"):
            app.get_subs(self.films[0], 2, "nl", self.mo)
        app.drop_subs(r["subs"][0]["found"], self.mo)
        self.assertEqual((scanner.subtitles(app._item(self.films[0])), list(db.FOUND.iterdir())), ([], []))

    def test_movie_hash(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"\x01" + b"\0" * 131071 + b"\0" * 7 + b"\x01")
        self.assertEqual(opensubs.movie_hash(f.name), f"{(131080 + 1 + (1 << 56)):016x}")
        os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
