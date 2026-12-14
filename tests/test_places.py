from datetime import datetime

from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.places import kind_of, place
from tarnow_events.venues import BY_KEY


def ev(name=None, address=None, town="Tarnów"):
    return Event(title="X", start=datetime(2026, 12, 5, 18, tzinfo=TZ), location_name=name, address=address, town=town,
                 source=SourceRef("s", "S", "https://s.pl/x"))


def test_kinds_of_place_from_name_and_address():
    cases = {
        "Kino za rogiem ZCK": "kino", "Muzeum Diecezjalne w Tarnowie": "muzeum", "Galeria Tarnovia": "inne",
        "Galeria „Kwintesencja”": "muzeum", "Kościół Najświętszego Serca Pana Jezusa": "kosciol",
        "Filia nr 5": "biblioteka", "Czytelnia Czasopism Bieżących MBP": "biblioteka",
        "Piwnica pod Gwiazdami": "rynek", "Piwnica „Przepraszam”": "rynek", "Teatr Loch Camelot": "teatr",
        "Dom Kultury Mors": "dom-kultury", "Hala MOSiR w Mielcu": "sport", "Szkoła Podstawowa nr 9 w Tarnowie": "szkola",
        "Maranto Vibe": "gastro", "Restauracja RZYM": "gastro", "Ogród Jednego Drzewa": "park", "Rynek w Gorlicach": "rynek",
        "Hotel Gold": "inne", "Pałac Młodzieży w Tarnowie": "inne",
        "Alfa Club Tarnów": "klub", "Gold Angels Night Club": "klub", "Blue Velvet Club": "klub", "Klub Seniora": "gastro",
        "Fitness Club Tarnów": "sport",
    }
    for name, kind in cases.items():
        assert kind_of(name, None) == kind, name
    assert kind_of("Krakowska 5, 33-100 Tarnów, Poland", None) == "inne"  # "Poland" is not a "polana"


def test_place_name_address_and_town_only():
    assert place(ev("Maranto Vibe", "ul. Wałowa 26")) == ("Maranto Vibe", "ul. Wałowa 26, Tarnów", "gastro")
    # The town is not repeated, and "Tarnów" is not taken for part of "Tarnowskiej".
    assert place(ev("Muzeum Ziemi Tarnowskiej", "Rynek 3, Tarnów")) == ("Muzeum Ziemi Tarnowskiej", "Rynek 3, Tarnów", "muzeum")
    assert place(ev("Muzeum Ziemi Tarnowskiej")) == ("Muzeum Ziemi Tarnowskiej", "Tarnów", "muzeum")
    assert place(ev()) == ("Tarnów", None, "miasto")
    assert place(ev("Tarnów")) == ("Tarnów", None, "miasto")
    assert place(ev(None, "ul. Krzyska 116")) == ("ul. Krzyska 116", "Tarnów", "inne")
    v = BY_KEY["dworzec"]
    assert place(ev("Galeria „Panorama”"), v) == (v.name, v.address, None)
