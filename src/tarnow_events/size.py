"""How big an event is ("wielkość", 0-10): a tour concert in a hall from small library meetings, so a
calendar app can show the big ones weeks ahead. Plain rules on the published (merged) event, no AI:

- price: the highest amount in its price text, in zł: price/50, at most 4 (free or unknown: 0);
- every distinct source listing it: 0.7;
- sold by a ticket shop among its sources (ticket_source_ids): 1;
- a large hall, arena or open-air stage (venues.is_big_venue): 2;
- a festival (category "festiwale"): 2;
- several days long, but not an exhibition nor a long (dlugie.ics) event: 1.

Rounded to one decimal, at most 10. Not the same as Event.priority, which is how much a source is trusted.
"""

from __future__ import annotations

import re
from datetime import timedelta
from urllib.parse import urlsplit

from .models import TZ, Event
from .series import is_long
from .tickets import TICKET_DOMAINS
from .venues import is_big_venue

MAX_SIZE = 10.0
PRICE_STEP = 50.0  # zł per point
PRICE_MAX = 4.0
PER_SOURCE = 0.7
TICKET_SHOP = 1.0
BIG_VENUE = 2.0
FESTIVAL = 2.0
MULTI_DAY = 1.0

_AMOUNT = r"(?<![\d.,])(\d{1,5}(?:[.,]\d{1,2})?)(?![\d])"
# An amount counts only with its currency: "35 zł", "35zł", "od 53,00 pln", "127.44 PLN", "10 złotych", and a
# range takes the currency after its second number ("35-60 zł"). Dates ("do nabycia od 10.12"), phone numbers
# and hours carry none, so they are never read as prices.
_PRICE = re.compile(rf"{_AMOUNT}(?:\s*[-–—]\s*{_AMOUNT})?\s*(?:zł|zl|złotych|zlotych|pln)(?!\w)", re.I)
# A course or a ticket for several paid at once: "600 zł za 15 zajęć" is 40 zł a time.
_PACKAGE = re.compile(r"^\s*za\s+(\d{1,3})\s+(?:zaj|spotka|lekcj|wej[sś]|trening|osob|os\.)", re.I)
_BARE = re.compile(rf"^\s*{_AMOUNT}\s*$")  # a structured field with the number alone ("0", tribe's "50")


def price_zl(text: str | None) -> float | None:
    """The highest price in a price text, in zł; None when it names no amount ("Wstęp wolny", "Bilety na
    miejscu"). Free reads as 0 either way."""
    if not text:
        return None
    m = _BARE.match(text)
    if m:
        return _num(m.group(1))
    prices: list[float] = []
    for m in _PRICE.finditer(text):
        package = _PACKAGE.match(text[m.end():])
        times = int(package.group(1)) if package and int(package.group(1)) > 0 else 1
        prices += [_num(g) / times for g in m.groups() if g]
    return max(prices) if prices else None


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def ticket_source_ids(configs) -> set[str]:
    """Sources that are ticket shops: the ticketing group of sources.yaml (`group: bilety`) whose address is a
    ticket shop's (tickets.TICKET_DOMAINS: Biletyna, eBilet, Bilety24, KupBilecik, Biletomat…). allevents.in
    sits in the same group but only lists events; a venue's own box office (bilety.csm.tarnow.pl) is the organiser."""
    out = set()
    for c in configs:
        host = (urlsplit(c.url).hostname or "").lower().removeprefix("www.")
        if c.group == "bilety" and host.endswith(TICKET_DOMAINS):
            out.add(c.id)
    return out


def is_multi_day(e: Event) -> bool:
    """On more than one day (a weekend festival), not an exhibition's opening hours nor a dlugie.ics event.
    A timed event's last 6 hours do not count as a day: a party until 4 a.m. is one evening."""
    if not e.end or is_long(e) or e.categories[:1] == ["wystawy"]:
        return False
    first = e.start.astimezone(TZ).date()
    last = (e.end if e.all_day else e.end - timedelta(hours=6)).astimezone(TZ).date()
    return last > first


def size_parts(e: Event, ticket_ids: set[str] | frozenset[str] = frozenset()) -> dict[str, float]:
    """Each rule's points, for tests and for checking a score by hand."""
    ids = {r.source_id for r in e.all_sources()}
    price = price_zl(e.price) or 0.0
    return {
        "price": min(price / PRICE_STEP, PRICE_MAX),
        "sources": PER_SOURCE * len(ids),
        "tickets": TICKET_SHOP if ids & set(ticket_ids) else 0.0,
        "venue": BIG_VENUE if is_big_venue(e) else 0.0,
        "festival": FESTIVAL if "festiwale" in e.categories else 0.0,
        "days": MULTI_DAY if is_multi_day(e) else 0.0,
    }


def event_size(e: Event, ticket_ids: set[str] | frozenset[str] = frozenset()) -> float:
    total = sum(size_parts(e, ticket_ids).values())
    return min(MAX_SIZE, round(total + 1e-9, 1))  # 1e-9: 1.75 rounds up, not to binary 1.7499…


def assign_sizes(events: list[Event], configs) -> None:
    """Set Event.size on every published event (after dedup, so all its sources count)."""
    ticket_ids = ticket_source_ids(configs)
    for e in events:
        e.size = event_size(e, ticket_ids)
