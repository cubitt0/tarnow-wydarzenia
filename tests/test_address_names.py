from datetime import datetime

import pytest

from tarnow_events.address_names import ADDRESS_NAMES, address_name, bare_address, name_address
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.venues import VENUES

T = datetime(2026, 12, 20, 22, 0, tzinfo=TZ)


def ev(loc, address=None, town="Tarnów"):
    return Event(title="X", start=T, source=SourceRef("fb-search", "Facebook", "https://facebook.com/events/1"),
                 location_name=loc, address=address, town=town)


# Facebook's places as the calendar had them (events.json, 14.12.2026).
@pytest.mark.parametrize("text,name", [
    ("Krakowska 5, 33-100 Tarnów, Poland", "Gold Angels Night Club"),
    ("Krakowska 8, 33-100 Tarnów, Poland", "Blue Velvet Club"),
    ("ul. Staszica 3, 33-100 Tarnów, Poland", "Alfa Club"),
    ("ulica Wałowa 26, 33-100 Tarnów, Polska", "Maranto VIBE"),
    ("Tarnów, ul. Wałowa 26", "Maranto VIBE"),
    ("Tadeusza Kościuszki 10, 33-100 Tarnów, Poland", "Hotel Tarnovia"),  # first name dropped
    ("Do Huty 37D, Tarnów", "UNIT 37"),
    ("Ul.Wałowa 1/5, 33-100 Tarnów, Poland", "Manas Centrum Jogi"),       # the flat's own key
    ("Urszulańska 16/4, 33-100 Tarnów, Poland", "Enjoy English"),         # any flat of the house
    ("ul. Ks. W. Bajdy 27", "Miejska Biblioteka Publiczna – Filia nr 5"),
    ("ul. Krakowska 4, parter", "Miejska Biblioteka Publiczna – czytelnie"),
])
def test_known_addresses(text, name):
    assert address_name(text) == name


@pytest.mark.parametrize("text", [
    "Krakowska 6, 33-100 Tarnów",       # the house next door
    "Wałowa 1, Tarnów",                 # another flat of Wałowa 1
    "Wałowa 25",                        # MCA, across the street from Maranto
    "ulica Krakowska, 33-100 Tarnów",   # no number
])
def test_other_addresses(text):
    assert address_name(text) is None


@pytest.mark.parametrize("text", [
    "Galeria Sztuki Piekarska 2", "Kino Marzenie, Staszica 4", "Pub Krakowska 5", "Gold Angels",
    "Filia nr 18", "Szkoła Podstawowa nr 1",
])
def test_names_are_not_addresses(text):
    assert bare_address(text) is None


def test_event_named_address_kept():
    e = ev("Krakowska 5, 33-100 Tarnów, Poland")
    assert name_address(e)
    assert (e.location_name, e.address) == ("Gold Angels Night Club", "Krakowska 5, 33-100 Tarnów")


def test_source_address_field_kept():
    e = ev("ul. Ks. W. Bajdy 27", address="ul. Ks. Wojciecha Bajdy 27")
    assert name_address(e)
    assert (e.location_name, e.address) == ("Miejska Biblioteka Publiczna – Filia nr 5", "ul. Ks. Wojciecha Bajdy 27")


def test_address_only_in_address_field():
    e = ev(None, address="ulica Wałowa 26, 33-100 Tarnów, Polska")
    assert name_address(e) and e.location_name == "Maranto VIBE"


def test_named_place_and_other_towns_untouched():
    named = ev("Pub u Szwejka", address="Krakowska 5, 33-100 Tarnów")
    elsewhere = ev("Krakowska 5", town="Dębica")
    assert not name_address(named) and named.location_name == "Pub u Szwejka"
    assert not name_address(elsewhere) and elsewhere.location_name == "Krakowska 5"


def test_drawn_venues_not_listed():
    """A drawn venue's address is matched by venues.py and shows its drawing: no second name for it here."""
    drawn = {s for v in VENUES for s in v.streets}
    assert not {(street, number.split("/")[0]) for street, number in ADDRESS_NAMES} & drawn
