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
