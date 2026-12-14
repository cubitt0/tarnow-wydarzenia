"""Region borders for the event map (dashed lines + faint hover areas): src/tarnow_events/web/mapy/regiony/.

    python3 scripts/regiony.py          # downloads into cache/regiony/ once, then builds
    python3 scripts/regiony.py --fresh  # downloads again (new boundaries)
    python3 scripts/regiony.py --cache DIR  # another download folder (cache/ is Docker's, owned by root)

Output, loaded by kalendarz.html only as needed:
  gminy.json      gmina borders and areas simplified for zoom < 10 (all that shows from afar) + Tarnów's osiedla
                  names; fetched with the map
  <x>_<y>.json    the detail (full gmina borders, towns, villages, osiedla) of one grid cell (CELL_LON x CELL_LAT degrees, ~22 x 21 km),
                  fetched once the map is zoomed in to it; a feature crossing cells is in each, with the same id
The build also writes the files' version into kalendarz.html (REGIONS_V), so browsers fetch the new ones.

Sources: the national boundary register PRG (GUGiK WFS, no key) for gminy and cadastral areas (obręby
ewidencyjne), and OpenStreetMap (Nominatim) for Tarnów's 16 osiedla, which PRG does not have.

Every border is built from the cadastral areas, which tile the land and share exact vertices with their
neighbours. An obręb belongs to one "place": a village (the obręb itself) or a town (all its numbered blocks);
each place to one gmina. A border's kind follows from what it separates:
  gmi  two different gminy (the dataset's outer edge counts too)
  mia  a town and the villages of its own urban-rural gmina
  obr  two villages of one gmina
  (two blocks of one town: no border)
Tarnów's osiedla add "os": edges shared by two osiedla. Their outer edges ("osx") are the city border, already a
"gmi" line from PRG (OSM's sits within ~0.2 m of it); osx lines only close the osiedla areas and are not drawn.
Lines run between junctions (where 3+ lines meet, or the kind or the pair of places on its sides changes) and are
simplified on their own, so neighbours never disagree; each area is the same simplified lines joined into rings,
so a hovered area's edge lies exactly on its dashed border.

Included: every gmina reaching into the 50 km circle around the Rynek (TE_RADIUS_KM), whole.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache" / "regiony"
OUT = ROOT / "src" / "tarnow_events" / "web" / "mapy" / "regiony"
PAGE = ROOT / "src" / "tarnow_events" / "web" / "kalendarz.html"
CELL_LON, CELL_LAT = 0.3, 0.2  # the same grid as REGION_CELL in kalendarz.html
LAT0, LON0, R_KM = 50.01246, 20.98836, 50.0  # Rynek, as in geo.py
KX = math.cos(math.radians(LAT0))
COARSE = 0.0005  # ~55 m: gmina borders from afar (zoom < 10, where a pixel is 50+ m)
TOL = {"gmi": 0.00012, "mia": 0.0001, "obr": 0.00012, "os": 0.00006, "osx": 0.00006}  # ~13 / 11 / 13 / 7 / 7 m
TARNOW = "126301_1"  # Tarnów's cadastral areas (urban gmina); its osiedla take over inside
# Tarnów's osiedla (jednostki pomocnicze) in OSM: relations 13413162–13413177.
OSIEDLA = [f"R{i}" for i in range(13413162, 13413178)]
PRG_WFS = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/PRG/WFS/AdministrativeBoundaries"
UA = {"User-Agent": "tarnow-wydarzenia region builder"}


def fetch(name: str, url: str, fresh: bool) -> Path:
    path = Path(sys.argv[sys.argv.index("--cache") + 1]) / name if "--cache" in sys.argv else CACHE / name
    if fresh or not path.exists():
        print("downloading", name, "…", flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = urlopen(Request(url, headers=UA), timeout=900).read()
        path.write_bytes(data)
        time.sleep(1)  # Nominatim: at most one request a second
    return path


def wfs(layer: str, bbox: tuple[float, float, float, float]) -> str:
    s, w, n, e = bbox
    return PRG_WFS + "?" + urlencode({"service": "WFS", "version": "2.0.0", "request": "GetFeature",
                                      "typeNames": f"ms:{layer}", "srsName": "EPSG:4326",
                                      "bbox": f"{s},{w},{n},{e},urn:ogc:def:crs:EPSG::4326"})


def km(lat: float, lon: float) -> float:
    return math.hypot((lat - LAT0) * 111.32, (lon - LON0) * 111.32 * KX)


def members(path: Path):
    """(kod, [ring of (lon, lat)]) per feature of a PRG GML file (EPSG:4326 lists lat first)."""
    s = path.read_text(encoding="utf-8")
    for m in s.split("<wfs:member>")[1:]:
        kod = re.search(r"<ms:JPT_KOD_JE>([^<]*)<", m).group(1)
        rings = []
        for pl in re.findall(r"<gml:posList[^>]*>([^<]*)<", m):
            v = pl.split()
            rings.append([(float(v[i + 1]), float(v[i])) for i in range(0, len(v), 2)])
        yield kod, rings


def inside(x: float, y: float, ring) -> bool:
    c = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def key(a, b):
    return (a, b) if a < b else (b, a)


def dp(pts, tol):
    """Douglas–Peucker (longitude scaled to metres like latitude)."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        x1, y1 = pts[a][0] * KX, pts[a][1]
        x2, y2 = pts[b][0] * KX, pts[b][1]
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy)
        best, bi = -1.0, None
        for i in range(a + 1, b):
            px, py = pts[i][0] * KX, pts[i][1]
            d = abs(dy * (px - x1) - dx * (py - y1)) / L if L else math.hypot(px - x1, py - y1)
            if d > best:
                best, bi = d, i
        if bi is not None and best > tol:
            keep[bi] = True
            stack += [(a, bi), (bi, b)]
    return [p for p, k in zip(pts, keep) if k]


def simplify(pts, tol):
    if pts[0] == pts[-1] and len(pts) > 3:  # a closed ring: split so the simplification keeps a shape
        h = len(pts) // 2
        a, b = dp(pts[:h + 1], tol), dp(pts[h:], tol)
        return a + b[1:]
    return dp(pts, tol)


def ring_area(r) -> float:
    return sum((x1 * KX) * y2 - (x2 * KX) * y1 for (x1, y1), (x2, y2) in zip(r, r[1:])) / 2


def assemble(parts):
    """Join lines end to end into closed rings; outer rings with their holes, as MultiPolygon coordinates."""
    parts = [p for p in parts if len(p) >= 2]
    ends = defaultdict(list)
    for i, p in enumerate(parts):
        ends[p[0]].append(i)
        ends[p[-1]].append(i)
    left, rings = set(range(len(parts))), []
    while left:
        i = left.pop()
        ring = list(parts[i])
        while ring[-1] != ring[0]:
            nxt = next((j for j in ends[ring[-1]] if j in left), None)
            if nxt is None:
                break
            left.discard(nxt)
            p = parts[nxt]
            ring += p[1:] if p[0] == ring[-1] else p[::-1][1:]
        if ring[-1] == ring[0] and len(ring) >= 4:
            rings.append(ring)
    rings.sort(key=lambda r: -abs(ring_area(r)))
    polys: list[list] = []
    for r in rings:  # a ring inside an odd number of bigger rings is a hole of the innermost outer one
        x, y = r[len(r) // 3]
        holders = [p for p in polys if inside(x, y, p[0])]
        depth = sum(1 for p in polys for q in p if inside(x, y, q))
        if depth % 2 and holders:
            holders[-1].append(r)
        else:
            polys.append([r])
    return [[[list(p) for p in ring] for ring in poly] for poly in polys]


def label_point(ring):
    """The interior point farthest from the edge (grid search): where an osiedle's name goes."""
    r = [(x * KX, y) for x, y in ring]
    xs, ys = [p[0] for p in r], [p[1] for p in r]
    edges = list(zip(r, r[1:]))

    def seg(px, py, a, b):
        (x1, y1), (x2, y2) = a, b
        dx, dy = x2 - x1, y2 - y1
        t = max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy or 1)))
        return math.hypot(px - x1 - t * dx, py - y1 - t * dy)

    best, bd, n = None, -1.0, 60
    for i in range(n + 1):
        for j in range(n + 1):
            x = min(xs) + (max(xs) - min(xs)) * i / n
            y = min(ys) + (max(ys) - min(ys)) * j / n
            if inside(x, y, r):
                d = min(seg(x, y, a, b) for a, b in edges)
                if d > bd:
                    best, bd = (x / KX, y), d
    return best


def main() -> None:
    fresh = "--fresh" in sys.argv
    dlat, dlon = R_KM / 111.32, R_KM / (111.32 * KX)
    circle_box = (LAT0 - dlat, LON0 - dlon, LAT0 + dlat, LON0 + dlon)

    # Gminy reaching the circle (6-digit TERYT), drawn whole.
    gmi_path = fetch("gminy.gml", wfs("A03_Granice_gmin", circle_box), fresh)
    gminy, box = set(), [90.0, 180.0, -90.0, -180.0]
    for kod, rings in members(gmi_path):
        if any(km(lat, lon) <= R_KM for r in rings for lon, lat in r[::5]) or any(inside(LON0, LAT0, r) for r in rings):
            gminy.add(kod[:6])
            for r in rings:
                for lon, lat in r:
                    box = [min(box[0], lat), min(box[1], lon), max(box[2], lat), max(box[3], lon)]
    # Their cadastral areas, and the neighbours beyond (a border's kind needs both sides).
    obr_box = (box[0] - 0.03, box[1] - 0.04, box[2] + 0.03, box[3] + 0.04)
    obr_path = fetch("obreby.gml", wfs("A06_Granice_obrebow_ewidencyjnych", tuple(round(v, 3) for v in obr_box)), fresh)
    os_path = fetch("osiedla.geojson", "https://nominatim.openstreetmap.org/lookup?" + urlencode(
        {"osm_ids": ",".join(OSIEDLA), "format": "geojson", "polygon_geojson": 1}), fresh)
    print("gminy:", len(gminy))

    def town(k: str) -> bool:  # obręb kod "121605_4.0001": 1 = urban gmina, 4 = town of an urban-rural gmina
        return k[7:8] in ("1", "4")

    def place(k: str | None) -> str | None:
        if k is None or k[:6] not in gminy:
            return None
        return k[:8] if town(k) else k

    owners = defaultdict(list)
    for kod, rings in members(obr_path):
        for r in rings:
            for a, b in zip(r, r[1:]):
                if a != b:
                    owners[key(a, b)].append(kod)
    edges = {}  # edge -> (kind, (place, place))
    for e, ks in owners.items():
        a, b = ks[0], (ks[1] if len(ks) > 1 else None)
        pa, pb = place(a), place(b)
        if (pa is None and pb is None) or pa == pb:
            continue
        if b is None or a[:6] != b[:6]:
            kind = "gmi"
        elif town(a) != town(b):
            kind = "mia"
        else:
            kind = "obr"
        edges[e] = (kind, tuple(sorted((pa or "", pb or ""))))

    osm = json.loads(os_path.read_text(encoding="utf-8"))
    if len(osm["features"]) != len(OSIEDLA):
        sys.exit(f"Nominatim returned {len(osm['features'])} of {len(OSIEDLA)} osiedla")
    os_own = defaultdict(list)
    for f in osm["features"]:
        g = f["geometry"]
        for poly in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]):
            for r in poly:
                r = [tuple(p) for p in r]
                for a, b in zip(r, r[1:]):
                    if a != b:
                        os_own[key(a, b)].append("OS:" + f["properties"]["name"])
    for e, ns in os_own.items():
        edges[e] = ("os" if len(ns) >= 2 else "osx", tuple(sorted((ns + [""])[:2])))

    # Chain edges into lines between junctions.
    adj = defaultdict(list)
    for (a, b), tag in edges.items():
        adj[a].append((b, tag))
        adj[b].append((a, tag))

    def is_node(v) -> bool:
        n = adj[v]
        return len(n) != 2 or n[0][1] != n[1][1]

    used, lines = set(), []

    def walk(start, nxt):
        pts = [start, nxt]
        used.add(key(start, nxt))
        prev, cur = start, nxt
        while not is_node(cur) and cur != start:
            (p, _), (q, _) = adj[cur]
            n = q if p == prev else p
            if key(cur, n) in used:
                break
            used.add(key(cur, n))
            pts.append(n)
            prev, cur = cur, n
        return pts

    for v in list(adj):
        if is_node(v):
            for n, tag in adj[v]:
                if key(v, n) not in used:
                    lines.append((tag[0], tag[1], walk(v, n)))
    for v in list(adj):  # closed rings with no junction at all
        for n, tag in adj[v]:
            if key(v, n) not in used:
                lines.append((tag[0], tag[1], walk(v, n)))

    r5 = lambda p: (round(p[0], 5), round(p[1], 5))  # ~1 m; the same rounding everywhere keeps junctions shared
    simple = []
    for kind, sides, pts in lines:
        s = []
        for p in map(r5, simplify(pts, TOL[kind])):
            if not s or s[-1] != p:
                s.append(p)
        if len(s) >= 2:
            simple.append((kind, sides, s))

    coarse = []  # (gmina sides, points) for gminy.json
    for kind, sides, pts in lines:
        if kind == "gmi":
            c = []
            for p in map(r5, simplify(pts, COARSE)):
                if not c or c[-1] != p:
                    c.append(p)
            if len(c) >= 2:
                coarse.append((sides, c))
    by_place, by_gmina, by_os = defaultdict(list), defaultdict(list), defaultdict(list)
    for kind, sides, pts in simple:
        if kind in ("os", "osx"):
            for s in sides:
                if s:
                    by_os[s].append(pts)
            continue
        for s in sides:
            if s:
                by_place[s].append(pts)
    for sides, pts in coarse:
        ga, gb = (s[:6] if s else "" for s in sides)
        if ga != gb:
            for g in (ga, gb):
                if g in gminy:
                    by_gmina[g].append(pts)
    areas = [("gmi", parts) for parts in by_gmina.values()]
    areas += [("tarnow" if u == TARNOW else "loc", parts) for u, parts in by_place.items()]
    areas += [("os", parts) for parts in by_os.values()]

    labels = []
    for f in osm["features"]:
        name = f["properties"]["name"]
        g = f["geometry"]
        ring = max(([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]), key=lambda p: len(p[0]))[0]
        lon, lat = label_point(ring)
        labels.append({"type": "Feature", "properties": {"name": "Legionów" if name.startswith("Legionów") else name},
                       "geometry": {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]}})
    tarnow = max((r for kod, rs in members(gmi_path) if kod.startswith("126301") for r in rs), key=len)
    names = {f["properties"]["name"] for f in osm["features"]} | {"Legionów"}

    J = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    lines_f = [{"type": "Feature", "id": i, "properties": {"k": kind}, "geometry": {"type": "LineString", "coordinates": pts}}
               for i, (kind, _, pts) in enumerate(simple) if kind != "osx"]
    areas_f = [{"type": "Feature", "id": i, "properties": {"u": u}, "geometry": {"type": "MultiPolygon", "coordinates": geom}}
               for i, (u, geom) in enumerate((u, assemble(parts)) for u, parts in areas) if geom]
    fc = lambda fs: {"type": "FeatureCollection", "features": fs}
    n = len(simple)  # coarse lines get ids after the detailed ones
    files = {"gminy.json": {
        "lines": fc([{"type": "Feature", "id": n + i, "properties": {"k": "gmi0"},
                      "geometry": {"type": "LineString", "coordinates": pts}} for i, (_, pts) in enumerate(coarse)]),
        "areas": fc([f for f in areas_f if f["properties"]["u"] == "gmi"]),
        "labels": fc(labels),
        # Tarnów's outline and its osiedla's names: the base map's own (smaller) names for them are hidden there.
        "tarnow": {"type": "Polygon", "coordinates": [[list(r5(p)) for p in dp(tarnow, 0.0003)]]},
        "names": sorted(names | {f"Osiedle {n}" for n in names} | {f"osiedle {n}" for n in names}),
    }}

    def cells(f):
        g = f["geometry"]
        pts = g["coordinates"] if g["type"] == "LineString" else [p for poly in g["coordinates"] for p in poly[0]]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        for x in range(math.floor(min(xs) / CELL_LON), math.floor(max(xs) / CELL_LON) + 1):
            for y in range(math.floor(min(ys) / CELL_LAT), math.floor(max(ys) / CELL_LAT) + 1):
                yield f"{x}_{y}"

    detail = defaultdict(lambda: {"lines": [], "areas": []})
    for f in lines_f:
        for c in cells(f):
            detail[c]["lines"].append(f)
    for f in areas_f:
        if f["properties"]["u"] != "gmi":
            for c in cells(f):
                detail[c]["areas"].append(f)
    for c, d in detail.items():
        files[f"{c}.json"] = {"lines": fc(d["lines"]), "areas": fc(d["areas"])}
    files["gminy.json"]["cells"] = sorted(detail)

    if OUT.exists():
        for old in OUT.glob("*.json"):
            old.unlink()
    OUT.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1()
    for name, data in sorted(files.items()):
        text = J(data)
        (OUT / name).write_text(text, encoding="utf-8")
        digest.update(name.encode() + text.encode())
    version = digest.hexdigest()[:10]
    page = PAGE.read_text(encoding="utf-8")
    page, n = re.subn(r'const REGIONS_V = "[^"]*";', f'const REGIONS_V = "{version}";', page)
    if n != 1:
        sys.exit("REGIONS_V not found in kalendarz.html")
    PAGE.write_text(page, encoding="utf-8")
    sizes = sorted(((OUT / n).stat().st_size // 1024 for n in files if n != "gminy.json"), reverse=True)
    print(f"{OUT.relative_to(ROOT)}/: gminy.json {(OUT / 'gminy.json').stat().st_size // 1024} KiB, "
          f"{len(detail)} cells (largest {sizes[:3]} KiB, all {sum(sizes)} KiB), version {version}")


if __name__ == "__main__":
    main()
