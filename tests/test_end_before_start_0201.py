"""A concert at 18:00 stood as over from the morning: its end was 00:00 of its own day (2.01.2027)."""

from datetime import datetime
from types import SimpleNamespace

from tarnow_events import snapshot
from tarnow_events.config import SourceConfig
from tarnow_events.dedup import merge
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.base import Source


def at(day, hour=0, minute=0, month=1, year=2027):
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


def ev(source, start, *, end=None, all_day=False, priority=50):
    return Event(title="Koncert Noworoczny 2027", start=start, end=end, all_day=all_day, priority=priority,
                 town="Nowy Sącz", source=SourceRef(source, source, f"https://{source}.pl/koncert"))


def joined(timed, *others):
    return merge([timed, *others])


def test_an_all_day_copy_of_the_same_day_gives_no_end():
    e = joined(ev("shop", at(2, 18), priority=60), ev("portal", at(2), end=at(2), all_day=True))
    assert (e.start, e.end, e.all_day) == (at(2, 18), None, False)


def test_an_all_day_copy_of_several_days_ends_after_its_last_day():
    e = joined(ev("shop", at(9, 15), priority=60), ev("portal", at(9), end=at(11), all_day=True))
    assert (e.start, e.end) == (at(9, 15), at(12))
    assert e.last_day == at(11).date()


def test_one_night_told_as_two_days_gives_no_end():
    e = joined(ev("shop", at(31, 22, month=12, year=2026), priority=60),
               ev("portal", at(31, month=12, year=2026), end=at(1), all_day=True))
    assert e.end is None


def test_a_timed_copy_still_gives_its_end():
    e = joined(ev("shop", at(2, 18), priority=60), ev("portal", at(2), end=at(2), all_day=True),
               ev("hall", at(2, 18), end=at(2, 20, 30), priority=40))
    assert e.end == at(2, 20, 30)


def test_a_saved_event_loses_an_end_before_its_start():
    assert snapshot.restore(snapshot.dump(ev("shop", at(2, 18), end=at(2)))).end is None
    assert snapshot.restore(snapshot.dump(ev("shop", at(2, 18), end=at(2, 20)))).end == at(2, 20)
    assert snapshot.restore(snapshot.dump(ev("shop", at(2), end=at(2), all_day=True))).end == at(2)


def test_an_end_equal_to_the_start_is_no_end():
    src = Source(SourceConfig(id="x", name="x", type="tribe", url="https://x.example/"), SimpleNamespace())
    assert src.make_event(title="Kurs", start="2027-01-12T15:00", end="2027-01-12T15:00").end is None
    assert src.make_event(title="Targi", start="2027-01-12", end="2027-01-12").end == at(12)
