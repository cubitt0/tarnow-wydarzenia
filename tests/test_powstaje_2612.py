"""/co-tu-powstaje/: the register read, places and their addresses, the AI's part, Kronika every 3 days, the pages."""
import io
import json
import re
import zipfile
from datetime import datetime

import pytest

from tarnow_events import nawigacja, powstaje as P
from tarnow_events.informacje import fetch
from tarnow_events.models import TZ

COLS = ("numer_gunb;nazwa_organu;data_wplywu_wniosku;numer_decyzji_urzedu;data_wydania_decyzji;nazwa_inwestor;terc;ulica;nr_domu;kategoria;"
        "nazwa_zamierzenia_bud;nazwa_zam_budowlanego;kubatura;jednosta_numer_ew;obreb_numer;numer_dzialki").split(";")
BASE = dict(zip(COLS, ["A/1", "Prezydent Miasta Tarnów", "2026-01-02 00:00:00", "1/2026", "2026-03-04 00:00:00", '"BUDEX" SP. Z O.O.', "1263011", "Mroźna", "5", "XIII",
                       "budowa nowego/nowych obiektów budowlanych", "BUDOWA BUDYNKU; WIELORODZINNEGO", "9000,5", "126301_1", "0007", "12/3"]))
SQUARE = [[20.0, 50.0], [20.001, 50.0], [20.001, 50.001], [20.0, 50.0]]
NEWS = [{"id": "rdn", "name": "RDN", "url": "https://rdn.pl"}]


def register(*rows):
    f = io.BytesIO()
    text = ";".join(COLS) + "\n" + "\n".join(";".join(f'"{str(v).replace(chr(34), chr(34) * 2)}"' for v in {**BASE, **r}.values()) for r in rows)
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("wynik.csv", text)
    f.seek(0)
    return f


def test_register_keeps_the_big_and_the_public():
    got = P.read_register(register(
        {}, {"numer_dzialki": "12/4"},  # the same decision's second plot
        {"numer_gunb": "A/2", "numer_decyzji_urzedu": "2/2026", "kategoria": "I"},
        {"numer_gunb": "A/3", "numer_decyzji_urzedu": "3/2026", "kubatura": "300"},
        {"numer_gunb": "A/4", "numer_decyzji_urzedu": "4/2026", "nazwa_inwestor": ""},
        {"numer_gunb": "A/5", "numer_decyzji_urzedu": "5/2026", "terc": "1261011", "jednosta_numer_ew": "126101_1"},
        {"numer_gunb": "A/6", "numer_decyzji_urzedu": "6/2026", "nazwa_zam_budowlanego": "MONTAŻ WINDY W BUDYNKU"},
        {"numer_gunb": "A/7", "numer_decyzji_urzedu": "7/2023", "data_wydania_decyzji": "2023-12-30 00:00:00"},
        {"numer_gunb": "A/8", "numer_decyzji_urzedu": "8/2026", "nazwa_inwestor": "FHU JANEX JAN KOWALSKI", "numer_dzialki": "99"}))
    assert [p["id"] for p in got] == ["A/8", "A/4", "A/1"]
    assert got.pop(1)["inw"] == "nie podano w rejestrze"
    assert got[1]["dz"] == ["126301_1.0007.12/3", "126301_1.0007.12/4"] and got[1]["of"] == "BUDOWA BUDYNKU; WIELORODZINNEGO" and got[1]["m3"] == 9000.5
    assert got[0]["inw"] == "firma prywatna" and got[1]["inw"] == "BUDEX SP. Z O.O."


def test_register_with_other_columns_is_refused():
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("wynik.csv", "a;b\n1;2\n")
    f.seek(0)
    with pytest.raises(ValueError):
        P.read_register(f)


@pytest.mark.parametrize("name, shown", [("DINO POLSKA S.A.", "DINO POLSKA S.A."), ("Gmina Miasta Tarnowa", "Gmina Miasta Tarnowa"), ("ŚRUBTAR S.C. DAWID W.", "firma prywatna"),
                                         ("Jan Nowak prowadzący działalność Nowak Sp. z o.o.", "firma prywatna"), ("PRZEDSIĘBIORSTWO HANDLOWE JAN NOWAK", "firma prywatna")])
def test_investor(name, shown):
    assert P.investor(name) == shown == P.investor(shown)


class AI:
    def __init__(self, left=99):
        self.left, self.names, self.kronika, self.quote = left, 0, 0, "Wczoraj otwarto nowy budynek."

    def info_budget_left(self):
        return self.left > 0

    def ask_info(self, prompt, schema):
        self.left -= 1
        if schema is P.NAMES_SCHEMA:
            self.names += 1
            return {"items": [{"id": i, "nazwa": "Blok przy Mroźnej", "rodzaj": "m", "pokaz": True, "slowa": ["Budex Mroźna"]} for i in re.findall(r"(?m)^id (\d+):", prompt)]}
        self.kronika += 1
        return {"items": [{"nr": int(n), "o_tym": "Budex" in t, "rodzaj": "postep", "stan": "gotowe", "plan": "", "cytat": self.quote} for n, t in re.findall(r"### nr (\d+) · \S+\n(.*)", prompt)]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"read": "2026-12-01", "permits": [], "plots": {}, "names": {}, "slugs": {}, "places": {}, "kronika": {}}))
    monkeypatch.setattr(P, "SEED", seed)
    monkeypatch.setattr(P.Powstaje, "outline", lambda self, plot: SQUARE)

    def silent():
        raise OSError("no service")
    monkeypatch.setattr(P.http, "client", silent)  # the county's register of buildings
    monkeypatch.setattr(P.inwestor, "look", lambda *a: {})
    monkeypatch.setattr(P.przetargi.Bulletin, "read", lambda self: True)
    monkeypatch.setattr(P.strony, "building_sites", lambda: [])
    monkeypatch.setattr(P.strony, "icon", lambda url: None)
    monkeypatch.setattr(P.strony, "find_site", lambda *a: "")
    asked = []

    def search(site, words, since):
        asked.append((words, since.date().isoformat()))
        return [fetch.Text("https://rdn.pl/1", "2026-05-01", "Budex buduje", "Budex, ulica Mroźna", "rdn", "RDN", "news"), fetch.Text("https://rdn.pl/2", "2026-05-02", "Mroźna zima", "Budex, ulica Mroźna", "rdn", "RDN", "news")], True
    monkeypatch.setattr(fetch, "news_search", search)

    def go(rows, day, ai=None):
        monkeypatch.setattr(P.Powstaje, "read", lambda self: self.state.update(permits=P.read_register(register(*rows)), read=day))
        ai = ai or AI()
        return P.Powstaje(tmp_path, ai, None, datetime.fromisoformat(day + "T12:00:00").replace(tzinfo=TZ), NEWS).run(), ai, asked
    return go


def test_a_place_keeps_its_address_when_the_design_changes(world):
    a, _, _ = world([{}], "2026-06-01")
    assert a["items"][0]["id"] == "blok-przy-mroznej" and a["items"][0]["g"] == [SQUARE]
    b, _, _ = world([{}, {"numer_gunb": "B/1", "numer_decyzji_urzedu": "9/2026", "data_wydania_decyzji": "2026-07-01 00:00:00"},
                     {"numer_gunb": "C/1", "numer_decyzji_urzedu": "10/2026", "numer_dzialki": "77"}], "2026-07-02")
    assert [(r["id"], r["d"], r["first"]) for r in b["items"]] == [("blok-przy-mroznej", "2026-07-01", "2026-03-04"), ("blok-przy-mroznej-2", "2026-03-04", "2026-03-04")]
    assert [m["t"] for m in b["items"][0]["milestones"]] == ["wniosek", "pozwolenie", "zmiana"]


def test_kronika_every_three_days_and_each_text_once(world):
    a, ai, asked = world([{}], "2026-06-01")
    assert [t["title"] for t in a["items"][0]["timeline"]] == ["Budex buduje"] and ai.kronika == 1 and len(asked) == 1
    _, ai, asked = world([{}], "2026-06-03")
    assert len(asked) == 1 and ai.left == 99
    c, ai, asked = world([{}], "2026-06-04")
    assert len(asked) == 2 and asked[1][1] == "2026-05-27" and ai.kronika == 0 and len(c["items"][0]["timeline"]) == 1


def test_articles_judged_by_an_older_question_are_read_before_new_places(world, monkeypatch, tmp_path):
    world([{}], "2026-06-01")
    monkeypatch.setattr(P, "KRONIKA_VERSION", P.KRONIKA_VERSION + 1)
    monkeypatch.setattr(P, "KRONIKA_PER_BUILD", 1)
    world([{}, {"numer_gunb": "B/1", "numer_decyzji_urzedu": "9/2026", "numer_dzialki": "77"}], "2026-06-02")
    kept = json.loads((tmp_path / "powstaje" / "state.json").read_text())["kronika"]
    assert [t["v"] for t in kept["blok-przy-mroznej"]["texts"].values() if t["o"]] == [P.KRONIKA_VERSION] and not kept.get("blok-przy-mroznej-2", {}).get("texts")


def test_without_the_ai_nothing_gets_an_address(world):
    data, _, _ = world([{}], "2026-06-01", AI(left=0))
    assert data["items"] == []


def test_seed_and_pages(tmp_path):
    data = P.load(tmp_path / "cache", datetime(2026, 12, 26, tzinfo=TZ))
    assert len(data["items"]) >= 50 and sum(bool(r["g"]) for r in data["items"]) >= 45
    assert len({r["id"] for r in data["items"]}) == len(data["items"])
    out = tmp_path / "public"
    out.mkdir()
    urls = P.write_pages(out, "https://x.pl", data)
    assert urls[0][0] == "https://x.pl/co-tu-powstaje/" and len(urls) == len(data["items"]) + 1
    for u in urls:
        page = (out / u[0].removeprefix("https://x.pl/") / "index.html").read_text()
        assert f'<link rel="canonical" href="{u[0]}">' in page and 'href="/"' in page and not re.search(r"__[A-Z]+__|<!--TEXT-->", page)
    hotel = (out / "co-tu-powstaje/hotel-w-mlynie-szancera/index.html").read_text()
    assert "Hotel w Młynie Szancera" in hotel and 'data-open="hotel-w-mlynie-szancera"' in hotel and "Kronika" in hotel
    assert "SPRING = {" in (out / "co-tu-powstaje/strona.js").read_text()
    # the calendar's theme button, its three icons in the font
    assert 'id="theme"' in hotel and 'id="toast"' in hotel and "const pageTheme = " in (out / "co-tu-powstaje/strona.js").read_text()
    assert {"brightness_auto", "light_mode", "dark_mode", "menu_book"} <= set(hotel.split("icon_names=")[1].split('"')[0].split(","))
    seed = json.loads(P.SEED.read_text())
    assert all(p["inw"] == P.investor(p["inw"]) for p in seed["permits"])


def test_the_link_is_in_the_header_the_menu_and_the_footer_only():
    page = (P.WEB / "kalendarz.html").read_text()
    menu, foot = nawigacja.menu(), nawigacja.footer()
    assert page.count("/co-tu-powstaje/") == 3 and nawigacja.sections().count("/co-tu-powstaje/") == menu.count("/co-tu-powstaje/") == foot.count("/co-tu-powstaje/") == 1


def test_a_build_without_informacje_asks_nobody(tmp_path, monkeypatch):
    """26.12.2026: the pipeline's own tests read the register and hundreds of plots for real; the job hung and no build could be published."""
    from types import SimpleNamespace
    from tarnow_events import pipeline
    monkeypatch.setattr(P, "build", lambda *a, **k: pytest.fail("read"))
    (tmp_path / "sources.yaml").write_text("sources: []\n")
    assert pipeline.build_powstaje(SimpleNamespace(sources_file=tmp_path / "sources.yaml", cache_dir=tmp_path), None, None, datetime.now(TZ)) == {}


def test_plots_stop_when_the_time_is_up(world, monkeypatch):
    monkeypatch.setattr(P, "READ_SECONDS", -1)
    data, _, _ = world([{}], "2026-06-01")
    assert data["items"] == []  # no plot, no street found: next build


DAY = datetime(2026, 12, 26).date()


def said(d, st, **kw):
    return {"d": d, "s": "RDN", "title": "", "o": True, "st": st, **kw}


def test_state_from_articles_and_the_owner():
    texts = {"a": said("2026-05-01", "budowa", plan="2026-09"), "b": said("2026-08-01", "budowa", plan="2027"), "c": said("2026-08-05", "")}
    assert P.state_of(None, texts, DAY) == {"s": "budowa", "d": "2026-08-01", "u": "b", "n": "RDN", "plan": "2027"}
    texts |= {"d": said("2026-10-01", "gotowe"), "e": said("2026-11-01", "gotowe")}
    assert P.state_of(None, texts, DAY)["u"] == "d"                         # the opening, not a later mention
    assert P.state_of(None, {"a": texts["a"]}, DAY).get("plan") is None     # a planned day gone by
    assert P.state_of({"s": "gotowe", "d": "2026-06-01"}, texts, DAY)["d"] == "2026-06-01" and P.state_of(None, {}, DAY) == {}
    assert P.state_of({"s": "budowa", "d": "2026-09-01", "plan": "2026-12-30"}, {}, DAY)["plan"] == "2026-12-30"
    assert P.state_of({"s": "budowa", "d": "2026-09-01", "plan": "2026-12-30"}, texts, DAY)["s"] == "gotowe"


@pytest.mark.parametrize("quote, state", [("Wczoraj otwarto nowy budynek.", "gotowe"), ("Budynek jest już otwarty dla wszystkich.", None), ("", None)])
def test_finished_only_with_the_articles_own_sentence(world, monkeypatch, quote, state):
    monkeypatch.setattr(fetch, "news_search", lambda *a: ([fetch.Text("https://rdn.pl/1", "2026-05-01", "Budex", "Budex, ulica Mroźna. Wczoraj otwarto nowy  budynek. Koniec.", "rdn", "RDN", "news")], True))
    ai = AI()
    ai.quote = quote
    data, _, _ = world([{}], "2026-06-01", ai)
    assert data["items"][0].get("st") == state and not data["items"][0].get("hide")
    later, _, _ = world([{}], "2027-01-01", ai)
    assert bool(later["items"][0].get("hide")) == (state == "gotowe")


def test_an_extension_nobody_writes_about_leaves_after_three_years(world):
    row = {"nazwa_zam_budowlanego": "ROZBUDOWA HALI", "nazwa_zamierzenia_bud": "rozbudowa istniejącego obiektu"}
    a, _, _ = world([row, {"numer_gunb": "Z", "numer_decyzji_urzedu": "5/2026", "numer_dzialki": "9"}], "2029-05-01")
    assert sorted((r["id"], bool(r.get("hide")), bool(r.get("cisza"))) for r in a["items"]) == [("blok-przy-mroznej", False, False), ("blok-przy-mroznej-2", True, True)]  # only the extension


def building(bid, lon, lat, size=.0002):
    ring = [(lat, lon), (lat, lon + size), (lat + size, lon + size), (lat + size, lon), (lat, lon)]
    return f'<ms:budynki gml:id="x"><gml:posList srsDimension="2">{" ".join(f"{a} {b}" for a, b in ring)} </gml:posList><ms:ID_BUDYNKU>{bid}</ms:ID_BUDYNKU></ms:budynki>'


def test_a_new_building_on_the_plot_is_only_pointed_at(world, monkeypatch, tmp_path):
    here, small, away = building("A", 20.0005, 50.0002), building("B", 20.0005, 50.0002, .00005), building("C", 20.01, 50.0002)
    assert P.buildings_on(here + small + away, [SQUARE]) == ["A"]
    answer = ["<wfs:FeatureCollection>" + away]
    monkeypatch.setattr(P.http, "client", lambda: type("C", (), {"get": lambda self, *a, **k: type("R", (), {"text": answer[0], "raise_for_status": lambda s: None})()})())
    monkeypatch.setattr(fetch, "news_search", lambda *a: ([], True))
    a, _, _ = world([{}], "2026-06-01")
    answer[0] += here
    b, _, _ = world([{}], "2026-06-03")  # not yet: every week
    c, _, _ = world([{}], "2026-06-09")
    assert ["ew" in x["items"][0] for x in (a, b, c)] == [False, False, True] and c["items"][0]["ew"] == "2026-06-09" and "st" not in c["items"][0]


def test_seed_what_is_finished():
    data = P.load(P.Path("/nowhere"), datetime(2026, 12, 26, tzinfo=TZ))
    by = {r["id"]: r for r in data["items"]}
    assert by["mcdonalds-przy-krakowskiej"]["hide"] and by["salon-ciezarowek-eurocomplex"]["hide"] and by["biurowiec-steinhof"]["st"] == "gotowe" and "hide" not in by["biurowiec-steinhof"]
    assert by["park-handlowy-przy-lwowskiej"]["plan"] == "2027" and by["lokal-rekreacyjno-sportowy-w-gemini-park"]["milestones"][-1]["d"] == "2026-12-30"


def test_a_silent_site_does_not_take_back_what_it_said(world, monkeypatch):
    said = [{"n": "Aura", "m": 125, "u": "https://aura.pl/"}, {"c": 9, "cd": "2026-06-14", "u": "https://dane.gov.pl/pl/dataset/7", "part": 1}, {"n": "Aura", "m": 126, "u": "https://aura.pl/"}, {"n": "Aura", "u": "https://aura.pl/"}]
    asked = []

    def look(recs, *a):
        asked.append(len(recs))
        return {r["id"]: dict(said[sum(map(bool, asked)) - 1]) for r in recs}
    monkeypatch.setattr(P.inwestor, "look", look)
    row = {"nazwa_zam_budowlanego": "BUDOWA BUDYNKU MIESZKALNEGO WIELORODZINNEGO"}
    got = [world([row], day)[0]["items"][0]["offer"]["m"] for day in ("2026-06-01", "2026-06-05", "2026-06-15", "2026-06-16", "2026-06-17", "2026-07-02")]
    assert got == [125, 125, 125, 125, 126, 126] and asked == [1, 0, 1, 0, 1, 1]


def test_every_icon_of_the_investors_box_is_in_the_font(tmp_path):
    P.write_pages(tmp_path, "https://x.pl", P.load(tmp_path / "cache", datetime(2026, 12, 26, tzinfo=TZ)))
    page, js = (tmp_path / "co-tu-powstaje/index.html").read_text(), (P.WEB / "powstaje.js").read_text()
    box = js[js.index("const HAS = {"):js.index("function detail(")]
    asked = set(re.findall(r'ic: "(\w+)"', box)) | set(re.findall(r'link\(o\.\w+, "(\w+)"', box)) | {"receipt_long", "open_in_new"}
    font = set(re.search(r"icon_names=([\w,]+)", page)[1].split(","))
    assert len(asked) == 24 and asked <= font
    assert set(re.findall(r"(\w+): \{ic:", box)) == set(P.HAS) == set(P.inwestor.HAS) | set(P.strony.HAS)
    assert "Rejestr nie mówi" not in js


def test_waiting_keeps_what_is_known_and_asks_every_build(world, monkeypatch):
    answers = [{"wait": 1}, {"m": 125, "u": "https://aura.pl/"}, {"wait": 1}, {"wait": 1}]
    patient = []

    def look(recs, *a):
        patient.extend(r["patient"] for r in recs)
        return {r["id"]: dict(answers[len(patient) - 1]) for r in recs}
    monkeypatch.setattr(P.inwestor, "look", look)
    row = {"nazwa_zam_budowlanego": "BUDOWA BUDYNKU MIESZKALNEGO WIELORODZINNEGO"}
    got = [world([row], day)[0]["items"][0].get("offer") for day in ("2026-06-01", "2026-06-02", "2026-06-03", "2026-06-17", "2026-06-25")]
    known = {"m": 125, "u": "https://aura.pl/"}
    assert got == [None, known, known, known, known] and patient == [True, True, True, False]


def test_a_building_has_a_route_to_its_coordinates(tmp_path):
    P.write_pages(tmp_path, "https://x.pl", data := P.load(tmp_path / "cache", datetime(2026, 12, 26, tzinfo=TZ)))
    js = (P.WEB / "powstaje.js").read_text()
    assert "maps/dir/?api=1&destination=${it.at[1]},${it.at[0]}" in js  # at: longitude first, Google wants latitude first
    assert all(20.8 < i["at"][0] < 21.2 and 49.9 < i["at"][1] < 50.1 for i in data["items"])
    page = (tmp_path / "co-tu-powstaje/index.html").read_text()
    assert "directions" in re.search(r"icon_names=([\w,]+)", page)[1].split(",")


def test_half_an_answer_adds_to_what_is_known(world, monkeypatch):
    site, portal = "https://aura.pl/", "https://dane.gov.pl/pl/dataset/7"
    says = [{"c": 90, "u": portal, "part": 2}, {"m": 125, "plan": "2028", "u": site}, {"c": 88, "u": portal, "part": 1}, {"m": 125, "u": site}]
    seen = []
    monkeypatch.setattr(P.inwestor, "look", lambda recs, *a: {r["id"]: dict(says[seen.append(1) or len(seen) - 1]) for r in recs} if recs else {})
    row = {"nazwa_zam_budowlanego": "BUDOWA BUDYNKU MIESZKALNEGO WIELORODZINNEGO"}
    got = [world([row], day)[0]["items"][0]["offer"] for day in ("2026-06-01", "2026-06-01", "2026-06-16", "2026-06-19")]
    assert got[0] == {"c": 90, "u": portal}  # asked again in the very next build
    assert [(g["m"], g["plan"], g["u"]) for g in got[1:]] == [(125, "2028", site)] * 3 and len(seen) == 4


def test_every_company_gets_its_site_and_what_it_says(world, monkeypatch, tmp_path):
    looked = []
    monkeypatch.setattr(P.strony, "find_site", lambda name, known, near: looked.append(name) or "https://budex.pl/")
    monkeypatch.setattr(P.strony, "facts", lambda r, home, ai, today: {"f": [["pokoje", "170"]], "plan": "2027", "u": home + "tarnow/"})
    shop = {"kategoria": "XVII", "nazwa_zam_budowlanego": "BUDOWA HOTELU"}

    class Ai(AI):
        def ask_info(self, prompt, schema):
            a = super().ask_info(prompt, schema)
            for x in a["items"]:
                x.update(rodzaj="u" if schema is P.NAMES_SCHEMA else "postep", stan="brak")
            return a
    it = world([shop], "2026-06-01", Ai())[0]["items"][0]
    assert it["site"] == "https://budex.pl/" and it["offer"]["f"] == [["pokoje", "170"]] and it["offer"]["pt"] == "2027" and "st" not in it
    assert "Pokoje: 170" in P.place_text(it) and "brak informacji o budowie" in P.place_text(it) and "Strona inwestora" in P.place_text(it)
    world([shop], "2026-06-20", Ai())
    assert len(looked) == 1


def test_a_building_site_on_the_map_speaks_when_nobody_else_does(world, monkeypatch):
    middle = [sum(p[k] for p in SQUARE[:4]) / 4 for k in (0, 1)]
    drawn = [{"at": middle, "d": "2026-05-10", "u": "https://www.openstreetmap.org/way/1", "web": []}]
    monkeypatch.setattr(P.strony, "building_sites", lambda: drawn)
    monkeypatch.setattr(fetch, "news_search", lambda *a: ([], True))
    it = world([{}], "2026-06-01")[0]["items"][0]
    assert (it["st"], it["sn"], it["sd"]) == ("budowa", "OpenStreetMap", "2026-05-10")
    drawn[0]["d"] = "2010-01-01"  # drawn before the permit: another building's
    assert "st" not in world([{}], "2026-06-10")[0]["items"][0]


def test_what_a_place_is_searched_by():
    r = {"inw": "DINO POLSKA S.A.", "ul": "Kąpielowa"}
    assert P.search_words(r, []) == ["DINO Kąpielowa"] and P.search_words(r, ["Dino Kąpielowa"]) == ["Dino Kąpielowa"]
    assert P.search_words({"inw": "firma prywatna", "ul": "Franciszkańska"}, []) == ["budowa Franciszkańska"]
    assert P.search_words({"inw": "firma prywatna", "ul": ""}, []) == []
    assert P.any_ending("Dino Kąpielowa") == "Dino Kąpielow" and P.any_ending("Młyn Szancera") == "Młyn Szancer"


def test_the_words_stand_together_in_the_article():
    assert P.speaks_of("Dino Kąpielowa", "Pierwszy market Dino powstaje na rogu ulic Krakowskiej i Kąpielowej")
    assert not P.speaks_of("Dino Kąpielowa", "Dinozaury. " + "Tekst o czym innym. " * 60 + "Ulica Kąpielowa.")
    assert not P.speaks_of("AWD Katarzyny", "Jarmark św. Katarzyny. Naprawdę warto.")
    assert not P.speaks_of("budowa Środkowa", "Budowa obwodnicy: brak środków, trzeci, środkowy zjazd.")
    assert P.speaks_of("budowa Środkowa", "Rusza budowa ośmiu domów przy ul. Środkowej.") and P.speaks_of("budowa Krzyska", "W budowie jest blok przy Krzyskiej 13")
    assert P.speaks_of("Budowa Kołłątaja", "budowy przy ul. Kołłątaja") and P.speaks_of("Zakład Anatomii", "budynek zakładu anatomii")


def test_an_article_about_another_building_on_the_same_street_is_not_the_places():
    block = {"co": "blok komunalny", "ulica": "Krzyskiej", "numer": "13", "miejscowosc": "Tarnów", "zdan": 9, "ta": True}
    clinic = {**block, "co": "poradnia", "numer": "17 A"}
    yes = lambda *built, ul="Krzyska 17A", body="x" * 2000: P.same_building({"o_tym": True, "budowy": list(built)}, ul, body)  # noqa: E731
    assert not yes(block)  # the AI says it is ours, its own list gives another number
    assert yes(clinic) and yes(block, clinic) and yes({**clinic, "numer": ""}) and yes(block, ul="Krzyska")
    assert not yes({**clinic, "ta": False})
    assert not yes({**clinic, "zdan": 1}) and yes({**clinic, "zdan": 1}, body="Krótka wiadomość.")
    assert yes({**clinic, "ulica": "Lwowska", "numer": "4"})  # a corner: another street's number says nothing
    assert P.same_building({"o_tym": True}, "", "") and not P.same_building({"o_tym": False, "budowy": [clinic]}, "Krzyska 17A", "")


def test_an_article_kept_by_a_wider_search_goes_without_a_question(world, monkeypatch):
    world([{}], "2026-06-01")
    monkeypatch.setattr(P, "KRONIKA_VERSION", P.KRONIKA_VERSION + 1)
    monkeypatch.setattr(fetch, "news_search", lambda *a: ([fetch.Text("https://rdn.pl/1", "2026-05-01", "Budex buduje", "Budex wstrzymał prace w mroźne dni", "rdn", "RDN", "news")], True))
    data, ai, _ = world([{}], "2026-06-02")
    assert not data["items"][0]["timeline"] and ai.kronika == 0
    assert P.search_words({"inw": "JAKA OKOŃSKI SPÓŁKA KOMANDYTOWA", "ul": ""}, []) == []


def test_the_newspaper_read_by_the_proxy_comes_later_and_holds_nobody_up(world, monkeypatch):
    slow = {"id": "nm", "name": "Nasze Miasto", "type": "search_page", "url": "https://nm.pl/", "search": "https://nm.pl/szukaj/?q={q}"}
    monkeypatch.setitem(globals(), "NEWS", [*NEWS, slow])
    there, asked = [], []

    def search(site, words, since):
        if site.get("type") != "search_page":
            return [], True
        asked.append(site["max_articles"])
        return ([fetch.Text("https://nm.pl/ar/1", "2026-05-20", "Budex powstaje", "Budex Mroźna. Wczoraj otwarto nowy budynek.", "nm", "Nasze Miasto", "news")], True) if there else ([], False)
    monkeypatch.setattr(fetch, "news_search", search)
    assert world([{}], "2026-06-01")[0]["items"][0]["timeline"] == []
    there.append(1)
    assert [t["s"] for t in world([{}], "2026-06-02")[0]["items"][0]["timeline"]] == ["Nasze Miasto"]
    world([{}], "2026-06-03")
    assert len(asked) == 2  # not again for SLOW_DAYS
    world([{}], "2026-06-17")
    assert len(asked) == 3


def test_a_slow_newspapers_articles_wait_for_an_ai_that_gave_no_answer(world, monkeypatch):
    slow = {"id": "nm", "name": "Nasze Miasto", "type": "search_page", "url": "https://nm.pl/", "search": "https://nm.pl/szukaj/?q={q}"}
    monkeypatch.setitem(globals(), "NEWS", [slow])
    found = [fetch.Text(f"https://nm.pl/ar/{n}", f"2026-05-{n:02}", "Budex powstaje", "Budex Mroźna.", "nm", "Nasze Miasto", "news") for n in range(10, 17)]
    monkeypatch.setattr(fetch, "news_search", lambda *a: (found, True))

    class Busy(AI):
        def ask_info(self, prompt, schema):
            return None if schema is P.KRONIKA_SCHEMA and self.kronika else super().ask_info(prompt, schema)
    assert len(world([{}], "2026-06-01", Busy())[0]["items"][0]["timeline"]) == 5  # the second five got no answer
    data, ai, _ = world([{}], "2026-06-02")
    assert len(data["items"][0]["timeline"]) == 7 and ai.kronika == 1


def test_a_newspaper_added_later_is_searched_for_the_whole_past_once(world, monkeypatch):
    world([{}], "2026-06-01")
    monkeypatch.setitem(globals(), "NEWS", [*NEWS, {"id": "new", "name": "Kurier", "type": "wordpress", "url": "https://k.pl"}])
    _, ai, asked = world([{}], "2026-06-02")  # not the place's turn yet: the new newspaper makes it one
    assert [since for _, since in asked[-2:]] == ["2026-05-27", asked[0][1]] and asked[0][1] < "2026-01-01" and ai.kronika == 0
    world([{}], "2026-06-03")
    assert len(asked) == 3
    world([{}], "2026-06-05")
    assert [since for _, since in asked[3:]] == ["2026-05-28", "2026-05-28"]


def test_a_newspaper_searched_here_always_gives_the_whole_past(world, monkeypatch):
    monkeypatch.setitem(globals(), "NEWS", [{"id": "own", "name": "Portal", "type": "archive"}])
    monkeypatch.setattr(fetch, "update_archives", lambda sites: None)
    world([{}], "2026-06-01")
    _, _, asked = world([{}], "2026-06-04")
    assert len(asked) == 2 and asked[0][1] == asked[1][1] < "2026-01-01"


def test_what_is_left_counts_the_places_not_read(world):
    assert world([{}], "2026-06-01")[0]["left"] == 0


def test_the_page_has_a_text_search(tmp_path):
    P.write_pages(tmp_path, "https://x.pl", P.load(tmp_path / "cache", datetime(2026, 12, 26, tzinfo=TZ)))
    page = (tmp_path / "co-tu-powstaje/index.html").read_text()
    assert 'id="cpQ" type="search"' in page and "search" in re.search(r"icon_names=([\w,]+)", page)[1].split(",")


def test_a_site_lookup_that_failed_is_asked_again_in_the_next_build(world, monkeypatch):
    asked, says = [], [P.strony.Unsure("no answer"), "", "https://budex.pl/"]

    def find(name, known, near):
        asked.append(name)
        if isinstance(x := says[len(asked) - 1], Exception):
            raise x
        return x
    monkeypatch.setattr(P.strony, "find_site", find)
    world([{}], "2026-06-01")
    world([{}], "2026-06-01")
    assert len(asked) == 2  # failed: at once again; this time there is none
    world([{}], "2026-06-02")
    assert len(asked) == 2  # left alone for SITE_RETRY days
    assert world([{}], "2026-06-08")[0]["items"][0]["site"] == "https://budex.pl/"


def test_the_state_is_on_the_timeline_and_the_source_at_the_bottom():
    js = (P.WEB / "powstaje.js").read_text(encoding="utf-8")
    page = js[js.index("function detail("):js.index("const mark =")]
    assert "milestones: stages(it)" in page and "Budowa trwa" not in js
    assert page.index("${W.os(rec)}") < page.index("${tender(") < page.index("${W.kronika(rec)}") < page.index("${sources(it)}")


def test_slips_of_the_register(world):
    rows = [{"ulica": "7"}, {"numer_gunb": "B/2", "numer_decyzji_urzedu": "2/2026", "numer_dzialki": "50", "kubatura": "204361", "nazwa_zam_budowlanego": "BUDOWA BUDYNKU USŁUGOWEGO"},
            {"numer_gunb": "B/3", "numer_decyzji_urzedu": "3/2026", "numer_dzialki": "60", "kubatura": "197573", "nazwa_zam_budowlanego": "Budowa zespołu pięciu budynków handlowych"}]
    got = P.read_register(register(*rows))
    assert {p["id"]: p["ul"] for p in got}["A/1"] == ""  # a number alone is no street
    assert sorted(i["m3"] for i in world(rows, "2026-06-01")[0]["items"])[::2] == [0, 197573]
    assert P.street("7") == P.street("") == "" and P.street("Romanowicza 7") == "Romanowicza 7"
    assert P.NO_STREET.search("Przychodnia zdrowia przy ulicy 7") and not P.NO_STREET.search("Blok, ul. 3 Maja") and not P.NO_STREET.search("Pawilon, ul. Mroźna 7")


def test_finished_places_wait_behind_a_button_and_a_search_finds_them():
    js = (P.WEB / "powstaje.js").read_text(encoding="utf-8")
    assert 'done = false;' in js and '(done || q.length > 0 || i.st !== "gotowe")' in js  # one rule for the list, the counts and the map
    assert js.count("filter(hit)") == 1 and js.count("hit(i)") == 2 and "data-done aria-expanded" in js


def test_every_waiting_search_is_asked_for_whatever_else_the_build_gets_to(world, monkeypatch):
    slow = {"id": "nm", "name": "Nasze Miasto", "type": "search_page", "search": "https://nm.pl/szukaj/?q={q}", "proxy": "render"}
    monkeypatch.setitem(globals(), "NEWS", [slow])
    monkeypatch.setattr(P, "KRONIKA_PER_BUILD", 0)
    for name in ("_proxy_urls", "_render_urls", "_copy_only_urls"):
        monkeypatch.setattr(P.http, name, set())
    for name in ("_hours_urls", "_follow_urls"):
        monkeypatch.setattr(P.http, name, {})
    read = []
    monkeypatch.setattr(fetch, "news_search", lambda site, words, since: (read.append(words), ([], False))[1])
    world([{}], "2026-06-01")
    assert len(read) == 1  # past the build's share, read all the same once it waits
    (url,) = P.http._proxy_urls
    assert url.startswith("https://nm.pl/szukaj/?q=Budex") and P.http._follow_urls[url] == ("/ar/", 10)

    class Spent(AI):
        def info_budget_left(self):
            return False
    P.http._proxy_urls.clear()
    world([{}], "2026-06-02", Spent())
    assert P.http._proxy_urls == {url}  # the AI's allowance spent: asked for even so


def test_an_unchanged_site_costs_the_ai_nothing_and_survives_the_build(world, monkeypatch, tmp_path):
    page = ["Hotel w Tarnowie przy ulicy Mroźnej będzie miał 170 pokoi dla gości."]
    monkeypatch.setattr(P.strony, "find_site", lambda *a: "https://budex.pl/")
    monkeypatch.setattr(P.strony, "pages_about", lambda home, rec: [("https://budex.pl/tarnow/", page[0])])
    read = []

    class Ai(AI):
        def ask_info(self, prompt, schema):
            if schema is P.strony.SCHEMA:
                read.append(prompt)
                return {"o_tym": True, "strona": 0, "liczby": [{"co": "pokoje", "ile": 170, "cytat": page[0]}]}
            a = super().ask_info(prompt, schema)
            for x in a["items"]:
                x.update(rodzaj="u" if schema is P.NAMES_SCHEMA else "postep", stan="brak")
            return a
    shop = {"kategoria": "XVII", "nazwa_zam_budowlanego": "BUDOWA HOTELU"}
    for day, asked in (("2026-06-01", 1), ("2026-06-20", 1), ("2026-07-10", 1)):
        it = world([shop], day, Ai())[0]["items"][0]
        assert it["offer"]["f"] == [["pokoje", "170"]] and len(read) == asked
    page[0] += " Otwarcie hotelu opóźni się."
    world([shop], "2026-07-30", Ai())
    assert len(read) == 2


def test_estates_of_houses_only(world):
    house = lambda n, words, inw, **kw: {"numer_gunb": f"H/{n}", "numer_decyzji_urzedu": f"{n}/2026", "numer_dzialki": str(n), "kategoria": "I", "kubatura": "1", "nazwa_inwestor": inw,  # noqa: E731
                                          "nazwa_zam_budowlanego": f"BUDOWA {words} JEDNORODZINNYCH", **kw}
    rows = [house(1, "CZTERECH BUDYNKÓW MIESZKALNYCH", "DOMY SP. Z O.O."), house(2, "TRZECH BUDYNKÓW MIESZKALNYCH", "DOMY SP. Z O.O."), house(3, "PIĘCIU BUDYNKÓW MIESZKALNYCH", "JAN NOWAK"),
            house(4, "SZEŚCIU BUDYNKÓW MIESZKALNYCH", "JAN NOWAK"), house(5, "OŚMIU BUDYNKÓW MIESZKALNYCH", ""), house(6, "KOMPLEKSU BUDYNKÓW", "DOMY SP. Z O.O."), house(7, "KOMPLEKSU BUDYNKÓW", ""),
            house(8, "OŚMIU BUDYNKÓW MIESZKALNYCH", "", nazwa_zamierzenia_bud="rozbiórka istniejącego obiektu")]
    kept = {p["id"]: p["inw"] for p in P.read_register(register(*rows))}
    assert kept == {"H/1": "DOMY SP. Z O.O.", "H/4": "firma prywatna", "H/5": "nie podano w rejestrze", "H/6": "DOMY SP. Z O.O."}
    assert P.investor(kept["H/5"]) == kept["H/5"]

    data, ai, _ = world([rows[4]], "2026-06-01")
    it = data["items"][0]
    assert it["t"] == "m" and it["m3"] == 0 and it["inw"] == "nie podano w rejestrze" and it["dom"] == 1
    assert it["title"] == "8 domów, ul. Mroźna 5" and it["id"] == "8-domow-ul-mrozna-5" and ai.names == 0  # named without the AI


@pytest.mark.parametrize("of, ul, inw, name", [
    ("BUDOWA TRZYDZIESTU BUDYNKÓW MIESZKALNYCH", "Tarnowskich", "DOMY PREMIUM SP. Z O.O.", "30 domów, ul. Tarnowskich"), ("BUDOWA 24 DOMÓW", "", "NOVUM DOM SP. Z O.O.", "24 domy, Novum Dom"),
    ("BUDOWA DWUNASTU BUDYNKÓW MIESZKALNYCH", "", "QUATTRO DEVELOPMENT II SP. Z O.O.", "12 domów, Quattro Development II"), ("BUDOWA SZEŚCIU BUDYNKÓW MIESZKALNYCH", "", "JAN NOWAK", "6 domów"),
    ("PROJEKT ZAMIENNY - BUDOWA CZTERECH BUDYNKÓW MIESZKALNYCH", "Klimeckiego", "", "Domy, ul. Klimeckiego"), ("BUDOWA KOMPLEKSU BUDYNKÓW", "", "T&G DEWELOPER SP. Z O.O.", "Domy, T&G Deweloper")])
def test_houses_are_named_by_code(of, ul, inw, name):
    assert P.houses_name({"of": of, "ul": ul, "inw": inw}) == name


def test_the_houses_icon_is_in_the_font(tmp_path):
    P.write_pages(tmp_path, "https://x.pl", P.load(tmp_path / "cache", datetime(2026, 12, 26, tzinfo=TZ)))
    assert "holiday_village" in re.search(r"icon_names=([\w,]+)", (tmp_path / "co-tu-powstaje/index.html").read_text())[1].split(",")


def test_a_finish_nobody_dated_has_no_date(world, monkeypatch, tmp_path):
    silent = type("Quiet", (AI,), {"ask_info": lambda self, prompt, schema: (a := AI.ask_info(self, prompt, schema)) and {"items": [{**x, **({} if schema is P.NAMES_SCHEMA else {"stan": "brak"})} for x in a["items"]]}})
    end = lambda it: [m for m in it["milestones"] if m["t"] == "koniec"]  # noqa: E731
    monkeypatch.setattr(P.inwestor, "look", lambda turn, *a: {r["id"]: {"g": 1, "u": "https://budex.pl/"} for r in turn})
    it = world([{"nazwa_zam_budowlanego": "BUDOWA BUDYNKU MIESZKALNEGO"}], "2026-06-01", silent())[0]["items"][0]
    assert it["st"] == "gotowe" and it["nd"] and end(it) == [{"d": "", "t": "koniec", "n": "gotowe", "was": 1}]
    assert world([{"nazwa_zam_budowlanego": "BUDOWA BUDYNKU MIESZKALNEGO"}], "2027-01-10", silent())[0]["items"][0]["hide"]  # still leaves the map half a year after it was noticed


def test_the_owners_finished_has_a_date_only_with_a_source(tmp_path):
    by = {r["id"]: r for r in P.load(tmp_path / "cache", datetime(2026, 12, 28, tzinfo=TZ))["items"]}
    assert by["biurowiec-steinhof"]["nd"] and by["biurowiec-steinhof"]["milestones"][-1]["d"] == ""
    assert "nd" not in by["salon-ciezarowek-eurocomplex"] and by["salon-ciezarowek-eurocomplex"]["milestones"][-1]["d"] == "2026-05-27"
