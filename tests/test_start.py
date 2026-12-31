"""How soon a film can start."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import streaming  # noqa: E402


class Start(unittest.TestCase):
    def session(self, pieces, running=True):
        s = streaming.Session.__new__(streaming.Session)
        s.kind, s.dead, s.restarts, s.dir = "file", False, 0, Path(tempfile.mkdtemp())
        s.proc = SimpleNamespace(poll=lambda: None if running else 0)
        if pieces:
            s.playlist.write_text("#EXTM3U\n" + "".join(f"#EXTINF:{p:.6f},\ns.ts\n" for p in pieces))
        return s

    def test_not_before_the_place_is_there(self):
        self.assertFalse(self.session([10]).wait_ready(0.4, 10, 12))   # the piece at 10 seconds is still missing
        self.assertTrue(self.session([10, 10, 10]).wait_ready(0.4, 10, 12))

    def test_a_slow_computer_does_not_wait_for_the_extra(self):
        self.assertTrue(self.session([1]).wait_ready(3, 0, 2))

    def test_the_end_of_a_film(self):
        self.assertTrue(self.session([3], running=False).wait_ready(0.4, 5, 12))
        self.assertFalse(self.session([], running=False).wait_ready(0.4))

    def test_live(self):
        self.assertTrue(self.session([2]).wait_ready(0.4))


if __name__ == "__main__":
    unittest.main()
