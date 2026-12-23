"""23.12.2026: an exhibition of several days at a museum, gallery, culture centre, library or school says in "Kiedy" that on holidays (Wigilia,
Sylwester, Easter, 11 November…) the place may be closed, and asks to check the announcements on the place's own site."""

import json
import shutil
import subprocess
from datetime import datetime, timedelta

import pytest

from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.places import holiday_note
from tarnow_events.seo import _calendar_block, when_box
from tarnow_events.venues import BY_KEY


def ev(name=None, cats=("wystawy",), days=120):
    s = datetime(2026, 12, 16, 10, tzinfo=TZ)
    return Event(title="Wystawa", start=s, end=s + timedelta(days=days), location_name=name, town="Tarnów",
                 categories=list(cats), source=SourceRef("s", "S", "https://s.pl/x"))


def test_which_exhibitions_get_the_note():
    assert holiday_note(ev("Muzeum Historii Tarnowa i Regionu"), BY_KEY["muzeum-historii"])
    assert holiday_note(ev("BWA"), BY_KEY["bwa"])
    assert holiday_note(ev("Galeria „Kwintesencja”"))  # any place of the kind "muzeum"
    assert holiday_note(ev("Centrum Sztuki Mościce"), BY_KEY["csm"])  # a culture centre (Red Gallery)
    assert holiday_note(ev("MCA"), BY_KEY["mca"])  # marked: its name does not say
    assert holiday_note(ev("Biblioteka Pedagogiczna"))  # "Wajda. Uniwersum"
    assert holiday_note(ev("Państwowe Liceum Sztuk Plastycznych w Tarnowie"))
    assert not holiday_note(ev("Klasztor OO. Bernardynów"))  # a living nativity scene is the holiday itself
    assert not holiday_note(ev("Galeria Tarnovia"), BY_KEY["tarnovia"])  # a shopping centre
    assert not holiday_note(ev("Muzeum Etnograficzne", cats=("spotkania",)), BY_KEY["muzeum-etnograficzne"])
    assert not holiday_note(ev("Rynek w Gorlicach"))


def test_the_page_has_its_line_only_for_several_days():
    assert '<div class="hline" hidden>' in when_box(ev("BWA"), "wystawy", True)
    assert "hline" not in when_box(ev("BWA"), "wystawy", False)
    one_day = Event(title="Wernisaż", start=datetime(2026, 12, 18, 18, tzinfo=TZ), location_name="BWA", categories=["wystawy"],
                    source=SourceRef("s", "S", "https://s.pl/x"))
    assert "hline" not in when_box(one_day, "wystawy", True)


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_holiday_note_text():
    js = _calendar_block("// WHEN-JS-START", "// WHEN-JS-END")
    cases = [("2026-12-16", "2027-04-30", "2026-12-23"), ("2026-12-16", "2027-04-30", "2026-12-24"),
             ("2026-12-16", "2026-12-25", "2026-12-20"), ("2026-12-16", "2027-04-30", "2027-01-10"),
             ("2027-03-01", "2027-04-30", "2027-03-20"), ("2026-11-01", "2026-11-30", "2026-11-05"),
             ("2027-01-10", "2027-02-10", "2026-12-23"), ("2027-05-01", "2027-06-30", "2027-05-12")]
    out = subprocess.run(["node", "-e", js + f"\nconsole.log(JSON.stringify({json.dumps(cases)}.map(c => holidayNote(...c))))"],
                         capture_output=True, text=True, check=True).stdout
    got = [n.split("<span>", 1)[1] if n else "" for n in json.loads(out)]
    check = " Sprawdź komunikaty na stronie obiektu.</span>"
    assert got[0] == "<b>24–26 gru, 31 gru – 1 sty, 6 sty</b>: w święta obiekt może być nieczynny." + check
    assert got[1] == "<b>Dziś Wigilia</b> – obiekt może być nieczynny." + check
    assert got[2] == "<b>24–25 gru</b>: w święta obiekt może być nieczynny." + check  # it ends on the 25th
    assert got[3] == ""  # nothing in the next two weeks
    assert got[4] == "<b>27–29 mar</b>: w święta obiekt może być nieczynny." + check  # Easter 2027 is on 28 March
    assert got[5] == "<b>11 lis</b>: w święto obiekt może być nieczynny." + check
    assert got[6] == ""  # it has not begun within the two weeks
    assert got[7] == "<b>16 maja</b>: w święto obiekt może być nieczynny." + check  # Pentecost
