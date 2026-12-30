"""The owner's quality report: how good each upcoming event looks, per source, what the build dropped and what changed
since the last report. Never published: the build writes it outside public/ and the workflow keeps it in the owner's
private repository (`tarnow-events quality <events.json> <out dir> --previous <last report>`).

Every upcoming event that is not a film gets penalty points (POOR or more: visibly poor):
- a missing or short description (its plain text), a text not rewritten, leftover boilerplate;
- no picture, a small or tiny one, a banner-shaped one, one shared by SHARED or more events of its source, a main
  picture much smaller than one of its extras, extras that look alike;
- no hour (a single day), no place, no town.
Sizes are read from our copies of the pictures (public/img) or from the copying's index (mirror.py).

Also kept between reports: each event's first and last sighting by uid (first_seen.json.gz), so how long after an event
is announced it reaches the calendar can be measured (21.12.2026).
"""

from __future__ import annotations

import gzip
import itertools
import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from . import run_report
from .archive import FILE as ARCHIVE_FILE
from .churches import church_of
from .compare import _STYLED, compare, over_at
from .mdtext import plain
from .models import TZ as WARSAW

log = logging.getLogger(__name__)

POOR = 30  # this score or more: the event looks visibly poor
SHARED = 4  # one picture on this many different events of a source: a stock photo or a logo
WORST_PER_SOURCE = 5
WORST = 50
WORSE_EVENT = 8  # an event this many points worse than in the last report looks worse (or now poor)
WORSE_BY = 5  # a source's average this many points worse than in the last report…
WORSE_MIN = 3  # …counted for a source with this many upcoming events or more (one event is not an average)
SHRUNK_MIN = 4  # a source that had this many upcoming events or more…
SHRUNK_SHARE = 0.5  # …and now has fewer than this share of them
LATE = timedelta(days=2)  # first seen less than this before it starts: found late
LEDGER_DAYS = 60  # a ledger entry not seen for this long is forgotten
DROPPED_FILE = "quality/dropped.json"  # in the cache: what the last build dropped, by title
LEDGER_FILE = "first_seen.json.gz"
ISSUE_CHARS = 60000  # an issue comment holds 65536 characters
_NAME = re.compile(r"[0-9a-f]{20}\.webp")
# Text a page left in the description: "(ww)", "Czytaj więcej", a run of asterisks, a shop's footer, tracking links.
BOILERPLATE = re.compile(r"\(ww\)|czytaj więcej|wyświetl mniej|\*{4,}|bezpieczne zakupy|dofinansowan|\[?link tutaj"
                         r"|utm_|fbclid|<\.\.\.|źródło info", re.I)


# --- dropped events (written by the build, read by the report) -----------------------------------------------------

def dropped_item(ev, reason: str, distance: float | None = None) -> dict:
    """One event the build dropped, as the report lists it."""
    return {"title": ev.title, "start": ev.start.isoformat(), "source": ev.source.source_id, "reason": reason,
            **({"distance_km": round(distance, 1)} if distance is not None else {}), "url": ev.source.url}


def save_dropped(cache_dir: Path, items: list[dict], now: datetime, keep_from: set[str] = frozenset()) -> None:
    """The build's dropped events, out of public/. keep_from: sources not read this time (a partial build), whose
    items skipped before the AI are taken over from the last list."""
    path = cache_dir / DROPPED_FILE
    if keep_from:
        old = load_dropped(path).get("items", [])
        items = items + [i for i in old if i.get("source") in keep_from and i.get("reason", "").endswith("before_ai")]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"generated_at": now.isoformat(), "items": items}, ensure_ascii=False))


FAR_REASONS = ("too_far", "elsewhere", "contest_area")  # dropped for the place, not for being no event


def far_drops(cache_dir: Path) -> set[str]:
    """The source pages of the events the last build dropped for their place."""
    return {i["url"] for i in load_dropped(cache_dir / DROPPED_FILE).get("items", [])
            if i.get("reason") in FAR_REASONS and i.get("url")}


def load_dropped(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


# --- pictures ------------------------------------------------------------------------------------------------------

def _url(u) -> str | None:
    return u.get("url") if isinstance(u, dict) else u


class Pictures:
    """Our copies of the pictures: an address on this site (…/img/<hash>.webp) is a file in img_dir. Sizes from the
    copying's index when it has them (the original's), else read from the file."""

    def __init__(self, img_dir: Path | None, index_path: Path | None = None):
        self.dir = img_dir
        self.sizes: dict[str, tuple[int, int]] = {}
        try:
            urls = json.loads(index_path.read_text()).get("urls", {}) if index_path else {}
        except (OSError, ValueError):
            urls = {}
        for entry in urls.values():
            if entry.get("f") and entry.get("size"):
                self.sizes[entry["f"]] = tuple(entry["size"])
        self._hashes: dict[str, tuple] = {}

    def path(self, url: str | None) -> Path | None:
        name = (url or "").rpartition("/")[2]
        if not self.dir or not _NAME.fullmatch(name) or "/img/" not in (url or ""):
            return None
        p = self.dir / name
        return p if p.exists() else None

    def own(self, url: str | None) -> bool:
        """One of our copies (whether or not the file is here)."""
        return bool(url) and "/img/" in url and bool(_NAME.fullmatch(url.rpartition("/")[2]))

    def size(self, url: str | None) -> tuple[int, int] | None:
        p = self.path(url)
        name = (url or "").rpartition("/")[2]
        if name in self.sizes:
            return self.sizes[name]
        if p is None:
            return None
        try:
            from PIL import Image
            with Image.open(p) as im:
                self.sizes[name] = im.size
        except Exception:  # noqa: BLE001 - a broken file is "unknown size", not a broken report
            return None
        return self.sizes[name]

    def hashes(self, p: Path) -> tuple | None:
        """Two difference hashes of the picture: whole, and its centre square (another crop of the same artwork)."""
        key = str(p)
        if key not in self._hashes:
            try:
                from PIL import Image
                with Image.open(p) as im:
                    whole = _dhash(im.convert("L"))
                    w, h = im.size
                    s = min(w, h)
                    x, y = (w - s) // 2, (h - s) // 2
                    centre = _dhash(im.crop((x, y, x + s, y + s)).convert("L"))
                self._hashes[key] = (whole, centre)
            except Exception:  # noqa: BLE001
                self._hashes[key] = None
        return self._hashes[key]


def _dhash(im, n: int = 8) -> list[bool]:
    px = list(im.resize((n + 1, n)).tobytes())  # one byte a pixel: a grey picture
    return [px[r * (n + 1) + c] > px[r * (n + 1) + c + 1] for r in range(n) for c in range(n)]


def _alike(a: tuple, b: tuple, bits: int = 10) -> bool:
    return min(sum(x != y for x, y in zip(a[0], b[0])), sum(x != y for x, y in zip(a[1], b[1]))) <= bits


# --- scoring -------------------------------------------------------------------------------------------------------

def scored_events(events: list[dict], now: datetime) -> list[dict]:
    """The events the report scores: upcoming, not films."""
    return [e for e in events if over_at(e) >= now and (e.get("categories") or []) != ["kino"]]


def _same(title: str) -> str:
    """A title as compared for "the same event": its words, any case (dedup's norm_title also drops words such as
    "koncert", which tell two events of a source apart here)."""
    return " ".join(title.lower().split())


def _source(e: dict) -> str:
    return ((e.get("sources") or [{}])[0]).get("source_id") or "?"


def _link(e: dict) -> str | None:
    return ((e.get("sources") or [{}])[0]).get("url")


def shared_pictures(events: list[dict]) -> dict[tuple[str, str], int]:
    """(source, picture) -> on how many differently titled events of that source it is the main picture."""
    titles: dict[tuple[str, str], set[str]] = defaultdict(set)
    for e in events:
        if e.get("image") and not church_of(e["image"]):
            titles[(_source(e), _url(e["image"]))].add(_same(e.get("title") or "")[:25])
    return {k: len(v) for k, v in titles.items()}


def score(e: dict, pics: Pictures, shared: dict[tuple[str, str], int]) -> tuple[int, list[str]]:
    """Penalty points and their reasons (the audit's scoring of 21.12.2026)."""
    pts, why = 0, []
    desc = e.get("description") or ""
    n = len((plain(desc) or "").strip())
    for limit, points in ((1, 40), (100, 30), (200, 20), (400, 8)):
        if n < limit:
            pts += points
            why.append("no text" if n == 0 else f"text {n}")
            break
    if desc and not _STYLED.search(desc):
        pts += 4
        why.append("not rewritten")
    if BOILERPLATE.search(desc):
        pts += 10
        why.append("boilerplate")
    main = None if church_of(e.get("image")) else _url(e.get("image"))  # a church's default: none was found
    if not main:
        pts += 25
        why.append("no picture")
    else:
        if wh := pics.size(main):
            side = min(wh)
            if side < 250:
                pts += 20
                why.append(f"tiny picture {wh[0]}x{wh[1]}")
            elif side < 450:
                pts += 12
                why.append(f"small picture {wh[0]}x{wh[1]}")
            if wh[1] and wh[0] / wh[1] > 2.6:
                pts += 6
                why.append("banner picture")
        elif not pics.own(main):
            pts += 5
            why.append("remote picture")
        if (k := shared.get((_source(e), main), 0)) >= SHARED:
            pts += 14
            why.append(f"picture shared x{k}")
        p, q = _extras(e, main, pics)
        pts += p
        why += q
    start = datetime.fromisoformat(e["start"])
    end = datetime.fromisoformat(e["end"]) if e.get("end") else start
    if e.get("all_day") and (end - start).days <= 1:
        pts += 12
        why.append("no hour")
    if not (e.get("venue") or e.get("location_name") or e.get("address")):
        pts += 10
        why.append("no place")
    if not e.get("town"):
        pts += 6
        why.append("no town")
    if not e.get("price") and not e.get("tickets"):
        pts += 2
    return pts, why


def _extras(e: dict, main: str, pics: Pictures) -> tuple[int, list[str]]:
    """A main picture much smaller than an extra one; extras that are copies of each other."""
    files = [p for u in [main, *map(_url, e.get("images") or [])] if (p := pics.path(u))]
    if len(files) < 2 or files[0] != pics.path(main):
        return 0, []
    pts, why = 0, []
    sizes = [pics.size(u) for u in [main, *map(_url, e.get("images") or [])] if pics.path(u)]
    if all(sizes):
        m = min(sizes[0])
        best = max(sizes[1:], key=min)
        if min(best) >= 1.6 * m and m < 700:
            pts += 8
            why.append(f"main picture {sizes[0][0]}x{sizes[0][1]} smaller than an extra {best[0]}x{best[1]}")
    hashes = [h for f in files if (h := pics.hashes(f))]
    alike = sum(_alike(a, b) for a, b in itertools.combinations(hashes, 2))
    if alike:
        pts += 4
        why.append(f"look-alike pictures x{alike}")
    return pts, why


def _brief(e: dict, pts: int, why: list[str], pages: dict[str, str]) -> dict:
    return {"uid": e["uid"], "title": e.get("title") or "", "start": e["start"], "source": _source(e),
            "url": _link(e), **({"page": pages[e["uid"]]} if e["uid"] in pages else {}), "score": pts, "reasons": why}


def site_pages(archive_path: Path | None, base: str | None) -> dict[str, str]:
    """uid -> the event's page on the site, from the page archive (archive.json.gz, beside events.json): every live
    event's address, and those of events gone lately (their pages stay)."""
    if not archive_path or not base:
        return {}
    try:
        recs = json.loads(gzip.decompress(archive_path.read_bytes())).get("events") or {}
    except (OSError, ValueError, EOFError):
        return {}
    return {uid: f"{base.rstrip('/')}/{r['path']}" for uid, r in recs.items() if r.get("path")}


def _distinct(rows: list[dict], n: int) -> list[dict]:
    """The first n rows with different titles (62 performances of one play are one problem)."""
    seen, out = set(), []
    for r in rows:
        key = (r["source"], _same(r["title"]))
        if key not in seen:
            seen.add(key)
            out.append(r)
            if len(out) == n:
                break
    return out


# --- first-seen ledger ---------------------------------------------------------------------------------------------

def load_ledger(path: Path | None) -> dict:
    try:
        return json.loads(gzip.decompress(path.read_bytes())) if path else {}
    except (OSError, ValueError, EOFError):
        return {}


def update_ledger(previous: dict, events: list[dict], now: datetime) -> tuple[dict, set[str]]:
    """uid -> first_seen, last_seen, title, start, sources: carried over from the last report, this build's events
    added or refreshed, entries unseen for LEDGER_DAYS forgotten. Returns the ledger and the uids new to it."""
    stamp = now.isoformat(timespec="seconds")
    known = dict(previous.get("events") or {})
    new = set()
    for e in events:
        rec = known.get(e["uid"])
        if rec is None:
            new.add(e["uid"])
            rec = {"first_seen": stamp}
        known[e["uid"]] = {**rec, "last_seen": stamp, "title": e.get("title"), "start": e["start"],
                           "sources": [s.get("source_id") for s in e.get("sources") or []]}
    cutoff = now - timedelta(days=LEDGER_DAYS)
    known = {u: r for u, r in known.items() if datetime.fromisoformat(r["last_seen"]) >= cutoff}
    return {"started": previous.get("started") or stamp, "events": known}, (new if previous else set())


def found_late(rec: dict, started: str) -> bool:
    """First seen less than LATE before the event starts (or after it began). An event already there when the
    ledger was started cannot be measured."""
    if rec["first_seen"] == started:
        return False
    return datetime.fromisoformat(rec["first_seen"]) > datetime.fromisoformat(rec["start"]) - LATE


# --- the report ----------------------------------------------------------------------------------------------------

def build(events: list[dict], now: datetime, pics: Pictures, previous: dict | None = None,
          ledger: dict | None = None, dropped: dict | None = None,
          pages: dict[str, str] | None = None) -> tuple[dict, dict]:
    """(the report, the new ledger). previous: the last report's quality.json; ledger: its first_seen ledger; pages:
    uid -> the event's page on the site (site_pages)."""
    pages = pages or {}
    previous = previous or {}
    upcoming = scored_events(events, now)
    shared = shared_pictures(upcoming)
    rows = [_brief(e, *score(e, pics, shared), pages) for e in upcoming]
    rows.sort(key=lambda r: (-r["score"], r["start"], r["title"]))
    # IDs the owner copies back to point at a case ("2112-1807-W3", "2112-1807-D41"): the report's day and time, then
    # W and its place among the scored events, D among the dropped ones (quality.json keeps them).
    stamp = now.astimezone(WARSAW).strftime("%d%m-%H%M")
    for n, r in enumerate(rows, 1):
        r["id"] = f"{stamp}-W{n}"
    if dropped and dropped.get("items"):
        dropped = {**dropped, "items": [{**i, "id": f"{stamp}-D{n}"} for n, i in enumerate(sorted(
            dropped["items"], key=lambda i: (_reason_order(i.get("reason")), i.get("distance_km") or 0,
                                             i.get("source") or "", i.get("start") or "")), 1)]}
    new_ledger, new_uids = update_ledger(ledger or {}, events, now)
    started = new_ledger["started"]
    measured = bool(ledger)

    by_source: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_source[r["source"]].append(r)
    # Every upcoming event a source is among the sources of, first or not: a source that stays and leads fewer
    # (another ticket shop now first in eleven concerts) did not shrink (21.12.2026).
    listed: dict[str, int] = defaultdict(int)
    for e in upcoming:
        for sid in {s.get("source_id") for s in e.get("sources") or []}:
            listed[sid] += 1
    sources = {}
    for sid, rs in by_source.items():
        recs = [new_ledger["events"][r["uid"]] for r in rs]
        sources[sid] = {
            "events": len(rs), "listed": listed[sid], "average": round(sum(r["score"] for r in rs) / len(rs), 1),
            "poor": sum(r["score"] >= POOR for r in rs),
            "new": sum(r["uid"] in new_uids for r in rs) if measured else None,
            "late": sum(found_late(rec, started) for rec in recs) if measured else None,
            "worst": _distinct(rs, WORST_PER_SOURCE),
        }
    def short(w: str) -> bool:
        return w == "no text" or (w.startswith("text ") and int(w[5:]) < 200)

    gaps = {key: sum(any(test(w) for w in r["reasons"]) for r in rows) for key, test in (
        ("no picture", lambda w: w == "no picture"),
        ("small or tiny main picture", lambda w: w.startswith(("small picture", "tiny picture"))),
        ("description under 200 characters", short),
        ("no hour (single day)", lambda w: w == "no hour"), ("no place", lambda w: w == "no place"),
        (f"picture shared by {SHARED}+ events of its source", lambda w: w.startswith("picture shared")))}
    score_of = {r["uid"]: r["score"] for r in rows}
    reasons_of = {r["uid"]: r["reasons"] for r in rows}
    report = {
        "generated_at": now.isoformat(timespec="seconds"),
        "previous_at": previous.get("generated_at"),
        "scored": len(rows), "poor": sum(r["score"] >= POOR for r in rows),
        "poor_sources": sum(1 for s in sources.values() if s["poor"]), "gaps": gaps,
        "sources": dict(sorted(sources.items(), key=lambda kv: (-kv[1]["average"], kv[0]))),
        "worst": _distinct(rows, WORST),
        "dropped": dropped or {},
        "changes": changes(previous, rows, sources, events, now, dropped, pages),
        # For the next report's comparison: every scored event, briefly.
        "events": [{**{k: e.get(k) for k in ("uid", "title", "start", "end", "all_day")},
                    "sources": [{"source_id": s.get("source_id"), "url": s.get("url")} for s in e.get("sources") or []],
                    "score": score_of[e["uid"]], "reasons": reasons_of[e["uid"]]} for e in upcoming],
    }
    return report, new_ledger


def _drop_key(i: dict) -> tuple:
    return i.get("source") or "", _same(i.get("title") or ""), (i.get("start") or "")[:10]


def changes(previous: dict, rows: list[dict], sources: dict, events: list[dict], now: datetime,
            dropped: dict | None = None, pages: dict[str, str] | None = None) -> dict:
    """What got worse since the last report: upcoming events gone, events dropped that the last build did not drop,
    events looking worse, new poor events, events whose day changed, sources worse or shrunk. Empty with no last
    report."""
    if not previous.get("events"):
        return {}
    before = {e["uid"]: e for e in previous["events"]}
    new_poor = [r for r in rows if r["score"] >= POOR and r["uid"] not in before]
    got_worse = []
    for r in rows:
        if (old := before.get(r["uid"])) is None:
            continue
        was = old.get("score", 0)
        if r["score"] - was >= WORSE_EVENT or (was < POOR <= r["score"]):
            # The reasons it did not have before (a last report without reasons: all of them).
            had = set(old["reasons"]) if "reasons" in old else set()
            got_worse.append({**r, "was": was, "new_reasons": [w for w in r["reasons"] if w not in had]})
    got_worse.sort(key=lambda r: (r["was"] - r["score"], r["start"]))
    worse = {}
    listed_now: dict[str, int] = defaultdict(int)
    for e in scored_events(events, now):
        for sid in {s.get("source_id") for s in e.get("sources") or []}:
            listed_now[sid] += 1
    for sid, old in (previous.get("sources") or {}).items():
        now_ = sources.get(sid)
        n = now_["events"] if now_ else 0
        was, still = old.get("listed", old["events"]), listed_now[sid]  # among an event's sources, first or not
        if was >= SHRUNK_MIN and still < SHRUNK_SHARE * was:
            worse[sid] = {"events": [was, still], "average": [old["average"], now_ and now_["average"]],
                          "why": "fewer upcoming events"}
        elif now_ and min(old["events"], n) >= WORSE_MIN and now_["average"] - old["average"] >= WORSE_BY:
            worse[sid] = {"events": [old["events"], n], "average": [old["average"], now_["average"]],
                          "why": "average worse"}
    diff = compare(previous["events"], events, now)
    day_changed = [{**m, "was": m["start"]} for m in diff["moved"] if m["now"][:10] != m["start"][:10]]
    items = (dropped or {}).get("items") or []
    known = {_drop_key(i) for i in (previous.get("dropped") or {}).get("items") or []}
    newly_dropped = [i for i in items if _drop_key(i) not in known]
    # A disappeared event this build dropped (the same title from one of its sources): why.
    why = {(i.get("source"), _same(i.get("title") or "")): i.get("reason") for i in items}
    # Its page on the site (kept a while after an event is gone), by its uid in the last report.
    uid_of = {(e.get("title"), e["start"]): e["uid"] for e in previous["events"]}
    lost = []
    for r in diff["lost"]:
        reason = next((why[k] for k in ((sid, _same(r["title"])) for sid in r["sources"]) if k in why), None)
        page = (pages or {}).get(uid_of.get((r["title"], r["start"]), ""))
        lost.append({**r, **({"dropped": reason} if reason else {}), **({"page": page} if page else {})})
    out = {"disappeared": lost, "newly_dropped": newly_dropped, "got_worse": got_worse, "new_poor": new_poor,
           "day_changed": day_changed, "sources_worse": worse}
    return {k: v for k, v in out.items() if v}


# --- markdown ------------------------------------------------------------------------------------------------------
# Read on GitHub (the private repository's README and the changes issue): what changed first, then the poorest events
# with a mark for each problem, then everything dropped and the sources, folded (22.12.2026).

def _cell(text) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def _when(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d:%d.%m.%Y}" if (d.hour, d.minute) == (0, 0) else f"{d:%d.%m.%Y %H:%M}"


def _title(r: dict, width: int = 70) -> str:
    """The title linked to the event's page on our site, else to its source's page."""
    t = _cell(r["title"])[:width]
    link = r.get("page") or r.get("url")
    return f"[{t}]({link})" if link else t


def _source_cell(name: str, r: dict) -> str:
    """The source, linked to the source's page when the title links to ours."""
    return f"[{_cell(name)}]({r['url']})" if r.get("page") and r.get("url") else _cell(name)


def _id(r: dict) -> str:
    return f"`{r['id']}`" if r.get("id") else ""


def _dot(score: float) -> str:
    return "🔴" if score >= 45 else "🟠" if score >= POOR else "🟡" if score >= 15 else "⚪"


# The three things an event can lack, each a column of the event tables.
COLUMNS = (("text", "📝 Text"), ("picture", "🖼️ Picture"), ("where", "📍 When / where"))
# Each reason's mark: (column, mark, meaning in the legend). A number after the mark is the text's length or the size.
MARKS = (
    ("no text", "text", "🚫", "no description"),
    ("text ", "text", "✂️", "short description (its length in characters)"),
    ("not rewritten", "text", "✍️", "the source's text, not rewritten"),
    ("boilerplate", "text", "🧹", "page leftovers in the text (Czytaj więcej, tracking links…)"),
    ("no picture", "picture", "🚫", "no picture"),
    ("tiny picture", "picture", "🔬", "tiny picture, under 250 px (its size)"),
    ("small picture", "picture", "🔍", "small picture, under 450 px (its size)"),
    ("banner picture", "picture", "📏", "banner-shaped picture"),
    ("picture shared", "picture", "♻️", f"one picture on {SHARED}+ events of the source (a logo or stock photo)"),
    ("main picture", "picture", "↕️", "main picture much smaller than an extra one"),
    ("look-alike", "picture", "👯", "extra pictures that look alike"),
    ("remote picture", "picture", "🌐", "picture not copied to the site"),
    ("no hour", "where", "🕐", "no hour (a single day)"),
    ("no place", "where", "📍", "no place"),
    ("no town", "where", "🏙️", "no town"),
)
# Marks that alone do not put an event in a column's group (they cost few points).
_MINOR = {"✍️", "👯", "🌐"}


def _mark(reason: str) -> tuple[str, str, str] | None:
    """(column, mark, detail) of a reason: ("text", "✂️", "74") for "text 74"."""
    for prefix, column, mark, _ in MARKS:
        if reason == prefix or reason.startswith(prefix):
            detail = ""
            if mark == "✂️":
                detail = reason[5:]
            elif m := re.search(r"(\d+)x(\d+)", reason):
                detail = f"{m[1]}×{m[2]}"
            elif m := re.search(r"x(\d+)$", reason):
                detail = f"×{m[1]}"
            return column, mark, detail
    return None


def _marks(reasons: list[str]) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for w in reasons:
        if m := _mark(w):
            out[m[0]].append(m[1:])
    return out


def _mark_cell(marks: list[tuple[str, str]]) -> str:
    return " ".join(f"{m}\u2060{d}" if d else m for m, d in marks)  # a word joiner: the number stays by its mark


def _event_table(rows: list[dict], source: bool = True, was: bool = False) -> list[str]:
    """Score, event, start (source), a column of marks for each thing it lacks, its ID."""
    head = ["Score", "Event", "Start", *(["Source"] if source else []), *(c for _, c in COLUMNS), "ID"]
    out = ["| " + " | ".join(head) + " |", "|---:|---|---|" + ("---|" if source else "") + "---|" * len(COLUMNS)
           + "---|"]
    for r in rows:
        marks = _marks(r.get("new_reasons", r["reasons"]) if was else r["reasons"])
        score = f"{_dot(r['score'])} {r['score']}" + (f" <sub>was {r['was']}</sub>" if was else "")
        event = _title(r) if source or not r.get("page") or not r.get("url") else \
            f"{_title(r)} <sub>[source ↗]({r['url']})</sub>"
        cells = [score, event, _when(r["start"]), *([_source_cell(r["source"], r)] if source else []),
                 *(_mark_cell(marks.get(k, [])) for k, _ in COLUMNS), _id(r)]
        out.append("| " + " | ".join(str(c) for c in cells) + " |")
    return out


def _group(r: dict) -> tuple[str, ...]:
    """The columns an event really lacks something in (a minor mark alone, or a text of 200 characters or more, does
    not count)."""
    def serious(mark: str, detail: str) -> bool:
        return mark not in _MINOR and not (mark == "✂️" and int(detail) >= 200)

    marks = _marks(r["reasons"])
    return tuple(k for k, _ in COLUMNS if any(serious(*m) for m in marks.get(k, [])))


def legend(report: dict) -> list[str]:
    counts: dict[str, int] = defaultdict(int)
    for e in report.get("events") or []:
        for key in {(m[1], m[0]) for w in e.get("reasons") or [] if (m := _mark(w))}:
            counts[key] += 1
    out = ["<details><summary><b>Legend</b>: what each mark means, and how many upcoming events have it</summary>", "",
           "| | Meaning | Events |", "|---|---|---:|"]
    for _, column, mark, meaning in MARKS:
        out.append(f"| {mark} | {dict(COLUMNS)[column].split(' ', 1)[1].lower()}: {meaning} | "
                   f"{counts.get((mark, column), 0)} |")
    out += ["", f"Score: penalty points; 🔴 45+, 🟠 {POOR}+ (poor), 🟡 15+. To point at a case, copy its ID (last "
            "column): the report's day and time, W for a scored event, D for a dropped one.", "", "</details>", ""]
    return out


def poorest_md(rows: list[dict]) -> list[str]:
    """The poorest events, grouped by what they lack (text, picture, when/where), most lacking first."""
    groups: dict[tuple[str, ...], list[dict]] = defaultdict(list)
    for r in rows:
        groups[_group(r)].append(r)
    names = {"text": "text", "picture": "picture", "where": "when / where"}
    out = []
    for key in sorted(groups, key=lambda k: (-len(k), -len(groups[k]))):
        label = " + ".join(dict(COLUMNS)[k].split(" ", 1)[0] for k in key) or "➖"
        what = ", ".join(names[k] for k in key) or "only minor things"
        out += [f"### {label} &nbsp; {what[0].upper() + what[1:]} ({len(groups[key])})", "",
                *_event_table(groups[key]), ""]
    return out


# Why the build dropped an event: (mark, label), in the order the report lists them.
DROP_REASONS = {
    "no_location": ("📍", "No place found"),
    "too_far": ("🗺️", "Too far"),
    "elsewhere": ("🌐", "Online or in a far city"),
    "contest_area": ("🏆", "Contest outside the area"),
    "contest_school": ("🏫", "Contest for one school's pupils"),
    "contest_none": ("🗳️", "A poll or a collection, nothing to win"),
    "contest_over": ("🏁", "Contest already over, by its own text"),
    "no_hours": ("⏰", "Masses with no known hours"),
    "month_only": ("🗓️", "Only a month, no day"),
    "junk": ("🚮", "Junk title"),
    "copied_event": ("📋", "A profile's copy of an event"),
    "junk_before_ai": ("⏭️", "Skipped before AI: junk title"),
    "no_date_before_ai": ("⏭️", "Skipped before AI: no date in the text"),
}
LIST_CAP = 200  # rows per section of the readable report (quality.json has them all)


def _reason_order(reason: str | None) -> int:
    return list(DROP_REASONS).index(reason) if reason in DROP_REASONS else 99


def _reason(reason: str | None) -> str:
    mark, label = DROP_REASONS.get(reason or "", ("❔", reason or "?"))
    return f"{mark} {label}"


def _dropped_tables(items: list[dict], level: str = "####", folded: bool = False) -> list[str]:
    by_reason: dict[str, list[dict]] = defaultdict(list)
    for i in items:
        by_reason[i.get("reason", "?")].append(i)
    out = []
    for reason in sorted(by_reason, key=lambda r: (_reason_order(r), r)):
        rows = sorted(by_reason[reason], key=lambda i: (i.get("distance_km") or 0, i.get("source") or "",
                                                        i.get("start") or ""))
        far = reason == "too_far"
        head = f"{_reason(reason)} ({len(rows)})"
        out += ([f"<details><summary><b>{head}</b></summary>", ""] if folded else [f"{level} {head}", ""])
        out += ["| Event | Start | Source |" + (" km |" if far else "") + " ID |",
                "|---|---|---|" + ("---:|" if far else "") + "---|"]
        out += [f"| {_title(i)} | {_when(i['start']) if i.get('start') else '–'} | {_cell(i.get('source'))} |"
                + (f" {i.get('distance_km', '–')} |" if far else "") + f" {_id(i)} |" for i in rows[:LIST_CAP]]
        if len(rows) > LIST_CAP:
            out += ["", f"{len(rows) - LIST_CAP} more in quality.json."]
        out += ["", "</details>", ""] if folded else [""]
    return out


CHANGES = (("disappeared", "❌", "disappeared"), ("newly_dropped", "🗑️", "newly dropped"),
           ("got_worse", "📉", "looking worse"), ("new_poor", "🆕", "new poor"), ("day_changed", "📆", "day changed"),
           ("sources_worse", "🏚️", "sources worse"))


def changes_md(report: dict) -> list[str]:
    ch = report["changes"]
    out = [" · ".join(f"{mark} **{len(ch.get(key) or [])}** {label}" for key, mark, label in CHANGES), ""]
    if ch.get("disappeared"):
        out += [f"### ❌ Upcoming events that disappeared ({len(ch['disappeared'])})", "",
                "| Event | Start | Sources | Dropped now as |", "|---|---|---|---|"]
        out += [f"| {_title(r)} | {_when(r['start'])} | {_source_cell(', '.join(r['sources']), r)} | "
                f"{_reason(r['dropped']) if r.get('dropped') else '–'} |" for r in ch["disappeared"][:LIST_CAP]]
        out.append("")
    if ch.get("newly_dropped"):
        out += [f"### 🗑️ Dropped now, not by the last build ({len(ch['newly_dropped'])})", "",
                *_dropped_tables(ch["newly_dropped"])]
    if ch.get("got_worse"):
        out += [f"### 📉 Looking worse ({len(ch['got_worse'])})", "",
                f"{WORSE_EVENT}+ points worse than in the last report, or poor now; the marks are its new problems.",
                "", *_event_table(ch["got_worse"][:LIST_CAP], was=True), ""]
    if ch.get("new_poor"):
        out += [f"### 🆕 New poor events ({len(ch['new_poor'])})", "", *_event_table(ch["new_poor"][:LIST_CAP]), ""]
    if ch.get("day_changed"):
        out += [f"### 📆 Events whose day changed ({len(ch['day_changed'])})", "", "| Event | Was | Now | Sources |",
                "|---|---|---|---|"]
        out += [f"| {_title(r)} | {_when(r['was'])} | {_when(r['now'])} | {_cell(', '.join(r['sources']))} |"
                for r in ch["day_changed"][:LIST_CAP]]
        out.append("")
    if ch.get("sources_worse"):
        out += ["### 🏚️ Sources worse", "", "| Source | Why | Upcoming events | Average |", "|---|---|---|---|"]
        for sid, s in ch["sources_worse"].items():
            a = s["average"]
            out.append(f"| {_cell(sid)} | {s['why']} | {s['events'][0]} → {s['events'][1]} | "
                       f"{a[0]} → {a[1] if a[1] is not None else '–'} |")
        out.append("")
    return out


def markdown(report: dict) -> str:
    when = _when(report["generated_at"])
    drops = (report.get("dropped") or {}).get("items") or []
    out = [f"# 📋 Quality report, {when}", "",
           f"> **{report['scored']}** upcoming events scored (films left out) · 🟠 **{report['poor']} poor** "
           f"(score ≥ {POOR}) from {report['poor_sources']} sources · 🗑️ **{len(drops)}** dropped by the last build "
           f"(those outside the dates not counted)", ""]
    if report.get("run"):
        out += run_report.markdown(report["run"], report.get("previous_run") or {})
    if report.get("buildings"):  # /co-tu-powstaje/: finished is the owner's word or an article's, never the register's
        out += ["## 🏗️ Co tu powstaje: finished?", "", "New on these plots in the county's register of buildings. Say which are finished.", ""]
        out += [f"- {_cell(b['title'])}, since {b['since']}: [map](https://www.google.com/maps/search/?api=1&query={b['at'][1]},{b['at'][0]})" for b in report["buildings"]] + [""]
    # 1. What changed since the last report
    if report.get("previous_at"):
        out += [f"## 🔔 Changes since {_when(report['previous_at'])}", ""]
        out += changes_md(report) if report["changes"] else ["✅ None.", ""]
    # 2. The poorest events
    out += [f"## 🔎 The {len(report['worst'])} poorest events", "",
            "Distinct titles, grouped by what they lack; worst first in each group. A title opens the event's page on "
            "our site, its source the page it came from.", "", *legend(report),
            *poorest_md(report["worst"])]
    # 3. Everything dropped, folded
    out += [f"## 🗑️ Everything the last build dropped ({len(drops)})", ""]
    if report.get("dropped", {}).get("generated_at"):
        out += [f"By the build of {_when(report['dropped']['generated_at'])}.", ""]
    out += _dropped_tables(drops, folded=True) if drops else ["None recorded.", ""]
    # 4. Sources
    out += ["## 📊 Sources", "", f"Worst average first. New: events first seen in this build; late: upcoming events "
            f"first seen less than {LATE.days} days before they start.", "",
            "| Source | Events | Average | Poor | New | Late |", "|---|---:|---:|---:|---:|---:|"]
    for sid, s in report["sources"].items():
        out.append(f"| {_cell(sid)} | {s['events']} | {_dot(s['average'])} {s['average']} | {s['poor'] or ''} | "
                   f"{'–' if s['new'] is None else s['new']} | {'–' if s['late'] is None else s['late']} |")
    out += ["", "### Worst events per source", "", f"Sources with a poor event, {WORST_PER_SOURCE} worst distinct "
            "titles each.", ""]
    for sid, s in report["sources"].items():
        if s["poor"]:
            out += [f"<details><summary><b>{_cell(sid)}</b> · {_dot(s['average'])} average {s['average']} · "
                    f"{s['poor']} of {s['events']} poor</summary>", "", *_event_table(s["worst"], source=False), "",
                    "</details>", ""]
    return "\n".join(out).rstrip() + "\n"


# --- the command ---------------------------------------------------------------------------------------------------

def _previous(path: Path | None) -> tuple[dict, dict]:
    """The last report and its ledger: a folder holding quality.json and first_seen.json.gz, or the quality.json."""
    if not path:
        return {}, {}
    folder = path if path.is_dir() else path.parent
    report = path / "quality.json" if path.is_dir() else path
    try:
        prev = json.loads(report.read_text())
    except (OSError, ValueError):
        prev = {}
    return prev, load_ledger(folder / LEDGER_FILE)


def run(events_path: Path, out_dir: Path, now: datetime, previous: Path | None = None, img_dir: Path | None = None,
        index_path: Path | None = None, dropped_path: Path | None = None, site: str | None = None,
        this_run: dict | None = None) -> dict:
    """Write quality.json, quality.md, first_seen.json.gz (and changes.md when something changed) into out_dir.
    site: the site's address, for links to the events' pages (from archive.json.gz beside events.json).
    this_run: what the build did (run_report.collect), the report's top."""
    events = json.loads(events_path.read_text())
    prev, ledger = _previous(previous)
    pics = Pictures(img_dir if img_dir is not None else events_path.parent / "img", index_path)
    report, new_ledger = build(events, now, pics, prev, ledger, load_dropped(dropped_path) if dropped_path else {},
                               site_pages(events_path.parent / ARCHIVE_FILE, site))
    try:
        places = json.loads((events_path.parent / "co-tu-powstaje" / "dane.json").read_text())["items"]
    except (OSError, ValueError, KeyError):
        places = []
    report["buildings"] = [{"title": p["title"], "since": p["ew"], "at": p["at"]} for p in places if p.get("ew") and p.get("st") != "gotowe"]
    if this_run:
        report["run"] = this_run
        report["previous_run"] = prev.get("run") or {}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "quality.json").write_text(json.dumps(report, ensure_ascii=False, indent=0))
    (out_dir / "quality.md").write_text(markdown(report))
    (out_dir / LEDGER_FILE).write_bytes(gzip.compress(json.dumps(new_ledger, ensure_ascii=False).encode()))
    changed = out_dir / "changes.md"
    if report["changes"]:
        text = "\n".join([f"Quality report of {_when(report['generated_at'])}: changes since "
                          f"{_when(report['previous_at'])}.", "", *changes_md(report)])
        changed.write_text(text[:ISSUE_CHARS])
    elif changed.exists():
        changed.unlink()
    return report


def counts(report: dict) -> str:
    """One line for the build's public log: numbers only, never a title or a source."""
    ch = report["changes"]
    return (f"quality: {report['scored']} events scored, {report['poor']} poor events, "
            f"{len(ch.get('sources_worse', {}))} sources worse, {len(ch.get('new_poor', []))} new poor, "
            f"{len(ch.get('got_worse', []))} looking worse, {len(ch.get('newly_dropped', []))} newly dropped, "
            f"{len(ch.get('disappeared', []))} disappeared, {len(ch.get('day_changed', []))} day changed, "
            f"{len((report.get('dropped') or {}).get('items') or [])} dropped")
