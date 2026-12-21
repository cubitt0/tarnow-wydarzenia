from __future__ import annotations

import json
import re

from .. import http
from .base import Source


class EmbeddedJsonSource(Source):
    """Pages that inline their schedule as JSON objects in a <script> (e.g. the WordPress
    "Weekly Class Schedule" plugin used by Teatr Solskiego).

    Every JSON object in the page that has the configured title/start keys is an event.

    Options:
      pages: extra URLs
      title_key (default "title"), start_key ("start"), end_key ("end"), url_key ("permalink"),
      description_key ("excerpt"), location_key (none); url_key may be a dotted path
      ("buttons.related_post.href"); without it the event links to the listing page
      naive_local: true → ignore the timezone in start/end (plugins that stamp local time "+00:00")
      anchor: regex marking where candidate objects start (default '\\{"title":')
      image_key, price_key: fields with the poster URL and the price (none by default)
      free_key: boolean field meaning free entry (price "Wstęp wolny")
    A page that is itself JSON (a ticket shop's /wydarzenia.php) works the same; set `homepage` for the link.
    """

    type = "embedded_json"

    def fetch(self):
        o = self.cfg.options
        keys = {
            "title": o.get("title_key", "title"),
            "start": o.get("start_key", "start"),
            "end": o.get("end_key", "end"),
            "url": o.get("url_key", "permalink"),
            "description": o.get("description_key", "excerpt"),
            "location": o.get("location_key"),
        }
        anchor = re.compile(o.get("anchor", r'\{"title":'))
        decoder = json.JSONDecoder()
        seen: set[tuple] = set()
        for page in [self.cfg.url, *o.get("pages", [])]:
            html = http.get(page).text
            for m in anchor.finditer(html):
                try:
                    obj, _ = decoder.raw_decode(html, m.start())
                except ValueError:
                    continue
                if not isinstance(obj, dict) or not obj.get(keys["start"]) or not obj.get(keys["title"]):
                    continue
                start, end = obj.get(keys["start"]), obj.get(keys["end"])
                if o.get("naive_local"):
                    start = _strip_tz(start)
                    end = _strip_tz(end)
                ident = (obj.get(keys["title"]), start)
                if ident in seen:
                    continue
                seen.add(ident)
                ev = self.make_event(
                    title=obj.get(keys["title"]),
                    start=start,
                    end=end,
                    url=_dig(obj, keys["url"]) or o.get("homepage") or page,
                    description=obj.get(keys["description"]),
                    location_name=obj.get(keys["location"]) if keys["location"] else None,
                    image=_dig(obj, o["image_key"]) if o.get("image_key") else None,
                    price=("Wstęp wolny" if o.get("free_key") and obj.get(o["free_key"]) is True
                           else _text(obj.get(o["price_key"])) if o.get("price_key") else None),
                )
                if ev:
                    yield ev


def _dig(obj, path: str):
    for part in path.split("."):
        obj = obj.get(part) if isinstance(obj, dict) else None
    return obj if isinstance(obj, str) and obj.startswith("http") else None


def _text(v):
    return str(v) if isinstance(v, (str, int, float)) and str(v).strip() else None


def _strip_tz(v):
    """The time as written, its zone dropped: "+01:00", "Z", and an events plugin's unpadded "+1:00"."""
    if isinstance(v, str):
        return re.sub(r"(Z|[+-]\d{1,2}:?\d{2})$", "", v)
    return v
