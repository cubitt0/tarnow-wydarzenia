"""Reported 20.12.2026: multi-day events reported by several sources kept a source's raw text ("Kupuj lokalnie na
święta" showed the city's call for exhibitors) instead of their AI description."""

from datetime import datetime, timedelta

from tarnow_events.describe import improve_descriptions
from tarnow_events.models import TZ, Event, SourceRef

NOW = datetime.now(TZ)
ARTICLE = ("Wydarzenie odbywa się w ramach projektu i promuje lokalnych producentów, rzemiosło i rękodzieło. " * 35).strip()
ANSWER = ("Na Rynku trwa **Miasteczko Świąteczne**: lokalni producenci, rękodzieło i świąteczne przysmaki. " * 8).strip()


def fair(extra=""):
    e = Event(title="Kupuj lokalnie na święta", start=NOW - timedelta(days=8), end=NOW + timedelta(days=2),
              all_day=True, town="Tarnów", source=SourceRef("city", "Miasto", "https://m.pl/a"), uid="fair-1")
    e.description = ARTICLE
    e.source_texts = [("city", "Miasto", ARTICLE), ("portal", "Portal", "Miasteczko Świąteczne na Rynku do 22 grudnia." + extra)]
    return e


class Lite:
    """Only the fallback answers: the writers are used up."""
    enabled, desc_models, desc_parallel = True, ["writer"], 1

    def __init__(self, tmp_path, answer=ANSWER):
        self.cache_dir, self.answer, self.calls = tmp_path, answer, 0

    def describe(self, items, writers_only=False):
        self.calls += 1
        if writers_only:
            return None
        return {it["id"]: {"d": self.answer, "m": "lite"} for it in items}


def test_a_fallback_answer_as_long_as_the_page_shows_is_shown(tmp_path):
    e = fair()
    improve_descriptions([e], Lite(tmp_path), NOW)
    assert len(ARTICLE) > 3000 and e.description.startswith("Na Rynku trwa")  # 760 characters, not half of 3500


def test_a_one_line_fallback_answer_still_is_not(tmp_path):
    e = fair()
    improve_descriptions([e], Lite(tmp_path, answer="Kiermasz świąteczny na Rynku."), NOW)
    assert e.description == ARTICLE


def test_a_changed_text_keeps_the_last_description_until_the_new_one(tmp_path):
    improve_descriptions([fair()], Lite(tmp_path), NOW)
    changed, ai = fair(" Wstęp wolny."), Lite(tmp_path)
    ai.enabled = False  # no answer in this build
    improve_descriptions([changed], ai, NOW)
    assert changed.description.startswith("Na Rynku trwa")  # not the article's raw text
