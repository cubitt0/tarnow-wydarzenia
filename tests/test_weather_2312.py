"""23.12.2026: the weather line under "Kiedy" (design/pogoda, variant A, user's choice): fetched in the browser from
Open-Meteo; a trip shows its meeting point at departure and where it goes (trips.py); further off than WX.HORIZON
days a dashed "Prognoza pogody pojawi się ok. …"; past events nothing; no "wstępna" tag."""

import json
import shutil
import subprocess
from datetime import datetime, timedelta
from html import unescape
from pathlib import Path

import pytest

from tarnow_events import trips
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.seo import _calendar_block, when_box

KAPLANOWKA = (50.02691, 20.99693)


def trip(title="Kulig w Regietowie", text="Kulig po Regietowie, ognisko w Karczmie Huculanka.", day=10):
    s = datetime(2027, 1, day, 7, tzinfo=TZ)
    return Event(title=title, start=s, end=s + timedelta(hours=10), location_name="Stara Kapłanówka", town="Tarnów",
                 lat=KAPLANOWKA[0], lon=KAPLANOWKA[1], categories=["wycieczki"], description=text,
                 source_texts=[("pttk", "PTTK", text)], source=SourceRef("pttk", "PTTK", "https://pttk.pl/x"))


class FakeAI:
    def __init__(self, tmp: Path, answer):
        self.cache_dir, self.enabled, self.answer, self.asked = tmp, True, answer, []

    def aud_budget_left(self):
        return True

    def classify(self, prompt, schema):
        self.asked.append(prompt)
        return self.answer


def test_destination_is_the_geocoders_town_when_it_agrees_else_the_ais():
    cache = {"geo|Regietów|PL": [[49.5466, 21.1813]], "geo|Vrbov|SK": [[48.0, 17.0], [49.0866, 20.4282]]}
    e = trip()
    got = trips.normalize({"places": [{"name": "Regietów", "country": "PL", "lat": 49.55, "lon": 21.19},
                                      {"name": "Vrbov", "country": "SK", "lat": 49.09, "lon": 20.43},
                                      {"name": "Koninki", "country": "PL", "lat": 49.585, "lon": 20.17}]}, e, cache, [False])
    assert got == [["Regietów", 49.547, 21.181], ["Vrbov", 49.087, 20.428], ["Koninki", 49.585, 20.17]]  # Koninki: AI's point


def test_a_destination_by_the_meeting_point_is_none_and_bad_points_are_dropped():
    e = trip(title="Rajd ze zniczem")
    got = trips.normalize({"places": [{"name": "Tarnów", "country": "PL", "lat": 50.012, "lon": 20.986},
                                      {"name": "Nigdzie", "country": "PL", "lat": 200, "lon": 20},
                                      {"name": "", "country": "PL", "lat": 49.5, "lon": 21}]}, e, {}, [False])
    assert got == []


def test_find_destinations_asks_once_and_keeps_the_answer(tmp_path):
    a, b = trip(), trip(day=16)  # the same trip on two days: one question
    ai = FakeAI(tmp_path, {"items": [{"id": "0", "places": [{"name": "Regietów", "country": "PL", "lat": 49.547, "lon": 21.181}]}]})
    now = datetime(2026, 12, 23, tzinfo=TZ)
    stats = trips.find_destinations([a, b], ai, now, online=False)
    assert a.destinations == b.destinations == [["Regietów", 49.547, 21.181]]
    assert stats["trips_new"] == 1 and len(ai.asked) == 1 and "Zbiórka: Stara Kapłanówka" in ai.asked[0]
    c = trip()
    trips.find_destinations([c], FakeAI(tmp_path, None), now, online=False)  # from the cache, nothing asked
    assert c.destinations == [["Regietów", 49.547, 21.181]]


def test_kiedy_carries_the_place_and_a_trips_destinations():
    e = trip()
    e.destinations = [["Regietów", 49.547, 21.181]]
    html = when_box(e, "wycieczki")
    assert 'data-geo="50.0269,20.9969"' in html and 'data-mt="Tarnów"' in html
    td = unescape(html.split('data-td="', 1)[1].split('"', 1)[0])
    assert json.loads(td) == [["Regietów", 49.547, 21.181]]
    e.destinations = None
    assert "data-td" not in when_box(e, "wycieczki") and "data-geo" in when_box(e, "wycieczki")
    e.lat = e.lon = None
    assert "data-geo" not in when_box(e, "wycieczki")


def _forecast(start_day: str, days: int = 16) -> dict:
    """A made-up Open-Meteo answer: local hours from start_day, 3° at night, 8° by day, snow at 19:00."""
    d0 = datetime.fromisoformat(start_day)
    hours = [d0 + timedelta(hours=i) for i in range(days * 24)]
    return {"hourly": {"time": [h.strftime("%Y-%m-%dT%H:%M") for h in hours],
                       "temperature_2m": [8 if 10 <= h.hour <= 16 else 3 for h in hours],
                       "apparent_temperature": [5 if 10 <= h.hour <= 16 else -1 for h in hours],
                       "precipitation_probability": [60 if h.hour == 19 else 10 for h in hours],
                       "weather_code": [73 if h.hour == 19 else 2 for h in hours],
                       "wind_speed_10m": [12] * len(hours), "wind_gusts_10m": [30] * len(hours),
                       "is_day": [int(8 <= h.hour <= 15) for h in hours]},
            "daily": {"time": [(d0 + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)],
                      "weather_code": [3] * days, "temperature_2m_max": [8] * days, "temperature_2m_min": [-2] * days,
                      "precipitation_probability_max": [20] * days, "wind_speed_10m_max": [15] * days}}


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_the_weather_model_and_line():
    js = _calendar_block("// WHEN-JS-START", "// WHEN-JS-END")
    ms = lambda y, m, d, h: int(datetime(y, m, d, h, tzinfo=TZ).timestamp() * 1000)
    fc = _forecast("2026-12-23T00:00")
    cases = {
        # 18:00–21:00 on the 28th: three hours, snow at 19:00 is the worst; night; feels-like at the start
        "evening": {"s": ms(2026, 12, 28, 18), "e": ms(2026, 12, 28, 21), "sk": "2026-12-28", "ek": "2026-12-28", "ad": False},
        "allday": {"s": ms(2026, 12, 28, 0), "e": ms(2026, 12, 28, 23), "sk": "2026-12-28", "ek": "2026-12-28", "ad": True},
        "days": {"s": ms(2026, 12, 28, 0), "e": ms(2026, 12, 31, 0), "sk": "2026-12-28", "ek": "2026-12-30", "ad": True},
        "far": {"s": ms(2027, 1, 10, 7), "e": ms(2027, 1, 10, 17), "sk": "2027-01-10", "ek": "2027-01-10", "ad": False},
        "past": {"s": ms(2026, 12, 20, 7), "e": ms(2026, 12, 20, 17), "sk": "2026-12-20", "ek": "2026-12-20", "ad": False},
    }
    prog = (js + f"\nconst fc = {json.dumps(fc)}, out = {{}};\n"
            f"for (const [k, o] of Object.entries({json.dumps(cases)})) out[k] = WX.model(fc, {{...o, today: '2026-12-23'}});\n"
            "out.line = WX.line([{m: out.evening}]); out.trip = WX.line([{who: 'Zbiórka', where: 'Tarnów, o 7:00', m: out.evening}, {who: 'Cel', where: 'Regietów, w dzień', m: out.allday}]);\n"
            "out.daysLine = WX.line([{m: out.days}]); out.none = WX.line([{m: out.past}]);\n"
            "console.log(JSON.stringify(out))")
    out = json.loads(subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True).stdout)
    ev = out["evening"]["x"]
    assert out["evening"]["kind"] == "hour" and ev["code"] == 73 and ev["day"] == 0 and ev["pp"] == 60 and ev["feels"] == -1
    assert out["allday"]["x"]["lo"] == out["allday"]["x"]["hi"] == 8 and out["allday"]["x"]["feels"] == 5  # daytime only
    assert [d["k"] for d in out["days"]["days"]] == ["2026-12-28", "2026-12-29", "2026-12-30"]
    assert out["far"] == {"kind": "far", "from": "2026-12-27"} and out["past"] == {"kind": "past"}
    line = out["line"]
    assert "Śnieg" in line and "odczuwalna −1°" in line and "60%" in line and "12 km/h" in line and "porywach 30" in line
    assert "wstępna" not in line and "wstępna" not in out["trip"]
    assert "Zbiórka<span> · Tarnów, o 7:00" in out["trip"] and "Cel<span> · Regietów, w dzień" in out["trip"]
    assert out["daysLine"].count('class="wxl-day"') == 3 and out["none"] == ""


@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_every_weather_code_has_words_and_an_icon():
    js = _calendar_block("// WHEN-JS-START", "// WHEN-JS-END")
    prog = js + ("\nconst c=[0,1,2,3,45,48,51,53,55,56,57,61,63,65,66,67,71,73,75,77,80,81,82,85,86,95,96,99];"
                 "console.log(JSON.stringify(c.map(x=>[!!WX.TXT[x], WX.icon(x,1).includes('<svg'), WX.icon(x,0).length>100])))")
    out = json.loads(subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True).stdout)
    assert all(all(r) for r in out)
