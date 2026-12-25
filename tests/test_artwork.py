"""Posters and banners that someone chose."""
import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import artwork, db, ff, metadata  # noqa: E402

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


class Art(unittest.TestCase):
    def setUp(self):
        db.init()
        lib = db.run("INSERT INTO libraries(name,kind,path) VALUES('x','movies',?)", tempfile.mkdtemp()).lastrowid
        self.id = db.run("INSERT INTO items(library_id,kind,title,path,added) VALUES(?,?,?,?,1)", lib, "movie", "Film", tempfile.mktemp()).lastrowid

    def row(self):
        return db.one("SELECT * FROM items WHERE id=?", self.id)

    def test_own_goes_first_and_survives_tmdb(self):
        artwork.save(self.id, "poster", PNG)
        own = self.row()["own_poster"]
        self.assertTrue(Path(own).exists())

        def tmdb(path, **_):
            return {"results": [{"id": 5, "title": "Film"}]} if path.startswith("/search") else {"id": 5, "title": "Film", "poster_path": "/p.jpg", "backdrop_path": "/b.jpg"}
        with mock.patch.object(metadata, "_get", tmdb), mock.patch.object(metadata, "_image", lambda p, s, n, e=".jpg": p and str(db.IMAGES / f"{n}{e}")):
            metadata.match(self.row())
        r = self.row()
        self.assertEqual((r["own_poster"], artwork.source(r, "poster"), artwork.source(r, "backdrop")), (own, "own", "tmdb"))
        artwork.save(self.id, "poster", PNG)
        self.assertFalse(Path(own).exists())  # the one before is cleaned up
        artwork.remove(self.id, "poster")
        self.assertEqual(artwork.source(self.row(), "poster"), "tmdb")
        self.assertEqual(list(db.IMAGES.glob(f"own-*-{self.id}-*")), [])

    def test_screensaver(self):
        a, b = (db.run("INSERT INTO users(name,pw,created) VALUES(?,'x',1)", n).lastrowid for n in ("saver-a", "saver-b"))
        f = db.IMAGES / "test.png"
        ff.run(["-y", "-f", "lavfi", "-i", "color=red:s=64x40", "-frames:v", "1", str(f)])
        pic = f.read_bytes()
        f.unlink()
        try:
            one, two = artwork.add_saver(a, pic), artwork.add_saver(b, pic)
            files = lambda: len(list(db.SAVER.iterdir()))  # noqa: E731
            self.assertEqual(files(), 4)  # a big and a small one each
            artwork.drop_saver(a, two)  # not theirs
            self.assertEqual(files(), 4)
            with self.assertRaises(artwork.ArtError):
                artwork.add_saver(a, b"<html>")
            with mock.patch.object(artwork, "MOST_SAVER", 1), self.assertRaisesRegex(artwork.ArtError, "Remove some"):
                artwork.add_saver(a, pic)
            artwork.drop_saver(a, one)
            artwork.drop_saver(b)
            self.assertEqual((files(), db.val("SELECT COUNT(*) FROM saver_pics")), (0, 0))
        finally:
            db.run("DELETE FROM users WHERE id IN (?,?)", a, b)

    def test_only_pictures(self):
        with mock.patch.object(ff, "run") as run:
            for bad in (b"", b"#EXTM3U\nfile:///etc/passwd", b"<html>", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"ffconcat version 1.0\nfile /etc/passwd"):
                with self.assertRaises(artwork.ArtError):
                    artwork.save(self.id, "poster", bad)
            run.assert_not_called()
        with self.assertRaises(artwork.ArtError):
            artwork.save(self.id, "poster", PNG[:40])
        self.assertIsNone(self.row()["own_poster"])
        self.assertEqual(list(db.IMAGES.glob("in-*")), [])

    def test_links(self):
        self.assertEqual(artwork.fetch("data:image/png;base64," + base64.b64encode(PNG).decode()), PNG)
        for bad in ("file:///etc/passwd", "poster.jpg", "", "ftp://x/y.jpg", "data:image/png;base64,@@"):
            with self.assertRaises(artwork.ArtError):
                artwork.fetch(bad)


if __name__ == "__main__":
    unittest.main()
