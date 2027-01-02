"""Writes /sprawy/<day>/<words>/: a page of every matter the councillors asked the city about and the city answered (sprawy.py), told
as a short talk: what it is about, its course, the question and the answer, and beside them who asked, one number, the map and a search
in the local papers. Below: what else is near. The pages are plain HTML, made anew in every build, so what is near is of today."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import shutil
from datetime import date, datetime
from html import escape, unescape
from pathlib import Path
from urllib.parse import quote_plus

from .. import nawigacja, venues
from . import DIR, load, pytania, uwagi
from .protokol import MONTHS, fold
from .pytania import RESULTS

log = logging.getLogger(__name__)

WEB = Path(__file__).parent.parent / "web"
ROOT, COUNCIL = "sprawy", "jak-kto-glosowal"
NEAR, FAR = 1000, 1500  # metres: other matters, building sites and road works; events
NAMES = ("styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień")
PAPERS = (("rdn.pl", "RDN", "https://rdn.pl/index.php?s=", ""), ("temi.pl", "TEMI", "https://www.temi.pl/?s=", ""), ("kt24.pl", "KT24", "https://kt24.pl/?s=", ""), ("tarnow.naszemiasto.pl", "Nasze Miasto", "https://tarnow.naszemiasto.pl/szukaj?q=", " Tarnów"))
BLUE = "#1b5e9e"
COLOURS = {"przejscie": "#a33b1f", "chodnik": "#6b4a2f", "ulica": "#4a4f7a", "rower": "#00695c", "przystanek": "#7a5200", "latarnia": "#7a4b00", "woda": "#0b5d73", "smieci": "#4a6212", "park": "#356b2c", "osiedle": "#356b2c", "zwierzeta": "#8a4b14",
           "szkola": "#9a3412", "plac-zabaw": "#96306e", "urzad": "#3d4a66", "rynek": "#7c2d3a", "dom-kultury": "#6b2d8a", "biblioteka": "#6b2d8a", "muzeum": "#6b4a2f", "kosciol": "#5b4a8a"}  # the others: BLUE
SIGNS = (("budżet|pieni", "savings"), ("kontrol|sprawdz", "fact_check"), ("projekt|dokumentac", "architecture"), ("map|pomiar|hałas", "graphic_eq"), ("czyszcz|czyści|sprząt", "cleaning_services"), ("budow|remont|prac|napraw", "construction"),
         ("stron|aktual", "language"), ("analiz|ankiet", "manage_search"), ("zamk|wyłącz", "block"))
CONE = '<svg viewBox="0 0 64 80" aria-hidden="true"><path d="M6 78h52l-7-9H13z" fill="#3b3f45"/><path d="M15 69 28 6h8l13 63z" fill="#f36f21"/><path d="M20 46h24l-2.4-11H22.4zM24.6 24h14.8l-1.7-8H26.3z" fill="#fff"/></svg>'
OUT = 'target="_blank" rel="noopener"'
LIBRE = "https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/4.7.1/maplibre-gl.min"
QUIET = {"uroczystosci", "kursy", "wycieczki", "kino"}  # events nobody goes to because they are near
LETTER = re.compile(r"(?i)\b(?:pism[oa]|odpowied\w+|interpelacj\w+|zapytani[ea]|pytani[ea])\b")  # in the month of a letter or an answer: that very one, already on the way
RESULT = {k: n for k, n, *_ in RESULTS}


def _h(text: str) -> str:
    """The text for a page, with no lone letter at the end of a line and no number cut from its unit."""
    text = re.sub(r"(?<![\w\d])([aiouwzAIOUWZ]|ul\.|nr) ", "\\1\u00a0", escape(text))
    return re.sub(r"(?<=\d) (?=\d{3}\b|zł|dB|m\b|km|roku|r\.|mln|tys)", "\u00a0", text)


def _ms(name: str) -> str:
    return f'<span class="ms" aria-hidden="true">{name}</span>'


def _day(d: str) -> str:
    return f"{int(d[8:10])} {MONTHS[int(d[5:7]) - 1]} {d[:4]}"


def _key(d: str) -> tuple[int, int, int]:
    return int(d[:4]), int(d[5:7]), int(d[8:10])


def _m(a, b) -> float:
    return math.hypot((a[0] - b[0]) * 71500, (a[1] - b[1]) * 111320)


def _far(d: float) -> str:
    return "tuż obok" if d < 60 else f"{round(d / 10) * 10}\u00a0m" if d < 1000 else f"{d / 1000:.1f}\u00a0km".replace(".", ",")


def when(said: str, today: tuple[int, int, int]) -> tuple[int, int, int]:
    """The first day "listopad 2026" or "2027 r." can mean; a season that goes on now ("2026/2027") is just before today."""
    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", said)]
    if "/" in said and len(years) > 1 and years[0] <= today[0] <= years[1]:
        return today[0], today[1], today[2] - 1
    month = next((i + 1 for i, (a, b) in enumerate(zip(MONTHS, NAMES, strict=True)) if re.search(rf"\b({a}|{b})\b", said.lower())), 0)
    d = re.match(r"\s*(\d{1,2})\s+[a-zśźż]", said)
    return years[0] if years else 0, month, int(d[1]) if d and month else 0


def drawing(x: dict) -> str:
    """The drawing of the page's header: the place's own, when the calendar has one, else that of the thing it is about."""
    for m in x["m"]:
        said = venues.norm(m[2])
        for v in venues.VENUES:
            if v.names and re.search(v.names, said) and not (v.not_names and re.search(v.not_names, said)) and _m(m, (v.lon, v.lat)) < 400:
                return f"{v.key}.svg"
    return f"rodzaj/{x['r']}.svg"


class People:
    """Those who asked: their names, clubs and photographs, from the council's data."""

    def __init__(self, data: dict):
        self.of = {(t["n"], r["s"]): (r["n"], r.get("f") or (t["K"][r["k"]]["n"] if r.get("k") is not None else ""), r.get("foto") or "") for t in data["terms"] for r in t["R"]}
        self.women = {(t["n"], r["s"]) for t in data["terms"] for r in t["R"] if r.get("ty") == "radna"}  # as the city's minutes title them

    def title(self, asking: list[tuple[str, str]]) -> str:
        """"Radna", "Radny", "Radne" or "Radni": only what the city calls each of them, never guessed from a name (owner, 1.1.2027)."""
        women = bool(asking) and all(a in self.women for a in asking)
        return ("Radne" if women else "Radni") if len({s for _, s in asking}) > 1 else "Radna" if women else "Radny"

    def __call__(self, term: str, slug: str) -> tuple[str, str, str]:
        return self.of.get((term, slug)) or next((v for (_, s), v in self.of.items() if s == slug), ("", "", ""))

    def face(self, term: str, slug: str) -> str:
        name, _, photo = self(term, slug)
        return f'<img src="/{COUNCIL}/foto/{escape(photo)}" alt="" loading="lazy">' if photo else f"<i>{''.join(w[0] for w in name.split())}</i>"


def course(x: dict, who: People, today: date) -> str:
    """The matter's course in one low way with bends. With several letters an answer is told together with its question."""
    now, letters, points = (today.year, today.month, today.day), x["l"], []
    one = len(letters) == 1
    for o in letters:
        days = (date.fromisoformat(o["od"]) - date.fromisoformat(o["d"])).days if o["od"] else None
        after = "" if days is None else "tego samego dnia" if not days else f"po {days} {'dniu' if days == 1 else 'dniach'}"
        points.append((_key(o["d"]), "", who.face(o["kad"], o["kto"][0]) if o["kto"] else _ms("help"), _day(o["d"]), "pytanie" if one else f"pytanie, odpowiedź {after}" if after else "pytanie i odpowiedź" if o["o"] else "pytanie, wspólna odpowiedź" if o.get("z") else "pytanie bez odpowiedzi"))
        if one and o["od"]:
            points.append((_key(o["od"]), "", '<img class="sp-hb" src="/sprawy/herb.svg" alt="">', _day(o["od"]), f"odpowiedź {after}"))
    own, known = {p[0] for p in points}, []
    for said, what in x["d"]:
        at = when(said, now)
        if at[0] and at not in own and not (not at[2] and at[:2] in {p[:2] for p in own} and LETTER.search(what)):
            known.append((at, "po" if at > now else "", _ms(next((i for r, i in SIGNS if re.search(r, what.lower())), "event")), re.sub(r"\s*(r\.|roku|rok)$", "", said), what))
    row = sorted(points + [p for p in known if not p[1]], key=lambda p: p[0]) + [(now, "dz", "dziś", "", "")] + sorted([p for p in known if p[1]], key=lambda p: p[0])
    wide = [.45 if p[1] == "dz" else 1 for p in row]
    line, items, up, at = [], "", True, 0.
    for i, ((_, kind, sign, said, what), w) in enumerate(zip(row, wide, strict=True), 1):
        middle = (at + w / 2) / sum(wide) * 1000
        at += w
        if kind == "dz":
            line.append((middle, 34))
            items += f'<li class="sp-dz" style="--i:{i}"><span class="sp-zn">{sign}</span></li>'
            continue
        line.append((middle, 20 if up else 48))
        items += f'<li class="{"sp-po " if kind else ""}{"sp-up" if up else "sp-dn"}" style="--i:{i}"><span class="sp-zn">{sign}</span><div class="sp-tx"><b>{_h(said[0].upper() + said[1:])}</b>{_h(what[0].lower() + what[1:])}</div></li>'
        up = not up
    here = next(i for i, p in enumerate(row) if p[1] == "dz")

    def bend(ps) -> str:
        return f"M{ps[0][0]:.0f} {ps[0][1]}" + "".join(f"C{(a[0] + b[0]) / 2:.0f} {a[1]} {(a[0] + b[0]) / 2:.0f} {b[1]} {b[0]:.0f} {b[1]}" for a, b in zip(ps, ps[1:], strict=False))
    fix = 'vector-effect="non-scaling-stroke"'
    way = f'<path d="{bend(line[:here + 1])}" stroke="var(--h)" stroke-width="6" {fix}/>' + (f'<path d="{bend(line[here:])}" stroke="#8b857b" stroke-width="4.5" stroke-dasharray="1 10" {fix}/>' if here < len(row) - 1 else "")
    return (f'<ol class="sp-os" aria-label="Przebieg sprawy" style="--k:{" ".join(f"minmax(0,{w}fr)" for w in wide)}"><svg class="sp-fa" viewBox="0 0 1000 68" preserveAspectRatio="none" aria-hidden="true" fill="none" stroke-linecap="round">{way}</svg>'
            f"{items}</ol>")


def _same(a: str, b: str, least: float) -> bool:
    """Two texts of nearly the same words, and of the same numbers."""
    a, b = (set(re.findall(r"\w+", t.lower())) for t in (a, b))
    return bool(a) and len(a & b) >= least * len(a | b) and {w for w in a if w[0].isdigit()} == {w for w in b if w[0].isdigit()}


def once(l: list[dict]) -> list[dict]:
    """The letters, each thing said once: the same request sent again, or the same answer given to two, is told by the day of the first
    (1.1.2027: one page had the same question twice, another the same answer)."""
    out = []
    for o in l:
        q = next((p for p in out if not p.get("qz") and _same(p["q"], o["q"], .85)), None)
        a = next((p for p in out if p["o"] and o["o"] and _same(" ".join(p["o"]), " ".join(o["o"]), .97)), None)
        out.append({**o, **({"qz": q["d"]} if q else {}), **({"o": [], "oz": a["d"]} if a else {})})
    return out


def longest(text: str) -> int:
    """Signs in the longest part of a big number that stays in one line: the page makes the letters smaller for a long one, so that
    "38 492 516,57 zł" is not cut by the edge of its box (owner, 1.1.2027)."""
    return max(map(len, unescape(_h(text)).split(" ")))


def talk(o: dict, who: People | None = None) -> str:
    """The question and the answer in short. Whose question it was stands beside the talk: these are not that person's own words."""
    paper = lambda f, text: "".join(f'<a class="sp-pd" href="https://bip.malopolska.pl/e,pobierz,get.html?id={n}" {OUT}>{_ms("description")}{text}{f" {i}" if i > 1 else ""}{_ms("open_in_new")}</a>' for i, n in enumerate(f, 1))  # noqa: E731
    answer = "".join(f"<p>{_h(p)}</p>" for p in o["o"]) + paper(o["fa"], "Przeczytaj odpowiedź") if o["o"] else f"<p>Miasto odpowiedziało tak samo jak na pismo z {_h(_day(o['oz']))}.</p>{paper(o['fa'], 'Przeczytaj odpowiedź')}" if o.get("oz") else f"<p>Miasto dołączyło do tego pisma tę samą odpowiedź co do pisma z {_h(_day(o['z']))}.</p>{paper(o['fa'], 'Przeczytaj odpowiedź')}" if o.get("z") else f'<p class="sp-cz">{_ms("schedule")}Miasto jeszcze nie odpowiedziało</p>'
    return (f'<div class="sp-tu sp-py"><div class="sp-dy"><div class="sp-kt"><b>Pytanie w skrócie</b><span>{_day(o["d"])}</span></div><p>{f"Kolejne pismo z tą samą prośbą co {_h(_day(o['qz']))}." if o.get("qz") else _h(o["q"])}</p>{paper(o["fq"], "Przeczytaj pismo")}</div><img class="sp-os-r" src="/{ROOT}/{"radna" if who and who.title([(o["kad"], s) for s in o["kto"]]) in ("Radna", "Radne") else "radny"}.svg" alt=""></div>'
            f'<div class="sp-tu sp-od"><img class="sp-hb" src="/sprawy/herb.svg" alt=""><div class="sp-dy"><div class="sp-kt"><b>Miasto Tarnów</b><span>{_day(o["od"]) if o["od"] else ""}</span></div>{answer}</div></div>')


def asked(x: dict, who: People) -> str:
    """Who asked, with a way to the profile; several letters of one person make one row."""
    rows: dict[str, tuple[str, list[str]]] = {}
    for o in x["l"]:
        for s in o["kto"]:
            rows.setdefault(s, (o["kad"], []))[1].append(_day(o["d"]))
    if not rows:
        return ""
    out = "".join(f'<a href="/{COUNCIL}/radni/{s}/">{who.face(kad, s)}<span><b>{escape(who(kad, s)[0])}</b><small>{escape(who(kad, s)[1])}</small>' + (f"<small>{', '.join(dict.fromkeys(days))}</small>" if len(x["l"]) > 1 else "") + f'</span>{_ms("arrow_forward")}</a>'
                  for s, (kad, days) in rows.items())
    return f'<section class="sp-rd"><h2>{who.title([(kad, s) for s, (kad, _) in rows.items()])}</h2>{out}</section>'


def street(x: dict) -> list | None:
    """[names, lines] of the street or streets a matter without a place of its own is about."""
    return None if x["m"] else pytania.whole(x["h"], x["t"])


def named(names: list[str]) -> str:
    """"Ulica Długa"; "Aleja Długa, ulice Krótka i Nowa"."""
    own = [n for n in names if re.match(r"(?:Aleja|Aleje|Plac|Osiedle|Rondo|Rynek|Bulwar|Most)\b", n)]
    rest = [n for n in names if n not in own]
    many = f"ulice {', '.join(rest[:-1])} i {rest[-1]}" if len(rest) > 1 else f"ulica {rest[0]}" if rest else ""
    return ", ".join([*own, *([many] if many else [])])


def _to(x: dict, at) -> float:
    """Metres from a matter's places, or from its street, to a point."""
    if x["m"]:
        return min(_m(m, at) for m in x["m"])
    best = 1e9
    for line in (street(x) or ("", []))[1]:
        for a, b in zip(line, line[1:], strict=False):
            dx, dy = (b[0] - a[0]) * .643, b[1] - a[1]  # a degree of longitude is .643 of one of latitude here
            k = max(0, min(1, (((at[0] - a[0]) * .643) * dx + (at[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
            best = min(best, _m((a[0] + k * (b[0] - a[0]), a[1] + k * (b[1] - a[1])), at))
    return best


def near(x: dict, pages: list[dict], who: People, around: dict) -> str:
    """Everything the site knows nearby, in a container of its own: a box for every kind."""
    if not x["m"] and not street(x):
        return ""
    dist = lambda at: _to(x, at)  # noqa: E731
    row = lambda url, sign, title, small, end: f'<a href="{escape(url, quote=True)}">{sign}<span><b>{_h(title)}</b><small>{_h(small)}</small></span><em>{end}</em></a>'  # noqa: E731
    box = lambda title, rows, more="": f'<section class="sp-gr{more}"><h3>{title}</h3><div>{"".join(rows)}</div></section>' if rows else ""  # noqa: E731
    others = sorted(((min(dist(m) for m in y["m"]), y) for y in pages if y["m"] and y["a"] != x["a"]), key=lambda p: p[0])
    asked_ = box("Inne pytania radnych", [row(f"/{ROOT}/{y['a']}/", who.face(y["l"][-1]["kad"], y["l"][-1]["kto"][0]) if y["l"][-1]["kto"] else f"<i>{_ms('help')}</i>", y["t"], RESULT.get(y["w"], ""), _far(d)) for d, y in others if d <= NEAR][:4], " sp-sz2")
    events, places = [], set()
    for e in sorted(((e["start"], dist(e["at"]), e) for e in around.get("events", []) if dist(e["at"]) <= FAR), key=lambda p: (p[0], p[1])):
        if e[2]["place"] not in places and len(events) < 3:
            places.add(e[2]["place"])
            events.append(row(e[2]["url"], f'<img class="sp-pl" src="{escape(e[2]["image"], quote=True)}" alt="" loading="lazy">' if e[2]["image"] else f"<i>{_ms('event')}</i>", e[2]["title"], ", ".join(filter(None, (_day(e[0]), e[2]["place"]))), _far(e[1])))
    sites = [row(b["url"], f"<i>{_ms(b['sign'])}</i>", b["title"], b["state"], _far(d)) for d, b in sorted(((dist(b["at"]), b) for b in around.get("sites", [])), key=lambda p: p[0]) if d <= NEAR][:2]
    works = [row(w["url"], CONE, w["title"], w["state"], _far(d)) for d, w in sorted(((min(dist(at) for at in w["at"]), w) for w in around.get("works", [])), key=lambda p: p[0]) if d <= NEAR][:2]
    boxes = [b for b in (box("Wydarzenia", events), box("Co tu powstaje", sites), box("Utrudnienia w ruchu", works)) if b]
    return f'<section class="sp-ok"><h2>W okolicy</h2>{asked_}' + (f'<div class="sp-kl">{"".join(boxes)}</div>' if boxes else "") + "</section>" if asked_ or boxes else ""


def body(x: dict, pages: list[dict], who: People, around: dict, today: date) -> str:
    colour, note = COLOURS.get(x["r"], BLUE), escape(uwagi.NOTES["sprawa"], quote=True)
    number = f'<section class="sp-lb"><b style="--n:{longest(x["n"][0])}">{_h(x["n"][0])}</b><span>{_h(x["n"][1])}</span></section>' if x.get("n") else ""
    spot = ""
    if x["m"]:
        at = x["m"][0]
        spot = (f'<section class="sp-mp"><div id="sp-m" data-h="{colour}" data-at="{json.dumps([m[:2] for m in x["m"]], separators=(",", ":"))}"></div><b class="sp-ad">{_h(", ".join(m[2] for m in x["m"]))}</b>'
                f'<a class="sp-gm" href="https://www.google.com/maps/search/?api=1&amp;query={at[1]},{at[0]}" {OUT}><img src="/mapy/google.svg" alt="">Otwórz w Mapach Google</a></section>')
    elif road := street(x):
        name = named(road[0])
        points = [p for line in road[1] for p in line]
        lon, lat = ((min(c) + max(c)) / 2 for c in zip(*points, strict=True))
        link = f"search/?api=1&amp;query={quote_plus(road[0][0] + ', Tarnów')}" if len(road[0]) == 1 else f"@?api=1&amp;map_action=map&amp;center={lat:.5f}%2C{lon:.5f}&amp;zoom=14"
        spot = (f'<section class="sp-mp"><div id="sp-m" data-h="{colour}" data-li="{json.dumps(road[1], separators=(",", ":"))}"></div><b class="sp-ad">{_h(name[:1].upper() + name[1:])}</b>'
                f'<a class="sp-gm" href="https://www.google.com/maps/{link}" {OUT}><img src="/mapy/google.svg" alt="">Otwórz w Mapach Google</a></section>')
    media = f'<section class="sp-sz"><p>Szukaj w mediach: <b>{_h(x["h"])}</b></p><div>' + "".join(f'<a href="{u}{quote_plus(x["h"] + more)}" {OUT}><img src="/ikony/{h}.png" alt="">{n}</a>' for h, n, u, more in PAPERS) + "</div></section>"
    return (f'<div style="--h:{colour}"><nav class="sp-wr" aria-label="Okruszki"><a href="/{COUNCIL}/">Jak kto głosował</a>{_ms("chevron_right")}<a href="/{COUNCIL}/pytania/">Pytania</a><span class="sp-tz">{_ms("chevron_right")}<b aria-current="page">{_h(x["t"])}</b></span></nav>'
            f'<article class="sp-ka"><header class="sp-he"><span class="sp-he-r"><img src="/miejsca/{drawing(x)}" alt=""></span><div class="sp-he-x"><h1>{_h(x["t"])}</h1></div></header>'
            f'<section class="sp-sk"><p>{_h(x["s"])}</p></section>{course(x, who, today)}'
            f'<div class="sp-ci"><div class="sp-ro"><div class="sp-ai"><button class="ai" aria-label="{note}">{_ms("auto_awesome")}</button><p aria-hidden="true">{note}</p></div>{"".join(talk(o, who) for o in once(x["l"]))}</div><aside class="sp-bk">{asked(x, who)}{number}{spot}{media}</aside></div></article>'
            f"{near(x, pages, who, around)}</div>")


def surroundings(events, paths: dict[str, str], sites: list[dict], works: list[dict], now: datetime) -> dict:
    """What may be near a matter: the coming events of the calendar, the building sites, the road works under way."""
    from ..powstaje import state_text
    out = {"events": [], "sites": [], "works": []}
    for e in events:
        if e.in_main and e.lat and e.lon and not e.cancelled and e.uid in paths and e.over_at > now and not QUIET & set(e.categories) and not e.contest:
            out["events"].append({"title": e.title, "start": max(e.day.isoformat(), now.date().isoformat()), "at": (e.lon, e.lat), "place": e.location_name or "", "url": "/" + paths[e.uid].strip("/") + "/", "image": e.image or ""})
    for r in sites:
        if r.get("at") and not r.get("hide") and r.get("st") != "gotowe":
            text = fold(r["title"])
            sign = "storefront" if re.search("handl|sklep|dino|lidl|lokal", text) else "local_hospital" if re.search("przychod|szpital|poradni", text) else "home" if "dom" in text.split() else "warehouse" if "hal" in text else "apartment"
            out["sites"].append({"title": r["title"], "at": r["at"], "state": state_text(r), "sign": sign, "url": f"/co-tu-powstaje/{r['id']}/"})
    for r in works:
        if r.get("status") != "zakonczone" and (at := (r.get("marker") or {}).get("at")):
            out["works"].append({"title": r["title"], "at": [at], "state": f"potrwa do: {r['to_text']}" if r.get("to_text") else "trwa", "url": f"/informacje/{r['slug']}/"})
    return out


def moved(url: str, title: str) -> str:
    """A page that only leads to another one."""
    return f'<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="robots" content="noindex"><title>{title}</title><link rel="canonical" href="{url}"><meta http-equiv="refresh" content="0;url={url}"><a href="{url}">{title}</a></html>'


def write_pages(out: Path, base: str, folder: Path, around: dict, now: datetime) -> list[tuple[str, str, str, str]]:
    """Every page, their files and the data they can be taken back from; returns their sitemap entries."""
    root = out / ROOT
    shutil.rmtree(root, ignore_errors=True)
    data = load(folder)
    try:
        pages = json.loads((folder / DIR / "sprawy.json").read_text())
    except (OSError, ValueError):
        pages = []
    if not data or not pages:
        return []
    for x in pages:
        x["m"] = pytania.exact(x["m"], x["t"], [o["q"] for o in x["l"]])
    root.mkdir(parents=True)
    calendar, base = (WEB / "kalendarz.html").read_text(encoding="utf-8"), base.rstrip("/")
    css = (WEB / "sprawy" / "strona.css").read_text(encoding="utf-8")
    js = (WEB / "sprawy" / "strona.js").read_text(encoding="utf-8").replace("/*__MOTYW__*/", (WEB / "motyw.js").read_text(encoding="utf-8"), 1).replace("/*__SPRING__*/", re.search(r"const SPRING = \{.*?\n\};", calendar, re.S)[0], 1)
    for name, text in (("strona.css", css), ("strona.js", js), ("sprawy.json", json.dumps(pages, ensure_ascii=False, separators=(",", ":")))):
        (root / name).write_text(text, encoding="utf-8")
    for figure in ("radny.svg", "radna.svg"):
        shutil.copyfile(WEB / "sprawy" / figure, root / figure)
    shutil.copyfile(WEB / "herb-tarnow.svg", root / "herb.svg")
    ver = lambda t: hashlib.sha1(t.encode()).hexdigest()[:10]  # noqa: E731
    who, council, urls, shell = People(data), out / COUNCIL / "strona.css", [], nawigacja.fill((WEB / "sprawy" / "strona.html").read_text(encoding="utf-8"))
    bodies = [body(x, pages, who, around, now.date()) for x in pages]
    icons = {"brightness_auto", "light_mode", "dark_mode"} | set(re.findall(r'class="ms"[^>]*>([a-z_0-9]+)<', shell + "".join(bodies)))
    for key, value in {"ICONS": ",".join(sorted(icons)), "CSS": ver(css), "JS": ver(js), "BASE": ver(council.read_text(encoding="utf-8")) if council.exists() else "0"}.items():
        shell = shell.replace(f"__{key}__", value)
    for x, text in zip(pages, bodies, strict=True):
        url = f"{base}/{ROOT}/{x['a']}/"
        crumbs = [("Jak kto głosował", f"{base}/{COUNCIL}/"), ("Pytania", f"{base}/{COUNCIL}/pytania/"), (x["t"], url)]
        ld = json.dumps({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": i, "name": n, "item": u} for i, (n, u) in enumerate(crumbs, 1)]}, ensure_ascii=False).replace("</", "<\\/")
        page = shell.replace("<!--MAP-CSS-->", f'<link rel="stylesheet" href="{LIBRE}.css">\n' if 'id="sp-m"' in text else "").replace("<!--MAP-JS-->", f'<script src="{LIBRE}.js" defer></script>\n' if 'id="sp-m"' in text else "").replace("<!--LD-->", f'<script type="application/ld+json">{ld}</script>')
        for key, value in {"TITLE": x["g"], "DESC": x["e"], "URL": url}.items():
            page = page.replace(f"__{key}__", escape(value, quote=True))
        d = root / x["a"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(page.replace("<!--TEXT-->", text, 1), encoding="utf-8")
        urls.append((url, x["z"], "monthly", "0.6"))
    (root / "index.html").write_text(moved(f"{base}/{COUNCIL}/pytania/", "Pytania radnych do miasta"), encoding="utf-8")
    return urls
