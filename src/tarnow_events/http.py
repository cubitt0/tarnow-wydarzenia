from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)

# A coherent desktop-Chrome header set: a browser UA without the matching sec-* hints looks
# wrong, so change these together or not at all.
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/151.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7",
    "Sec-Ch-Ua": '"Not=A?Brand";v="99", "Google Chrome";v="151", "Chromium";v="151"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Linux"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

_client: httpx.Client | None = None

# The URLs of sources marked `proxy: true` in sources.yaml are fetched through the proxy, in one of
# two ways:
#
# - The proxy's copy (TE_PROXY_BUNDLE): each build publishes proxy-wanted.json, the proxy fetches
#   those pages, plainly or rendered (`proxy: render`), and leaves them as one signed zip that the
#   next build reads. A page fetched up to BUNDLE_MAX_AGE_DAYS ago is used (a picture: however old); one not fetched yet is
#   put on the list. Event pages on those hosts that fail directly are put on the list too.
# - A live proxy (TE_PROXY_URL/TE_PROXY_TOKEN, proxy/gcp/: one request per site host per day, a
#   monthly cap), asked only for what the proxy's copy does not have.
#
# Each answer is kept in cache/proxy/, so later builds reuse it, and a refusal falls back to the
# last copy. Without either (local runs) everything is fetched directly.
PROXY_URL = os.environ.get("TE_PROXY_URL", "").strip()
PROXY_TOKEN = os.environ.get("TE_PROXY_TOKEN", "").strip()
PROXY_BUNDLE = os.environ.get("TE_PROXY_BUNDLE", "").strip()
# Shared with the proxy only (secret TE_PROXY_KEY): signs the list it is given and the zip it sends
# back, so neither can be forged by anyone else.
PROXY_KEY = os.environ.get("TE_PROXY_KEY", "").strip()
BUNDLE_MAX_AGE_DAYS = 3
# A zip holds every page the proxy fetched in its last days (daily rounds, follow-ups after builds, walls): 432 on
# 23.12.2026 against the old cap of 400, and the whole zip was refused (signed and hashed, so the cap is only a sanity bound).
BUNDLE_MAX_PAGES = 2000
BUNDLE_MAX_PAGE = 20 * 1024 * 1024
# Unpacked: the zip of 23.12.2026 17:07 held 287 MB (79 MB packed) against the old cap of 200 MB, and builds read none of it.
BUNDLE_MAX_TOTAL = 600 * 1024 * 1024
WANTED_MAX = 900  # pages the proxy is asked for at most, the sources' own first (250 until 27.12.2026: full, the rest was cut unseen)
WANTED_FB_MAX = 200  # Facebook's pages of them, counted by themselves: a longer list does not mean more of them
_proxy_hosts: set[str] = set()
_proxy_urls: set[str] = set()
_render_urls: set[str] = set()
_insecure_urls: set[str] = set()
_login_urls: set[str] = set()
_copy_only_urls: set[str] = set()  # pages read only from the proxy's copy (route_via_proxy copy_only)
_scroll_urls: dict[str, int] = {}
_follow_urls: dict[str, tuple[str, int]] = {}  # a search: the proxy fetches the articles it finds at once (part of their address, how many)
_hours_urls: dict[str, int] = {}  # pages the proxy may leave this long before fetching them again (a day otherwise)
_gone: set[str] = set()  # pages the proxy gave up: never there, "not found" round after round
_wall_urls: dict[str, int] = {}  # a Facebook Page's wall: the proxy reads its posts of this many days back
_wanted: dict[str, dict] = {}
_called: set[str] = set()  # pages the proxy is fetching right now (call.py): their sources are read again when they came
_asked_by: dict[str, set[str]] = {}  # page: the sources that missed it in this build
_reading = threading.local()  # .source: the source this thread reads (pipeline.run_source)
_bundle_lock = threading.Lock()
_bundle_info: dict | None = None
_later: dict[str, tuple[Path, dict]] = {}  # pages of the zip nobody had asked for when it was read: its path, their entry
WARSAW = ZoneInfo("Europe/Warsaw")


class ProxyLimitReached(RuntimeError):
    pass


def route_via_proxy(url: str, render: bool = False, insecure: bool = False, host: bool = True,
                    login: bool = False, scroll: int = 0, wall: int = 0, copy_only: bool = False, hours: int = 0,
                    follow: tuple[str, int] | None = None) -> None:
    """Fetch this exact URL (a source's own) through the proxy from now on. render: the proxy
    renders it (scripts run) instead of a plain request.
    insecure: the site's certificate chain is broken (sources.yaml insecure_tls)."""
    _proxy_urls.add(url)
    if render:
        _render_urls.add(url)
    if insecure:
        _insecure_urls.add(url)
    if login:  # marked as such on the proxy's list (pages that show only a login form otherwise)
        _login_urls.add(url)
    if copy_only:  # read only from the proxy's copy: never asked of the live proxy (many pages, none urgent)
        _copy_only_urls.add(url)
    if hours:
        _hours_urls[url] = hours
    if follow:
        _follow_urls[url] = follow
    if scroll:  # the proxy scrolls the page this many times before saving it
        _scroll_urls[url] = scroll
    if wall:  # a Facebook Page's posts: the proxy scrolls back this many days and saves the posts it got (JSON)
        _wall_urls[url] = wall
    # host=False: only these URLs; the site's other pages are fetched as usual.
    if host and (name := urlparse(url).hostname):
        _proxy_hosts.add(name.lower().removeprefix("www."))


def _live_proxy() -> bool:
    return bool(PROXY_URL and PROXY_TOKEN)


def _bundle_mode() -> bool:
    return bool(PROXY_BUNDLE)


def _proxy_on() -> bool:
    return _live_proxy() or _bundle_mode()


def _uses_proxy(url: str) -> bool:
    return _proxy_on() and url in _proxy_urls


def _on_proxied_host(url: str) -> bool:
    return _proxy_on() and (urlparse(url).hostname or "").lower().removeprefix("www.") in _proxy_hosts


def _cache_root() -> Path:
    return Path(os.environ.get("TE_CACHE_DIR", Path(os.environ.get("TE_ROOT", Path.cwd())) / "cache"))


def _cache_paths(target: str) -> tuple[Path, Path]:
    root = _cache_root() / "proxy"
    key = hashlib.sha256(target.encode()).hexdigest()[:24]
    return root / f"{key}.json", root / f"{key}.bin"


def _cached(target: str) -> tuple[str, httpx.Response] | None:
    """(Warsaw day it was fetched, response) of the last proxied answer for this URL."""
    meta_path, body_path = _cache_paths(target)
    try:
        meta = json.loads(meta_path.read_text())
        resp = httpx.Response(meta["status"], content=body_path.read_bytes(),
                              headers={"Content-Type": meta["content_type"], "X-Proxy-Day": meta["day"]},
                              request=httpx.Request("GET", meta["final_url"]))
        return meta["day"], resp
    except (OSError, ValueError, KeyError):
        return None


def _store(target: str, resp: httpx.Response, day: str | None = None, via: str = "gcp") -> None:
    meta_path, body_path = _cache_paths(target)
    try:
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        body_path.write_bytes(resp.content)
        meta_path.write_text(json.dumps({
            "day": day or f"{datetime.now(WARSAW):%Y-%m-%d}", "status": resp.status_code, "url": target,
            "final_url": str(resp.url), "content_type": resp.headers.get("Content-Type", ""), "via": via,
        }))
    except OSError as e:
        log.warning("proxy cache: cannot store %s: %s", target, e)


def _age_days(day: str) -> int:
    try:
        return (datetime.now(WARSAW).date() - datetime.strptime(day, "%Y-%m-%d").date()).days
    except ValueError:
        return 10**6


def want(url: str, insecure: bool = False, resolve: bool = False) -> None:
    """Ask the proxy for this page (it is on proxy-wanted.json from this build on).
    resolve: a short link; the proxy notes only where it leads."""
    if source := getattr(_reading, "source", None):
        _asked_by.setdefault(url, set()).add(source)
    if _bundle_mode() and url not in _wanted:
        _wanted[url] = {"url": url, **({"render": True} if url in _render_urls else {}),
                        **({"login": True} if url in _login_urls else {}),
                        **({"insecure": True} if insecure else {}), **({"resolve": True} if resolve else {})}


# A Facebook post's own page (its permalink, or its photo's page): opened when its wall showed the post cut short.
FB_POST = re.compile(r"facebook\.com/(?:[^/?#]+/posts/|permalink\.php\?|story\.php\?|photo/?\?fbid=|photo\.php\?)")
_FB_PAGE = re.compile(r"facebook\.com/(?:profile\.php\?id=\d+|[\w.-]+/?)$")  # a Page's own address
_FB_NOTHING = re.compile(r"facebook\.com/(?:search|groups|events)/?$")  # asked for by mistake until 28.12.2026: no such pages


def _asked_enough(w: dict) -> bool:
    """A page an earlier build asked for that need not be fetched again: a picture that came; a post opened for its whole
    text or a Page opened for its picture, read once (a wall, read every day, has the Page's address too)."""
    url = w["url"]
    if _FB_NOTHING.search(url):
        return True
    cached = _cached(url)
    return _picture(cached) or (not w.get("wall") and bool(FB_POST.search(url) or _FB_PAGE.search(url)) and _usable(cached))


def _sign(kind: str, payload: bytes) -> str:
    return hmac.new(bytes.fromhex(PROXY_KEY), kind.encode() + b"\n" + payload, hashlib.sha256).hexdigest()


def _read_capped(zf: zipfile.ZipFile, name: str, cap: int) -> bytes:
    """An entry, refused when it unpacks to more than cap (a zip bomb lies in its header)."""
    with zf.open(name) as f:
        data = f.read(cap + 1)
    if len(data) > cap:
        raise ValueError(f"{name} over {cap} bytes")
    return data


def _bundle_entries(zf: zipfile.ZipFile) -> tuple[dict, list[tuple[dict, bytes]], list[dict]]:
    """The proxy's index and pages, only when its signature and every page's hash check out; then the entries of the pages
    nobody has asked for yet."""
    raw = _read_capped(zf, "index.json", 2 * 1024 * 1024)
    sig = _read_capped(zf, "index.sig", 200).decode().strip()
    if not PROXY_KEY or not hmac.compare_digest(sig, _sign("bundle", raw)):
        raise ValueError("signature does not match (TE_PROXY_KEY)")
    index = json.loads(raw)
    entries = index.get("entries", [])
    if not isinstance(entries, list) or len(entries) > BUNDLE_MAX_PAGES:
        raise ValueError(f"too many pages ({len(entries) if isinstance(entries, list) else '?'} > {BUNDLE_MAX_PAGES})")
    out, others, total = [], [], 0
    for e in entries:
        url = str(e["url"])
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        # A Facebook event or post page is routed to the proxy only while the sources run, after this is read:
        # kept whatever this build has routed so far.
        fb_page = host == "facebook.com" and (urlparse(url).path.startswith("/events/") or bool(FB_POST.search(url)))
        if not url.startswith(("https://", "http://")) or not (
                url in _proxy_urls or host in _proxy_hosts or host in SHORTENERS or fb_page):
            others.append(e)  # nothing this build routes to the proxy, so far
            continue
        body = _read_capped(zf, str(e["file"]), BUNDLE_MAX_PAGE)
        total += len(body)
        if total > BUNDLE_MAX_TOTAL:
            raise ValueError(f"pages over the size limit ({total // 2**20} MB unpacked so far > {BUNDLE_MAX_TOTAL // 2**20} MB)")
        if hashlib.sha256(body).hexdigest() != e.get("sha256"):
            raise ValueError(f"{url}: page does not match its hash")
        out.append((e, body))
    return index, out, others


def _keep(e: dict, body: bytes) -> str:
    """A page of the zip put into cache/proxy/, unless a newer copy is there; the day it was fetched, "" when it says none."""
    day = str(e.get("fetched", ""))[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return ""
    old = _cached(e["url"])
    if not old or old[0] <= day:
        resp = httpx.Response(int(e.get("status", 200)), content=body,
                              headers={"Content-Type": e.get("content_type", "")},
                              request=httpx.Request("GET", e.get("final_url") or e["url"]))
        _store(e["url"], resp, day=day, via="proxy:" + str(e.get("via", "http")))
        return day
    return "older"


def _copy(target: str) -> tuple[str, httpx.Response] | None:
    """The proxy's copy at hand. A page asked for only now, after the zip was read (an article a search has just led to), is
    taken from the zip: its entry was signed with the rest, its hash is checked here."""
    load_bundle()
    with _bundle_lock:
        if late := _later.pop(target, None):
            path, e = late
            try:
                with zipfile.ZipFile(path) as zf:
                    body = _read_capped(zf, str(e["file"]), BUNDLE_MAX_PAGE)
                if hashlib.sha256(body).hexdigest() != e.get("sha256"):
                    raise ValueError("page does not match its hash")
                _keep(e, body)
            except _BAD_ZIP as ex:
                log.warning("proxy: %s not taken from the proxy's zip: %s", target, ex)
    return _cached(target)


def _take(z: Path, stays: bool = True) -> dict:
    """The pages of one zip put into cache/proxy/ (a newer copy already there stays); raises when it does not check out.
    stays: the file is there for the whole build, so pages can be taken from it later."""
    today = f"{datetime.now(WARSAW):%Y-%m-%d}"
    with zipfile.ZipFile(z) as zf:
        index, entries, others = _bundle_entries(zf)
    for e, _ in entries:  # the zips come oldest first: an older one's copy is not wanted any more
        _later.pop(e["url"], None)
    if stays:
        _later.update({str(e["url"]): (z, e) for e in others})
    pages = fresh = trimmed = 0
    urls = set()
    _gone.update(u for u in index.get("gone") or [] if isinstance(u, str))
    for e, body in entries:
        if not (day := _keep(e, body)):
            continue
        urls.add(e["url"])
        if day == "older":
            continue
        pages += 1
        fresh += day == today
        trimmed += bool(e.get("trimmed"))  # sent without the parts no reader here uses (its scripts' code, styles)
    return {"made": index.get("made", ""), "pages": pages, "fresh": fresh, "trimmed": trimmed, "urls": urls}


_BAD_ZIP = (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile)


def load_zip(path: Path) -> set[str]:
    """The answer to a call (call.py) read like the proxy's usual zip: the addresses in it, none when it does not check out."""
    load_bundle()  # first, so that this one is the newer
    with _bundle_lock:
        try:
            return _take(path, stays=False)["urls"]
        except _BAD_ZIP as ex:
            log.warning("proxy: cannot read the proxy's answer: %s", ex)
            return set()


def load_bundle() -> dict:
    """Puts the pages in the proxy's zip(s) into cache/proxy/ (a newer copy already there stays).
    {"made": when the proxy made it, "pages": how many, "fresh": fetched today} or {} without one.
    A zip whose signature or hashes do not check out is ignored as a whole."""
    global _bundle_info
    with _bundle_lock:
        if _bundle_info is not None:
            return _bundle_info
        _bundle_info = {}
        path = Path(PROXY_BUNDLE) if PROXY_BUNDLE else None
        zips = sorted(path.glob("*.zip")) if path and path.is_dir() else [path] if path and path.is_file() else []
        for z in zips:  # names carry the time they were made: the newest is read last and wins
            try:
                info = _take(z)
                del info["urls"]
                _bundle_info = info
            except _BAD_ZIP as ex:
                log.warning("proxy: cannot read the proxy's %s: %s", z.name, ex)
        if _bundle_info:
            log.info("proxy: the proxy's pages from %s: %d (%d fetched today, %d trimmed)",
                     _bundle_info["made"], _bundle_info["pages"], _bundle_info["fresh"], _bundle_info.get("trimmed", 0))
        elif PROXY_BUNDLE:
            log.warning("proxy: no pages from the proxy (%s)", PROXY_BUNDLE)
        return _bundle_info


def own_pages() -> list[dict]:
    """The pages routed through the proxy in this process, as the proxy's list has them."""
    return [{"url": u, **({"render": True} if u in _render_urls else {}),
             **({"insecure": True} if u in _insecure_urls else {}),
             **({"login": True} if u in _login_urls else {}),
             **({"scroll": _scroll_urls[u]} if u in _scroll_urls else {}),
             **({"hours": _hours_urls[u]} if u in _hours_urls else {}),
             **({"follow": _follow_urls[u][0], "max": _follow_urls[u][1]} if u in _follow_urls else {}),
             **({"wall": _wall_urls[u]} if u in _wall_urls else {})} for u in sorted(_proxy_urls - _gone)]


def write_wanted(path: Path) -> int:
    """proxy-wanted.json for the proxy: the proxied sources' own URLs, then the pages that
    were missed. Written only in bundle mode."""
    if not _bundle_mode():
        return 0
    if not PROXY_KEY:
        log.warning("proxy: no TE_PROXY_KEY, the proxy gets no list (it takes only a signed one)")
        return 0
    load_bundle()  # what the proxy gave up
    if _gone & (_proxy_urls | set(_wanted)):
        log.info("proxy: %d pages no longer asked for (not found, time after time)", len(_gone & (_proxy_urls | set(_wanted))))
    # Builds before this one asked too (stages.py keeps their pages on the list): not for what came since and is read once.
    own, extra = own_pages(), [w for u, w in _wanted.items() if u not in _proxy_urls and u not in _gone and not _asked_enough(w)]
    urls, left, facebook = [], [], 0
    for w in own + extra:
        fb = _host(w["url"]).endswith("facebook.com")
        if len(urls) >= WANTED_MAX or (fb and facebook >= WANTED_FB_MAX):
            left.append(w["url"])
            continue
        facebook += fb
        urls.append(w)
    if left:
        log.warning("proxy: %d pages did not fit on the list (%d on it, %d of them Facebook's): %s%s", len(left), len(urls),
                    facebook, ", ".join(left[:20]), " …" if len(left) > 20 else "")
    plain = json.dumps({"v": 1, "made": datetime.now(WARSAW).isoformat(timespec="seconds"), "urls": urls},
                       ensure_ascii=False)
    payload = encrypt_list(plain)
    path.write_text(json.dumps({"payload": payload, "sig": _sign("list", payload.encode())}, ensure_ascii=False))
    return len(urls)


LIST_PREFIX = "enc1:"


def _list_key() -> bytes:
    return hmac.new(bytes.fromhex(PROXY_KEY), b"list-encryption", hashlib.sha256).digest()


def encrypt_list(plain: str) -> str:
    """The list is public on the site, so only the proxy can read it: "enc1:" + base64(12-byte nonce, AES-256-GCM
    ciphertext and tag), keyed from TE_PROXY_KEY, "list" as associated data. The signature covers this text."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    box = nonce + AESGCM(_list_key()).encrypt(nonce, plain.encode(), b"list")
    return LIST_PREFIX + base64.b64encode(box).decode()


def decrypt_list(payload: str) -> str:
    """encrypt_list() undone (tests, and reading a published list by hand)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    box = base64.b64decode(payload.removeprefix(LIST_PREFIX))
    return AESGCM(_list_key()).decrypt(box[:12], box[12:], b"list").decode()


def _picture(cached: tuple[str, httpx.Response] | None) -> bool:
    """A picture stays as it is or is deleted, it does not change: its copy is good however old, and is not asked for again."""
    return bool(cached and cached[1].status_code == 200 and cached[1].headers.get("Content-Type", "").lower().startswith("image/"))


def _usable(cached: tuple[str, httpx.Response] | None) -> bool:
    return bool(cached and (_age_days(cached[0]) <= BUNDLE_MAX_AGE_DAYS or _picture(cached)))


def _from_bundle(target: str) -> httpx.Response | None:
    cached = _copy(target)
    if _usable(cached):
        log.info("proxy: %s from the copy of %s", target, cached[0])
        return cached[1]
    return None


def proxy_has(url: str) -> bool:
    """The proxy's recent copy of this page is at hand: reading it asks nothing of anyone."""
    if not _bundle_mode():
        return False
    return _usable(_copy(url))


def from_proxy(url: str, render: bool = True, login: bool = False) -> httpx.Response | None:
    """This exact page from the proxy's latest copy; without one it goes on the proxy's next list (rendered
    when render, with the login mark when login). Never asked of the live proxy, nor fetched from here: None until
    the proxy's copy has it, and outside bundle mode."""
    if not _bundle_mode():
        return None
    if resp := _from_bundle(url):
        return resp
    if render:
        _render_urls.add(url)
    if login:
        _login_urls.add(url)
    want(url)
    return None


def route_host(url: str) -> None:
    """Pages of this address's host are taken from the proxy's copy (proxy_copy); called before the copy is read."""
    if name := urlparse(url).hostname:
        _proxy_hosts.add(name.lower().removeprefix("www."))


def copied_host(url: str) -> bool:
    return _bundle_mode() and _on_proxied_host(url)


def proxy_copy(url: str, max_days: int) -> httpx.Response | None:
    """The proxy's copy of this address, up to max_days old; None: it is on the proxy's list from this build on, among the
    first (the list is cut at WANTED_MAX, and what is only wished for stands at its end)."""
    cached = _copy(url)
    if cached and _age_days(cached[0]) <= max_days:
        return cached[1]
    want(url)  # saved with the build's snapshot: a build of only the road works or the site writes the list again without asking
    route_via_proxy(url, host=False)
    return None


def _proxied_get(url: str, params: dict | None, headers: dict | None, insecure: bool) -> httpx.Response:
    target = str(httpx.URL(url, params=params)) if params else url
    if _bundle_mode():
        if resp := _from_bundle(target):
            return resp
        want(target, insecure)
        if target in _called:
            raise ProxyLimitReached("proxy: this page is being fetched, its source is read again later")
        # A page marked login is only ever read from the proxy's copy, never asked of the live proxy.
        if not _live_proxy() or target in _login_urls or target in _copy_only_urls:
            raise ProxyLimitReached("proxy: no copy of this page yet (asked for it)")
    cached = _cached(target)
    if cached and cached[0] == f"{datetime.now(WARSAW):%Y-%m-%d}":
        log.info("proxy: %s already fetched today, reusing that copy", target)
        return cached[1]
    query = {"url": target, **({"insecure": "1"} if insecure else {})}
    resp = client().get(PROXY_URL, params=query, headers={**(headers or {}), "X-Proxy-Token": PROXY_TOKEN},
                        timeout=httpx.Timeout(70.0, connect=15.0))
    if resp.status_code == 429 and "X-Proxy-Limit" in resp.headers:  # a hard cap: retrying is pointless
        reason = resp.headers["X-Proxy-Limit"]
        if cached:
            log.warning("proxy: %s refused (%s), using the copy from %s", target, reason, cached[0])
            return cached[1]
        raise ProxyLimitReached(f"proxy: {reason}")
    # Make resp.url (and error messages) show the site's final URL, not the proxy's.
    resp.request = httpx.Request("GET", resp.headers.get("X-Final-Url", target))
    if resp.status_code == 200:
        _store(target, resp)
    return resp


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            headers=BROWSER_HEADERS,
            timeout=httpx.Timeout(30.0, connect=15.0),
            follow_redirects=True,
            http2=False,
        )
    return _client


def gone(url: str) -> bool:
    """True only when the server says the file is not there (404/410). Errors, other statuses and
    proxied hosts (whose requests count against the monthly cap) are given the benefit of the doubt."""
    if _on_proxied_host(url) or _host(url) in _unreachable:
        return False
    try:
        return client().head(url, timeout=15).status_code in (404, 410)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        _unreachable.add(_host(url))
        return False
    except httpx.HTTPError:
        return False


def get(
    url: str, *, params: dict | None = None, headers: dict | None = None, retries: int = 2, bare: bool = False,
    insecure: bool = False, direct: bool = False,
) -> httpx.Response:
    """bare=True sends only a User-Agent, for JSON APIs that want no more than that.
    insecure=True skips TLS verification, for public pages of sites with a broken certificate chain."""
    # direct: fetched here only, never the proxy's copy nor put on its list (an API the site answers directly, on a
    # host whose pages otherwise go through the proxy)
    if direct or not (_bundle_mode() and _on_proxied_host(url) and not _uses_proxy(url)):
        return _get(url, params=params, headers=headers, retries=retries, bare=bare, insecure=insecure)
    # An event page on a proxied host: the proxy's copy. Without one it is asked for anyway (a direct
    # answer can look fine and still lack the content), and this time it is tried directly.
    target = str(httpx.URL(url, params=params)) if params else url
    if resp := _from_bundle(target):
        return resp
    want(target, insecure)
    return _get(url, params=params, headers=headers, retries=retries, bare=bare, insecure=insecure)


# Hosts that would not take a connection in this run (ConnectError or ConnectTimeout twice): each further try
# would cost its timeouts and retries again, so their later requests fail at once; the next build asks again.
_unreachable: set[str] = set()


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def _get(
    url: str, *, params: dict | None, headers: dict | None, retries: int, bare: bool, insecure: bool,
) -> httpx.Response:
    direct = not _uses_proxy(url)
    if direct and _host(url) in _unreachable:
        raise httpx.ConnectError(f"{_host(url)} did not take a connection earlier in this run")
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            if _uses_proxy(url):
                resp = _proxied_get(url, params, headers, insecure)
            elif bare or insecure:
                base = {"User-Agent": BROWSER_HEADERS["User-Agent"]} if bare else dict(BROWSER_HEADERS)
                resp = httpx.get(url, params=params, follow_redirects=True, timeout=30, verify=not insecure,
                                 headers={**base, **(headers or {})})
            else:
                resp = client().get(url, params=params, headers=headers)
            if resp.status_code in (429, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp
        except (httpx.TransportError, httpx.HTTPStatusError) as e:
            last = e
            if isinstance(e, httpx.HTTPStatusError) and e.response.status_code < 500 and e.response.status_code != 429:
                raise
            if direct and isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) and attempt >= 1:
                break  # asked twice, no connection: a third try does not help
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    assert last is not None
    if direct and isinstance(last, (httpx.ConnectError, httpx.ConnectTimeout)):
        _unreachable.add(_host(url))
        log.info("http: %s did not take a connection: its other pages are skipped in this run", _host(url))
    raise last


# ── Short links ──────────────────────────────────────────────────────────────────────────────
# Organisers put tiny.pl & co. in "event website" fields. A short link never changes where it
# leads, so each is resolved once and kept in cache/short_links.json. Only the redirect's Location
# is read, never the page behind it. When a shortener gives no answer here, the proxy is asked:
# its copy, or the live proxy's resolve mode (proxy/gcp/).
SHORTENERS = {"tiny.pl", "fb.me", "bit.ly", "tinyurl.com", "goo.gl", "t.ly", "shorturl.at"}
SHORT_MISS_RETRY = 7 * 86400  # a link that led nowhere is asked again after a week
_short_lock = threading.Lock()
_short_cache: dict | None = None


def is_short_link(url: str) -> bool:
    return (urlparse(url).hostname or "").lower().removeprefix("www.") in SHORTENERS


def _short_path() -> Path:
    return _cache_root() / "short_links.json"


def _short_store() -> dict:
    """{short link: target} for resolved links, {short link: {"miss": epoch}} for ones that were not."""
    global _short_cache
    if _short_cache is None:
        try:
            _short_cache = json.loads(_short_path().read_text())
        except (OSError, ValueError):
            _short_cache = {}
    return _short_cache


def _location(url: str) -> tuple[int, str | None]:
    """(status, Location) of one request for the short link, the redirect not followed."""
    resp = client().get(url, follow_redirects=False, timeout=15)
    loc = resp.headers.get("Location")
    return resp.status_code, urljoin(url, loc) if loc else None


def _proxied_location(url: str) -> tuple[int, str | None]:
    """(the shortener's status, Location) as the proxy saw them; status -1 when the proxy refused."""
    resp = client().get(PROXY_URL, params={"url": url, "resolve": "1"}, headers={"X-Proxy-Token": PROXY_TOKEN},
                        timeout=httpx.Timeout(40.0, connect=15.0))
    if resp.status_code != 200:  # refused: over its cap, or a shortener it does not serve
        log.info("proxy: short link %s not resolved: %s %s", url, resp.status_code,
                 resp.headers.get("X-Proxy-Limit") or resp.text[:120])
        return -1, None
    loc = resp.headers.get("X-Location")
    return int(resp.headers.get("X-Status") or 0), urljoin(url, loc) if loc else None


def _proxy_location(url: str) -> tuple[int, str | None]:
    """Where the proxy's copy says the short link leads; not seen yet: asked for, (0, None)."""
    resp = _from_bundle(url)
    target = str(resp.url) if resp is not None else ""
    if target.startswith("http") and target != url and (urlparse(target).hostname or "") != urlparse(url).hostname:
        return 200, target
    want(url, resolve=True)
    return 0, None


def _blocked_key(url: str) -> str:
    return "blocked:" + (urlparse(url).hostname or "").lower().removeprefix("www.")


def _proxy_may_ask(url: str, now: float) -> bool:
    """Not while the shortener gives the live proxy no answer either: each try would spend proxy quota
    on nothing."""
    with _short_lock:
        blocked = _short_store().get(_blocked_key(url))
    return _live_proxy() and not (isinstance(blocked, dict) and now - blocked.get("miss", 0) < SHORT_MISS_RETRY)


def _follow_short(url: str) -> tuple[str | None, bool]:
    """(where the short link leads, whether it is gone: the shortener says there is no such link).
    A chain of shorteners is followed, at most three deep."""
    now = time.time()
    for _ in range(3):
        try:
            status, target = _location(url)
        except httpx.HTTPError:
            status, target = 0, None
        if not target and status not in (404, 410) and _bundle_mode():
            status, target = _proxy_location(url)
        if not target and status not in (404, 410) and _proxy_may_ask(url, now):
            # Not a redirect, and not "no such link": asked through the live proxy.
            status, target = _proxied_location(url)
            if not target and status not in (-1, 404, 410):  # no redirect for the proxy either
                log.info("short links: %s gives the proxy no redirect either, not asked again for a week",
                         urlparse(url).hostname)
                with _short_lock:
                    _short_store()[_blocked_key(url)] = {"miss": now}
        if not target or not target.startswith("http"):
            return None, status in (404, 410)
        if not is_short_link(target):
            return target, False
        url = target
    return None, False


def short_link_gone(url: str) -> bool:
    """The shortener said it has no such link (as opposed to not telling scripts where it leads)."""
    with _short_lock:
        known = _short_store().get(url)
    return isinstance(known, dict) and bool(known.get("gone"))


def resolve_short(url: str) -> str | None:
    """The page a short link (tiny.pl, bit.ly…) leads to, or None when nobody can tell."""
    now = time.time()
    with _short_lock:
        known = _short_store().get(url)
    if isinstance(known, str):
        return known
    if isinstance(known, dict) and now - known.get("miss", 0) < SHORT_MISS_RETRY:
        if not (_bundle_mode() and not known.get("gone")):
            return None
        # Not resolved from here, but the proxy may have resolved it since: no request to the shortener.
        status, target = _proxy_location(url)
        if not target:
            return None
        if is_short_link(target):  # a chain: the rest from here as usual
            target, _ = _follow_short(target)
        if not target:
            return None
        with _short_lock:
            _short_store()[url] = target
            _save_short()
        return target
    target, gone = _follow_short(url)
    with _short_lock:
        _short_store()[url] = target if target else {"miss": now, **({"gone": True} if gone else {})}
        _save_short()
    return target


def _save_short() -> None:
    try:
        _short_path().parent.mkdir(parents=True, exist_ok=True)
        _short_path().write_text(json.dumps(_short_store(), ensure_ascii=False, indent=0))
    except OSError as e:
        log.warning("short links: cannot store %s: %s", _short_path(), e)
