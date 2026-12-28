"""The place of an event that names none, read from its poster before it would be dropped for having no place: a
regional radio's events come as a poster, a title and a date ("Gminne Kolędowanie – Trzciana", "Jasełka
Bożonarodzeniowe" in Tarnów, 21.12.2026), and were dropped unread.

Only events still to come with a picture, at most PER_RUN a build, soonest first, on the sources' models within their
daily allowance. Answers are kept by picture (cache/ai/poster_places.json): a poster is read once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime
from pathlib import Path

from .ai import PLACE_VERSION, Gemini
from .models import Event
from .pictures_read import _picture
from .mirror import FOLDER

log = logging.getLogger(__name__)

PER_RUN = 15
KEEP_DAYS = 120


class PosterPlaces:
    def __init__(self, ai: Gemini | None, cache_dir: Path, now: datetime):
        self.ai, self.cache_dir, self.now = ai, cache_dir, now
        self.path = (ai.cache_dir if ai else cache_dir / "ai") / "poster_places.json"
        try:
            self.cache: dict[str, dict] = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.cache = {}
        self.asked = self.found = 0

    def place(self, ev: Event) -> bool:
        """Fills the event's place from its poster (location_name, address, town). True when it named one."""
        if not ev.image or ev.over_at < self.now:
            return False
        key = hashlib.sha256(json.dumps([PLACE_VERSION, ev.image]).encode()).hexdigest()[:24]
        if key not in self.cache:
            if not self.ai or not self.ai.enabled or self.asked >= PER_RUN or not self.ai.budget_left():
                return False
            data = _picture(ev.image, self.cache_dir / FOLDER, "")
            if data is None:
                self.cache[key] = {"p": {}, "t": time.time()}
                return False
            self.asked += 1
            got = self.ai.read_place(title=ev.title, text=" ".join((ev.description or "").split())[:1500],
                                     images=[("image/webp", data)])
            if got is None:
                return False  # no answer: asked again next build
            self.cache[key] = {"p": got, "t": time.time()}
        entry = self.cache[key]
        entry["t"] = time.time()
        got = entry["p"]
        if not (got.get("town") or got.get("address")) or got.get("place", "").lower() == "online":
            return False
        ev.location_name = ev.location_name or got.get("place") or None
        ev.address = ev.address or got.get("address") or None
        ev.town = got.get("town") or ev.town
        self.found += 1
        log.info("%s: %s: its place from its poster: %s", ev.source.source_id, ev.title,
                 ", ".join(p for p in (got.get("place"), got.get("address"), got.get("town")) if p))
        return True

    def save(self) -> None:
        stamp = time.time()
        self.cache = {k: v for k, v in self.cache.items() if stamp - v["t"] < KEEP_DAYS * 86400}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache, ensure_ascii=False))
