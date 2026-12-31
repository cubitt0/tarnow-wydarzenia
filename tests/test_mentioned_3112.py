"""31.12.2026: the town's New Year's Eve had the picture and the link of RDN's report on selling fireworks to children,
whose post named the party on the way."""
from datetime import date

import httpx

from tarnow_events import http
from tarnow_events.sources import facebook_posts as fp
from test_facebook_posts import DAY, NOW, FakeAi, source, story, wall  # noqa: F401

REPORT = "https://rdn.pl/491818/fajerwerki-pod-lupa-policji-za-sprzedaz-petard-dzieciom-grozi-nawet-wiezienie/"
PARTY = {"title": "Sylwester Miejski", "location_name": "Rynek w Tarnowie", "category": "imprezy", "start": "2026-12-31T22:00",
         "description": "Pokaz pirotechniki, na rynek nie wolno wnosić petard. Gwiazdą wieczoru będzie zespół De Mono."}


def test_an_article_about_something_else_only_mentions_the_event():
    assert fp.only_mentioned(PARTY, {"link": REPORT})


def test_an_article_about_the_event_is_its_own():
    for link in ("https://rdn.pl/491700/sylwester-na-rynku-gwiazda-wieczoru-bedzie-zespol-de-mono/",
                 "https://rdn.pl/491701/gwiazda-wieczoru-bedzie-zespol-mono-poznalismy-program-zabawy-na-rynku/"):
        assert not fp.only_mentioned(PARTY, {"link": link})


def test_an_address_with_no_headline_says_nothing():
    for link in (None, "https://kbq.pl/232223", "https://kaplanowka.pl/co-sie-dzieje/",
                 "https://bilety.csm.tarnow.pl/Imprezy/OrderTickets.aspx?event_id=7010&typetran=0"):
        assert not fp.only_mentioned(PARTY, {"link": link}), link


def test_a_contest_keeps_the_page_it_links():
    assert not fp.only_mentioned({**PARTY, "category": "konkursy"}, {"link": REPORT})


def test_the_party_a_report_names_takes_neither_its_picture_nor_its_link(source, monkeypatch):
    def read(link):
        text = wall(story("1", f"Szczególną uwagę mundurowi zwracają na legalność sprzedawanych produktów. Więcej: {link}", NOW - DAY,
                          photos=["https://scontent/petardy.png"]))
        monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
        monkeypatch.setattr(fp, "read_articles", lambda *a: {})
        monkeypatch.setattr("tarnow_events.ai.gemini", lambda s: FakeAi(lambda p, img: {"needs_image": False, "events": [PARTY]}))
        source.settings.cache_dir.joinpath(fp.STORE).unlink(missing_ok=True)
        (e,) = source.fetch()
        return e
    e = read(REPORT)
    assert e.image is None and not e.images and "rdn.pl" not in str(e.sources) and not e.source_texts
    assert e.description == PARTY["description"] and e.source.url.endswith("/posts/pfbid1")
    e = read("https://rdn.pl/491701/gwiazda-wieczoru-bedzie-zespol-mono-poznalismy-program-zabawy/")
    assert e.image == "https://scontent/petardy.png" and "rdn.pl" in str(e.sources) and e.source_texts
