"""Moves a shared video or a recording into the Films or Shows folder, with a name that MyTV
(and any other media server) recognises. What people watched of it stays."""
import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path

from . import db, scanner, share

log = logging.getLogger("mytv")


class MoveError(Exception):
    pass


moving: dict[int, dict] = {}  # item -> {"done", "size", "error"}


def suggest(item: dict) -> dict:
    """What the file name says it is."""
    p = Path(item["path"])
    stem = re.sub(r" \(\d{4}-\d\d-\d\d \d\d\.\d\d\)( \(\d+\))?$", "", p.stem)  # the date that a recording gets
    ep = scanner.parse_episode(Path(stem + p.suffix)) if scanner.SE.search(stem) or scanner.XE.search(stem) else None
    title, year = scanner.parse_title(stem)
    out = {"kind": "shows" if ep else "movies", "title": ep["show"] if ep else title, "year": ep["year"] if ep else year,
           "season": ep["season"] if ep else 1, "episode": ep["episode"] if ep else None, "name": ep["title"] if ep else ""}
    if item["kind"] == "recording" and not ep:
        show = db.val("SELECT title FROM items WHERE kind='show' AND title=? COLLATE NOCASE", title)
        if show:
            last = db.one("SELECT season,episode FROM items WHERE parent_id=(SELECT id FROM items WHERE kind='show' AND title=? COLLATE NOCASE) ORDER BY season DESC, episode DESC", title)
            out.update(kind="shows", title=show, season=last["season"] if last else 1, episode=last["episode"] + 1 if last else 1)
    return out


def existing(lib: dict, title: str) -> tuple[int | None, str | None]:
    """A show that is already in this folder: its number, and what its own folder is called."""
    show = db.one("SELECT id, title FROM items WHERE kind='show' AND library_id=? AND title=? COLLATE NOCASE", lib["id"], title)
    if not show:
        return None, None
    path = db.val("SELECT path FROM items WHERE parent_id=? LIMIT 1", show["id"])
    info = scanner.parse_episode(Path(path).relative_to(lib["path"])) if path else None
    if not info or not info["dir"]:
        return show["id"], None
    parts = info["dir"]
    if info["loose"] and scanner._name(parts[-1]) != scanner._same(show["title"]):
        parts = (*parts, share.safe_name(show["title"] + ".x")[:-2])  # loose files in a category: give the show its own folder there
    return show["id"], "/".join(parts)


def target(lib: dict, ext: str, title: str, year=None, season=None, episode=None, name="") -> Path:
    def clean(s):
        return share.safe_name(s + ".x")[:-2]
    root = Path(lib["path"])
    title = clean(title)
    if lib["kind"] == "shows" and (show := existing(lib, title)[0]):  # written the way it already is
        title = clean(db.val("SELECT title FROM items WHERE id=?", show))
    if lib["kind"] == "movies":
        return root / f"{title}{f' ({year})' if year else ''}{ext}"
    tail = f" {clean(name)}" if name.strip() else ""
    return root / (existing(lib, title)[1] or title) / f"Season {season}" / f"{title} S{season:02d}E{episode:02d}{tail}{ext}"


def start(item: dict, lib: dict, title: str, year=None, season=None, episode=None, name=""):
    if item["id"] in moving and not moving[item["id"]]["error"]:
        raise MoveError("This video is already being moved.")
    if not title.strip():
        raise MoveError("Enter a title.")
    if lib["kind"] == "shows" and (season is None or not episode or not 0 <= season <= 99 or not 0 < episode <= 999):
        raise MoveError("Enter the season and the episode.")
    src = Path(item["path"])
    if not src.exists():
        raise MoveError("The file is not there any more.")
    if not os.path.isdir(lib["path"]):
        raise MoveError(f"The folder of {lib['name']} can't be found. Is the drive connected?")
    dst = target(lib, src.suffix.lower(), title.strip(), year, season, episode, name)
    if dst.exists():
        raise MoveError("There is already a video with this name in that folder. Choose another name.")
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        read_only = " USB drives and NAS folders are only read on the TV box." if lib["path"].startswith(("/srv/usb/", "/srv/nas/")) else ""
        raise MoveError(f"MyTV may not write in the folder of {lib['name']}.{read_only}") from None
    moving[item["id"]] = {"done": 0, "size": item["size"] or src.stat().st_size, "error": None}
    threading.Thread(target=_move, args=(item, lib, src, dst, {"title": title.strip(), "year": year, "season": season, "episode": episode, "name": name.strip()}), daemon=True).start()


def _move(item, lib, src: Path, dst: Path, info):
    job, part = moving[item["id"]], dst.with_name(dst.name + ".part")
    try:
        share.leaving.add(str(src))
        try:
            with share._lock:        # so that the shared folder isn't checked halfway
                os.rename(src, dst)  # same drive: done at once
                _settle(item, lib, dst, info)
        except PermissionError:
            raise
        except OSError:          # another drive: copy first, delete only when the copy is complete
            if shutil.disk_usage(dst.parent).free < job["size"] + 200 * 1024**2:
                raise MoveError(f"There is not enough space in the folder of {lib['name']}.") from None
            with open(src, "rb") as i, open(part, "wb") as o:
                while chunk := i.read(4 << 20):
                    o.write(chunk)
                    job["done"] += len(chunk)
                o.flush()
                os.fsync(o.fileno())
            if part.stat().st_size != src.stat().st_size:
                raise MoveError("The copy is not complete. Try again.") from None
            os.replace(part, dst)
            with share._lock:
                _settle(item, lib, dst, info)
            for _ in range(20):
                try:
                    src.unlink(missing_ok=True)
                    break
                except PermissionError:  # still being played; the copy is already in place
                    time.sleep(3)
        moving.pop(item["id"], None)
        scanner.scan_soon()  # looks up the poster
    except MoveError as e:
        job["error"] = str(e)
    except PermissionError:
        job["error"] = "This video is being played right now, or MyTV may not write in that folder. Stop it and try again."
    except Exception:
        log.exception("Moving %s", src)
        job["error"] = "Something went wrong while moving this video."
    finally:
        share.leaving.discard(str(src))
        part.unlink(missing_ok=True)


def _settle(item, lib, dst: Path, info):
    """The same video under its new name, so everyone's place in it stays."""
    st = dst.stat()
    parent = None
    if lib["kind"] == "shows":
        parent = existing(lib, info["title"])[0] or scanner.show_id(lib, {"show": info["title"], "year": info["year"], "dir": dst.relative_to(lib["path"]).parts[:-2]})
    with db.tx() as c:
        c.execute("DELETE FROM items WHERE path=? AND id!=?", (str(dst), item["id"]))  # in case a scan was faster
        c.execute("UPDATE items SET library_id=?,kind=?,parent_id=?,title=?,year=?,season=?,episode=?,path=?,size=?,mtime=?,added=?,meta_state=0 WHERE id=?",
                  (lib["id"], "episode" if parent else "movie", parent, (info["name"] or f"Episode {info['episode']}") if parent else info["title"],
                   None if parent else info["year"], info["season"] if parent else None, info["episode"] if parent else None,
                   str(dst), st.st_size, st.st_mtime, int(time.time()), item["id"]))
        c.execute("DELETE FROM shared WHERE item_id=?", (item["id"],))
        c.execute("DELETE FROM recordings WHERE item_id=?", (item["id"],))
