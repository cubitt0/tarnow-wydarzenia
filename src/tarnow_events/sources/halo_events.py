from __future__ import annotations

import logging
import re

import feedparser
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import http
from ..categorize import detect
from .base import Source, clean_text

log = logging.getLogger(__name__)

# "Rozpoczęcie: 05.12.2026 18:00", "Zakończenie: 20.12.2026 22:00"; a date alone is an all-day event.
_WHEN = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")
_LABEL = re.compile(r"^(gdzie|kiedy|godz(?:ina)?\.?)\s*(?::\s*(.*)|$)", re.I)


class HaloEventsSource(Source):
    """An event portal's own event feed whose items are event pages with structured fields: halogorlice.info
    (`url`: /rss/events/pl). The feed carries the title, link and poster; each page gives the start (and end)
    in its sidebar ("Rozpoczęcie: 05.12.2026 18:00"), the town (.event-city), and in its text the place
    ("gdzie: hala sportowa OSiR w Gorlicach"). No AI needed.

    The portal's round-ups ("Halo tu weekend") list the same events with links to these pages (rss.py takes
    those links), so both end up as one event on the page's date (dedup.merge_same_page).
    Options: max_items (default 40).
    """

    type = "halo_events"

    def fetch(self):
        feed = feedparser.parse(http.get(self.cfg.url).content)
        for entry in feed.entries[: int(self.cfg.options.get("max_items", 40))]:
            link = entry.get("link")
            if not link:
                continue
            try:
                html = http.get(link, retries=1).text
            except Exception as e:
                log.info("%s: cannot read %s: %s", self.cfg.id, link, e)
                continue
            ev = self.parse(html, link, entry)
            if ev:
                yield ev

    def parse(self, html: str, link: str, entry: dict | None = None):
        entry = entry or {}
        tree = HTMLParser(html)

        def text(sel: str) -> str:
            node = tree.css_first(sel)
            return " ".join(node.text(separator=" ").split()) if node else ""

        start, start_all_day = _when(text(".event-date-start"))
        if start is None:
            return None
        end, _ = _when(text(".event-date-end"))
        if posted_clock(start, end):
            # The form's own "now" in both fields, not the event's hours: a clothing drive "03.09.2026 10:40" to
            # "03.09.2029 10:44", an exhibition "15.11.2026 09:38" to "15.01.2027 09:41" (21.12.2026). The days, all
            # day; an end whole years later is the form's "some day", no end at all (the text's own end may fill in).
            whole_years = end[4:10] == start[4:10] and end[:4] > start[:4]
            start, end, start_all_day = start[:10], None if whole_years else end[:10], True
        title = (entry.get("title") or text(".event-title") or text("h1")).split(" | ")[0]
        town = (text(".event-city") or "").split(",")[0].strip()
        address = (text(".event-address") or "").split(",")[0].strip()
        if address == town:
            address = ""
        place, description = _place_and_text(tree.css_first(".event-content"), title)
        og = tree.css_first('meta[property="og:image"]')
        image = _poster(tree, og.attributes.get("content") if og else None)
        category = text(".event-categories")
        return self.make_event(
            title=title,
            start=start,
            end=end,
            all_day=start_all_day,
            url=link,
            description=description or entry.get("summary"),
            location_name=place,
            address=address or None,
            town=town or None,
            image=image,
            categories=detect(f"{category} {title}")[:2] or None,
        )


# The portal's sizes of one picture: "xl-<name>.jpg" is the poster as uploaded (1140×1708), og:image the 16:9 crop
# "xga-16x9-<name>.jpg" (cut a portrait poster's top and bottom off, 20.12.2026), "lg-"/"md-"/"sm-" smaller copies.
_SIZE = re.compile(r"^(?:xga-\d+x\d+|xl|lg|md|sm)-")


def _poster(tree, og: str | None) -> str | None:
    """The page's own <img> of the og:image's picture, whole and full size; the og:image when the page has none.
    Matched by folder and name, not by place: the page's other <picture>s are ad banners."""
    if not og or not _SIZE.match(og.rpartition("/")[2]):
        return og
    folder, _, name = og.rpartition("/")
    stem = _SIZE.sub("", name).rpartition(".")[0]
    for img in tree.css("img"):
        src = (img.attributes.get("src") or "").strip()
        f, _, n = src.rpartition("/")
        if f == folder and n.startswith("xl-") and _SIZE.sub("", n).rpartition(".")[0] == stem:
            return src
    return og


def _when(text: str):
    m = _WHEN.search(text or "")
    if not m:
        return None, False
    d, mo, y, h, mi = m.groups()
    if h is None:
        return f"{y}-{int(mo):02d}-{int(d):02d}", True
    return f"{y}-{int(mo):02d}-{int(d):02d}T{int(h):02d}:{mi}:00", False


POSTED_CLOCK_MIN = 5  # minutes between the two fields of one posting's "now"


def posted_clock(start: str | None, end: str | None) -> bool:
    """A start and an end on different days at nearly the same minute, one of them off the round ones ("10:40" /
    "10:44"): the form's clock at the moment of posting, left in both fields. Event hours are round: an exhibition
    11:00 to 15:00."""
    if not start or not end or len(start) < 16 or len(end) < 16 or start[:10] == end[:10]:
        return False
    s, e = int(start[11:13]) * 60 + int(start[14:16]), int(end[11:13]) * 60 + int(end[14:16])
    return 0 <= e - s <= POSTED_CLOCK_MIN and bool(s % 5 or e % 5)


def _place_and_text(node, title: str) -> tuple[str | None, str | None]:
    """The page's text: its paragraphs without the closing "gdzie / kiedy / godz" box, and the place it names."""
    if node is None:
        return None, None
    raw = re.sub(r"(?i)<br\s*/?>", "\n", node.html or "")
    raw = re.sub(r"(?i)</(p|div|li|h[1-6])>", "\n", raw)
    lines = [ln for ln in (clean_text(x) for x in (clean_text(raw, keep_newlines=True) or "").split("\n")) if ln]
    place = None
    keep: list[str] = []
    i = 0
    while i < len(lines):
        m = _LABEL.match(lines[i])
        if m:
            value = (m.group(2) or "").strip()
            if not value and i + 1 < len(lines) and not _LABEL.match(lines[i + 1]):
                i += 1
                value = lines[i]
            if m.group(1).lower() == "gdzie" and value:
                place = value
        elif lines[i].strip(" .") != title.strip(" ."):
            keep.append(lines[i])
        i += 1
    return place, "\n\n".join(keep) or None
