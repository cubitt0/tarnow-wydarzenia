"""31.12.2026: /ceny-mieszkan/, what flats cost: the sales of the state's register and the developers' price lists."""
import io
import json
import zipfile
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import ceny, config, http, inwestor, stages

NOW = datetime(2026, 12, 31, 12)
STRUSINA = (241800.0, 643300.0)  # the register's grid, northing first


def sale(gid=1, day="2026-05-10", price="400000", size="50", **more):
    row = {"gid": gid, "TERYT": "1263", "TRAN_LOKALNY_ID_IIP": f"deed{gid}", "TRAN_RODZAJ_TRANS": "wolnyRynek", "TRAN_RODZAJ_RYNKU": "rynekWtorny", "DOK_DATA": day,
           "LOK_FUNKCJA": "mieszkalna", "LOK_POW_UZYT": size, "LOK_CENA_BRUTTO": price, "NIER_UDZIAL": "1/1", "LOK_ID_LOKALU": f"flat{gid}",
           "LOK_ADRES": "MSC:Tarnów;UL:Joachima Lelewela;NR_PORZ:5", **more}
    fields = "".join(f"<ms:{k}>{v}</ms:{k}>" for k, v in row.items() if k != "at")
    n, e = row.get("at", STRUSINA)
    return f'<ms:lokale gml:id="lokale.{gid}"><ms:GEOMETRIA><gml:Point><gml:pos>{n} {e}</gml:pos></gml:Point></ms:GEOMETRIA>{fields}</ms:lokale>'


def sales(*xml):
    return ceny.sales_of(ceny.rows_of("".join(xml)), ceny.estates())


def test_the_grid_is_turned_into_a_place_on_the_map():
    lon, lat = ceny.to_wgs(*STRUSINA)
    assert 20.9 < lon < 21.05 and 49.98 < lat < 50.05 and ceny.estate_at([lon, lat], ceny.estates())


def test_only_whole_flats_sold_on_the_free_market_count():
    (s,) = sales(sale())
    assert (s["d"], s["p"], s["a"], s["n"], s["ul"], s["nr"]) == ("2026-05-10", 400000, 50, 0, "Joachima Lelewela", "5")
    assert sales(sale(TRAN_RODZAJ_RYNKU="rynekPierwotny"))[0]["n"] == 1
    for other in ({"LOK_FUNKCJA": "garaz"}, {"TRAN_RODZAJ_TRANS": "sprzedazBezprzetargowa"}, {"NIER_UDZIAL": "1/2"}, {"TERYT": "1216"}, {"LOK_POW_UZYT": "500"},
                  {"LOK_CENA_BRUTTO": "5000"}, {"DOK_DATA": ""}, {"at": (300000.0, 643300.0)}):
        assert not sales(sale(**other)), other


def test_the_deeds_price_counts_only_when_it_sold_one_thing():
    whole = {"price": "", "TRAN_CENA_BRUTTO": "300000"}
    assert sales(sale(1, **whole))[0]["p"] == 300000
    both = {**whole, "TRAN_LOKALNY_ID_IIP": "one deed"}
    assert not sales(sale(1, **both), sale(2, **both))


def test_a_sale_written_twice_counts_once():
    assert len(sales(sale(1, LOK_ID_LOKALU="x"), sale(2, LOK_ID_LOKALU="x"))) == 1


def test_a_year_is_the_last_twelve_months():
    assert [ceny.year_of(d, "2026-05-29") for d in ("2026-05-29", "2025-05-30", "2025-05-29", "2020-12-01")] == [2026, 2026, 2025, 2021]


# ── the price lists ──
HEAD = ["Miejscowość lokalizacji przedsięwzięcia", "Ulica lokalizacji przedsięwzięcia", "Nr nieruchomości lokalizacji", "Rodzaj nieruchomości", "Nr lokalu lub domu jednorodzinnego",
        "Cena m2 powierzchni użytkowej", "Data, od której cena obowiązuje", "Cena lokalu mieszkalnego", "Data od której obowiązuje cena lokalu mieszkalnego"]


def row(flat="M1", price=400000, metre=8000, od="2026-12-01", town="Tarnów", kind="Lokal mieszkalny"):
    return [town, "ul. Swojska działka 12/3", "4", kind, flat, metre, od, price, od]


def csv_of(rows, sep=";"):
    return "\n".join(sep.join(map(str, r)) for r in [["Lista"], [h.replace(",", "") for h in HEAD], *rows]).encode("cp1250")


def xlsx_of(rows):
    letters, texts = "ABCDEFGHI", []

    def cell(c, i, v):
        if isinstance(v, int):
            return f'<c r="{c}{i}"><v>{v}</v></c>'
        texts.append(v)
        return f'<c r="{c}{i}" t="s"><v>{len(texts) - 1}</v></c>'
    body = "".join(f'<row r="{i}">' + "".join(cell(c, i, v) for c, v in zip(letters, r)) + "</row>" for i, r in enumerate([HEAD, *rows], 1))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData>{body}</sheetData></worksheet>")
        z.writestr("xl/sharedStrings.xml", "<sst>" + "".join(f"<si><t>{t}</t></si>" for t in texts) + "</sst>")
    return out.getvalue()


@pytest.mark.parametrize("made", [csv_of, xlsx_of])
def test_a_table_of_flats(made):
    got = ceny.read_list(made([row(), row("M2", 300000, 7500), row("M3", town="Kraków"), row("G1", kind="Miejsce postojowe")]))
    assert [(x["id"], x["u"], x["nr"], x["p"], x["a"], x["od"]) for x in got] == [("M1", "Swojska", "4", 400000, 50, "2026-12-01"), ("M2", "Swojska", "4", 300000, 40, "2026-12-01")]


def test_every_price_a_flat_has_had_the_newest_counts():
    (x,) = ceny.read_list(csv_of([row(price=450000, metre=9000, od="2026-03-01"), row(od="2026-12-01"), row(price=480000, metre=9600, od="2026-01-01")]))
    assert x["p"] == 400000 and x["was"] == [["2026-01-01", 480000], ["2026-03-01", 450000]] and ceny.cheaper_or_dearer(x) == 450000


def test_a_list_in_json():
    flat = {"Nazwa inwestycji": "Osiedle", "Miasto": "Tarnów", "Ulica": "Swojska", "Budynek": "4", "Identyfikator": "M1", "Cena": "400 000,00", "Powierzchnia": "50,0", "Data": "2026-12-01"}
    got = ceny.read_list(json.dumps({"lokale": [{**flat, "Status": "wolne"}, {**flat, "Identyfikator": "M2", "Status": "sprzedane"}, {**flat, "Miasto": "Kraków"}]}).encode())
    assert [(x["i"], x["id"], x["p"], x["a"]) for x in got] == [("Osiedle", "M1", 400000, 50)]


def test_a_file_that_is_no_list_gives_nothing():
    assert ceny.read_list(b"") == [] and ceny.read_list(b"<html>no</html>") == []


# ── what is kept between builds ──
@pytest.fixture
def made(tmp_path):
    return ceny.Ceny(tmp_path, NOW)


def flat(flat_id="M1", price=400000, size=50, od="2026-12-01", street="Swojska"):
    return {"i": "", "u": street, "nr": "4", "id": flat_id, "p": price, "a": size, "od": od, "at": None, "was": []}


def test_the_register_that_cannot_be_read_keeps_the_last_sales(made, monkeypatch):
    many = "".join(sale(i, price=str(400000 + i)) for i in range(20))
    monkeypatch.setattr(ceny, "_page_of", lambda n: many if not n else "")
    assert made.read_register() and len(made.state["sales"]) == 20
    made.state["read"] = "2026-12-28"
    for broken in (lambda n: sale() if not n else "", lambda n: 1 / 0):  # a part of it only; no answer
        monkeypatch.setattr(ceny, "_page_of", broken)
        assert not made.read_register() and len(made.state["sales"]) == 20 and made.state["read"] == "2026-12-28"
    monkeypatch.setattr(made, "look_up", lambda: None)
    monkeypatch.setattr(made, "read_lists", lambda: None)
    assert made.run()["error"] is True


def test_the_register_is_read_to_its_last_page(monkeypatch):
    monkeypatch.setattr(ceny, "PAGE", 2)
    monkeypatch.setattr(ceny, "_page_of", lambda n: "".join(sale(i) for i in range(2 * n, min(2 * n + 2, 9))))
    assert len(ceny.register()) == 9


def test_a_price_that_changed_and_a_flat_that_is_gone(made):
    was = {"day": "2026-12-01", "flats": [flat(price=450000, od=""), flat("M2")]}
    now = [flat(od="")]
    made.keep_history(was, now, "2026-12-30")
    assert ceny.cheaper_or_dearer(now[0]) == 450000 and now[0]["od"] == "2026-12-30"
    assert made.state["gone"] == [{"u": "Swojska", "a": 50, "p": 400000, "d": "2026-12-30"}]


def test_the_newest_file_of_a_data_set_is_read_once(made, monkeypatch):
    read = []
    monkeypatch.setattr(inwestor, "_data", lambda path, *a, **k: [{"attributes": {"data_date": "2026-12-30", "format": "csv", "link": "https://example.pl/x.csv"}}])
    monkeypatch.setattr(inwestor, "price_file", lambda url, asked: read.append(url) or csv_of([row()]))
    assert made.read_set("1", "7", "Lista") and made.read_set("1", "7", "Lista") and len(read) == 1
    assert ceny.load(made.file.parent.parent)["lists"]["7"]["flats"][0]["p"] == 400000


def test_a_file_on_its_way_is_work_left_for_a_few_days(made, monkeypatch):
    def later(*a, **k):
        raise inwestor.Waiting("x")
    monkeypatch.setattr(inwestor, "_data", later)
    assert not made.read_set("1", "7", "") and made.waiting == 1
    made.state["late"] = {"cennik 8": (NOW.date() - timedelta(days=ceny.PATIENCE + 1)).isoformat()}
    assert not made.read_set("1", "8", "") and made.waiting == 1


def test_an_old_list_is_not_shown_and_of_two_the_newer_is():
    state = {"lists": {"a": {"inst": "1", "day": "2026-12-20", "flats": [flat()]}, "b": {"inst": "1", "day": "2026-12-30", "flats": [flat(price=1)]},
                       "c": {"inst": "2", "day": "2026-10-01", "flats": [flat()]}}}
    assert [x["day"] for x in ceny.shown_lists(state, NOW.date())] == ["2026-12-30"]


# ── the page ──
def full(tmp_path):
    state = ceny.load(tmp_path)
    old = [sale(100 + i, "2025-04-10", "300000") for i in range(21)]
    state["sales"] = sales(*old, *(sale(i, price=str(400000 + 1000 * i)) for i in range(21)), sale(50, "2026-04-01", "505000", LOK_ADRES="MSC:Tarnów;UL:Swojska;NR_PORZ:4", TRAN_RODZAJ_RYNKU="rynekPierwotny"))
    state["lists"]["7"] = {"inst": "1", "day": "2026-12-30", "title": "", "flats": [flat(), flat("M2", 500000)]}
    return state


def test_the_page_has_the_last_years_prices_and_the_flats_for_sale(tmp_path):
    state = full(tmp_path)
    data, adr = ceny.page_data(state, NOW.date(), [])
    used = data["city"][0]
    assert used["n"] == 21 and used["m"] == 8200 and used["p"] == 6000  # last year's apart from the year before it
    assert len(data["near"]) == 22 and (data["od"], data["do"]) == ("2025-05-11", "2026-05-10")
    assert [x[0] for x in data["off"]] == [400000] and data["proj"][0]["k"] == 1  # the other one is sold: the register has it
    assert "Joachima Lelewela 5" in adr


def test_the_page_is_written(tmp_path):
    out = tmp_path / "out"
    assert ceny.write_pages(out, "https://x.pl", full(tmp_path), NOW.date())[0][0] == "https://x.pl/ceny-mieszkan/"
    page = (out / "ceny-mieszkan/index.html").read_text()
    assert page.count('<nav class="nk"') == page.count('<footer class="foot-page">') == 1 and "__" not in page.split("<body", 1)[1].split("<script", 1)[0]
    assert 'content="https://tarnow-wydarzenia.pl/udostepnij/ceny.png"' in page and (ceny.WEB / "udostepnij/ceny.png").exists()
    assert {f.name for f in (out / "ceny-mieszkan").iterdir()} == {"index.html", "strona.css", "strona.js", "dane.json", "adresy.json"}
    assert "/*__" not in (out / "ceny-mieszkan/strona.js").read_text()


def test_no_page_before_the_register_was_read(tmp_path):
    assert ceny.write_pages(tmp_path / "out", "https://x.pl", ceny.load(tmp_path), date(2026, 12, 31)) == [] and not (tmp_path / "out/ceny-mieszkan").exists()


# ── the city's part ──
def test_services_that_are_no_source_have_their_way_in_a_part_of_the_city_too(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(http, "route_host", asked.append)
    (tmp_path / "s.yaml").write_text("informacje:\n  proxy_hosts: [https://example.pl]\n")
    config.route_services(tmp_path / "s.yaml")
    config.route_services(tmp_path / "none.yaml")
    assert asked == ["https://example.pl"]


def test_pages_that_lead_one_to_another_come_in_one_build():
    stage = object.__new__(stages.Stage)
    stage.name, stage.keep, stage.steps = "ceny", False, SimpleNamespace(done=lambda what: None)
    stage.calls = SimpleNamespace(send=lambda: 1, collect=lambda wait: ["a page"])
    runs = []
    stage.run(lambda: runs.append(1) or {}, 3)
    assert len(runs) == 4
    stage.run(lambda: runs.append(1) or {})
    assert len(runs) == 6


def test_a_register_that_does_not_answer_is_read_from_the_copies(made, monkeypatch):
    """Its pages are asked for together, once; the sales are there when they came."""
    tried, asked, copies = [], [], {}

    def silent(n):
        tried.append(n)
        raise httpx.ConnectTimeout("timed out")
    monkeypatch.setattr(ceny, "_silent", set())
    monkeypatch.setattr(ceny, "_page_of", silent)
    with pytest.raises(httpx.ConnectTimeout):
        ceny.register()  # no copies to turn to
    monkeypatch.setattr(http, "copies", lambda: True)
    monkeypatch.setattr(http, "proxy_copy", lambda url, days: copies.get(url) or asked.append(url))
    assert not made.read_register() and made.waiting == 1 and len(set(asked)) == ceny.TOGETHER
    before = len(tried)
    empty = '<?xml version="1.0"?><wfs:FeatureCollection>'
    copies.update({ceny._address(n): httpx.Response(200, text=empty + (sale() if not n else "")) for n in range(ceny.TOGETHER)})
    assert made.read_register() and len(made.state["sales"]) == 1 and len(tried) == before
    copies[ceny._address(3)] = httpx.Response(502, text="no")
    made.state["read"] = ""
    assert not made.read_register() and len(made.state["sales"]) == 1


def test_a_run_that_never_read_a_sale_publishes_nothing(tmp_path, monkeypatch):
    from tarnow_events import ai, pipeline
    monkeypatch.setattr(ai, "_instance", None)  # city() makes one of its own: not for the tests after this one
    settings = config.Settings.from_env()
    settings.cache_dir, settings.sources_file = tmp_path, tmp_path / "none.yaml"
    monkeypatch.setattr(pipeline, "build_ceny", lambda *a: {"sales": 0, "error": True})
    with pytest.raises(SystemExit, match="no sale"):
        pipeline.city(settings, "ceny")
    monkeypatch.setattr(pipeline, "build_ceny", lambda *a: {"sales": 9, "left": 0})
    assert pipeline.city(settings, "ceny")["sales"] == 9


def test_a_street_the_list_calls_its_own_way_is_no_other_street(tmp_path):
    """Live on 31.12.2026: "Plac Ojca Świętego JP II" was taken for Ducha Świętego, and named "II"."""
    assert not inwestor.same_street(ceny.road_of("Plac Ojca Świętego JP II"), ceny.road_of("Ducha Świętego"))
    assert ceny.road_of("ul. Józefa Szujskiego 47A") == "szujskiego" and inwestor.same_street(ceny.road_of("Jana Pawła II 3"), ceny.road_of("Jana Pawła II"))
    assert ceny._title("PIENIŃSKA") == "Pienińska" and ceny._title("Jana Pawła II") == "Jana Pawła II" and ceny._title("Józefa Szujskiego 47A") == "Szujskiego"
    state, at = full(tmp_path), [21.020687, 50.02378]
    def of(inst, u, at=None):
        return {"inst": inst, "day": "2026-12-30", "title": "", "flats": [{**flat(street=u), "at": at}]}
    state["lists"] = {"a": of("9", "Plac Ojca Świętego JP II", at), "b": of("6434", "Plac Ojca Świętego JP II", at), "c": of("4540", "PIENIŃSKA")}
    a, b, c = ceny.projects(state, NOW.date(), [])[0]
    assert (a["at"], a["u"]) == (at, "Plac Ojca Świętego JP II") and (b["n"], b["u"]) == ("Tarnowskie Tarasy", "Ablewicza") and c["n"] == "Pienińska Residence" and c["at"]
