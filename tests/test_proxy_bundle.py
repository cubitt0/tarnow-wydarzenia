"""The proxy's pages: read from its zip, missing ones asked for on proxy-wanted.json."""

import hashlib
import hmac
import json
import zipfile
from datetime import datetime, timedelta

import httpx
import pytest

from tarnow_events import http

SOURCE = "https://kultura.example/wydarzenia/"
EVENT = "https://kultura.example/wydarzenia/koncert/"


KEY = "11" * 32


def sign(kind, raw, key=KEY):
    return hmac.new(bytes.fromhex(key), kind.encode() + b"\n" + raw, hashlib.sha256).hexdigest()


def bundle(path, entries, made="2026-12-08T11:00:00+01:00", key=KEY, final=None, gone=()):
    with zipfile.ZipFile(path, "w") as z:
        index = []
        for i, (url, body, day) in enumerate(entries):
            z.writestr(f"{i}.bin", body)
            index.append({"url": url, "final_url": final or url, "status": 200,
                          "content_type": "text/html; charset=utf-8", "fetched": f"{day}T10:00:00+01:00",
                          "via": "render" if i else "http", "file": f"{i}.bin",
                          "sha256": hashlib.sha256(body.encode()).hexdigest()})
        raw = json.dumps({"v": 1, "made": made, "entries": index, **({"gone": list(gone)} if gone else {})}).encode()
        z.writestr("index.json", raw)
        z.writestr("index.sig", sign("bundle", raw, key))


def wanted(tmp):
    """The list as the proxy reads it: the signature over the payload, then the decrypted URLs."""
    d = json.loads((tmp / "w.json").read_text())
    assert d["sig"] == sign("list", d["payload"].encode())
    assert d["payload"].startswith("enc1:")
    return json.loads(http.decrypt_list(d["payload"]))["urls"]


def day(delta=0):
    return f"{datetime.now(http.WARSAW).date() - timedelta(days=delta):%Y-%m-%d}"


@pytest.fixture
def bundled(monkeypatch, tmp_path):
    """Bundle mode with a direct client that answers every request with 403."""
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(403, text="forbidden")

    (tmp_path / "bundle").mkdir()
    monkeypatch.setenv("TE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(http, "PROXY_URL", "")
    monkeypatch.setattr(http, "PROXY_TOKEN", "")
    monkeypatch.setattr(http, "PROXY_BUNDLE", str(tmp_path / "bundle"))
    monkeypatch.setattr(http, "PROXY_KEY", KEY)
    for name, val in (("_proxy_hosts", set()), ("_proxy_urls", set()), ("_render_urls", set()),
                      ("_insecure_urls", set()), ("_login_urls", set()), ("_wanted", {}), ("_wall_urls", {}),
                      ("_bundle_info", None), ("_later", {}), ("_gone", set()), ("_hours_urls", {}), ("_follow_urls", {})):
        monkeypatch.setattr(http, name, val)
    monkeypatch.setattr(http, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    http.route_via_proxy(SOURCE, render=True)
    return tmp_path, seen


def test_source_comes_from_the_proxys_copy(bundled):
    tmp, seen = bundled
    bundle(tmp / "bundle" / "bundle-20261208-1100.zip", [(SOURCE, "<html>lista</html>", day(1))])
    resp = http.get(SOURCE)
    assert resp.text == "<html>lista</html>" and str(resp.url) == SOURCE
    assert not seen  # the site itself is never asked
    assert http.load_bundle()["pages"] == 1


def test_too_old_copy_is_not_used_and_the_page_is_asked_for(bundled):
    tmp, _ = bundled
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "<html>stara</html>", day(http.BUNDLE_MAX_AGE_DAYS + 1))])
    with pytest.raises(http.ProxyLimitReached, match="no copy"):
        http.get(SOURCE)
    assert http.write_wanted(tmp / "w.json") == 1
    assert wanted(tmp) == [{"url": SOURCE, "render": True}]


def test_event_page_failing_directly_is_asked_for_then_read_next_time(bundled):
    tmp, seen = bundled
    with pytest.raises(httpx.HTTPStatusError):
        http.get(EVENT)
    assert seen and seen[0].url.host == "kultura.example"  # tried directly first
    http.write_wanted(tmp / "w.json")
    urls = [u["url"] for u in wanted(tmp)]
    assert urls == [SOURCE, EVENT]  # the source's own first
    # next build: the proxy has fetched it
    http._bundle_info = None
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "lista", day()), (EVENT, "<p>Koncert</p>", day())])
    assert http.get(EVENT).text == "<p>Koncert</p>"


def test_newer_copy_in_the_cache_wins_over_an_older_bundle(bundled):
    tmp, _ = bundled
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "nowa", day())])
    http.load_bundle()
    http._bundle_info = None
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "stara", day(2))])
    assert http.get(SOURCE).text == "nowa"


def test_other_hosts_are_untouched(bundled):
    _, seen = bundled
    with pytest.raises(httpx.HTTPStatusError):
        http.get("https://example.pl/x")
    assert http._wanted == {}


def test_no_bundle_no_wanted_file(monkeypatch, tmp_path):
    monkeypatch.setattr(http, "PROXY_BUNDLE", "")
    assert http.write_wanted(tmp_path / "w.json") == 0 and not (tmp_path / "w.json").exists()


def test_short_link_unresolved_here_is_resolved_by_the_proxy(bundled, monkeypatch):
    tmp, _ = bundled
    short = "https://bit.ly/3xAmPlE"
    monkeypatch.setattr(http, "_short_cache", {})
    assert http.resolve_short(short) is None  # no redirect from here (the 403 above)
    http.write_wanted(tmp / "w.json")
    assert {"url": short, "resolve": True} in wanted(tmp)
    # next build: the proxy resolved it; the miss noted above does not wait a week
    http._bundle_info = None
    bundle(tmp / "bundle" / "b.zip", [(short, "x", day())], final="https://www.facebook.com/events/1756370322068582")
    assert http.resolve_short(short) == "https://www.facebook.com/events/1756370322068582"
    assert http._short_store()[short] == "https://www.facebook.com/events/1756370322068582"


def test_unsigned_or_forged_bundle_is_ignored(bundled):
    tmp, _ = bundled
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "<p>podrobiona</p>", day())], key="22" * 32)
    with pytest.raises(http.ProxyLimitReached):
        http.get(SOURCE)


def test_page_swapped_after_signing_is_refused(bundled):
    tmp, _ = bundled
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "<p>prawdziwa</p>", day())])
    with zipfile.ZipFile(tmp / "bundle" / "b.zip") as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["0.bin"] = b"<script>evil()</script>"
    with zipfile.ZipFile(tmp / "bundle" / "b.zip", "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    assert http.load_bundle() == {}


def test_pages_of_hosts_not_routed_here_are_skipped(bundled):
    tmp, _ = bundled
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "lista", day()), ("https://bank.example/login", "x", day())])
    assert http.load_bundle()["pages"] == 1


def test_oversized_page_is_refused(bundled, monkeypatch):
    tmp, _ = bundled
    monkeypatch.setattr(http, "BUNDLE_MAX_PAGE", 10)
    bundle(tmp / "bundle" / "b.zip", [(SOURCE, "x" * 11, day())])
    assert http.load_bundle() == {}


def test_no_key_no_list(bundled, monkeypatch):
    tmp, _ = bundled
    monkeypatch.setattr(http, "PROXY_KEY", "")
    assert http.write_wanted(tmp / "w.json") == 0


def test_page_on_a_proxied_host_without_a_copy_is_asked_for_even_when_it_answers(bundled, monkeypatch):
    tmp, _ = bundled
    shell = "<html><head><title>Strona</title></head><body>" + " " * 5000 + "</body></html>"  # no content
    monkeypatch.setattr(http, "_client", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=shell))))
    assert http.get(EVENT).text == shell  # used this time: the source decides what it is worth
    http.write_wanted(tmp / "w.json")
    assert EVENT in [u["url"] for u in wanted(tmp)]


def test_proxys_copy_of_an_event_page_is_used_before_asking_the_site(bundled):
    tmp, seen = bundled
    bundle(tmp / "bundle" / "b.zip", [(EVENT, "<p>Koncert</p>", day(1))])
    assert http.get(EVENT).text == "<p>Koncert</p>" and not seen


def test_login_pages_are_marked_and_only_they(bundled):
    tmp, _ = bundled
    club = "https://www.facebook.com/someclub/upcoming_hosted_events"
    http.route_via_proxy(club, render=True, host=False, login=True)
    http.route_via_proxy("https://www.facebook.com/somehotel/upcoming_hosted_events", render=True, host=False)
    http.write_wanted(tmp / "w.json")
    flags = {u["url"]: u.get("login", False) for u in wanted(tmp)}
    assert flags[club] is True and flags["https://www.facebook.com/somehotel/upcoming_hosted_events"] is False
    assert "facebook.com" not in http._proxy_hosts  # proxy_exact: Facebook's other pages are not proxied


def test_a_pages_wall_is_marked_with_its_days(bundled):
    tmp, _ = bundled
    from tarnow_events.config import load_sources
    (tmp / "s.yaml").write_text("""sources:
  - {id: fb-posts-pub, name: "Facebook - Pub", type: facebook_posts, url: "https://www.facebook.com/somepub"}
  - {id: fb-club, name: "Facebook - Club", type: facebook_pages, url: "https://www.facebook.com/someclub/upcoming_hosted_events",
     proxy: render, proxy_exact: true}
""")
    load_sources(tmp / "s.yaml")
    http.write_wanted(tmp / "w.json")
    entries = {u["url"]: u for u in wanted(tmp)}
    assert entries["https://www.facebook.com/somepub"] == {
        "url": "https://www.facebook.com/somepub", "render": True, "login": True, "wall": 7}
    # a Page with Facebook Events: its events list only, never its wall
    assert "https://www.facebook.com/someclub" not in entries
    assert "wall" not in entries["https://www.facebook.com/someclub/upcoming_hosted_events"]
    assert "facebook.com" not in http._proxy_hosts


def test_published_list_names_no_address(bundled):
    tmp, _ = bundled
    with pytest.raises(http.ProxyLimitReached):
        http.get(SOURCE)
    http.write_wanted(tmp / "w.json")
    text = (tmp / "w.json").read_text()
    assert "kultura.example" not in text and "http" not in text and "urls" not in text
    assert wanted(tmp)  # the proxy still reads it
    # A changed byte fails the signature, and a wrong key cannot decrypt.
    d = json.loads(text)
    with pytest.raises(Exception):
        http.decrypt_list(d["payload"][:-4] + ("AAAA" if not d["payload"].endswith("AAAA") else "BBBB"))


def test_a_page_asked_for_stays_on_the_list_of_a_build_that_does_not_ask(bundled, monkeypatch):
    """27.12.2026: a build of the road works alone wrote the list without the investors' pages the build before had asked for."""
    from tarnow_events import snapshot
    tmp, _ = bundled
    ask = "https://dane.example/institutions/5/datasets?per_page=20"
    assert http.proxy_copy(ask, 10) is None
    snapshot.save_wanted(tmp, http._wanted)
    monkeypatch.setattr(http, "_wanted", {})  # the next build: only the sources' own addresses are known
    monkeypatch.setattr(http, "_proxy_urls", {SOURCE})
    for url, entry in snapshot.load_wanted(tmp).items():  # as pipeline.site does
        http._wanted.setdefault(url, entry)
    http.write_wanted(tmp / "w.json")
    assert [u["url"] for u in wanted(tmp)].count(ask) == 1


def test_what_the_proxy_gave_up_is_not_asked_for_again(bundled):
    tmp, _ = bundled
    gone, other = "https://kultura.example/media/zdjecie.jpg", "https://kultura.example/media/inne.jpg"
    bundle(tmp / "bundle" / "a.zip", [(SOURCE, "<p>x</p>", day())], gone=[gone])
    http.route_via_proxy(SOURCE, render=True, hours=60)
    http.want(gone)
    http.want(other)
    http.write_wanted(tmp / "w.json")
    assert wanted(tmp) == [{"url": SOURCE, "render": True, "hours": 60}, {"url": other}]


def test_a_forged_zip_gives_nothing_up(bundled):
    tmp, _ = bundled
    bundle(tmp / "bundle" / "a.zip", [(SOURCE, "<p>x</p>", day())], key="22" * 32, gone=[SOURCE])
    http.write_wanted(tmp / "w.json")
    assert [w["url"] for w in wanted(tmp)] == [SOURCE]


def test_a_search_brings_its_articles_in_the_same_round(bundled):
    from tarnow_events.informacje import fetch
    tmp, _ = bundled
    src = {"id": "nm", "type": "search_page", "search": "https://news.example/szukaj/?q={q}", "article": "/ar/", "proxy": "render", "max_articles": 30}
    fetch._proxied("https://news.example/x/ar/1", src)
    assert fetch.search_page(src, ["Dino"], datetime(2026, 1, 1)) == ([], False)
    http.write_wanted(tmp / "w.json")
    got = {w["url"]: w for w in wanted(tmp)}
    assert (s := got["https://news.example/szukaj/?q=Dino"])["follow"] == "/ar/" and s["max"] == 10
    assert "follow" not in got["https://news.example/x/ar/1"]


def test_a_search_without_a_copy_keeps_its_articles_on_the_list(bundled):
    """The list a part of the build saves for the site's: what the page's own entry says stays, though the page is also among the missed."""
    from types import SimpleNamespace

    from tarnow_events import snapshot, stages
    tmp, _ = bundled
    search = "https://news.example/szukaj/?q=remont"
    http.route_via_proxy(search, render=True, host=False, copy_only=True, hours=60, follow=("/ar/", 10))
    with pytest.raises(http.ProxyLimitReached):
        http.get(search, retries=0)
    assert search in http._wanted
    settings = SimpleNamespace(cache_dir=tmp / "cache")
    stages.Stage(settings, "site").save()
    saved = snapshot.load_wanted(settings.cache_dir)
    assert saved[search] == {"url": search, "render": True, "hours": 60, "follow": "/ar/", "max": 10}


def test_a_page_the_build_learns_of_later_is_taken_from_the_zip(bundled):
    """A search leads to its articles only once it is read, after the zip: they are in it all the same."""
    tmp, seen = bundled
    search, article, other = (f"https://news.example/{p}" for p in ("szukaj/?q=remont", "remont/ar/1", "inny/ar/2"))
    bundle(tmp / "bundle" / "bundle-1.zip", [(SOURCE, "<p>lista</p>", day(1)), (search, "wyniki", day(1)), (article, "stary", day(2)), (other, "x", day(1))])
    bundle(tmp / "bundle" / "bundle-2.zip", [(article, "tekst", day(1))])
    assert http.get(SOURCE).text == "<p>lista</p>"  # the zip is read here
    assert not http._cached(search) and not http._cached(article)
    for url, text in ((search, "wyniki"), (article, "tekst")):
        http.route_via_proxy(url, render=True, host=False, copy_only=True)
        assert http.get(url, retries=0).text == text and url not in http._wanted
    assert not http._cached(other) and not seen  # nobody asked for it


def test_a_later_page_that_does_not_match_its_hash_is_not_taken(bundled):
    tmp, _ = bundled
    z = tmp / "bundle" / "bundle-1.zip"
    bundle(z, [(SOURCE, "lista", day(1)), (EVENT.replace("kultura", "news"), "prawdziwy", day(1))])
    http.get(SOURCE)
    with zipfile.ZipFile(z) as old:
        files = {n: old.read(n) for n in old.namelist()}
    with zipfile.ZipFile(z, "w") as new:
        for n, raw in files.items():
            new.writestr(n, b"podmieniony" if n == "1.bin" else raw)
    http.route_via_proxy(url := EVENT.replace("kultura", "news"), host=False, copy_only=True)
    with pytest.raises(http.ProxyLimitReached):
        http.get(url, retries=0)
