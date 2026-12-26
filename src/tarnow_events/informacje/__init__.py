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
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml
from unidecode import unidecode

from . import fetch, miasto, prompts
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


_MONTHS = {"stycz": 1, "luty": 2, "lute": 2, "lut ": 2, "marz": 3, "marc": 3, "kwie": 4, "maj": 5, "czerw": 6, "lip": 7,
           "sierp": 8, "wrze": 9, "pazdz": 10, "listop": 11, "grud": 12}


def _planned_end(rec: dict) -> str | None:
    """When the work is to end, as far as anything says: its "to", its latest planned-end milestone, else the end of the
    month or year its words name ("listopad 2026" → 2026-11-30, "2027" → 2027-12-31)."""
    iso = re.compile(r"\d{4}-\d\d-\d\d")
    if iso.fullmatch(str(rec.get("to") or "")):
        return rec["to"]
    plan = max((m["d"] for m in rec.get("milestones") or [] if m.get("t") == "koniec_plan" and iso.fullmatch(str(m.get("d") or ""))),
               default=None)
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
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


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
    def _works_list(self) -> str:
        rows = []
        for w in self.state.works.values():
            if w.get("merged_into") or w.get("hidden"):
                continue
            rows.append(f"{w['id']}: {w['name']} · {w.get('place', '')} ({w.get('town', '')})")
        return "\n".join(rows) or "(brak)"

    def link_posts(self) -> None:
        todo = sorted((t for t in self.state.texts.values() if t["kind"] == "board"
                       and self.state.link.get(t["url"], {}).get("v") != prompts.LINK_VERSION),
                      key=lambda t: (t["date"], t["url"]))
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
                if wid not in self.state.works:
                    wid = self._new_work(t, ans)
                if wid:
                    entry["work"] = wid
                    w = self.state.works[wid]
                    if t["url"] not in w["posts"]:
                        w["posts"].append(t["url"])
                else:
                    entry["road"] = False
            self.state.link[t["url"]] = entry
            self.state.save()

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
            if site.get("type", "wordpress") != "wordpress" or site["id"] in self.busy:
                continue  # sites through the proxy are searched per work only (their pages cost a round each)
            last = self.state.disc_checked.get(site["id"])
            if last and last >= self.today.isoformat():
                continue
            since = self.since if not last else max(self.since, datetime.fromisoformat(last) - timedelta(days=NEWS_OVERLAP_DAYS))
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
            elif d.get("work") and not d.get("again") and self.state.rel.get(d["work"], {}).get(u, {}).get("about") is False:
                again[u] = d["work"]
                found.append(t)
        todo = [t for u, t in self.state.texts.items() if u in self.state.disc and self.state.disc[u].get("v") != prompts.DISCOVER_VERSION]
        todo += [t for t in found if t["url"] not in self.state.disc or t["url"] in again]
        todo.sort(key=lambda t: (t["date"], t["url"]))
        self.stats["discover_found"] = self.stats.get("discover_found", 0) + len(todo)  # both passes of a build
        made: dict[str, str] = {}  # a new work's name in this batch → its id
        for i in range(0, len(todo), DISCOVER_BATCH):
            batch = todo[i:i + DISCOVER_BATCH]
            if not self._ai_ok():
                self.stats["ai_waiting"] += len(batch)
                break
            arts = "\n\n".join(f"[A{n}] {t['date']} · {t['name']}: {t['title']}"
                                 + (f" (NIE dotyczy: {again[t['url']]})" if t["url"] in again else "")
                                 + f"\n{t['body'][:RELEVANT_CHARS]}" for n, t in enumerate(batch, 1))
            ans = self.ai.ask_info(prompts.DISCOVER_PROMPT.format(works=self._works_list(), articles=arts), prompts.DISCOVER_SCHEMA)
            if ans is None:
                self.stats["ai_waiting"] += len(batch)
                break
            for item in ans.get("items", []):
                m = re.fullmatch(r"A?(\d+)", str(item.get("id", "")).strip())
                if not m or not 1 <= int(m.group(1)) <= len(batch):
                    continue
                t = batch[int(m.group(1)) - 1]
                entry = {"v": prompts.DISCOVER_VERSION, "why": item.get("why", "")}
                wid = item.get("work") if item.get("work") in self.state.works else None
                if wid and wid == again.get(t["url"]):  # the work itself has said no
                    wid = None
                new = item.get("new") if not wid else None
                if new and new.get("name"):
                    wid = made.get(new["name"].strip().lower()) or self._media_work(t, new)
                    if wid:
                        made[new["name"].strip().lower()] = wid
                        entry["new"] = True
                if wid:
                    entry["work"] = wid
                    self.state.rel.setdefault(wid, {})[t["url"]] = {"v": prompts.RELEVANT_VERSION, "about": True,
                                                                     "ty": item.get("ty") or "ogolne", "why": item.get("why", "")}
                if t["url"] in again:
                    entry["again"] = True
                self.state.disc[t["url"]] = entry
            self.state.save()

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
                                 "created": self.today.isoformat(), "posts": [], "news_checked": {}, "media": True}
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
        for wid in [wid for wid, w in self.state.works.items() if w.get("media") and w.get("town") not in towns]:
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
                since = self.since if not last else max(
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

    def _others(self, w: dict) -> str:
        rows = []
        for o in self._live():
            if o["id"] == w["id"]:
                continue
            rows.append(f"- {o['name']} · {o.get('place', '')} ({o.get('town', '')})")
        return "\n".join(rows) or "(brak)"

    def judge_news(self, works: list[dict] | None = None) -> None:
        for w in works if works is not None else self._live():
            rel = self.state.rel.get(w["id"], {})
            todo = [u for u, r in rel.items() if r.get("v") != prompts.RELEVANT_VERSION and u in self.state.texts]
            todo.sort(key=lambda u: self.state.texts[u]["date"])
            f = w.get("fill") or {}
            summary = "\n".join(f"{self.state.texts[u]['date']} · {self.state.texts[u]['name']}: {self.state.texts[u]['title']}\n"
                                 f"{self.state.texts[u]['body'][:900]}" for u in w["posts"][:4] if u in self.state.texts)
            for i in range(0, len(todo), RELEVANT_BATCH):
                batch = todo[i:i + RELEVANT_BATCH]
                if not self._ai_ok():
                    self.stats["ai_waiting"] += len(batch)
                    break
                arts = "\n\n".join(f"[A{n}] {self.state.texts[u]['date']} · {self.state.texts[u]['name']}: "
                                   f"{self.state.texts[u]['title']}\n{self.state.texts[u]['body'][:RELEVANT_CHARS]}"
                                   for n, u in enumerate(batch, 1))
                ans = self.ai.ask_info(prompts.RELEVANT_PROMPT.format(
                    # what the authority's post (or, for a work from the news, the article that started it) says it is:
                    # never the fill's title, which an article judged wrongly once could have turned into another work's
                    name=w["name"], place=w.get("place", ""), town=w.get("town", ""),
                    aka=", ".join(w.get("keywords") or []) or "brak", summary=summary or "brak",
                    others=self._others(w), articles=arts), prompts.RELEVANT_SCHEMA)
                if ans is None:
                    self.stats["ai_waiting"] += len(batch)
                    break
                for item in ans.get("items", []):
                    m = re.fullmatch(r"A?(\d+)", str(item.get("id", "")).strip())
                    if m and 1 <= int(m.group(1)) <= len(batch):
                        rel[batch[int(m.group(1)) - 1]] = {"v": prompts.RELEVANT_VERSION, "about": bool(item.get("about")),
                                                           "ty": item.get("ty", "ogolne"), "why": item.get("why", "")}
                        self.stats["judged"] += 1
                self.state.save()

    # ── 4. everything a work's page shows ────────────────────────────────────────────────────
    def texts_of(self, w: dict) -> list[dict]:
        drop = set((self.fixes.get(w["id"]) or {}).get("usun_teksty") or [])
        urls = [u for u in w["posts"] if u in self.state.texts]
        urls += [u for u, r in self.state.rel.get(w["id"], {}).items() if r.get("about") and u in self.state.texts]
        for other in self.state.works.values():  # a work merged into this one brings its articles
            if other.get("merged_into") == w["id"]:
                urls += [u for u, r in self.state.rel.get(other["id"], {}).items() if r.get("about") and u in self.state.texts]
        out = [self.state.texts[u] for u in dict.fromkeys(urls) if u not in drop]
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
                parts.append(f"[T{n}] {t['date']} · {t['name']} ({who}): {t['title']}\n{body}")
            prev = w.get("fill") if w.get("fill_v") == prompts.FILL_VERSION else None  # a new prompt starts afresh
            prev_json = json.dumps({k: v for k, v in prev.items() if k not in ("diff", "kinds")}, ensure_ascii=False) if prev else "null"
            ans = self.ai.ask_info(prompts.FILL_PROMPT.format(today=self.today.isoformat(), previous=prev_json,
                                                              texts="\n\n".join(parts)), prompts.FILL_SCHEMA)
            if ans is None:
                self.stats["ai_waiting"] += 1
                continue
            ans = _no_dashes(self._resolve_refs(ans, ids))
            w["fill"], w["fill_key"], w["filled"], w["fill_v"] = ans, key, self.today.isoformat(), prompts.FILL_VERSION
            if ans.get("diff") or not w.get("history"):
                w.setdefault("history", []).insert(0, {"d": self.today.isoformat(), "diff": ans.get("diff", []),
                                                       "texts": len(texts)})
            del w["history"][20:]
            self.stats["filled"] += 1
            self.state.save()

    @staticmethod
    def _resolve_refs(obj, ids: dict):
        """The AI's text ids (T3) as the texts' addresses; ids it made up are dropped."""
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k in ("src", "id") and k == "src" and isinstance(v, list):
                    out[k] = [ids[x] for x in v if x in ids]
                elif k == "id" and isinstance(v, str) and v in ids:
                    out[k] = ids[v]
                else:
                    out[k] = Informacje._resolve_refs(v, ids)
            return out
        if isinstance(obj, list):
            return [Informacje._resolve_refs(x, ids) for x in obj]
        return obj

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
        # a stretch's end that is no street (a village on a numbered road): the geocoder's point, near the work's town
        res = Resolver(self.streets, town, pt[0], pt[1], [n for n in names if n], radius=6000,
                       place=lambda name: self._place_point(name, "", town, pt, km=8),
                       hub=re.split(r"\s*/\s*|\s*,\s*", f.get("place") or w.get("place") or ""))
        missing, approx, changes = [], [], []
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
                    if line:
                        lines.append(line)
                    else:
                        missing.append(f"{street} od {g['from']} do {g['to']}")
                elif g.get("at") or g.get("from") or g.get("to"):
                    place = self._one(g.get("at") or g.get("from") or g.get("to"))
                    p = res.point(street, place) or self._place_point(place, street, town, pt)
                    if p:
                        c.setdefault("points", []).append(p)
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
            p = res.point(mk["street"], at) or self._place_point(at or mk["street"], mk["street"] if at else "", town, pt)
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
                    p = res.point(parts[0], parts[1] if len(parts) > 1 else None) or (res.point(parts[0], None) if len(parts) > 1 else None)
                except Exception:  # noqa: BLE001 - a map server's hiccup: the town, as before
                    p = None
            if p:
                marker = {"at": p, "t": mk.get("t", ""), "from_place": True}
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
        dated = {t["url"]: t["date"] for t in texts}
        for c in changes:  # when the change came: its newest text ("the lights work" since December, not since the start)
            since = max((dated[u] for u in c.get("src") or [] if u in dated), default=None)
            if since:
                c["since"] = since
        boards = [t for t in texts if t["kind"] == "board"]
        last = boards[-1] if boards else None
        rec = {k: v for k, v in f.items() if k not in ("diff", "kinds", "changes", "marker")}
        rec.update({
            "id": w["id"], "slug": w["id"], "title": self._title(w), "town": w.get("town", "Tarnów"),
            **({"media": True} if w.get("media") else {}),
            "changes": changes, "marker": marker, "drawn": _drawn(changes, marker),
            "official": {"t": last["title"], "url": last["url"], "name": last["name"]} if last else None,
            "timeline": [{"d": t["date"], "s": t["name"], "title": t["title"], "u": t["url"],
                          "ty": "oficjalne" if t["kind"] == "board" else kinds.get(t["url"]) or
                          (self.state.rel.get(w["id"], {}).get(t["url"], {}).get("ty") or "ogolne"),
                          **({"official": True} if t["kind"] == "board" else {})} for t in reversed(texts)],
            "updated": w.get("filled"),
            "flags": [f"trasa przybliżona (droga od miejscowości do miejscowości): {m[1:]}" if m.startswith("~")
                      else f"nie znaleziono na mapie: {m}" for m in missing],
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
        self.read_boards()
        self.link_posts()
        if self.cfg.get("discover", {}).get("enabled", True):
            self.discover()
        self._apply_structure_fixes()
        self._drop_out_of_area()
        self._merge_media_twins()
        # One work at a time, newest first, through to its fill: what the day's allowance reaches is finished, the
        # rest waits whole for the next build (no work half-read: all its news judged, none filled).
        order = sorted(self._live(), key=lambda w: max((self.state.texts[u]["date"] for u in [*w["posts"], *self.state.rel.get(w["id"], {})]
                                                        if u in self.state.texts), default=""), reverse=True)
        for w in order:
            self.search_news([w])
            self.judge_news([w])
            self.fill([w])
        if self.cfg.get("discover", {}).get("enabled", True):
            # what the works' searches found and none of them took: maybe another work on the same street
            before = set(self.state.works)
            self.discover()
            for w in [w for w in self._live() if w["id"] not in before]:
                self.search_news([w])
                self.judge_news([w])
                self.fill([w])
        for w in self._merge_media_twins():
            self.fill([w])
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
    """Everything for the section; None when sources.yaml has no informacje: boards."""
    cfg = load_config(settings.sources_file)
    if not cfg.get("boards"):
        return None
    city = miasto.build(settings, ai, now, cfg)  # first: a few short questions, never left without the day's allowance
    return {**Informacje(settings, ai, geo, now, cfg).run(), "miasto": city}
