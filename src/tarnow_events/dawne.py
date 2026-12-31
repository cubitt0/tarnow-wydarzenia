"""The calendar's days before its own week (owner, 31.12.2026: "I'd let people go back as far as we have events").

data.js holds what is ahead and the last days_back days. What the page archive (archive.py) keeps for a year is written
here, a file a month: dawne/2026-12.json, an array of rows as in data.js. The page asks for a month only when a reader goes
back to it (kalendarz.html, wantPast), so nobody else waits for it. An event running over two months is in both files."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from . import archive
from .models import TZ, Event

log = logging.getLogger(__name__)

FOLDER = "dawne"
WEEK_MIN = 15  # events beginning in a week, for the calendar to go back over it: the archive's first, half-empty weeks are no calendar


def _first_day(starts: Counter, last: date) -> date:
    """How far back the calendar goes: week by week from `last`, while the archive has the week's events."""
    first = last
    while sum(starts[first - timedelta(days=n)] for n in range(1, 8)) >= WEEK_MIN:
        first -= timedelta(days=7)
    return first


def _copies(events: list[tuple[Event, str]]) -> list[tuple[Event, str]]:
    """Without the second page of one event: a page made on another day, before its sources were joined. Newest first in."""
    from .dedup import same_event, two_places  # here: dedup is the heavier import
    by_day: dict[date, list[Event]] = defaultdict(list)
    out = []
    for e, path in events:
        day = by_day[e.start.astimezone(TZ).date()]
        if any(o.start == e.start and same_event(o, e) and not two_places([o], [e]) for o in day):
            continue
        day.append(e)
        out.append((e, path))
    return out


# What the calendar shows of a past event; a click opens its own page, which has the rest. December's descriptions alone
# were two thirds of its file.
_SHOWN = ("id", "t", "s", "e", "ad", "loc", "geo", "c", "p", "img", "u", "long", "x", "tw", "town", "v")


def _short(r: dict) -> dict:
    """A row without what only the opened event shows, and without empty fields: the page reads a missing one the same."""
    out = {k: r[k] for k in _SHOWN if r.get(k) not in (None, False, "", [])}
    if r["src"]:
        out["src"] = r["src"][:1]
        if len(r["src"]) > 1:
            out["sn"] = len(r["src"])
    if kn := {k: v for k, v in (r.get("kn") or {}).items() if k in ("pr", "nd") and v}:
        out["kn"] = kn
    return out


def write(out: Path, arch: dict[str, dict], listed: set[str], since: datetime, row: Callable[[Event, dict[str, str]], dict]) -> dict | None:
    """Writes the months' files. listed: the events of data.js; since: what was over by then is not among them; row: an event
    as the page reads it. Returns what data.js says of them: {"from": the first day, "to": the day data.js begins,
    "m": {month: its file's version}}, or None when there is nothing to go back to."""
    shutil.rmtree(out / FOLDER, ignore_errors=True)
    kept = []
    for uid, rec in sorted(arch.items(), key=lambda kv: kv[1].get("seen", ""), reverse=True):
        if uid in listed or rec.get("gone"):  # gone: it may have been cancelled, or was not in our area
            continue
        e = archive.restore(rec["event"])
        if e.over_at < since:
            kept.append((e, rec["path"]))
    kept = _copies(kept)
    last = since.astimezone(TZ).date()
    first = _first_day(Counter(e.start.astimezone(TZ).date() for e, _ in kept), last)
    if first == last:
        return None
    months: dict[str, list[dict]] = defaultdict(list)
    for e, path in kept:
        a, b = max(e.start.astimezone(TZ).date(), first), (e.over_at.astimezone(TZ) - timedelta(seconds=1)).date()
        if b < first:
            continue
        r = _short(row(e, {e.uid: path}))
        day = a.replace(day=1)
        while day <= max(a, b):
            months[f"{day:%Y-%m}"].append(r)
            day = (day + timedelta(days=32)).replace(day=1)
    (out / FOLDER).mkdir(parents=True)
    versions = {}
    for month, rows in sorted(months.items()):
        text = json.dumps(sorted(rows, key=lambda r: (r["s"], r["id"])), ensure_ascii=False, separators=(",", ":"))
        (out / FOLDER / f"{month}.json").write_text(text, encoding="utf-8")
        versions[month] = hashlib.sha1(text.encode()).hexdigest()[:10]
    log.info("dawne: %d past events from %s, in %d months' files", len(kept), first, len(versions))
    return {"from": first.isoformat(), "to": last.isoformat(), "m": versions}
