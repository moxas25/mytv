"""Pressing a key in the browser for full screen."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mytv import nudge  # noqa: E402


class Nudge(unittest.TestCase):
    def test_only_on_this_computer(self):
        with mock.patch.object(nudge.sys, "platform", "win32"):
            self.assertTrue(nudge.possible("127.0.0.1", "127.0.0.1"))
            self.assertTrue(nudge.possible("192.168.1.5", "192.168.1.5"))
            self.assertFalse(nudge.possible("192.168.1.9", "192.168.1.5"))
            self.assertFalse(nudge.possible(None, None))
        with mock.patch.object(nudge.sys, "platform", "linux"):
            self.assertFalse(nudge.possible("127.0.0.1", "127.0.0.1"))

    def test_only_the_window_of_mytv(self):
        for good in ("Home | MyTV - Google Chrome", "MyTV", "MyTV - Microsoft Edge", "Live TV | MyTV — Mozilla Firefox"):
            self.assertTrue(nudge._is_mytv(good), good)
        for bad in ("", "Bank - Google Chrome", "My TV guide", "mytv - Notepad", "MyTVs"):
            self.assertFalse(nudge._is_mytv(bad), bad)


if __name__ == "__main__":
    unittest.main()
