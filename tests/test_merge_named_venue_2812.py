"""Three events a new portal announced stood beside the copies other sources gave (28.12.2026)."""

from datetime import datetime

from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef


def ev(source, title, start, *, place=None, town="Brzesko", pin=(None, None), end=None, all_day=False):
    return Event(title=title, start=start, end=end, all_day=all_day, location_name=place, town=town,
                 lat=pin[0], lon=pin[1], source=SourceRef(source, source, f"https://{source}.pl/{len(title)}"))


def at(day, hour=0, minute=0, month=12, year=2026):
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


def merged(*events):
    return len(deduplicate(list(events), {})) == 1


def test_one_sanctuary_with_its_words_in_another_order_joins_the_entry_without_an_hour():
    rdn = ev("rdn", "Uroczyste otwarcie Roku Jakubowego", at(30), all_day=True,
             place="Sanktuarium św. Jakuba Starszego Apostoła", pin=(49.9692, 20.6083))
    portal = ev("portal", "Inauguracja Roku Jakubowego i otwarcie Drzwi Świętych w Brzesku", at(30, 18),
                place="Sanktuarium św. Jakuba Apostoła Starszego w Brzesku", pin=(49.973638, 20.6071885))
    assert merged(rdn, portal)


def test_two_services_in_one_church_stay_apart():
    place = "Sanktuarium św. Jakuba Starszego Apostoła"
    assert not merged(ev("a", "Uroczyste nieszpory u św. Jakuba", at(30), all_day=True, place=place),
                      ev("b", "Koncert kolęd u św. Jakuba", at(30, 18), place=place))


def test_a_venue_that_names_two_places():
    walk = ev("parafia", "Pielgrzymka na Bocheniec i powitanie Nowego Roku", at(31, 21, 15), town="Jadowniki",
              place="Kościół św. Anny na Bochencu", pin=(49.9436147, 20.6478331))
    portal = ev("portal", "Sylwester na Bocheńcu", at(31, 21, 15), town="Jadowniki",
                place="Kościół św. Anny na Bocheńcu / Kościół parafialny w Jadownikach", pin=(49.9623096, 20.6476688))
    assert merged(walk, portal)


def test_one_village_pinned_in_two_spots():
    def szopka(source, title, first, pin, town="Gosprzydowa"):
        return ev(source, title, at(first), end=at(6, month=1, year=2027), all_day=True, town=town, pin=pin)
    a = "Żywa szopka i szałas pasterski w Gosprzydowej", 25, (49.8727778, 20.6180556)
    b = "Żywa szopka w Gosprzydowej", 26, (49.8723368, 20.5839756)
    assert merged(szopka("portal", *a), szopka("other", *b))
    # In a town two pins as far apart are two places.
    far = (50.0300, 20.9500), (50.0300, 20.9841)
    assert not merged(szopka("portal", a[0], 25, far[0], "Tarnów"), szopka("other", b[0], 26, far[1], "Tarnów"))
