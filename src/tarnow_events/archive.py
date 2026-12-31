"""Event pages outlive the events.

Every build replaces the whole site and knows only what the sources list today, so an event's page
used to disappear (404) the day the event ended. The archive remembers every event that had a page,
for a year after it took place, and its page is rebuilt from that:

- the event took place: the page stays (indexable) and says so;
- the source marked it cancelled: the page says "Odwołane", as before;
- it vanished from its sources before its date, while those sources were read fine: it may have been
  cancelled or moved, or only left the listing we read (an aggregator shows a changing selection), so the
  page says we no longer have it and asks search engines to forget it (noindex). Vanishing while a source is
  down proves nothing: the page then stays as it was;
- the build dropped it for its place (too far from Tarnów, elsewhere, a contest for all of Poland): it still
  takes place, only not in our area, and the page says so ("why": "far").

A page of either of the last two kinds is kept GONE_DAYS, then its address is a 404 (owner, 28.12.2026: a rink's
timetable, left out as no event, was still opened from Google a week later). An event listed until the day it began
took place, though its listing went before it was over (a ticket shop closes the sale): it stays the year.

An event whose date (and so its address) changes leaves a redirect at the old address; so does one merged into
another or listed today under another title.

The archive is kept twice, on the site (archive.json.gz, fetched back by the workflow like state.json)
and in the build cache, so one failed download does not cost a year of pages.
"""

from __future__ import annotations

import gzip
import json
import logging
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import TZ, Event, SourceRef

log = logging.getLogger(__name__)

KEEP_DAYS = 365
GONE_DAYS = 7  # the page of an event no longer tracked
FILE = "archive.json.gz"
MAX_OLD_PATHS = 5


def dump(e: Event) -> dict:
    d = asdict(e)
    d.pop("source_texts")  # only needed while building
    d.pop("place_pictures")  # only needed while building (mirror.py)
    d.pop("size")  # the feeds' score, worked out again every build
    d.pop("priority")  # how sources rank is not published (the archive is on the site)
    d["start"] = e.start.isoformat()
    d["end"] = e.end.isoformat() if e.end else None
    return d


def restore(d: dict) -> Event:
    d = {k: v for k, v in d.items() if k in Event.__dataclass_fields__}  # fields dropped since are ignored
    d["start"] = datetime.fromisoformat(d["start"])
    d["end"] = datetime.fromisoformat(d["end"]) if d.get("end") else None
    d["source"] = SourceRef(**d["source"])
    d["sources"] = [SourceRef(**r) for r in d.get("sources") or []]
    return Event(**d)


def load(*files: Path) -> dict[str, dict]:
    """uid -> {"event", "path", "old": [earlier paths], "gone": bool, "gone_at": UTC time, "seen": UTC time}; the newest copy wins."""
    out: dict[str, dict] = {}
    for f in files:
        try:
            data = json.loads(gzip.decompress(f.read_bytes()))
        except FileNotFoundError:
            continue
        except (OSError, EOFError, ValueError) as e:  # an HTML error page, a cut download …
            log.warning("archive %s unreadable: %s", f, e)
            continue
        for uid, rec in data.get("events", {}).items():
            if uid not in out or rec.get("seen", "") > out[uid].get("seen", ""):
                out[uid] = rec
    return out


def save(archive: dict[str, dict], *files: Path) -> None:
    blob = gzip.compress(json.dumps({"events": archive}, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
    for f in files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(blob)


def _source_ids(rec: dict) -> set[str]:
    ev = rec["event"]
    return {r["source_id"] for r in ev.get("sources") or [ev["source"]]}


def _merged_into(e: Event, by_url: dict[str, set[str]], current: dict[str, Event]) -> str | None:
    """The one event listed today that every source page of `e` is part of, on e's day: e was merged into it. Each page
    must belong to that event alone: a listing several events point at (a theatre's repertoire) proves nothing; and the
    titles must name the same thing: one article's programme items ("Pokaz filatelistyczny" of "Przegląd jesienny")
    are not each other's. A place's holiday party (dedup.same_holiday_here) is known by its place and hour as well, so
    there a page no longer read does not count: Indie Curry House's "Sylwester w Tarnowie" had an older post beside the
    reel, and said on the day that it may have been cancelled (31.12.2026)."""
    from .dedup import named_alike, same_holiday_here  # here: dedup is the heavier import
    owners = {frozenset(by_url.get(r.url, ())) for r in e.all_sources()}
    if len(owners) == 2 and frozenset() in owners:
        listed = next(iter(owners - {frozenset()}))
        return next((uid for uid in listed if len(listed) == 1 and same_holiday_here(e, current[uid])), None)
    if len(owners) != 1 or len(only := next(iter(owners))) != 1:
        return None
    uid = next(iter(only))
    if current[uid].start.astimezone(TZ).date() != e.start.astimezone(TZ).date():
        return None
    return uid if named_alike(e.title, current[uid].title) or same_holiday_here(e, current[uid]) else None


def _renamed(e: Event, by_url: dict[str, set[str]], current: dict[str, Event]) -> str | None:
    """The one event listed today that is e under another title: from the same source page, at the same start, in the
    same place, named alike. A page that announces many things (a parish's weekly notice, a club's timetable) proves
    nothing alone (_merged_into), but read again it words its titles anew: "Sylwester na Bocheńcu" came back as
    "Powitanie Nowego Roku na Bocheńcu" and its page said "may have been cancelled" (28.12.2026). Two that fit: neither."""
    from .dedup import renamed  # here: dedup is the heavier import
    fits = {uid for r in e.all_sources() for uid in by_url.get(r.url, ()) if renamed(e, current[uid])}
    return next(iter(fits)) if len(fits) == 1 else None


def _held(e: Event, rec: dict, now: datetime) -> bool:
    """Over, and last listed less than a day before it began: it took place."""
    return e.over_at < now and e.start - datetime.fromisoformat(rec["seen"]) < timedelta(days=1)


def update(archive: dict[str, dict], events: list[Event], paths: dict[str, str], now: datetime,
           fetched: set[str] | None = None, far: set[str] | None = None) -> list[tuple[Event, dict]]:
    """Record today's pages (paths: uid -> path) in the archive and judge the events that have none today.

    fetched: the sources read successfully in this run (None: all of them). far: the source pages of the events
    this build dropped for their place (quality.far_drops). Returns the archived pages to rebuild beside
    today's, newest first, each address once.
    """
    far = far or set()
    stamp = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    current = {e.uid: e for e in events if e.in_main}
    for uid, path in paths.items():
        rec = archive.get(uid, {})
        old = rec.get("old", []) + ([rec["path"]] if rec.get("path") and rec["path"] != path else [])
        archive[uid] = {"event": dump(current[uid]), "path": path, "old": [p for p in old if p != path][-MAX_OLD_PATHS:],
                        "gone": False, "seen": stamp}

    cutoff = now.astimezone(TZ).date() - timedelta(days=KEEP_DAYS)
    taken = set(paths.values())
    # Each source page of today's events: the event it is part of now (merged away, below).
    by_url: dict[str, set[str]] = {}
    for uid in paths:
        for r in current[uid].all_sources():
            by_url.setdefault(r.url, set()).add(uid)
    from .dedup import norm_title  # here: dedup is the heavier import
    # Each source page's titles: an address of one event only is that event's own page, whatever day it was given.
    titles: dict[str, set[str]] = {}
    for rec in archive.values():
        for r in rec["event"].get("sources") or [rec["event"]["source"]]:
            titles.setdefault(r["url"], set()).add(norm_title(rec["event"]["title"]))
    out: list[tuple[Event, dict]] = []
    for uid, rec in sorted(archive.items(), key=lambda kv: kv[1].get("seen", ""), reverse=True):
        if uid in paths:
            continue
        if uid in current:  # still listed, already over: keep what the source says now (e.g. cancelled late)
            rec.update(event=dump(current[uid]), gone=False, seen=stamp)
            rec.pop("why", None)
            rec.pop("gone_at", None)
        e = restore(rec["event"])
        into = None
        if uid not in current and rec["path"] not in taken:
            into = _merged_into(e, by_url, current) or (_renamed(e, by_url, current) if e.over_at >= now else None)
        if into:
            # Merged into another event (21.12.2026: Wrota Tarnowa's De Mono into the town's New Year's Eve, whose
            # page then said "may have been cancelled"): its address redirects there, as a moved event's does.
            target = archive[into]
            # Each address once, its own last: a school's page had one old address four times over, and only the last few stay.
            target["old"] = [p for p in dict.fromkeys([*rec.get("old", []), *target.get("old", []), rec["path"]])
                             if p != target["path"]][-MAX_OLD_PATHS:]
            log.info("archive: %s merged into %s", rec["path"], target["path"])
            del archive[uid]
            continue
        if (e.end or e.start).astimezone(TZ).date() < cutoff or rec["path"] in taken:
            del archive[uid]  # a year old, or its address belongs to an event listed today (the same one, re-identified)
            continue
        if rec["gone"]:
            rec.setdefault("gone_at", rec["seen"])  # gone before 28.12.2026, when the day was not noted
        if uid not in current and e.over_at >= now:
            if any(r.url in far for r in e.all_sources()):
                # Dropped today for its place (Stary Sącz's festival, 23.12.2026, whose page said "may have been
                # cancelled"): read fine, so gone whatever the other sources did. Kept once known: the listing
                # may stop showing it later, which says nothing new.
                rec.update(gone=True, why="far")
            elif fetched is None or _source_ids(rec) <= fetched:
                rec["gone"] = True
        elif uid not in current and any(r.url in far and r.url not in by_url and len(titles.get(r.url, ())) == 1
                                        for r in e.all_sources()):
            # The same page's earlier copies, on days already past: they did not take place here either (an exhibition
            # in Elbląg had stood in Tarnów under three dates, 30.12.2026).
            rec.update(gone=True, why="far")
        if rec["gone"]:
            since = datetime.fromisoformat(rec.setdefault("gone_at", stamp)).astimezone(TZ).date()
            if (now.astimezone(TZ).date() - since).days >= GONE_DAYS \
                    and (rec.get("why") == "far" or not _held(e, rec, now)):
                log.info("archive: %s removed, not tracked since %s", rec["path"], since)
                del archive[uid]
                continue
        taken.add(rec["path"])
        out.append((e, rec))
    return out
