"""Trips and pilgrimages: their own category, off by default on the calendar, placed where they leave from."""

from datetime import datetime

from tarnow_events.categorize import categorize, is_trip_title
from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import depart_from

D9 = datetime(2026, 12, 9, 7, 0, tzinfo=TZ)
KAPLANOWKA = {"name": "Stara Kapłanówka (zbiórka PTTK)", "address": "al. Matki Bożej Fatimskiej", "town": "Tarnów"}


def ev(title, src="a", desc=None, cats=None, town="Tarnów", start=D9):
    e = Event(title=title, start=start, town=town, lat=50.0121, lon=20.9858, source=SourceRef(src, src, f"https://{src}.pl/x"))
    e.description = desc
    e.categories = cats or ["inne"]
    return e


def test_trip_titles():
    for t in ("Sabat na Babiej Górze - wycieczka dla seniorów", "Pagóry dla Seniora IX: sabat na Babiej Górze",
              "„Pa” – góry dla Seniora: Sabat na Babiej Górze", "Piesza pielgrzymka z Tarnowa do Odporyszowa",
              "XXXVII Małopolski Złaz Patriotyczno-Turystyczny", "Rajd pieszy szlakiem legionistów"):
        assert is_trip_title(t), t
    for t in ("Rajd Barbórka", "Koncert Golec uOrkiestra", "Spacer z przewodnikiem po Starówce"):
        assert not is_trip_title(t), t


def test_trip_is_only_a_trip():
    e = ev("Rajd górski Krempna – wycieczka", cats=["sport"])
    categorize(e, "inne", from_source=True)
    assert e.categories == ["wycieczki"]


def test_trip_word_in_the_description_does_not_make_a_trip():
    # A concert mentioning a school trip must not be hidden behind a filter that is off by default.
    e = ev("Koncert kolęd", desc="Po koncercie wycieczka uczniów do muzeum.")
    categorize(e, "inne", from_source=False)
    assert e.categories == ["koncerty"]


def test_trip_source_category_wins():
    e = ev("Kulig w Regietowie", src="pttk")
    categorize(e, "wycieczki", from_source=False)
    assert e.categories == ["wycieczki"]


def test_merged_trip_stays_a_trip():
    a = ev("Pagóry dla Seniora IX: sabat na Babiej Górze", src="pttk", cats=["wycieczki"])
    b = ev("Pagóry dla Seniora IX: sabat na Babiej Górze", src="twoje-miasto", cats=["sport", "spotkania"])
    out = deduplicate([a, b], {})
    assert len(out) == 1 and out[0].categories == ["wycieczki"]


def test_trip_is_placed_where_it_leaves_from():
    e = ev("Kulig w Bieszczadach", town="Cisna", desc="Kulig z pochodniami.")
    e.location_name = "Karczma Bieszczadzka"
    depart_from(e, KAPLANOWKA)
    assert (e.town, e.location_name, e.lat) == ("Tarnów", KAPLANOWKA["name"], None)
    assert "Cel: Karczma Bieszczadzka, Cisna" in e.description


def test_meeting_point_in_tarnow_stays():
    e = ev("Pagóry dla Seniora")
    e.location_name = "Stara Kapłanówka, al. MB Fatimskiej"
    depart_from(e, KAPLANOWKA)
    assert e.location_name == "Stara Kapłanówka, al. MB Fatimskiej" and e.lat == 50.0121


# ── Trip sources added 10.12.2026: they must leave from Tarnów and be trips only ──

def _sources():
    from pathlib import Path

    from tarnow_events.config import load_sources
    return {c.id: c for c in load_sources(Path(__file__).resolve().parent.parent / "sources.yaml")}


def test_new_trip_sources_are_trips_only_and_leave_from_tarnow():
    src = _sources()
    for sid in ("iter-pielgrzymki", "pttk-azoty", "pzerii-tarnow", "utw-akademia", "ipa-tarnow"):
        c = src[sid]
        assert c.category == "wycieczki" and c.options.get("trips"), sid
        assert c.location["town"] == "Tarnów" and c.location.get("lat"), sid
    assert int(src["iter-pielgrzymki"].options["max_days"]) > 14  # pilgrimages exempt from the 3-day limit
    assert "max_days" not in src["utw-akademia"].options  # other trips: 3 days at most


def test_trip_must_name_a_meeting_point_in_tarnow():
    import re

    from tarnow_events.sources.rss import text_matches

    rx = re.compile(_sources()["iter-pielgrzymki"].options["only_text"])
    for text in ("Dzień 0: 09.10.2027 Zbiórka uczestników w Tarnowie ok. godz. 21.00. Spotkanie z pilotem",
                 "Wyjazd o godz. 6.30 z parkingu przy KMP w Tarnowie ul. Traugutta 4 autokarem do Szczawnicy.",
                 "Odjazd – godz. 18.00 z ul. Goldhammera, przy Akademii Tarnowskiej",
                 "w sobotę 5 grudnia wyjeżdżamy do Dąbrowy Tarnowskiej z przystanku ul. Goldhammera/AT",
                 "Zbiórka o godzinie 10.00 dnia 21.03.2026 roku na parkingu przy budynku PSP Tarnów"):
        assert text_matches(rx, text), text
    for text in ("Dzień 1: 17.02.2027 Spotkanie uczestników na lotnisku w Krakowie. Odprawa, wylot do Włoch.",
                 "Dojazd uczestników do miejsca noclegowego we własnym zakresie. Spływ Chroberz – Wiślica",
                 "## [ZAPROSZENIE NA SPŁYW KAJAKOWY](https://ipa.tarnow.pl/content/zaproszenie)\nWyjazd w sierpniu",
                 "Szczegóły: Biuro ITER Tarnów, tel. 736 622 333",
                 "Przyjazd do Tarnowa w godzinach nocnych lub nad ranem."):
        assert not text_matches(rx, text), text


def test_ai_category_of_a_trip_source_gives_way():
    # UTW's coach to an opera broadcast: the AI says concerts, the source says trips; only the trip remains.
    e = ev("Puccini na Dzikim Zachodzie – wyjazd do Kina Sokół", src="utw-akademia", cats=["koncerty"])
    categorize(e, "wycieczki", from_source=True)
    assert e.categories == ["wycieczki"]


def test_html_links_reads_every_list_page():
    from tarnow_events.sources.rss import _html_links_feed

    p1 = '<h2><a href="https://ddpt-iter.pl/pielgrzymki/pielgrzymka/685">WŁOCHY</a></h2>'
    p2 = ('<a href="https://ddpt-iter.pl/pielgrzymki/pielgrzymka/634"><img></a>'
          '<a href="https://ddpt-iter.pl/pielgrzymki/pielgrzymka/634">LOURDES</a>'
          '<a href="https://ddpt-iter.pl/pielgrzymki/3">3</a>')
    feed = _html_links_feed([("https://ddpt-iter.pl/pielgrzymki", p1), ("https://ddpt-iter.pl/pielgrzymki/2", p2)],
                            r"ddpt-iter\.pl/pielgrzymki/pielgrzymka/\d+$")
    assert [(e["title"], e["link"][-3:]) for e in feed.entries] == [("WŁOCHY", "685"), ("LOURDES", "634")]
