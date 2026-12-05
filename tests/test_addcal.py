from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import icalendar

from tarnow_events.addcal import google_url, outlook_url
from tarnow_events.ical_out import event_ics
from tarnow_events.models import TZ, Event, SourceRef

PAGE = "https://tarnow-wydarzenia.pl/wydarzenie/2026-12-12/koncert/"
SRC = SourceRef("teatr", "Teatr", "https://teatr.pl/e/1")


def ev(**kw):
    base = dict(title="Koncert & Co", start=datetime(2026, 12, 12, 19, 0, tzinfo=TZ), source=SRC, sources=[SRC],
                location_name="Teatr im. Solskiego", town="Tarnów", uid="k@t", description="Opis koncertu.")
    return Event(**{**base, **kw})


def q(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def test_google_timed_event_in_utc_with_default_two_hours():
    g = q(google_url(ev(), PAGE))
    assert g["action"] == "TEMPLATE"
    assert g["text"] == "Koncert & Co"
    assert g["dates"] == "20261212T180000Z/20261212T200000Z"  # 19:00 CET, no end → +2 h
    assert g["details"].endswith("Więcej: " + PAGE)
    assert "Teatr im. Solskiego" in g["location"]


def test_google_all_day_ends_the_day_after():
    e = ev(start=datetime(2026, 12, 12, tzinfo=TZ), end=datetime(2026, 12, 14, tzinfo=TZ), all_day=True)
    assert q(google_url(e, PAGE))["dates"] == "20261212/20261215"


def test_outlook_utc_times_and_host():
    e = ev(end=datetime(2026, 12, 12, 21, 30, tzinfo=TZ))
    url = outlook_url(e, PAGE, "outlook.office.com")
    assert url.startswith("https://outlook.office.com/calendar/0/action/compose?")
    o = q(url)
    assert o["startdt"] == "2026-12-12T18:00:00Z" and o["enddt"] == "2026-12-12T20:30:00Z"
    assert o["allday"] == "false" and o["subject"] == "Koncert & Co"


def test_long_description_is_shortened():
    g = q(google_url(ev(description="słowo " * 500), PAGE))
    assert len(g["details"]) < 800 and "…" in g["details"]


def test_event_ics_is_one_event_not_a_calendar():
    cal = icalendar.Calendar.from_ical(event_ics(ev(), PAGE))
    assert "X-WR-CALNAME" not in cal and "REFRESH-INTERVAL" not in cal
    (v,) = cal.walk("VEVENT")
    assert str(v["summary"]) == "Koncert & Co"
    assert str(v["url"]) == PAGE
