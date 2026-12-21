"""The lead's review of the 21.12b work on the last build's snapshot: a feed's tracked links and the hour most
sources agree on."""

import json
import time
from datetime import datetime, timedelta

from tarnow_events import images
from tarnow_events.dedup import merge
from tarnow_events.models import TZ, Event, SourceRef


def test_a_page_read_under_its_tracked_address_still_gives_its_picture(tmp_path, monkeypatch):
    # The pipeline strips "?utm_source=rss…" from a feed's links; the pages were read and cached under the tracked
    # address, so two trips lost their posters until their pages were read again.
    tracked = "https://club.example/2026/10/trip/?utm_source=rss&utm_medium=rss&utm_campaign=trip"
    page = "https://club.example/2026/10/trip/"
    (tmp_path / "images.json").write_text(json.dumps({tracked: {
        "i": "https://club.example/uploads/trip.jpg", "t": time.time(), "k": [], "pv": 6, "h": [], "n": "Trip"}}))
    monkeypatch.setattr(images.http, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no network")))
    ev = Event(title="Trip", start=datetime(2027, 8, 27, tzinfo=TZ), all_day=True, tickets="x",
               source=SourceRef("club", "Club", page))
    images.enrich_images([ev], tmp_path, set())
    assert ev.image == "https://club.example/uploads/trip.jpg"
    assert page in json.loads((tmp_path / "images.json").read_text())


def _show(source: str, hour: int) -> Event:
    start = datetime(2027, 10, 16, hour, tzinfo=TZ)
    return Event(title="Musical", start=start, end=start + timedelta(hours=3), source=SourceRef(source, source,
                 f"https://{source}.example/musical"))


def test_the_hour_three_sources_agree_on_beats_a_venue_alone():
    # The venue's page says 18:00 (its time zone set wrong); three ticket shops say 19:00.
    ev = merge([_show("venue", 18), _show("shop-a", 19), _show("shop-b", 19), _show("shop-c", 19)])
    assert ev.start.hour == 19 and ev.end.hour == 22 and ev.source.source_id == "venue"


def test_one_other_source_does_not_move_the_first_ones_hour():
    assert merge([_show("venue", 18), _show("shop-a", 19)]).start.hour == 18
    assert merge([_show("venue", 18), _show("shop-a", 19), _show("shop-b", 19)]).start.hour == 18  # doors or start?
    assert merge([_show("venue", 18), _show("shop-a", 18), _show("shop-b", 19), _show("shop-c", 19)]).start.hour == 18


def test_two_courses_at_one_centre_on_one_day_share_only_the_word_course():
    # The training centre's car-painting course (no hour) joined its medical-registrar course (15:30) on "kurs" alone.
    from tarnow_events import dedup

    def course(title, hour=None, src="school"):
        start = datetime(2027, 1, 18, hour or 0, 30 if hour else 0, tzinfo=TZ)
        return Event(title=title, start=start, all_day=hour is None, address="ul. Kochanowskiego 32", town="Tarnów",
                     source=SourceRef(src, src, f"https://{src}.example/{title.replace(' ', '-')}"))
    assert not dedup.same_venue_day(course("Kurs lakiernika samochodowego"), course("Kurs rejestratorki medycznej", 15))
    assert dedup.same_venue_day(course("Kurs rejestratorki medycznej"), course("Rejestratorka medyczna", 8, "registry"))


def test_an_exhibition_of_a_month_is_on_all_month_not_left_out():
    from tarnow_events.sources.base import month_only, month_span
    gallery = {"title": 'RED GALLERY - odsłona grudniowa: Natalia Radysiuk - "Brzemię"', "start": "2026-12-01"}
    text = "Grudniowa odsłona RED GALLERY: prace Natalii Radysiuk."
    assert month_only(gallery["start"], text, gallery)  # no day in the text…
    assert month_span(gallery["start"], text, gallery) == ("2026-12-01", "2026-12-31")  # …but it is on all December
    # a workshop with a month alone stays out, and so does an exhibition with no month named
    assert month_span("2027-01-01", "Warsztaty szycia w styczniu", {"title": "Warsztaty szycia w MDK"}) is None
    assert month_span("2027-01-01", "w pierwszej połowie 2027", {"title": "Wystawa prac uczniów"}) is None
    # the end the text gives wins over the month's last day
    assert month_span("2027-02-01", "luty i marzec", {"title": "Wystawa zimowa", "end": "2027-03-15"}) == \
        ("2027-02-01", "2027-03-15")


def test_the_source_keeps_the_exhibition_and_leaves_the_workshop_out():
    from types import SimpleNamespace
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.base import Source

    src = Source(SourceConfig(id="gallery", name="Gallery", type="html_ai", url="https://gallery.example/"),
                 SimpleNamespace(cache_dir=None))
    show = {"title": "RED GALLERY - odsłona grudniowa", "start": "2026-12-01"}
    assert not src.month_left_out(show, "Grudniowa odsłona galerii.")
    assert (show["start"], show["end"]) == ("2026-12-01", "2026-12-31") and not src.skipped
    assert src.month_left_out({"title": "Warsztaty szycia", "start": "2027-01-01"}, "w styczniu")
    assert [s["reason"] for s in src.skipped] == ["month_only"]
