"""A data folder from before the new name, or from another place."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def start(data):
    r = subprocess.run([sys.executable, "-c", "from mytv import db; db.init()"], cwd=ROOT, env={**os.environ, "MYTV_DATA": str(data)}, capture_output=True, text=True)
    return r.stderr


class Moved(unittest.TestCase):
    def test_old_windows_folder(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t).resolve() / "data"
            self.assertEqual(start(d), "")
            was = r"C:\Mo\kijkkast\data"
            c = sqlite3.connect(d / "mytv.db")
            c.execute("PRAGMA journal_mode=DELETE")
            c.execute("DELETE FROM settings WHERE key='data_dir'")
            c.execute("INSERT INTO libraries VALUES(1,'Shared','shared',?),(2,'Films','movies','C:\\Mo\\kijkkast\\data2')", (was + r"\shared",))
            c.execute("INSERT INTO shared(name,kind,path,added) VALUES('a','photo',?,1)", (was + r"\shared\a b.jpg",))
            c.commit()
            c.close()
            (d / "mytv.db").rename(d / "kijkkast.db")
            self.assertEqual(start(d), "")
            c = sqlite3.connect(d / "mytv.db")
            self.assertEqual(c.execute("SELECT path FROM shared").fetchone()[0], str(d / "shared" / "a b.jpg"))
            self.assertEqual([p for p, in c.execute("SELECT path FROM libraries ORDER BY id")], [str(d / "shared"), r"C:\Mo\kijkkast\data2"])  # films elsewhere stay
            c.close()
            self.assertFalse((d / "kijkkast.db").exists())
            new = d.rename(d.parent / "elsewhere")  # and once more, now to another folder
            self.assertEqual(start(new), "")
            c = sqlite3.connect(new / "mytv.db")
            self.assertEqual(c.execute("SELECT path FROM shared").fetchone()[0], str(new / "shared" / "a b.jpg"))
            c.close()
