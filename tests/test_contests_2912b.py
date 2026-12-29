"""Contests' last days (user, 29.12.2026): "do końca tego tygodnia" of a post of Thursday 24.12, a deadline only on the
page the text links, one closed a month ago, one for a school's own pupils."""
from datetime import date, datetime, timedelta

import pytest

from tarnow_events import contest, images
from tarnow_events.models import TZ, Event, SourceRef, with_weekday
from tarnow_events.sources import facebook_posts as fp
from test_contests_2912 import wall_of
from test_facebook_posts import NOW, FakeAi, source, story  # noqa: F401

THU = date(2026, 12, 24)


@pytest.mark.parametrize("text, last", [
    ("Na odpowiedzi czekamy do końca tego tygodnia!", date(2026, 12, 27)),
    ("Czekamy na Wasze komentarze do końca przyszłego tygodnia", date(2027, 1, 3)),
    ("Zabawa trwa do niedzieli", date(2026, 12, 27)), ("Konkurs trwa do czwartku", date(2026, 12, 31)),
    ("Zgłoszenia do jutra", date(2026, 12, 25)), ("Zgłoszenia do końca miesiąca", date(2026, 12, 31)),
    ("Prace przyjmujemy do końca stycznia", date(2027, 1, 31)),
    ("Zgłoszenia są przyjmowane do poniedziałku 11 stycznia.", date(2027, 1, 11)),
    ("Prace należy nadsyłać w terminie do 30 listopada 2026 r. (do godziny 12:00)", date(2026, 11, 30)),
    ("Zgłaszanie prac na konkurs do 30.11.2026", date(2026, 11, 30)),
    # no deadline: what the prize is good for, opening hours, a date without its year long gone
    ("Trening do zrealizowania do końca roku", None), ("Konkurs! Voucher ważny do końca stycznia", None),
    ("Czekamy na zgłoszenia od poniedziałku do piątku", None), ("Zgłoszenia do 30 listopada", None),
    ("Zapraszamy do udziału w konkursie", None), ("", None),
])
def test_the_last_day_a_text_says(text, last):
    assert contest.said_end(text, THU) == last


def made(text="", start=datetime(2026, 12, 27, tzinfo=TZ), title="Konkurs fotograficzny: Migawki starówki", url="https://tck.pl/wydarzenia/500,x"):
    return Event(title=title, start=start, all_day=True, categories=["konkursy"], description=text, source=SourceRef("szkola", "Szkoła", url))


def test_the_words_of_its_text_end_a_contest():
    e = made("Na odpowiedzi organizatorzy czekają do końca tego tygodnia.", datetime(2026, 12, 24, tzinfo=TZ))
    contest.assume_end(e)
    assert contest.deadline(e) == date(2026, 12, 27) and not contest.open_ended(e)


def test_its_own_page_gives_the_last_day(tmp_path, monkeypatch):
    page = """<html><head><title>Konkurs fotograficzny: Migawki Starówki</title></head><body><main><article><h1>Konkurs fotograficzny: Migawki
      Starówki</h1><p>Tarnowskie Centrum Kultury zaprasza do udziału w konkursie. Konkurs ma charakter otwarty i skierowany jest do wszystkich
      sympatyków Osiedla Starówka, którzy wrażliwi są na piękno i dziedzictwo historyczne Osiedla.</p><p>Prace należy nadsyłać w terminie
      do 30 listopada 2026 r. (do godziny 12:00)</p></article></main></body></html>"""
    monkeypatch.setattr(images.http, "get", lambda url, **kw: __import__("httpx").Response(200, text=page, request=__import__("httpx").Request("GET", url)))
    e = made("Ruszyła piąta edycja konkursu.")
    contest.assume_end(e)
    assert contest.open_ended(e)
    images.enrich_images([e], tmp_path, set())
    assert contest.deadline(e) == date(2026, 11, 30) and not contest.open_ended(e) and e.start <= e.end


@pytest.mark.parametrize("text, why", [
    ("Szkolny Konkurs na Najlepszego Polonistę ZSEO poświęcony będzie życiu Gabrieli Zapolskiej", "contest_school"),
    ("Zapraszamy do udziału w konkursie szkolnym na Najlepszego Polonistę", "contest_school"),
    ("Międzyszkolny konkurs recytatorski", None), ("Konkurs szkolny otwarty dla uczniów innych szkół", None),
    ("Uwaga: akcja została zakończona, a wszystkie bilety zostały już rozdane.", "contest_over"),
    ("Konkurs zostanie rozstrzygnięty 5 stycznia", None), ("Po zakończeniu przyjmowania zgłoszeń komisja odwiedzi posesje", None),
])
def test_a_contest_nobody_reading_can_enter(text, why):
    assert contest.not_to_enter(made(text, title="Konkurs")) == why


def test_the_announcement_links_no_event():
    e, other = made(), Event(title="Koncert", start=datetime(2026, 12, 27, 18, tzinfo=TZ), source=SourceRef("szkola", "Szkoła", "https://x.pl"), uid="u1")
    contest.assume_end(e)
    contest.finish([e, other])
    assert e.contest["tl"] == [["2026-12-27", "ogłoszenie", None, 0]]


def test_the_ai_is_told_weekdays():
    assert with_weekday("2026-12-24") == "2026-12-24 (czwartek)" and with_weekday("nieznany (przed 2026-12-24)") == "nieznany (przed 2026-12-24)"


def test_the_article_a_post_links_is_read_with_it(source, monkeypatch):  # noqa: F811
    """RDN's festival: the post says entries are open, its article until when. Answered before without it: asked once more."""
    link, day = "https://rdn.pl/491658/festiwal/", date.today()
    texts, last = [], (day + timedelta(days=9)).isoformat()

    def answer(p, img):
        texts.append(p["text"])
        return {"needs_image": False, "events": [{"title": "Konkurs: festiwal", "start": day.isoformat(), "category": "konkursy",
                                                  "end": last if "poniedziałku" in p["text"] else None}]}
    articles = {}
    monkeypatch.setattr(fp, "read_articles", lambda sid, opts, links, cache: {k: v for k, v in articles.items() if k in links})
    s = story("1", f"Trwają zapisy do festiwalu, zgłoś się! {link}", NOW)
    assert contest.open_ended(_ended(wall_of(source, monkeypatch, FakeAi(answer), s)[0]))
    articles[link] = "Zgłoszenia są przyjmowane do poniedziałku."
    [e] = wall_of(source, monkeypatch, FakeAi(answer), s)
    assert "Zgłoszenia są przyjmowane" in texts[-1] and contest.deadline(e).isoformat() == last
    wall_of(source, monkeypatch, FakeAi(answer), s)
    assert len(texts) == 2


def _ended(e):
    contest.assume_end(e)
    return e


def test_an_article_block_without_share_buttons_is_no_share_box():
    body = "<p>Zgłoszenia są przyjmowane do poniedziałku 11 stycznia, a festiwal odbędzie się w piątek 15 stycznia od godz. 17.00.</p>" * 2
    assert "11 stycznia" in (images.full_text(f'<body><div class="entry-content no-share"><div class="content-inner">{body}</div></div></body>', "auto") or "")
    assert not images.full_text(f'<body><div class="jeg_share_button"><div>{body}</div></div></body>', "auto")
