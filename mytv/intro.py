"""Finds the opening of a show, so that people can skip it.

Episodes of one season share the same opening tune. The sound of the first ten minutes becomes a row of
fingerprints, 16 per second, that look at how the tones change and not at how loud they are. Where two episodes
have the same fingerprints for a while, that is the opening. Chapters in the file go first, when someone named them.
"""
import logging
import queue
import random
import re
import threading

from . import db, ff

log = logging.getLogger("mytv")
RATE, BANDS, LAG = 16, 33, 8        # fingerprints per second, tone bands, and how far back each one looks (in fingerprints)
LONGEST, SHORTEST = 150, 12         # seconds that an opening can last
SEARCH = 600                        # look for it in the first ten minutes
NEIGHBOURS = 4                      # how many other episodes to compare with
CHAPTER = re.compile(r"Chapter #\d+:\d+: start ([\d.]+), end ([\d.]+)\s+Metadata:\s+title\s*: (.+)")
NAMED = re.compile(r"^(intro|opening|op|opening credits|main titles?|title sequence|generique|générique|leader|vorspann)\b(?!uction)", re.I)

_todo: queue.Queue = queue.Queue()
_waiting: set[int] = set()


def from_chapters(report: str) -> tuple[float, float] | None:
    for a, b, title in CHAPTER.findall(report):
        if NAMED.match(title.strip()) and 5 <= float(b) - float(a) <= 240:
            return float(a), float(b)
    return None


def listen(path: str, seconds: int) -> list[int] | None:
    """The fingerprints of the first part of a video. Silence gives random ones, so it is never alike."""
    w = seconds * RATE
    r = ff.run_quiet(["-loglevel", "error", "-threads", "1", "-t", str(seconds), "-i", path, "-vn", "-sn", "-dn", "-filter_complex",
                      f"[0:a:0]aresample=8000,aformat=channel_layouts=mono,apad=whole_dur={seconds},atrim=0:{seconds},showspectrumpic=s={w}x1024:legend=0:scale=log:saturation=0,"
                      f"crop={w}:512:0:384,scale={w}:{BANDS}:flags=area,format=gray", "-frames:v", "1", "-f", "rawvideo", "-"], timeout=300)
    pic = r.stdout
    if len(pic) != w * BANDS:
        log.info("Can't listen to %s: %s", path, r.stderr[-200:])
        return None
    rows = [pic[w * y:w * y + w] for y in range(BANDS)]
    steps = [[a - b for a, b in zip(rows[y], rows[y + 1])] for y in range(BANDS - 1)]
    noise = random.Random(len(path))
    out = []
    for t in range(w):
        if t < LAG or max(row[t] for row in rows) < 10:
            out.append(noise.getrandbits(32))
            continue
        v = 0
        for s in steps:
            v = v << 1 | (s[t] > s[t - LAG])
        out.append(v)
    return out


def common(a: list[int], b: list[int]) -> tuple[float, float] | None:
    """The longest stretch of `a` that is also somewhere in `b`, in seconds."""
    pack = lambda x: int.from_bytes(b"".join(v.to_bytes(4, "little") for v in x), "little")
    big_a, big_b, best = pack(a), pack(b), []
    low = SHORTEST * RATE
    for shift in range(-(len(b) - low), len(a) - low):  # a[shift + k] against b[k]
        n = min(len(a) - shift, len(b)) if shift >= 0 else min(len(a), len(b) + shift)
        x = (big_a >> 32 * shift) ^ big_b if shift >= 0 else big_a ^ (big_b >> 32 * -shift)
        x &= (1 << 32 * n) - 1
        best.append((16 * n - x.bit_count(), shift))  # by chance half of the bits are the same
    best.sort(reverse=True)
    found = None
    for _, shift in best[:12]:
        k0, k1 = max(0, -shift), min(len(b), len(a) - shift)
        far = [(a[shift + k] ^ b[k]).bit_count() for k in range(k0, k1)]
        half, total, start = RATE, sum(far[:RATE]), None
        for i in range(len(far) + 1):
            if i < len(far):
                total += (far[i + half] if i + half < len(far) else 16) - (far[i - half] if i >= half else 16)
                total = total if i else sum(far[:half]) + 16 * half
            alike = i < len(far) and total / (2 * half) < 11
            if alike and start is None:
                start = i
            elif not alike and start is not None:
                sec = (i - start) / RATE
                if sec >= SHORTEST and (found is None or sec > found[1] - found[0]):
                    s = (k0 + shift + start) / RATE
                    found = (s, s + sec)
                start = None
    return found if found and found[1] - found[0] <= LONGEST else None


def agree(found: list[tuple[float, float]]) -> tuple[float, float] | None:
    """The opening that most of the comparisons point to."""
    best = None
    for s, e in found:
        same = [(a, b) for a, b in found if min(b, e) - max(a, s) > .6 * (max(b, e) - min(a, s))]
        if best is None or (len(same), e - s) > (len(best), best[0][1] - best[0][0]):
            best = sorted(same, key=lambda x: x[0] - x[1])
    if not best:
        return None
    mid = lambda x: sorted(x)[len(x) // 2]
    return round(mid([a for a, _ in best]), 1), round(mid([b for _, b in best]), 1)


# ---- the work -------------------------------------------------------------

def want(item: dict):
    """Asks for the openings of the season of this episode. The episode itself goes first."""
    if item["kind"] != "episode" or item["intro_state"] is not None or item["id"] in _waiting:
        return
    _waiting.add(item["id"])
    _todo.put(item["id"])


def start():
    threading.Thread(target=_work, daemon=True).start()


def _work():
    while True:
        iid = _todo.get()
        try:
            _season(iid)
        except Exception:
            log.exception("Looking for the opening")
            db.run("UPDATE items SET intro_state=0 WHERE id=? AND intro_state IS NULL", iid)
        finally:
            _waiting.discard(iid)


def _save(iid, found):
    db.run("UPDATE items SET intro_state=?, intro_start=?, intro_end=? WHERE id=?", 1 if found else 0, *(found or (None, None)), iid)


def _season(iid: int):
    it = db.one("SELECT * FROM items WHERE id=?", iid)
    if not it or it["intro_state"] is not None:
        return
    # Also the ones where nothing was found: there may be more episodes to compare with now.
    eps = db.all("SELECT id,path,episode,duration,intro_state FROM items WHERE parent_id=? AND season=? AND duration>60 ORDER BY episode", it["parent_id"], it["season"])
    if len(eps) < 2:
        return
    eps.sort(key=lambda e: abs(e["episode"] - it["episode"]))
    prints: dict[int, list[int] | None] = {}
    chapters: dict[int, tuple | None] = {}

    def chapter(e):
        if e["id"] not in chapters:
            chapters[e["id"]] = from_chapters(ff.run_quiet(["-i", e["path"]], timeout=60).stderr.decode("utf-8", "replace"))
        return chapters[e["id"]]

    def sound(e):
        if e["id"] not in prints:
            prints[e["id"]] = listen(e["path"], int(min(SEARCH, max(60, e["duration"] * .75))))
        return prints[e["id"]]

    for e in [x for x in eps if not x["intro_state"]]:
        if found := chapter(e):
            _save(e["id"], found)
            continue
        mine, found = sound(e), []
        if mine:
            for o in sorted((o for o in eps if o["id"] != e["id"]), key=lambda o: abs(o["episode"] - e["episode"]))[:NEIGHBOURS]:
                if (theirs := sound(o)) and (x := common(mine, theirs)):
                    found.append(x)
                    if len(found) == 2 and agree(found) and abs(found[0][0] - found[1][0]) < 2:
                        break  # two say the same, that is enough
        _save(e["id"], agree(found))
        if len(prints) > 12:  # a long season; keep only what is near
            for k in list(prints)[:-8]:
                del prints[k]
