"""Informacje beside the road works: the siren tests ("Dlaczego wyją syreny?") and Tarnów's citizens' budget, two parts of
the city's pages read apart from the road works and from each other (stages.CITY; owner, 31.12.2026).

The citizens' budget is one record per edition, by the year its projects are carried out ("na 2027 rok"), each with a
page of its own for good: /informacje/budzet-obywatelski/2027/. A text or an official page is always filed under the
year IT names, never under "the current one", so a new edition cannot write over the last one's results (the city's own
site can: bo.tarnow.pl shows one edition at a time). /informacje/budzet-obywatelski/ opens the newest.

Where it comes from, each over the one before: what the AI read in the news and the city's notices (dates, rules); the
city's budget site read without the AI (the timetable, the table of votes), kept once read; miasto.json (editions and
tests checked by hand); the owner's corrections (sources.yaml, informacje: miasto).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import httpx

from .. import http
from ..progress import Progress
from . import fetch, realizacja, schronienie

log = logging.getLogger(__name__)

SEED = Path(__file__).with_name("miasto.json")
VERSION = 1  # bump when PROMPT changes: every text is asked again
HISTORY_DAYS = 3 * 366  # the budget's articles; an edition's page itself is never taken away
FIRST_DAY = datetime(2026, 1, 1)  # nothing older is searched for (owner, 26.12.2026); miasto.json has the 2026 edition's own
AI_PER_BUILD = 12  # texts asked about in one build, newest first
SHOW_RESULTS_DAYS = 30  # the results' card stays this long, then only the small link
SOON_DAYS = 14  # a stage announced this close ahead already has its card
SIREN_KEEP_DAYS = 400
WORDS = {"syreny": ["syreny"], "budzet": ["budżet obywatelski"]}  # what each part searches the news for
SIREN = re.compile(r"(?i)syren")
SIREN_TITLE = re.compile(r"(?i)syren|alarm|ćwicz|trening|ostrzega")
BUDGET = re.compile(r"(?i)budż\w+ obywatelsk")
WHERE = {"tarnow": "Tarnów", "powiat": "Powiat tarnowski", "malopolska": "Małopolska", "polska": "Cała Polska"}
DATES = ("submit_from", "submit_to", "list_date", "vote_from", "vote_to", "results_date")
NUMBERS = ("pool", "small_pool", "small_min", "small_max", "large_min", "large_max", "min_age", "signatures", "votes_small",
           "votes_large", "voters", "chosen", "chosen_small", "chosen_large")

_DATE = {"type": "string", "nullable": True, "description": "RRRR-MM-DD"}
_INT = {"type": "integer", "nullable": True}
SCHEMA = {
    "type": "object",
    "properties": {
        "topic": {"type": "string", "enum": ["syreny", "budzet", "inne"]},
        "why": {"type": "string"},
        "tests": {"type": "array", "items": {"type": "object", "properties": {
            "d": {"type": "string"}, "from": {"type": "string", "nullable": True}, "to": {"type": "string", "nullable": True},
            "where": {"type": "string", "enum": [*WHERE, "inne"]}, "what": {"type": "string"}}, "required": ["d", "where", "what"]}},
        "edition": _INT, **{k: _DATE for k in DATES}, **{k: _INT for k in NUMBERS},
        "submit_where": {"type": "string", "nullable": True},
    },
    "required": ["topic", "why"],
}
PROMPT = """Prowadzimy w kalendarzu wydarzeń Tarnowa dział „Informacje”. Przeczytaj tekst i odpowiedz, czy dotyczy jednego z dwóch tematów.

topic = "syreny": zapowiedź testu, ćwiczeń albo serwisu syren alarmowych, które słychać w Tarnowie: w samym mieście (where = tarnow),
  w całym powiecie tarnowskim (powiat), całej Małopolsce (malopolska) albo całej Polsce (polska). Testy w innych miastach i powiatach
  (np. Nowy Sącz, Limanowa, Bochnia, Dębica) to where = inne. Syreny ku pamięci (1 sierpnia), wypadki i akcje straży to topic = "inne".
  tests: każdy dzień testu osobno: d (RRRR-MM-DD), from i to (GG:MM, null gdy tekst nie podaje), what: jedno lub dwa krótkie zdania, co się
  będzie działo. Tylko dni podane w tekście; dzień tygodnia („w piątek”) licz od daty tekstu. Bez dnia: pusta lista.
topic = "budzet": Budżet Obywatelski MIASTA TARNOWA. Budżet Obywatelski Małopolski (województwa) albo innej gminy to "inne". Tekst, który tylko
  wspomina o budżecie obywatelskim (inny główny temat), to "inne".
  edition: rok, w którym projekty będą realizowane („budżet obywatelski na 2027 rok” = 2027, zwykle rok po głosowaniu). Nie zgaduj: null, gdy
  z tekstu to nie wynika.
  Pola wypełniaj TYLKO tym, co tekst mówi wprost o tej edycji, resztę zostaw null: submit_from / submit_to (zgłaszanie projektów), list_date
  (ogłoszenie listy dopuszczonych), vote_from / vote_to (głosowanie), results_date (ogłoszenie wyników); kwoty w pełnych złotych: pool (cała
  pula), small_pool (pula małych projektów), small_min, small_max, large_min, large_max (wartość jednego projektu); min_age (od ilu lat można
  głosować), signatures (ile podpisów poparcia), votes_small i votes_large (ile głosów na małe i duże projekty), submit_where (gdzie złożyć
  projekt), voters (ile osób zagłosowało), chosen, chosen_small, chosen_large (ile projektów wybrano).
why: krótko dlaczego. W what i submit_where pisz prosto, bez myślników jako przerywników.

Źródło: {source}, data tekstu: {date}
Tytuł: {title}

{body}"""

NAMES_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "kod": {"type": "string"}, "n": {"type": "string"}}, "required": ["kod", "n"]}}}, "required": ["items"]}
NAMES_PROMPT = """To projekty wybrane przez mieszkańców w budżecie obywatelskim Tarnowa, z urzędowymi, długimi nazwami. Każdemu daj krótką,
zrozumiałą nazwę po polsku, do 45 znaków, która mówi co i gdzie powstanie („Boisko na Osiedlu Legionów”, „Parasolki nad Piekarską”). Nic nie
dodawaj od siebie, bez myślników i cudzysłowów, tylko pierwsze słowo i nazwy własne wielką literą. Zwróć kod i nazwę każdego.

{projects}"""


def _iso(value) -> str | None:
    s = str(value or "")[:10]
    try:
        return date.fromisoformat(s).isoformat() if re.fullmatch(r"\d{4}-\d\d-\d\d", s) else None
    except ValueError:
        return None


def _hour(value) -> str | None:
    m = re.fullmatch(r"(\d{1,2})[:.](\d\d)", str(value or "").strip())
    return f"{int(m[1])}:{m[2]}" if m and int(m[1]) < 24 and int(m[2]) < 60 else None


def load_seed() -> dict:
    return json.loads(SEED.read_text(encoding="utf-8"))


# ── the city's own pages ─────────────────────────────────────────────────────────────────────────
_MONTH = {m: i for i, m in enumerate(("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września",
                                      "października", "listopada", "grudnia"), 1)}


def city_texts(url: str, since: datetime, known: set[str], about: re.Pattern) -> list[fetch.Text]:
    """The city's news (a list without a feed): the notices whose title names one of the two topics, each read whole."""
    from selectolax.lexbor import LexborHTMLParser
    out = []
    try:
        tree = LexborHTMLParser(http.get(url, retries=1).text)
    except httpx.HTTPError as e:
        log.debug("informacje: miasto: %s", str(e)[:120])
        return []
    seen = set()
    for a in tree.css("a[href]"):
        title = (a.attributes.get("title") or a.text(strip=True) or "").strip()
        href = urljoin(url, a.attributes["href"] or "").split("#")[0]
        if href in seen or href in known or not href.startswith(url.rstrip("/") + "/") or not about.search(title):
            continue
        seen.add(href)
        try:
            page = LexborHTMLParser(http.get(href, retries=1).text)
        except httpx.HTTPError:
            continue
        box = page.css_first("article.content-view") or page.css_first("article") or page.body
        text = fetch.plain(box.html if box else "", href)
        m = re.search(r"\b(\d\d)\.(\d\d)\.(\d{4}), \d\d:\d\d", text) or re.search(r"\b(\d\d)\.(\d\d)\.(\d{4}), \d\d:\d\d", page.body.text() if page.body else "")
        if not m:
            continue
        day = f"{m[3]}-{m[2]}-{m[1]}"
        if day >= since.date().isoformat():
            out.append(fetch.Text(href, day, title, text, "miasto", "Miasto Tarnów", "board"))
    return out


def parse_results(page: str) -> tuple[int | None, dict]:
    """The budget site's table of votes: the edition it names itself and every project in it, in its order."""
    from selectolax.lexbor import LexborHTMLParser
    head = re.search(r"(?is)WYNIKI\s+GŁOSOWANIA.*?na\s+(20\d\d)\s+rok", page)
    if not head or len(re.sub(r"<[^>]+>", "", head[0])) > 400:
        return None, {}
    part = page[head.start():]
    end = re.search(r"(?i)Lista projektów dopuszczonych", part)
    part = part[:end.start()] if end else part
    projects, group = [], None
    for m in re.finditer(r"(?is)Projekty(?:\s|&nbsp;|<[^>]+>)*(duże|małe)|<tr\b.*?</tr>", part):
        if g := re.search(r"(?is)Projekty(?:\s|&nbsp;|<[^>]+>)*(duże|małe)", m[0]):
            group = {"duże": "duze", "małe": "male"}[g[1].lower()]
        if not m[0].lower().startswith("<tr"):
            continue
        cells = [re.sub(r"\s+", " ", c.text()).strip() for c in LexborHTMLParser(f"<table>{m[0]}</table>").css("td, th")]
        if len(cells) < 5 or not cells[0].rstrip(".").isdigit() or not re.fullmatch(r"\d[\d ]*", cells[1]):
            continue
        money = re.sub(r"[^\d,]", "", cells[2]).replace(",", ".")
        if not re.fullmatch(r"\d+(\.\d+)?", money):
            continue
        projects.append({**({"g": group} if group else {}), "v": int(cells[1].replace(" ", "")), "k": round(float(money)),
                         "kod": cells[3], "n": cells[4].rstrip(". ")})
    if not projects:
        return None, {}
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&nbsp;", " ", part))
    voters = re.search(r"Głosowało łącznie:\s*(\d[\d ]*)", text)
    return int(head[1]), {"projects": projects, **({"voters": int(voters[1].replace(" ", ""))} if voters else {})}


def parse_timetable(page: str) -> tuple[int | None, dict]:
    """The budget site's timetable ("Głosowanie … na 2027 r. | od 14 do 27 października"): dates without a year, all in
    the year before the edition's."""
    from selectolax.lexbor import LexborHTMLParser
    text = LexborHTMLParser(page).body.text() if page else ""
    ed = re.search(r"na\s+(20\d\d)\s+r", text)
    if not ed:
        return None, {}
    year, out = int(ed[1]) - 1, {}

    def days(cell: str) -> list[str]:
        found, month = [], None
        for num, name in reversed(re.findall(r"(\d{1,2})(?:\s+([a-zśźń]+))?", cell.lower())):
            month = _MONTH.get(name, month)
            if month and (d := _iso(f"{year}-{month:02d}-{int(num):02d}")):
                found.insert(0, d)
        return found
    for tr in LexborHTMLParser(page).css("tr"):
        cells = [re.sub(r"\s+", " ", c.text()).strip() for c in tr.css("td, th")]
        if len(cells) < 3 or not (d := days(cells[-1])):
            continue
        what = cells[-2].lower()
        if what.startswith("zgłaszanie projektów"):
            out["submit_to"] = d[-1]
            if len(d) > 1:
                out["submit_from"] = d[0]
        elif what.startswith("ogłoszenie listy projektów dopuszczonych"):
            out["list_date"] = d[-1]
        elif what.startswith("głosowanie"):
            out["vote_from"], out["vote_to"] = d[0], d[-1]
        elif what.startswith("ogłoszenie wyników"):
            out["results_date"] = d[-1]
    return int(ed[1]), out


def budget_site(url: str) -> dict[str, dict]:
    """What bo.tarnow.pl says today, by the edition each of its pages names."""
    found: dict[str, dict] = {}

    def add(edition, fields):
        if edition and fields:
            found.setdefault(str(edition), {}).update(fields)
    try:
        home = http.get(url, retries=1).text
    except httpx.HTTPError as e:
        log.debug("informacje: miasto: %s", str(e)[:120])
        return {}
    add(*parse_results(home))
    m = re.search(r'(?is)<a[^>]+href="([^"]+)"[^>]*>(?:\s|<[^>]+>)*harmonogram', home) or re.search(r'(?i)href="([^"]*harmonogram[^"]*\.html)"', home)
    if m:
        try:
            add(*parse_timetable(http.get(urljoin(url, m[1]), retries=1).text))
        except httpx.HTTPError:
            pass
    return found


# ── one edition ──────────────────────────────────────────────────────────────────────────────────
def sane(year: int, f: dict) -> dict:
    """An answer's fields that can be true of the edition: its dates in the year before it, in their order."""
    out = {k: v for k in NUMBERS if isinstance(v := f.get(k), int) and not isinstance(v, bool) and v > 0}
    if isinstance(f.get("submit_where"), str) and f["submit_where"].strip():
        out["submit_where"] = re.sub(r"\s+[–—-]\s+", ", ", f["submit_where"].strip())[:90]
    dates = {k: d for k in DATES if (d := _iso(f.get(k))) and d[:4] == str(year - 1)}
    for a, b in (("submit_from", "submit_to"), ("vote_from", "vote_to")):
        if a in dates and b in dates and dates[a] > dates[b]:
            del dates[a], dates[b]
    return {**out, **dates}


def mark_winners(e: dict) -> None:
    """Which projects are carried out: down the table while the money lasts (the city's rule). Where one no longer fits
    and more were chosen than fit, the next ones up to the first that would still fit wait for the city's own list."""
    projects = e.get("projects") or []
    for p in projects:
        p.pop("s", None)
    groups = [g for g in ("duze", "male") if any(p.get("g") == g for p in projects)]
    pool, small_spent = e.get("pool"), 0

    def walk(rows, money, chosen):
        spent = sure = 0
        for p in rows:
            if (money is not None and spent + p["k"] > money) or (money is None and sure >= (chosen or 0)) or (chosen and sure >= chosen):
                break
            p["s"], spent, sure = "tak", spent + p["k"], sure + 1
        if chosen and sure < chosen:
            for p in rows[sure:]:
                p["s"] = "czeka"
                if money is None or spent + p["k"] <= money:
                    break
        return spent
    if groups:
        small = [p for p in projects if p.get("g") == "male"]
        small_spent = walk(small, e.get("small_pool"), e.get("chosen_small"))
        walk([p for p in projects if p.get("g") == "duze"], pool - small_spent if pool else None, e.get("chosen_large"))
    else:
        walk(projects, pool, None if e.get("chosen_min") else e.get("chosen"))


def phase(e: dict, today: str) -> str:
    """The same stages informacje.js shows (boPhase there)."""
    if e.get("projects") or (e.get("results_date") and today >= e["results_date"]):
        return "wyniki"
    if e.get("vote_from") and e.get("vote_to") and e["vote_from"] <= today <= e["vote_to"]:
        return "glos"
    if e.get("vote_to") and today > e["vote_to"]:
        return "liczenie"
    if e.get("submit_to") and today > e["submit_to"]:
        return "ocena"
    if e.get("submit_to") and (not e.get("submit_from") or e["submit_from"] <= today):
        return "zgl"
    return "przed"


def tiles(data: dict | None, today: str) -> int:
    """How many tiles the sirens and the budget have today (the chip's number before informacje.js counts): one each,
    always there; the budget one per edition when two are live at once (the last one's results, the next one's start)."""
    if not data:
        return 0

    def ago(n):
        return (date.fromisoformat(today) - timedelta(days=n)).isoformat()
    n = 0
    for e in data["budzet"]:
        p = phase(e, today)
        n += p in ("zgl", "glos") or (p == "wyniki" and (e.get("results_date") or "") >= ago(SHOW_RESULTS_DAYS)) \
            or (p == "przed" and ago(-SOON_DAYS) >= (e.get("submit_from") or "9999"))
    return bool(data.get("syreny")) + (max(n, 1) if data["budzet"] else 0)


# ── all of it ────────────────────────────────────────────────────────────────────────────────────
def _about(topic: str, title: str, body: str) -> bool:
    if topic == "syreny":
        return bool(SIREN.search(title + body) and SIREN_TITLE.search(title))
    return bool(BUDGET.search(title + "\n" + body) and re.search(r"Tarn[oó]w", title + body))


class City:
    """One of the two parts, topic: "syreny" or "budzet" (stages.CITY). Each is read by itself, in a folder of its own in the workflow."""

    def __init__(self, cache_dir: Path, ai, now: datetime, cfg: dict, topic: str):
        self.topic, self.waiting = topic, 0  # waiting: what the AI did not get to
        self.path = cache_dir / "informacje" / "miasto.json"
        self.ai, self.cfg, self.own = ai, cfg, cfg.get("miasto") or {}
        self.now, self.today = now, now.date()
        self.since = max(fetch.since_days(HISTORY_DAYS, now), FIRST_DAY)
        self.seed = load_seed()
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            raw = {}
        self.texts: dict[str, dict] = raw.get("texts", {})
        self.said: dict[str, dict] = raw.get("said", {})
        self.official: dict[str, dict] = raw.get("official", {})  # what the budget site said of each edition, kept for good
        self.names: dict[str, dict] = raw.get("names", {})
        self.checked: dict[str, str] = raw.get("checked", {})
        self.kept: dict[str, dict] = raw.get("kept", {})  # editions taken back from our own site (recover)
        self.works: dict[str, dict] = raw.get("works", {})  # {edition: {project: its tenders' parts}} (realizacja)
        self.matched: dict[str, dict] = raw.get("matched", {})  # the AI's answers to that
        self.articles: dict[str, dict] = raw.get("press", {})  # and to the news articles about the winners
        self.press = realizacja.Press(self.articles, fetch.kept_in(cfg.get("news", []), self.path.parent), ai, self.today, realizacja.checked())
        self.tenders = realizacja.bulletin(self.path.parent, self.today)
        self.new = not raw

    def recover(self, base: str) -> None:
        """The build's cache is gone: the editions our site shows are taken back from it. The city's budget site has only
        the newest one, so a past edition's results would be lost."""
        if not self.new or not base:
            return
        try:
            live = http.get(base.rstrip("/") + "/informacje.json", retries=1).json().get("budzety") or []
            self.kept = {str(e["year"]): {k: v for k, v in e.items() if k not in ("id", "slug", "year")} for e in live}
        except Exception as e:  # noqa: BLE001
            log.warning("informacje: budżety z naszej strony nieodczytane: %s", str(e)[:120])

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"texts": self.texts, "said": self.said, "official": self.official, "names": self.names,
                                   "checked": self.checked, "kept": self.kept, "works": self.works, "matched": self.matched, "press": self.articles}, ensure_ascii=False))
        tmp.replace(self.path)

    def _seed_urls(self) -> set[str]:
        return {t["u"] for rec in (self.seed["syreny"], *self.seed["budzet"].values()) for t in rec["timeline"]}

    def read(self) -> None:
        known = self._seed_urls()
        found: list[fetch.Text] = []
        for site in self.cfg.get("news", []):
            if site.get("type", "wordpress") != "wordpress":
                continue
            last = self.checked.get(f"{self.topic} {site['id']}") or self.checked.get(site["id"])  # the second: from before the parts were read apart
            since = max(self.since, datetime.fromisoformat(last) - timedelta(days=3)) if last else self.since
            try:
                texts, done = fetch.news_search(site, WORDS[self.topic], since)
            except fetch.Busy:
                continue
            found += texts
            if done:
                self.checked[f"{self.topic} {site['id']}"] = self.today.isoformat()
        if self.own.get("aktualnosci"):
            found += city_texts(self.own["aktualnosci"], self.since, known | set(self.texts), SIREN if self.topic == "syreny" else BUDGET)
        for t in found:
            old = self.topic == "syreny" and t.date < (self.today - timedelta(days=SIREN_KEEP_DAYS)).isoformat()
            if _about(self.topic, t.title, t.body) and not old and t.url not in known:
                self.texts[t.url] = {**t.as_dict(), "h": hashlib.sha1((t.title + t.body).encode()).hexdigest()[:12]}
        if self.topic == "budzet" and self.own.get("budzet"):
            for year, fields in budget_site(self.own["budzet"]).items():
                if abs(int(year) - self.today.year) <= 2:
                    self.official[year] = {**self.official.get(year, {}), **fields}

    def ask(self) -> None:
        todo = sorted((t for t in self.texts.values() if _about(self.topic, t["title"], t["body"]) and ((self.said.get(t["url"]) or {}).get("v") != VERSION
                       or self.said[t["url"]].get("h") != t["h"])), key=lambda t: t["date"], reverse=True)
        self.waiting += len(todo)
        step = Progress(log, f"{self.topic}: teksty", len(todo[:AI_PER_BUILD]))
        for t in todo[:AI_PER_BUILD]:
            if not self.ai.info_budget_left():
                break
            ans = self.ai.ask_info(PROMPT.format(source=t["name"], date=t["date"], title=t["title"], body=t["body"][:8000]), SCHEMA)
            if ans is None:
                continue
            self.said[t["url"]] = {**{k: v for k, v in ans.items() if v not in (None, [])}, "v": VERSION, "h": t["h"]}
            self.save()
            self.waiting -= 1
            step()
        step.end()

    @staticmethod
    def _line(t: dict) -> dict:
        return {"d": t["date"], "s": t["name"], "title": t["title"], "u": t["url"], "ty": "oficjalne" if t["kind"] == "board" else "ogolne"}

    @staticmethod
    def _timeline(rows: list[dict]) -> list[dict]:
        return sorted({r["u"]: r for r in rows}.values(), key=lambda r: r["d"], reverse=True)

    def sirens(self) -> dict:
        tests, lines = {}, list(self.seed["syreny"]["timeline"])
        answered = sorted(((self.texts[u], s) for u, s in self.said.items() if s.get("topic") == "syreny" and u in self.texts),
                          key=lambda x: (x[0]["kind"] == "board", x[0]["date"]))
        for t, s in answered:
            mine = False
            for x in s.get("tests") or []:
                d = _iso(x.get("d"))
                if not d or x.get("where") not in WHERE or not 0 <= (date.fromisoformat(d) - date.fromisoformat(t["date"])).days <= 60:
                    continue
                mine = True
                old = tests.get(d, {})
                new = {"d": d, "from": _hour(x.get("from")), "to": _hour(x.get("to")), "where": x["where"],
                       "what": re.sub(r"\s+[–—-]\s+", ", ", str(x.get("what") or "").strip())[:220]}
                tests[d] = {**old, **{k: v for k, v in new.items() if v}, "ogl": min(old.get("ogl", t["date"]), t["date"])}
            if mine:
                lines.append(self._line(t))
        for x in self.seed["syreny"]["tests"] + (self.own.get("testy") or []):
            x = {k: str(v) if k in ("d", "ogl") else v for k, v in x.items()}
            tests[x["d"]] = {"ogl": x["d"], "where": "tarnow", "what": "", **tests.get(x["d"], {}), **x}
        for d in self.own.get("usun_testy") or []:
            tests.pop(str(d), None)
        cut = (self.today - timedelta(days=SIREN_KEEP_DAYS)).isoformat()
        return {"id": "syreny", "slug": "syreny", "tests": [tests[d] for d in sorted(tests, reverse=True) if d >= cut],
                "timeline": [t for t in self._timeline(lines) if t["d"] >= cut]}

    def editions(self) -> list[dict]:
        out: dict[str, dict] = {}
        lines: dict[str, list] = {}
        for year, f in self.kept.items():
            out[year] = {k: v for k, v in f.items() if k != "timeline"}
            lines[year] = list(f.get("timeline") or [])
        answered = sorted(((self.texts[u], s) for u, s in self.said.items() if s.get("topic") == "budzet" and u in self.texts),
                          key=lambda x: (x[0]["kind"] == "board", x[0]["date"]))
        for t, s in answered:
            year = s.get("edition")
            if not isinstance(year, int) or not 0 <= year - int(t["date"][:4]) <= 1:
                continue
            out.setdefault(str(year), {}).update(sane(year, s))
            lines.setdefault(str(year), []).append(self._line(t))
        for year, f in self.official.items():
            out.setdefault(year, {}).update(f)
        for year, f in self.seed["budzet"].items():
            out.setdefault(year, {}).update({k: v for k, v in f.items() if k != "timeline"})
            lines.setdefault(year, []).extend(f["timeline"])
        recs, units = [], realizacja.units(self.tenders.state["notices"])
        for year, e in out.items():
            e = json.loads(json.dumps(e))
            e.update((self.own.get("ustaw") or {}).get(int(year)) or {})
            if not (e.get("submit_to") or e.get("vote_to") or e.get("projects")):
                continue  # only spoken of so far: no page before it has a date
            e["year"] = int(year)
            mark_winners(e)
            realizacja.fill(e, units, self.works.get(year, {}), self.today, {p["kod"]: p for p in self.kept.get(year, {}).get("projects") or []}, self.press)
            realizacja.headlines(e, lines.get(year, []))
            self._short_names(year, e)
            recs.append({**e, "id": f"budzet-{year}", "slug": f"budzet-obywatelski/{year}", "year": int(year),
                         "timeline": self._timeline(lines.get(year, []))})
        return sorted(recs, key=lambda r: r["year"], reverse=True)

    def _short_names(self, year: str, e: dict) -> None:
        chosen = [p for p in e.get("projects") or [] if p.get("s") and not p.get("sn")]
        if not chosen:
            return
        have = self.names.setdefault(year, {})
        if any(p["kod"] not in have for p in chosen) and self.ai.info_budget_left():
            ans = self.ai.ask_info(NAMES_PROMPT.format(projects="\n".join(f"{p['kod']}: {p['n']}" for p in chosen)), NAMES_SCHEMA) or {}
            have.update({str(i.get("kod")): i["n"].strip()[:60] for i in ans.get("items", []) if i.get("n")})
        for p in chosen:
            if have.get(p["kod"]):
                p["sn"] = have[p["kod"]]

    def follow(self) -> None:
        """Which tenders carry out the winners of each edition."""
        if not self.own.get("budzet"):
            return
        self.tenders.read()
        units = realizacja.units(self.tenders.state["notices"])
        for e in self.editions():
            if e.get("projects") and e["year"] >= self.today.year - 1:
                self.works[str(e["year"])] = realizacja.match(e, units, self.ai, self.matched.setdefault(str(e["year"]), {}))
        self.save()

    def follow_articles(self) -> None:
        """Which articles are about them: hundreds to judge after a new edition or a new prompt."""
        if self.own.get("budzet"):
            self.waiting += self.press.read(self.editions(), [t for t in self.texts.values() if realizacja.BUDGET.search(t["title"] + t["body"])], self.since)

    def run(self) -> dict:
        self.read()
        self.save()
        self.ask()
        if self.topic == "budzet":
            self.follow()
            self.follow_articles()
        shown = self.records()
        return {"texts": len(self.texts), "shown": len(shown["tests"] if self.topic == "syreny" else shown), "ai_waiting": self.waiting}

    def records(self):
        """What the site shows of the part: the sirens' record, or a record for every edition of the budget."""
        data = self.sirens() if self.topic == "syreny" else self.editions()
        self.save()
        return data


class _NoAI:
    def info_budget_left(self) -> bool:
        return False


def build(settings, ai, now: datetime, cfg: dict, topic: str) -> dict:
    """Reads one part; what it could not get to is counted ("ai_waiting")."""
    ai.section = topic
    if topic == "syreny":
        schronienie.read(settings.cache_dir, now)  # the map at the bottom of the sirens' page
    city = City(settings.cache_dir, ai, now, cfg, topic)
    if topic == "budzet":
        city.recover(getattr(settings, "public_base_url", "") or "")
    return city.run()


def known(cache_dir: Path, now: datetime, cfg: dict | None, topic: str):
    """What the last builds read of a part and miasto.json, without the network or the AI: what the site is written from."""
    city = City(cache_dir, _NoAI(), now, cfg or {}, topic)
    return city.sirens() if topic == "syreny" else city.editions()
