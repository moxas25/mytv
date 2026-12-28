"""A new password without knowing the old one, for whoever can use the computer that MyTV runs on:  python run.py --password"""
import getpass
import sys

from . import db


def people() -> list[dict]:
    return db.all("SELECT id,name,is_admin FROM users ORDER BY is_admin DESC, id") if (db.DATA / "mytv.db").is_file() else []


def set_password(uid: int, new: str) -> bool:
    """Everyone signed in with this account has to sign in again. True when it became the administrator, because there was none."""
    from .app import hash_pw
    with db.tx() as c:
        c.execute("UPDATE users SET pw=? WHERE id=?", (hash_pw(new), uid))
        for table in ("sessions", "screen_open"):
            c.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
        return c.execute("UPDATE users SET is_admin=1 WHERE id=? AND NOT EXISTS (SELECT 1 FROM users WHERE is_admin=1)", (uid,)).rowcount > 0


def choose(who: list[dict]) -> dict:
    if len(who) == 1:
        return who[0]
    print("\nWhose password?\n")
    for i, u in enumerate(who, 1):
        print(f"  {i}. {u['name']}{'  (administrator)' if u['is_admin'] else ''}")
    while True:
        said = input(f"\nNumber or name [1, {who[0]['name']}]: ").strip()
        for i, u in enumerate(who, 1):
            if said.lower() == u["name"].lower() or said == str(i) or (not said and i == 1):
                return u
        print("That one is not in the list.")


def main():
    if not (who := people()):
        sys.exit("There are no accounts yet. Open MyTV in a browser to make the first one.")
    db.init()  # brings a database of an older version up to date
    try:
        u = choose(who)
        print(f"\nA new password for {u['name']}. You don't see what you type.\n")
        while True:
            new = getpass.getpass("New password: ")
            if len(new) < 6:
                print("Use at least 6 characters.\n")
            elif getpass.getpass("Once more:    ") != new:
                print("These two are not the same. Try again.\n")
            else:
                break
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nNothing was changed.")
    boss = set_password(u["id"], new)
    print(f"\nDone. Sign in as {u['name']} with the new password; MyTV can stay on.")
    if boss:
        print(f"There was no administrator any more, so {u['name']} is one now.")
    print("If MyTV says there were too many wrong passwords, wait five minutes first.")
