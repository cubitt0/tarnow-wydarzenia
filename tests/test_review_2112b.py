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
