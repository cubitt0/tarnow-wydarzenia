"""What the investor says about its block of flats: matched and checked by code alone, no approval (owner, 26.12.2026)."""
import http.server
import json
import threading
import time
from datetime import date

import httpx
import pytest

from tarnow_events import inwestor as I
from tarnow_events import powstaje as P

DAY = date(2026, 12, 26)
REC = {"id": "blok", "title": "Blok", "inw": "BUDEX SP. Z O.O.", "ul": "Mroźna 5", "of": "BUDOWA BUDYNKU MIESZKALNEGO", "at": [20.99, 50.01]}
TEXT = "Osiedle Aura przy ul. Mroźnej 5. Ulica Mroźna, Tarnów. Powstanie tu 125 mieszkań o wysokim standardzie. Planowane oddanie: IV kwartał 2028. Rozpoczęcie budowy planowane jest na I kwartał 2027 roku."


@pytest.mark.parametrize("name", ["BUDEX SP. Z O.O.", "Budex Spółka z ograniczoną odpowiedzialnością", "<mark>Budex</mark> sp.z o.o.", "BUDEX SPÓŁKA Z 0.0."])
def test_one_company_many_spellings(name):
    assert I.company(name) == "budex"


def test_other_companies_stay_other():
    assert I.company("Sąsiedzi Bandrowskiego Sp. z o.o.") != I.company("SĄSIEDZI DEVELOPMENT ABLEWICZA SP. Z O.O.")
    assert I.company("APARTAMENTY 3 OWCE SP. Z O.O.") == "apartamenty 3 owce"


@pytest.mark.parametrize("said, day", [("oddanie: IV kwartał 2028", "2028-Q4"), ("4 kw. 2028", "2028-Q4"), ("Grudzień 2028 r.", "2028-12"), ("do końca 2028 roku", "2028"),
                                       ("I kwartał 2027, a etap II w III kwartale 2028", ""), ("wkrótce", "")])
def test_dates_are_read_from_the_sentence(said, day):
    assert I.when(said) == day


def test_a_promise_gone_by_is_no_plan():
    assert not I.ahead("2026-06", DAY) and not I.ahead("2026-Q3", DAY) and I.ahead("2026", DAY) and I.ahead("2027-Q1", DAY) and not I.ahead("", DAY)


def answer(**kw):
    return {"o_tym": True, "nazwa": "Osiedle Aura", "mieszkania": 125, "mieszkania_cytat": "Powstanie tu 125 mieszkań o wysokim standardzie.",
            "oddanie_cytat": "Planowane oddanie: IV kwartał 2028.", "budynki_cytat": "", **kw}


@pytest.mark.parametrize("said, kept", [
    ({}, {"n": "Osiedle Aura", "m": 125, "plan": "2028-Q4"}),
    ({"mieszkania": 250}, {"n": "Osiedle Aura", "plan": "2028-Q4"}),                                    # not the sentence's number
    ({"mieszkania_cytat": "Powstanie tu 125 pięknych mieszkań."}, {"n": "Osiedle Aura", "plan": "2028-Q4"}),  # not the site's sentence
    ({"oddanie_cytat": "Rozpoczęcie budowy planowane jest na I kwartał 2027 roku."}, {"n": "Osiedle Aura", "m": 125}),  # Starbud: the start, not the end
    ({"nazwa": "Zielone Wzgórza"}, {"m": 125, "plan": "2028-Q4"}),
    ({"nazwa": "Budex"}, {"m": 125, "plan": "2028-Q4"})])
def test_only_what_the_site_says(said, kept):
    assert I.check(answer(**said), [("https://budex.pl/", TEXT + " Budex")], REC["inw"], DAY, REC["of"]) == kept


@pytest.mark.parametrize("said, n", [("BUDOWA DZIESIĘCIU BUDYNKÓW MIESZKALNYCH", 10), ("BUDOWA BUDYNKU MIESZKALNEGO", 1), ("składający się z czterech budynków", 4), ("trzy nowoczesne bloki", 3),
                                     ("BUDOWA ZESPOŁU BUDYNKÓW MIESZKALNYCH", 0), ("Budowa zespołu ośmiu budynków", 8), ("6 budynków", 6), ("BUDOWA BUDYNKU MIESZKALNEGO NR 2", 1), ("", 0)])
def test_how_many_blocks(said, n):
    assert I.blocks(said) == n


@pytest.mark.parametrize("permit, site, kept", [
    ("BUDOWA DZIESIĘCIU BUDYNKÓW", "Składa się z czterech budynków.", {}),            # Osiedle Brzozowe 2: a part of the permit
    ("BUDOWA CZTERECH BUDYNKÓW", "Składa się z czterech budynków.", {"n": "Osiedle Aura", "m": 125, "plan": "2028-Q4"}),
    ("BUDOWA CZTERECH BUDYNKÓW", "", {}),
    ("BUDOWA BUDYNKU MIESZKALNEGO", "Składa się z czterech budynków.", {"n": "Osiedle Aura"}),
    ("BUDOWA BUDYNKU NR 2", "Składa się z czterech budynków.", {"n": "Osiedle Aura"})])  # all the estate, the permit is one block
def test_the_same_blocks_as_in_the_permit(permit, site, kept):
    assert I.check(answer(budynki_cytat=site), [("https://aura.pl/", TEXT + " " + site)], REC["inw"], DAY, permit) == kept


HEAD = ("Miejscowość lokalizacji przedsięwzięcia;Ulica lokalizacji przedsięwzięcia;Długość geograficzna;Szerokość geograficzna;Rodzaj nieruchomości;"
        "Identyfikator lokalu mieszkalnego albo domu jednorodzinnego")


def test_price_file():
    rows = ["Tarnów;ul. Mroźna;20,99;50,01;lokal mieszkalny;M1", "Tarnów;ul. Mroźna;20,99;50,01;lokal mieszkalny;M2", "Tarnów;ul. Mroźna;20,99;50,01;lokal mieszkalny;M1",
            "Tarnów;ul. Mroźna;;;lokal użytkowy;U1", "Tarnów;ul. Mroźna;X;X;X;X", "Olkusz;ul. Mroźna;;;lokal mieszkalny;M9"]
    for code in ("utf-8-sig", "cp1250"):
        assert I.read_prices("\n".join([HEAD, *rows]).encode(code)) == [{"street": "mrozna", "at": [20.99, 50.01], "flats": 2, "sizes": []}]
    assert I.read_prices(b"") == [] and I.read_prices(b"a;b\n1;2") == []


def test_street_or_point():
    p = {"street": "mrozna", "at": [20.99, 50.01]}
    assert I.fits(p, ["Mroźna 5"], [0, 0]) and not I.fits(p, ["Wierzbowa"], [20.99, 50.01])
    assert I.fits(p, [""], [20.991, 50.011]) and not I.fits(p, [""], [20.98, 50.01]) and not I.fits({**p, "at": None}, [""], [20.99, 50.01])


class AI:
    def __init__(self, ans):
        self.ans, self.asked = ans, 0

    def info_budget_left(self):
        return True

    def ask_info(self, prompt, schema):
        self.asked += 1
        return self.ans


@pytest.fixture
def web(monkeypatch):
    def go(text=TEXT, files=(), inst=True):
        monkeypatch.setattr(I, "publisher", lambda name: {"id": 1, "attributes": {"website": "https://aura.pl"}} if inst else None)
        monkeypatch.setattr(I, "prices", lambda i, patient=True, asked=None: (list(files), True))
        monkeypatch.setattr(I, "site", lambda u: ([("https://aura.pl/", text)], ["https://aura.pl/galeria/", "https://aura.pl/mieszkania/"]) if text else ([], []))
    return go


FILE = {"street": "mrozna", "at": None, "flats": 123, "sizes": [31, 80], "name": "Aura Tarnów", "day": "2026-12-23", "ds": 7}


def test_found_by_itself(web):
    web()
    assert I.look([REC], AI(answer()), DAY, 9) == {"blok": {"n": "Osiedle Aura", "m": 125, "plan": "2028-Q4", "u": "https://aura.pl/", "lg": "https://aura.pl/galeria/", "lm": "https://aura.pl/mieszkania/"}}


def test_nothing_without_the_company_or_the_street(web):
    ai = AI(answer())
    web(inst=False)
    assert I.look([REC], ai, DAY, 9) == {"blok": {}}
    web(text="Osiedle w Olkuszu, 125 mieszkań")
    assert I.look([REC], ai, DAY, 9) == {"blok": {}} and ai.asked == 0
    web()
    assert I.look([REC], AI(answer(o_tym=False)), DAY, 9) == {"blok": {}}


def test_the_price_file_alone(web):
    web(text="", files=[FILE])
    assert I.look([REC], AI(None), DAY, 9) == {"blok": {"n": "Aura Tarnów", "c": 123, "cd": "2026-12-23", "s": [31, 80], "u": "https://dane.gov.pl/pl/dataset/7", "part": 1}}


def test_a_service_down_is_asked_again(web, monkeypatch):
    web()
    assert I.look([REC], AI(None), DAY, 9) == {} and I.look([REC], AI(answer()), DAY, -1) == {}
    monkeypatch.setattr(I, "publisher", lambda n: 1 / 0)
    assert I.look([REC], AI(answer()), DAY, 9) == {}


def test_on_the_page_apart_from_the_register():
    o = {"n": "Aura <b>", "m": 125, "plan": "2028-Q4", "pt": P.plan_text("2028-Q4"), "u": "https://aura.pl/"}
    text = P.place_text({"title": "Blok", "ul": "", "inw": "BUDEX", "nr": "1", "d": "2026-04-16", "org": "X", "of": "BUDOWA", "timeline": [], "offer": o})
    assert "Co podaje inwestor" in text and "Aura &lt;b&gt;" in text and "4. kwartał 2028" in text and text.index("Nazwa w rejestrze") < text.index("Co podaje inwestor")


def test_the_numbered_block_only():
    site = "Osiedle Sady. Budynek nr 1 liczy 68 mieszkań. Budynek nr 2 jest gotowy! W budynku znajduje się 61 mieszkań o powierzchniach od 30 do 84 m²."
    base = dict(nazwa="Osiedle Sady", oddanie_cytat="", metraz_cytat="61 mieszkań o powierzchniach od 30 do 84 m²", gotowe_cytat="Budynek nr 2 jest gotowy!")
    pages = [("https://sady.pl/", site)]
    got = I.check(answer(**base, mieszkania=61, mieszkania_cytat="W budynku znajduje się 61 mieszkań"), pages, "X", DAY, "BUDOWA BUDYNKU NR 2")
    assert got == {"n": "Osiedle Sady", "m": 61, "s": [30, 84], "g": 1}
    assert "m" not in I.check(answer(**base, mieszkania=68, mieszkania_cytat="Budynek nr 1 liczy 68 mieszkań."), pages, "X", DAY, "BUDOWA BUDYNKU NR 2")


@pytest.mark.parametrize("co, said, kept", [("plac", "Na dziedzińcu powstanie plac zabaw.", True), ("plac", "Place zabaw i kompleksy sportowe w pobliżu", False), ("winda", "Na dziedzińcu powstanie plac zabaw.", False),
                                           ("garaz", "Garaż podziemny z windami", True), ("garaz", "Garaż podziemny dla każdego", False)])
def test_what_the_building_has(co, said, kept):
    site = TEXT + " Na dziedzińcu powstanie plac zabaw. Place zabaw i kompleksy sportowe w pobliżu. Garaż podziemny z windami."
    assert (co in I.check(answer(cechy=[{"co": co, "cytat": said}]), [("https://budex.pl/", site)], "X", DAY, REC["of"]).get("h", [])) == kept


@pytest.mark.parametrize("said", ["Prawie gotowy budynek", "Gotowi na nowy początek?", "Budynek będzie gotowy"])
def test_not_finished_yet(said):
    assert "g" not in I.check(answer(gotowe_cytat=said), [("https://aura.pl/", TEXT + " " + said)], "X", DAY, REC["of"])


def test_a_counter_at_zero_is_no_parking():
    assert "p" not in I.check(answer(parking=0, parking_cytat="Miejsc parkingowych 0"), [("https://aura.pl/", TEXT + " Miejsc parkingowych 0")], "X", DAY, REC["of"])


def test_sizes_from_prices():
    head = HEAD + ";Cena 1 m2 powierzchni użytkowej lokalu mieszkalnego;Cena lokalu mieszkalnego"
    rows = ["Tarnów;Mroźna;;;lokal mieszkalny;M1;10000,00;310000,00", "Tarnów;Mroźna;;;lokal mieszkalny;M2;10 000,00;800 000,00"]
    assert I.read_prices("\n".join([head, *rows]).encode())[0]["sizes"] == [31, 80]


def test_a_size_that_counts_the_shops_is_no_flats_size():
    assert "s" not in I.check(answer(metraz_cytat="Powierzchnia: 25 – 93 m²"), [("https://aura.pl/", TEXT + " Powierzchnia: 25 – 93 m²")], "X", DAY, REC["of"])


def test_of_many_estates_only_the_streets_own_page(web, monkeypatch):
    web()
    monkeypatch.setattr(I, "site", lambda u: ([("https://budex.pl/", TEXT), ("https://budex.pl/mrozna-lodowa/", "Mroźna. Powstanie tu 6 mieszkań na sprzedaż.")], []))
    ai = AI(answer(mieszkania=6, mieszkania_cytat="Powstanie tu 6 mieszkań na sprzedaż.", nazwa=""))
    assert I.look([REC], ai, DAY, 9) == {"blok": {"m": 6, "u": "https://budex.pl/mrozna-lodowa/"}}


def test_files_are_no_gallery():
    assert I.SKIP.search("https://x.pl/css/galeria.c0c1.css") and I.GALLERY.search("/galeria/") and not I.GALLERY.search("/static/galeria.css/x")


def test_a_site_of_one_building_is_read_the_same_every_time():
    site = [("https://rezydencjamrozna.pl/", "Rezydencja Mroźna. 14 Apartamentów 2028 Oddanie inwestycji. 3 Kondygnacje budynku 34 Miejsc parkingowych. Parking z dostępem do windy. "
             "Place zabaw i sklepy znajdują się w pobliżu inwestycji, kilka minut pieszo od budynku, w spokojnej części miasta Tarnowa.")]
    ans = answer(nazwa="Rezydencja Mroźna", mieszkania=0, mieszkania_cytat="", oddanie_cytat="")
    assert I.check(ans, site, "X", DAY, REC["of"]) == {"n": "Rezydencja Mroźna", "m": 14, "k": 3, "p": 34, "h": ["winda"]}
    assert "m" not in I.check(ans, [(site[0][0], site[0][1] + " Zostało 5 mieszkań.")], "X", DAY, REC["of"])  # two numbers: which one?
    assert I.check(ans, [("https://budex.pl/", site[0][1])], "X", DAY, REC["of"]) == {"n": "Rezydencja Mroźna"}  # a company's site: other estates too


def test_one_stalled_place_does_not_hold_the_build(monkeypatch):
    """26.12.2026: a lookup waited for minutes on one connection; the limit only stopped new ones."""
    stop = threading.Event()
    monkeypatch.setattr(I, "find", lambda r, ai, today, early=None: stop.wait(20) and {} if r["id"] == "stalled" else {"m": 5})
    start = time.monotonic()
    assert I.look([{"id": "stalled"}, {"id": "ok"}], AI(None), DAY, .5) == {"ok": {"m": 5}} and time.monotonic() - start < 3
    stop.set()


def test_a_trickling_server_is_left(monkeypatch):
    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(.05)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(I, "PAGE_SECONDS", .3)
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        I.read(f"http://127.0.0.1:{srv.server_port}/")
    assert time.monotonic() - start < 2
    srv.shutdown()


@pytest.mark.parametrize("answers, tries", [(["stall", "stall", 200], 3), ([503, 200], 2), ([404], 1), (["stall"] * 9, 6)])
def test_the_portal_is_asked_again_soon(monkeypatch, answers, tries):
    asked = []

    class C:
        def get(self, url, **kw):
            asked.append(kw["timeout"])
            a = answers[len(asked) - 1]
            if a == "stall":
                raise httpx.ReadTimeout("stall")
            return httpx.Response(a, json={"data": [1]}, request=httpx.Request("GET", url))
    monkeypatch.setattr(I.http, "client", C)
    monkeypatch.setattr(I, "API_PAUSE", 0)
    if answers[-1] == 200:
        assert I._data("x") == [1]
    else:
        with pytest.raises(httpx.HTTPError):
            I._data("x")
    assert len(asked) == tries and max(asked) <= 5


def test_an_unread_price_file_is_not_no_price_file(web, monkeypatch):
    web()
    monkeypatch.setattr(I, "prices", lambda i, patient=True, asked=None: ([], False))
    assert I.look([REC], AI(answer()), DAY, 9)["blok"]["part"] == 1
    sets = [{"id": 7, "attributes": {"title": "Ceny ofertowe - inwestycja Aura w 2026 r."}}]
    monkeypatch.undo()
    monkeypatch.setattr(I, "_data", lambda path, *a, **kw: sets if path.endswith("/datasets") else 1 / 0)
    assert I.prices("1") == ([], False)


@pytest.fixture
def copies(monkeypatch, tmp_path):
    """Reading from the proxy's copy, as in a build."""
    monkeypatch.setattr(I.http, "PROXY_BUNDLE", str(tmp_path / "none"))
    monkeypatch.setattr(I.http, "_bundle_info", {})
    monkeypatch.setattr(I.http, "_proxy_hosts", set())
    monkeypatch.setattr(I.http, "_proxy_urls", set())
    monkeypatch.setattr(I.http, "_wanted", {f"https://x.pl/{n}": {"url": f"https://x.pl/{n}"} for n in range(1200)})
    monkeypatch.setattr(I.http, "_cache_root", lambda: tmp_path)
    monkeypatch.setattr(I.http, "client", lambda: pytest.fail("asked directly"))
    I.http.route_host(I.API)
    return lambda url, data, day=None: I.http._store(url, httpx.Response(200, json={"data": data}, request=httpx.Request("GET", url)), day=day)


def test_answers_come_from_the_copy_step_by_step(copies, monkeypatch, tmp_path):
    ask = I.API + "institutions?q=budex&per_page=10"
    assert I.look([REC], AI(None), DAY, 9) == {"blok": {"wait": 1}} and I.http._proxy_urls == {ask}
    copies(ask, [{"id": 5, "attributes": {"title": "Budex Sp. z o.o.", "website": ""}}])
    assert I.look([REC], AI(None), DAY, 9) == {"blok": {"wait": 1}}
    copies(I.API + "institutions/5/datasets?per_page=20", [{"id": n, "attributes": {"title": f"Ceny - inwestycja Aura {n} w 2026 r."}} for n in (7, 8)])
    assert I.look([REC], AI(None), DAY, 9) == {"blok": {"wait": 1}}
    assert sum("/resources" in u for u in I.http._proxy_urls) == 2  # both asked for at once
    for n in (7, 8):
        copies(I.API + f"datasets/{n}/resources?per_page=1&sort=-data_date", [{"id": 1, "attributes": {"format": "csv", "link": "https://budex.pl/ceny.csv", "data_date": "2026-12-23"}}])
    rows = "\n".join([HEAD] + [f"Tarnów;Mroźna;;;lokal mieszkalny;M{n}" for n in range(9)])
    monkeypatch.setattr(I, "read", lambda u: (u, rows.encode(), "utf-8"))
    got = I.look([REC], AI(None), DAY, 9)["blok"]
    assert got["c"] == 9 and got["n"].startswith("Aura") and got["u"].startswith("https://dane.gov.pl/")


def test_an_answer_that_never_comes_does_not_hide_the_rest(copies):
    copies(I.API + "institutions/5/datasets?per_page=20", [{"id": 7, "attributes": {"title": "Ceny"}}])
    with pytest.raises(I.Waiting):
        I.prices("5")
    assert I.prices("5", patient=False) == ([], False)


def test_asked_for_before_what_is_only_wished_for(copies, monkeypatch, tmp_path):
    with pytest.raises(I.Waiting):
        I._data("institutions", q="budex")
    monkeypatch.setattr(I.http, "PROXY_KEY", "00" * 32)
    monkeypatch.setattr(I.http, "encrypt_list", lambda plain: plain)
    assert I.http.write_wanted(tmp_path / "w.json") == I.http.WANTED_MAX
    assert I.API in (tmp_path / "w.json").read_text()  # the list is full: 1200 wished for


def test_an_old_copy_is_asked_for_again(copies):
    copies(I.API + "x", [1], day="2026-01-01")
    with pytest.raises(I.Waiting):
        I._data("x")


def test_a_longer_list_brings_no_more_of_facebook(copies, monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(I.http, "PROXY_KEY", "00" * 32)
    monkeypatch.setattr(I.http, "encrypt_list", lambda plain: plain)
    urls = [f"https://{'www.facebook.com/events' if n % 2 else 'x.pl'}/{n}" for n in range(600)]
    monkeypatch.setattr(I.http, "_wanted", {u: {"url": u} for u in urls})
    assert I.http.write_wanted(tmp_path / "w.json") == I.http.WANTED_FB_MAX + 300
    assert (tmp_path / "w.json").read_text().count("facebook.com") == I.http.WANTED_FB_MAX
    assert "https://www.facebook.com/events/401" in caplog.text  # the log names what was left out


def test_facebook_pages_late_on_the_list_are_asked_for(copies, monkeypatch, tmp_path):
    monkeypatch.setattr(I.http, "PROXY_KEY", "00" * 32)
    monkeypatch.setattr(I.http, "encrypt_list", lambda plain: plain)
    urls = [f"https://x.pl/{n}" for n in range(400)] + ["https://www.facebook.com/events/1"]
    monkeypatch.setattr(I.http, "_wanted", {u: {"url": u} for u in urls})
    assert I.http.write_wanted(tmp_path / "w.json") == 401


def test_the_service_is_routed_by_the_settings(monkeypatch, tmp_path):
    from tarnow_events.config import load_sources
    monkeypatch.setattr(I.http, "_proxy_hosts", set())
    (tmp_path / "s.yaml").write_text("sources: []\ninformacje:\n  proxy_hosts: ['https://api.dane.gov.pl/']\n")
    load_sources(tmp_path / "s.yaml")
    assert I.http._proxy_hosts == {"api.dane.gov.pl"}


def test_the_ai_has_all_the_time_it_needs(web, monkeypatch):
    """27.12.2026: all 8 places of a build were given up with a slow AI. Only the servers are waited for with a limit; what
    the state's file said stays when the AI gives nothing."""
    class Slow(AI):
        def ask_info(self, *a):
            time.sleep(1)
            return self.ans
    files = [{"street": "mrozna", "at": None, "flats": 123, "sizes": [31, 81], "ds": 7, "name": "Aura Tarnów", "day": "2026-12-23"}]
    monkeypatch.setattr(I, "publisher", lambda n: {"id": 1, "attributes": {"website": "https://auratarnow.pl/"}})
    monkeypatch.setattr(I, "prices", lambda i, patient=True, asked=None: (files, True))
    monkeypatch.setattr(I, "site", lambda u: ([("https://auratarnow.pl/", "Aura, ul. Mroźna. Winda w budynku. " + TEXT)], []))
    recs = [{**REC, "id": f"blok{n}", "of": "BUDOWA BUDYNKU MIESZKALNEGO"} for n in range(5)]
    got = I.look(recs, Slow(answer()), DAY, .3)
    assert len(got) == 5 and all(g["m"] == 125 and "part" not in g for g in got.values())
    got = I.look(recs[:1], Slow(None), DAY, .3)["blok0"]
    assert (got["n"], got["m"], got["part"]) == ("Aura Tarnów", 125, 2)


@pytest.mark.parametrize("a, b, same", [("szojskiego", "szujskiego", True), ("szujskiego", "szujskiego", True), ("szujskego", "szujskiego", True), ("slowackiego", "glowackiego", False),
                                        ("polna", "rolna", False), ("krakowska", "katowicka", False), ("", "", False)])
def test_a_street_with_one_letter_mistyped(a, b, same):
    assert I.same_street(a, b) is same


def test_a_mistyped_street_counts_only_when_it_is_the_companys_only_one():
    p = {"street": "szojskiego", "at": None}
    assert I.fits(p, ["Szujskiego"], [0, 0], True) and not I.fits(p, ["Szujskiego"], [0, 0])


def test_a_permit_of_a_fund_is_looked_up_under_the_estates_own_company(web, monkeypatch):
    web(files=[FILE])
    asked = []
    monkeypatch.setattr(I, "publisher", lambda name: asked.append(name) or ({"id": 1, "attributes": {"title": "Browary Sp. z o.o.", "website": "https://aura.pl"}} if name == "Browary" else None))
    rec = {**{k: v for k, v in REC.items() if k != "registered"}, "firms": ["CD Dom", "Browary"]}
    assert I.look([rec], AI(answer()), DAY, 9)["blok"]["m"] == 125 and asked == [REC["inw"], "CD Dom", "Browary"]
    assert "registered" not in rec  # the estate's site, not the fund's


def test_a_price_file_out_of_reach_comes_from_the_proxys_copy_of_any_day(monkeypatch):
    copies, wished = {}, []
    monkeypatch.setattr(I, "read", lambda u: (_ for _ in ()).throw(httpx.ConnectTimeout("no")))
    monkeypatch.setattr(I.http, "from_proxy", lambda u, render=True: wished.append(u) or copies.get(u))
    asked = []
    with pytest.raises(httpx.ConnectTimeout):
        I.price_file("https://b.pl/1.csv", asked)
    copies["https://b.pl/1.csv"] = httpx.Response(200, content=b"x")
    assert I.price_file("https://b.pl/2.csv", asked) == b"x"  # the file has a new address every day
    assert asked == ["https://b.pl/2.csv", "https://b.pl/1.csv"] and wished.count("https://b.pl/2.csv") == 1


def test_a_copy_under_the_old_address_leads_to_the_sites_pages(monkeypatch):
    html = '<a href="https://b.pl/inwestycje/x/">x</a><a href="https://other.pl/inwestycje/">y</a>'
    monkeypatch.setattr(I, "page", lambda u: (u, "tekst " + u, html if u == "http://www.b.pl/" else ""))
    assert [u for u, _ in I.site("http://www.b.pl/")[0]] == ["http://www.b.pl/", "https://b.pl/inwestycje/x/"]


def test_a_price_file_in_json_names_its_estates(web):
    flat = lambda n, name, road, state="Wolne": {"Identyfikator": n, "Nazwa inwestycji": name, "Adres": {"Miasto": "Tarnów", "Ulica": road}, "Parametry": {"Status": state, "Powierzchnia m2": 30 + n}, "Historia cen": [{"Cena": 1}]}  # noqa: E731
    rows = [flat(1, "Osiedle Brzozowe 3 ", "ul. św. Katarzyny"), flat(2, "Osiedle Brzozowe 3", "ul. św. Katarzyny"), flat(3, "Osiedle Brzozowe 3", "ul. św. Katarzyny", "Sprzedane"),
            flat(4, "Osiedle Brzozowe 2", "ul. św. Katarzyny"), {**flat(5, "X", "Y"), "Adres": {"Miasto": "Kraków"}}]
    got = I.read_prices(json.dumps(rows).encode())
    assert [(p["name"], p["street"], p["flats"], p["sizes"]) for p in got] == [("Osiedle Brzozowe 3", "katarzyny", 2, [31, 32]), ("Osiedle Brzozowe 2", "katarzyny", 1, [])]
    assert I.read_prices(b"[broken") == []
    web(text="", files=[{**p, "ds": 7, "day": "2026-12-24"} for p in got])
    assert I.look([{**REC, "ul": "", "uls": [""], "known": ["Brzozowe 3"]}], AI(None), DAY, 9)["blok"]["c"] == 2


def test_the_estate_next_door_is_not_this_one(web):
    web(files=[FILE])
    assert I.look([{**REC, "others": ["Aura Tarnów", "Osiedle Aura"]}], AI(answer()), DAY, 9)["blok"] == {}


def test_an_estate_that_is_a_company_has_its_name_and_site_from_the_state(web, monkeypatch):
    web(text="", files=[{**FILE, "name": ""}])
    monkeypatch.setattr(I, "publisher", lambda name: {"id": 1, "attributes": {"title": "Stare Browary Sp. z o.o.", "website": "https://starebrowary.pl"}} if name == "Stare Browary" else None)
    rec = {**REC, "l": "Stare Browary", "firms": ["CD Dom", "Stare Browary"]}
    got = I.look([rec], AI(None), DAY, 9)["blok"]
    assert (got["n"], got["c"], rec["own"]) == ("Stare Browary", 123, "https://starebrowary.pl")


def test_the_source_is_the_estates_own_page(web, monkeypatch):
    web()
    pages = [("https://budex.pl/", "Budex"), ("https://budex.pl/inwestycje", "Osiedle Aura"), ("https://budex.pl/inwestycje/64/Osiedle-Aura", TEXT)]
    monkeypatch.setattr(I, "site", lambda u: (pages, []))
    assert I.look([REC], AI(answer()), DAY, 9)["blok"]["u"] == "https://budex.pl/inwestycje/64/Osiedle-Aura"


def test_a_name_alone_in_a_price_file_is_not_shown(web):
    web(text="", files=[{**FILE, "flats": 1, "sizes": []}])
    assert I.look([REC], AI(None), DAY, 9)["blok"].get("n") is None


def test_a_site_that_did_not_change_is_not_asked_about_again(web):
    web(files=[FILE])
    kept = {}
    look = lambda ai, day=DAY, **kw: I.look([rec := {**REC, "kept": kept, **kw}], ai, day, 9)["blok"] | {"same": rec["same"]}  # noqa: E731
    assert not look(silent := AI(None))["same"] and silent.asked == 1 and not kept  # no answer is not kept: asked again
    first, second = AI(answer()), AI(answer(o_tym=False))
    got = look(first)
    assert first.asked == 1 and not got["same"]
    assert look(second) == {**got, "same": True} and second.asked == 0
    later = look(second, date(2030, 1, 1))  # our own checks still run: a promise gone by is no plan
    assert "plan" in got and "plan" not in later and second.asked == 0
    look(second, known=["Aura Park"])  # a new name of the place is a new question
    assert second.asked == 1
    look(second, known=["Aura Park"])
    assert second.asked == 1
    web(text=TEXT + " Nowy etap w sprzedaży.", files=[FILE])
    look(second, known=["Aura Park"])
    assert second.asked == 2
    for hidden in ("#562526", "#81f2f1"):  # the site's own scrambling of an address, another at every visit
        web(text=TEXT + f" [Napisz](https://aura.pl/cdn-cgi/l/email-protection{hidden})", files=[FILE])
        look(second, known=["Aura Park"])
    assert second.asked == 3


@pytest.mark.parametrize("permit, n", [
    ("BUDOWA DWUNASTU BUDYNKÓW MIESZKALNYCH JEDNORODZINNYCH W ZABUDOWIE SZEREGOWEJ (4 SEGMENTY PO 3BUDYNKI)", 12), ("BUDOWA TRZYDZIESTU BUDYNKÓW MIESZKALNYCH", 30),
    ("Budowa czeterch budynków mieszkalnych jednorodzinnych dwulokalowych", 4), ("Budowa dziewięciu budynku mieszkalnych jednorodzinnych ( 3 segmenty po 3 budynki)", 9),
    ("BUDOWA CZTERECH JEDNORODZINNYCH DWULOKALOWYCH WOLNO STOJĄCYCH NIEPODPIWNICZONYCH DWUKONDYGNACYJNYCH BUDYNKÓW MIESZKALNYCH", 4),
    ("BUDOWA ZESPOŁU BUDYNKÓW MIESZKALNYCH JEDNORODZINNYCH DWULOKALOWYCH A1-A2, B1-B2, C1-C2", 6), ("BUDOWA KOMPLEKSU BUDYNKÓW JEDNORODZINNYCH", 0),
    ("BUDOWA OŚMIU BUDYNKÓW MIESZKALNYCH JEDNORODZINNYCH ORAZ JEDNEGO BUDYNKU GOSPODARCZEGO", 8), ("BUDOWA 8 DOMÓW W ZABUDOWIE BLIŹNIACZEJ", 8),
    ("ROZBIÓRKA SZEŚCIU BUDYNKÓW GOSPODARCZYCH I BUDOWA BUDYNKU MIESZKALNEGO JEDNORODZINNEGO", 0), ("BUDOWA BUDYNKU MIESZKALNEGO JEDNORODZINNEGO DWULOKALOWEGO", 1),
    ("Zmiana pozwolenia na budowę znak WAP.6740.4.38.2025.PR dotycząca budowy budynku mieszkalnego", 1),
    ("BUDOWA BUDYNKU MIESZKALNEGO JEDNORODZINNEGO NR 12 NA DZIAŁCE 113/7", 1)])
def test_how_many_houses(permit, n):
    assert I.houses(permit) == n
