"""The lines of the city's streets, for a question about a whole street (rada/pytania.py): python scripts/ulice.py [answer.json].
Made once from OpenStreetMap (ODbL) into src/tarnow_events/web/rada/ulice.json: {street, as in the register of addresses: [its name on the map, [[[lon, lat], ...], ...]]}.
Run it again when streets are added. answer.json: what Overpass said before, instead of asking it."""

import json
import re
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from tarnow_events.informacje.streets import _key, name_matches  # noqa: E402
from tarnow_events.rada import pytania  # noqa: E402

ASK = "[out:json][timeout:90];way[highway][name](around:9500,50.0121,20.9858);out geom tags;"
BY_FOOT = {"footway", "path", "steps", "cycleway", "pedestrian", "track"}
NEAR = 400  # metres from a house of the street: farther is another town's street of that name


def simpler(line: list[list[float]], off: float = 2.5) -> list[list[float]]:
    """Without the points nearer than that (metres) to the straight line between their neighbours."""
    if len(line) < 3:
        return line
    (ax, ay), (bx, by) = line[0], line[-1]
    kx, ky = 71500, 111320
    dx, dy = (bx - ax) * kx, (by - ay) * ky
    n = (dx * dx + dy * dy) ** .5
    far = [abs(dx * (y - ay) * ky - dy * (x - ax) * kx) / n if n else (((x - ax) * kx) ** 2 + ((y - ay) * ky) ** 2) ** .5 for x, y in line[1:-1]]
    k = max(range(len(far)), key=far.__getitem__)
    return simpler(line[:k + 2], off)[:-1] + simpler(line[k + 1:], off) if far[k] > off else [line[0], line[-1]]


def bare(name: str) -> str:
    return _key(re.sub(r"^(?:Aleja|Ulica) ", "", name))


def main(said: str | None) -> None:
    data = json.loads(Path(said).read_text()) if said else httpx.post("https://overpass-api.de/api/interpreter", data={"data": ASK}, headers={"User-Agent": "events-calendar/1.0"}, timeout=120).json()
    ways, out = [w for w in data["elements"] if w.get("geometry")], {}
    for street, houses in pytania._streets().items():
        near = [w for w in ways if name_matches(w["tags"]["name"], street) or bare(w["tags"]["name"]) == bare(street)]
        near = [w for w in near if min(pytania._metres([p["lon"], p["lat"]], h) for p in w["geometry"] for h in houses.values()) <= NEAR]
        # the very name, then without "Aleja" (the register has "Jana Pawła II", the map also a square of that name), then one like it
        same = [w for w in near if _key(w["tags"]["name"]) == _key(street)] or [w for w in near if bare(w["tags"]["name"]) == bare(street)] or near
        if len({_key(w["tags"]["name"]) for w in same}) > 1:  # two streets answer to it: neither is sure
            continue
        same = [w for w in same if w["tags"]["highway"] not in BY_FOOT] or same
        if same:
            out[street] = [same[0]["tags"]["name"], [simpler([[round(p["lon"], 5), round(p["lat"], 5)] for p in w["geometry"]]) for w in same]]
    f = Path(__file__).parent.parent / "src/tarnow_events/web/rada/ulice.json"
    f.write_text(json.dumps(dict(sorted(out.items())), ensure_ascii=False, separators=(",", ":")))
    print(len(out), "of", len(pytania._streets()), "streets,", f.stat().st_size // 1024, "KB; without a line:", ", ".join(s for s in pytania._streets() if s not in out)[:600])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
