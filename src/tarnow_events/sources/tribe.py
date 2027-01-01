from __future__ import annotations

import html as htmllib
import logging
import re
from datetime import date, timedelta
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from unidecode import unidecode

from .. import http
from ..categorize import detect, normalize
from ..models import SourceRef
from ..pictures import content_images
from .base import Source, is_machine_url

log = logging.getLogger(__name__)


class TribeSource(Source):
    """WordPress + The Events Calendar plugin: /wp-json/tribe/events/v1/events.

    Very common on Polish cultural-centre sites. `url` is the site root.

    The plugin's "event website" field (often the organiser's article: tarnow.pl, tck.pl…) becomes a
    second link of the event, so people can open it and the picture/ticket lookup reads it too.

    Option course_pages {list, follow, aliases}: a course school's calendar entry says only when ("Kurs florystyczny",
    15.12) while the course itself has a page of its own (hours, programme).
    The links on `list` matching `follow` are those pages; an entry whose title shares a word with one's link
    text gets it as its second link, read for the description (see full_text).

    Option skip_categories: the site's categories (name or slug) that hold no events: a municipal calendar's "Ważne
    daty" lists the holidays themselves ("Sylwester 2026/2027", "Wigilia Bożego Narodzenia"). An entry is left out
    when every category it has is one of them.

    Option skip_urls: regex of the addresses of entries left out: one with a day its organiser's page does not have.
    """

    type = "tribe"

    def fetch(self):
        courses = self._course_pages()
        aliases = (self.cfg.options.get("course_pages") or {}).get("aliases") or {}
        base = self.cfg.url.rstrip("/") + "/wp-json/tribe/events/v1/events"
        params = {
            "start_date": (date.today() - timedelta(days=self.settings.days_back)).isoformat(),
            "end_date": (date.today() + timedelta(days=self.settings.days_ahead)).isoformat(),
            "per_page": 50,
            "page": 1,
        }
        skip = {unidecode(str(c)).lower().strip() for c in self.cfg.options.get("skip_categories") or []}
        skip_urls = re.compile(u) if (u := self.cfg.options.get("skip_urls")) else None
        for _ in range(40):  # hard page cap
            data = http.get(base, params=params, headers={"Accept": "application/json"}).json()
            for item in data.get("events", []):
                cats = [c for c in item.get("categories") or [] if isinstance(c, dict)]
                if skip and cats and all({unidecode(str(c.get(k) or "")).lower().strip() for k in ("name", "slug")} & skip
                                         for c in cats):
                    continue
                if skip_urls and skip_urls.search(item.get("url") or ""):
                    continue
                venue = item.get("venue") or {}
                if isinstance(venue, list):
                    venue = venue[0] if venue else {}
                ev = self.make_event(
                    title=item.get("title"),
                    start=item.get("start_date"),
                    end=item.get("end_date"),
                    all_day=bool(item.get("all_day")),
                    url=item.get("url"),
                    description=item.get("excerpt") or item.get("description"),
                    location_name=venue.get("venue"),
                    address=venue.get("address"),
                    town=venue.get("city"),
                    lat=venue.get("geo_lat"),
                    lon=venue.get("geo_lng"),
                    image=(item.get("image") or {}).get("url") if isinstance(item.get("image"), dict) else None,
                    # From the full description even when the excerpt is shown: a programme is often only a picture.
                    images=content_images(item.get("description"), self.cfg.url),
                    price=item.get("cost") or None,
                    # Site category slugs ("wystawy_wernisaze", "koncert") → our calendars;
                    # generic ones ("kultura", "wydarzenia_specjalne") fall through to keywords.
                    categories=[n for c in item.get("categories") or [] if (n := normalize(c.get("slug")))]
                    or detect(" ".join(c.get("name", "") for c in item.get("categories") or []))[:2] or None,
                )
                if ev:
                    self.add_website(ev, item.get("website"))
                    if (courses or aliases) and (page := course_page(ev.title, courses, aliases)):
                        # instead of the "website" a school may give every entry (its page of dates)
                        ev.sources = [ev.source]
                        self.add_website(ev, page)
                    yield ev
            if not data.get("next_rest_url"):
                break
            params["page"] += 1
        if kept := self.__dict__.get("_kept_short"):
            log.info("%s: %d short links kept as they are (target not resolved)", self.cfg.id, len(kept))

    def _course_pages(self) -> list[tuple[str, str]]:
        spec = self.cfg.options.get("course_pages")
        if not spec or not spec.get("list"):
            return []
        try:
            tree = HTMLParser(http.get(spec["list"]).text)
        except Exception as e:  # noqa: BLE001 - the dates still come, without the course's text
            log.warning("%s: course pages: %s", self.cfg.id, e)
            return []
        follow = re.compile(spec["follow"])
        out: dict[str, str] = {}
        for a in tree.css("a[href]"):
            href = urljoin(spec["list"], a.attributes.get("href") or "")
            if follow.search(href):
                out[href] = f"{out.get(href, '')} {a.text(strip=True)} {urlsplit(href).path.replace('-', ' ')}"
        return list(out.items())

    def add_website(self, ev, website) -> None:
        url = htmllib.unescape(website or "").strip()
        if not url.startswith("http") or is_machine_url(url):
            return
        if http.is_short_link(url):
            url = self._resolve(url)
            if not url:
                return
        if url.rstrip("/") == ev.source.url.rstrip("/"):
            return
        host = (urlsplit(url).hostname or "").removeprefix("www.").removeprefix("m.")
        name = ("Facebook" if host in ("facebook.com", "fb.me", "fb.com")
                else "Strona wydarzenia" if http.is_short_link(url)  # "(tiny.pl)" would say nothing
                else f"Strona wydarzenia ({host})")
        ev.sources = [ev.source, SourceRef(self.cfg.id, name, url)]

    def _resolve(self, url: str) -> str | None:
        target = http.resolve_short(url)
        facebook = (urlsplit(url).hostname or "").removeprefix("www.") == "fb.me"
        if facebook and (not target or "/login" in target):
            return url  # no usable target: keep the short link, people get there
        if target:
            return target
        if http.short_link_gone(url):
            log.info("%s: short link %s no longer exists, left out", self.cfg.id, url)
            return None
        # Not resolved: the short link itself is kept. Counted, and said once at the end of the fetch.
        self.__dict__.setdefault("_kept_short", set()).add(url)
        return url


# Words every course page shares ("Kurs …", "szkolenie"): no match on those alone.
_COURSE_STOP = {"kursu", "kursy", "kurso", "szkol", "zajec", "tarno", "event", "upraw", "pomoc"}  # 5-letter stems


def _words(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]+", unidecode(text).lower()) if len(w) >= 5} - _COURSE_STOP


def course_page(title: str, pages: list[tuple[str, str]], aliases: dict[str, str] | None = None) -> str | None:
    """The course page whose link text or address shares the most words with the entry's title, if any does:
    "Kurs pomoc kuchenna/kucharz" → /kurs-kucharz-pomoc-kuchenna/; "Kurs fryzjerski" (no page) → None.
    aliases {regex: page}, first: where no word tells the pages apart (a driving school's "Kurs kategoria D").
    A workshop is never the course."""
    if re.search(r"warsztat", unidecode(title).lower()):  # a workshop's evening ("stroiki") is not the 32 h course
        return None
    for rx, page in (aliases or {}).items():
        if re.search(rx, title):
            return page
    mine = _words(title)
    best = max(pages, key=lambda p: len(mine & _words(p[1])), default=None)
    return best[0] if best and mine & _words(best[1]) else None
