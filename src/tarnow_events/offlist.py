"""Events that fell off their source's list while their own page still announces them.

A list shows a window: a news section its newest articles, a search its first pages. An event read from it vanished
from the calendar once the list moved on, weeks before its day (26.12.2026: a run in May, a show with tickets on sale).
So an upcoming event of the last build that the source no longer lists is looked up on its own page, every build: it
stays while the page is there, names the event and its day, and says nothing of it being called off."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import Counter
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
MAX_PAGES = 15     # of a source, the nearest events first
MAX_SHARED = 2     # a page more events than this name is a list or a programme, not an event's own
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


def _candidates(cfg, before: list[dict], now: list[Event], today: date) -> list[dict]:
    pages = Counter(norm_url(d["source"]["url"].split("#")[0]) for d in before)
    lists = {norm_url(u) for u in [cfg.url, *(cfg.options.get("pages") or [])]}
    listed = {norm_url(e.source.url.split("#")[0]) for e in now}
    out = []
    for d in before:
        url = d["source"]["url"].split("#")[0]
        key, day = norm_url(url), d["start"][:10]
        if (day < today.isoformat() or d.get("cancelled") or not url.startswith("http") or not urlsplit(url).path.strip("/")
                or key in lists or key in listed or pages[key] > MAX_SHARED or http._on_proxied_host(url)):
            continue
        if any(e.start.date().isoformat() == day
               and fuzz.token_set_ratio(norm_title(e.title), norm_title(d["title"])) >= SAME_TITLE for e in now):
            continue  # listed under another address
        out.append(d)
    return sorted(out, key=lambda d: d["start"])[:MAX_PAGES]


def keep_announced(sources, stats: dict, by_source: dict, previous: dict, cache_dir: Path, today: date) -> list[Event]:
    """The events gained; added to by_source too, so that the next build looks them up again."""
    path = cache_dir / "off-list.json"
    try:
        seen: dict[str, float] = json.loads(path.read_text())
    except (OSError, ValueError):
        seen = {}
    now = time.time()
    todo = []
    for src in sources:
        cfg, rec = src.cfg, previous.get(src.cfg.id) or {}
        if (cfg.type not in TYPES or cfg.id not in by_source or not (stats.get(cfg.id) or {}).get("ok")
                or rec.get("cfg", settings_key(cfg)) != settings_key(cfg)):
            continue
        todo += [(cfg, rec.get("t", 0), d) for d in _candidates(cfg, rec.get("events") or [], by_source[cfg.id], today)]

    def stays(job) -> bool:
        cfg, read, d = job
        url = d["source"]["url"].split("#")[0]
        key = f"{cfg.id}|{url}"
        try:
            html = http.get(url, retries=0, insecure=bool(cfg.options.get("insecure_tls"))).text
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (404, 410):
                return False
            return now - seen.get(key, read) < UNSURE_DAYS * 86400
        except Exception:  # noqa: BLE001 - no answer says nothing about the event
            return now - seen.get(key, read) < UNSURE_DAYS * 86400
        if not announces(html, url, d["title"], date.fromisoformat(d["start"][:10])):
            return False
        seen[key] = now
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        kept = [job for job, ok in zip(todo, pool.map(stays, todo)) if ok]
    out = []
    for cfg, _, d in kept:
        ev = snapshot.restore(d)
        by_source[cfg.id].append(ev)
        out.append(ev)
        stats[cfg.id]["events"] = stats[cfg.id].get("events", 0) + 1
        stats[cfg.id]["off_list"] = stats[cfg.id].get("off_list", 0) + 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: t for k, t in seen.items() if now - t < 30 * 86400}))
    if todo:
        log.info("off their lists: %d events looked up, %d still announced", len(todo), len(out))
    return out
