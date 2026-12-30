"""Contests' last days (user, 29.12.2026): "do końca tego tygodnia" of a post of Thursday 24.12, a deadline only on the
page the text links, one closed a month ago, one for a school's own pupils."""
from datetime import date, datetime, timedelta

import pytest

from tarnow_events import contest, dedup, images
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


@pytest.mark.parametrize("title, c, none", [
    ("Głosowanie na najpiękniejszą dekorację", {"pr": "Tytuł najpiękniejszej dekoracji", "task": "Zagłosuj na ulubioną dekorację za pomocą wybranej reakcji"}, True),
    ("Zbiórka na leczenie Julii", {"pr": "Wsparcie leczenia i terapii", "task": "Wpłata na zbiórkę charytatywną lub wysłanie SMS charytatywnego"}, True),
    ("Zagłosuj i wygraj bilety", {"pr": "Dwa bilety do kina", "task": "Zagłosuj na ulubioną dekorację"}, False),
    ("Tarnów Pełen Blasku", {"pr": "Tytuł najpiękniejszego balkonu", "task": "Zgłoś swój przystrojony balkon"}, False),
    ("Konkurs charytatywny", {"pr": "Koszulka z podpisami", "task": "Wpłata na zbiórkę i losowanie"}, False),
])
def test_a_poll_and_a_collection_are_no_contests(title, c, none):
    e = made(title=title)
    e.contest = c
    assert contest.not_to_enter(e) == ("contest_none" if none else None)


def test_a_handle_opens_its_instagram_profile():
    e = made(url="https://www.facebook.com/salon/posts/1")
    assert contest.social(e, "photo_camera", "@glamour_beauty_tarnow") == ["@glamour_beauty_tarnow", "https://www.instagram.com/glamour_beauty_tarnow/", "Na Instagramie"]
    assert contest.social(e, "photo_camera", "zaobserwuj profil") == ["zaobserwuj profil"]


@pytest.mark.parametrize("one, other, text, same", [
    ("Konkurs: podwójne zaproszenie na spektakl „Prawda”", "Konkurs: podwójna wejściówka na koncert Małe TGD", "koncert „Prawdziwe Święta”", False),
    ("Konkurs: podwójne zaproszenie na spektakl „Prawda”", "Konkurs: podwójne zaproszenie na spektakl „Mayday”", "", False),
    ("Konkurs: podwójne zaproszenie na spektakl „Prawda”", "Wygraj podwójne zaproszenie na spektakl „Prawda”", "", True),
    ("Konkurs: podwójne zaproszenie na spektakl „Prawda”", "Konkurs: podwójne zaproszenie", "Do wygrania wejście na spektakl Prawda", True),
    ("Konkurs: podwójne zaproszenie na spektakl „Prawda”", "Konkurs: podwójne zaproszenie", "Do wygrania wejście na koncert", False),
])
def test_two_giveaways_are_one_only_for_the_same_show(one, other, text, same):
    a, b = made("Teatr zaprasza.", title=one), made(text, title=other, url="https://b.pl/1")
    b.source = SourceRef("b", "B", "https://b.pl/1")
    for e, day in ((a, 8), (b, 10)):
        e.start, e.end, e.town, e.lat, e.lon = datetime(2026, 12, 25, tzinfo=TZ), datetime(2027, 1, day, tzinfo=TZ), "Tarnów", 50.0121, 20.9858
    assert len(dedup.deduplicate([a, b], {})) == (1 if same else 2)


def test_entries_end_with_the_results():
    e = made(start=datetime(2026, 12, 25, tzinfo=TZ))
    e.contest = {"pr": "Zaproszenie", "tl": [["2026-12-30", "ogłoszenie wyników"], ["2027-01-03", "spektakl"]]}
    e.end = datetime(2027, 1, 10, tzinfo=TZ)
    contest.end_by_results(e)
    assert contest.deadline(e) == date(2026, 12, 30)
    e.contest["tl"][0][0] = "2027-01-20"
    contest.end_by_results(e)
    assert contest.deadline(e) == date(2026, 12, 30)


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


def test_a_contest_its_article_says_is_over():
    e = made("Zgarnij bilety do kina!")
    contest.assume_end(e)
    contest.end_from_page(e, "AKTUALIZACJA | BILETY ROZDANE\n\nWystarczy zadzwonić pod numer [ROZDANIE ZAKOŃCZONE].")
    assert contest.not_to_enter(e) == "contest_over"
    assert not contest.over("Kto pierwszy, ten lepszy! Bilety trafią do osób, które jako pierwsze się dodzwonią")


def test_an_article_read_again_in_another_batch_is_still_the_events_link():
    from types import SimpleNamespace
    from tarnow_events.sources.rss import RssSource
    title, own = "Quinta Essentia pod choinkę? Kto pierwszy ten lepszy!", "https://debica24.pl/artykul/quinta-n2613363"
    others = [("Szukają inspektora", "https://debica24.pl/artykul/a", "", 1.0), ("Toyotą wjechał w ogrodzenie", "https://debica24.pl/artykul/b", "", 1.0)]
    src = SimpleNamespace(cfg=SimpleNamespace(id="d", url="https://debica24.pl/rss"), _told=set())
    item = {"title": title, "url": "https://debica24.pl/", "start": "2026-12-22", "_links": {o[1] for o in others}}
    assert RssSource._article_url(src, item, [*others, (title, own, "", 2.0)]) == own
    assert RssSource._article_url(src, item, others) == "https://debica24.pl/"


def test_photos_of_yesterday_are_no_picture_of_other_places_events():
    photo, poster = ("https://x/a.jpg", "Może być zdjęciem przedstawiającym 10 osób i ulica"), ("https://x/b.jpg", "Może być grafiką przedstawiającą tekst „TEN TYDZIEŃ”")
    away = [{"title": "Golec", "location_name": "Arena Jaskółka"}, {"title": "Kolędowanie", "location_name": "Katedra"}]
    home = [{"title": "Ninja Mini", "location_name": None}, {"title": "Ninja Kids", "location_name": None}]
    photos = lambda items, *ph: fp.for_its_events({"photos": list(ph)}, items)["photos"]  # noqa: E731
    assert photos(away, photo, poster) == [poster] and photos(away, photo) == []
    assert photos(home, photo) == [photo] and photos(away[:1], photo) == [photo]
    assert photos(away, ("https://x/c.jpg", "")) == [("https://x/c.jpg", "")]  # not known: kept
    # one the AI named: stays with the one place it shows, not with several
    post = {"photos": [photo, ("https://x/d.jpg?oh=2", photo[1])], "sent": [photo[0], "https://x/d.jpg?oh=1"]}
    each = [{**away[0], "picture": 1}, {**away[1], "picture": 2}]
    assert [fp._picture(fp.for_its_events(post, each), i) for i in each] == post["sent"]
    both = [{**i, "picture": 1} for i in away]
    assert [fp._picture(fp.for_its_events(post, both), i) for i in both] == [None, None]
    assert photos([away[0], home[0]], photo) == [photo]  # an unnamed place is the Page's own
    assert photos(away, ("https://x/e.jpg", "May be an image of text")) == [("https://x/e.jpg", "May be an image of text")]
    # from the store, no description: the post's own words tell
    was = {"photos": [("https://x/c.jpg", "")], "text": "🌟 Tak było wczoraj. Jutro zaśpiewa GOLEC UORKIESTRA. Więcej zdjęć ⤵"}
    assert fp.for_its_events(was, away)["photos"] == [] and fp.for_its_events(was, home)["photos"] == was["photos"]
    week = {**was, "text": "Ten tydzień w Tarnowie: 6 pomysłów na wyjście"}
    assert fp.for_its_events(week, away)["photos"] == was["photos"]


def test_the_proxys_copy_is_read_as_soon_as_it_comes(tmp_path, monkeypatch):
    """The site gave the build an empty page before the copy came: "no text" stood for 20 hours."""
    import httpx
    page = "<html><head><title>Konkurs fotograficzny: Migawki Starówki</title></head><body><main><article><h1>Konkurs fotograficzny: Migawki Starówki" \
           "</h1><p>" + "Konkurs ma charakter otwarty i skierowany jest do wszystkich sympatyków Osiedla. " * 5 + "</p><p>Prace należy nadsyłać " \
           "w terminie do 30 listopada 2026 r.</p></article></main></body></html>"
    asked, here = [], []
    monkeypatch.setattr(images.http, "_on_proxied_host", lambda url: "tck.pl" in url)
    monkeypatch.setattr(images.http, "proxy_has", lambda url: bool(here))
    monkeypatch.setattr(images.http, "get", lambda url, **kw: asked.append(url) or httpx.Response(200, text=page if here else "<html></html>", request=httpx.Request("GET", url)))

    def build():
        e = made("Ruszyła piąta edycja konkursu.")
        contest.assume_end(e)
        images.enrich_images([e], tmp_path, set())
        return e
    assert contest.open_ended(build())
    here.append(1)
    assert contest.deadline(build()) == date(2026, 11, 30)
    n = len(asked)
    build()
    assert len(asked) == n  # once


@pytest.mark.parametrize("text, days", [
    ("Kto pierwszy ten lepszy!", 2), ("Kto pierwszy, ten lepszy", 2),
    ("Osoba, która jako pierwsza skomentuje post na profilu, otrzyma płytę", 2),
    ("Bilety trafią do osób, które jako pierwsze się dodzwonią", 2), ("Pierwsze 5 osób, które napiszą do nas, dostanie bilet", 2),
    ("Pierwsza nagroda: 500 zł", 14), ("Pierwszych 50 osób otrzyma koszulkę", 14), ("O przyjęciu decyduje kolejność zgłoszeń", 14),
    ("Wyniki jako pierwsi zobaczycie na naszym profilu", 14),
])
def test_a_giveaway_to_whoever_is_first_goes_after_two_days(text, days):
    e = made(text, title="Zgarnij bilety")
    contest.assume_end(e)
    assert contest.open_ended(e) and contest.deadline(e) == date(2026, 12, 27) + timedelta(days=days)


def test_a_first_come_giveaway_with_a_last_day_keeps_it():
    e = made("Kto pierwszy, ten lepszy! Zgłoszenia do 30.12.2026", title="Zgarnij bilety")
    contest.assume_end(e)
    assert contest.deadline(e) == date(2026, 12, 30) and not contest.open_ended(e)
