"""Finding ffmpeg, probing media, and choosing a video encoder.

Only the `ffmpeg` binary is needed (no ffprobe): the pip package imageio-ffmpeg
ships one, so nothing has to be installed by hand on Windows.
"""
import functools
import json
import os
import re
import shutil
import subprocess
import sys

NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}

# Protocols a channel address may use. "file" is left out on purpose: a playlist
# from the internet must not be able to make the server open local files.
LIVE_SCHEMES = ("http://", "https://", "rtmp://", "rtmps://", "rtsp://", "udp://", "rtp://", "srt://")
LIVE_PROTOCOLS = "http,https,tcp,tls,crypto,httpproxy,rtmp,rtmps,rtsp,udp,rtp,srt,data"

TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}


@functools.lru_cache(maxsize=1)
def ffmpeg() -> str:
    path = os.environ.get("MYTV_FFMPEG") or shutil.which("ffmpeg")
    if path:
        return path
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args, timeout=60) -> subprocess.CompletedProcess:
    return subprocess.run([ffmpeg(), "-nostdin", "-hide_banner", *args], capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=timeout, **NO_WINDOW)


def run_quiet(args, timeout=60) -> subprocess.CompletedProcess:
    """For work that can wait: gives way to everything else on the computer. The output stays bytes."""
    low = {"creationflags": NO_WINDOW["creationflags"] | 0x4000} if sys.platform == "win32" else {}
    with subprocess.Popen([ffmpeg(), "-nostdin", "-hide_banner", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **low) as p:
        if hasattr(os, "setpriority"):
            try:
                os.setpriority(os.PRIO_PROCESS, p.pid, 15)
            except OSError:
                pass
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
        return subprocess.CompletedProcess(args, p.returncode, out, err)


_STREAM = re.compile(r"^\s*Stream #0:(\d+)(?:\[0x[0-9a-f]+\])?(?:\((\w+)\))?: (Video|Audio|Subtitle): (.*)$")
_DUR = re.compile(r"Duration: (\d+):(\d+):([\d.]+)(?:, start: (-?[\d.]+))?")


def parse_probe(text: str) -> dict:
    """Turn the report that `ffmpeg -i` prints into a dict."""
    out = {"container": "", "duration": 0.0, "start": 0.0, "video": None, "audio": [], "subs": []}
    m = re.search(r"^Input #0, (.+?), from ", text, re.M)
    if m:
        out["container"] = m[1]
    m = _DUR.search(text)
    if m:
        out["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        out["start"] = float(m[4] or 0)
    last, seen = None, set()
    for line in text.splitlines():
        if line.startswith("Output #") or line.startswith("Stream mapping"):
            break
        m = _STREAM.match(line)
        if not m:
            turn = re.search(r"rotation of (-?[\d.]+) degrees", line)
            if turn and last is not None and "width" in last:
                last["rotation"] = round(float(turn[1]))
            t = re.match(r"^\s{4,}title\s*: (.+)$", line)
            if t and last is not None:
                last["title"] = t[1].strip()
            continue
        idx, lang, kind, desc = int(m[1]), m[2] or "", m[3], m[4]
        if idx in seen:  # HLS inputs list a stream once per program
            continue
        seen.add(idx)
        lang = "" if lang == "und" else lang
        last = {"index": idx, "lang": lang, "codec": re.split(r"[ ,(]", desc, maxsplit=1)[0], "title": ""}
        if kind == "Video":
            if "(attached pic)" in desc or last["codec"] in ("mjpeg", "png", "bmp", "gif"):
                last = None
                continue
            size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", desc)
            pix = re.search(r"\b(yuvj?\d+p?\w*|nv12|p010\w*|gbrp\w*)(?:\(([^)]*)\))?", desc)
            info = (pix[2] or "") if pix else ""
            last.update(
                width=int(size[1]) if size else 0, height=int(size[2]) if size else 0,
                pix_fmt=pix[1] if pix else "",
                ten_bit=bool(pix and re.search(r"10|12", pix[1].replace("410", "").replace("411", ""))),
                interlaced=bool(re.search(r"top first|bottom first|top coded|bottom coded|interlaced", info)),
                hdr=bool(re.search(r"smpte2084|arib-std-b67", info)))
            # Several renditions of one channel: keep the largest, as ffmpeg itself does.
            if out["video"] is None or last["width"] * last["height"] > out["video"]["width"] * out["video"]["height"]:
                out["video"] = last
        elif kind == "Audio":
            ch = re.search(r"Hz, ([^,]+)", desc)
            last.update(channels=ch[1] if ch else "", default="(default)" in desc)
            out["audio"].append(last)
        else:
            last.update(text=last["codec"] in TEXT_SUBS, forced="(forced)" in desc)
            out["subs"].append(last)
    return out


dumps = json.dumps


def probe_file(path: str) -> dict | None:
    try:
        r = run(["-i", str(path)], timeout=60)
    except subprocess.TimeoutExpired:
        return None
    p = parse_probe(r.stderr.decode("utf-8", "replace"))
    return p if p["video"] else None


@functools.lru_cache(maxsize=1)
def hls_options() -> tuple:
    """Providers often give pieces of a stream odd names, which ffmpeg refuses by default."""
    picky = b"extension_picky" in run(["-h", "demuxer=hls"]).stdout
    return ("-allowed_extensions", "ALL", *(("-extension_picky", "0") if picky else ()))


@functools.lru_cache(maxsize=1)
def hls_options() -> tuple:
    """Providers often give pieces of a stream odd names, which ffmpeg refuses by default."""
    picky = b"extension_picky" in run(["-h", "demuxer=hls"]).stdout
    return ("-allowed_extensions", "ALL", *(("-extension_picky", "0") if picky else ()))


def live_input(url: str, headers: dict | None = None) -> list[str]:
    """Input options for a channel."""
    args = ["-fflags", "+discardcorrupt", "-protocol_whitelist", LIVE_PROTOCOLS]
    headers = dict(headers or {})
    if url.startswith(("http://", "https://")):
        ua = headers.pop("User-Agent", None) or "VLC/3.0.20 LibVLC/3.0.20"
        args += ["-user_agent", ua]
        if headers:
            args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
        # No -reconnect here: ffmpeg glues the new connection to a half-finished picture, which breaks
        # playback. When a provider hangs up, streaming.Session starts again cleanly instead.
        args += ["-rw_timeout", "15000000"]
        if re.search(r"\.m3u8(\?|$)", url, re.I):
            args += hls_options()
        if re.search(r"\.m3u8(\?|$)", url, re.I):
            args += hls_options()
    elif url.startswith("rtsp://"):
        args += ["-rtsp_transport", "tcp"]
    return args + ["-i", url]


def live_error(stderr: str) -> str:
    """A message a person can act on. Never includes the address, which may hold a login."""
    s = stderr.lower()
    if "401" in s or "403" in s or "unauthorized" in s or "forbidden" in s:
        return ("Your IPTV provider refused this channel. Check that your subscription is active and that "
                "you are not over its limit of streams at the same time.")
    if "404" in s or "not found" in s:
        return "This channel no longer exists at your provider. Refresh the playlist in Settings."
    if "resolve" in s or "name or service" in s or "no such host" in s or "unknown host" in s:
        return "Can't find the provider's server. Check your internet connection."
    if "timed out" in s or "timeout" in s:
        return "The channel did not answer in time. Try again, or try another channel."
    if "refused" in s or "unreachable" in s:
        return "Can't connect to the provider's server right now."
    return "This channel is not sending any video right now."


def probe_live(url: str, headers=None) -> tuple[dict | None, str]:
    text = ""
    for seconds in (2, 8):  # most channels tell what they are at once; a few need a longer look
        try:
            r = run(["-analyzeduration", str(seconds * 1000000), "-probesize", str(seconds * 1500000),
                     *live_input(url, headers)], timeout=25)
        except subprocess.TimeoutExpired:
            return None, "The channel did not answer in time. Try again, or try another channel."
        text = r.stderr.decode("utf-8", "replace")
        p = parse_probe(text)
        if p["video"] and p["video"]["width"]:
            return p, ""
        if not p["container"]:
            return None, live_error(text)
    return (p, "") if p["audio"] and not p["video"] else (None, live_error(text))


# ---- encoders -------------------------------------------------------------

ENCODERS = {
    "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p4", "-forced-idr", "1"],
    "h264_qsv": ["-c:v", "h264_qsv", "-preset", "veryfast", "-forced_idr", "1"],
    "h264_amf": ["-c:v", "h264_amf", "-quality", "speed"],
    "h264_videotoolbox": ["-c:v", "h264_videotoolbox", "-realtime", "1"],
    "libx264": ["-c:v", "libx264", "-preset", "veryfast"],
}
ENCODER_NAMES = {"h264_nvenc": "NVIDIA graphics card", "h264_qsv": "Intel graphics", "h264_amf": "AMD graphics card",
                 "h264_videotoolbox": "Apple hardware", "libx264": "processor"}


@functools.lru_cache(maxsize=1)
def best_encoder() -> str:
    """First hardware encoder that really encodes a few frames on this machine."""
    for enc, opts in ENCODERS.items():
        if enc == "libx264":
            break
        try:
            r = run(["-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=640x360:r=25", "-frames:v", "10",
                     "-pix_fmt", "yuv420p", *opts, "-b:v", "1M", "-f", "null", "-"], timeout=20)
            if r.returncode == 0:
                return enc
        except (subprocess.TimeoutExpired, OSError):
            pass
    return "libx264"


@functools.lru_cache(maxsize=1)
def has_zscale() -> bool:
    return b" zscale " in run(["-filters"]).stdout


def video_encode(video: dict, height: int, live=False) -> list[str]:
    """Arguments that turn any video into H.264 that every browser plays."""
    h = min(height or 1080, video.get("height") or 1080)
    filters = []
    if video.get("interlaced"):
        filters.append("yadif")
    if h < (video.get("height") or 0):
        filters.append(f"scale=-2:{h // 2 * 2}")
    if video.get("hdr") and has_zscale():
        filters.append("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
                       "zscale=t=bt709:m=bt709:r=tv")
    filters.append("format=yuv420p")
    mbit = 8 if h > 720 else 4 if h > 480 else 1.5
    enc = best_encoder()
    return ["-vf", ",".join(filters), *ENCODERS[enc], "-profile:v", "high" if enc != "h264_amf" else "main",
            "-b:v", f"{mbit}M", "-maxrate", f"{mbit * 1.25}M", "-bufsize", f"{mbit * 2}M",
            # Pieces of two seconds. A film starts with four of one second, so the picture is there sooner.
            "-force_key_frames", "expr:gte(t,n_forced*2)" if live else "expr:if(lt(n_forced,4),gte(t,n_forced),gte(t,(n_forced-2)*2))"]


def frame(path: str, at: float, out: str) -> bool:
    r = run(["-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", str(path), "-frames:v", "1",
             "-vf", "scale=854:-2", "-q:v", "4", str(out)], timeout=60)
    return r.returncode == 0 and os.path.exists(out)


def keyframe_before(path: str, at: float, probe: dict) -> float:
    """Where a copied stream really starts when we ask for `at`: the keyframe before it."""
    if at <= 0:
        return 0.0
    r = run(["-loglevel", "error", "-noaccurate_seek", "-ss", f"{at:.3f}", "-copyts", "-i", str(path),
             "-map", f"0:{probe['video']['index']}", "-c", "copy", "-frames:v", "1", "-f", "framecrc", "-"], timeout=30)
    out = r.stdout.decode("utf-8", "replace")
    tb = re.search(r"#tb 0: (\d+)/(\d+)", out)
    row = re.search(r"^0,\s*(-?\d+),\s*(-?\d+),", out, re.M)
    if not (tb and row):
        return at
    return max(0.0, int(row[2]) * int(tb[1]) / int(tb[2]) - probe.get("start", 0))
