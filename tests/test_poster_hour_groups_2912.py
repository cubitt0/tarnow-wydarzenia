"""The hour an event's poster names, and groups that are no groups (29.12.2026)."""
from datetime import datetime

from tarnow_events.audience import display, named_groups
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.timeinfer import time_from_poster


def party(title="Sylwester w Wodzie Sodowej", **more):
    return Event(title=title, start=datetime(2026, 12, 31, tzinfo=TZ), all_day=True, source=SourceRef("s", "S", "https://x/"), **more)


def test_the_hour_a_poster_names_as_the_start():
    for info in ("Godzina rozpoczęcia: 20:00\nAtrakcje: dj set: disco, house\nWykonawcy: Michael Pow x Alex Mechew",
                 "Start: 20:00\nToast o północy 00:00", "Rozpoczęcie imprezy o godz. 20.00", "Godzina: 20:00\nBilety: 50 zł"):
        e = party()
        assert time_from_poster(e, info) and not e.all_day and (e.start.hour, e.start.minute) == (20, 0), info


def test_other_hours_on_a_poster_are_left_alone():
    for info in ("Inne godziny: 15:30. Obsada: Magdalena Wójcik", "- 15:30\n- 18:30", "otwarte 21:00, wstęp 30 zł",
                 "Dodatkowe spotkanie: 30.12.2026 r., godz. 09:00-10:00.", "Kolejne terminy rozpoczęcia: 16.01.2027",
                 "- 14:00 Rozpoczęcie\n- 16:00 Rozpalenie choinki\n- 18:00 Akordeoniści", "- 16:00 BLIŻEJ PRZYRODY - ślady i tropy"):
        e = party()
        assert not time_from_poster(e, info) and e.all_day, info
    assert not time_from_poster(party(categories=["konkursy"]), "Start: 20:00")
    timed = party()
    timed.all_day = False
    assert not time_from_poster(timed, "Start: 20:00")


def test_a_slogan_is_no_group():
    def groups(*g, **more):
        return named_groups({"a": "z-mysla", "g": [list(x) for x in g], **more})
    assert groups(("wlasciciel", "JESTEŚ TUTAJ DLA SIEBIE"), dla="siebie") is None
    assert groups(("dorosli", "Ciebie"), dla="Ciebie") is None
    assert groups(("widzowie", "publiczność teatralna")) is None and named_groups(None) is None
    kept = groups(("dorosli", "Ciebie"), ("kobiety", "panie"), dla="Ciebie")
    assert kept["g"] == [["kobiety", "panie"]] and display(kept)["t"] == "Dla kobiet"


def test_real_groups_stay():
    for g in (["kobiety", "kobiety, które chcą zadbać o siebie"], ["obcokrajowcy", "osoby z zagranicy"], ["czlonkowie", "wszyscy członkowie róż"],
              ["wlasciciele-koni", "jeźdźcy wszystkich dyscyplin i stylów jazdy"], ["mieszkancy", "mieszkańcy"]):
        aud = {"a": "z-mysla", "g": [g]}
        assert named_groups(aud) == aud
