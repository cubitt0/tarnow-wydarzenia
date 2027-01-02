from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from html import escape

from unidecode import unidecode

from . import archive, call, churches, contest, dawne, fbpages, http, nawigacja, nazwa, planer, promo, quality, snapshot, stages, submissions, zasady
from .address_names import name_address
from .ai import gemini
from .audience import display as audience_display, tag_audiences
from .trips import find_destinations
from .pictures_read import read_pictures
from .describe import improve_descriptions
from .masses import is_masses, one_a_day, set_mass_hours
from .mdtext import unstyle
from .categorize import (COURSES, TRIPS, categorize, contest_out_of_area, is_contest, is_holiday_marker, is_junk,
                         recategorize_unknown)
from .config import Settings, SourceConfig, load_sources, route_services
from .dedup import OWN_PRIORITY, deduplicate, join_placed, share_productions
from .howto import APPS, app_icon, howto_html
from .images import enrich_images, forget_pages, parse_place, price_in_text, tidy_gallery
from .poster_place import PosterPlaces
from .mirror import mirror_pictures
from .geo import (KNOWN_TOWNS, Geocoder, canonical_town, correct_tarnow, distance_from_tarnow, haversine_km, known_place,
                  FAR_CITIES, in_poland, nearest_town, norm_town, postal_town, town_named)
from .ical_out import build_calendar
from .models import CATEGORIES, TZ, Event
from .series import collapse_series, is_long
from .size import assign_sizes
from .tickets import drop_promo_price, free_ticket, infer_free
from .seo import USUAL, home_list, write_seo
from .ads import apply_ads
from .site import render_index, source_pages
from .timeinfer import apply_time, departure_time, eligible, infer_time, midnight_mass, new_years_midnight, this_years_start, session_hours, weekday_time
from .offlist import keep_announced, settings_key
from .places import base_form, holiday_note, place
from .prices import plainly_free, price_parts, shown_price
from .venues import BY_KEY, VENUES as DRAWN_VENUES, assign_venues, watermark
from .sources import REGISTRY
from .sources.articles import forget_articles
from .sources.base import apply_stated_end, first_of_several, is_machine_url, untrack, untrack_text
from .sources.facebook import FacebookSource, find_event_ids

log = logging.getLogger(__name__)

TARNOW_CITY_KM = 6.0
AI_TYPES = {"html_ai", "rss", "pdf_ai"}
RESELLER_GROUPS = ("bilety", "media")  # sources.yaml groups whose pictures are others' (dedup.merge, images.py)  # radius treated as "Tarnów itself" for tarnow.ics


def run_source(src, stats: dict) -> list[Event]:
    t0 = time.monotonic()
    http._reading.source = src.cfg.id
    try:
        events = list(src.fetch())
        stats[src.cfg.id] = {"ok": True, "events": len(events), "seconds": round(time.monotonic() - t0, 1)}
        log.info("%-32s %4d events (%.1fs)", src.cfg.id, len(events), time.monotonic() - t0)
        return events
    except Exception as e:  # a broken source must never break the feed
        stats[src.cfg.id] = {"ok": False, "events": 0, "error": f"{type(e).__name__}: {e}"[:300]}
        log.warning("%-32s FAILED: %s: %s", src.cfg.id, type(e).__name__, e)
        return []
    finally:
        http._reading.source = None


def read_called(fetched, came: set[str], stats: dict, by_source: dict, events: list[Event]) -> list[Event]:
    """Sources read once more now that pages they missed have come (call.py): the events with theirs replaced. A source
    that failed is left to retry_failed; one that fails now, or finds nothing where it did before, keeps its first read."""
    for src in call.waiting_sources(fetched, came, http._asked_by):
        sid = src.cfg.id
        if isinstance(src, FacebookSource) or not (stats.get(sid) or {}).get("ok"):
            continue
        first, skipped = stats[sid], getattr(src, "skipped", [])
        src.skipped = []
        got = run_source(src, stats)
        if not stats[sid].get("ok") or (first["events"] and not got):
            stats[sid], src.skipped = first, skipped
            continue
        log.info("%s: read again with the pages that came: %d events (%d before)", sid, len(got), first["events"])
        by_source[sid] = got
        events = [e for e in events if e.source.source_id != sid] + got
    return events


STALE_DAYS = 3  # a source that fails keeps its last good read's events this long
UNREACHABLE_DAYS = 14  # one whose site takes no connection at all: that says nothing about its events
AGAIN_FILE = "read-again.txt"  # in the cache: the sources to read in another run (the workflow's job "again")
AGAIN_MIN = 5  # fewer wait for the next build
_NO_CONNECTION = ("ConnectTimeout", "ConnectError")


def read_again(stats: dict, previous: dict) -> list[str]:
    """Sources that failed here and were read within the last day, when they are many: it is the run, not they
    (26.12.2026: 30 failed in one build, 6 in those before and after; a second try in the same run helped one). They
    are read again in a run of their own. A source that has failed for longer is not among them."""
    day = time.time() - 86400
    out = sorted(sid for sid, s in stats.items()
                  if s.get("ok") is False and (rec := previous.get(sid))
                  and (rec.get("stats") or {}).get("ok") is not False and rec.get("t", 0) > day)
    return out if len(out) >= AGAIN_MIN else []


def retry_failed(fetched, stats: dict, by_source: dict, previous: dict, reused: dict) -> list[Event]:
    """Sources that failed in this build: asked once more, now that the others are done (16.12.2026: 9 sources
    failed in one build, all of them fine in the builds before and after).
    Failing again, a source keeps the events of its last good read up to STALE_DAYS old (UNREACHABLE_DAYS when its
    site took no connection) instead of none (they are marked "stale_from" in status.json; the source still shows its
    error). Returns the events gained."""
    out: list[Event] = []
    http._unreachable.clear()  # "did not take a connection earlier in this run": asked once more all the same
    for src in fetched:
        sid = src.cfg.id
        if (stats.get(sid) or {}).get("ok") is not False:
            continue
        first = stats[sid]
        if isinstance(src, FacebookSource):  # its reads are counted and capped: not asked twice
            got = []
        else:
            got = run_source(src, stats)
        if stats[sid].get("ok"):
            log.info("%s: read on the second try (first: %s)", sid, first.get("error", "")[:120])
            by_source[sid] = got
            out += got
            continue
        rec = previous.get(sid) or {}
        error = stats[sid].get("error", "")
        days = UNREACHABLE_DAYS if error.startswith(_NO_CONNECTION) and "CERTIFICATE" not in error else STALE_DAYS
        if rec.get("events") and (rec.get("stats") or {}).get("ok") is not False \
                and time.time() - rec.get("t", 0) < days * 86400:
            kept = [snapshot.restore(d) for d in rec["events"]]
            stats[sid] = {**stats[sid], "events": len(kept), "stale_from": rec["t"]}
            reused[sid] = rec  # stored again with its own time: never older than that
            by_source.pop(sid, None)
            out += kept
            log.info("%s: failed twice, its %d events from %s kept", sid, len(kept),
                     datetime.fromtimestamp(rec["t"], TZ).strftime("%d.%m %H:%M"))
    return out


def town_from_text(ev: Event) -> None:
    """Events with a poster, a title and a date, the place only on the poster: the town named in the title or text
    ("Jarmark Bożonarodzeniowy – Rynek Brzeski"), else nothing and the event is dropped. Also when the place has a
    name and no town: a driving school's venue named "<school> Bochnia" with no city, for "Kurs kategoria A i B w Bochni",
    left its two Bochnia courses placed nowhere (21.12.2026)."""
    if not ev.town:
        ev.town = town_named(ev.title) or town_named(ev.location_name) or town_named(ev.description)


def depart_from(ev: Event, loc: dict) -> None:
    """A trip (sources.yaml `trips: true`) is where it leaves from: a club's walk on the Babia Góra near Strzyżów or its
    kulig in the Bieszczady starts in Tarnów, and the destination's distance must not drop it. A meeting point in the
    source's own town ("stara Kapłanówka") stays; anywhere else becomes the source's place, named in the description."""
    if ev.town and norm_town(ev.town) == norm_town(loc.get("town")):
        return
    goal = ", ".join(p for p in (ev.location_name, ev.town) if p)
    if goal and goal not in (ev.description or ""):
        ev.description = f"{ev.description}\n\nCel: {goal}" if ev.description else f"Cel: {goal}"
    ev.location_name, ev.address, ev.town = loc.get("name"), loc.get("address"), loc.get("town")
    ev.lat, ev.lon = loc.get("lat"), loc.get("lon")


# A line of an event's text that says where: "📍 Sala Koncertowa Zespołu Szkół Muzycznych w Tarnowie, Tarnów".
# 📌 is any note, not a place ("📌 Już niebawem spotykamy się w Tarnowie na manifestacji", 13.12.2026): it counts
# only with a label ("📌 Miejsce: …") or before a street ("📌 ul. Wałowa 10").
_LABEL = r"(?:gdzie|miejsce|adres|lokalizacja)\s*:\s*"
_TEXT_PLACE = re.compile(rf"^[ \t]*(?:📍\s*(?:{_LABEL})?|📌\s*{_LABEL}"
                         r"|📌\s*(?=(?:ul|al|pl|os|plac|aleja|aleje|osiedle|rynek)\b)|" + _LABEL + r")(.+)$",
                         re.I | re.M)


def described_place(ev: Event) -> bool:
    """Facebook's place is often only the city ("Tarnów", pinned at its centre) while the text says where: that
    place, located again. "Gdzie: Tarnów" (a car game all over town) says nothing more and changes nothing."""
    # Every part the town: "Tarnów, plac Sobieskiego" names the square (Facebook's freeform place) and stays.
    bare = not ev.location_name or all(norm_town(p) == norm_town(ev.town) for p in ev.location_name.split(",") if p.strip())
    if ev.address or not bare:
        return False
    for m in _TEXT_PLACE.finditer(ev.description or ""):
        place = parse_place(m.group(1))
        if place:
            name, address, town = place
            ev.location_name, ev.address, ev.town = name, address, town or ev.town
            ev.lat = ev.lon = None
            return True
    return False


_VERSUS = re.compile(r"\s+[-–]\s+")


def _home_team(ev: Event) -> str | None:
    teams = _VERSUS.split(ev.title or "")
    return " ".join(teams[0].lower().split()) if len(teams) == 2 and "sport" in (ev.categories or []) else None


def borrow_home_halls(events: list[Event]) -> int:
    """tarnow.pl's sports calendar names the hall at some of a team's home games only ("AZS PWSZ Tarnów - Pogorzanka
    Pogorzyce (hala Akademii Tarnowskiej, ul. Mickiewicza 8)", its game four days before without): the team's
    other home games in the same source take it."""
    halls: dict[tuple[str, str], tuple] = {}
    for e in events:
        if (home := _home_team(e)) and (e.location_name or e.address):
            halls.setdefault((e.source.source_id, home), (e.location_name, e.address, e.town, e.lat, e.lon))
    n = 0
    for e in events:
        if (home := _home_team(e)) and not (e.location_name or e.address) \
                and (hall := halls.get((e.source.source_id, home))):
            e.location_name, e.address, e.town, e.lat, e.lon = hall
            n += 1
    return n


_POSTAL_TOWN = re.compile(r"\b\d{2}-\d{3}\s+([^\d,]+)")


def pinned_town(ev: Event, d: float) -> str | None:
    """The town of a "Tarnów" event whose own pin lies d km from Tarnów, beyond the city: the one its place names
    ("Dworska 1, 33-113 Zgłobice", "Gminne Centrum Kultury w Wierzchosławicach"), else the nearest known town.
    Just outside the city (up to twice its radius) only another town counts, and None keeps "Tarnów": Facebook gave
    the yoga in Wierzchosławice (8.8 km out) no town, so it took the source's "Tarnów" (13.12.2026)."""
    text = ", ".join(p for p in (ev.location_name, ev.address) if p)
    m = _POSTAL_TOWN.search(text)
    named = canonical_town(m.group(1).strip()) if m else None
    if not named:
        named = town_named(text)
        pt = KNOWN_TOWNS.get(norm_town(named) or "")
        if pt and haversine_km(ev.lat, ev.lon, *pt) > 10:
            named = None  # "Pub Pilzner": a word, not Pilzno
    if named and norm_town(named) != "tarnow":
        return named
    near = nearest_town(ev.lat, ev.lon)
    if d > 2 * TARNOW_CITY_KM:
        return near or ""  # "": no known town near, the pin alone places it
    return near if near != "Tarnów" else None


# A course is something to finish: a term of photography (06.10–14.02) is, a dance school's season (09–06) is not.
COURSE_MAX_DAYS = 160


def course_start(ev: Event) -> bool:
    """A course is shown on the day it starts, when one can still join; its whole run goes into the text
    ("Kurs: 18.01–02.02.2027."). Spread over weeks it would be an all-day banner on every day of the run, and
    still on offer after the first lesson. False: a season-long group, not a course (dropped)."""
    if not ev.end:
        return True
    last = ev.end.astimezone(ev.start.tzinfo).date()  # all-day: the last day itself (sources/ics.py, series.py)
    days = (last - ev.start.date()).days
    if days > COURSE_MAX_DAYS:
        return False
    if days >= 1:
        run = f"Kurs: {ev.start:%d.%m}–{last:%d.%m.%Y}."
        if run not in (ev.description or ""):
            ev.description = f"{run}\n\n{ev.description}" if ev.description else run
        ev.end = None
    return True


ONLINE = re.compile(r"\bonline\b|webinar|\bzoom\b|\bteams\b|livestream|transmisj\w* (?:na żywo|online|w internecie)",
                    re.I)


# Countries a place may be given as, as unidecode(…).lower() writes them.
_COUNTRIES = frozenset((
    "albania andora anglia armenia austria azerbejdzan belgia bialorus bulgaria chorwacja cypr czarnogora czechy dania "
    "egipt estonia finlandia francja grecja gruzja hiszpania holandia irlandia islandia izrael jordania kosowo litwa "
    "lotwa luksemburg maroko moldawia niderlandy niemcy norwegia portugalia rumunia serbia slowacja slowenia szkocja "
    "szwajcaria szwecja tunezja turcja ukraina walia wegry wlochy").split()) | {
    "bosnia i hercegowina", "macedonia polnocna", "wielka brytania"}


def abroad(ev: Event) -> bool:
    """An event whose place is another country ("Turcja", "Antalya, Turcja"). The map, asked for it in Poland, finds
    nothing, and the team's own town was taken: Termalica's five friendlies at its camp in Turkey stood in Nieciecza, and
    one over all the camp's days in Tarnów (1.1.2027). Not a trip, which leaves from here, nor a contest, run here for a
    prize there; a place with an address of its own is where the address is."""
    if is_contest(ev) or TRIPS in ev.categories:
        return False
    return any(unidecode(p).lower().split(",")[-1].strip() in _COUNTRIES for p in (ev.address or ev.location_name, ev.town) if p)


def placeless_reason(ev: Event) -> str:
    """Why an event with no map point is dropped: "elsewhere" when it is online or names a city far away (a ticket
    portal's concert in Gdańsk, a webinar), "no_location" when nothing says where it is (owner, 21.12.2026: the two
    were one list)."""
    words = " ".join(p for p in (ev.location_name, ev.address, ev.town, ev.title, (ev.description or "")[:400]) if p)
    if ONLINE.search(words) or town_named(words) in FAR_CITIES or postal_town(ev.address):
        return "elsewhere"
    return "no_location"


# A Mass's intention: whom it is offered for, with names. In brackets after its hour, or after a cross.
_INTENTION = re.compile(
    r"\+|†|\b[śŚ]p\b|\brocz(?:\.|nic)|\br\. ?śm|śmierci|\bBoż\w+ [Bb]łog|\bo zdrowie|\bz podz|\b[uU]rodzin|\b[iI]mienin"
    r"|\bod (?:syna|c[oó]r\w+|dzieci|rodzin\w+|żony|męża|wnuk\w+)")
_DEAD = re.compile(r"\s*(?:[-–:,(]\s*)?(?:\d\.\s*)?(?:\+{1,2}|†|\b[śŚ]p\.)\s*[A-ZĄĆĘŁŃÓŚŹŻ][^;.\n]*")


def drop_intentions(text: str | None) -> str | None:
    """no_intentions: a parish's text without its Masses' intentions, which name private people, the dead and the ill
    among them ("9.00 (+ Jan Nowak, w 29 r. śm.)" → "9.00"). The hours stay, and so do brackets that name nobody."""
    if not text:
        return text
    text = re.sub(r"\s*\([^()]*\)", lambda m: "" if _INTENTION.search(m[0]) else m[0], text)
    return _DEAD.sub("", text)


def skipped_title(title: str, cfg: SourceConfig) -> bool:
    """skip_events: regex (case and Polish letters ignored) of titles a source's events are left out by, whatever the
    AI answered: a plan of home visits lists streets and flats, no event (24.12.2026)."""
    rx = cfg.options.get("skip_events")
    return bool(rx and re.search(rx, unidecode(title).lower()))


def prize_elsewhere(ev: Event, cfg: SourceConfig) -> bool:
    """A contest on a wall or in a group of ours whose prize is far away: it is run here, so it is placed at home (as
    ai.PROMPT asks of a site's contests: the organiser's town). A Tarnów group's "podwójna wejściówka na koncert Małe TGD",
    in Kraków, was left out as too far (30.12.2026). Not the post search's, whose posts come from all of Poland (no town)."""
    if not is_contest(ev) or cfg.type != "facebook_posts" or not cfg.town:
        return False
    ev.town, ev.location_name, ev.address, ev.lat, ev.lon = cfg.town, None, None, None, None
    return True


def stated_far(ev: Event, geo: Geocoder, radius_km: float) -> float | None:
    """How far away the event is by the coordinates its own page states, when that is past the radius (enrich_images
    set them; a source's own far pin never gets there). None: near, or the page names a place of ours or an address
    with a house number here: then those coordinates are wrong, and go."""
    if ev.lat is None or ev.lon is None or (dist := distance_from_tarnow(ev.lat, ev.lon)) <= radius_km:
        return None
    here = known_place(ev.location_name) or known_place(ev.address)
    if not here and ev.address and re.search(r"[^\W\d]{3}.*\d", ev.address):
        pt = geo.query(", ".join(p for p in (ev.address, ev.town) if p))
        here = pt and distance_from_tarnow(*pt) <= radius_km
    if not here:
        return dist
    ev.lat = ev.lon = None
    return None


def locate(ev: Event, cfg: SourceConfig, geo: Geocoder, radius_km: float) -> float | None:
    """Fill lat/lon and return distance from Tarnów, or None when the place is unknowable."""
    if ev.lat is not None and ev.lon is not None and not in_poland(ev.lat, ev.lon):
        ev.lat = ev.lon = None  # a page's coordinates of a Tarnow in Germany: the event's own place decides
    if ev.lat is not None and ev.lon is not None and distance_from_tarnow(ev.lat, ev.lon) > radius_km \
            and (ev.address or ev.location_name):
        # A source's pin past the radius while its own address is near: the address wins. A city calendar pinned its
        # market square (ul. Józefa Bema, Tarnów) 78 km away and the market was dropped as too far (21.12.2026).
        pt = geo.query(", ".join(p for p in (ev.address or ev.location_name, ev.town or cfg.town) if p))
        if pt and distance_from_tarnow(*pt) <= radius_km:
            ev.lat, ev.lon = pt
    town_pt = geo.town(ev.town) if ev.town else None
    if ev.lat is not None and ev.lon is not None and norm_town(ev.town) == "tarnow":
        # The source's own pin is outside the city: its "Tarnów" is the listing's city, not the venue's.
        d = distance_from_tarnow(ev.lat, ev.lon)
        if d > TARNOW_CITY_KM:
            town = pinned_town(ev, d)
            if town is not None:
                ev.town = town or None
                town_pt = geo.town(ev.town) if ev.town else None
    if ev.lat is None or ev.lon is None:
        town = ev.town or cfg.town
        known = (known_place(ev.location_name) or known_place(ev.address)) if norm_town(town) in (None, "tarnow") \
            else None
        pt = known[0] if known else None
        if known and known[1] and not ev.address:
            ev.address = known[1]  # "Filia nr 12" → ul. Klikowska 6
        if pt is None and (ev.location_name or ev.address):
            q = ", ".join(p for p in (ev.address or ev.location_name, town) if p)
            pt = geo.query(q)
            if pt is None and ev.address and ev.location_name:
                pt = geo.query(", ".join(p for p in (ev.location_name, town) if p))
        pt = pt or town_pt
        if pt is None and not postal_town(ev.address):
            # Not for an address in another town that the map did not find (or did not answer for): in the source's own
            # town, an exhibition in Elbląg was published as in Tarnów (30.12.2026).
            pt = geo.town(cfg.town)
        if pt is None:
            return None
        ev.lat, ev.lon = pt
        if not ev.town:
            ev.town = cfg.town
    dist = distance_from_tarnow(ev.lat, ev.lon)
    # A venue geocoded to a same-named street in another city: trust the town instead.
    if dist > radius_km and town_pt and distance_from_tarnow(*town_pt) <= radius_km:
        ev.lat, ev.lon = town_pt
        dist = distance_from_tarnow(*town_pt)
    return dist


PIN_IS_CENTRE_KM = 0.05


def place_from_description(events: list[Event], before: dict, cfg_by_id: dict, geo: Geocoder, radius_km: float) -> int:
    """Events the description's answer gave a place their sources did not (describe.vague_place: the town at most):
    on the map there, unless a source's own pin away from the town's centre says better, and at a drawn venue if it
    is one. A place that cannot be found nearby leaves the event as it was."""
    placed = 0
    for e in events:
        name, address, lat, lon, town = before[id(e)]
        centre = geo.town(e.town) if e.town else None
        if lat is None or centre is None or abs(lat - centre[0]) + abs(lon - centre[1]) < 0.001:
            e.lat = e.lon = None
            cfg = cfg_by_id.get(e.source.source_id) or SourceConfig(e.source.source_id, e.source.source_name, "", "")
            dist = locate(e, cfg, geo, radius_km)
            if dist is None or dist > radius_km:
                e.location_name, e.address, e.lat, e.lon, e.town = name, address, lat, lon, town
                continue
        assign_venues([e])
        placed += 1
    return placed


def placeless_in_tarnow(ev: Event) -> bool:
    """No source and no page named a place, and the event is in "Tarnów" only because a source lists Tarnów: a
    nationwide ticket shop's Tarnów list also carries a forum in Warsaw or a workshop online (user, 18.12.2026).
    Only for such sources (sources.yaml: placeless_elsewhere): a local one's placeless event is in Tarnów or near it.
    Read after the events' own pages, which may name the place.
    Another town stays: a source names that one on purpose; so does a title that names Tarnów ("Tarnów - koncert
    zespołu …", a ticket shop's)."""
    if ev.location_name or ev.address or ev.venue or norm_town(ev.town) not in (None, "tarnow"):
        return False
    if norm_town(town_named(ev.title)) == "tarnow":
        return False
    # A pin of the source's own away from the centre is a place, unnamed (the fallback pin is the centre).
    return ev.lat is None or ev.lon is None or distance_from_tarnow(ev.lat, ev.lon) <= PIN_IS_CENTRE_KM


FORGET = {"pages", "ai"}


def run(settings: Settings, only: set[str] | None = None, use_ai: bool = True,
        refetch: set[str] | None = None, forget: set[str] = frozenset()) -> dict:
    """Every stage one after another, as the workflow runs them in jobs of their own (.github/workflows/): the sources
    read, joined, their texts by the AI, the site written. The city's pages only when every source is read; `only` is a
    test of a few sources and leaves the cache's last build as it is. Local builds and tests."""
    if not use_ai:
        settings.gemini_api_key = None
    got = read(settings, only=only, refetch=refetch, forget=forget)
    last = texts(settings, merge(settings, got))
    if refetch is None and not only:
        for part in stages.CITY:
            city(settings, part)
    return site(settings, last)


def read(settings: Settings, only: set[str] | None = None, refetch: set[str] | None = None,
         forget: set[str] = frozenset(), event: str | None = None) -> dict:
    """Stage 1: the sources read. refetch: only these (ids, "type:x", "group:x"); the others' events come from the last
    build's snapshot (snapshot.py), or are fetched when it has none. event: a page of the site, whose sources alone are
    read, and in the next stages it alone is worked on. forget (FORGET): what is read again, for the refetched sources
    (all sources without refetch): "pages" the events' own pages (pictures, hours, texts), "ai" the AI's answers about
    their listings and posts. Returns what stage 2 starts from, saved for it too."""
    stage = stages.Stage(settings, "sources", save=not only)
    steps = stage.steps
    target = None
    if event:
        target = stages.find_event(settings, event)
        refetch = {r["source_id"] for r in target["sources"]}
        log.info("one event: its %d sources are read", len(refetch))
    configs = [c for c in load_sources(settings.sources_file) if c.enabled and (not only or c.id in only)]
    sources = []
    for cfg in configs:
        cls = REGISTRY.get(cfg.type)
        if cls is None:
            log.error("source %s: unknown type %r", cfg.id, cfg.type)
            continue
        sources.append(cls(cfg, settings))

    stats: dict[str, dict] = {}
    previous = snapshot.load_sources(settings.cache_dir)  # partial builds' copies, and failed sources' last read
    chosen = snapshot.select(configs, refetch) if refetch is not None else {s.cfg.id for s in sources}
    # Sources the last build read are taken as they were then; the rest are fetched (a new source has no copy).
    reused = {s.cfg.id: previous[s.cfg.id] for s in sources if s.cfg.id not in chosen and s.cfg.id in previous} \
        if refetch is not None else {}
    if "ai" in forget:
        for s in sources:
            if s.cfg.id in chosen and (n := s.forget_ai()):
                log.info("forget: %s: %d AI answers", s.cfg.id, n)
    if "pages" in forget and refetch is not None:  # not for every source at once
        for sid in sorted(chosen):
            if n := sum(forget_articles(sid, d) for d in (settings.cache_dir, settings.cache_dir / "ai")):
                log.info("forget: %s: %d articles", sid, n)
    fetching = [s for s in sources if s.cfg.id not in reused]
    if refetch is not None and not fetching:
        raise SystemExit("no source by this name: nothing to read")
    if refetch is not None:
        log.info("partial build: fetching %d sources (%s), %d from the snapshot of the last build",
                 len(fetching), ", ".join(sorted(s.cfg.id for s in fetching)[:30]), len(reused))
    by_source: dict[str, list[Event]] = {}
    calls = stage.calls
    calls.send()  # the sources' own pages without a copy; what the sources miss while they are read comes in the second call

    def fetch(src) -> list[Event]:
        got = run_source(src, stats)
        by_source[src.cfg.id] = got
        return got

    fb_sources = [s for s in fetching if isinstance(s, FacebookSource)]
    ai_sources = [s for s in fetching if s.cfg.type in AI_TYPES]
    others = [s for s in fetching if not isinstance(s, FacebookSource) and s.cfg.type not in AI_TYPES]
    with ThreadPoolExecutor(max_workers=8) as pool:
        batches = list(pool.map(fetch, others))
    events = [e for batch in batches for e in batch]
    for sid, rec in reused.items():
        events += [snapshot.restore(d) for d in rec["events"]]
        stats[sid] = {**rec.get("stats", {}), "reused_from": rec.get("t")}
    calls.collect()  # what has come by now is there for the AI's sources at once
    steps.done("sources read without AI")
    # Facebook's Pages, walls and search need nothing from the other sources: they are read meanwhile, one after
    # another in a thread of their own (Facebook sees the same pace as before; their AI requests queue with the
    # others'). They used to wait for the AI sources: 12 of the build's minutes after 16 (20.12.2026).
    # Only the permalinks source (type "facebook") follows up the links the other sources found, so it comes after.
    fb_alone = [s for s in fb_sources if s.cfg.type != FacebookSource.type]
    with ThreadPoolExecutor(max_workers=1) as fb_pool:
        fb_done = fb_pool.submit(lambda: [fetch(fb) for fb in fb_alone])
        # AI sources one by one, most important first: if the daily budget runs out, it is the
        # news portals that wait for tomorrow, not the theatre.
        for src in sorted(ai_sources, key=lambda s: -s.cfg.priority):
            events += fetch(src)
        fb_done.result()

    steps.done("sources read by the AI, Facebook")
    # Facebook permalinks found in any other source's events are followed up.
    fb_ids: set[str] = set()
    for e in events:
        for r in e.all_sources():
            fb_ids |= find_event_ids(r.url)
        fb_ids |= find_event_ids(e.description)
    for fb in fb_sources:  # in their order, as before
        if fb.cfg.type == FacebookSource.type:
            fb.discovered = fb_ids
            fetch(fb)
        events += by_source[fb.cfg.id]
    # Twice: a source whose list came with the first call may miss the articles on it.
    for again in (False, True):
        if again:
            events += retry_failed(fetching, stats, by_source, previous, reused)
        calls.send()
        if came := calls.collect(wait=True):
            events = read_called(fetching, came, stats, by_source, events)
    steps.done("pages the proxy was called for")
    gone = archive.load(settings.out_dir / archive.FILE, settings.cache_dir / archive.FILE).values()
    events += keep_announced(fetching, stats, by_source, previous, settings.cache_dir, datetime.now(TZ).date(), gone)
    # Every source's events as it returned them: what the next stage starts from, and the next partial build. In one
    # order whoever finished first, or two builds of the same events could join their duplicates differently.
    by_priority = [s.cfg.id for s in [*(s for s in sources if not isinstance(s, FacebookSource) and s.cfg.type not in AI_TYPES),
                                      *sorted((s for s in sources if s.cfg.type in AI_TYPES), key=lambda s: -s.cfg.priority),
                                      *(s for s in sources if isinstance(s, FacebookSource))]]
    records = snapshot.source_records(by_source, stats, reused, {s.cfg.id: settings_key(s.cfg) for s in sources},
                                      {s.cfg.id: s for s in fetching})
    records = {sid: records[sid] for sid in by_priority if sid in records}
    if "pages" in forget or target:
        pages = {r["url"] for r in target["sources"]} if target else None if refetch is None else \
            {r.url for e in events if e.source.source_id in chosen for r in e.all_sources()}
        log.info("forget: %d event pages", forget_pages(settings.cache_dir, pages))
    steps.done("Facebook links, failed sources again")
    out = {"stats": stats, "raw_events": len(events), "reused": sorted(reused), "target": target,
           "mode": "event" if target else "full" if refetch is None else "sources", "only": sorted(only or ()),
           # Each dropped event by title for the owner's quality report (quality.py), but those outside the dates.
           "dropped_items": [{**i, "source": s.cfg.id} for s in fetching for i in getattr(s, "skipped", ())]}
    # A build with --only is a test of a few sources: it keeps the last full snapshot as it is.
    if not only:
        snapshot.save_records(settings.cache_dir, records)
        (settings.cache_dir / AGAIN_FILE).write_text(",".join(read_again(stats, previous)) if not target else "")
        snapshot.save_stage(settings.cache_dir, "read", out)
        # the pages the sources taken from the snapshot asked the proxy for when they were fetched stay on its list
        stage.save(keep_wanted=bool(reused))
    return {**out, "records": records}


def merge(settings: Settings, got: dict | None = None) -> dict:
    """Stage 2: the sources' events placed on the map, sorted, joined with their duplicates and completed from their own
    pages. got: read()'s result, else as that stage saved it."""
    if got is None:
        got = snapshot.load_stage(settings.cache_dir, "read")
        if not got:
            raise SystemExit("merge: no sources read in the cache: run the stage before it")
        got["records"] = snapshot.load_sources(settings.cache_dir)
    stage = stages.Stage(settings, "merge", save=not got["only"])
    return stage.run(lambda: _merge(settings, got, stage))


def _merge(settings: Settings, got: dict, stage) -> dict:
    steps, records, target = stage.steps, got["records"], got["target"]
    every = load_sources(settings.sources_file)
    configs = [c for c in every if c.enabled and (not got["only"] or c.id in got["only"])]
    cfg_by_id = {c.id: c for c in configs}
    now = datetime.now(TZ)
    lo, hi = now - timedelta(days=settings.days_back), now + timedelta(days=settings.days_ahead)
    geo = Geocoder(settings.cache_dir)
    posters = PosterPlaces(gemini(settings), settings.cache_dir, now)  # a placeless event's place from its poster
    events = [snapshot.restore(d) for sid, rec in records.items() if sid in cfg_by_id for d in rec["events"]]
    kept: list[Event] = []
    dropped = {"window": 0, "junk": 0, "no_location": 0, "elsewhere": 0, "too_far": 0, "contest_area": 0,
               "contest_school": 0, "contest_none": 0, "contest_over": 0, "no_hours": 0}
    dropped_items = list(got["dropped_items"])

    def drop(ev: Event, reason: str, dist: float | None = None) -> None:
        dropped[reason] += 1
        if reason != "window":
            dropped_items.append(quality.dropped_item(ev, reason, dist))

    borrow_home_halls(events)
    log.info("churches: %d events got their church's own address", churches.own_address(events, every))
    for ev in events:
        cfg = cfg_by_id[ev.source.source_id]
        # The owner's own events (sources/private_sheet.py) are taken as written: no junk filter, no time or price
        # guessed from the text, and never dropped for their place (a warning names them instead).
        own = ev.priority >= OWN_PRIORITY
        # Facebook's "bold" letters (𝐊𝐚𝐬𝐚) as plain text: in the description as **bold**, in the title plain
        ev.title, ev.description = unstyle(ev.title, mark=False), unstyle(ev.description)
        for ref in ev.all_sources():  # no tracking in links (utm_*, fbclid, Google's redirect), the text's or ours
            ref.url = untrack(ref.url) or ref.url
        ev.description, ev.tickets = untrack_text(ev.description), untrack(ev.tickets)
        if not own and (is_junk(ev.title) or is_holiday_marker(ev.title, bool(ev.location_name or ev.address))):
            drop(ev, "junk")
            continue
        if skipped_title(ev.title, cfg):
            drop(ev, "junk")
            continue
        if cfg.options.get("no_intentions"):
            ev.description = drop_intentions(ev.description)
        if cfg.options.get("excerpt"):
            ev.description = mark_excerpt(ev.description)
        if not own:
            described_place(ev)
            ev.location_name = base_form(ev.location_name)
        ev.town = correct_tarnow(canonical_town(ev.town), " ".join(p for p in (ev.location_name, ev.address) if p))
        if not own:
            if cfg.options.get("own_place"):  # a parish: its feast day's Masses, "jak w każdą niedzielę"
                set_mass_hours(ev, cfg.options.get("masses"))
            infer_time(ev)
            if cfg.options.get("own_place") and ev.all_day and is_masses(ev.title):
                drop(ev, "no_hours")  # Masses on a day, but nobody knows when: no use to anyone (owner, 25.12.2026)
                continue
            midnight_mass(ev)  # a Pasterka at 00:00 on 24.12 is the night to the 25th
            new_years_midnight(ev)
            if cfg.options.get("first_seen"):
                this_years_start(ev)
            if cfg.options.get("trips") and eligible(ev) and (leaves := departure_time(ev.description)):
                apply_time(ev, leaves)  # a trip's programme of hours: the one it leaves at
            drop_promo_price(ev)
            if not ev.price:  # "Bilet: 40 zł" in the text of a source without a price field (Facebook)
                ev.price = price_in_text(ev.description)
        infer_free(ev)
        if not own:
            first_of_several(ev)
        if not own:  # "aż do 2 lutego": the end its text gives, when the source gave none
            apply_stated_end(ev, f"{ev.title}\n{ev.description or ''}")
        contest.assume_end(ev)  # a contest that names no last day of entries
        if (ev.end or ev.start) < lo or ev.start > hi:
            dropped["window"] += 1
            continue
        if cfg.options.get("town_from_text"):
            town_from_text(ev)
        if cfg.options.get("trips") and cfg.location:
            # A week touring Romania with a club is a holiday, not a day out from Tarnów.
            if ev.end and (ev.last_day - ev.day).days + 1 > int(cfg.options.get("max_days", 3)):
                dropped["window"] += 1
                continue
            depart_from(ev, cfg.location)
        # "Krakowska 5, 33-100 Tarnów" (Facebook's place for a club) → "Gold Angels": before the merge, so its
        # copy from a source that names the place joins it.
        name_address(ev)
        if not own and abroad(ev):
            drop(ev, "elsewhere")
            continue
        dist = locate(ev, cfg, geo, settings.radius_km)
        if dist is None and not own and posters.place(ev):
            dist = locate(ev, cfg, geo, settings.radius_km)
        if dist is not None and dist > settings.radius_km and prize_elsewhere(ev, cfg):
            dist = locate(ev, cfg, geo, settings.radius_km)
        if own and (dist is None or dist > settings.radius_km):
            log.warning("%s: „%s” (%s) – %s", cfg.id, ev.title, ev.start.date(),
                        "nie udało się ustalić miejsca na mapie" if dist is None
                        else f"miejsce {dist:.0f} km od Tarnowa, poza promieniem")
        elif dist is None:
            drop(ev, placeless_reason(ev))
            continue
        elif dist > settings.radius_km:
            drop(ev, "too_far", dist)
            continue
        venue, club, kids = (records[ev.source.source_id].get("kinds") or {}).get(ev.source.url) or (None, False, False)
        categorize(ev, cfg.category, from_source=ev.categories != [cfg.category], venue=venue, club=club, kids=kids,
                   only=bool(cfg.options.get("only_category")))
        if COURSES in ev.categories and not course_start(ev):
            dropped["window"] += 1
            continue
        if is_contest(ev) and contest_out_of_area(ev.title):  # for all of Poland or the voivodeship
            drop(ev, "contest_area")
            continue
        contest.assume_end(ev)  # known for a contest only by its title
        kept.append(ev)
    # Drawn venues (venues.py): one pin per building before dedup, so its reports by several sources merge.
    assign_venues(kept)
    kept = collapse_series(kept)

    out = settings.out_dir
    state_path = out / "state.json"
    uid_state: dict[str, str] = {}
    if state_path.exists():
        uid_state = json.loads(state_path.read_text()).get("uids", {})
    # Events the last build published (their UIDs): only new ones get a long text shortened by AI. No state
    # (first build, failed download) counts nothing as new, so the whole calendar is not rewritten at once.
    published_before = set(uid_state.values())
    # Portals that retell others' announcements (sources.yaml: secondhand): last in every merge, text never shown.
    secondhand = {c.id for c in configs if c.options.get("secondhand")}
    # Titles the AI wrote from a text (pages, feeds, PDFs, wall posts), not copied from a field of the source.
    ai_titled = {c.id for c in configs if c.type in AI_TYPES or c.type == "facebook_posts"}
    # Ticket shops and portals: their posters are the organiser's, cropped their way; never an extra picture.
    resellers = {c.id for c in configs if c.group in RESELLER_GROUPS} | secondhand
    # Places that write only of themselves (sources.yaml: own_place): the same service in two churches is two events.
    homes = {c.id for c in configs if c.options.get("own_place")}
    kept = one_a_day(kept, homes)
    merged = deduplicate(kept, uid_state, secondhand, ai_titled, resellers, homes)
    others: list[Event] = []
    if target:  # one event: the rest stay as the last build finished them
        merged, others = stages.only_event(settings, merged, target)
    venue_events = assign_venues(merged)
    # Pictures and ticket links from the events' own pages (cinema has posters already; skip it).
    # Also the full description where a source sends only its start (sources.yaml: full_text).
    # Our own events name our front page as their source (sources/private_sheet.py): never read for a picture.
    always = {c.id for c in configs if c.options.get("ai_description") == "always"} | secondhand
    steps.done("places and duplicates")
    img_stats = enrich_images([e for e in merged if e.in_main], settings.cache_dir,
                              listing_urls={c.url for c in configs} | {f"{settings.public_base_url}/"},
                              full_text=full_text_specs(configs),
                              homes={c.id: c.options.get("homepage") or c.url for c in configs
                                     if c.options.get("homepage") or not is_machine_url(c.url)},
                              ai_only=always,
                              articles={c.id for c in configs if c.type == "rss"}, resellers=resellers,
                              radius_km=settings.radius_km)
    for e in [e for e in merged if is_contest(e) and e.priority < OWN_PRIORITY]:
        contest.end_by_results(e)
        # its own page says it closed before, its text that it is over, for one school's pupils or no contest at all
        if why := "window" if (e.end or e.start) < lo else contest.not_to_enter(e):
            drop(e, why)
            merged.remove(e)
    for e in merged:  # once more, with the events' full texts: a portal's own text is cut before "the first of three"
        if e.priority < OWN_PRIORITY and not is_contest(e) and first_of_several(e):
            log.info("the first of several, on its own day: %r", e.title[:60])
    # A course's timetable ("Środa 20:00 - 21:00, Piątek 19:00 - 20:00") often comes with its page's full text only.
    for e in merged:
        if eligible(e) and (scheduled := weekday_time(e.description or "", e.start.weekday())):
            apply_time(e, scheduled)
    # A few days with set hours ("15, 16 i 17 grudnia, godz. 10:00 i 11:00"): read before the AI rewrites the text.
    daily = {id(e): h for e in merged if (h := session_hours(e))}
    # Events the source gave no place for and whose own page names one (enrich_images cleared their pin, or set the
    # page's own coordinates: those of a Tarnow in Germany put the event out of the radius).
    relocated = [e for e in merged if e.lat is None or distance_from_tarnow(e.lat, e.lon) > settings.radius_km]
    gone: set[int] = set()
    for e in relocated:
        if e.priority < OWN_PRIORITY and (far := stated_far(e, geo, settings.radius_km)):
            gone.add(id(e))
            drop(e, "too_far", far)
            continue
        dist = locate(e, cfg_by_id[e.source.source_id], geo, settings.radius_km)
        if dist is None and e.priority < OWN_PRIORITY and posters.place(e):
            dist = locate(e, cfg_by_id[e.source.source_id], geo, settings.radius_km)
        if (dist is None or dist > settings.radius_km) and e.priority < OWN_PRIORITY:  # own events stay (warned above)
            gone.add(id(e))
            drop(e, placeless_reason(e) if dist is None else "too_far", dist)
    elsewhere = {c.id for c in configs if c.options.get("placeless_elsewhere")}
    for e in merged:  # every source of it a nationwide list's: a local one vouches for the town
        if id(e) not in gone and e.priority < OWN_PRIORITY and placeless_in_tarnow(e) \
                and all(r.source_id in elsewhere for r in e.all_sources()):
            gone.add(id(e))
            drop(e, "elsewhere")  # a nationwide list's event with no place of ours: online or in another city
    merged = [e for e in merged if id(e) not in gone]
    posters.save()
    if posters.asked or posters.found:
        log.info("places from posters: %d posters read, %d events placed", posters.asked, posters.found)
    venue_events += assign_venues([e for e in relocated if id(e) not in gone])
    assign_venues([e for e in merged if not e.venue])  # a place from the event's own page (enrich_images)
    merged = join_placed(merged, secondhand, ai_titled, resellers)
    shared = share_productions(merged + others)
    if shared:
        log.info("pictures shared by performances of one production: %d events gained some", shared)
    for e in merged:
        tidy_gallery(e)
    # Cinema: no page reading, but a screening listed by a ticket shop is its own ticket link.
    for e in merged:
        if not e.in_main and not e.tickets:
            e.tickets = free_ticket(e)
    apply_tickets_fallback(merged, configs)
    # "Czytaj dalej" to the main source: decided on the texts as fetched, before the AI rewrites any.
    always_more = {c.id for c in configs if c.options.get("read_more") == "always"}
    for e in merged:
        e.desc_more = desc_cut(e.description) or e.all_sources()[0].source_id in always_more
    steps.done("events' own pages")
    new = [e.uid for e in merged if e.uid not in published_before] if published_before else []
    if target:
        uid_state = {k: u for k, u in uid_state.items() if u == target["uid"]}
    out = {**{k: got[k] for k in ("stats", "mode", "only", "reused", "target")}, "events": [snapshot.dump(e) for e in merged],
           "daily": {e.uid: daily[id(e)] for e in merged if id(e) in daily}, "new": new, "uids": uid_state, "dropped_items": dropped_items,
           "partial": {"raw_events": got["raw_events"], "kept": len(kept), "published": len(merged), "at_drawn_venues": venue_events,
                       "dropped": dropped, "geocoder_lookups": geo.lookups, **img_stats}}
    if not got["only"]:
        snapshot.save_stage(settings.cache_dir, "merge", out)
    return out


def texts(settings: Settings, got: dict | None = None) -> dict:
    """Stage 3: what the AI adds: whom an event is for, its posters read, its description. The finished events are saved
    for the site. got: merge()'s result, else as that stage saved it."""
    if got is None:
        got = snapshot.load_stage(settings.cache_dir, "merge")
        if not got:
            raise SystemExit("texts: no joined events in the cache: run the stage before it")
    stage = stages.Stage(settings, "texts", save=not got["only"])
    return stage.run(lambda: _texts(settings, got, stage))


def _texts(settings: Settings, got: dict, stage) -> dict:
    steps, now = stage.steps, datetime.now(TZ)
    configs = [c for c in load_sources(settings.sources_file) if c.enabled and (not got["only"] or c.id in got["only"])]
    cfg_by_id, geo = {c.id: c for c in configs}, Geocoder(settings.cache_dir)
    merged = [snapshot.restore(d) for d in got["events"]]
    new, daily = set(got["new"]), got["daily"]
    secondhand = {c.id for c in configs if c.options.get("secondhand")}
    always = {c.id for c in configs if c.options.get("ai_description") == "always"} | secondhand
    # Events several sources report, and texts too long for the page: one description by Gemini (cached).
    ai = gemini(settings)
    no_ai = {c.id for c in configs if c.options.get("ai_description") is False}
    # Who each event is for, read from the sources' own texts before the AI rewrites them (cached).
    aud_stats = tag_audiences(merged, ai, now)
    aud_stats.update(find_destinations(merged, ai, now))  # a trip's weather is where it goes, not at the bus
    steps.done("AI: audiences, trips")
    # What a programme or a poster says that the text does not: one more text for the description (cached).
    pic_stats = read_pictures(merged, ai, settings.cache_dir, now, settings.public_base_url,
                              posters_per_run=getattr(settings, "ai_poster_per_build", 40))
    steps.done("AI: posters")
    places = {id(e): (e.location_name, e.address, e.lat, e.lon, e.town) for e in merged}
    desc_stats = improve_descriptions(merged, ai, now, no_ai, new, always, secondhand)
    desc_stats["places_from_descriptions"] = place_from_description(
        [e for e in merged if (e.location_name, e.address) != places[id(e)][:2]], places, cfg_by_id, geo, settings.radius_km)
    steps.done("AI: descriptions")
    for e in merged:  # a category from the text that came after categorize(): the event's page, the AI's
        recategorize_unknown(e)
    for e in merged:  # "zwykle 10:00 i 11:00" in "Kiedy" (seo.USUAL), as for a collapsed exhibition (series.py)
        if (h := daily.get(e.uid)) and not USUAL.match(e.description or ""):
            note = f"Trwa {e.start:%d.%m}–{e.end:%d.%m.%Y}, zwykle {h}."
            e.description = note + ("\n\n" + e.description if e.description else "")
    lookups = got["partial"]["geocoder_lookups"] + geo.lookups
    last = {"t": time.time(), "events": merged, "stats": got["stats"], "uids": got["uids"], "mode": got["mode"],
            "only": got["only"],
            "summary": {**got["partial"], **desc_stats, **aud_stats, **pic_stats, "geocoder_lookups": lookups}}
    if got["target"]:
        last = stages.put_back(settings, last, got["target"])
    if not got["only"]:  # site() writes the site from these, without fetching
        snapshot.save_final(settings.cache_dir, last["events"], last["stats"], last["summary"], last["uids"], last["mode"])
        if not got["target"]:
            quality.save_dropped(settings.cache_dir, got["dropped_items"], now, keep_from=set(got["reused"]))
    return last


def city(settings: Settings, part: str) -> dict:
    """One part of the city's pages (stages.CITY), read on its own, in a folder of its own when TE_CACHE_DIR gives one.
    What it could not get to is counted, so that the next day's build goes on with it. Raises nothing: on an error the
    last data stays, and "error" says so."""
    route_services(settings.sources_file)
    stage = stages.Stage(settings, part)
    stage.partial = part == "rada" and bool(os.environ.get("TE_RADA_ONLY"))
    now = datetime.now(TZ)

    def once() -> dict:
        ai, geo = gemini(settings), Geocoder(settings.cache_dir)
        got = {"utrudnienia": lambda: build_informacje(settings, ai, geo, now), "budzet": lambda: build_miasto(settings, ai, now, "budzet"),
               "syreny": lambda: build_miasto(settings, ai, now, "syreny"), "powstaje": lambda: build_powstaje(settings, ai, geo, now),
               "wybory": lambda: build_wybory(settings, now), "rada": lambda: build_rada(settings, ai, now),
               "ceny": lambda: build_ceny(settings, now), "parkowanie": lambda: build_parkowanie(settings, now)}[part]()
        stage.steps.done(stages.CITY[part])
        return got
    got = stage.run(once, again=3 if part == "ceny" else 1)  # a company leads to its lists, a list to its newest file
    stages.save_turn(settings.cache_dir, part, {**got, "only": got.get("only", 0)} if stage.partial else got, now)
    if got.get("sales") == 0:  # the header leads to a page that cannot be written yet: this run publishes nothing
        raise SystemExit("ceny mieszkań: no sale was ever read")
    return got


def site(settings: Settings, last: dict | None = None) -> dict:
    """The last stage of every run, the only one that writes the site: its pages, files and feeds from the finished events
    (texts(), or as it saved them) and the city's data as they are now, with the owner's promotions. No source is
    fetched and no AI asked. Raises SystemExit when there are no finished events (a cleared cache)."""
    stage = stages.Stage(settings, "site", save=False)
    if last is None:
        last = snapshot.load_final(settings.cache_dir)
        if not last:
            raise SystemExit("site: no finished events in the cache: run a full build")
    configs = [c for c in load_sources(settings.sources_file) if c.enabled]  # also the proxy's list of the sources
    if last.get("only"):
        configs = [c for c in configs if c.id in last["only"]]
    stages.load_wanted(settings)
    key, settings.gemini_api_key = settings.gemini_api_key, None
    try:
        return _site(settings, last, configs, stage)
    finally:
        settings.gemini_api_key = key


def _site(settings: Settings, last: dict, configs: list[SourceConfig], stage) -> dict:
    steps, now, out = stage.steps, datetime.now(TZ), settings.out_dir
    merged, stats, geo = last["events"], last["stats"], Geocoder(settings.cache_dir)
    made = datetime.fromtimestamp(last["t"], TZ)
    log.info("site: %d events finished %s", len(merged), made.isoformat(timespec="minutes"))
    cfg_by_id = {c.id: c for c in configs}
    # The owner's promotion form (promo.py): its corrections go onto the events everywhere, after the AI and the
    # categories had their say, so neither overrides them. Links resolve through the page archive (read-only here).
    def relocate(e: Event) -> float | None:
        cfg = cfg_by_id.get(e.source.source_id) or SourceConfig(e.source.source_id, e.source.source_name, "", "")
        dist = locate(e, cfg, geo, settings.radius_km)
        assign_venues([e])
        return dist

    # Before the owner's corrections, which have the last word.
    log.info("churches: %d finished events moved to their church's own address", churches.move_to_own_address(merged, configs, relocate))
    log.info("churches: %d events placed at the other church they name", churches.place_at_named(merged, configs, relocate))
    try:  # promotions must never break the build
        arch_now = archive.load(out / archive.FILE, settings.cache_dir / archive.FILE)
        promos = promo.load(settings, arch_now, merged, now.date())
        promo.apply_fixes(promos, merged, relocate, settings.radius_km)
    except Exception:  # noqa: BLE001
        log.exception("promocje: pominięte w tej aktualizacji")
        promos = []
    for p in promos:
        for line in p.changes:
            log.info("promocje: wiersz %d (%s): %s", p.row, p.path, line)

    pic_stats = write_outputs(settings, merged, configs, stats, promos)
    for p in promos:  # after the pictures were copied (write_outputs)
        for line in p.warnings:
            log.info("promocje: wiersz %d (%s): %s", p.row, p.path, line)
    steps.done("pictures copied, site written")
    # UIDs given to events by the build that finished them, onto those the live site had (restored to out/ by the workflow)
    state_path = out / "state.json"
    uids = json.loads(state_path.read_text()).get("uids", {}) if state_path.exists() else {}
    state_path.write_text(json.dumps({"uids": {**uids, **(last.get("uids") or {})}}, ensure_ascii=False))
    if (ledger := settings.cache_dir / submissions.FILE).exists():  # the site's copy of the ledger (submissions.py)
        (out / submissions.FILE).write_bytes(ledger.read_bytes())
    wanted = http.write_wanted(out / "proxy-wanted.json") if http.PROXY_BUNDLE else None
    done = stages.status(settings, stage, last)
    summary = {"generated_at": now.isoformat(), "events_built_at": made.isoformat(), **last["summary"], **done, **pic_stats, "sources": stats}
    if wanted is not None:
        summary["proxy_pages"] = {**(done.get("proxy_pages") or {}), "wanted": wanted}
    (out / "status.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    log.info("published %d events (raw %s, dropped %s) in %.0fs", len(merged), summary.get("raw_events"),
             summary.get("dropped"), summary["seconds"])
    return summary


INFO_FILE = "informacje/site.json"
INFO_REPORT = "informacje/raport.md"  # the owner's report: private, the cache and the private repository only


def build_informacje(settings: Settings, ai, geo, now: datetime) -> dict:
    """The road works section's data (informacje/), kept in the cache for the site; never breaks
    the build: on any error the last data stays."""
    from . import informacje
    try:
        data = informacje.build(settings, ai, geo, now)
    except Exception:  # noqa: BLE001
        log.exception("informacje: pominięte w tej aktualizacji")
        return {"error": True}
    if data is None:
        return {}
    f = settings.cache_dir / INFO_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False))
    return data.get("stats", {})


def build_miasto(settings: Settings, ai, now: datetime, topic: str) -> dict:
    """The citizens' budget or the siren tests (informacje/miasto.py): the site is written from what they keep in the cache."""
    from .informacje import load_config, miasto
    cfg = load_config(settings.sources_file)
    if not cfg.get("boards"):
        return {}
    try:
        return miasto.build(settings, ai, now, cfg, topic)
    except Exception:  # noqa: BLE001
        log.exception("%s: ostatnie dane", topic)
        return {"error": True}


def build_wybory(settings: Settings, now: datetime) -> dict:
    """The elections announced in the official journal (wybory.py): the tile in Informacje and the date on /wybory/."""
    from . import wybory
    from .informacje import load_config
    if not load_config(settings.sources_file).get("boards"):
        return {}
    try:
        return wybory.read(settings.cache_dir, now)
    except Exception:  # noqa: BLE001
        log.exception("wybory: ostatnie dane")
        return {"error": True}


def build_rada(settings: Settings, ai, now: datetime) -> dict:
    """/jak-kto-glosowal/ (rada/): the council's sessions, votes and members, each resolution in plain words."""
    from . import rada
    from .informacje import load_config
    if not load_config(settings.sources_file).get("boards"):
        return {}
    try:
        return rada.build(settings, ai, now)
    except Exception:  # noqa: BLE001
        log.exception("rada: ostatnie dane")
        return {"error": True}


def build_ceny(settings: Settings, now: datetime) -> dict:
    """/ceny-mieszkan/ (ceny.py): the register of prices and the developers' price lists. The companies with a permit for flats
    are Co tu powstaje's: its data as they were last saved, beside this part's folder or in the one cache of a local build."""
    from . import ceny
    from .informacje import load_config
    if not load_config(settings.sources_file).get("boards"):
        return {}
    beside = settings.cache_dir.parent / "powstaje"
    try:
        return ceny.build(settings, now, beside if beside.is_dir() else settings.cache_dir)
    except Exception:  # noqa: BLE001
        log.exception("ceny mieszkań: ostatnie dane")
        return {"error": True}


def build_parkowanie(settings: Settings, now: datetime) -> dict:
    """/strefa-parkowania/ (parkowanie.py): the paid parking zone's boundary, prices and meters. No AI."""
    from . import parkowanie
    from .informacje import load_config
    if not load_config(settings.sources_file).get("boards"):
        return {}
    try:
        return parkowanie.build(settings, now)
    except Exception:  # noqa: BLE001
        log.exception("strefa parkowania: ostatnie dane")
        return {"error": True}


def build_powstaje(settings: Settings, ai, geo, now: datetime) -> dict:
    """/co-tu-powstaje/ (powstaje.py): after the road works, on what is left of the same AI allowance."""
    from . import powstaje
    from .informacje import load_config
    cfg = load_config(settings.sources_file)
    if not cfg.get("boards"):  # as Informacje: a configuration without it (the tests') reads nothing from the network
        return {}
    return powstaje.build(settings, ai, geo, now, cfg.get("news", []), (cfg.get("powstaje") or {}).get("osiedla", ""))


DESC_CHARS = 1200  # room for the AI's multi-source descriptions (describe.py), up to 1200
DESC_WHOLE = DESC_CHARS + 300  # a text only this much longer is shown whole: no cut for the sake of two sentences
# Sources the AI reads (an article, a page of events): it keeps a few of a text's sentences, the event's own page has
# them all. Its text is read there ("auto") unless the source says otherwise (full_text: false, or a selector).
FULL_TEXT_AUTO_TYPES = ("html_ai", "rss")


def full_text_specs(configs) -> dict:
    """{source id: full_text spec} for images.enrich_images(): sources.yaml's, or "auto" for the AI-read types."""
    out = {}
    for c in configs:
        spec = c.options.get("full_text")
        if spec is None and c.type in FULL_TEXT_AUTO_TYPES:
            spec = "auto"
        if spec:
            out[c.id] = spec
    return out


# A source that sends only the start of its text marks the cut ("...", "…", "[…]") - the rest is on its page.
_SOURCE_CUT = re.compile(r"(\.\.\.|…|\[(…|\.\.\.)\])\s*$")


def desc_cut(text: str | None, room: int = DESC_CHARS) -> bool:
    """Is the description incomplete (cut by us, by the AI that shortens it or by the source)? Then the page links to the main
    source with "Czytaj dalej". Short texts ending in "..." are taken as style, not a cut."""
    text = (text or "").strip()
    return len(text) > room or (len(text) >= 100 and bool(_SOURCE_CUT.search(text)))


_SENTENCE_END = re.compile(r"[.!?…\"”»)]\s*$")


def mark_excerpt(text: str | None) -> str | None:
    """Text from a source that sends only the start of its page (sources.yaml: excerpt: true; some stop at
    ~300 characters, often mid-word, without saying so). When it stops mid-sentence it ends at
    the last whole word with "…": readers see the cut and desc_cut() offers "Czytaj dalej"."""
    t = (text or "").rstrip()
    if not t or _SENTENCE_END.search(t):
        return text
    m = re.match(r"(?s)(.*\S)\s+\S{1,40}$", t)  # drop the last word: it may be cut ("Ra", "powr", "http")
    return (m.group(1) if m else t).rstrip(" ,;:–-.\n") + "…"


def read_more(e: Event) -> bool:
    """Link "Czytaj dalej" to the main source: the text was cut or shortened (desc_more, set before the AI
    rewrote it), the main source always wants it, or it is cut now (archived events, local previews)."""
    return bool(e.description) and (e.desc_more or desc_cut(e.description, DESC_WHOLE))


_LINK_TAIL = re.compile(r"\[[^\[\]\n]*(\]\([^()\s]*)?$")  # a cut inside "[words](address)"
_MD_LINK = re.compile(r"\[[^\[\]\n]{1,200}\]\(https?://[^\s()]+\)")
LINKS_AFTER_CUT = 2


def _whole_lines(cut: str) -> str:
    """The cut text without what only leads to a part cut off: a heading, "W programie:"."""
    lines = cut.rstrip().split("\n")
    while len(lines) > 1 and (not lines[-1].strip() or lines[-1].startswith("#") or lines[-1].rstrip(" *").endswith(":")):
        lines.pop()
    return "\n".join(lines).rstrip()


def short_desc(text: str | None) -> str | None:
    """Descriptions on the page are previews: a long one ends with a whole paragraph or list item, when one ends in
    the last third of the room there is ("### Makijaże do…", 1.1.2027); else it is cut at a word and "…" marks the cut.
    Never inside a heading or a [words](address); the links of the part cut off (a library's "Regulamin imprez MBP",
    at the end of a long text) stay, under it."""
    text = (text or "").strip()
    if len(text) <= DESC_WHOLE:
        return text or None
    cut = text[:DESC_CHARS + 1]
    whole = _whole_lines(cut[:cut.rfind("\n")]) if "\n" in cut else ""
    if len(whole) >= DESC_CHARS * 2 // 3:
        cut = whole
    else:
        cut = cut[:DESC_CHARS]
        if " " in cut[DESC_CHARS // 2:]:
            cut = cut[: cut.rfind(" ")]
        if m := _LINK_TAIL.search(cut):
            cut = cut[:m.start()]
        cut = whole if whole and cut[cut.rfind("\n") + 1:].startswith("#") else cut.rstrip(" ,.;:–-\n") + "…"
    links = _MD_LINK.findall(text[len(cut):])[:LINKS_AFTER_CUT]
    return cut + ("\n\n" + "\n\n".join(links) if links else "")


def json_end(e: Event) -> str | None:
    """End for the web page. All-day ends follow iCal there: the day *after* the last day
    (the model keeps the last day itself, like ical_out/seo do before converting)."""
    if not e.end:
        return None
    if e.all_day:
        after = e.end.astimezone(TZ).date() + timedelta(days=1)
        return datetime(after.year, after.month, after.day, tzinfo=TZ).isoformat()
    return e.end.isoformat()


def apply_tickets_fallback(events: list[Event], configs: list[SourceConfig]) -> None:
    """No ticket link found: a source's general box office (`tickets_fallback`), e.g. a theatre's page at a ticket shop."""
    fallback = {c.id: c.options["tickets_fallback"] for c in configs if c.options.get("tickets_fallback")}
    for e in events:
        if not e.tickets and not e.cancelled:
            e.tickets = next((fallback[r.source_id] for r in e.all_sources() if r.source_id in fallback), None)


def is_tarnow(e: Event) -> bool:
    """Its town says; the distance only for an event without one. Koszyce Małe (5.3 km) and Zbylitowska Góra (5.9 km)
    lie within TARNOW_CITY_KM of the Rynek but outside the city (14.12.2026)."""
    if e.town:
        return norm_town(e.town) == "tarnow"
    return e.lat is not None and distance_from_tarnow(e.lat, e.lon) <= TARNOW_CITY_KM


DASHES_RE = re.compile("[\u2012\u2013\u2014\u2015\u2212]")  # figure, en, em, bar, minus


def plain(text: str | None) -> str | None:
    """Only "-" on the site (user, 9.12.2026): "Facebook – Maranto VIBE" → "Facebook - Maranto VIBE"."""
    return DASHES_RE.sub("-", text) if text else text


def plain_dashes(events: list[Event], configs: list[SourceConfig]) -> None:
    """Titles, places and source names as the site shows them: with "-" only. Descriptions stay as written."""
    for e in events:
        e.title, e.location_name = plain(e.title), plain(e.location_name)
        for r in e.all_sources():
            r.source_name = plain(r.source_name)
    for c in configs:
        c.name = plain(c.name)


def planner_audience(e: Event) -> dict | None:
    """The line "Dla kogo" (audience.py) and, for the planner (planer.js), the groups' keys and the access level:
    group-only events wait until "Czy któraś z tych grup to ty?" lets them in."""
    shown = audience_display(e.audience)
    if shown is None:
        return None
    return {**shown, "g": [k for k, _ in e.audience.get("g") or []], "a": e.audience.get("a")}


def only_ceremony(e: Event) -> bool:
    """Under "Uroczystości religijne i patriotyczne" and nothing else: off by default on the calendar (kalendarz.html) and
    not in the main feeds, only in its own, since every parish around is a source (25.12.2026). A carol concert is in both."""
    return e.categories == ["uroczystosci"]


def write_outputs(settings: Settings, events: list[Event], configs: list[SourceConfig], stats: dict,
                  promos: list[promo.Promo] = ()) -> dict:
    """Write the site and feeds; returns the picture copying's stats (mirror.py). promos: the owner's
    promotions (promo.py), their corrections already on the events; here their pictures and the banner data."""
    out: Path = settings.out_dir
    plain_dashes(events, configs)
    contest.finish(events)  # contests' timelines: their dates, the last day of entries, a final of their own linked
    assign_sizes(events, configs)  # X-WIELKOSC in every feed, "size" in events.json
    (out / "kategoria").mkdir(parents=True, exist_ok=True)
    (out / "zrodlo").mkdir(parents=True, exist_ok=True)
    # The page archive (archive.py), here already: its pages' pictures are copied with today's.
    arch_files = (out / archive.FILE, settings.cache_dir / archive.FILE)
    arch = archive.load(*arch_files)
    # Every picture from our own copy (mirror.py), not from the organisers' servers: before anything is written.
    # The promotion form's pictures too: our copies (at least 800 px) replace the events' own.
    extra = {u: None for p in promos for u in p.fix.pictures}
    pic_stats = mirror_pictures(events, arch, out, settings.cache_dir, settings.public_base_url, extra=extra)
    try:  # promotions must never break the build
        promo.apply_pictures(list(promos), events, extra)
    except Exception:  # noqa: BLE001
        log.exception("promocje: zdjęcia pominięte w tej aktualizacji")
    # A parish's event still without a picture: its church (churches.py), the owner's choice.
    log.info("churches: %d events show their church", churches.add_defaults(events, settings.public_base_url, churches.names(configs)))

    # Facebook Pages' pictures for their events' sources (fbpages.py), kept three months after their last event;
    # the Pages that are sources themselves too (zrodla.html shows them), with or without events now.
    from .sources.facebook import page_key  # the key the Page's events list offers its picture under
    own = {page_key(u) for c in configs if c.type in ("facebook_pages", "facebook_posts") and not c.options.get("hidden")
           for u in [c.url, *(c.options.get("pages") or [])]} - fbpages.NO_PAGES
    try:
        fbpages.resolve({r.page for e in events for r in e.all_sources() if r.page} | own, settings)
    except Exception:  # noqa: BLE001 - a missing picture must never break the build
        log.exception("fb pages: pictures skipped in this build")

    # Crawlable page per upcoming event, and for a year per past one (archive.py), sitemap.xml, robots.txt, 404.html.
    # A source that failed or listed nothing today proves nothing about its events having been removed.
    fetched = {sid for sid, s in stats.items() if s.get("ok") and s.get("events")}
    # Events dropped for their place (too far…): their archived pages say so, not "may have been cancelled".
    pages = write_seo(out, settings.public_base_url, events, datetime.now(TZ), arch, fetched,
                      far=quality.far_drops(settings.cache_dir))
    archive.save(arch, *arch_files)

    feeds: list[dict] = []

    def feed(path: str, name: str, desc: str, evs: list[Event], group: str, **meta) -> None:
        """meta (for the subscribe wizard and zrodla.html): region, cat, or src/site/sgroup/label for a source."""
        (out / path).write_bytes(build_calendar(name, desc, evs, pages, settings.public_base_url))
        feeds.append({"path": path, "name": name, "count": len(evs), "group": group, **meta})

    radius = int(settings.radius_km)
    regions = {"all": f"Tarnów i okolice ({radius} km)", "tarnow": "Tarnów – miasto", "okolice": f"Okolice Tarnowa ({radius} km)"}

    def in_region(e: Event, region: str) -> bool:
        return region == "all" or is_tarnow(e) == (region == "tarnow")

    # Multi-week exhibitions would sit as all-day banners on every day of the main feeds;
    # they get their own feed (and stay in the category feeds).
    # Trips are opt-in on the calendar too (kalendarz.html: off by default): only in their own feeds.
    # Courses and contests too (kalendarz.html: off by default); a contest's weeks of entries are no long event.
    short = [e for e in events if not is_long(e) and e.in_main and TRIPS not in e.categories
             and COURSES not in e.categories and not is_contest(e) and not only_ceremony(e)]
    long_ = [e for e in events if is_long(e) and not is_contest(e)]
    feed("wszystkie.ics", "Tarnów i okolice – wszystko", f"Wszystkie wydarzenia: Tarnów + {radius} km", short, "main",
         region="all")
    feed("tarnow.ics", "Tarnów – miasto", "Wydarzenia w granicach Tarnowa", [e for e in short if is_tarnow(e)], "main",
         region="tarnow")
    feed("okolice.ics", f"Okolice Tarnowa ({radius} km)", "Wydarzenia poza Tarnowem",
         [e for e in short if not is_tarnow(e)], "main", region="okolice")
    feed("dlugie.ics", "Tarnów i okolice – wystawy i wydarzenia wielodniowe", "Trwające dłużej niż tydzień",
         long_, "main", region="all", cat="dlugie")
    for slug, label in CATEGORIES.items():
        feed(f"kategoria/{slug}.ics", f"Tarnów: {label}", label, [e for e in events if slug in e.categories], "category",
             region="all", cat=slug)
    # The same per region: region/tarnow/koncerty.ics, region/okolice/dlugie.ics …
    for region in ("tarnow", "okolice"):
        (out / "region" / region).mkdir(parents=True, exist_ok=True)
        rname = regions[region]
        feed(f"region/{region}/dlugie.ics", f"{rname} – wystawy i wydarzenia wielodniowe", "Trwające dłużej niż tydzień",
             [e for e in long_ if in_region(e, region)], "region", region=region, cat="dlugie")
        for slug, label in CATEGORIES.items():
            feed(f"region/{region}/{slug}.ics", f"{rname}: {label}", label,
                 [e for e in events if slug in e.categories and in_region(e, region)], "region", region=region, cat=slug)
    for cfg in configs:
        if cfg.options.get("hidden"):  # the owner's private form: no feed of its own
            continue
        evs = [e for e in events if any(r.source_id == cfg.id for r in e.all_sources())]
        feed(f"zrodlo/{cfg.id}.ics", f"Tarnów: {cfg.name}", f"Źródło: {cfg.url}", evs, "source",
             src=cfg.id, label=cfg.name, site=cfg.url, sgroup=cfg.group)

    def ev_json(e: Event) -> dict:
        d = asdict(e)
        d["start"] = e.start.isoformat()
        d["end"] = e.end.isoformat() if e.end else None
        d["sources"] = [asdict(r) for r in e.all_sources()]
        d.pop("source")
        d.pop("source_texts")  # input for describe.py, not data to publish
        d.pop("listing_image")  # already the poster when it is used
        d.pop("place_pictures")  # which pictures are the place's: for choosing the poster (mirror.py)
        d.pop("priority")  # how sources rank is not published
        return d

    (out / "events.json").write_text(json.dumps([ev_json(e) for e in events], ensure_ascii=False, indent=1))
    (out / "feeds.json").write_text(json.dumps(feeds, ensure_ascii=False, indent=1))
    try:  # the days before the calendar's own, a file a month; never a reason to stop the build
        past = dawne.write(out, arch, {e.uid for e in events}, datetime.now(TZ) - timedelta(days=settings.days_back),
                           lambda e, paths: calendar_row(e, paths, settings.public_base_url))
    except Exception:  # noqa: BLE001
        log.exception("dawne: older days left out of the calendar in this build")
        past = None
    cal = json.dumps(calendar_json(events, feeds, pages, promos, settings.public_base_url, past), ensure_ascii=False,
                     separators=(",", ":"))
    (out / "calendar.json").write_text(cal)
    # The page loads data as a script (works from file:// too, no fetch/CORS concerns).
    data_js = "window.CAL = " + cal.replace("</", "<\\/") + ";\n"
    (out / "data.js").write_text(data_js)
    # Sources page: what we fetch (with its state), then sources considered and not used, from the research
    # catalogue (docs/sources-catalogue.json, see scripts/render_catalogue.py).
    try:
        catalogue = json.loads((settings.root / "docs" / "sources-catalogue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        catalogue = []
    totals = {"all": len(events), "tarnow": sum(1 for e in events if e.in_main and is_tarnow(e)),
              "okolice": sum(1 for e in events if e.in_main and not is_tarnow(e)), "kino": sum(1 for e in events if not e.in_main)}
    # form_button: false hides the button (and the list of pages it accepts) while the sheet is still read.
    fb_form = next((c.options.get("form_url") for c in configs if c.type == "facebook" and c.options.get("form_url")
                    and c.options.get("form_button", True)), None)
    (out / "zrodla.html").write_text(render_index(settings, events, configs, stats, SOURCE_GROUPS, totals=totals,
                                                  catalogue=catalogue, fb_form=fb_form), encoding="utf-8")
    (out / "katalog-zrodel.html").unlink(missing_ok=True)  # merged into zrodla.html
    # Each source's events on a plain page, opened by its counter there. An event that is over has its archived page.
    for old in (out / "zrodlo").glob("*/"):
        shutil.rmtree(old)
    event_paths = {e.uid: arch[e.uid]["path"] for e in events if e.uid in arch} | pages
    for sid, html in source_pages(settings, events, configs, stats, event_paths).items():
        (out / "zrodlo" / sid).mkdir()
        (out / "zrodlo" / sid / "index.html").write_text(html, encoding="utf-8")
    web = Path(__file__).parent / "web"
    # Site icon (ticket with Leliwa, same as the logo; design/logo/make.py); PNG/ICO are pre-rendered from the SVG.
    # herb-1330.svg: the footer crest („13 Leliwa 30 / TARNÓW”), shown as a CSS mask in the text colour.
    for name in ("favicon.svg", "favicon.ico", "apple-touch-icon.png", "og-image.png", "herb-1330.svg"):
        (out / name).write_bytes((web / name).read_bytes())
    copy_source_icons(web / "ikony", out / "ikony", configs, events)
    fbpages.publish(settings, out)
    # Drawings of the venues (venues.py, design/ikony-miejsc) and the map apps' icons on the event pages.
    # The share images and the tiles of Informacje's standing pages (design/og-informacje, style B).
    for name in ("miejsca", "mapy", churches.FOLDER, "udostepnij", "kafle"):
        shutil.rmtree(out / name, ignore_errors=True)
        shutil.copytree(web / name, out / name)
    # The name in the header on special days: its script also gets the days of announced elections.
    try:
        from . import wybory
        votes = [e["d"] for e in wybory.announced(stages.city_dir(settings, "wybory"))]
    except Exception:  # noqa: BLE001
        log.exception("nazwa: bez dni wyborów")
        votes = []
    nazwa.write(out, votes, events, datetime.now(TZ).date())
    # The web calendar is a static page that reads calendar.json.
    page = (web / "kalendarz.html").read_text(encoding="utf-8")
    page = nawigacja.filled(page).replace("<!--STATIC-LIST-->", home_list(events, pages, datetime.now(TZ)))
    # The page asks for this build's data.js: Cloudflare lets browsers keep .js for 4 hours but the page only
    # 10 minutes, so a fixed name gave a new page with yesterday's data (no "Miejsce" box, fields missing).
    page = page.replace('<script src="data.js"></script>',
                        f'<script src="data.js?v={hashlib.sha1(data_js.encode()).hexdigest()[:10]}"></script>', 1)
    # "Co robić?" (planer.py): its files and icons on the calendar.
    try:  # the planner must never break the build
        page = planer.calendar_page(page, planer.write_assets(out))
    except Exception:  # noqa: BLE001
        log.exception("planer: pominięty w tej aktualizacji")
    if fb_form:  # the button takes the place of ‹ Dziś › (keyboard ←/t/→ still works)
        a, b = page.index("<!--NAV-->"), page.index("<!--/NAV-->") + len("<!--/NAV-->")
        page = page[:a] + FB_ADD_BUTTON.replace("{href}", escape(fb_form, quote=True)) + page[b:]
    # Informacje (informacje/site.py): the chip's colours, its icons and the loader; its files and pages after.
    info, info_assets = None, None
    try:
        info = json.loads((stages.city_dir(settings, "utrudnienia") / INFO_FILE).read_text())
        from .informacje import load_config, miasto, schronienie
        from .informacje import site as info_site
        info["miasto"] = {t: miasto.known(stages.city_dir(settings, t), datetime.now(TZ), load_config(settings.sources_file), t) for t in ("syreny", "budzet")}
        info["miasto"]["schronienie"] = schronienie.known(stages.city_dir(settings, "syreny"))
        try:  # the tile of /co-tu-powstaje/ says how many places it has
            from . import powstaje
            info["budowy"] = sum(not r.get("hide") for r in powstaje.load(stages.city_dir(settings, "powstaje"), datetime.now(TZ))["items"])
        except Exception:  # noqa: BLE001
            log.exception("co tu powstaje: kafel bez liczby")
        from . import wybory
        info["wybory"] = wybory.announced(stages.city_dir(settings, "wybory"))
        try:  # the tile of /jak-kto-glosowal/: the next session, or the last one
            from .rada import site as rada_site
            info["rada"] = rada_site.tile(stages.city_dir(settings, "rada"), datetime.now(TZ).date().isoformat())
        except Exception:  # noqa: BLE001
            log.exception("rada: bez kafla")
        # The owner's report: in the build's cache only (private), never on the site.
        info_site.write_report(settings.cache_dir / INFO_REPORT, info)
        if info.get("show", True):
            info_assets = info_site.write_assets(out, info)
            page = info_site.calendar_page(page, info_assets, info)
        else:  # not shown yet: read and filled, nothing published
            page = page.replace("<!--INFO-LOADER-->", "", 1)
    except (OSError, ValueError):
        page = page.replace("<!--INFO-LOADER-->", "", 1)
    except Exception:  # noqa: BLE001
        log.exception("informacje: strona bez działu w tej aktualizacji")
        info = None
        page = page.replace("<!--INFO-LOADER-->", "", 1)
    calendar = apply_ads(page, out, settings.adsense_client, settings.adsense_slot)
    (out / "index.html").write_text(calendar, encoding="utf-8")
    # The /co-robic/ pages are this calendar with the planner over it (in the sitemap); 404.html hands on the rest.
    try:
        planer.add_to_sitemap(out, planer.write_pages(out, settings.public_base_url, events, pages, datetime.now(TZ), calendar))
        planer.patch_404(out)
    except Exception:  # noqa: BLE001
        log.exception("planer: strony /co-robic/ pominięte w tej aktualizacji")
    if info and info_assets:  # the pages its tiles open and the sitemap
        try:
            from .informacje import site as info_site
            planer.add_to_sitemap(out, info_site.write_pages(out, settings.public_base_url, info, info_assets, calendar))
        except Exception:  # noqa: BLE001
            log.exception("informacje: strony /informacje/ pominięte w tej aktualizacji")
    try:
        from . import powstaje
        planer.add_to_sitemap(out, powstaje.write_pages(out, settings.public_base_url, powstaje.load(stages.city_dir(settings, "powstaje"), datetime.now(TZ)), stages.city_dir(settings, "powstaje") / "powstaje" / "ikony"))
    except Exception:  # noqa: BLE001
        log.exception("co tu powstaje: strona pominięta w tej aktualizacji")
    try:
        from . import wybory
        planer.add_to_sitemap(out, wybory.write_pages(out, settings.public_base_url, wybory.announced(stages.city_dir(settings, "wybory"))))
    except Exception:  # noqa: BLE001
        log.exception("wybory: strona pominięta w tej aktualizacji")
    try:
        from .rada import site as rada_site
        planer.add_to_sitemap(out, rada_site.write_pages(out, settings.public_base_url, stages.city_dir(settings, "rada")))
    except Exception:  # noqa: BLE001
        log.exception("rada: strona pominięta w tej aktualizacji")
    try:
        from . import ceny, powstaje
        sites = powstaje.load(stages.city_dir(settings, "powstaje"), datetime.now(TZ))["items"]
        planer.add_to_sitemap(out, ceny.write_pages(out, settings.public_base_url, ceny.load(stages.city_dir(settings, "ceny")), datetime.now(TZ).date(), sites))
    except Exception:  # noqa: BLE001
        log.exception("ceny mieszkań: strona pominięta w tej aktualizacji")
    try:
        from . import parkowanie
        planer.add_to_sitemap(out, parkowanie.write_pages(out, settings.public_base_url, parkowanie.load(stages.city_dir(settings, "parkowanie")), datetime.now(TZ).date()))
    except Exception:  # noqa: BLE001
        log.exception("strefa parkowania: strona pominięta w tej aktualizacji")
    try:  # the matters the councillors asked about, each with what is near it
        from . import powstaje
        from .rada import strony_spraw
        sites = powstaje.load(stages.city_dir(settings, "powstaje"), datetime.now(TZ))["items"]
        around = strony_spraw.surroundings(events, pages, sites, info["items"] if info and info_assets else [], datetime.now(TZ))
        planer.add_to_sitemap(out, strony_spraw.write_pages(out, settings.public_base_url, stages.city_dir(settings, "rada"), around, datetime.now(TZ)))
    except Exception:  # noqa: BLE001
        log.exception("sprawy: strony pominięte w tej aktualizacji")
    try:
        planer.add_to_sitemap(out, zasady.write_page(out, settings.public_base_url))
        zasady.mark_pages(out, settings.public_base_url)  # last: every page is written by now
    except Exception:  # noqa: BLE001
        log.exception("zasady korzystania: pominięte w tej aktualizacji")
    return pic_stats


def copy_source_icons(src: Path, dst: Path, configs, events) -> None:
    """The sources' icons (kept in the repo by scripts/fetch_icons.sh) next to the pages. A host shown on the
    site with no icon yet gets Google's in the browser; it is logged so the script can be run for it."""
    from urllib.parse import urlsplit

    shutil.rmtree(dst, ignore_errors=True)
    if src.is_dir():
        shutil.copytree(src, dst)
    shown = {urlsplit(c.url).hostname for c in configs} | {urlsplit(r.url).hostname for e in events for r in e.all_sources()}
    from .http import SHORTENERS
    missing = sorted(h for h in {(h or "").lower().removeprefix("www.") for h in shown} - {""} - SHORTENERS
                     if not (src / f"{h}.png").exists())
    if missing:
        log.info("source icons: %d hosts have none (scripts/fetch_icons.sh): %s", len(missing), " ".join(missing))


# Facebook logo: Simple Icons (CC0), drawn in the text colour.
FB_ADD_BUTTON = (
    '<a class="fbadd sl" href="{href}" target="_blank" rel="noopener" title="Dodaj wydarzenie z Facebooka">'
    '<span class="ms" aria-hidden="true">add</span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9.101 23.691v-7.98H6.627v-3.667h2.474v-1.58c0-4.085 '
    '1.848-5.978 5.858-5.978.401 0 .955.042 1.468.103a8.68 8.68 0 0 1 1.141.195v3.325a8.623 8.623 0 0 0-.653-.036 '
    '26.805 26.805 0 0 0-.733-.009c-.707 0-1.259.096-1.675.309a1.686 1.686 0 0 0-.679.622c-.258.42-.374.995-.374 '
    '1.752v1.297h3.919l-.386 2.103-.287 1.564h-3.246v8.245C19.396 23.238 24 18.179 24 12.044c0-6.627-5.373-12-12-12s-12 '
    '5.373-12 12c0 5.628 3.874 10.35 9.101 11.647Z"/></svg>'
    'Wydarzenie z FB</a>'
)

REGION_NAMES = {"all": "Tarnów i okolice", "tarnow": "Tarnów – miasto", "okolice": "Okolice Tarnowa"}
# sources.yaml `group` → heading in the subscribe wizard and on zrodla.html, in this order.
SOURCE_GROUPS = {"miasto": "Miasto Tarnów", "kultura": "Kultura w Tarnowie", "kino": "Kina", "bilety": "Serwisy biletowe",
                 "sport": "Sport", "edukacja": "Uczelnie i szkoły", "kursy": "Kursy i szkolenia", "religia": "Kościół", "lokale": "Lokale i galerie",
                 "media": "Media", "region": "Gminy i miasta w okolicy", "facebook": "Facebook"}


def calendar_row(e: Event, pages: dict[str, str], base: str = "") -> dict:
    """One event as the web calendar reads it: today's in data.js, the past ones in their months' files (dawne.py)."""
    def src_url(url: str) -> str:
        # Our own events name our front page as their source (sources/private_sheet.py): link their own page.
        return f"{base}/{pages[e.uid]}" if base and url == f"{base}/" and e.uid in pages else url

    venue = BY_KEY.get(e.venue or "")
    pn, pa, pk = place(e, venue)  # the "Miejsce" box (places.py)
    pb = price_parts(e.price, e.tickets, can_buy=not e.cancelled)  # the "Bilety" box (prices.py)
    return {
        "id": e.uid,
        "t": ("[ODWOŁANE] " if e.cancelled else "") + e.title,
        "s": e.start.isoformat(),
        "e": json_end(e),
        "ad": e.all_day,
        "loc": e.location_line(),
        "pn": pn, "pa": pa, "pk": pk,
        "mu": holiday_note(e, venue),  # an exhibition at a museum, culture centre, library…: "may be closed" on holidays
        "pb": pb.compact() if pb else None,
        "geo": [round(e.lat, 5), round(e.lon, 5)] if e.lat is not None else None,
        "c": e.categories,
        "d": short_desc(e.description),
        "dm": read_more(e),  # the page offers "Czytaj dalej" to the main source
        "p": shown_price(e),
        "fq": plainly_free(e) or None,  # free, and not worth saying: no "Bilety" box (prices.py)
        "img": e.image,
        "im": e.images or None,
        "tk": e.tickets,
        "u": pages.get(e.uid),
        # [name, link] or, for a Facebook Page with a picture, [its bare name, link, key of ikony/fb/<key>.jpg]
        "src": [[fbpages.label(r.source_name), src_url(r.url), *([k] if (k := fbpages.shown(r)) else [])]
                for r in e.all_sources()],
        "main": e.in_main,
        "long": is_long(e),
        "x": e.cancelled,
        # Where filter on the web page: Tarnów itself vs. the surroundings, and distance from the Rynek.
        "tw": is_tarnow(e),
        "km": round(distance_from_tarnow(e.lat, e.lon)) if e.lat is not None else None,
        "town": e.town,
        "v": e.venue,  # a drawn venue's key (venues.py): its building on the card and the map
        "au": planner_audience(e),  # the line "Dla kogo" (audience.py), or None
        "kn": e.contest,  # a contest's prize box and timeline (contest.py), or None
        "td": e.destinations,  # where a trip goes (trips.py): the weather line's "Cel" rows, or None
        "z": round(e.size or 0, 1),  # how big it is (size.py): the planner's "Duże czy kameralnie?"
    }


def calendar_json(events: list[Event], feeds: list[dict], pages: dict[str, str] | None = None,
                  promos: list[promo.Promo] = (), base: str = "", past: dict | None = None) -> dict:
    """Compact payload for the web calendar (index.html). pages: uid -> the event's own page (seo.py).
    promos: the owner's promotions (promo.py); the live ones become "promo", the banner's data.
    past: what the days before these events are read from (dawne.write)."""
    pages = pages or {}
    rows = [calendar_row(e, pages, base) for e in events]
    return {
        "generated": datetime.now(TZ).isoformat(),
        "categories": CATEGORIES,
        # Every feed for the subscribe wizard; a source with nothing upcoming has nothing to subscribe to.
        "feeds": [{k: v for k, v in f.items() if k != "name" or f["group"] != "source"}
                  for f in feeds if f["count"] or f["group"] != "source"],
        "regions": REGION_NAMES,
        "groups": SOURCE_GROUPS,
        "howto": howto_html(),
        "apps": [{**a, "icon": app_icon(a["icon"])} for a in APPS],
        "venues": {v.key: {"n": v.name, "s": v.short, "a": v.address, "w": watermark(v.key)} for v in DRAWN_VENUES},
        "events": rows,
        "past": past,
        "promo": [{"id": p.uid, "from": p.start.isoformat(), "to": p.end.isoformat(), "o": p.order,
                   "t": p.title, "d": p.banner} for p in promo.live(list(promos), datetime.now(TZ).date())],
    }
