"""Facebook's event search ("Tarnów"), as the proxy saves it: scrolled, rendered cards."""

from types import SimpleNamespace

import httpx

from tarnow_events import http
from tarnow_events.config import SourceConfig
from tarnow_events.sources.facebook import FacebookSearchSource, parse_search_cards


def card(eid, *lines):
    text = "".join(f"<span>{ln}</span>" for ln in lines)
    return f'<div role="article" class="x"><a href="https://www.facebook.com/events/{eid}/">{text}</a></div>'


PAGE = ("<html>" + card("1111111111", "FRI, DEC 18 AT 7 PM", "Koncert w Maranto", "Wałowa 26, Tarnów")
        + card("1111111111", "again") + card("2222222222", "TUE, MAR 9", "Seminarium", "Online event · 175 people")
        + card("3333333333", "SAT, DEC 12", "Koncert Awaria", "Klub Awaria in Kraków, Poland")
        + card("4444444444", "SAT, DEC 12", "Szkolenie logopedyczne", "Parkowa 25, Tarnów")
        + card("5555555555", "SUN, DEC 20", "Wydarzenie bez miejsca", "Tarnów") + "</html>")


def data(title, lat, lon, host="Maranto VIBE"):
    return {"title": title, "start": 1797013800, "end": None, "description": None, "place": "Maranto VIBE",
            "address": "Wałowa 26", "town": "Tarnów", "lat": lat, "lon": lon, "online": False, "image": None,
            "cancelled": False, "hosts": [{"id": "1", "name": host, "url": None}], "tickets": None}


def test_cards_once_each_with_their_text():
    cards = parse_search_cards(PAGE)
    assert [c["id"] for c in cards] == ["1111111111", "2222222222", "3333333333", "4444444444", "5555555555"]
    assert cards[0]["lines"] == ["FRI, DEC 18 AT 7 PM", "Koncert w Maranto", "Wałowa 26, Tarnów"]


def test_kept_only_within_the_radius_with_a_map_point(tmp_path, monkeypatch):
    cfg = SourceConfig(id="fb-search", name="Facebook - wyszukiwarka", type="facebook_search",
                       url="https://www.facebook.com/search/events?q=Tarn%C3%B3w", town="Tarnów",
                       options={"skip_hosts": ["NPKU MILAlogo"], "skip_titles": r"\bszkoleni"})
    src = FacebookSearchSource(cfg, SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=PAGE))
    pages = {"1111111111": data("Koncert w Maranto", 50.0125, 20.9860),
             "3333333333": data("Koncert Awaria", 50.0647, 19.9450),  # Kraków: 74 km
             "4444444444": data("Szkolenie logopedyczne", 50.01, 20.98, host="NPKU MILAlogo"),
             "5555555555": data("Wydarzenie bez miejsca", None, None)}
    reads = []
    monkeypatch.setattr(src, "_read", lambda eid: reads.append(eid) or pages.get(eid))
    events = list(src.fetch())
    assert [e.title for e in events] == ["Koncert w Maranto"]
    assert "2222222222" not in reads  # online: its page is not even read
    assert src.venue_kind(events[0]) == (None, False, False)


def test_only_plain_dashes_on_the_site():
    from tarnow_events.models import Event, SourceRef
    from tarnow_events.pipeline import plain_dashes

    ref = SourceRef("fb-x", "Facebook – Maranto VIBE", "https://www.facebook.com/events/1/")
    ev = Event(title="Koncert — TSA", start=None, source=ref, location_name="Hala 1–2")
    cfg = SourceConfig(id="um", name="UM Tarnów – Aktualności", type="rss", url="https://x", town="Tarnów")
    plain_dashes([ev], [cfg])
    assert (ev.title, ev.location_name, ref.source_name, cfg.name) == (
        "Koncert - TSA", "Hala 1-2", "Facebook - Maranto VIBE", "UM Tarnów - Aktualności")


def test_poster_from_the_proxy_when_the_direct_read_has_none(tmp_path, monkeypatch):
    from tarnow_events.sources import facebook
    cfg = SourceConfig(id="fb-search", name="Facebook - wyszukiwarka", type="facebook_search",
                       url="https://www.facebook.com/search/events?q=Tarn%C3%B3w", town="Tarnów")
    src = FacebookSearchSource(cfg, SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=PAGE))
    monkeypatch.setattr(src, "_read", lambda eid: data("Koncert w Maranto", 50.0125, 20.9860) if eid == "1111111111" else None)
    copy = {**data("Koncert w Maranto", 50.0125, 20.9860), "image": "https://scontent.xx.fbcdn.net/v/plakat.jpg"}
    asked = []
    monkeypatch.setattr(src, "_read_from_proxy", lambda eid: asked.append(eid) or facebook._ASKED)
    assert [e.image for e in src.fetch()] == [None] and asked == ["1111111111"]  # asked; the event shows meanwhile
    monkeypatch.setattr(src, "_read_from_proxy", lambda eid: copy)
    assert [e.image for e in src.fetch()] == [copy["image"]]
    monkeypatch.setattr(src, "_read_from_proxy", lambda eid: asked.append(eid))
    assert [e.image for e in src.fetch()] == [copy["image"]] and asked == ["1111111111"]  # kept: not asked again


def test_a_copy_from_before_page_pictures_is_read_again_once(tmp_path, monkeypatch):
    import json
    import time
    cfg = SourceConfig(id="fb-search", name="Facebook - wyszukiwarka", type="facebook_search",
                       url="https://www.facebook.com/search/events?q=Tarn%C3%B3w", town="Tarnów")
    src = FacebookSearchSource(cfg, SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))
    src._streak = 0  # set by fetch()
    poster = "https://scontent.xx.fbcdn.net/v/plakat.jpg"
    old = {**data("Koncert w Maranto", 50.0125, 20.9860), "image": poster}  # read on 11.12: no page_owned
    (tmp_path / "facebook_pages.json").write_text(json.dumps({"1111111111": {"t": time.time(), "data": old}}))
    reads = []
    monkeypatch.setattr(src, "_read", lambda eid: reads.append(eid) or None)
    assert src._details("1111111111") == old and reads == ["1111111111"]  # unreadable: the old copy stays
    fresh = {**data("Koncert w Maranto", 50.0125, 20.9860), "page_owned": True}  # read directly: no poster
    monkeypatch.setattr(src, "_read", lambda eid: reads.append(eid) or dict(fresh))
    got = src._details("1111111111")
    assert got["page_owned"] and got["image"] == poster  # the proxy's poster kept
    assert src._details("1111111111") == got and reads == ["1111111111"] * 2  # not read a third time


def test_the_last_card_never_reads_the_pages_scripts():
    # 25.12.2026: the last card ran on into the page's script data, which said "online event", and a concert was dropped
    code = '<script type="application/json">{"require":[["x",{"label":"Online event"}]]}</script>'
    page = ("<html>" + card("6666666666", "Pt, 12 mar 2027 o 19:00", "Staff & Amanty", "6 osób weźmie udział")
            + code + "<style>.a{b:c}</style>" + '<script>var s = "Wydarzenie online";' + "</html>")
    (only,) = parse_search_cards(page)
    assert only["lines"] == ["Pt, 12 mar 2027 o 19:00", "Staff & Amanty", "6 osób weźmie udział"]
