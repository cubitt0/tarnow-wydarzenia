"""A place's name in its basic form, not as a sentence had it ("przy plebanii", 27.12.2026)."""
import pytest

from tarnow_events.places import base_form


@pytest.mark.parametrize("given,shown", [
    ("Plebanii", "Plebania"), ("plebanii", "Plebania"), ("Domu Kultury w Żabnie", "Dom Kultury w Żabnie"),
    ("Kościele pw. św. Jana", "Kościół pw. św. Jana"), ("Rynku, Tuchów", "Rynek, Tuchów"),
    ("Sali gimnastycznej", "Sali gimnastycznej"),  # half a correction would be worse
    ("Plebania", "Plebania"), ("Dom Kultury", "Dom Kultury"), ("Galeria Miejska", "Galeria Miejska"), ("", ""), (None, None)])
def test_base_form(given, shown):
    assert base_form(given) == shown
