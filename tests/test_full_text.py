import json
from datetime import datetime
from types import SimpleNamespace

from tarnow_events import http, images
from tarnow_events.models import TZ, Event, SourceRef

T = datetime(2026, 12, 5, 19, 0, tzinfo=TZ)
PROSE = ("Spektakl „Kopciuszek” to adaptacja klasycznej bajki, która od stuleci mimo zmieniającego się świata "
         "rozpala wyobraźnię dzieci. Opowieść o Kopciuszku, jego przyjaciołach i balu, na który wszyscy czekają, "
         "pełna muzyki, humoru i ciepła.")
THEATRE = f"""<html><head><meta property="og:title" content="Kopciuszek – Teatr"></head><body><nav>Repertuar</nav>
<div class="entry-content"><p>Kopciuszek</p><p>Czas trwania: 60 min</p><p>Bilety: NORMALNY: 50 zł ULGOWY: 40 zł RODZINNY: 40 zł przy zakupie min 3 biletów SZKOLNY: 40 zł* PEŁNY CENNIK</p>
<p>{PROSE}</p><p>Premiera odbyła się 30 maja 2026 na Dużej Scenie.</p><p>Obsada:</p><p>Książę</p>
<div class="glsr-reviews-wrap"><p>Świetny spektakl – pełen humoru, muzyki i pięknej scenografii. Bardzo dobra gra aktorów
i świetna zabawa dla całej rodziny, polecamy wszystkim widzom.</p></div></div></body></html>"""
ALLEVENTS = """<html><head><meta property="og:title" content="Aiya w Maranto Vibe"></head><body>
<div class="event-description-html"><p>Aiya zagra u nas w grudniu! Wieczór pełen dobrej muzyki i spotkań przy barze.</p>
<p>Wstęp wolny, zapraszamy od 19:00.</p> Also check out other Music events in Tarnow, Entertainment events in Tarnow.</div>
</body></html>"""


def _ev(title, src, url, desc):
    return Event(title=title, start=T, all_day=False, town="Tarnów", description=desc,
                 source=SourceRef(src, src, url))


def test_full_text_keeps_prose_and_drops_labels_and_reviews():
    spec = {"selector": ".entry-content", "min_paragraph": 100, "drop": ".glsr-reviews-wrap", "skip": "^Bilety"}
    assert images.full_text(THEATRE, spec) == PROSE
    assert images.full_text(ALLEVENTS, ".event-description-html") == (
        "Aiya zagra u nas w grudniu! Wieczór pełen dobrej muzyki i spotkań przy barze.\n\nWstęp wolny, zapraszamy od 19:00.")
    assert images.full_text("<html><body><p>nic</p></body></html>", ".missing") is None


def test_cut_descriptions_are_completed_from_the_event_page(tmp_path, monkeypatch):
    """Sources that send only the start of a description (the theatre, allevents.in, ticket shops): the text
    on the event's own page replaces the excerpt, read once and cached with the page."""
    pages = {"https://teatr.tarnow.pl/spektakle/kopciuszek/": THEATRE,
             "https://allevents.in/tarnow/aiya-w-maranto-vibe/1": ALLEVENTS}
    fetched = []
    monkeypatch.setattr(http, "get", lambda url, **kw: fetched.append(url) or SimpleNamespace(text=pages[url]))
    spec = {"teatr": {"selector": ".entry-content", "min_paragraph": 100, "drop": ".glsr-reviews-wrap", "skip": "^Bilety"},
            "allevents": ".event-description-html"}
    a = _ev("Kopciuszek", "teatr", "https://teatr.tarnow.pl/spektakle/kopciuszek/",
            "„Kopciuszek” w Teatrze im. Ludwika Solskiego to pełna uroku historia o sile marzeń…")
    b = _ev("Aiya w Maranto Vibe", "allevents", "https://allevents.in/tarnow/aiya-w-maranto-vibe/1",
            "Aiya zagra u nas w grudniu! Wieczór pełen…")
    c = _ev("Koncert bez opcji", "other", "https://other.pl/e/1", "Krótko…")
    stats = images.enrich_images([a, b, c], tmp_path, listing_urls=set(), full_text=spec)
    assert a.description == PROSE
    assert b.description.startswith("Aiya zagra u nas w grudniu! Wieczór pełen dobrej muzyki") and "check out" not in b.description
    assert c.description == "Krótko…"
    assert stats["descriptions_from_pages"] == 2
    assert "d" in json.loads((tmp_path / "images.json").read_text())["https://teatr.tarnow.pl/spektakle/kopciuszek/"]

    # Next build: the page is cached, nothing is downloaded again, the text is still completed.
    fetched.clear()
    a2 = _ev("Kopciuszek", "teatr", "https://teatr.tarnow.pl/spektakle/kopciuszek/", "„Kopciuszek” w Teatrze…")
    images.enrich_images([a2], tmp_path, listing_urls=set(), full_text=spec)
    assert a2.description == PROSE and "https://teatr.tarnow.pl/spektakle/kopciuszek/" not in fetched


def test_page_text_does_not_replace_a_longer_description(tmp_path, monkeypatch):
    long_desc = "Pełny opis ze źródła. " * 60
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=ALLEVENTS))
    e = _ev("Aiya w Maranto Vibe", "allevents", "https://allevents.in/tarnow/aiya/2", long_desc)
    images.enrich_images([e], tmp_path, listing_urls=set(), full_text={"allevents": ".event-description-html"})
    assert e.description == long_desc
