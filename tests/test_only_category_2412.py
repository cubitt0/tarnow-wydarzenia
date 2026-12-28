"""only_category: a source whose events all belong to one category, whatever their titles say (24.12.2026)."""

from datetime import datetime

import pytest

from tarnow_events.categorize import categorize
from tarnow_events.config import SourceConfig
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import skipped_title


def _event(title, cats):
    return Event(title=title, start=datetime(2026, 12, 27, 16, 0, tzinfo=TZ), categories=cats,
                 source=SourceRef("parafia", "Parafia", "https://example.org/"))


@pytest.mark.parametrize("title, said", [
    ("Koncert kolęd", ["koncerty"]),
    ("Jasełka w wykonaniu dzieci", ["dzieci"]),
    ("Pielgrzymka do Częstochowy", ["wycieczki"]),
    ("Kurs przedmałżeński", ["kursy"]),
    ("Konkurs plastyczny na szopkę", ["konkursy"]),
    ("Spowiedź przed świętami", ["uroczystosci"]),
])
def test_only_the_sources_category(title, said):
    ev = _event(title, said)
    ev.contest = {"prize": "Nagrody"}
    categorize(ev, "uroczystosci", from_source=True, only=True)
    assert ev.categories == ["uroczystosci"]
    assert ev.contest is None


def test_without_the_option_the_title_counts():
    ev = _event("Koncert kolęd", ["koncerty"])
    categorize(ev, "uroczystosci", from_source=True)
    assert ev.categories[0] == "koncerty"


@pytest.mark.parametrize("title, out", [
    ("Wizyta duszpasterska - kolęda", True),
    ("Koncert kolęd", False),
    ("Spowiedź przed świętami", False),
])
def test_skip_events(title, out):
    cfg = SourceConfig(id="a", name="A", type="rss", url="https://example.org/",
                       options={"skip_events": r"wizyt\w* duszp|^koleda\b"})
    assert skipped_title(title, cfg) is out
    assert not skipped_title(title, SourceConfig(id="b", name="B", type="rss", url="https://example.org/"))
