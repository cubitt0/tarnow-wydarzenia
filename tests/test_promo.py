from datetime import date, datetime, time, timedelta

import pytest

from tarnow_events import promo, sheet
from tarnow_events.config import Settings
from tarnow_events.models import TZ, Event, SourceRef

OWNER = "owner@example.test"
BASE = "https://tarnow-wydarzenia.pl"
TODAY = date(2026, 12, 9)
PATH = "wydarzenie/2026-12-20/koncert/"


def settings(tmp_path, csv="https://docs.google.com/x/pub?output=csv"):
    return Settings(root=tmp_path, out_dir=tmp_path / "out", cache_dir=tmp_path / "cache",
                    sources_file=tmp_path / "s.yaml", gemini_api_key=None, gemini_models=[], ai_max_calls=0,
                    ai_daily_limit=0, radius_km=50, days_back=7, days_ahead=365, public_base_url=BASE,
                    promo_csv=csv, owner_email=OWNER)


def event(uid="u1", title="Koncert", start=datetime(2026, 12, 20, 19, tzinfo=TZ), **kw):
    e = Event(title, start, SourceRef("teatr", "Teatr", "https://teatr.pl/koncert"), **kw)
    e.uid = uid
    e.categories = kw.get("categories") or ["koncerty"]
    return e


ARCHIVE = {"u1": {"path": PATH, "old": ["wydarzenie/2026-12-19/koncert/"]},
           "u2": {"path": "wydarzenie/2026-12-21/inne/", "old": []}}


def row(**cells):
    base = {"Adres e-mail": OWNER, "Wydarzenie": f"{BASE}/{PATH}", "Początek promocji": "9.12.2026",
            "Koniec promocji": "20.12.2026"}
    return {**base, **cells}


@pytest.fixture
def rows(monkeypatch):
    out: list[dict] = []
    monkeypatch.setattr(sheet, "fetch_rows", lambda url, what: out)
    return out


def read(tmp_path, events):
    return promo.read(settings(tmp_path), ARCHIVE, events)


# --- links ---

def test_link_by_current_path_any_host(tmp_path, rows):
    rows.append(row(Wydarzenie=f"http://localhost:8090/{PATH.rstrip('/')}"))
    [p], problems = read(tmp_path, [event()])
    assert p.uid == "u1" and p.path == PATH and problems == []


def test_link_by_an_old_path(tmp_path, rows):
    rows.append(row(Wydarzenie=f"{BASE}/wydarzenie/2026-12-19/koncert/"))
    [p], _ = read(tmp_path, [event()])
    assert p.uid == "u1"


def test_unknown_link_and_unpublished_event_are_skipped(tmp_path, rows):
    rows.extend([row(Wydarzenie=f"{BASE}/wydarzenie/2026-01-01/nic/"), row(Wydarzenie=f"{BASE}/wydarzenie/2026-12-21/inne/")])
    promos, problems = read(tmp_path, [event()])  # u2 is archived but not published today
    assert promos == [] and len(problems) == 2 and "wiersz 2" in problems[0] and "wiersz 3" in problems[1]


def test_rows_from_others_are_ignored(tmp_path, rows):
    rows.append(row(**{"Adres e-mail": "someone@example.test"}))
    assert read(tmp_path, [event()]) == ([], [])


def test_no_secret_reads_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(sheet, "fetch_rows", lambda url, what: pytest.fail("must not read"))
    assert promo.read(settings(tmp_path, csv=None), ARCHIVE, [event()]) == ([], [])


def test_unreadable_sheet_is_a_problem_not_a_crash(tmp_path, monkeypatch):
    def boom(url, what):
        raise sheet.SheetError(f"{what}: arkusz nieczytelny (ConnectError)")
    monkeypatch.setattr(sheet, "fetch_rows", boom)
    assert promo.read(settings(tmp_path), ARCHIVE, [event()]) == ([], ["promocje: arkusz nieczytelny (ConnectError)"])


# --- days ---

def test_both_days_are_required_and_ordered(tmp_path, rows):
    rows.extend([row(**{"Koniec promocji": ""}), row(**{"Początek promocji": "21.12.2026"})])
    promos, problems = read(tmp_path, [event()])
    assert promos == [] and "brak daty" in problems[0] and "przed początkiem" in problems[1]


def test_live_window():
    def p(start, end, off=False):
        return promo.Promo("u1", start, end, off=off)
    assert promo.live([p(TODAY + timedelta(days=2), TODAY + timedelta(days=5))], TODAY) == []
    assert len(promo.live([p(TODAY + timedelta(days=1), TODAY + timedelta(days=5))], TODAY)) == 1
    assert promo.live([p(TODAY - timedelta(days=5), TODAY - timedelta(days=1))], TODAY) == []
    assert promo.live([p(TODAY, TODAY, off=True)], TODAY) == []


def test_live_order():
    a, b = promo.Promo("a", TODAY, TODAY, order=2), promo.Promo("b", TODAY, TODAY, order=1)
    assert [p.uid for p in promo.live([a, b], TODAY)] == ["b", "a"]


def test_switched_off_and_out_of_days_rows_still_correct_the_event(tmp_path, rows):
    rows.append(row(**{"Początek promocji": "1.03.2027", "Koniec promocji": "2.03.2027", "Wyłącz": "Tak",
                       "Cena": "99 zł"}))
    e = event()
    promos, _ = read(tmp_path, [e])
    promo.apply_fixes(promos, [e], lambda ev: 0.0)
    assert promos[0].off and e.price == "99 zł" and promo.live(promos, TODAY) == []


# --- corrections ---

def fixed(tmp_path, rows, e=None, relocate=lambda ev: 0.0, **cells):
    e = e or event()
    rows.append(row(**cells))
    promos, _ = read(tmp_path, [e])
    promo.apply_fixes(promos, [e], relocate)
    return e, promos[0]


def test_empty_fix_changes_nothing(tmp_path, rows):
    e, p = fixed(tmp_path, rows)
    assert (e.title, e.start, e.end, e.categories) == ("Koncert", datetime(2026, 12, 20, 19, tzinfo=TZ), None, ["koncerty"])
    assert p.changes == []


def test_new_time_keeps_the_date(tmp_path, rows):
    e, p = fixed(tmp_path, rows, Godzina="20:30:00")
    assert e.start == datetime(2026, 12, 20, 20, 30, tzinfo=TZ) and not e.all_day
    assert p.changes == ["termin: 20.12.2026 19:00 → 20.12.2026 20:30"]


def test_new_date_keeps_the_time_and_the_length(tmp_path, rows):
    e = event(end=datetime(2026, 12, 20, 21, tzinfo=TZ))
    e, _ = fixed(tmp_path, rows, e=e, Data="22.12.2026")
    assert e.start == datetime(2026, 12, 22, 19, tzinfo=TZ) and e.end == datetime(2026, 12, 22, 21, tzinfo=TZ)


def test_all_day(tmp_path, rows):
    e, _ = fixed(tmp_path, rows, **{"Cały dzień": "Tak"})
    assert e.all_day and e.start == datetime(2026, 12, 20, tzinfo=TZ)


def test_end_before_start_is_ignored_with_a_warning(tmp_path, rows):
    e, p = fixed(tmp_path, rows, **{"Data zakończenia": "18.12.2026"})
    assert e.end is None and any("nie jest po początku" in w for w in p.warnings)


def test_new_place_clears_the_old_address_and_is_located(tmp_path, rows):
    e = event(location_name="Teatr", address="ul. Mickiewicza 4", town="Tarnów", lat=50.0, lon=20.9)
    calls = []

    def relocate(ev):
        calls.append((ev.location_name, ev.address, ev.lat))
        return None
    e, p = fixed(tmp_path, rows, e=e, relocate=relocate, Miejsce="Bazar")
    assert calls == [("Bazar", None, None)] and (e.location_name, e.address, e.town) == ("Bazar", None, "Tarnów")
    assert any("na mapie" in w for w in p.warnings)


def test_far_place_warns(tmp_path, rows):
    _, p = fixed(tmp_path, rows, relocate=lambda ev: 80.0, Miejscowość="Kraków")
    assert any("80 km" in w for w in p.warnings)


def test_main_category_replaces_extra_alone_adds(tmp_path, rows):
    e, _ = fixed(tmp_path, rows, Kategoria="Sport i rekreacja", **{"Dodatkowe kategorie": "Dzieci i rodzina"})
    assert e.categories == ["sport", "dzieci"]
    rows.clear()
    e, _ = fixed(tmp_path, rows, **{"Dodatkowe kategorie": "Dzieci i rodzina"})
    assert e.categories == ["koncerty", "dzieci"]


def test_description_title_price_tickets_and_organiser(tmp_path, rows):
    e = event()
    e.desc_more = True
    e, p = fixed(tmp_path, rows, e=e, Opis="Nowy opis.", Tytuł="Wielki koncert", Cena="40 zł",
                 **{"Link do biletów": "https://bilety.pl/k", "Strona organizatora": "https://org.pl/k"})
    assert (e.title, e.description, e.desc_more, e.price, e.tickets) == (
        "Wielki koncert", "Nowy opis.", False, "40 zł", "https://bilety.pl/k")
    assert [r.url for r in e.all_sources()] == ["https://org.pl/k", "https://teatr.pl/koncert"]
    assert e.all_sources()[0].source_name == "Strona organizatora"
    assert len(p.changes) == 5 and not any("http" in c for c in p.changes)


# --- pictures ---

def test_pictures_replace_the_events_and_fall_back(tmp_path, rows):
    rows.append(row(**{"Linki do zdjęć": "https://x.pl/1.jpg\nhttps://x.pl/2.jpg"}))
    e = event(image="https://teatr.pl/plakat.jpg")
    promos, _ = read(tmp_path, [e])
    promo.apply_pictures(promos, [e], {"https://x.pl/1.jpg": None, "https://x.pl/2.jpg": f"{BASE}/img/b.webp"})
    assert e.image == f"{BASE}/img/b.webp" and e.images == [] and promos[0].warnings
    e2 = event(image="https://teatr.pl/plakat.jpg")
    promo.apply_pictures(promos, [e2], {"https://x.pl/1.jpg": None, "https://x.pl/2.jpg": None})
    assert e2.image == "https://teatr.pl/plakat.jpg"


# --- banner ---

def test_banner_text():
    assert promo.banner_text("Krótki tekst.") == "Krótki tekst."
    long_ = ("PTTK Oddział „Ziemi Tarnowskiej” organizuje wycieczkę dla seniorów pod hasłem „Sabat na Babiej Górze”. "
             "Uczestnicy wyjadą z Tarnowa o godz. 7:00 spod Starej Kapłanówki i wrócą wieczorem do domu.")
    assert promo.banner_text(long_).endswith("Babiej Górze”.")
    one = "Koncert odbędzie się w sali przy ul. Wałowej 10 w Tarnowie i potrwa około dwóch godzin, a po nim " * 3
    out = promo.banner_text(one)
    assert out.endswith("…") and len(out) <= promo.BANNER_CHARS + 1 and "ul." in out


def test_banner_from_own_text_else_the_description(tmp_path, rows):
    rows.append(row(**{"Tekst na baner": "Własny tekst."}))
    e = event(description="Opis wydarzenia. Drugie zdanie.")
    [p], _ = read(tmp_path, [e])
    assert p.banner == "Własny tekst."
    rows.clear()
    rows.append(row(Opis="Poprawiony opis."))
    [p], _ = read(tmp_path, [e])
    assert p.banner == "Poprawiony opis."


def test_title_warning_at_21_characters(tmp_path, rows):
    rows.append(row())
    [p], _ = read(tmp_path, [event(title="x" * 20)])
    assert not any("tytuł" in w for w in p.warnings)
    [p], _ = read(tmp_path, [event(title="x" * 21)])
    assert any("21 znaków" in w for w in p.warnings)


def test_last_row_for_an_event_wins_and_the_replaced_one_is_reported(tmp_path, rows):
    rows.extend([row(Kolejność="1"), row(Kolejność="5")])
    [p], problems = read(tmp_path, [event()])
    assert p.order == 5 and p.row == 3
    assert problems == ["wiersz 2: zastąpiony przez wiersz 3 (to samo wydarzenie); liczy się tylko ostatni wiersz wydarzenia"]


# end-only corrections keep the other half of the event's own end (review, 2026-12-09)

def test_only_end_time_keeps_a_multi_day_events_end_date(tmp_path, rows):
    e = event(start=datetime(2026, 12, 5, 10, tzinfo=TZ), end=datetime(2026, 12, 7, 18, tzinfo=TZ))
    e, _ = fixed(tmp_path, rows, e=e, **{"Godzina zakończenia": "20:00"})
    assert e.end == datetime(2026, 12, 7, 20, tzinfo=TZ)


def test_only_end_date_keeps_the_end_time(tmp_path, rows):
    e = event(end=datetime(2026, 12, 20, 21, tzinfo=TZ))
    e, _ = fixed(tmp_path, rows, e=e, **{"Data zakończenia": "21.12.2026"})
    assert e.end == datetime(2026, 12, 21, 21, tzinfo=TZ)


def test_only_end_time_on_an_all_day_event_changes_nothing(tmp_path, rows):
    e = event(start=datetime(2026, 12, 5, tzinfo=TZ), end=datetime(2026, 12, 7, tzinfo=TZ), all_day=True)
    e, _ = fixed(tmp_path, rows, e=e, **{"Godzina zakończenia": "20:00"})
    assert e.all_day and e.end == datetime(2026, 12, 7, tzinfo=TZ)


def test_end_equal_to_start_is_rejected(tmp_path, rows):
    e = event(end=datetime(2026, 12, 20, 21, tzinfo=TZ))
    e, p = fixed(tmp_path, rows, e=e, **{"Godzina zakończenia": "19:00", "Data zakończenia": "20.12.2026"})
    assert e.end == datetime(2026, 12, 20, 21, tzinfo=TZ) and any("nie jest po początku" in w for w in p.warnings)
