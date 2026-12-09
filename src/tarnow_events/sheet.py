"""The owner's two Google Forms (docs/formularze/README.md), read from their response Sheets' published CSV.

Both forms collect verified emails; only rows sent from the owner's address (TE_OWNER_EMAIL) count, and
without that secret or an email column nothing counts. The CSV addresses are secrets: they are never
logged and never put into an exception message, because `run_source()` copies exception text into the
public status.json.
"""
from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import dataclass, field
from datetime import date, time
from urllib.parse import parse_qs, urlsplit

from . import http
from .models import CATEGORIES

log = logging.getLogger(__name__)

MAX_PICTURES = 5
YES = "tak"


class SheetError(Exception):
    """A form's Sheet could not be read. The message names the form, never its address."""


def fetch_rows(url: str, what: str) -> list[dict[str, str]]:
    """The Sheet's rows as header → cell. `what` names the form in errors ("prywatne wydarzenia")."""
    try:
        text = http.get(url, bare=True).text
        rows = list(csv.DictReader(io.StringIO(text)))
    except Exception as e:  # noqa: BLE001 - any failure; its message may hold the address
        raise SheetError(f"{what}: arkusz nieczytelny ({type(e).__name__})") from None
    return [{(k or "").strip(): (v or "") for k, v in r.items()} for r in rows]


def _email_column(rows: list[dict[str, str]]) -> str | None:
    # Google names it "Adres e-mail" (Polish) or "Email Address"; no question title here contains "mail".
    for key in rows[0] if rows else ():
        if "mail" in key.casefold():
            return key
    return None


def owner_rows(rows: list[dict[str, str]], owner_email: str | None) -> list[dict[str, str]]:
    """Only the rows sent from the owner's address. Fails closed: no owner or no email column → none."""
    if not rows:
        return []
    if not owner_email:
        log.warning("formularz: brak TE_OWNER_EMAIL, wiersze pominięte")
        return []
    col = _email_column(rows)
    if col is None:
        log.warning("formularz: arkusz bez kolumny z adresem e-mail, wiersze pominięte")
        return []
    owner = owner_email.strip().casefold()
    return [r for r in rows if (r.get(col) or "").strip().casefold() == owner]


def cell(row: dict[str, str], title: str) -> str:
    """The answer to the question titled `title`, "" when absent. Case and spaces at the ends are ignored."""
    want = title.strip().casefold()
    for key, value in row.items():
        if key.strip().casefold() == want:
            return (value or "").strip()
    return ""


def _http_url(text: str) -> str | None:
    text = text.strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    return text if parts.scheme in ("http", "https") and parts.netloc else None


def _drive_id(link: str) -> str | None:
    parts = urlsplit(link)
    if parts.netloc not in ("drive.google.com", "docs.google.com"):
        return None
    if ids := parse_qs(parts.query).get("id"):
        return ids[0]
    m = re.search(r"/d/([\w-]{10,})", parts.path)  # …/file/d/<id>/view
    return m.group(1) if m else None


def picture_links(uploads: str, links: str) -> list[str]:
    """Download addresses: the Drive files of an upload cell (comma-separated `open?id=` links), then
    pasted links one per line, http(s) only. Without duplicates, in order, at most MAX_PICTURES."""
    out: list[str] = []
    for part in re.split(r"[,\s]+", uploads or ""):
        if (url := _http_url(part)) and (fid := _drive_id(url)):
            out.append(f"https://drive.google.com/uc?export=download&id={fid}")
    for line in (links or "").splitlines():
        if url := _http_url(line):
            if fid := _drive_id(url):  # a Drive share link pasted by hand: download it the same way
                url = f"https://drive.google.com/uc?export=download&id={fid}"
            out.append(url)
    return list(dict.fromkeys(out))[:MAX_PICTURES]


def parse_date(text: str) -> date | None:
    """5.12.2026, 05.12.2026 (the Sheet's Polish locale) or 2026-12-05."""
    text = (text or "").strip().split(" ")[0]
    try:
        if m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text):
            return date(int(m[3]), int(m[2]), int(m[1]))
        if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
            return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None
    return None


def parse_time(text: str) -> time | None:
    """18:00, 18:00:00 or 18.00."""
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})(?::\d{2})?", (text or "").strip())
    if not m:
        return None
    try:
        return time(int(m[1]), int(m[2]))
    except ValueError:
        return None


def _categories(text: str) -> list[str]:
    """CATEGORIES keys named in a cell. The labels themselves contain commas ("Teatr, kabaret,
    stand-up"), so they are matched against the cell, not split out of it."""
    found: list[tuple[int, str]] = []
    rest = text or ""
    for key, label in sorted(CATEGORIES.items(), key=lambda kv: -len(kv[1])):
        i = rest.find(label)
        if i >= 0:
            found.append((i, key))
            rest = rest[:i] + " " * len(label) + rest[i + len(label):]  # a label inside a longer one counts once
    return [key for _, key in sorted(found)]


def _checked(text: str) -> bool:
    return YES in (text or "").casefold()


@dataclass
class EventFields:
    """One form row's event fields; None / [] / False = not given. The same question titles in both forms."""
    title: str | None = None
    start_date: date | None = None
    start_time: time | None = None
    end_date: date | None = None
    end_time: time | None = None
    all_day: bool = False  # `Cały dzień` = Tak
    place: str | None = None
    address: str | None = None
    town: str | None = None
    category: str | None = None  # `Kategoria` → CATEGORIES key
    extra_categories: list[str] = field(default_factory=list)  # `Dodatkowe kategorie`
    description: str | None = None
    price: str | None = None
    tickets: str | None = None  # http(s) only
    organiser_url: str | None = None  # http(s) only
    pictures: list[str] = field(default_factory=list)  # picture_links(Zdjęcia, Linki do zdjęć)
    cancelled: bool = False  # `Odwołane` = Tak
    removed: bool = False  # `Usuń z kalendarza` = Tak


def event_fields(row: dict[str, str]) -> EventFields:
    def text(title: str) -> str | None:
        return cell(row, title) or None

    main = _categories(cell(row, "Kategoria"))
    category = main[0] if main else None
    return EventFields(
        title=text("Tytuł"),
        start_date=parse_date(cell(row, "Data")),
        start_time=parse_time(cell(row, "Godzina")),
        end_date=parse_date(cell(row, "Data zakończenia")),
        end_time=parse_time(cell(row, "Godzina zakończenia")),
        all_day=_checked(cell(row, "Cały dzień")),
        place=text("Miejsce"),
        address=text("Adres"),
        town=text("Miejscowość"),
        category=category,
        extra_categories=[k for k in _categories(cell(row, "Dodatkowe kategorie")) if k != category],
        description=text("Opis"),
        price=text("Cena"),
        tickets=_http_url(cell(row, "Link do biletów")),
        organiser_url=_http_url(cell(row, "Strona organizatora")),
        pictures=picture_links(cell(row, "Zdjęcia"), cell(row, "Linki do zdjęć")),
        cancelled=_checked(cell(row, "Odwołane")),
        removed=_checked(cell(row, "Usuń z kalendarza")),
    )
