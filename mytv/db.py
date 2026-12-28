"""SQLite storage. One connection per thread, WAL mode, autocommit."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

DATA = Path(os.path.abspath(os.environ.get("MYTV_DATA") or Path(__file__).resolve().parent.parent / "data"))
IMAGES = DATA / "images"
SUBS = DATA / "subs"
SAVER = DATA / "screensaver"  # pictures that people uploaded for it
FOUND = DATA / "found-subs"  # downloaded by someone
TRANSCODES = DATA / "transcodes"
PLAYLISTS = DATA / "playlists"

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE NOT NULL, pw TEXT NOT NULL,
  is_admin INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS libraries(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                 -- movie | show | episode
  parent_id INTEGER REFERENCES items(id) ON DELETE CASCADE,
  title TEXT NOT NULL, year INTEGER, season INTEGER, episode INTEGER,
  path TEXT UNIQUE, size INTEGER, mtime REAL, duration REAL, probe TEXT,
  overview TEXT, genres TEXT, rating REAL,
  poster TEXT, backdrop TEXT, thumb TEXT,
  tmdb_id INTEGER, meta_state INTEGER NOT NULL DEFAULT 0, added INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS items_parent ON items(parent_id, season, episode);
CREATE INDEX IF NOT EXISTS items_kind ON items(kind, title);
CREATE TABLE IF NOT EXISTS progress(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  position REAL NOT NULL DEFAULT 0, watched INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL,
  PRIMARY KEY(user_id, item_id));
CREATE TABLE IF NOT EXISTS item_favs(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, PRIMARY KEY(user_id, item_id));
CREATE TABLE IF NOT EXISTS playlists(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,   -- m3u | xtream
  url TEXT NOT NULL, username TEXT, password TEXT, epg_url TEXT, user_agent TEXT,
  refreshed INTEGER, status TEXT, error TEXT, channel_count INTEGER DEFAULT 0, programme_count INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS playlist_parts(         -- other lists that were put into a playlist, so it can be refreshed as a whole
  id INTEGER PRIMARY KEY AUTOINCREMENT, playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
  pos INTEGER NOT NULL, name TEXT NOT NULL, url TEXT NOT NULL, epg_url TEXT, user_agent TEXT, flag TEXT);
CREATE TABLE IF NOT EXISTS channels(
  id INTEGER PRIMARY KEY, playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
  key TEXT NOT NULL, name TEXT NOT NULL, position INTEGER NOT NULL, number TEXT, grp TEXT,
  logo TEXT, tvg_id TEXT, epg_id TEXT, url TEXT NOT NULL, headers TEXT, probe TEXT,
  UNIQUE(playlist_id, key));
CREATE INDEX IF NOT EXISTS channels_order ON channels(playlist_id, position);
CREATE INDEX IF NOT EXISTS channels_grp ON channels(grp);
CREATE TABLE IF NOT EXISTS channel_favs(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE, PRIMARY KEY(user_id, channel_id));
CREATE TABLE IF NOT EXISTS channel_recent(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE, watched INTEGER NOT NULL,
  PRIMARY KEY(user_id, channel_id));
CREATE TABLE IF NOT EXISTS programmes(
  playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
  epg_id TEXT NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL,
  title TEXT NOT NULL, subtitle TEXT, descr TEXT, category TEXT);
CREATE TABLE IF NOT EXISTS nas(id INTEGER PRIMARY KEY AUTOINCREMENT, host TEXT NOT NULL, share TEXT NOT NULL, folder TEXT NOT NULL, username TEXT NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS screens(
  id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, ask INTEGER NOT NULL DEFAULT 0,  -- ask = "Who is watching?" at the start
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL);                            -- who it starts with otherwise
CREATE TABLE IF NOT EXISTS screen_open(                                                -- who may start on it without a password
  screen_id INTEGER NOT NULL REFERENCES screens(id) ON DELETE CASCADE, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  PRIMARY KEY(screen_id, user_id));
CREATE TABLE IF NOT EXISTS group_flags(grp TEXT PRIMARY KEY, flag TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recordings(
  id INTEGER PRIMARY KEY, channel_id INTEGER REFERENCES channels(id) ON DELETE SET NULL, channel TEXT NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, title TEXT NOT NULL, subtitle TEXT, descr TEXT,
  start INTEGER NOT NULL, stop INTEGER NOT NULL,    -- the programme
  begin INTEGER NOT NULL, until INTEGER NOT NULL,   -- what is recorded, a bit wider
  status TEXT NOT NULL,                             -- planned | busy | finishing | done | failed
  error TEXT, path TEXT, item_id INTEGER REFERENCES items(id) ON DELETE SET NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS series(                 -- shows of which every episode is recorded
  id INTEGER PRIMARY KEY, channel_id INTEGER REFERENCES channels(id) ON DELETE SET NULL, channel TEXT NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, title TEXT NOT NULL, created INTEGER NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS series_skip(            -- cancelled one by one, so not planned again
  series_id INTEGER NOT NULL REFERENCES series(id) ON DELETE CASCADE, start INTEGER NOT NULL, ep TEXT, PRIMARY KEY(series_id, start));
CREATE TABLE IF NOT EXISTS cont_hidden(            -- taken off "Continue watching", until it is watched again
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  at INTEGER NOT NULL, PRIMARY KEY(user_id, item_id));
CREATE TABLE IF NOT EXISTS show_prefs(             -- the languages that someone chose for a show
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, show_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  audio TEXT, subs TEXT, PRIMARY KEY(user_id, show_id));
CREATE TABLE IF NOT EXISTS show_eps(               -- every episode that exists, according to TMDB
  show_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, season INTEGER NOT NULL, episode INTEGER NOT NULL,
  title TEXT, air TEXT, PRIMARY KEY(show_id, season, episode));
CREATE TABLE IF NOT EXISTS watchlist(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  added INTEGER NOT NULL, PRIMARY KEY(user_id, item_id));
CREATE TABLE IF NOT EXISTS collections(            -- put together by someone, only for that person
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, sort TEXT NOT NULL DEFAULT 'added',
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS collection_items(
  collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE, item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  added INTEGER NOT NULL, PRIMARY KEY(collection_id, item_id));
CREATE TABLE IF NOT EXISTS reminders(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE, title TEXT NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL,
  UNIQUE(user_id, channel_id, start));
CREATE TABLE IF NOT EXISTS remote_screens(         -- screens that a phone was the remote of; the keys themselves are not kept
  key TEXT PRIMARY KEY, name TEXT NOT NULL, seen INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS remote_phones(
  key TEXT PRIMARY KEY, screen TEXT NOT NULL REFERENCES remote_screens(key) ON DELETE CASCADE, pid TEXT NOT NULL, name TEXT NOT NULL, seen INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS saver_pics(             -- someone's own pictures for the screensaver
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, file TEXT NOT NULL, added INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS found_subs(             -- from OpenSubtitles
  id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE, file_id INTEGER NOT NULL,
  lang TEXT NOT NULL, file TEXT NOT NULL, added INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS shared(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,   -- video | photo | audio
  path TEXT UNIQUE NOT NULL, size INTEGER, thumb TEXT NOT NULL DEFAULT '',
  item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, added INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS programmes_when ON programmes(playlist_id, epg_id, start);
"""


def conn() -> sqlite3.Connection:
    c = getattr(_local, "c", None)
    if c is None:
        DATA.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DATA / "mytv.db", timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        _local.c = c
    return c


def _adopt():
    """Until version 2 this program was called Kijkkast. Takes over its database."""
    old, new = DATA / "kijkkast.db", DATA / "mytv.db"
    if new.exists() or not old.exists():
        return
    try:
        c = sqlite3.connect(old, timeout=3, isolation_level=None)
        c.execute("PRAGMA journal_mode=DELETE").fetchone()  # puts everything in the one file
        c.close()
        old.rename(new)
    except (sqlite3.OperationalError, OSError) as e:
        raise RuntimeError(f"Close Kijkkast first, then start MyTV again. ({e})") from None


PATHS = {"libraries": ["path"], "items": ["path", "poster", "backdrop", "thumb", "logo", "own_poster", "own_backdrop"], "shared": ["path", "thumb"], "recordings": ["path"]}


def _moved():
    """The database holds full paths. When the data folder was moved, also to another system or a container,
    the paths inside it are changed to the new place."""
    here, was = str(DATA), setting("data_dir")
    if was is None:  # before version 2 this was not written down, but the Shared folder is always in it
        p = val("SELECT path FROM libraries WHERE kind='shared'") or ""
        was = p[:-7] if p[-7:] in ("/shared", "\\shared") else here
    if was != here:
        def new(p):
            if not p or not p.startswith(was) or p[len(was):len(was) + 1] not in ("/", "\\"):
                return None
            sep = p[len(was)]
            return here + p[len(was):].replace(sep, os.sep)
        with tx():
            for table, columns in PATHS.items():
                for r in all(f"SELECT rowid AS n,{','.join(columns)} FROM {table}"):
                    for c in columns:
                        if (p := new(r[c])) is not None:
                            run(f"UPDATE {table} SET {c}=? WHERE rowid=?", p, r["n"])
            if (p := new(setting("recordings"))) is not None:
                set_setting("recordings", p)
            set_setting("data_dir", here)
    elif setting("data_dir") is None:
        set_setting("data_dir", here)


def init():
    _adopt()
    for d in (DATA, IMAGES, SUBS, TRANSCODES, PLAYLISTS):
        d.mkdir(parents=True, exist_ok=True)
    conn().executescript(SCHEMA)
    if "max_streams" not in {r["name"] for r in all("PRAGMA table_info(playlists)")}:  # added in 1.3
        run("ALTER TABLE playlists ADD COLUMN max_streams INTEGER")
        run("ALTER TABLE playlists ADD COLUMN told_streams INTEGER")
    if "avatar" not in {r["name"] for r in all("PRAGMA table_info(users)")}:  # added in 1.7
        run("ALTER TABLE users ADD COLUMN avatar TEXT")
        run("ALTER TABLE users ADD COLUMN theme TEXT")
        run("ALTER TABLE items ADD COLUMN logo TEXT")
    # until 2.12 collections were for everyone; those of people who are gone go to the first administrator
    run("UPDATE collections SET user_id=(SELECT MIN(id) FROM users WHERE is_admin=1) WHERE user_id IS NULL")
    if "saver" not in {r["name"] for r in all("PRAGMA table_info(users)")}:  # added in 2.6
        run("ALTER TABLE users ADD COLUMN saver TEXT")
    if "own_poster" not in {r["name"] for r in all("PRAGMA table_info(items)")}:  # added in 2.4
        run("ALTER TABLE items ADD COLUMN own_poster TEXT")
        run("ALTER TABLE items ADD COLUMN own_backdrop TEXT")
        run("ALTER TABLE items ADD COLUMN pv INTEGER NOT NULL DEFAULT 0")  # goes up when a picture changes, so browsers fetch it again
    if "place" not in {r["name"] for r in all("PRAGMA table_info(items)")}:  # added in 2.15
        run("ALTER TABLE items ADD COLUMN place TEXT")  # the folders above a film or show, as categories: Animated/Anime
    if "part" not in {r["name"] for r in all("PRAGMA table_info(channels)")}:  # added in 2.16
        run("ALTER TABLE channels ADD COLUMN part INTEGER NOT NULL DEFAULT 0")  # which of the playlist_parts it came from, 0: the list itself
    if "flag" not in {r["name"] for r in all("PRAGMA table_info(playlists)")}:  # added in 1.4
        run("ALTER TABLE playlists ADD COLUMN flag TEXT")
    if "intro_state" not in {r["name"] for r in all("PRAGMA table_info(items)")}:  # added in 2.1
        run("ALTER TABLE items ADD COLUMN intro_state INTEGER")  # empty: not looked for yet, 0: none, 1: found
        run("ALTER TABLE items ADD COLUMN intro_start REAL")
        run("ALTER TABLE items ADD COLUMN intro_end REAL")
        run("ALTER TABLE items ADD COLUMN eps_checked INTEGER")
        run("ALTER TABLE progress ADD COLUMN played INTEGER")  # when it was last really played, for the history
        run("UPDATE progress SET played=updated")
        run("ALTER TABLE programmes ADD COLUMN ep TEXT")
        run("ALTER TABLE recordings ADD COLUMN ep TEXT")
        run("ALTER TABLE recordings ADD COLUMN series_id INTEGER REFERENCES series(id) ON DELETE SET NULL")
    _moved()


def all(sql, *args):  # noqa: A001 - reads well at call sites: db.all(...)
    return [dict(r) for r in conn().execute(sql, args)]


def one(sql, *args):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def val(sql, *args):
    r = conn().execute(sql, args).fetchone()
    return r[0] if r else None


def run(sql, *args):
    return conn().execute(sql, args)


@contextmanager
def tx():
    c = conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


def setting(key, default=None):
    v = val("SELECT value FROM settings WHERE key=?", key)
    return default if v is None else json.loads(v)


def set_setting(key, value):
    run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        key, json.dumps(value))
