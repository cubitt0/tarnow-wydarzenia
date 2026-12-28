"""Where a trip goes, for its weather (the line under "Kiedy": the meeting point at departure, the destination by day).

A trip's place is where the bus leaves (Stara Kapłanówka, an office in Tarnów); where it goes is only in its title
and text ("Kulig w Regietowie", "Słowacja: Vrbov – kąpielisko"). The AI names the places the trip spends its day at,
with their coordinates; Open-Meteo's geocoder (worldwide, no key) puts a named town on its own point when it agrees
with the AI's to within GEO_KM. `Event.destinations`: [[name, lat, lon], …], visiting order, at most three.

One request reads ~25 trips (the audiences' allowance: audience.py); answers are kept by the trip's texts, so an
unchanged trip is never asked again, and a trip under way or over gets its cached answer only.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime

import httpx

from .ai import Gemini
from .geo import haversine_km
from .models import TZ, Event

log = logging.getLogger(__name__)

TRIPS = "wycieczki"
SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "places": {"type": "array", "items": {
                        "type": "object",
                        "properties": {"name": {"type": "string"}, "country": {"type": "string"},
                                       "lat": {"type": "number"}, "lon": {"type": "number"}},
                        "required": ["name", "country", "lat", "lon"]}},
                },
                "required": ["id", "places"],
            },
        }
    },
    "required": ["items"],
}
PROMPT = """Kalendarz wydarzeń Tarnowa pokazuje przy wycieczce pogodę tam, dokąd jedzie. Miejsce wydarzenia to zwykle
miejsce zbiórki (parking, biuro w Tarnowie), a cel jest w tytule i opisie. Dla każdej wycieczki niżej podaj places:
miejsca, w których uczestnicy spędzają dzień, w kolejności zwiedzania, najwyżej 3, najważniejsze (najdłuższy pobyt)
nie musi być pierwsze.
- name: nazwa miejscowości w mianowniku, jak na mapie ("Regietów", "Vrbov", "Zakopane", "Wilno").
- Góry, dolina, region ("Gorce", "Dolina Kościeliska", "Bieszczady"): miejscowość, z której rusza szlak albo w której
  dzieje się program, jeśli tekst ją podaje ("wieża na Magurkach" → "Koninki"); inaczej główna miejscowość regionu
  ("Bieszczady" → "Ustrzyki Górne", "Dolina Kościeliska" → "Kiry").
- country: kod kraju ISO 3166 (PL, SK, HU, CZ, LT…). lat, lon: współrzędne tej miejscowości, 3 miejsca po przecinku.
- Wycieczka po okolicy miejsca zbiórki (rajd po Tarnowie, spacer, pielgrzymka do kościoła w mieście) albo tekst nie
  mówi, dokąd: places puste.
Pole id przepisz dokładnie.

Wycieczki:
{events}"""
BATCH = 25
TEXT_CHARS = 1500
VERSION = hashlib.sha256((PROMPT + json.dumps(SCHEMA, sort_keys=True)).encode()).hexdigest()[:8]
GEOCODER = "https://geocoding-api.open-meteo.com/v1/search"
GEO_KM = 30  # the geocoder's namesake further than this from the AI's point is another place: the AI's point stays
NEAR_KM = 15  # a destination this close to the meeting point is the meeting point's weather: no destination


def _text(e: Event) -> str:
    texts = list(dict.fromkeys(t for _, _, t in e.source_texts if t)) or [e.description or ""]
    return "\n".join(texts)[:TEXT_CHARS]


def _key(e: Event) -> str:
    return hashlib.sha256(f"{VERSION}|{e.title}|{_text(e)}".encode()).hexdigest()[:20]


def is_trip(e: Event) -> bool:
    return TRIPS in e.categories


def _geocode(name: str, country: str, lat: float, lon: float, cache: dict, online: list) -> tuple[float, float]:
    """The named town's own point when the geocoder knows a namesake near the AI's; else the AI's point. online: [bool],
    set to [False] by the first failure, so a geocoder that does not answer costs one timeout a build, not one a place."""
    k = f"geo|{name}|{country}"
    if k not in cache and online[0]:
        try:
            r = httpx.get(GEOCODER, params={"name": name, "count": 10, "language": "pl", "format": "json",
                                            **({"countryCode": country} if len(country) == 2 else {})}, timeout=10)
            r.raise_for_status()
            cache[k] = [[h["latitude"], h["longitude"]] for h in r.json().get("results") or []]
        except (httpx.HTTPError, ValueError, KeyError) as err:
            log.info("trip geocode failed for %r: %s; the AI's points this build", name, err)  # asked again next build
            online[0] = False
    hits = [(haversine_km(lat, lon, a, b), a, b) for a, b in cache.get(k) or []]
    best = min(hits, default=None)
    return (round(best[1], 3), round(best[2], 3)) if best and best[0] <= GEO_KM else (round(lat, 3), round(lon, 3))


def normalize(item: dict, e: Event, cache: dict, online: list) -> list:
    out = []
    for p in (item.get("places") or [])[:3]:
        name = str(p.get("name") or "").strip()
        try:
            lat, lon = float(p["lat"]), float(p["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not name or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        lat, lon = _geocode(name, str(p.get("country") or "").upper().strip(), lat, lon, cache, online)
        if e.lat is not None and haversine_km(e.lat, e.lon, lat, lon) < NEAR_KM:
            continue
        if all(n != name for n, *_ in out):
            out.append([name, lat, lon])
    return out


def find_destinations(events: list[Event], ai: Gemini, now: datetime | None = None, online: bool = True) -> dict:
    """Event.destinations for every trip of the main calendar, from the cache or the AI, soonest first.
    Returns the build's stats: trips_new (asked now), trips_waiting (for a later build), trips_with_destination."""
    now = now or datetime.now(TZ)
    path = ai.cache_dir / "trips.json"
    try:
        cache: dict = json.loads(path.read_text())
    except (OSError, ValueError):
        cache = {}
    todo: dict[str, list[Event]] = {}
    for e in sorted(events, key=lambda e: e.start):
        if not (e.in_main and is_trip(e)):
            continue
        k = _key(e)
        if k in cache:
            e.destinations = cache[k] or None
        elif e.over_at >= now:
            todo.setdefault(k, []).append(e)
    asked, keys, net = 0, list(todo), [online]
    for i in range(0, len(keys), BATCH):
        batch = keys[i:i + BATCH]
        if not ai.enabled or not ai.aud_budget_left():
            break
        blocks = []
        for n, k in enumerate(batch):
            e = todo[k][0]
            place = ", ".join(p for p in (e.location_name, e.address, e.town) if p)
            blocks.append(f"### id: {n}\nTytuł: {e.title}\nZbiórka: {place}\n{_text(e)}")
        result = ai.classify(PROMPT.replace("{events}", "\n\n".join(blocks)), SCHEMA)
        if result is None:
            break
        answered = {str(r.get("id", "")).strip(): r for r in result.get("items") or []}
        for n, k in enumerate(batch):
            if (r := answered.get(str(n))) is None:
                continue
            cache[k] = normalize(r, todo[k][0], cache, net)
            for e in todo[k]:
                e.destinations = cache[k] or None
            asked += 1
    if asked:
        path.write_text(json.dumps(cache, ensure_ascii=False))
    return {"trips_new": asked, "trips_waiting": len(keys) - asked,
            "trips_with_destination": sum(1 for e in events if e.destinations)}
