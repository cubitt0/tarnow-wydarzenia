from datetime import date, time

import httpx
import pytest

from tarnow_events import sheet

SECRET = "https://docs.google.com/spreadsheets/d/e/2PACX-secret/pub?gid=1&single=true&output=csv"
OWNER = "owner@example.test"


def rows(*emails):
    return [{"Sygnatura czasowa": "9.12.2026 10:00:00", "Adres e-mail": e, "Tytuł": f"T{i}"}
            for i, e in enumerate(emails)]


# --- owner filter ---

def test_owner_rows_keeps_only_the_owner_ignoring_case_and_spaces():
    out = sheet.owner_rows(rows(" Owner@Example.test ", "someone@example.test"), OWNER)
    assert [r["Tytuł"] for r in out] == ["T0"]


def test_owner_rows_english_header():
    data = [{"Timestamp": "x", "Email Address": OWNER, "Tytuł": "A"}]
    assert sheet.owner_rows(data, OWNER) == data


def test_owner_rows_without_email_column_accepts_nothing():
    assert sheet.owner_rows([{"Tytuł": "A"}], OWNER) == []


def test_owner_rows_without_owner_accepts_nothing():
    assert sheet.owner_rows(rows(OWNER), None) == []
    assert sheet.owner_rows(rows(OWNER), "") == []


# --- fetch_rows never leaks the address ---

def test_fetch_rows_parses_csv(monkeypatch):
    text = "Sygnatura czasowa,Adres e-mail,Tytuł\n9.12.2026 10:00:00,owner@example.test,\"Koncert, jazz\"\n"
    monkeypatch.setattr(sheet.http, "get", lambda url, **kw: httpx.Response(200, text=text))
    assert sheet.fetch_rows(SECRET, "test") == [
        {"Sygnatura czasowa": "9.12.2026 10:00:00", "Adres e-mail": OWNER, "Tytuł": "Koncert, jazz"}]


def test_fetch_rows_error_hides_the_address(monkeypatch, caplog):
    def boom(url, **kw):
        raise httpx.ConnectError(f"cannot reach {url}")
    monkeypatch.setattr(sheet.http, "get", boom)
    with pytest.raises(sheet.SheetError) as err:
        sheet.fetch_rows(SECRET, "prywatne wydarzenia")
    assert "prywatne wydarzenia" in str(err.value)
    assert "2PACX" not in str(err.value) and "docs.google.com" not in str(err.value)
    assert err.value.__cause__ is None and err.value.__suppress_context__
    assert "2PACX" not in caplog.text


# --- pictures ---

def test_picture_links_drive_uploads_and_pasted_links():
    uploads = "https://drive.google.com/open?id=AAA111, https://drive.google.com/open?id=BBB222"
    links = "https://example.com/plakat.jpg\njavascript:alert(1)\n\n  https://example.com/plakat.jpg  "
    assert sheet.picture_links(uploads, links) == [
        "https://drive.google.com/uc?export=download&id=AAA111",
        "https://drive.google.com/uc?export=download&id=BBB222",
        "https://example.com/plakat.jpg",
    ]


def test_picture_links_pasted_drive_share_link_and_cap():
    links = "https://drive.google.com/file/d/CCC3333333333/view?usp=sharing\n" + "\n".join(
        f"https://example.com/{i}.jpg" for i in range(9))
    out = sheet.picture_links("", links)
    assert out[0] == "https://drive.google.com/uc?export=download&id=CCC3333333333"
    assert len(out) == sheet.MAX_PICTURES


# --- dates and times ---

@pytest.mark.parametrize("text,want", [
    ("5.12.2026", date(2026, 12, 5)), ("05.12.2026", date(2026, 12, 5)), ("2026-12-05", date(2026, 12, 5)),
    ("9.12.2026 10:55:00", date(2026, 12, 9)), ("31.02.2026", None), ("jutro", None), ("", None),
])
def test_parse_date(text, want):
    assert sheet.parse_date(text) == want


@pytest.mark.parametrize("text,want", [
    ("18:00", time(18)), ("18:00:00", time(18)), ("18.00", time(18)), ("7:05", time(7, 5)),
    ("25:00", None), ("wieczorem", None), ("", None),
])
def test_parse_time(text, want):
    assert sheet.parse_time(text) == want


# --- event fields ---

def test_event_fields_empty_row_is_all_unset():
    f = sheet.event_fields({"Adres e-mail": OWNER, "Wydarzenie": "https://x.pl/"})
    assert f == sheet.EventFields()


def test_event_fields_full_row():
    row = {
        "Adres e-mail": OWNER, "Tytuł": "  Być jak Krawczyk ", "Data": "21.01.2027", "Godzina": "18:00:00",
        "Data zakończenia": "21.01.2027", "Godzina zakończenia": "19:30:00", "Cały dzień": "",
        "Miejsce": "Teatr im. L. Solskiego", "Adres": "ul. Mickiewicza 4", "Miejscowość": "Tarnów",
        "Kategoria": "Teatr, kabaret, stand-up",
        "Dodatkowe kategorie": "Teatr, kabaret, stand-up, Koncerty i muzyka, Dzieci i rodzina",
        "Opis": "Muzyczna opowieść.", "Cena": "od 53 zł",
        "Link do biletów": "https://www.bilety24.pl/teatr/1151", "Strona organizatora": "nie link",
        "Zdjęcia": "https://drive.google.com/open?id=PIC1", "Linki do zdjęć": "",
        "Odwołane": "Tak", "Usuń z kalendarza": "",
    }
    f = sheet.event_fields(row)
    assert f.title == "Być jak Krawczyk"
    assert (f.start_date, f.start_time, f.end_date, f.end_time) == (
        date(2027, 1, 21), time(18), date(2027, 1, 21), time(19, 30))
    assert not f.all_day and f.cancelled and not f.removed
    assert (f.place, f.address, f.town) == ("Teatr im. L. Solskiego", "ul. Mickiewicza 4", "Tarnów")
    assert f.category == "teatr" and f.extra_categories == ["koncerty", "dzieci"]
    assert f.tickets == "https://www.bilety24.pl/teatr/1151" and f.organiser_url is None
    assert f.pictures == ["https://drive.google.com/uc?export=download&id=PIC1"]


def test_event_fields_all_day_and_unknown_category():
    f = sheet.event_fields({"Cały dzień": "Tak", "Kategoria": "Coś innego"})
    assert f.all_day and f.category is None and f.extra_categories == []
