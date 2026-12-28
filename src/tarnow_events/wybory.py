"""/wybory/: which district and polling place an address in Tarnów or the county of Tarnów votes in, on a map, and the
constituencies for the Sejm and the Senate.

Facts are official only: the State Electoral Commission's list of the 2025 districts, the election commissioner's decisions
since (6.03.2025 the city, 17.12.2026 Pleśna and Wierzchosławice), GUGiK's addresses and boundaries, the Electoral Code. The
data is a file in the package, made by hand (web/wybory/dane.json and addresses per municipality in adr/): districts change
by a decision, a few times a year at most, so a build fetches nothing. Before an election it has to be made again: polling
places move. An address the official list has no district for is said to have none, never guessed.

Which election is next: the official journal (Dziennik Ustaw, the Sejm's public API). Every nationwide election is announced
there, always in the same words ("Dzień wyborów wyznaczam na niedzielę dnia ..."): read in every build, no AI, no year written here.

Scope: the city and the county only (owner, 26.12.2026). From the calendar: the footer, and a tile in Informacje from
three months before an announced election to its last round (owner, 26.12.2026: hidden otherwise)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from . import documents, http, nawigacja

log = logging.getLogger(__name__)

WEB = Path(__file__).with_name("web")
DATA = WEB / "wybory"
ROOT = "wybory"
CITY = "126301"
UPDATED = "2026-12-26"  # the day the data was made; the sitemap's date

FILE = "wybory/ogloszone.json"
JOURNAL = "https://api.sejm.gov.pl/eli/acts"
LOOK_BACK_DAYS = 400
SHOW_MONTHS = 3
SECOND_ROUND_DAYS = 14
SENATE = "35"  # the constituency of the city and the county: only its by-elections are ours
KINDS = {"parlament": "Wybory do Sejmu i Senatu", "prezydent": "Wybory Prezydenta RP", "europa": "Wybory do Parlamentu Europejskiego",
         "samorzad": "Wybory samorządowe", "senat": "Wybory uzupełniające do Senatu"}
TWO_ROUNDS = {"prezydent", "samorzad"}
MONTHS = ("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia")
VOTE_DAY = re.compile(rf"wyznacza(?:m| się) na (?:niedzielę|dzień|sobotę)?\s*(?:dnia\s+)?(\d{{1,2}}) ({'|'.join(MONTHS)}) (20\d\d)")


# ── which election is next ───────────────────────────────────────────────────────────────────────
def kind(title: str, body: str) -> str | None:
    if "uzupełniających" in title:
        return "senat" if "Senatu" in title and re.search(rf"okręgu wyborczym nr {SENATE}\b", body) else None
    for k, words in (("parlament", "do Sejmu"), ("prezydent", "wyborów Prezydenta"), ("europa", "Parlamentu Europejskiego"), ("samorzad", "rad gmin")):
        if words in title:
            return k
    return None


def announcement(title: str, body: str) -> dict:
    """What an act says: {t: kind, d: the day}. Without a day: a change of the calendar's dates, nothing new. off: called off."""
    body = re.sub(r"(\w)- (?=\w)", r"\1", re.sub(r"\s+", " ", body))
    k, m = kind(title, body), VOTE_DAY.search(body)
    if not k:
        return {}
    if "uchyl" in title:
        return {"t": k, "off": True}
    return {"t": k, "d": date(int(m[3]), MONTHS.index(m[2]) + 1, int(m[1])).isoformat()} if m else {}


def announced(cache_dir: Path) -> list[dict]:
    """The elections announced, as last read, the soonest first; a later act on the same election replaces the earlier one
    (2020: the vote of 10 May was not held, a new act gave 28 June). end: the second round's day where there can be one."""
    try:
        acts = json.loads((cache_dir / FILE).read_text())["acts"]
    except (OSError, ValueError, KeyError):
        return []
    last = {}
    for eli, a in sorted(acts.items(), key=lambda x: (x[1]["at"], int(x[0].rsplit("/", 1)[1]))):
        if a.get("t"):
            last[a["t"]] = a
    out = [{"t": k, "n": KINDS[k], "d": a["d"], "at": a["at"],
            "end": (date.fromisoformat(a["d"]) + timedelta(days=SECOND_ROUND_DAYS * (k in TWO_ROUNDS))).isoformat()} for k, a in last.items() if not a.get("off")]
    return sorted(out, key=lambda e: e["d"])


def on(elections: list[dict], today: str) -> dict | None:
    """The election whose tile shows today (the same rule as voteNow() in informacje.js)."""
    for e in elections:
        y, m, d = map(int, e["d"].split("-"))
        y, m = (y, m - SHOW_MONTHS) if m > SHOW_MONTHS else (y - 1, m + 12 - SHOW_MONTHS)
        if f"{y}-{m:02}-{d:02}" <= today <= e["end"]:
            return e
    return None


def read(cache_dir: Path, now: datetime) -> dict:
    """New acts from the official journal, each read once. A failure keeps what is known; the next build asks again."""
    f = cache_dir / FILE
    try:
        acts = json.loads(f.read_text())["acts"]
    except (OSError, ValueError, KeyError):
        acts = {}
    failed = 0
    try:
        since = (now.date() - timedelta(days=LOOK_BACK_DAYS)).isoformat()
        found = http.get(f"{JOURNAL}/search", params={"title": "zarządzenia wyborów", "publisher": "DU", "dateFrom": since, "limit": 100}).json()["items"]
    except Exception as e:  # noqa: BLE001
        log.warning("wybory: Dziennik Ustaw nieodczytany: %s", str(e)[:200])
        return {"error": True, "announced": len(announced(cache_dir))}
    for a in found:
        if a["ELI"] in acts:
            continue
        try:
            url = f"{JOURNAL}/{a['ELI']}/text.pdf"
            got = documents.pdf_text(http.get(url).content)
            if not got:
                raise ValueError("no text")
            said = announcement(a["title"], got[1])
            if not said and "uzupełniających" not in a["title"] and "zmieniające" not in a["title"]:
                raise ValueError("no day of the vote")  # asked again in the next build, and in the log until then
            acts[a["ELI"]] = {"at": a["announcementDate"], **said}
        except Exception as e:  # noqa: BLE001
            failed += 1
            log.warning("wybory: %s: %s", a.get("ELI"), str(e)[:200])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"acts": acts}, ensure_ascii=False))
    ahead = [e for e in announced(cache_dir) if e["end"] >= now.date().isoformat()]
    old = bool(ahead) and max(e["at"] for e in ahead) > UPDATED
    if old:
        log.warning("wybory: ogłoszono %s na %s, a lokale są z %s: dane do odświeżenia (design/wybory)", ahead[0]["n"], ahead[0]["d"], UPDATED)
    return {"acts": len(acts), "announced": len(ahead), "failed": failed, "data_to_refresh": old}


# ── the page ─────────────────────────────────────────────────────────────────────────────────────
def text(data: dict) -> str:
    """Every district with its polling place, for search engines and readers without scripts."""
    out = []
    for g in sorted(data["gm"], key=lambda g: (g != CITY, data["gm"][g]["n"])):
        rows = "".join(f"<li>Obwód nr {o['n']}: {escape(o['lok'])}, {escape(o['adr'])}, {o['kod']} {escape(o['pocz'])}</li>" for o in data["obw"] if o["g"] == g)
        name = data["gm"][g]["n"]
        out.append(f"<h2>{escape(name[0].upper() + name[1:])}: lokale wyborcze</h2><ul>{rows}</ul>")
    return "<article>" + "".join(out) + "</article>"


def write_pages(out: Path, base: str, elections: list[dict] = ()) -> list[tuple[str, str, str, str]]:
    """The page and its files; returns the sitemap's entry."""
    from .informacje import site as info_site
    calendar = (WEB / "kalendarz.html").read_text(encoding="utf-8")
    css = re.search(r"<style>\n?(.*?)</style>", calendar, re.S)[1] + (WEB / "powstaje.css").read_text(encoding="utf-8") + (WEB / "wybory.css").read_text(encoding="utf-8")
    js = (WEB / "wybory.js").read_text(encoding="utf-8").replace("/*__SPRING__*/", re.search(r"const SPRING = \{.*?\n\};", calendar, re.S)[0], 1)
    js = js.replace("/*__MOTYW__*/", (WEB / "motyw.js").read_text(encoding="utf-8"), 1)
    payload = (DATA / "dane.json").read_text(encoding="utf-8")
    root = out / ROOT
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    shutil.copytree(DATA / "adr", root / "adr")
    for name, body in (("strona.css", css), ("strona.js", js), ("dane.json", payload)):
        (root / name).write_text(body, encoding="utf-8")
    ver = lambda t: hashlib.sha1(t.encode()).hexdigest()[:10]  # noqa: E731
    page = nawigacja.fill((WEB / "wybory.html").read_text(encoding="utf-8"))
    logo = re.search(r'class="logo"[^>]*>\s*(<svg.*?</svg>)', calendar, re.S)[1]
    url = f"{base.rstrip('/')}/{ROOT}/"
    for key, value in {"LOGO": logo, "ICONS": ",".join(sorted(info_site.icons(js) | info_site.icons(page))), "CSS": f"/{ROOT}/strona.css?v={ver(css)}",
                       "JS": f"/{ROOT}/strona.js?v={ver(js)}", "DATA": f"/{ROOT}/dane.json?v={ver(payload)}",
                       "NEXT": escape(json.dumps(list(elections), ensure_ascii=False, separators=(",", ":")), quote=True), "UPDATED": UPDATED, "VER": ver("".join(f.read_text(encoding="utf-8") for f in sorted((DATA / "adr").glob("*.json")))), "URL": url,
                       "TITLE": "Gdzie głosuję? Obwody i lokale wyborcze: Tarnów i powiat tarnowski",
                       "DESC": "Wpisz adres i zobacz na mapie swój obwód, lokal wyborczy i okręg do Sejmu i Senatu. Miasto Tarnów i wszystkie gminy powiatu tarnowskiego."}.items():
        page = page.replace(f"__{key}__", value)
    (root / "index.html").write_text(page.replace("<!--TEXT-->", text(json.loads(payload)), 1), encoding="utf-8")
    return [(url, UPDATED, "monthly", "0.7")]
