"""Series: openings, guide numbers, recording every episode, and what to go on with."""
import os
import random
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import app, db, intro, iptv, metadata, recorder  # noqa: E402


class Opening(unittest.TestCase):
    def test_common(self):
        r = random.Random(4)
        sec = lambda n: [r.getrandbits(32) for _ in range(n * intro.RATE)]
        noisy = lambda x: [v ^ sum(1 << r.randrange(32) for _ in range(4)) & 0xFFFFFFFF for v in x]
        tune = sec(40)
        a, b = sec(30) + noisy(tune) + sec(100), sec(75) + noisy(tune) + sec(20)
        s, e = intro.common(a, b)
        self.assertAlmostEqual(s, 30, delta=1.5)
        self.assertAlmostEqual(e, 70, delta=1.5)
        self.assertIsNone(intro.common(sec(120), sec(120)))
        same = sec(300)
        self.assertIsNone(intro.common(same, same))  # the same video twice has no opening

    def test_agree(self):
        self.assertEqual(intro.agree([(30, 70), (31, 70), (200, 260)]), (31, 70))
        self.assertIsNone(intro.agree([]))

    def test_chapters(self):
        report = "    Chapter #0:0: start 0.000000, end 61.500000\n      Metadata:\n        title           : Cold open\n    Chapter #0:1: start 61.500000, end 121.000000\n      Metadata:\n        title           : Intro\n"
        self.assertEqual(intro.from_chapters(report), (61.5, 121.0))
        self.assertIsNone(intro.from_chapters(report.replace(": Intro", ": Introduction of the case")))


class Guide(unittest.TestCase):
    def test_numbers(self):
        for system, text, want in (("xmltv_ns", "0.2.0/1", "S01E03"), ("xmltv_ns", " 11 . 4 . ", "S12E05"), ("onscreen", "S2 E7", "S02E07"), ("onscreen", "S01E003", "S01E03"), ("xmltv_ns", "..", None), ("dd_progid", "EP0123", None)):
            el = ET.fromstring(f'<programme><episode-num system="{system}">{text}</episode-num></programme>')
            self.assertEqual(iptv.episode_number(el), want, text)


class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        db.run("INSERT OR IGNORE INTO users(id,name,pw,is_admin,created) VALUES(90,'Series tester','x',1,1)")
        db.run("INSERT INTO playlists(id,name,type,url) VALUES(90,'P','m3u','x')")
        db.run("INSERT INTO channels(id,playlist_id,key,name,position,epg_id,url) VALUES(90,90,'k','One',1,'one','x')")
        db.run("INSERT INTO libraries(id,name,kind,path) VALUES(90,'Shows','shows','/x')")

    def guide(self, *rows):
        db.run("DELETE FROM programmes WHERE playlist_id=90")
        for start, title, sub, ep in rows:
            db.run("INSERT INTO programmes(playlist_id,epg_id,start,stop,title,subtitle,ep) VALUES(90,'one',?,?,?,?,?)", start, start + 1800, title, sub, ep)

    def planned(self, title):
        return [(r["start"], r["ep"]) for r in db.all("SELECT start,ep FROM recordings WHERE title=? AND status='planned' ORDER BY start", title)]

    def test_every_episode(self):
        t = int(time.time()) // 60 * 60 + 7200
        ch = db.one("SELECT * FROM channels WHERE id=90")
        self.guide((t, "Home", "a", "S01E01"), (t + 3600, "Other", None, None), (t + 7200, "home", "b", "S01E02"), (t + 9000, "Home", "a", "S01E01"))
        with mock.patch.object(recorder.shutil, "disk_usage", return_value=mock.Mock(free=1 << 40)):
            sid = recorder.follow(ch, 90, "Home")["id"]
            self.assertEqual(self.planned("Home") + self.planned("home"), [(t, "S01E01"), (t + 7200, "S01E02")])
            recorder.delete(db.one("SELECT * FROM recordings WHERE title='home'"))  # one cancelled stays cancelled
            self.guide((t + 600, "Home", "a", "S01E01"), (t + 7200, "home", "b", "S01E02"), (t + 20000, "Home", "c", "S01E03"))
            recorder.plan_series()
            self.assertEqual(self.planned("Home"), [(t + 600, "S01E01"), (t + 20000, "S01E03")])
            self.assertEqual(self.planned("home"), [])
            # The news: no numbers, and the same text every day. Then every one is recorded.
            self.guide(*[(t + 86400 * i, "News", "The news of today", None) for i in range(4)])
            recorder.follow(ch, 90, "News")
            self.assertEqual(len(self.planned("News")), 4)
        recorder.unfollow(sid)
        self.assertEqual(self.planned("Home"), [])

    def test_go_on(self):
        now, u = int(time.time()), {"id": 90}
        db.run("INSERT INTO items(id,library_id,kind,title,path,added) VALUES(900,90,'show','S','s',?)", now - 90 * 86400)
        for e, added in ((1, 90), (2, 90), (3, 1)):
            db.run("INSERT INTO items(id,library_id,kind,parent_id,title,season,episode,path,duration,probe,added) VALUES(?,90,'episode',900,'E',1,?,?,1000,'{}',?)", 900 + e, e, f"e{e}", now - added * 86400)
        db.run("INSERT INTO items(id,library_id,kind,title,path,duration,added) VALUES(910,90,'movie','M','m',1000,1)")
        seen = lambda i, pos, done, ago: db.run("INSERT OR REPLACE INTO progress(user_id,item_id,position,watched,updated,played) VALUES(90,?,?,?,?,?)", i, pos, done, now - ago, now - ago)
        seen(901, 0, 1, 5 * 86400)
        seen(910, 400, 0, 2 * 86400)
        what = lambda: [(c["id"], c["why"]) for c in app._continue(u)]
        self.assertEqual(what(), [(910, "resume"), (902, "next")])
        self.assertEqual(app._fresh(u), {900: [903]})
        seen(902, 0, 1, 60)
        self.assertEqual(what(), [(903, "new"), (910, "resume")])
        app.item_hide(903, u)
        self.assertEqual(what(), [(910, "resume")])
        seen(903, 100, 0, -5)
        self.assertEqual(what(), [(903, "resume"), (910, "resume")])

    def test_all_episodes(self):
        db.run("INSERT INTO items(id,library_id,kind,title,path,added,tmdb_id) VALUES(950,90,'show','T','t',1,7)")
        answers = {"/tv/7": {"status": "Ended", "seasons": [{"season_number": 0}, {"season_number": 1}]}, "/tv/7/season/1": {"episodes": [{"episode_number": 1, "name": "One", "air_date": "2020-01-01"}, {"episode_number": 2, "name": "Two", "air_date": ""}]}}
        with mock.patch.object(metadata, "_get", side_effect=lambda p, **k: answers[p]):
            metadata._all_episodes({"id": 950, "tmdb_id": 7})
        self.assertEqual([tuple(r.values()) for r in db.all("SELECT episode,title,air FROM show_eps WHERE show_id=950")], [(1, "One", "2020-01-01"), (2, "Two", None)])
        self.assertGreater(db.val("SELECT eps_checked FROM items WHERE id=950"), time.time())
