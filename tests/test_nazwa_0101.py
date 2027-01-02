"""The site's name in the header: the everyday drawing on every page, another name on special days (web/nazwa.js, nazwa.py)."""
import json
import re
import shutil
import subprocess
from datetime import date, datetime

import pytest

from tarnow_events import nawigacja, nazwa, seo
from tarnow_events.models import TZ, Event, SourceRef

WEB = nazwa.WEB


def names(*days: str) -> list:
    if not shutil.which("node"):
        pytest.skip("no node here")
    code = f"const n=require({json.dumps(str(WEB / 'nazwa.js'))});console.log(JSON.stringify({json.dumps(days)}.map(d=>n.name(d))))"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


def test_days_that_move():
    got = names("2027-01-31", "2027-02-04", "2027-03-28", "2027-04-17", "2027-06-25", "2027-09-13", "2028-09-12", "2027-10-01", "2027-10-31")
    assert [n and n[0] for n in got] == ["serce", "paczek", "pisanka", "cyrk", "slonce", "piksele", "piksele", "usmiech", "zegar"]


def test_ordinary_and_quiet_days_keep_the_everyday_name():
    # Good Friday 2027 and, in 2033, one on World Art Day; 14 June, 1 September; days the owner left out
    assert names("2027-01-02", "2027-03-26", "2033-04-15", "2027-06-14", "2027-09-01", "2027-02-21", "2027-10-30", "2027-11-26") == [None] * 8


def test_two_on_one_day():
    assert names("2028-04-15")[0][0] == "sztuka"  # also the third Saturday of April
    assert names("2032-03-28", "2016-03-27")[1] == ["pisanka", "Wielkanoc"]  # also Theatre Day


def test_every_day_has_its_drawing():
    drawn = set(re.findall(r'^  (\w+): \{"h"', (WEB / "nazwy.js").read_text(encoding="utf-8"), re.M))
    used = set(re.findall(r'\], "(\w+)", "|, "(\w+)", "[^"]+"\],', (WEB / "nazwa.js").read_text(encoding="utf-8")))
    used = {a or b for a, b in used}
    assert len(used) > 30 and used | {"pinezka", "glosowanie"} == drawn


def test_on_every_page():
    pages = [nawigacja.fill((WEB / f).read_text(encoding="utf-8")) for f in
             ("ceny.html", "informacja.html", "parkowanie.html", "powstaje.html", "rada.html", "sprawy/strona.html", "utrudnienia.html", "wybory.html")]
    pages += [seo._page("https://x.pl", "404.html", "t", "d", "b", noindex=True), nawigacja.filled((WEB / "kalendarz.html").read_text(encoding="utf-8"))]
    for page in pages:
        assert page.count('class="nz-n"') == 2 and page.count(">Tarnów – wydarzenia</span>") == 2  # the header and the phones' menu
        assert page.count(f'src="/nazwa.js?v={nazwa.version()}"') == 1 and "__NAME__" not in page and "<!-- NAME -->" not in page
    assert ".nz-w" in nawigacja.css()


def test_files(tmp_path):
    def ev(cat, day):
        return Event(uid=cat + str(day), title="x", start=datetime(2027, 3, day, 18, tzinfo=TZ), source=SourceRef("s", "S", "https://x.pl"), categories=[cat])
    nazwa.write(tmp_path, ["2027-10-10"], [ev("koncerty", 21), ev("koncerty", 21), ev("sport", 21), ev("kino", 22)], date(2027, 1, 1))
    js = (tmp_path / "nazwa.js").read_text()
    assert 'VOTES = ["2027-10-10"]' in js and js.count("flex:") >= 2 and "flex:2" in js and "/*KOLORY*/" not in js
    assert nazwa.colours([ev("sport", 21)], date(2027, 3, 22)) == ""  # the next one is in 2028
