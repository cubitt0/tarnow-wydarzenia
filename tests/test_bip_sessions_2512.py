"""Council sessions from the public bulletin (sources/bip.py, 25.12.2026)."""

from datetime import date
from types import SimpleNamespace

import pytest

from tarnow_events.config import SourceConfig
from tarnow_events.sources.bip import BipSessionsSource

NOTICE = """<h2>XLIV zwyczajna sesja Rady Miejskiej w Tarnowie 17 grudnia 2026 r.</h2>
<p>Przewodnicząca Rady Miejskiej w Tarnowie informuje, że XLIV zwyczajna sesja Rady Miejskiej w&nbsp;Tarnowie odbędzie się</p>
<p><strong>{when}</strong><sup><strong>00</strong></sup></p><p>w Sali Lustrzanej przy ul. Wałowej 10 w Tarnowie</p>
<p>Obrady będą transmitowane na stronie<a href="https://tarnow.esesja.pl/"> </a><a href="http://tarnow.esesja.pl">tarnow.esesja.pl</a></p>
<p><strong>Proponowany porządek obrad:</strong></p><ol><li><p>Otwarcie obrad.</p></li>
<li><p>Uchwała budżetowa na rok 2027 – <strong>podjęcie uchwały</strong>.</p></li></ol><p>Materiały sesyjne</p>"""
TITLE = "XLIV zwyczajna sesja Rady Miejskiej w Tarnowie 17 grudnia 2026 r."


def _source():
    cfg = SourceConfig(id="rada", name="Rada", type="bip_sessions", town="Tarnów",
                       location={"name": "Sala Lustrzana", "address": "ul. Wałowa 10"}, options={"menu": 1},
                       url="https://bip.malopolska.pl/umtarnow,m,1,sesje-rady.html")
    return BipSessionsSource(cfg, SimpleNamespace(days_back=1, days_ahead=180))


@pytest.mark.parametrize("when, start", [
    ("17 grudnia 2026 r. o godz. 10", "2026-12-17T10:00"),
    ("17 grudnia 2026 r. o godz. 9", "2026-12-17T09:00"),
    ("18 grudnia 2026 r. o godz. 10", "2026-12-18T10:00"),  # moved: the notice is corrected, the title is not
])
def test_a_session(when, start):
    ev = _source().session(TITLE, NOTICE.format(when=when), "https://bip.malopolska.pl/umtarnow,a,1,x.html")
    assert ev.start.isoformat()[:16] == start and not ev.all_day
    assert ev.title == "XLIV zwyczajna sesja Rady Miejskiej w Tarnowie"
    assert (ev.location_name, ev.address) == ("Sala Lustrzana", "ul. Wałowa 10")
    assert "Transmisja: https://tarnow.esesja.pl" in ev.description
    assert "- Uchwała budżetowa na rok 2027" in ev.description
    assert "Materiały" not in ev.description


def test_without_an_hour_it_is_all_day():
    ev = _source().session(TITLE, "<p>Porządek obrad: </p>", "https://bip.malopolska.pl/x")
    assert ev.all_day and ev.start.date() == date(2026, 12, 17)
    assert _source().session("Sesja Rady Miejskiej", "<p>wkrótce</p>", "https://bip.malopolska.pl/x") is None


def test_another_hall_is_kept():
    notice = NOTICE.replace("Sali Lustrzanej przy ul. Wałowej 10", "Sali Koncertowej przy ul. Lippóczy'ego 4")
    ev = _source().session(TITLE, notice.format(when="17 grudnia 2026 r. o godz. 10"), "https://bip.malopolska.pl/x")
    assert ev.location_name == "Sali Koncertowej" and ev.address.endswith("4")
