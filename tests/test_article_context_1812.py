"""Reported 18.12.2026: a carousel named in a city news article about a Christmas fair ("do 22 grudnia …
codziennie w godz. od 12 do 20") was shown 16 to 20 December "00:00", in two lines without the fair around it."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

from tarnow_events import images, seo
from tarnow_events.config import SourceConfig
from tarnow_events.describe import improve_descriptions
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.base import Source

ARTICLE = "https://miasto.example/aktualnosci/kiermasz-swiateczny-na-rynku"
TEXT = ("Miasteczko świąteczne dostępne będzie również w najbliższy weekend, od 18 do 20 grudnia. W programie "
        "bezpłatne degustacje i występy regionalnych zespołów.\n\nPrzypomnijmy, że do 22 grudnia na rynku dostępna "
        "jest karuzela wenecka. Mogą z niej skorzystać dzieci do 12. roku życia codziennie w godz. od 12 do 20.\n\n"
        "Informacje: tel. 14 688 20 00.")


def src():
    return Source(SourceConfig(id="news", name="Miasto - Aktualności", type="rss", url="https://miasto.example/"),
                  SimpleNamespace())


def test_a_last_day_without_its_hour_is_the_whole_day():
    e = src().make_event(title="Karuzela", start="2026-12-16T12:00", end="2026-12-20")
    assert e.end == datetime(2026, 12, 21, tzinfo=TZ)
    assert seo.when_text(e).endswith("– niedziela, 20 grudnia 2026")
    assert src().make_event(title="Koncert", start="2026-12-16T18:00", end="2026-12-16").end is None
    timed = src().make_event(title="Karuzela", start="2026-12-15T12:00", end="2026-12-22T20:00")
    assert timed.end == datetime(2026, 12, 22, 20, tzinfo=TZ) and seo.when_text(timed).endswith("22 grudnia 2026, 20:00")
    day = src().make_event(title="Jarmark", start="2026-12-16", end="2026-12-20")
    assert day.all_day and day.end == datetime(2026, 12, 20, tzinfo=TZ)


def _ev(title, url, text, source="news", name="Miasto - Aktualności"):
    e = Event(title=title, start=datetime(2026, 12, 16, 12, tzinfo=TZ), town="Tarnów",
              source=SourceRef(source, name, url))
    e.description, e.source_texts = text, [(source, name, text)]
    e.tickets, e.image, e.price = "https://x.pl/t", "https://x.pl/i.jpg", "Wstęp wolny"
    return e


def test_the_article_goes_to_the_ai_as_context(tmp_path, monkeypatch):
    (tmp_path / "images.json").write_text(json.dumps({ARTICLE: {
        "i": None, "t": 9e12, "k": [], "pv": 99, "pl": 99, "n": "Kiermasz świąteczny na rynku", "d": TEXT,
        "dv": images.TEXT_VERSION, "h": []}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    carousel = _ev("Karuzela", ARTICLE, "Karuzela wenecka dla dzieci do 12. roku życia.")
    fair = _ev("Kiermasz świąteczny na rynku", ARTICLE, "Kiermasz na rynku.", "fair", "Kultura")
    images.enrich_images([carousel, fair], tmp_path, set(), full_text={"news": "auto", "fair": "auto"},
                         articles={"news"})
    assert carousel.description == "Karuzela wenecka dla dzieci do 12. roku życia."  # never shown as its text
    assert [n for _, n, _ in carousel.source_texts] == ["Miasto - Aktualności",
                                                        "Miasto - Aktualności, cały artykuł"]
    assert fair.source_texts[-1][1] == "Kultura, cały program"  # the page names it: as before

    # The AI writes from both; the fair's phone number in the article is not put back under the carousel.
    sent = []

    class AI:
        enabled, cache_dir, desc_models = True, tmp_path, ["w"]

        def describe(self, items, writers_only=False):
            sent.extend(items)
            return {it["id"]: {"d": "Na rynku kręci się **karuzela wenecka**, codziennie od 12 do 20, do 22 grudnia."
                               "\n\nStoi przy Miasteczku Świątecznym.", "m": "w"} for it in items}

    improve_descriptions([carousel], AI(), datetime(2026, 12, 15, tzinfo=TZ))
    assert [n for n, _ in sent[0]["texts"]][-1].endswith(", cały artykuł")
    assert "688" not in carousel.description and "Miasteczku" in carousel.description


def test_an_article_sharing_one_word_with_the_event_is_still_context(tmp_path, monkeypatch):
    """Reported 20.12.2026: the carousel alone linked the fair's article, and "rynku" in both headings made the whole
    article its text, shown raw."""
    (tmp_path / "images.json").write_text(json.dumps({ARTICLE: {
        "i": None, "t": 9e12, "k": [], "pv": 99, "pl": 99, "n": "Kiermasz świąteczny na rynku", "d": TEXT,
        "dv": images.TEXT_VERSION, "h": [], "x": []}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    carousel = _ev("Karuzela wenecka na rynku", ARTICLE, "Karuzela wenecka dla dzieci do 12. roku życia.")
    images.enrich_images([carousel], tmp_path, set(), full_text={"news": "auto"}, articles={"news"})
    assert carousel.description == "Karuzela wenecka dla dzieci do 12. roku życia."
    assert carousel.source_texts[-1][1] == "Miasto - Aktualności, cały artykuł"
    fair = _ev("Kiermasz świąteczny na rynku", ARTICLE, "Kiermasz na rynku.")
    images.enrich_images([fair], tmp_path, set(), full_text={"news": "auto"}, articles={"news"})
    assert fair.description == TEXT  # an article about the event itself is its text
