"""Reported 21.12.2026: GCK Gorlice's "Wiedeńskie polki i operetkowe szlagiery" and halogorlice's "Wiedeńskie polki i
operowe szlagiery w Gorlicach", 22.12 at 17:00, stayed two events: the titles scored 84 of 85, and halogorlice gave
the hall with its address as one name and was pinned to the town's centre, so the hall was never seen as one."""

from datetime import datetime

from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef

T = datetime(2026, 12, 22, 17, tzinfo=TZ)


def ev(title, sid, place, lat, lon, address=None, town="Gorlice", start=T):
    return Event(title=title, start=start, town=town, location_name=place, address=address, lat=lat, lon=lon,
                 source=SourceRef(sid, sid, f"https://{sid}.example/{title[:5]}"), priority=50)


def test_the_hall_named_before_its_address_is_the_same_hall():
    gck = ev("Wiedeńskie polki i operetkowe szlagiery", "gck", "Gorlickie Centrum Kultury", 49.6687947, 21.1714517,
             address="ul. Józefa Michalusa")
    halo = ev("Wiedeńskie polki i operowe szlagiery w Gorlicach", "halo",
              "Gorlickie Centrum Kultury, ul. Józefa Michalusa 4, Gorlice", 49.655, 21.16)  # Gorlice's centre
    out = deduplicate([gck, halo], {})
    assert len(out) == 1 and {r.source_id for r in out[0].all_sources()} == {"gck", "halo"}


def test_a_short_name_before_a_comma_proves_no_hall():
    a = ev("Koncert kolęd", "a", "Rynek", 49.655, 21.16)
    b = ev("Jarmark staroci", "b", "Rynek, Gorlice", 49.655, 21.16)
    hall = ev("Spektakl dla dzieci", "c", "Gorlickie Centrum Kultury", 49.655, 21.16)
    other = ev("Wieczór poezji", "d", "Gorlickie Centrum Kultury, sala kameralna", 49.655, 21.16)
    assert len(deduplicate([a, b, hall, other], {})) == 4  # same hall and minute, but nothing in common in the titles
