from __future__ import annotations

import json
import logging
import re
from typing import Any

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from unidecode import unidecode

from .. import http
from ..geo import town_in_text
from .base import Source, absolutize
from .embedded_json import _strip_tz

log = logging.getLogger(__name__)

EVENT_TYPES = {
    "Event", "MusicEvent", "TheaterEvent", "ScreeningEvent", "SportsEvent", "ExhibitionEvent",
    "Festival", "ComedyEvent", "DanceEvent", "ChildrensEvent", "EducationEvent", "LiteraryEvent",
    "SocialEvent", "BusinessEvent", "FoodEvent", "VisualArtsEvent",
}


def extract_jsonld_events(html: str) -> list[dict]:
    tree = HTMLParser(html)
    found: list[dict] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            types = set(t) if isinstance(t, list) else {t}
            if types & EVENT_TYPES:
                found.append(node)
                return
            for key in ("@graph", "itemListElement", "item", "subEvent", "event", "events"):
                if key in node:
                    walk(node[key])

    for script in tree.css('script[type="application/ld+json"]'):
        raw = script.text() or ""
        try:
            walk(json.loads(raw))
        except ValueError:
            # Some CMSes emit trailing commas or several objects back to back.
            try:
                walk(json.loads(re.sub(r",\s*([}\]])", r"\1", raw)))
            except ValueError:
                continue
    return found


def _plain(text: Any) -> str:
    return " ".join(re.findall(r"\w+", unidecode(str(text or "")).lower()))


def shown_place(html: str, css: str, name: Any) -> dict | None:
    """The place an event's page shows to its readers (place_css), when its data names another one; else None.
    A portal keeps the words of its article and a venue picked from its own list: "Tarnowskie Centrum Kultury, Rynek 5"
    stood above, with the venue "Gminne Centrum Kultury", Wierzchosławice, on the map and in the data, so a concert in
    Tarnów was published 9 km away, beside its right copy (1.1.2027). The venue's street and point go with its name."""
    node = HTMLParser(html).css_first(css)
    text = " ".join((node.text() if node else "").split()).strip(" ,")
    shown, given = _plain(text), _plain(name)
    if not shown or not given or f" {given} " in f" {shown} " or f" {shown} " in f" {given} ":
        return None
    place, _, address = text.partition(",")
    return {"name": place.strip(), "address": {"streetAddress": address.strip() or None,
                                               "addressLocality": town_in_text(address)}}


class JsonLdSource(Source):
    """Pages that embed schema.org Event JSON-LD (ticketing sites, many modern CMSes).

    Options:
      pages: extra listing URLs to read besides `url`
      follow: regex; links on the listing pages matching it are fetched as detail pages
      max_follow: cap on detail pages per run (default 80)
      naive_local: true → the times are local whatever zone they carry: an events plugin that writes "+1:00" all
        year put a summer Saturday's 09:00 tournament at 10:00 (as in embedded_json)
      place_css: where an event's own page shows its place in words; it wins when the data names another (shown_place)
    """

    type = "jsonld"

    def fetch(self):
        opts = self.cfg.options
        pages = [self.cfg.url, *opts.get("pages", [])]
        follow = re.compile(opts["follow"]) if opts.get("follow") else None
        detail_urls: list[str] = []
        for page in pages:
            html = http.get(page).text
            yield from self._events(html, page)
            if follow:
                # Listings often link only some events as <a>; the JSON-LD names every event's page.
                for node in extract_jsonld_events(html):
                    href = absolutize(node.get("url"), page) if isinstance(node.get("url"), str) else None
                    if href and follow.search(href) and href not in detail_urls:
                        detail_urls.append(href)
                links = [a.attributes.get("href") for a in HTMLParser(html).css("a[href]")]
                links += re.findall(r"<link>\s*(https?://[^<\s]+)\s*</link>", html)  # an RSS feed as the listing
                for link in links:
                    href = absolutize(link, page)
                    if href and follow.search(href) and href not in detail_urls:
                        detail_urls.append(href)
        for url in detail_urls[: int(opts.get("max_follow", 80))]:
            try:
                yield from self._events(http.get(url).text, url)
            except Exception as e:  # one broken detail page must not sink the source
                log.info("%s: detail %s failed: %s", self.cfg.id, url, e)

    def _events(self, html: str, page_url: str):
        nodes = extract_jsonld_events(html)
        for node in nodes:
            loc = node.get("location") or {}
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            if isinstance(loc, str):
                loc = {"name": loc}
            if (css := self.cfg.options.get("place_css")) and len(nodes) == 1:  # one event: the page is its own
                loc = shown_place(html, css, loc.get("name")) or loc
            addr = loc.get("address") or {}
            if isinstance(addr, str):
                addr = {"streetAddress": addr}
            geo = loc.get("geo") or {}
            offers = node.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            image = node.get("image")
            if isinstance(image, list):
                image = image[0] if image else None
            if isinstance(image, dict):
                image = image.get("url")
            price = None
            if offers.get("price") or offers.get("lowPrice"):
                price = f"{offers.get('lowPrice') or offers.get('price')} {offers.get('priceCurrency', 'PLN')}"
            start, end = node.get("startDate"), node.get("endDate")
            if self.cfg.options.get("naive_local"):
                start, end = _strip_tz(start), _strip_tz(end)
            ev = self.make_event(
                title=node.get("name"),
                start=start,
                end=end,
                url=node.get("url") or page_url,
                description=node.get("description"),
                location_name=loc.get("name"),
                address=addr.get("streetAddress"),
                town=addr.get("addressLocality"),
                lat=geo.get("latitude"),
                lon=geo.get("longitude"),
                image=image,
                price=price,
                cancelled="Cancelled" in str(node.get("eventStatus", "")),
            )
            if ev:
                yield ev
