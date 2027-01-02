"""2.01.2027: /strefa-parkowania/, the paid parking zone walked out of the resolution's sentence, its prices and meters."""
import json
from datetime import date, datetime

import pytest

from tarnow_events import parkowanie as P

AROUND = ("Na drogach publicznych Tarnowa wyznacza się strefę płatnego parkowania w obszarze ograniczonym ulicami: Dolną, Wschodnią, Górną, Jana Zachodniego "
          "oraz na ulicy Bocznej, na ulicy Wschodniej od ulicy Górnej do ulicy Dalekiej zwanej dalej „SPP”. SPP obejmuje również pasy drogowe.")
FREE = ("Parkowanie w okolicy urzędów, przy ulicach: Środkowej, Jana Zachodniego na odcinku od skrzyżowania z ul. Dolną i ul. Inną do skrzyżowania z ulicami Środkowej i Innej "
        "oraz ul. Bocznej od ul. Górnej do ul. Dalekiej jest nieodpłatne do 1 godziny. Po upływie")
PRICES = "".join(f"{i}) za {h} godzinę parkowania – {a} zł, a dla opłat uiszczonych kartą – {b} zł, natomiast dla opłat z biletem – {c} zł{e} " for i, (h, a, b, c, e) in enumerate(
    [("pierwszą", "3,90", "2,80", "2,40", ";"), ("drugą", "4,60", "3,30", "2,90", ";"), ("trzecią", "5,40", "4,00", "3,40", ";"), ("czwartą i każdą następną", "3,90", "2,80", "2,40", ".")], 1)) + \
    "Opłata naliczana jest za każdą minutę, przy czym najniższa opłata, która winna być uiszczona za parkowanie w SPP wynosi 1,00 zł. Za miesiąc – 700,00 zł"
X, Y = 20.975, 50.005  # the corner of a town of four blocks: 0.01 degrees are 715 m one way, 1112 m the other


def way(name, *points, kind="residential"):
    g = []
    for (a, b), (c, d) in zip(points, points[1:]):  # a node every tenth of a side, so that streets meet in them
        g += [{"lon": X + (a + (c - a) * i / 10) / 100, "lat": Y + (b + (d - b) * i / 10) / 100} for i in range(11)]
    return {"type": "way", "tags": {"highway": kind, **({"name": name} if name else {})}, "geometry": g}


def town(gap=False):
    return [way("Dolna", (0, 0), (1, 0)), way("Wschodnia", (1, 0), (1, 1)), way("Wschodnia", (1, 1), (1, 2)), way("Górna", (1, 1), (0, 1)), way("Daleka", (1, 2), (0, 2)),
            way("Jana Zachodniego", (0, 1), (0, 0 if not gap else .5)), way("Środkowa", (0, .5), (1, .5)), way("Boczna", (.5, 1), (.5, 2)), way(None, (0, 1), (-1, 1), (-1, -1), (0, 0))]


def zone(ways=None):
    return P.Shape(ways or town()).zone(*P.boundary(AROUND), P.free_hour(FREE))


def test_the_sentence_is_read():
    around, beyond = P.boundary(AROUND)
    assert around == ["Dolną", "Wschodnią", "Górną", "Jana Zachodniego"] and beyond == [("Bocznej", "", ""), ("Wschodniej", "Górnej", "Dalekiej")]
    assert P.free_hour(FREE) == [("Środkowej", "", ""), ("Jana Zachodniego", "Dolną", "Środkowej"), ("Bocznej", "Górnej", "Dalekiej")]
    for read in (P.boundary, P.free_hour, P.prices, P.hours, P.apps):
        with pytest.raises(ValueError):
            read("Strona w przebudowie")


def test_the_zone_is_the_streets_around_what_is_inside_and_the_stretches_beyond():
    z = zone()
    s = z["streets"]
    assert z["ring"][0] == z["ring"][-1] and 75 < P.hectares(z["ring"]) < 85
    assert {n for n, v in s.items() if "p" in v} == {"Dolna", "Wschodnia", "Górna", "Jana Zachodniego", "Środkowa", "Boczna"}
    assert "o" not in s["Wschodnia"] and "p" not in s["Daleka"] and len(z["ext"]) == 2
    assert {n for n, v in s.items() if "f" in v} == {"Środkowa", "Jana Zachodniego", "Boczna"}
    assert P.inside((X + .005, Y + .005), z["ring"]) and not P.inside((X + .005, Y + .015), z["ring"])


def test_a_boundary_that_leaves_its_streets_is_not_taken():
    with pytest.raises(ValueError, match="does not close"):
        zone(town(gap=True))
    with pytest.raises(ValueError, match="which street"):
        P.Shape(town()).find("Nieznaną")


def test_names_are_found_in_any_case_and_order():
    s = P.Shape([way("Marii Skłodowskiej-Curie", (0, 0), (1, 0)), way("Nowa", (0, 0), (0, 1)), way("Nowodąbrowska", (0, 0), (0, 2)), way("Plac Nowy", (0, 0), (1, 1))])
    assert s.find("Marii Curie Skłodowskiej") == "Marii Skłodowskiej-Curie" and s.find("Nowej") == "Nowa"


def test_prices_hours_and_apps():
    p = P.prices(PRICES)
    assert p == {"st": [[390, 280, 240], [460, 330, 290], [540, 400, 340], [390, 280, 240]], "min": 100}
    with pytest.raises(ValueError):
        P.prices(PRICES.replace("4,60", "46,00"))
    assert P.hours("w dni powszednie od poniedziałku do piątku w godzinach od 8:00 do 18:00 Opłatę") == {"h": [480, 1080], "days": 5}
    html = '<p><strong>AnyPark</strong> (dawniej PANGO) – więcej na stronie <a href="https://anypark.pl/">anypark.pl</a></p><p><b>skycash</b> &#8211; wiecej na stronie&nbsp;<a href="https://skycash.com/">skycash.com</a></p>'
    assert P.apps(html) == [["AnyPark", "https://anypark.pl/"], ["SkyCash", "https://skycash.com/"]]


def kml(points):
    return ('<kml xmlns="http://www.opengis.net/kml/2.2"><Document>' + "".join(f"<Placemark><name>{n}\n</name><Point><coordinates>{x},{y},0</coordinates></Point></Placemark>" for n, x, y in points) + "</Document></kml>").encode()


def test_meters_in_the_zone_only():
    z = zone()
    got = P.meters(kml([(f"Dolna {i}", X + i / 3000, Y + .001) for i in range(25)] + [("Daleko", X + .05, Y)]), z)
    assert len(got) == 25 and got[3][0] == "Dolna 3"
    with pytest.raises(ValueError):
        P.meters(kml([("Dolna 1", X + .001, Y + .001)]), z)


class Page:
    def __init__(self, text="", content=b""):
        self.text, self.content = text, content


def pages(monkeypatch, ways, **other):
    from tarnow_events.informacje import streets
    got = {P.ZONE: AROUND, P.TOURIST: FREE + ' <iframe src="https://mapsengine.google.com/map/embed?mid=abc-1_A.b"></iframe>', P.PRICES: PRICES, P.HOURS: "od poniedziałku do piątku w godzinach od 8:00 do 18:00",
           P.PAYING: '<b>skycash</b> – więcej na stronie <a href="https://skycash.com/">x</a> <b>flowbird</b> – więcej na stronie <a href="https://flowbird.pl/">x</a>',
           P.RULES: "".join(f'<a href="https://edziennik.malopolska.uw.gov.pl/WDU_K/{y}/akt.pdf">x</a>' for y in ("2019/5627", "2026/1974", "2026/1287")), **other}
    asked = []

    def get(url, **_):
        asked.append(url)
        if url.startswith(P.METERS):
            return Page(content=kml([(f"Dolna {i}", X + i / 3000, Y + .001) for i in range(25)]))
        if got[url] is None:
            raise OSError("no answer")
        return Page(got[url])
    monkeypatch.setattr(P.http, "get", get)
    monkeypatch.setattr(streets.Streets, "_query", lambda self, q: asked.append("streets") or {"elements": ways})
    return asked


def test_a_reading_and_the_next_one(tmp_path, monkeypatch):
    asked = pages(monkeypatch, town())
    now = datetime(2027, 1, 4)
    assert P.Parkowanie(tmp_path, now).run() == {"streets": 6, "meters": 25, "failed": 0}
    state = P.load(tmp_path)
    assert state["read"] == "2027-01-04" and state["law"].endswith("2026/1974/akt.pdf") and "streets" in asked
    asked.clear()
    assert P.Parkowanie(tmp_path, datetime(2027, 1, 7)).run()["failed"] == 0 and "streets" not in asked  # the same sentence: nothing to walk
    P.Parkowanie(tmp_path, datetime(2027, 5, 7)).run()
    assert "streets" in asked


def test_what_cannot_be_read_stays(tmp_path, monkeypatch):
    pages(monkeypatch, town())
    P.Parkowanie(tmp_path, datetime(2027, 1, 4)).run()
    was = P.load(tmp_path)
    pages(monkeypatch, town(gap=True), **{P.ZONE: AROUND.replace("Dolną, ", "Dolną, Środkową, "), P.PRICES: None})
    run = P.Parkowanie(tmp_path, datetime(2027, 1, 8))
    assert run.run()["failed"] == 2 and run.failed == ["granice", "ceny"]
    now = P.load(tmp_path)
    assert now["shape"] == was["shape"] and now["st"] == was["st"] and now["read"] == "2027-01-04"


def test_the_first_data_are_whole():
    seed = json.loads(P.SEED.read_text(encoding="utf-8"))
    s = seed["shape"]["streets"]
    assert 150 < P.hectares(seed["shape"]["ring"]) < 170 and len(seed["meters"]) > 80 and seed["fine"] == [100, 300, 7]
    assert all("p" in s[n] for n in ("Krakowska", "Wałowa", "Nowa", "Gumniska")) and "p" not in s.get("Westerplatte", {})
    assert {n for n, v in s.items() if "f" in v} >= {"Nowa", "Szpitalna", "Marii Skłodowskiej-Curie"}


def test_the_page(tmp_path):
    out = tmp_path / "out"
    got = P.write_pages(out, "https://x.pl", P.load(tmp_path), date(2027, 1, 4))
    assert got[0][0] == "https://x.pl/strefa-parkowania/"
    page, data = (out / "strefa-parkowania/index.html").read_text(), json.loads((out / "strefa-parkowania/dane.json").read_text())
    assert 'content="https://tarnow-wydarzenia.pl/udostepnij/parkowanie.png"' in page and (P.WEB / "udostepnij/parkowanie.png").exists()
    assert "__" not in page.replace("__proto__", "") and "/*__" not in (out / "strefa-parkowania/strona.js").read_text()
    assert "3,90\u00a0zł" in page and "8:00–18:00" in page and 'data-s="Nowa"' in page and "od al. Solidarności do ul. Słowackiego" in page
    assert "<span>SkyCash<small>Także w aplikacji banku: mBank, Pekao</small></span>" in page and "<span>Flowbird</span>" in page and "za przednią szybą" in page
    for icon in ("timer", "directions_walk", "local_parking", "navigation"):  # those of the script
        assert icon in page.split("icon_names=")[1].split('"')[0], icon
    assert data["streets"]["Krakowska"]["a"]["20"] and len(data["streets"]) > 600 and data["st"] == [390, 460, 540, 390]
    import re
    for host in re.findall(r'src="/ikony/([^"]+)\.png"', page):
        assert (P.WEB / "ikony" / f"{host}.png").exists(), host
    assert all('target="_blank"' in a for a in re.findall(r'<a [^>]*href="https?://[^>]*>', page.split('<div id="re">')[1].split("<footer")[0]))


def test_what_a_search_brings_to_the_top_has_its_places(tmp_path):
    """After a search the cards on paying and on prices move beneath the answer (parkowanie.js): the script finds them by these."""
    P.write_pages(tmp_path, "https://x.pl", P.load(tmp_path), date(2027, 1, 4))
    page = (tmp_path / P.ROOT / "index.html").read_text(encoding="utf-8")
    assert page.index('id="od"') < page.index('id="naj"') < page.index('id="re"') < page.index('id="ile"') < page.index('id="jak"')
    assert all(page.count(f'id="{x}"') == 1 for x in ("naj", "ile", "jak", "jakw"))


def test_it_is_in_the_sitemap_and_in_the_phones_menu_only(tmp_path):
    from tarnow_events import nawigacja, planer
    (tmp_path / "sitemap.xml").write_text("<urlset></urlset>")
    planer.add_to_sitemap(tmp_path, P.write_pages(tmp_path, "https://x.pl", P.load(tmp_path), date(2027, 1, 4)))
    assert "<loc>https://x.pl/strefa-parkowania/</loc><lastmod>2027-01-02</lastmod>" in (tmp_path / "sitemap.xml").read_text()
    assert 'href="/strefa-parkowania/"' in nawigacja.menu() and "strefa-parkowania" not in nawigacja.sections()


def test_it_is_a_part_of_the_city_of_its_own():
    import yaml
    from tarnow_events import stages
    city = yaml.safe_load((P.WEB.parents[2] / ".github/workflows/city.yml").read_text())
    assert "parkowanie" in stages.CITY and city["jobs"]["parkowanie"]["concurrency"]["group"] == "city-parkowanie"
