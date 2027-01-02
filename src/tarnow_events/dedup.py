"""Merge the same real-world event reported by several sources into one, keeping every link.

Two events are the same when they are on the same local day, their titles are near-identical
(fuzzy), their start times are within an hour (if both have one) and they are not in clearly
different places. Clusters are formed with union-find so A~B and B~C merge all three.

Multi-day and all-day events get a second pass: sources often disagree on the first day
("Festiwal Czekolady" 27-29.11 on it.tarnow, "CzekoFest" "this weekend" on the city's news),
so overlapping ranges in the same place from different sources merge when their titles share a
distinctive word and are reasonably similar.

A secondhand source (option secondhand) retells other people's announcements: next to any
other source it is never the main one, its title, text and gallery are not used, and its place, price, picture,
time and date only fill what the others leave out. Its text still goes to the AI (Event.source_texts).
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import defaultdict
from collections.abc import Set
from dataclasses import replace
from datetime import datetime, time, timedelta

from rapidfuzz import fuzz
from unidecode import unidecode

from .categorize import CONTESTS, exclusive, is_contest
from .geo import KNOWN_TOWNS, clean_address, haversine_km, norm_town
from .models import TZ, Event, SourceRef
from .pictures import MAX_IMAGES, same_picture
from .venues import addresses, norm as norm_place

log = logging.getLogger(__name__)

TITLE_THRESHOLD = 85
TIME_TOLERANCE_MIN = 60
SCREENING_TOLERANCE_MIN = 5
PLACE_TOLERANCE_KM = 2.0
VILLAGE_KM = 4.0  # two geocodes of one village's place: its houses are strewn along kilometres of road

# Words that carry no identity: "Koncert: X" and "X" are the same event.
NOISE = re.compile(
    r"\b(koncert|spektakl|wystawa|seans|film|premiera|bilety|wydarzenie|zaproszenie|zapraszamy|"
    r"na|w|we|i|oraz|z|ze|do|dla|o|the|tarnow|tarnowie|\d{4})\b"
)


def norm_title(title: str) -> str:
    t = unidecode(title).lower()
    t = re.sub(r"[^\w\s]", " ", t)
    t = NOISE.sub(" ", t)
    return " ".join(t.split())


def norm_url(url: str) -> str:
    u = re.sub(r"^https?://(www\.|m\.)?", "", url.strip().lower())
    u = re.sub(r"[?#].*$", "", u)
    return u.rstrip("/")


OCCURRENCE_DATE = re.compile(r"/\d{4}-\d{2}-\d{2}(?=/|$)")


def link_key(url: str) -> str:
    """One key per page people open: a Facebook event's /events/<place>/<name>/<id>/ (it.tarnow's links) and
    /events/<id>/ are the same event."""
    m = FB_EVENT.search(url)
    return f"facebook.com/events/{m.group(1)}" if m else norm_url(url)


_LANGUAGE = re.compile(r"\bjezyk\w* (?!obc)([a-z]{5})")


def other_language(a: str, b: str) -> bool:
    """Titles naming different languages: "Kurs maturalny z języka angielskiego" and "… polskiego" are two courses."""
    la, lb = (set(_LANGUAGE.findall(unidecode(t).lower())) for t in (a, b))
    return bool(la and lb and not la & lb)


def titles_match(a: str, b: str, inflected: bool = True) -> bool:
    if other_language(a, b):
        return False
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return fuzz.ratio(unidecode(a).lower(), unidecode(b).lower()) >= 95
    shared = set(na.split()) & set(nb.split())
    if shared and all(w.isdigit() or w[:6] in SEASONAL_STEMS for w in shared):
        # Only the holiday in common: Alfa Club's "SYLWESTER 40+", Blue Velvet's "Sylwester klubowy" and the town's
        # "Sylwester na tarnowskim Rynku" are three parties, whatever token_set_ratio says (14.12.2026).
        return fuzz.ratio(na, nb) >= 90
    if min(len(na.split()), len(nb.split())) == 1:
        # token_set_ratio says a one-word title matches anything containing that word.
        return fuzz.ratio(na, nb) >= 90 or (na in nb.split() and len(na) >= 6) or (nb in na.split() and len(nb) >= 6)
    if not inflected:
        # One source's two entries told apart by a short word each has and the other not: a driving school's
        # "Kurs kategoria D" and "Kurs kategoria C i C+E" (one hour, one place), "Kurs tańca I stopień" and
        # "II stopień", "grupa 1" and "grupa 2". Copies of one entry differ by whole words, if at all.
        ta, tb = set(na.split()), set(nb.split())
        if any(len(w) <= 3 for w in ta - tb) and any(len(w) <= 3 for w in tb - ta):
            return False
    if fuzz.token_set_ratio(na, nb) >= TITLE_THRESHOLD:
        return True
    if not inflected:
        return False
    # Polish inflection defeats fuzzy matching: "Dyskusyjny Klub Sportowy" and "Spotkanie Dyskusyjnego
    # Klubu Sportowego" are one event. Same distinctive stems (at least two) on one side → same title.
    sa, sb = _stems(a), _stems(b)
    if not {w for w in (sa & sb) - SEASONAL_STEMS if not _town_stem(w)}:
        # Only the holiday and the town in common: "XXXV Gorlicki Bieg Sylwestrowy", given for its day alone, took in a
        # club's "SYLWESTER 2026/2027 – GORLICE" (28.12.2026).
        return False
    return min(len(sa), len(sb)) >= 2 and (sa <= sb or sb <= sa)


FB_EVENT = re.compile(r"facebook\.com/events/(?:[^/\s\"']+/)*?(\d{6,})")


def fb_events(e: Event) -> set[str]:
    """Facebook event ids among the event's links: one id is one real-world event."""
    return {i for r in e.all_sources() for i in FB_EVENT.findall(r.url)}


BRANCH = re.compile(r"(?i)\bfili[ai]\s+(?:nr\.?\s*)?(\d+)")


def branches(e: Event) -> set[str]:
    """Library branch numbers the event's place names ("Filia nr 12 „Klikowska”")."""
    return set(BRANCH.findall(" ".join(x for x in (e.location_name, e.address) if x)))


def ident_day(e: Event):
    """The day an event is known by: its first, but a contest's last day of entries. A contest's first day is the
    day it was announced, or the day a page about it was read when the text does not say (ai.PROMPT): it moves, its
    deadline does not, and the event's UID and page must not move with it (21.12.2026)."""
    if is_contest(e) and e.end and not (e.contest or {}).get("nd"):  # nd: no deadline named, the end is a guess
        return e.end.astimezone(TZ).date()
    return e.day


_CONTEST_WORD = re.compile(r"konkurs|przeglad|wygraj|do wygrania|rozda|giveaway|turniej|olimpiad")


def prize_and_show(a: Event, b: Event) -> bool:
    """A contest and the event it gives tickets to: two entries, however alike. "Konkurs: podwójne zaproszenie na spektakl
    „Prawda”" (its last day 30.12) went into the theatre's "Prawda" of that evening and was on the site no more
    (30.12.2026). A contest another source filed under another kind names itself in its title, and still merges."""
    if is_contest(a) == is_contest(b):
        return is_contest(a) and two_contests(a, b)
    return not _CONTEST_WORD.search(unidecode((b if is_contest(a) else a).title).lower())


# What a giveaway's title says of any prize: tickets to two shows are two contests
_PRIZE_WORDS = ("konkur", "podwoj", "pojedy", "wejsci", "zapros", "bilet", "karnet", "vouche", "nagrod", "wygra", "darmow", "rozda", "rozdaj")


def two_contests(a: Event, b: Event) -> bool:
    """Two contests with nothing but the kind of the prize in common. "Konkurs: podwójne zaproszenie na spektakl „Prawda”" took in
    "Konkurs: podwójna wejściówka na koncert Małe TGD", its deadline too (30.12.2026). A title that names no show is
    held against the other's name by its text."""
    na, nb = ({s for s in _stems(e.title) if not s.startswith(_PRIZE_WORDS) and not _town_stem(s)} for e in (a, b))
    if na and nb:
        return not na & nb and not _short_words(a.title) & _short_words(b.title)
    if not na and not nb:
        return False
    text = unidecode((b if na else a).description or "").lower()
    return not any(s in text for s in na or nb)


def _own_article(url: str) -> str | None:
    """The key of an article's own address ("aktualnosci/kolejny-raz-gramy-razem-z-…", "artykul,1,476"); None for a
    listing's ("/wydarzenia", "/kalendarz") or a front page, which every event read from it shares."""
    u = norm_url(url)
    slug = u.rsplit("/", 1)[-1] if "/" in u else ""
    return u if len(slug) >= 20 or re.search(r"\d", slug) else None


def links_its_article(a: Event, b: Event) -> bool:
    """One source's entry links the article the other was read from: it.tarnow's "Bazarek na Burku" gives the Town Hall's
    "Pierwszy bazarek w 2027 roku" as the event's page, and the Town Hall's news, read by itself, stood beside it (3.01,
    both at 9:00; 1.1.2027). An article may tell of several events, so the hour must agree and the titles share a name."""
    if a.source.source_id == b.source.source_id or not (a.in_main and b.in_main):
        return False
    if a.venue and b.venue and a.venue != b.venue:
        return False
    if not a.all_day and not b.all_day and abs((a.start - b.start).total_seconds()) > TIME_TOLERANCE_MIN * 60:
        return False
    linked = any((page := _own_article(x.source.url)) and page in {norm_url(r.url) for r in y.all_sources()}
                 for x, y in ((a, b), (b, a)))
    return linked and bool(_name_words(a.title) & _name_words(b.title))


def same_article_twice(a: Event, b: Event) -> bool:
    """One source's article read twice into two entries: the same article (not a site's front page), the same venue,
    the same day and time, and a word of the title in common. A mall's article on the charity's final gave "35. Finał
    WOŚP w Gemini Park Tarnów" and "35. Finał Wielkiej Orkiestry Świątecznej Pomocy", both all day on 31.01 at the
    mall (21.12.2026)."""
    article = _own_article(a.source.url)
    if not article or article != norm_url(b.source.url):
        return False
    if a.all_day != b.all_day or (not a.all_day and a.start != b.start):
        return False
    if (_stems(a.title) & _stems(b.title)) - SEASONAL_STEMS - SLOT_GENERIC:
        if a.venue and a.venue == b.venue:
            return True
    # No drawn venue, but one written place, at one minute: one parish's Sunday notices read twice gave "Msza św. w
    # intencji małżeństw jubilatów" (ul. Zbylitowska 5) and "Msza św. z okazji 25-lecia, 50-lecia i 60-lecia ślubu"
    # (no address, the town's centre), both "Kościół NMP Królowej Polski w Tarnowie-Mościcach" at 10:00 on 27.12
    # (23.12.2026). A church holds no two masses at once: a word in common ("msza") or each description naming the
    # other's title is enough.
    if a.all_day or (a.venue and b.venue and a.venue != b.venue) or not same_venue_text(a, b):
        return False
    return bool((_stems(a.title) & _stems(b.title)) - SEASONAL_STEMS - SLOT_GENERIC
                or _short_words(a.title) & _short_words(b.title)
                or len(_named_in_description(a, b) | _named_in_description(b, a)) >= 2)


def same_event(a: Event, b: Event) -> bool:
    if ident_day(a) != ident_day(b) or prize_and_show(a, b):
        return False
    # Two library branches are two places: the knitting club at Filia nr 12 (15:00) is not the literary club's
    # Hillar evening at Filia nr 13 (16:00), whatever the loose titles ("Spotkanie Klubu") say. 10.12.2026.
    ba, bb = branches(a), branches(b)
    if ba and bb and not ba & bb:
        return False
    # it.tarnow links the organiser's Facebook event and the Facebook source reads it: whatever the
    # two titles say ("Oczami i sercem - wernisaż…" / "Wernisaż: Oczami i sercem. Dwa spojrzenia…").
    if fb_events(a) & fb_events(b) or links_its_article(a, b):
        return True
    if same_slot(a, b) or same_venue_day(a, b) or same_fair(a, b) or same_town_party(a, b) or same_stream(a, b) or same_stadium_day(a, b):
        return True
    # One source lists an event twice only as copies (mok-brzesko's event page and its news post): the same
    # title at the same time. Otherwise two of its entries are two events: biblioteka's "Spotkanie Klubu"
    # (Filia nr 12, 15:00) and "Spotkanie Klubu „13”" (Filia nr 13, 16:00), or "Szkolenie RODO dla
    # bibliotekarzy" and "Szkolenie dla bibliotek powiatu", whose stems are a subset of one another.
    same_source = bool({r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()})
    if same_source and same_article_twice(a, b):
        return True
    if same_holiday_here(a, b):
        return True
    # Same URL alone proves nothing: AI-extracted events all point at their listing page.
    if not titles_match(a.title, b.title, inflected=not same_source):
        return False
    if not a.in_main and not b.in_main:
        # Cinema screenings: one per showtime, so a film's 10:00 and 10:45 shows stay apart. Only the
        # same screening reported by two sources (Filmweb and Bilety24) merges.
        if same_source:
            return False
        if abs((a.start - b.start).total_seconds()) > SCREENING_TOLERANCE_MIN * 60:
            return False
    elif not a.all_day and not b.all_day:
        limit = SLOT_TOLERANCE_MIN if same_source else TIME_TOLERANCE_MIN
        if abs((a.start - b.start).total_seconds()) > limit * 60:
            return False
    if a.in_main != b.in_main and not proven_same_venue(a, b):
        # A screening and a show of the same name at the same hour: Multikino's cartoon "Ebenezer Scrooge.
        # Opowieść wigilijna" and Teatr Solskiego's play, which a ticket shop pinned to the town centre.
        return False
    if same_source and not a.all_day and not b.all_day and a.start == b.start and (_placeless(a) or _placeless(b)):
        # One organiser's entry naming no place got its office's town, the other its venue's village: Gmina Dębica's
        # "Nadzwyczajna Sesja Rady Gminy Dębica" (21.12, 13:00, Pustków-Osiedle) and the live stream's post "XLVI
        # Sesja Rady Gminy Dębica" (13:00, no place, Dębica's centre, 10 km off). One source, one minute, one title.
        return True
    return same_place(a, b)


def _placeless(e: Event) -> bool:
    """No place written and no pin of its own: the town's centre or nothing."""
    return not (e.location_name or e.address) and (None in (e.lat, e.lon) or _at_town_centre(e.lat, e.lon))


SCREENING_VENUE_KM = 0.5


def proven_same_venue(a: Event, b: Event) -> bool:
    """One building, shown by the written venue or by two real pins (not a town's centre) close together."""
    if same_venue_text(a, b):
        return True
    if None in (a.lat, a.lon, b.lat, b.lon) or _at_town_centre(a.lat, a.lon) or _at_town_centre(b.lat, b.lon):
        return False
    return haversine_km(a.lat, a.lon, b.lat, b.lon) <= SCREENING_VENUE_KM


def same_place(a: Event, b: Event) -> bool:
    if None not in (a.lat, a.lon, b.lat, b.lon):
        if haversine_km(a.lat, a.lon, b.lat, b.lon) > PLACE_TOLERANCE_KM:
            # Coordinates may be just the town centre; only trust them if the towns differ too, or if
            # neither is a town centre (two malls in Tarnów, 4 km apart, are two places).
            ta, tb = norm_town(a.town), norm_town(b.town)
            if ta and tb and ta != tb:
                return False
            if not (ta and tb):
                return False
            if ta not in KNOWN_TOWNS and haversine_km(a.lat, a.lon, b.lat, b.lon) <= VILLAGE_KM:
                # The parish house in Gosprzydowa was pinned in two spots 2.4 km apart by two portals' wording, and its
                # live nativity scene was in the calendar twice (28.12.2026).
                return True
            if not _at_town_centre(a.lat, a.lon) and not _at_town_centre(b.lat, b.lon):
                return False
    else:
        ta, tb = norm_town(a.town), norm_town(b.town)
        if ta and tb and ta != tb:
            return False
    return True


# ---- one venue, one start time, differently worded titles
# "ANDRZEJKI W RYTMIE HITÓW" and "Wielkie Andrzejki w Tarnowie", both at Arena Jaskółka at 19:00, are one
# event: a venue rarely runs two shows at once, so a shared distinctive word is enough.
SLOT_TOLERANCE_MIN = 15
SLOT_PLACE_KM = 0.15
TOWN_CENTRE_KM = 0.05


def _at_town_centre(lat: float, lon: float) -> bool:
    # Geocoding falls back to the town centre, which says nothing about the venue.
    return any(haversine_km(lat, lon, *c) <= TOWN_CENTRE_KM for c in KNOWN_TOWNS.values())


def _venue_key(text: str | None) -> str:
    if not text:
        return ""
    t = unidecode(clean_address(text)).lower()
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def same_venue_text(a: Event, b: Event) -> bool:
    """The venue proven by its written address or name, when geocoding gave up on it.
    "ul. Dabrowskiego 7" and "ul. Dąbrowskiego 7" match; a bare town name proves nothing."""
    ta, tb = norm_town(a.town), norm_town(b.town)
    if ta and tb and ta != tb:
        return False
    for f in ("address", "location_name"):
        ka, kb = _venue_key(getattr(a, f)), _venue_key(getattr(b, f))
        if ka and ka == kb and len(ka) >= 5 and norm_town(ka) not in KNOWN_TOWNS:
            return True
    # The venue's name before its address: halogorlice's "Gorlickie Centrum Kultury, ul. Józefa Michalusa 4, Gorlice"
    # (no address of its own, pinned to the town's centre) is GCK's "Gorlickie Centrum Kultury". A name of two words
    # or more: "Rynek, Tarnów" and "Rynek" say little (21.12.2026).
    na, nb = (_venue_key((e.location_name or "").split(",")[0]) for e in (a, b))
    if na and na == nb and len(na) >= 10 and " " in na and norm_town(na) not in KNOWN_TOWNS:
        return True
    return bool(_venue_names(a) & _venue_names(b))


# Between two places in one name: "Kościół św. Anny / Kościół parafialny", "Plac targowy Burek i Plac Łazienny". Not the
# "i" inside a name ("Centrum Kultury i Promocji").
_TWO_PLACES = re.compile(r"\s/\s|\s(?:i|oraz)\s(?=(?:plac|rynek|ulica|park|kosciol)\b|(?:pl|ul)\.)")


def _venue_names(e: Event) -> set[frozenset[str]]:
    """Each place the event's venue names ("Kościół św. Anny na Bocheńcu / Kościół parafialny w Jadownikach": the walk's
    end and its start), as its words in any order, without the town: "Sanktuarium św. Jakuba Starszego Apostoła" is
    "Sanktuarium św. Jakuba Apostoła Starszego w Brzesku" (28.12.2026). Three words or more that are no small ones:
    "Dom Kultury" or "Kościół parafialny" is in every town."""
    out = set()
    for name in _TWO_PLACES.split(unidecode((e.location_name or "").split(",")[0]).lower()):
        words = [w for w in _venue_key(name).split() if len(w) >= 3 and w != "tarnow" and not _town_stem(w[:6])]
        if len(set(words)) >= 3:
            out.add(frozenset(words))
    return out


def _street_numbers(e: Event) -> set[tuple[str, str]]:
    """The street numbers of the event's address, else those its place is written as: a search result gives
    "Krakowska 2, Tarnów" for a name and no address, and a club's dance went into the party at number 8 (2.1.2027)."""
    return addresses(norm_place(e.address)) or addresses(norm_place(e.location_name))


def same_slot(a: Event, b: Event) -> bool:
    if a.all_day or b.all_day or not (a.in_main and b.in_main):
        return False  # cinemas run several screenings at once, in different halls
    if a.venue and b.venue and a.venue != b.venue:
        # Two drawn venues (venues.py) are two buildings, however close: Piwnica „Przepraszam”'s Sylwester at
        # 21:50 is not the Rynek's at 22:00, 30 m away (14.12.2026).
        return False
    aa, ab = _street_numbers(a), _street_numbers(b)
    if aa and ab and not aa & ab:
        return False  # Blue Velvet (Krakowska 8) and Gold Angels (Krakowska 5) face each other across the street
    gap = abs((a.start - b.start).total_seconds())
    if gap > TIME_TOLERANCE_MIN * 60:
        return False
    if None in (a.lat, a.lon, b.lat, b.lon) or _at_town_centre(a.lat, a.lon) or _at_town_centre(b.lat, b.lon):
        if not same_venue_text(a, b):
            return False
    elif haversine_km(a.lat, a.lon, b.lat, b.lon) > SLOT_PLACE_KM and not same_venue_text(a, b):
        return False  # two geocodes of one written address can lie streets apart
    if {r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()}:
        return False  # one source never lists the same event twice
    shared = _stems(a.title) & _stems(b.title)
    if gap <= SLOT_TOLERANCE_MIN * 60:
        # At the same minute a short word counts too: "Piotr Góryjowski „All that jazz”" and "„All that jazz” –
        # niezwykłe oblicze jazzu na wystawie fotografii" share only "jazz".
        if shared or _short_words(a.title) & _short_words(b.title) or _inflected_roots(a.title, b.title):
            return True
        # One title is the other's start: "Spektakl „Żar”" and "Spektakl „Żar” - Teatr Polonia" at CSM at 18:00, a
        # short name no rule above counts (14.12.2026).
        wa, wb = set(norm_title(a.title).split()), set(norm_title(b.title).split())
        if wa and wb and (wa <= wb or wb <= wa):
            return True
        # One names the comedian, the other the programme ("Kucharz Maciej" / "Kuchnia Polska", "Stand-up: Darek
        # Gadowski" / "CICHA WODA"): each description names the other's title.
        return len(_named_in_description(a, b) | _named_in_description(b, a)) >= 2
    # Sources disagree on the start (doors at 19:00, the bands at 19:30): within the hour, two shared
    # distinctive words ("SICK SAINTS + HYPNOSAUR" / "SICK SAINTS Hypnosaur TENETband") make it one event.
    return len(shared) >= 2


# A town's fair runs for hours and two sources give it different starts and spots: the culture centre's "Jarmark
# Bożonarodzeniowy w Żabnie" at 9:00 at its building, a Facebook group's "III Żabnieński Jarmark Bożonarodzeniowy"
# 10:30-17:30 on the Rynek, 150 m away (18.12.2026). A town holds no two such fairs one morning a few streets apart.
FAIR = re.compile(r"\b(jarmark|kiermasz|festyn|piknik|dozynk|miasteczk)", re.I)
FAIR_KM = 1.0
FAIR_SPOT_KM = 0.2  # one square: the same kind of fair there is the same fair, whatever its two titles
FAIR_HOURS = 3
FAIR_LONG_DAYS = 7


def same_fair(a: Event, b: Event) -> bool:
    """Also a fair given only for its day and town, its title another's ("Kiermasz świąteczny w Pilźnie", all day, no
    place) and one article's whole morning on the square ("Pilzno: kiermasz, wspólna wigilia…", 8-13), 18.12.2026:
    the same kind of fair is enough then, or on one spot (FAIR_SPOT_KM)."""
    if not (a.in_main and b.in_main):
        return False
    fa, fb = FAIR.search(unidecode(a.title)), FAIR.search(unidecode(b.title))
    if not (fa and fb):
        return False
    if {r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()}:
        return _one_fair_twice(a, b, fa[1].lower() == fb[1].lower())  # one source's two fairs are two
    ta, tb = norm_town(a.town), norm_town(b.town)
    if not ta or ta != tb:
        return False
    aa, ab = addresses(norm_place(a.address)), addresses(norm_place(b.address))
    if aa and ab and not aa & ab:
        return False  # two written addresses are two places, wherever the geocoder put them
    placeless = not (a.location_name or a.address) or not (b.location_name or b.address)
    pinned = None not in (a.lat, a.lon, b.lat, b.lon)
    km = haversine_km(a.lat, a.lon, b.lat, b.lon) if pinned else None
    # A pin at the town's centre is no spot: the geocoder found no address (two kiermasze in Tarnów, 1.12.2026)
    spot = km is not None and km <= FAIR_SPOT_KM and not _at_town_centre(a.lat, a.lon) \
        and not _at_town_centre(b.lat, b.lon)
    if not placeless and (km is None or km > FAIR_KM):
        return False
    if not a.all_day and not b.all_day and abs((a.start - b.start).total_seconds()) > FAIR_HOURS * 3600:
        return False
    if titles_match(a.title, b.title):
        return True
    return fa[1].lower() == fb[1].lower() and (placeless or spot)


def _one_fair_twice(a: Event, b: Event, one_kind: bool) -> bool:
    """One source's two entries of one long fair: a portal had "Kiermasz prac tarnowskich artystów" and "Świąteczny kiermasz
    sztuki w „Artece”", both at the gallery at Wałowa 16 from 12.11 to 15.01 (1.1.2027). The same kind of fair at one
    written address, its first and last day the same and a week or more apart: two fairs there do not share both."""
    (af, al), (bf, bl) = _first_last(a), _first_last(b)
    return one_kind and (af, al) == (bf, bl) and (al - af).days >= FAIR_LONG_DAYS and same_street_number(a, b)


ON_SQUARE = re.compile(r"\b(rynek|rynku)\b(?!\s*\d)")  # not "Rynek 5", a restaurant's address


def _on_square(e: Event) -> bool:
    return any(ON_SQUARE.search(unidecode(t).lower()) for t in (e.title, e.location_name) if t) \
        and not addresses(norm_place(e.address))


def _holiday_only(title: str) -> bool:
    """Nothing but the holiday, the year and the town: "Zaproszenie na Sylwestra", "Sylwester 2026 w Szczucinie"."""
    words = [w for w in norm_title(title).split() if not w.isdigit()]
    return any(w[:6] in SEASONAL_STEMS for w in words) \
        and all(w[:6] in SEASONAL_STEMS or _town_stem(w[:6]) for w in words)


def same_town_party(a: Event, b: Event) -> bool:
    """A holiday with no place named and the party on that town's square at the same minute: Szczucin's own "Sylwester"
    (its page is a poster) and a portal's "Sylwester na Rynku w Szczucinie", both 31.12 at 20:00 (28.12.2026). A club's
    party has its club."""
    if a.all_day or b.all_day or a.start != b.start or _midnight(a) or not (a.in_main and b.in_main):
        return False
    if {r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()}:
        return False
    town = norm_town(a.town)
    if not town or town != norm_town(b.town):
        return False
    holidays = [{w[:6] for w in norm_title(e.title).split()} & SEASONAL_STEMS for e in (a, b)]
    return bool(holidays[0] & holidays[1]) and any(
        _placeless(x) and _holiday_only(x.title) and _on_square(y) for x, y in ((a, b), (b, a)))


def same_stadium_day(a: Event, b: Event) -> bool:
    """A stadium's day told by two sources with no hour, months ahead: "Turniej żużlowy z okazji stulecia Mościc…" (Stadion w
    Mościcach) and "Międzynarodowy turniej indywidualny żużla" (Stadion Miejski w Tarnowie-Mościcach), 29.12.2026. One
    stadium by a second word of its name, and two words in common beyond it."""
    if not (a.in_main and b.in_main) or not all(e.all_day or _midnight(e) for e in (a, b)):
        return False
    town = norm_town(a.town)
    if not town or town != norm_town(b.town) or {r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()}:
        return False
    na, nb = _numbers(a.title), _numbers(b.title)
    place = _place_stems(a) & _place_stems(b)
    if na and nb and na != nb or "stadio" not in place or len(place) < 2:
        return False
    return len((_stems(a.title) & _stems(b.title)) - SEASONAL_STEMS - place) >= 2


_ONLINE_PLACE = re.compile(r"\b(on ?line|facebook|youtube|internet\w*|zoom|teams|webinar\w*|livestream|transmisja)\b")
_ONLINE_FORM = {"online", "transm", "webina", "livest", "stream", "relacj", "wirtua", "zdalne", "intern", "facebo", "youtub"}


def _online(e: Event) -> bool:
    """Held on the internet only: its place is a service or "online", or it has none and its title says so."""
    return not e.address and bool(_ONLINE_PLACE.search(_venue_key(e.location_name or e.title)))


def same_stream(a: Event, b: Event) -> bool:
    """A live stream has no venue to be known by: the mayor's monthly "Live z prezydentem" (place: "Transmisja online") and
    "Spotkanie online z prezydentem Tarnowa" (place: "Facebook") at 16:30 were two events (29.12.2026). One when both
    are online, begin at the same minute, and what one title is about is all in the other's."""
    if a.all_day or b.all_day or a.start != b.start or not (a.in_main and b.in_main) or not (_online(a) and _online(b)):
        return False
    ta, tb = norm_town(a.town), norm_town(b.town)
    if ta and tb and ta != tb or {r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()}:
        return False
    na, nb = _numbers(a.title), _numbers(b.title)
    if na and nb and na != nb or other_language(a.title, b.title):
        return False
    wa, wb = (_name_words(e.title) - _ONLINE_FORM for e in (a, b))
    return bool(wa and wb) and (wa <= wb or wb <= wa)


def same_venue_day(a: Event, b: Event) -> bool:
    """A drawn venue's (venues.py) event, or one at a written street and number (same_street_number), given without a
    time by one source and with it by another, their titles
    sharing a name: wrotatarnowa's "Koncert Sylwestrowy 2026 - De Mono" (31.12, no hour) is TCK's "Sylwester na
    tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!" at 22:00 (14.12.2026).
    Without a time is also a bare midnight (_midnight): the portal's list gives 00:00 for the day it has no hour for
    (21.12.2026). One source on both sides keeps them apart (an exhibition all day and its opening at 17:00), but not
    for a midnight: wrotatarnowa wrote the concert up twice, once at 22:00 (merged into TCK's) and once at 00:00.
    Or both name one venue in one town (_venue_names): RDN's "Uroczyste otwarcie Roku Jakubowego" (30.12, no hour) and a
    portal's "Inauguracja Roku Jakubowego i otwarcie Drzwi Świętych" at 18:00, at one sanctuary (28.12.2026).
    The copy with no hour may also name no place (_placeless): wrotatarnowa's list gave the De Mono write-up neither,
    only its town, and it stood apart from the Rynek's concert again (23.12.2026). Then the other side is at a drawn
    venue in that town, and a town's name in both titles is no name in common."""
    if prize_and_show(a, b):
        return False
    if not (a.in_main and b.in_main):
        return False
    hourless = [e for e in (a, b) if e.all_day or _midnight(e)]
    if len(hourless) != 1:
        return False
    copy = hourless[0]
    other = b if copy is a else a
    placeless = False
    named = False
    if not (a.venue and a.venue == b.venue or same_street_number(a, b)):
        named = not (a.venue and b.venue) and bool(_venue_names(a) & _venue_names(b)) \
            and bool(norm_town(copy.town)) and norm_town(copy.town) == norm_town(other.town)
    if not (named or a.venue and a.venue == b.venue or same_street_number(a, b)):
        town = norm_town(copy.town)
        if not (other.venue and _placeless(copy) and town and town == norm_town(other.town)):
            return False
        placeless = True
    if {r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()} and copy.all_day:
        return False
    shared = (_stems(a.title) & _stems(b.title)) - SEASONAL_STEMS - SLOT_GENERIC
    if placeless:
        shared = {w for w in shared if not _town_stem(w)}
    if named:  # a church holds several services a day: a name in common beyond the church's own and its everyday words
        return bool(_name_words(a.title) & _name_words(b.title) - _place_stems(a) - _place_stems(b))
    return bool(shared or _short_words(a.title) & _short_words(b.title) or _acronyms(a.title) & _acronyms(b.title))


_ROMAN_NUMERAL = re.compile(r"^[IVXLC]+$")


def _acronyms(title: str) -> set[str]:
    """A title's capitals of three to five letters, not a Roman number: "Kurs uprawnień SEP" and "Szkolenie
    elektryczne SEP", "Kurs CNC" and "Operator obrabiarek … CNC". None in a title all in capitals ("KONCERT DLA…")."""
    if not re.search(r"[a-ząćęłńóśźż]", title):
        return set()
    return {w for w in re.findall(r"\b[A-ZĄĆĘŁŃÓŚŹŻ]{3,5}\b", title) if not _ROMAN_NUMERAL.match(w)}


def same_street_number(a: Event, b: Event) -> bool:
    """Neither at a drawn venue, both at one written street and house number in one town: a training school's entry
    with no hour ("Kurs uprawnień SEP", Kochanowskiego 32) and a training registry's "Szkolenie elektryczne SEP"
    there at 13:00, from the same organiser (21.12.2026)."""
    if a.venue or b.venue:
        return False
    ta, tb = norm_town(a.town), norm_town(b.town)
    if not ta or ta != tb:
        return False
    return bool(addresses(norm_place(a.address)) & addresses(norm_place(b.address)))


NIGHT_FROM = 18  # a timed start from this hour on an all-day span of two days: one night out, not two days


def _one_night(first, last, timed) -> bool:
    """An all-day span (first … last day) that is one evening and the night after it: two days, the timed source's
    start on the first one, in the evening."""
    f, la, t = first.astimezone(TZ), last.astimezone(TZ), timed.astimezone(TZ)
    return (la.date() - f.date()).days == 1 and t.date() == f.date() and t.hour >= NIGHT_FROM


def named_alike(a: str, b: str) -> bool:
    """Two titles of one event as the sources word it: a near match, or a name word in common beyond the season and
    the kind of show ("Koncert Sylwestrowy 2026 – De Mono" / "Sylwester na tarnowskim Rynku…", "Chorwacja zaprasza" /
    "Wycieczka do Chorwacji"). Not "Pokaz filatelistyczny" / "Przegląd jesienny", two items of one article."""
    if titles_match(a, b):
        return True
    shared = {w for w in (_stems(a) & _stems(b)) - SEASONAL_STEMS - SLOT_GENERIC if not _town_stem(w)}  # "Gorlic…"
    return bool(shared or _short_words(a) & _short_words(b))


def _numbers(title: str) -> set[str]:
    return set(re.findall(r"\d+|\b[IVX]+\b", title))


def _name_words(title: str) -> set[str]:
    """The stems that say which event it is: not the season, the kind of show, the town or a church's everyday words."""
    return {w for w in _stems(title) - SEASONAL_STEMS - SLOT_GENERIC - CHURCH_GENERIC if not _town_stem(w)}


def _same_minute_and_building(a: Event, b: Event) -> bool:
    if a.all_day != b.all_day or a.start != b.start or a.in_main != b.in_main:
        return False
    if a.venue and b.venue and a.venue != b.venue:
        return False
    return _one_building(a, b)


def renamed(a: Event, b: Event) -> bool:
    """b is a under another title (archive.py: one source page, read again): the same start and building, and titles
    that match, or share a name word when there is an hour. Two matches of one day in one hall share only "MUKS"; two
    groups of one course differ by their number."""
    if not _same_minute_and_building(a, b):
        return False
    na, nb = _numbers(a.title), _numbers(b.title)
    if na - nb and nb - na:
        return False
    return titles_match(a.title, b.title) or (not a.all_day and bool(_name_words(a.title) & _name_words(b.title)))


def same_notice_event(a: Event, b: Event) -> bool:
    """One parish's event announced in two of its weekly notices, worded anew each time: "Powitanie Nowego Roku na
    Bocheńcu" (20.12) and "Pielgrzymka na Bocheniec i powitanie Nowego Roku" (27.12), both 31.12 at 21:15 on the
    Bocheniec, were in the calendar twice (28.12.2026). Only parishes: a driving school's two courses at one hour are
    two."""
    if a.all_day or a.source.source_id != b.source.source_id or not a.source.source_id.startswith("parafia-"):
        return False
    if norm_url(a.source.url) == norm_url(b.source.url):
        return False  # one notice's two entries: same_article_twice
    if not _same_minute_and_building(a, b):
        return False
    na, nb = _numbers(a.title), _numbers(b.title)
    return not (na - nb and nb - na) and bool(_name_words(a.title) & _name_words(b.title))


def _midnight(e: Event) -> bool:
    """A timed event at 00:00 with no end: a list's placeholder for "no hour", not a party starting at midnight."""
    return not e.all_day and e.end is None and e.start.astimezone(TZ).time() == time()


# Words of a show's title that say what kind of show, not which one.
SLOT_GENERIC = {"progra", "stand", "koncer", "spekta", "kabare", "premie", "testy", "wystep", "muzycz", "teatra"}

# A church's everyday words: a mass and a service at one hour share them, whatever each is for.
CHURCH_GENERIC = {"swieta", "swiete", "swiety", "naboze", "kosciol", "koscio", "parafi", "modlit", "uroczy"}


# Words of a place's name that say what kind of place it is, not which one.
_PLACE_KIND = {"kosciol", "kosciele", "parafia", "parafialny", "bazylika", "sanktuarium", "kaplica", "restauracja", "restauracji", "klub",
               "sala", "hala", "dom", "domu", "centrum", "swietego", "swietej", "ulica", "przy", "miejski", "miejska", "gminny", "polska"}


_CHURCH_NAME = re.compile(r"(kosciol|bazylika|katedra|sanktuarium|parafia|kaplica)\b")


def _occasion_only(title: str) -> bool:
    """A title that names the occasion and nothing else, but for the year and the town: "Sylwester 2026", "Sylwester w
    Tarnowie", "Kolędowanie przy żłóbku". Many places have one the same day."""
    words = [w for w in norm_title(title).split() if len(w) >= 4 and not w.isdigit() and not _town_stem(w[:6]) and w != "przy"]
    return bool(words) and all(w[:6] in _OCCASION for w in words)


def _elsewhere(a: Event, b: Event) -> bool:
    """Two events whose sources name two different places: two drawn venues, two street numbers, or two names with no
    word in common. Not where a side names none, or two names of one church."""
    if a.venue and b.venue:
        return a.venue != b.venue
    if same_venue_text(a, b):
        return False
    # Facebook writes the address where the venue's name goes: "Jarosława Dąbrowskiego 7 , 33-100 Tarnów"
    aa, ab = (addresses(norm_place(e.address)) | addresses(norm_place(e.location_name)) for e in (a, b))
    if aa and ab:
        return not aa & ab
    if all(_CHURCH_NAME.match(_venue_key(e.location_name)) for e in (a, b)) and _one_building(a, b):
        return False  # one church under two names; two restaurants 30 m apart are two
    na, nb = ({w[:5] for w in _venue_key(e.location_name).split() if len(w) >= 3 and w not in _PLACE_KIND
               and not w.startswith("tarn") and not _town_stem(w[:6])} for e in (a, b))
    return bool(na and nb) and not na & nb


def same_holiday_here(a: Event, b: Event) -> bool:
    """One place's one party for a holiday, told twice: Indie Curry House's reel "Sylwester" (no hour) and its post, which
    the AI titled "Sylwester w Tarnowie" one day and "Sylwester w Indie Curry House Tarnów" the next: the place's own name
    in a title made it another party (31.12.2026). Nothing in either title but the holiday, the year, the town and the
    place's name, so "Sylwester dla dzieci", "Sylwester klubowy" or "Sylwester 40+" there stays apart. At one written
    address or drawn venue and under one name: two restaurants can share a house, and a portal lists both."""
    if not (a.in_main and b.in_main) or is_contest(a) or is_contest(b):
        return False
    if not (a.all_day or b.all_day) and abs((a.start - b.start).total_seconds()) > SLOT_TOLERANCE_MIN * 60:
        return False
    if not (a.venue and a.venue == b.venue or same_street_number(a, b)):
        return False
    names = [{w for w in _venue_key(e.location_name).split() if len(w) >= 3 and not w.startswith("tarn") and not _town_stem(w[:6])}
             for e in (a, b)]
    if not (names[0] & names[1]) - _PLACE_KIND:
        return False
    here = names[0] | names[1]
    rest = [{w for w in norm_title(e.title).split() if w not in here and not w.startswith("tarn")
             and not _town_stem(w[:6])} for e in (a, b)]
    return all(r and all(w[:6] in SEASONAL_STEMS for w in r) for r in rest) \
        and bool({w[:6] for w in rest[0]} & {w[:6] for w in rest[1]} - {"party", "event"})


def two_places(xs: list[Event], ys: list[Event]) -> bool:
    """Would joining these put two places' own parties in one event? Leprikon's "Sylwester 2026" and Indie Curry House's
    "Sylwester w Tarnowie" are, without the year and the town, the title of a paper's "Sylwester 2026 w Tarnowie" on the
    Rynek, some hundred metres away: both were in the town's New Year's Eve, their phone numbers in its text. A
    portal's "Kolędowanie przy żłóbku" (cathedral, 3-24.01) took in two other churches' (31.12.2026). A title that names
    only the occasion proves nothing where the places differ; one that names the show does ("Kłamstwo", plac Targowy 8
    and 10)."""
    return any((_occasion_only(x.title) or _occasion_only(y.title)) and _elsewhere(x, y) for x in xs for y in ys)


_QUOTED = re.compile(r"[„“\"«]([^„”“\"»]+)[”“\"»]")


def _show_name(title: str) -> set[str]:
    """The words of an exhibition's own name: what the title has in quotes, else before its dash or colon, of it the part
    before a dash. Empty when it has neither."""
    m = _QUOTED.search(title)
    parts = re.split(r"\s[–—-]\s|:\s", m[1] if m else title)
    return {w for w in norm_title(parts[0]).split() if len(w) >= 4 and w[:6] not in SEASONAL_STEMS} if m or len(parts) > 1 else set()


def two_shows(xs: list[Event], ys: list[Event]) -> bool:
    """Would joining these put two exhibitions in one? "Przeszłość wypalona ogniem – gliniane zabytki archeologiczne ze
    zbiorów Muzeum Ziemi Tarnowskiej" and "Zamek na Górze św. Marcina – zabytki archeologiczne ze zbiorów Muzeum Ziemi
    Tarnowskiej" share all but their names (31.12.2026). Only when one source lists both: two sources may word one
    name differently, one source does not name one exhibition twice."""
    for x in xs:
        for y in ys:
            if x.source.source_id == y.source.source_id and norm_url(x.source.url) != norm_url(y.source.url) \
                    and (nx := _show_name(x.title)) and (ny := _show_name(y.title)) \
                    and not any(fuzz.ratio(v, w) >= 75 for v in nx for w in ny):
                return True
    return False


def _likeness(a: Event, b: Event) -> tuple[int, float]:
    """How surely two titles are one exhibition's, to join the surest first: its own name in both, then a side that
    gives none, last two names with nothing in common; then the titles' likeness."""
    na, nb = _show_name(a.title), _show_name(b.title)
    named = 0 if not (na and nb) else 1 if any(fuzz.ratio(v, w) >= 75 for v in na for w in nb) else -1
    return named, fuzz.token_set_ratio(norm_title(a.title), norm_title(b.title))


def _inflected_roots(a: str, b: str) -> bool:
    """A five-letter word of one title begins a longer word of the other: "Koncert kolęd Świerczkowiaków" and
    "Kolędowanie na Starówce" at the katedra at 19:00 (twoje-miasto / it.tarnow, 18.12.2026). Stems are six
    letters, so "kolęd" and "kolędo…" never meet there."""
    sa, sb = _stems(a) - SLOT_GENERIC, _stems(b) - SLOT_GENERIC
    return any(len(x) == 5 and y != x and y.startswith(x) for xs, ys in ((sa, sb), (sb, sa)) for x in xs for y in ys)


def _named_in_description(a: Event, b: Event) -> set[str]:
    """a's distinctive title words that b's description mentions."""
    return (_stems(a.title) - SLOT_GENERIC) & _stems(b.description or "")


# Four-letter words that say nothing about which event it is.
SHORT_NOISE = {
    "that", "this", "with", "from", "your", "what", "live", "show", "przy", "jest", "jako", "albo",
    "dnia", "roku", "nowy", "nowa", "nowe", "czas", "nasz", "wasz", "jego", "jaki", "jaka",
    "kurs",  # one training centre's car-painting and medical-registrar courses on one day are two (21.12.2026)
}


def _short_words(title: str) -> set[str]:
    return {w for w in norm_title(title).split() if len(w) == 4 and w not in SHORT_NOISE and not w.isdigit()}


# ---- multi-day / all-day events whose sources disagree on the dates
SPAN_TITLE_MIN = 55
SPAN_SAME_SOURCE_MIN = 95
SPAN_GENERIC = {
    "festiwal", "festiwalu", "swieto", "swieta", "swiateczny", "swiateczne", "jarmark", "jarmarku", "rynku", "rynek",
    "czyli", "edycja", "edycji", "miasta", "miejski", "miejskie", "gminy", "gminny", "gminne", "dzien", "dni", "dzieci",
    "rodzinny", "rodzinna", "wielki", "wielka", "zimowy", "zimowa", "letni", "letnia", "wystawy", "wystawie",
    "konkurs", "konkursu", "warsztaty", "spotkanie", "impreza", "plener", "otwarcie", "wernisaz", "kultury", "centrum",
    "galeria", "muzeum", "weekend", "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
    "wrzesnia", "pazdziernika", "listopada", "listopad", "grudnia", "grudzien",
}


def _stems(title: str) -> set[str]:
    return {w[:6] for w in norm_title(title).split() if len(w) >= 5 and w not in SPAN_GENERIC and not w.startswith("tarnow")}


# Days every venue celebrates: on one date "Mikołajki" in two titles is two shops' offers, not one event.
SEASONAL_STEMS = {"mikola", "andrze", "sylwes", "wigili", "walent", "hallow", "karnaw", "ostatk",
                  # Christmas and generic party words: three clubs' nights ("1. DZIEŃ ŚWIĄT", "Drugi Dzień Świąt",
                  # "XMAS PARTY", "CHRISTMAS PARTY") shared nothing else and became one event (21.12.2026)
                  "swiat", "christ", "santa", "noworo", "party", "event"}

# Christmas carols and what goes with them: every church and culture centre has its own in the same weeks.
CAROL_STEMS = {"koled", "koleda", "koledy", "koledo", "zlobku", "zlobek", "zlobka", "pastor", "jaselk", "bozona", "szopka", "oplate"}
_OCCASION = SEASONAL_STEMS | SLOT_GENERIC | CHURCH_GENERIC | CAROL_STEMS

# The town's name and its adjective ("Gorlice", "Gorlicki", "w Brzesku", "Dębickie"): the place, not the event.
# A word's first letters, as many as the name and its inflections share. Tarnów has its own rule in _stems;
# Zabawa is also the word for "fun".
_TOWN_PREFIXES = {
    w[:6] if len(w) >= 7 else w[:5]
    for w in {n.replace("-", " ").split()[0] for n in KNOWN_TOWNS} - {"tarnow", "zabawa"} if len(w) >= 5
}


def _town_stem(stem: str) -> bool:
    return stem.startswith(tuple(_TOWN_PREFIXES))


def _first_last(e: Event) -> tuple:
    first = e.start.astimezone(TZ).date()
    return first, max(first, (e.end or e.start).astimezone(TZ).date())


def is_span(e: Event) -> bool:
    """An event of several days. Not a night: a club's 21:00 to 4:00 is one evening, not two days (its end came with
    its event page, and three clubs' Christmas nights were merged as one event of three days, 21.12.2026)."""
    first, last = _first_last(e)
    if not e.all_day and e.end and e.end - e.start < timedelta(hours=24):
        return False
    return e.all_day or last > first


def same_span(a: Event, b: Event) -> bool:
    if prize_and_show(a, b):
        return False
    (af, al), (bf, bl) = _first_last(a), _first_last(b)
    if fb_events(a) & fb_events(b) and not (af > bl or bf > al):
        return True
    if {r.source_id for r in a.all_sources()} & {r.source_id for r in b.all_sources()}:
        # A daily "what's on" column (halogorlice's "Co gdzie Halo") repeats an ongoing exhibition in
        # every issue, each time starting it on the issue's date. One source otherwise lists different
        # events, so only a near-identical title on overlapping or adjacent days counts as the same.
        if af > bl + timedelta(days=1) or bf > al + timedelta(days=1) or not same_place(a, b):
            return False
        return fuzz.token_set_ratio(norm_title(a.title), norm_title(b.title)) >= SPAN_SAME_SOURCE_MIN
    if af > bl or bf > al or not same_place(a, b):
        return False
    sa, sb = _stems(a.title), _stems(b.title)
    shared = (sa & sb) - SEASONAL_STEMS
    if not shared:
        return False
    if all(_town_stem(s) for s in shared) and not all(_town_stem(s) for s in (sa | sb) - SEASONAL_STEMS):
        # Only the town in common: maratonypolskie's "XXXV Gorlicki Bieg Sylwestrowy" (31.12) is not halogorlice's
        # "XV Gorlicki Wielobój Sportowy" (3.02–31.12). Titles that are nothing but the town ("Dni Gorlic") still count.
        return False
    venue = _place_stems(a) | _place_stems(b)
    if shared <= venue and not (sa | sb) - SEASONAL_STEMS <= venue:
        # Only the place's name in common: "Renata Stadler „Reminiscencje” – wystawa w Muzeum Ziemi Tarnowskiej" is not
        # "„Przeszłość wypalona ogniem” – wystawa archeologiczna w Muzeum Ziemi Tarnowskiej" (21.12.2026). Titles that
        # are nothing but the place ("Galeria Panorama Siedmiogrodzka") still count.
        return False
    return fuzz.token_set_ratio(norm_title(a.title), norm_title(b.title)) >= SPAN_TITLE_MIN


def _place_stems(e: Event) -> set[str]:
    """The title stems of the event's place, as its source names it and as our drawn venue does."""
    return _stems(" ".join(p for p in (e.location_name, e.venue) if p))


def _rank(e: Event, secondhand: Set[str]) -> tuple:
    """Merge order, best first: a secondhand source after every other, then priority, then richness."""
    return (e.source.source_id not in secondhand, e.priority, _richness(e))


def merge_spans(events: list[Event], secondhand: Set[str] = frozenset(), ai_titled: Set[str] = frozenset(),
        resellers: Set[str] = frozenset(), homes: Set[str] = frozenset()) -> list[Event]:
    spans = [e for e in events if is_span(e)]
    parent = list(range(len(spans)))
    members_of = {i: [e] for i, e in enumerate(spans)}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # The surest pairs first: two_shows keeps two exhibitions of one museum apart only once both are in the groups. In
    # the list's order the portals' "Zamek na Górze św. Marcina" joined the museum's "Przeszłość wypalona ogniem" and the
    # portals' "Przeszłość…" the museum's "Zamek…": each page told of the other exhibition (1.1.2027).
    pairs = [(i, j) for i in range(len(spans)) for j in range(i + 1, len(spans)) if same_span(spans[i], spans[j])]
    pairs.sort(key=lambda p: _likeness(spans[p[0]], spans[p[1]]), reverse=True)
    for i, j in pairs:
        ri, rj = find(i), find(j)
        if ri != rj and not two_homes(members_of[ri], members_of[rj], homes) \
                and not two_places(members_of[ri], members_of[rj]) and not two_shows(members_of[ri], members_of[rj]):
            parent[rj] = ri
            members_of[ri] += members_of.pop(rj)
    clusters: dict[int, list[Event]] = defaultdict(list)
    for i, e in enumerate(spans):
        clusters[find(i)].append(e)
    gone: set[int] = set()
    for members in clusters.values():
        if len(members) < 2:
            continue
        first = min(_first_last(m)[0] for m in members)
        last = max(_first_last(m)[1] for m in members)
        all_day = all(m.all_day for m in members)
        log.info("merged multi-day: %s", " + ".join(f"{m.title[:40]!r} ({m.source.source_id})" for m in members))
        merged = merge(members, secondhand, ai_titled, resellers)  # primary keeps its UID, gains the others' links and details
        if all_day:  # the sources disagree on the dates: the event covers all of them
            merged.all_day = True
            merged.start = merged.start.astimezone(TZ).replace(year=first.year, month=first.month, day=first.day,
                                                               hour=0, minute=0, second=0, microsecond=0)
            merged.end = merged.start.replace(year=last.year, month=last.month, day=last.day) if last > first else None
        gone.update(id(m) for m in members if m is not merged)
    return [e for e in events if id(e) not in gone]


# Words that only say which day of a longer event an entry is: "Dębickie Miasteczko Bożonarodzeniowe - sobota",
# "Festiwal X – dzień 2", "program na niedzielę", a date. First five letters, without accents.
DAY_WORDS = {"ponie", "wtore", "sroda", "srode", "srody", "czwar", "piate", "piatk", "sobot", "niedz", "dzien", "dnia",
             "progr", "stycz", "luteg", "marca", "kwiet", "maja", "czerw", "lipca", "sierp", "wrzes", "pazdz", "listo",
             "grudn", "godz", "pierw", "drugi", "trzec", "ostat"}


def _title_words(title: str) -> set[str]:
    """A title's words as first five letters, without the ones that say only which day; numbers and roman
    numerals out too."""
    words = re.findall(r"[a-z]+", unidecode(title).lower())
    return {w[:5] for w in words if len(w) >= 3 and w[:5] not in DAY_WORDS and w not in ("dla", "oraz")
            and not re.fullmatch(r"[ivx]+", w)} - {"the"}


PART_NUMBER = re.compile(
    r"^\s*(?:(?P<roman>[ivxlc]+)\s|(?P<arabic>\d{1,2})\.(?!\d))"  # "III Koncert…", "2. Koncert…" (not "19.12")
    r"|\b(?:nr|cz|czesc|part)\.?\s*(?P<named>\d{1,2}|[ivx]+)\b"  # "Koncert nr 3", "cz. 2", "część II"
)


def _part_number(title: str) -> str | None:
    """Which part of a series a title names: "III Koncert Finałowy…" → "iii". An edition number looks the same, so
    it counts only where several days of one longer event name different ones."""
    m = PART_NUMBER.search(unidecode(title).lower())
    return next((g for g in m.groups() if g), None) if m else None


def _near(a: Event, b: Event) -> bool:
    if a.town and b.town and norm_town(a.town) == norm_town(b.town):
        return True
    return None not in (a.lat, a.lon, b.lat, b.lon) and haversine_km(a.lat, a.lon, b.lat, b.lon) <= PLACE_TOLERANCE_KM


def _day_within(e: Event, s: Event) -> bool:
    """A one-day entry that may be a day of the longer event s: within its days, in its town, and its title saying
    nothing the longer one does not, but for the day ("sobota", "dzień 2", a date) or a part's number."""
    first, last = _first_last(e)
    sf, sl = _first_last(s)
    return first == last and sl > sf and not prize_and_show(e, s) and len(words := _title_words(e.title)) >= 2 \
        and sf <= first <= sl and _near(e, s) and words <= _title_words(s.title)


def series_parts(s: Event, events: list[Event]) -> list[Event]:
    """The numbered parts of a series that the longer event s announces, first first: "I Koncert Finałowy…" to "VI
    Koncert Finałowy…" within the news item's 22.01–26.02. None unless at least two different numbers: an edition
    number looks the same, and the days of one fair share theirs or have none."""
    parts = sorted((e for e in events if e is not s and _day_within(e, s) and _part_number(e.title)),
                   key=lambda e: e.start)
    return parts if len({_part_number(e.title) for e in parts}) >= 2 else []


def absorb_days(events: list[Event], secondhand: Set[str] = frozenset(), ai_titled: Set[str] = frozenset(),
        resellers: Set[str] = frozenset(), homes: Set[str] = frozenset()) -> list[Event]:
    """A one-day entry that is only one day of a longer event joins it: a portal's "Dębickie Miasteczko
    Bożonarodzeniowe - sobota" (19.12) is a day of the town's 18–20.12 fair, not a second fair on the 19th. Only
    when the day is within the longer event, in its town, and its title says nothing the longer one does not, but
    for the day ("sobota", "dzień 2", a date): "Wernisaż wystawy X" or "Jarmark – koncert Y" stay events of their own.
    The longer event keeps its dates and its address; the day adds its link and text."""
    spans = [e for e in events if _first_last(e)[1] > _first_last(e)[0]]
    gone: set[int] = set()
    in_series: set[int] = set()

    def within(e: Event, s: Event) -> bool:
        return all(e is not x for x in spans) and _day_within(e, s) and not two_homes([e], [s], homes) \
            and not two_places([e], [s])

    # Numbered parts of a series are events of their own: the winter academy's "I Koncert Finałowy…" to "VI Koncert
    # Finałowy…", weekly from 22.01 to 26.02, each with its own page, became one five-week "Koncerty Finałowe…" of
    # the news item that announced them (21.12.2026). Days of one fair share their edition number or have none.
    # The announcement joins the first part (its link and text); that part keeps its own day and title.
    for s in list(spans):
        if not (parts := [p for p in series_parts(s, events) if not two_homes([p], [s], homes)]):
            continue
        head = parts[0]
        keep = head.title, head.start, head.end, head.all_day, head.uid, head.source, head.priority
        head.priority = max(head.priority, s.priority) + 1  # the part leads the merge
        merged = merge([head, s], secondhand, ai_titled, resellers)
        merged.title, merged.start, merged.end, merged.all_day, merged.uid, merged.source, merged.priority = keep
        gone.add(id(s) if merged is head else id(head))
        spans = [x for x in spans if x is not s]
        in_series.update(id(p) for p in parts)
        log.info("a series' parts stay apart: %d of %r (%s), its announcement joins %r", len(parts), s.title[:40],
                 s.source.source_id, head.title[:40])

    for e in events:
        if id(e) in gone or id(e) in in_series:
            continue
        for s in spans:
            if within(e, s):
                start, end, all_day, uid = s.start, s.end, s.all_day, s.uid
                merged = merge([s, e], secondhand, ai_titled, resellers)
                merged.start, merged.end, merged.all_day, merged.uid = start, end, all_day, uid
                if merged is not s:  # the day outranked the whole: it takes the whole's place
                    spans[spans.index(s)] = merged
                    gone.add(id(s))
                else:
                    gone.add(id(e))
                log.info("merged a day into its longer event: %r (%s) into %r", e.title[:40], e.source.source_id,
                         s.title[:40])
                break
    return [e for e in events if id(e) not in gone]


def _richness(e: Event) -> int:
    return sum(
        bool(x)
        for x in (e.description, e.location_name, e.address, e.lat, e.image, e.price, e.end, not e.all_day)
    )


# Events the owner adds through the private form (sources/private_sheet.py): their text is the owner's
# own and is never swapped for another source's longer one. Filling fields they lack still happens.
OWN_PRIORITY = 100


# Words of a title that say only what kind of event it is: "Spotkanie Klubu „13”" (the library's own title for its
# literary club's Hillar evening) gives way to another source's "Spotkanie o Małgorzacie Hillar" (10.12.2026).
LOOSE_WORDS = {"spotka", "klub", "klubu", "zajeci", "warszt", "wyklad", "koncer", "spekta", "wystaw", "kurs",
               "turnie", "seans", "prelek", "imprez", "wydarz"}


def _words(title: str) -> list[str]:
    return [w[:6] for w in norm_title(title).split() if len(w) >= 4]


def fuller_title(primary: Event, cluster: list[Event], secondhand: Set[str] = frozenset()) -> str:
    """The primary's title, or, when it names only the kind of event, the shortest title of the others that says
    what it is about (not a secondhand source's)."""
    def names(title: str) -> set[str]:  # a bare "Sylwester" names no event either: "Sylwester na Rynku" does
        return {w for w in set(_words(title)) - LOOSE_WORDS - SEASONAL_STEMS if not _town_stem(w)}

    if not (set(_words(primary.title)) <= LOOSE_WORDS or _holiday_only(primary.title)):
        return primary.title
    better = [e.title for e in cluster if e is not primary and names(e.title)
              and e.source.source_id not in secondhand
              and len(e.title) <= 90]
    return min(better, key=len) if better else primary.title


TITLE_WORD = re.compile(r"\w+")


def _ending_only(a: str, b: str) -> bool:
    """b is a with another ending: "Bożonarodzeniowy"/"Bożonarodzeniowe", "Miasteczku"/"Miasteczko"."""
    a, b = a.lower(), b.lower()
    if abs(len(a) - len(b)) > 2:
        return False
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n >= max(len(a), len(b)) - 3


def endings_from(title: str, verbatim: list[str]) -> str:
    """An AI-made title with its words' endings as a source wrote them. The AI half-turns a name from a sentence into
    the nominative ("w Dębickim Miasteczku Bożonarodzeniowym" → "Dębickie Miasteczko Bożonarodzeniowy"); the
    organiser's own title of the same event ("Dębickie Miasteczko Bożonarodzeniowe") has them right. Only when
    each long word of the AI title has a word of the other title with the same start and another ending only:
    then the two say the same, and a different title is never taken over. The AI title's capitals stay."""
    def key(w: str) -> str:
        return unidecode(w).lower()[:5]

    long_words = [w for w in TITLE_WORD.findall(title) if len(w) >= 5 and not w.isdigit()]
    if len(long_words) < 2:
        return title
    for other in verbatim:
        forms: dict[str, str] = {}
        for w in TITLE_WORD.findall(other):
            if len(w) >= 5 and not w.isdigit():
                forms.setdefault(key(w), w)
        if not all(key(w) in forms and _ending_only(w, forms[key(w)]) for w in long_words):
            continue

        def fix(m: re.Match) -> str:
            w = m.group(0)
            if len(w) < 5 or w.isdigit():
                return w
            o = forms[key(w)].lower()
            return o.upper() if w.isupper() else o[0].upper() + o[1:] if w[0].isupper() else o

        return TITLE_WORD.sub(fix, title)
    return title


MAJORITY_MIN = 3


def majority_hour(primary: Event, cluster: list[Event]) -> None:
    """The hour most sources agree on, when the first source stands alone: a venue's page that says 18:00 (its time
    zone set wrong) against three ticket shops' 19:00 (21.12.2026). Counted by source, one vote each, on the event's own
    day; it needs three sources at least (two ticket shops against the organiser's own hour are no proof: a concert's
    doors and its start), and more than the first source's hour has. The end moves with the start."""
    if primary.all_day:
        return
    votes: dict[time, set[str]] = {}
    for e in cluster:
        if not e.all_day and not _midnight(e) and e.day == primary.day:
            votes.setdefault(e.start.astimezone(TZ).time(), set()).add(e.source.source_id)
    own = primary.start.astimezone(TZ).time()
    best = max(votes, key=lambda t: (len(votes[t]), t == own), default=own)
    if best == own or len(votes[best]) < MAJORITY_MIN or len(votes[best]) <= len(votes.get(own, ())):
        return
    moved = primary.start.astimezone(TZ).replace(hour=best.hour, minute=best.minute) - primary.start
    log.info("%s: %s at %s, as %d sources say (not %s)", primary.title, primary.day, best.strftime("%H:%M"),
             len(votes[best]), own.strftime("%H:%M"))
    primary.start += moved
    if primary.end:
        primary.end += moved


def _end_for(primary: Event, other: Event) -> datetime | None:
    """The other source's end, for an event that has none. An all-day end is the last day itself, at 00:00: taken as it
    is by an event with an hour, a concert at 18:00 was over since the midnight before it (2.01.2027). Of that day alone,
    or of one night told as two days, it says nothing of the hour; of several days, it is the midnight after the last."""
    if primary.all_day or not other.all_day or not other.end:
        return other.end
    last = other.end.astimezone(TZ).date()
    if last <= primary.day or _one_night(other.start, other.end, primary.start):
        return None
    return datetime.combine(last + timedelta(days=1), time(), tzinfo=TZ)


def merge(cluster: list[Event], secondhand: Set[str] = frozenset(), ai_titled: Set[str] = frozenset(),
        resellers: Set[str] = frozenset()) -> Event:
    cluster = sorted(cluster, key=lambda e: _rank(e, secondhand), reverse=True)
    primary = cluster[0]
    primary.title = fuller_title(primary, cluster, secondhand)
    if primary.source.source_id in ai_titled:
        primary.title = endings_from(primary.title, [e.title for e in cluster[1:] if e.source.source_id not in ai_titled])
    # Every source's own text, read before the loop below swaps the primary's description for a longer one.
    texts: list[tuple[str, str, str]] = []
    for e in cluster:
        own = [(e.source.source_id, e.source.source_name, e.description)] if e.description else []
        for sid, name, text in e.source_texts or own:
            if text.strip() and all(text != t for _, _, t in texts):
                texts.append((sid, name, text))
    primary.source_texts = texts
    # A contest's last day of entries, when one source names it: before another's guess (contest.assume_end).
    if (primary.contest or {}).get("nd") and (told := [e for e in cluster if is_contest(e) and e.end and not (e.contest or {}).get("nd")]):
        primary.end = told[0].end
        primary.contest = told[0].contest or {k: v for k, v in primary.contest.items() if k != "nd"} or None
    for other in cluster[1:]:
        # A secondhand source's text is never shown as it is: the AI writes from it (describe.py).
        retold = other.source.source_id in secondhand and primary.source.source_id not in secondhand
        all_day_end = primary.end if primary.all_day else None  # its own last day, before another's end fills in
        for f in ("description", "location_name", "address", "town", "lat", "lon", "image", "listing_image",
                  "price", "tickets", "end", "contest"):
            if f == "description" and retold:
                continue
            if getattr(primary, f) in (None, "") and getattr(other, f) not in (None, ""):
                setattr(primary, f, _end_for(primary, other) if f == "end" else getattr(other, f))
        if "stadio" in _place_stems(primary) and None not in (primary.lat, primary.lon, other.lat, other.lon) \
                and _at_town_centre(primary.lat, primary.lon) and "stadio" in _place_stems(other):
            primary.lat, primary.lon = other.lat, other.lon  # its name was not on the geocoder's map: no stadium is on the square
        if primary.all_day and not other.all_day:
            # Keep the primary's identity but adopt a real start time from a richer source. An all-day end is the last
            # day itself; timed, the event runs to the midnight after it (a fair of 18-20 December ended on the 20th
            # at 00:00, its Sunday lost, 21.12.2026), or to the timed source's own later end.
            # Not for one night: all day 31.12 to 1.01 and 22:00 is New Year's Eve, to 0:30 as the timed sources say, not
            # to the midnight after 1 January (21.12.2026).
            if all_day_end is not None and _one_night(primary.start, all_day_end, other.start):
                last = all_day_end.astimezone(TZ).date()
                ends = [o.end for o in cluster if not o.all_day and o.end and o.end > o.start
                        and o.day == other.day and o.end.astimezone(TZ).date() <= last]
                primary.end = max(ends) if ends else None
            elif all_day_end is not None:
                after = datetime.combine(all_day_end.astimezone(TZ).date() + timedelta(days=1), time(), tzinfo=TZ)
                primary.end = max(after, other.end) if other.end else after
            primary.start, primary.all_day = other.start, False
        elif _midnight(primary) and not other.all_day and not _midnight(other) and other.day == primary.day:
            primary.start = other.start  # a list's 00:00 for "no hour" (same_venue_day): the other source's hour
        if (other.description and primary.description and len(other.description) > 2 * len(primary.description)
                and primary.priority < OWN_PRIORITY and not retold):
            primary.description = other.description
        for c in other.categories:
            if c not in primary.categories and c != "inne":
                primary.categories.append(c)
        # Every source's pictures, its poster too (all of them matter: the gmina's article had the programme, the
        # organiser's the poster, 20.12.2026); the same poster from two sites is dropped by our copies (mirror.distinct).
        # Not a ticket shop's or a portal's poster (resellers): their crops of the organiser's poster passed as other
        # pictures, ten of one concert's (21.12.2026). It is the event's poster only when it has none (above).
        own = [] if other.source.source_id in resellers else [other.image]
        for img in [] if retold else [*own, *other.images]:
            if img and len(primary.images) < MAX_IMAGES \
                    and not any(same_picture(img, i) for i in [primary.image, *primary.images]):
                primary.images.append(img)
        primary.place_pictures += [p for p in other.place_pictures if p not in primary.place_pictures]
    majority_hour(primary, cluster)
    cats = primary.categories
    final = CONTESTS in cats and cats[0] != CONTESTS  # a contest's final (categorize.contest_final): "konkursy" last
    if "inne" in cats and any(c not in ("inne", CONTESTS) for c in cats):  # a final's lone "inne" stays before it
        cats.remove("inne")
    if final:
        cats.remove(CONTESTS)
        cats.append(CONTESTS)
    primary.categories = exclusive(primary.categories)  # a trip reported by a source that called it sport stays a trip
    refs: list[SourceRef] = []
    seen: set[str] = set()
    occurrences: set[tuple[str, str]] = set()
    for e in cluster:
        for r in e.all_sources():
            k = link_key(r.url)
            # One source's day-by-day pages of one event ("…/kupuj-lokalnie-na-swieta/2026-12-12/" and
            # "…/2026-12-13/" on it.tarnow) are one link: the first day's stays.
            occ = (r.source_id, OCCURRENCE_DATE.sub("", k))
            if k not in seen and occ in occurrences:
                continue
            occurrences.add(occ)
            if k not in seen:
                seen.add(k)
                refs.append(r)
                continue
            i = next(i for i, x in enumerate(refs) if link_key(x.url) == k)
            if len(r.url) < len(refs[i].url):
                # The same Facebook event linked twice: the short /events/<id>/ stays.
                refs[i] = replace(refs[i], url=r.url)
            if r.page and not refs[i].page:
                # The same Facebook event from the event search and from its Page's list: the one that knows the
                # Page gives it (its picture, fbpages.py), whichever came first.
                refs[i] = replace(refs[i], page=r.page)
    primary.sources = refs
    primary.in_main = any(e.in_main for e in cluster)
    primary.cancelled = primary.cancelled or any(e.cancelled and e.priority >= primary.priority for e in cluster)
    return primary


def join_placed(events: list[Event], secondhand: Set[str] = frozenset(), ai_titled: Set[str] = frozenset(),
                resellers: Set[str] = frozenset()) -> list[Event]:
    """same_venue_day once more, after the events' own pages were read (pipeline: enrich_images, assign_venues): an entry
    without an hour whose drawn venue came only from its page joins the one event there that day that shares its name.
    wrotatarnowa's "Koncert Sylwestrowy 2026 – De Mono" (its list: 31.12 00:00, no place; its page: the Rynek) stood
    beside the town's New Year's Eve (21.12.2026). Matching two events (two shows of one play), it joins neither.
    The event it joins keeps its UID and page."""
    by_day: dict = defaultdict(list)
    for e in events:
        by_day[ident_day(e)].append(e)
    gone: set[int] = set()
    for day_events in by_day.values():
        for e in day_events:
            if id(e) in gone or not (e.venue or e.address) or not (e.all_day or _midnight(e)):
                continue
            hosts = [h for h in day_events if h is not e and id(h) not in gone and same_venue_day(e, h)]
            if len(hosts) != 1:
                continue
            host = hosts[0]
            uid = host.uid
            log.info("joined at its venue: %r (%s) into %r", e.title[:40], e.source.source_id, host.title[:40])
            merged = merge([host, e], secondhand, ai_titled, resellers)
            merged.uid = uid
            gone.add(id(e) if merged is host else id(host))
    return [e for e in events if id(e) not in gone]


def member_key(e: Event) -> str:
    raw = f"{e.source.source_id}|{norm_url(e.source.url)}|{ident_day(e).isoformat()}|{norm_title(e.title)}"
    if not e.in_main:
        raw += f"|{e.start.astimezone(TZ):%H:%M}"  # a film's screenings on one day share title, page and day
    return hashlib.sha1(raw.encode()).hexdigest()


SAME_PAGE_DAYS = 7


def merge_same_page(events: list[Event], secondhand: Set[str] = frozenset(),
                    ai_titled: Set[str] = frozenset(),
        resellers: Set[str] = frozenset()) -> list[Event]:
    """Events from different sources whose own link is one event page are one event, even when their days
    differ: a weekly round-up ("Halo tu weekend") files the GKPS match under "Sobota (6 grudnia)", the event's
    own page (which the round-up links and the portal's event feed reads) says 5.12, 18:00. The higher
    priority keeps its date. A page one source gives to several events is a listing or an article, not an
    event's page, and is left alone."""
    per_source: dict[tuple[str, str], int] = defaultdict(int)
    by_page: dict[str, list[Event]] = defaultdict(list)
    for e in events:
        if e.in_main:
            k = link_key(e.source.url)
            per_source[(k, e.source.source_id)] += 1
            by_page[k].append(e)
    gone: set[int] = set()
    for k, group in by_page.items():
        group = [e for e in group if per_source[(k, e.source.source_id)] == 1]
        if len({e.source.source_id for e in group}) < 2:
            continue
        group.sort(key=lambda e: _rank(e, secondhand), reverse=True)
        head = group[0]
        members = [head] + [e for e in group[1:] if titles_match(head.title, e.title) and not prize_and_show(head, e)
                            and abs((e.start - head.start).days) <= SAME_PAGE_DAYS]
        if len(members) < 2:
            continue
        log.info("merged by event page: %s", " + ".join(f"{m.title[:40]!r} ({m.source.source_id})" for m in members))
        merge(members, secondhand, ai_titled, resellers)
        gone.update(id(m) for m in members[1:])
    return [e for e in events if id(e) not in gone]


def two_homes(xs: list[Event], ys: list[Event], homes: Set[str]) -> bool:
    """Would joining these put events of two places' own sources (homes: sources.yaml, own_place) in one event? Every
    parish has its Pasterka at midnight and its Lent retreat in the same week, some of them 300 m apart: two churches,
    whatever the titles, the hour and the distance say (24.12.2026). One event only when it is at one building."""
    def of(e: Event) -> set[str]:
        return {r.source_id for r in e.all_sources()} & homes
    return bool(homes) and any(
        ((hx := of(x)) and (hy := of(y)) and not hx & hy and not _one_building(x, y))
        or (bool(of(x)) != bool(of(y)) and _another_church(x, y)) for x in xs for y in ys)


_CHURCH = re.compile(r"\b(kosciol|kosciele|bazylik|katedr|sanktuari|kaplic|parafi)")
CHURCHES_KM = 0.3  # two pins of one church differ less


def _another_church(a: Event, b: Event) -> bool:
    """A parish's event and another source's at another church of the town: a parish's carol singing at 12:30 is not the
    boys' choir's concert in the cathedral, 1 km away, that a portal gave without its hour (30.12.2026). In the city
    only: a village's one church is pinned in two spots by two sources."""
    named = [unidecode(e.location_name or "").lower() for e in (a, b)]
    if not all(_CHURCH.search(n) for n in named) or norm_town(a.town) != "tarnow" or norm_town(b.town) != "tarnow" \
            or same_venue_text(a, b):
        return False
    if None in (a.lat, a.lon, b.lat, b.lon) or _at_town_centre(a.lat, a.lon) or _at_town_centre(b.lat, b.lon):
        return False
    return haversine_km(a.lat, a.lon, b.lat, b.lon) > CHURCHES_KM


def _one_building(a: Event, b: Event) -> bool:
    if same_venue_text(a, b):
        return True
    if None in (a.lat, a.lon, b.lat, b.lon) or _at_town_centre(a.lat, a.lon) or _at_town_centre(b.lat, b.lon):
        return False
    return haversine_km(a.lat, a.lon, b.lat, b.lon) <= SLOT_PLACE_KM


def _two_showings(xs: list[Event], ys: list[Event]) -> bool:
    """Would joining these clusters put two of one source's entries at different times in one event? kupbilecik
    sells "Kłam, kręć i klękaj" on 23.01 at 15:30 and at 18:30: two shows, even though an allevents entry with
    only the date matches both. A bare midnight (_midnight) is no showing: the list's "no hour"."""
    return any(
        x.source.source_id == y.source.source_id and not x.all_day and not y.all_day
        and not _midnight(x) and not _midnight(y)
        and abs((x.start - y.start).total_seconds()) > SLOT_TOLERANCE_MIN * 60
        for x in xs for y in ys
    )


def deduplicate(events: list[Event], uid_state: dict[str, str], secondhand: Set[str] = frozenset(),
                ai_titled: Set[str] = frozenset(),
        resellers: Set[str] = frozenset(), homes: Set[str] = frozenset()) -> list[Event]:
    """Returns merged events with stable UIDs. `uid_state` (member key → uid) is updated in place. secondhand: ids
    of sources that retell others' announcements (sources.yaml: secondhand), last in every merge. ai_titled: ids of
    sources whose titles the AI wrote from a text (their words' endings are corrected from a source's own title). homes:
    ids of sources that write of their own place only (two_homes)."""
    events = merge_same_page(events, secondhand, ai_titled, resellers)
    # A series' announcement and its numbered parts stay apart here: absorb_days gives the announcement to the first
    # part. Joined on the first part's day, by a title close enough ("Koncert finałowy uczestników Zimowej Akademii
    # Muzyki 2027" and "I Koncert Finałowy Zimowej Akademii Muzyki 2027", one hall at 19:00), the part was inside the
    # announcement and absorb_days gave both to the second part: the 22.01 concert was gone (23.12.2026).
    numbered = [e for e in events if _part_number(e.title)]
    apart = {frozenset((id(s), id(p))) for s in events if numbered and _first_last(s)[1] > _first_last(s)[0]
             for p in series_parts(s, numbered)}
    by_day: dict = defaultdict(list)
    for e in events:
        by_day[ident_day(e)].append(e)

    out: list[Event] = []
    for day_events in by_day.values():
        parent = list(range(len(day_events)))
        members_of: dict[int, list[Event]] = {i: [e] for i, e in enumerate(day_events)}

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        # Timed pairs first, so an entry without a time joins a cluster that is already formed and cannot bridge two.
        pairs = [(i, j) for i in range(len(day_events)) for j in range(i + 1, len(day_events))]
        pairs.sort(key=lambda p: day_events[p[0]].all_day or day_events[p[1]].all_day)
        for i, j in pairs:
            ri, rj = find(i), find(j)
            if ri != rj and not _two_showings(members_of[ri], members_of[rj]) \
                    and not any(frozenset((id(x), id(y))) in apart for x in members_of[ri] for y in members_of[rj]) \
                    and (same_event(day_events[i], day_events[j])
                         or same_notice_event(day_events[i], day_events[j])) \
                    and not two_homes(members_of[ri], members_of[rj], homes) \
                    and not two_places(members_of[ri], members_of[rj]):
                parent[rj] = ri
                members_of[ri] += members_of.pop(rj)

        clusters: dict[int, list[Event]] = defaultdict(list)
        for i, e in enumerate(day_events):
            clusters[find(i)].append(e)

        for members in clusters.values():
            keys = sorted(member_key(m) for m in members)
            merged = merge(members, secondhand, ai_titled, resellers)
            # Reuse a UID any member had before, so calendar apps update instead of duplicating.
            uid = next((uid_state[k] for k in keys if k in uid_state), None) or f"{keys[0][:24]}@tarnow-wydarzenia"
            for k in keys:
                uid_state[k] = uid
            merged.uid = uid
            out.append(merged)

    out = merge_spans(out, secondhand, ai_titled, resellers, homes)
    out = absorb_days(out, secondhand, ai_titled, resellers, homes)
    # Two clusters can claim the same old UID after a split; keep UIDs unique.
    seen: set[str] = set()
    for e in sorted(out, key=lambda e: (-e.priority, e.start)):
        if e.uid in seen:
            e.uid = hashlib.sha1((e.uid + e.title).encode()).hexdigest()[:24] + "@tarnow-wydarzenia"
        seen.add(e.uid)
    return sorted(out, key=lambda e: (e.start, e.title))


# ---- one production on several days: its performances share their pictures ----
PRODUCTION_MIN = 6  # characters of a normalised title that can name a production ("Koncert" alone is nothing)


def _place_key(e: Event) -> set[str]:
    return {w for w in norm_place(e.venue or e.location_name or "").split() if len(w) >= 4}


def share_productions(events: list[Event]) -> int:
    """Performances of one production on other days (one title, one town, one place or none named) share their
    pictures, and a title written in capitals takes another performance's spelling: a ticket shop's Saturday show of
    the theatre's "Księga lasu" came as "KSIĘGA LASU" with a 306×205 thumbnail while the theatre's own performances
    had the 799×1200 poster (21.12.2026). The picture first shown is then chosen by size (mirror.main_first).
    Returns the events that gained a picture."""
    groups: dict[tuple[str, str], list[Event]] = defaultdict(list)
    for e in events:
        key = norm_title(e.title)
        if len(key) >= PRODUCTION_MIN and any(len(w) >= 4 for w in key.split()) and e.town:
            groups[(key, norm_town(e.town) or "")].append(e)
    gained = 0
    for group in groups.values():
        if len(group) < 2:
            continue
        for e in group:
            mates = [o for o in group if o is not e and (not _place_key(e) or not _place_key(o)
                                                         or _place_key(e) & _place_key(o))]
            if not mates:
                continue
            if e.title.isupper():
                proper = next((o.title for o in mates if not o.title.isupper() and o.title.lower() == e.title.lower()),
                              None)
                e.title = proper or e.title
            before = len(e.images) + bool(e.image)
            for o in mates:
                for img in [o.image, *o.images]:
                    if img and len(e.images) < MAX_IMAGES and not any(same_picture(img, i) for i in [e.image, *e.images]):
                        if e.image:
                            e.images.append(img)
                        else:
                            e.image = img
                        if img in o.place_pictures and img not in e.place_pictures:
                            e.place_pictures.append(img)
            gained += len(e.images) + bool(e.image) > before
    return gained
