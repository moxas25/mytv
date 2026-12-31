"""Turns files and channels into something a browser can play.

A file is played directly when the browser supports it. Otherwise ffmpeg writes a
short HLS stream from the requested position: the video is copied when only the
container or the sound is the problem, and re-encoded when the video itself is.

A channel always goes through ffmpeg. Everyone watching the same channel shares one
connection to the provider, and the browser never sees the provider's address.
"""
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil

from . import db, ff

log = logging.getLogger("mytv")
SEG = 4                 # seconds per piece of a film that is copied; converted ones are cut where ff.video_encode puts a key frame
AHEAD, RESUME = 45, 25  # pause ffmpeg when it is this many pieces ahead, continue below
BEHIND = 150            # pieces kept behind the viewer
VOD_IDLE, LIVE_IDLE = 90, 40

QUALITIES = {"original": 0, "1080": 1080, "720": 720, "480": 480}


class PlayError(Exception):
    pass


def drop_last_piece(text: str) -> str:
    """When a provider hangs up, the last picture is cut in half. Browsers stop on that, so leave it out."""
    return re.sub(r"#EXTINF:[^\n]*\n[^#\n]+\n?\Z", "", text)


class Session:
    def __init__(self, kind, key, cmd):
        self.kind, self.key, self.cmd = kind, key, cmd
        self.channel_id = self.playlist_id = None
        self.name = ""
        self.recordings: set[int] = set()
        self.dir = db.TRANSCODES / secrets.token_hex(8)
        self.dir.mkdir(parents=True)
        self.viewers: dict[str, float] = {}
        self.proc = None
        self.paused = self.dead = self.trimmed = False
        self.last_seg = 0       # last piece a viewer asked for
        self.per = 1            # 2 when the pieces of a film are half as long
        self.restarts = 0
        self.started = 0.0
        self.err = open(self.dir / "ffmpeg.log", "ab")
        self.start()

    def start(self):
        self.started = time.time()
        self.proc = subprocess.Popen([ff.ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "warning", *self.cmd],
                                     cwd=self.dir, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self.err, **ff.NO_WINDOW)

    @property
    def playlist(self) -> Path:
        return self.dir / "index.m3u8"

    def playlist_text(self) -> str:
        """The playlist as it may be shown to a browser."""
        ended = self.proc.poll() is not None
        text = self.playlist.read_text("utf-8")
        if self.kind == "file":
            # Windows can refuse ffmpeg's last update when a browser is just reading the file.
            return text if "#EXT-X-ENDLIST" in text or self.proc.returncode != 0 or not ended else text + "#EXT-X-ENDLIST\n"
        return drop_last_piece(text) if ended and not self.trimmed else text

    def log_text(self) -> str:
        try:
            return (self.dir / "ffmpeg.log").read_text("utf-8", "replace")[-4000:]
        except OSError:
            return ""

    def length(self) -> float:
        """Seconds of video in the playlist now."""
        try:
            return sum(map(float, re.findall(r"#EXTINF:([\d.]+)", self.playlist.read_text("utf-8"))))
        except OSError:
            return 0.0

    def wait_ready(self, seconds, at=0.0, more=0.0):
        """Until there is something to play at `at`. A player that starts too early only looks again after a whole piece,
        so give the next `more` seconds of video a moment too."""
        end, extra = time.time() + seconds, None
        while time.time() < end:
            if self.playlist.exists():
                have = self.length()
                if have >= at + more or self.proc.poll() is not None:
                    return True
                if have > at:
                    extra = extra or time.time() + 1
                    if time.time() > extra:
                        return True
            if self.dead or (self.proc.poll() is not None and (self.kind == "file" or self.restarts >= 1)):
                return self.playlist.exists()
            time.sleep(0.08)
        return False

    def made(self) -> int:
        """Number of the newest piece on disk."""
        best = 0
        for f in os.scandir(self.dir):
            if f.name.startswith("s") and f.name[1:6].isdigit() and not f.name.endswith(".tmp"):
                best = max(best, int(f.name[1:6]))
        return best

    def pause(self, yes: bool):
        if yes == self.paused:
            return
        try:
            p = psutil.Process(self.proc.pid)
            p.suspend() if yes else p.resume()
            self.paused = yes
        except psutil.Error:
            pass

    def tidy(self):
        """Called every second: keeps a film from being converted all at once."""
        if self.kind == "file":
            if self.proc.poll() is None:
                ahead = self.made() - self.last_seg
                if ahead > AHEAD * self.per:
                    self.pause(True)
                elif ahead < RESUME * self.per:
                    self.pause(False)
            for f in list(self.dir.glob("s[0-9]*")):
                if f.name[1:6].isdigit() and int(f.name[1:6]) < self.last_seg - BEHIND * self.per:
                    f.unlink(missing_ok=True)
        elif self.proc.poll() is not None and self.viewers:
            # The provider dropped the connection. Pick the channel up again, more slowly each time.
            if time.time() - self.started > 60:
                self.restarts = 0
            if self.restarts < 6 and time.time() - self.started > 2 ** self.restarts:
                self.restarts += 1
                if self.playlist.exists():
                    self.playlist.write_text(self.playlist_text(), "utf-8", newline="\n")
                    self.trimmed = True
                self.start()
                self.trimmed = False
            elif self.restarts >= 6:
                self.dead = True

    def close(self):
        self.dead = True
        if self.proc.poll() is None:
            self.pause(False)
            self.proc.kill()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            pass
        self.err.close()
        shutil.rmtree(self.dir, ignore_errors=True)


_lock = threading.RLock()
_channel_locks: dict[int, threading.Lock] = {}
sessions: dict[str, Session] = {}   # by key
viewers: dict[str, Session] = {}    # by viewer id


def _add_viewer(s: Session) -> str:
    vid = secrets.token_urlsafe(16)
    with _lock:
        s.viewers[vid] = time.time()
        viewers[vid] = s
    return vid


def touch(vid: str) -> Session | None:
    s = viewers.get(vid)
    if s and not s.dead:
        s.viewers[vid] = time.time()
        return s
    return None


def stop(vid: str):
    with _lock:
        s = viewers.pop(vid, None)
        if not s:
            return
        s.viewers.pop(vid, None)
        if s.viewers:
            return
        sessions.pop(s.key, None)
    s.close()


def _kill(s: Session):
    """Ends a stream for everyone. Players notice, and ask for the channel again."""
    with _lock:
        for vid in list(s.viewers):
            viewers.pop(vid, None)
        s.viewers.clear()
        sessions.pop(s.key, None)
    s.close()


def _housekeeping():
    while True:
        time.sleep(1)
        try:
            for vid, s in list(viewers.items()):
                idle = time.time() - s.viewers.get(vid, 0)
                if s.dead or idle > (VOD_IDLE if s.kind == "file" else LIVE_IDLE):
                    stop(vid)
            for s in list(sessions.values()):
                s.tidy()
        except Exception:
            log.exception("Housekeeping")


def start_housekeeping():
    shutil.rmtree(db.TRANSCODES, ignore_errors=True)
    db.TRANSCODES.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_housekeeping, daemon=True).start()
    threading.Thread(target=lambda: (ff.best_encoder(), ff.has_zscale()), daemon=True).start()  # so the first film doesn't have to wait for it


def stop_all():
    for vid in list(viewers):
        stop(vid)


# ---- decisions ------------------------------------------------------------

def _copyable(video, caps) -> bool:
    c = video["codec"]
    if c == "h264":
        return not video["ten_bit"] and video["pix_fmt"] in ("yuv420p", "yuvj420p", "nv12", "")
    return (c == "hevc" and bool(caps.get("hevc"))) or (c == "av1" and bool(caps.get("av1")))


def _hls_output(video_copied_as: str | None) -> list[str]:
    """TS pieces for H.264, MP4 pieces for the newer codecs."""
    if video_copied_as in ("hevc", "av1"):
        tag = ["-tag:v", "hvc1"] if video_copied_as == "hevc" else []
        return [*tag, "-f", "hls", "-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4",
                "-hls_segment_filename", "s%05d.m4s"]
    return ["-f", "hls", "-hls_segment_filename", "s%05d.ts"]


def _direct(item, probe, audio, caps) -> bool:
    ext, v = Path(item["path"]).suffix.lower(), probe["video"]
    codecs = [a["codec"] for a in probe["audio"]]
    if audio and audio["index"] != probe["audio"][0]["index"]:
        return False
    if ext in (".mp4", ".m4v", ".mov") and "mp4" in probe["container"]:
        return _copyable(v, caps) and (not codecs or codecs[0] in ("aac", "mp3"))
    if ext == ".webm" and caps.get("webm"):
        return v["codec"] in ("vp8", "vp9") and (not codecs or codecs[0] in ("opus", "vorbis"))
    return False


def play_file(item: dict, start: float, audio_index: int | None, quality: str, force: bool, caps: dict, old: str | None) -> dict:
    if old:
        stop(old)
    if not os.path.exists(item["path"]):
        raise PlayError("The file is not there any more. Is the drive connected?")
    probe = json.loads(item["probe"])
    v, tracks = probe["video"], probe["audio"]
    audio = next((a for a in tracks if a["index"] == audio_index), None) \
        or next((a for a in tracks if a["default"]), tracks[0] if tracks else None)
    height = QUALITIES.get(quality, 0)
    shrink = bool(height) and height < v["height"]
    start = max(0.0, min(start, max(0.0, probe["duration"] - 5)))

    if not force and not shrink and _direct(item, probe, audio, caps):
        return {"mode": "direct", "url": f"/api/items/{item['id']}/file", "offset": 0, "audio": audio and audio["index"]}

    # A film held upright on a phone says "turn me" next to the video; that note gets lost in a copy.
    copy = not force and not shrink and not v.get("rotation") and not v["interlaced"] and _copyable(v, caps)
    offset = ff.keyframe_before(item["path"], start, probe) if copy else start
    cmd = (["-noaccurate_seek"] if copy else []) + (["-ss", f"{start:.3f}"] if start else []) + ["-i", item["path"], "-map", f"0:{v['index']}"]
    if audio:
        cmd += ["-map", f"0:{audio['index']}"]
        cmd += ["-c:a", "copy"] if audio["codec"] == "aac" and copy else ["-c:a", "aac", "-ac", "2", "-b:a", "192k"]
    cmd += ["-c:v", "copy"] if copy else ff.video_encode(v, height)
    cmd += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1", "-max_muxing_queue_size", "2048",
            *_hls_output(v["codec"] if copy else None), "-hls_time", str(SEG if copy else 1), "-hls_list_size", "0",
            "-hls_playlist_type", "event", "-hls_flags", "temp_file", "index.m3u8"]
    s = Session("file", secrets.token_hex(8), cmd)
    s.per = 1 if copy else 2
    with _lock:
        sessions[s.key] = s
    vid = _add_viewer(s)
    if not s.wait_ready(40, start - offset, 12 if copy else 2):
        text = s.log_text()
        stop(vid)
        log.warning("Could not play %s: %s", item["path"], text[-800:])
        if copy:  # rare broken streams that can't be copied: convert them instead
            return play_file(item, start, audio_index, quality, True, caps, None)
        raise PlayError("This file can't be played. It may be damaged or still being copied.")
    return {"mode": "copy" if copy else "convert", "url": f"/api/stream/{vid}/index.m3u8", "session": vid,
            "offset": offset, "audio": audio and audio["index"]}


def limit_of(playlist_id: int) -> int | None:
    """How many streams this subscription allows at once: set by hand, or told by the provider."""
    return db.val("SELECT COALESCE(NULLIF(max_streams,0), told_streams) FROM playlists WHERE id=?", playlist_id) or None


def _make_room(ch: dict, recording: bool):
    """Stay within the limit of the subscription. A recording goes before someone who is watching."""
    limit = limit_of(ch["playlist_id"])
    if not limit:
        return
    for s in list(sessions.values()):  # browsers that were closed without saying so
        if s.kind == "live" and s.viewers and time.time() - max(s.viewers.values()) > 12:
            _kill(s)
    others = [s for s in list(sessions.values()) if s.kind == "live" and s.playlist_id == ch["playlist_id"] and s.channel_id != ch["id"] and not s.dead]
    while len(others) >= limit:
        free = [s for s in others if not s.recordings]
        if not recording or not free:
            s = next((s for s in others if s.recordings), others[0])
            raise PlayError(f"Your subscription allows {limit} stream{'s' if limit > 1 else ''} at the same time, and {s.name} is being "
                            f"{'recorded' if s.recordings else 'watched on another screen'}.")
        _kill(free[0])
        others.remove(free[0])


def record_channel(ch: dict, rid: int) -> tuple[Session, str, bool]:
    """Join the stream of a channel in its best quality, for a recording."""
    for key, s in list(sessions.items()):
        if key.startswith(f"live:{ch['id']}:") and key.rsplit(":", 1)[1] not in ("h264", "full"):
            _kill(s)  # someone watches a small or browser-specific version; they get the full one back
    r = play_channel(ch, "original", False, {}, recording=rid)
    s = viewers.get(r["session"])
    if not s:
        raise PlayError("The channel stopped right away.")
    return s, r["session"], r["has_video"]


def play_channel(ch: dict, quality: str, force: bool, caps: dict, recording: int | None = None) -> dict:
    with _lock:
        lock = _channel_locks.setdefault(ch["id"], threading.Lock())
    with lock:  # two people opening the same channel at once still means one connection
        headers = json.loads(ch["headers"] or "{}")
        ua = db.val("SELECT user_agent FROM playlist_parts WHERE id=?", ch["part"]) if ch.get("part") else db.val("SELECT user_agent FROM playlists WHERE id=?", ch["playlist_id"])
        if ua:
            headers.setdefault("User-Agent", ua)
        height = QUALITIES.get(quality, 0)
        probe = json.loads(ch["probe"]) if ch["probe"] else None
        fresh = probe is None

        def key_for(p):
            v = p["video"]
            copy = bool(v) and not force and not v["interlaced"] and _copyable(v, caps) and not (height and height < v["height"])
            return copy, f"live:{ch['id']}:{(v['codec'] if copy else height or 'full')}"

        if not any(k.startswith(f"live:{ch['id']}:") and not x.dead for k, x in list(sessions.items())):
            _make_room(ch, recording is not None)
        if fresh:
            probe, problem = ff.probe_live(ch["url"], headers)
            if not probe:
                raise PlayError(problem)
        copy, key = key_for(probe)
        s = sessions.get(key)
        shared = False
        if not s or s.dead:
            # Someone is watching this channel in another quality. Join them when this browser can
            # play that, because a second connection could cut them off at the provider.
            other = next((x for k, x in list(sessions.items()) if k.startswith(f"live:{ch['id']}:") and not x.dead), None)
            codec = other.key.rsplit(":", 1)[1] if other else ""
            if other and codec not in ("hevc", "av1") and not (force and codec == "h264"):
                s, shared = other, True
        if not s or s.dead:
            v = probe["video"]
            cmd = ["-analyzeduration", "2000000", "-probesize", "3000000", *ff.live_input(ch["url"], headers), "-sn", "-dn", "-c:a", "aac", "-ac", "2", "-b:a", "160k", "-af", "aresample=async=1000"]
            if v:
                cmd += ["-c:v", "copy"] if copy else ff.video_encode(v, height, live=True)
            cmd += ["-map_metadata", "-1", *_hls_output(v["codec"] if copy and v else None), "-hls_time", "2", "-hls_list_size", "450",
                    "-hls_delete_threshold", "5", "-hls_flags", "temp_file+delete_segments+append_list+discont_start+omit_endlist", "index.m3u8"]
            s = Session("live", key, cmd)
            s.channel_id, s.playlist_id, s.name = ch["id"], ch["playlist_id"], ch["name"]
            with _lock:
                sessions[key] = s
        vid = _add_viewer(s)
        if recording:
            s.recordings.add(recording)
        if not s.wait_ready(25):
            text = s.log_text()
            stop(vid)
            if not fresh:  # the channel may have changed since we last looked at it
                db.run("UPDATE channels SET probe=NULL WHERE id=?", ch["id"])
            log.warning("Channel %s did not start", ch["name"])
            raise PlayError(ff.live_error(text))
        if fresh:
            db.run("UPDATE channels SET probe=? WHERE id=?", json.dumps(probe), ch["id"])
        return {"mode": "copy" if copy else "convert", "url": f"/api/stream/{vid}/index.m3u8", "session": vid,
                "has_video": bool(probe["video"]), "shared": shared}
