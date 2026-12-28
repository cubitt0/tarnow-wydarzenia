"""The new build against the one live before it (events.json of both): what an upcoming event lost.

Run by the build after the site is written (`tarnow-events compare <live events.json> <new events.json>`). It writes
public/build-diff.json, prints a summary to the log, and holds the deploy (exit code 1) when the build lost too much:
more than LOST_SHARE of the upcoming events, or most of a source's. A change made on purpose that drops many events
is let through with the workflow's "accept_changes" input (TE_ACCEPT_CHANGES=1).

An old event is the same as a new one by its uid, else by a link they share, else by its title and day. Compared:
lost upcoming events, start moved to another day or hour, a description much shorter than before or no longer
rewritten, fewer pictures, other categories, and each source's count of upcoming events (21.12.2026).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, time, timedelta
from pathlib import Path

from .churches import church_of
from .dedup import link_key, norm_title
from .models import TZ

LOST_SHARE = 0.03  # of the upcoming events: more lost than this holds the deploy
LOST_MIN = 15  # ...and at least this many (a small calendar day loses a few legitimately)
SOURCE_SHARE = 0.5  # a source that had SOURCE_MIN upcoming events or more and lost more than this share
SOURCE_MIN = 10
SHORTER = 0.6  # a description now shorter than this share of the old one…
SHORT = 300  # …and under this many characters
_STYLED = re.compile(r"\*\*|^### |^- ", re.M)


def over_at(e: dict) -> datetime:
    """As Event.over_at, for an events.json record."""
    start = datetime.fromisoformat(e["start"])
    end = datetime.fromisoformat(e["end"]) if e.get("end") else None
    if e.get("all_day"):
        last = (end or start).astimezone(TZ).date()
        return datetime.combine(last + timedelta(days=1), time(), tzinfo=TZ)
    return end or start


def _day_key(e: dict) -> tuple[str, str]:
    return norm_title(e.get("title") or ""), e["start"][:10]


def _pictures(e: dict) -> int:
    return bool(e.get("image") and not church_of(e["image"])) + len(e.get("images") or [])


def _sources(e: dict) -> set[str]:
    return {s["source_id"] for s in e.get("sources") or []}


def compare(old: list[dict], new: list[dict], now: datetime) -> dict:
    upcoming = [e for e in old if e.get("in_main", True) and over_at(e) >= now]
    by_uid = {e["uid"]: e for e in new}
    by_link: dict[str, list[dict]] = {}
    for e in new:
        for s in e.get("sources") or []:
            by_link.setdefault(link_key(s["url"]), []).append(e)
    by_day = {_day_key(e): e for e in new}
    by_minute: dict[tuple[str, str], list[dict]] = {}
    for e in new:
        for sid in _sources(e):
            by_minute.setdefault((sid, e["start"]), []).append(e)

    def match(e: dict) -> dict | None:
        if e["uid"] in by_uid:
            return by_uid[e["uid"]]
        for s in e.get("sources") or []:
            # A page of one event only: the same event, also on another day (an exhibition dated from its opening
            # now). A page of several (a programme, a series): the one on the same day.
            linked = by_link.get(link_key(s["url"])) or []
            same = [m for m in linked if m["start"][:10] == e["start"][:10]]
            if same or len(linked) == 1:
                return (same or linked)[0]
        if found := by_day.get(_day_key(e)):
            return found
        # Its source's one event at the very minute, whatever its title now: a dance school's courses read again by
        # the AI came back as "Weekendowy dla dorosłych - I stopień" for "Weekendowy kurs tańca dla dorosłych
        # (I stopień)", with new links, and were reported gone (21.12.2026). Not for a midnight (a day, no hour).
        if not e["start"][11:16] == "00:00":
            for sid in _sources(e):
                if len(same := by_minute.get((sid, e["start"])) or []) == 1:
                    return same[0]
        return None

    lost, moved, shorter, unstyled, fewer, recategorised = [], [], [], [], [], []
    for e in upcoming:
        n = match(e)
        if n is None:
            lost.append(e)
            continue
        if n["start"] != e["start"]:
            moved.append((e, n))
        old_d, new_d = e.get("description") or "", n.get("description") or ""
        if len(new_d) < SHORTER * len(old_d) and len(new_d) < SHORT:
            shorter.append((e, n))
        elif _STYLED.search(old_d) and not _STYLED.search(new_d):
            unstyled.append((e, n))
        if _pictures(n) < _pictures(e):
            fewer.append((e, n))
        if set(n.get("categories") or []) != set(e.get("categories") or []):
            recategorised.append((e, n))

    now_upcoming = [e for e in new if e.get("in_main", True) and over_at(e) >= now]
    before = Counter(s for e in upcoming for s in _sources(e))
    after = Counter(s for e in now_upcoming for s in _sources(e))
    sources = {sid: [n, after.get(sid, 0)] for sid, n in before.items()
               if n >= SOURCE_MIN and after.get(sid, 0) < (1 - SOURCE_SHARE) * n}
    held = []
    if len(lost) > max(LOST_MIN, LOST_SHARE * len(upcoming)):
        held.append(f"{len(lost)} of {len(upcoming)} upcoming events lost")
    held += [f"{sid}: {a} -> {b} upcoming events" for sid, (a, b) in sources.items()]

    def brief(e: dict) -> dict:
        return {"title": e["title"], "start": e["start"], "sources": sorted(_sources(e)),
                "url": (e.get("sources") or [{}])[0].get("url")}

    def pair(e: dict, n: dict, **extra) -> dict:
        return {**brief(e), **extra}

    return {
        "upcoming_before": len(upcoming), "upcoming_now": len(now_upcoming), "held": held,
        "lost": [brief(e) for e in lost],
        "moved": [pair(e, n, now=n["start"]) for e, n in moved],
        "shorter": [pair(e, n, chars=[len(e.get("description") or ""), len(n.get("description") or "")])
                    for e, n in shorter],
        "no_longer_rewritten": [brief(e) for e, _ in unstyled],
        "fewer_pictures": [pair(e, n, pictures=[_pictures(e), _pictures(n)]) for e, n in fewer],
        "recategorised": [pair(e, n, categories=[e.get("categories"), n.get("categories")])
                          for e, n in recategorised],
        "sources_shrunk": sources,
    }


def summary(diff: dict, limit: int = 25) -> list[str]:
    lines = [f"build diff: upcoming {diff['upcoming_before']} -> {diff['upcoming_now']}; lost {len(diff['lost'])}, "
             f"moved {len(diff['moved'])}, shorter {len(diff['shorter'])}, no longer rewritten "
             f"{len(diff['no_longer_rewritten'])}, fewer pictures {len(diff['fewer_pictures'])}, recategorised "
             f"{len(diff['recategorised'])}"]
    for key in ("lost", "moved", "shorter", "fewer_pictures"):
        for item in diff[key][:limit]:
            extra = {k: v for k, v in item.items() if k not in ("title", "start", "sources", "url")}
            lines.append(f"  {key}: {item['start'][:16]} {item['title'][:70]} {item['sources']} {extra or ''}".rstrip())
    for sid, (a, b) in diff["sources_shrunk"].items():
        lines.append(f"  source shrunk: {sid} {a} -> {b}")
    for reason in diff["held"]:
        lines.append(f"HELD: {reason}")
    return lines


def run(old_path: Path, new_path: Path, out_path: Path | None, now: datetime | None = None) -> dict:
    try:
        old = json.loads(old_path.read_text())
    except (OSError, ValueError):
        old = []  # no live site to compare with (the first build): nothing is held
    diff = compare(old, json.loads(new_path.read_text()), now or datetime.now(TZ))
    if out_path:
        out_path.write_text(json.dumps(diff, ensure_ascii=False, indent=1))
    return diff
