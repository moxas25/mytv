"""The name of this MyTV at home."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import address  # noqa: E402


class Name(unittest.TestCase):
    def test_show(self):
        for text, want in {"tv.home": ("tv.home", 8787, "http://tv.home:8787"), " TV.Home/ ": ("tv.home", 8787, "http://tv.home:8787"), "tv.home:80": ("tv.home", None, "http://tv.home"),
                           "http://tv.home": ("tv.home", None, "http://tv.home"), "https://tv.home": ("tv.home", None, "https://tv.home"), "https://tv.home:8443": ("tv.home", 8443, "https://tv.home:8443"),
                           "mijn-pc": ("mijn-pc", 8787, "http://mijn-pc:8787"), "caf\u00e9.home": ("xn--caf-dma.home", 8787, "http://xn--caf-dma.home:8787")}.items():
            self.assertEqual(tuple(address.show(text).values()), want, text)

    def test_wrong(self):
        for text in ("", "tv home", "tv.home/films", "http://", "ftp://tv.home", "mo@tv.home", "tv..home", "tv.home:99999", "-tv.home", "<b>"):
            with self.assertRaises(ValueError, msg=text):
                address.parse(text)
