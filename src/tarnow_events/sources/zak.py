from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import http
from ..htmltext import html_to_text
from ..models import TZ
from .base import Source

log = logging.getLogger(__name__)

PAGE_DAYS = 3        # a course with dates in the town is read again after this many days, or once its next start passed
NO_DATES_DAYS = 7    # one without them after a week
ONE_DAY_HOURS = 8    # up to this many hours it is one day: the edition's "end" is two weeks later all the same
TEXT_MAX = 2500
LONG_DAYS = 150      # a longer run goes into the text only: pipeline.course_start drops one of over 160 days
_MODE = re.compile(r"Tryb nauczania:\s*(stacjonarny|zaoczny|online)", re.I)
_PUSH = re.compile(r"self\.__next_f\.push\((\[1,.*?\])\)</script>", re.S)


def payload(html: str) -> str:
    """The page's data: Next.js sends it as pieces of one long string."""
    out = []
    for raw in _PUSH.findall(html):
        try:
            out.append(json.loads(raw)[1])
        except (ValueError, IndexError):
            continue
    return "".join(p for p in out if isinstance(p, str))


def editions(html: str, town: str) -> list[dict]:
    """The course's starts in the town: [{"startDate", "endDate", "price", "hours", …}], the nearest first."""
    data = payload(html)
    for m in re.finditer(r'"locationName":' + re.escape(json.dumps(town, ensure_ascii=False)) + r',"editions":', data):
        try:
            got, _ = json.JSONDecoder().raw_decode(data, m.end())
        except ValueError:
            continue
        if isinstance(got, list):
            return sorted((e for e in got if isinstance(e, dict) and e.get("startDate")), key=lambda e: e["startDate"])
    return []


def about(html: str, url: str) -> str:
    """The course's own prose: whole sentences between the sign-up box and the site's news and other courses."""
    text = html_to_text(html, url, "main")
    text = re.split(r"\n(?:Co nowego\?|Zobacz również|Podobne kierunki)\n", text)[0]
    lines = [line.strip() for line in text.splitlines()]
    keep, size = [], 0
    for line in lines:
        if len(line) < 60 or "](" in line or not line.endswith((".", "!", "?", ":")) or line in keep:
            continue
        if size + len(line) > TEXT_MAX:
            break
        keep.append(line)
        size += len(line)
    return "\n\n".join(keep)


def parse(html: str, url: str, town: str) -> dict:
    tree = HTMLParser(html)
    head = tree.css_first("h1")
    pic = tree.css_first('meta[property="og:image"]')
    starts = editions(html, town)
    mode = _MODE.search(tree.body.text(separator=" ")) if tree.body else None
    return {"title": " ".join(head.text().split()) if head else None,
            "image": pic.attributes.get("content") if pic else None,
            "mode": mode[1].lower() if mode else None, "editions": starts, "about": about(html, url) if starts else "", "fetched": time.time()}


class ZakSource(Source):
    """A nationwide school's short courses with their starts in one town (`url`: its sitemap; `follow`: regex for the
    courses' pages; one taught online is left out). Each course's page has every town's starts in its data, no AI needed.

    A course is one event, on its nearest start in the town: the school gives three weekly starts for most courses, and
    each would be the same course again a week later. The later ones are named in the text. A course without a start in
    the town is left out. Pages are ~700 KB: each is kept in cache/zak/ and read again after PAGE_DAYS.
    """

    type = "zak"

    def fetch(self):
        cache = self.settings.cache_dir / "zak"
        cache.mkdir(parents=True, exist_ok=True)
        follow = re.compile(self.cfg.options["follow"])
        links = [u for u in re.findall(r"<loc>\s*([^<\s]+)", http.get(self.cfg.url).text) if follow.search(u)]
        town = self.cfg.town or "Tarnów"
        today = datetime.now(TZ).date()
        without = 0
        for url in dict.fromkeys(links):
            course = self._course(url, town, cache, today)
            ev = self._event(course, url, today) if course else None
            if ev:
                yield ev
            else:
                without += 1
        log.info("%s: %d courses, %d without a start in %s", self.cfg.id, len(links), without, town)

    def _event(self, course: dict, url: str, today: date):
        ahead = [e for e in course["editions"] if e["startDate"] >= today.isoformat()]
        if not ahead or not course.get("title") or course.get("mode") == "online":
            return None
        first, later = ahead[0], ahead[1:]
        hours = first.get("hours")
        title = course["title"]
        if not re.search(r"\bkurs", title, re.I):
            title = f"Kurs: {title}"
        kind = "Kurs zaoczny" if course.get("mode") == "zaoczny" else "Kurs stacjonarny"
        facts = [course.get("about"), f"{kind}, {hours} godz. zajęć." if hours else f"{kind}."]
        end = first.get("endDate") if not hours or hours > ONE_DAY_HOURS else None
        if end and (date.fromisoformat(end) - date.fromisoformat(first["startDate"])).days > LONG_DAYS:
            facts.append(f"Zajęcia do {date.fromisoformat(end):%d.%m.%Y}.")
            end = None
        if later:
            days = ", ".join(f"{date.fromisoformat(e['startDate']):%d.%m.%Y}" for e in later)
            facts.append(f"Kolejne terminy rozpoczęcia: {days}.")
        price = first.get("price")
        return self.make_event(
            title=title, start=first["startDate"],
            end=end,
            all_day=True, url=url, description="\n\n".join(f for f in facts if f), image=course.get("image"),
            images=[], price=f"{price:g} zł" if isinstance(price, (int, float)) and price > 0 else None)

    def _course(self, url: str, town: str, cache, today: date) -> dict | None:
        path = cache / f"{url.rstrip('/').rsplit('/', 1)[1]}.json"
        old = json.loads(path.read_text()) if path.exists() else None
        if old:
            keep = PAGE_DAYS if old["editions"] else NO_DATES_DAYS
            passed = bool(old["editions"]) and old["editions"][0]["startDate"] < today.isoformat()
            if time.time() - old["fetched"] < keep * 86400 and not passed:
                return old
        try:
            got = parse(http.get(url).text, url, town)
        except Exception as e:  # noqa: BLE001 - one course's page; the old copy (if any) stands in
            log.warning("%s: %s: %s", self.cfg.id, url, e)
            return old
        path.write_text(json.dumps(got, ensure_ascii=False))
        return got
