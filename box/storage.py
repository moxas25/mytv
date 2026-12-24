#!/usr/bin/python3
"""Opens USB drives and NAS folders on the TV box. Runs as root, from systemd, never by hand.

    storage.py usb-on sda1      storage.py nas-on 3
    storage.py usb-off sda1     storage.py nas-off 3

Everything is opened for reading only and nothing on it can be run: MyTV only plays films, and a USB
drive that is only read can be pulled out at any moment. What to connect to comes from MyTV, which is
not root, so none of it is trusted here.
"""
import json
import os
import pwd
import re
import subprocess
import sys
from pathlib import Path

USB, NAS, RUN = Path("/srv/usb"), Path("/srv/nas"), Path("/run/mytv-storage")
CONF = Path("/var/lib/mytv/data/nas")
SAFE = "ro,nosuid,nodev,noexec"
CAN_READ = {"vfat", "exfat", "ntfs", "ext2", "ext3", "ext4", "btrfs", "xfs", "hfsplus", "udf"}


def out(*cmd) -> str:
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace").stdout.strip()


def mount(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["mount", *args], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})


def clean(name: str) -> str:
    return re.sub(r"[^\w .()&+-]", "_", name).strip(" .")[:60]


def is_open(d: Path) -> bool:
    """From the list of the system. Looking at the folder itself fails when the NAS behind it is off."""
    with open("/proc/self/mounts", encoding="utf-8", errors="surrogateescape") as f:
        return str(d) in [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), l.split(" ")[1]) for l in f]


def let_go(d: Path):
    while is_open(d):
        if subprocess.run(["umount", "-l", str(d)]).returncode:
            break
    try:
        d.rmdir()
    except OSError:
        pass


def usb_on(dev: str):
    if not re.fullmatch(r"[a-z]+[a-z0-9]*", dev):
        sys.exit("Not a drive")
    node = f"/dev/{dev}"
    # The disk this box starts from may be a USB disk itself. Leave everything on it alone.
    root = out("findmnt", "-no", "SOURCE", "/")
    mine = {l for l in out("lsblk", "-nrso", "KNAME", root).split() if l} if root.startswith("/dev/") else set()
    if dev in mine or out("lsblk", "-ndro", "PKNAME", node) in mine or out("findmnt", "-no", "TARGET", "-S", node):
        return
    info = dict(l.split("=", 1) for l in out("blkid", "-p", "-o", "export", node).splitlines() if "=" in l)
    kind = info.get("TYPE", "")
    if kind not in CAN_READ:
        return print(f"{dev}: {kind or 'unknown'} can't be opened")
    label = out("blkid", "-p", "-s", "LABEL", "-o", "value", node)
    uid = info.get("UUID", dev)
    name = clean(label) or f"USB {clean(uid)[:8]}"
    d = USB / name
    if is_open(d) or d.exists():
        if is_open(d):  # another drive with the same name
            d = USB / f"{name} {clean(uid)[:8]}"
        else:
            let_go(d)
    (RUN / f"usb-{dev}").write_text(str(d))
    d.mkdir(parents=True, exist_ok=True)
    me = pwd.getpwnam("mytv")
    mine = f"uid={me.pw_uid},gid={me.pw_gid}"
    tries = {"vfat": [("vfat", f"{SAFE},{mine},umask=0022,utf8")], "exfat": [("exfat", f"{SAFE},{mine},umask=0022")],
             "ntfs": [("ntfs3", f"{SAFE},{mine},umask=0022"), ("ntfs-3g", f"{SAFE},{mine},umask=0022")],
             "hfsplus": [("hfsplus", f"{SAFE},{mine}")]}.get(kind, [(kind, SAFE)])
    for fs, opts in tries:
        r = mount("-t", fs, "-o", opts, node, str(d))
        if not r.returncode:
            return print(f"{dev} is open in {d}")
    let_go(d)
    sys.exit(f"{dev}: {r.stderr.strip()}")


def usb_off(dev: str):
    f = RUN / f"usb-{Path(dev).name}"
    if f.exists():
        let_go(Path(f.read_text()))
        f.unlink()


def wanted(nid: str) -> dict:
    if not re.fullmatch(r"\d{1,9}", nid):
        sys.exit("Not a number")
    with os.fdopen(os.open(CONF / f"{nid}.json", os.O_RDONLY | os.O_NOFOLLOW)) as f:
        n = json.load(f)
    if not all(isinstance(n.get(k), str) and not re.search(r"[\x00-\x1f]", n[k]) for k in ("host", "share", "folder", "username", "password")):
        sys.exit("Not valid")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}", n["host"]) or re.search(r'[/\\:*?"<>|]', n["share"]) or n["share"].strip(". ") == "":
        sys.exit("Not valid")
    if not n["folder"] or clean(n["folder"]) != n["folder"]:
        sys.exit("Not valid")
    return n


def nas_on(nid: str):
    n = wanted(nid)
    said, login = RUN / f"nas-{nid}", RUN / f"login-{nid}"
    said.unlink(missing_ok=True)
    d = NAS / n["folder"]
    let_go(d)
    (RUN / f"nas-{nid}.dir").write_text(str(d))
    d.mkdir(parents=True, exist_ok=True)
    me = pwd.getpwnam("mytv")
    opts = f"{SAFE},uid={me.pw_uid},gid={me.pw_gid},file_mode=0444,dir_mode=0555,iocharset=utf8,soft,echo_interval=10"
    try:
        if n["username"]:
            login.unlink(missing_ok=True)
            with os.fdopen(os.open(login, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                domain, _, user = n["username"].rpartition("\\")  # "WORK\\sam" is user sam of WORK
                f.write(f"username={user}\npassword={n['password']}\n" + (f"domain={domain}\n" if domain else ""))
            opts += f",credentials={login}"
        else:
            opts += ",guest"
        r = mount("-t", "cifs", "-o", opts, f"//{n['host']}/{n['share']}", str(d))
    finally:
        login.unlink(missing_ok=True)
    if r.returncode:
        let_go(d)
        said.write_text(r.stderr)
        os.chmod(said, 0o644)
        sys.exit(r.stderr.strip())


def nas_off(nid: str):
    f = RUN / f"nas-{Path(nid).name}.dir"
    if f.exists():
        let_go(Path(f.read_text()))
        f.unlink()


if __name__ == "__main__":
    RUN.mkdir(mode=0o755, exist_ok=True)
    {"usb-on": usb_on, "usb-off": usb_off, "nas-on": nas_on, "nas-off": nas_off}[sys.argv[1]](sys.argv[2])
