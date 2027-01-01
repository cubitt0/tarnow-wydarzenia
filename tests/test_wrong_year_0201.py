"""Last autumn's matches shown in the next August, a parish's notice dated a year too late, an event lost with a change of its
source's settings, an entry with a wrong day, a certificate without its intermediate (2.1.2027)."""
import ssl
import time
from datetime import date, datetime
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import http, offlist, snapshot
from tarnow_events.config import SourceConfig
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources import sport
from tarnow_events.sources.jsonld import JsonLdSource
from tarnow_events.sources.rss import right_year
from tarnow_events.sources.tribe import TribeSource


def _row(away, when, score="-"):
    return (f'<tr align="left"><td nowrap valign="top" width="180">Unia</td><td>{score}</td>'
            f'<td nowrap valign="top" width="180">{away}</td><td>{when}</td></tr>')


class _Day(date):
    now = date(2027, 1, 2)

    @classmethod
    def today(cls):
        return cls.now


@pytest.mark.parametrize("now", [date(2026, 8, 1), date(2026, 12, 31), date(2027, 1, 1), date(2027, 6, 30)])
def test_a_match_is_in_its_season_whatever_the_day_it_is_read(monkeypatch, now):
    page = ("<title>IV liga 2026/2027, grupa: małopolska</title><a>2025/2026</a>"
            + _row("A", "14 sierpnia, 19:00", "2-1") + _row("B", "14 listopada, 13:00") + _row("C", "13 marca, 15:00")
            + _row("D", "12 czerwca, 17:00"))
    monkeypatch.setattr(_Day, "now", now)
    monkeypatch.setattr(sport, "date", _Day)
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(content=page.encode("iso-8859-2")))
    cfg = SourceConfig("liga", "Liga", "90minut", "http://liga.example/1.html", options={"home_teams": {"Unia": "Tarnów"}})
    got = [e.start.date().isoformat() for e in sport.NinetyMinutSource(cfg, SimpleNamespace()).fetch()]
    assert got == ["2026-08-14", "2026-11-14", "2027-03-13", "2027-06-12"]


def _ts(*a):
    return datetime(*a, tzinfo=TZ).timestamp()


def test_a_notice_dated_a_year_too_late():
    head, came = "OGŁOSZENIA DUSZPASTERSKIE - 27. 12. 2027.", _ts(2026, 12, 26, 20)
    mass = {"start": "2027-12-31T16:00", "end": "2027-12-31T17:00"}
    got = right_year(mass, head, "Msza na zakończenie roku o godz. 16.00", came)
    assert (got["start"], got["end"]) == ("2026-12-31T16:00", "2026-12-31T17:00")
    assert right_year({"start": "2028-01-01T08:00"}, head, "", came)["start"] == "2027-01-01T08:00"
    for item, text, seen in (({"start": "2027-01-06T08:00"}, "", came),            # right already
                             (mass, "31.12.2027 o 16.00", came),                    # the text says that year
                             (mass, "", _ts(2027, 12, 26, 20)),                     # a notice of that year
                             (mass, "", None)):
        assert right_year(item, head, text, seen) is item


def test_an_event_off_the_list_stays_when_its_sources_settings_change(monkeypatch, tmp_path):
    site, title = "https://portal.example.org", "Kto tu rządzi"
    page = (f'<html><body><h1>{title}</h1><script type="application/ld+json">{{"@type": "Event", "name": "{title}", '
            f'"startDate": "2027-04-07T19:30:00+02:00", "url": "{site}/kto", "location": "Hala"}}</script></body></html>')
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=page))
    show = Event(title=title, start=datetime(2027, 4, 7, 19, 30, tzinfo=TZ), source=SourceRef("portal", "P", f"{site}/kto"),
                 description="stary opis")

    def keep(**options):
        src = JsonLdSource(SourceConfig("portal", "P", "jsonld", f"{site}/lista", options=options), SimpleNamespace(cache_dir=tmp_path))
        was = offlist.settings_key(SourceConfig("portal", "P", "jsonld", f"{site}/lista"))
        previous = {"portal": {"t": time.time(), "cfg": was, "events": [snapshot.dump(show)]}}
        return offlist.keep_announced([src], {"portal": {"ok": True, "events": 0}}, {"portal": []}, previous, tmp_path, date(2027, 1, 2))
    assert [e.description for e in keep()] == ["stary opis"]
    assert [(e.title, e.description) for e in keep(place_css=".miejsce")] == [(title, None)]  # read anew, by the new settings


def test_an_entry_left_out_by_its_address(monkeypatch):
    days = ["2027-01-30", "2027-02-07", "2027-05-01"]
    events = [{"title": "Dni Schuberta", "start_date": f"{d} 18:00:00", "url": f"https://it.example/dni/{d}/"} for d in days]
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(json=lambda: {"events": events}))

    def read(**options):
        cfg = SourceConfig("it", "IT", "tribe", "https://it.example", options=options)
        return [e.start.date().isoformat() for e in TribeSource(cfg, SimpleNamespace(days_back=30, days_ahead=365)).fetch()]
    assert read(skip_urls="dni/2027-05-01") == days[:2] and read() == days


def test_the_intermediate_certificates_are_trusted_and_connections_still_checked():
    ctx = http.trusted()
    names = {dict(x[0] for x in c["subject"]).get("commonName") for c in ctx.get_ca_certs()}
    assert "Sectigo Public Server Authentication CA DV R36" in names
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
