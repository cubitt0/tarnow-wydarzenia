"""Siren tests and the citizens' budget in Informacje: editions side by side, winners, stages, their addresses."""
import json
import re
from datetime import datetime

import pytest

from tarnow_events.informacje import fetch, miasto, site
from tarnow_events.models import TZ

NOW = datetime(2026, 12, 26, 12, tzinfo=TZ)
CFG = {"news": [{"id": "rdn", "name": "RDN", "url": "https://rdn.pl"}],
       "miasto": {"aktualnosci": "https://www.tarnow.pl/Miasto", "budzet": "https://bo.tarnow.pl/"}}

CALENDAR = ('<html><head><meta charset="utf-8"><title>K</title><meta name="description" content="k"><link rel="canonical" href="https://x.pl/">'
            '<script id="info-head"></script></head><body><section class="static-list" aria-label="k">lista</section></body></html>')


class AI:
    def __init__(self, answers=None, left=99):
        self.answers, self.left, self.asked = answers or {}, left, []

    def info_budget_left(self):
        return self.left > 0

    def ask_info(self, prompt, schema):
        self.left -= 1
        if schema is miasto.NAMES_SCHEMA:
            return {"items": []}
        title = re.search(r"(?m)^Tytuł: (.*)$", prompt)[1]
        self.asked.append(title)
        return self.answers.get(title)


@pytest.fixture
def run(tmp_path, monkeypatch):
    def go(texts=(), answers=None, now=NOW, official=None, left=99, cfg=CFG):
        monkeypatch.setattr(fetch, "news_search", lambda s, w, since: (list(texts), True))
        monkeypatch.setattr(miasto, "city_texts", lambda *a: [])
        monkeypatch.setattr(miasto, "budget_site", lambda url: official or {})
        ai = AI(answers, left)
        return miasto.City(tmp_path, ai, now, cfg).run(), ai
    return go


def text(title, day, body="", url=None, kind="news"):
    return fetch.Text(url or "https://rdn.pl/" + str(abs(hash(title))), day, title, body or title + " Tarnów", "rdn", "RDN", kind)


def test_seed_editions_and_winners(run):
    data, _ = run()
    assert [e["slug"] for e in data["budzet"]] == ["budzet-obywatelski/2027", "budzet-obywatelski/2026"]
    e27, e26 = data["budzet"]
    won = [p for p in e27["projects"] if p.get("s") == "tak"]
    assert [sum(p["g"] == g for p in won) for g in ("duze", "male")] == [6, 8]
    assert sum(p["k"] for p in won) <= e27["pool"]
    assert [p["kod"] for p in e27["projects"] if p.get("s") == "czeka"] == ["17", "10"]  # 1 mln no longer fits, 400 tys. does
    assert all(p.get("sn") for p in e27["projects"] if p.get("s"))
    assert sum(p.get("s") == "tak" for p in e26["projects"]) == 8 and sum(p["v"] for p in e26["projects"]) == 13443


def test_a_new_edition_gets_its_own_page_and_the_old_one_stays(run):
    before, _ = run()
    t = text("Rusza Budżet Obywatelski Tarnowa 2028", "2027-06-20")
    ans = {t.title: {"topic": "budzet", "why": "", "edition": 2028, "submit_from": "2027-06-28", "submit_to": "2027-07-27", "pool": 6000000,
                     "vote_from": "2026-10-14"}}  # a date of another year is not taken
    after, _ = run([t], ans, datetime(2027, 6, 29, 12, tzinfo=TZ))
    assert [e["year"] for e in after["budzet"]] == [2028, 2027, 2026]
    assert "vote_from" not in after["budzet"][0] and miasto.phase(after["budzet"][0], "2027-06-29") == "zgl"
    assert after["budzet"][1:] == before["budzet"]


def test_the_budget_site_moving_on_keeps_what_it_said(run):
    row = {"g": "duze", "v": 9, "k": 500000, "kod": "1", "n": "Nowy projekt"}
    a, _ = run(official={"2028": {"projects": [row], "voters": 10}}, now=datetime(2027, 11, 2, tzinfo=TZ))
    b, _ = run(official={"2029": {"submit_to": "2028-07-20"}}, now=datetime(2028, 6, 1, tzinfo=TZ))
    assert [e["year"] for e in b["budzet"]] == [2029, 2028, 2027, 2026] and b["budzet"][1] == a["budzet"][0]


def test_an_edition_without_a_date_has_no_page(run):
    t = text("Budżet Obywatelski Tarnowa 2028 w planach", "2027-02-01")
    data, _ = run([t], {t.title: {"topic": "budzet", "why": "", "edition": 2028, "pool": 6000000}}, datetime(2027, 2, 1, tzinfo=TZ))
    assert data["budzet"][0]["year"] == 2027


def test_sirens_from_a_notice(run):
    t = text("W środę zawyją syreny", "2027-01-18", "Tarnów. Test syren w środę.")
    other = text("Syreny w Nowym Sączu", "2027-01-18", "Syreny")
    ans = {t.title: {"topic": "syreny", "why": "", "tests": [{"d": "2027-01-20", "from": "10:00", "to": "12:00", "where": "tarnow", "what": "Test syren."}]},
           other.title: {"topic": "syreny", "why": "", "tests": [{"d": "2027-01-21", "where": "inne", "what": "Test"}]}}
    data, ai = run([t, other], ans, datetime(2027, 1, 18, 12, tzinfo=TZ))
    s = data["syreny"]
    assert s["tests"][0] == {"d": "2027-01-20", "from": "10:00", "to": "12:00", "where": "tarnow", "what": "Test syren.", "ogl": "2027-01-18"}
    assert [x["title"] for x in s["timeline"]][0] == t.title and other.title not in [x["title"] for x in s["timeline"]]
    assert miasto.tiles(data, "2027-01-18") == miasto.tiles(data, "2027-01-21") == 1 + bool(data.get("budzet"))  # always there
    _, again = run([t, other], ans, datetime(2027, 1, 19, tzinfo=TZ))
    assert again.asked == []  # each text once


def test_owner_corrections_and_no_ai(run):
    cfg = {**CFG, "miasto": {"ustaw": {2027: {"chosen_large": 6}}, "testy": [{"d": "2027-01-05", "from": "9:00", "to": "10:00"}], "usun_testy": ["2026-06-19"]}}
    data, _ = run([text("Budżet obywatelski w Tarnowie", "2026-12-20")], left=0, cfg=cfg)
    assert not [p for p in data["budzet"][0]["projects"] if p.get("s") == "czeka"]
    assert [t["d"] for t in data["syreny"]["tests"]] == ["2027-01-05", "2026-11-25", "2026-07-21"]


@pytest.mark.parametrize("day, expected", [("2026-06-01", "przed"), ("2026-07-01", "zgl"), ("2026-08-01", "ocena"), ("2026-10-20", "glos"),
                                           ("2026-10-28", "liczenie"), ("2026-10-29", "wyniki")])
def test_stages(day, expected):
    e = {k: v for k, v in miasto.load_seed()["budzet"]["2027"].items() if k != "projects"}
    assert miasto.phase(e, day) == expected


def test_budget_site_pages():
    page = ("<h2>WYNIKI GŁOSOWANIA</h2><p>Budżet Obywatelski Miasta Tarnowa na 2028 rok</p><p>Głosowało łącznie: 1 234 osób</p>"
            "<p><b>Projekty&nbsp;Duże</b></p><table><tr><td>Lp</td><td>Głosów</td><td>Kwota</td><td>Kod</td><td>Tytuł</td></tr>"
            "<tr><td>1</td><td>977</td><td>1 000 000,00 zł</td><td>9</td><td>Boisko</td></tr></table>"
            "<p>Projekty Małe</p><table><tr><td>1</td><td>80</td><td>25 000,50</td><td>32</td><td>Parasolki.</td></tr></table>"
            "Lista projektów dopuszczonych<table><tr><td>1</td><td>5</td><td>1,00</td><td>3</td><td>Inny</td></tr></table>")
    year, got = miasto.parse_results(page)
    assert year == 2028 and got["voters"] == 1234
    assert got["projects"] == [{"g": "duze", "v": 977, "k": 1000000, "kod": "9", "n": "Boisko"}, {"g": "male", "v": 80, "k": 25000, "kod": "32", "n": "Parasolki"}]
    year, got = miasto.parse_timetable("<table><tr><td>1</td><td>Zgłaszanie projektów do Budżetu na 2028 rok</td><td>od 28 czerwca do 27 lipca</td></tr>"
                                       "<tr><td>2</td><td>Głosowanie na projekty</td><td>od 14 do 27 października</td></tr></table>")
    assert year == 2028 and got == {"submit_from": "2027-06-28", "submit_to": "2027-07-27", "vote_from": "2027-10-14", "vote_to": "2027-10-27"}


def test_pages_and_sitemap(run, tmp_path):
    city, _ = run()
    data = {"updated": NOW.isoformat(), "items": [], "done": [], "all": [], "miasto": city}
    calendar = CALENDAR
    out = tmp_path / "public"
    out.mkdir()
    assets = site.write_assets(out, data)
    urls = site.write_pages(out, "https://x.pl", data, assets, calendar)
    assert [u[0] for u in urls] == ["https://x.pl/informacje/utrudnienia/", "https://x.pl/informacje/", "https://x.pl/informacje/syreny/", "https://x.pl/informacje/budzet-obywatelski/2027/",
                                    "https://x.pl/informacje/budzet-obywatelski/2026/"]
    for u in urls:
        assert (out / u[0].removeprefix("https://x.pl/") / "index.html").exists()
    latest = (out / "informacje/budzet-obywatelski/index.html").read_text()
    assert latest == (out / "informacje/budzet-obywatelski/2027/index.html").read_text()
    assert 'rel="canonical" href="https://x.pl/informacje/budzet-obywatelski/2027/"' in latest
    old = (out / "informacje/budzet-obywatelski/2026/index.html").read_text()
    assert "Budżet Obywatelski Tarnowa 2026: wyniki" in old and "974 głosy, 300 000 zł (wybrany)" in old
    assert [e["year"] for e in json.loads((out / "informacje.json").read_text())["budzety"]] == [2027, 2026]


def test_seed_is_whole():
    seed = json.loads(miasto.SEED.read_text())
    for rec in (seed["syreny"], *seed["budzet"].values()):
        assert all(re.match(r"https://", t["u"]) and re.fullmatch(r"\d{4}-\d\d-\d\d", t["d"]) for t in rec["timeline"])


def test_past_editions_come_back_from_our_own_site(run, tmp_path, monkeypatch):
    """The city's site shows one edition at a time: with the build's cache lost, a past one is only on our pages."""
    row = {"g": "duze", "v": 9, "k": 500000, "kod": "1", "n": "Nowy projekt"}
    before, _ = run([t := text("Wyniki budżetu obywatelskiego 2028", "2027-11-01")], {t.title: {"topic": "budzet", "why": "", "edition": 2028, "voters": 10}},
                    official={"2028": {"projects": [row], "vote_to": "2027-10-27"}}, now=datetime(2027, 11, 2, tzinfo=TZ))
    asked = []

    def get(url, **kw):
        asked.append(url)
        return type("R", (), {"json": lambda self: json.loads(json.dumps({"budzety": before["budzet"]}))})()
    monkeypatch.setattr(miasto.http, "get", get)
    day = datetime(2030, 10, 1, tzinfo=TZ)
    (tmp_path / "new").mkdir()
    city = miasto.City(tmp_path / "new", AI({}, 0), day, CFG)
    city.recover("https://x.pl/")
    assert asked == ["https://x.pl/informacje.json"] and city.editions() == before["budzet"]  # three years on, nothing is missing
    city.save()
    again = miasto.City(tmp_path / "new", AI({}, 0), day, CFG)
    again.recover("https://x.pl/")
    assert len(asked) == 1 and again.editions() == before["budzet"]  # once


def test_articles_are_searched_three_years_back_but_never_before_2026(tmp_path):
    since = lambda *a: miasto.City(tmp_path, AI({}, 0), datetime(*a, tzinfo=TZ), CFG).since.date().isoformat()  # noqa: E731
    assert since(2026, 12, 26) == since(2028, 6, 1) == "2026-01-01" and since(2030, 1, 5) == "2027-01-03"


def test_siren_page_icons_are_in_its_font():
    from tarnow_events.informacje import site
    names = site.icons((site.WEB / "informacja.js").read_text(encoding="utf-8"))
    assert {"play_arrow", "stop", "timer", "hearing", "checklist", "check_circle", "notification_important"} <= names
