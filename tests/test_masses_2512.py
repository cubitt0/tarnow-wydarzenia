"""A feast day's Masses get their hours: the notice's list, else the parish's Sunday timetable; never a cancelled one's.
Same-day namesakes get their place in the address (25.12.2026)."""

from datetime import date, datetime

import pytest

from tarnow_events.masses import is_masses, mass_hours, obligatory, one_a_day, set_mass_hours, timetable
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.seo import page_paths
from tarnow_events.timeinfer import infer_time, session_hours, time_candidates

XMAS, STEPHEN = date(2026, 12, 25), date(2026, 12, 26)
SUNDAY = {"sunday": "6:30 8:00 11:00 13:00 16:00 20:00"}


def _ev(text, title="Msze święte w Boże Narodzenie", start=datetime(2026, 12, 25, tzinfo=TZ), end=None, all_day=True, **kw):
    return Event(title=title, start=start, end=end, all_day=all_day, description=text, source=SourceRef("p", "p", "https://p.example/"), **kw)


@pytest.mark.parametrize("text, day, hours", [
    # The notice's own list, without what it says of a chapel or of a Mass that is not there
    ("Msze św. o godz. 7.30, 9.15, 11.00 (nie będzie Mszy św. o godz. 16.30).", STEPHEN, "07:30 09:15 11:00"),
    ("Msze św. jak w niedziele (9.30, 11.00, 16.00) z tym, że nie będzie Mszy św. rano o godz. 7.30.", XMAS, "09:30 11:00 16:00"),
    ("Msze św. (Kościół parafialny: 7:00, 9:00, 11:00, 16:00; Kaplica w Jaźwinach: 5:30). Dodatkowa Msza św. o 12.15.", XMAS,
     "07:00 09:00 11:00 12:15 16:00"),
    ("Msze święte (6.30, 8.00, 18.00, nieszpory o 21.30).", XMAS, "06:30 08:00 18:00"),
    ("Msze św.: Pasterka o 23:00, 7:15, 11:00. W niedzielę, 27.12, jubileusze.", XMAS, "07:15 11:00"),
    ("Msze święte o godz. 7.00 i o godz. 8.00, natomiast Mszy św. o godz. 18.00 w tym dniu nie będzie.", STEPHEN, "07:00 08:00"),
    ("Msze św. o godz. 7.30 i 10.00 z owsem. Podczas Mszy św. o godz. 11.30 nastąpi posłanie Kolędników.", STEPHEN, "07:30 10:00 11:30"),
    # The standing timetable, with the notice's changes
    ("Msze św. jak w każdą niedzielę.", STEPHEN, "06:30 08:00 11:00 13:00 16:00 20:00"),
    ("Msze Święte w porządku niedzielnym z jednym wyjątkiem – nie będzie Mszy Świętej o godz. 20:00.", XMAS, "06:30 08:00 11:00 13:00 16:00"),
    ("Msze św. tylko przed południem.", STEPHEN, "06:30 08:00 11:00 13:00"),
    ("W tym dniu nie będzie Mszy wieczornej.", STEPHEN, "06:30 08:00 11:00 13:00"),
    ("Pierwsza Msza św. o godz. 8.00. Pozostałe jak w niedzielę.", XMAS, "08:00 11:00 13:00 16:00 20:00"),
    ("Msze święte według porządku niedzielnego. Dodatkowa Msza św. o godz. 12.15.", STEPHEN, "06:30 08:00 11:00 12:15 13:00 16:00 20:00"),
    ("W piątek przypada Uroczystość Narodzenia Pańskiego.", XMAS, "06:30 08:00 11:00 13:00 16:00 20:00"),
    ("W sobotę święto św. Szczepana.", STEPHEN, ""),  # not a day of obligation: the notice has to say it
])
def test_hours(text, day, hours):
    assert " ".join(mass_hours(text, day, SUNDAY)[0]) == hours


def test_no_timetable_no_hours():
    assert mass_hours("Msze św. jak w każdą niedzielę.", XMAS, None) == ([], False)


def test_timetable_days():
    m = {"sunday": "7:00 10:00", "feast": "7:30 11:00", "12-26": "9:00"}
    assert timetable(m, STEPHEN) == {"09:00"}
    assert timetable(m, XMAS) == {"07:30", "11:00"}
    assert timetable(m, date(2026, 12, 27)) == {"07:00", "10:00"}
    assert timetable(m, date(2027, 8, 15)) == set()  # holidays: another timetable
    winter = {"sunday": "15:00", "months": [11, 3]}
    assert timetable(winter, date(2027, 1, 6)) and not timetable(winter, date(2027, 4, 4))


def test_obligatory():
    assert obligatory(date(2027, 5, 27)) and obligatory(XMAS) and not obligatory(STEPHEN)  # Corpus Christi 2027


@pytest.mark.parametrize("title, yes", [
    ("Msze święte w Boże Narodzenie", True), ("Uroczystość Narodzenia Pańskiego", True), ("Święto św. Szczepana", True),
    ("Święto św. Szczepana - Msze święte i kolęda misyjna", True), ("Pasterka", False), ("Msza św. Pasterska", False),
    ("Koncert kolęd w święto Trzech Króli", False), ("Spowiedź przedświąteczna", False), ("Jasełka", False),
])
def test_which_events(title, yes):
    assert is_masses(title) is yes


def test_two_days_and_a_cancelled_mass():
    ev = _ev("W Boże Narodzenie i II Dzień Świąt w porządku niedzielnym – nie będzie Mszy Świętej o godz. 20:00.",
             end=datetime(2026, 12, 26, tzinfo=TZ))
    assert session_hours(ev) is None  # was "zwykle 20:00"
    set_mass_hours(ev, SUNDAY)
    assert (ev.start, ev.end, ev.all_day) == (datetime(2026, 12, 25, 6, 30, tzinfo=TZ), datetime(2026, 12, 26, 16, 0, tzinfo=TZ), False)
    assert ev.description.startswith("Msze święte: 6:30, 8:00, 11:00, 13:00, 16:00 (według stałego porządku")


def test_set_at_the_cancelled_hour_without_a_timetable():
    ev = _ev("Do południa jak zwykle. Nie będzie Mszy Świętej o godz. 16.00.", start=datetime(2026, 12, 25, 16, tzinfo=TZ), all_day=False)
    set_mass_hours(ev, None)
    assert ev.all_day and not infer_time(ev)


def test_the_notices_list_leaves_its_text():
    ev = _ev("Msze święte: 9.00, 11.00.")
    set_mass_hours(ev, SUNDAY)
    assert (ev.start.hour, ev.end.hour, ev.description) == (9, 11, "Msze święte: 9.00, 11.00.")


def test_an_hour_of_another_event_still_counts():
    assert time_candidates("Koncert o godz. 18:00. Nie ma biletów.") == ["18:00"]


def test_namesakes_get_their_place():
    place = [("Kościół Świętej Anny", "Tarnów"), ("Kościół Świętego Krzyża i Matki Bożej Nieustającej Pomocy (Krzyż)", "Tarnów"),
             ("Kościół Świętego Jana", "Radłów"), ("Kościół Świętego Jana", "Pleśna"), ("Kościół Świętego Jana", "Pleśna"), (None, "Pilzno")]
    ev = [_ev("", "Pasterka", location_name=n, town=t, uid=f"{i}abcdefgh") for i, (n, t) in enumerate(place)]
    p = page_paths(ev)
    assert [p[e.uid].removeprefix("wydarzenie/2026-12-25/") for e in ev] == [
        "pasterka/", "pasterka-kosciol-swietego-krzyza-i-matki-bozej/", "pasterka-kosciol-swietego-jana/",
        "pasterka-kosciol-swietego-jana-plesna/", "pasterka-4abcde/", "pasterka-5abcde/"]
    old = {ev[1].uid: "wydarzenie/2026-12-25/pasterka-e1ee38/"}
    assert page_paths(ev, old)[ev[1].uid] == old[ev[1].uid]  # a published address stays


def test_the_second_day_is_the_26th():
    ev = _ev("Msze św. o 8:00, 10:00.", "Msze święte w drugi dzień Świąt Bożego Narodzenia")
    set_mass_hours(ev, None)
    assert (ev.start, ev.end) == (datetime(2026, 12, 26, 8, tzinfo=TZ), datetime(2026, 12, 26, 10, tzinfo=TZ))
    both = _ev("W Boże Narodzenie i drugi dzień świąt Msze o 8:00, 10:00.")
    set_mass_hours(both, None)
    assert both.start.day == 25


def test_one_parishs_masses_once():
    a, b = _ev("Msze św. o 8:00, 10:00."), _ev("Msze św. o 8:00, 10:00. Zapraszamy.", "Uroczystość Narodzenia Pańskiego")
    c, d = _ev("Msze św. o 9:00, 11:00.", "Święto Świętej Rodziny"), _ev("Koncert", "Koncert kolęd", all_day=False)
    for e in (a, b, c):
        set_mass_hours(e, None)
    assert one_a_day([a, b, c, d], {"p"}) == [b, c, d]
    assert one_a_day([a, b, c, d], set()) == [a, b, c, d]
