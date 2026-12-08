"""The home tablet's pages: read from its zip, missing ones asked for on proxy-wanted.json."""

import hashlib
import hmac
import json
import zipfile
from datetime import datetime, timedelta

import httpx
import pytest

from tarnow_events import http

SOURCE = "https://wrotatarnowa.pl/wydarzenie/"
EVENT = "https://wrotatarnowa.pl/wydarzenie/kaen-w-piwnicy/"


KEY = "11" * 32


def sign(kind, raw, key=KEY):
    return hmac.new(bytes.fromhex(key), kind.encode() + b"\n" + raw, hashlib.sha256).hexdigest()


def bundle(path, entries, made="2026-12-08T11:00:00+01:00", key=KEY, final=None):
    with zipfile.ZipFile(path, "w") as z:
        index = []
        for i, (url, body, day) in enumerate(entries):
            z.writestr(f"{i}.bin", body)
            index.append({"url": url, "final_url": final or url, "status": 200,
                          "content_type": "text/html; charset=utf-8", "fetched": f"{day}T10:00:00+01:00",
                          "via": "webview" if i else "http", "file": f"{i}.bin",
                          "sha256": hashlib.sha256(body.encode()).hexdigest()})
        raw = json.dumps({"v": 1, "made": made, "entries": index}).encode()
        z.writestr("index.json", raw)
        z.writestr("index.sig", sign("bundle", raw, key))


def wanted(tmp):
    """The list as the tablet checks it: the signature over the payload, then its URLs."""
    d = json.loads((tmp / "w.json").read_text())
    assert d["sig"] == sign("list", d["payload"].encode())
    return json.loads(d["payload"])["urls"]


def day(delta=0):
    return f"{datetime.now(http.WARSAW).date() - timedelta(days=delta):%Y-%m-%d}"


@pytest.fixture
def tablet(monkeypatch, tmp_path):
    """Bundle mode with a direct client that fails like GitHub's runners do (403)."""
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(403, text="blocked")

    (tmp_path / "bundle").mkdir()
    monkeypatch.setenv("TE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(http, "PROXY_URL", "")
    monkeypatch.setattr(http, "PROXY_TOKEN", "")
    monkeypatch.setattr(http, "PROXY_BUNDLE", str(tmp_path / "bundle"))
    monkeypatch.setattr(http, "PROXY_KEY", KEY)
    for name, val in (("_proxy_hosts", set()), ("_proxy_urls", set()), ("_render_urls", set()),
                      ("_insecure_urls", set()), ("_login_urls", set()), ("_wanted", {}),
                      ("_bundle_info", None)):
        monkeypatch.setattr(http, name, val)
    monkeypatch.setattr(http, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    http.route_via_proxy(SOURCE, render=True)
    return tmp_path, seen


def test_source_comes_from_the_tablets_copy(tablet):
    tmp, seen = tablet
    bundle(tmp / "bundle" / "bundle-20261208-1100.zip", [(SOURCE, "<html>lista</html>", day(1))])
    resp = http.get(SOURCE)
    assert resp.text == "<html>lista</html>" and str(resp.url) == SOURCE
    assert not seen  # GitHub never asks the site itself
    assert http.load_bundle()["pages"] == 1


def test_too_old_copy_is_not_used_and_the_page_is_asked_for(tablet):
    tmp, _ = tablet
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "<html>stara</html>", day(http.BUNDLE_MAX_AGE_DAYS + 1))])
    with pytest.raises(http.ProxyLimitReached, match="tablet"):
        http.get(SOURCE)
    assert http.write_wanted(tmp / "w.json") == 1
    assert wanted(tmp) == [{"url": SOURCE, "render": True}]


def test_event_page_blocked_directly_is_asked_for_then_read_next_time(tablet):
    tmp, seen = tablet
    with pytest.raises(httpx.HTTPStatusError):
        http.get(EVENT)
    assert seen and seen[0].url.host == "wrotatarnowa.pl"  # tried directly first
    http.write_wanted(tmp / "w.json")
    urls = [u["url"] for u in wanted(tmp)]
    assert urls == [SOURCE, EVENT]  # the source's own first
    # next build: the tablet has fetched it
    http._bundle_info = None
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "lista", day()), (EVENT, "<p>KAEN</p>", day())])
    assert http.get(EVENT).text == "<p>KAEN</p>"


def test_newer_copy_in_the_cache_wins_over_an_older_bundle(tablet):
    tmp, _ = tablet
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "nowa", day())])
    http.load_bundle()
    http._bundle_info = None
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "stara", day(2))])
    assert http.get(SOURCE).text == "nowa"


def test_other_hosts_are_untouched(tablet):
    _, seen = tablet
    with pytest.raises(httpx.HTTPStatusError):
        http.get("https://example.pl/x")
    assert http._wanted == {}


def test_no_bundle_no_wanted_file(monkeypatch, tmp_path):
    monkeypatch.setattr(http, "PROXY_BUNDLE", "")
    assert http.write_wanted(tmp_path / "w.json") == 0 and not (tmp_path / "w.json").exists()


def test_short_link_blocked_here_is_resolved_by_the_tablet(tablet, monkeypatch):
    tmp, _ = tablet
    short = "https://tiny.pl/31x1x-pzd"
    monkeypatch.setattr(http, "_short_cache", {})
    assert http.resolve_short(short) is None  # Cloudflare's check from GitHub (the 403 above)
    http.write_wanted(tmp / "w.json")
    assert {"url": short, "resolve": True} in wanted(tmp)
    # next build: the tablet's WebView went through; the miss noted above does not wait a week
    http._bundle_info = None
    bundle(tmp / "bundle" / "b.zip", [(short, "x", day())], final="https://www.facebook.com/events/1756370322068582")
    assert http.resolve_short(short) == "https://www.facebook.com/events/1756370322068582"
    assert http._short_store()[short] == "https://www.facebook.com/events/1756370322068582"


def test_unsigned_or_forged_bundle_is_ignored(tablet):
    tmp, _ = tablet
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "<p>podrobiona</p>", day())], key="22" * 32)
    with pytest.raises(http.ProxyLimitReached):
        http.get(SOURCE)


def test_page_swapped_after_signing_is_refused(tablet):
    tmp, _ = tablet
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "<p>prawdziwa</p>", day())])
    with zipfile.ZipFile(tmp / "bundle" / "b.zip") as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["0.bin"] = b"<script>evil()</script>"
    with zipfile.ZipFile(tmp / "bundle" / "b.zip", "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    assert http.load_bundle() == {}


def test_pages_of_hosts_not_routed_here_are_skipped(tablet):
    tmp, _ = tablet
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "lista", day()), ("https://bank.example/login", "x", day())])
    assert http.load_bundle()["pages"] == 1


def test_oversized_page_is_refused(tablet, monkeypatch):
    tmp, _ = tablet
    monkeypatch.setattr(http, "BUNDLE_MAX_PAGE", 10)
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "x" * 11, day())])
    assert http.load_bundle() == {}


def test_no_key_no_list(tablet, monkeypatch):
    tmp, _ = tablet
    monkeypatch.setattr(http, "PROXY_KEY", "")
    assert http.write_wanted(tmp / "w.json") == 0


def test_page_on_a_proxied_host_without_a_copy_is_asked_for_even_when_it_answers(tablet, monkeypatch):
    tmp, _ = tablet
    shell = "<html><head><title>Pasaż</title></head><body>" + " " * 5000 + "</body></html>"  # no content
    monkeypatch.setattr(http, "_client", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=shell))))
    assert http.get(EVENT).text == shell  # used this time: the source decides what it is worth
    http.write_wanted(tmp / "w.json")
    assert EVENT in [u["url"] for u in wanted(tmp)]


def test_tablets_copy_of_an_event_page_is_used_before_asking_the_site(tablet):
    tmp, seen = tablet
    bundle(tmp / "bundle" / "b.zip", [(EVENT, "<p>KAEN</p>", day(1))])
    assert http.get(EVENT).text == "<p>KAEN</p>" and not seen


def test_login_pages_are_marked_and_only_they(tablet):
    tmp, _ = tablet
    club = "https://www.facebook.com/bluevelvetdiscoclub/upcoming_hosted_events"
    http.route_via_proxy(club, render=True, host=False, login=True)
    http.route_via_proxy("https://www.facebook.com/TarnoviaHotel/upcoming_hosted_events", render=True, host=False)
    http.write_wanted(tmp / "w.json")
    flags = {u["url"]: u.get("login", False) for u in wanted(tmp)}
    assert flags[club] is True and flags["https://www.facebook.com/TarnoviaHotel/upcoming_hosted_events"] is False
    assert "facebook.com" not in http._proxy_hosts  # proxy_exact: Facebook's other pages are not proxied
