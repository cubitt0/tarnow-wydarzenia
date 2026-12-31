""""Gdzie się ukryć?" at the bottom of /informacje/syreny/: the fire service's shelter points in Tarnów and the county of Tarnów.

The list is the State Fire Service's open data (dane.gov.pl, set 28058, CC BY 4.0): one file for the whole country, made again
every week. It is read once in REFRESH_DAYS; a failure or a suddenly short list keeps the last good one, and before the first
reading the one in the package (schronienie.json). These are ordinary buildings, not purpose-built shelters, and the page says so.

Two slips of the register are put right without anyone's help: a street written surname first ("Kołłątaja Hugona 6") gets the
city's own name for it, and a point far from its address goes to the address (one stood 80 km away, 31.12.2026). The addresses
are those of /wybory/ (web/wybory/)."""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from .. import http, wybory

log = logging.getLogger(__name__)

URL = "https://gdziesieukryc.pl/PS_XML/punkty_schronienia.csv"
SEED = Path(__file__).with_name("schronienie.json")
FILE = "informacje/schronienie.json"
REFRESH_DAYS = 6
KEEP_SHARE = 0.6  # a new list shorter than this share of the last one is taken for a broken file
CITY, COUNTY = "Tarnów", "pow. tarnowski"
KINDS = {"Całodobowa": 0, "Określone godziny": 1, "Na żądanie": 2}
SAID = ("czynne całą dobę", "w określonych godzinach", "na żądanie")
BOX = (49.65, 50.3, 20.6, 21.4)  # the county, roughly: a point outside it with no known address is left out
FAR_KM = 1.5
_TITLES = {"ks.", "św.", "gen.", "generała", "księdza"}


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot((a[0] - b[0]) * 111.32, (a[1] - b[1]) * 111.32 * math.cos(math.radians(a[0])))


def _words(street: str) -> frozenset[str]:
    return frozenset(w for w in re.split(r"[\s-]+", street.lower()) if w and w not in _TITLES)


def city_streets() -> dict[frozenset[str], tuple[str, dict]]:
    """The city's streets by their words, whatever their order: (the city's name, {number: [district, lon, lat]})."""
    rows = json.loads((wybory.DATA / "adr" / f"{wybory.CITY}.json").read_text(encoding="utf-8"))
    return {_words(k.split("|", 1)[1]): (k.split("|", 1)[1], v) for k, v in rows.items() if "|" in k}


def _name(address: str) -> str:
    a = re.sub(r"^(\d+\s?\w?), (.+)$", r"\2 \1", address.strip())  # "89, Filipowice"
    a = re.sub(r"^ul\. (?=Rynek\b)", "", a)
    return re.sub(r"^ul\. (?=Dworcowy\b)", "pl. ", a)


def _house(numbers: dict, number: str) -> tuple[float, float] | None:
    """The house's own point, or the one with the same digits ("3" for "3A")."""
    at = numbers.get(number) or next((v for n, v in numbers.items() if re.match(r"\d+", n)[0] == re.match(r"\d+", number)[0]), None)
    return (at[2], at[1]) if at else None


def parse(text: str) -> list[list]:
    """[[lat, lon, address, kind], …] of the city and the county."""
    streets, out = city_streets(), []
    for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        if r["Wojewodztwo"] != "małopolskie" or r["Powiat"] not in (CITY, COUNTY) or r["Dostepnosc"] not in KINDS:
            continue
        try:
            at = float(r["Szerokosc geograficzna"]), float(r["Dlugosc geograficzna"])
        except ValueError:
            at = None
        name = _name(r["Adres"])
        if r["Powiat"] == CITY:
            name = name.removesuffix(", Tarnów")
            m = re.match(r"^(?:(ul|al|pl|os)\. )?(.+?) (\d\S*)$", name)
            if m and (known := streets.get(_words(m[2]))):
                name = " ".join(filter(None, (m[1] and m[1] + ".", known[0], m[3])))
                house = _house(known[1], m[3])
                if house and (not at or _km(at, house) > FAR_KM):
                    at = house
        if at and BOX[0] < at[0] < BOX[1] and BOX[2] < at[1] < BOX[3]:
            out.append([round(at[0], 5), round(at[1], 5), name, KINDS[r["Dostepnosc"]]])
    return sorted(out, key=lambda p: (p[3], p[2]))


def _load(path: Path) -> dict | None:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
        return got if got["points"] and got["d"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def known(cache_dir: Path) -> dict:
    """{d: the list's day, points}: the newer of the last good reading and the package's own."""
    return max(filter(None, (_load(cache_dir / FILE), _load(SEED))), key=lambda x: x["d"])


def read(cache_dir: Path, now: datetime) -> dict:
    """The list, read again when it is due; never breaks the build."""
    path, last = cache_dir / FILE, known(cache_dir)
    own = _load(path)
    if own and (now.date() - date.fromisoformat(own.get("read") or own["d"])).days < REFRESH_DAYS:
        return last
    try:
        resp = http.get(URL, retries=1)
        points = parse(resp.content.decode("utf-8-sig"))
        if len(points) < KEEP_SHARE * len(last["points"]):
            raise ValueError(f"{len(points)} points, {len(last['points'])} before")
        try:
            day = parsedate_to_datetime(resp.headers["last-modified"]).date()
        except (KeyError, TypeError, ValueError):
            day = now.date()
        new = {"d": day.isoformat(), "read": now.date().isoformat(), "points": points}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
        log.info("informacje: punkty schronienia: %d, stan na %s", len(points), new["d"])
        return new
    except Exception as e:  # noqa: BLE001
        log.warning("informacje: punkty schronienia z %s, nowe nieodczytane: %s", last["d"], str(e)[:160])
        return last


def page_data(data: dict) -> dict:
    """What the page needs: the points and, for the search, every place and street of the county (the house numbers come with
    a municipality's own file, /wybory/adr/<teryt>.json)."""
    votes = json.loads((wybory.DATA / "dane.json").read_text(encoding="utf-8"))
    return {"d": data["d"], "p": data["points"], "idx": votes["idx"], "gm": {k: v["n"] for k, v in votes["gm"].items()}, "city": wybory.CITY}
