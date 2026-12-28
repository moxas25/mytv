"""Putting IPTV lists together."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import app, combine, db, iptv  # noqa: E402


def m3u(*channels):
    return "#EXTM3U\n" + "".join(f'#EXTINF:-1 tvg-id="{n}.nl" group-title="{g}",{n}\n{u}\n' for n, g, u in channels)


NL = m3u(("NPO 1", "General", "http://a/1.m3u8"), ("NPO 2", "General", "http://a/2.m3u8"), ("NPO 3", "Kids", "http://a/3.m3u8"))
MORE = m3u(("Een", "News", "http://A/1.m3u8/"), ("NPO 1", "News", "http://b/9.m3u8"), ("RTL", "News", "http://b/4.m3u8"))  # the first is NPO 1 under another name


class Combine(unittest.TestCase):
    def setUp(self):
        db.init()
        db.run("DELETE FROM playlists")
        db.run("DELETE FROM users")
        db.run("DELETE FROM recordings")
        self.u = {"id": app._new_user("Mo", "geheim1", True), "is_admin": 1}
        for name in ("refresh_soon",):
            p = mock.patch.object(iptv, name, iptv.refresh)  # at once
            p.start()
            self.addCleanup(p.stop)
        self.nl, self.more = self.add("Netherlands", NL, "nl"), self.add("more", MORE, "be")

    def add(self, name, text, flag=None, **kw):
        pid = app.add_playlist(name=name, type="m3u", url="", username="", password="", epg_url="", user_agent=kw.get("ua", ""), content=text)["id"]
        db.run("UPDATE playlists SET flag=? WHERE id=?", flag, pid)
        return pid

    def names(self, pid):
        return [r["name"] for r in db.all("SELECT name FROM channels WHERE playlist_id=? ORDER BY position", pid)]

    def ch(self, pid, name):
        return db.val("SELECT id FROM channels WHERE playlist_id=? AND name=?", pid, name)

    def test_merge(self):
        een, rtl, npo1 = self.ch(self.more, "Een"), self.ch(self.more, "RTL"), self.ch(self.nl, "NPO 1")
        for c in (een, rtl):
            app.fav_channel(c, True, self.u)
        db.run("INSERT INTO reminders(user_id,channel_id,title,start,stop) VALUES(?,?,'x',1,2)", self.u["id"], een)
        db.run("INSERT INTO recordings(channel_id,channel,title,start,stop,begin,until,status,created) VALUES(?,'Een','x',1,2,1,2,'planned',1)", een)
        for pid, epg, title in ((self.nl, "npo", "ours"), (self.more, "npo", "theirs"), (self.more, "rtl", "new")):
            db.run("INSERT INTO programmes(playlist_id,epg_id,start,stop,title) VALUES(?,?,1,2,?)", pid, epg, title)
        info = combine.about(self.nl)
        self.assertEqual([(o["name"], o["count"], o["double"]) for o in info["others"]], [("more", 3, 1)])
        self.assertEqual(combine.merge(self.nl, [self.more, self.nl]), {"double": 1, "channels": 5})
        self.assertEqual(self.names(self.nl), ["NPO 1", "NPO 2", "NPO 3", "NPO 1", "RTL"])
        self.assertIsNone(db.one("SELECT 1 FROM playlists WHERE id=?", self.more))
        self.assertEqual({r["channel_id"] for r in db.all("SELECT channel_id FROM channel_favs")}, {npo1, rtl})  # the favourite of the double one went to the one that stays
        self.assertEqual((db.val("SELECT channel_id FROM reminders"), db.val("SELECT channel_id FROM recordings")), (npo1, npo1))
        self.assertEqual({r["title"] for r in db.all("SELECT title FROM programmes WHERE playlist_id=?", self.nl)}, {"ours", "new"})
        self.assertEqual({c["name"]: c["flag"] for c in app._channels(self.u, folder=self.nl)}["RTL"], "be")  # keeps its own flag
        ids = db.all("SELECT id,name,key FROM channels ORDER BY id")
        for _ in range(2):
            iptv.refresh(self.nl)
        self.assertEqual(db.all("SELECT id,name,key FROM channels ORDER BY id"), ids)
        self.assertEqual(db.val("SELECT status FROM playlists WHERE id=?", self.nl), "ok")
        # and apart again
        part = combine.about(self.nl)["parts"][0]
        self.assertEqual((part["name"], part["count"]), ("more", 2))
        new = combine.split(self.nl, part["id"])
        self.assertEqual((self.names(self.nl), self.names(new)), (["NPO 1", "NPO 2", "NPO 3"], ["Een", "NPO 1", "RTL"]))
        self.assertEqual(self.ch(new, "RTL"), rtl)

    def test_merge_a_merged_one(self):
        third = self.add("third", m3u(("X", "", "http://c/1"), ("RTL again", "", "http://b/4.m3u8")))
        combine.merge(self.more, [third])
        combine.merge(self.nl, [self.more])
        want = ["NPO 1", "NPO 2", "NPO 3", "NPO 1", "RTL", "X"]
        self.assertEqual(sorted(self.names(self.nl)), sorted(want))
        ids = {r["id"] for r in db.all("SELECT id FROM channels")}
        iptv.refresh(self.nl)
        self.assertEqual(sorted(self.names(self.nl)), sorted(want))
        self.assertEqual({r["id"] for r in db.all("SELECT id FROM channels")}, ids)
        app.remove_playlist(self.nl, None)
        self.assertEqual((db.val("SELECT COUNT(*) FROM playlist_parts"), db.val("SELECT COUNT(*) FROM channels")), (0, 0))

    def test_files(self):
        files = lambda: len(list(db.PLAYLISTS.glob("*.m3u")))  # noqa: E731
        had = files()
        self.assertEqual(combine.add(self.nl, "nieuw", MORE), {"name": "nieuw", "found": 3, "added": 2, "double": 1})
        self.assertEqual(combine.add(self.nl, "nog eens", MORE), {"name": "nog eens", "found": 3, "added": 0, "double": 3})
        self.assertEqual((files(), len(self.names(self.nl)), len(combine.about(self.nl)["parts"])), (had + 1, 5, 1))
        for text in ("hello", "", m3u(("Film", "", "http://a/movie/u/p/1.mkv"))):
            self.assertRaises(combine.CombineError, combine.add, self.nl, "x", text)
        combine.take_out(self.nl, combine.about(self.nl)["parts"][0]["id"])
        self.assertEqual((files(), len(self.names(self.nl))), (had, 3))

    def test_one_source_is_down(self):
        combine.merge(self.nl, [self.more])
        db.run("UPDATE playlist_parts SET url='file:gone.m3u'")
        iptv.refresh(self.nl)
        self.assertEqual(len(self.names(self.nl)), 5)
        p = db.one("SELECT status,error FROM playlists WHERE id=?", self.nl)
        self.assertEqual(p["status"], "ok")
        self.assertIn("more", p["error"])

    def test_subscriptions_stay_apart(self):
        db.run("UPDATE playlists SET told_streams=1 WHERE id=?", self.more)
        for a, b in ((self.nl, self.more), (self.more, self.nl)):
            self.assertRaises(combine.CombineError, combine.merge, a, [b])
        self.assertRaises(combine.CombineError, combine.add, self.more, "x", NL)
        self.assertRaises(combine.CombineError, combine.add, self.nl, "x", "", "http://s/get.php?username=a&password=b")
        self.assertEqual(combine.about(self.nl)["others"], [])


if __name__ == "__main__":
    unittest.main()
