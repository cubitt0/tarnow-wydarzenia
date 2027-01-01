"""Reported 1.1.2027: the flea market of 3.01 on the Burek was in the calendar twice, from the town's tourist office and
from the Town Hall's article the tourist office links as the event's page."""

from datetime import datetime

from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef

ARTICLE = "https://www.city.example/Aktualnosci/Miasto/Pierwszy-bazarek-w-2027-roku"


def tourist_office(links=()):
    own = SourceRef("office", "Office", "https://office.example/wydarzenie/bazarek-na-burku/")
    return Event(title="Bazarek na Burku", start=datetime(2027, 1, 3, 9, tzinfo=TZ), end=datetime(2027, 1, 3, 13, tzinfo=TZ),
                 location_name="Plac Targowy Burek", address="ul. Józefa Bema", town="Tarnów", lat=50.0105364, lon=20.9866614,
                 source=own, sources=[own, *(SourceRef("office", "Strona wydarzenia", u) for u in links)], priority=70)


def town_hall(title="Pierwszy bazarek w 2027 roku", hour=9, place="Plac targowy Burek i Plac Łazienny", url=ARTICLE):
    # No street number: pinned to the town's centre
    return Event(title=title, start=datetime(2027, 1, 3, hour, tzinfo=TZ), location_name=place, town="Tarnów", lat=50.0121,
                 lon=20.9858, source=SourceRef("city", "City", url), priority=60)


def test_the_linked_article_is_the_same_event():
    out = deduplicate([tourist_office([ARTICLE]), town_hall(place=None)], {})
    assert len(out) == 1 and out[0].title == "Bazarek na Burku"
    assert [r.url for r in out[0].all_sources()].count(ARTICLE) == 1  # one link, once


def test_one_of_the_two_squares_named_is_the_same_place():
    assert len(deduplicate([tourist_office(), town_hall()], {})) == 1
    assert len(deduplicate([tourist_office(), town_hall(place="Plac targowy Burek i pl. Łazienny")], {})) == 1


def test_other_events_of_the_linked_article_stay_apart():
    concert = town_hall("Koncert noworoczny", place=None)
    afternoon = town_hall("Bazarek książek", hour=15, place=None)
    assert len(deduplicate([tourist_office([ARTICLE]), concert, afternoon], {})) == 3


def test_a_shared_listing_proves_nothing():
    listing = "https://www.city.example/wydarzenia"
    assert len(deduplicate([tourist_office([listing]), town_hall(place=None, url=listing)], {})) == 2
