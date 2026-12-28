"""An AI-made title's word endings corrected from a source's own title of the same event (dedup.endings_from)."""

from datetime import datetime

from tarnow_events.dedup import endings_from, merge
from tarnow_events.models import TZ, Event, SourceRef


def test_half_declined_name_takes_the_organisers_endings():
    assert endings_from("Dębickie Miasteczko Bożonarodzeniowy",
                        ["Dębickie Miasteczko Bożonarodzeniowe"]) == "Dębickie Miasteczko Bożonarodzeniowe"
    # The AI title's capitals stay; the other title's case does not matter.
    assert endings_from("Dębickie Miasteczko Bożonarodzeniowy",
                        ["DĘBICKIE MIASTECZKO BOŻONARODZENIOWE 2026"]) == "Dębickie Miasteczko Bożonarodzeniowe"


def test_a_different_title_is_never_taken_over():
    # Words the other title lacks, or other words with the same start: the AI title stays as it is.
    assert endings_from("Jarmark Bożonarodzeniowy w Dębicy", ["Dębickie Miasteczko Bożonarodzeniowe"]) == \
        "Jarmark Bożonarodzeniowy w Dębicy"
    assert endings_from("Koncert kolęd", ["Koncerty kolędowe w katedrze"]) == "Koncert kolęd"  # "kolęd" ≠ "kolędowe"
    assert endings_from("Gala", ["Galowy wieczór"]) == "Gala"  # one long word: too little to tell


def ev(title, sid, prio):
    return Event(title=title, start=datetime(2026, 12, 18, tzinfo=TZ), source=SourceRef(sid, sid, f"https://{sid}.pl"),
                 priority=prio, all_day=True)


def test_merge_corrects_only_an_ai_title_from_a_source_title():
    m = merge([ev("Dębickie Miasteczko Bożonarodzeniowy", "um", 70), ev("Dębickie Miasteczko Bożonarodzeniowe", "fb", 45)],
              ai_titled={"um"})
    assert m.title == "Dębickie Miasteczko Bożonarodzeniowe" and m.source.source_id == "um"
    m = merge([ev("Dębickie Miasteczko Bożonarodzeniowy", "fb", 70), ev("Dębickie Miasteczko Bożonarodzeniowe", "um", 45)],
              ai_titled={"um"})
    assert m.title == "Dębickie Miasteczko Bożonarodzeniowy"  # the organiser's own title is never changed


def span(title, first, last, sid="um", town="Dębica", prio=50):
    e = ev(title, sid, prio)
    e.town, e.start = town, datetime(2026, 12, first, tzinfo=TZ)
    e.end = datetime(2026, 12, last, tzinfo=TZ)
    e.uid = f"{sid}-{first}"
    return e


def day(title, d, sid="portal", town="Dębica", prio=30):
    e = ev(title, sid, prio)
    e.town, e.start, e.all_day, e.uid = town, datetime(2026, 12, d, 8, tzinfo=TZ), False, f"{sid}-{d}"
    return e


def test_a_day_of_a_longer_event_joins_it():
    from tarnow_events.dedup import absorb_days
    fair = span("Dębickie Miasteczko Bożonarodzeniowe", 18, 20)
    out = absorb_days([fair, day("Dębickie Miasteczko Bożonarodzeniowe - sobota", 19)])
    assert len(out) == 1 and out[0].uid == "um-18" and out[0].end.day == 20
    assert {r.source_id for r in out[0].all_sources()} == {"um", "portal"}
    # The day outranks the whole: the whole keeps its dates and its address in the calendar.
    fair = span("Dębickie Miasteczko Bożonarodzeniowe", 18, 20, prio=30)
    out = absorb_days([fair, day("Dębickie Miasteczko Bożonarodzeniowe – sobota 19 grudnia", 19, prio=70)])
    assert len(out) == 1 and out[0].uid == "um-18" and out[0].start.day == 18 and out[0].end.day == 20


def test_own_events_within_a_longer_one_stay():
    from tarnow_events.dedup import absorb_days
    fair = span("Jarmark Bożonarodzeniowy", 1, 24, town="Tarnów")
    for t in ["Jarmark Bożonarodzeniowy – koncert kolęd", "Wernisaż wystawy Jarmark Bożonarodzeniowy"]:
        assert len(absorb_days([fair, day(t, 19, town="Tarnów")])) == 2, t
    assert len(absorb_days([fair, day("Jarmark Bożonarodzeniowy - sobota", 19, town="Bochnia")])) == 2  # another town
    assert len(absorb_days([fair, day("Jarmark Bożonarodzeniowy - sobota", 27, town="Tarnów")])) == 2  # after it


def test_a_picture_named_after_its_event_is_not_a_logo():
    from tarnow_events.pictures import logo_like, named_after
    page = "https://www.biblioteka.tarnow.pl/wydarzenia/literacka-kawiarenka-4"
    pic = "https://www.biblioteka.tarnow.pl/wp-content/uploads/2026/05/literacka-kawiarenka_logo2.svg"
    assert named_after(pic, page) and not logo_like(pic, declared=True, pages=[page])
    assert logo_like(pic, declared=True)  # without its page: a "logo" in the name
    site_logo = "https://www.biblioteka.tarnow.pl/wp-content/uploads/2020/08/logo_male_white.png"
    assert logo_like(site_logo, declared=True, pages=[page])  # the site's own mark stays a logo
    assert not named_after(pic, "https://www.biblioteka.tarnow.pl/wydarzenia/ale-zima")
    assert logo_like(pic, pages=[page])  # found among the page's pictures, not declared: still passed over
