"""31.12.2026: two restaurants' New Year's Eves were in the town's on the Rynek; two exhibitions, two contests and three
churches' carols were one event each."""
from datetime import datetime

from tarnow_events.dedup import deduplicate, two_places
from tarnow_events.models import TZ, Event, SourceRef

RYNEK = dict(location_name="Rynek w Tarnowie", address="Rynek", venue="rynek", lat=50.01246, lon=20.98836)


def ev(source, title, start, end=None, **kw):
    kw = {"town": "Tarnów", "lat": 50.0125, "lon": 20.9880, **kw}
    all_day = kw.pop("all_day", False)
    return Event(title=title, start=datetime(*start, tzinfo=TZ), end=datetime(*end, tzinfo=TZ) if end else None, all_day=all_day,
                 source=SourceRef(source, source, kw.pop("url", f"https://{source}.pl/{abs(hash(title))}")), **kw)


def groups(events):
    return sorted(sorted(r.source_id for r in e.all_sources()) for e in deduplicate(events, {}))


def eve():
    return [
        ev("kt24", "Sylwester 2026 w Tarnowie", (2026, 12, 31, 22), **RYNEK),
        ev("tck", "Sylwester na tarnowskim Rynku", (2026, 12, 31, 22), description="De Mono", **RYNEK),
        ev("twoje", "Sylwester na rynku", (2026, 12, 31, 22), **RYNEK),
        ev("leprikon", "Sylwester 2026", (2026, 12, 31), all_day=True, location_name="Leprikon Irish Pub"),
        ev("indie", "Sylwester w Tarnowie", (2026, 12, 31, 11), location_name="Indie Curry House", address="Nowy Świat 3"),
        ev("indie", "Sylwester", (2026, 12, 31), all_day=True, location_name="Indie Curry House", address="Nowy Świat 3", url="https://indie.pl/reel"),
    ]


def test_each_places_new_years_eve_is_its_own():
    assert groups(eve()) == [["indie", "indie"], ["kt24", "tck", "twoje"], ["leprikon"]]
    assert groups(eve()[::-1]) == [["indie", "indie"], ["kt24", "tck", "twoje"], ["leprikon"]]


def test_one_show_at_two_written_numbers_is_still_one():
    a = ev("mok", "Spektakl KŁAMSTWO", (2027, 3, 14, 16), town="Brzesko", location_name="Miejski Ośrodek Kultury", address="plac Targowy 10", lat=49.968, lon=20.606)
    b = ev("allevents", "Spektakl KŁAMSTWO / Brzesko", (2027, 3, 14, 16), town="Brzesko", location_name="Plac Targowy 10, Brzesko", address="plac Targowy 8", lat=49.968, lon=20.606)
    assert len(deduplicate([a, b], {})) == 1


def test_an_occasion_with_no_place_or_the_same_place_still_joins():
    a = ev("a", "Sylwester 2026", (2026, 12, 31, 20), town="Szczucin", location_name="Rynek w Szczucinie")
    b = ev("b", "Sylwester", (2026, 12, 31, 20), town="Szczucin")
    assert not two_places([a], [b])
    c = ev("c", "Sylwester", (2026, 12, 31, 20), town="Szczucin", location_name="Rynek")
    assert not two_places([a], [c])


def test_carols_at_another_church_are_not_a_day_of_the_cathedrals():
    span = ev("portal", "Kolędowanie przy żłóbku", (2027, 1, 3), (2027, 1, 24), all_day=True, location_name="Bazylika Katedralna", venue="katedra")
    other = ev("miasto", "Kolędowanie przy żłóbku", (2027, 1, 24, 10), location_name="kościół Chrystusa Dobrego Pasterza",
               address="ul. 16 Pułku Piechoty 10", lat=50.0306, lon=20.9902)
    assert len(deduplicate([span, other], {})) == 2


FIRE = "Przeszłość wypalona ogniem – gliniane zabytki archeologiczne ze zbiorów Muzeum Ziemi Tarnowskiej"
CASTLE = "Zamek na Górze św. Marcina – zabytki archeologiczne ze zbiorów Muzeum Ziemi Tarnowskiej"


def test_two_exhibitions_of_one_museum():
    at = dict(all_day=True, location_name="Muzeum Historii Tarnowa i Regionu", address="Rynek 20-21", venue="muzeum-historii")
    events = [
        ev("muzeum", FIRE, (2026, 10, 30), (2027, 2, 28), **at), ev("muzeum", CASTLE, (2026, 12, 22), (2027, 3, 31), **at),
        ev("kultura", "„Przeszłość wypalona ogniem” – wystawa archeologiczna", (2026, 12, 24), (2027, 2, 28), **at),
        ev("kultura", f"„{CASTLE}”", (2026, 12, 24), (2027, 3, 31), **at),
        ev("miasto", "Wystawa „Zamek na Górze św. Marcina – zabytki archeologiczne”", (2026, 12, 22), (2027, 3, 31), **at),
    ]
    assert groups(events) == [["kultura", "miasto", "muzeum"], ["kultura", "muzeum"]]


def test_two_contests_giving_double_tickets():
    a = ev("moj", "Konkurs: podwójne zaproszenie na spektakl „Prawda”", (2026, 12, 29), (2026, 12, 30), all_day=True, categories=["konkursy"])
    b = ev("grupa", "Konkurs: podwójna wejściówka na koncert Małe TGD", (2026, 12, 25), (2027, 1, 10), all_day=True, categories=["konkursy"])
    assert len(deduplicate([a, b], {})) == 2
