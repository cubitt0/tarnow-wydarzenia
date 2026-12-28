from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterable
from datetime import date, datetime

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import http
from ..models import TZ
from .base import Source

log = logging.getLogger(__name__)

SCHEDULE_DAYS = 3    # a programme's schedule is asked for again after this many days
END = "początek nauki"


def term(day: date) -> tuple[int, int]:
    """The half-year a meeting belongs to: from February the spring one, from August the autumn one (to January)."""
    if day.month == 1:
        return day.year - 1, 8
    return day.year, 2 if day.month < 8 else 8


def next_start(groups: Iterable[Iterable[date]], today: date) -> tuple[date, date] | None:
    """(first, last meeting) of the nearest first semester still to begin. `groups`: each group's meetings, of one
    half-year or of several. A half-year any group has begun is over for newcomers: its later groups' dates are the same
    programme's timetable, not another intake."""
    terms: dict[tuple[int, int], list[date]] = {}
    for days in groups:
        for day in days:
            terms.setdefault(term(day), []).append(day)
    ahead = [(min(days), max(days)) for days in terms.values() if min(days) >= today]
    return min(ahead) if ahead else None


class ZakSemestersSource(Source):
    """A nationwide school's programmes of a semester or longer, on the first day of the first semester in one town.

    `url`: its open data's address; `place`: the town's id there; `groups`: which kinds of programmes;
    `sitemap` and `follow` (a regex): where the programmes' pages are, by the last part of their address, as the
    addresses in the data itself lead nowhere (404, 27.12.2026). The schedules are
    the ones its "Terminy zjazdów" form shows: {half-year: {semester: {group: [days]}}}, 404 for a programme without one.
    """

    type = "zak_semesters"

    def fetch(self):
        cache = self.settings.cache_dir / "zak" / "semesters"
        cache.mkdir(parents=True, exist_ok=True)
        api, kinds = self.cfg.url.rstrip("/"), self.cfg.options["groups"]
        found = http.get(f"{api}/products", params={"status": "active", "locations": self.cfg.options["place"],
                                                    "pageSize": "500", "summary": "true"}).json()["data"]
        pages = self._pages()
        today = datetime.now(TZ).date()
        read = without = 0
        for item in found:
            kind = ((item.get("category") or {}).get("group") or {}).get("name")
            mode = (item.get("studyMode") or {}).get("key") or ""
            if item.get("hasActiveEnrollment") is False:  # no longer taking people in the town
                continue
            if kind not in kinds or "ONLINE" in mode or not item.get("crm_id") or not item.get("locationCrmId"):
                continue
            read += 1
            ev = self._event(item, self._schedule(api, item, cache), today, pages.get(item.get("slug")))
            if ev:
                yield ev
            else:
                without += 1
        log.info("%s: %d programmes, %d without a first semester ahead", self.cfg.id, read, without)

    def _pages(self) -> dict[str, str]:
        follow = re.compile(self.cfg.options["follow"])
        try:
            links = re.findall(r"<loc>\s*([^<\s]+)", http.get(self.cfg.options["sitemap"]).text)
        except httpx.HTTPError as e:  # the events then link to the configured homepage
            log.warning("%s: %s", self.cfg.id, e)
            return {}
        return {u.rstrip("/").rsplit("/", 1)[1]: u for u in links if follow.search(u)}

    def _schedule(self, api: str, item: dict, cache) -> dict:
        path = cache / f"{int(item['locationCrmId'])}-{int(item['crm_id'])}.json"
        old = json.loads(path.read_text()) if path.exists() else None
        if old and time.time() - old["fetched"] < SCHEDULE_DAYS * 86400:
            return old["schedule"]
        try:
            got = http.get(f"{api}/crm-v2/schedules", params={"agency": item["locationCrmId"], "study": item["crm_id"]}).json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 404:
                log.warning("%s: %s: %s", self.cfg.id, item.get("title"), e)
                return old["schedule"] if old else {}
            got = {}
        except (httpx.HTTPError, ValueError) as e:  # one programme's schedule; the old copy (if any) stands in
            log.warning("%s: %s: %s", self.cfg.id, item.get("title"), e)
            return old["schedule"] if old else {}
        path.write_text(json.dumps({"fetched": time.time(), "schedule": got}, ensure_ascii=False))
        return got

    def _event(self, item: dict, schedule: dict, today: date, url: str | None = None):
        firsts = [half.get("1") or {} for half in schedule.values()]
        start = next_start(([date.fromisoformat(d[:10]) for d in days] for first in firsts for days in first.values()), today)
        if not start:
            return None
        school = item["category"]["group"]["name"] == "Szkoły"
        mode = ((item.get("studyMode") or {}).get("label") or "").lower()
        long = {"Y": ("rok", "lata", "lat"), "M": ("miesiąc", "miesiące", "miesięcy")}.get(item.get("studyTimeUnit"))
        n = str(item.get("studyTime") or "")
        facts = [item.get("description"), f"{'Szkoła dla dorosłych' if school else 'Kurs'}, tryb {mode}." if mode else None]
        if long and n.isdigit():
            word = long[0] if n == "1" else long[1] if n in ("2", "3", "4") else long[2]
            facts.append(f"Nauka trwa {n} {word}.")
        facts.append(f"Zajęcia pierwszego semestru: {start[0]:%d.%m.%Y}–{start[1]:%d.%m.%Y}.")
        needs = [t[0].lower() + t[1:] for i in (item.get("signupRequirements") or {}).get("items") or []
                 if (t := (i.get("text") or "").strip())]
        if needs:
            facts.append(f"Wymagania: {', '.join(needs)}.")
        price = item.get("pricing") or {}
        monthly = price.get("basePrice") and (price.get("info") or "").strip().startswith("mies")
        return self.make_event(
            title=f"{item['title']} – {END}" if school else f"Kurs: {item['title']}", start=start[0].isoformat(),
            all_day=True, url=url, description="\n\n".join(f for f in facts if f), image=item.get("image_url"),
            images=[], price=f"{price['basePrice']:g} zł miesięcznie" if monthly else None)


_MODULE = re.compile(r"dnn_ctr(\d+)_TerminarzZjazdowOpenSelect")


def groups(html: str) -> list[list[date]]:
    """Each first-semester group's meetings in a programme's schedule: cards of a month, a year and "od: 04-09"."""
    out = []
    for cell in HTMLParser(html).css("td"):
        head = cell.css_first(".SemestrHeader")
        if not head or not re.search(r"Semestr 1\b", head.text()):
            continue
        days = []
        for card in cell.css(".TermItem"):
            year, start = card.css_first(".year"), card.css_first(".from")
            m = re.search(r"(\d{1,2})-(\d{1,2})", start.text()) if start else None
            try:
                days.append(date(int(year.text()), int(m[2]), int(m[1])))
            except (AttributeError, TypeError, ValueError):
                continue
        if days:
            out.append(days)
    return out


class CosinusSource(Source):
    """A school for adults: `url` is its page for one town, whose "Sprawdź terminy zjazdów dla Semestru 1" form opens
    each programme's schedule at an address of its own. One event per programme, on its next first semester's first day."""

    type = "cosinus"

    def fetch(self):
        page = http.get(self.cfg.url).text
        tree = HTMLParser(page)
        module = _MODULE.search(page)
        options = [(o.attributes.get("value"), " ".join(o.text().split()))
                   for o in tree.css('select[name*="TerminarzZjazdowOpenSelect"] option')]
        options = [(v, name) for v, name in options if v and v != "0"]
        if not module or not options:
            raise ValueError("the schedules' form is not on the page")
        base = self.cfg.url.rstrip("/")
        links = {" ".join(a.text().split()).lower(): a.attributes["href"] for a in tree.css(f'a[href^="{base}/"]')}
        today = datetime.now(TZ).date()
        without = failed = 0
        for value, name in options:
            try:
                html = http.get(f"{base}/ctl/Edit/mid/{module[1]}/Dir/{value}?City={self.cfg.town}&popUp=true").text
            except httpx.HTTPError as e:
                log.warning("%s: %s: %s", self.cfg.id, name, e)
                failed += 1
                continue
            start = next_start(groups(html), today)
            if not start:
                without += 1
                continue
            yield self._event(name, start, links.get(name.lower(), self.cfg.url))
        if failed == len(options):
            raise ValueError("no schedule could be read")
        log.info("%s: %d programmes, %d without a first semester ahead", self.cfg.id, len(options), without)

    def _event(self, name: str, start: tuple[date, date], url: str):
        about = None
        if url != self.cfg.url:
            try:
                meta = HTMLParser(http.get(url).text).css_first('meta[name="description"]')
                about = meta.attributes.get("content") if meta else None
            except httpx.HTTPError as e:
                log.warning("%s: %s: %s", self.cfg.id, url, e)
        facts = [about, "Szkoła dla dorosłych.",
                 f"Zajęcia pierwszego semestru: od {start[0]:%d.%m.%Y}, ostatni zjazd od {start[1]:%d.%m.%Y}."]
        return self.make_event(title=f"{name} – {END}", start=start[0].isoformat(), all_day=True, url=url,
                               description="\n\n".join(f for f in facts if f), images=[])
