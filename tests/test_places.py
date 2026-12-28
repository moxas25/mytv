"""Folders above a show or film are categories."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import app, db, mover, scanner  # noqa: E402

A = "Animated/Anime/"
C = "Animated/Cartoon/"
SHOWS = [A + "Code Geass Rozé of the Recapture/Watch Code Geass Rozé of the Recapture Episode 1 English Dubbed.mp4",
         A + "Code geass/Season 1/Watch Code Geass Lelouch of the Rebellion Episode 2 English Dubb.mp4",
         A + "Code geass/Season 2/Watch Code Geass Lelouch of the Rebellion R2 Episode 1 English D.mp4",
         A + "Gurren Lagann/Gurren Lagann Episode 1.mp4", A + "Gurren Lagann/Gurren Lagann Episode 2.mp4",
         C + "Aang/season 1/Watch Avatar The Last Airbender Book 1 Water Episode 10 Jet Onli.mp4",
         C + "Invincible/Season 2/Invincible Episode season 2 episode 1.mp4",
         C + "Seven/Season 1/Avatar - Seven Havens (2026) - S01E02 - Into the Storm.mkv",
         "Loki/Season 1/Loki (2021) - S01E01 - Glorious Purpose (1080p BluRay x265 Silence).mkv"]
FILMS = ["Marvel/Ant-Man 2160p h264.mp4", "Marvel/Thor.Love.and.Thunder.2022.1080p.mkv", "Marvel/Phase 3/Thor Ragnarok (2017)/Thor Ragnarok.mkv", "Night Train (2021)/film.mkv",
         "Harry Potter/Harry Potter and the Goblet of Fire (2005).mkv", "Heat (1995).mkv", "Best of 2023/Barbie.mkv", "Best of 2023/Oppenheimer.mkv"]


class Reading(unittest.TestCase):
    def test_which_folder_is_the_show(self):
        for path, want in {
            SHOWS[0]: ("Code Geass Rozé of the Recapture", 1, 1, "", "Animated/Anime"), SHOWS[1]: ("Code geass", 1, 2, "", "Animated/Anime"),
            SHOWS[2]: ("Code geass", 2, 1, "", "Animated/Anime"), SHOWS[3]: ("Gurren Lagann", 1, 1, "", "Animated/Anime"),
            SHOWS[5]: ("Aang", 1, 10, "Jet", "Animated/Cartoon"), SHOWS[6]: ("Invincible", 2, 1, "", "Animated/Cartoon"),
            SHOWS[7]: ("Seven", 1, 2, "Into the Storm", "Animated/Cartoon"), SHOWS[8]: ("Loki", 1, 1, "Glorious Purpose", ""),
            "Naruto/Arc of the bridge/Naruto - 07.mkv": ("Naruto", 1, 7, "", ""), "Anime/Naruto Season 2/Naruto - 07.mkv": ("Naruto", 2, 7, "", "Anime"),
            "Loki/Loki.S02.1080p.WEB/Loki.S02E03.1080p.mkv": ("Loki", 2, 3, "", ""), "Anime/Bleach/Bleach.S01E02.720p-GRP/Bleach.S01E02.720p.mkv": ("Bleach", 1, 2, "", "Anime"),
            "Kids/Bumba/Seizoen 3/Disc 1/05.mkv": ("Bumba", 3, 5, "", "Kids"), "Some.Show.Season.2.Episode.4.mkv": ("Some Show", 2, 4, "", ""),
            "Drama/The English/The English S01E01 English Heritage.mkv": ("The English", 1, 1, "English Heritage", "Drama"),
        }.items():
            i = scanner.parse_episode(Path(path))
            self.assertIsNotNone(i, path)
            self.assertEqual((i["show"], i["season"], i["episode"], i["title"], "/".join(i["place"])), want, path)

    def test_loose_files_in_a_category(self):
        got = scanner.parse_episodes([Path(p) for p in ("Anime/Bleach/Season 1/Bleach S01E01.mkv", "Anime/One Piece - 01.mkv", "Aang/Avatar Episode 3.mkv")])
        self.assertEqual([(i["show"], "/".join(i["place"])) for i in got.values()], [("Bleach", "Anime"), ("One Piece", "Anime"), ("Aang", "")])


class Sorting(unittest.TestCase):
    def setUp(self):
        db.init()
        db.run("DELETE FROM libraries")
        db.run("DELETE FROM settings WHERE key LIKE 'sorted:%'")
        db.run("DELETE FROM users")
        self.u = {"id": app._new_user("Mo", "geheim1", True), "is_admin": 1}
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        probe = mock.patch.object(scanner.ff, "probe_file", lambda p: {"duration": 100, "subs": []})
        probe.start()
        self.addCleanup(probe.stop)
        self.addCleanup(self.tmp.cleanup)

    def lib(self, kind, files):
        d = self.root / kind
        for i, f in enumerate(files):
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_bytes(b"x" * (i + 1))
        return db.one("SELECT * FROM libraries WHERE id=?", db.run("INSERT INTO libraries(name,kind,path) VALUES('t',?,?)", kind, str(d)).lastrowid)

    def shows(self):
        return {r["title"]: (r["place"] or "", r["n"]) for r in db.all("SELECT title,place,(SELECT COUNT(*) FROM items e WHERE e.parent_id=s.id) n FROM items s WHERE kind='show'")}

    WANT = {"Code Geass Rozé of the Recapture": ("Animated/Anime", 1), "Code geass": ("Animated/Anime", 2), "Gurren Lagann": ("Animated/Anime", 2), "Aang": ("Animated/Cartoon", 1),
            "Invincible": ("Animated/Cartoon", 1), "Seven": ("Animated/Cartoon", 1), "Loki": ("", 1)}

    def test_from_one_big_show(self):
        lib = self.lib("shows", SHOWS)
        for name, where in (("Animated", SHOWS[:8]), ("Loki", SHOWS[8:])):  # how 2.14 left it
            sid = db.run("INSERT INTO items(library_id,kind,title,path,added) VALUES(?,'show',?,?,1)", lib["id"], name, f"show:{lib['id']}:{name.lower()}").lastrowid
            for i, f in enumerate(where):
                p = self.root / "shows" / f
                db.run("INSERT INTO items(library_id,kind,parent_id,title,season,episode,path,size,mtime,duration,probe,added) VALUES(?,'episode',?,?,1,?,?,?,?,100,'{}',1)",
                       lib["id"], sid, scanner._before_2_15(Path(f))[1] or f"Episode {i}", i, str(p), p.stat().st_size, p.stat().st_mtime)
        seen = db.val("SELECT id FROM items WHERE path LIKE '%Jet Onli%'")
        db.run("INSERT INTO progress(user_id,item_id,position,watched,updated) VALUES(?,?,42,0,1)", self.u["id"], seen)
        scanner._scan_library(lib)
        self.assertEqual(self.shows(), self.WANT)
        self.assertEqual(tuple(db.one("SELECT i.title,i.season,i.episode,s.title show,p.position FROM items i JOIN items s ON s.id=i.parent_id JOIN progress p ON p.item_id=i.id").values()), ("Jet", 1, 10, "Aang", 42))
        ids = db.all("SELECT id,parent_id,title FROM items ORDER BY id")
        scanner._scan_library(lib)
        self.assertEqual(db.all("SELECT id,parent_id,title FROM items ORDER BY id"), ids)  # and then nothing changes any more
        self.assertEqual([(r["name"], len(r["items"])) for r in app._by_place(self.u)], [("Anime", 3), ("Cartoon", 3)])
        self.assertEqual(mover.target(lib, ".mkv", "Gurren Lagann", None, 2, 1).relative_to(self.root / "shows").as_posix(), A + "Gurren Lagann/Season 2/Gurren Lagann S02E01.mkv")

    def test_moving_folders_keeps_everything(self):
        lib = self.lib("shows", SHOWS)
        scanner._scan_library(lib)
        self.assertEqual(self.shows(), self.WANT)
        before = {r["id"] for r in db.all("SELECT id FROM items")}
        (self.root / "shows/Live action").mkdir()
        (self.root / "shows/Loki").rename(self.root / "shows/Live action/Loki")
        (self.root / "shows/Animated").rename(self.root / "shows/Drawn")
        scanner._scan_library(lib)
        self.assertEqual({t: p for t, (p, _) in self.shows().items()}, {t: "Live action" if t == "Loki" else p.replace("Animated", "Drawn") for t, (p, _) in self.WANT.items()})
        self.assertEqual({r["id"] for r in db.all("SELECT id FROM items")}, before)

    def test_films(self):
        lib = self.lib("movies", FILMS)
        scanner._scan_library(lib)
        got = {r["title"]: (r["year"], r["place"] or "") for r in db.all("SELECT title,year,place FROM items")}
        self.assertEqual(got, {"Ant-Man": (None, "Marvel"), "Thor Love and Thunder": (2022, "Marvel"), "Thor Ragnarok": (2017, "Marvel/Phase 3"), "Night Train": (2021, ""),
                               "Harry Potter and the Goblet of Fire": (2005, "Harry Potter"), "Heat": (1995, ""), "Barbie": (None, "Best of 2023"), "Oppenheimer": (None, "Best of 2023")})
        (self.root / "movies/Marvel/Ant-Man 2160p h264.mp4").rename(self.root / "movies/Ant-Man 2160p h264.mp4")
        was = db.val("SELECT id FROM items WHERE title='Ant-Man'")
        scanner._scan_library(lib)
        self.assertEqual(tuple(db.one("SELECT id,place FROM items WHERE title='Ant-Man'").values()), (was, ""))


if __name__ == "__main__":
    unittest.main()
