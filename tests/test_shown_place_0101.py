"""A concert in Tarnów published in Wierzchosławice as well: the portal's data names a wrong venue (1.1.2027)."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from tarnow_events import archive, http
from tarnow_events.config import SourceConfig
from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.jsonld import JsonLdSource
from tarnow_events.venues import assign_venues

URL = "https://portal.example/wydarzenie/1-koledy"
WRONG = {"@type": "Place", "name": "Gminne Centrum Kultury",
         "address": {"@type": "PostalAddress", "streetAddress": "Wierzchosławice 39a", "addressLocality": "Wierzchosławice"},
         "geo": {"latitude": 50.014004, "longitude": 20.863071}}
TITLE = "Wojtek Cugowski – kolędy w kameralnych aranżacjach"


def _read(monkeypatch, shown, location=WRONG, **options):
    node = {"@context": "https://schema.org", "@type": "Event", "name": TITLE, "url": URL,
            "startDate": "2027-01-02T19:30:00+01:00", "location": location}
    page = (f'<html><body><h1>{TITLE}</h1><p class="place"><i></i><span>{shown}</span></p>'
            f'<script type="application/ld+json">{json.dumps(node)}</script></body></html>')
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=page))
    cfg = SourceConfig(id="portal", name="Portal", type="jsonld", url=URL, town="Tarnów",
                       options={"place_css": ".place span", **options})
    return next(iter(JsonLdSource(cfg, SimpleNamespace()).fetch()))


def _place(ev):
    return ev.location_name, ev.address, ev.town, ev.lat


def test_the_place_the_page_shows_wins_over_another_in_its_data(monkeypatch):
    assert _place(_read(monkeypatch, "Tarnowskie Centrum Kultury, Rynek 5")) == (
        "Tarnowskie Centrum Kultury", "Rynek 5", "Tarnów", None)
    assert _place(_read(monkeypatch, "Dom Kultury, ul. Jagiełły 16, Żabno"))[2] == "Żabno"


def test_the_same_place_keeps_its_street_and_point(monkeypatch):
    kept = ("Gminne Centrum Kultury", "Wierzchosławice 39a", "Wierzchosławice", 50.014004)
    for shown in ("Gminne Centrum Kultury, Wierzchosławice, Wierzchosławice 39a", "gminne centrum kultury", "...", ""):
        assert _place(_read(monkeypatch, shown)) == kept
    assert _place(_read(monkeypatch, "Tarnowskie Centrum Kultury", place_css=None)) == kept


def test_the_concert_is_one_event_and_its_wrong_page_leads_to_it(monkeypatch):
    at = datetime(2027, 1, 2, 19, 30, tzinfo=TZ)
    wrong = _read(monkeypatch, "", WRONG)
    right = _read(monkeypatch, "Tarnowskie Centrum Kultury, Rynek 5")
    tck = Event(title='Koncert: Wojtek Cugowski "Świątecznie"', start=at, end=at + timedelta(minutes=90),
                source=SourceRef("tck", "TCK", "https://tck.example/497"), location_name="Piwnice TCK", address="Rynek 5",
                town="Tarnów", lat=50.01215, lon=20.98768, priority=100)
    assign_venues([tck, right])
    merged = deduplicate([tck, right], {})
    assert len(merged) == 1 and merged[0].venue == "galeria-tck"
    now = datetime(2027, 1, 1, 21, tzinfo=timezone.utc)
    known: dict = {}
    archive.update(known, [wrong], {wrong.uid: "wydarzenie/2027-01-02/koledy/"}, now)
    archive.update(known, merged, {merged[0].uid: "wydarzenie/2027-01-02/koncert/"}, now)
    assert known[merged[0].uid]["old"] == ["wydarzenie/2027-01-02/koledy/"] and len(known) == 1
