from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from icalendar import Calendar, Event as VEvent, vGeo

from .mdtext import plain
from .models import CATEGORIES, Event
from .prices import shown_price
from .size import event_size

log = logging.getLogger(__name__)

REFRESH = "PT12H"  # feeds rebuild once a day at 12:00; ask clients to check twice a day


def build_calendar(name: str, description: str, events: list[Event], pages: dict[str, str] | None = None,
                   base: str = "") -> bytes:
    """pages: uid -> the event's own page on our site (seo.py); its address is the event's URL.
    An event with no page (e.g. one already over) keeps the organiser's address."""
    pages = pages or {}
    cal = Calendar()
    cal.add("prodid", "-//tarnow-wydarzenia//PL")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", name)
    cal.add("x-wr-caldesc", description)
    cal.add("x-wr-timezone", "Europe/Warsaw")
    # Hints for subscribing clients; Google ignores them and polls on its own schedule (~12-24h).
    cal.add("refresh-interval", timedelta(hours=12), parameters={"VALUE": "DURATION"})
    cal.add("x-published-ttl", REFRESH)

    stamp = datetime.now(timezone.utc)
    for e in events:
        cal.add_component(_vevent(e, f"{base}/{pages[e.uid]}" if e.uid in pages else None, stamp, base))

    _add_timezones(cal)
    return cal.to_ical()


def _vevent(e: Event, page: str | None, stamp: datetime, base: str = "") -> VEvent:
    """One event as in the feeds. page: its address on our site, else the organiser's is used."""
    ve = VEvent()
    ve.add("uid", e.uid)
    ve.add("dtstamp", stamp)
    if e.all_day:
        ve.add("dtstart", e.start.date())
        last = (e.end or e.start).date()
        ve.add("dtend", last + timedelta(days=1))  # exclusive
    else:
        ve.add("dtstart", e.start)
        if e.end:
            ve.add("dtend", e.end)
    ve.add("summary", ("[ODWOŁANE] " if e.cancelled else "") + e.title)
    if e.cancelled:
        ve.add("status", "CANCELLED")
    loc = e.location_line()
    if loc:
        ve.add("location", loc)
    if e.lat is not None and e.lon is not None:
        ve.add("geo", vGeo((e.lat, e.lon)))
    ve.add("url", page or e.all_sources()[0].url)
    ve.add("description", _description(e, page, base))
    ve.add("categories", [CATEGORIES.get(c, c) for c in e.categories])
    if e.image:
        # Our copies are WebP (mirror.py); one not copied yet is most likely a JPEG.
        kind = "image/webp" if e.image.endswith(".webp") else "image/jpeg"
        ve.add("attach", e.image, parameters={"FMTTYPE": kind})
    # Event size (size.py) for calendar apps: big events can be shown weeks ahead. Dot decimal, "7.3".
    ve.add("x-wielkosc", f"{e.size if e.size is not None else event_size(e):.1f}")
    return ve


def event_ics(e: Event, page: str) -> bytes:
    """One event to add to a calendar ("Dodaj do kalendarza"), served next to its page. No calendar name or
    refresh hints: opened on an iPhone or a Mac it is an event to add, not a calendar to subscribe to."""
    cal = Calendar()
    cal.add("prodid", "-//tarnow-wydarzenia//PL")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add_component(_vevent(e, page, datetime.now(timezone.utc)))
    _add_timezones(cal)
    return cal.to_ical()


def _add_timezones(cal: Calendar) -> None:
    try:
        cal.add_missing_timezones()  # icalendar >= 6.1: emits VTIMEZONE for Europe/Warsaw
    except AttributeError:
        pass


def _description(e: Event, page: str | None = None, base: str = "") -> str:
    parts: list[str] = []
    if e.description:
        parts.append(plain(e.description)[:3000])  # calendar apps show no Markdown
    if price := shown_price(e):
        parts.append(f"Bilety: {price}")
    if e.tickets:
        parts.append(f"Kup bilet: {e.tickets}")
    if page:  # Google Calendar & co. do not show URL: the link to our page goes in the text too
        parts.append(f"Więcej: {page}")
    # Our own events (sources/private_sheet.py) name our front page as their source: the "Więcej:" line
    # already links the event's page, so that source is left out.
    refs = [r for r in e.all_sources() if not (base and r.url == f"{base}/")]
    if refs:
        parts.append("Źródła:\n" + "\n".join(f"• {r.source_name}: {r.url}" for r in refs))
    return "\n\n".join(parts)
