"""Promotions from the owner's promotion form (docs/formularze/README.md, sheet.py).

A row needs only the event's page link and the promotion's first and last day: the banner above the
calendar's list (kalendarz.html) takes everything else from the event. The row's optional section 3
corrects the event itself, everywhere (calendar, its page, the .ics feeds, the banner), for as long as
the row exists: also before the promotion starts, after it ends and after "Wyłącz", which only takes the
banner down. `Krótki tytuł na baner` and `Tekst na baner` change only the banner.

Promotions must never break the build: an unreadable Sheet or a bad row is logged and skipped.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from . import sheet
from .config import Settings
from .mdtext import plain
from .models import CATEGORIES, TZ, Event, SourceRef

log = logging.getLogger(__name__)

WHAT = "promocje"
BANNER_CHARS = 170  # three lines of the billboard on a computer
TITLE_FITS = 20  # two lines of the kompakt banner on a 390 px phone: measured, longer titles are cut depending on their words
# A dot after these does not end a sentence ("o godz. 7", "ul. Wałowa", "m.in. koncert").
ABBREV = set("godz ok ul al pl os im św ks m.in np tel wg tzw tj itd itp r zł gr min max dr prof mgr inż "
             "red ur proj reż muz".split())


@dataclass
class Promo:
    uid: str
    start: date
    end: date
    order: int = 0
    off: bool = False  # Wyłącz: no banner; corrections stay
    title: str | None = None  # Krótki tytuł na baner
    banner: str | None = None  # Tekst na baner, else the start of the (corrected) description
    fix: sheet.EventFields = field(default_factory=sheet.EventFields)  # section 3, applied everywhere
    changes: list[str] = field(default_factory=list)  # "pole: przed → po"; never a URL
    warnings: list[str] = field(default_factory=list)  # never a URL
    row: int = 0  # as the owner sees it in the Sheet
    path: str = ""  # the event's page as linked in the form


def banner_text(text: str | None, limit: int = BANNER_CHARS) -> str:
    """Whole sentences up to the limit, else cut at a word with "…". A dot after an abbreviation, an initial
    or an ordinal number does not end a sentence."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit + 1]
    ends = [m.end(1) for m in re.finditer(r"(\S+[.!?])\s", cut)
            if not (m.group(1).endswith(".") and m.group(1)[:-1].lower().lstrip("(„\"") in ABBREV)
            and not re.fullmatch(r"\d+\.|[A-ZŁŚŻŹĆ]\.", m.group(1))]
    ends = [e for e in ends if 60 < e <= limit]
    return text[:ends[-1]] if ends else text[:limit].rsplit(" ", 1)[0].rstrip(",;:–-") + "…"


def page_path(link: str) -> str:
    """"https://tarnow-wydarzenia.pl/wydarzenie/2026-12-05/byc-jak-krawczyk" → "wydarzenie/2026-12-05/byc-jak-krawczyk/".
    Any host, so a test site or an earlier domain works too."""
    path = urlsplit((link or "").strip()).path.strip("/")
    return f"{path}/" if path else ""


def _yes(text: str) -> bool:
    return "tak" in (text or "").casefold()


def read(settings: Settings, archive: dict[str, dict], events: list[Event]) -> tuple[list[Promo], list[str]]:
    """Every owner row whose event is found, whatever its days (corrections apply outside them too), and
    the problems with the rest, as fixed Polish lines naming the row (no addresses)."""
    if not settings.promo_csv:
        return [], []
    try:
        rows = sheet.fetch_rows(settings.promo_csv, WHAT)
    except sheet.SheetError as e:  # its message names the form only
        return [], [str(e)]
    mine = {id(r) for r in sheet.owner_rows(rows, settings.owner_email)}
    by_path: dict[str, str] = {}
    for uid, rec in archive.items():
        for old in rec.get("old") or []:
            by_path.setdefault(old, uid)
    for uid, rec in archive.items():
        if rec.get("path"):
            by_path[rec["path"]] = uid  # a current address wins over an old one
    by_uid = {e.uid: e for e in events}
    found: dict[str, Promo] = {}
    problems: list[str] = []
    for n, row in enumerate(rows, start=2):
        if id(row) not in mine:
            continue
        path = page_path(sheet.cell(row, "Wydarzenie"))
        uid = by_path.get(path)
        if not path or uid not in by_uid:
            problems.append(f"wiersz {n}: nie ma w kalendarzu wydarzenia „{path or '(pusty link)'}”")
            continue
        start, end = sheet.parse_date(sheet.cell(row, "Początek promocji")), sheet.parse_date(sheet.cell(row, "Koniec promocji"))
        if not start or not end:
            problems.append(f"wiersz {n}: brak daty początku lub końca promocji")
            continue
        if end < start:
            problems.append(f"wiersz {n}: koniec promocji ({end:%d.%m.%Y}) przed początkiem ({start:%d.%m.%Y})")
            continue
        try:
            order = int(sheet.cell(row, "Kolejność") or 0)
        except ValueError:
            order = 0
        fix = sheet.event_fields(row)
        e = by_uid[uid]
        p = Promo(uid=uid, start=start, end=end, order=order, off=_yes(sheet.cell(row, "Wyłącz")),
                  title=sheet.cell(row, "Krótki tytuł na baner") or None, fix=fix, row=n, path=path)
        own = sheet.cell(row, "Tekst na baner")
        p.banner = banner_text(own or plain(fix.description or e.description)) or None
        shown_title = p.title or fix.title or e.title
        if len(shown_title) > TITLE_FITS:
            p.warnings.append(f"tytuł na banerze ma {len(shown_title)} znaków (na telefonie mieści się {TITLE_FITS})")
        if not p.banner:
            p.warnings.append("brak tekstu na baner i opisu wydarzenia")
        if not (fix.tickets or e.tickets) and (fix.price or e.price) and "wstęp wolny" not in (fix.price or e.price).lower():
            p.warnings.append("wydarzenie ma cenę, ale nie ma linku do biletów")
        if uid in found:  # several rows for one event: the last one wins, and the owner is told
            problems.append(f"wiersz {found[uid].row}: zastąpiony przez wiersz {n} (to samo wydarzenie); "
                            "liczy się tylko ostatni wiersz wydarzenia")
        found[uid] = p
    return sorted(found.values(), key=lambda p: (p.order, p.start)), problems


def load(settings: Settings, archive: dict[str, dict], events: list[Event], today: date) -> list[Promo]:
    """read(), with its problems logged. `today` is unused here (live() decides the banner's days)."""
    promos, problems = read(settings, archive, events)
    for line in problems:
        log.warning("promocje: %s", line)
    return promos


def live(promos: list[Promo], today: date) -> list[Promo]:
    """Promotions for calendar.json: not switched off, starting no later than tomorrow (the page shows each
    only on its days, by the visitor's date), not over. In order, then by start."""
    return sorted((p for p in promos if not p.off and p.start <= today + timedelta(days=1) and p.end >= today),
                  key=lambda p: (p.order, p.start))


def _when(e: Event) -> str:
    s = e.start.astimezone(TZ)
    out = f"{s:%d.%m.%Y}" + ("" if e.all_day else f" {s:%H:%M}")
    if e.end:
        en = e.end.astimezone(TZ)
        out += f" – {en:%d.%m.%Y}" + ("" if e.all_day else f" {en:%H:%M}")
    return out


def apply_fixes(promos: list[Promo], events: list[Event], relocate: Callable[[Event], float | None],
                radius_km: float = 50.0) -> None:
    """Section 3 of each row onto its event. relocate(e): the event's new pin, distance and drawn venue
    (pipeline.locate + venues.assign_venues), returns the distance or None when the place is unknowable."""
    by_uid = {e.uid: e for e in events}
    for p in promos:
        e, f = by_uid.get(p.uid), p.fix
        if e is None:
            continue

        def changed(name: str, before, after) -> None:
            p.changes.append(f"{name}: {before or '–'} → {after or '–'}")

        if f.title and f.title != e.title:
            changed("tytuł", e.title, f.title)
            e.title = f.title
        if f.description and f.description != e.description:
            changed("opis", f"{len(e.description or '')} znaków", f"{len(f.description)} znaków")
            e.description, e.desc_more = f.description, False
        if f.price and f.price != e.price:
            changed("cena", e.price, f.price)
            e.price = f.price
        if f.tickets and f.tickets != e.tickets:
            changed("bilety", "link" if e.tickets else None, "link zmieniony")
            e.tickets = f.tickets
        if f.organiser_url and e.all_sources()[0].url != f.organiser_url:
            p.changes.append("strona organizatora: pierwsze źródło")
            rest = [r for r in e.all_sources() if r.url != f.organiser_url]
            e.sources = [SourceRef(e.source.source_id, "Strona organizatora", f.organiser_url), *rest]
        _fix_times(p, e, f)
        if f.place or f.address or f.town:
            before = e.location_line()
            if f.place:
                e.location_name, e.address = f.place, f.address  # the old address belonged to the old place
            elif f.address:
                e.address = f.address
            if f.town:
                e.town = f.town
            changed("miejsce", before, e.location_line())
            e.lat = e.lon = None
            e.venue = None
            dist = relocate(e)
            if dist is None:
                p.warnings.append("nie udało się ustalić miejsca na mapie")
            elif dist > radius_km:
                p.warnings.append(f"nowe miejsce jest {dist:.0f} km od Tarnowa (poza promieniem {radius_km:.0f} km)")
        if f.category or f.extra_categories:
            cats = [f.category, *f.extra_categories] if f.category else [*e.categories, *f.extra_categories]
            cats = [c for c in dict.fromkeys(cats) if c in CATEGORIES]
            if cats != e.categories:
                changed("kategorie", ", ".join(e.categories), ", ".join(cats))
                e.categories = cats


def _fix_times(p: Promo, e: Event, f: sheet.EventFields) -> None:
    if not (f.start_date or f.start_time or f.end_date or f.end_time or f.all_day):
        return
    before = _when(e)
    local = e.start.astimezone(TZ)
    all_day = True if f.all_day else False if f.start_time else e.all_day
    day = f.start_date or local.date()
    clock = datetime.min.time() if all_day else (f.start_time or local.time())
    start = datetime.combine(day, clock, TZ)
    moved = e.end + (start - e.start) if e.end else None  # the old end, moved with the start: the event keeps its length
    end = moved
    if f.end_date or f.end_time:
        # A new end date keeps the end's time and a new end time keeps the end's date, as for the start. Without an
        # end of its own, the event's start gives the missing half.
        base = moved.astimezone(TZ) if moved else None
        end_day = f.end_date or (base.date() if base else start.date())
        if all_day:
            if f.end_date:
                end = datetime.combine(end_day, datetime.min.time(), TZ) if end_day > start.date() else None
        else:
            end = datetime.combine(end_day, f.end_time or (base.time() if base else start.time()), TZ)
            if end <= start and f.end_time and not f.end_date:
                end += timedelta(days=1)  # 22:00–02:00
        if end is not None and end <= start:
            p.warnings.append("poprawiony koniec wydarzenia nie jest po początku: pominięty")
            end = moved
    e.start, e.end, e.all_day = start, end, all_day
    if _when(e) != before:
        p.changes.append(f"termin: {before} → {_when(e)}")


def apply_pictures(promos: list[Promo], events: list[Event], copies: dict[str, str | None]) -> None:
    """Our copies of section 3's pictures replace the event's (mirror.mirror_pictures(extra=…) filled
    `copies`). None of them usable: the event keeps its own."""
    by_uid = {e.uid: e for e in events}
    for p in promos:
        e = by_uid.get(p.uid)
        if e is None or not p.fix.pictures:
            continue
        pics = [c for c in (copies.get(u) for u in p.fix.pictures) if c]
        if pics:
            e.image, e.images = pics[0], pics[1:]
            p.changes.append(f"zdjęcia: {len(pics)} z formularza")
        else:
            p.warnings.append("żadne zdjęcie z formularza nie nadaje się (za małe lub nie do pobrania): zostają zdjęcia wydarzenia")
        if len(pics) < len(p.fix.pictures) and pics:
            p.warnings.append(f"pominięte zdjęcia z formularza: {len(p.fix.pictures) - len(pics)} (za małe lub nie do pobrania)")
