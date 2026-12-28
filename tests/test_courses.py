"""Courses (kursy): their own category, off by default, an event on the day the course starts."""

from datetime import datetime

from tarnow_events.categorize import categorize, is_course_title, is_junk
from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import COURSE_MAX_DAYS, course_start
from tarnow_events.sources.bur import _sentences, _zl, parse_detail, parse_list, project_only

J18 = datetime(2027, 1, 18, 15, 30, tzinfo=TZ)


def ev(title, src="a", desc=None, cats=None, start=J18, end=None, all_day=False):
    e = Event(title=title, start=start, end=end, all_day=all_day, town="Tarnów", lat=50.0121, lon=20.9858,
              source=SourceRef(src, src, f"https://{src}.pl/x"))
    e.description = desc
    e.categories = cats or ["inne"]
    return e


def test_course_titles():
    for t in ("Kursy pływackie - nauka i doskonalenie", "Kurs florystyczny", "Międzynarodowy Kurs nauczyciela jogi",
              "ŚWIĄTECZNE KURSY INDYWIDUALNE DLA DZIECI", "Szkoła rodzenia – nowa edycja", "Nauka pływania dla dorosłych",
              "Szkolenie dla bibliotek powiatu", "Szkolenia z pierwszej pomocy"):
        assert is_course_title(t), t
    for t in ("Konkurs recytatorski", "Warsztaty ceramiczne",
              "Wykład: kursywa w typografii", "Turniej szachowy"):
        assert not is_course_title(t), t


def test_course_is_only_a_course():
    # TOSiR's news are sport; its swimming course is not a game to watch.
    e = ev("Kursy pływackie - nauka i doskonalenie", src="tosir", cats=["sport"])
    categorize(e, "sport", from_source=True)
    assert e.categories == ["kursy"]


def test_course_source_category_wins_over_the_ai():
    # A dance school's course the AI called "imprezy", a dance course for seniors it called "dzieci"
    for title, ai in (("Bachata od podstaw", "imprezy"), ("Taniec towarzyski I stopień", "sport"),
                      ("Pilates – 8 zajęć", "sport")):
        e = ev(title, src="sunsalsa", cats=[ai])
        categorize(e, "kursy", from_source=True)
        assert e.categories == ["kursy"], title


def test_trip_beats_course():
    e = ev("Kurs narciarski – wyjazd do Białki", cats=["sport"])
    categorize(e, "inne", from_source=True)
    assert e.categories == ["wycieczki"]


def test_a_course_in_the_description_is_not_a_course():
    e = ev("Koncert kolęd", desc="Uczniowie kursu gitary zagrają kolędy.")
    categorize(e, "inne", from_source=False)
    assert e.categories == ["koncerty"]


def test_merged_course_stays_a_course():
    a = ev("Kurs fryzjerski podstawowy", src="bur", cats=["kursy"])
    b = ev("Kurs fryzjerski podstawowy", src="kultura", cats=["spotkania"])
    out = deduplicate([a, b], {})
    assert len(out) == 1 and out[0].categories == ["kursy"]


def test_sign_ups_for_a_course_are_not_junk():
    assert not is_junk("Rekrutacja na kurs fryzjerski")
    assert not is_junk("Nabór do nowej grupy – kurs tańca")
    assert is_junk("Rekrutacja do przedszkoli")


def test_course_is_shown_on_its_first_day():
    e = ev("Kurs fryzjerski podstawowy", desc="Prowadzi: Izba Rzemieślnicza.", end=datetime(2027, 2, 2, tzinfo=TZ))
    assert course_start(e)
    assert e.end is None and e.start == J18
    assert e.description.startswith("Kurs: 18.01–02.02.2027.\n\nProwadzi")
    course_start(e)  # twice (a second build of the same event) adds nothing
    assert e.description.count("Kurs:") == 1


def test_one_day_course_keeps_its_hours():
    end = J18.replace(hour=19)
    e = ev("Kurs SEP", end=end)
    assert course_start(e) and e.end == end and e.description is None


def test_season_long_group_is_no_course():
    e = ev("Pracownia ceramiki", start=datetime(2026, 9, 21, tzinfo=TZ), end=datetime(2027, 6, 20, tzinfo=TZ),
           all_day=True)
    assert not course_start(e)
    term = ev("Pracownia fotograficzna – semestr II", start=datetime(2027, 3, 1, tzinfo=TZ),
              end=datetime(2027, 6, 16, tzinfo=TZ), all_day=True)
    assert course_start(term) and (datetime(2027, 6, 16) - datetime(2027, 3, 1)).days < COURSE_MAX_DAYS


def _card(sid, title, mode, dates, seats):
    return f"""<div data-key="{sid}"><div class="card-body">
      <div class="service"><h3><a href="/wyszukiwarka/uslugi/podglad?id={sid}">{title}</a></h3>
      <div><span>Numer usługi</span> 2026/12/11/1/{sid}</div></div>
      <div class="service-provider"><a class="text-underline d-block my-2" href="/x">GTW Project Spółka z o.o.</a></div>
      <div>350,00 PLN</div><div>brutto</div><div>Tarnów</div><div>Usługa szkoleniowa</div><div>stacjonarna</div>
      <div>{mode}</div><div>11:00 h</div><div>{dates}</div><div>{seats}</div></div></div>"""


def test_bur_cards():
    html = ("<div class='list-view'>" + _card("1", "Podstawowy kurs pierwszej pomocy", "Zajęcia grupowe",
                                               "14.12.2026 do 16.12.2026", "0 / 8 zapisanych uczestników")
            + _card("2", "Pomoc kuchenna", "Zajęcia grupowe", "18.01.2027 do 05.02.2027", "0 zapisanych uczestników")
            + "</div>")
    a, b = parse_list(html)
    assert a == {"id": "1", "title": "Podstawowy kurs pierwszej pomocy", "provider": "GTW Project Spółka z o.o.",
                 "price": "350,00 PLN", "hours": "11:00 h", "mode": "Zajęcia grupowe", "stationary": True,
                 "start": "14.12.2026", "end": "16.12.2026", "seats": (0, 8)}
    assert b["seats"] is None  # GTW's offers without a schedule have no seat limit: dropped
    assert _zl("1 537,50 PLN") == "1537,50 zł" and _zl("6 600,00 PLN") == "6600 zł"


def test_bur_detail():
    html = """<main id="main-page-content">
      <div>Grupa docelowa usługi</div><div>Szkolenie jest skierowane do wszystkich osób, także osób prywatnych.</div>
      <div>Minimalna liczba uczestników</div><div>6</div>
      <div>Data zakończenia rekrutacji</div><div>13-12-2026</div>
      <div>Cel edukacyjny</div><div>Przygotowanie uczestników do reagowania w stanach zagrożenia życia. Drugie zdanie.</div>
      <div>Liczba pozycji harmonogramu: 12</div>
      <div>Data realizacji zajęć</div><div>14-12-2026</div><div>Godzina rozpoczęcia</div><div>13:15</div>
      <div>Adres</div><div>Adres</div><div>ul. Świętej Anny 5</div><div>33-100 Tarnów</div><div>woj. małopolskie</div>
    </main>"""
    d = parse_detail(html)
    assert (d["schedule"], d["first_day"], d["first_time"], d["deadline"], d["street"]) == (
        12, "14-12-2026", "13:15", "13-12-2026", "ul. Świętej Anny 5")
    assert d["goal"].startswith("Przygotowanie uczestników") and not project_only(d["target"])


def test_bur_project_only():
    assert project_only("Usługa adresowana do uczestników projektów współfinansowanych z funduszy europejskich.")
    assert project_only("Usługa dedykowana dla uczestników projektu Kuźnia Kwalifikacji Zawodowych.")
    assert not project_only("Dla każdego; również dla uczestników projektu Małopolski pociąg do kariery.")


def test_bur_goal_sentences():
    assert _sentences("Cel edukacyjny Przygotowanie do zawodu.") == "Przygotowanie do zawodu."
    assert _sentences("Cel edukacyjny naszego szkolenia to zawód.") == "Cel edukacyjny naszego szkolenia to zawód."
    assert len(_sentences("Zdanie pierwsze. " * 40)) <= 350


def test_office_hours_are_no_event_time():
    from tarnow_events.timeinfer import time_candidates
    header = "KURSY I SZKOLENIA TERMINY KURSÓW KONTAKT Poniedziałek - Piątek 7:30 -15:30 +48 735-961-872"
    assert time_candidates(header, bare=False) == []
    assert time_candidates("Godziny Otwarcia Poniedziałek – piątek: 7:30 – 15:30", bare=False) == []
    assert time_candidates("Godziny otwarcia: pn–pt 8–16. Koncert o godz. 18:00", bare=False) == ["18:00"]
    assert time_candidates("Dni otwarte szkoły 10:00–14:00", bare=False) == ["10:00-14:00"]
    assert time_candidates("Kurs trwa w soboty w godz. 9:00-15:00", bare=False) == ["09:00-15:00"]


def test_course_entry_finds_its_course_page():
    from tarnow_events.sources.tribe import course_page
    pages = [(f"https://kursytarnow.pl/{slug}/", text) for slug, text in (
        ("kurs-florystyczny", "Kurs florystyczny kurs florystyczny"),
        ("kurs-kucharz-pomoc-kuchenna", "Kurs kucharz – pomoc kuchenna kurs kucharz pomoc kuchenna"),
        ("kurs-lakiernika-samochodowego", "Kurs lakiernika samochodowego"),
        ("kurs-pedagogiczny", "Kurs pedagogiczny"),
        ("kurs-elektryczny", "Kurs elektryczny"))]
    assert course_page("Kurs florystyczny", pages).endswith("/kurs-florystyczny/")
    assert course_page("Kurs pomoc kuchenna/kucharz", pages).endswith("/kurs-kucharz-pomoc-kuchenna/")
    assert course_page("Kurs pedagogiczny dla instruktorów praktycznej nauki zawodu", pages).endswith("/kurs-pedagogiczny/")
    assert course_page("Kurs fryzjerski", pages) is None  # no page for it: no wrong one either
    assert course_page("Kurs uprawnień SEP", pages) is None
    assert course_page("Warsztaty florystyczne – stroiki bożonarodzeniowe", pages) is None


def test_one_sources_courses_told_apart_by_a_letter():
    from tarnow_events.dedup import titles_match
    assert not titles_match("Kurs kategoria D", "Kurs kategoria C i C+E w Tarnowie", inflected=False)
    assert not titles_match("Kurs tańca dla dorosłych - stopień II", "Kurs tańca dla dorosłych - stopień III",
                            inflected=False)
    assert titles_match("Kurs kategoria D", "Kurs kategoria D w Tarnowie", inflected=False)
