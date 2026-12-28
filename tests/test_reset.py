"""A new password from the command line."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import app, db, reset  # noqa: E402


class Reset(unittest.TestCase):
    def setUp(self):
        db.init()
        db.run("DELETE FROM users")
        self.sam, self.mo = app._new_user("Sam", "geheim2", False), app._new_user("Mo", "geheim1", True)
        for t, uid in (("a", self.mo), ("b", self.sam)):
            db.run("INSERT INTO sessions VALUES(?,?,1)", t, uid)

    def go(self, answers, typed):
        with mock.patch("builtins.input", side_effect=answers), mock.patch("getpass.getpass", side_effect=typed), mock.patch("builtins.print"):
            reset.main()

    def ok(self, uid, pw):
        return app.check_pw(pw, db.val("SELECT pw FROM users WHERE id=?", uid))

    def test_the_administrator_comes_first(self):
        self.go([""], ["short", "nieuw123", "anders", "nieuw123", "nieuw123"])  # too short, not the same, right
        self.assertTrue(self.ok(self.mo, "nieuw123"))
        self.assertFalse(self.ok(self.mo, "geheim1"))
        self.assertTrue(self.ok(self.sam, "geheim2"))
        self.assertEqual([r["user_id"] for r in db.all("SELECT user_id FROM sessions")], [self.sam])

    def test_someone_else_by_name(self):
        self.go(["9", "sam"], ["nieuw123", "nieuw123"])
        self.assertTrue(self.ok(self.sam, "nieuw123") and self.ok(self.mo, "geheim1"))
        self.assertEqual(db.val("SELECT is_admin FROM users WHERE id=?", self.sam), 0)

    def test_stopping_changes_nothing(self):
        with self.assertRaises(SystemExit):
            self.go([""], ["nieuw123", KeyboardInterrupt])
        self.assertTrue(self.ok(self.mo, "geheim1"))

    def test_no_administrator_left(self):
        db.run("DELETE FROM users WHERE id=?", self.mo)
        self.go([], ["nieuw123", "nieuw123"])
        self.assertEqual(db.val("SELECT is_admin FROM users WHERE id=?", self.sam), 1)

    def test_no_accounts(self):
        db.run("DELETE FROM users")
        with self.assertRaises(SystemExit) as c:
            self.go([], [])
        self.assertIn("no accounts", str(c.exception))


if __name__ == "__main__":
    unittest.main()
