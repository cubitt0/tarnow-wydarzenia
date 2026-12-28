"""Rebuild the site in public/ from the live site's data, without fetching any source: a quick local
preview of page/feed changes. Then `docker compose up web` → http://localhost:8080

    docker compose run --rm -v ./scripts:/app/scripts:ro --entrypoint python scraper scripts/preview.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from urllib.request import Request, urlopen

from tarnow_events import archive, promo
from tarnow_events.config import Settings, load_sources
from tarnow_events.geo import Geocoder
from tarnow_events.models import Event, SourceRef
from tarnow_events.pipeline import locate, write_outputs
from tarnow_events.venues import assign_venues

LIVE = sys.argv[1] if len(sys.argv) > 1 else "https://tarnow-wydarzenia.pl"


def get(path: str):
    # The live site wants a browser-like user agent, not Python's default one.
    return json.load(urlopen(Request(f"{LIVE}/{path}", headers={"User-Agent": "Mozilla/5.0 (tarnow-wydarzenia preview)"})))


def event(d: dict) -> Event:
    refs = [SourceRef(**r) for r in d.pop("sources")]
    d["start"] = datetime.fromisoformat(d["start"])
    d["end"] = datetime.fromisoformat(d["end"]) if d["end"] else None
    return Event(source=refs[0], sources=refs, **d)


def main() -> None:
    settings = Settings.from_env()
    events = [event(d) for d in get("events.json")]
    stats = get("status.json").get("sources", {})
    configs = [c for c in load_sources(settings.sources_file) if c.enabled]
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    # The owner's promotion form (TE_PROMO_CSV), its links resolved against the live site's page archive; places
    # from the geocoder's cache only. Without the secret: no promotions.
    promos = []
    if settings.promo_csv:
        arch_file = settings.cache_dir / "preview-archive.json.gz"
        arch_file.write_bytes(urlopen(Request(f"{LIVE}/{archive.FILE}", headers={"User-Agent": "Mozilla/5.0 (tarnow-wydarzenia preview)"})).read())
        cfgs = {c.id: c for c in configs}
        geo = Geocoder(settings.cache_dir, online=False)

        def relocate(e: Event) -> float | None:
            dist = locate(e, cfgs[e.source.source_id], geo, settings.radius_km) if e.source.source_id in cfgs else None
            assign_venues([e])
            return dist

        promos = promo.load(settings, archive.load(arch_file), events, datetime.now().date())
        promo.apply_fixes(promos, events, relocate, settings.radius_km)
    write_outputs(settings, events, configs, stats, promos)
    print(f"{len(events)} events, {len(promos)} promotion rows from {LIVE} → {settings.out_dir}")


if __name__ == "__main__":
    main()
