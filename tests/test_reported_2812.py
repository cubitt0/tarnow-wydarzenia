"""Reported 28.12.2026: a film in the children's filter, Szczucin's New Year's Eve twice, Stage24's club nights."""
import json
from datetime import datetime

import pytest

from tarnow_events.categorize import categorize
from tarnow_events.config import SourceConfig
from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources import stage24
from tarnow_events.tickets import infer_free
from tarnow_events.timeinfer import new_years_midnight

NIGHT = datetime(2026, 12, 31, 20, tzinfo=TZ)


def _film(title, source_cats=("kino",), in_main=False):
    e = Event(title=title, start=NIGHT, source=SourceRef("cinema", "C", "https://c.example/1"), in_main=in_main)
    e.categories = list(source_cats)
    categorize(e, "inne", from_source=True)
    return e.categories


@pytest.mark.parametrize("title", ["WARSZTAT ŚWIETEGO MIKOŁAJA - dubbing", "Modlitwa za umierających", "Bajka dla dzieci"])
def test_a_screening_is_only_kino_whatever_its_title(title):
    assert _film(title) == ["kino"]


def test_a_concert_on_the_screen_keeps_both_and_a_library_showing_is_for_children():
    assert set(_film("Metallica: koncert w kinie – retransmisja")) == {"kino", "koncerty"}
    assert "dzieci" in _film("Kino dla dzieci w bibliotece", in_main=True)


def _party(source, title, start=NIGHT, town="Szczucin", place=None, address=None, at=(50.309, 21.075)):
    return Event(title=title, start=start, town=town, location_name=place, address=address, lat=at[0], lon=at[1],
                 source=SourceRef(source, source, f"https://{source}.example/{len(title)}"))


SQUARE = dict(source="portal", title="Sylwester na Rynku w Szczucinie", place="Rynek w Szczucinie", address="Rynek")


@pytest.mark.parametrize("title", ["Sylwester", "Zaproszenie na Sylwestra", "Sylwester 2026 w Szczucinie"])
def test_a_towns_bare_new_years_eve_is_the_party_on_its_square(title):
    assert len(deduplicate([_party("town", title), _party(**SQUARE)], {})) == 1


@pytest.mark.parametrize("other", [
    dict(title="Sylwester", place="Remiza OSP"),                          # a place of its own
    dict(title="Sylwester z zespołem Fart"),                              # a name of its own
    dict(title="Sylwester", start=NIGHT.replace(hour=19)),                # another hour
    dict(title="Sylwester", town="Tarnów", at=(50.0121, 20.9858)),        # another town
])
def test_other_new_years_eves_stay_apart(other):
    assert len(deduplicate([_party("other", **other), _party(**SQUARE)], {})) == 2


def test_a_restaurant_on_the_square_is_not_the_towns_party():
    inn = _party("inn", "Sylwester w Karczmie", place="Karczma, Rynek 5", address="Rynek 5")
    assert len(deduplicate([_party("town", "Sylwester"), inn], {})) == 2


def test_the_towns_party_keeps_the_title_that_says_where():
    town = _party("town", "Sylwester")
    town.priority = 90
    [e] = deduplicate([town, _party(**SQUARE)], {})
    assert e.title == "Sylwester na Rynku w Szczucinie"


def test_a_run_and_a_clubs_party_share_only_the_holiday_and_the_town():
    at = dict(town="Gorlice", at=(49.655, 21.16))
    day = _party("runs", "XXXV Gorlicki Bieg Sylwestrowy", start=NIGHT.replace(hour=0), **at)
    day.all_day = True
    run = _party("portal", "Bieg Sylwestrowy", start=NIGHT.replace(hour=11), place="Rynek", **at)
    club = _party("shop", "🎆 SYLWESTER 2026/2027 – GORLICE 🥂", place="Paradise Club", address="Słoneczna 16", **at)
    out = deduplicate([day, run, club], {})
    assert sorted((e.start.hour, len(e.all_sources())) for e in out) == [(11, 2), (20, 1)]


@pytest.mark.parametrize("title, text, moved", [
    ("Pokaz fajerwerków", "Punktualnie o północy niebo rozświetli pokaz.", True),
    ("Pokaz fajerwerków", "Pokaz na zakończenie jarmarku.", False),
    ("Sylwester w klubie", "O północy szampan.", False),  # a list's 00:00 for "no hour"
])
def test_fireworks_at_midnight_are_the_new_years(title, text, moved):
    e = _party("town", title, start=NIGHT.replace(hour=0))
    e.description = text
    assert new_years_midnight(e) is moved
    assert e.start.astimezone(TZ).date().isoformat() == ("2027-01-01" if moved else "2026-12-31")


def _page(*items):
    return f'<script id="ng-state" type="application/json">{json.dumps({"q": {"b": {"items": items}}})}</script>'


def test_stage24_prices():
    def pool(price, status="AVAILABLE"):
        return {"ticketsType": "STANDARD", "price": price, "serviceFee": 5.2 if price else 0, "status": status}
    assert stage24.price_in(_page(pool(70))) == "75,20 zł"
    assert stage24.price_in(_page(pool(50, "SOLD_OUT"), pool(70))) == "75,20 zł"
    assert stage24.price_in(_page(pool(50, "SOLD_OUT"))) == "55,20 zł"
    assert stage24.price_in(_page(pool(0))) == "Wstęp wolny"
    assert stage24.price_in(_page()) is None


def test_stage24_reads_the_towns_it_lists(monkeypatch):
    item = {"name": "SYLWESTER", "dateStart": "2026-12-31T19:00:00.000Z", "dateEnd": "2027-01-01T03:00:00.000Z",
            "url": "sylwester-10869", "description": "<p>DJ&nbsp;Pele</p>", "test": False,
            "thumbnail": {"lg": {"url": "https://p.example/lg.webp"}},
            "location": {"name": "PARADISE CLUB GORLICE", "address": "SŁONECZNA", "number": "16",
                         "city": {"name": "GORLICE"}}}
    far = {**item, "url": "warszawa-1", "location": {"name": "Klub", "city": {"name": "WARSZAWA"}}}
    asked = []

    class Page:
        def __init__(self, text):
            self.text = text

    def get(url, **_):
        asked.append(url)
        if url == stage24.CITIES:
            return Page("".join(f"<loc>https://stage24.pl/miasta/{s}</loc>" for s in ("gorlice", "warszawa")))
        if url.endswith("/sylwester-10869"):
            return Page(_page({"ticketsType": "STANDARD", "price": 70, "serviceFee": 5.2, "status": "AVAILABLE"},
                              {"ticketsType": "STANDARD", "price": 80, "serviceFee": 5.2, "status": "AVAILABLE"}))
        return Page(_page(item, far))

    monkeypatch.setattr(stage24.http, "get", get)
    cfg = SourceConfig(id="stage24", name="Stage24", type="stage24", url="https://stage24.pl/", group="bilety")
    [e] = stage24.Stage24Source(cfg, None).fetch()
    assert asked == [stage24.CITIES, "https://stage24.pl/miasta/gorlice", "https://stage24.pl/wydarzenia/sylwester-10869"]
    assert e.price == "75,20–85,20 zł"
    infer_free(e, "Zgarnij jedną z 5 darmowych wejściówek")  # the club's giveaway
    assert e.price == "75,20–85,20 zł"
    assert e.start.astimezone(TZ) == NIGHT and e.end.astimezone(TZ).hour == 4
    assert (e.location_name, e.address, e.town) == ("Paradise Club Gorlice", "Słoneczna 16", "Gorlice")
    assert e.source.url == e.tickets == "https://stage24.pl/wydarzenia/sylwester-10869" and e.image == "https://p.example/lg.webp"
