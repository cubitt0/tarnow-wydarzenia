"""The site's name in the header (nawigacja.name()): on special days another one stands there, web/nazwa.js says when. Here: its two files next to the pages,
with what only the build knows, and their version in the pages' addresses."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import date
from functools import cache
from pathlib import Path

from .models import TZ, Event

WEB = Path(__file__).with_name("web")
FILES = ("nazwa.js", "nazwy.js")
COLOUR_DAY = (3, 21)  # the strip under the name is that day's events by category, as in the calendar's day tiles


@cache
def version() -> str:
    return hashlib.sha1(b"".join((WEB / f).read_bytes() for f in FILES)).hexdigest()[:10]


def versioned(page: str) -> str:
    return page.replace('"/nazwa.js"', f'"/nazwa.js?v={version()}"')


@cache
def _accents() -> dict[str, list[str]]:
    """Category → its accent in the light and in the dark theme, from the calendar's sheet."""
    found: dict[str, list[str]] = {}
    for cat, colour in re.findall(r"--ka-([a-z]+):(#[0-9a-f]{6})", (WEB / "kalendarz.html").read_text(encoding="utf-8")):
        found.setdefault(cat, []).append(colour)
    return found


def colours(events: list[Event], today: date) -> str:
    """The strip for the next 21 March; empty when nothing is known of that day yet (the script has its own colours then)."""
    day = date(today.year, *COLOUR_DAY)
    day = day if day >= today else day.replace(year=day.year + 1)
    n = Counter(e.categories[0] for e in events if e.in_main and e.categories and e.start.astimezone(TZ).date() == day)
    acc = _accents()
    return "".join(f'<i style="--l:{acc[c][0]};--d:{acc[c][1]};flex:{k}"></i>' for c, k in n.most_common() if len(acc.get(c, [])) > 1)


def write(out: Path, votes: list[str], events: list[Event], today: date) -> None:
    js = (WEB / "nazwa.js").read_text(encoding="utf-8")
    js = js.replace("/*WYBORY*/[]", json.dumps(votes), 1).replace('/*KOLORY*/""', json.dumps(colours(events, today)), 1)
    (out / "nazwa.js").write_text(js, encoding="utf-8")
    (out / "nazwy.js").write_bytes((WEB / "nazwy.js").read_bytes())
