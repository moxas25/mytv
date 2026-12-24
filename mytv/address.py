"""The name of this MyTV at home, such as tv.home, instead of its IP address."""
import json
import logging
import os
import re
import secrets
import socket
import ssl
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import db, share

log = logging.getLogger("mytv")
CONTAINER = os.environ.get("MYTV_CONTAINER") == "1"  # then the addresses of this machine mean nothing outside it

RUN_ID = secrets.token_urlsafe(12)  # /api/ping gives this back, so we know that a name leads to us and not to something else
LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
SHAPE = re.compile(rf"(?:(https?)://)?({LABEL}(?:\.{LABEL})*)\.?(?::(\d{{1,5}}))?/?", re.I)
WAIT = 4


def port() -> int:
    return int(os.environ.get("MYTV_RUNS_ON") or 8787)  # not MYTV_PORT: Kubernetes fills that in for a service called mytv


def parse(text: str) -> tuple[str | None, str, int | None]:
    """'tv.home', 'tv.home:8787' or 'https://tv.home' as (scheme, host, port)."""
    text = text.strip()
    try:
        text = re.sub(r"[^/:@?#\s]*[^\x00-\x7f][^/:@?#\s]*", lambda m: m[0].encode("idna").decode(), text)
    except UnicodeError:
        pass
    m = SHAPE.fullmatch(text)
    if not m or len(m[2]) > 253 or (m[3] and not 0 < int(m[3]) < 65536):
        raise ValueError("Enter only the name, for example tv.home.")
    return m[1] and m[1].lower(), m[2].lower(), int(m[3]) if m[3] else None


def show(name: str, usual: int | None = None) -> dict:
    """What people see: the host, and the port when they have to type it. A name without one gets the usual port."""
    scheme, host, p = parse(name)
    p = p or (None if scheme else usual or port())
    if p == (443 if scheme == "https" else 80):
        p = None
    return {"host": host, "port": p, "url": f"{scheme or 'http'}://{host}{f':{p}' if p else ''}"}


def outside() -> str | None:
    """MYTV_ADDRESS: how other devices reach this, for a container that can't find that out itself."""
    given = os.environ.get("MYTV_ADDRESS", "").strip()
    try:
        return show(given)["url"] if given else None
    except ValueError:
        log.warning("MYTV_ADDRESS is not an address: %s", given)
        return None


def seen(request) -> tuple[str, str, int]:
    """Scheme, host and port that the browser used."""
    scheme = request.url.scheme
    if CONTAINER and request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https":
        scheme = "https"  # a proxy in front takes care of that
    try:
        return scheme, request.url.hostname or "", request.url.port or (443 if scheme == "https" else 80)
    except ValueError:
        return scheme, "", port()


def _local(host: str) -> bool:
    return host in ("", "localhost", "::1") or host.startswith("127.")


def _url(scheme: str, host: str, p: int) -> str:
    return f"{scheme}://{f'[{host}]' if ':' in host else host}{'' if p == (443 if scheme == 'https' else 80) else f':{p}'}"


def ways_in(scheme: str, host: str, p: int) -> list[str]:
    """Addresses to try from another device, the best one first."""
    out = [] if _local(host) else [_url(scheme, host, p)]  # this screen got here with an address that works
    if given := outside():
        out.append(given)
    elif not CONTAINER:
        out += [_url("http", ip, p) for ip in share.addresses()]
    return list(dict.fromkeys(out))


def _plain(scheme: str, host: str, p: int) -> dict | None:
    """The address without a name."""
    try:
        if given := outside():
            return show(given)
        if CONTAINER:
            return None if _local(host) else show(_url(scheme, host, p))
        ips = share.addresses()
        return show(host if host in ips else ips[0]) if ips else None
    except ValueError:  # an IPv6 address
        return None


def current(scheme: str, host: str, p: int) -> dict | None:
    """The address to show in the corner."""
    ip = _plain(scheme, host, p)
    if name := db.setting("address", ""):
        out = show(name, p if CONTAINER else None)
        return out | {"scan": out["url"] if db.setting("address_ok") or not ip else ip["url"]}  # a phone that scans the code always gets in
    return ip and ip | {"scan": ip["url"]}


def _answers(url: str) -> bool:
    ctx = ssl.create_default_context()  # nothing secret goes over this, so a home-made certificate is fine
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
        with opener.open(url + "/api/ping", timeout=WAIT) as r:
            return json.loads(r.read(200)).get("id") == RUN_ID
    except (OSError, ValueError, AttributeError):
        return False


def _look_up(host: str) -> list[str]:
    try:
        return list(dict.fromkeys(a[4][0] for a in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)))
    except (OSError, UnicodeError):
        return []


def check(name: str, seen_scheme="http", seen_host="", seen_port: int | None = None) -> dict:
    """Does this name lead to us? Also finds the shortest way to write it: without a port when that works."""
    scheme, host, p = parse(name)
    usual = seen_port if CONTAINER else None
    own = share.addresses()
    if CONTAINER:
        ip = _plain(seen_scheme, seen_host, seen_port)
        own = [ip["host"]] if ip and re.fullmatch(r"[\d.]+", ip["host"]) else []
    out = {"name": name, "ok": False, "why": None}
    if not (found := _look_up(host)):
        return out | {"why": f"This name is not known in your network yet. Let {host} point to {own[0] if own else 'this computer'} in your router or DNS server."}
    tries = [name] if scheme or p else [f"http://{host}", f"https://{host}", host]
    with ThreadPoolExecutor(len(tries)) as pool:
        for t, good in zip(tries, pool.map(lambda t: _answers(show(t, usual)["url"]), tries)):
            if good:
                return out | {"name": t, "ok": True}
    if CONTAINER:  # its own name is often out of reach from the inside
        return out | {"why": f"This name is known, but MyTV can't check it from inside its container. Open {show(name, usual)['url']} on your phone: if that works, the name is right."}
    if not set(found) & {*own, "127.0.0.1", "::1", "127.0.1.1"}:
        return out | {"why": f"This name points to {found[0]}, but this computer is {own[0] if own else 'somewhere else'}. Change it in your router or DNS server."}
    return out | {"why": f"This name points to this computer, but MyTV does not answer at {show(name)['url']}."}


def suggestion() -> str | None:
    """Most computers already have a name that phones at home understand."""
    if CONTAINER:
        return None  # its name is only known inside
    host = socket.gethostname().split(".")[0].lower()
    if not re.fullmatch(LABEL, host) or host == "localhost":
        return None
    name = f"{host}.local"
    return name if set(_look_up(name)) & set(share.addresses()) and _answers(show(name)["url"]) else None
