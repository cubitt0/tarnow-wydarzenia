from datetime import datetime

import pytest

from tarnow_events import sheet
from tarnow_events.config import Settings, SourceConfig
from tarnow_events.models import TZ
from tarnow_events.sources import REGISTRY
from tarnow_events.sources.private_sheet import PrivateSheetSource

OWNER = "owner@example.test"
BASE = "https://tarnow-wydarzenia.pl"


def settings(tmp_path, csv="https://docs.google.com/spreadsheets/d/e/2PACX-x/pub?output=csv", owner=OWNER):
    return Settings(root=tmp_path, out_dir=tmp_path / "public", cache_dir=tmp_path / "cache",
                    sources_file=tmp_path / "s.yaml", gemini_api_key=None, gemini_models=[], ai_max_calls=0,
                    ai_daily_limit=0, radius_km=50, days_back=7, days_ahead=365, public_base_url=BASE,
                    private_events_csv=csv, owner_email=owner)


def source(tmp_path, **kw):
    cfg = SourceConfig(id="redakcja", name="Wydarzenia Tarnów", type="private_sheet", url=f"{BASE}/",
                       group="miasto", category="inne", priority=100,
                       options={"ai_description": False, "hidden": True})
    return PrivateSheetSource(cfg, settings(tmp_path, **kw))


def row(**cells):
    base = {"Sygnatura czasowa": "9.12.2026 10:00:00", "Adres e-mail": OWNER, "Tytuł": "Koncert",
            "Data": "20.12.2026", "Godzina": "19:00:00", "Miejsce": "Bema 20", "Miejscowość": "Tarnów"}
    return {**base, **cells}


@pytest.fixture
def sheet_rows(monkeypatch):
    rows: list[dict] = []
    monkeypatch.setattr(sheet, "fetch_rows", lambda url, what: rows)
    return rows


def test_registered():
    assert REGISTRY["private_sheet"] is PrivateSheetSource


def test_timed_event_with_everything(tmp_path, sheet_rows):
    sheet_rows.append(row(**{
        "Godzina zakończenia": "21:30:00", "Adres": "ul. Bema 20", "Opis": "Opis testowy.", "Cena": "20 zł",
        "Kategoria": "Koncerty i muzyka", "Dodatkowe kategorie": "Dzieci i rodzina",
        "Link do biletów": "https://bilety.pl/1", "Strona organizatora": "https://org.pl/koncert",
        "Zdjęcia": "https://drive.google.com/open?id=A1, https://drive.google.com/open?id=B2",
    }))
    [ev] = source(tmp_path).fetch()
    assert ev.title == "Koncert" and not ev.all_day
    assert ev.start == datetime(2026, 12, 20, 19, tzinfo=TZ) and ev.end == datetime(2026, 12, 20, 21, 30, tzinfo=TZ)
    assert (ev.location_name, ev.address, ev.town) == ("Bema 20", "ul. Bema 20", "Tarnów")
    assert ev.categories == ["koncerty", "dzieci"] and ev.price == "20 zł" and ev.priority == 100
    assert ev.tickets == "https://bilety.pl/1"
    assert ev.source.url == "https://org.pl/koncert" and ev.source.source_id == "redakcja"
    assert ev.image == "https://drive.google.com/uc?export=download&id=A1"
    assert ev.images == ["https://drive.google.com/uc?export=download&id=B2"]


def test_all_day_without_time_and_default_category(tmp_path, sheet_rows):
    sheet_rows.append(row(Godzina=""))
    [ev] = source(tmp_path).fetch()
    assert ev.all_day and ev.start == datetime(2026, 12, 20, tzinfo=TZ) and ev.end is None
    assert ev.categories == ["inne"]


def test_multi_day_timed_event_ends_at_start_time(tmp_path, sheet_rows):
    sheet_rows.append(row(**{"Data zakończenia": "22.12.2026"}))
    [ev] = source(tmp_path).fetch()
    assert ev.end == datetime(2026, 12, 22, 19, tzinfo=TZ)


def test_end_time_past_midnight(tmp_path, sheet_rows):
    sheet_rows.append(row(Godzina="22:00", **{"Godzina zakończenia": "02:00"}))
    [ev] = source(tmp_path).fetch()
    assert ev.end == datetime(2026, 12, 21, 2, tzinfo=TZ)


def test_without_organiser_page_the_source_is_our_front_page(tmp_path, sheet_rows):
    sheet_rows.append(row())
    [ev] = source(tmp_path).fetch()
    assert ev.source.url == f"{BASE}/"


def test_other_email_removed_cancelled_and_incomplete_rows(tmp_path, sheet_rows, caplog):
    sheet_rows.extend([
        row(**{"Adres e-mail": "someone@example.test", "Tytuł": "Obcy"}),
        row(**{"Tytuł": "Usunięty", "Usuń z kalendarza": "Tak"}),
        row(**{"Tytuł": "Odwołany", "Odwołane": "Tak"}),
        row(**{"Tytuł": "Bez miejsca", "Miejsce": ""}),
    ])
    caplog.set_level("WARNING")
    evs = list(source(tmp_path).fetch())
    assert [(e.title, e.cancelled) for e in evs] == [("Odwołany", True)]
    assert "wiersz 5" in caplog.text  # the owner's row number in the Sheet (header is row 1)


def test_unset_secret_gives_no_events(tmp_path, monkeypatch):
    monkeypatch.setattr(sheet, "fetch_rows", lambda url, what: pytest.fail("must not read"))
    assert list(source(tmp_path, csv=None).fetch()) == []


def test_unset_owner_accepts_nothing(tmp_path, sheet_rows):
    sheet_rows.append(row())
    assert list(source(tmp_path, owner=None).fetch()) == []
