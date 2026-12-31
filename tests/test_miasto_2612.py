"""Siren tests and the citizens' budget in Informacje: editions side by side, winners, stages, their addresses."""
import json
import re
from datetime import datetime
from types import SimpleNamespace

import pytest

from tarnow_events import przetargi
from tarnow_events.informacje import fetch, miasto, realizacja, site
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
        if schema is realizacja.WORDS_SCHEMA:
            return {"items": [{"kod": k, "szukaj": ["plac zabaw", "x"]} for k in re.findall(r"(?m)^(\d+): ", prompt)]}
        if schema is realizacja.ABOUT_SCHEMA:
            self.judged = [*getattr(self, "judged", []), re.search(r"(?m)^Tytuł: (.*)$", prompt)[1]]
            return {"items": [{"nr": int(n), "cytat": quote} for name, quote in self.answers.get("press", {}).items() for n in re.findall(rf"(?m)^nr (\d+): {re.escape(name)}", prompt)]}
        if schema is realizacja.SCHEMA:
            self.matched = [*getattr(self, "matched", []), prompt]
            return {"items": [{"nr": int(n), "o_tym": "finansowane z budżetu obywatelskiego" in row} for n, row in re.findall(r"(?m)^nr (\d+) (.*)$", prompt) if "psów i kotów" in row and "zwierząt w Mieście" in prompt]}
        title = re.search(r"(?m)^Tytuł: (.*)$", prompt)[1]
        self.asked.append(title)
        return self.answers.get(title)


@pytest.fixture
def run(tmp_path, monkeypatch):
    def go(texts=(), answers=None, now=NOW, official=None, left=99, cfg=CFG):
        monkeypatch.setattr(fetch, "news_search", lambda s, w, since: (list(texts), True))
        monkeypatch.setattr(miasto, "city_texts", lambda *a: [])
        monkeypatch.setattr(miasto, "budget_site", lambda url: official or {})
        monkeypatch.setattr(przetargi.Bulletin, "_ask", lambda *a: [])
        monkeypatch.setattr(przetargi, "PAUSE", 0)
        ai = AI(answers, left)
        for topic in ("syreny", "budzet"):  # each a part of its own (stages.CITY), here in one folder, as in a local build
            go.stats[topic] = miasto.build(SimpleNamespace(cache_dir=tmp_path), ai, now, cfg, topic)
        return {topic: miasto.known(tmp_path, now, cfg, topic) for topic in ("syreny", "budzet")}, ai
    go.stats = {}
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
    assert sum(p.get("s") == "tak" for p in e26["projects"]) == e26["chosen"] == 9 and sum(p["v"] for p in e26["projects"]) == 13443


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
    city = miasto.City(tmp_path / "new", AI({}, 0), day, CFG, "budzet")
    city.recover("https://x.pl/")
    assert asked == ["https://x.pl/informacje.json"] and city.editions() == before["budzet"]  # three years on, nothing is missing
    city.save()
    again = miasto.City(tmp_path / "new", AI({}, 0), day, CFG, "budzet")
    again.recover("https://x.pl/")
    assert len(asked) == 1 and again.editions() == before["budzet"]  # once


def test_articles_are_searched_three_years_back_but_never_before_2026(tmp_path):
    since = lambda *a: miasto.City(tmp_path, AI({}, 0), datetime(*a, tzinfo=TZ), CFG, "budzet").since.date().isoformat()  # noqa: E731
    assert since(2026, 12, 26) == since(2028, 6, 1) == "2026-01-01" and since(2030, 1, 5) == "2027-01-03"


def test_siren_page_icons_are_in_its_font():
    from tarnow_events.informacje import site
    names = site.icons((site.WEB / "informacja.js").read_text(encoding="utf-8"))
    assert {"play_arrow", "stop", "timer", "hearing", "checklist", "check_circle", "notification_important"} <= names


def test_what_became_of_the_winners(run):
    data, ai = run()
    e27, e26 = data["budzet"]
    r = {p["n"]: p["r"] for p in e26["projects"] if p.get("r")}
    assert {n: x["s"] for n, x in r.items()} == {
        "Sztuczna trawa na boisku Osiedla Legionów": "umowa", "Rozbudowa kompleksu sportowego Klubu Sportowego ISKRA": "umowa", "Plac zabaw przy SP 18": "gotowe",
        "Remont i modernizacja istniejącego boiska sportowego przy Osiedlu Zielonym w Tarnowie": "gotowe", "Siłownia plenerowa przy SP 18": "gotowe",  # below the line, its own part of a tender
        "Przeciwdziałanie bezdomności zwierząt w Mieście Tarnowie - 2026": "gotowe"}
    assert r["Plac zabaw przy SP 18"] | {"u": ""} == {"s": "gotowe", "t": "Gotowe od 26 listopada 2026", "f": "Koszt: 235 tys. zł, o 515 tys. zł mniej niż w planie.", "u": ""}
    assert r["Sztuczna trawa na boisku Osiedla Legionów"]["f"].startswith("Koszt: 1,14 mln zł, o 389 tys. zł więcej niż w planie.")
    assert "drugim przetargu" in r["Rozbudowa kompleksu sportowego Klubu Sportowego ISKRA"]["f"] and "Termin minął" in r["Rozbudowa kompleksu sportowego Klubu Sportowego ISKRA"]["f"]
    assert not any(p.get("r") for p in e27["projects"])  # last year's work at one estate is not the next year's project there
    asked = len(ai.matched)
    assert asked and not any("Plac zabaw przy SP 18\n" in x.split("Które")[0] for x in ai.matched)
    again, ai = run()
    assert again["budzet"][1]["projects"] == e26["projects"] and len(getattr(ai, "matched", [])) < asked  # an answer is kept


@pytest.mark.parametrize("rows, state, words", [
    ([{"k": "o", "until": "2026-12-31"}], "przetarg", "Trwa przetarg, oferty do 31 grudnia 2026"),
    ([{"k": "o", "until": "2026-12-20"}], "przetarg", "Przetarg ogłoszono 1 grudnia 2026"),
    ([{"k": "o", "until": "2026-12-20"}, {"k": "w", "off": 1}], "off", "Przetarg unieważniono"),
    ([{"k": "w", "sign": "2026-12-01", "term": "30 dni", "val": 100000.0}], "umowa", "termin: 31 grudnia 2026"),
])
def test_a_projects_state(rows, state, words):
    notices = [{"id": "x#1", "t": "t", "p": "1", "d": "2026-12-01", "obj": "Park", "works": 1, **r} for r in rows]
    r = realizacja.told({"n": "Park", "k": 100000}, list(realizacja.units(notices).values()), NOW.date())
    assert r["s"] == state and words in r["t"] and r["u"].endswith("/x")


def test_articles_about_a_project(run):
    ours = text("Nowy plac zabaw dla szkoły", "2026-10-09", "Plac zabaw przy Szkole Podstawowej nr 18 w Tarnowie będzie gotowy jeszcze w tym roku.")
    early = text("Plac zabaw przed laty", "2025-10-01", "Plac zabaw przy szkole w Tarnowie zamknięto.")
    data, ai = run([ours, early], {"press": {"Plac zabaw przy SP 18": "Plac zabaw przy Szkole Podstawowej nr 18 w Tarnowie będzie gotowy", "Siłownia plenerowa przy SP 18": "Siłownia, o której artykuł nie mówi ani słowa."}})
    a = {p["n"]: [x["s"] + " " + x["d"] for x in p.get("a", [])] for p in data["budzet"][1]["projects"]}
    assert a["Plac zabaw przy SP 18"] == ["RDN 2026-10-09", "TEMI 2026-10-08"] and a["Siłownia plenerowa przy SP 18"] == ["TEMI 2026-10-08"]  # a quote that is not there proves nothing
    assert len(a["Przeciwdziałanie bezdomności zwierząt w Mieście Tarnowie - 2026"]) == 2 and ai.judged == [ours.title]
    again, ai = run([ours, early])
    assert again["budzet"][1]["projects"] == data["budzet"][1]["projects"] and not getattr(ai, "judged", [])  # judged once


def test_every_checked_link_has_its_icon():
    for u in [*realizacja.checked(), przetargi.PAGE]:
        assert (realizacja.SEED.parents[1] / "web/ikony" / f"{re.sub('^https?://(www[.])?', '', u).split('/')[0]}.png").exists(), u


def test_budget_labels_have_their_icons_in_the_font():
    js = (site.WEB / "informacje.js").read_text() if hasattr(site, "WEB") else (realizacja.SEED.parents[1] / "web/informacje.js").read_text()
    assert {"task_alt", "construction", "gavel", "hourglass_empty", "help", "open_in_new"} <= site.icons(js)


def test_links_that_leave_the_site_open_in_a_new_tab():
    """What is written with rel=noopener leaves the site (the owner's rule, 30.12.2026: every such link in a new tab)."""
    for p in [*realizacja.SEED.parents[1].rglob("*.py"), *(realizacja.SEED.parents[1] / "web").glob("*.html"), *(realizacja.SEED.parents[1] / "web").glob("*.js")]:
        bad = [m[0][:120] for m in re.finditer(r"<a\b[^>]*rel=.(?:noopener|nofollow)[^>]*>", p.read_text()) if "_blank" not in m[0]]
        assert not bad, (p.name, bad)


def test_each_part_reads_its_own_texts_and_says_what_is_left(run):
    """The road works, the budget and the sirens are three parts of the city's pages (owner, 31.12.2026)."""
    siren, vote = text("W środę zawyją syreny", "2027-01-18", "Tarnów. Test syren."), text("Budżet Obywatelski Tarnowa 2028", "2027-01-18")
    _, ai = run([siren, vote], {}, datetime(2027, 1, 18, 12, tzinfo=TZ))
    assert ai.asked == [siren.title, vote.title]  # each once, by its own part
    assert run.stats["syreny"]["ai_waiting"] == 1 and run.stats["budzet"]["ai_waiting"] >= 1  # no answer came: they wait
    ans = {siren.title: {"topic": "syreny", "why": "", "tests": []}, vote.title: {"topic": "inne", "why": ""}}
    run([siren, vote], ans, datetime(2027, 1, 18, 12, tzinfo=TZ))
    assert run.stats["syreny"]["ai_waiting"] == 0


def test_an_article_on_the_results_goes_to_the_project_its_headline_names(run):
    data, _ = run()
    of = lambda e: {p["kod"]: [a["u"] for a in p.get("a") or []] for p in e["projects"]}  # noqa: E731
    e27 = next(e for e in data["budzet"] if e["year"] == 2027)
    umbrellas = next(p for p in e27["projects"] if p["n"] == "Parasolki nad Piekarską")
    assert any("wroca-parasolki-nad-piekarska" in u for u in of(e27)[umbrellas["kod"]]) and len(of(e27)[umbrellas["kod"]]) == len(set(of(e27)[umbrellas["kod"]]))
    e = {"projects": [{"kod": "30", "n": "Plac zabaw przy SP 18", "s": "tak"}, {"kod": "2", "n": "Parasolki nad Piekarską"}]}
    line = lambda n, t: {"u": f"https://x.pl/{n}", "d": f"2026-10-0{n}", "s": "X", "title": t}  # noqa: E731
    realizacja.headlines(e, [line(1, "Nowy plac zabaw w Tarnowie"), line(2, "Plac zabaw przy SP 18 wybrany"), line(3, "Wrócą parasolki nad Piekarską")])
    assert of(e) == {"30": ["https://x.pl/2"], "2": []}  # another playground's is not its own; one that lost has none


def test_the_sirens_never_ask_for_the_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "news_search", lambda s, w, since: ([], w == ["syreny"] or 1 / 0))
    monkeypatch.setattr(miasto, "city_texts", lambda url, since, known, about: [] if about is miasto.SIREN else 1 / 0)
    for name in ("recover", "follow", "follow_articles"):
        monkeypatch.setattr(miasto.City, name, lambda self, *a: 1 / 0)
    monkeypatch.setattr(miasto, "budget_site", lambda url: 1 / 0)
    ai = AI({}, 0)
    assert miasto.build(SimpleNamespace(cache_dir=tmp_path), ai, NOW, CFG, "syreny")["ai_waiting"] == 0 and ai.section == "syreny"


def test_a_part_that_fails_leaves_the_others_and_its_last_data(monkeypatch, tmp_path):
    from tarnow_events import informacje, pipeline
    monkeypatch.setattr(informacje, "load_config", lambda f: {**CFG, "boards": [1]})
    monkeypatch.setattr(miasto.City, "read", lambda self: 1 / 0)
    settings = SimpleNamespace(cache_dir=tmp_path, sources_file=None)
    assert pipeline.build_miasto(settings, AI({}, 0), NOW, "budzet") == {"error": True}
    assert [e["year"] for e in miasto.known(tmp_path, NOW, CFG, "budzet")] == [2027, 2026]


def test_what_was_read_together_goes_to_the_three_parts(tmp_path):
    import os
    import subprocess
    from pathlib import Path
    city, was = tmp_path / "city", tmp_path / "city" / "informacje"
    for f in ("informacje/state.json", "informacje/site.json", "informacje/miasto.json", "informacje/realizacja.json", "informacje/archiwum-a.json", "informacje/osm/x.json",
              "geocode.sqlite", "last_run/turn-informacje.json", "last_run/wanted-informacje.json"):
        (was / f).parent.mkdir(parents=True, exist_ok=True)
        (was / f).write_text(f)
    (city / "syreny").mkdir()  # read by itself already: left as it is
    subprocess.run([Path(__file__).parents[1] / "scripts/ci/split_lane.sh", str(city)], check=True, env={**os.environ, "LANES": "events utrudnienia budzet syreny powstaje"})
    files = lambda part: {str(f.relative_to(city / part)) for f in (city / part).rglob("*") if f.is_file()}  # noqa: E731
    assert files("utrudnienia") == {"informacje/state.json", "informacje/site.json", "informacje/archiwum-a.json", "informacje/osm/x.json", "geocode.sqlite",
                                    "last_run/turn-utrudnienia.json", "last_run/wanted-utrudnienia.json"}
    assert files("budzet") == {"informacje/miasto.json", "informacje/realizacja.json", "informacje/archiwum-a.json", "geocode.sqlite"}
    assert files("syreny") == set() and not was.exists()


def test_the_workflow_knows_every_part():
    import yaml
    from pathlib import Path

    from tarnow_events import run_report, stages
    root = Path(__file__).parents[1]
    flow = {n: yaml.safe_load((root / f".github/{n}.yml").read_text()) for n in ("workflows/city", "workflows/build", "workflows/publish", "actions/prepare/action")}
    jobs = flow["workflows/city"]["jobs"]
    assert list(jobs) == list(stages.CITY) == list(run_report.CITY) and [j["name"] for j in jobs.values()] == list(stages.CITY.values())
    build = flow["workflows/build"]["jobs"]
    lanes = str(flow["workflows/publish"]["jobs"]["site"]["steps"])
    for part, job in jobs.items():
        assert job["if"] == f"inputs.{part}" and job["concurrency"]["group"] == f"city-{part}"
        assert part in build["plan"]["outputs"] and part in build["city"]["with"] and f"needs.city.outputs.{part}," in build["publish-city"]["if"].replace(")", ",")
        assert f"needs.city.outputs.{part} == 'failure'" in build["publish-city"]["with"]["failed"] and f" {part}" in lanes
        assert f"cache/city/{part}" in str(flow["actions/prepare/action"])
