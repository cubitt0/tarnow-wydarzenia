"""projekty.py: which permit is which estate of the maps, and what its names are used for in powstaje.py."""
import json

import pytest
from test_powstaje_2612 import AI, SQUARE, world  # noqa: F401

from tarnow_events import powstaje as P
from tarnow_events import projekty as J
from tarnow_events.informacje import fetch

RING = [[20.9, 50.0], [20.901, 50.0], [20.901, 50.001], [20.9, 50.001], [20.9, 50.0]]


def rec(**kw):
    return {"id": "blok", "t": "m", "inw": "ELBUD ROGALA SP. Z O.O.", "dz": ["126301_1.0172.185/16"], "uls": ["Szujskiego"], "g": [], "exact": False, "at": [20.9, 50.0], "web": "", **kw}


def estate(**kw):
    return {"n": "Tarnowskie Sady", "dev": "Elbud Rogala", "street": "Szujskiego", "at": [20.903, 50.0006], "web": "", "plot": "126301_1.0172.258", **kw}


def test_the_directory_is_read_however_deep_its_data_are_quoted():
    one = {"invest_id": 5, "street": "Szujskiego", "latitude": "50.01531768", "longitude": "20.96744585", "name": "Tarnowskie Sady", "developer": {"developer_id": 0, "name": "Elbud Rogala"}}
    far = {**one, "invest_id": 6, "latitude": "52.2", "longitude": "21.0", "name": "Gdzie indziej"}
    page = "<script>x(" + json.dumps(json.dumps({"list": [one, far, {**one, "latitude": ""}]}, separators=(",", ":"))) + ")</script>"
    assert J.read_directory(page) == [{"n": "Tarnowskie Sady", "dev": "Elbud Rogala", "street": "Szujskiego", "at": [20.96744585, 50.01531768], "web": ""}]
    assert J.read_directory("<html>changed</html>") == []


def test_two_maps_add_up():
    osm = J.read_map([{"n": "Osiedle Tarnowskie Sady", "web": ["https://sady.pl/"], "at": [20.9031, 50.001]}, {"n": "Rozbudowa ulicy Lwowskiej", "at": [21, 50]}, {"at": [21, 50]}])
    assert J.together([estate(), *osm]) == [estate(web="https://sady.pl/")]


def test_the_nearest_is_not_enough():
    assert J.matched([estate()], [rec()])["blok"]["n"] == "Tarnowskie Sady"
    assert not J.matched([estate(dev="Ktoś Inny Dom")], [rec(g=[RING], exact=True)])
    assert not J.matched([estate(at=[20.92, 50.0])], [rec()])  # the same company, another end of the city
    assert not J.matched([estate()], [rec(), rec(id="blok-2")])  # two that agree equally well


def test_the_plot_or_what_became_of_it():
    assert J.matched([estate(dev="", at=[20.9005, 50.0005])], [rec(g=[RING], exact=True, inw="FUNDUSZ")])
    ten, new = rec(id="ten", uls=["Szujskiego"], g=[RING], exact=True), rec(id="new", at=None, uls=[""], dz=["126301_1.0273.3/1"])
    assert list(J.matched([estate(plot="126301_1.0273.3/4", at=[20.902, 50.0])], [ten, new])) == ["new"]


def test_a_fund_with_renumbered_plots_only_when_nothing_else_is_possible():
    fund = rec(inw="FORUM FUNDUSZ", uls=["Krakowska"])
    brewery = estate(n="Browary", dev="CD Dom", street="Narutowicza")
    assert J.matched([brewery], [fund])["blok"]["n"] == "Browary"
    assert not J.matched([brewery], [fund, rec(id="other", inw="INNY", uls=["Krakowska"])])
    assert not J.matched([brewery, estate(n="Drugie", dev="Ktoś", street="Inna", at=[20.904, 50.0])], [fund])
    assert not J.matched([{**brewery, "plot": "126301_1.0999.1"}], [fund])


@pytest.mark.parametrize("name, text, there", [("Tarnowskie Sady", "Mieszkania na Tarnowskich Sadach", True), ("Tarnowskie Sady", "Tarnowskie Muzeum i sady", False),
                                               ("Owintar", "osiedle na dawnym Owintarze", True), ("Brzozowe 3", "Osiedle Brzozowe 3 rośnie", True), ("Brzozowe 3", "Osiedle Brzozowe 2", False)])
def test_a_name_in_any_case(name, text, there):
    assert P.called(name, text) is there


def test_names_worth_searching_by():
    assert P.names_of(["Osiedle Tarnowskie Sady", "Tarnowskie Sady", "Aura Tarnów", "Osiedle Środkowa", "nowe osiedle", "Park Handlowy w Tarnowie", "Owintar", "Aura", ""], "Blok", ["Środkowa"]) == ["Tarnowskie Sady", "Aura Tarnów", "Owintar"]
    assert P.phrase("Tarnowskie Sady") == '"Tarnowskie Sad"' and P.phrase("Owintar") == "Owintar"


def test_what_comes_with_a_building_does_not_hide_it():
    p = {"kat": "XIII", "inw": "LAGO", "m3": 23007, "rob": "budowa nowego/nowych obiektów budowlanych"}
    assert P._worth({**p, "of": "budowa pięciu budynków mieszkalnych wraz z instalacjami wewnętrznymi"})
    assert not P._worth({**p, "of": "PRZEBUDOWA WEWNĘTRZNEJ INSTALACJI GAZOWEJ W BUDYNKU"}) and not P._worth({**p, "of": "WYMIANA BALUSTRAD WRAZ Z BUDOWĄ BUDYNKU"})


def test_a_place_gets_its_name_its_pin_and_its_articles(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(P.Powstaje, "outline", lambda self, plot: None)  # the permit's plots are gone
    monkeypatch.setattr(P.Powstaje, "place", lambda self, slug, p: [20.9, 50.0])
    monkeypatch.setattr(P.Powstaje, "_point", lambda self, at: {"plot": "126301_1.0007.99", "ring": RING})
    drawn = []
    monkeypatch.setattr(P.strony, "building_sites", lambda: drawn)
    asked = []

    def search(site, words, since):
        asked.append(words)
        return [fetch.Text("https://rdn.pl/9", "2026-05-01", "Sady rosną", "Osiedle Złote Sady na dawnym Owintarze.", "rdn", "RDN", "news")], True
    monkeypatch.setattr(fetch, "news_search", search)

    class Ai(AI):
        def ask_info(self, prompt, schema):
            a = super().ask_info(prompt, schema)
            if schema is P.KRONIKA_SCHEMA:
                assert "Bywa nazywana: Złote Sady" in prompt
                a = {"items": [{"nr": 0, "o_tym": True, "rodzaj": "postep", "stan": "brak", "nazwy": ["Owintar", "Zmyślone Pole", "Budex"]}]}
            return a
    it = world([{}], "2026-06-01", Ai())[0]["items"][0]
    assert it["at"] == [20.9, 50.0] and "ap" not in it and asked == [["Budex Mroźn"]] and it["timeline"] == []
    drawn.append({"n": "Osiedle Złote Sady", "op": "Budex", "street": "Mroźna", "web": [], "at": [20.9004, 50.0004], "d": "", "u": "https://osm.org/1"})
    it = world([{}], "2026-06-08", Ai())[0]["items"][0]
    assert it["at"] == [20.9004, 50.0004] and it["g"] == [RING] and it["ap"] == 1
    assert asked[1] == ["Budex Mroźn", '"Złote Sad"'] and [t["title"] for t in it["timeline"]] == ["Sady rosną"] and it["names"] == ["Złote Sady", "Owintar"]
    drawn.clear()  # sold out, off the map: the name stays
    assert world([{}], "2026-06-20", Ai())[0]["items"][0]["names"] == ["Złote Sady", "Owintar"]


def test_small_works_do_not_hide_the_place_they_are_done_at(world):  # noqa: F811
    class Ai(AI):
        def ask_info(self, prompt, schema):
            a = super().ask_info(prompt, schema)
            if schema is P.NAMES_SCHEMA:
                for x in a["items"]:
                    x["pokaz"] = "WZMOCNIENIE" not in prompt.split(f"id {x['id']}:")[1].split("\n")[0]
            return a
    later = {"numer_gunb": "B/1", "numer_decyzji_urzedu": "9/2026", "data_wydania_decyzji": "2026-07-01 00:00:00", "nazwa_zam_budowlanego": "WZMOCNIENIE STROPU"}
    (it,) = world([{}, later], "2026-07-02", Ai())[0]["items"]  # neither was named before
    assert it["d"] == "2026-03-04" and it["title"] == "Blok przy Mroźnej"
    assert world([later], "2026-07-03", Ai())[0]["items"] == []


def test_a_rejected_article_is_read_again_only_for_a_new_name(world, monkeypatch):  # noqa: F811
    drawn, read = [], []
    monkeypatch.setattr(P.strony, "building_sites", lambda: drawn)
    texts = [fetch.Text("https://rdn.pl/1", "2026-05-01", "Zima", "Budex Mroźna, o czym innym", "rdn", "RDN", "news"), fetch.Text("https://rdn.pl/2", "2026-05-01", "Sady", "Budex Mroźna i Złote Sady", "rdn", "RDN", "news")]
    monkeypatch.setattr(fetch, "news_search", lambda *a: (texts, True))

    class Ai(AI):
        def ask_info(self, prompt, schema):
            if schema is not P.KRONIKA_SCHEMA:
                return super().ask_info(prompt, schema)
            read.append(prompt.count("### nr"))
            return {"items": [{"nr": n, "o_tym": False, "rodzaj": "ogolne", "stan": "brak"} for n in range(read[-1])]}
    world([{}], "2026-06-01", Ai())
    drawn.append({"n": "Złote Sady", "op": "Budex", "street": "", "web": [], "at": [20.0008, 50.0002], "d": "", "u": "https://osm.org/1"})
    world([{}], "2026-06-05", Ai())
    world([{}], "2026-06-09", Ai())
    assert read == [2, 1]
