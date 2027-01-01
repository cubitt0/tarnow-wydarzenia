"""Events that fell off their source's list while their own page still announces them.

A list shows a window: a news section its newest articles, a search its first pages. An event read from it vanished
from the calendar once the list moved on, weeks before its day (26.12.2026: a run in May, a show with tickets on sale).
So an upcoming event of the last build that the source no longer lists is looked up on its own page, every build: it
stays while the page is there, names the event and its day, and says nothing of it being called off.

An event that has already gone from the site is looked up too while the archive remembers it (archive.py, GONE_DAYS), when
its source can read it whole from its own page: what one build lost, the next brings back (29.12.2026: twelve events
of two sources, each still announced)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from rapidfuzz import fuzz
from unidecode import unidecode

from . import http, snapshot
from .dedup import norm_title, norm_url
from .htmltext import html_to_text
from .models import Event
from .sources.base import around_title, names_day

log = logging.getLogger(__name__)

TYPES = {"html_ai", "jsonld"}  # sources that read a list of pages (a feed's articles are kept by rss.py)
MAX_PAGES = 40     # of a source in one build, those not looked up for the longest time first; the others wait their turn
MAX_SHARED = 2     # a page that more events than this name is a list or a programme, not an event's own
UNSURE_DAYS = 3    # a page that gives no answer: the event stays this long after it was last seen announced
SAME_TITLE = 80
NEAR = 200         # characters around the title where a page says it is called off
_OFF = re.compile(r"\b(odwolan[aeyo]|anulowan[aeyo]|przelozon[aeyo]|nie odbedzie sie)\b")


def settings_key(cfg) -> str:
    """The source's settings: an event the owner's change left out is not brought back."""
    return hashlib.sha1(json.dumps([cfg.type, cfg.url, cfg.options], sort_keys=True, default=str).encode()).hexdigest()[:12]


def announces(html: str, url: str, title: str, day: date) -> bool:
    text = html_to_text(html, url) or ""
    plain = unidecode(text).lower()
    # Near its title: a shop's page also says when an order is cancelled
    if _OFF.search(unidecode(around_title(text, title, NEAR)).lower()) or re.search(r"schema\.org/Event(Cancelled|Postponed)", html):
        return False
    words = {w for w in re.findall(r"[a-z]{4,}", unidecode(title).lower())}
    if words and sum(w in plain for w in words) * 2 < len(words):
        return False
    return names_day(text, day) or day.isoformat() in html


def _off_list(cfg, before: Iterable[dict], now: list[Event], today: date, shared: bool = True) -> list[list[dict]]:
    """The upcoming events of before that are not among now's, those of one page together, the nearest first. shared: the
    page may be a list of several events."""
    def page_of(d: dict) -> str:
        return norm_url(d["source"]["url"].split("#")[0])
    before = list(before)
    named = defaultdict(set)  # an event listed twice, for its day and with its hour, is one
    for d in before:
        named[page_of(d)].add((norm_title(d["title"]), d["start"][:10]))
    lists = {norm_url(u) for u in [cfg.url, *(cfg.options.get("pages") or [])]}
    listed = {norm_url(e.source.url.split("#")[0]) for e in now}
    out: dict[str, list[dict]] = {}
    for d in before:
        url = d["source"]["url"].split("#")[0]
        key, day = page_of(d), d["start"][:10]
        if (day < today.isoformat() or d.get("cancelled") or not url.startswith("http") or not urlsplit(url).path.strip("/")
                or key in lists or key in listed or shared and (len(named[key]) > MAX_SHARED or http._on_proxied_host(url))):
            continue
        if any(e.start.date().isoformat() == day
               and fuzz.token_set_ratio(norm_title(e.title), norm_title(d["title"])) >= SAME_TITLE for e in now):
            continue  # listed under another address
        out.setdefault(key, []).append(d)
    return sorted(out.values(), key=lambda page: min(d["start"] for d in page))


def _gone(cfg, archived: Iterable[dict]) -> list[dict]:
    """The source's events the site no longer has, as the archive keeps them; not those left out for their place."""
    out = []
    for rec in archived:
        if rec.get("gone") and rec.get("why") != "far":
            ev = rec["event"]
            out += [{**ev, "source": r} for r in ev.get("sources") or [ev["source"]] if r["source_id"] == cfg.id][:1]
    return out


def keep_announced(sources, stats: dict, by_source: dict, previous: dict, cache_dir: Path, today: date,
                   archived: Iterable[dict] = ()) -> list[Event]:
    """The events gained; added to by_source too, so that the next build looks them up again."""
    path = cache_dir / "off-list.json"
    try:
        seen: dict[str, float] = json.loads(path.read_text())
    except (OSError, ValueError):
        seen = {}
    now = time.time()

    def seen_key(src, page: list[dict]) -> str:
        return f"{src.cfg.id}|{page[0]['source']['url'].split('#')[0]}"

    def unsure(src, read: float, page: list[dict]) -> list[Event]:
        """No answer says nothing about the event: it stays a few days, counted from the first build without one (read, the
        last build's time, moves on with each)."""
        key = seen_key(src, page)
        seen[key] = min(seen.get(key, read), read)
        return [snapshot.restore(d) for d in page] if now - seen[key] < UNSURE_DAYS * 86400 else []

    def on_page(job) -> list[Event]:
        src, read, page, back = job
        url = page[0]["source"]["url"].split("#")[0]
        try:
            html = http.get(url, retries=0, insecure=bool(src.cfg.options.get("insecure_tls"))).text
        except Exception as e:  # noqa: BLE001 - one page must not cost the others
            if back or isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (404, 410):
                return []
            return unsure(src, read, page)
        kept = [d for d in page if announces(html, url, d["title"], date.fromisoformat(d["start"][:10]))]
        if not kept:
            return []
        seen[seen_key(src, page)] = now
        if back:  # the archive's copy is the finished event, not what the source said
            days = {d["start"][:10] for d in kept}
            return [e for e in src._events(html, url) if e and e.start.date().isoformat() in days]
        return [snapshot.restore(d) for d in kept]

    def by_itself(src, read: float, page: list[dict], back: bool) -> list[Event]:
        """The source reads the event again in its own way (Facebook's pages: a copy of the last days, one at a time)."""
        try:
            ev = src.look_up(page[0]["source"]["url"])
        except LookupError:
            return [] if back else unsure(src, read, page)
        if ev:
            seen[seen_key(src, page)] = now
        return [ev] if ev else []

    todo, found, looked = [], [], 0
    for src in sources:
        cfg, rec = src.cfg, previous.get(src.cfg.id) or {}
        own_way = hasattr(src, "look_up")
        if not (own_way or cfg.type in TYPES) or cfg.id not in by_source or not (stats.get(cfg.id) or {}).get("ok"):
            continue
        before, same = rec.get("events") or [], rec.get("cfg", settings_key(cfg)) == settings_key(cfg)
        off = _off_list(cfg, before if same else [], by_source[cfg.id], today, shared=not own_way)
        back = []
        if own_way or cfg.type == "jsonld":  # read whole without the AI, through the source's own rules
            had = {seen_key(src, p) for p in off}
            # After a change of the settings the last build's too, read anew under the new ones: a show in April, its page
            # still there, went from the site because another option had been added to its source (2.1.2027).
            lost = [*([] if same else before), *_gone(cfg, archived)]
            back = [p for p in _off_list(cfg, lost, by_source[cfg.id], today, shared=not own_way)
                    if seen_key(src, p) not in had]
        jobs = [(src, rec.get("t", 0), p, False) for p in off] + [(src, 0, p, True) for p in back]
        looked += len(jobs)
        if own_way:
            found += [(src, by_itself(*job)) for job in jobs]
            continue
        jobs.sort(key=lambda job: seen.get(seen_key(src, job[2]), 0))
        todo += jobs[:MAX_PAGES]
        found += [(src, unsure(src, read, page)) for _, read, page, gone in jobs[MAX_PAGES:] if not gone]

    with ThreadPoolExecutor(max_workers=8) as pool:
        found += [(job[0], got) for job, got in zip(todo, pool.map(on_page, todo))]
    out = []
    for src, got in found:
        sid = src.cfg.id
        by_source[sid] += got
        out += got
        if got:
            stats[sid]["events"] = stats[sid].get("events", 0) + len(got)
            stats[sid]["off_list"] = stats[sid].get("off_list", 0) + len(got)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: t for k, t in seen.items() if now - t < 30 * 86400}))
    if looked:
        log.info("off their lists: %d pages of events looked up, %d events still announced", looked, len(out))
    return out
