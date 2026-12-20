"""Handball from the federation's API: home matches of our teams, with the club's hall."""

from types import SimpleNamespace

from tarnow_events.config import Settings, SourceConfig
from tarnow_events.sources import sport
from tarnow_events.sources.sport import ZprpSource

SEASONS = {"1": {"ID_sezon": "195", "Stan": "1"}, "2": {"ID_sezon": "194", "Stan": "0"}}


def match(home, away, comp, when):
    return {"ID_zespoly_gosp_ZespolNazwa": home, "ID_zespoly_gosc_ZespolNazwa": away, "RozgrywkiNazwa": comp,
            "data_fakt": when, "IdRozgrywki": "12015", "Nazwa": "Kolejka 14", "wycofany": "0"}


SCHEDULE = {
    "1": match("EMES Handball Pałac Tarnów", "Zagłębie Handball Team Sosnowiec", "I Liga Mężczyzn Grupa D", "2026-12-19 16:00:00"),
    "2": match("MKS Pałac Młodzieży Tarnów", "UMKS PMOS Chrzanów", "Małopolska Liga Juniorów Młodszych", "2026-12-12 10:45:00"),
    "3": match("Gwardia Opole", "EMES Handball Pałac Tarnów", "I Liga Mężczyzn Grupa D", "2026-12-13 18:00:00"),
}


def test_home_matches_with_the_clubs_hall(monkeypatch, tmp_path):
    def fake_get(url, params=None, **kw):
        return SimpleNamespace(json=lambda: SEASONS if "sezony" in url else SCHEDULE)

    monkeypatch.setattr(sport.http, "get", fake_get)
    cfg = SourceConfig(id="zprp", name="ZPRP", type="zprp", url="http://rozgrywki.zprp.pl/api/pokaz_terminarz.php",
                       options={"skip_competitions": "(?i)junior",
                                "home_teams": {"Handball Pałac Tarnów": {"name": "Arena Jaskółka Tarnów", "town": "Tarnów"},
                                               "Pałac Młodzieży Tarnów": {"name": "Hala PM", "town": "Tarnów"}}})
    evs = list(ZprpSource(cfg, Settings.from_env()).fetch())
    assert [(e.title, e.start.strftime("%d.%m %H:%M"), e.location_name) for e in evs] == [
        ("EMES Handball Pałac Tarnów – Zagłębie Handball Team Sosnowiec (I Liga Mężczyzn Grupa D)", "19.12 16:00",
         "Arena Jaskółka Tarnów")]


def test_a_match_without_its_hour_is_a_day_not_midnight(monkeypatch):
    schedule = {"1": match("Handball Stal Mielec", "NETLAND MKS Kalisz", "LOTTO Superliga", "2027-02-13 00:00:00")}
    monkeypatch.setattr(sport.http, "get",
                        lambda url, params=None, **kw: SimpleNamespace(json=lambda: SEASONS if "sezony" in url else schedule))
    cfg = SourceConfig(id="zprp", name="ZPRP", type="zprp", url="http://rozgrywki.zprp.pl/api/pokaz_terminarz.php",
                       options={"home_teams": {"Stal Mielec": {"name": "Hala MOSiR Mielec", "town": "Mielec"}}})
    [ev] = list(ZprpSource(cfg, Settings.from_env()).fetch())
    assert ev.all_day and ev.start.strftime("%d.%m") == "13.02"
