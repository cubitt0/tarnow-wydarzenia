"""Events one build lost while their pages still announced them, an almost empty page, and one stream under two titles
(29.12.2026)."""
import json
import time
from datetime import date, datetime
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import http, offlist, snapshot
from tarnow_events.config import SourceConfig
from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.facebook import FacebookSearchSource
from tarnow_events.sources.jsonld import JsonLdSource

TODAY = date(2026, 12, 29)
SITE = "https://portal.example.org"


def _event(title, start, url, source="portal", **kw):
    return Event(title=title, start=start, source=SourceRef(source, source, url), **kw)


def _day(n, hour=0):
    return datetime(2027, 1 + n // 28, 1 + n % 28, hour, tzinfo=TZ)


def _page(title, start):
    return ('<html><body><h1>%s</h1><script type="application/ld+json">%s</script></body></html>' % (title, json.dumps(
        {"@context": "https://schema.org", "@type": "Event", "name": title, "startDate": start.isoformat(),
         "url": f"{SITE}/{title.split()[-1]}", "location": {"@type": "Place", "name": "Hala"}})))


@pytest.fixture
def portal(tmp_path, monkeypatch):
    """.pages: address -> what it answers; .asked: the addresses asked for."""
    p = SimpleNamespace(pages={}, asked=[], dir=tmp_path)
    p.source = JsonLdSource(SourceConfig("portal", "Portal", "jsonld", f"{SITE}/lista"),
                            SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))

    def get(url, **kw):
        p.asked.append(url)
        if url not in p.pages:
            raise httpx.HTTPStatusError("x", request=httpx.Request("GET", url), response=httpx.Response(404))
        return httpx.Response(200, text=p.pages[url])
    monkeypatch.setattr(http, "get", get)

    def keep(before=(), archived=(), src=None, now=()):
        src = src or p.source
        by_source, stats = {src.cfg.id: list(now)}, {src.cfg.id: {"ok": True, "events": len(now)}}
        previous = {src.cfg.id: {"t": time.time(), "events": [snapshot.dump(e) for e in before]}}
        return offlist.keep_announced([src], stats, by_source, previous, tmp_path, TODAY, archived)
    p.keep = keep
    return p


def _many(portal, n):
    """n events, each listed twice: for its day, and with its hour."""
    out = []
    for i in range(n):
        title, url = f"Koncert numer{i}", f"{SITE}/numer{i}"
        portal.pages[url] = _page(title, _day(i, 18))
        out += [_event(title, _day(i), url, all_day=True), _event(title, _day(i, 18), url)]
    return out


def test_an_event_listed_twice_is_one_page_and_the_far_ones_are_not_cut(portal):
    got = portal.keep(_many(portal, 30))
    assert len(got) == 60 and len(portal.asked) == 30


def test_those_over_the_limit_stay_and_have_their_turn_next(portal, monkeypatch):
    monkeypatch.setattr(offlist, "MAX_PAGES", 20)
    before = _many(portal, 30)
    assert len(portal.keep(before)) == 60 and len(portal.asked) == 20
    first = set(portal.asked)
    portal.asked.clear()
    assert len(portal.keep(before)) == 60
    assert {f"{SITE}/numer{i}" for i in range(30)} - first <= set(portal.asked)


def _archived(e, **kw):
    return {"event": {**snapshot.dump(e), "sources": [vars(e.source)]}, "gone": True, **kw}


def test_what_a_build_lost_comes_back_from_the_archive(portal):
    title, url, start = "Festiwal letni", f"{SITE}/letni", _day(150, 15)
    portal.pages[url] = _page(title, start)
    rec = _archived(_event("Letni festiwal", start, url, description="Nasz opis."))
    got = portal.keep(archived=[rec])
    assert [(e.title, e.start, e.description) for e in got] == [(title, start, None)]  # as the source says it
    assert portal.keep(archived=[{**rec, "why": "far"}]) == portal.keep(archived=[{**rec, "gone": False}]) == []
    assert portal.keep(archived=[rec], now=[_event(title, start, url)]) == []  # listed again
    portal.pages[url] = _page(title, _day(151, 15))
    assert portal.keep(archived=[rec]) == []  # another day now
    del portal.pages[url]
    assert portal.keep(archived=[rec]) == []


FB = "https://www.facebook.com/events/{}/"


def _search(tmp_path, data):
    src = FacebookSearchSource(SourceConfig("szukaj", "Szukaj", "facebook_search", "https://www.facebook.com/search/events?q=x",
                                            options={"skip_titles": "(?i)dywan"}),
                               SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))
    src._streak, src._far = 0, 0
    src._details = lambda event_id: data.get(event_id)
    return src


def _fb(title, **kw):
    return {"title": title, "start": _day(80, 9).isoformat(), "end": None, "online": False, "cancelled": False, "lat": 50.01,
            "lon": 20.98, "place": "Klub", "address": "ul. Długa 1", "town": "Tarnów", "description": "Opis",
            "image": "https://example.org/a.jpg", "hosts": [{"name": "Klub", "id": "1"}], **kw}


def test_an_event_the_search_did_not_show_is_read_from_its_own_page(portal):
    ids = [str(10**9 + i) for i in range(6)]
    data = dict(zip(ids, [_fb("Klinika"), _fb("Odwołane", cancelled=True), _fb("Daleko", lat=52.2, lon=21.0),
                          _fb("Pranie dywanów"), None, _fb("Wróciło")]))
    src = _search(portal.dir, data)
    before = [_event(t, _day(80, 9), FB.format(i), "szukaj") for i, t in zip(ids, ["Klinika", "A", "B", "C", "Nieczytelne"])]
    lost = _archived(_event("Wróciło", _day(80, 9), FB.format(ids[5]), "szukaj"))
    assert [e.title for e in portal.keep(before, [lost], src)] == ["Klinika", "Nieczytelne", "Wróciło"]
    store = portal.dir / "off-list.json"
    store.write_text(json.dumps({k: t - 4 * 86400 for k, t in json.loads(store.read_text()).items()}))
    assert [e.title for e in portal.keep(before, src=src)] == ["Klinika"]  # unreadable for days


def test_an_almost_empty_page_is_a_failure_only_where_there_were_events(tmp_path, monkeypatch):
    from tarnow_events import ai as ai_mod
    from tarnow_events.config import Settings
    from tarnow_events.sources import html_ai as html_mod
    settings = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s", gemini_api_key="k",
                        gemini_models=["m"], ai_max_calls=100, ai_daily_limit=100, radius_km=50, days_back=7, days_ahead=365,
                        public_base_url="https://x.example.org")
    day = f"{date.today().year + 1}-05-10"
    body = SimpleNamespace(text="<html><body></body></html>")
    monkeypatch.setattr(html_mod, "gemini", ai_mod.Gemini)
    monkeypatch.setattr(html_mod.http, "get", lambda url, **k: body)
    monkeypatch.setattr(ai_mod.Gemini, "budget_left", lambda self, *a, **k: True)
    monkeypatch.setattr(ai_mod.Gemini, "_generate", lambda self, *a, **k: {"events": [
        {"title": "Kurs", "start": day, "location_name": "Klub", "town": "Tarnów", "public_event": True}]})

    def read():
        return [e.title for e in html_mod.HtmlAiSource(SourceConfig("klub", "Klub", "html_ai", "https://klub.example.org/n",
                                                                    options={"own_pages": False}), settings).fetch()]
    assert read() == []  # never had any: nothing on
    body.text = f"<html><body><main><p>{'Zapraszamy na kurs. ' * 6} Start {day}.</p></main></body></html>"
    assert read() == ["Kurs"]
    body.text = "<html><body></body></html>"
    with pytest.raises(ValueError, match="almost no text"):
        read()


LIVE, MEETING = ("Live z prezydentem", "Transmisja online"), ("Spotkanie online z prezydentem Tarnowa", "Facebook")


def _stream(what, source, hour=16, **kw):
    return _event(what[0], datetime(2026, 12, 29, hour, 30, tzinfo=TZ), f"https://{source}.example.org/a", source,
                  **{"location_name": what[1], "town": "Tarnów", **kw})


@pytest.mark.parametrize("a,b,one", [
    (_stream(LIVE, "miasto"), _stream(MEETING, "portal"), True),
    (_stream(LIVE, "miasto"), _stream(MEETING, "portal", hour=18), False),
    (_stream(LIVE, "miasto"), _stream((MEETING[0], "Urząd Miasta"), "portal", address="ul. Mickiewicza 2"), False),
    (_stream(("Webinar: podatki rolników", "online"), "a"), _stream(("Webinar: emerytura nauczyciela", "Zoom"), "b"), False),
    (_stream(("Webinar", "online"), "a"), _stream(("Transmisja na żywo", "Facebook"), "b"), False),
    (_stream(LIVE, "miasto"), _stream(MEETING, "portal", town="Dębica"), False),
])
def test_one_stream_under_two_titles(a, b, one):
    for pair in ([a, b], [b, a]):
        assert len(deduplicate([snapshot.restore(snapshot.dump(e)) for e in pair], {})) == (1 if one else 2)
