"""One event under two titles (28.12.2026): a page whose event was read again and named anew redirects to it instead of
saying "may have been cancelled", and a parish's event announced in two weekly notices is in the calendar once."""

from datetime import datetime, timedelta

import pytest

from tarnow_events import archive
from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=TZ)
EVE = datetime(2026, 12, 31, 21, 15, tzinfo=TZ)
NOTICE, NEXT = "https://p.example/ogloszenia/20-12-2026/117", "https://p.example/ogloszenia/27-12-2026/118"
HILL = "Bocheniec"


def ev(title, url=NOTICE, start=EVE, place=HILL, src="parafia-jadowniki", all_day=False, uid=None):
    return Event(title=title, start=start, all_day=all_day, town="Jadowniki", location_name=place, address=place,
                 lat=49.9436, lon=20.6478, source=SourceRef(src, src, url), uid=uid or title)


def build(arch, *events, now=NOW):
    archive.update(arch, list(events), {e.uid: f"wydarzenie/{e.uid}/" for e in events}, now)
    return arch


def leads_to(arch, title):
    """The event the page of `title` redirects to."""
    return next((uid for uid, r in arch.items() if f"wydarzenie/{title}/" in r["old"]), None)


CHOIR = ev("Próba chóru parafialnego", start=EVE - timedelta(days=2), place="Kościół św. Prokopa")


@pytest.mark.parametrize("was, now", [
    ("Sylwester na Bocheńcu", "Powitanie Nowego Roku na Bocheńcu"),
    ("Jasełki Nieoczywiste", "Jasełka Nieoczywiste"),
    ("Unia Tarnów - Regis Wieliczka", "Koszykówka - 3 liga mężczyzn: Unia Tarnów - Regis Wieliczka"),
])
def test_an_event_named_anew_keeps_its_page(was, now):
    arch = build({}, ev(was), CHOIR)
    build(arch, ev(now), CHOIR)
    assert was not in arch and leads_to(arch, was) == now


def test_a_page_already_marked_gone_is_repaired():
    arch = build({}, ev("Sylwester na Bocheńcu"), CHOIR)
    build(arch, CHOIR)
    assert arch["Sylwester na Bocheńcu"]["gone"]
    build(arch, ev("Powitanie Nowego Roku na Bocheńcu"), CHOIR)
    assert leads_to(arch, "Sylwester na Bocheńcu") == "Powitanie Nowego Roku na Bocheńcu"


@pytest.mark.parametrize("other", [
    ev("Powitanie Nowego Roku na Bocheńcu", url="https://p.example/inne/1"),  # not from its page
    ev("Powitanie Nowego Roku na Bocheńcu", start=EVE + timedelta(hours=1)),
    ev("Msza Święta dziękczynna"),  # nothing in the names
])
def test_another_event_does_not_take_the_page(other):
    arch = build({}, ev("Sylwester na Bocheńcu"), CHOIR)
    build(arch, other, CHOIR)
    assert arch["Sylwester na Bocheńcu"]["gone"]


def test_two_events_that_fit_prove_nothing():
    arch = build({}, ev("Kurs tańca dla dorosłych"), CHOIR)
    build(arch, ev("Kurs tańca dla dorosłych - grupa A"), ev("Kurs tańca dla dorosłych - grupa B"), CHOIR)
    assert arch["Kurs tańca dla dorosłych"]["gone"]


def test_another_match_or_group_is_not_the_one_gone():
    day = EVE.replace(hour=0, minute=0)
    for was, now, whole_day in (("MUKS Iskierka - Gryf Miechów", "MUKS Sokół - Hutnik Kraków", True),
                                ("Kurs tańca, grupa 1", "Kurs tańca, grupa 2", False)):
        arch = build({}, ev(was, start=day, all_day=whole_day), CHOIR)
        build(arch, ev(now, start=day, all_day=whole_day), CHOIR)
        assert arch[was]["gone"], was


def test_its_own_address_is_not_lost_among_old_ones():
    arch = build({}, ev("Sylwester na Bocheńcu"), CHOIR)
    arch["Sylwester na Bocheńcu"]["old"] = [f"wydarzenie/{i}/" for i in range(5)]
    build(arch, ev("Powitanie Nowego Roku na Bocheńcu"), CHOIR)
    assert leads_to(arch, "Sylwester na Bocheńcu")


PAIR = ("Powitanie Nowego Roku na Bocheńcu", "Pielgrzymka na Bocheniec i powitanie Nowego Roku")


def titles(*events):
    return len(deduplicate(list(events), {}))


def test_one_event_of_two_weekly_notices_is_one():
    assert titles(ev(PAIR[0]), ev(PAIR[1], url=NEXT, place="Bocheniec")) == 1


def test_two_things_of_two_notices_stay_two():
    assert titles(ev(PAIR[0]), ev(PAIR[1], url=NEXT, start=EVE + timedelta(minutes=45))) == 2
    assert titles(ev("Spotkanie kandydatów do bierzmowania, klasa 7"),
                  ev("Spotkanie kandydatów do bierzmowania, klasa 8", url=NEXT)) == 2
    assert titles(ev("Msza Święta za zmarłych"), ev("Nabożeństwo i Msza Święta dziękczynna", url=NEXT)) == 2
    assert titles(ev("Kurs prawa jazdy kategoria D, wykład", src="osk"),
                  ev("Wykład: kurs kategoria C", url=NEXT, src="osk")) == 2


def test_all_three_pages_lead_to_the_one_event():
    state = {}
    arch = build({}, ev("Sylwester na Bocheńcu"), CHOIR)
    build(arch, ev(PAIR[0]), ev(PAIR[1], url=NEXT), CHOIR)
    one = deduplicate([ev(PAIR[0]), ev(PAIR[1], url=NEXT)], state)[0]
    one.uid = PAIR[0]
    build(arch, one, CHOIR, ev("Koncert kolęd", url=NEXT, start=EVE - timedelta(days=1)))
    assert {t for t in ("Sylwester na Bocheńcu", PAIR[1]) if leads_to(arch, t) == PAIR[0]} == {"Sylwester na Bocheńcu", PAIR[1]}
    assert not any(r["gone"] for r in arch.values())
