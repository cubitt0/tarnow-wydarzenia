"""Names of Tarnów places that sources give only as an address.

Facebook's place is often just the street ("Krakowska 5, 33-100 Tarnów, Poland"): clubs, restaurants and shops
pick the address, not a named place, when they make an event. The event search (fb-search) then has nothing
better to show, and the calendar says "Krakowska 5" where everyone says "Gold Angels". This table gives such an
address its name. Only a location that is nothing but the address is renamed ("Kino Marzenie, Staszica 4" keeps
its own name), only in Tarnów, and only for the exact house number: Wałowa 25 is MCA, 26 the club across the
street. Drawn venues (venues.py) match by address already and are not listed here.

A flat number ("Wałowa 1/5") can be part of the key for a building with several tenants; the key without one
("1") covers every flat.
"""

from __future__ import annotations

import re

from .models import Event
from .venues import norm

# (street, number) as venues.addresses() gives them: normalised, letter joined ("37d"), prefix and first names
# dropped ("Tadeusza Kościuszki 10" → ("kosciuszki", "10")).
ADDRESS_NAMES: dict[tuple[str, str], str] = {
    # Clubs and restaurants (their Facebook events name only the street).
    ("krakowska", "5"): "Gold Angels Night Club",  # "club" gives the box its club icon (places.py)
    ("krakowska", "8"): "Blue Velvet Club",
    ("staszica", "3"): "Alfa Club",
    ("walowa", "26"): "Maranto VIBE",
    ("walowa", "2"): "Restauracja Podcienia",
    ("batorego", "19"): "Restauracja Różana",
    ("kosciuszki", "10"): "Hotel Tarnovia",
    # Shops, studios, halls.
    ("walowa", "29"): "Gry i Karty",
    ("walowa", "1/5"): "Manas Centrum Jogi",
    ("walowa", "6"): "Pracownia Optyczna KIDS",
    ("urszulanska", "16"): "Enjoy English",
    ("huty", "37d"): "UNIT 37",
    ("krasinskiego", "45"): "Ludownia",
    ("krakowska", "49"): "Kościół Źródło",
    # The city library's buildings: its own site names only the street for some events.
    ("krakowska", "4"): "Miejska Biblioteka Publiczna – czytelnie",
    ("staszica", "6"): "Miejska Biblioteka Publiczna – wypożyczalnia",
    ("bajdy", "27"): "Miejska Biblioteka Publiczna – Filia nr 5",
    ("krzyska", "116"): "Miejska Biblioteka Publiczna – Filia nr 9",
    ("klikowska", "6"): "Miejska Biblioteka Publiczna – Filia nr 12",
    ("starodabrowska", "4"): "Miejska Biblioteka Publiczna – Filia nr 13",
    ("romanowicza", "38b"): "Miejska Biblioteka Publiczna – Filia nr 18",
}

# Words an address line carries besides the street: country, town, postcode (norm() makes "33-100" "33 100"),
# "ul.", the floor.
_NOISE = re.compile(r"\b(\d{2} \d{3}|poland|polska|tarnow|ul|ulica|al|aleja|os|osiedle|pl|plac|parter|pietro)\b")
# What is left of a bare address: up to three words before the street, the street, the number, a flat.
_BARE = re.compile(r"^((?:[a-z]+ ){0,3})([a-z]+) (\d{1,4}) ?([a-z])?(?: ?/ ?(\d{1,3}[a-z]?))?$")


def bare_address(text: str | None) -> tuple[str, str, str | None] | None:
    """(street, number, flat) when `text` is only an address ("ulica Wałowa 26, 33-100 Tarnów, Polska"), else
    None ("Galeria Sztuki Piekarska 2", "Kino Marzenie, Staszica 4")."""
    t = " ".join(_NOISE.sub(" ", norm(text)).replace(".", " ").split())
    m = _BARE.match(t)
    if not m or m.group(2) == "nr":  # "Filia nr 18", "Szkoła Podstawowa nr 1"
        return None
    # The words before the street are its patron's first names ("Tadeusza", "Józefa", in the genitive: -a) or
    # short ones ("ks. w.", "do" of "Do Huty"); anything else is a place's own name.
    if any(len(w) > 2 and not w.endswith("a") for w in m.group(1).split()):
        return None
    return m.group(2), m.group(3) + (m.group(4) or ""), m.group(5)


def address_name(text: str | None) -> str | None:
    """The name of the Tarnów place at a bare address, or None."""
    hit = bare_address(text)
    if not hit:
        return None
    street, number, flat = hit
    return (flat and ADDRESS_NAMES.get((street, f"{number}/{flat}"))) or ADDRESS_NAMES.get((street, number))


def name_address(ev: Event) -> bool:
    """Give a Tarnów event whose place is only an address its place's name; the address moves to `address`."""
    if norm(ev.town) not in ("", "tarnow"):
        return False
    loc = (ev.location_name or "").strip()
    if loc and not bare_address(loc):
        return False  # it has a name already
    line = loc or (ev.address or "").strip()
    name = address_name(line)
    if not name:
        return False
    ev.location_name = name
    ev.address = re.sub(r",\s*(Poland|Polska)$", "", (ev.address or line).strip())
    return True
