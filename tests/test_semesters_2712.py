"""Schools for adults: one event per programme, on the first day of the next first semester (sources/semesters.py)."""

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import http
from tarnow_events.config import SourceConfig
from tarnow_events.dedup import deduplicate
from tarnow_events.sources.semesters import CosinusSource, ZakSemestersSource, groups, next_start

TODAY = date(2026, 12, 27)
PLACE = {"name": "Szkoła", "address": "ul. Wałowa 3", "town": "Tarnów"}
DAYS = {"2026-09-01": {"1": {"1": ["2026-09-05", "2027-01-17"]}, "3": {"1": ["2026-09-05"]}},
        "2027-03-01": {"1": {"1": ["2027-02-06", "2027-02-07", "2027-06-20"]}, "2": {"1": ["2027-02-05"]}}}


def item(title, group="Szkoły", mode="NON-STATIONARY", crm="201", **more):
    return {"title": title, "slug": f"kierunek-{crm}", "crm_id": crm, "locationCrmId": "33", "link": "https://szkola.pl/nie-ma", "description": "O kierunku.",
            "category": {"group": {"name": group}}, "studyMode": {"key": mode, "label": "Zaoczny"}, "studyTime": 2, "studyTimeUnit": "Y",
            "pricing": {"basePrice": 0, "info": "mies."}, **more}


def zak(tmp_path=None):
    cfg = SourceConfig(id="z", name="Z", type="zak_semesters", url="https://api.szkola.pl", town="Tarnów", category="kursy",
                       location=PLACE, options={"place": "x", "groups": ["Szkoły", "Kursy specjalistyczne"],
                                                      "sitemap": "https://szkola.pl/sitemap.xml", "follow": "/oferta/"})
    return ZakSemestersSource(cfg, SimpleNamespace(cache_dir=tmp_path))


def test_the_next_first_semester_not_one_already_running():
    autumn, late = [date(2026, 9, 5), date(2027, 1, 17)], [date(2027, 1, 9)]
    assert next_start([autumn, late], TODAY) is None  # another group's January meeting is no new intake
    spring = [date(2027, 2, 6), date(2027, 6, 20)]
    assert next_start([autumn, late, spring], TODAY) == (spring[0], spring[1])
    assert next_start([autumn + spring], TODAY) == (spring[0], spring[1])  # both half-years on one list
    assert next_start([spring], date(2027, 2, 7)) is None


def test_a_school_and_a_course():
    ev = zak()._event(item("Technik administracji"), DAYS, TODAY)
    assert (ev.title, ev.start.date(), ev.end, ev.price) == ("Technik administracji – początek nauki", date(2027, 2, 6), None, None)
    assert "tryb zaoczny." in ev.description and "Nauka trwa 2 lata." in ev.description and "06.02.2027–20.06.2027" in ev.description
    course = zak()._event(item("Stylistka paznokci", "Kursy specjalistyczne", pricing={"basePrice": 229, "info": "mies. "}), DAYS, TODAY)
    assert (course.title, course.price) == ("Kurs: Stylistka paznokci", "229 zł miesięcznie")


def test_only_in_person_programmes_with_a_schedule(tmp_path, monkeypatch):
    offer = [item("Technik BHP", crm="1"), item("Kadry", crm="2", mode="ONLINE-VIDEO"), item("Masaż", "Kursy krótkie", crm="3"), item("Florysta", crm="4")]
    begin = datetime.now().date() + timedelta(days=200)

    def get(url, params=None, **_):
        if url.endswith("/products"):
            return SimpleNamespace(json=lambda: {"data": offer})
        if url.endswith("sitemap.xml"):
            return SimpleNamespace(text="<loc>https://szkola.pl/leksykon/kierunek-1</loc><loc>https://szkola.pl/oferta/kierunek-1</loc>")
        assert params["study"] in ("1", "4")
        if params["study"] == "4":
            raise httpx.HTTPStatusError("404", request=None, response=SimpleNamespace(status_code=404))
        return SimpleNamespace(json=lambda: {"x": {"1": {"1": [begin.isoformat()]}}})
    monkeypatch.setattr(http, "get", get)
    [ev] = zak(tmp_path).fetch()
    assert (ev.title, ev.all_sources()[0].url) == ("Technik BHP – początek nauki", "https://szkola.pl/oferta/kierunek-1")


def test_programmes_that_begin_on_one_day_stay_apart():
    names = ["Technik administracji", "Technik bezpieczeństwa i higieny pracy (Technik BHP)", "Technik sterylizacji medycznej",
             "Technik usług kosmetycznych", "Opiekun medyczny", "Technik masażysta", "Opiekunka dziecięca", "Terapeuta zajęciowy",
             "Liceum ogólnokształcące dla dorosłych"]
    evs = [zak()._event(item(n, crm=str(i)), DAYS, TODAY) for i, n in enumerate(names)]
    assert len(deduplicate(evs, {})) == len(names)


def cell(name, *cards):
    return (f'<tr><td><div class="SemestrHeader">Szkoła - {name} - A</div><ul class="TermsList">' + "".join(
        f'<li class="TermItem"><div class="month">m</div><div class="year">{y}</div><div class="from">od: {a}</div><div class="to">do: {b}</div></li>'
        for y, a, b in cards) + "</ul></td></tr>")


def test_cosinus_cards_and_form(monkeypatch):
    html = "<table>" + cell("Semestr 1", (2026, "04-09", "10-09")) + cell("Semestr 1") + cell("Semestr 2", (2026, "05-09", "06-09")) + "</table>"
    assert groups(html) == [[date(2026, 9, 4)]]
    y = datetime.now().year + 1
    town = ('<form><select name="dnn$ctr7$TerminarzZjazdowOpenSelect$ddl" id="dnn_ctr7_TerminarzZjazdowOpenSelect_ddl"><option value="0">Wybierz</option>'
            '<option value="3">Florysta</option><option value="4">Podolog</option></select><a href="https://c.pl/tarnow/florysta">Florysta</a></form>')
    pages = {"https://c.pl/tarnow": town, "https://c.pl/tarnow/florysta": '<meta name="description" content="O florystyce.">',
             "https://c.pl/tarnow/ctl/Edit/mid/7/Dir/3?City=Tarnów&popUp=true": f"<table>{cell('Semestr 1', (y, '06-02', '07-02'), (y, '20-02', '21-02'))}</table>",
             "https://c.pl/tarnow/ctl/Edit/mid/7/Dir/4?City=Tarnów&popUp=true": f"<table>{cell('Semestr 1')}</table>"}
    monkeypatch.setattr(http, "get", lambda url, **_: SimpleNamespace(text=pages[url]))
    cfg = SourceConfig(id="c", name="C", type="cosinus", url="https://c.pl/tarnow", town="Tarnów", category="kursy", location=PLACE)
    [ev] = CosinusSource(cfg, SimpleNamespace(cache_dir=None)).fetch()
    assert (ev.title, ev.start.date(), ev.all_sources()[0].url) == (
        "Florysta – początek nauki", date(y, 2, 6), "https://c.pl/tarnow/florysta")
    assert "O florystyce." in ev.description
    pages["https://c.pl/tarnow"] = "<p>Przerwa techniczna</p>"
    with pytest.raises(ValueError):
        list(CosinusSource(cfg, SimpleNamespace(cache_dir=None)).fetch())
