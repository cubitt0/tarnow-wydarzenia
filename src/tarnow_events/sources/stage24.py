from __future__ import annotations

import json
import logging
import re

from .. import http
from ..geo import KNOWN_TOWNS, norm_town
from .base import Source

log = logging.getLogger(__name__)

CITIES = "https://stage24.pl/sitemaps/cities.xml"
STATE = re.compile(r'<script id="ng-state"[^>]*>(.*?)</script>', re.S)


def _town_of(slug: str) -> str:
    """"38-203-jaslo" → "jaslo", "dabrowa-tarnowska" → "dabrowa tarnowska"."""
    return re.sub(r"^\d\d-\d{3}-", "", slug).replace("-", " ")


def _name(text: str | None) -> str | None:
    """A place typed in capitals as a name: "PARADISE CLUB GORLICE", "SŁONECZNA"."""
    text = (text or "").strip()
    return (text.title() if text.isupper() and len(text) > 4 else text) or None


def _having(html: str, *keys: str) -> list[dict]:
    """The objects with all these keys in the data a page carries for its own script."""
    found: list[dict] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            if all(node.get(k) is not None for k in keys):
                found.append(node)
                return
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    if m := STATE.search(html):
        walk(json.loads(m[1]))
    return found


def events_in(html: str) -> list[dict]:
    return list({e["url"]: e for e in _having(html, "dateStart", "name", "url")}.values())


def price_in(html: str) -> str | None:
    """What the tickets on sale cost, the shop's fee included: "75,20–85,20 zł". All of them when none is on sale."""
    pools = _having(html, "ticketsType", "price")
    pools = [p for p in pools if p.get("status") == "AVAILABLE"] or pools
    costs = sorted({p["price"] and p["price"] + (p.get("serviceFee") or 0) for p in pools})
    if not costs:
        return None
    if costs[-1] == 0:
        return "Wstęp wolny"
    return "–".join(f"{c:.2f}".replace(".", ",") for c in dict.fromkeys((costs[0], costs[-1]))) + " zł"


class Stage24Source(Source):
    """stage24.pl, a ticket shop of clubs. Its list of cities (a sitemap) has those with events now; the pages of the
    towns we know are read, so a town's first event there comes by itself."""

    type = "stage24"

    def fetch(self):
        slugs = re.findall(r"<loc>https://stage24\.pl/miasta/([^<]+)</loc>", http.get(CITIES).text)
        if not slugs:
            raise ValueError("stage24: no cities in its sitemap")
        towns = {norm_town(t) for t in KNOWN_TOWNS}
        for slug in slugs:
            if norm_town(_town_of(slug)) not in towns:
                continue
            for item in events_in(http.get(f"https://stage24.pl/miasta/{slug}").text):
                place = item.get("location") or {}
                town = (place.get("city") or {}).get("name")
                if item.get("test") or norm_town(town) not in towns:
                    continue
                street = " ".join(p for p in (_name(place.get("address")), place.get("number")) if p)
                url = f"https://stage24.pl/wydarzenia/{item['url']}"
                try:
                    price = price_in(http.get(url).text)
                except Exception as e:  # the event is known without its price
                    log.info("stage24: %s: no price: %s", url, e)
                    price = None
                ev = self.make_event(
                    title=item["name"],
                    start=item["dateStart"],
                    end=item.get("dateEnd"),
                    url=url,
                    price=price,
                    description=item.get("description"),
                    location_name=_name(place.get("name")),
                    address=street or None,
                    town=_name(town),
                    image=((item.get("thumbnail") or {}).get("lg") or {}).get("url"),
                )
                if ev:
                    ev.tickets = url  # the shop's own page
                    yield ev
