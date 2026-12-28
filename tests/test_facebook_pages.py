"""A Facebook Page's upcoming-events list, as the proxy's copy gives it."""

import json
from datetime import date, datetime

from tarnow_events.models import TZ
from tarnow_events.sources.facebook import parse_page_listing, sentence_dates

CARD = ('{"__typename":"Event","id":"2602444163551539","name":"Koncert: Piotr Pociask Quartet | Jazzowa Jesie\\u0144 w TCK",'
        '"is_canceled":false,"event_creator":{"__typename":"User","name":"Tarnowskie Centrum Kultury"},'
        '"event_place":{"__typename":"FreeformPlace","contextual_name":"Rynek 5, 33-100 Tarn\\u00f3w, Poland",'
        '"location":{"reverse_geocode":{"city":"Tarn\\u00f3w"}}},"day_time_sentence":"Pt, 11 gru o 19:30 CET",'
        '"url":"https:\\/\\/www.facebook.com\\/events\\/2602444163551539\\/"},'
        '"image":{"uri":"https:\\/\\/scontent-waw2-2.xx.fbcdn.net\\/v\\/poster.png?oe=6B1E6921"}')


def test_cards_are_read_from_the_page_json():
    html = f"<script>{{\"edges\":[{{\"node\":{{\"id\":\"x\",\"node\":{CARD}}}}}]}}</script>"
    [card] = parse_page_listing(html + html)  # the same card twice in the page: once
    assert card["title"] == "Koncert: Piotr Pociask Quartet | Jazzowa Jesień w TCK"
    assert card["place"] == "Rynek 5, 33-100 Tarnów, Poland" and card["town"] == "Tarnów"
    assert card["image"].startswith("https://scontent-waw2-2.xx.fbcdn.net/") and not card["cancelled"]


def test_sentences():
    today = date(2026, 12, 8)
    assert sentence_dates("Pt, 11 gru o 19:30 CET", today) == (datetime(2026, 12, 11, 19, 30, tzinfo=TZ), None)
    assert sentence_dates("Sob, 2 sty 2027 o 19:30 CET", today)[0] == datetime(2027, 1, 2, 19, 30, tzinfo=TZ)
    assert sentence_dates("Pt, 11 gru", today) == (date(2026, 12, 11), None)
    start, end = sentence_dates("11 gru o 18:00 – 13 gru o 22:00", today)
    assert (start.day, end.day, end.hour) == (11, 13, 22)
    # some copies give the near ones relative, counted from the day the page was fetched (Tue 8.12)
    assert sentence_dates("piątek w tym tygodniu o 21:00", today)[0] == datetime(2026, 12, 11, 21, 0, tzinfo=TZ)
    assert sentence_dates("niedziela w tym tygodniu o 17:00", today)[0].day == 13
    assert sentence_dates("wtorek w przyszłym tygodniu o 18:00", today)[0].day == 15
    assert sentence_dates("jutro o 19:00", today)[0] == datetime(2026, 12, 9, 19, 0, tzinfo=TZ)
    assert sentence_dates("Wydarzenie trwa", today) is None
    assert sentence_dates("Śr, 6 sty o 18:00", date(2026, 12, 28))[0].year == 2027


def test_event_page_poster_and_venue_name(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import httpx

    from tarnow_events import http
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.facebook import FacebookPagesSource

    listing = f"<script>{{\"edges\":[{{\"node\":{CARD}}}]}}</script>"
    cfg = SourceConfig(id="fb-tck", name="Facebook - TCK", type="facebook_pages",
                       url="https://www.facebook.com/tecek/upcoming_hosted_events", town="Tarnów")
    src = FacebookPagesSource(cfg, SimpleNamespace(cache_dir=tmp_path))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=listing, headers={"X-Proxy-Day": "2026-12-08"}))
    full = {"title": "Koncert: Piotr Pociask Quartet", "start": 1797013800, "end": None, "description": "Jazz.",
            "place": "TCK", "address": None, "town": "Tarnów", "lat": None, "lon": None, "online": False,
            "image": "https://scontent.xx.fbcdn.net/full.jpg", "cancelled": False, "hosts": [], "tickets": None}
    reads = []
    monkeypatch.setattr(src, "_read", lambda eid: reads.append(eid) or full)
    [ev] = list(src.fetch())
    assert ev.image == "https://scontent.xx.fbcdn.net/full.jpg" and ev.description == "Jazz."
    assert ev.source.source_name == "Facebook - Tarnowskie Centrum Kultury"  # the venue, not the source's name
    list(FacebookPagesSource(cfg, SimpleNamespace(cache_dir=tmp_path)).fetch())
    assert reads == ["2602444163551539"]  # read once, then from cache/facebook_pages.json


def test_event_page_refused_keeps_the_list_data(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import httpx

    from tarnow_events import http
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.facebook import FacebookPagesSource

    listing = f"<script>{{\"edges\":[{{\"node\":{CARD}}}]}}</script>"
    cfg = SourceConfig(id="fb-blue-velvet", name="Facebook - Blue Velvet Club", type="facebook_pages",
                       url="https://www.facebook.com/x/upcoming_hosted_events", town="Tarnów")
    src = FacebookPagesSource(cfg, SimpleNamespace(cache_dir=tmp_path))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=listing, headers={"X-Proxy-Day": "2026-12-08"}))
    monkeypatch.setattr(src, "_read", lambda eid: None)  # the event page cannot be read
    [ev] = list(src.fetch())
    assert ev.image.startswith("https://scontent-waw2-2.xx.fbcdn.net/") and ev.start.hour == 19


def test_event_page_with_a_bare_address_is_at_the_pages_venue(tmp_path, monkeypatch):
    # Bombay Music's event page gives only "ul. Krakowska 11a, 33-100 Tarnów, Poland" as its place (10.12.2026)
    from types import SimpleNamespace

    import httpx

    from tarnow_events import http
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.facebook import FacebookPagesSource

    card = CARD.replace("Tarnowskie Centrum Kultury", "Restauracja Bombay Music")
    listing = f"<script>{{\"edges\":[{{\"node\":{card}}}]}}</script>"
    cfg = SourceConfig(id="fb-bombay-music", name="Facebook - Bombay Music", type="facebook_pages",
                       url="https://www.facebook.com/RestauracjaBombayMusic/upcoming_hosted_events", town="Tarnów")
    src = FacebookPagesSource(cfg, SimpleNamespace(cache_dir=tmp_path))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=listing, headers={"X-Proxy-Day": "2026-12-08"}))
    full = {"title": "Świąteczny Jazzowy Czwartek", "start": 1797013800, "end": None, "description": "Jazz.",
            "place": "ul. Krakowska 11a, 33-100 Tarnów, Poland", "address": None, "town": "Tarnów", "lat": None,
            "lon": None, "online": False, "image": None, "cancelled": False, "hosts": [], "tickets": None}
    monkeypatch.setattr(src, "_read", lambda eid: full)
    [ev] = list(src.fetch())
    assert ev.location_name == "Restauracja Bombay Music" and ev.address == "ul. Krakowska 11a, 33-100 Tarnów"


def test_proxy_login_event_page_is_read_from_the_proxy_once(tmp_path, monkeypatch):
    # A Page with `proxy_login`: its events' pages come from the proxy's copy; the list has a 173 px thumbnail only.
    from types import SimpleNamespace

    import httpx

    from tarnow_events import http
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources import facebook
    from tarnow_events.sources.facebook import FacebookPagesSource

    listing = f"<script>{{\"edges\":[{{\"node\":{CARD}}}]}}</script>"
    page = "https://www.facebook.com/events/2602444163551539/"
    cfg = SourceConfig(id="fb-club", name="Facebook - Club", type="facebook_pages",
                       url="https://www.facebook.com/someclub/upcoming_hosted_events", town="Tarnów",
                       options={"proxy_login": True})
    routed, copies, gets = [], {}, []

    def get(url, **kw):
        gets.append(url)
        if url == page:
            if url not in copies:
                raise http.ProxyLimitReached("asked")
            return httpx.Response(200, text=copies[url])
        return httpx.Response(200, text=listing, headers={"X-Proxy-Day": "2026-12-08"})

    monkeypatch.setattr(http, "get", get)
    monkeypatch.setattr(http, "route_via_proxy", lambda url, **kw: routed.append((url, kw)))
    monkeypatch.setattr(FacebookPagesSource, "_read", lambda self, eid: (_ for _ in ()).throw(AssertionError("anonymous read")))
    full = {"title": "ICE & VELVET", "start": 1797019200, "end": None, "description": "Zimowa noc.",
            "place": "Krakowska 8, 33-100 Tarnów, Poland", "address": None, "town": "Tarnów", "lat": None, "lon": None,
            "online": False, "image": "https://scontent.xx.fbcdn.net/full.jpg", "cancelled": False, "hosts": [],
            "tickets": None}
    monkeypatch.setattr(facebook, "parse_event_page", lambda html, eid: full if html == "event page" else None)

    def run():
        FacebookPagesSource._reads_total = 0
        return list(FacebookPagesSource(cfg, SimpleNamespace(cache_dir=tmp_path)).fetch())

    [ev] = run()  # day 1: the proxy is asked (only this page), the list's thumbnail meanwhile
    assert routed == [(page, {"render": True, "host": False, "login": True})]
    assert ev.image.startswith("https://scontent-waw2-2.xx.fbcdn.net/")
    copies[page] = "event page"
    [ev] = run()  # day 2: the proxy's copy
    assert ev.image == "https://scontent.xx.fbcdn.net/full.jpg" and ev.description == "Zimowa noc."
    assert ev.location_name == "Tarnowskie Centrum Kultury" and ev.address == "Krakowska 8, 33-100 Tarnów"
    routed.clear(), gets.clear()
    run()  # later: from cache/facebook_pages.json, never asked again
    assert routed == [] and page not in gets


def test_proxy_login_pages_come_only_from_the_proxy_copies(monkeypatch):
    from tarnow_events import http

    monkeypatch.setattr(http, "PROXY_BUNDLE", "/nowhere")
    monkeypatch.setattr(http, "PROXY_URL", "https://proxy.example")
    monkeypatch.setattr(http, "PROXY_TOKEN", "t")
    monkeypatch.setattr(http, "_from_bundle", lambda target: None)
    url = "https://www.facebook.com/events/1/"
    http.route_via_proxy(url, render=True, host=False, login=True)
    try:
        http._proxied_get(url, None, None, False)
        raise AssertionError("should not reach PROXY_URL")
    except http.ProxyLimitReached:
        pass
    finally:
        http._proxy_urls.discard(url), http._render_urls.discard(url), http._login_urls.discard(url), http._wanted.pop(url, None)


def test_list_with_login_and_public_event_pages(tmp_path, monkeypatch):
    """public_events: the list comes from the proxy's login, the events' pages are still read directly."""
    from types import SimpleNamespace

    import httpx

    from tarnow_events import http
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.facebook import FacebookPagesSource

    listing = f"<script>{{\"edges\":[{{\"node\":{CARD}}}]}}</script>"
    full = {"title": "Koncert", "start": 1797013800, "end": None, "description": "Jazz.", "place": "TCK",
            "address": None, "town": "Tarnów", "lat": None, "lon": None, "online": False,
            "image": "https://scontent.xx.fbcdn.net/full.jpg", "cancelled": False, "hosts": [], "tickets": None}
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=listing, headers={"X-Proxy-Day": "2026-12-08"}))
    for opts, direct in (({"proxy_login": True, "public_events": True}, True), ({"proxy_login": True}, False)):
        cfg = SourceConfig(id="fb-tck", name="Facebook - TCK", type="facebook_pages",
                           url="https://www.facebook.com/tecek/upcoming_hosted_events", town="Tarnów", options=opts)
        src = FacebookPagesSource(cfg, SimpleNamespace(cache_dir=tmp_path / str(direct)))
        reads, proxied = [], []
        monkeypatch.setattr(src, "_read", lambda eid: reads.append(eid) or full)
        monkeypatch.setattr(src, "_read_from_proxy", lambda eid: proxied.append(eid) or full)
        list(src.fetch())
        assert (bool(reads), bool(proxied)) == (direct, not direct)
