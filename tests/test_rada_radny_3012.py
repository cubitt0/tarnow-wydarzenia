"""A councillor's page beside the votes: letters to the city, speeches, the district and the committees. Every name is made up."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from tarnow_events import rada, wybory
from tarnow_events.rada import kontakt, mowy, okregi, pytania, site

NAMES = ["Anna Nowak", "Jan Kowal", "Maria Wilk-Sowa"]
LONG = "Panie Prezydencie, chcę zapytać o remont ulicy Długiej, bo mieszkańcy czekają na niego od pięciu lat. " * 4


def minutes(*said):
    return "Protokół Nr II/2024 zwyczajnej sesji Rady Miejskiej w Tarnowie z 5 czerwca 2024 r.\n" + "\n".join(said)


# ── speeches ─────────────────────────────────────────────────────────────────────────────────────
def test_a_speech_ends_where_anybody_else_begins():
    raw = minutes("Ad. 7) Zmiana uchwały budżetowej Gminy Miasta Tarnowa na rok 2024 – podjęcie uchwały.", "Radny Jan Kowal: " + LONG, "Prezes Spółki Miejskiej Adam Mróz: " + "Odpowiadam na to pytanie bardzo dokładnie. " * 12,
                  "Radna Maria Wilk-Sowa: Dziękuję bardzo.", "Radna Anna Nowak: " + LONG, "Głosów w dyskusji więcej nie było.", "Uchwała Nr II/5/2024 została podjęta.")
    p, = mowy.parse(raw, NAMES)
    assert (p["ad"], p["nr"]) == (7, ["II/5/2024"]) and list(p["kto"]) == ["Jan Kowal", "Anna Nowak"]  # a thank you is no speech
    assert p["kto"]["Jan Kowal"] == [" ".join(LONG.split())] and "Odpowiadam" not in json.dumps(p, ensure_ascii=False) and "Głosów" not in p["kto"]["Anna Nowak"][0]


def test_who_presides_and_who_left_the_council():
    raw = minutes("Ad. 2) Rozpatrzenie wniosków w sprawie zmiany porządku obrad.", "Przewodnicząca Rady Miejskiej Anna Nowak: " + LONG, "Zastępca Prezydenta Miasta Tarnowa Jan Kowal: " + LONG, "Radna Maria Wilk-\nSowa: " + LONG)
    p, = mowy.parse(raw, NAMES)
    assert p["t"] == "Zmiany w porządku obrad" and p["prow"] == ["Anna Nowak"]
    assert list(p["kto"]) == ["Anna Nowak", "Maria Wilk-Sowa"]  # a deputy of the president is no councillor any more


def test_words_broken_at_the_end_of_a_line():
    assert mowy._lines("na 100-\nlecie Mościc, ulica Bora-\nKomorowskiego i kana-\nlizacja") == "na 100-lecie Mościc, ulica Bora-Komorowskiego i kanalizacja"


@pytest.mark.parametrize("said, bad", [("Pyta, kiedy zacznie się remont ulicy Długiej.", None), ("Pyta o 45 mln zł na remont.", "not said"), ("Jan Kowal pyta o remont.", "starts with"), ("Radny pyta o remont.", "starts with")])
def test_a_sentence_says_only_what_was_said(said, bad):
    got = mowy.good(said, "Jan Kowal", LONG)
    assert got is None if bad is None else bad in got


# ── letters ──────────────────────────────────────────────────────────────────────────────────────
ANS = {"tytul": "Dziury w ogrodzeniu szkoły", "temat": "szkoly", "pytanie": "Kiedy zostanie naprawione ogrodzenie?", "odpowiedz": "Uszkodzonych jest 46 przęseł. Naprawa ruszy w 2027 roku.", "wynik": "p",
       "miejsca": [{"nazwa": "Szkoła przy ul. Warzywnej 3", "adres": "Warzywna 3"}, {"nazwa": "Szkoła przy ul. Krótkiej", "adres": "Krótka 8"}]}
TEXT = "Wnoszę o naprawę ogrodzenia szkoły przy ulicy Warzywnej 3. Uszkodzonych jest 46 przęseł, naprawa w 2027 r."


def test_a_summary_of_a_letter_says_only_what_the_letters_say():
    got, bad = pytania.checked(ANS, TEXT, True)
    assert got["w"] == "p" and [m[1] for m in got["m"]] == ["Warzywna 3"] and "Krótkiej" in bad[0]
    assert pytania.checked({**ANS, "odpowiedz": "Uszkodzonych jest 99 przęseł."}, TEXT, True)[0] is None
    assert pytania.checked({**ANS, "pytanie": "Prosi o naprawę."}, TEXT, True)[0] is None
    waits, _ = pytania.checked(ANS, TEXT, False)
    assert (waits["a"], waits["w"]) == ("", "")  # no answer yet: none is made up


def test_places_on_the_map():
    streets = pytania._streets()
    assert pytania.point("Warzywna 3", "szkoła") == list(streets[pytania.street("Warzywna")]["3"]) == pytania.point("ul. Warzywna 3, Tarnów", "")
    assert pytania.street("Hodowlanej") == pytania.street("ul. Hodowlana") and pytania.street("Nieistniejąca") is None
    both = pytania.point("Klikowskiej i Szujskiego", "")
    assert both and all(min(pytania._metres(both, p) for p in streets[pytania.street(s)].values()) < pytania.CROSS for s in ("Klikowska", "Szujskiego"))
    at = pytania.point("Lwowska i Słoneczna", "")  # the roundabout, far from the nearest houses of both
    assert at and pytania._metres(at, [21.01304, 50.01421]) < 30
    assert pytania.point("Warzywna i Orkana", "") is None  # they do not meet
    assert pytania.point("Krakowska", "") is None  # kilometres long: no one place
    town = SimpleNamespace(query=lambda q: pytania.CITY, named=lambda q: [])
    assert pytania.point("Kładka nad potokiem", "", town) is None  # the geocoder knows only the city


def knows(**places):
    """A geocoder: {what is asked: [(name, kind, lat, lon)]}."""
    return SimpleNamespace(query=lambda q: pytania.CITY, named=lambda q: None if q == "Osiedle Nieczynne" else [{"n": n, "k": k, "at": [a, b]} for n, k, a, b in places.get(q.replace(" ", "_"), [])])


def test_an_estate_is_not_the_street_of_the_same_name():
    """Osiedle Nauczycielskie by the hospital stood on Nauczycielska street in Mościce, 8 km away (30.12.2026)."""
    there, street = [21.04155, 50.00897], [20.92826, 50.00029]
    geo = knows(Osiedle_Nauczycielskie=[("Osiedle Nauczycielskie", "place", 50.00897, 21.04155), ("Osiedle Nauczycielskie", "highway", 50.0083, 21.0412)], Krzyż=[("Krzyż", "place", 50.045, 20.998)],
                Osiedle_Koszyckie=[("Nauczycielska", "highway", 50.0, 20.93), ("Osiedle Koszyckie", "amenity", 49.9948, 20.9478)], Osiedle_Zielone=[("Osiedle Zielone", "place", 50.0214, 21.0142)], Koszyckie=[("Koszyckie", "place", 49.9655, 20.9573)])
    assert pytania.street("os. Nauczycielskie") is None and pytania.street("Nauczycielska") and pytania.street("os. Zielone") == "Osiedle Zielone"
    for where in ("Osiedle Nauczycielskie", "Nauczycielska", "os. Nauczycielskie"):
        assert pytania.point(where, "Osiedle Nauczycielskie", geo) == there
    assert pytania.settled(street, "Osiedle Nauczycielskie", geo) == there == pytania.settled(street, "Ławki na osiedlu Nauczycielskim", geo)
    assert pytania.area("osiedle Krzyż", geo) == [20.998, 50.045] and pytania.area("Osiedle Koszyckie", geo) == [20.9478, 49.9948]  # a district; the stop of that name
    assert pytania.settled(street, "Osiedle Zmyślone", geo) is None  # nobody knows it: no mark
    assert pytania.settled(street, "Osiedle Nieczynne", geo) == street  # no answer now: asked again by the next build
    assert pytania.area("osiedlu Zielonym", geo) == [21.0142, 50.0214] == pytania.area("osiedla Zielonego", geo)
    house = pytania.point("Osiedle Zielone 3", "Blok", geo)
    assert house and pytania.settled(house, "Osiedle Zielone 3", geo) == house


def test_a_park_is_the_one_of_that_name():
    geo = knows(**{"Park_im._Eugeniusza_Kwiatkowskiego": [("Skwer Romualda Wowkonowicza", "leisure", 50.0145, 20.9237), ("Park Eugeniusza Kwiatkowskiego", "leisure", 50.0115, 20.9181)]})
    assert pytania.point("Eugeniusza Kwiatkowskiego", "Park im. Eugeniusza Kwiatkowskiego w Mościcach", geo) == [20.9181, 50.0115]
    assert not pytania._AREA.match("Plac zabaw przy ul. Topolowej") and not pytania._AREA.match("Parking przy Mickiewicza")


def test_places_kept_before_are_looked_at_again():
    store = SimpleNamespace(d={"pisma": {"a": {"ai": {"m": [[20.92826, 50.00029, "Osiedle Nauczycielskie"], [20.98836, 50.01248, "Rynek"]]}}, "b": {"ai": None}}})
    kontakt.settle(store, knows(Osiedle_Nauczycielskie=[("Osiedle Nauczycielskie", "place", 50.00897, 21.04155)]))
    assert store.d["pisma"]["a"]["ai"]["m"] == [[21.04155, 50.00897, "Osiedle Nauczycielskie"], [20.98836, 50.01248, "Rynek"]]


@pytest.mark.parametrize("title, n, kind, plain", [("068. Interpelacja ws. budowy boiska", "68", "Interpelacja", "W sprawie budowy boiska"), ("12. Wniosek o zakup ławek", "12", "Wniosek", "O zakup ławek"),
                                                  ("9. Zapytanie dot. parkingu", "9", "Zapytanie", "W sprawie parkingu"), ("Poparcie apelu", "", "Pismo", "Poparcie apelu")])
def test_the_city_s_own_titles(title, n, kind, plain):
    got, t = pytania.number(title)
    assert (got, pytania.kind(t), pytania.plain(t)) == (n, kind, plain)


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A term with a session, a joint letter with an answer and one that waits."""
    s = rada.Store(tmp_path / "rada")
    prof = {"okr": 4, "kom": [["Komisja Oświaty", "przewodnicząca"], ["Komisja Strategii", ""]]}
    s.d["terms"]["2024-2029"] = {"people": {n: {"foto": "", "prof": prof} for n in NAMES}, "order": NAMES, "S": [{"rom": "II", "s": "2-5-czerwca-2024", "d": "2024-06-05", "bip": "https://bip.example/m"}]}
    s.d["articles"]["m"] = {"t": "Protokół", "link": "https://bip.example/m", "pub": "2024-06-20", "files": [["m", "Protokół", "pdf", 9]]}
    lists = {"1": [("q1", "2024-07-10"), ("q2", "2024-07-01")], "2": [("q3", "2024-07-10")]}
    arts = {"q1": ("7. Interpelacja ws. ogrodzenia", [[71, "pismo", "pdf", 1], [72, "7. odpowiedź", "pdf", 1]]), "q3": ("7. Interpelacja ws. ogrodzenia", [[73, "pismo", "pdf", 1]]), "q2": ("8. Wniosek o ławki", [[81, "pismo", "pdf", 1]])}
    texts = {"m": minutes("Ad. 7) Zmiana uchwały budżetowej Gminy Miasta Tarnowa na rok 2024 – podjęcie uchwały.", "Radny Jan Kowal: " + LONG, "Uchwała Nr II/5/2024 została podjęta."), 71: TEXT * 3, 72: TEXT * 3, 73: TEXT * 3, 81: "Wnoszę o ustawienie ławek w parku. " * 9}
    s.world = SimpleNamespace(lists=lists, arts=arts, texts=texts, asked=[])
    monkeypatch.setattr(rada.bip, "_nodes", lambda menu: [{"id": pytania.FOLDER, "name": "x", "children": [{"id": "1", "name": "Anna Nowak"}, {"id": "2", "name": "Jan Kowal - wygaśnięcie mandatu"}]}])
    monkeypatch.setattr(rada.bip, "articles", lambda menu, **_: [{"id": i, "link": i, "t": arts[i][0], "d": d} for i, d in lists[menu]])
    monkeypatch.setattr(rada.bip, "article", lambda i: {"t": arts[i][0], "link": i, "pub": "2024-07-01", "files": [list(f) for f in arts[i][1]], "html": ""})
    monkeypatch.setattr(s, "text", lambda n, ext: texts[n])
    monkeypatch.setattr(okregi, "read", lambda *a: None)
    return s


TYPED = lambda *a, **k: False  # noqa: E731 - no photographed page in any file


class Ai:
    def __init__(self, world):
        self.world = world

    def info_budget_left(self):
        return True

    def ask_info(self, prompt, schema, pictures=None, unless=None):
        self.world.asked.append(prompt)
        if "osoby" in schema["properties"]:
            return {"osoby": [{"nr": 1, "zdanie": "Pyta o remont ulicy Długiej."}]}
        return ANS if "46 przęseł" in prompt else {**ANS, "tytul": "Ławki w parku", "pytanie": "Czy w parku staną ławki?", "odpowiedz": "Ławki staną w parku.", "miejsca": []}


def data():
    return {"terms": [{"n": "2024-2029", "R": [{"n": n, "s": rada.slug(n), "k": 0, "foto": ""} for n in NAMES], "K": [{"n": "Zielona Lista"}], "V": [{"nr": "II/5/2024"}]}]}


@pytest.mark.parametrize("at_once", [1, 3])
def test_letters_and_speeches_from_the_bulletin_to_the_page(store, monkeypatch, at_once):
    monkeypatch.setattr(Ai, "at_once", at_once, raising=False)
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    assert not store.failed and {k: q["kto"] for k, q in store.d["pytania"]["2024-2029"].items()} == {"7 interpelacja-ws-ogrodzenia": ["Anna Nowak", "Jan Kowal"], "8 wniosek-o-lawki": ["Anna Nowak"]}
    ai = Ai(store.world)
    assert kontakt.summaries(store, ai, ["2024-2029"], TYPED) == 0 and len(store.world.asked) == 3
    assert kontakt.summaries(store, ai, ["2024-2029"], TYPED) == 0 and len(store.world.asked) == 3  # nothing is asked twice
    d = data()
    kontakt.public(store, d)
    r = d["terms"][0]["R"]
    assert [(x.get("np"), x.get("nm"), x["okr"]) for x in r] == [(2, 0, 4), (1, 1, 4), (None, None, 4)] and r[0]["kom"][0] == ["Komisja Oświaty", "przewodnicząca"]
    anna, jan = (json.loads((store.dir / f"kontakt/{s}.json").read_text())["2024-2029"] for s in ("anna-nowak", "jan-kowal"))
    assert anna["p"][1]["t"] == "Dziury w ogrodzeniu szkoły" and anna["p"][1]["r"] == ["jan-kowal"] and anna["p"][1]["m"][0][2] == "Szkoła przy ul. Warzywnej 3"
    assert (anna["p"][0]["w"], anna["p"][0]["fa"]) == ("", []) and jan["m"][0]["x"] == [{"ad": 7, "t": jan["m"][0]["x"][0]["t"], "v": 0, "o": "Pyta o remont ulicy Długiej."}]
    assert json.loads((store.dir / "mowy/2-5-czerwca-2024.json").read_text())["jan-kowal"]["7"][0].startswith("Panie Prezydencie")
    text = site.beside(store.dir.parent, d)("anna-nowak")
    assert "Okręg wyborczy nr 4" in text and "Kiedy zostanie naprawione ogrodzenie?" in text


def test_a_letter_whose_page_was_not_read_waits(store):
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    ai = Ai(store.world)
    assert kontakt.summaries(store, ai, ["2024-2029"], lambda store, ai, f, mixed: None) == 2 and not store.d["pisma"] and len(store.world.asked) == 1


def test_a_handwritten_letter_is_read_last(store, monkeypatch):
    """A page our own model cannot read goes to a bigger one, which may take an hour: the other letters do not wait for it."""
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    ai, order = Ai(store.world), []
    monkeypatch.setattr(kontakt, "WAVE", 1)
    monkeypatch.setattr(rada.bip, "download", lambda n: n)
    monkeypatch.setattr(rada.uchwaly, "pages_of", lambda n: [("", b"1")] if n == 81 else [("Pismo", None)])

    def ask(prompt, schema, pictures=None, unless=None):
        if pictures:
            order.append("own model")
            if unless({"akapity": "reka"}):
                order.append("the bigger one")
            return {"tekst": "46 przęseł ogrodzenia do naprawy. " * 9, "akapity": "reka"}
        order.append("letter")
        return Ai.ask_info(ai, prompt, schema)
    ai.ask_info = ask
    (store.dir / "protokoly").mkdir(exist_ok=True)
    assert kontakt.summaries(store, ai, ["2024-2029"], rada.scan) == 0 and len(store.d["pisma"]) == 2 and not store.failed
    assert order == ["own model", "letter", "letter", "own model", "the bigger one", "letter"]  # a letter, a point of a session, then the handwritten one


def test_a_page_our_own_model_gives_no_answer_for_is_read_last_too(store, monkeypatch):
    """Three pages it could not read went to the slow ones at once, and the rest waited two hours (31.12.2026)."""
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    ai, order = Ai(store.world), []
    monkeypatch.setattr(kontakt, "WAVE", 1)
    monkeypatch.setattr(rada.bip, "download", lambda n: n)
    monkeypatch.setattr(rada.uchwaly, "pages_of", lambda n: [("", b"1")] if n == 81 else [("Pismo", None)])

    def ask(prompt, schema, pictures=None, unless=None):
        if not pictures:
            order.append("letter")
            return Ai.ask_info(ai, prompt, schema)
        order.append("own model")
        unless(None)
        order.append("the slow one")
        return {"tekst": "46 przęseł ogrodzenia do naprawy. " * 9, "akapity": "druk"}
    ai.ask_info = ask
    (store.dir / "protokoly").mkdir(exist_ok=True)
    assert kontakt.summaries(store, ai, ["2024-2029"], rada.scan) == 0 and len(store.d["pisma"]) == 2 and not store.failed
    assert order == ["own model", "letter", "letter", "own model", "the slow one", "letter"]


def test_an_answer_that_comes_later_is_read(store):
    ai, w = Ai(store.world), store.world
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    kontakt.summaries(store, ai, ["2024-2029"], TYPED)
    w.arts["q2"][1].append([82, "8. odpowiedź", "pdf", 1])
    w.texts[82] = "Ławki staną w parku. " * 9
    kontakt.read(store, ["2024-2029"], "2024-07-20")
    waiting = pytania.key("8", "Wniosek o ławki")
    d = data()
    kontakt.public(store, d)  # before the model has read it: the old "no answer" is not shown
    assert json.loads((store.dir / "kontakt/anna-nowak.json").read_text())["2024-2029"]["p"][0]["q"] == ""
    assert kontakt.summaries(store, ai, ["2024-2029"], TYPED) == 0 and store.d["pisma"][f"2024-2029 {waiting}"]["ai"]["w"] == "p"
    # a list that comes back empty takes nothing away
    w.lists.update({"1": [], "2": []})
    kontakt.read(store, ["2024-2029"], "2024-07-21")
    assert len(store.d["pytania"]["2024-2029"]) == 2


def test_a_lost_cache_takes_the_summaries_back(store, tmp_path, monkeypatch):
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    kontakt.summaries(store, Ai(store.world), ["2024-2029"], TYPED)
    d = data()
    kontakt.public(store, d)
    live = {f.stem: json.loads(f.read_text()) for f in (store.dir / "kontakt").glob("*.json")}
    monkeypatch.setattr(kontakt.http, "get", lambda url: SimpleNamespace(json=lambda: live[Path(url).stem]))
    store.d["pisma"], store.d["mowy"], asked = {}, {}, len(store.world.asked)
    kontakt.recover(store, "https://x.pl", d)
    assert kontakt.summaries(store, Ai(store.world), ["2024-2029"], TYPED) == 0 and len(store.world.asked) == asked


def test_a_letter_belongs_to_the_council_of_its_day():
    starts = [("2029-05-07", "2029-2034"), ("2024-01-01", "2024-2029")]
    assert [pytania.term_of(d, starts) for d in ("2029-06-01", "2028-01-01", "2020-01-01")] == ["2029-2034", "2024-2029", None]


# ── the district and the committees ──────────────────────────────────────────────────────────────
def test_a_councillor_s_page():
    got = okregi.profile("Wybrana z okręgu nr III Pracuje w komisjach Rady Miejskiej w Tarnowie - Komisji Ekonomicznej Rady Miejskiej w Tarnowie - przewodnicząca - Doraźnej Komisji do spraw Osiedli Rady Miejskiej w Tarnowie - Komisji Strategii Rozwoju Rady Miejskiej w Tarnowie")
    assert got == {"okr": 3, "kom": [["Komisja Ekonomiczna", "przewodnicząca"], ["Komisja ds. Osiedli", ""], ["Komisja Strategii Rozwoju", ""]]}
    assert okregi.same({"Komisja Strategii Rozwoju", "Komisja Strategii Rozwoju Miasta", "Komisja Oświaty"}) == {"Komisja Strategii Rozwoju": "Komisja Strategii Rozwoju Miasta"}


def test_districts_cover_every_polling_district_once_and_only_of_their_term():
    listed = {o["n"] for o in json.loads((wybory.DATA / "dane.json").read_text())["obw"] if o["g"] == wybory.CITY}
    for term, t in okregi.shapes().items():
        of = [n for o in t["okr"].values() for n in o["obw"]]
        assert len(of) == len(set(of)) and set(of) == listed, term
    d = data()
    d["terms"][0]["R"][0]["okr"] = 4
    got = okregi.public(d)
    assert got["teraz"] == "2024-2029" and [p["s"] for p in got["kad"]["2024-2029"]["okr"]["4"]["kto"]] == ["anna-nowak"]
    new = {"terms": [{"n": "2029-2034", "R": [{**d["terms"][0]["R"][0], "okr": 1}], "K": d["terms"][0]["K"]}, *d["terms"]]}
    got = okregi.public(new)
    assert "teraz" not in got and "2029-2034" not in got["kad"]  # the old council's districts are never the new one's


# ── the scripts ──────────────────────────────────────────────────────────────────────────────────
SCRIPTS = ("rada.js", "radny.js", "mapapytan.js")


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_the_joined_script_is_whole(tmp_path):
    js = "".join((site.WEB / f).read_text() for f in SCRIPTS)
    (tmp_path / "x.js").write_text(js)
    subprocess.run(["node", "--check", tmp_path / "x.js"], check=True)


def test_no_name_declared_twice_in_the_joined_script():
    names = [n for f in SCRIPTS for n in set(re.findall(r"(?m)^(?:const|let|function|async function) ([A-Za-z]\w*)", (site.WEB / f).read_text()))]
    assert len(names) == len(set(names))


def test_every_symbol_of_the_page_is_asked_for():
    js = (site.WEB / "radny.js").read_text() + (site.WEB / "mapapytan.js").read_text()
    have = site.icons(js, "").split(",")
    used = {"how_to_vote", "forum", "groups", "location_on", "task_alt", "hourglass_top", "search", "block", "info", "schedule", "description", "mark_email_read", "subdirectory_arrow_right", "home", "close", "expand_more", "chevron_right", "category", "arrow_forward"}
    assert used <= set(have)


# ── the map of the questions ─────────────────────────────────────────────────────────────────────
def letter(n, **more):
    return {"n": str(n), "typ": "Wniosek", "d": f"2026-10-{n:02}", "full": "x", "l": f"https://bip.pl/{n}", "fq": [n], "fa": [], "t": f"Sprawa {n}", "k": "drogi", "q": "Czy?", "a": "", "w": "", "m": [[20.99, 50.01, "Rynek"]], "r": [], **more}


def test_every_question_stands_once_on_the_list_and_those_with_a_place_on_the_map(tmp_path, monkeypatch):
    """459 of 826 had no place, so nobody could find them on the map (1.1.2027)."""
    d = tmp_path / rada.DIR / "kontakt"
    d.mkdir(parents=True)
    both = letter(3, fa=[9], w="p")
    (d / "anna-nowak.json").write_text(json.dumps({"2024-2029": {"p": [letter(1), letter(2, m=[]), {**both, "r": ["jan-kowal"]}], "m": []}}))
    (d / "jan-kowal.json").write_text(json.dumps({"2024-2029": {"p": [{**both, "r": ["anna-nowak"]}, letter(4, fa=[8])], "m": []}}))
    data = {"terms": [{"R": [{"s": "anna-nowak", "np": 3}, {"s": "jan-kowal", "np": 2}, {"s": "maria-wilk-sowa", "np": 1}]}]}
    assert site.questions(tmp_path, data) == []  # three are no map yet
    monkeypatch.setattr(site, "MAP_FROM", 3)
    got = site.questions(tmp_path, data)
    assert [(q["t"], q["w"], q["r"]) for q in got] == [("Sprawa 4", "i", ["jan-kowal"]), ("Sprawa 3", "p", ["anna-nowak", "jan-kowal"]), ("Sprawa 2", "b", ["anna-nowak"]), ("Sprawa 1", "b", ["anna-nowak"])]
    assert [q["t"] for q in got if q["m"]] == ["Sprawa 4", "Sprawa 3", "Sprawa 1"]


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_a_place_opens_the_district_it_lies_in():
    """"Na mapie" flew to the place, the district picked before stayed (31.12.2026)."""
    js = (site.WEB / "radny.js").read_text()
    line = next(x for x in js.splitlines() if x.startswith("const wPier="))
    sq = lambda x, y, r: [[x - r, y - r], [x + r, y - r], [x + r, y + r], [x - r, y + r], [x - r, y - r]]  # noqa: E731
    okr = {"1": {"c": [[sq(0, 0, 4), sq(0, 0, 1)]]}, "2": {"c": [[sq(0, 0, 1)], [sq(20, 0, 1)]]}}
    out = subprocess.run(["node", "-e", f"const okrP=()=>({json.dumps({'okr': okr})});{line}console.log(JSON.stringify([[3,0],[0.5,0],[20,0.5],[50,50]].map(wOkr)))"], check=True, capture_output=True, text=True).stdout
    assert json.loads(out) == [1, 2, 2, 0]
    assert "poMapie].m)" in js and "wOkr(at||" in js


def test_the_waiting_bars_move_from_the_first_moment():
    """A delay above zero left every bar at full height until its turn came (31.12.2026)."""
    css = (site.WEB / "rada.css").read_text()
    delays = [float(x) for x in re.findall(r"\.pus>i:nth-child\(\d+\)\{animation-delay:(-?[\d.]+)s\}", css)]
    assert len(delays) > 10 and max(delays) <= 0


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_the_list_finds_a_street_in_any_form():
    """"modrzewiowa" found one question of nine: the others say "na ulicy Modrzewiowej" (1.1.2027)."""
    js = (site.WEB / "mapapytan.js").read_text()
    line = next(x for x in js.splitlines() if x.startswith("const maL="))
    out = subprocess.run(["node", "-e", f"{line}console.log(JSON.stringify([['kanalizacja na ulicy modrzewiowej','modrzewiowa'],['plac zabaw','plac'],['droga','szkola']].map(x=>maL(...x))))"], check=True, capture_output=True, text=True).stdout
    assert json.loads(out) == [True, True, False]


def test_the_old_address_of_the_map_still_leads_to_the_questions():
    for f in ("rada.js", "mapapytan.js", "radny.js"):
        assert "/mapa-pytan/" not in (site.WEB / f).read_text()
    assert '(root / "mapa-pytan" / "index.html")' in Path(site.__file__).read_text()
