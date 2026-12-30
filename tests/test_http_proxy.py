import httpx
import pytest

from tarnow_events import http

SOURCE = "https://www.gmina.example/rss.xml"


@pytest.fixture
def seen(monkeypatch, tmp_path):
    """SOURCE marked for the proxy; the requests that go out."""
    out: list[httpx.Request] = []
    monkeypatch.setenv("TE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(http, "PROXY_BUNDLE", str(tmp_path))
    monkeypatch.setattr(http, "_bundle_info", None)
    for name, val in (("_proxy_hosts", set()), ("_proxy_urls", set()), ("_wanted", {}), ("_called", set())):
        monkeypatch.setattr(http, name, val)
    monkeypatch.setattr(http, "_client", httpx.Client(transport=httpx.MockTransport(lambda r: out.append(r) or httpx.Response(200, text="<rss/>"))))
    http.route_via_proxy(SOURCE)
    return out


def test_without_a_copy_the_page_is_asked_for_and_nothing_goes_out(seen):
    with pytest.raises(http.ProxyLimitReached, match="no copy"):
        http.get(SOURCE)
    assert not seen and SOURCE in http._wanted


def test_a_copy_answers_with_the_site_s_own_address(seen):
    http._store(SOURCE, httpx.Response(200, text="<rss>copy</rss>", request=httpx.Request("GET", SOURCE)))
    resp = http.get(SOURCE)
    assert (resp.text, str(resp.url)) == ("<rss>copy</rss>", SOURCE) and not seen


def test_only_the_source_url_is_proxied(seen, monkeypatch):
    http.get("https://www.gmina.example/aktualnosci/1")  # an event page on the same host, no copy yet: goes direct
    assert seen[0].url.host == "www.gmina.example"
    assert http._on_proxied_host("https://gmina.example/x.jpg")  # but gone() still leaves the host alone
    monkeypatch.setattr(http, "PROXY_BUNDLE", "")
    assert not http._uses_proxy(SOURCE)  # a local run fetches everything directly
    assert http.get(SOURCE).text == "<rss/>"


def test_direct_get_on_a_proxied_host_is_not_wanted(monkeypatch):
    from tarnow_events import http as h
    monkeypatch.setattr(h, "_bundle_mode", lambda: True)
    monkeypatch.setattr(h, "_proxy_hosts", {"portal.example"})
    monkeypatch.setattr(h, "_get", lambda url, **kw: "fetched")
    before = dict(h._wanted)
    assert h.get("https://portal.example/wp-json/wp/v2/posts?search=x", direct=True) == "fetched"
    assert h._wanted == before
