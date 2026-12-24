"""Parish notices: intentions cut, a start years back, a Pasterka put on the 25th's evening (24.12.2026)."""

from datetime import datetime

import pytest

from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import drop_intentions
from tarnow_events.timeinfer import midnight_mass, this_years_start


def _ev(title, start, end=None, all_day=False):
    return Event(title=title, start=start, end=end, all_day=all_day, source=SourceRef("p", "p", "https://p.example/"))


@pytest.mark.parametrize("text, out", [
    ("Msze święte: 9.00 (1.+ Jan Nowak, 2. + Anna Nowak) oraz 11.00 (+ Ewa Kowal, w 29 r. śm., i + Adam Kowal). Zapraszamy.",
     "Msze święte: 9.00 oraz 11.00. Zapraszamy."),
    ("o 7:00 (W 25 rocz. ślubu Ewy i Jana z podz. za łaski), 9:00 (++ Jan Nowak i syn – od Adama) i 11:00 (W intencji wszystkich Parafian).",
     "o 7:00, 9:00 i 11:00 (W intencji wszystkich Parafian)."),
    ("o 7:00 (O zdrowie, Boże Błog. dla Ewy), 9:00", "o 7:00, 9:00"),
    ("Msza o 9.00 + Jan Nowak; o 11.00 za parafian", "Msza o 9.00; o 11.00 za parafian"),
    ("Jubileusze (25 i 50 lat), godz. 10:00. Tel. +48 14 000 00 00", None),
    ("o godz. 11.00 (w intencji małżeństw przeżywających swoje jubileusze)", None),
    (None, None),
])
def test_intentions(text, out):
    assert drop_intentions(text) == (text if out is None else out)


def test_a_start_years_back_comes_to_this_season():
    ev = _ev("Żywa szopka", datetime(2024, 12, 24, tzinfo=TZ), datetime(2027, 1, 6, tzinfo=TZ), True)
    assert this_years_start(ev) and ev.start == datetime(2026, 12, 24, tzinfo=TZ)


def test_a_season_stays():
    ev = _ev("Szopka", datetime(2026, 12, 24, tzinfo=TZ), datetime(2027, 1, 6, tzinfo=TZ), True)
    assert not this_years_start(ev) and ev.start.year == 2026


def test_an_evening_pasterka_on_the_25th_is_the_evening_before():
    ev = _ev("Pasterka", datetime(2026, 12, 25, 22, tzinfo=TZ))
    assert midnight_mass(ev) and ev.start == datetime(2026, 12, 24, 22, tzinfo=TZ)


def test_a_midnight_pasterka_on_the_25th_stays():
    ev = _ev("Pasterka", datetime(2026, 12, 25, 0, tzinfo=TZ))
    assert not midnight_mass(ev) and ev.start.day == 25
