"""Reported 1.1.2027: a football club's friendlies at its training camp in Turkey stood in the calendar, pinned to its own
village, one of them over all the camp's days."""

from datetime import datetime

import pytest

from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import abroad


def ev(category="sport", **place):
    return Event(title="Sparing: Termalica - Zbrojovka Brno", start=datetime(2027, 1, 13, tzinfo=TZ), all_day=True,
                 categories=[category], source=SourceRef("paper", "Paper", "https://paper.example/turcja"), **place)


@pytest.mark.parametrize("place", [dict(location_name="Turcja", town="Nieciecza"), dict(location_name="Antalya, Turcja"),
                                   dict(town="Słowacja"), dict(location_name="Hala", address="Brno, Czechy", town="Tarnów")])
def test_a_place_in_another_country_is_abroad(place):
    assert abroad(ev(**place))


@pytest.mark.parametrize("place", [dict(town="Nieciecza"), dict(), dict(location_name="Polska", town="Tarnów"),
                                   dict(location_name="Jurków kąpielisko Chorwacja", town="Czchów"), dict(town="Ropica Polska"),
                                   dict(location_name="Turcja", address="ul. Krakowska 5", town="Tarnów"),
                                   dict(location_name="ulica Lwowska 44, 33-100 Tarnów, Polska")])
def test_a_place_here_is_not(place):
    assert not abroad(ev(**place))


def test_a_trip_leaves_from_here_and_a_contest_is_run_here():
    assert not abroad(ev("wycieczki", location_name="Chorwacja", town="Tarnów"))
    assert not abroad(ev("konkursy", location_name="Turcja", town="Tarnów"))
