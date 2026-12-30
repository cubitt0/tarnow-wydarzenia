"""Lines on the map for the Informacje section: a stretch of a street cut out of OpenStreetMap between the places the
texts name ("Krakowska od Krasińskiego do Narutowicza", "Lwowska od Szarej do granicy miasta"), or one point (a
junction, a roundabout).

The AI only names the streets; the geometry is OpenStreetMap's. A stretch whose street or ends cannot be found is
left out (the caller falls back to a point and says so in the report), never guessed.
"""

from __future__ import annotations

import collections
import hashlib
import heapq
import json
import logging
import math
import re
import time
from pathlib import Path

import httpx
from unidecode import unidecode

log = logging.getLogger(__name__)

OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter")
USER_AGENT = "tarnow-wydarzenia/0.1 (road works map; https://tarnow-wydarzenia.pl/)"
FRESH_DAYS = 30  # streets change slowly: an answer is asked again after a month
STALE_DAYS = 120  # a mirror whose data is older than this is not trusted
MAX_BETWEEN_M = 8000  # a road drawn from village to village only this long
EDGE_WORDS = ("granica miasta", "granicy miasta", "granica", "koniec miasta")
# "rondo", "skrzyżowanie" with no name: no place of its own (a geocoder or a name search finds some other town's roundabout,
# Owintar's "Sikorskiego od Mościckiego do ronda" drawn to Rondo Fieldorfa); it is where the work's streets meet
_JUNCTION = re.compile(r"(?i)^\s*(?:(?:nowe|nowego|nowym|tymczasowe|tymczasowego|tymczasowym|turbinowe|turbinowego|"
                       r"duże|dużego|budowane|budowanego|przebudowywane|przebudowywanego)\s+)*"
                       r"(?:rond\w*|skrzyżowani\w*|węz\w*)(?:\s+(?:turbinow\w*|tymczasow\w*|budowan\w*))?\s*$")


def is_junction_word(said: str | None) -> bool:
    """A roundabout or junction said without its name ("rondo", "skrzyżowania", "tymczasowe rondo")."""
    return bool(said and _JUNCTION.match(said))


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", unidecode(name or "").lower()).strip()


REF = re.compile(r"\b(\d{3,4}\s?[A-Z])\b")  # a numbered road: powiat "1390K", voivodeship roads have 3 digits


def ref_of(said: str | None) -> str | None:
    m = REF.search(said or "")
    return m.group(1).replace(" ", "") if m else None


_CASES = re.compile(r"(?i)(?<=[skcd]k)(?:a|iej)$|(?<=[^k\W]n)(?:a|ej)$")


def other_case(said: str | None) -> str | None:
    """"ul. Fatimska" → "ul. Fatimskiej" and back: OpenStreetMap has "Aleja Matki Bożej Fatimskiej", the notice said "ul. Fatimska"."""
    if not said or not (m := _CASES.search(said.strip())):
        return None
    s = said.strip()
    return s[:m.start()] + ("a" if m[0].lower() != "a" else "iej" if s[m.start() - 1].lower() == "k" else "ej")


def way_matches(tags: dict, said: str) -> bool:
    """The way is the street said: by its name, or by its number ("droga powiatowa nr 1390K" is ref 1390K)."""
    ref = ref_of(said)
    if ref and ref in (tags.get("ref") or "").replace(" ", "").split(";"):
        return True
    return name_matches(tags.get("name", ""), said)


def name_matches(osm: str, said: str) -> bool:
    """"Krasińskiego" is OSM's "Zygmunta Krasińskiego", "Bema" its "Generała Józefa Bema", "rondo Zesłańców Sybiru"
    its "Rondo Zesłańców Sybiru". Whole words only: "Krakowska" is not "Krakowskiej Wsi"."""
    a, b = _key(osm), _key(said)
    if not a or not b:
        return False
    b = re.sub(r"^(ul|ulica|al|aleja|aleje|pl|plac|os|osiedle) ", "", b)
    if (c := other_case(b)) and a.endswith(" " + c):  # of a longer name only: "Krakowska" and "Krakowskiej" alone are not asked
        return True
    return a == b or a.endswith(" " + b) or b.endswith(" " + a) or f" {b} " in f" {a} "


class Streets:
    """Overpass answers kept in the cache (cache/informacje/osm/), one per question."""

    def __init__(self, cache_dir: Path):
        self.dir = cache_dir / "informacje" / "osm"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.asked = 0

    def _query(self, q: str) -> dict | None:
        f = self.dir / (hashlib.sha1(q.encode()).hexdigest()[:16] + ".json")
        try:
            kept = json.loads(f.read_text())
            if time.time() - kept["t"] < FRESH_DAYS * 86400:
                return kept["data"]
        except (OSError, ValueError, KeyError):
            kept = None
        for attempt, url in ((a, u) for a in range(3) for u in OVERPASS):  # busy servers answer 502/504 for a while
            if attempt:
                time.sleep(10 * attempt)
            try:
                resp = httpx.post(url, data={"data": q}, headers={"User-Agent": USER_AGENT}, timeout=120)
                resp.raise_for_status()
                data = resp.json()
            except (httpx.HTTPError, ValueError) as e:
                log.info("informacje: overpass %s: %s", url, str(e)[:120])
                continue
            base = (data.get("osm3s") or {}).get("timestamp_osm_base", "")
            if base and base[:10] < time.strftime("%Y-%m-%d", time.gmtime(time.time() - STALE_DAYS * 86400)):
                log.info("informacje: overpass %s gives data of %s, too old", url, base[:10])
                continue
            self.asked += 1
            f.write_text(json.dumps({"t": time.time(), "data": data}))
            time.sleep(1)
            return data
        return kept["data"] if kept else None

    def ways(self, names: list[str], lat: float, lon: float, radius: int) -> list[dict]:
        """Highways (with their geometry) whose names match any of the names, within radius metres of a point."""
        # OSM's names keep their Polish letters: the last word as written ("Krasińskiego"), any case; numbered roads by ref
        refs = sorted({r for n in names if (r := ref_of(n))})
        words = sorted({w for n in names if not ref_of(n)
                        for w in [re.sub(r"[^\w-]", "", (n or "").split()[-1] if (n or "").split() else "")] if len(w) > 2})
        if not words and not refs:
            return []
        parts = []
        if words:
            parts.append(f'way[highway][name~"({"|".join(re.escape(w) for w in words)})",i](around:{radius},{lat:.5f},{lon:.5f});')
        if refs:
            parts.append(f'way[highway][ref~"({"|".join(refs)})"](around:{radius},{lat:.5f},{lon:.5f});')
        q = f'[out:json][timeout:90];({"".join(parts)});out geom;'
        data = self._query(q) or {}
        return [w for w in data.get("elements", []) if w.get("type") == "way" and w.get("geometry")]

    def roads(self, south: float, west: float, north: float, east: float) -> list[dict]:
        """The roads a car takes between villages, in a box (for a numbered road OSM does not number)."""
        q = (f'[out:json][timeout:90];way[highway~"^(primary|secondary|tertiary|unclassified|residential)$"]'
             f'({south:.4f},{west:.4f},{north:.4f},{east:.4f});out geom;')
        data = self._query(q) or {}
        return [w for w in data.get("elements", []) if w.get("type") == "way" and w.get("geometry")]

    def boundary(self, town: str) -> list[list[tuple[float, float]]]:
        """The town's administrative border as rings of (lat, lon)."""
        q = (f'[out:json][timeout:90];relation[boundary=administrative][name="{town}"][admin_level~"^(6|7|8)$"];out geom;')
        data = self._query(q) or {}
        rings = []
        for rel in data.get("elements", []):
            for m in rel.get("members", []):
                if m.get("role") == "outer" and m.get("geometry"):
                    rings.append([(g["lat"], g["lon"]) for g in m["geometry"]])
            if rings:
                break
        return rings


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


class Net:
    """The ways of one question as a graph of OSM nodes."""

    def __init__(self, ways: list[dict]):
        self.ways = ways
        self.coord: dict[int, tuple[float, float]] = {}
        for w in ways:
            for n, g in zip(w["nodes"], w["geometry"]):
                self.coord[n] = (g["lat"], g["lon"])

    def named(self, said: str) -> list[dict]:
        return [w for w in self.ways if way_matches(w.get("tags", {}), said)]

    def nodes(self, ways: list[dict]) -> set[int]:
        return {n for w in ways for n in w["nodes"]}

    def path(self, ways: list[dict], start: set[int], end: set[int], others_cost: float = 0) -> list[int] | None:
        """The shortest path from any start node to any end node along the ways (others_cost > 0: also along the
        rest of the net, that many times dearer, for a stretch that leaves its street for a few metres)."""
        own = {id(w) for w in ways}
        g: dict[int, list[tuple[int, float]]] = collections.defaultdict(list)
        for w in self.ways if others_cost else ways:
            f = 1 if id(w) in own else others_cost
            for a, b in zip(w["nodes"], w["nodes"][1:]):
                d = _dist(self.coord[a], self.coord[b]) * f
                g[a].append((b, d))
                g[b].append((a, d))
        best: tuple[float, list[int]] | None = None
        for s in start:
            dist = {s: 0.0}
            prev: dict[int, int] = {}
            pq = [(0.0, s)]
            while pq:
                d, u = heapq.heappop(pq)
                if best and d >= best[0]:
                    break
                if u in end:
                    p = [u]
                    while p[-1] != s:
                        p.append(prev[p[-1]])
                    best = (d, p[::-1])
                    break
                if d > dist.get(u, 1e18):
                    continue
                for v, w in g[u]:
                    if d + w < dist.get(v, 1e18):
                        dist[v] = d + w
                        prev[v] = u
                        heapq.heappush(pq, (d + w, v))
        return best[1] if best else None


def _dijkstra(g: dict, start: set[int], end: set[int]) -> list[int] | None:
    best: tuple[float, list[int]] | None = None
    for s in start:
        dist, prev, pq = {s: 0.0}, {}, [(0.0, s)]
        while pq:
            d, u = heapq.heappop(pq)
            if best and d >= best[0]:
                break
            if u in end:
                p = [u]
                while p[-1] != s:
                    p.append(prev[p[-1]])
                best = (d, p[::-1])
                break
            if d > dist.get(u, 1e18):
                continue
            for v, w in g[u]:
                if d + w < dist.get(v, 1e18):
                    dist[v], prev[v] = d + w, u
                    heapq.heappush(pq, (d + w, v))
    return best[1] if best else None


def _inside(pt: tuple[float, float], ring: list[tuple[float, float]]) -> bool:
    y, x = pt
    inside = False
    for (y1, x1), (y2, x2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


class Resolver:
    """A work's places on its town's streets: one question to OpenStreetMap for every name the work mentions."""

    def __init__(self, streets: Streets, town: str, lat: float, lon: float, names: list[str], radius: int = 6000,
                 place=None, hub: list[str] | None = None):
        self.streets, self.town, self.lat, self.lon, self.radius = streets, town, lat, lon, radius
        self.place = place  # name → [lon, lat] for an end that is no street (a village), or None
        # the streets the work's place names ("Krakowska / Narutowicza / Sikorskiego"): where they meet is its "rondo"
        self.hub = [h for h in hub or [] if h and not is_junction_word(h) and not ref_of(h)]
        self.names = sorted({n for n in [*names, *self.hub] if n and not is_junction_word(n)
                             and not any(w in n.lower() for w in EDGE_WORDS)})
        self._the_net: Net | None = None

    def _net(self, names: list[str]) -> Net:
        names = [n for n in names if n and not is_junction_word(n) and not any(w in n.lower() for w in EDGE_WORDS)]
        if any(n not in self.names for n in names):
            self.names = sorted(set(self.names) | set(names))
            self._the_net = None
        if self._the_net is None:
            ways = self.streets.ways(self.names, self.lat, self.lon, self.radius)
            # a street no way is named like: once more in the other case, a question of its own (the first one's answer is kept for a month)
            again = sorted({c for n in self.names if (c := other_case(n)) and not any(way_matches(w.get("tags", {}), n) for w in ways)})
            if again:
                ways += self.streets.ways(again, self.lat, self.lon, self.radius)
            self._the_net = Net(ways)
        return self._the_net

    def _ends(self, net: Net, street: list[dict], said: str | None) -> set[int] | None:
        """The nodes where the street meets the place said: a cross street, a roundabout, the town's border."""
        if not said:
            return None
        sn = net.nodes(street)
        if is_junction_word(said):
            return self._hub(net, street)
        if any(w in said.lower() for w in EDGE_WORDS):
            rings = self.streets.boundary(self.town)
            if not rings:
                return None
            out = [n for n in sn if not any(_inside(net.coord[n], r) for r in rings)]
            inside = [n for n in sn if n not in out]
            if not inside:
                return None
            # the node inside the town nearest to where the street leaves it
            if out:
                return {min(inside, key=lambda n: min(_dist(net.coord[n], net.coord[o]) for o in out))}
            return {max(inside, key=lambda n: _dist(net.coord[n], (self.lat, self.lon)))}
        cross = net.nodes(net.named(said)) - set()
        both = sn & cross
        if both:
            return both
        if cross:  # they come near but share no node (a dual carriageway, a roundabout drawn apart): the closest
            a = min(sn, key=lambda n: min(_dist(net.coord[n], net.coord[m]) for m in cross))
            if min(_dist(net.coord[a], net.coord[m]) for m in cross) < 60:
                return {a}
        if self.place and (p := self.place(said)):  # a village: the street's node nearest to it
            a = min(sn, key=lambda n: _dist(net.coord[n], (p[1], p[0])))
            if _dist(net.coord[a], (p[1], p[0])) < 1500:
                return {a}
        return None

    def _hub(self, net: Net, street: list[dict]) -> set[int] | None:
        """The street's node where most of the work's other streets meet it (shared, or within 60 m: a roundabout
        drawn apart): the "rondo" of "Sikorskiego od Mościckiego do ronda" at Krakowska / Narutowicza."""
        sn, own = net.nodes(street), {id(w) for w in street}
        votes: collections.Counter = collections.Counter()
        for h in self.hub:
            ways = [w for w in net.named(h) if id(w) not in own]
            cross = net.nodes(ways) - sn
            if not ways:
                continue
            both = sn & net.nodes(ways)
            near = both or {n for n in sn if cross and min(_dist(net.coord[n], net.coord[m]) for m in cross) < 60}
            for n in near:
                votes[n] += 1
        if not votes:
            return None
        top = max(votes.values())
        best = [n for n, v in votes.items() if v == top]
        # several nodes as good: the one nearest to all of them (the middle of the junction)
        mid = (sum(net.coord[n][0] for n in best) / len(best), sum(net.coord[n][1] for n in best) / len(best))
        return {min(best, key=lambda n: _dist(net.coord[n], mid))}

    def stretch(self, street: str, frm: str | None, to: str | None) -> list[list[float]] | None:
        """[[lon, lat], ...] of the street between two places; None when the street or an end is not found."""
        names = [street] + [p for p in (frm, to) if p and not any(w in p.lower() for w in EDGE_WORDS)]
        net = self._net(names)
        ways = net.named(street)
        if not ways:
            return None
        a, b = self._ends(net, ways, frm), self._ends(net, ways, to)
        if not a or not b:
            return None
        p = net.path(ways, a, b) or net.path(ways, a, b, others_cost=6)
        if not p or len(p) < 2:
            return None
        return [[round(net.coord[n][1], 6), round(net.coord[n][0], 6)] for n in p]

    CLASS_COST = {"primary": 1.0, "secondary": 1.0, "tertiary": 1.1, "unclassified": 1.3, "residential": 1.7}

    def between(self, frm: str, to: str) -> list[list[float]] | None:
        """[[lon, lat], ...] by road from one place (a village) to another: the way a numbered road OSM does not number
        most likely runs. Approximate: the caller says so."""
        if not self.place or is_junction_word(frm) or is_junction_word(to):
            return None
        a, b = self.place(frm), self.place(to)
        if not a or not b:
            return None
        pad = 0.02
        ways = self.streets.roads(min(a[1], b[1]) - pad, min(a[0], b[0]) - pad, max(a[1], b[1]) + pad, max(a[0], b[0]) + pad)
        if not ways:
            return None
        net = Net(ways)
        near = lambda p: {min(net.coord, key=lambda n: _dist(net.coord[n], (p[1], p[0])))}
        start, end = near(a), near(b)
        g: dict[int, list[tuple[int, float]]] = collections.defaultdict(list)
        for w in ways:
            f = self.CLASS_COST.get(w.get("tags", {}).get("highway"), 2.0)
            for x, y in zip(w["nodes"], w["nodes"][1:]):
                d = _dist(net.coord[x], net.coord[y]) * f
                g[x].append((y, d))
                g[y].append((x, d))
        p = _dijkstra(g, start, end)
        if not p or len(p) < 2:
            return None
        length = sum(_dist(net.coord[x], net.coord[y]) for x, y in zip(p, p[1:]))
        if length > MAX_BETWEEN_M:  # a long road between two villages: where it is closed is not known, a point says so
            return None
        return [[round(net.coord[n][1], 6), round(net.coord[n][0], 6)] for n in p]

    WHOLE_MAX_M = 4000  # a whole street longer than this is a same-named one elsewhere joined in: not drawn whole

    def whole(self, street: str) -> list[list[float]] | None:
        """[[lon, lat], ...] of the whole street, end to end (a work on "ul. Batorego" with no stretch said)."""
        net = self._net([street])
        ways = net.named(street)
        if not ways:
            return None
        ns = list(net.nodes(ways))
        mid = (sum(net.coord[n][0] for n in ns) / len(ns), sum(net.coord[n][1] for n in ns) / len(ns))
        a = max(ns, key=lambda n: _dist(net.coord[n], mid))
        b = max(ns, key=lambda n: _dist(net.coord[n], net.coord[a]))
        p = net.path(ways, {a}, {b})
        if not p or len(p) < 2 or sum(_dist(net.coord[x], net.coord[y]) for x, y in zip(p, p[1:])) > self.WHOLE_MAX_M:
            return None
        return [[round(net.coord[n][1], 6), round(net.coord[n][0], 6)] for n in p]

    def knows(self, name: str | None) -> bool:
        """Is it a street of the map?"""
        return bool(name) and not is_junction_word(name) and bool(self._net([name]).named(name))

    def point(self, street: str, at: str | None) -> list[float] | None:
        """[lon, lat] where the street meets the place said (a junction), or the street's middle without one."""
        net = self._net([street] + ([at] if at else []))
        ways = net.named(street)
        if not ways:
            return None
        if at:
            ends = self._ends(net, ways, at)
            if not ends:
                return None
            n = next(iter(ends))
        else:
            sn = list(net.nodes(ways))
            n = sorted(sn, key=lambda k: net.coord[k])[len(sn) // 2]
        return [round(net.coord[n][1], 6), round(net.coord[n][0], 6)]
