"""Gemini-based extraction of events from unstructured text (HTML pages, posts, articles).

Every call is cached on disk by a hash of (prompt, input), so a page that did not change since
yesterday costs nothing. That is what keeps the daily run inside the free tier.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from datetime import date

import httpx

from .config import Settings

log = logging.getLogger(__name__)

BASE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

EVENT_SCHEMA = {
    "type": "object",
    "properties": {
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "start": {"type": "string", "description": "ISO 8601 local time, YYYY-MM-DDTHH:MM or YYYY-MM-DD if no time"},
                    "end": {"type": "string", "nullable": True},
                    "location_name": {"type": "string", "nullable": True},
                    "address": {"type": "string", "nullable": True},
                    "town": {"type": "string", "nullable": True},
                    "url": {"type": "string", "nullable": True, "description": "link to the event's own page if present in the text"},
                    "description": {"type": "string", "nullable": True},
                    "price": {"type": "string", "nullable": True},
                    "public_event": {"type": "boolean", "description": "true only for events open to the public that someone can attend"},
                    "category": {
                        "type": "string",
                        "description": "koncerty: koncerty i muzyka na żywo; teatr: spektakle, kabarety, stand-up; "
                                       "kino: seanse i projekcje filmów; wystawy: wystawy, wernisaże, muzea; "
                                       "sport: mecze, zawody, biegi, zajęcia ruchowe; dzieci: wydarzenia dla dzieci "
                                       "i rodzin; spotkania: spotkania autorskie, wykłady, warsztaty, zwiedzanie, "
                                       "spacery; imprezy: tylko imprezy taneczne, kluby, puby, karaoke, quizy, "
                                       "potańcówki, sylwester (NIE jarmarki, kiermasze, festyny ani koncerty); "
                                       "festiwale: festiwale, jarmarki, kiermasze, festyny, pikniki, targi, plenery; "
                                       "uroczystosci: msze, nabożeństwa, uroczystości religijne i patriotyczne; "
                                       "inne: wszystko inne (np. akcje krwiodawstwa, badania)",
                        "enum": ["koncerty", "teatr", "kino", "wystawy", "sport", "dzieci", "spotkania",
                                 "imprezy", "festiwale", "uroczystosci", "inne"],
                    },
                },
                "required": ["title", "start", "category", "public_event"],
            },
        }
    },
    "required": ["events"],
}

PROMPT = """Jesteś parserem wydarzeń dla publicznego kalendarza "co się dzieje w Tarnowie i okolicy".
Dzisiaj jest {today}. Z poniższego tekstu strony "{source}" ({url}) wypisz wydarzenia, na które
mieszkaniec może PRZYJŚĆ: koncerty, spektakle, kabarety, seanse, wystawy, mecze i zawody, biegi, warsztaty,
wykłady, spotkania autorskie, festiwale, jarmarki, pikniki, imprezy, potańcówki, quizy, zwiedzanie z przewodnikiem,
uroczystości otwarte dla publiczności.

NIE są wydarzeniami (pomiń je albo ustaw public_event=false):
- wypadki, kolizje, przestępstwa, rozprawy sądowe, interwencje służb, pogoda,
- wyłączenia prądu/wody, utrudnienia drogowe, remonty, przetargi, nabory, rekrutacje, konkursy z terminem zgłoszeń,
- sesje rad, komisje, posiedzenia urzędowe, dyżury, konsultacje i spotkania dla wąskich grup (np. tylko dla szkół, pracowników),
- promocje sklepów, wyprzedaże, black week, godziny otwarcia, oferty stałe,
- relacje z wydarzeń, które już się odbyły (przed {today}).

Zasady:
- Data wydarzenia musi wynikać z treści. Data publikacji artykułu NIE jest datą wydarzenia.
- Jeśli rok nie jest podany, przyjmij najbliższą przyszłą datę.
- Wydarzenie wielodniowe: start = pierwszy dzień, end = ostatni dzień.
- Jeden tekst może zapowiadać kilka wydarzeń (np. kilka meczów, koncertów albo spotkań w różnych dniach lub
  miejscach): wypisz każde osobno, z jego własną datą, godziną i miejscem. Nie łącz ich w jedno wydarzenie
  na cały weekend albo tydzień.
- Pomiń krótką zapowiedź, z której nie wynika dzień ani miejsce poszczególnych wydarzeń (np. sam wstęp
  "w weekend zagrają trzy nasze drużyny").
- Godziny w czasie lokalnym (Polska), bez strefy. Brak godziny = sama data YYYY-MM-DD.
- url: link do strony tego wydarzenia, jeśli występuje w tekście (linki są w formacie [tekst](adres)).
- description: po polsku, tylko fakty z tekstu o tym jednym wydarzeniu: co to jest, kto występuje, program,
  dla kogo, zapisy. Od 1 do 4 zdań, najwyżej 500 znaków.
- town: miejscowość, w której wydarzenie się odbywa. Mecz wyjazdowy albo wydarzenie w innym mieście: podaj
  tamtą miejscowość (np. "zagra w Kobierzycach" to Kobierzyce), nie miasto drużyny ani organizatora.
  Domyślne miejsce, jeśli tekst nie podaje innego: {default_location}.
- price: tylko cena biletu, wstępu albo udziału (np. "30 zł", "normalny 40 zł, ulgowy 30 zł", "Wstęp wolny").
  Cena towaru albo usługi w promocji (lody, napoje, rabat w sklepie, "w specjalnej cenie 3 zł") to NIE jest
  cena biletu: wtedy price = null.
Tekst:
---
{text}
---"""


# Changes whenever the prompt or schema changes: new questions are asked under the new rules.
PROMPT_VERSION = hashlib.sha256((PROMPT + json.dumps(EVENT_SCHEMA, sort_keys=True)).encode()).hexdigest()[:10]
# Earlier versions whose saved answers stay in use until their page, feed item or PDF changes. Without this a
# prompt edit would drop every saved answer at once, and the daily budget (60) cannot re-read ~90 AI sources
# in a day: their events would vanish until it did. Add the old PROMPT_VERSION here when editing the prompt.
LEGACY_PROMPT_VERSIONS = ("2474443497", "acb3ad8823", "5db24a299f")

# One description written from what several sources say about the same event (describe.py).
DESC_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "description": {"type": "string"}},
                "required": ["id", "description"],
            },
        }
    },
    "required": ["items"],
}

DESC_PROMPT = """Piszesz opisy wydarzeń do publicznego kalendarza "Wydarzenia Tarnów".
Każde wydarzenie poniżej opisuje jedna albo kilka stron. Dla każdego napisz JEDEN opis po polsku na podstawie
ich tekstów.

Zasady:
- Tylko fakty z podanych tekstów. Niczego nie dopisuj, nie zgaduj i nie oceniaj. Nie uzupełniaj imion, nazw
  ani faktów z własnej wiedzy (jeśli tekst podaje samo nazwisko, zostaw samo nazwisko).
- Kilka źródeł: połącz to, co najciekawsze ze wszystkich: o czym jest wydarzenie, kto występuje, program,
  dla kogo, zapisy, co zabrać. Bez powtórzeń.
- Jedno długie źródło: skróć je do tego, co najważniejsze, z zachowaniem sensu i faktów. Czytelnik może
  przeczytać całość na stronie źródła, więc nie trzeba streszczać wszystkiego.
- Zachowaj nazwiska i nazwy (autor, reżyser, wykonawcy, prowadzący, bohaterowie) i konkretne szczegóły (wiek,
  roczniki, kategorie, terminy, warunki, co zabrać). Skracaj ogólniki i powtórzenia, nie fakty.
- Pomiń datę, godzinę, adres i cenę, chyba że teksty podają coś więcej (kilka terminów, harmonogram, ulgi).
- Jeśli źródła sobie przeczą, pomiń tę informację.
- Długość zależna od tego, ile mówią źródła: od 2 zdań do 3 lub 4 krótkich akapitów, najwyżej 1200 znaków.
  Akapity oddziel pustą linią. Pierwszy akapit to 1 lub 2 zdania: czym jest wydarzenie (dla kogo: tylko
  jeśli tekst to mówi).
  Akapit ma najwyżej 3 lub 4 zdania; dłuższą treść podziel.
- Formatowanie Markdown, oszczędnie i tylko tam, gdzie pomaga czytać:
  - **pogrubienie**: najważniejsze nazwy (wykonawca, zespół, prowadzący, artysta), najwyżej 3 w opisie,
    nigdy całe zdania;
  - *kursywa*: tytuły dzieł (spektakl, film, książka, utwór, wystawa), zamiast cudzysłowu;
  - lista punktowana (każda pozycja w osobnym wierszu, od "- "): tylko gdy tekst wylicza 3 lub więcej rzeczy
    (program, kategorie, terminy, co zabrać, warunki). Pozycje krótkie, bez kropki na końcu;
  - nagłówek "### " z 1 lub 2 słów (np. "Program", "Zapisy", "Co zabrać"): tylko w dłuższych opisach
    z wyraźnymi częściami, najwyżej 2, nigdy na początku opisu.
  Formatowanie nie dodaje treści: nagłówek i lista porządkują tylko to, co tekst mówi wprost ("Co zabrać"
  tylko z rzeczami, które tekst każe zabrać).
  Nic poza tym: bez linków, tabel, cytatów, obrazów, kodu, poziomych linii i nagłówków # lub ##.
  Krótki opis (2 lub 3 zdania) może nie mieć żadnego formatowania.
- Bez emoji i innych symboli graficznych.
- Bez zwrotów reklamowych typu "nie przegap", "serdecznie zapraszamy", "wyjątkowe wydarzenie".
- Język rzeczowy i naturalny, w trzeciej osobie.
- Pole id przepisz dokładnie z nagłówka wydarzenia.

Wydarzenia:
"""

DESC_VERSION = hashlib.sha256((DESC_PROMPT + json.dumps(DESC_SCHEMA, sort_keys=True)).encode()).hexdigest()[:10]
# Earlier prompts' versions, newest first: while an event waits to be described again with the current prompt, its
# description from one of these stays (describe.py), instead of the source's own text. "d9617ab602": plain text,
# before the Markdown (2026-12).
DESC_VERSIONS_BEFORE = ("d9617ab602",)


class Gemini:
    def __init__(self, settings: Settings):
        self.key = settings.gemini_api_key
        self.models = [m.strip() for m in settings.gemini_models if m.strip()]
        self.max_calls = settings.ai_max_calls
        self.cache_dir = settings.cache_dir / "ai"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.calls = 0
        self.cache_hits = 0
        self.stale_reuses = 0
        self.last_ok = True  # did the last extract_events call get a real (or cached) answer?
        # Daily cap across all runs of the day (pushes, manual runs), persisted next to the cache.
        self.daily_limit = settings.ai_daily_limit
        # Descriptions (describe.py) have their own, smaller allowance: they must not take the sources' calls.
        self.desc_daily_limit = settings.ai_desc_daily_limit
        self.desc_calls = 0
        self._usage_path = self.cache_dir / "usage.json"
        self._pages_path = self.cache_dir / "pages.json"
        try:
            self._pages: dict[str, dict] = json.loads(self._pages_path.read_text())
        except (OSError, ValueError):
            self._pages = {}
        self._lock = threading.Lock()
        self._last_call = 0.0
        self._exhausted: set[str] = set()

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    # ---- budget -------------------------------------------------------------------------

    def _usage(self) -> dict:
        try:
            u = json.loads(self._usage_path.read_text())
        except (OSError, ValueError):
            u = {}
        return u if u.get("date") == date.today().isoformat() else {"date": date.today().isoformat(), "calls": 0}

    def calls_today(self) -> int:
        return self._usage()["calls"]

    def budget_left(self) -> bool:
        return self.enabled and self.calls < self.max_calls and self.calls_today() < self.daily_limit

    def desc_budget_left(self) -> bool:
        return self.enabled and self._usage().get("desc", 0) < self.desc_daily_limit

    def _count_call(self, kind: str = "calls") -> None:
        u = self._usage()
        u[kind] = u.get(kind, 0) + 1
        self._usage_path.write_text(json.dumps(u))

    # ---- per-page memory: what the AI last said about a page, and when -------------------

    def page_state(self, page_key: str) -> dict | None:
        return self._pages.get(page_key)

    def remember_page(self, page_key: str, text_hash: str, events: list[dict]) -> None:
        result_key = f"page-{page_key}-{text_hash}"
        self.save(result_key, events)
        self._pages[page_key] = {"ts": time.time(), "text": text_hash, "result": result_key}
        self._pages_path.write_text(json.dumps(self._pages))

    def save(self, key: str, events: list[dict]) -> None:
        (self.cache_dir / f"{key}.json").write_text(json.dumps(events, ensure_ascii=False))

    def extract_events(
        self, *, text: str, source: str, url: str, default_location: str, key: str | None = None
    ) -> list[dict]:
        prompt = PROMPT.format(
            today=date.today().isoformat(), source=source, url=url,
            default_location=default_location or "brak", text=text,
        )
        # The cache key leaves out today's date so an unchanged page is not re-sent daily;
        # the date filter downstream drops anything that has since passed.
        key = key or hashlib.sha256((PROMPT + source + url + default_location + text).encode()).hexdigest()
        cached = self.load(key)
        if cached is not None:
            self.cache_hits += 1
            self.last_ok = True
            return cached

        result = self._generate(prompt)
        self.last_ok = result is not None
        if result is None:
            return []
        events = [e for e in result.get("events", []) if e.get("public_event", True)]
        (self.cache_dir / f"{key}.json").write_text(json.dumps(events, ensure_ascii=False))
        return events

    def load(self, key: str) -> list[dict] | None:
        path = self.cache_dir / f"{key}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def extract_events_pdf(self, *, pdf: bytes, source: str, url: str, default_location: str) -> list[dict]:
        """Annual event calendars published as PDF: Gemini reads the PDF directly. Cached by file hash."""
        digest = hashlib.sha256(pdf).hexdigest()
        key = "pdf-" + PROMPT_VERSION + "-" + digest
        cached = self.load(key)
        for old in LEGACY_PROMPT_VERSIONS:  # the same file read under an earlier prompt: no new call
            cached = cached if cached is not None else self.load("pdf-" + old + "-" + digest)
        if cached is not None:
            self.cache_hits += 1
            return cached
        if not self.budget_left():
            return []
        prompt = PROMPT.format(today=date.today().isoformat(), source=source, url=url,
                               default_location=default_location or "brak", text="(treść w załączonym pliku PDF)")
        import base64
        result = self._generate(prompt, extra_parts=[{"inline_data": {"mime_type": "application/pdf",
                                                                      "data": base64.b64encode(pdf).decode()}}])
        if result is None:
            return []
        events = [e for e in result.get("events", []) if e.get("public_event", True)]
        self.save(key, events)
        return events

    def describe(self, items: list[dict]) -> dict[str, str] | None:
        """items: {id, title, texts: [(source name, text)]}. Returns id -> description, or None when
        no answer came (no key, budget used up, quota or network error): the caller keeps what it has."""
        blocks = []
        for it in items:
            texts = "\n\n".join(f"[{name}]\n{text}" for name, text in it["texts"])
            blocks.append(f"### id: {it['id']}\nTytuł: {it['title']}\n{texts}")
        result = self._generate(DESC_PROMPT + "\n\n".join(blocks), schema=DESC_SCHEMA, desc=True)
        if result is None:
            return None
        return {str(r.get("id", "")).strip(): r.get("description") or "" for r in result.get("items", [])}

    def _generate(self, prompt: str, extra_parts: list[dict] | None = None, *, schema: dict = EVENT_SCHEMA,
                  desc: bool = False) -> dict | None:
        """desc: a describe() call, counted against the descriptions' own allowance."""
        if not self.key:
            return None
        budget_left = self.desc_budget_left if desc else self.budget_left
        with self._lock:  # serialise: the free tier is ~15 requests/minute per project
            if not budget_left():
                if desc:
                    log.info("AI description budget used up (%d/day); sources' own descriptions stay",
                             self.desc_daily_limit)
                else:
                    log.warning("AI budget exhausted (run %d/%d, today %d/%d); reusing previous answers",
                                self.calls, self.max_calls, self.calls_today(), self.daily_limit)
                return None
            for attempt, model in ((a, m) for m in self.models for a in range(3)):
                if model in self._exhausted:
                    continue
                if not budget_left():  # retries count too
                    return None
                wait = 4.5 - (time.monotonic() - self._last_call)
                if wait > 0:
                    time.sleep(wait)
                self._last_call = time.monotonic()
                if desc:
                    self.desc_calls += 1
                else:
                    self.calls += 1
                self._count_call("desc" if desc else "calls")
                try:
                    resp = httpx.post(
                        BASE.format(model=model),
                        # Header, not ?key=: URLs end up in exception messages and proxy logs.
                        headers={"x-goog-api-key": self.key},
                        json={
                            "contents": [{"parts": [{"text": prompt}, *(extra_parts or [])]}],
                            "generationConfig": {
                                "temperature": 0,
                                "responseMimeType": "application/json",
                                "responseSchema": schema,
                            },
                        },
                        timeout=120,
                    )
                except httpx.HTTPError as e:
                    log.warning("Gemini %s transport error: %s", model, e)
                    continue
                if resp.status_code in (429, 404):
                    log.info("Gemini %s unavailable (%s), next model", model, resp.status_code)
                    self._exhausted.add(model)
                    continue
                if resp.status_code in (500, 503) and attempt < 2:
                    # "Model overloaded" spikes pass within seconds; retry the same model.
                    time.sleep(10 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    log.warning("Gemini %s HTTP %s: %s", model, resp.status_code, resp.text[:300])
                    continue
                try:
                    parts = resp.json()["candidates"][0]["content"]["parts"]
                    # Thinking models may prepend thought parts; the answer is the non-thought text.
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                    return json.loads(text)
                except (KeyError, IndexError, ValueError) as e:
                    log.warning("Gemini %s unparseable response: %s", model, e)
                    continue
            return None


_instance: Gemini | None = None


def gemini(settings: Settings) -> Gemini:
    global _instance
    if _instance is None:
        _instance = Gemini(settings)
    return _instance

