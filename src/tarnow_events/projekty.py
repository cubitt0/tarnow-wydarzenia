"""What a building of /co-tu-powstaje/ (powstaje.py) is called by everybody but the register of permits: the estate's trade name, the
company that sells it, its site and its point on the map.

The names come from maps (OpenStreetMap's building sites; a directory of estates, when the settings give one) and only lead
to what the investor, the state or an article says: nothing from here is shown by itself. Nobody approves a match, so the
nearest building is never enough (Browary Tarnowskie stands 105 m from another company's blocks and 220 m from its own
pin): the point lies on the permit's plot, or on what became of it, or the company agrees too."""

from __future__ import annotations

import math
import re
from urllib.parse import urlparse

from . import inwestor, strony
from .inwestor import company, fold, street

BOX = (20.85, 49.95, 21.10, 50.10)  # the city and what touches it
SAME = 200  # metres: two maps' points of one estate
CLOSE = 400  # metres: a company's own building, from the pin or the plots
FAR = 700  # the same, from the middle of a street
WORKS = re.compile(r"(?i)\b(?:roz|prze)?budow\w*\b|remont|ulic")  # a description, not a name
PLAIN = re.compile(r"(?i)^(?:osiedle|apartamenty|mieszkania|rezydencja|inwestycja)\s+(?=\S{4})")


def metres(a: list, b: list) -> float:
    return math.hypot((a[0] - b[0]) * 71600, (a[1] - b[1]) * 111200)


def bare(name: str) -> str:
    return " ".join(re.findall(r"\w+", fold(PLAIN.sub("", name.strip()))))


def read_directory(text: str) -> list[dict]:
    """The estates in a page's data: objects with a name, a street, a point and the company's name, however deep they are quoted."""
    text = re.sub(r'\\+"', '"', text)
    out: dict[tuple, dict] = {}
    for part in re.split(r'(?="invest_id":)', text)[1:]:
        said = lambda k: (m[1].strip() if (m := re.search(rf'"{k}":"([^"]*)"', part)) else "")  # noqa: E731, B023
        try:
            at = [float(said("longitude")), float(said("latitude"))]
        except ValueError:
            continue
        dev = re.search(r'"developer":\{[^{}]*?"name":"([^"]*)"', part)
        if said("name") and BOX[0] < at[0] < BOX[2] and BOX[1] < at[1] < BOX[3]:
            out.setdefault((said("name"), *at), {"n": said("name"), "dev": dev[1].strip() if dev else "", "street": said("street"), "at": at, "web": ""})
    return list(out.values())


def read_map(sites: list[dict]) -> list[dict]:
    """OpenStreetMap's building sites that have a name of their own."""
    return [{"n": s["n"], "dev": s.get("op", ""), "street": s.get("street", ""), "at": s["at"], "web": (s.get("web") or [""])[0]}
            for s in sites if s.get("n") and not WORKS.search(s["n"])]


def together(projects: list[dict]) -> list[dict]:
    """One entry per estate: what the maps give under one name in one place adds up."""
    out: list[dict] = []
    for p in projects:
        mine, name = None, bare(p["n"])
        if not name:
            continue
        mine = next((q for q in out if bare(q["n"]) == name and metres(q["at"], p["at"]) < SAME), None)
        if mine:
            mine.update({k: p[k] for k in ("dev", "street", "web") if p.get(k) and not mine.get(k)})
        else:
            out.append(dict(p))
    return out


def same_company(a: str, b: str) -> bool:
    """ "Elbud Rogala" and "ELBUD ROGALA SP. Z O.O.", "Sąsiedzi Development" and "SĄSIEDZI DEVELOPMENT ABLEWICZA": one name begins the other."""
    x, y = (company(n).replace(" ", "") for n in (a, b))
    x, y = sorted((x, y), key=len)
    own = [w for w in strony.brand(a) if len(w) > 2 and w not in strony.COMMON]
    return len(x) > 5 and y.startswith(x) and bool(own)


def parent(plot: str) -> str:
    """The number a plot was divided from: 126301_1.0273.3/1 and 126301_1.0273.3/4 were both ...0273.3."""
    return plot.split("/")[0]


def precinct(plot: str) -> str:
    return plot.rsplit(".", 1)[0]


def inside(at: list, ring: list) -> bool:
    odd = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > at[1]) != (y2 > at[1]) and at[0] < (x2 - x1) * (at[1] - y1) / (y2 - y1) + x1:
            odd = not odd
    return odd


def evidence(p: dict, r: dict) -> int:
    """How well an estate and a permit's place agree: 4 the plot, 3 a plot divided since with the company or the street, 2 the company (or
    its site) nearby, 0 not at all. r: rings, dz, uls, inw, at (None: nobody knows), exact (at is from the plots), t, web (the investor's site)."""
    if p.get("plot") in r["dz"] or any(inside(p["at"], ring) for ring in r["g"]):
        return 4
    if r["t"] != "m":
        return 0
    host = lambda u: (urlparse(u or "").hostname or "").removeprefix("www.")  # noqa: E731
    firm = same_company(p["dev"], r["inw"]) if p["dev"] else bool(host(p["web"])) and host(p["web"]) == host(r.get("web"))
    road = bool(street(p["street"])) and any(inwestor.same_street(street(p["street"]), street(u)) for u in r["uls"])
    if not r["g"] and p.get("plot") and any(parent(d) == parent(p["plot"]) for d in r["dz"]) and (firm or road):
        return 3
    if firm and r["at"] and metres(p["at"], r["at"]) < (CLOSE if r["exact"] else FAR) and (road or not street(p["street"]) or not any(map(street, r["uls"]))):
        return 2
    return 0


def matched(projects: list[dict], recs: list[dict]) -> dict[str, dict]:
    """The estate of each place that surely has one. Two that agree equally well are none; an estate is one place's only."""
    out: dict[str, dict] = {}
    left, free = list(range(len(projects))), {r["id"]: r for r in recs}
    marks = {(n, r["id"]): e for n, p in enumerate(projects) for r in recs if (e := evidence(p, r))}
    for level in (4, 3, 2):
        now = [(n, i) for (n, i), e in marks.items() if e == level and n in left and i in free]
        for n, i in now:
            if sum(x == n for x, _ in now) == 1 and sum(y == i for _, y in now) == 1:
                out[i] = projects[n]
                left.remove(n)
                del free[i]
    # a permit under a fund's name, its plots renumbered: the only such flats of the precinct and the precinct's only estate without a permit
    lost = [r for r in free.values() if r["t"] == "m" and not r["g"] and r["at"]]
    for n in list(left):
        p = projects[n]
        if not p.get("plot") or any(m == n for m, _ in marks):
            continue
        mine = [r for r in lost if r["id"] in free and precinct(p["plot"]) in {precinct(d) for d in r["dz"]} and metres(p["at"], r["at"]) < CLOSE]
        rivals = [m for m in left if m != n and projects[m].get("plot") and precinct(projects[m]["plot"]) == precinct(p["plot"])]
        if len(mine) == 1 and not rivals:
            out[mine[0]["id"]] = p
            left.remove(n)
            del free[mine[0]["id"]]
    return out
