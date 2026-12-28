"""A source's default address belongs to its default place only."""

from types import SimpleNamespace

from tarnow_events.config import SourceConfig
from tarnow_events.sources.base import Source

LOC = {"name": "BWA Tarnów", "address": "ul. Słowackiego 1", "town": "Tarnów", "lat": 50.01, "lon": 20.98}


def src():
    return Source(SourceConfig(id="bwa", name="BWA", type="html_ai", url="https://bwa.tarnow.pl/", location=LOC),
                  SimpleNamespace())


def test_event_elsewhere_gets_no_default_address():
    e = src().make_event(title="Południk 21", start="2026-12-09", location_name="Dworzec PKP")
    assert e.address is None and e.lat is None and e.location_name == "Dworzec PKP"


def test_same_place_by_another_name_keeps_it():
    e = src().make_event(title="Wernisaż", start="2026-12-09", location_name="BWA / Pałacyk Strzelecki")
    assert e.address == "ul. Słowackiego 1" and e.lat == 50.01


def test_no_place_gets_the_default():
    e = src().make_event(title="Wernisaż", start="2026-12-09")
    assert e.location_name == "BWA Tarnów" and e.address == "ul. Słowackiego 1"
