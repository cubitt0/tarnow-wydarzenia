"""An event whose own page gives coordinates far away: a Christmas-tree bonfire at the fire station of a Tarnow in Germany,
listed by a portal of ours (1.1.2027)."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from tarnow_events import images
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import stated_far

URL = "https://portal.example/wydarzenie/tannenbaumfeuer"
PAGE = """<html><head><title>{t}</title></head><body><h1>{t}</h1><article><p>9 stycznia (sobota), godz. 14:00<br>
Miejsce: {place} (współrzędne: {at})<br>Bilety/wstęp: brak informacji</p></article></body></html>"""
TITLE, GERMANY, NEAR = "Tannenbaumfeuer in Tarnow – ognisko choinek", (53.77826, 12.01621), (50.02, 20.99)


class Geo:
    def query(self, q):
        return NEAR if "Krakowska" in q else None


def read(tmp_path, monkeypatch, at, **place):
    html = PAGE.format(t=TITLE, place=place.get("location_name") or "Remiza", at=f"{at[0]}, {at[1]}")
    monkeypatch.setattr(images.http, "get", lambda url, **kw: SimpleNamespace(text=html, content=html.encode(), headers={"content-type": "text/html"}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    e = Event(title=TITLE, start=datetime(2027, 1, 9, 14, tzinfo=TZ), source=SourceRef("portal", "Portal", URL), town="Tarnów", lat=50.0121, lon=20.9858, **place)
    images.enrich_images([e], tmp_path, set(), radius_km=35)
    return e


@pytest.mark.parametrize("at, km", [(GERMANY, 600), ((50.66, 17.93), 200)])  # in Germany, in Poland
def test_the_page_s_far_coordinates_count_though_the_place_has_a_name(tmp_path, monkeypatch, at, km):
    e = read(tmp_path, monkeypatch, at, location_name="FFw Tarnow", address="FFw Tarnow")
    assert (e.lat, e.lon) == at and stated_far(e, Geo(), 35) > km


def test_a_place_of_ours_wins_over_wrong_coordinates(tmp_path, monkeypatch):
    for place in ({"location_name": "Klub", "address": "ul. Krakowska 5"}, {"location_name": "Filia nr 12"}):
        e = read(tmp_path, monkeypatch, GERMANY, **place)
        assert stated_far(e, Geo(), 35) is None and e.lat is None  # located again by its own place


def test_near_coordinates_leave_the_event_s_own_pin(tmp_path, monkeypatch):
    e = read(tmp_path, monkeypatch, NEAR, location_name="Remiza OSP")
    assert (e.lat, e.lon) == (50.0121, 20.9858) and stated_far(e, Geo(), 35) is None


def test_a_page_s_coordinates_when_no_place_was_known(tmp_path, monkeypatch):
    assert stated_far(read(tmp_path, monkeypatch, GERMANY), Geo(), 35) > 600
