"""Reported 18.12.2026: one article's morning on a town square came out as three events: the article's whole day
under its headline, and two of its parts in those hours."""

from types import SimpleNamespace

from tarnow_events.config import SourceConfig
from tarnow_events.sources.rss import RssSource

A = "https://portal.example/pilzno-kiermasz-wspolna-wigilia-i-rejestracja-dawcow-szpiku/"
ARTICLES = [("Pilzno: kiermasz, wspólna wigilia i rejestracja dawców szpiku", A, "", 0.0)]


def src():
    return RssSource(SourceConfig(id="portal", name="Portal", type="rss", url="https://portal.example/"), SimpleNamespace())


def item(title, start, end=None):
    return {"title": title, "start": start, "end": end, "url": A}


def test_the_parts_in_the_whole_s_hours_fold_into_it():
    whole = item("Pilzno: kiermasz, wspólna wigilia i rejestracja dawców szpiku", "2026-12-19T08:00", "2026-12-19T13:00")
    fair = item("Kiermasz świąteczny w Pilźnie", "2026-12-19T08:00", "2026-12-19T13:00")
    wigilia = item("Gminne spotkanie wigilijne w Pilźnie", "2026-12-19T10:00", "2026-12-19T13:00")
    later = item("Koncert kolęd w Pilźnie", "2026-12-20T18:00")
    assert src()._parts_of_whole([whole, fair, wigilia, later], ARTICLES) == {id(fair), id(wigilia)}


def test_an_article_of_separate_events_stays_as_it_is():
    a = item("Pilzno: kiermasz, wspólna wigilia i rejestracja dawców szpiku", "2026-12-19T08:00", "2026-12-19T10:00")
    b = item("Kiermasz świąteczny w Pilźnie", "2026-12-19T08:00", "2026-12-19T13:00")  # longer than the whole
    c = item("Gminne spotkanie wigilijne w Pilźnie", "2026-12-20T10:00")
    assert src()._parts_of_whole([a, b, c], ARTICLES) == set()
    no_headline = [item("Mecz Unii", "2026-12-19T15:00"), item("Mecz Tarnovii", "2026-12-19T17:00"),
                   item("Mecz MKS", "2026-12-19T19:00")]
    assert src()._parts_of_whole(no_headline, ARTICLES) == set()
