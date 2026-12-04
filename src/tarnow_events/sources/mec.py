from __future__ import annotations

import html
import json
import logging
import re
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

import feedparser

from .. import http
from ..categorize import detect
from ..pictures import content_images
from .base import Source

log = logging.getLogger(__name__)


class MecSource(Source):
    """WordPress + Modern Events Calendar: its RSS (`/feed/?post_type=mec-events`) carries
    structured mec:startDate/startHour/endDate/endHour/location fields. No AI needed.

    `url` is the feed URL. Paged with &paged=N because WordPress caps a feed at ~10 items.
    Some sites (the Tarnów library, rdn.pl) ignore &paged= and always return the next ten
    events, so events past the tenth are also taken from the WordPress REST list of the
    site's mec-events (newest published first), with the dates read from the "add to Google
    Calendar" link on each event page. Pages are cached by the post's `modified` time.
    Options: max_pages (default 30), rest_items (default 0 = off; how many of the newest REST
    posts to check). Opt-in per source: rdn.pl's pages, for one, carry no location in that link.
    """

    type = "mec"

    def fetch(self):
        seen: set[str] = set()
        sep = "&" if "?" in self.cfg.url else "?"
        for page in range(1, int(self.cfg.options.get("max_pages", 30)) + 1):
            url = self.cfg.url if page == 1 else f"{self.cfg.url}{sep}paged={page}"
            try:
                feed = feedparser.parse(http.get(url).content)
            except Exception:
                if page == 1:
                    raise
                break  # WordPress 404s past the last page
            new = [e for e in feed.entries if e.get("link") not in seen]
            if not new:
                break
            for e in new:
                seen.add(e.get("link"))
                start_d, start_h = e.get("mec_startdate"), e.get("mec_starthour")
                end_d, end_h = e.get("mec_enddate"), e.get("mec_endhour")
                if not start_d:
                    continue
                all_day = not start_h or start_h in ("00:00", "0:00")
                ev = self.make_event(
                    title=e.get("title"),
                    start=start_d if all_day else f"{start_d}T{start_h}",
                    end=(end_d if all_day else f"{end_d}T{end_h or start_h}") if end_d else None,
                    all_day=all_day,
                    url=e.get("link"),
                    description=e.get("summary"),
                    image=_image(e),
                    location_name=e.get("mec_location"),
                    categories=detect(e.get("mec_category", ""))[:2] or None,
                )
                if ev:
                    yield ev
        yield from self._rest_events({_norm(u) for u in seen if u})

    def _rest_events(self, seen: set[str]):
        n = int(self.cfg.options.get("rest_items", 0))
        if n <= 0:
            return
        parts = urlsplit(self.cfg.url)
        api = (f"{parts.scheme}://{parts.netloc}/wp-json/wp/v2/mec-events"
               f"?per_page={min(n, 100)}&_fields=id,link,title,content,modified")
        try:
            posts = json.loads(http.get(api).text)
        except Exception as exc:  # no REST API on this site: the feed alone has to do
            log.info("%s: no WordPress REST list of events (%s)", self.cfg.id, exc)
            return
        if not isinstance(posts, list):
            return
        cache_path = self.settings.cache_dir / "mec" / f"{self.cfg.id}.json"
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        fresh = {}
        for post in posts:
            link = post.get("link")
            if not link or _norm(link) in seen:
                continue
            hit = cache.get(link)
            if not hit or hit.get("modified") != post.get("modified"):
                try:
                    hit = {"modified": post.get("modified"), **_calendar_link(http.get(link).text)}
                except Exception as exc:
                    log.info("%s: %s not read (%s)", self.cfg.id, link, exc)
                    continue
            fresh[link] = hit
            if not hit.get("start"):
                continue
            content = (post.get("content") or {}).get("rendered")
            ev = self.make_event(
                title=html.unescape((post.get("title") or {}).get("rendered") or ""),
                start=hit["start"],
                end=hit.get("end"),
                all_day=hit.get("all_day"),
                url=link,
                description=content,
                location_name=hit.get("location"),
            )
            if ev:
                yield ev
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")


def _norm(url: str) -> str:
    return url.strip().rstrip("/")


GCAL_RE = re.compile(r'https://calendar\.google\.com/calendar/render\?[^"\'\s<>]+')


def _calendar_link(page: str) -> dict:
    """MEC's "add to Google Calendar" link: dates=20261210T093000Z/20261210T113000Z (UTC) or
    20261216/20261217 (all day, end exclusive), plus location=<address>."""
    m = GCAL_RE.search(page)
    if not m:
        return {}
    q = parse_qs(urlsplit(html.unescape(m.group(0))).query)
    dates = (q.get("dates") or [""])[0].split("/")
    out = {"location": (q.get("location") or [None])[0]}
    start = _gcal_time(dates[0])
    if not start:
        return out
    end = _gcal_time(dates[1]) if len(dates) > 1 else None
    all_day = "T" not in dates[0]
    if all_day and end and end > start:  # Google's all-day end is the day after
        end = (date.fromisoformat(end) - timedelta(days=1)).isoformat()
    return {**out, "start": start, "end": end, "all_day": all_day}


def _gcal_time(s: str) -> str | None:
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})(Z?))?", s.strip())
    if not m:
        return None
    y, mo, d, h, mi, sec, z = m.groups()
    if h is None:
        return f"{y}-{mo}-{d}"
    return f"{y}-{mo}-{d}T{h}:{mi}:{sec}{'+00:00' if z else ''}"


def _image(entry) -> str | None:
    """MEC puts the event image in media:content (the Tarnów library's are SVG posters), and also as the first
    <img> of the summary, where an SVG is held to be a decoration like anywhere in a text."""
    for m in entry.get("media_content") or []:
        if m.get("url"):
            return m["url"]
    pics = content_images(entry.get("summary"), entry.get("link") or "")
    return pics[0] if pics else None
