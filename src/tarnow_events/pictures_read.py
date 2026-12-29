"""An event's pictures read by the AI for what its text lacks: a programme, a timetable, the hours or prices printed
on a poster (20.12.2026: Żegocina's jarmark said "Szczegółowy program na 20 grudnia dostępny poniżej", and the
programme was only a picture).

Which events: those to come, in the main calendar, with pictures besides the poster (an article's programme, another
source's graphic), or whose text points to a picture ("program poniżej", "szczegóły na plakacie"), or whose text is
thin (under THIN characters) and has a poster: a Facebook event that says only "Zapraszamy !", a town's New Year's Eve
whose place and programme are only on its poster (21.12.2026). Those at most POSTERS_PER_RUN a build
(TE_AI_POSTER_PER_BUILD), soonest first. Up to MAX_PICTURES
of each event's pictures go in one request on the sources' models, within the sources' daily allowance, at most
PER_RUN events a build, soonest first; the rest wait for the next builds. The answer is cached by the pictures and the
event (cache/ai/pictures.json), so a set of pictures is read once.

What they add becomes one more source text, "<source>, z plakatu" (describe.py writes the description from all the
texts, and fills an all-day event's hour from them); nothing of it is shown before the rewrite, but the hour an all-day
event starts at (timeinfer.time_from_poster).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import seo
from .ai import PICTURES_VERSION, Gemini
from .mirror import FOLDER, _fetch, encode, file_name
from .models import Event
from .timeinfer import time_from_poster

log = logging.getLogger(__name__)

PER_RUN = 60  # events read in one build (the first build found 250 waiting, 20.12.2026)
POSTERS_PER_RUN = 40  # of them, events with a thin text and their poster alone
THIN = 200  # characters: a text this short says little the poster does not
MAX_PICTURES = 4  # of one event, in one request
TEXT_CHARS = 3000  # of the event's text sent along, so the answer leaves out what it already says
KEEP_DAYS = 60  # answers not used for this long are dropped
FROM_PICTURES = ", z plakatu"  # the source text's name suffix

# The text points to a picture for its details.
REFERS = re.compile(r"poniżej|w załącz|na plakacie|na grafice|na obrazku|plakat poniżej|harmonogram|szczegółowy program"
                    r"|program (?:wydarzenia|imprezy|na plakacie|w grafice)", re.I)


def thin(e: Event) -> bool:
    """The event's texts, every one, are under THIN characters: its poster is all there is to read."""
    return all(len(" ".join((t or "").split())) < THIN for t in [e.description, *(t for _, _, t in e.source_texts)])


def wants(e: Event, now: datetime) -> bool:
    if not e.in_main or e.cancelled or e.over_at < now or not e.image:
        return False
    text = " ".join(t for _, _, t in e.source_texts) + " " + (e.description or "")
    return bool(e.images) or bool(REFERS.search(text)) or thin(e)


def _key(e: Event, pictures: list[str]) -> str:
    raw = json.dumps([PICTURES_VERSION, e.title, e.start.date().isoformat(), pictures], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _picture(url: str, store: Path, base: str) -> bytes | None:
    """The picture as WebP: our copy when the mirror has one (this site's published address or the original's),
    else downloaded. None when it cannot be read."""
    parts = urlsplit(url)
    ours = parts.path.rpartition("/")[2] if base and url.startswith(f"{base}/{FOLDER}/") else file_name(url)
    copy = store / ours
    try:
        if copy.exists():
            return copy.read_bytes()
        return encode(_fetch(url))
    except Exception as e:  # noqa: BLE001 - a picture that cannot be read is left out
        log.info("pictures read: %s not read: %s", url, type(e).__name__)
        return None


def read_pictures(events: list[Event], ai: Gemini, cache_dir: Path, now: datetime, base: str = "",
                  per_run: int = PER_RUN, posters_per_run: int = POSTERS_PER_RUN) -> dict:
    """Add "<source>, z plakatu" to the source texts of the events whose pictures say more than their text."""
    path = ai.cache_dir / "pictures.json"
    try:
        cache: dict[str, dict] = json.loads(path.read_text())
    except (OSError, ValueError):
        cache = {}
    store = cache_dir / FOLDER
    stamp = time.time()
    asked = added = waiting = posters = hours = 0
    for e in sorted(events, key=lambda e: e.start):
        if not wants(e, now):
            continue
        pictures = [p for p in [e.image, *e.images] if p][:MAX_PICTURES]
        key = _key(e, pictures)
        if key not in cache:
            poster_only = not e.images and not REFERS.search(" ".join(t for _, _, t in e.source_texts)
                                                              + " " + (e.description or ""))
            if asked >= per_run or (poster_only and posters >= posters_per_run) or not ai.enabled \
                    or not ai.budget_left():
                waiting += 1
                continue
            posters += poster_only
            images = [("image/webp", data) for p in pictures if (data := _picture(p, store, base))]
            if not images:
                cache[key] = {"i": "", "t": stamp}  # none could be read: not asked again for this set
                continue
            own = " ".join(" ".join(t.split()) for _, _, t in e.source_texts if t)[:TEXT_CHARS]
            info = ai.read_pictures(title=e.title, when=seo.when_text(e),
                                    place=", ".join(p for p in (e.location_name, e.address, e.town) if p),
                                    text=own or e.description or "", images=images)
            asked += 1
            if info is None:  # no answer (quota, network): asked again at the next build
                waiting += 1
                continue
            cache[key] = {"i": info, "t": stamp}
        entry = cache[key]
        entry["t"] = stamp
        if entry["i"]:
            main = e.all_sources()[0]
            # An id of its own: describe.py puts the page's text in place of every text of the main source's id.
            e.source_texts = [*e.source_texts, (main.source_id + "/plakat", main.source_name + FROM_PICTURES, entry["i"])]
            added += 1
            hours += time_from_poster(e, entry["i"])
    cache = {k: v for k, v in cache.items() if stamp - v["t"] < KEEP_DAYS * 86400}
    path.write_text(json.dumps(cache, ensure_ascii=False))
    if waiting:
        log.info("pictures read: %d events wait for a later build", waiting)
    if hours:
        log.info("pictures read: %d all-day events got the hour on their poster", hours)
    return {"pictures_read": asked, "pictures_texts": added, "pictures_waiting": waiting, "pictures_read_thin": posters}
