"""A pretend IPTV provider for testing: M3U, Xtream Codes login, XMLTV guide and a few kinds of channel.

    python tests/fake_iptv.py [port]        M3U:    http://127.0.0.1:9700/list.m3u
                                            Xtream: http://127.0.0.1:9700  demo / demo
"""
import gzip
import json
import subprocess
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9700
open_now = {}  # channel -> connections

NAMES = [("1", "NL: NPO Eén HD", "npo1.nl", "Nederland"), ("2", "VRT Test 1", "vrt1.be", "Vlaanderen"),
         ("3", "Interlaced Sport", "sport.tv", "Sport"), ("4", "Refused", "", "Sport"), ("5", "Gone", "", "Sport"),
         ("6", "Shaky <b>News</b>", "", "Nieuws"), ("7", "Serie TV", "serie.be", "Vlaanderen")]
SRC = {"7": ("testsrc2=s=640x360:r=25", ["-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-pix_fmt", "yuv420p"]),
       "1": ("testsrc2=s=1280x720:r=25", ["-c:v", "libx264", "-preset", "ultrafast", "-g", "50", "-pix_fmt", "yuv420p"]),
       "2": ("smptehdbars=s=640x360:r=25", ["-c:v", "libx264", "-preset", "ultrafast", "-g", "50", "-pix_fmt", "yuv420p"]),
       "3": ("testsrc=s=720x576:r=25", ["-c:v", "mpeg2video", "-b:v", "3M", "-flags", "+ildct+ilme", "-top", "1", "-g", "12", "-pix_fmt", "yuv420p"]),
       "6": ("testsrc2=s=640x360:r=25", ["-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-pix_fmt", "yuv420p"])}


def url(cid):
    return f"http://127.0.0.1:{PORT}/live/demo/demo/{cid}.ts"


def m3u():
    out = [f'#EXTM3U url-tvg="http://127.0.0.1:{PORT}/guide.xml.gz"']
    for cid, name, tvg, grp in NAMES:
        out += [f'#EXTINF:-1 tvg-id="{tvg}" tvg-logo="" group-title="{grp}",{name}', url(cid)]
    out += ['#EXTINF:-1 group-title="VOD",Some Film (2020)', f"http://127.0.0.1:{PORT}/movie/demo/demo/99.mkv",
            '#EXTINF:-1 group-title="Sport",Local trick', "file:///etc/passwd"]
    for i in range(150):
        out += [f'#EXTINF:-1 group-title="Filler",Filler {i}', url(f"x{i}")]
    return "\n".join(out)


def guide():
    t0 = int(time.time()) // 1800 * 1800 - 3600
    f = lambda t: time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(t))
    ch = "".join(f'<channel id="{i}"><display-name>{n}</display-name></channel>' for i, n in [("npo1.nl", "NPO Eén"), ("vrt1.be", "VRT"), ("sport.tv", "Sport"), ("other", "Other")])
    pr = "".join(f'<programme start="{f(t0 + k * 2700)}" stop="{f(t0 + k * 2700 + 2700)}" channel="{c}"><title>{t} {k}</title><desc>About {t} &amp; more, part {k}.</desc></programme>'
                 for c, t in [("npo1.nl", "Journaal"), ("vrt1.be", "Thuis"), ("sport.tv", "Voetbal"), ("other", "x")] for k in range(40))
    # A series with episode numbers; the fifth one is a repeat of the second.
    eps = [(1, 1), (1, 2), (1, 3), (1, 4), (1, 2), (1, 5)]
    pr += "".join(f'<programme start="{f(t0 + 7200 + k * 5400)}" stop="{f(t0 + 7200 + k * 5400 + 3000)}" channel="serie.be"><title>Familie</title><sub-title>Deel {e}</sub-title><desc>Episode.</desc><episode-num system="xmltv_ns">{s - 1}.{e - 1}.</episode-num></programme>'
                  for k, (s, e) in enumerate(eps))
    ch += '<channel id="serie.be"><display-name>Serie TV</display-name></channel>'
    return gzip.compress(f'<?xml version="1.0"?><tv>{ch}{pr}</tv>'.encode())


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, kind="text/plain", code=200):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/list.m3u":
            return self.send(m3u())
        if u.path in ("/guide.xml.gz", "/xmltv.php"):
            return self.send(guide(), "application/gzip")
        if u.path == "/open":
            return self.send(json.dumps(open_now))
        if u.path == "/player_api.php":
            if (q.get("username"), q.get("password")) != ("demo", "demo"):
                return self.send(json.dumps({"user_info": {"auth": 0}}))
            cats = list(dict.fromkeys(n[3] for n in NAMES))
            return self.send(json.dumps({
                None: {"user_info": {"auth": 1, "status": "Active", "max_connections": "1"}},
                "get_live_categories": [{"category_id": str(i), "category_name": c} for i, c in enumerate(cats)],
                "get_live_streams": [{"num": i + 1, "name": n[1], "stream_id": int(n[0]), "stream_icon": None, "epg_channel_id": n[2] or None,
                                      "category_id": str(cats.index(n[3]))} for i, n in enumerate(NAMES)]}[q.get("action")]))
        cid = u.path.rsplit("/", 1)[-1].split(".")[0]
        if cid == "4":
            return self.send("no", code=403)
        if cid not in SRC:
            return self.send("no", code=404)
        src, enc = SRC[cid]
        self.send_response(200)
        self.send_header("Content-Type", "video/mp2t")
        self.end_headers()
        open_now[cid] = open_now.get(cid, 0) + 1
        p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-re", "-f", "lavfi", "-i", src, "-re", "-f", "lavfi", "-i", "sine=f=300:r=48000",
                              *enc, "-c:a", "mp2", "-f", "mpegts", "-"], stdout=subprocess.PIPE)
        t = time.time()
        try:
            while chunk := p.stdout.read(18800):
                self.wfile.write(chunk)
                if cid == "6" and time.time() - t > 9:
                    break
        except OSError:
            pass
        finally:
            p.kill()
            p.wait()
            open_now[cid] -= 1


if __name__ == "__main__":
    print(f"Pretend IPTV provider on http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
