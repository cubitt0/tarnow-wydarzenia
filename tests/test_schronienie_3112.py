"""The shelter points at the bottom of /informacje/syreny/ (informacje/schronienie.py)."""
import json
import re
from datetime import datetime
from types import SimpleNamespace

import pytest

from tarnow_events.informacje import miasto, schronienie, site
from tarnow_events.models import TZ

NOW = datetime(2027, 1, 12, 9, tzinfo=TZ)
HEAD = "\ufeffIdentyfikator publiczny,Nazwa,Rodzaj obiektu,Opis ogolny,Gmina,Powiat,Wojewodztwo,Szerokosc geograficzna,Dlugosc geograficzna,Adres,Dostepnosc\n"


def row(address, lat="50.0123", lon="20.9876", said="Na żądanie", powiat="Tarnów", woj="małopolskie"):
    return f'OZO-1,Miejsce ochronne,Obiekt,,Tarnów,{powiat},{woj},{lat},{lon},"{address}",{said}\n'


@pytest.fixture
def answer(monkeypatch):
    asked = []

    def go(text=None, headers=None):
        def get(url, **kw):
            asked.append(url)
            if text is None:
                raise OSError("no answer")
            return type("R", (), {"content": text.encode(), "headers": headers or {}})()
        monkeypatch.setattr(schronienie.http, "get", get)
        return asked
    return go


def test_only_the_city_and_the_county_are_kept():
    got = schronienie.parse(HEAD + row("ul. Lwowska 18, Tarnów") + row("ul. X 1, Bochnia", powiat="pow. bocheński")
                            + row("ul. Lwowska 18, Tarnów", woj="podkarpackie") + row("89, Filipowice", "49.8", "20.8", "Całodobowa", "pow. tarnowski"))
    assert [(p[2], p[3]) for p in got] == [("Filipowice 89", 0), ("ul. Lwowska 18", 2)]


def test_a_street_written_surname_first_gets_the_citys_name():
    names = [p[2] for p in schronienie.parse(HEAD + row("ul. Kołłątaja Hugona 6, Tarnów") + row("ul. Rynek 16, Tarnów") + row("ul. Dworcowy 3, Tarnów"))]
    assert set(names) == {"ul. Hugona Kołłątaja 6", "Rynek 16", "pl. Dworcowy 3"}


def test_a_point_far_from_its_address_goes_to_the_address_and_one_nobody_knows_is_left_out():
    [p] = schronienie.parse(HEAD + row("ul. Bora-Komorowskiego Generała Tadeusza 3A, Tarnów", "50.7429", "20.6163"))
    assert abs(p[0] - 50.0314) < .003 and abs(p[1] - 21.0101) < .003
    assert schronienie.parse(HEAD + row("ul. Nieznana 5, Tarnów", "50.7429", "20.6163") + row("ul. Nieznana 5, Tarnów", "", "")) == []


def test_the_list_is_read_when_due_and_a_broken_one_never_replaces_it(tmp_path, answer):
    seed = schronienie.known(tmp_path)
    asked = answer(None)
    assert schronienie.read(tmp_path, NOW) == seed  # no answer
    answer(HEAD + row("ul. Lwowska 18, Tarnów"))
    assert schronienie.read(tmp_path, NOW) == seed and not (tmp_path / schronienie.FILE).exists()  # one point is a broken file
    rows = "".join(row(f"ul. Lwowska {i}, Tarnów") for i in range(1, 181))
    asked = answer(HEAD + rows, {"last-modified": "Mon, 11 Jan 2027 04:00:01 GMT"})
    n, new = len(asked), schronienie.read(tmp_path, NOW)
    assert new["d"] == "2027-01-11" and len(new["points"]) == 180 and len(asked) == n + 1
    assert schronienie.read(tmp_path, NOW.replace(day=17))["points"] == new["points"] and len(asked) == n + 1  # not due yet
    schronienie.read(tmp_path, NOW.replace(day=18))
    assert len(asked) == n + 2
    answer(None)
    assert schronienie.read(tmp_path, NOW.replace(day=30))["points"] == new["points"]


def test_the_sirens_part_reads_it_and_the_budgets_does_not(tmp_path, answer, monkeypatch):
    for name in ("run", "recover"):
        monkeypatch.setattr(miasto.City, name, lambda self, *a: {})
    asked = answer(HEAD + "".join(row(f"ul. Lwowska {i}, Tarnów") for i in range(1, 181)))
    miasto.build(SimpleNamespace(cache_dir=tmp_path), SimpleNamespace(), NOW, {}, "budzet")
    assert not asked
    miasto.build(SimpleNamespace(cache_dir=tmp_path), SimpleNamespace(), NOW, {}, "syreny")
    assert asked == [schronienie.URL] and len(schronienie.known(tmp_path)["points"]) == 180


def test_the_packages_list_is_sound():
    seed = json.loads(schronienie.SEED.read_text(encoding="utf-8"))
    assert len(seed["points"]) > 150 and {p[3] for p in seed["points"]} == {0, 1, 2}
    south, north, west, east = schronienie.BOX
    assert all(south < p[0] < north and west < p[1] < east and p[2] for p in seed["points"])


def test_the_page_has_them_as_text_data_and_icons():
    d = {"d": "2026-12-28", "points": [[50.0, 20.9, "ul. <A> 1", 0]]}
    text = site.sirens_text({"tests": [], "timeline": []}, d)
    assert "ul. &lt;A&gt; 1: czynne całą dobę" in text and "28 grudnia 2026" in text and text.endswith("</article>")
    data = schronienie.page_data(d)
    assert data["p"] == d["points"] and data["gm"][data["city"]] == "miasto Tarnów" and len(data["idx"]) > 1000
    assert all((site.wybory.DATA / "adr" / f"{g}.json").exists() for g in data["gm"])  # the search asks for them
    js = (site.WEB / "informacja.js").read_text(encoding="utf-8")
    assert {"schedule", "door_open", "handshake", "my_location", "directions_walk", "search", "close"} <= site.icons(js)
    assert len(re.findall(r"/\*__SPRING__\*/", js)) == 1
