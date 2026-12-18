"""Reported 18.12.2026: one town's Christmas fair from two sources, 9:00 at the culture centre and 10:30-17:30 on
the square 150 m away, stayed two events."""

from datetime import datetime

from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef


def ev(title, sid, h, m, place, lat, lon, town="Żabno", end=None):
    return Event(title=title, start=datetime(2026, 12, 20, h, m, tzinfo=TZ), end=end, town=town, location_name=place,
                 lat=lat, lon=lon, source=SourceRef(sid, sid, f"https://{sid}.example/{h}{m}"), priority=50)


def test_one_town_s_fair_from_two_sources_is_one():
    ck = ev("Jarmark Bożonarodzeniowy w Żabnie", "ck", 9, 0, "Gminne Centrum Kultury w Żabnie", 50.1342, 20.8862)
    fb = ev("III Żabnieński Jarmark Bożonarodzeniowy", "fb", 10, 30, "Rynek w Żabnie", 50.1328974, 20.8858778,
            end=datetime(2026, 12, 20, 17, 30, tzinfo=TZ))
    out = deduplicate([ck, fb], {})
    assert len(out) == 1 and {r.source_id for r in out[0].all_sources()} == {"ck", "fb"}


def test_two_fairs_stay_two():
    rynek = ev("Kiermasz świąteczny", "a", 10, 0, "Rynek", 50.0124, 20.9884, town="Tarnów")
    school = ev("Kiermasz świąteczny", "b", 12, 0, "Szkoła Podstawowa nr 20", 50.0300, 21.0050, town="Tarnów")  # 2 km
    later = ev("Kiermasz świąteczny", "c", 16, 0, "Rynek", 50.0124, 20.9884, town="Tarnów")  # 6 hours on
    other = ev("Jarmark staroci", "d", 10, 30, "Rynek", 50.0125, 20.9885, town="Tarnów")
    assert len(deduplicate([rynek, school, later, other], {})) == 4
