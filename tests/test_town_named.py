"""rdn.pl's events have no place (it is on the poster): the town named in the title or text, in any form."""

import pytest

from tarnow_events.geo import town_named


@pytest.mark.parametrize("text, town", [
    ("Jarmark Bożonarodzeniowy – Rynek Brzeski", "Brzesko"),
    ("Jarmark Bożonarodzeniowy – Lisia Góra", "Lisia Góra"),
    ("kiermasz w Tarnowie przy ul. Wałowej 25", "Tarnów"),
    ("koncert w Nowym Sączu", "Nowy Sącz"),
    ("Już 20 grudnia w Nowohuckim Centrum Kultury w Krakowie", "Kraków"),  # far: dropped as too far
    ("ulica Tarnowska 5, Dębica", "Dębica"),
    ("Koncert Kolęd i Pastorałek – Puellae Orantes", None),  # nothing said: no guess
    ("Piwnica Przepraszam, ul. Krakowska 2", None),  # a street, not the city
    ("Festiwal krakowski", None),
    ("Kino Mikołajkowe radia RDN z Radą Osiedla Gumniska", "Tarnów"),
    ("Koncert w Mościcach", "Tarnów"),
])
def test_town_named(text, town):
    assert town_named(text) == town
