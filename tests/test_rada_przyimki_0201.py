"""Small slips of the model in the questions' pages are put right where the page is made."""
import pytest

from tarnow_events.rada.pytania import mended


@pytest.mark.parametrize("was, now", [
    ("Światła na skręcie z Spokojnej w Krzyską", "Światła na skręcie ze Spokojnej w Krzyską"),
    ("Remont z środków miasta i z Szkoły nr 5", "Remont ze środków miasta i ze Szkoły nr 5"),
    ("W wnioskach i w wrześniu", "We wnioskach i we wrześniu"),
    ("Dziury. Z środków miasta", "Dziury. Ze środków miasta"),
    ("nie zgoda na kolektor", "niezgoda na kolektor"),
])
def test_ze_and_we(was, now):
    assert mended(was) == now and mended(now) == now


@pytest.mark.parametrize("text", [
    "z szansą na remont", "z siatką przy Szkole", "z SP nr 10", "z ZDiK", "z szacunkiem i z szybą", "w wypadku", "w firmie", "w WORD", "z rzeką i z czasem", "z żużlem", "z ul. Spokojnej", "od A do Z stoi",
])
def test_what_is_right_stays(text):
    assert mended(text) == text
