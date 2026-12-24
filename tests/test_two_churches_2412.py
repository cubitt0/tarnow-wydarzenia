"""own_place: the same service at the same hour in two churches is two events (24.12.2026)."""

from datetime import datetime, timedelta

from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef

HOMES = {"parafia-a", "parafia-b"}
A = dict(location_name="Kościół św. Anny", address="ul. Pierwsza 1", lat=50.0148, lon=20.9850)
B = dict(location_name="Kościół św. Jana", address="ul. Druga 2", lat=50.0127, lon=20.9880)  # 320 m away


def _ev(sid, title="Pasterka", start=datetime(2026, 12, 25, 0, 0, tzinfo=TZ), days=0, town="Tarnów", **place):
    return Event(title=title, start=start, end=start + timedelta(days=days) if days else None, town=town,
                 all_day=bool(days), source=SourceRef(sid, sid, f"https://{sid}.example/"), priority=50, **place)


def _merge(*events, homes=HOMES):
    return deduplicate(list(events), {}, homes=homes)


def test_two_churches_stay_apart():
    assert len(_merge(_ev("parafia-a", **A), _ev("parafia-b", **B))) == 2


def test_a_third_source_does_not_bridge_them():
    assert len(_merge(_ev("parafia-a", **A), _ev("radio"), _ev("parafia-b", **B))) == 2


def test_retreats_in_the_same_days_stay_apart():
    start = datetime(2027, 3, 14, tzinfo=TZ)
    out = _merge(_ev("parafia-a", "Rekolekcje wielkopostne", start, 3, **A),
                 _ev("parafia-b", "Rekolekcje wielkopostne", start, 3, **B))
    assert len(out) == 2


def test_a_day_of_one_churchs_retreat_does_not_join_the_others():
    start = datetime(2027, 3, 14, tzinfo=TZ)
    out = _merge(_ev("parafia-a", "Rekolekcje wielkopostne", start, 3, **A),
                 _ev("parafia-b", "Rekolekcje wielkopostne", start + timedelta(days=1, hours=18), **B))
    assert len(out) == 2


def test_one_building_is_one_event():
    assert len(_merge(_ev("parafia-a", "Koncert kolęd", **A), _ev("parafia-b", "Koncert kolęd", **A))) == 1


def test_another_sources_copy_still_joins():
    assert len(_merge(_ev("parafia-a", "Koncert kolęd", **A), _ev("miasto", "Koncert kolęd", **A))) == 1
