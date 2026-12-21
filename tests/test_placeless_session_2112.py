"""Reported 21.12.2026: Gmina Dębica's council session, announced with its venue (Pustków-Osiedle) and posted again as
a live stream naming no place (so pinned to Dębica's centre, 10 km off), stayed two events."""

from datetime import datetime

from tarnow_events.dedup import deduplicate
from tarnow_events.geo import KNOWN_TOWNS, norm_town
from tarnow_events.models import TZ, Event, SourceRef


def ev(title, url, h, town, lat, lon, place=None, sid="ug"):
    return Event(title=title, start=datetime(2026, 12, 21, h, tzinfo=TZ), town=town, location_name=place,
                 lat=lat, lon=lon, source=SourceRef(sid, sid, f"https://{sid}.example/{url}"), priority=50)


def centre(town):
    return KNOWN_TOWNS[norm_town(town)]


def announced():
    return ev("Nadzwyczajna Sesja Rady Gminy Dębica", "5459", 13, "Pustków-Osiedle", 50.1129332, 21.5092484,
              place="Centrum Kultury i Bibliotek Gminy Dębica w Pustkowie-Osiedlu")


def test_the_session_and_its_placeless_live_stream_post_are_one():
    stream = ev("XLVI Sesja Rady Gminy Dębica", "4845", 13, "Dębica", *centre("Dębica"))
    out = deduplicate([announced(), stream], {})
    assert len(out) == 1 and out[0].town == "Pustków-Osiedle"


def test_not_at_another_hour_from_another_source_or_with_a_place_of_its_own():
    later = ev("XLVI Sesja Rady Gminy Dębica", "4845", 15, "Dębica", *centre("Dębica"))
    assert len(deduplicate([announced(), later], {})) == 2
    other = ev("XLVI Sesja Rady Gminy Dębica", "x", 13, "Dębica", *centre("Dębica"), sid="other")
    assert len(deduplicate([announced(), other], {})) == 2
    placed = ev("XLVI Sesja Rady Gminy Dębica", "4845", 13, "Dębica", 50.0500, 21.4200, place="Urząd Gminy Dębica")
    assert len(deduplicate([announced(), placed], {})) == 2
