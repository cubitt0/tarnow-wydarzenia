"""Geocoding (OpenStreetMap Nominatim, cached forever) and the 50 km radius check."""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import threading
import time
from pathlib import Path

import httpx
from unidecode import unidecode

from .models import TARNOW_LAT, TARNOW_LON

log = logging.getLogger(__name__)

NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Nominatim policy: identify the application, max 1 request/second.
USER_AGENT = "tarnow-wydarzenia/0.1 (event aggregator; https://github.com/)"

# Towns that show up most often. Saves geocoder calls and makes the radius check work even
# for events that only say "Dębica". Values are town centres.
# Checked against OpenStreetMap 20.12.2026: nine were kilometres off (Żegocina 6 km west put its culture centre 51 km
# from Tarnów, past the radius: the organiser's own jarmark was dropped; Jodłówka-Wałki was 36 km off).
KNOWN_TOWNS: dict[str, tuple[float, float]] = {
    "tarnow": (50.0121, 20.9858),
    "debica": (50.0515, 21.4114),
    "brzesko": (49.9692, 20.6083),
    "bochnia": (49.9690, 20.4302),
    "dabrowa tarnowska": (50.1747, 20.9866),
    "tuchow": (49.8946, 21.0540),
    "ryglice": (49.8780, 21.1390),
    "zakliczyn": (49.8571, 20.8106),
    "ciezkowice": (49.7840, 20.9590),
    "wojnicz": (49.9573, 20.8380),
    "zabno": (50.1342, 20.8862),
    "radlow": (50.0810, 20.8460),
    "pilzno": (49.9800, 21.2900),
    "ropczyce": (50.0520, 21.6080),
    "gorlice": (49.6550, 21.1600),
    "biecz": (49.7350, 21.2630),
    "szczucin": (50.3090, 21.0750),
    "mielec": (50.2870, 21.4230),
    "zalipie": (50.2330, 20.8640),
    "skrzyszow": (49.9927, 21.0646),
    "lisia gora": (50.0803, 21.0349),
    "wierzchoslawice": (50.0275, 20.8593),
    "plesna": (49.9230, 20.9450),
    "gromnik": (49.8380, 20.9600),
    "nowy wisnicz": (49.9170, 20.4650),
    "lipnica murowana": (49.8620, 20.5220),
    "czchow": (49.8340, 20.6820),
    "bobowa": (49.7090, 20.9480),
    "szczurowa": (50.1290, 20.6200),
    "brzostek": (49.8800, 21.4100),
    "zabawa": (50.1208, 20.8229),
    "jodlowka-walki": (50.0544, 21.1413),
    "nowy sacz": (49.6175, 20.7153),
    "jaslo": (49.7450, 21.4720),
    "kasna dolna": (49.7819, 20.9441),
    "luslawice": (49.8621, 20.8233),
    "olesno": (50.2010, 20.9230),
    "luzna": (49.7200, 21.0480),
    "zegocina": (49.8041, 20.4179),
    "zyrakow": (50.0880, 21.3730),
    "grybow": (49.6240, 20.9480),
    "wola rzedzinska": (50.0372, 21.0644),
    "nieciecza": (50.1560, 20.8490),
    "solec-zdroj": (50.3630, 20.8880),
    "dabrowa tarnowska": (50.1747, 20.9866),
    # Another Szymbark, in Kashubia, is what the geocoder returns for the bare name: ours has the skansen.
    "szymbark": (49.6277, 21.1084),
}


# Proper spelling for towns that sources write without Polish letters ("Tarnow").
TOWN_NAMES = {norm: name for name in (
    "Tarnów", "Dębica", "Brzesko", "Bochnia", "Dąbrowa Tarnowska", "Tuchów", "Ryglice", "Zakliczyn", "Ciężkowice",
    "Wojnicz", "Żabno", "Radłów", "Pilzno", "Ropczyce", "Gorlice", "Biecz", "Szczucin", "Mielec", "Zalipie",
    "Skrzyszów", "Lisia Góra", "Wierzchosławice", "Pleśna", "Gromnik", "Nowy Wiśnicz", "Lipnica Murowana", "Czchów",
    "Bobowa", "Szczurowa", "Brzostek", "Nowy Sącz", "Jasło", "Lusławice", "Olesno", "Łużna", "Żegocina", "Żyraków",
    "Grybów", "Wola Rzędzińska", "Nieciecza", "Solec-Zdrój",
) for norm in [unidecode(name).lower()]}
# Villages at Tarnów's edge, some under 6 km from the Rynek: a place named "Zbylitowska Góra" is there, not in Tarnów
# (Facebook's KGW event, 14.12.2026). Written out whole only: no stems for town_named() ("Tarnowiec" would take
# "w Tarnowie"); not Zawada, Błonie or Biała (a surname, a meadow, a colour).
EDGE_VILLAGES = ("Zbylitowska Góra", "Koszyce Małe", "Koszyce Wielkie", "Zgłobice", "Tarnowiec", "Łękawka", "Nowodworze",
                 "Poręba Radlna", "Radlna", "Bogumiłowice", "Łętowice", "Stare Żukowice")
_LOCAL_TOWNS = list(TOWN_NAMES.values())
TOWN_NAMES.update({unidecode(name).lower(): name for name in EDGE_VILLAGES})


def canonical_town(town: str | None) -> str | None:
    return TOWN_NAMES.get(norm_town(town) or "", town)


_TOWN_RX = re.compile(r"\b(" + "|".join(sorted(map(re.escape, TOWN_NAMES), key=len, reverse=True)) + r")\b")


def town_in_text(text: str | None) -> str | None:
    """First known town written in an address ("ul. Kopernika 18d, Brzesko" → "Brzesko").
    Word-bounded, so street names like "ul. Dębicka" or "Krakowska" do not count."""
    m = _TOWN_RX.search(unidecode(text or "").lower())
    return TOWN_NAMES[m.group(1)] if m else None


# Cities beyond the radius that event texts name ("w Nowohuckim Centrum Kultury w Krakowie"): an event placed there
# is dropped as too far instead of landing in the source's town.
FAR_CITIES = ("Kraków", "Rzeszów", "Katowice", "Warszawa", "Kielce", "Nowy Targ", "Zakopane", "Wieliczka", "Limanowa",
              "Częstochowa", "Lublin", "Wrocław", "Łódź", "Poznań", "Gdańsk")


def _inflected(name: str) -> re.Pattern:
    """Every word of a town's name cut to its stem, so "Rynek Brzeski", "w Lisiej Górze", "w Nowym Sączu" and
    "Tarnowie" count. Stems are at most five letters and drop the last one ("brzesko" → "brzes", "lisia" → "lisi")."""
    words = unidecode(name).lower().split()
    return re.compile(r"\b" + r"\w*\s+".join(re.escape(w[:max(3, min(5, len(w) - 1))]) for w in words) + r"\w*")


# Parts of Tarnów that event titles name instead of the city ("Kino Mikołajkowe z Radą Osiedla Gumniska").
TARNOW_DISTRICTS = ("Mościce", "Gumniska", "Zabłocie", "Klikowa", "Rzędzin", "Grabówka", "Strusina")  # not Krzyż: "Droga Krzyżowa"

_INFLECTED = [*((n, _inflected(n)) for n in sorted(_LOCAL_TOWNS, key=len, reverse=True)),
              *(("Tarnów", _inflected(d)) for d in TARNOW_DISTRICTS)]
_FAR_INFLECTED = [(n, _inflected(n)) for n in FAR_CITIES]


def town_named(text: str | None) -> str | None:
    """The town an event's title or text names in any grammatical form (local towns first, then far cities).
    For sources that give no place at all (rdn.pl's events: a poster, a title and a date)."""
    return next(_towns_named(text), None)


def towns_named(text: str | None) -> set[str]:
    """Every town the text names (an article on a road from Tarnów to Skrzyszów names both)."""
    return set(_towns_named(text))


def _towns_named(text: str | None):
    t = unidecode(text or "").lower()
    for far, table in ((False, _INFLECTED), (True, _FAR_INFLECTED)):
        for name, rx in table:
            for m in rx.finditer(t):
                if _STREET_BEFORE.search(t[max(0, m.start() - 8):m.start()]):
                    continue  # "ul. Krakowska 2", "ul. Tarnowska": a street, not the town
                if far and re.search(r"(sk|ck)(i|a|ie|iego|iej|im|ich|imi|iemu|ą)$", m.group(0)):
                    continue  # "krakowski", "Rzeszowska": an adjective; only the city itself is far ("w Gdańsku")
                yield name
                break


_STREET_BEFORE = re.compile(r"\b(ul|ulica|ulicy|al|aleja|alei|os|osiedle)\.?\s*$")


def nearest_town(lat: float, lon: float, max_km: float = 10.0) -> str | None:
    best = min(KNOWN_TOWNS.items(), key=lambda kv: haversine_km(lat, lon, *kv[1]))
    return TOWN_NAMES.get(best[0], best[0].title()) if haversine_km(lat, lon, *best[1]) <= max_km else None


def correct_tarnow(town: str | None, place_text: str | None) -> str | None:
    """Aggregators (allevents) stamp their whole city listing with "Tarnów" even for events in
    Brzesko or Nowy Sącz. If the address names another town and not Tarnów, that town wins."""
    if norm_town(town) != "tarnow":
        return town
    named = town_in_text(place_text)
    if named and named != "Tarnów":
        return named
    return postal_town(place_text) or town


_POSTAL = re.compile(r"\b(\d{2}-\d{3})\s+([A-ZĄĆĘŁŃÓŚŹŻ][\w-]+(?:\s+[A-ZĄĆĘŁŃÓŚŹŻ][\w-]+){0,2})")


def postal_town(text: str | None) -> str | None:
    """The town a postal address names, when it is not Tarnów's: "ul. Kuśnierska 6, 82-300 Elbląg" (a Tarnów gallery's
    list of its exhibitions, one of them shown in Elbląg, was published as in Tarnów, 30.12.2026). Any town, also one
    we do not know. None when Tarnów's own code (33-1xx) is there too: the address of the organiser or of a post
    office's village."""
    found = [(code, name.removesuffix(" Polska")) for code, name in _POSTAL.findall(text or "")]
    if not found or any(code.startswith("33-1") or norm_town(name) == "tarnow" for code, name in found):
        return None
    return found[0][1]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def distance_from_tarnow(lat: float, lon: float) -> float:
    return haversine_km(TARNOW_LAT, TARNOW_LON, lat, lon)


# Venues Nominatim misses or misplaces, matched by name: "Dąbrowskiego 7" is also an estate named after
# Henryk Dąbrowski 1.8 km away, while the cellar is on Jarosława Dąbrowskiego by the old town. One pin per
# venue also lets same_slot merge its event as reported by several sources.
#
# The city library's branches too: its events name only "Filia nr 12", which Nominatim places at another
# branch (nr 12 at Starodąbrowska, where nr 13 is), so the knitting club at Klikowska merged with nr 13's
# Hillar evening (10.12.2026). Addresses from biblioteka.tarnow.pl/dzialy-i-filie.
VENUES: list[tuple[re.Pattern, tuple[float, float], str | None]] = [
    (re.compile(p), pt, address) for p, pt, address in (
        (r"piwnica pod gwiazdami", (50.0120, 20.9928), None),
        (r"pasaz odkryc", (50.0123, 20.9877), None),
        (r"najmniejsz\w* scen\w* swiata", (50.0121, 20.9887), None),
        (r"dom\w*\s+ku(ltury)?\b.*westerplatte|dk westerplatte", (50.0273, 21.0087), None),
        (r"\bfili[ai] nr 1\b", (50.00876, 21.00050), "ul. Gumniska 28"),
        (r"\bfili[ai] nr 2\b", (50.02222, 21.01328), "os. Zielone 3a"),
        (r"\bfili[ai] nr 5\b|\bbajdy 27\b", (50.03342, 20.96193), "ul. Ks. Wojciecha Bajdy 27"),
        (r"\bfili[ai] nr 8\b", (50.00941, 20.92585), "ul. Traugutta 1"),
        (r"\bfili[ai] nr 9\b", (50.05535, 20.99018), "ul. Krzyska 116"),
        (r"\bfili[ai] nr 12\b", (50.01651, 20.97773), "ul. Klikowska 6"),
        (r"\bfili[ai] nr 13\b", (50.01426, 20.99544), "ul. Starodąbrowska 4"),
        (r"\bfili[ai] nr 14\b", (50.01715, 21.00354), "os. Niepodległości 1"),
        (r"\bfili[ai] nr 17\b", (50.02734, 21.00869), "ul. Westerplatte 8A"),
        (r"\bfili[ai] nr 18\b", (50.02240, 20.97670), "ul. Romanowicza 38B"),
        (r"\bczytelni\w* (czasopism|naukow|glown)|centrum wiedzy o tarnowie|\bkrakowska 4\b",
         (50.01144, 20.98432), "ul. Krakowska 4"),
        (r"wypozyczalni\w* dla doroslych|\bstaszica 6\b", (50.01205, 20.98323), "ul. Staszica 6"),
        # The library's gallery in its main seat: its own site names only "Galeria Niebieska", which Nominatim
        # does not know, so the opening stayed at the town's centre and apart from the portals' copy (14.12.2026).
        (r"\bgaleri\w* niebiesk", (50.01144, 20.98432), "ul. Krakowska 4"),
        # PTTK's trips leave from here: Nominatim knows neither name.
        (r"\bstar\w* kaplanowk", (50.02691, 20.99693), "al. Matki Bożej Fatimskiej"),
        (r"\bsal\w* lustrzan", (50.01322, 20.98600), "ul. Wałowa 10"),
    )
]

# Names the known places go by in a sentence ("w Sali Lustrzanej w Tarnowie"), for pages that name the place
# only in their prose: the regex of VENUES above, the name shown.
PLACE_NAMES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bsal\w* lustrzan"), "Sala Lustrzana"),
    (re.compile(r"\bstar\w* kaplanowk"), "Stara Kapłanówka"),
]


def _place_key(name: str | None) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", unidecode(name or "").lower()).split())


def known_place(name: str | None) -> tuple[tuple[float, float], str | None] | None:
    """(point, address) of a Tarnów place Nominatim misses or misplaces, by its name."""
    key = _place_key(name)
    return next(((pt, address) for rx, pt, address in VENUES if rx.search(key)), None) if key else None


def venue_point(name: str | None) -> tuple[float, float] | None:
    hit = known_place(name)
    return hit[0] if hit else None


def place_named(text: str | None) -> str | None:
    """A known Tarnów place a sentence names ("…zaplanowano na 10 grudnia w Sali Lustrzanej w Tarnowie")."""
    key = _place_key(text)
    return next((name for rx, name in PLACE_NAMES if rx.search(key)), None) if key else None


_STREET_PREFIX = re.compile(r"\bul(?:ica\b|\.)\s*", re.I)
_PAREN_NOTE = re.compile(r"\s*\([^)]*\)")


def clean_address(q: str) -> str:
    """Nominatim finds nothing for "ul. Krakowska 4, Tarnów" but finds "Krakowska 4, Tarnów"; notes
    like "(parter)" break it too. "pl.", "al.", "os." and "ks." are understood and stay."""
    q = _PAREN_NOTE.sub("", q)
    q = _STREET_PREFIX.sub("", q)
    return " ".join(q.split()).strip(" ,")


def norm_town(town: str | None) -> str | None:
    if not town:
        return None
    return unidecode(town).lower().strip()


NEAR = "near2|"  # cache key prefix of an answer chosen as the nearest of the likely ones (Geocoder.query)
NEAR_BEFORE = "near|"  # the first such answers (21.12.2026 evening): the nearest of all, a capital lost to a hamlet
LIKELY = 0.6  # of the most important answer's importance: a namesake village is as likely, a hamlet "Warszawa" not
RECHECK_KM = 50  # an earlier single answer farther than this is asked again
# Around Tarnów, past the radius: Nominatim ranks places in it first (bounded=0: others still come).
VIEWBOX = "19.9,50.6,22.1,49.4"
CITY_BOX = "20.88,50.08,21.09,49.95"  # Tarnów alone
TOWN_KM = 15  # an answer this far from the known town the query names is a namesake elsewhere


def nearest_hit(q: str, hits: list[tuple[float, float]], importance: list[float] | None = None) -> tuple[float, float] | None:
    """Of Nominatim's likely answers (importance at least LIKELY of the top one's), the nearest to Tarnów: of the
    villages called Olszyny the one by Tarnów, of "Warszawa" the capital, not a hamlet of that name 32 km away
    (21.12.2026). When the query ends with a town we know ("…, Tarnów") and the answer is far from it, the town
    itself: "ul. Józefa Bema, Tarnów" is in Tarnów, whatever else shares the name."""
    if not hits:
        return None
    if importance and len(importance) == len(hits):
        top = max(importance)
        hits = [h for h, i in zip(hits, importance) if i >= LIKELY * top] or hits
    best = min(hits, key=lambda p: distance_from_tarnow(*p))
    for part in reversed([p.strip() for p in q.split(",") if p.strip()]):
        centre = KNOWN_TOWNS.get(norm_town(part) or "")
        if centre:
            return centre if haversine_km(*best, *centre) > TOWN_KM else best
    return best


def in_poland(lat: float, lon: float) -> bool:
    """A pin inside Poland's frame: a page's coordinates of a Tarnow in Germany are not ours (21.12.2026)."""
    return 49.0 <= lat <= 54.9 and 14.1 <= lon <= 24.2


class Geocoder:
    def __init__(self, cache_dir: Path, online: bool = True):
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(cache_dir / "geocode.sqlite", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS geo (q TEXT PRIMARY KEY, result TEXT)")
        self.online = online
        self._lock = threading.Lock()
        self._last = 0.0
        self.lookups = 0

    def town(self, town: str | None) -> tuple[float, float] | None:
        key = norm_town(town)
        if not key:
            return None
        if key in KNOWN_TOWNS:
            return KNOWN_TOWNS[key]
        return self.query(f"{town}, Polska")

    def named(self, name: str) -> list[dict] | None:
        """All Nominatim knows under this name in and around Tarnów, its order: [{"n": name, "k": its kind (place, leisure,
        highway…), "at": [lat, lon]}]. For one who must tell an estate from the street of the same name. None: no answer now."""
        key = "named|" + " ".join(name.split()).lower()
        with self._lock:
            row = self.db.execute("SELECT result FROM geo WHERE q = ?", (key,)).fetchone()
            if row is not None:
                return json.loads(row[0])
            if not self.online:
                return None
            wait = 1.1 - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.lookups += 1
            try:
                resp = httpx.get(NOMINATIM, params={"q": f"{name}, Tarnów", "format": "jsonv2", "limit": 10, "countrycodes": "pl", "viewbox": CITY_BOX, "bounded": 1},
                                 headers={"User-Agent": USER_AGENT, "Accept-Language": "pl"}, timeout=20)
                resp.raise_for_status()
                hits = [{"n": h.get("name") or "", "k": h.get("category") or "", "at": [float(h["lat"]), float(h["lon"])]} for h in resp.json()]
            except (httpx.HTTPError, ValueError, KeyError) as e:
                log.info("geocode failed for %r: %s", name, e)
                return None
            self.db.execute("INSERT OR REPLACE INTO geo VALUES (?, ?)", (key, json.dumps(hits, ensure_ascii=False)))
            self.db.commit()
            return hits

    def query(self, q: str) -> tuple[float, float] | None:
        q = clean_address(q)
        with self._lock:
            # NEAR: the answer chosen as the nearest of many. An earlier answer (one result anywhere in Poland) that is
            # past the radius is asked once more: a village's name alone found a namesake hundreds of km away
            # ("Olszyny, Polska" 476 km, "Trzciana, Polska" 76 km, 21.12.2026).
            row = self.db.execute("SELECT result FROM geo WHERE q = ?", (NEAR + q,)).fetchone()
            if row is not None:
                res = json.loads(row[0])
                return tuple(res) if res else None
            row = self.db.execute("SELECT result FROM geo WHERE q = ?", (q,)).fetchone()
            old = (tuple(json.loads(row[0])) if json.loads(row[0]) else None) if row is not None else None
            chosen_before = self.db.execute("SELECT 1 FROM geo WHERE q = ?", (NEAR_BEFORE + q,)).fetchone()
            if row is not None and not chosen_before and (old is None or distance_from_tarnow(*old) <= RECHECK_KM):
                return old
            if not self.online:
                return old
            wait = 1.1 - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.lookups += 1
            try:
                resp = httpx.get(
                    NOMINATIM,
                    params={"q": q, "format": "jsonv2", "limit": 10, "countrycodes": "pl", "viewbox": VIEWBOX,
                            "bounded": 0},
                    headers={"User-Agent": USER_AGENT, "Accept-Language": "pl"},
                    timeout=20,
                )
                resp.raise_for_status()
                hits = resp.json()
            except (httpx.HTTPError, ValueError) as e:
                log.info("geocode failed for %r: %s", q, e)
                return old  # not cached: retry on the next run
            res = nearest_hit(q, [(float(h["lat"]), float(h["lon"])) for h in hits],
                              [float(h.get("importance") or 0) for h in hits])
            if old is not None and res != old:
                log.info("geocode %r: %.0f km from Tarnów, not %.0f", q, distance_from_tarnow(*res) if res else -1,
                         distance_from_tarnow(*old))
            self.db.execute("INSERT OR REPLACE INTO geo VALUES (?, ?)", (NEAR + q, json.dumps(res)))
            self.db.execute("INSERT OR REPLACE INTO geo VALUES (?, ?)", (q, json.dumps(res)))
            self.db.commit()
            return res
