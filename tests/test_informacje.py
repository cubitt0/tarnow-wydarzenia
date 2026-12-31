"""Informacje (road works): street lines from OSM ways, the AI's steps in order, rebuilding a work from all its texts,
the site's files and pages. Neutral names throughout; no network (fake ways, a fake AI)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import informacje
from tarnow_events.informacje import Informacje, fetch, mentions, prompts, site
from tarnow_events.informacje.streets import Net, Resolver, name_matches


# ── street names and lines ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("osm,said,ok", [
    ("Zygmunta Krasińskiego", "Krasińskiego", True),
    ("Generała Józefa Bema", "Bema", True),
    ("Rondo Zesłańców Sybiru", "rondo Zesłańców Sybiru", True),
    ("Krakowska", "ul. Krakowska", True),
    ("Krakowska", "Krakowskiej Wsi", False),
    ("Lwowska", "Lwowskiego", False),
    ("Aleja Matki Bożej Fatimskiej", "ul. Fatimska", True),  # the notice's own form of it (30.12.2026)
    ("Aleja Matki Bożej Fatimskiej", "Matki Bożej Fatimskiej", True),
    ("Jana Kochanowskiego", "Kochanowska", False),
    ("Narutowicza", "", False),
])
def test_name_matches(osm, said, ok):
    assert name_matches(osm, said) is ok


def _way(i, name, pts, nodes):
    return {"type": "way", "id": i, "tags": {"name": name, "highway": "secondary"}, "nodes": nodes,
            "geometry": [{"lat": a, "lon": b} for a, b in pts]}


class FakeStreets:
    """A main street running east with two cross streets, and a town border between them and the east end."""

    def __init__(self):
        main = _way(1, "Główna", [(50.0, 20.000), (50.0, 20.002), (50.0, 20.004), (50.0, 20.006), (50.0, 20.008)], [1, 2, 3, 4, 5])
        west = _way(2, "Józefa Zachodniego", [(50.001, 20.002), (50.0, 20.002), (49.999, 20.002)], [20, 2, 21])
        east = _way(3, "Wschodnia", [(50.001, 20.004), (50.0, 20.004)], [30, 3])
        self.all = [main, west, east]
        self.asked = 0

    def ways(self, names, lat, lon, radius):
        return self.all

    def boundary(self, town):
        return [[(49.99, 19.99), (50.01, 19.99), (50.01, 20.005), (49.99, 20.005)]]


def test_stretch_between_cross_streets():
    r = Resolver(FakeStreets(), "Miasto", 50.0, 20.004, ["Główna", "Zachodniego", "Wschodnia"])
    line = r.stretch("Główna", "Zachodniego", "Wschodnia")
    assert line == [[20.002, 50.0], [20.004, 50.0]]


def test_stretch_to_town_border_ends_inside():
    r = Resolver(FakeStreets(), "Miasto", 50.0, 20.004, [])
    line = r.stretch("Główna", "Zachodniego", "granica miasta")
    assert line[0] == [20.002, 50.0] and line[-1] == [20.004, 50.0]  # 20.006 is past the border


def test_unknown_street_or_end_gives_nothing():
    r = Resolver(FakeStreets(), "Miasto", 50.0, 20.004, [])
    assert r.stretch("Boczna", "Zachodniego", "Wschodnia") is None
    assert r.stretch("Główna", "Zachodniego", "Północna") is None
    assert r.point("Główna", "Wschodnia") == [20.004, 50.0]


def test_net_path_prefers_own_street():
    net = Net(FakeStreets().all)
    assert net.path(net.named("Główna"), {1}, {5}) == [1, 2, 3, 4, 5]


# ── finding the news ─────────────────────────────────────────────────────────────────────────

def test_mentions_any_case_form():
    assert mentions("Remont ulicy Lwowskiej w Tarnowie", "Lwowska")
    assert mentions("Remont ulicy Lwowskiej w Tarnowie", "Tarnów")
    assert mentions("Na skrzyżowaniu Krakowskiej z Dworcową", "Krakowska Dworcowa")
    assert not mentions("Na Krakowskiej znów korek", "Krakowska Dworcowa")


def test_wordpress_post_becomes_whole_text():
    t = fetch._wp_text({"link": "https://board.example/x/", "date": "2026-10-01T09:00:00",
                        "title": {"rendered": "Zmiana &#8211; organizacji"},
                        "content": {"rendered": "<p>Od <a href='/a'>1 października</a></p><p>Główna zamknięta.</p>"}},
                       {"id": "board", "name": "Zarząd"}, "board")
    assert t.title == "Zmiana – organizacji" and t.date == "2026-10-01"
    assert "Od 1 października" in t.body and "Główna zamknięta." in t.body and "](" not in t.body


# ── the AI's steps ───────────────────────────────────────────────────────────────────────────

class FakeAI:
    def __init__(self, budget=99):
        self.budget, self.asked = budget, []

    def info_budget_left(self):
        return self.budget > 0

    def ask_info(self, prompt, schema):
        if self.budget <= 0:
            return None
        self.budget -= 1
        if schema is prompts.LINK_SCHEMA:
            self.asked.append("link")
            if "kasy biletowe" in prompt:
                return {"road": False, "why": "kasy"}
            known = "2026-10-01/przebudowa-ronda" in prompt.split("Znane inwestycje")[1].split("Wpis (")[0]
            return {"road": True, "work": "2026-10-01/przebudowa-ronda" if known else None, "name": "Przebudowa ronda",
                    "place": "Główna / Wschodnia", "town": "Miasto", "keywords": ["rondo Główna"], "why": "ruch"}
        if schema is prompts.REFUSED_SCHEMA:
            self.asked.append("discover")
            assert "\n2026-10-01/przebudowa-ronda: " not in prompt  # the work that refused it is off the list
            return {"works": [{"articles": ["A1"], "stretch": "przy wiadukcie", "work": None, "large": True, "name": "Remont przy wiadukcie",
                               "place": "Lwowa / Torowa", "town": "Tarnów", "keywords": ["Lwowa wiadukt"], "why": "inny odcinek"}]}
        if schema is prompts.DISCOVER_SCHEMA:
            self.asked.append("discover")
            arts = prompt.split("Artykuły:")[1]
            if "wiadukcie" in arts:
                return {"items": [{"id": "A1", "new": {"name": "Remont przy wiadukcie", "place": "Lwowa / Torowa", "town": "Tarnów",
                                                       "keywords": ["Lwowa wiadukt"]}, "ty": "postep", "why": "duży remont"}]}
            return {"items": [{"id": "A1", "why": "nie o pracy drogowej"}]}
        if schema is prompts.STRETCH_SCHEMA:
            self.asked.append("stretch")
            return {"stretch": "rondo Główna"}
        if schema is prompts.RELEVANT_SCHEMA:
            self.asked.append("relevant")
            return {"items": [{"id": "A1", "about": "rondzie" in prompt, "ty": "zmiana", "why": "o rondzie"}]}
        self.asked.append("fill")
        texts = prompt.split("Teksty:")[1]
        closed = "znów otwarta" not in texts
        return {"title": "Przebudowa ronda", "place": "Główna / Wschodnia", "short": "Główna · Wschodnia", "what": "Rondo.",
                "status": "trwa", "from": "2026-10-01", "to": None,
                "changes": [{"k": "closed", "w": "Wschodnia zamknięta", "d": "Objazd Główną.", "src": ["T1", "T9"],
                             "geo": [{"street": "Wschodnia", "at": "Główna"}]}] if closed else [],
                "marker": {"street": "Wschodnia", "at": "Główna", "t": "Rondo"},
                "milestones": [{"d": "2026-10-01", "t": "start", "n": "Start", "src": ["T1"]}],
                "kinds": [{"id": "T1", "ty": "oficjalne"}],
                "diff": [] if closed else [{"op": "usunieto", "what": "Wschodnia zamknięta", "why": "otwarta", "src": ["T3"]}]}


def _texts(*items):
    return [fetch.Text(u, d, t, b, "board", "Zarząd", "board") for u, d, t, b in items]


@pytest.fixture
def run(tmp_path, monkeypatch):
    settings = SimpleNamespace(cache_dir=tmp_path, sources_file=tmp_path / "s.yaml", radius_km=50)
    geo = SimpleNamespace(town=lambda town: (50.0121, 20.9858), query=lambda q: None)
    cfg = {"boards": [{"id": "board"}], "news": [{"id": "news", "name": "Gazeta"}]}
    board = []
    news = [fetch.Text("https://news.example/1", "2026-10-02", "Utrudnienia przy rondzie", "Na rondzie Główna w Miasto korki.",
                       "news", "Gazeta", "news")]
    monkeypatch.setattr(fetch, "board_texts", lambda src, since: list(board))
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(news), True))
    monkeypatch.setattr(informacje, "Streets", lambda cache: FakeStreets())

    def go(ai, posts, today="2026-10-05"):
        board[:] = posts
        return Informacje(settings, ai, geo, datetime.fromisoformat(today + "T12:00"), dict(cfg)).run()
    return go


def test_a_work_from_its_post_with_its_news(run):
    ai = FakeAI()
    out = run(ai, _texts(("https://board.example/kasy", "2026-09-30", "Kasy", "kasy biletowe nieczynne"),
                         ("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta od 1.10")))
    assert ai.asked == ["link", "link", "stretch", "relevant", "fill"]
    [r] = out["items"]
    assert r["id"] == "2026-10-01/przebudowa-ronda" and r["slug"] == r["id"]
    assert r["changes"][0]["src"] == ["https://board.example/rondo"]  # T9 was made up: dropped
    assert r["changes"][0]["points"] == [[20.004, 50.0]]
    assert [t["u"] for t in r["timeline"]] == ["https://news.example/1", "https://board.example/rondo"]
    assert r["official"]["url"] == "https://board.example/rondo"
    assert out["report"]["not_road"][0]["u"] == "https://board.example/kasy"


def test_a_later_post_rebuilds_the_work_and_says_what_changed(run):
    first = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta od 1.10"))
    run(FakeAI(), first)
    ai = FakeAI()
    out = run(ai, first + _texts(("https://board.example/rondo-2", "2026-10-04", "Rondo 2", "Wschodnia znów otwarta")))
    assert ai.asked == ["link", "stretch", "fill"]  # the old post and the article are not asked again
    [r] = out["items"]
    assert r["changes"] == []
    hist = out["report"]["works"][0]["history"]
    assert hist[0]["diff"][0]["op"] == "usunieto" and hist[0]["diff"][0]["src"] == ["https://board.example/rondo-2"]


def test_nothing_is_asked_twice(run):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    ai = FakeAI()
    run(ai, posts, today="2026-10-05")
    assert ai.asked == []


def test_out_of_allowance_the_rest_waits(run):
    ai = FakeAI(budget=1)
    out = run(ai, _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta")))
    assert out["items"] == [] and out["stats"]["ai_waiting"] >= 1
    out = run(FakeAI(), _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta")))
    assert len(out["items"]) == 1


def test_owner_corrections_win(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    settings = SimpleNamespace(cache_dir=tmp_path, sources_file=tmp_path / "s.yaml", radius_km=50)
    geo = SimpleNamespace(town=lambda town: (50.0121, 20.9858), query=lambda q: None)
    cfg = {"boards": [{"id": "board"}], "news": [], "poprawki": {"2026-10-01/przebudowa-ronda": {"ustaw": {"title": "Rondo przy Głównej"}}}}
    out = Informacje(settings, FakeAI(), geo, datetime(2026, 10, 5, 12), cfg).run()
    assert out["items"][0]["title"] == "Rondo przy Głównej"
    cfg["poprawki"] = {"2026-10-01/przebudowa-ronda": {"ukryj": True}}
    out = Informacje(settings, FakeAI(), geo, datetime(2026, 10, 5, 12), cfg).run()
    assert out["items"] == []


# ── the site ─────────────────────────────────────────────────────────────────────────────────

def _data():
    r = {"id": "2026-10-01/przebudowa-ronda", "slug": "2026-10-01/przebudowa-ronda", "title": "Przebudowa <ronda>",
         "place": "Główna / Wschodnia", "town": "Miasto", "what": "Rondo.", "status": "trwa", "from": "2026-10-01",
         "changes": [{"k": "closed", "w": "Wschodnia zamknięta", "d": "Objazd.", "lines": []}], "timeline": [
             {"d": "2026-10-01", "s": "Zarząd", "title": "Rondo", "u": "https://board.example/rondo", "ty": "oficjalne"}],
         "updated": "2026-10-05", "flags": ["nie znaleziono na mapie: X"]}
    return {"updated": "2026-10-05T12:00", "items": [r], "done": [], "all": [r],
            "report": {"works": [{"id": r["id"], "name": r["title"], "posts": [], "articles": [], "history": []}], "not_road": []},
            "stats": {"works": 1}}


def test_site_files_and_pages(tmp_path):
    data = _data()
    assets = site.write_assets(tmp_path, data)
    assert "--k-informacje" in assets["chip_css"] and "/*" not in assets["chip_css"]
    assert site.crest().startswith('<svg class="sipe"') and "sodipodi" not in site.crest()
    assert {"construction", "sports_score"} <= assets["icons"]
    tiles = json.loads((tmp_path / "informacje.json").read_text())
    assert tiles["utrudnienia"] == 1 and "items" not in tiles  # the calendar gets the number of works, not the works
    calendar = ('<html><head><meta charset="utf-8"><title>K</title><link rel="canonical" href="https://x/">'
                '<link href="https://fonts.googleapis.com/css2?icon_names=close,info&display=block"></head><body>'
                '<section class="static-list">lista</section><!--INFO-LOADER--><script src="data.js"></script></body></html>')
    page = site.calendar_page(calendar, assets, data)
    assert 'id="info-head"' in page and '"n":1' in page  # the one road work; nothing is being built
    names = page.split("icon_names=")[1].split("&")[0].split(",")
    assert names == sorted(names) and {"close", "info", "construction"} <= set(names)
    urls = site.write_pages(tmp_path, "https://site.example", data, assets, page)
    work = (tmp_path / "informacje/2026-10-01/przebudowa-ronda/index.html").read_text()
    assert 'data-open="2026-10-01/przebudowa-ronda"' in work and "window.INFO_REC=null" in work
    assert "Przebudowa &lt;ronda&gt;" in work and "<ronda>" not in work.split("<body")[1]
    assert 'href="https://site.example/informacje/2026-10-01/przebudowa-ronda/"' in work
    assert 'src="/data.js"' not in work and "/udostepnij/utrudnienia.png" in work  # a page of its own, not the calendar
    assert [u[0] for u in urls[:2]] == ["https://site.example/informacje/utrudnienia/", "https://site.example/informacje/2026-10-01/przebudowa-ronda/"]
    listed = (tmp_path / "informacje/utrudnienia/index.html").read_text()
    assert '<a href="/informacje/2026-10-01/przebudowa-ronda/">Przebudowa &lt;ronda&gt;</a>' in listed
    works = json.loads((tmp_path / "informacje/utrudnienia.json").read_text())
    assert len(works["items"]) == 1 and "flags" not in works["items"][0]
    for f in (tmp_path / "informacje").rglob("index.html"):
        assert not re.search(r"__[A-Z]+__|<!--TEXT-->", f.read_text()), f
    assert not (tmp_path / "informacje/raport.html").exists()  # the report is never on the site
    site.write_report(tmp_path / "cache/raport.md", data)
    report = (tmp_path / "cache/raport.md").read_text()
    assert report.startswith("# Informacje: raport") and "⚠ nie znaleziono na mapie: X" in report
    assert "## Przebudowa \\<ronda\\>" in report


def test_a_work_with_null_lists_does_not_take_the_other_pages_down():
    """31.12.2026: "closed_stops": null in one work, and /informacje/syreny/ and the citizens' budget were not written."""
    r = _data()["items"][0]
    text = site.listing({**r, "changes": None, "timeline": [], "bus": {"lines": ["1", "9"], "closed_stops": None, "rows": None}})
    assert "Zmiany na liniach 1, 9." in text and "Nieczynny" not in text
    assert "Komunikacja miejska" not in site.listing({**r, "bus": {"lines": None, "closed_stops": None}})


def test_one_notice_on_two_boards_is_one_text(run):
    ai = FakeAI()
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo – zmiana", "Wschodnia zamknięta"),
                   ("https://other.example/rondo", "2026-10-01", "Rondo - zmiana", "Wschodnia zamknięta"))
    out = run(ai, posts)
    assert ai.asked.count("link") == 1 and [t["u"] for t in out["items"][0]["timeline"]][-1] == "https://board.example/rondo"


ARTICLE = ('<html><head><meta property="og:title" content="Utrudnienia przy rondzie">'
           '<meta property="article:published_time" content="2026-10-02T10:00:00+02:00"></head>'
           '<body><article><p>Na rondzie Główna w Miasto kierowcy stoją w korkach od rana.</p>'
           '<p>Krótko</p></article></body></html>')


def test_search_page_through_proxy_copies(monkeypatch):
    from tarnow_events import http
    pages = {"https://news.example/szukaj/?q=rondo+G%C5%82%C3%B3wna":
             '<a href="/rondo-korki/ar/c1-1">Utrudnienia</a><a href="/inne">x</a><a href="https://elsewhere.example/ar/2">y</a>',
             "https://news.example/rondo-korki/ar/c1-1": ARTICLE}
    asked = []

    def get(url, **kw):
        asked.append(url)
        if url not in pages:
            raise http.ProxyLimitReached("no copy yet")
        return SimpleNamespace(text=pages[url])
    monkeypatch.setattr(http, "get", get)
    src = {"id": "nm", "name": "Gazeta", "type": "search_page", "search": "https://news.example/szukaj/?q={q}", "proxy": "render"}
    texts, complete = fetch.news_search(src, ["rondo Główna"], datetime(2026, 1, 1))
    assert complete and [t.url for t in texts] == ["https://news.example/rondo-korki/ar/c1-1"]
    assert texts[0].date == "2026-10-02" and texts[0].title == "Utrudnienia przy rondzie" and "Krótko" not in texts[0].body
    assert "https://news.example/rondo-korki/ar/c1-1" in http._copy_only_urls
    del pages["https://news.example/rondo-korki/ar/c1-1"]
    texts, complete = fetch.news_search(src, ["rondo Główna"], datetime(2026, 1, 1))
    assert texts == [] and not complete  # the article waits for the proxy: the search is asked again next time


PORTAL = {"id": "portal", "name": "Portal", "type": "archive", "url": "https://news.example/", "list": ["https://news.example/lista"],
          "history": ["https://news.example/lista/{n}"], "history_pages": [2, 3], "article": r"/news/(\d+),([\w-]+)\.html",
          "body": ".tekst", "title": "h2", "date": ".dzien", "discover_days": 90}


@pytest.fixture
def portal(tmp_path, monkeypatch):
    """A site with nothing but its list of articles: page 1 the newest, 2 and 3 the past (3 does not answer at first)."""
    from tarnow_events import http
    link = lambda n, words: f'<h3><a href="/news/{n},{words}.html">x</a></h3>'  # noqa: E731
    article = lambda title, day, text: f'<h2>{title}</h2><div class="tekst"><p>{text}</p></div><div class="dzien">dodano {day}</div><p>Inny artykuł o ulicy Długiej.</p>'  # noqa: E731
    pages = {"/lista": link(12, "remont-ulicy-glownej") + link(11, "koncert-w-parku"), "/lista/2": link(5, "stary-mlyn-wraca-do-zycia") + link(4, "budowa-mostu"),
             "/news/12,remont-ulicy-glownej.html": article("Remont ulicy Głównej", "02.10.2026", "Na Głównej w Tarnowie ruszył remont."),
             "/news/11,koncert-w-parku.html": article("Koncert w parku", "2026-10-01 10:00:00", "Zagra zespół Rondo z ulicy Głównej."),
             "/news/5,stary-mlyn-wraca-do-zycia.html": article("Stary młyn wraca do życia", "05.05.2026", "Młyn Nowaka przy Głównej będzie hotelem."),
             "/news/4,budowa-mostu.html": article("Budowa mostu", "04.04.2024", "Most.")}
    asked = []

    def get(url, **kw):
        asked.append(path := url.removeprefix("https://news.example"))
        if path not in pages:
            raise httpx.ConnectError("no answer")
        return SimpleNamespace(text=pages[path])
    monkeypatch.setattr(http, "get", get)
    monkeypatch.setattr(fetch, "GAP_SECONDS", 0)
    monkeypatch.setattr(fetch, "since_days", lambda days, now=None: datetime(2026, 12, 29) - timedelta(days=days))
    monkeypatch.setattr(fetch.Archive, "_open", {})

    def search(words, since=datetime(2026, 1, 1)):
        fetch.Archive._open.clear()  # a run of its own
        asked.clear()
        return [t.title for t in fetch.news_search({**PORTAL, "dir": str(tmp_path)}, words, since)[0]], list(asked)
    return search, pages, article


def test_a_sites_list_is_read_and_searched_here(portal, tmp_path):
    search, pages, article = portal
    found, asked = search(["Główna"])
    assert found == ["Remont ulicy Głównej", "Stary młyn wraca do życia"]  # "Koncert" is not about roads or building: never opened
    assert "/news/11,koncert-w-parku.html" not in asked and "/lista/3" in asked
    text = next(t for t in fetch.Archive.of({**PORTAL, "dir": str(tmp_path)}).search(["remont Główna"], datetime(2026, 1, 1)))
    assert (text.date, text.url, text.name, text.kind) == ("2026-10-02", "https://news.example/news/12,remont-ulicy-glownej.html", "Portal", "news")
    assert text.body == "Na Głównej w Tarnowie ruszył remont."  # neither the date nor the other articles' leads
    pages["/lista/3"] = '<a href="/news/2,przebudowa-placu.html">x</a>'
    pages["/lista"] = '<a href="/news/13,hala-przy-dlugiej.html">x</a>' + pages["/lista"]
    pages["/news/13,hala-przy-dlugiej.html"] = article("Hala przy Długiej", "20.12.2026", "Hala Budexu przy ulicy Długiej.")
    pages["/news/2,przebudowa-placu.html"] = article("Przebudowa placu", "", "Plac.")  # no date: no article, given up after three tries
    assert search(["Budex Długa"])[0] == ["Hala przy Długiej"]
    assert search(["Długa"], datetime(2026, 12, 25))[0] == []
    for _ in range(3):
        found, asked = search(["Główna"])
    assert asked == ["/lista"]  # the past is read once, each article once
    assert len(found) == 2


def test_an_article_named_after_the_place_is_opened_when_asked_for(portal):
    search, _, _ = portal
    assert search(["Długa"])[0] == []
    found, asked = search(["koncert w parku"])
    assert found == ["Koncert w parku"] and asked[-1] == "/news/11,koncert-w-parku.html"


def test_a_site_whose_titles_say_little_is_read_whole(portal, monkeypatch):
    search, _, _ = portal
    assert search(["zespół Rondo"])[0] == []  # said in the text only, under a title that is not about roads
    monkeypatch.setitem(PORTAL, "open_all", True)
    assert search(["zespół Rondo"])[0] == ["Koncert w parku"]


def test_a_site_that_asks_to_slow_down_goes_on_in_the_next_run(portal, monkeypatch):
    from tarnow_events import http
    search, _, _ = portal
    good, req = http.get, httpx.Request("GET", "https://news.example/")

    def slow(url, **kw):
        raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
    monkeypatch.setattr(http, "get", slow)
    assert search(["Główna"])[0] == []
    monkeypatch.setattr(http, "get", good)
    assert len(search(["Główna"])[0]) == 2


def test_a_run_reads_only_so_many_articles(portal, monkeypatch):
    search, _, _ = portal
    monkeypatch.setattr(fetch, "ARCHIVE_READS", 1)
    assert search(["Główna"])[0] == ["Remont ulicy Głównej"]  # the newest first
    assert search(["Główna"])[0] == ["Remont ulicy Głównej", "Stary młyn wraca do życia"]


def test_numbered_road_between_villages():
    road = {"type": "way", "id": 9, "tags": {"highway": "tertiary", "ref": "1390K"}, "nodes": [1, 2, 3, 4],
            "geometry": [{"lat": 49.80, "lon": 20.90}, {"lat": 49.81, "lon": 20.91}, {"lat": 49.82, "lon": 20.92}, {"lat": 49.83, "lon": 20.93}]}

    class Roads(FakeStreets):
        def __init__(self):
            self.all, self.asked = [road], 0
    villages = {"Wieś A": [20.9005, 49.8004], "Wieś B": [20.9198, 49.8195]}
    r = Resolver(Roads(), "Wieś A", 49.80, 20.90, [], place=villages.get)
    assert r.stretch("droga powiatowa nr 1390K", "Wieś A", "Wieś B") == [[20.9, 49.8], [20.91, 49.81], [20.92, 49.82]]
    assert r.stretch("droga powiatowa nr 1391K", "Wieś A", "Wieś B") is None


def test_our_text_without_dashes():
    from tarnow_events.informacje import _no_dashes
    f = _no_dashes({"title": "Roboty budowlane – ul. Komunalna", "what": "Rondo - etap II", "changes": [{"w": "A — B", "d": "x – y"}]})
    assert f["title"] == "Roboty budowlane: ul. Komunalna" and f["what"] == "Rondo, etap II"
    assert f["changes"][0] == {"w": "A: B", "d": "x, y"}
    assert Informacje._one("Narutowicza i Sikorskiego") == "Narutowicza" and Informacje._one(" ") is None


def test_a_large_work_from_the_news_alone(run, monkeypatch):
    news = [fetch.Text("https://news.example/wiadukt", "2026-09-10", "Remont przy wiadukcie potrwa do grudnia",
                       "Przebudowa ulicy Lwowa pod wiaduktem w Tarnowie, jeden pas, do 20 grudnia.", "news", "Gazeta", "news")]
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(news), True))
    ai = FakeAI()
    out = run(ai, [])
    assert "discover" in ai.asked and "fill" in ai.asked
    [r] = out["items"]
    assert r["id"] == "2026-09-10/remont-przy-wiadukcie" and r["media"] is True and r["official"] is None
    assert [t["u"] for t in r["timeline"]] == ["https://news.example/wiadukt"]
    assert out["report"]["works"][0]["media"] is True
    ai = FakeAI()
    run(ai, [])
    assert "discover" not in ai.asked  # an article is put to the AI once


def test_an_article_another_work_rejected_goes_to_discovery(run, monkeypatch):
    from tarnow_events.informacje import DISCOVER_PHRASES
    wiadukt = fetch.Text("https://news.example/wiadukt", "2026-10-03", "Remont przy wiadukcie dobiega końca",
                         "Prace przy wiadukcie w Tarnowie, Miasto, inny odcinek niż rondo Główna.", "news", "Gazeta", "news")
    # the work's own search finds it; the general search for road works does not
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: ([] if words == DISCOVER_PHRASES else [wiadukt], True))
    ai = FakeAI()
    out = run(ai, _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta")))
    assert ai.asked.index("relevant") < ai.asked.index("discover") and ai.asked.count("discover") == 1
    ids = {r["id"] for r in out["all"]}
    assert "2026-10-03/remont-przy-wiadukcie" in ids


def test_a_work_from_the_news_only_in_tarnow(run, monkeypatch):
    elsewhere = fetch.Text("https://news.example/sacz", "2026-09-10", "Remont przy wiadukcie w Nowym Sączu",
                           "Przebudowa ulicy pod wiaduktem w Nowym Sączu.", "news", "Gazeta", "news")
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: ([elsewhere], True))
    ai = FakeAI()
    out = run(ai, [])
    assert "discover" not in ai.asked and out["all"] == []  # filtered before any AI: not a town news works may start in


def test_open_model_is_the_road_works_last_resort_and_counts_apart(tmp_path, monkeypatch):
    import httpx
    from tarnow_events import ai as ai_mod
    from tarnow_events.config import Settings
    asked = []

    class Resp:
        def __init__(self, code, text='{"road": true, "why": "ok"}'):
            self.status_code, self.text, self.headers = code, text, {}

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}

    def post(url, json, **kw):
        model = url.split("/models/")[1].split(":")[0]
        asked.append((model, "responseJsonSchema" in json["generationConfig"]))
        return Resp(429 if model == "lite" else 200)
    monkeypatch.setattr(ai_mod.httpx, "post", post)
    monkeypatch.setattr(ai_mod.time, "sleep", lambda s: None)
    s = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s", gemini_api_key="k",
                 gemini_models=["lite"], ai_max_calls=9, ai_daily_limit=9, radius_km=50, days_back=7, days_ahead=365,
                 public_base_url="https://x.pl", ai_info_daily_limit=1, gemini_info_fallback=["gemma-x"])
    g = ai_mod.Gemini(s)
    assert g.ask_info("p", prompts.LINK_SCHEMA) == {"road": True, "why": "ok"}
    assert asked == [("lite", False), ("gemma-x", True)]  # the open model with plain JSON Schema
    assert g._usage().get("info_open") == 1 and g.info_open_calls == 1
    # the lite allowance spent (1 a day here): the open model still answers, uncounted against it
    asked.clear()
    for _ in range(3):
        assert g.ask_info("p", prompts.LINK_SCHEMA)
    assert [m for m, _ in asked] == ["gemma-x"] * 3 and g.info_budget_left()
    # the sources never reach it
    asked.clear()
    assert g.classify("p", prompts.LINK_SCHEMA) is None and all(m == "lite" for m, _ in asked)
    assert ai_mod.json_schema({"type": "string", "nullable": True}) == {"type": ["string", "null"]}


def test_out_of_time_the_rest_waits(run, monkeypatch):
    monkeypatch.setenv("TE_INFO_MINUTES", "0")
    ai = FakeAI()
    out = run(ai, _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta")))
    assert ai.asked == [] and out["stats"]["out_of_time"] and out["items"] == []


def _state(tmp_path):
    return tmp_path / "informacje" / "state.json"


def _edit_state(tmp_path, change):
    import json
    p = _state(tmp_path)
    s = json.loads(p.read_text())
    change(s)
    p.write_text(json.dumps(s, ensure_ascii=False))


def test_works_from_the_news_outside_the_chosen_towns_go(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    _edit_state(tmp_path, lambda s: (s["works"].__setitem__("2026-09-01/remont-w-saczu", {
        "id": "2026-09-01/remont-w-saczu", "name": "Remont w Sączu", "town": "Nowy Sącz", "posts": [], "media": True,
        "news_checked": {}}), s["rel"].__setitem__("2026-09-01/remont-w-saczu", {})))
    out = run(FakeAI(), posts)
    assert [w["id"] for w in out["report"]["works"]] == ["2026-10-01/przebudowa-ronda"]
    assert out["stats"]["media_dropped"] == 1


def test_a_work_from_the_news_that_is_an_authoritys_work_is_joined_to_it(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    arts = [f"https://news.example/a{n}" for n in range(4)]

    def twin(s):
        for n, u in enumerate(arts):
            s["texts"][u] = {"url": u, "date": f"2026-10-0{n + 1}", "title": f"Rondo {n}", "body": "Rondo Główna.",
                             "kind": "news", "name": "Gazeta", "src": "news", "h": "x"}
        s["works"]["2026-07-01/rondo-przy-kosciele"] = {"id": "2026-07-01/rondo-przy-kosciele", "name": "Rondo przy kościele",
                                                         "town": "Tarnów", "posts": [], "media": True, "news_checked": {}}
        v = informacje.prompts.RELEVANT_VERSION
        s["rel"]["2026-07-01/rondo-przy-kosciele"] = {u: {"v": v, "about": True} for u in arts}
        s["rel"]["2026-10-01/przebudowa-ronda"].update({u: {"v": v, "about": True} for u in arts[:3]})
    _edit_state(tmp_path, twin)
    ai = FakeAI()
    out = run(ai, posts)
    [r] = out["items"]
    assert r["id"] == "2026-10-01/przebudowa-ronda" and "https://news.example/a3" in [t["u"] for t in r["timeline"]]
    twin_row = next(w for w in out["report"]["works"] if w["id"] == "2026-07-01/rondo-przy-kosciele")
    assert twin_row["merged_into"] == "2026-10-01/przebudowa-ronda" and twin_row["auto_merged"]
    assert "fill" in ai.asked  # the work that gained articles is filled again


def test_an_article_a_work_took_back_is_put_to_discovery_once_more(run, tmp_path, monkeypatch):
    from tarnow_events.informacje import DISCOVER_PHRASES
    wiadukt = fetch.Text("https://news.example/wiadukt", "2026-10-03", "Remont przy wiadukcie dobiega końca",
                         "Prace przy wiadukcie w Tarnowie, Miasto, inny odcinek niż rondo Główna.", "news", "Gazeta", "news")
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: ([] if words == DISCOVER_PHRASES else [wiadukt], True))
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(budget=3), posts)  # link, relevant, fill: discovery's turn does not come

    def joined_then_rejected(s):
        s["disc"]["https://news.example/wiadukt"] = {"v": informacje.prompts.DISCOVER_VERSION, "work": "2026-10-01/przebudowa-ronda"}
        s["rel"]["2026-10-01/przebudowa-ronda"]["https://news.example/wiadukt"] = {
            "v": informacje.prompts.RELEVANT_VERSION, "about": False, "why": "inny odcinek"}
    _edit_state(tmp_path, joined_then_rejected)
    ai = FakeAI()
    out = run(ai, posts)
    assert ai.asked.count("discover") == 1
    assert "2026-10-03/remont-przy-wiadukcie" in {r["id"] for r in out["all"]}
    ai = FakeAI()
    run(ai, posts)
    assert "discover" not in ai.asked  # once more only


@pytest.mark.parametrize("title,known,ok", [
    ("Modernizacja linii kolejowej nr 115", ["Przebudowa ulicy Mościckiego", "Przeniesiony przystanek Mościckiego – Czysta"], False),
    ("Przebudowa ronda przy kościele Misjonarzy", ["Rozbudowa ronda Krakowska – Narutowicza (OWINTAR)"], True),
    ("Remont drogi powiatowej 1390K", ["Zamknięcie DP nr 1390K w m. Ciężkowice"], True),
    ("Remont ulicy", ["Przebudowa ulicy Mościckiego"], True),  # nothing to tell by
])
def test_a_fills_title_must_be_the_works(title, known, ok):
    assert informacje._same_subject(title, known) is ok


def test_a_wrong_title_already_given_gives_way_without_a_new_fill(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo Główna", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    _edit_state(tmp_path, lambda s: s["works"]["2026-10-01/przebudowa-ronda"]["fill"].__setitem__(
        "title", "Modernizacja linii kolejowej nr 115"))
    ai = FakeAI()
    out = run(ai, posts)
    assert "fill" not in ai.asked
    assert out["items"][0]["title"] == "Przebudowa ronda" and out["report"]["works"][0]["name"] == "Przebudowa ronda"


def test_the_report_says_what_became_of_articles_every_work_rejected(run, monkeypatch):
    from tarnow_events.informacje import DISCOVER_PHRASES
    sacz = fetch.Text("https://news.example/sacz", "2026-10-03", "Remont przy wiadukcie w Nowym Sączu",
                      "Przebudowa pod wiaduktem w Nowym Sączu, objazd przez rondo Główna w Miasto.", "news", "Gazeta", "news")
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: ([] if words == DISCOVER_PHRASES else [sacz], True))
    out = run(FakeAI(), _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta")))
    [o] = out["report"]["orphans"]
    assert o["u"] == "https://news.example/sacz" and o["by"] == ["2026-10-01/przebudowa-ronda"]
    assert o["said"].startswith("miejscowość: Nowy Sącz")


def test_an_article_naming_tarnow_and_another_town_reaches_discovery():
    from tarnow_events.geo import towns_named
    text = "Przestój za miliony. Przebudowa Lwowskiej od wiaduktu w Tarnowie w stronę Skrzyszowa stoi."
    assert {"Tarnów", "Skrzyszów"} <= towns_named(text)
    me = Informacje.__new__(Informacje)
    me.cfg = {}
    assert me._near_town(text) and not me._near_town("Remont w Nowym Sączu przy Grunwaldzkiej.")


@pytest.mark.parametrize("changes,marker,shown", [
    ([{"lines": [], "points": [[20.0, 50.0]]}], None, True),
    ([{"lines": [], "geo": [{"street": "Zagumnie", "from": "Klikowska", "to": "łącznik"}]}], {"at": [20.9, 50.0]}, False),
    ([], {"at": [20.9, 50.0]}, True),  # finished and reopened: its marker where it was found
    ([], {"at": [20.9858, 50.0121], "approx": True}, False),  # nothing but the town's middle
])
def test_what_counts_as_drawn(changes, marker, shown):
    assert informacje._drawn(changes, marker) is shown


def test_a_work_the_map_cannot_draw_is_not_shown(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    _edit_state(tmp_path, lambda s: s["works"]["2026-10-01/przebudowa-ronda"]["fill"].__setitem__("changes", [
        {"k": "info", "w": "Zmiana", "d": "Coś", "src": [], "geo": [{"street": "Nieznana", "from": "Gdzieś", "to": "Nigdzie"}]}]))
    out = run(FakeAI(), posts)
    assert out["items"] == [] and out["all"] == [] and [r["id"] for r in out["unshown"]] == ["2026-10-01/przebudowa-ronda"]
    assert out["stats"]["not_drawn"] == 1
    from tarnow_events.informacje.site import write_report
    write_report(tmp_path / "r.md", out)
    assert "niepokazana: nic do narysowania na mapie" in (tmp_path / "r.md").read_text()


def test_a_start_given_only_as_a_milestone_is_the_start(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    _edit_state(tmp_path, lambda s: s["works"]["2026-10-01/przebudowa-ronda"]["fill"].pop("from"))
    [r] = run(FakeAI(), posts)["items"]
    assert r["from"] == "2026-10-01"


def test_a_page_by_an_older_prompt_is_written_before_anything_else_is_asked(run, tmp_path):
    """The day's allowance went on judging articles; the pages people see waited (29.12.2026)."""
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)
    _edit_state(tmp_path, lambda s: s["works"]["2026-10-01/przebudowa-ronda"].update(fill_v=prompts.FILL_VERSION - 1, fill_key="old"))
    _edit_state(tmp_path, lambda s: [r.update(v=0) for r in s["rel"]["2026-10-01/przebudowa-ronda"].values()])  # its news to judge again
    ai = FakeAI()
    run(ai, posts)
    assert ai.asked[0] == "fill" and "relevant" in ai.asked


def test_a_planned_end_far_ahead(run, tmp_path):
    """Rady Europy: "ending" with its end in June, and that end not on the time line."""
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)

    def far(to, words=None):
        _edit_state(tmp_path, lambda s: s["works"]["2026-10-01/przebudowa-ronda"]["fill"].update(
            status="konczy", to=to, to_text=words, milestones=[{"t": "start", "n": "Start", "d": "2026-10-01", "src": []}]))
        [r] = run(FakeAI(), posts)["items"]
        return r["status"], [(m["t"], m["d"]) for m in r["milestones"][1:]]
    assert far("2027-06-04") == ("trwa", [("koniec_plan", "2027-06-04")])
    assert far("2026-10-20") == ("konczy", [("koniec_plan", "2026-10-20")])
    assert far(None, "2027") == ("konczy", [("koniec_plan", "2027")])
    assert far(None, "wrzesień 2026") == ("konczy", []) and far(None, "kilka miesięcy") == ("konczy", [])


def test_every_icon_the_section_draws_is_in_the_font():
    from pathlib import Path
    from tarnow_events.informacje.site import icons
    js = (Path(informacje.__file__).parent.parent / "web" / "informacje.js").read_text()
    assert {"timeline", "sports_score", "fork_right", "info", "construction"} <= icons(js)


def test_a_work_whose_fill_names_no_street_is_drawn_by_its_place(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)

    def bare(s):
        f = s["works"]["2026-10-01/przebudowa-ronda"]["fill"]
        f["changes"], f["marker"], f["status"] = [], None, "zakonczone"
    _edit_state(tmp_path, bare)
    out = run(FakeAI(), posts)
    [r] = out["done"]
    assert r["marker"].get("from_place") and not r["marker"].get("approx") and r["drawn"]


def _drawn_by(tmp_path, place, changes, marker=None):
    """What the map gets for a work with this place and these changes."""
    town = SimpleNamespace(streets=FakeStreets(), _town_point=lambda t: (50.0, 20.004), _one=informacje.Informacje._one, _place_point=lambda *a, **k: [20.5, 50.5])
    return informacje.Informacje.geometry(town, {"town": "Miasto", "place": place, "fill": {"place": place, "changes": changes, "marker": marker}})


def test_a_junction_no_marker_names_is_found_from_any_two_streets(tmp_path):
    """"Słoneczna / Fatimska / Sitki": the first street's middle, 1.3 km from the crossing, stood for it (30.12.2026)."""
    changes, marker, _ = _drawn_by(tmp_path, "ul. Główna / ul. Nieznana / ul. Wschodnia", [{"k": "detour", "geo": [{"street": "Główna", "at": "Wschodnia"}, {"street": "Wschodnia", "at": "Główna"}]}])
    assert marker["at"] == [20.004, 50.0] and changes[0]["points"] == [[20.004, 50.0]]
    changes, _, missing = _drawn_by(tmp_path, "Główna", [{"k": "detour", "geo": [{"street": "Nieznana", "at": "Główna"}]}])
    assert not changes[0].get("points") and missing  # the geocoder would give the middle of one of them


def test_a_work_that_says_nothing_of_the_traffic_draws_its_own_street(tmp_path):
    _, marker, _ = _drawn_by(tmp_path, "Główna", [])
    assert len(marker["line"]) == 5 and marker["at"] == marker["line"][2]
    _, marker, _ = _drawn_by(tmp_path, "Główna / Zachodniego / Wschodnia", [])
    assert marker["line"] == [[20.002, 50.0], [20.004, 50.0]]
    _, marker, _ = _drawn_by(tmp_path, "Główna / Wschodnia", [])
    assert marker["at"] == [20.004, 50.0] and "line" not in marker  # a junction is a point
    _, marker, _ = _drawn_by(tmp_path, "Główna", [], {"street": "Główna", "at": None, "t": "Budowa drogi"})
    assert len(marker["line"]) == 5 and marker["t"] == "Budowa drogi"  # its marker was the street's middle: the street all the same
    for at in ("ul. Główna", "Główna", "cała ulica"):  # "at" the street itself: no place on it (Rady Europy, once more, 31.12.2026)
        _, marker, _ = _drawn_by(tmp_path, "Główna", [], {"street": "ul. Główna", "at": at, "t": "Budowa drogi"})
        assert len(marker["line"]) == 5
    _, marker, _ = _drawn_by(tmp_path, "Główna", [], {"street": "Główna", "at": "Wschodnia"})
    assert marker["at"] == [20.004, 50.0] and "line" not in marker
    _, marker, _ = _drawn_by(tmp_path, "Główna", [], {"street": "Główna", "at": "Wschodnia", "t": "Budowa drogi"})
    assert len(marker["line"]) == 5  # the street itself is built: whole, wherever the marker was put (live, 31.12.2026)
    _, marker, _ = _drawn_by(tmp_path, "Główna", [], {"street": "Główna", "at": "Wschodnia", "t": "Przebudowa sygnalizacji na ulicy"})
    assert "line" not in marker


def test_a_change_on_a_street_without_a_stretch_draws_the_whole_street():
    res = Resolver(FakeStreets(), "Miasto", 50.0, 20.004, ["Główna"])
    line = res.whole("Główna")
    assert line[0] in ([20.0, 50.0], [20.008, 50.0]) and len(line) == 5
    res.WHOLE_MAX_M = 100  # longer than that: not one street
    assert res.whole("Główna") is None and res.point("Główna", None)


def test_a_change_says_when_it_came(run):
    out = run(FakeAI(), _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta od 1.10")))
    [r] = out["items"]
    assert r["changes"][0]["since"] == "2026-10-01"  # its newest text (T9, made up, is dropped)


@pytest.mark.parametrize("rec, end", [
    ({"to": "2027-08-31"}, "2027-08-31"),
    ({"milestones": [{"t": "koniec_plan", "d": "2027-06-04"}], "to_text": "czerwiec 2027"}, "2027-06-04"),
    ({"milestones": [{"t": "koniec_plan", "d": "2027-06"}]}, "2027-06-30"),
    ({"to_text": "listopad 2026"}, "2026-11-30"),
    ({"to_text": "do końca lutego 2027 r."}, "2027-02-28"),
    ({"to_text": "grudzień 2026"}, "2026-12-31"),
    ({"to_text": "2027"}, "2027-12-31"),
    ({"to_text": "przełom 2026 i 2027"}, "2027-12-31"),
    ({"to_text": "do odwołania"}, None),
    ({}, None),
])
def test_planned_end(rec, end):
    assert informacje._planned_end(rec) == end


def test_stages_behind_us_are_not_drawn_after_the_end():
    """Lwowska's viaduct, 29.12.2026: a contract of "2025-01" and undated stages of running works stood past the finish flag."""
    dated = {"a": "2026-01-20", "b": "2026-04-29", "c": "2026-08-05"}
    st = lambda rec: [(m["t"], m.get("d"), m.get("by"), m.get("was")) for m in informacje._milestones(rec, dated)]  # noqa: E731
    # a month stays a month
    assert st({"status": "konczy", "milestones": [{"t": "umowa", "d": "2025-01"}, {"t": "koniec_plan", "d": "2026-12-31"}]}) == [
        ("umowa", "2025-01", None, None), ("koniec_plan", "2026-12-31", None, None)]
    # no date: known by the first text, no later than the stage after it; a passed plan without a date says nothing
    assert st({"status": "zakonczone", "milestones": [
        {"t": "umowa", "src": []}, {"t": "start", "d": None, "src": ["b"]}, {"t": "opoznienie", "src": ["b", "a"]},
        {"t": "koniec_plan", "n": "Pierwotny termin", "src": ["b"]}, {"t": "koniec", "src": ["c"]}]}) == [
        ("umowa", None, "2026-01-20", 1), ("start", None, "2026-01-20", 1), ("opoznienie", None, "2026-01-20", 1), ("koniec", None, "2026-08-05", 1)]
    # the work's own start; an end known only from the notice before the works has no day
    assert st({"status": "zakonczone", "from": "2026-08-11", "to": "2026-11-20", "milestones": [
        {"t": "start", "src": ["c"]}, {"t": "koniec", "src": ["c"]}]}) == [("start", "2026-08-11", None, None), ("koniec", None, None, 1)]
    # Plac Drzewny: stages no text is named for, before one whose day is known; not from a day still ahead
    assert st({"status": "trwa", "milestones": [{"t": "umowa", "src": []}, {"t": "start", "src": []}, {"t": "zmiana", "d": "2026-07-21"}]}) == [
        ("umowa", None, "2026-07-21", 1), ("start", None, "2026-07-21", 1), ("zmiana", "2026-07-21", None, None)]
    assert st({"status": "trwa", "milestones": [{"t": "start", "src": []}, {"t": "zmiana", "d": "2027-03-01"}]})[0] == ("start", None, None, 1)
    # not begun: still ahead; a planned end as the work's words give it, none when nobody does
    assert st({"status": "planowane", "milestones": [{"t": "start", "src": ["a"]}]}) == [("start", None, None, None)]
    assert st({"status": "trwa", "milestones": [{"t": "koniec_plan", "n": "Planowany termin"}]}) == []
    assert st({"status": "trwa", "to_text": "2027", "milestones": [{"t": "koniec_plan"}]}) == [("koniec_plan", "2027", None, None)]
    assert st({"status": "trwa", "to_text": "listopad 2027", "milestones": [{"t": "koniec_plan"}]}) == [("koniec_plan", "2027-11", None, None)]


def test_a_text_named_by_its_address_is_kept():
    """The previous answer sent along names its texts by address; the AI copied them and every reference was dropped."""
    ids = {"T1": "https://a.pl/1", "T2": "https://b.pl/T7-most"}
    full = {"milestones": [{"t": "start", "src": ["https://a.pl/1", "[T2]", "T1", "T9", "https://c.pl/T1"]}], "bus": {"src": ["T1, T2"]}}
    got = informacje.Informacje._resolve_refs(full, ids)
    assert got == {"milestones": [{"t": "start", "src": ["https://a.pl/1", "https://b.pl/T7-most"]}], "bus": {"src": ["https://a.pl/1", "https://b.pl/T7-most"]}}
    back = {u: i for i, u in ids.items()}
    assert informacje.Informacje._short_refs({**got, "title": "x", "gone": {"src": ["https://z.pl"]}}, back) == {
        "milestones": [{"t": "start", "src": ["T1", "T2"]}], "bus": {"src": ["T1", "T2"]}, "title": "x", "gone": {"src": []}}


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="no node")
@pytest.mark.parametrize("stages, line", [
    ([{"t": "umowa", "d": "2025-01"}, {"t": "start", "d": "2025-01"}, {"t": "koniec_plan", "d": "2026-01"}, {"t": "koniec_plan", "d": "2026-12-31"}],
     "umowa sty 2025|start sty 2025|koniec_plan sty 2026|dziś|koniec_plan 31 gru 2026"),
    ([{"t": "umowa", "was": 1}, {"t": "start", "by": "2026-01-20", "was": 1}, {"t": "koniec_plan"}], "umowa ?|start przed 20 sty 2026|dziś|koniec_plan ?"),
    ([{"t": "umowa", "d": "2026-09-04"}, {"t": "zmiana", "d": "2027-03"}, {"t": "koniec_plan", "d": "2027-06-04"}],
     "umowa 4 wrz 2026|dziś|zmiana mar 2027|koniec_plan 4 cze 2027"),
    # Co tu powstaje: finished nobody knows when; an opening planned for a year
    ([{"t": "pozwolenie", "d": "2024-05-06"}, {"t": "koniec", "d": "", "was": 1}], "pozwolenie 6 maj 2024|koniec ?|dziś"),
    ([{"t": "pozwolenie", "d": "2024-05-06"}, {"t": "koniec", "d": "2027"}], "pozwolenie 6 maj 2024|dziś|koniec 2027"),
])
def test_the_time_line_in_order(stages, line):
    import json
    import subprocess
    from pathlib import Path
    js = (Path(informacje.__file__).parent.parent / "web/informacje.js").read_text(encoding="utf-8")
    consts = [ln for ln in js.splitlines() if ln.startswith(("const MON =", "const D =", "const isDate =", "const fd ="))]
    code = "\n".join(["const TODAY = new Date('2026-12-29T12:00:00'), todayKey = () => '2026-12-29';", *consts,
                      js[js.index("const osKey"):js.index("W.os = ")],
                      f"console.log(osStops({{milestones: {json.dumps(stages)}}}).map(s => s.now ? 'dziś' : s.t + ' ' + osLab(s)).join('|'))"])
    assert subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout.strip() == line


@pytest.mark.parametrize("rec, quiet", [
    # a water main from September, detour "until revoked": nothing since → off the lists
    ({"status": "trwa", "timeline": [{"d": "2026-09-23"}, {"d": "2026-09-11"}]}, "2026-09-23"),
    # named three weeks ago: still on
    ({"status": "trwa", "timeline": [{"d": "2026-12-02"}], "to_text": "listopad 2026"}, None),
    # quiet, but its planned end is ahead (a year-long rebuild): still on
    ({"status": "trwa", "timeline": [{"d": "2026-11-13"}], "to": "2027-09-30"}, None),
    ({"status": "trwa", "timeline": [{"d": "2026-09-04"}], "milestones": [{"t": "koniec_plan", "d": "2027-06-04"}]}, None),
    # quiet and its planned end passed
    ({"status": "konczy", "timeline": [{"d": "2026-10-01"}], "to": "2026-11-30"}, "2026-10-01"),
    ({"status": "planowane", "timeline": [{"d": "2026-10-06"}]}, "2026-10-06"),
    # finished ones keep their own list
    ({"status": "zakonczone", "timeline": [{"d": "2026-09-01"}]}, None),
])
def test_quiet_works(rec, quiet):
    from datetime import date
    assert informacje._quiet(rec, date(2026, 12, 23)) == quiet


class RoundaboutStreets(FakeStreets):
    """Główna and Wschodnia meet at a roundabout nobody named; elsewhere in town a named one ("Rondo Fieldorfa") that a
    name search or the geocoder would take for "rondo"."""

    def __init__(self):
        super().__init__()
        self.all.append(_way(4, "Rondo Generała Fieldorfa", [(50.01, 20.0), (50.011, 20.0)], [40, 41]))
        # Północna ends 30 m short of Główna's node at Wschodnia (drawn apart, as a roundabout under construction is)
        self.all.append(_way(5, "Północna", [(50.003, 20.0042), (50.00027, 20.0042)], [50, 51]))


@pytest.mark.parametrize("said, junction", [
    ("rondo", True), ("ronda", True), ("rondzie", True), ("tymczasowe rondo", True), ("skrzyżowanie", True),
    ("Rondo Fieldorfa", False), ("rondo Owintar", False), ("Krakowska", False), (None, False),
])
def test_junction_words(said, junction):
    from tarnow_events.informacje.streets import is_junction_word
    assert is_junction_word(said) is junction


def test_a_roundabout_without_a_name_is_where_the_works_streets_meet():
    """Owintar: "Sikorskiego od Mościckiego do ronda" was drawn up to another roundabout in town (the geocoder's)."""
    r = Resolver(RoundaboutStreets(), "Miasto", 50.0, 20.004, ["Główna"], hub=["Wschodnia", "Północna", "Główna"],
                 place=lambda name: [20.0, 50.01])  # the geocoder: the named roundabout, the wrong one
    assert r.stretch("Główna", "Zachodniego", "rondo") == [[20.002, 50.0], [20.004, 50.0]]
    assert r.point("Główna", "rondo") == [20.004, 50.0]
    assert r.between("Zachodniego", "rondo") is None
    # no other street of the work's place: nothing, not a guess
    lone = Resolver(RoundaboutStreets(), "Miasto", 50.0, 20.004, ["Główna"], hub=["Główna"])
    assert lone.point("Główna", "rondo") is None


# ── two works on one street (Lwowska, 26.12.2026) ────────────────────────────────────────────

EAST, VIADUCT = "2026-04-28/rozbudowa-ulicy-lwowskiej", "2026-07-15/przebudowa-lwowskiej-pod-wiaduktem"


class LwowskaAI(FakeAI):
    """Discovery takes every Lwowska article for the known work, as the real one did; the work itself compares stretches."""

    def ask_info(self, prompt, schema):
        import re
        self.budget -= 1
        if schema is prompts.LINK_SCHEMA:
            return {"road": True, "work": None, "name": "Rozbudowa ulicy Lwowskiej", "place": "Lwowska / Szara", "town": "Tarnów",
                    "keywords": ["Lwowska szpital"], "why": "ruch"}
        if schema is prompts.DISCOVER_SCHEMA:
            self.asked.append("discover")
            items = []
            for n in re.findall(r"\n\[A(\d+)\]", prompt):
                items.append({"id": f"A{n}", "why": "Lwowska", "work": EAST})
            return {"items": items}
        if schema is prompts.REFUSED_SCHEMA:
            self.asked.append("discover")
            assert f"\n{EAST}: " not in prompt and "Rozbudowa ulicy Lwowskiej" not in prompt
            return {"works": [{"articles": [f"A{n}" for n in re.findall(r"\n\[A(\d+)\]", prompt)], "stretch": "od Orkana do ronda",
                               "large": True, "name": "Przebudowa Lwowskiej pod wiaduktem", "place": "Lwowska / Orkana",
                               "town": "Tarnów", "keywords": ["Lwowska Orkana"], "why": "inny odcinek"}]}
        if schema is prompts.STRETCH_SCHEMA:
            assert "Praca drogowa: Rozbudowa" in prompt  # the viaduct's is known from the articles it was made of
            return {"stretch": "od szpitala do granicy miasta"}
        if schema is prompts.RELEVANT_SCHEMA:
            self.asked.append("relevant")
            head, arts = prompt.split("Artykuły:")
            assert ("odcinek: od szpitala" if "Inwestycja: Rozbudowa" in head else "odcinek: od Orkana") in head
            east = "Inwestycja: Rozbudowa" in head
            items = []
            for n, body in re.findall(r"\[A(\d+)\](.*?)(?=\n\n\[A|\Z)", arts, re.S):
                here, there = ("szpital" in body, "Orkana" in body) if east else ("Orkana" in body, "szpital" in body)
                # "about" is wrong on purpose: the answer on the stretch decides
                items.append({"id": f"A{n}", "section": "oba" if here and there else "ten" if here else "inny", "about": True,
                              "ty": "postep", "why": "odcinek"})
            return {"items": items}
        ans = super().ask_info(prompt, schema)
        return {**ans, "title": "Przebudowa ulicy Lwowskiej"} if schema is prompts.FILL_SCHEMA else ans


LWOWSKA_POST = ("https://board.example/lwowska", "2026-04-28", "Rozbudowa ul. Lwowskiej rusza",
                "Lwowska w Tarnowie od szpitala do granicy miasta.")
LWOWSKA_NEWS = [fetch.Text(f"https://news.example/{u}", d, t, b, "news", "Gazeta", "news") for u, d, t, b in [
    ("oba", "2026-05-06", "Źle przygotowano przebudowę Lwowskiej",
     "Tarnów: Lwowska od szpitala do granicy miasta rusza, a odcinek od ronda do Orkana stoi."),
    ("ulewa", "2026-07-15", "Kolejny etap remontu Lwowskiej opóźni się", "Tarnów, Lwowska: tymczasowe rondo przy Orkana."),
    ("rondo", "2026-07-23", "Zmiana organizacji ruchu na tymczasowym rondzie", "Tarnów, Lwowska / Orkana / Słoneczna."),
    ("szpital", "2026-08-03", "Zmiana organizacji ruchu pod szpitalem", "Tarnów, Lwowska / Szara, dojazd pod szpital."),
    ("finisz", "2026-12-24", "Przebudowa ul. Lwowskiej pod wiaduktem na finiszu", "Tarnów, Lwowska między Orkana a rondem."),
]]


@pytest.mark.parametrize("already_wrong", [False, True])
def test_two_stretches_of_one_street_are_two_works(run, tmp_path, monkeypatch, already_wrong):
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(LWOWSKA_NEWS), True))
    posts = _texts(LWOWSKA_POST)
    if already_wrong:  # the live state: every article taken at discovery's word, under the older prompts
        run(LwowskaAI(), posts, today="2026-12-25")

        def before_the_fix(s):
            s["works"].pop(VIADUCT), s["rel"].pop(VIADUCT)
            for t in LWOWSKA_NEWS:
                s["rel"][EAST][t.url] = {"v": prompts.RELEVANT_VERSION - 1, "about": True, "why": "jest już na liście"}
                s["disc"][t.url] = {"v": prompts.DISCOVER_VERSION - 1, "work": EAST}
        _edit_state(tmp_path, before_the_fix)
    out = run(LwowskaAI(), posts, today="2026-12-26")
    on = {r["id"]: {t["u"].rsplit("/", 1)[1] for t in r["timeline"]} for r in out["all"]}
    assert on == {EAST: {"lwowska", "oba", "szpital"}, VIADUCT: {"oba", "ulewa", "rondo", "finisz"}}
    ai = LwowskaAI()  # the next build changes nothing and asks nothing
    again = run(ai, posts, today="2026-12-26")
    assert ai.asked == [] and {r["id"] for r in again["all"]} == {EAST, VIADUCT}


def test_a_work_made_from_an_article_another_refused_is_not_its_twin(run, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(LWOWSKA_NEWS), True))
    posts = _texts(LWOWSKA_POST)
    run(LwowskaAI(), posts, today="2026-12-26")

    def shared(s):  # articles on both stretches: most of the viaduct's
        for n in range(6):
            u = f"https://news.example/oba{n}"
            s["texts"][u] = {**s["texts"]["https://news.example/oba"], "url": u}
            for w in (EAST, VIADUCT):
                s["rel"][w][u] = {"v": prompts.RELEVANT_VERSION, "about": True}
    _edit_state(tmp_path, shared)
    out = run(LwowskaAI(), posts, today="2026-12-26")
    assert {r["id"] for r in out["all"]} == {EAST, VIADUCT}


def test_a_place_the_map_does_not_know_draws_the_works_own_stretch(run, tmp_path):
    posts = _texts(("https://board.example/rondo", "2026-10-01", "Rondo", "Wschodnia zamknięta"))
    run(FakeAI(), posts)

    def under_the_viaduct(s):
        w = s["works"]["2026-10-01/przebudowa-ronda"]
        w["place"] = "ul. Główna / ul. Zachodniego / Wschodnia"
        w["fill"]["changes"] = [{"k": "narrow", "w": "Zwężenie", "d": "Pod wiaduktem.", "geo": [{"street": "Główna", "at": "wiadukt kolejowy"}]},
                                {"k": "narrow", "w": "Inna", "d": "Gdzie indziej.", "geo": [{"street": "Boczna", "at": "wiadukt kolejowy"}]}]
    _edit_state(tmp_path, under_the_viaduct)
    [r] = run(FakeAI(), posts)["items"]
    assert r["changes"][0]["lines"] == [[[20.002, 50.0], [20.004, 50.0]]]
    assert not r["changes"][1]["lines"] and not r["changes"][1].get("points")  # another street: nothing made up


def test_older_answers_the_new_question_cannot_change_stand(run, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(LWOWSKA_NEWS), True))
    posts = _texts(LWOWSKA_POST)
    run(LwowskaAI(), posts, today="2026-12-26")

    def older(s):
        for rel in s["rel"].values():
            for r in rel.values():
                if r.get("about") is False:
                    r["v"] = 4
        for d in s["disc"].values():
            d["v"] = 2
    _edit_state(tmp_path, older)
    ai = LwowskaAI()
    assert {r["id"] for r in run(ai, posts, today="2026-12-26")["all"]} == {EAST, VIADUCT} and ai.asked == []


def test_works_of_one_street_are_read_first(run, tmp_path, monkeypatch):
    posts = _texts(LWOWSKA_POST)
    run(LwowskaAI(), posts, today="2026-12-26")

    def more(s):
        for wid, place, d in [("2026-12-20/a", "Zgody / Zuchów", "2026-12-20"), ("2026-09-16/b", "Plac Drzewny / Lwowska", "2026-09-16")]:
            u = f"https://board.example/{wid}"
            s["texts"][u] = {"url": u, "date": d, "title": wid, "body": "x", "kind": "board", "name": "Z", "src": "z", "h": "x"}
            s["works"][wid] = {"id": wid, "name": wid, "place": place, "town": "Tarnów", "keywords": [], "posts": [u], "news_checked": {}}
            s["rel"][wid] = {}
    _edit_state(tmp_path, more)
    order = []
    monkeypatch.setattr(Informacje, "_stretch", lambda self, w: True)
    monkeypatch.setattr(Informacje, "fill", lambda self, works=None: None)
    monkeypatch.setattr(Informacje, "search_news", lambda self, works=None: order.extend(w["id"] for w in works))
    run(LwowskaAI(), posts, today="2026-12-26")
    assert order.index("2026-09-16/b") < order.index("2026-12-20/a") and order.index(EAST) < order.index("2026-12-20/a")


def test_a_stretch_discovery_passed_over_gets_its_page(run, tmp_path, monkeypatch):
    """The live state of 27.12.2026: the known work refused the newest article, asked alone and answered badly; the
    others were once "neither known nor new" and no work ever had them."""
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(LWOWSKA_NEWS), True))
    posts = _texts(LWOWSKA_POST)
    run(LwowskaAI(), posts, today="2026-12-26")
    ours = [t.url for t in LWOWSKA_NEWS if t.url.rsplit("/", 1)[1] in ("ulewa", "finisz")]

    def dead_end(s):
        s["works"].pop(VIADUCT), s["rel"].pop(VIADUCT)
        for u in ours:
            s["rel"][EAST].pop(u, None)
            s["disc"][u] = {"v": 2, "why": "już trwa"}
        s["rel"][EAST][ours[1]] = {"v": prompts.RELEVANT_VERSION, "about": False, "why": "inny odcinek"}
        s["disc"][ours[1]] = {"v": prompts.DISCOVER_VERSION, "why": "żadna duża praca drogowa", "again": True}
    _edit_state(tmp_path, dead_end)

    class Together(LwowskaAI):
        def ask_info(self, prompt, schema):
            if schema is prompts.REFUSED_SCHEMA:  # both in one question; the refusing work is named all the same
                self.asked.append("discover")
                assert "[A2]" in prompt
                return {"works": [{"articles": ["[A1]", "[A2]"], "stretch": "od Orkana do ronda", "work": EAST, "large": True,
                                   "name": "Przebudowa Lwowskiej pod wiaduktem", "place": "Lwowska / Orkana", "town": "Tarnów",
                                   "keywords": ["Lwowska Orkana"], "why": "inny odcinek"}]}
            return super().ask_info(prompt, schema)
    out = run(Together(), posts, today="2026-12-27")
    [new] = [r for r in out["all"] if r["id"] != EAST]
    assert "wiaduktem" in new["id"].replace("-", " ") and set(ours) <= {t["u"] for t in new["timeline"]}
    ai = Together()
    assert len(run(ai, posts, today="2026-12-27")["all"]) == 2 and ai.asked == []


def test_a_work_of_passed_over_articles_is_on_the_known_works_street(run, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(LWOWSKA_NEWS), True))
    posts = _texts(LWOWSKA_POST)
    run(LwowskaAI(), posts, today="2026-12-26")
    market = "2026-05-18/remont-placu-targowego"

    def elsewhere(s):
        s["works"][VIADUCT]["apart"] = EAST
        s["works"][market] = {**s["works"][VIADUCT], "id": market, "name": "Remont placu targowego", "place": "Plac Targowy",
                              "keywords": ["plac targowy", "remont"]}
        s["rel"][market] = {}
    _edit_state(tmp_path, elsewhere)
    assert {r["id"] for r in run(LwowskaAI(), posts, today="2026-12-26")["all"]} == {EAST, VIADUCT}  # one made before goes

    def passed_over(s):
        s["works"].pop(VIADUCT), s["rel"].pop(VIADUCT)
        for t in LWOWSKA_NEWS:
            s["disc"][t.url] = {"v": 2, "why": "nie"}
    _edit_state(tmp_path, passed_over)

    class Market(LwowskaAI):
        def ask_info(self, prompt, schema):
            if schema is prompts.REFUSED_SCHEMA:
                return {"works": [{"articles": ["A1"], "stretch": "plac", "large": True, "name": "Remont placu targowego",
                                   "place": "Plac Targowy", "town": "Tarnów", "keywords": ["plac targowy"], "why": "kostka"}]}
            return super().ask_info(prompt, schema)
    assert {r["id"] for r in run(Market(), posts, today="2026-12-26")["all"]} == {EAST}


def test_a_work_from_the_news_is_not_taken_over_by_another(run, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: (list(LWOWSKA_NEWS), True))
    posts = _texts(LWOWSKA_POST)
    run(LwowskaAI(), posts, today="2026-12-26")
    side, seed = "2026-10-16/remont-ulicy-srodkowej", "https://news.example/srodkowa"

    def taken_over(s):
        s["texts"][seed] = {**s["texts"][LWOWSKA_NEWS[0].url], "url": seed, "title": "Utrudnienia na ul. Środkowej",
                            "body": "Remont ulicy Środkowej w Tarnowie."}
        s["works"][side] = {**s["works"][VIADUCT], "id": side, "name": "Remont ulicy Środkowej", "place": "Środkowa",
                            "keywords": ["Środkowa", "Wiadukt"], "seed": seed}
        s["works"][side].pop("apart", None)
        s["rel"][side] = {u: {"v": prompts.RELEVANT_VERSION, "about": True} for u in [seed, *(t.url for t in LWOWSKA_NEWS)]}
        s["disc"][seed] = {"v": prompts.DISCOVER_VERSION, "work": side, "new": True}
    _edit_state(tmp_path, taken_over)
    given = []

    class Fill(LwowskaAI):
        def ask_info(self, prompt, schema):
            if schema is prompts.STRETCH_SCHEMA:
                return {"stretch": "cała ulica"}
            ans = super().ask_info(prompt, schema)
            if schema is prompts.FILL_SCHEMA:
                given.append(prompt)
                ans = {**ans, "title": self.title}
            return ans
    ai = Fill()
    ai.title = "Przebudowa Lwowskiej"  # still about the other one: not shown
    out = run(ai, posts, today="2026-12-26")
    assert len(given) == 1 and "Środkowej" in given[0] and "Lwowsk" not in given[0].split("Środkowej", 1)[1]
    assert side in {r["id"] for r in out["unshown"]} and {r["id"] for r in out["all"]} == {EAST, VIADUCT}


def test_the_end_of_a_detour_makes_no_page_of_its_own(run):
    ai = FakeAI()
    out = run(ai, _texts(("https://board.example/koniec", "2026-10-01", "Zakończenie objazdu na trasie linii nr 0, 3 i 6", "Linie wracają na stałe trasy.")))
    assert not (out or {}).get("items") and ai.asked == ["link"]


def test_what_a_page_s_answer_is_cleared_of():
    from tarnow_events.informacje import _cleared
    texts = [{"title": "Lwowska", "body": "Budowa wiaduktu potrwa do 2027 roku."}]
    got = _cleared({"what": "Nowy wiadukt (T10, T11).", "to": "2027-01-01", "changes": [{"d": "Ruch wahadłowy [T3]. Linia T1"}]}, texts)
    assert got == {"what": "Nowy wiadukt.", "to": None, "to_text": "2027", "changes": [{"d": "Ruch wahadłowy. Linia T1"}]}
    assert _cleared({"to": "2027-01-01"}, [{"title": "x", "body": "Zamknięte do 1 stycznia 2027."}])["to"] == "2027-01-01"


def test_street_view_stands_where_the_owner_wants_it():
    """30.12.2026: the building permits, the road works (one link, the main point) and the polling places; not the calendar's map."""
    web = Path(informacje.__file__).parent.parent / "web"
    text = {n: (web / n).read_text(encoding="utf-8") for n in ("informacje.js", "powstaje.js", "wybory.js", "kalendarz.html", "radny.js")}
    assert "streetView(it.marker.at" in text["informacje.js"] and "!it.marker.approx" in text["informacje.js"]
    assert text["informacje.js"].count("map_action=pano") == text["wybory.js"].count("map_action=pano") == 1
    assert "streetView(it.at" in text["powstaje.js"]
    assert "map_action=pano" not in text["kalendarz.html"] + text["radny.js"]


@pytest.mark.parametrize("said, shown", [
    ("9 miesięcy od podpisania umowy", "9 miesięcy od podpisania umowy"),
    ("11 grudnia 2026 r. do godz. 08:00", "11 grudnia 2026 r. do godz. 08:00"),
    ("za około 2 lata od rozpoczęcia inwestycji (2028 rok przy 13 miesiącach kontraktu) / 13 miesięcy. Wait, from_text/to_text are not required.",
     "za około 2 lata od rozpoczęcia inwestycji"),
    ("koniec 2027 roku. Exact end date unstated explicitly as a single calendar day, let's keep null", "koniec 2027 roku"),
    ("the end date is not stated anywhere in the texts and so it should be left out of the answer", None),
    (None, None),
])
def test_a_date_said_in_words_carries_no_notes_of_the_ai(said, shown):
    assert informacje._date_words(said) == shown


@pytest.mark.parametrize("at_once", [1, 3])
def test_an_article_that_names_nothing_of_the_work_is_not_asked_about(run, monkeypatch, at_once):
    """A search word like "organizacja ruchu" brings every article with it: thousands for all the works (31.12.2026)."""
    posts = _texts(LWOWSKA_POST)
    more = [fetch.Text("https://news.example/kolej", "2026-08-04", "Koniec lata", "Tarnów: pod szpitalem festyn, organizacja ruchu zmieniona.", "news", "Gazeta", "news"),
            fetch.Text("https://news.example/bez-nazwy", "2026-08-05", "Zamiast ronda skrzyżowanie ze światłami?", "Tarnów, przy szpitalu.", "news", "Gazeta", "news"),
            *(fetch.Text(f"https://news.example/{n}", "2026-08-06", "Zmiana organizacji ruchu", f"Tarnów, Lwowska pod szpitalem, dzień {n}.", "news", "Gazeta", "news") for n in range(25))]
    monkeypatch.setattr(fetch, "news_search", lambda src, words, since: ([*LWOWSKA_NEWS, *more], True))
    monkeypatch.setattr(informacje, "mentions", lambda text, phrase: True)
    shown = []

    class Ai(LwowskaAI):
        def ask_info(self, prompt, schema):
            if schema is prompts.RELEVANT_SCHEMA:
                shown.append(prompt.split("Artykuły:")[1])
            return super().ask_info(prompt, schema)
    monkeypatch.setattr(Ai, "at_once", at_once, raising=False)
    out = run(Ai(budget=999), posts, today="2026-12-26")
    asked = "".join(shown)
    assert "Koniec lata" not in asked and "Zamiast ronda" in asked and out["stats"]["ai_waiting"] == 0
    east = next(r for r in out["all"] if r["id"] == EAST)
    assert {f"https://news.example/{n}" for n in range(25)} <= {t["u"] for t in east["timeline"]}


def test_the_names_a_work_goes_by():
    names = lambda name, place, *keywords: Informacje._said_names(None, {"name": name, "place": place, "town": "Tarnów", "keywords": keywords})  # noqa: E731
    assert names("Remont ronda w Tarnowie", "Rondo", "remont", "Tarnów organizacja ruchu") == set()  # nothing to go by: every article is asked about
    got = names("Przebudowa ulicy Lwowskiej w Tarnowie", "Lwowska / Orkana")
    assert got and all(any(f"ul. {x}".lower().find(n) > 0 for n in got) for x in ("Lwowska", "Lwowskiej", "Orkana")) and not any(n in "tarnowie" for n in got)


def test_the_line_that_sends_readers_to_the_source():
    """Owner, 31.12.2026: events, contests, every Kronika and the footer; not the pages of public registers."""
    from tarnow_events import nawigacja, seo
    page = (Path(site.__file__).parent.parent / "web/kalendarz.html").read_text(encoding="utf-8")
    assert seo.READ_EVENT in page and seo.READ_CONTEST in page  # the calendar's window says the same as the event's page
    js = (Path(site.__file__).parent.parent / "web/informacje.js").read_text(encoding="utf-8")
    assert js.count("Po pełne informacje zajrzyj") == 1 and "menu_book" in site.icons(js)
    assert "zachęcamy do czytania ich" in nawigacja.footer()
