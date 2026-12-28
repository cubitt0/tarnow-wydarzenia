"""A nationwide school's short courses: one event per course, on its nearest start in our town (sources/zak.py)."""

import json
from datetime import date
from types import SimpleNamespace

from tarnow_events.config import SourceConfig
from tarnow_events.dedup import titles_match
from tarnow_events.sources.zak import ZakSource, editions, parse

URL = "https://szkola.pl/kursy/stacjonarne/masaz"
CFG = SourceConfig(id="s", name="S", type="zak", url="https://szkola.pl/sitemap.xml", town="Tarnów", category="kursy",
                   location={"name": "Szkoła", "address": "ul. Wałowa 3", "town": "Tarnów"})
STARTS = [{"startDate": "2027-01-16", "endDate": "2027-01-29", "price": 599, "hours": 20},
          {"startDate": "2027-01-09", "endDate": "2027-01-22", "price": 599, "hours": 20}]


def page(towns, title="Masaż tkanek głębokich", mode="Stacjonarny"):
    data = json.dumps({"data": [{"locationId": "x", "locationName": t, "editions": e} for t, e in towns.items()]},
                      ensure_ascii=False, separators=(",", ":"))
    cut = len(data) // 2  # the site cuts its data anywhere
    push = "".join(f"<script>self.__next_f.push({json.dumps([1, d], ensure_ascii=False)})</script>"
                   for d in (data[:cut], data[cut:]))
    return (f"<html><body><main><h1>{title}</h1><p>Tryb nauczania: <b>{mode}</b></p><p>Kurs jest dla osób, które chcą poznać techniki pracy z tkankami "
            f"głębokimi i powięzią.</p><p>Zapisz się</p></main>{push}</body></html>")


def source():
    return ZakSource(CFG, SimpleNamespace(cache_dir=None))


def test_only_our_towns_starts_nearest_first():
    html = page({"Tarnowskie Góry": [{"startDate": "2027-01-02"}], "Tarnów": STARTS})
    assert [e["startDate"] for e in editions(html, "Tarnów")] == ["2027-01-09", "2027-01-16"]
    assert editions(page({"Kraków": STARTS}), "Tarnów") == []


def test_one_event_on_the_nearest_start_with_the_later_ones_named():
    course = parse(page({"Tarnów": STARTS}), URL, "Tarnów")
    ev = source()._event(course, URL, date(2026, 12, 27))
    assert (ev.title, ev.start.date(), ev.all_day, ev.price) == ("Kurs: Masaż tkanek głębokich", date(2027, 1, 9), True, "599 zł")
    assert "tkankami głębokimi" in ev.description and "Kolejne terminy rozpoczęcia: 16.01.2027." in ev.description
    assert source()._event(course, URL, date(2027, 1, 10)).start.date() == date(2027, 1, 16)  # the first one has begun


def test_no_start_no_event():
    assert source()._event(parse(page({"Tarnów": []}), URL, "Tarnów"), URL, date(2026, 12, 27)) is None
    assert source()._event(parse(page({"Tarnów": STARTS}), URL, "Tarnów"), URL, date(2027, 2, 1)) is None


def test_a_one_day_course_has_no_end():
    one = [{**STARTS[1], "hours": 8}]
    assert source()._event(parse(page({"Tarnów": one}), URL, "Tarnów"), URL, date(2026, 12, 27)).end is None


def test_a_weekend_course_is_listed_and_an_online_one_is_not():
    year = [{"startDate": "2027-02-06", "endDate": "2028-01-30", "price": None, "hours": None}]

    def of(mode):
        return source()._event(parse(page({"Tarnów": year}, mode=mode), URL, "Tarnów"), URL, date(2026, 12, 27))
    ev = of("Zaoczny")  # a year long: its end only in the text, or the pipeline would drop it as a season's group
    assert ev.end is None and "Kurs zaoczny." in ev.description and "Zajęcia do 30.01.2028." in ev.description
    assert of("Online + Video") is None


def test_courses_of_two_languages_are_two_courses():
    assert not titles_match("Kurs maturalny z języka angielskiego", "Kurs maturalny z języka polskiego", inflected=False)
    assert titles_match("Kurs maturalny z języka angielskiego", "Kurs maturalny z języka angielskiego – Żak")
    assert titles_match("Język angielski dla dzieci", "Języka angielskiego dla dzieci")
