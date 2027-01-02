"""/strefa-parkowania/: is this place in Tarnów's paid parking zone, what does it cost, where are spots free now.

No AI. What is read, from the offices' own pages:
- the zone's boundary: one sentence of the council's resolution, as the zone's office has it on its page: the streets around the
  zone in their order, then the stretches beyond them. The sentence is walked over OpenStreetMap's streets (Shape): the walk has
  to close and to keep to the streets named, otherwise the last good shape stays.
- the prices, the hours and the apps that take the fee, from the same office's pages;
- the streets with the first hour free, and the meters: the tourist office's page and its map.
How many spots are free comes from the city's sensors while the page is open (parkowanie.js), nothing of it is kept here.

What a page does not give, or gives in words not understood, its last good data keep (FILE); before the first reading they are those
of 2.01.2027 in parkowanie.json. The extra fee for no ticket stands only in the resolution and is in that file too."""

from __future__ import annotations

import collections
import hashlib
import heapq
import json
import logging
import math
import re
import shutil
import xml.etree.ElementTree as ET
from datetime import date, datetime
from html import escape, unescape
from pathlib import Path

from . import http, nawigacja
from .ceny import addresses

log = logging.getLogger(__name__)

WEB = Path(__file__).with_name("web")
SEED = Path(__file__).with_name("parkowanie.json")
FILE = "parkowanie/stan.json"
ROOT = "strefa-parkowania"
LIVE = "/api/parkingi"  # the city's count of free spots

OFFICE = "https://targowiska.tarnow.pl/?page_id="
ZONE, PRICES, HOURS, PAYING, RULES = (OFFICE + n for n in ("1626", "1613", "1607", "1605", "1611"))
TOURIST = "https://www.it.tarnow.pl/komunikacja/samochodowa/strefa-platnego-parkowania/"
METERS = "https://www.google.com/maps/d/kml?forcekml=1&mid="
BOX = "49.995,20.955,50.030,21.005"
ROADS = f'[out:json][timeout:90];way[highway~"^(primary|secondary|tertiary|unclassified|residential|living_street|pedestrian|service|primary_link|secondary_link|tertiary_link)$"]({BOX});out tags geom;'
SHAPE_DAYS = 90  # the streets themselves are walked again this often, even when the sentence is the same
KX, KY = math.cos(math.radians(50.012)) * 111320, 111320
AREA = (60, 500)  # hectares a zone may have
OFF = 1.25  # a walk longer than this times its streets has left them


def words_of(html: str) -> str:
    """A page as one line of words."""
    t = re.sub(r"(?s)<(script|style).*?</\1>", " ", html)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", t)).replace("\u00a0", " ")).strip()


def dist(a, b) -> float:
    return math.hypot((a[0] - b[0]) * KX, (a[1] - b[1]) * KY)


def to_line(p, lines: list) -> float:
    """Metres from a point to the nearest of the lines."""
    best = 1e9
    for g in lines:
        for a, b in zip(g, g[1:]):
            x, y, u, v = (p[0] - a[0]) * KX, (p[1] - a[1]) * KY, (b[0] - a[0]) * KX, (b[1] - a[1]) * KY
            t = max(0, min(1, (x * u + y * v) / (u * u + v * v or 1)))
            best = min(best, math.hypot(x - t * u, y - t * v))
    return best


def inside(p, ring: list) -> bool:
    odd = False
    for (a, b), (c, d) in zip(ring, ring[1:]):
        if (b > p[1]) != (d > p[1]) and p[0] < (c - a) * (p[1] - b) / (d - b) + a:
            odd = not odd
    return odd


def hectares(ring: list) -> float:
    return abs(sum((p[0] - 21) * KX * (q[1] - 50) * KY - (q[0] - 21) * KX * (p[1] - 50) * KY for p, q in zip(ring, ring[1:]))) / 2e4


# ── the sentences ────────────────────────────────────────────────────────────────────────────────
def boundary(text: str) -> tuple[list[str], list[tuple[str, str, str]]]:
    """(the streets around the zone in their order, the stretches beyond it: street, from, to; from and to empty: all of it), as written."""
    m = re.search(r"ograniczonym ulicami:\s*(.+?) oraz (na ulicy .+?),? zwan\w+ dalej", text)
    if not m:
        raise ValueError("no sentence about the boundary")
    beyond = []
    for x in re.split(r",? ?\bna ulicy ", m[2]):
        if x := x.strip(" ,"):
            s = re.match(r"(.+?) od ulicy (.+?) do ulicy (.+)$", x)
            beyond.append(tuple(g.strip() for g in s.groups()) if s else (x, "", ""))
    return [x.strip() for x in m[1].split(",")], beyond


def free_hour(text: str) -> list[tuple[str, str, str]]:
    """The streets where the first hour costs nothing, as boundary() gives its stretches."""
    m = re.search(r"przy ulicach:\s*(.+?) jest nieodpłatne do 1 godziny", text)
    if not m:
        raise ValueError("no sentence about the free hour")
    out, head = [], r"(?:na odcinku )?od (?:skrzyżowania z )?(.+?) do (?:skrzyżowania z )?(.+)$"
    clean = lambda s: re.sub(r"^(?:ulic\w*|ul\.)\s+", "", s.strip())  # noqa: E731
    for x in re.split(r", | oraz ", m[1]):
        s = re.match(rf"(.+?) {head}", clean(x))
        out.append(tuple(clean(re.split(r" i (?=[A-ZŚŻŁu])", g)[0]) for g in s.groups()) if s else (clean(x), "", ""))
    return out


def prices(text: str) -> dict:
    """{"st": [[usual, with the card, with the card and a season ticket], …] in grosze for the first, second, third and every next hour, "min": the least paid}."""
    gr = lambda s: round(float(s.replace(" ", "").replace(",", ".")) * 100)  # noqa: E731
    rows = []
    for hour in ("pierwszą", "drugą", "trzecią", "czwartą i każdą następną"):
        m = re.search(rf"za {hour} godzinę parkowania\s*[–-]\s*([\d,]+) zł(.+?)(?:;|\.(?!\d)|$)", text)
        got = [gr(m[1]), *(gr(x) for x in re.findall(r"[–-]\s*([\d,]+) zł", m[2]))] if m else []
        if len(got) != 3 or not 2000 > got[0] >= got[1] >= got[2] > 0:
            raise ValueError(f"the price of the {hour} hour: {got}")
        rows.append(got)
    m = re.search(r"najniższa opłata.{0,80}?wynosi ([\d,]+) zł", text)
    if not m or gr(m[1]) > rows[0][0]:
        raise ValueError("no least fee")
    return {"st": rows, "min": gr(m[1])}


DAYS = {"piątku": 5, "soboty": 6, "niedzieli": 7}


def hours(text: str) -> dict:
    """{"h": [from, to] in minutes, "days": the last day of the week, 5 is Friday}."""
    m = re.search(r"od poniedziałku do (\w+) w godzinach od (\d{1,2}):(\d\d) do (\d{1,2}):(\d\d)", text)
    if not m or m[1] not in DAYS:
        raise ValueError("no hours")
    a, b = int(m[2]) * 60 + int(m[3]), int(m[4]) * 60 + int(m[5])
    if not 300 <= a < b <= 1440:
        raise ValueError(f"hours {a}–{b}")
    return {"h": [a, b], "days": DAYS[m[1]]}


# Bank apps that take the fee through one of these (the banks' pages and cashless.pl's comparison of August 2026, read on 2.01.2027)
BANKS = {"moBILET": ["Alior", "BNP Paribas", "Credit Agricole", "Erste", "ING", "Millennium", "PKO BP"], "SkyCash": ["mBank", "Pekao"]}
NAMES = {"epark": "ePARK", "flowbird": "Flowbird", "mobilet": "moBILET", "skycash": "SkyCash"}


def apps(html: str) -> list[list[str]]:
    """[[name, address], …]: the apps that take the fee."""
    out = []
    for m in re.finditer(r'(?is)([\w]{3,20})(?:\s*\([^)]*\))?\s*–\s*wi[eę]cej na stronie\s*<a[^>]+href="(https?://[^"]+)"', re.sub(r"(?i)</?(?:strong|b|em|span|p|br|li|ul|figure|div)\b[^>]*>|&nbsp;", " ", html).replace("&#8211;", "–")):
        out.append([NAMES.get(m[1].lower(), m[1]), m[2]])
    if len(out) < 2:
        raise ValueError("no list of apps")
    return out


# ── the zone as a shape ──────────────────────────────────────────────────────────────────────────
ALL_WALK = {"pedestrian"}  # nobody parks there
LIVED_IN = {"residential", "living_street", "unclassified"}


class Shape:
    """The sentences walked over the streets (OpenStreetMap's ways with their geometry)."""

    def __init__(self, ways: list[dict]):
        self.next, self.nodes, self.edges = collections.defaultdict(list), collections.defaultdict(set), collections.defaultdict(list)
        for e in ways:
            if e.get("type") != "way" or len(e.get("geometry") or []) < 2:
                continue
            g, n = [(round(p["lon"], 7), round(p["lat"], 7)) for p in e["geometry"]], e["tags"].get("name", "?")
            self.nodes[n].update(g)
            for p, q in zip(g, g[1:]):
                d = dist(p, q)
                self.next[p].append((q, d, n))
                self.next[q].append((p, d, n))
                self.edges[n].append((p, q, e["tags"]["highway"]))

    def find(self, said: str) -> str:
        """"Gumniską" -> "Gumniska": the street whose words all begin as those said do, whatever their order."""
        cut = lambda s: [w for w in re.split(r"[\s-]+", s.lower()) if w]  # noqa: E731
        stems = [w[:max(3, len(w) - 3)] for w in cut(said)]
        hit = []
        for n in self.nodes:
            own = cut(n)
            if len(own) == len(stems) and n != "?" and n.split()[0] not in ("Plac", "Rondo", "Most"):
                if all(a.startswith(b) for a, b in zip(own, stems)) or all(any(a.startswith(b) for a in own) for b in stems):
                    hit.append((abs(len(n) - len(said)), n))
        hit.sort()
        if not hit or len(hit) > 1 and hit[0][0] == hit[1][0]:
            raise ValueError(f"which street is {said!r}: {[n for _, n in hit][:4]}")
        return hit[0][1]

    def route(self, streets: list[str], start, end) -> tuple[float, list]:
        """The cheapest walk that takes the streets in their order; off them a metre costs eight."""
        queue, seen = [(0, i, s, 0, None) for i, s in enumerate(sorted(start))], {}
        c = len(queue)
        while queue:
            d, _, p, k, prev = heapq.heappop(queue)
            if (p, k) in seen:
                continue
            seen[p, k] = prev
            if k == len(streets) - 1 and p in end:
                out, s = [], (p, k)
                while s:
                    if not out or out[-1] != s[0]:
                        out.append(s[0])
                    s = seen[s]
                return d, out[::-1]
            if k + 1 < len(streets) and p in self.nodes[streets[k + 1]]:
                c += 1
                heapq.heappush(queue, (d + .001, c, p, k + 1, (p, k)))
            for q, w, n in self.next[p]:
                c += 1
                heapq.heappush(queue, (d + w * (1 if n == streets[k] else 8), c, q, k, (p, k)))
        raise ValueError(f"no way along {', '.join(streets)}")

    def meet(self, a: str, b: str) -> set:
        """Where two streets meet, or the point of the first nearest to the second."""
        return self.nodes[a] & self.nodes[b] or {min((dist(p, q), p) for p in self.nodes[a] for q in self.nodes[b])[1]}

    def stretch(self, said: tuple[str, str, str]) -> tuple[str, list]:
        """(street, its lines): all of it, or from one street to another."""
        s = self.find(said[0])
        if not said[1]:
            return s, [[p, q] for p, q, _ in self.edges[s]]
        cost, line = self.route([s], self.meet(s, self.find(said[1])), self.meet(s, self.find(said[2])))
        if cost > 2.5 * sum(dist(*x) for x in zip(line, line[1:])):
            raise ValueError(f"{s} does not lead from {said[1]} to {said[2]}")
        return s, [line]

    def ring(self, said: list[str]) -> list:
        names = [self.find(x) for x in said]
        cost, ring = min((self.route(names, [s], {s}) for s in sorted(self.meet(names[0], names[-1]))), key=lambda r: r[0])
        long = sum(dist(*x) for x in zip(ring, ring[1:]))
        if len(ring) < 20 or cost > OFF * long or not AREA[0] <= hectares(ring) <= AREA[1]:
            raise ValueError(f"the boundary does not close along its streets: {long:.0f} m, {cost / (long or 1):.2f}, {hectares(ring):.0f} ha")
        return ring

    def zone(self, around: list[str], beyond: list, free: list) -> dict:
        """{"ring", "ext": the stretches beyond it, "streets": {name: p lines paid, o lines outside, f lines with the first hour free,
        w only on foot, r people live there}}."""
        ring, edge = self.ring(around), lambda lines: {frozenset(x) for g in lines for x in zip(g, g[1:])}  # noqa: E731
        ext = [g for s in beyond for g in self.stretch(s)[1]]
        paid, free = edge([ring]) | edge(ext), edge([g for s in free for g in self.stretch(s)[1]])
        streets, length = {}, lambda lines: sum(dist(*x) for x in lines)  # noqa: E731
        for n in sorted(self.edges):
            if n == "?" or n.startswith(("Rondo", "Plac manewrowy", "Most ")):
                continue
            p, o = [], []
            for a, b, _ in self.edges[n]:
                (p if frozenset((a, b)) in paid or inside(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), ring) else o).append([a, b])
            if length(p) < 25:  # a junction's corner, not a part of the street
                p, o = [], o + p
            if length(o) < 25:
                p, o = p + o, []
            kinds = {hw for *_, hw in self.edges[n]}
            s = {"p": join(p), "o": join(o), "f": join([x for x in p if frozenset(x) in free]), "w": int(kinds <= ALL_WALK), "r": int(bool(kinds & LIVED_IN))}
            streets[n] = {k: v for k, v in s.items() if v}
        return {"ring": _round(ring), "ext": join([list(x) for x in sorted(map(sorted, edge(ext)))]), "streets": streets}


def _round(line) -> list:
    return [[round(x, 5), round(y, 5)] for x, y in line]


def join(edges: list) -> list:
    """Edges put together into lines."""
    left, at = {i: tuple(e) for i, e in enumerate(edges)}, collections.defaultdict(set)
    for i, e in left.items():
        at[e[0]].add(i)
        at[e[1]].add(i)
    out = []
    while left:
        i = next(iter(left))
        line = list(left.pop(i))
        for _ in (0, 1):
            while k := next((j for j in sorted(at[line[-1]]) if j in left), None) if line else None:
                e = left.pop(k)
                line.append(e[1] if e[0] == line[-1] else e[0])
            line.reverse()
        out.append(_round(line))
    return out


def meters(kml: bytes, shape: dict) -> list[list]:
    """[[address, longitude, latitude], …]: the meters of the tourist office's map that stand in the zone."""
    ns, out = "{http://www.opengis.net/kml/2.2}", []
    for p in ET.fromstring(kml).iter(ns + "Placemark"):
        if (at := p.find(f"{ns}Point/{ns}coordinates")) is not None:
            x, y = (float(v) for v in at.text.strip().split(",")[:2])
            if inside((x, y), shape["ring"]) or to_line((x, y), [shape["ring"], *shape["ext"]]) < 80:  # the station's stands beside its square
                out.append([re.sub(r"\s+", " ", p.findtext(ns + "name") or "").strip(), round(x, 5), round(y, 5)])
    if len(out) < 20:
        raise ValueError(f"only {len(out)} meters")
    return out


# ── one reading ──────────────────────────────────────────────────────────────────────────────────
class Parkowanie:
    def __init__(self, cache_dir: Path, now: datetime):
        self.dir, self.file, self.today = cache_dir, cache_dir / FILE, now.date()
        self.state, self.failed = load(cache_dir), []

    def take(self, what: str, read) -> None:
        """One thing read anew, or its last good data stay."""
        try:
            new = read()
        except Exception as e:  # noqa: BLE001
            self.failed.append(what)
            log.warning("strefa parkowania: %s bez zmian, ostatnie dane zostają: %s", what, str(e)[:240])
            return
        for k, v in new.items():
            if v != self.state.get(k) and k not in ("shape", "key", "walked"):
                log.info("strefa parkowania: %s: nowe dane (%s)", what, k)
            self.state[k] = v

    def shape(self) -> dict:
        text, tourist = words_of(http.get(ZONE).text), words_of(http.get(TOURIST).text)
        around, beyond = boundary(text)
        try:
            free = free_hour(tourist)
        except ValueError as e:  # its page alone changed: the boundary does not wait for it
            self.failed.append("pierwsza godzina")
            log.warning("strefa parkowania: %s", e)
            free = [tuple(x) for x in self.state["zero"]]
        key = hashlib.sha1(json.dumps([around, beyond, free], ensure_ascii=False).encode()).hexdigest()
        if key == self.state.get("key") and (self.today - date.fromisoformat(self.state["walked"])).days < SHAPE_DAYS:
            return {}
        from .informacje.streets import Streets
        data = Streets(self.dir)._query(ROADS)
        if not data:
            raise ValueError("no answer about the streets")
        new = Shape(data["elements"]).zone(around, beyond, free)
        log.info("strefa parkowania: %.0f ha, %d ulic w strefie", hectares(new["ring"]), sum("p" in s for s in new["streets"].values()))
        return {"shape": new, "zero": [list(x) for x in free], "key": key, "walked": self.today.isoformat()}

    def resolution(self) -> dict:
        """The newest resolution on the office's list."""
        found = re.findall(r'href="(https?://edziennik\.malopolska\.uw\.gov\.pl/(?:WDU_K|eli/POL_WOJ_MP)/(\d{4})/(\d+)/[^"]+)"', http.get(RULES).text)
        if not found:
            raise ValueError("no list of resolutions")
        newest = max(found, key=lambda m: (int(m[1]), int(m[2])))[0]
        if newest != self.state["law"]:
            log.warning("strefa parkowania: nowa uchwała, opłata dodatkowa może być inna: %s", newest)
        return {"law": newest}

    def meters(self) -> dict:
        m = re.search(r'src="https://[^"]*google\.com/map[^"]*[?&](?:amp;)?mid=([\w.-]+)"', http.get(TOURIST).text)
        if not m:
            raise ValueError("no map of the meters")
        return {"meters": meters(http.get(METERS + m[1]).content, self.state["shape"])}

    def run(self) -> dict:
        for what, read in (("granice", self.shape), ("ceny", lambda: prices(words_of(http.get(PRICES).text))), ("godziny", lambda: hours(words_of(http.get(HOURS).text))),
                           ("aplikacje", lambda: {"apps": apps(http.get(PAYING).text)}), ("uchwała", self.resolution), ("parkomaty", self.meters)):
            self.take(what, read)
        if not {"granice", "ceny", "godziny"} & set(self.failed):
            self.state["read"] = self.today.isoformat()
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.file)
        return {"streets": sum("p" in s for s in self.state["shape"]["streets"].values()), "meters": len(self.state["meters"]), "failed": len(self.failed)}


def load(cache_dir: Path) -> dict:
    """The last good data; what they lack is the seed's."""
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    try:
        return {**seed, **json.loads((cache_dir / FILE).read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return seed


def build(settings, now: datetime) -> dict:
    return Parkowanie(settings.cache_dir, now).run()


# ── the page ─────────────────────────────────────────────────────────────────────────────────────
TITLES = {"generała", "księdza", "świętego", "świętej", "doktora", "aleja"}


def page_data(state: dict) -> dict:
    """The shape with the city's addresses: a: a street's numbers; c: a street further from the centre, somewhere along it."""
    words = lambda n: {w for w in re.split(r"[\s-]+", n.lower()) if w not in TITLES}  # noqa: E731
    adr, used, streets = addresses(), set(), {}
    by_words = {n: words(n) for n in adr}
    for n, s in state["shape"]["streets"].items():
        own = words(n)
        a = n if n in adr else next((k for k, w in by_words.items() if w and (w <= own or own <= w)), None)
        used.add(a)
        streets[n] = {**s, **({"a": {nr: _round([at])[0] for nr, at in adr[a].items()}} if a else {})}
    for n, houses in adr.items():
        if n not in used and houses:
            streets[n] = {"c": _round([sorted(houses.values())[len(houses) // 2]])[0]}
    return {"ring": state["shape"]["ring"], "ext": state["shape"]["ext"], "streets": streets, "meters": state["meters"],
            "st": [r[0] for r in state["st"]], "min": state["min"], "h": state["h"], "days": state["days"]}


def _zl(grosze: int) -> str:
    return f"{grosze / 100:.2f}".replace(".", ",") + "\u00a0zł"


def _ms(icon: str) -> str:
    return f'<span class="ms">{icon}</span>'


def _away(url: str, text: str, more: str = "") -> str:
    host = re.sub(r"^https?://(?:www\.)?|/.*$", "", url)
    return f'<a href="{escape(url)}" target="_blank" rel="noopener"><img class="fav" src="/ikony/{host}.png" alt="" loading="lazy" onerror="this.remove()">{text}{more}</a>'


def _card(icon: str, title: str, body: str, attrs: str = "") -> str:
    return f'<section class="sp-kr"{attrs}><h2>{_ms(icon)}{title}</h2>{body}</section>'


def _app(name: str) -> str:
    """An app, and the banks whose own apps do the same through it."""
    banks = BANKS.get(name)
    return f"<span>{escape(name)}" + (f"<small>Także w aplikacji banku: {', '.join(b.replace(' ', chr(160)) for b in banks)}</small>" if banks else "") + "</span>"


def _short(said: str) -> str:
    """"ulicy Józefa Piłsudskiego" in a stretch: "ul. Piłsudskiego"."""
    return "al. " + said.split()[-1] if said.lower().startswith("alej") else "ul. " + (said if said.startswith("Nowy") else said.split()[-1])


def _clock(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d}"


def cards(state: dict, today: date) -> str:
    """What is true all day long, for everybody: readable without scripts too."""
    last, (a, b), free = {5: "piątku", 6: "soboty", 7: "niedzieli"}[state["days"]], state["h"], {5: "W soboty, niedziele i święta", 6: "W niedziele i święta", 7: "W święta"}[state["days"]]
    table = "".join(f"<tr><td>{n}</td>" + "".join(f"<td>{_zl(x)}</td>" for x in row) + "</tr>" for n, row in zip(("pierwsza", "druga", "trzecia", "każda następna"), state["st"]))
    first = []
    for n, s in state["shape"]["streets"].items():
        if "f" in s:
            part = next((x for x in state["zero"] if x[1] and x[0].split()[-1][:5].lower() == n.split()[-1][:5].lower()), None)
            first.append(f'<li><button type="button" data-s="{escape(n)}"><span>{escape(n)}' + (f"<small>od {escape(_short(part[1]))} do {escape(_short(part[2]))}</small>" if part else "") + f"</span>{_ms('location_on')}</button></li>")
    day = date.fromisoformat(state["read"] or today.isoformat())
    months = "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia".split()
    return "".join([
        _card("local_parking", "Wolne miejsca teraz", '<div id="wl"></div>', ' id="wlk" hidden'),
        _card("payments", "Ile się płaci", f'<div id="ile"></div><table class="sp-ce"><tr><th>Godzina</th><th>Zwykle</th><th>Karta<br>Premium</th><th>Premium i bilet<br>okresowy</th></tr>{table}</table>'
              f'<p class="sp-m">Liczy się każda minuta, najmniej {_zl(state["min"])}. Ceny z Tarnowską Kartą Miejską są tylko w parkomacie. Karta Standard z biletem okresowym daje ceny jak Premium.</p>'),
        _card("schedule", "Kiedy się płaci", f"<p><b>Od poniedziałku do {last}, {_clock(a)}–{_clock(b)}.</b></p><p>{free} postój jest bezpłatny.</p>"),
        _card("timer", "Pierwsza godzina za darmo", f'<p>Na tych ulicach, ale trzeba wziąć z parkomatu bilet zerowy.</p><ul class="sp-ul">{"".join(first)}</ul>'),
        _card("smartphone", "Jak zapłacić", '<div id="jak"></div><p id="jakw">W parkomacie albo w aplikacji:</p><ul class="sp-ul">' + "".join(f"<li>{_away(u, _app(n), _ms('open_in_new'))}</li>" for n, u in state["apps"]) + "</ul>"
              + ('<p class="sp-m">W aplikacji banku poszukaj parkingów w usługach albo płatnościach i sprawdź, czy na liście miast jest Tarnów.</p>' if any(n in BANKS for n, _ in state["apps"]) else "")
              + '<p><b>Płacisz telefonem? Połóż za przednią szybą naklejkę albo kartkę z nazwą aplikacji.</b></p>'),
        _card("receipt_long", "Kara za brak biletu", f'<div class="sp-ka"><div><b>{state["fine"][0]} zł</b><span>zapłacone do {state["fine"][2]} dni</span></div><div><b>{state["fine"][1]} zł</b><span>zapłacone później</span></div></div>'),
        f'<p class="sp-src">Granice strefy i ceny pochodzą z {_away(state["law"], "uchwały Rady Miejskiej")} i ze strony {_away(ZONE, "Targowisk Miejskich")}, które prowadzą strefę. Sprawdzone {day.day} {months[day.month - 1]} {day.year}. '
        f'Wolne miejsca liczą czujniki miasta: {_away("https://its.tarnow.pl/", "ITS Tarnów")}. Parkomaty: {_away(TOURIST, "Tarnowskie Centrum Informacji")}. Ulice: {_away("https://www.openstreetmap.org/copyright", "© OpenStreetMap")}. '
        "Na miejscu decyduje znak. Na parkingach sklepów, szpitali i osiedli obowiązują ich własne zasady.</p>"])


def write_pages(out: Path, base: str, state: dict, today: date) -> list[tuple[str, str, str, str]]:
    """The page and its files; returns the sitemap's entry."""
    from .informacje import site as info_site
    root = out / ROOT
    shutil.rmtree(root, ignore_errors=True)
    calendar = (WEB / "kalendarz.html").read_text(encoding="utf-8")
    css = re.search(r"<style>\n?(.*?)</style>", calendar, re.S)[1] + (WEB / "powstaje.css").read_text(encoding="utf-8") + (WEB / "parkowanie.css").read_text(encoding="utf-8")
    js = (WEB / "parkowanie.js").read_text(encoding="utf-8").replace("/*__SPRING__*/", re.search(r"const SPRING = \{.*?\n\};", calendar, re.S)[0], 1)
    js = js.replace("/*__MOTYW__*/", (WEB / "motyw.js").read_text(encoding="utf-8"), 1)
    files = {"strona.css": css, "strona.js": js, "dane.json": json.dumps(page_data(state), ensure_ascii=False, separators=(",", ":"))}
    root.mkdir(parents=True)
    for name, body in files.items():
        (root / name).write_text(body, encoding="utf-8")
    at = {n: f"/{ROOT}/{n}?v={hashlib.sha1(b.encode()).hexdigest()[:10]}" for n, b in files.items()}
    url = f"{base.rstrip('/')}/{ROOT}/"
    page = nawigacja.fill((WEB / "parkowanie.html").read_text(encoding="utf-8")).replace("<!--CARDS-->", cards(state, today), 1)
    for key, value in {"ICONS": ",".join(sorted(info_site.icons(js) | info_site.icons(page))),
                       "CSS": at["strona.css"], "JS": at["strona.js"], "DATA": at["dane.json"], "LIVE": LIVE, "URL": url,
                       "TITLE": "Strefa płatnego parkowania w Tarnowie: czy tu się płaci?",
                       "DESC": "Wpisz ulicę albo sprawdź, gdzie stoisz: czy to strefa płatnego parkowania, ile kosztuje postój i gdzie są teraz wolne miejsca."}.items():
        page = page.replace(f"__{key}__", value)
    (root / "index.html").write_text(page, encoding="utf-8")
    return [(url, state["read"], "weekly", "0.8")]
