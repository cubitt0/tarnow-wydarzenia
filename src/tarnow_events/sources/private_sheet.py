"""Events the owner adds through the private Google Form (docs/formularze/README.md, sheet.py).

They go through the usual pipeline like any source (geocoding, dedup with other sources, pictures, pages,
feeds). Priority 100: an own event that another source also lists keeps the owner's title, text and
pictures (dedup.py). Its source link is the organiser's page when the form gives one, else our site's
front page, which the outputs turn into the event's own page.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from .. import sheet
from ..models import TZ, SourceRef
from .base import Source

log = logging.getLogger(__name__)

WHAT = "prywatne wydarzenia"


class PrivateSheetSource(Source):
    type = "private_sheet"

    def fetch(self):
        if not self.settings.private_events_csv:
            log.info("%s: brak TE_PRIVATE_EVENTS_CSV, źródło pominięte", self.cfg.id)
            return
        # A SheetError propagates: its message names the form only, and status.json shows it.
        rows = sheet.fetch_rows(self.settings.private_events_csv, WHAT)
        mine = {id(r) for r in sheet.owner_rows(rows, self.settings.owner_email)}
        for n, row in enumerate(rows, start=2):  # numbered as the owner sees it in the Sheet (row 1: header)
            if id(row) not in mine:
                continue
            f = sheet.event_fields(row)
            if f.removed:
                continue
            if not (f.title and f.start_date and f.place and f.town):
                log.warning("%s: wiersz %d bez tytułu, daty, miejsca lub miejscowości – pominięty", self.cfg.id, n)
                continue
            start, end, all_day = _times(f)
            pictures = f.pictures
            ev = self.make_event(
                title=f.title, start=start, end=end, all_day=all_day, description=f.description,
                location_name=f.place, address=f.address, town=f.town, price=f.price,
                categories=[c for c in (f.category, *f.extra_categories) if c],
                cancelled=f.cancelled, image=None, images=[],
            )
            if ev is None:
                log.warning("%s: wiersz %d nieczytelny – pominięty", self.cfg.id, n)
                continue
            # Our own link, as given: never rewritten by readable_url.
            ev.source = SourceRef(self.cfg.id, self.cfg.name,
                                  f.organiser_url or f"{self.settings.public_base_url}/")
            ev.tickets = f.tickets
            ev.image, ev.images = (pictures[0], pictures[1:]) if pictures else (None, [])
            yield ev


def _times(f: sheet.EventFields) -> tuple[datetime, datetime | None, bool]:
    """Start, end and all-day from the form. No start time: all-day. An end date without a time on a timed
    event ends that day at the start time."""
    all_day = f.start_time is None or f.all_day
    start = datetime.combine(f.start_date, f.start_time if not all_day else datetime.min.time(), TZ)
    end = None
    if f.end_date or f.end_time:
        day = f.end_date or f.start_date
        if all_day:
            end = datetime.combine(day, datetime.min.time(), TZ) if day > f.start_date else None
        else:
            end = datetime.combine(day, f.end_time or f.start_time, TZ)
            if end <= start:
                # 22:00–02:00 without an end date ends the next day; anything else before the start is dropped.
                end = end + timedelta(days=1) if f.end_time and not f.end_date and end < start else None
    return start, end, all_day
