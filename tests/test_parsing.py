"""python -m unittest discover tests"""
import gzip
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MYTV_DATA", tempfile.mkdtemp())
from mytv import box, db, ff, flags, iptv, mover, scanner, share, storage  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "box"))
import network  # noqa: E402


class Names(unittest.TestCase):
    def test_films(self):
        for name, want in {
            "The.Matrix.1999.1080p.BluRay.x264-GRP": ("The Matrix", 1999), "Night Train (2021)": ("Night Train", 2021),
            "1917.2019.2160p.HDR": ("1917", 2019), "2001 A Space Odyssey (1968)": ("2001 A Space Odyssey", 1968),
            "Blade Runner 2049 (2017) [1080p]": ("Blade Runner 2049", 2017), "1917": ("1917", None),
            "Old Clip": ("Old Clip", None), "Heat.1080p.WEB-DL": ("Heat", None), "Mr. Bean": ("Mr Bean", None),
        }.items():
            self.assertEqual(scanner.parse_title(name), want, name)

    def test_episodes(self):
        for path, want in {
            "De Polder/Season 1/De.Polder.S01E02.Terug.720p.mkv": ("De Polder", 1, 2, "Terug"),
            "De Polder/Season 2/2x01 - Terug.mp4": ("De Polder", 2, 1, "Terug"),
            "Some.Show.S03E10.mkv": ("Some Show", 3, 10, ""), "Show/Seizoen 4/05 - Titel.mkv": ("Show", 4, 5, "Titel"),
            "Show (2010)/Specials/S00E01.mkv": ("Show", 0, 1, ""), "Show/Season 1/Show S01E01-E02.mkv": ("Show", 1, 1, ""),
            "Anime/Anime - 012 [1080p].mkv": ("Anime", 1, 12, ""), "Show/Episode 7.mkv": ("Show", 1, 7, ""),
        }.items():
            i = scanner.parse_episode(Path(path))
            self.assertIsNotNone(i, path)
            self.assertEqual((i["show"], i["season"], i["episode"], i["title"]), want, path)
        self.assertIsNone(scanner.parse_episode(Path("Show/Making of.mkv")))


class Iptv(unittest.TestCase):
    def test_m3u(self):
        ch, guides, skipped = iptv.parse_m3u('''#EXTM3U x-tvg-url="http://a/g1.xml,http://a/g2.xml.gz"
#EXTINF:-1 tvg-id="a.nl" tvg-logo="http://l/x.png" group-title="News, NL",Name, with comma
#EXTVLCOPT:http-user-agent=Foo/1
http://h/a.m3u8
#EXTINF:-1,Plain
#EXTGRP:Kids
http://h/b|User-Agent=Bar&Referer=http%3A%2F%2Fz
#EXTINF:-1,Film
http://h/movie/u/p/1.mkv
#EXTINF:-1,Bad
file:///etc/passwd
#EXTINF:-1,Relative
c.ts
''', "http://base/dir/list.m3u")
        self.assertEqual([c["name"] for c in ch], ["Name, with comma", "Plain", "Relative"])
        self.assertEqual((ch[0]["grp"], ch[0]["headers"], ch[1]["grp"]), ("News, NL", {"User-Agent": "Foo/1"}, "Kids"))
        self.assertEqual(ch[1]["headers"], {"User-Agent": "Bar", "Referer": "http://z"})
        self.assertEqual((ch[2]["url"], skipped, len(guides)), ("http://base/dir/c.ts", 1, 2))

    def test_single_channel(self):
        ch, _, _ = iptv.parse_m3u("#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\nx.ts", "http://h/news.m3u8")
        self.assertEqual((len(ch), ch[0]["url"]), (1, "http://h/news.m3u8"))

    def test_time(self):
        self.assertEqual(iptv.xmltv_time("20260101130000 +0100"), iptv.xmltv_time("20260101120000"))
        self.assertEqual(iptv.xmltv_time("20260101070000 -0500"), iptv.xmltv_time("202601011200"))

    def test_guide(self):
        now = iptv.xmltv_time("20260101120000")
        xml = '''<tv><channel id="NPO1.nl"><display-name>NPO 1</display-name></channel><channel id="z"><display-name>Zed</display-name></channel>
<programme start="20260101113000 +0000" stop="20260101123000 +0000" channel="NPO1.nl"><title>A</title></programme>
<programme start="20250101113000 +0000" stop="20250101123000 +0000" channel="NPO1.nl"><title>Old</title></programme>
<programme start="20260101113000 +0000" stop="20260101123000 +0000" channel="z"><title>Not ours</title></programme></tv>'''
        p = Path(tempfile.mkdtemp()) / "g"
        p.write_bytes(gzip.compress(xml.encode()))
        links, rows = iptv.read_xmltv(p, [{"id": 1, "tvg_id": "npo1.nl", "name": "x"}, {"id": 2, "tvg_id": "", "name": "NL: NPO 1 FHD"}, {"id": 3, "tvg_id": "", "name": "No"}], now)
        self.assertEqual(links, {1: "npo1.nl", 2: "npo1.nl"})
        self.assertEqual([r[3] for r in rows], ["A"])


class Probe(unittest.TestCase):
    def test_report(self):
        p = ff.parse_probe('''Input #0, matroska,webm, from 'x.mkv':
  Duration: 01:02:03.50, start: 0.000000, bitrate: 5000 kb/s
  Stream #0:0(eng): Video: hevc (Main 10), yuv420p10le(tv, bt2020nc/bt2020/smpte2084), 3840x2160 [SAR 1:1 DAR 16:9], 23.98 fps
  Stream #0:1(eng): Audio: eac3, 48000 Hz, 5.1(side), fltp, 640 kb/s (default)
    Metadata:
      title           : Surround
  Stream #0:2(dut): Subtitle: subrip (srt) (forced)
  Stream #0:3: Video: mjpeg (Baseline), yuvj420p(pc), 600x900, 90k tbr (attached pic)''')
        v = p["video"]
        self.assertEqual((p["duration"], v["codec"], v["ten_bit"], v["hdr"], v["height"]), (3723.5, "hevc", True, True, 2160))
        self.assertEqual((p["audio"][0]["title"], p["audio"][0]["channels"], p["subs"][0]["text"]), ("Surround", "5.1(side)", True))
        p = ff.parse_probe("Input #0, mpegts, from 'x':\n  Stream #0:0[0x100]: Video: h264 (High) ([27][0][0][0] / 0x001B), yuv420p(tv, bt709, top first), 1920x1080, 25 fps")
        self.assertTrue(p["video"]["interlaced"])
        self.assertFalse(p["video"]["ten_bit"])


class Box(unittest.TestCase):
    def test_nmcli(self):
        self.assertEqual(box.split(r"*:Mijn\:Wifi \\ x:80:WPA2"), ["*", "Mijn:Wifi \\ x", "80", "WPA2"])
        self.assertEqual(box.split("a::c:"), ["a", "", "c", ""])
        self.assertIn("password", box.explain("Error: Connection activation failed: (7) Secrets were required, but not provided."))

    def test_interfaces(self):
        new, wifi = network.convert("""source /etc/network/interfaces.d/*

auto lo
iface lo inet loopback

# The primary network interface
allow-hotplug wlp2s0
iface wlp2s0 inet dhcp
	# keep this
	wpa-ssid Mijn Wifi
	wpa-psk  ge heim\\123
""")
        self.assertEqual(wifi, [("Mijn Wifi", "ge heim\\123")])
        self.assertIn("iface lo inet loopback", new)
        self.assertNotIn("wlp2s0", new)
        self.assertNotIn("heim", new)
        self.assertEqual(network.convert("auto lo\niface lo inet loopback\n"), (None, []))
        self.assertEqual(network.convert("iface eth0 inet static\n address 10.0.0.2\n"), (None, []))
        self.assertIn("psk=a\\\\b", network.profile("X", "a\\b"))


class Share(unittest.TestCase):
    def test_names(self):
        for name, want in {"../../evil.JPG": "evil.jpg", "C:\\Windows\\con.jpg": "_con.jpg", 'a<b>:?.png': "a_b___.png", "foto. .jpg": "foto.jpg"}.items():
            self.assertEqual(share.safe_name(name), want)
        self.assertEqual([share.kind_of(n) for n in ("a.HEIC", "a.mov", "a.mp3", "a.exe", "a.svg")], ["photo", "video", "audio", None, None])


class Subs(unittest.TestCase):
    def test_shift(self):
        out = scanner._shift("1\r\n00:00:01,000 --> 00:00:04,000\r\nHi\r\n\r\n2\r\n00:01:00,500 --> 00:01:02,000\r\n<i>Yo</i>\r\n", 30)
        self.assertNotIn("Hi", out)
        self.assertIn("00:00:30.500 --> 00:00:32.000\n<i>Yo</i>", out)


class Recording(unittest.TestCase):
    def test_flags(self):
        for name, want in {"NL | Sport": "nl", "|BE| VLAANDEREN": "be", "Nederland": "nl", "UK: Movies": "gb", "AR | beIN": "arab",
                           "TV Shows": None, "VIP": None, "4K | UHD": None, "Sport": None}.items():
            self.assertEqual(flags.guess(name), want, name)

    def test_move_target(self):
        db.init()
        with tempfile.TemporaryDirectory() as d:
            films = {"id": 991, "kind": "movies", "path": d}
            shows = {"id": 992, "kind": "shows", "path": d}
            self.assertEqual(mover.target(films, ".mp4", "Night Train", 2021), Path(d, "Night Train (2021).mp4"))
            self.assertEqual(mover.target(shows, ".mkv", "De Polder", None, 2, 3, "Terug"), Path(d, "De Polder", "Season 2", "De Polder S02E03 Terug.mkv"))
            for bad in ("../../x", "a/../../b", "..\\..\\x", "C:\\x", "CON"):
                got = mover.target(films, ".mp4", bad)
                self.assertEqual(got.resolve().parent, Path(d).resolve(), bad)

    def test_flag_of_channel(self):
        """The flag of the folder, unless the category has its own."""
        db.init()
        pid = db.run("INSERT INTO playlists(name,type,url,flag) VALUES('t','m3u','file:x','be')").lastrowid
        try:
            for name, grp in (("a", "zz-test-1"), ("b", "zz-test-2")):
                db.run("INSERT INTO channels(playlist_id,name,grp,url,position,key) VALUES(?,?,?,'http://x',1,?)", pid, name, grp, name)
            flags.put("zz-test-2", "nl")
            got = [r["flag"] for r in db.all(f"SELECT {flags.OF_CHANNEL} flag FROM channels c WHERE playlist_id=? ORDER BY name", pid)]
            self.assertEqual(got, ["be", "nl"])
        finally:
            flags.put("zz-test-2", None)
            db.run("DELETE FROM playlists WHERE id=?", pid)


class Storage(unittest.TestCase):
    def test_nas_address(self):
        for text, want in {"192.168.1.20": ("192.168.1.20", ""), "\\\\NAS\\Films\\Oud": ("NAS", "Films"), "smb://sam@nas.local/Films & Series/": ("nas.local", "Films & Series"),
                           "http://192.168.1.20:5000/": ("192.168.1.20", ""), " diskstation ": ("diskstation", "")}.items():
            self.assertEqual(storage.parse_host(text), want, text)
        for bad in ("", "; reboot", "-oro", "a b", "$(x)"):
            with self.assertRaises(storage.StorageError):
                storage.parse_host(bad)

    def test_a_drive_that_goes_away_keeps_its_films(self):
        db.init()
        with tempfile.TemporaryDirectory() as d:
            lib = {"id": db.run("INSERT INTO libraries(name,kind,path) VALUES('t','movies',?)", d).lastrowid, "name": "t", "kind": "movies", "path": d}
            film = lambda: db.val("SELECT COUNT(*) FROM items WHERE library_id=?", lib["id"])
            try:
                db.run("INSERT INTO items(library_id,kind,title,path,added) VALUES(?,'movie','x',?,1)", lib["id"], str(Path(d, "sub", "x.mkv")))
                Path(d, "other.txt").touch()
                walk = scanner._walk
                scanner._walk = lambda root, trouble=None: (trouble(OSError("gone")), iter(()))[1]
                try:
                    scanner._scan_library(lib)
                finally:
                    scanner._walk = walk
                self.assertEqual(film(), 1)  # could not be read: keep it
                scanner._scan_library(lib)
                self.assertEqual(film(), 0)  # could be read, and it isn't there
            finally:
                db.run("DELETE FROM libraries WHERE id=?", lib["id"])


if __name__ == "__main__":
    unittest.main()
