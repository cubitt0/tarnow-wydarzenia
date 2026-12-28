"""/wybory/: the data as published, the page, and Informacje's four standing tiles with their share images."""

import json
import re
from types import SimpleNamespace
from datetime import datetime

import pytest

from tarnow_events import wybory as V
from tarnow_events.informacje import miasto, site
from tarnow_events.models import TZ

DATA = json.loads((V.DATA / "dane.json").read_text())


def adr(g):
    return json.loads((V.DATA / "adr" / f"{g}.json").read_text())


def test_the_city_and_the_whole_county():
    assert len(DATA["gm"]) == 17 and {o["g"] for o in DATA["obw"]} == set(DATA["gm"]) == {f.stem for f in (V.DATA / "adr").glob("*.json")}
    city = [o["n"] for o in DATA["obw"] if o["g"] == V.CITY]
    assert city == list(range(1, 67)) and len(DATA["obw"]) == 252 and len({o["id"] for o in DATA["obw"]}) == 252
    for o in DATA["obw"]:
        assert o["lok"] and o["adr"] and re.fullmatch(r"\d\d-\d{3}", o["kod"]) and o["G"], o["id"]
    assert sorted(o["lok"] for o in DATA["obw"] if not o["at"]).__len__() == 2


def test_every_address_names_a_district_of_its_own_municipality():
    ids = {o["id"] for o in DATA["obw"]}
    total = without = 0
    for g in DATA["gm"]:
        a = adr(g)
        assert {f"{l}|{s}" for gg, l, s in DATA["idx"] if gg == g} == set(a)
        for numbers in a.values():
            for n, lon, lat in numbers.values():
                total += 1
                without += not n
                assert (not n or f"{g}-{n}" in ids) and 20.5 < lon < 21.4 and 49.6 < lat < 50.3
    assert total > 80_000 and without / total < .005


def test_checked_by_hand():
    def of(g, key, n):
        return adr(g)[key][n][0]
    city = adr(V.CITY)
    assert next(v for k, v in city.items() if k.endswith("Mościckiego"))["45"][0] == 13
    tuchow = next(g for g, x in DATA["gm"].items() if "Tuchów" in x["n"])
    assert of(tuchow, "Tuchów|Długa", "5") == 13


def test_page(tmp_path):
    urls = V.write_pages(tmp_path, "https://x.pl")
    page = (tmp_path / "wybory/index.html").read_text()
    assert [u[0] for u in urls] == ["https://x.pl/wybory/"] and '<link rel="canonical" href="https://x.pl/wybory/">' in page
    assert not re.search(r"__[A-Z]+__|<!--TEXT-->", page) and page.count("Obwód nr ") == 252 and "/udostepnij/wybory.png" in page
    names = page.split("icon_names=")[1].split('"')[0].split(",")
    assert {"search", "accessible", "directions", "calendar_month", "event", "close"} <= set(names) and names == sorted(names)
    assert "SPRING = {" in (tmp_path / "wybory/strona.js").read_text() and len(list((tmp_path / "wybory/adr").iterdir())) == 17
    # the calendar's theme button, its three icons in the font
    assert 'id="theme"' in page and 'id="toast"' in page and "const pageTheme = " in (tmp_path / "wybory/strona.js").read_text()
    assert {"brightness_auto", "light_mode", "dark_mode"} <= set(page.split("icon_names=")[1].split('"')[0].split(","))


def test_tiles_pictures_and_share_images(tmp_path):
    js = (V.WEB / "informacje.js").read_text()
    for name in ("wybory", "powstaje", "syreny", "budzet"):
        assert f'img: "{name}"' in js
        for f in (f"kafle/{name}.png", f"kafle/{name}-dark.png", f"udostepnij/{name}.png"):
            assert (V.WEB / f).read_bytes()[:4] == b"\x89PNG"
    calendar = (V.WEB / "kalendarz.html").read_text()
    page = site._page(calendar, "https://x.pl/informacje/syreny/", "Syreny", "O syrenach", "", "", "syreny")
    assert page.count("/udostepnij/syreny.png") == 2 and "og-image.png" not in page
    assert "og-image.png" in site._page(calendar, "https://x.pl/informacje/", "I", "I", "", "")
    foot = calendar[calendar.index('<footer class="foot-page">'):]
    assert foot.count('href="/wybory/"') == 1


def test_a_tile_stays_when_nothing_is_on():
    now = datetime(2027, 3, 1, tzinfo=TZ).date().isoformat()
    old = {"year": 2027, "results_date": "2026-12-20", "projects": [{"n": "a", "v": 1, "k": 1}]}
    assert miasto.tiles({"syreny": {"tests": []}, "budzet": [old]}, now) == 2 and miasto.tiles(None, now) == 0


RP = "Rzeczypospolitej Polskiej"
REAL = [  # the journal's own titles and sentences
    ("DU/2023/1564", "2023-08-08", f"Postanowienie Prezydenta {RP} z dnia 8 sierpnia 2023 r. w sprawie zarządzenia wyborów do Sejmu {RP} i do Senatu {RP}",
     "§ 2. Dzień wyborów wyznaczam na niedzielę dnia 15 października 2023 r.", ("parlament", "2023-10-15")),
    ("DU/2011/978", "2011-08-04", f"Postanowienie Prezydenta {RP} w sprawie zarządzenia wyborów do Sejmu {RP} i do Senatu {RP}",
     "§ 2. Dzień wyborów wyznaczam na niedzielę 9 paź- dziernika 2011 r.", ("parlament", "2011-10-09")),
    ("DU/2024/109", "2024-01-29", "Rozporządzenie Prezesa Rady Ministrów w sprawie zarządzenia wyborów do rad gmin, rad powiatów, sejmików województw",
     "§ 2. Datę wyborów, o których mowa w § 1, wyznacza się na niedzielę 7 kwietnia 2024 r.", ("samorzad", "2024-04-07")),
    ("DU/2024/344", "2024-03-11", f"Postanowienie Prezydenta {RP} w sprawie zarządzenia wyborów posłów do Parlamentu Europejskiego",
     "§ 3. Dzień wyborów wyznaczam na niedzielę dnia 9 czerwca 2024 r.", ("europa", "2024-06-09")),
    ("DU/2025/48", "2025-01-15", f"Postanowienie Marszałka Sejmu {RP} w sprawie zarządzenia wyborów Prezydenta {RP}",
     "§ 2. Datę wyborów wyznaczam na niedzielę dnia 18 maja 2025 r.", ("prezydent", "2025-05-18")),
    ("DU/2015/1131", "2015-08-03", f"Postanowienie zmieniające postanowienie w sprawie zarządzenia wyborów do Sejmu {RP}", "załącznik otrzymuje brzmienie", None),
    ("DU/2025/50", "2025-01-15", f"Postanowienie Prezydenta {RP} w sprawie zarządzenia wyborów uzupełniających do Senatu {RP}",
     "w okręgu wyborczym nr 33 obejmującym część Krakowa. Dzień wyborów wyznaczam na niedzielę dnia 16 marca 2025 r.", None),
    ("DU/2030/1", "2030-01-15", f"Postanowienie Prezydenta {RP} w sprawie zarządzenia wyborów uzupełniających do Senatu {RP}",
     "w okręgu wyborczym nr 35. Dzień wyborów wyznaczam na niedzielę dnia 17 marca 2030 r.", ("senat", "2030-03-17"))]


@pytest.mark.parametrize("eli,at,title,body,want", REAL)
def test_what_an_announcement_says(eli, at, title, body, want):
    said = V.announcement(title, body)
    assert (said and (said["t"], said["d"]) or None) == want


@pytest.fixture
def journal(monkeypatch, tmp_path):
    acts, asked = {}, []

    def get(url, params=None, **_):
        asked.append(url)
        if url.endswith("/search"):
            return SimpleNamespace(json=lambda: {"items": [{"ELI": e, "announcementDate": a, "title": t} for e, (a, t, _) in acts.items() if a >= params["dateFrom"]]})
        return SimpleNamespace(content=next(b for e, (_, _, b) in acts.items() if e in url))
    monkeypatch.setattr(V.http, "get", get)
    monkeypatch.setattr(V.documents, "pdf_text", lambda b: ("x", b))
    return SimpleNamespace(acts=acts, asked=asked, read=lambda day: V.read(tmp_path, datetime.fromisoformat(day).replace(tzinfo=TZ)), now=lambda day: V.on(V.announced(tmp_path), day), all=lambda: V.announced(tmp_path))


def add(journal, i):
    eli, at, title, body, _ = REAL[i]
    journal.acts[eli] = (at, title, body)


def test_the_tile_from_three_months_before_and_the_next_election_by_itself(journal):
    journal.read("2024-01-10")
    assert journal.now("2024-01-10") is None  # nothing announced
    add(journal, 2)
    journal.read("2024-01-30")
    assert journal.now("2024-01-06") is None and journal.now("2024-01-30")["n"] == "Wybory samorządowe"
    assert journal.now("2024-04-21") and journal.now("2024-04-22") is None  # its second round, then hidden
    add(journal, 3)
    journal.read("2024-04-22")
    assert journal.now("2024-04-22")["d"] == "2024-06-09" and journal.now("2024-06-10") is None
    add(journal, 4)
    journal.read("2025-01-16")
    assert journal.now("2025-02-17") is None and journal.now("2025-02-18")["n"] == "Wybory Prezydenta RP"  # announced early: still three months
    n = len(journal.asked)
    journal.read("2025-01-17")
    assert len(journal.asked) == n + 1  # each act once


def test_a_new_date_and_a_failure(journal, monkeypatch):
    t = f"Postanowienie Marszałka Sejmu {RP} w sprawie zarządzenia wyborów Prezydenta {RP}"
    journal.acts["DU/2020/184"] = ("2020-02-05", t, "Datę wyborów wyznaczam na niedzielę dnia 10 maja 2020 r.")
    journal.acts["DU/2020/988"] = ("2020-06-03", t, "Datę wyborów wyznaczam na niedzielę dnia 28 czerwca 2020 r.")
    journal.read("2020-06-04")
    assert [e["d"] for e in journal.all()] == ["2020-06-28"]
    monkeypatch.setattr(V.http, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert journal.read("2020-06-05")["error"] and [e["d"] for e in journal.all()] == ["2020-06-28"]


def test_the_owner_is_told_when_the_polling_places_are_older_than_the_election(journal):
    journal.acts["DU/2027/1"] = ("2027-08-10", REAL[0][2], "Dzień wyborów wyznaczam na niedzielę dnia 17 października 2027 r.")
    assert journal.read("2027-08-11")["data_to_refresh"] is True
