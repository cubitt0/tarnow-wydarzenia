"""/ceny-mieszkan/: what flats in Tarnów really cost, estate by estate, and what a reader can buy for their sum.

Two official sources, no AI:
- the state's register of real estate prices (Rejestr Cen Nieruchomości, GUGiK's WFS): every sale from the notaries' deeds.
  Counted: whole flats sold on the free market. Prices are of the last twelve months the register has; the years before
  only show how they changed. New and second-hand flats are never put together: a year with many new ones looked like a jump.
- the developers' own price lists on dane.gov.pl, which the developers' act has them publish (art. 19b): the flats for sale
  now. Whose lists to read is found by itself: the companies with a permit for flats (powstaje.py) and those of the known
  estates, by their whole name.

What a source does not give, its last good data keep (FILE); a price list older than LIST_DAYS is not shown any more. The
estates' boundaries are OpenStreetMap's, their names and the names and points of the projects known on 31.12.2026 are in ceny.json."""

from __future__ import annotations

import collections
import csv
import hashlib
import io
import json
import logging
import math
import re
import shutil
import statistics
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html import escape, unescape
from pathlib import Path

import httpx

from . import http, inwestor, nawigacja, wybory
from .inwestor import company, fold, same_street
from .projekty import inside

log = logging.getLogger(__name__)

WEB = Path(__file__).with_name("web")
SEED = Path(__file__).with_name("ceny.json")
ESTATES = WEB / "ceny" / "osiedla.json"
FILE = "ceny/stan.json"
ROOT = "ceny-mieszkan"

REGISTER = "https://mapy.geoportal.gov.pl/wss/service/rcn"
TERYT = "1263"  # the city
BOX = "233000,634000,247000,650000,urn:ogc:def:crs:EPSG::2180"  # it and a little around it, northing first
PAGE, PAGES, AT_ONCE = 1000, 40, 4
SECONDS = 30  # one page of the register, which takes one
TOGETHER, COPY_DAYS = 10, 2  # pages asked for at once where it does not answer (the city has 9), and how old their copies may be
LEAST = 0.9  # of the sales known before: a shorter answer is a broken one
YEARS = 10  # of the graph

MIN, FEW, BLOCK = 15, 5, 3  # sales in twelve months: for an estate's price, for a rough one, for one block's
SIZES = [(0, 40), (40, 55), (55, 70), (70, 999)]
LIST_DAYS = 30
ASK_DAYS = 14  # a company without a list, or without flats in Tarnów, is looked up again this much later
NEW_PER_BUILD = 6  # companies looked up in one build
PATIENCE = 6  # days an answer on its way is counted as work left (stages.save_turn)
MAX_UNPACKED = 40 * 1024 * 1024
CITY_BOX = (20.88, 49.95, 21.07, 50.08)


_silent: set[str] = set()  # did not answer in this build


# ── the register of prices ───────────────────────────────────────────────────────────────────────
def to_wgs(north: float, east: float) -> list[float]:
    """EPSG:2180 (Poland's grid) to longitude and latitude."""
    a, f, k = 6378137.0, 1 / 298.257222101, .9993
    e2 = f * (2 - f)
    ep, m = e2 / (1 - e2), (north + 5300000) / k
    mu, q = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256)), (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p = (mu + (3 * q / 2 - 27 * q**3 / 32) * math.sin(2 * mu) + (21 * q * q / 16 - 55 * q**4 / 32) * math.sin(4 * mu)
         + 151 * q**3 / 96 * math.sin(6 * mu) + 1097 * q**4 / 512 * math.sin(8 * mu))
    c, t, n = ep * math.cos(p) ** 2, math.tan(p) ** 2, a / math.sqrt(1 - e2 * math.sin(p) ** 2)
    r, d = a * (1 - e2) / (1 - e2 * math.sin(p) ** 2) ** 1.5, (east - 500000) / (n * k)
    lat = p - n * math.tan(p) / r * (d * d / 2 - (5 + 3 * t + 10 * c - 4 * c * c - 9 * ep) * d**4 / 24
                                     + (61 + 90 * t + 298 * c + 45 * t * t - 252 * ep - 3 * c * c) * d**6 / 720)
    lon = math.radians(19) + (d - (1 + 2 * t + c) * d**3 / 6 + (5 - 2 * c + 28 * t - 3 * c * c + 8 * ep + 24 * t * t) * d**5 / 120) / math.cos(p)
    return [round(math.degrees(lon), 5), round(math.degrees(lat), 5)]


def _address(n: int) -> str:
    return str(httpx.URL(REGISTER, params={"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "ms:lokale", "COUNT": PAGE, "STARTINDEX": n * PAGE, "BBOX": BOX}))


def _checked(r: httpx.Response) -> str:
    if r.status_code != 200 or "FeatureCollection" not in r.text[:3000]:
        raise ValueError(f"not a page of the register: {r.status_code} {r.text[:120]!r}")
    return r.text


def _page_of(n: int) -> str:
    return _checked(http.client().get(_address(n), timeout=SECONDS))


def _copies(first: int) -> list[str]:
    """The next pages from the proxy's copy; those it has not are asked for together, and Waiting says so."""
    got = [http.proxy_copy(_address(n), COPY_DAYS) for n in range(first, first + TOGETHER)]
    if not all(got):
        raise inwestor.Waiting("the register of prices")
    return [_checked(r) for r in got]


def rows_of(xml: str) -> list[dict]:
    out = []
    for f in re.findall(r"<ms:lokale .*?</ms:lokale>", xml, re.S):
        row = {k: unescape(v).strip() for k, v in re.findall(r"<ms:(\w+)(?: [^>]*)?>(?:<gml:timePosition>)?([^<]*)", f)}
        if (at := re.search(r"<gml:pos>([\d.]+) ([\d.]+)", f)) and row.get("TERYT") == TERYT:
            out.append({**row, "at": (float(at[1]), float(at[2]))})
    return out


def register() -> list[dict]:
    """Every sale of premises the register has in the city; raises when any part of it cannot be read."""
    rows, n, answers = {}, 0, not (_silent and http.copies())
    while n < PAGES:
        try:
            if answers:
                with ThreadPoolExecutor(AT_ONCE) as pool:
                    got = list(pool.map(_page_of, range(n, n + AT_ONCE)))
        except httpx.TransportError:
            if not http.copies():
                raise
            _silent.add(REGISTER)  # not waited for again when the stage is done once more
            rows, n, answers = {}, 0, False  # from the start, so that all its pages are of one day
        if not answers:
            got = _copies(n)
        for xml in got:
            rows.update({r["gid"]: r for r in rows_of(xml)})
        if any(xml.count("<ms:lokale ") < PAGE for xml in got):
            return list(rows.values())
        n += len(got)
    raise ValueError("the register has more pages than it can")


def _number(s) -> float:
    try:
        return float(re.sub(r"[\s\u00a0]|zł", "", str(s)).replace(",", "."))
    except ValueError:
        return 0


def estates() -> dict[str, list]:
    return json.loads(ESTATES.read_text(encoding="utf-8"))


def estate_at(at: list, all_of: dict[str, list]) -> str:
    return next((n for n, rings in all_of.items() if sum(inside(at, r[:-1]) for r in rings) % 2), "")


def sales_of(rows: list[dict], all_of: dict[str, list]) -> list[dict]:
    """The sales that say what a flat costs: d day, p price, a m², n new, o estate, at, ul, nr."""
    in_deed, seen, out = collections.Counter(r.get("TRAN_LOKALNY_ID_IIP") for r in rows), set(), []
    for r in rows:
        said = lambda k: r.get(k, "")  # noqa: E731, B023
        day, size, market = said("DOK_DATA")[:10], _number(said("LOK_POW_UZYT")), said("TRAN_RODZAJ_RYNKU")
        if said("LOK_FUNKCJA") != "mieszkalna" or said("TRAN_RODZAJ_TRANS") != "wolnyRynek" or said("NIER_UDZIAL") not in ("", "1/1") or not market \
                or not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            continue
        # the flat's own price; the deed's only when the deed sold nothing else
        price = _number(said("LOK_CENA_BRUTTO")) or (in_deed[said("TRAN_LOKALNY_ID_IIP")] == 1 and (_number(said("NIER_CENA_BRUTTO")) or _number(said("TRAN_CENA_BRUTTO")))) or 0
        if not 15 <= size <= 250 or not 1500 <= price / size <= 16000:
            continue
        key = (said("LOK_ID_LOKALU"), day, price, size)
        if key[0] and key in seen:
            continue
        seen.add(key)
        at = to_wgs(*r["at"])
        if not (o := estate_at(at, all_of)):
            continue
        where = dict(x.split(":", 1) for x in unescape(said("LOK_ADRES")).split(";") if ":" in x)
        out.append({"d": day, "p": round(price), "a": size, "n": int("Pierw" in market), "o": o, "at": at, "ul": where.get("UL", ""), "nr": where.get("NR_PORZ", "")})
    return sorted(out, key=lambda s: (s["d"], s["ul"], s["nr"], s["a"], s["p"]))


# ── the developers' price lists ──────────────────────────────────────────────────────────────────
def _xlsx(raw: bytes) -> list[list[str]]:
    """The first sheet's cells. A file that unpacks to too much is refused."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
            raise ValueError("price list too big")
        text = lambda name: z.read(name).decode("utf-8", "replace") if name in z.namelist() else ""  # noqa: E731
        shared = [unescape("".join(re.findall(r"<t[^>]*>([^<]*)", x))) for x in re.findall(r"<si>(.*?)</si>", text("xl/sharedStrings.xml"), re.S)]
        sheet = text(next(iter(sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))), ""))
    out = []
    for r in re.findall(r"<row [^>]*>(.*?)</row>", sheet, re.S):
        row = {}
        for ref, attrs, body in re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
            n = 0
            for ch in ref:
                n = n * 26 + ord(ch) - 64
            v = (re.search(r"<v>([^<]*)", body or "") or ["", ""])[1]
            row[n - 1] = (shared[int(v)] if v.isdigit() and int(v) < len(shared) else "") if 't="s"' in attrs else unescape(v or "".join(re.findall(r"<t[^>]*>([^<]*)", body or "")))
        out.append([row.get(i, "") for i in range(max(row, default=-1) + 1)])
    return out


def _day(s: str) -> str:
    """A plain date, or Excel's number of a day."""
    if re.fullmatch(r"\d{5}(\.\d+)?", s := str(s).strip()):
        return (date(1899, 12, 30) + timedelta(int(float(s)))).isoformat()
    if m := re.match(r"(\d\d)[.-](\d\d)[.-](20\d\d)", s):
        return f"{m[3]}-{m[2]}-{m[1]}"
    return s[:10] if re.match(r"20\d\d-\d\d-\d\d", s) else ""


def _from_json(text: str) -> list[dict]:
    rows = json.loads(text)
    if isinstance(rows, dict):
        rows = next((v for v in rows.values() if isinstance(v, list)), [])
    out = []
    for x in rows:
        flat, before = {}, []

        def fields(d):
            for k, v in d.items():
                if isinstance(v, dict):
                    fields(v)  # noqa: B023
                elif isinstance(v, list):
                    before.extend((_day(q.get("Data", "")), _number(q.get("Cena", ""))) for q in v if isinstance(q, dict))  # noqa: B023
                else:
                    flat.setdefault(fold(k), str(v if v is not None else "").strip())  # noqa: B023
        if not isinstance(x, dict):
            continue
        fields(x)
        said = lambda *names: next((v for n in names for k, v in flat.items() if k.startswith(n) and v), "")  # noqa: E731, B023
        if fold(said("miasto", "miejscowosc")) != "tarnow" or not (fold(said("status")) or "wolne").startswith(("woln", "dostepn", "na sprzedaz")):
            continue
        full, metre = _number(flat.get("cena")), _number(said("cena za m"))
        price = _number(said("cena promocyjna")) or full
        out.append({"i": said("nazwa inwestycji"), "u": said("ulica"), "nr": said("budynek", "numer budynku"), "id": said("identyfikator", "numer lokalu", "nr lokalu"), "p": price,
                    "a": _number(said("powierzchnia")) or (round(full / metre, 1) if metre else 0), "od": _day(said("data")), "at": None, "was": before})
    return out


def _from_table(rows: list[list]) -> list[dict]:
    """The ministry's columns; companies name some of them a little differently."""
    top = next((i for i, r in enumerate(rows[:20]) if any(re.search(r"cena (1 )?m ?2", fold(str(c))) for c in r)), None)
    if top is None:
        return []
    head = [fold(str(c)) for c in rows[top]]
    col = {k: next((i for i, h in enumerate(head) if re.search(rx, h)), None) for k, rx in {
        "town": "miejscowosc lokalizacji", "u": "ulica lokalizacji", "nr": "(numer|nr) nieruchomosci lokalizacji", "lon": "dlugosc geogr", "lat": "szerokosc geogr", "kind": "rodzaj nieruch",
        "id": "identyfikator lokalu|^nr lokalu lub domu", "m": "cena (1 )?m ?2", "p": "^cena lokalu mieszk", "od": "obowiazuje cena lokalu"}.items()}
    out = []
    for r in rows[top + 1:]:
        said = lambda k: str(r[col[k]]).strip() if col[k] is not None and col[k] < len(r) else ""  # noqa: E731, B023
        price, metre = _number(said("p")), _number(said("m"))
        if "mieszkal" not in fold(said("kind")) or fold(said("town")) != "tarnow" or not price or not metre:
            continue
        at = [_number(said("lon")), _number(said("lat"))]
        flat = said("id")
        out.append({"i": "", "u": said("u"), "nr": said("nr"), "id": flat.split("_")[0] if "-" in flat else flat, "p": price, "a": round(price / metre, 1), "od": _day(said("od")),
                    "at": at if CITY_BOX[0] < at[0] < CITY_BOX[2] and CITY_BOX[1] < at[1] < CITY_BOX[3] else None, "was": []})
    return out


def read_list(raw: bytes) -> list[dict]:
    """The flats for sale in Tarnów that a price file has, each once: i the project's name in it, u, nr, id, p price, a m² (0: not
    said), od since when, at, was [[day, price]] the prices it had before."""
    raw = raw.lstrip()
    if raw[:2] == b"PK":
        found = _from_table(_xlsx(raw))
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1250", "replace")
        if text.lstrip()[:1] in ("[", "{"):
            found = _from_json(text)
        else:
            # the separator under which the most flats can be read: prices and the ministry's column names have commas of their own
            found = max((_from_table(list(csv.reader(text.splitlines(), delimiter=d))) for d in ",;\t"), key=len)
    now: dict[tuple, dict] = {}
    for x in found:  # a file may list every price a flat has had: the newest one counts, the others say what it cost before
        x["u"] = re.sub(r"(?i)^ul\.? ?|,? *(?:działka|dz\.).*$", "", x["u"]).strip()
        if x["a"] < 2:
            x["a"] = 0
        if not x["p"] or x["a"] and not (15 <= x["a"] <= 250 and 3000 <= x["p"] / x["a"] <= 25000):
            continue
        k = (x["i"], x["u"], x["nr"], x["id"])
        if not (y := now.get(k)):
            now[k] = x
        elif x["od"] >= y["od"]:
            now[k] = {**x, "was": [*y["was"], (y["od"], y["p"])]}
        else:
            y["was"].append((x["od"], x["p"]))
    return [{**x, "was": sorted([d, p] for d, p in x["was"] if p)} for x in now.values()]


def cheaper_or_dearer(x: dict) -> float:
    """The flat's last price before this one; 0: always the same."""
    return next((p for d, p in reversed(x["was"]) if abs(p - x["p"]) > 100 and d <= (x["od"] or "9")), 0)


class Ceny:
    def __init__(self, cache_dir: Path, now: datetime, permits: Path | None = None):
        """permits: the folder with /co-tu-powstaje/'s data (powstaje.py), whose companies may sell flats."""
        self.file, self.today, self.permits = cache_dir / FILE, now.date(), permits
        self.seed = json.loads(SEED.read_text(encoding="utf-8"))
        self.state = load(cache_dir)
        self.waiting, self.still_late = 0, {}

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, separators=(",", ":")))
        tmp.replace(self.file)

    # the register
    def read_register(self) -> bool:
        if self.state["read"] == self.today.isoformat():
            return True
        try:
            new = sales_of(register(), estates())
            if not new or len(new) < LEAST * len(self.state["sales"]):
                raise ValueError(f"only {len(new)} sales, {len(self.state['sales'])} before")
        except inwestor.Waiting:
            self.late("rejestr")
            log.info("ceny mieszkań: rejestr w drodze")
            return False
        except Exception as e:  # noqa: BLE001
            log.warning("ceny mieszkań: rejestr nieodczytany, zostają sprzedaże z %s: %s", self.state["read"] or "–", str(e)[:200])
            return False
        log.info("ceny mieszkań: %d sprzedaży (było %d), najnowsza z %s", len(new), len(self.state["sales"]), new[-1]["d"])
        self.state.update(sales=new, read=self.today.isoformat())
        self.save()
        return True

    # the price lists
    def names(self) -> list[str]:
        """The companies that may have flats for sale: those with a permit for them, and the known estates' developers."""
        def data(name):
            try:
                return json.loads((self.permits / "powstaje" / name).read_text()) if self.permits else {}
            except (OSError, ValueError):
                return {}
        out = [r["inw"] for r in data("site.json").get("items", []) if r.get("t") == "m" and inwestor.COMPANY_FORM.search(r.get("inw", ""))]
        for p in data("state.json").get("projects", {}).get("list", []):
            out += [p.get("dev", ""), p.get("n", "")]
        return list({company(n): n for n in out if len(company(n)) > 3}.values())

    def look_up(self) -> None:
        """New companies on dane.gov.pl, a few in one build; those with no list there are asked about again later."""
        old, known = (self.today - timedelta(days=ASK_DAYS)).isoformat(), self.state["companies"]
        todo = [n for n in self.names() if not (c := known.get(company(n), {})).get("id") and c.get("at", "") <= old]
        for n in todo[:NEW_PER_BUILD]:
            try:
                found = inwestor.publisher(n)
                known[company(n)] = {"at": self.today.isoformat(), **({"id": str(found["id"]), "web": found["attributes"].get("website") or ""} if found else {})}
            except inwestor.Waiting:
                self.late("firma " + company(n))
            except Exception as e:  # noqa: BLE001
                log.info("ceny mieszkań: %s: %s", n, str(e)[:120])

    def late(self, what: str) -> None:
        """An answer on its way: work left, for a few days."""
        since = self.still_late[what] = self.state["late"].get(what, self.today.isoformat())
        self.waiting += since > (self.today - timedelta(days=PATIENCE)).isoformat()

    def read_lists(self) -> None:
        ids = dict.fromkeys([*map(str, self.seed["institutions"]), *(c["id"] for c in self.state["companies"].values() if c.get("id"))])
        empty_until = (self.today - timedelta(days=ASK_DAYS)).isoformat()
        for inst in ids:
            if self.state["empty"].get(inst, "") > empty_until:
                continue
            try:
                sets = inwestor._data(f"institutions/{inst}/datasets", per_page=20)
            except inwestor.Waiting:
                self.late("lista " + inst)
                sets = [{"id": d} for d, x in self.state["lists"].items() if x["inst"] == inst]  # those known already need no list of them
            except Exception as e:  # noqa: BLE001
                log.info("ceny mieszkań: zbiory %s: %s", inst, str(e)[:120])
                continue
            whole = [self.read_set(inst, str(d["id"]), unescape(re.sub(r"<[^>]+>", "", d.get("attributes", {}).get("title", "")))) for d in sets]
            if whole and all(whole) and not any(x["inst"] == inst for x in self.state["lists"].values()):
                self.state["empty"][inst] = self.today.isoformat()  # it sells in another city

    def read_set(self, inst: str, ds: str, title: str) -> bool:
        """The newest file of one data set; False: it could not be read, its last flats stay."""
        was = self.state["lists"].get(ds)
        try:
            new = [r["attributes"] for r in inwestor._data(f"datasets/{ds}/resources", 2, per_page=1, sort="-data_date")]
            day = (new[0].get("data_date") or "") if new else ""
            if not new or day < (self.today - timedelta(days=LIST_DAYS)).isoformat() or (new[0].get("format") or "").lower() not in ("csv", "json", "xlsx"):
                return True
            if was and was["day"] == day:
                return True
            asked = self.state["asked"].setdefault(ds, [])
            flats = read_list(inwestor.price_file(new[0].get("link") or new[0].get("file_url") or new[0]["download_url"], asked))
        except inwestor.Waiting:
            self.late("cennik " + ds)
            return False
        except Exception as e:  # noqa: BLE001
            if self.state["asked"].get(ds):
                self.late("plik " + ds)
            log.info("ceny mieszkań: cennik %s: %s", ds, str(e)[:120])
            return False
        self.state["asked"].pop(ds, None)
        if not flats:
            if was:  # a file with no flats where there were some: all sold, or a broken one. The last list runs out by itself.
                log.warning("ceny mieszkań: cennik %s bez mieszkań, zostaje ten z %s", ds, was["day"])
            return True
        self.keep_history(was, flats, day)
        self.state["lists"][ds] = {"inst": inst, "day": day, "title": title or (was or {}).get("title", ""), "flats": flats}
        self.save()
        return True

    def keep_history(self, was: dict | None, flats: list[dict], day: str) -> None:
        """What the list before this one said: a flat's earlier price, and the flats that are not offered any more."""
        key = lambda x: (x["i"], x["u"], x["nr"], x["id"])  # noqa: E731
        now = {key(x): x for x in flats}
        for x in (was or {}).get("flats", []):
            if y := now.get(key(x)):
                y["was"] = [list(q) for q in sorted({tuple(q) for q in [*y["was"], *x["was"], *([[x["od"] or was["day"], x["p"]]] if abs(x["p"] - y["p"]) > 100 else [])]})]
                if not y["od"] or abs(x["p"] - y["p"]) > 100 and y["od"] <= (x["od"] or was["day"]):
                    y["od"] = day  # the file itself does not say when the price changed
            elif x["a"]:
                self.state["gone"].append({"u": x["u"], "a": x["a"], "p": x["p"], "d": day})
        old = (self.today - timedelta(days=2 * 365)).isoformat()
        self.state["gone"] = [g for g in self.state["gone"] if g["d"] > old]

    def run(self) -> dict:
        known = self.read_register()
        self.look_up()
        self.read_lists()
        self.state["late"] = self.still_late
        self.save()
        shown = shown_lists(self.state, self.today)
        log.info("ceny mieszkań: %d cenników, %d mieszkań na sprzedaż, %d odpowiedzi w drodze", len(shown), sum(len(x["flats"]) for x in shown), self.waiting)
        out = {"sales": len(self.state["sales"]), "lists": len(shown), "flats": sum(len(x["flats"]) for x in shown), "left": self.waiting}
        return {**out, **({} if known else {"error": True})}


def load(cache_dir: Path) -> dict:
    try:
        state = json.loads((cache_dir / FILE).read_text())
    except (OSError, ValueError):
        state = {}
    for k, v in {"read": "", "sales": [], "companies": {}, "lists": {}, "empty": {}, "asked": {}, "late": {}, "gone": []}.items():
        state.setdefault(k, v)
    return state


def build(settings, now: datetime, permits: Path | None = None) -> dict:
    return Ceny(settings.cache_dir, now, permits).run()


# ── what the page shows ──────────────────────────────────────────────────────────────────────────
def shown_lists(state: dict, today: date) -> list[dict]:
    """The price lists young enough; of two that give the same street of one company, the newer."""
    old, out, taken = (today - timedelta(days=LIST_DAYS)).isoformat(), [], set()
    for x in sorted(state["lists"].values(), key=lambda x: x["day"], reverse=True):
        mine = [f for f in x["flats"] if (x["inst"], f["i"], road_of(f["u"])) not in taken]
        if x["day"] >= old and mine:
            out.append({**x, "flats": mine})
            taken |= {(x["inst"], f["i"], road_of(f["u"])) for f in mine}
    return out


def _back(day: str, years: int) -> str:
    return f"{int(day[:4]) - years}{day[4:]}"


def year_of(day: str, last: str) -> int:
    """Which twelve months a sale falls in, counted back from the newest one: named by the year they end in."""
    return int(day[:4]) + (day[4:] > last[4:])


def _m2(s: dict) -> float:
    return s["p"] / s["a"]


def stats(sales: list[dict], last: str) -> list[dict]:
    """[second-hand, new]: n sales in twelve months, m the middle price of a metre, q the middle half's limits, s by size [how many,
    price], o a rough price where sales are few, p and f a year and five years earlier, y [[year, price, sales]]."""
    out, now = [], int(last[:4])
    ten = lambda x: int(round(x, -1))  # noqa: E731
    for new in (0, 1):
        years = collections.defaultdict(list)
        for s in sales:
            if s["n"] == new:
                years[year_of(s["d"], last)].append(s)
        mine = years.get(now, [])
        r: dict = {"n": len(mine)}
        if len(mine) >= MIN:
            v = [_m2(s) for s in mine]
            q = statistics.quantiles(v, n=4)
            r |= {"m": ten(statistics.median(v)), "q": [ten(q[0]), ten(q[2])], "s": []}
            for a, b in SIZES:
                k = [s["p"] for s in mine if a <= s["a"] < b]
                r["s"].append([len(k), int(round(statistics.median(k), -3)) if len(k) >= FEW else 0])
        elif len(mine) >= FEW:
            r["o"] = int(round(statistics.median(map(_m2, mine)), -2))
        for key, back in (("p", 1), ("f", 5)):
            if len(w := years.get(now - back, [])) >= MIN:
                r[key] = ten(statistics.median(map(_m2, w)))
        r["y"] = [[y, ten(statistics.median(map(_m2, v))), len(v)] for y, v in sorted(years.items()) if y >= now - YEARS and len(v) >= FEW]
        out.append(r)
    return out


TITLES = {"Generała": "gen.", "Księdza": "ks.", "Księcia": "ks.", "Świętego": "św.", "Świętej": "św.", "Króla": "króla", "Doktora": "dr."}


def street_name(u: str) -> str:
    u = re.sub(rf"^({'|'.join(TITLES)}) ", lambda m: TITLES[m[1]] + " ", u)
    return u.replace("Legionów Henryka Dąbrowskiego", "Legionów")


def _simple(ring: list, keep: float = 2e-4) -> list:
    """A boundary with fewer points, for drawing."""
    out = [ring[0]]
    for p in ring[1:]:
        if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) > keep:
            out.append(p)
    return [[round(x, 5), round(y, 5)] for x, y in (out if out[-1] == ring[-1] else [*out, ring[-1]])]


def _middle(points: list) -> list[float]:
    return [round(statistics.median(p[i] for p in points), 5) for i in (0, 1)]


def addresses() -> dict[str, dict]:
    """{street: {number: [longitude, latitude]}}: the city's, as on /wybory/."""
    rows = json.loads((wybory.DATA / "adr" / f"{wybory.CITY}.json").read_text(encoding="utf-8"))
    return {k.split("|", 1)[1]: {nr: v[1:3] for nr, v in at.items()} for k, at in rows.items() if k.startswith("Tarnów|")}


def _far(a: list, b: list) -> float:
    return math.hypot((a[0] - b[0]) * 71600, (a[1] - b[1]) * 111200)


def road_of(u: str) -> str:
    """inwestor.street, but a name that ends in something short keeps it: "Plac Ojca Świętego JP II" is not "Ducha Świętego"."""
    words = re.findall(r"[^\W\d_]+", fold(re.sub(r"\d.*", "", u or "")))
    return " ".join(words[-2:]) if len(words) > 1 and len(words[-1]) <= 3 else inwestor.street(u)


def _title(u: str) -> str:
    """ "Józefa Szujskiego 47A" -> "Szujskiego": how the city calls the street."""
    u = re.sub(r"\s+\d.*$", "", u.strip())
    if u.isupper() and len(u) > 3:
        u = u.title()
    if re.search(r" [IVX]+$", u):
        return u
    return u if re.match(r"(?i)św\.|gen\.|ks\.", u) or len(u.split()) < 2 else u.split()[-1]


def projects(state: dict, today: date, sites: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the projects with flats for sale, the flats). A flat the register has as sold is left out: lists keep some for months."""
    known, adr = json.loads(SEED.read_text(encoding="utf-8"))["projects"], addresses()
    web = {c["id"]: c.get("web", "") for c in state["companies"].values() if c.get("id")}
    sold = [s for s in state["sales"] if s["n"] and s["d"] >= (today - timedelta(days=2 * 365 + 200)).isoformat()]
    used: set[int] = set()

    def is_sold(x: dict) -> bool:
        """Each sale takes one flat of its street, size and price off."""
        u = road_of(x["u"])
        for i, s in enumerate(sold):
            if i not in used and x["a"] and same_street(u, road_of(s["ul"])) and abs(s["a"] - x["a"]) <= .02 * x["a"] and abs(s["p"] - x["p"]) <= .04 * x["p"]:
                used.add(i)
                return True
        return False
    for g in state["gone"]:  # these are off the lists already: their sales take nobody else's flat
        is_sold(g)
    groups: dict[tuple, dict] = {}
    for x in shown_lists(state, today):
        for f in x["flats"]:
            if not is_sold(f):
                k = (x["inst"], f["i"], road_of(f["u"]))
                groups.setdefault(k, {"inst": x["inst"], "day": x["day"], "flats": []})["flats"].append(f)
    out, flats = [], []
    for (inst, name, road), g in groups.items():
        first = g["flats"][0]
        site = next((r for r in sites if r.get("t") == "m" and road and same_street(road, road_of(r.get("ul", ""))) and state["companies"].get(company(r.get("inw", "")), {}).get("id") == inst), {})
        mine = next((p for p in known if str(p["inst"]) == inst and same_street(road, road_of(p.get("file", p["u"])))), {})  # file: what its price list calls the street
        offer = site.get("offer") or {}
        houses = next((v for u, v in adr.items() if same_street(road, road_of(u))), {})
        at = mine.get("at") or site.get("at")
        own = next((f["at"] for f in g["flats"] if f["at"]), None)
        if not at and not houses:  # a street the city's list calls something else
            at = own
        elif not at:
            at = _middle(list(houses.values()))
            if own and _far(own, at) < 1500:  # a list had the coordinates of another city's block
                at = own
            at = houses.get(first["nr"].upper(), at)
        if not at:
            log.warning("ceny mieszkań: nie wiadomo, gdzie jest %s, ul. %s", name or inst, first["u"])
            continue
        link = mine.get("w") or next((u for u in (offer.get("u"), site.get("site")) if u and "dane.gov.pl" not in u), "") or (f"/co-tu-powstaje/{site['id']}/" if site else "") or web.get(inst, "")
        out.append({"n": mine.get("n") or name or offer.get("n") or site.get("title") or f"Mieszkania przy ulicy {_title(first['u'])}", "u": mine.get("u") or _title(first["u"]), "at": at,
                    "w": link if re.match(r"https?://|/", link) else "", "d": g["day"], "k": len(g["flats"]), "min": round(min(f["p"] for f in g["flats"]))})
        flats += [[round(f["p"]), f["a"], len(out) - 1, round(cheaper_or_dearer(f))] for f in g["flats"]]
    return out, flats


def page_data(state: dict, today: date, sites: list[dict]) -> tuple[dict, dict]:
    """(the page's data, the city's addresses with their estate)."""
    sales, rings = state["sales"], estates()
    last = sales[-1]["d"]
    year = [s for s in sales if year_of(s["d"], last) == int(last[:4])]
    short = lambda n: n.replace("Legionów Henryka Dąbrowskiego", "Legionów")  # noqa: E731
    order = sorted(rings)
    est = []
    for n in order:
        mine, now = [s for s in sales if s["o"] == n], [s for s in year if s["o"] == n]
        est.append({"n": short(n), "g": [_simple(r) for r in rings[n]], "at": _middle([s["at"] for s in now or mine] or max(rings[n], key=len)), "st": stats(mine, last),
                    "b": [{"id": r["id"], "t": r["title"]} for r in sites if r.get("t") == "m" and not r.get("hide") and r.get("at") and estate_at(r["at"], {n: rings[n]})]})
    blocks = collections.defaultdict(list)
    for s in year:
        if s["ul"]:
            blocks[street_name(s["ul"]), s["nr"].upper(), s["o"]].append(s)
    proj, off = projects(state, today, sites)
    for p in proj:
        p["e"] = next((i for i, n in enumerate(order) if estate_at(p["at"], {n: rings[n]})), None)
    if lost := [p["n"] for p in proj if p["e"] is None]:
        log.warning("ceny mieszkań: poza osiedlami miasta: %s", ", ".join(lost))
    right = {i: k for k, i in enumerate(i for i, p in enumerate(proj) if p["e"] is not None)}
    data = {
        "od": (date.fromisoformat(_back(last, 1) if last[4:] != "-02-29" else _back(last, 1)[:5] + "02-28") + timedelta(days=1)).isoformat(), "do": last, "city": stats(sales, last), "est": est,
        "blocks": [{"a": f"{u} {nr}".strip(), "o": short(o), "at": _middle([s["at"] for s in v]), "n": len(v), "m": int(round(statistics.median(map(_m2, v)), -1)), "w": int(sum(s["n"] for s in v) * 2 > len(v))}
                   for (u, nr, o), v in blocks.items() if len(v) >= BLOCK],
        # one sale: price, m², estate, street, month, new, the price of a metre
        "near": [[int(round(s["p"], -3)), round(s["a"]), order.index(s["o"]), street_name(s["ul"]), s["d"][:7], s["n"], int(round(_m2(s), -1))] for s in year],
        "off": [[p, a, right[i], was] for p, a, i, was in off if i in right], "proj": [p for p in proj if p["e"] is not None]}
    adr = {}
    for s in sales:
        if s["ul"] and s["nr"]:
            adr.setdefault(f"{street_name(s['ul'])} {s['nr'].upper()}", [*(round(x, 4) for x in s["at"]), order.index(s["o"])])
    for u, houses in addresses().items():  # every address of the city: one with no sales is found too
        for nr, at in houses.items():
            if (a := f"{street_name(u)} {nr.upper()}") not in adr and (o := estate_at(at, rings)):
                adr[a] = [*(round(x, 4) for x in at), order.index(o)]
    return data, adr


# ── the page ─────────────────────────────────────────────────────────────────────────────────────
def _zl(n: float) -> str:
    return f"{round(n):,}".replace(",", "\u00a0") + "\u00a0zł"


def text(data: dict) -> str:
    """The prices for search engines and readers without scripts."""
    out = []
    for new, title in ((0, "Używane mieszkania"), (1, "Nowe mieszkania od dewelopera")):
        rows = sorted((e["st"][new]["m"], e["n"], e["st"][new]["n"]) for e in data["est"] if e["st"][new].get("m"))
        city = data["city"][new].get("m")
        out.append(f"<h2>{title}: cena za m² na osiedlach</h2>" + (f"<p>Cały Tarnów: {_zl(city)} za m².</p>" if city else "") + "<ul>"
                   + "".join(f"<li>{escape(n)}: {_zl(m)} za m², sprzedaży: {k}</li>" for m, n, k in rows) + "</ul>")
    if data["proj"]:
        out.append("<h2>Nowe mieszkania na sprzedaż</h2><ul>" + "".join(f"<li>{escape(p['n'])}, {escape(p['u'])}: {p['k']} mieszkań, od {_zl(p['min'])}</li>" for p in data["proj"]) + "</ul>")
    return "<article>" + "".join(out) + "</article>"


def write_pages(out: Path, base: str, state: dict, today: date, sites: list[dict] = ()) -> list[tuple[str, str, str, str]]:
    """The page and its files; returns the sitemap's entry. sites: /co-tu-powstaje/'s places."""
    from .informacje import site as info_site
    root = out / ROOT
    shutil.rmtree(root, ignore_errors=True)
    if not state["sales"]:
        log.warning("ceny mieszkań: rejestru jeszcze nie odczytano, strony nie ma")
        return []
    calendar = (WEB / "kalendarz.html").read_text(encoding="utf-8")
    css = re.search(r"<style>\n?(.*?)</style>", calendar, re.S)[1] + (WEB / "powstaje.css").read_text(encoding="utf-8") + (WEB / "ceny.css").read_text(encoding="utf-8")
    js = (WEB / "ceny.js").read_text(encoding="utf-8").replace("/*__SPRING__*/", re.search(r"const SPRING = \{.*?\n\};", calendar, re.S)[0], 1)
    js = js.replace("/*__MOTYW__*/", (WEB / "motyw.js").read_text(encoding="utf-8"), 1)
    data, adr = page_data(state, today, list(sites))
    pack = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    files = {"strona.css": css, "strona.js": js, "dane.json": pack(data), "adresy.json": pack(adr)}
    root.mkdir(parents=True)
    for name, body in files.items():
        (root / name).write_text(body, encoding="utf-8")
    at = {n: f"/{ROOT}/{n}?v={hashlib.sha1(b.encode()).hexdigest()[:10]}" for n, b in files.items()}
    page = nawigacja.fill((WEB / "ceny.html").read_text(encoding="utf-8"))
    url = f"{base.rstrip('/')}/{ROOT}/"
    for key, value in {"LOGO": re.search(r'class="logo"[^>]*>\s*(<svg.*?</svg>)', calendar, re.S)[1], "ICONS": ",".join(sorted(info_site.icons(js) | info_site.icons(page))),
                       "CSS": at["strona.css"], "JS": at["strona.js"], "DATA": at["dane.json"], "ADR": at["adresy.json"], "URL": url,
                       "TITLE": "Ile kosztują mieszkania w Tarnowie? Ceny na osiedlach",
                       "DESC": "Prawdziwe ceny mieszkań w Tarnowie z aktów notarialnych: cena za metr na każdym osiedlu i jej zmiany. Wpisz kwotę i zobacz, co za nią kupisz."}.items():
        page = page.replace(f"__{key}__", value)
    (root / "index.html").write_text(page.replace("<!--TEXT-->", text(data), 1), encoding="utf-8")
    return [(url, max(state["read"], *(p["d"] for p in data["proj"]), ""), "daily", "0.8")]
