"""Facebook's event search ("Tarnów"), as the home tablet saves it: signed in, scrolled, rendered cards."""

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
    assert src.venue_kind(events[0]) == (None, False)


def test_only_plain_dashes_on_the_site():
    from tarnow_events.models import Event, SourceRef
    from tarnow_events.pipeline import plain_dashes

    ref = SourceRef("fb-x", "Facebook – Maranto VIBE", "https://www.facebook.com/events/1/")
    ev = Event(title="Koncert — TSA", start=None, source=ref, location_name="Hala 1–2")
    cfg = SourceConfig(id="um", name="UM Tarnów – Aktualności", type="rss", url="https://x", town="Tarnów")
    plain_dashes([ev], [cfg])
    assert (ev.title, ev.location_name, ref.source_name, cfg.name) == (
        "Koncert - TSA", "Hala 1-2", "Facebook - Maranto VIBE", "UM Tarnów - Aktualności")


def test_poster_from_the_tablet_signed_in_when_signed_out_has_none(tmp_path, monkeypatch):
    from tarnow_events.sources import facebook
    cfg = SourceConfig(id="fb-search", name="Facebook - wyszukiwarka", type="facebook_search",
                       url="https://www.facebook.com/search/events?q=Tarn%C3%B3w", town="Tarnów")
    src = FacebookSearchSource(cfg, SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=PAGE))
    monkeypatch.setattr(src, "_read", lambda eid: data("Koncert w Maranto", 50.0125, 20.9860) if eid == "1111111111" else None)
    copy = {**data("Koncert w Maranto", 50.0125, 20.9860), "image": "https://scontent.xx.fbcdn.net/v/plakat.jpg"}
    asked = []
    monkeypatch.setattr(src, "_read_signed_in", lambda eid: asked.append(eid) or facebook._ASKED)
    assert [e.image for e in src.fetch()] == [None] and asked == ["1111111111"]  # asked; the event shows meanwhile
    monkeypatch.setattr(src, "_read_signed_in", lambda eid: copy)
    assert [e.image for e in src.fetch()] == [copy["image"]]
    monkeypatch.setattr(src, "_read_signed_in", lambda eid: asked.append(eid))
    assert [e.image for e in src.fetch()] == [copy["image"]] and asked == ["1111111111"]  # kept: not asked again
