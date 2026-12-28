from __future__ import annotations

import json
import logging
import re
import time

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import http
from .base import Source

log = logging.getLogger(__name__)

SITE = "https://uslugirozwojowe.parp.gov.pl"
DETAIL = SITE + "/wyszukiwarka/uslugi/podglad?id={id}"
DETAIL_DAYS = 7  # a course's page (address, schedule, who it is for) is read again after a week
DETAIL_VERSION = 2  # 2: who it is for, the programme and the teacher, for the description (17.12.2026)
PROGRAM_MAX = 2500

# "Skierowana do uczestników projektu …", "dedykowana dla uczestników projektów współfinansowanych …": only people
# already in a funded project can sign up. Unless it is also for everyone ("również", "osoby prywatne").
PROJECT_ONLY = re.compile(r"(adresowan|dedykowan|skierowan|przeznaczon)\w*\s+(wy[lł][aą]cznie\s+)?(do|dla)\s+"
                          r"uczestnik\w*\s+(projekt|program)", re.I)
OPEN_TOO = re.compile(r"r[oó]wnie[zż]|os[oó]b\w* prywatn|dla ka[zż]dego|dla wszystkich|wszystkich os[oó]b"
                      r"|os[oó]b\w* fizyczn|indywidualn\w* uczestnik", re.I)
DATES = re.compile(r"(\d{2}\.\d{2}\.\d{4}) do (\d{2}\.\d{2}\.\d{4})")
SEATS = re.compile(r"(\d+)\s*/\s*(\d+)\s+zapisanych")


def _text(html: str) -> str:
    """The page as lines of text (detail pages: labels and values on their own lines)."""
    tree = HTMLParser(html)
    for n in tree.css("script, style, svg, nav, header, footer"):
        n.decompose()
    body = tree.css_first("#main-page-content") or tree.body
    raw = body.text(separator="\n") if body else ""
    return "\n".join(line.strip() for line in raw.splitlines() if line.strip())


def parse_list(html: str) -> list[dict]:
    """The search's cards: id, title, provider, price, hours, mode, dates, seats."""
    out = []
    for card in HTMLParser(html).css("div[data-key]"):
        bits = [b.strip() for b in card.text(separator="|").split("|") if b.strip()]
        link = card.css_first("h3 a")
        provider = card.css_first(".service-provider a.text-underline")
        dates = next((m for b in bits if (m := DATES.fullmatch(b))), None)
        if not (link and dates):
            continue
        seats = next((m for b in bits if (m := SEATS.search(b))), None)
        price = next((b for b in bits if b.endswith("PLN")), None)
        out.append({
            "id": card.attributes.get("data-key"),
            "title": link.text(strip=True),
            "provider": provider.text(strip=True) if provider else None,
            "price": price,
            "hours": next((b for b in bits if re.fullmatch(r"\d+:\d{2} h", b)), None),
            "mode": next((b for b in bits if b.startswith("Zajęcia ")), ""),
            "stationary": "stacjonarna" in bits,
            "start": dates.group(1),
            "end": dates.group(2),
            "seats": (int(seats.group(1)), int(seats.group(2))) if seats else None,
        })
    return out


def _after(lines: list[str], label: str, n: int = 1) -> list[str]:
    try:
        i = lines.index(label)
    except ValueError:
        return []
    return lines[i + 1:i + 1 + n]


def parse_detail(html: str) -> dict:
    lines = _text(html).splitlines()
    text = "\n".join(lines)
    target = ""
    if "Grupa docelowa usługi" in lines:
        i = lines.index("Grupa docelowa usługi") + 1
        stop = next((j for j in range(i, len(lines)) if lines[j].startswith(("Minimalna liczba", "Maksymalna liczba"))),
                    len(lines))
        target = " ".join(lines[i:stop])
    m = re.search(r"Liczba pozycji harmonogramu:\s*(\d+)", text)
    first = re.search(r"Data realizacji zajęć\s*\n?\s*(\d{2}-\d{2}-\d{4})\s*\n?\s*Godzina rozpoczęcia\s*\n?\s*(\d{1,2}:\d{2})",
                      text)
    goal = _after(lines, "Cel edukacyjny")
    # "Program" (the tab) then "Program" (the heading): the provider's own text about the course, up to the timetable.
    program: list[str] = []
    if "Program" in lines:
        i = max(n for n, line in enumerate(lines) if line == "Program") + 1
        stop = next((j for j in range(i, len(lines)) if lines[j] == "Harmonogram"), len(lines))
        program = [line for line in lines[i:stop] if line.strip()]
    teacher = next((lines[j + 1] for j, line in enumerate(lines[:-1])
                    if line == "Prowadzący" and lines[j + 1] not in ("-", "Data realizacji zajęć")), None)
    addr = []
    if "Adres" in lines:
        # "Adres" (the tab) then "Adres" (the heading): the street and "33-100 Tarnów" follow the second one.
        idx = [i for i, line in enumerate(lines) if line == "Adres"]
        after = lines[idx[-1] + 1:idx[-1] + 4]
        addr = [a for a in after if not a.startswith("woj.")][:2]
    return {
        "target": target,
        "schedule": int(m.group(1)) if m else None,
        "first_day": first.group(1) if first else None,
        "first_time": first.group(2) if first else None,
        "deadline": (_after(lines, "Data zakończenia rekrutacji") or [None])[0],
        "goal": _sentences(goal[0]) if goal else None,
        "program": "\n".join(program)[:PROGRAM_MAX] or None,
        "teacher": teacher,
        "v": DETAIL_VERSION,
        # "Tarnów 5/3": a provider that typed the town where the street goes; the town alone is better
        "street": addr[0] if addr and not re.match(r"\d{2}-\d{3}|tarn[oó]w\b", addr[0], re.I) else None,
        "fetched": time.time(),
    }


def _sentences(text: str, limit: int = 350) -> str:
    """The goal's first sentences, whole, up to `limit` characters ("Cel edukacyjny" glued in front goes)."""
    text = re.sub(r"^\s*Cel edukacyjny\s*[:–-]?\s*(?=[A-ZĄĆĘŁŃÓŚŹŻ0-9])", "", text).strip()
    out = ""
    for sent in re.split(r"(?<=[.!?])\s+", text):
        if out and len(out) + len(sent) + 1 > limit:
            break
        out = f"{out} {sent}".strip()
    return out if len(out) <= limit else out[:limit].rsplit(" ", 1)[0] + "…"


def project_only(target: str) -> bool:
    return bool(PROJECT_ONLY.search(target or "")) and not OPEN_TOO.search(target or "")


def _zl(price: str | None) -> str | None:
    """"6 600,00 PLN" → "6600 zł", "1 537,50 PLN" → "1537,50 zł"."""
    if not price:
        return None
    num = price.removesuffix("PLN").strip().replace(" ", "").replace("\xa0", "")
    return num.removesuffix(",00") + " zł"


def _day(s: str) -> str:
    """"14.12.2026" or "14-12-2026" → "2026-12-14"."""
    d, m, y = re.split(r"[.-]", s)
    return f"{y}-{m}-{d}"


class BurSource(Source):
    """Baza Usług Rozwojowych (PARP): the national register of paid courses, many with EU funding. `url` is its
    search filtered to Tarnów, stacjonarna (miejscowoscId=68238, formaSwiadczenia[]=1), 100 a page; no login.

    Kept: group courses with a seat limit ("0 / 8 zapisanych"). Out: one-to-one tuition ("tryb indywidualny":
    a provider may re-post each course for every start date), offers without a schedule ("Liczba pozycji
    harmonogramu: 0", dates agreed later: their cards show no seat limit). Those only for a funded project's
    participants are kept, with who may sign up (audience.py). Each kept course's page
    is read once a week (cache/bur/<id>.json): its street, first lesson's hour, deadline and goal.
    The price is BUR's, for people with funding (Małopolski pociąg do kariery) as for those paying themselves.
    """

    type = "bur"

    def fetch(self):
        cache = self.settings.cache_dir / "bur"
        cache.mkdir(parents=True, exist_ok=True)
        cards = parse_list(http.get(self.cfg.url).text)
        skipped = {"individual": 0, "no_seats": 0, "no_schedule": 0}
        for c in cards:
            if not c["stationary"]:
                continue
            if "indywidualn" in c["mode"].lower() and "grupow" not in c["mode"].lower():
                skipped["individual"] += 1
                continue
            if not c["seats"]:
                skipped["no_seats"] += 1
                continue
            detail = self._detail(c["id"], cache)
            if detail is None:
                continue
            if detail.get("schedule") == 0:
                skipped["no_schedule"] += 1
                continue
            # Courses only for a funded project's participants (project_only) were left out until 18.12.2026; they are
            # listed since, "Dla kogo" below saying who may sign up (audience.py reads it).
            start = _day(c["start"])
            if detail.get("first_time") and detail.get("first_day") and _day(detail["first_day"]) == start:
                start += "T" + detail["first_time"].zfill(5)
            lines = []
            if detail.get("goal"):
                lines.append(_sentences(detail["goal"]))
            if detail.get("target"):
                lines.append(f"Dla kogo: {detail['target']}")
            if detail.get("program"):
                lines.append(f"Program:\n{detail['program']}")
            facts = [f"Organizator: {c['provider']}" if c.get("provider") else None,
                     f"Prowadzący: {detail['teacher']}" if detail.get("teacher") else None,
                     f"{c['hours'].removesuffix(' h').removesuffix(':00')} godz. zajęć" if c.get("hours") else None,
                     f"wolnych miejsc: {c['seats'][1] - c['seats'][0]} z {c['seats'][1]}" if c.get("seats") else None]
            lines.append(", ".join(f for f in facts if f) + ".")
            if detail.get("deadline"):
                lines.append(f"Zapisy przez Bazę Usług Rozwojowych do {detail['deadline'].replace('-', '.')}"
                             " (konto w BUR); możliwe dofinansowanie.")
            ev = self.make_event(
                title=c["title"].strip(' "„”'),
                start=start,
                end=_day(c["end"]),
                all_day="T" not in start,
                url=DETAIL.format(id=c["id"]),
                description="\n\n".join(lines),
                location_name=c.get("provider"),
                address=detail.get("street"),
                town="Tarnów",
                price=_zl(c.get("price")),
            )
            if ev:
                yield ev
        log.info("%s: %d cards; skipped %s", self.cfg.id, len(cards), skipped)

    def _detail(self, sid: str, cache) -> dict | None:
        path = cache / f"{sid}.json"
        if path.exists():
            old = json.loads(path.read_text())
            if time.time() - old.get("fetched", 0) < DETAIL_DAYS * 86400 and old.get("v", 1) >= DETAIL_VERSION:
                return old
        else:
            old = None
        try:
            got = parse_detail(http.get(DETAIL.format(id=sid)).text)
        except Exception as e:  # noqa: BLE001 - one course's page; the old copy (if any) stands in
            log.warning("%s: course %s: %s", self.cfg.id, sid, e)
            return old
        path.write_text(json.dumps(got, ensure_ascii=False))
        return got
