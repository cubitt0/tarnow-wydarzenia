""""Dodaj do kalendarza" for one event: links that open the event pre-filled in Google Calendar and Outlook,
next to the event's own .ics file (ical_out.event_ics), which iPhones and Macs open as "add this event?".

A downloaded .ics is not enough: Google Calendar on Android does not open one, and on the web it must be
imported by hand. The calendar page (kalendarz.html, addCalLinks()) builds the same links in JavaScript."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from .mdtext import plain
from .models import TZ, Event

DEFAULT_LENGTH = timedelta(hours=2)  # an event with no end, as on the "Kiedy" box (seo.when_box)
DETAILS_MAX = 700  # the links carry the text: keep them well under the browsers' ~2000-character comfort zone


def _span(e: Event) -> tuple[datetime, datetime]:
    """Start and end; all-day events end on their last day (the model's convention)."""
    return e.start, e.end or (e.start if e.all_day else e.start + DEFAULT_LENGTH)


def _details(e: Event, page: str) -> str:
    text = (plain(e.description) or "").strip()
    if len(text) > DETAILS_MAX:
        text = text[:DETAILS_MAX].rsplit(" ", 1)[0] + "…"
    return (text + "\n\n" if text else "") + f"Więcej: {page}"


def google_url(e: Event, page: str) -> str:
    s, end = _span(e)
    if e.all_day:  # whole days, end exclusive
        dates = f"{s.astimezone(TZ):%Y%m%d}/{end.astimezone(TZ).date() + timedelta(days=1):%Y%m%d}"
    else:
        z = lambda d: d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dates = f"{z(s)}/{z(end)}"
    q = {"action": "TEMPLATE", "text": e.title, "dates": dates, "ctz": "Europe/Warsaw",
         "details": _details(e, page), "location": e.location_line() or ""}
    return "https://calendar.google.com/calendar/render?" + urlencode({k: v for k, v in q.items() if v})


def outlook_url(e: Event, page: str, host: str = "outlook.live.com") -> str:
    """host: outlook.live.com (Outlook.com, Hotmail) or outlook.office.com (work and school, Microsoft 365)."""
    s, end = _span(e)
    if e.all_day:
        start, stop = s.astimezone(TZ).date().isoformat(), (end.astimezone(TZ).date() + timedelta(days=1)).isoformat()
    else:
        z = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        start, stop = z(s), z(end)
    q = {"path": "/calendar/action/compose", "rru": "addevent", "subject": e.title, "startdt": start, "enddt": stop,
         "allday": "true" if e.all_day else "false", "body": _details(e, page), "location": e.location_line() or ""}
    return f"https://{host}/calendar/0/action/compose?" + urlencode({k: v for k, v in q.items() if v})
