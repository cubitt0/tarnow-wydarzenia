"""31.12.2026: Indie Curry House's New Year's Eve stood twice, and its post gave the Krosno restaurant's phone number."""
import copy
from datetime import datetime

import pytest

from tarnow_events import archive
from tarnow_events.dedup import deduplicate
from tarnow_events.describe import _own_branch, with_contacts
from tarnow_events.models import TZ, Event, SourceRef

INDIE = dict(location_name="Indie Curry House", address="Nowy Świat 3")
POST = """Nie masz pomysłu na sylwestra? Przyjdź do Indie Curry House!

📍 KROSNO, ul. Jagiellońska 1
Otwarte 12:00 - 02:00
Rezerwacje: 885 577 303

📍 TARNÓW, ul. Nowy Świat 3
Otwarte 11:00 - 24:00
Rezerwacje: 880 076 762

Liczba stolików jest ograniczona."""


def ev(title, hour=None, source="indie", url=None, **kw):
    kw = {**INDIE, "town": "Tarnów", "lat": 50.0115, "lon": 20.9828, **kw}
    return Event(title=title, start=datetime(2026, 12, 31, hour or 0, tzinfo=TZ), all_day=hour is None,
                 source=SourceRef(source, source, url or f"https://{source}.pl/{title}"), **kw)


@pytest.mark.parametrize("title", ["Sylwester w Indie Curry House Tarnów", "Sylwester w Tarnowie", "Sylwester 2026 w Indie Curry House"])
def test_the_places_own_name_in_a_title_is_no_other_party(title):
    reel, post = ev("Sylwester"), ev(title, 11, location_name="Indie Curry House Tarnów", address="ul. Nowy Świat 3")
    assert len(deduplicate([reel, post], {})) == 1
    assert len(deduplicate([post, reel], {})) == 1


def test_another_party_there_stays_apart():
    for other in (ev("Sylwester dla dzieci", 11), ev("Sylwester klubowy", 22), ev("Sylwester 40+", 20), ev("Kolacja degustacyjna", 18)):
        assert len(deduplicate([ev("Sylwester"), other], {})) == 2
    early, late = ev("Sylwester", 14), ev("Sylwester w Indie Curry House", 21)
    assert len(deduplicate([early, late], {})) == 2


def test_two_restaurants_in_one_house_stay_apart():
    a = ev("Sylwester w Indie Curry House", 20)
    for source in ("bombaj", "indie"):  # its own source, or one portal that lists both
        for title in ("Sylwester w Bombaju", "Sylwester Bombaj"):
            assert len(deduplicate([a, ev(title, source=source, location_name="Restauracja Bombaj")], {})) == 2


def test_the_other_restaurants_number_is_not_put_back():
    e = ev("Sylwester w Indie Curry House Tarnów", 11)
    answer = "Zarezerwuj miejsce pod numerem 880 076 762."
    assert with_contacts(answer, [("Indie", _own_branch(POST, e))]) == answer
    assert "885 577 303" in _own_branch(POST, ev("Sylwester", 12, town="Krosno", address="ul. Jagiellońska 1"))


def test_an_address_to_sign_up_at_is_kept():
    text = "Nowy Świat 3, godz. 18:00\nWarsztaty\n\nBiuro, ul. Wałowa 10\nZapisy: 602 702 899"
    assert _own_branch(text, ev("Warsztaty", 18)) == text


def test_the_joined_partys_old_address_redirects():
    reel, post = ev("Sylwester", url="https://indie.pl/reel"), ev("Sylwester w Indie Curry House Tarnów", 11, url="https://indie.pl/post")
    now = datetime(2026, 12, 31, 9, tzinfo=TZ)
    reel.uid, post.uid = "a", "b"
    kept: dict = {}
    archive.update(kept, [reel, post], {"a": "2026-12-31/sylwester", "b": "2026-12-31/sylwester-w-indie"}, now)
    one, = deduplicate([ev("Sylwester", url="https://indie.pl/reel"), ev("Sylwester w Indie Curry House Tarnów", 11, url="https://indie.pl/post")], {})
    for uid, path, old in (("a", "2026-12-31/sylwester", "2026-12-31/sylwester-w-indie"), ("b", "2026-12-31/sylwester-w-indie", "2026-12-31/sylwester")):
        after, one.uid = copy.deepcopy(kept), uid
        archive.update(after, [one], {uid: path}, now)
        assert list(after) == [uid] and after[uid]["old"] == [old]


@pytest.mark.parametrize("title, hour, redirects", [("Sylwester w Tarnowie", 11, True), ("Sylwester klubowy", 11, False), ("Sylwester", 18, False)])
def test_an_older_post_no_longer_read_does_not_keep_the_old_page(title, hour, redirects):
    now, kept = datetime(2026, 12, 31, 9, tzinfo=TZ), {}
    old = ev(title, hour, url="https://indie.pl/older-post")
    old.sources = [old.source, SourceRef("indie", "indie", "https://indie.pl/reel")]
    old.uid = "a"
    archive.update(kept, [old], {"a": "2026-12-31/old"}, now)
    today = ev("Sylwester w Indie Curry House Tarnów", 11, url="https://indie.pl/post")
    today.sources = [today.source, SourceRef("indie", "indie", "https://indie.pl/reel")]
    today.uid = "b"
    archive.update(kept, [today], {"b": "2026-12-31/new"}, now)
    assert ("a" not in kept) == redirects
    assert kept["b"]["old"] == (["2026-12-31/old"] if redirects else [])
