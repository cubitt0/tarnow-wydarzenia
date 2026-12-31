"""Informacje: road works around Tarnów, each with its own page, built from the road authorities' posts and the local
news, by the AI, in every build.

1. The road authorities' posts of the last year (sources.yaml, informacje: boards).
2. Each post not seen yet: about traffic or not, and which work it is about, or a new work (prompts.LINK).
3. Each work's news: the news sites searched for its words (informacje: news), each article found read whole and
   judged: about this work or not (prompts.RELEVANT).
4. Each work whose texts changed: everything its page shows, rebuilt from all its texts as things stand today, with
   what changed against the last time (prompts.FILL).
5. Lines and points on the map from OpenStreetMap (streets.py).
6. The owner's corrections (informacje: poprawki) over everything the AI said.

What the AI answered is kept (cache/informacje/state.json): a build asks only about what is new, and what the day's
allowance did not reach waits for the next build. A work's address never changes once given.

Beside the works: siren tests and the citizens' budget (miasto.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml
from unidecode import unidecode

from ..models import with_weekday
from ..own import side_by_side
from ..progress import Progress
from . import fetch, prompts
from .streets import Resolver, Streets, is_junction_word, ref_of

log = logging.getLogger(__name__)

HISTORY_DAYS = 370  # how far back the texts are read: the first build reads a whole year
NEWS_EVERY_DAYS = 1  # a work's news is searched again after this many days
NEWS_OVERLAP_DAYS = 3  # each new search starts this many days before the last one ended
DONE_KEEP_DAYS = 60  # a finished work is listed under "Zakończone" this long, its page stays for good
QUIET_DAYS = 30  # a work no text has named this long, its planned end not ahead, leaves the lists (its page stays)
RELEVANT_BATCH = 10
DISCOVER_BATCH = 8
MERGE_MIN_SHARED = 3  # a work from the news sharing this many of its articles, half or more, with an authority's work is it
# The words a road work's article has in its title (discovery's first sieve, before any AI): a stem each
DISCOVER_TITLE = re.compile(r"(?i)remont|przebudow|rozbudow|budow|objazd|zamkni|zamyka|utrudnie|organizacj\w* ruchu|"
                            r"wiadukt|rondo|ronda|skrzyżowani|asfalt|drogowc|jezdni|nawierzchni")
DISCOVER_PHRASES = ["remont ulicy", "przebudowa ulicy", "utrudnienia w ruchu", "objazd", "zamknięta ulica",
                    "zmiana organizacji ruchu", "przebudowa skrzyżowania", "remont drogi"]
RELEVANT_CHARS = 2500  # enough to tell what an article is about; the fill reads it whole
FILL_TEXT_CHARS = 6000
FILL_TOTAL_CHARS = 90000


def load_config(sources_file: Path) -> dict:
    try:
        raw = yaml.safe_load(sources_file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return raw.get("informacje") or {}


def slugify(text: str, max_len: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", unidecode(text or "").lower()).strip("-")
    return s[:max_len].rstrip("-") or "utrudnienie"


def _h(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def _stem(word: str) -> str:
    w = unidecode(word).lower()
    return w[:-2] if len(w) > 6 else w[:-1] if len(w) > 4 else w


GENERAL = {_stem(x) for x in ("Plac", "Placu", "Rondo", "Ronda", "Rondzie", "Ulica", "Ulicy", "Ulic", "Ulice", "Aleja", "Alei", "Aleje", "Droga", "Drogi", "Most", "Mostu", "Kładka", "Kładki", "Wiadukt",
                                   "Ścieżka", "Ścieżki", "Chodnik", "Chodnika", "Modernizacja", "Prace", "Roboty", "Nowa", "Nowe", "Nowy", "Miasto", "Miasta", "Centrum", "Etap", "Osiedle", "Osiedla")}


_MONTHS = {"stycz": 1, "luty": 2, "lute": 2, "lut ": 2, "marz": 3, "marc": 3, "kwie": 4, "maj": 5, "czerw": 6, "lip": 7,
           "sierp": 8, "wrze": 9, "pazdz": 10, "listop": 11, "grud": 12}


def _month_end(d: str) -> str:
    """"2026-02" → "2026-02-28"."""
    year, month = int(d[:4]), int(d[5:7])
    return (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).isoformat()


# The end of a detour or of works, told of alone: there is nothing left to make a page of (30.12.2026)
_OVER = re.compile(r"(?i)\W*(?:zakończeni[eu]|koniec|odwołani[eu]|przywróceni[eu])\b")
_REFS = re.compile(r"\s*[\[(]\s*T\d+(?:\s*(?:,|;|i|oraz)\s*T\d+)*\s*[\])]")  # "(T10, T11)": a text's id in a sentence of the page


def _cleared(ans: dict, texts: list[dict]) -> dict:
    """The answer without the texts' ids in its sentences, and without an end on 1 January that no text names: a year alone,
    made into a day."""
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        return [clean(v) for v in x] if isinstance(x, list) else _REFS.sub("", x) if isinstance(x, str) else x
    out = clean(ans)
    named = any(re.search(r"(?i)\b0?1\.0?1\.20|\b1 stycznia|nowego roku", t["title"] + " " + t["body"]) for t in texts)
    if str(out.get("to") or "").endswith("-01-01") and not named:
        out.update(to=None, to_text=out.get("to_text") or out["to"][:4])
    return out


_ROUGH = re.compile(r"\d{4}(-(0[1-9]|1[0-2])(-\d\d)?)?")  # a day, a month or a year


def _milestones(rec: dict, dated: dict[str, str]) -> list[dict]:
    """The stages as "Oś czasu" draws them. A day, a month or a year stays as given. One with no date: the work's own
    start or planned end when it is that (a planned end nobody dates is left out); else, once the work runs, it is behind us ("was"), known by the day of the
    first text that tells of it ("by": "przed 9 sty") if any does. A planned end that passed with no date tells nothing: left out."""
    status, out = rec.get("status"), []
    day = lambda x: bool(re.fullmatch(r"\d{4}-\d\d-\d\d", str(x or "")))  # noqa: E731
    stages = [dict(m) for m in rec.get("milestones") or []]
    planned = any(m.get("t") == "koniec_plan" and _ROUGH.fullmatch(str(m.get("d") or "")) for m in stages)
    for m in stages:
        t = m.get("t")
        if _ROUGH.fullmatch(str(m.get("d") or "")):
            out.append(m)
            continue
        m.pop("d", None)
        if t == "start" and day(rec.get("from")) and not (rec.get("from_text") and rec["from"].endswith("-01")):
            m["d"] = rec["from"]
        elif t == "koniec_plan":
            if status == "zakonczone" or planned or re.match(r"(?i)pierwotn|poprzedni", m.get("n") or ""):
                continue
            if not (end := rec["to"] if day(rec.get("to")) else _rough_end(rec.get("to_text"))):
                continue  # "planned end: ?" says nothing
            m["d"] = end
        elif status != "planowane" and (t != "koniec" or status == "zakonczone"):
            m["was"] = 1
            by = min((dated[u] for u in m.get("src") or [] if u in dated), default=None)
            # an end told of before the start is the notice of the work, not news of its end
            if by and not (t == "koniec" and by <= max(str(rec.get("from") or ""), str(rec.get("to") or ""))):
                m["by"] = by
        out.append(m)
    # the stages come in their order: one is no later than those after it (a delay found in January: the start was before)
    known = None
    for m in reversed(out):
        if m.get("t") in ("koniec_plan", "koniec"):
            continue
        if m.get("by"):
            m["by"] = known = min(m["by"], known or m["by"])
        elif day(m.get("d")):
            known = min(m["d"], known or m["d"])
        elif m.get("was") and known and known <= max(dated.values(), default=""):
            m["by"] = known  # no text named for it, but it stands before a stage whose day is known
    return out


def _rough_end(words: str | None) -> str | None:
    """"wiosna 2027" → "2027", "listopad 2026" → "2026-11"; None when it names no one year."""
    words = unidecode(str(words or "")).lower()
    years = set(re.findall(r"\b(20\d\d)\b", words))
    if len(years) != 1:
        return None
    months = {n for stem, n in _MONTHS.items() if stem in words + " "}
    return years.pop() + (f"-{months.pop():02d}" if len(months) == 1 else "")


def _planned_end(rec: dict) -> str | None:
    """When the work is to end, as far as anything says: its "to", its latest planned-end milestone, else the end of the
    month or year its words name ("listopad 2026" → 2026-11-30, "2027" → 2027-12-31)."""
    iso = re.compile(r"\d{4}-\d\d-\d\d")
    if iso.fullmatch(str(rec.get("to") or "")):
        return rec["to"]
    plan = max((d if iso.fullmatch(d) else _month_end(d) for m in rec.get("milestones") or [] if m.get("t") == "koniec_plan"
                and len(d := str(m.get("d") or "")) >= 7 and _ROUGH.fullmatch(d)), default=None)
    if plan:
        return plan
    words = unidecode(str(rec.get("to_text") or "")).lower()
    years = re.findall(r"\b(20\d\d)\b", words)
    if not years:
        return None
    year = int(years[-1])
    month = max((n for stem, n in _MONTHS.items() if stem in words + " "), default=None) if len(set(years)) == 1 else None
    if not month:
        return f"{year}-12-31"
    return _month_end(f"{year}-{month:02d}")


def _quiet(rec: dict, today: date) -> str | None:
    """The owner's rule (23.12.2026): a work no text has named for QUIET_DAYS, whose planned end is not still ahead, is
    most likely over (a water main fixed in September, its detour "until revoked" never revoked in a notice): it leaves the
    lists and the map, its page stays. Returns the date of its newest text then. A new text about it brings it back."""
    if rec.get("status") == "zakonczone":
        return None
    last = max((t["d"] for t in rec.get("timeline") or [] if t.get("d")), default=None)
    if not last or last >= (today - timedelta(days=QUIET_DAYS)).isoformat():
        return None
    end = _planned_end(rec)
    if end and end >= today.isoformat():
        return None
    return last


def _drawn(changes: list[dict], marker: dict | None) -> bool:
    """Something of the work is on the map: a change's line or point; for a work that lists no change on a street (one
    planned, or finished and reopened), its marker where it was found (not the town's middle). A work whose changes
    name streets the map could not find shows nothing (the owner, 23.12.2026: then it is not shown)."""
    if any(c["lines"] or c.get("points") for c in changes):
        return True
    return not any(g.get("street") for c in changes for g in c.get("geo") or []) and bool(marker) and not marker.get("approx")


# Words any road work's title has: no sign two titles name the same work
_GENERIC = {_w for _w in ("remont przebudowa rozbudowa budowa modernizacja naprawa zmiana organizacji ruchu ulicy ulica "
                          "drogi droga powiatowej powiatowa krajowej gminnej prace roboty drogowe zamkniecie utrudnienia "
                          "objazd nawierzchni skrzyzowania tarnowie tarnow").split()}


def _same_subject(title: str | None, known: list[str]) -> bool:
    """The title shares a word that is not generic (a street, a place, a road's number) with what is known of the work."""
    def words(text: str) -> set[str]:
        return {_stem(x) for x in re.findall(r"\w+", text or "")
                if len(x) > 3 and unidecode(x).lower() not in _GENERIC} | set(re.findall(r"\b\d{3,4}[A-Z]?\b", text or ""))
    mine = words(title or "")
    return not mine or bool(mine & set().union(*(words(k) for k in known)))


def _no_dashes(f: dict) -> dict:
    """Our own text has no dashes as separators (the owner's rule): "Roboty – ul. Komunalna" → "Roboty: ul. Komunalna"."""
    def fix(text, title=False):
        return re.sub(r"\s+[–—-]\s+", ": " if title else ", ", text) if isinstance(text, str) else text
    f["title"] = fix(f.get("title"), True)
    for k in ("place", "short", "what", "from_text", "to_text"):
        f[k] = fix(f.get(k))
    for c in f.get("changes") or []:
        c["w"], c["d"] = fix(c.get("w"), True), fix(c.get("d"))
    return f


DATE_WORDS = 60  # "9 miesięcy od podpisania umowy": a date said in words is no longer than that


def _date_words(text: str | None) -> str | None:
    """A date said in words, without what the AI adds to it: Plac Drzewny's end came with 600 characters of its own notes
    ("Wait, from_text/to_text are not required…"), and the page showed them (30.12.2026)."""
    if not text or len(text) <= DATE_WORDS:
        return text
    first = re.split(r"\s*(?:[(;\n]|\s/\s|\.\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ]))", text.strip(), maxsplit=1)[0].strip(" ,.")
    return first if first and len(first) <= DATE_WORDS else None


STREET_MADE = re.compile(r"\b(?:(?:prze|roz)?budow|remont)\w*\s+(?:drog|ulic|ul\.)", re.I)  # the street itself, not lights or a pipe on it


def _title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unidecode(title or "").lower())


def mentions(text: str, phrase: str) -> bool:
    """Every word of the phrase in the text, in any case form ("Lwowska" finds "Lwowskiej")."""
    t = unidecode(text or "").lower()
    return all(_stem(w) in t for w in re.findall(r"\w+", phrase) if len(w) > 2)


class State:
    def __init__(self, path: Path):
        self.path = path
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            raw = {}
        self.texts: dict[str, dict] = raw.get("texts", {})
        self.disc: dict[str, dict] = raw.get("disc", {})  # news articles found by discovery: what the AI said
        self.disc_checked: dict[str, str] = raw.get("disc_checked", {})
        self.link: dict[str, dict] = raw.get("link", {})
        self.rel: dict[str, dict[str, dict]] = raw.get("rel", {})
        self.works: dict[str, dict] = raw.get("works", {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"texts": self.texts, "link": self.link, "rel": self.rel, "works": self.works,
                                   "disc": self.disc, "disc_checked": self.disc_checked}, ensure_ascii=False))
        tmp.replace(self.path)

    def put(self, t: fetch.Text) -> None:
        old = self.texts.get(t.url)
        d = t.as_dict()
        d["h"] = _h(t.title + "\n" + t.body)
        if old and old.get("h") != d["h"]:
            log.debug("informacje: tekst zmieniony: %s", t.url)
        self.texts[t.url] = {**(old or {}), **d}


class Informacje:
    def __init__(self, settings, ai, geo, now: datetime, cfg: dict | None = None):
        self.settings, self.ai, self.geo, self.now = settings, ai, geo, now
        self.cfg = cfg if cfg is not None else load_config(settings.sources_file)
        self.cfg = {**self.cfg, "news": fetch.kept_in(self.cfg.get("news", []), settings.cache_dir / "informacje")}
        self.today = now.date()
        self.since = fetch.since_days(int(self.cfg.get("history_days", HISTORY_DAYS)), now)
        self.state = State(settings.cache_dir / "informacje" / "state.json")
        self.streets = Streets(settings.cache_dir)
        self.fixes: dict = self.cfg.get("poprawki") or {}
        self.busy: set[str] = set()  # news sites that asked us to slow down in this run
        # Minutes of AI work per build: the open fallback model takes ~30 s an answer and is not counted against the
        # daily allowance, so time is what bounds a build (the rest waits whole for the next one)
        import os
        import time as _time
        self._clock = _time.monotonic
        self.deadline = self._clock() + float(os.environ.get("TE_INFO_MINUTES", "150")) * 60
        self.stats = {"board_texts": 0, "linked": 0, "new_works": 0, "news_found": 0, "judged": 0, "filled": 0,
                      "ai_waiting": 0}
        self.judging, self.counted = Progress(log, "informacje: artykuły do oceny", 0), {}  # {work: its articles counted at the start}

    def _ai_ok(self) -> bool:
        if self._clock() > self.deadline:
            if not self.stats.get("out_of_time"):
                log.info("informacje: czas na AI w tej aktualizacji minął, reszta w następnej")
            self.stats["out_of_time"] = True
            return False
        return self.ai.info_budget_left()

    # ── 1. the road authorities' posts ───────────────────────────────────────────────────────
    def read_boards(self) -> None:
        # One authority may post the same notice on two of its sites: the same day and title are one text (the first
        # board's, as sources.yaml lists them).
        seen = {(t["date"], _title_key(t["title"])): u for u, t in self.state.texts.items() if t["kind"] == "board"}
        for b in self.cfg.get("boards", []):
            texts = fetch.board_texts(b, self.since)
            self.stats["board_texts"] += len(texts)
            for t in texts:
                if seen.setdefault((t.date, _title_key(t.title)), t.url) != t.url:
                    continue
                self.state.put(t)

    # ── 2. which work each post is about ─────────────────────────────────────────────────────
    def _works_list(self, without: frozenset[str] = frozenset()) -> str:
        rows = []
        for w in self.state.works.values():
            if w.get("merged_into") or w.get("hidden") or w["id"] in without:
                continue
            stretch = f" · odcinek: {w['stretch']}" if w.get("stretch") else ""
            rows.append(f"{w['id']}: {w['name']} · {w.get('place', '')} ({w.get('town', '')}){stretch}")
        return "\n".join(rows) or "(brak)"

    def link_posts(self) -> None:
        todo = sorted((t for t in self.state.texts.values() if t["kind"] == "board"
                       and self.state.link.get(t["url"], {}).get("v") != prompts.LINK_VERSION),
                      key=lambda t: (t["date"], t["url"]))
        step = Progress(log, "informacje: komunikaty zarządców dróg", len(todo))
        for t in todo:
            if not self._ai_ok():
                self.stats["ai_waiting"] += 1
                continue
            hint = next((b.get("hint", "") for b in self.cfg.get("boards", []) if b.get("id") == t["src"]), "")
            ans = self.ai.ask_info(prompts.LINK_PROMPT.format(
                works=self._works_list(), source=t["name"], date=t["date"], title=t["title"],
                body=t["body"][:FILL_TEXT_CHARS], hint=f"\nO tym źródle: {hint}\n" if hint else ""), prompts.LINK_SCHEMA)
            if ans is None:
                self.stats["ai_waiting"] += 1
                continue
            self.stats["linked"] += 1
            entry = {"v": prompts.LINK_VERSION, "road": bool(ans.get("road")), "why": ans.get("why", "")}
            if entry["road"]:
                wid = ans.get("work")
                if wid not in self.state.works:  # a new one needs a place, and to be still ahead or on
                    wid = self._new_work(t, ans) if (ans.get("place") or "").strip() and not _OVER.match(t["title"]) else None
                if wid:
                    entry["work"] = wid
                    w = self.state.works[wid]
                    if t["url"] not in w["posts"]:
                        w["posts"].append(t["url"])
                else:
                    entry["road"] = False
            self.state.link[t["url"]] = entry
            self.state.save()
            step()
        step.end()

    def _new_work(self, t: dict, ans: dict) -> str | None:
        town = (ans.get("town") or "Tarnów").strip()
        pt = self._town_point(town)
        if pt is None or self._far(pt):
            log.debug("informacje: %s: %s poza zasięgiem", t["url"], town)
            return None
        name = (ans.get("name") or t["title"]).strip()
        base = f"{t['date']}/{slugify(name)}"
        wid, n = base, 2
        while wid in self.state.works:
            wid, n = f"{base}-{n}", n + 1
        self.state.works[wid] = {"id": wid, "name": name, "place": ans.get("place") or "", "town": town,
                                 "keywords": [k for k in ans.get("keywords") or [] if len(k) > 2][:6],
                                 "created": self.today.isoformat(), "posts": [], "news_checked": {}}
        self.stats["new_works"] += 1
        log.debug("informacje: nowa inwestycja %s (%s)", wid, t["url"])
        return wid

    def _town_point(self, town: str) -> tuple[float, float] | None:
        try:
            return self.geo.town(town)
        except Exception:  # noqa: BLE001 - a geocoder hiccup leaves the work for the next build
            return None

    def _far(self, pt: tuple[float, float]) -> bool:
        from ..geo import distance_from_tarnow
        return distance_from_tarnow(*pt) > self.settings.radius_km

    # ── 2b. works the authorities never posted about, from the news (large, clearly identified ones) ─────
    def discover(self) -> None:
        """The news sites searched for road works in general; each article that names a town within the radius and a
        road work in its title is put to the AI: about a known work (joined to it), a new large and clearly identified
        one (a work of its own, marked as from the media), or neither. Never asked twice."""
        phrases = self.cfg.get("discover", {}).get("phrases") or DISCOVER_PHRASES
        found: list[dict] = []
        for site in self.cfg.get("news", []):
            if site.get("type", "wordpress") != "wordpress" and not fetch.local(site) or site["id"] in self.busy:
                continue  # sites through the proxy are searched per work only (their pages cost a round each)
            last = self.state.disc_checked.get(site["id"])
            if last and last >= self.today.isoformat():
                continue
            since = self.since if not last or fetch.local(site) else max(self.since, datetime.fromisoformat(last) - timedelta(days=NEWS_OVERLAP_DAYS))
            if days := site.get("discover_days"):  # a site added later: the works of a year ago are known or long over
                since = max(since, fetch.since_days(int(days), self.now))
            try:
                texts, _ = fetch.news_search(site, phrases, since)
            except fetch.Busy:
                self.busy.add(site["id"])
                continue
            for t in texts:
                if t.url in self.state.disc or (t.url in self.state.texts and self.state.texts[t.url]["kind"] == "board"):
                    continue
                if not DISCOVER_TITLE.search(t.title) or not self._near_town(t.title + "\n" + t.body):
                    continue
                self.state.put(t)
                found.append(self.state.texts[t.url])
            self.state.disc_checked[site["id"]] = self.today.isoformat()
        # an article each known work's search found and judged as not its own: maybe another work on the same street
        again: dict[str, str] = {}  # an article discovery once gave a work that has since judged it not its own → that work
        for u, (_, t) in self._rejected_by_all().items():
            if self._why_not_discovered(t):
                continue
            d = self.state.disc.get(u)
            if d is None:
                found.append(t)
            elif d.get("work") in (by := self._refused_by(u)) and d.get("by") != sorted(by):
                again[u] = d["work"]
                found.append(t)
        for u, wid in self._passed_over(again).items():
            again[u] = wid
            found.append(self.state.texts[u])
        todo = [t for u, t in self.state.texts.items() if u in self.state.disc
                and self.state.disc[u].get("v") not in {prompts.DISCOVER_VERSION, *prompts.DISCOVER_KEPT}]
        todo += [t for t in found if t["url"] not in self.state.disc or t["url"] in again]
        todo = sorted({t["url"]: t for t in todo}.values(), key=lambda t: (t["date"], t["url"]))
        self.stats["discover_found"] = self.stats.get("discover_found", 0) + len(todo)  # both passes of a build
        made: dict[str, str] = {}  # a new work's name in this batch → its id
        groups: dict[str, list[dict]] = {}
        for t in todo:
            if wid := again.get(t["url"]):
                groups.setdefault(self.state.works.get(wid, {}).get("merged_into") or wid, []).append(t)
        step = Progress(log, "informacje: artykuły bez swojej pracy", len(todo))
        for wid, group in groups.items():
            self._discover_refused(group, wid, step)
        todo = [t for t in todo if t["url"] not in again]
        for i in range(0, len(todo), DISCOVER_BATCH):
            batch = todo[i:i + DISCOVER_BATCH]
            if not self._ai_ok():
                self.stats["ai_waiting"] += len(batch)
                break
            arts = "\n\n".join(f"[A{n}] {t['date']} · {t['name']}: {t['title']}"
                                 + f"\n{t['body'][:RELEVANT_CHARS]}" for n, t in enumerate(batch, 1))
            ans = self.ai.ask_info(prompts.DISCOVER_PROMPT.format(works=self._works_list(), articles=arts), prompts.DISCOVER_SCHEMA)
            if ans is None:
                self.stats["ai_waiting"] += len(batch)
                break
            step(len(batch))
            for item in ans.get("items", []):
                m = re.fullmatch(r"A?(\d+)", str(item.get("id", "")).strip())
                if not m or not 1 <= int(m.group(1)) <= len(batch):
                    continue
                t = batch[int(m.group(1)) - 1]
                entry = {"v": prompts.DISCOVER_VERSION, "why": item.get("why", "")}
                wid = item.get("work") if item.get("work") in self.state.works else None
                if wid and self.state.rel.get(wid, {}).get(t["url"], {}).get("about") is False:
                    wid = None
                new = item.get("new") if not wid else None
                started = False
                if new and new.get("name"):
                    wid = made.get(new["name"].strip().lower()) or self._media_work(t, new)
                    if wid:
                        made[new["name"].strip().lower()] = wid
                        entry["new"] = started = True
                if wid:
                    entry["work"] = wid
                    if started:
                        self.state.rel.setdefault(wid, {})[t["url"]] = {"v": prompts.RELEVANT_VERSION, "about": True,
                                                                         "ty": item.get("ty") or "ogolne", "why": item.get("why", "")}
                    else:
                        # A known work: only a candidate, judge_news compares the stretch with the work's own texts. Taken
                        # at discovery's word, Lwowska under the viaduct sat on the page of Lwowska's next stretch (26.12.2026).
                        self.state.rel.setdefault(wid, {}).setdefault(t["url"], {})
                self.state.disc[t["url"]] = entry
            self.state.save()
        step.end()

    @staticmethod
    def _starts(words) -> set[str]:
        """Words by their first six letters, the same in every case: "Lwowska", "Lwowskiej"."""
        return {unidecode(x).lower()[:6] for x in words}

    def _named_streets(self, w: dict) -> set[str]:
        """The proper names in a work's name, without the town's and without "Plac", "Rondo"."""
        return self._starts(re.findall(r"\b[A-ZĄĆĘŁŃÓŚŹŻ]\w{4,}", w["name"][1:])) - self._starts((w.get("town") or "").split()) \
            - {"placu", "ronda", "rondo", "rondzi", "ulica", "ulicy", "aleja", "alei"}

    def _same_street(self, new: dict, known: dict | None) -> bool:
        """A work made of articles passed over for a known work's street is on that street: a market square's paving and
        a cathedral's crypts got pages this way (27.12.2026). A known work that names none cannot tell."""
        said = " ".join([new.get("name") or "", new.get("place") or "", *(new.get("keywords") or [])])
        streets = self._named_streets(known) if known else set()
        return not streets or bool(streets & self._starts(re.findall(r"\w{5,}", said)))

    def _passed_over(self, again: dict[str, str]) -> dict[str, str]:
        """Articles discovery gave no work whose title names the street of a work we have → that work. "Neither known nor
        new" was often said of another stretch of the same street, one article at a time (Lwowska by the viaduct,
        27.12.2026). They are asked together, and again whenever the street has an article not asked so yet: one bad
        answer is never the last word."""
        live = [(w, self._named_streets(w)) for w in self._live()]
        by_work: dict[str, list[str]] = {}
        for u, d in self.state.disc.items():
            t = self.state.texts.get(u)
            if d.get("work") or not t or t["kind"] != "news" or self._why_not_discovered(t):
                continue
            named = self._starts(re.findall(r"\w{5,}", t["title"]))
            if w := next((w for w, streets in live if streets & named), None):
                by_work.setdefault(w["id"], []).append(u)
        waiting = set(again.values())
        return {u: wid for wid, us in by_work.items() if wid in waiting or any("by" not in self.state.disc[u] for u in us)
                for u in us}

    def _discover_refused(self, group: list[dict], street_of: str, step=lambda n: None) -> None:
        """Articles discovery gave a work that has since judged them not its own, put to the AI together and without that
        work on the list: grouped into the works they are about. (Asked one by one with the rest, it gave the same work
        again, or none, "already under way": Lwowska under the viaduct had no page, 26.12.2026.) street_of: the known
        work on whose street they are."""
        for i in range(0, len(group), RELEVANT_BATCH):
            batch = group[i:i + RELEVANT_BATCH]
            # off the list: the works every one of them was refused by (not named either: the new work was given their name)
            refused = frozenset.intersection(*(self._refused_by(t["url"]) for t in batch))
            ans = self.ai.ask_info(prompts.REFUSED_PROMPT.format(
                works=self._works_list(refused),
                articles="\n\n".join(f"[A{n}] {t['date']} · {t['name']}: {t['title']}\n{t['body'][:RELEVANT_CHARS]}"
                                     for n, t in enumerate(batch, 1))), prompts.REFUSED_SCHEMA) if self._ai_ok() else None
            if ans is None:
                self.stats["ai_waiting"] += len(batch)
                return
            step(len(batch))
            entries = {t["url"]: {"v": prompts.DISCOVER_VERSION, "why": "żadna duża praca drogowa", "again": True,
                                  "by": sorted(self._refused_by(t["url"]))} for t in batch}
            for g in ans.get("works", []):
                said = {m[0] for a in g.get("articles") or [] if (m := re.search(r"\d+", str(a)))}  # "A1", "[A1]"
                texts = [t for n, t in enumerate(batch, 1) if str(n) in said]  # the oldest first
                wid = g.get("work") if g.get("work") in self.state.works and g["work"] not in refused else None
                if wid and any(wid in self._refused_by(t["url"]) for t in texts):
                    wid = None  # a work that has refused one of them is not the work they are about
                if not texts or not (wid or (g.get("large") and g.get("name"))):
                    continue
                started = not wid
                if started and not self._same_street(g, self.state.works.get(street_of)):
                    continue
                wid = wid or self._media_work(texts[0], g)
                if not wid:
                    continue
                if started:
                    self.state.works[wid]["apart"] = street_of  # told apart by its stretch: never joined to it as a twin
                    for r in self.state.rel.get(street_of, {}).values():  # some of its articles may be the new work's
                        if r.get("about"):
                            r["v"] = 0
                if started and g.get("stretch"):  # told from all of its articles, not only the one it starts from
                    w = self.state.works[wid]
                    w["stretch"], w["stretch_key"] = g["stretch"].strip()[:160], self._stretch_key(self._own_texts(w))
                for t in texts:
                    entries[t["url"]].update({"work": wid, "why": g.get("why", ""), **({"new": True} if started else {})})
                    rel = self.state.rel.setdefault(wid, {})
                    if started and t is texts[0]:
                        rel[t["url"]] = {"v": prompts.RELEVANT_VERSION, "about": True, "ty": "ogolne", "why": g.get("why", "")}
                    else:  # judged next, against the stretch; a work that has refused it keeps its word
                        rel.setdefault(t["url"], {})
            self.state.disc.update(entries)
            self.state.save()

    def _refused_by(self, url: str) -> frozenset[str]:
        return frozenset(wid for wid, rel in self.state.rel.items() if rel.get(url, {}).get("about") is False)

    def _near_town(self, text: str) -> bool:
        """The text names a town a work from the news may be in (the owner's choice: Tarnów), among any others: the
        AI then says which town the work is in, and a work is made only in a chosen one."""
        from ..geo import towns_named
        return bool(towns_named(text) & self._media_towns())

    def _media_work(self, t: dict, new: dict) -> str | None:
        town = (new.get("town") or "Tarnów").strip()
        if town not in self._media_towns():
            return None
        base = f"{t['date']}/{slugify(new['name'])}"
        wid, n = base, 2
        while wid in self.state.works:
            wid, n = f"{base}-{n}", n + 1
        self.state.works[wid] = {"id": wid, "name": new["name"].strip(), "place": new.get("place") or "", "town": town,
                                 "keywords": [k for k in new.get("keywords") or [] if len(k) > 2][:6],
                                 "created": self.today.isoformat(), "posts": [], "news_checked": {}, "media": True,
                                 "seed": t["url"]}
        self.stats["new_works"] += 1
        self.stats["media_works"] = self.stats.get("media_works", 0) + 1
        return wid

    # ── the owner's corrections that change which texts a work has ───────────────────────────
    def _apply_structure_fixes(self) -> None:
        for wid, fx in self.fixes.items():
            w = self.state.works.get(wid)
            if not w or not isinstance(fx, dict):
                continue
            w["hidden"] = bool(fx.get("ukryj"))
            into = fx.get("polacz_z")
            if into and into in self.state.works and into != wid:
                w["merged_into"] = into
                target = self.state.works[into]
                target["posts"] = list(dict.fromkeys(target["posts"] + w["posts"]))
            if fx.get("slowa"):
                w["keywords"] = list(fx["slowa"])

    def _media_towns(self) -> set[str]:
        return set(self.cfg.get("discover", {}).get("towns") or ["Tarnów"])

    def _drop_out_of_area(self) -> None:
        """Works from the news in a town the owner did not choose (made before the rule): gone, with their verdicts."""
        towns = self._media_towns()
        for wid in [wid for wid, w in self.state.works.items() if w.get("media") and (
                w.get("town") not in towns or w.get("apart") and not self._same_street(w, self.state.works.get(w["apart"])))]:
            del self.state.works[wid]
            self.state.rel.pop(wid, None)
            self.stats["media_dropped"] = self.stats.get("media_dropped", 0) + 1

    def _merge_media_twins(self) -> list[dict]:
        """A work from the news that is an authority's work under another name (most of its articles are that work's
        too): joined to it, as poprawki: polacz_z would. The works that gained, for a new fill."""
        official = [w for w in self._live() if w["posts"]]
        gained = []
        for m in [w for w in self._live() if w.get("media")]:
            mine = {u for u, r in self.state.rel.get(m["id"], {}).items() if r.get("about")}
            if len(mine) < MERGE_MIN_SHARED:
                continue
            best, shared = None, 0
            for o in official:
                if m.get("apart") == o["id"]:
                    continue
                if self.state.rel.get(o["id"], {}).get(m.get("seed"), {}).get("about") is False:
                    continue  # made from an article that work refused (another stretch of its street): never its twin
                n = len(mine & {u for u, r in self.state.rel.get(o["id"], {}).items() if r.get("about")})
                if n > shared:
                    best, shared = o, n
            if best and shared >= MERGE_MIN_SHARED and shared * 2 >= len(mine):
                m["merged_into"], m["auto_merged"] = best["id"], True
                gained.append(best)
                self.stats["media_merged"] = self.stats.get("media_merged", 0) + 1
        return gained

    def _live(self) -> list[dict]:
        towns = self._media_towns()
        return [w for w in self.state.works.values() if not w.get("merged_into") and not w.get("hidden")
                and not (w.get("media") and w.get("town") not in towns)]

    # ── 3. news ──────────────────────────────────────────────────────────────────────────────
    def _searchable(self, w: dict) -> bool:
        f = w.get("fill") or {}
        if f.get("status") != "zakonczone":
            return True
        end = f.get("to") or max((self.state.texts[u]["date"] for u in w["posts"] if u in self.state.texts), default="")
        return bool(end) and end >= (self.today - timedelta(days=DONE_KEEP_DAYS)).isoformat()

    def search_news(self, works: list[dict] | None = None) -> None:
        sites = [s for s in self.cfg.get("news", []) if s["id"] not in self.busy]
        for w in works if works is not None else self._live():
            if not self._searchable(w):
                continue
            words = list(dict.fromkeys((w.get("keywords") or []) + ((w.get("fill") or {}).get("aka") or [])))[:8]
            if not words:
                continue
            for site in sites:
                last = w["news_checked"].get(site["id"])
                if last and last >= (self.today - timedelta(days=NEWS_EVERY_DAYS - 1)).isoformat():
                    continue
                since = self.since if not last or fetch.local(site) else max(
                    self.since, datetime.fromisoformat(last) - timedelta(days=NEWS_OVERLAP_DAYS))
                every = int(site.get("every_days", NEWS_EVERY_DAYS))
                if last and every > NEWS_EVERY_DAYS and last >= (self.today - timedelta(days=every - 1)).isoformat():
                    continue
                try:
                    found, complete = fetch.news_search(site, words, since)
                except fetch.Busy:
                    log.debug("informacje: %s asked to slow down", site["id"])
                    self.busy.add(site["id"])
                    sites = [s for s in sites if s["id"] != site["id"]]
                    continue
                for t in found:
                    if t.url in self.state.texts and self.state.texts[t.url]["kind"] == "board":
                        continue
                    text = t.title + "\n" + t.body
                    if not any(mentions(text, k) for k in words):
                        continue
                    if w.get("town") and not mentions(text, w["town"]):  # the same street name elsewhere
                        continue
                    self.state.put(t)
                    self.state.rel.setdefault(w["id"], {}).setdefault(t.url, {})
                    self.stats["news_found"] += 1
                if complete:  # a search waiting for the proxy's copies is asked again (and its pages taken) next time
                    w["news_checked"][site["id"]] = self.today.isoformat()
            self.state.save()

    def _streets(self, w: dict) -> set[str]:
        """The names a work's place and search words give, without the town's: what works of one street share."""
        words = re.findall(r"\b[A-ZĄĆĘŁŃÓŚŹŻ]\w{4,}", " / ".join([w.get("place") or "", *(w.get("keywords") or [])]))
        return {_stem(x) for x in words} - {_stem(x) for x in (w.get("town") or "").split()}

    def _others(self, w: dict) -> str:
        rows = []
        for o in self._live():
            if o["id"] == w["id"]:
                continue
            stretch = f" · odcinek: {o['stretch']}" if o.get("stretch") else ""
            rows.append(f"- {o['name']} · {o.get('place', '')} ({o.get('town', '')}){stretch}")
        return "\n".join(rows) or "(brak)"

    def _own_texts(self, w: dict) -> list[dict]:
        """The texts that say what a work is: the authority's posts; for one from the news, the article that started it
        (an older work, made before that was kept: its earliest article)."""
        own = w["posts"][:4]
        if not own:
            mine = sorted((u for u, r in self.state.rel.get(w["id"], {}).items() if r.get("about") and u in self.state.texts),
                          key=lambda u: self.state.texts[u]["date"])
            own = [w["seed"]] if w.get("seed") else mine[:1]
        return [self.state.texts[u] for u in own if u in self.state.texts]

    @staticmethod
    def _stretch_key(own: list[dict]) -> str:
        return _h(f"{prompts.STRETCH_VERSION}|" + "|".join(f"{t['url']}#{t['h']}" for t in own))

    def _stretch(self, w: dict) -> bool:
        """Which part of its street the work is on, asked once per set of its own texts: with only "Rozbudowa ulicy
        Lwowskiej" to go by, the AI took articles on another stretch for this work's (26.12.2026). False: not yet known."""
        own = self._own_texts(w)
        if not own:
            return True
        key = self._stretch_key(own)
        if w.get("stretch_key") == key:
            return True
        ans = self.ai.ask_info(prompts.STRETCH_PROMPT.format(
            name=w["name"], place=w.get("place", ""), town=w.get("town", ""),
            texts="\n\n".join(f"{t['date']} · {t['title']}\n{t['body'][:RELEVANT_CHARS]}" for t in own)),
            prompts.STRETCH_SCHEMA) if self._ai_ok() else None
        if ans is None:
            return False
        w["stretch"], w["stretch_key"] = str(ans.get("stretch") or "").strip()[:160], key
        self.state.save()
        return True

    def _said_names(self, w: dict) -> set[str]:
        """The beginnings of every proper name a work goes by (its name, place and search words), without the town's: an article
        with none of them is hardly ever about it. Words of road works in general ("Remont", "Rondo") are no names."""
        town = [_stem(x)[:-1] for x in (w.get("town") or "").split()]
        words = re.findall(r"\b[A-ZĄĆĘŁŃÓŚŹŻ]\w{3,}", " / ".join([w["name"][1:], w.get("place") or "", *(w.get("keywords") or [])]))
        plain = [unidecode(x).lower() for x in words if not DISCOVER_TITLE.search(x) and _stem(x) not in GENERAL]
        return {x if len(x) == 4 else x[:min(6, len(x) - 2)] for x in plain if not any(x.startswith(t) and len(x) <= len(t) + 4 for t in town)}

    def _unread(self, w: dict) -> list[str]:
        return [u for u, r in self.state.rel.get(w["id"], {}).items() if r.get("v") != prompts.RELEVANT_VERSION and u in self.state.texts
                and not (r.get("v") in prompts.RELEVANT_NO_KEPT and r.get("about") is False)]

    def _unjudged(self, w: dict) -> list[str]:
        """The articles still to be put to the AI. A search word like "remont" or "organizacja ruchu" brings a work every article
        with it, thousands for all the works (31.12.2026): those that say none of its names, under a title that is not about road works,
        are not asked about, nor on its page. ("Zamiast ronda skrzyżowanie ze światłami?" names no street and is the work's own.)"""
        names = self._said_names(w)

        def said(u: str) -> bool:
            t = self.state.texts[u]
            return not names or bool(DISCOVER_TITLE.search(t["title"])) or any(n in unidecode(t["title"] + "\n" + t["body"]).lower() for n in names)
        return [u for u in self._unread(w) if said(u)]

    def judge_news(self, works: list[dict] | None = None) -> None:
        for w in works if works is not None else self._live():
            rel = self.state.rel.get(w["id"], {})
            todo = self._unjudged(w)
            self.judging.more(len(todo) - self.counted.get(w["id"], 0))
            self.counted[w["id"]] = len(todo)
            todo.sort(key=lambda u: self.state.texts[u]["date"])
            if not todo:
                continue
            if not self._stretch(w):  # judged without it, a wrong verdict would stay
                self.stats["ai_waiting"] += len(todo)
                continue
            summary = "\n".join(f"{t['date']} · {t['name']}: {t['title']}\n{t['body'][:900]}" for t in self._own_texts(w))

            def ask(batch: list[str], w=w, summary=summary) -> dict | None:
                if not self._ai_ok():
                    return None
                arts = "\n\n".join(f"[A{n}] {self.state.texts[u]['date']} · {self.state.texts[u]['name']}: "
                                   f"{self.state.texts[u]['title']}\n{self.state.texts[u]['body'][:RELEVANT_CHARS]}"
                                   for n, u in enumerate(batch, 1))
                return self.ai.ask_info(prompts.RELEVANT_PROMPT.format(
                    # what the authority's post (or, for a work from the news, the article that started it) says it is:
                    # never the fill's title, which an article judged wrongly once could have turned into another work's
                    name=w["name"] + (f", odcinek: {w['stretch']}" if w.get("stretch") else ""),
                    place=w.get("place", ""), town=w.get("town", ""), stretch=w.get("stretch") or "nieznany",
                    aka=", ".join(w.get("keywords") or []) or "brak", summary=summary or "brak",
                    others=self._others(w), articles=arts), prompts.RELEVANT_SCHEMA)
            batches = [todo[i:i + RELEVANT_BATCH] for i in range(0, len(todo), RELEVANT_BATCH)]
            for batch, ans in side_by_side(getattr(self.ai, "at_once", 1), batches, ask):
                if ans is None:
                    self.stats["ai_waiting"] += len(batch)
                    continue
                for item in ans.get("items", []):
                    m = re.fullmatch(r"A?(\d+)", str(item.get("id", "")).strip())
                    if m and 1 <= int(m.group(1)) <= len(batch):
                        rel[batch[int(m.group(1)) - 1]] = {"v": prompts.RELEVANT_VERSION, "about": bool(item.get("about")) and item.get("section") != "inny",
                                                           "ty": item.get("ty", "ogolne"), "why": item.get("why", "")}
                        self.stats["judged"] += 1
                self.state.save()
                self.judging(len(batch))
                self.counted[w["id"]] -= len(batch)

    # ── 4. everything a work's page shows ────────────────────────────────────────────────────
    def _names_work(self, w: dict, t: dict) -> bool:
        """An article names the work's street (or square) and some work on it. A work from the news has no authority's post
        to hold it: search words like "wiadukt" or "remont" brought it another work's articles, and its page became that
        work's (27.12.2026)."""
        text = t["title"] + "\n" + t["body"]
        names = self._named_streets(w)
        return not names or bool(DISCOVER_TITLE.search(text)) and bool(names & self._starts(re.findall(r"\w{5,}", text)))

    def _drifted(self, w: dict) -> bool:
        """The page of a work from the news was written about something else: its title has names, none of
        them the work's. A title with no name ("Remont kładki") says nothing."""
        names, title = self._named_streets(w), (w.get("fill") or {}).get("title") or ""
        return bool(w.get("media") and names and self._named_streets({"name": title, "town": w.get("town")})) \
            and not names & self._starts(re.findall(r"\w{5,}", title))

    def texts_of(self, w: dict) -> list[dict]:
        drop = set((self.fixes.get(w["id"]) or {}).get("usun_teksty") or [])
        urls = [u for u in w["posts"] if u in self.state.texts]
        urls += [u for u, r in self.state.rel.get(w["id"], {}).items() if r.get("about") and u in self.state.texts]
        for other in self.state.works.values():  # a work merged into this one brings its articles
            if other.get("merged_into") == w["id"]:
                urls += [u for u, r in self.state.rel.get(other["id"], {}).items() if r.get("about") and u in self.state.texts]
        out = [self.state.texts[u] for u in dict.fromkeys(urls) if u not in drop]
        if w.get("media"):
            out = [t for t in out if t["url"] == w.get("seed") or self._names_work(w, t)]
        return sorted(out, key=lambda t: (t["date"], t["kind"] != "board", t["url"]))

    def fill(self, works: list[dict] | None = None) -> None:
        for w in works if works is not None else self._live():
            texts = self.texts_of(w)
            if not texts or not (w.get("media") or any(t["kind"] == "board" for t in texts)):
                continue
            key = _h(f"{prompts.FILL_VERSION}|" + "|".join(f"{t['url']}#{t['h']}" for t in texts))
            if w.get("fill_key") == key and w.get("fill"):
                continue
            if not self._ai_ok():
                self.stats["ai_waiting"] += 1
                continue
            ids = {f"T{n}": t["url"] for n, t in enumerate(texts, 1)}
            parts, total = [], 0
            for n, t in enumerate(texts, 1):
                body = t["body"][:FILL_TEXT_CHARS]
                if total + len(body) > FILL_TOTAL_CHARS:  # the oldest articles' bodies give way first
                    body = body[:600]
                total += len(body)
                who = "komunikat zarządcy dróg" if t["kind"] == "board" else "artykuł"
                parts.append(f"[T{n}] {with_weekday(t['date'])} · {t['name']} ({who}): {t['title']}\n{body}")
            prev = w.get("fill") if w.get("fill_v") == prompts.FILL_VERSION and not self._drifted(w) else None  # a new prompt starts afresh
            back = {url: i for i, url in ids.items()}
            prev_json = json.dumps(self._short_refs({k: v for k, v in prev.items() if k not in ("diff", "kinds")}, back), ensure_ascii=False) \
                if prev else "null"
            ans = self.ai.ask_info(prompts.FILL_PROMPT.format(today=with_weekday(self.today.isoformat()), previous=prev_json,
                                                              texts="\n\n".join(parts)), prompts.FILL_SCHEMA)
            if ans is None:
                self.stats["ai_waiting"] += 1
                continue
            ans = _cleared(_no_dashes(self._resolve_refs(ans, ids)), texts)
            w["fill"], w["fill_key"], w["filled"], w["fill_v"] = ans, key, self.today.isoformat(), prompts.FILL_VERSION
            if ans.get("diff") or not w.get("history"):
                w.setdefault("history", []).insert(0, {"d": self.today.isoformat(), "diff": ans.get("diff", []),
                                                       "texts": len(texts)})
            del w["history"][20:]
            self.stats["filled"] += 1
            self.state.save()

    @staticmethod
    def _resolve_refs(obj, ids: dict):
        """The AI's text ids (T3, "[T3]") as the texts' addresses; ids it made up are dropped. An address of one of the texts
        is one too: the previous answer sent along had them, and copied back they were all dropped (29.12.2026)."""
        urls = set(ids.values())
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k in ("src", "id") and k == "src" and isinstance(v, list):
                    refs = (y for x in v for y in ([x] if x in urls else [ids.get(t) for t in re.findall(r"T\d+", str(x))] if "://" not in str(x) else []))
                    out[k] = list(dict.fromkeys(r for r in refs if r))
                elif k == "id" and isinstance(v, str) and v in ids:
                    out[k] = ids[v]
                else:
                    out[k] = Informacje._resolve_refs(v, ids)
            return out
        if isinstance(obj, list):
            return [Informacje._resolve_refs(x, ids) for x in obj]
        return obj

    @staticmethod
    def _short_refs(obj, back: dict):
        """The other way: the previous answer's addresses as this request's ids; a text no longer there is left out."""
        if isinstance(obj, dict):
            return {k: [back[x] for x in v if x in back] if k == "src" and isinstance(v, list) else Informacje._short_refs(v, back)
                    for k, v in obj.items()}
        return [Informacje._short_refs(x, back) for x in obj] if isinstance(obj, list) else obj

    # ── 5. the map ───────────────────────────────────────────────────────────────────────────
    def geometry(self, w: dict) -> tuple[list[dict], dict | None, list[str]]:
        """The changes with their lines ([[lon, lat], …] each), the marker's point, and what could not be found."""
        f = w["fill"]
        town = w.get("town") or "Tarnów"
        pt = self._town_point(town) or (50.0121, 20.9858)
        names = [g.get(k) for c in f.get("changes", []) for g in c.get("geo") or [] for k in ("street", "from", "to", "at")]
        mk = f.get("marker") or {}
        names += [mk.get("street"), mk.get("at")]
        if not mk.get("street"):  # the place may be all there is to draw by (asked in the same question)
            names += re.split(r"\s*/\s*|\s*,\s*", f.get("place") or w.get("place") or "")
        # the work's own place, "Lwowska / Orkana / Rondo Zesłańców Sybiru": its street and where the works begin and end
        own = [re.sub(r"(?i)^ul\.\s*|\bim\.\s*", "", p).strip() for p in re.split(r"\s*/\s*", w.get("place") or "") if p.strip()]
        if len(own) > 2:
            names += own
        # a stretch's end that is no street (a village on a numbered road): the geocoder's point, near the work's town
        res = Resolver(self.streets, town, pt[0], pt[1], [n for n in names if n], radius=6000,
                       place=lambda name: self._place_point(name, "", town, pt, km=8),
                       hub=re.split(r"\s*/\s*|\s*,\s*", f.get("place") or w.get("place") or ""))
        missing, approx, changes = [], [], []
        whole = None

        def own_stretch(street: str):
            """A place on the work's street the map does not know ("wiadukt kolejowy"): the work's whole stretch instead."""
            nonlocal whole
            if len(own) < 3 or unidecode(own[0]).lower() != unidecode(re.sub(r"(?i)^ul\.\s*", "", street)).strip().lower():
                return None
            whole = whole or res.stretch(own[0], own[1], own[-1])
            return whole

        for c in f.get("changes", []):
            lines = []
            for g in c.get("geo") or []:
                street = g.get("street")
                if not street:
                    continue
                if g.get("from") and g.get("to"):
                    line = res.stretch(street, g["from"], g["to"])
                    if not line and (line := res.between(g["from"], g["to"])):  # a road OSM does not name or number
                        approx.append(f"{street} od {g['from']} do {g['to']}")
                    if not line and (line := own_stretch(street)):
                        approx.append(f"{street} od {g['from']} do {g['to']}")
                    if line:
                        lines.append(line)
                    else:
                        missing.append(f"{street} od {g['from']} do {g['to']}")
                elif g.get("at") or g.get("from") or g.get("to"):
                    place = self._one(g.get("at") or g.get("from") or g.get("to"))
                    # two streets that do not meet on the map: the geocoder would give the middle of one of them
                    p = res.point(street, place) or (None if res.knows(place) else self._place_point(place, street, town, pt))
                    if p:
                        if p not in c.setdefault("points", []):  # "Słoneczna at Fatimska" and "Fatimska at Słoneczna"
                            c["points"].append(p)
                    elif line := own_stretch(street):
                        lines.append(line)
                        approx.append(f"{street} / {place}")
                    else:
                        missing.append(f"{street} / {g.get('at') or g.get('from') or g.get('to')}")
                else:  # the street alone: all of it, or its middle when it is not one line
                    if line := res.whole(street):
                        lines.append(line)
                    elif p := res.point(street, None):
                        c.setdefault("points", []).append(p)
                    else:
                        missing.append(street)
            changes.append({**c, "lines": lines})
        marker = None
        if mk.get("street"):
            at = self._one(mk.get("at"))
            p = res.point(mk["street"], at) or (None if at and res.knows(at) else self._place_point(at or mk["street"], mk["street"] if at else "", town, pt))
            if p:
                marker = {"at": p, "t": mk.get("t", "")}
            else:
                missing.append(f"znacznik: {mk['street']} / {mk.get('at') or ''}")
        if marker is None:  # the first line's middle, or a point; else the town
            for c in changes:
                for ln in c["lines"]:
                    marker = {"at": ln[len(ln) // 2], "t": mk.get("t") or c.get("w", "")}
                    break
                if marker:
                    break
        if marker is None:  # the fill named no street: the work's place ("Batorego / Krakowska": their junction)
            parts = [x for x in re.split(r"\s*/\s*|\s*,\s*", f.get("place") or w.get("place") or "") if x.strip()]
            p = None
            if parts and not ref_of(parts[0]):
                try:
                    # any two of its streets that meet, then a junction one of the changes names; a street's middle only when there is neither
                    p = (next((x for i, a in enumerate(parts) for b in parts[i + 1:] if (x := res.point(a, b))), None)
                         or next((x for c in changes for x in c.get("points", [])), None) or res.point(parts[0], None))
                except Exception:  # noqa: BLE001 - a map server's hiccup: the town, as before
                    p = None
            if p:
                marker = {"at": p, "t": mk.get("t", ""), "from_place": True}
        # nothing is said of the traffic (a street under construction): the street itself, or the stretch the place names; also when the
        # answer's marker is only the street's middle ("Rady Europy" stayed a dot, 31.12.2026), not a junction of it
        def vague() -> bool:
            """Not a junction with another street: "at" is the street itself, or words the map does not know ("cała ulica"), which the
            geocoder put somewhere along it."""
            at, known = self._one(mk.get("at")), lambda x: Informacje._starts(re.findall(r"\w{4,}", x))
            return not at or known(at) <= known(mk["street"]) or not res.knows(at)
        parts = [x for x in re.split(r"\s*/\s*|\s*,\s*", f.get("place") or w.get("place") or "") if x.strip()]
        # a street being built is the whole of it, though the answer put the marker at one end, where it meets another
        made = len(parts) == 1 and bool(STREET_MADE.search(f"{f.get('title') or ''}; {mk.get('t') or ''}"))
        if (marker is None or marker.get("from_place") or not mk.get("street") or made or vague()) and not any(c["lines"] or c.get("points") for c in changes):
            try:
                own_line = (res.whole(parts[0]) if len(parts) == 1 else res.stretch(parts[0], parts[1], parts[-1]) if len(parts) > 2 else None) if parts else None
            except Exception:  # noqa: BLE001
                own_line = None
            if own_line:
                marker = {"at": own_line[len(own_line) // 2], "t": mk.get("t", ""), "from_place": True, "line": own_line}
        if marker is None:
            marker = {"at": [pt[1], pt[0]], "t": mk.get("t", ""), "approx": True}
        return changes, marker, missing + [f"~{a}" for a in approx]

    @staticmethod
    def _one(place: str | None) -> str | None:
        """"Narutowicza i Sikorskiego", "Narutowicza / Sikorskiego": the first."""
        return re.split(r"\s+i\s+|\s*/\s*|,\s*", place.strip())[0] if place and place.strip() else None

    def _place_point(self, place: str, street: str, town: str, near: tuple[float, float], km: float = 4) -> list[float] | None:
        """A place that is no street (a viaduct, a footbridge, a hospital) by the geocoder, if it is in the town. Not a
        roundabout without its name: the geocoder gives the town's first one."""
        from ..geo import haversine_km
        if is_junction_word(place):
            return None
        try:
            hit = (self.geo.query(", ".join(x for x in (place, street, town) if x))
                   or self.geo.query(f"{place}, {town}" if street else place))
        except Exception:  # noqa: BLE001
            return None
        if hit and haversine_km(hit[0], hit[1], near[0], near[1]) < km:
            return [round(hit[1], 6), round(hit[0], 6)]
        return None

    # ── 6. the page's record ─────────────────────────────────────────────────────────────────
    def _title(self, w: dict) -> str:
        """The fill's title, unless it names nothing the work's posts and words name (taken from an article about
        something else): then the work's own name, what its posts say it is."""
        title = (w.get("fill") or {}).get("title")
        if not title:
            return w["name"]
        if w["posts"] and not _same_subject(title, [w["name"], w.get("place", ""), *(w.get("keywords") or []),
                                                    *(self.state.texts[u]["title"] for u in w["posts"] if u in self.state.texts)]):
            return w["name"]
        return title

    def record(self, w: dict) -> dict | None:
        f = w.get("fill")
        if not f:
            return None
        texts = self.texts_of(w)
        kinds = {k.get("id"): k.get("ty") for k in f.get("kinds", []) if isinstance(k, dict)}
        changes, marker, missing = self.geometry(w)
        own_line = (marker or {}).pop("line", None)
        dated = {t["url"]: t["date"] for t in texts}
        for c in changes:  # when the change came: its newest text ("the lights work" since December, not since the start)
            since = max((dated[u] for u in c.get("src") or [] if u in dated), default=None)
            if since:
                c["since"] = since
        boards = [t for t in texts if t["kind"] == "board"]
        last = boards[-1] if boards else None
        rec = {k: v for k, v in f.items() if k not in ("diff", "kinds", "changes", "marker")}
        for k in ("from_text", "to_text"):
            if k in rec:
                rec[k] = _date_words(rec[k])
        rec.update({
            "id": w["id"], "slug": w["id"], "title": self._title(w), "town": w.get("town", "Tarnów"),
            **({"media": True} if w.get("media") else {}), **({"line": own_line} if own_line else {}),
            "changes": changes, "marker": marker, "drawn": _drawn(changes, marker) and not self._drifted(w),
            "official": {"t": last["title"], "url": last["url"], "name": last["name"]} if last else None,
            "timeline": [{"d": t["date"], "s": t["name"], "title": t["title"], "u": t["url"],
                          "ty": "oficjalne" if t["kind"] == "board" else kinds.get(t["url"]) or
                          (self.state.rel.get(w["id"], {}).get(t["url"], {}).get("ty") or "ogolne"),
                          **({"official": True} if t["kind"] == "board" else {})} for t in reversed(texts)],
            "updated": w.get("filled"),
            "flags": [f"trasa przybliżona (droga od miejscowości do miejscowości): {m[1:]}" if m.startswith("~")
                      else f"nie znaleziono na mapie: {m}" for m in missing]
            + (["opis dotyczy innej pracy: strona niepokazana"] if self._drifted(w) else []),
        })
        # the owner's corrections over the AI's answer
        for k, v in ((self.fixes.get(w["id"]) or {}).get("ustaw") or {}).items():
            rec[k] = v
        if not rec.get("from"):  # a start the fill put only among the milestones ("start", from the post): the start
            start = min((m["d"] for m in rec.get("milestones") or [] if m.get("t") == "start"
                         and re.fullmatch(r"\d{4}-\d\d-\d\d", str(m.get("d") or ""))), default=None)
            if start:
                rec["from"] = start
        if rec.get("status") != "zakonczone" and rec.get("to"):
            days = (date.fromisoformat(rec["to"]) - self.today).days if re.fullmatch(r"\d{4}-\d\d-\d\d", rec["to"]) else 99
            if days <= 30 and rec.get("status") == "trwa":
                rec["status"] = "konczy"
            elif 30 < days != 99 and rec.get("status") == "konczy":  # Rady Europy: "ending", its end half a year away
                rec["status"] = "trwa"
        rec["milestones"] = _milestones(rec, dated)
        if rec.get("status") != "zakonczone" and not any(str(m.get("t")).startswith("koniec") for m in rec["milestones"]):
            end = rec["to"] if re.fullmatch(r"\d{4}-\d\d-\d\d", str(rec.get("to") or "")) else _rough_end(rec.get("to_text"))
            if end and (end if len(end) == 10 else _month_end((end + "-12")[:7])) >= self.today.isoformat():
                rec["milestones"].append({"t": "koniec_plan", "n": "Planowany koniec prac", "d": end, "src": []})
        return rec

    def report(self) -> list[dict]:
        """For the owner's check: each work, its texts, the articles judged and why, what changed, what is doubtful."""
        rows = []
        for w in sorted(self.state.works.values(), key=lambda w: w["id"], reverse=True):
            rel = self.state.rel.get(w["id"], {})
            rows.append({
                "id": w["id"], "name": self._title(w), "town": w.get("town"),
                "status": (w.get("fill") or {}).get("status"), "hidden": w.get("hidden"), "merged_into": w.get("merged_into"), "auto_merged": w.get("auto_merged"),
                "keywords": w.get("keywords"), "filled": w.get("filled"), "media": w.get("media"),
                "posts": [{"u": u, "title": self.state.texts.get(u, {}).get("title"), "d": self.state.texts.get(u, {}).get("date"),
                           "why": self.state.link.get(u, {}).get("why")} for u in w["posts"]],
                "articles": [{"u": u, "title": self.state.texts.get(u, {}).get("title"), "d": self.state.texts.get(u, {}).get("date"),
                              "src": self.state.texts.get(u, {}).get("name"), **r} for u, r in sorted(
                                  rel.items(), key=lambda x: self.state.texts.get(x[0], {}).get("date", ""), reverse=True)],
                "history": w.get("history", [])[:5],
            })
        skipped = [{"u": u, "title": self.state.texts.get(u, {}).get("title"), "d": self.state.texts.get(u, {}).get("date"),
                    "why": r.get("why")} for u, r in self.state.link.items() if not r.get("road")]
        orphans = []
        for u, (by, t) in self._rejected_by_all().items():
            d = self.state.disc.get(u)
            if d:
                said = (f"nowa praca `{d['work']}`" if d.get("new") else f"przypisany do `{d['work']}`" if d.get("work")
                        else "ani znana, ani nowa") + (" (zapytany ponownie)" if d.get("again") else "")
            else:
                said = self._why_not_discovered(t) or "czeka na odkrywanie"
            orphans.append({"u": u, "title": t.get("title"), "d": t.get("date"), "src": t.get("name"), "by": by,
                            "said": said, "why": (d or {}).get("why")})
        return [{"works": rows, "not_road": sorted(skipped, key=lambda r: r.get("d") or "", reverse=True),
                 "orphans": sorted(orphans, key=lambda r: r.get("d") or "", reverse=True)}]

    def _rejected_by_all(self) -> dict[str, tuple[list[str], dict]]:
        """News articles some work's search found and every work that judged them said were not its own."""
        judged: dict[str, list[tuple[str, bool]]] = {}
        for wid, rel in self.state.rel.items():
            for u, r in rel.items():
                if "about" in r:
                    judged.setdefault(u, []).append((wid, bool(r["about"])))
        return {u: ([wid for wid, _ in v], self.state.texts[u]) for u, v in judged.items()
                if not any(ok for _, ok in v) and u in self.state.texts and self.state.texts[u]["kind"] == "news"}

    def _why_not_discovered(self, t: dict) -> str | None:
        """Why discovery's sieve (before any AI) lets an article by: no road work in its title, or another town."""
        from ..geo import town_named
        if not DISCOVER_TITLE.search(t["title"]):
            return "tytuł bez słowa o robotach (sito przed AI)"
        if not self._near_town(t["title"] + "\n" + t["body"]):
            return f"miejscowość: {town_named(t['title'] + chr(10) + t['body']) or 'żadna'} (sito przed AI)"
        return None

    # ── all of it ────────────────────────────────────────────────────────────────────────────
    def run(self) -> dict:
        fetch.update_archives(self.cfg.get("news", []))
        self.read_boards()
        self.link_posts()
        # Pages written by an older prompt first, those of running works before the finished: hundreds of articles to judge
        # took the day's allowance and one page of 28 was written again (29.12.2026).
        old = [w for w in self._live() if w.get("fill") and w.get("fill_v") != prompts.FILL_VERSION]
        step = Progress(log, "informacje: strony pisane od nowa", len(old))
        for w in sorted(old, key=lambda w: w["fill"].get("status") == "zakonczone"):
            self.fill([w])
            step(self._ai_ok())
        step.end()
        if self.cfg.get("discover", {}).get("enabled", True):
            for w in self._live():  # what discovery tells the works of one street apart by
                if self._searchable(w):
                    self._stretch(w)
            self.discover()
        self._apply_structure_fixes()
        self._drop_out_of_area()
        self._merge_media_twins()
        # One work at a time, newest first, through to its fill: what the day's allowance reaches is finished, the
        # rest waits whole for the next build (no work half-read: all its news judged, none filled). Works that share a
        # street with another go before the rest: theirs are the articles that can sit on the wrong page.
        named = Counter(s for w in self._live() for s in self._streets(w))
        order = sorted(self._live(), key=lambda w: (any(named[s] > 1 for s in self._streets(w)), max((self.state.texts[u]["date"] for u in [*w["posts"], *self.state.rel.get(w["id"], {})]
                                                        if u in self.state.texts), default="")), reverse=True)
        self.counted = {w["id"]: len(self._unjudged(w)) for w in order}
        self.judging = Progress(log, "informacje: artykuły do oceny", sum(self.counted.values()))
        self.stats["not_named"] = sum(len(self._unread(w)) for w in order) - self.judging.total
        step = Progress(log, "informacje: prace drogowe", len(order))
        for w in order:
            self.search_news([w])
            self.judge_news([w])
            self.fill([w])
            step(self._ai_ok())
        step.end()
        if self.cfg.get("discover", {}).get("enabled", True):
            # what the works' searches found and none of them took: maybe another work on the same street
            before = set(self.state.works)
            self.discover()
            for w in [w for w in self._live() if w["id"] not in before]:
                self.search_news([w])
            for w in self._live():  # the new ones, and the known ones discovery has just found a candidate for
                self.judge_news([w])
                self.fill([w])
        for w in self._merge_media_twins():
            self.fill([w])
        self.judging.end()
        self.state.save()
        every = [r for w in self._live() if (r := self.record(w))]
        # the owner's rule (23.12.2026): a work the map cannot draw (no line, no point of any change; a marker alone does
        # not count) is not shown at all; the report says so, and it comes back once something can be drawn
        records = [r for r in every if r["drawn"]]
        unshown = [r for r in every if not r["drawn"]]
        cut = (self.today - timedelta(days=DONE_KEEP_DAYS)).isoformat()
        for r in records:
            if last := _quiet(r, self.today):
                r["quiet"] = last
        active = [r for r in records if r.get("status") != "zakonczone" and not r.get("quiet")]
        done = [r for r in records if r.get("status") == "zakonczone"
                and (r.get("to") or (r["timeline"][0]["d"] if r["timeline"] else "")) >= cut]
        active.sort(key=lambda r: (r.get("status") == "planowane", r.get("from") or "9999"), reverse=False)
        self.stats.update({"works": len(records), "active": len(active), "quiet": sum(1 for r in records if r.get("quiet")), "not_drawn": len(unshown), "streets_asked": self.streets.asked})
        self.stats["sites_slowed"] = len(self.busy)
        # Numbers only: the build's log is public (which texts were read and why is in the owner's private report).
        log.info("informacje: %s", self.stats)
        return {"updated": self.now.isoformat(timespec="minutes"), "items": active, "done": done, "all": records, "unshown": unshown,
                "report": self.report()[0], "stats": self.stats,
                # pokaz: false: everything is read and filled, nothing is published (the owner's first check)
                "show": bool(self.cfg.get("pokaz", True))}


def build(settings, ai, geo, now: datetime) -> dict | None:
    """The road works; None when sources.yaml has no informacje: boards. The section's other pages are parts of their own (miasto.py)."""
    cfg = load_config(settings.sources_file)
    if not cfg.get("boards"):
        return None
    ai.section = "drogi"
    return Informacje(settings, ai, geo, now, cfg).run()
