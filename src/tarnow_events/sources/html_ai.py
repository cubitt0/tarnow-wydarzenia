from __future__ import annotations

import hashlib
import logging
import time
from datetime import date

from .. import contest, http
from ..ai import LEGACY_PROMPT_VERSIONS, PROMPT_VERSION, STALE_PROMPT_VERSIONS, gemini
from ..htmltext import chunks, html_to_text
from ..pictures import listing_images, listing_picture, section_images, section_pictures
from .base import CONTEST_HINT, Source, absolutize, around_title, undated
from .jsonld import JsonLdSource, extract_jsonld_events

log = logging.getLogger(__name__)

PRICE_PAGE_CHARS = 6000  # an offer page's text (its price cards: ~2500)


class HtmlAiSource(Source):
    """Any HTML page listing events: text is extracted and Gemini turns it into events.

    Gemini is asked again only when the page text changed AND the page's refresh window has
    passed (or the daily AI budget allows it). Otherwise the previous answer is reused, so a
    page never drops out of the calendar because the budget ran out.

    Options:
      pages: extra URLs besides `url` (e.g. page 2 of the listing, next month)
      selector: CSS selector narrowing the page to the event list (cuts tokens a lot)
      ignore_jsonld: true when the page's JSON-LD is worse than its text (e.g. only the first events, or no
        venues while the list names them)
      card_links: true when each event is one <a> wrapping its blocks (date, title, place): they stay on
        separate lines instead of one run-together link text
      max_chars: per-page text cap (default 60000)
      refresh_hours: minimum time between AI reads of a changed page (default 20; media 72)
      insecure_tls: true for sites with a broken certificate chain (public pages only)
      ai_note: extra instructions sent to the AI with this source's text only (as in rss.py)
      price_pages: pages with the organiser's price list (a URL, or {url, selector}), when the page of dates
        gives none (a driving school's next courses on its front page, the fees on its offer page): their text
        goes to the AI with each page, for the events' price only
    """

    type = "html_ai"

    def _page_key(self, page: str, version: str) -> str:
        return hashlib.sha256(f"{version}|{self.cfg.id}|{page}".encode()).hexdigest()[:24]

    def forget_ai(self) -> int:
        pages = [self.cfg.url, *self.cfg.options.get("pages", [])]
        return gemini(self.settings).forget_pages(
            {self._page_key(p, v) for p in pages for v in (PROMPT_VERSION, *LEGACY_PROMPT_VERSIONS)})

    def fetch(self):
        ai = gemini(self.settings)
        opts = self.cfg.options
        refresh = float(opts.get("refresh_hours", 20)) * 3600
        prices = self._price_text()
        for page in [self.cfg.url, *opts.get("pages", [])]:
            html = http.get(page, insecure=bool(opts.get("insecure_tls"))).text
            if not opts.get("ignore_jsonld") and extract_jsonld_events(html):
                yield from JsonLdSource(self.cfg, self.settings)._events(html, page)
                continue
            text = html_to_text(html, page, opts.get("selector"),
                                card_links=bool(opts.get("card_links")))[: int(opts.get("max_chars", 60000))]
            if len(text) < 80:
                log.info("%s: page %s has almost no text (JS-rendered?)", self.cfg.id, page)
                continue
            if prices:
                text = f"{prices}\n\n{text}"
            if opts.get("ai_note"):
                text = f"Uwaga do tego źródła: {opts['ai_note']}\n\n{text}"

            def key(version: str) -> str:
                return self._page_key(page, version)

            page_key = key(PROMPT_VERSION)
            text_hash = hashlib.sha256(text.encode()).hexdigest()[:24]
            # The answer under an earlier prompt counts as this page's last one: reused while the page is
            # unchanged, re-read under the new prompt (when allowed) once it changes. A stale prompt's answer
            # (STALE_PROMPT_VERSIONS) only stands in until the day's budget allows reading the page again.
            version, state = next(((v, st) for v in (PROMPT_VERSION, *LEGACY_PROMPT_VERSIONS)
                                   if (st := ai.page_state(key(v)))), (None, None))
            previous = ai.load(state["result"]) if state else None
            stale = version in STALE_PROMPT_VERSIONS or (version != PROMPT_VERSION and bool(CONTEST_HINT.search(text)))

            read_on = date.today()  # the day the answer came: a date the AI made up is that day (base.undated)
            if state and state["text"] == text_hash and previous is not None and not (stale and ai.budget_left()):
                items = previous  # unchanged page: free
                read_on = date.fromtimestamp(state["ts"])
                ai.cache_hits += 1
            elif state and previous is not None and (
                    (not stale and time.time() - state["ts"] < refresh) or not ai.budget_left()):
                items = previous  # changed, but too soon to re-read or out of budget: reuse
                read_on = date.fromtimestamp(state["ts"])
                ai.stale_reuses += 1
            elif ai.budget_left():
                items = []
                complete = True
                for chunk in chunks(text):
                    got = ai.extract_events(text=chunk, source=self.cfg.name, url=page,
                                            default_location=self.default_location_text())
                    complete = complete and ai.last_ok
                    items += got
                if complete:
                    ai.remember_page(page_key, text_hash, items)
                elif previous is not None:
                    items = previous + items
            else:
                log.info("%s: no AI budget and no previous answer for %s", self.cfg.id, page)
                continue

            # The AI reads text only; the cards' posters are matched to its events by their alt text.
            posters = listing_images(html, page, opts.get("selector"))
            # Else the picture over its section of the page (a banner over each kind of course)
            under = section_pictures([item.get("title") for item in items], section_images(html, page, opts.get("selector")))
            for item in items:
                if undated(item.get("start"), read_on, around_title(text, item.get("title")), item):
                    log.info("%s: %s: no date in the text, the AI gave the day it read it: left out",
                             self.cfg.id, item.get("title"))
                    continue
                ev = self.make_event(
                    title=item.get("title"),
                    start=item.get("start"),
                    end=item.get("end"),
                    url=absolutize(item.get("url"), page) or page,
                    description=item.get("description"),
                    location_name=item.get("location_name"),
                    address=item.get("address"),
                    town=item.get("town"),
                    price=item.get("price"),
                    categories=[item.get("category")] if item.get("category") else None,
                )
                if ev:
                    ev.contest = contest.read(item.get("konkurs"), page)
                    ev.listing_image = listing_picture(item.get("title"), posters) or under.get(item.get("title"))
                    yield ev

    def _price_text(self) -> str:
        """The price lists of `price_pages`, as one block for the AI; a page not read is left out (the events
        come without a price rather than not at all)."""
        parts = []
        for spec in self.cfg.options.get("price_pages") or []:
            spec = {"url": spec} if isinstance(spec, str) else spec
            try:
                html = http.get(spec["url"], insecure=bool(self.cfg.options.get("insecure_tls"))).text
            except Exception as e:
                log.info("%s: price page %s not read: %s", self.cfg.id, spec["url"], e)
                continue
            if text := html_to_text(html, spec["url"], spec.get("selector"))[:PRICE_PAGE_CHARS].strip():
                parts.append(text)
        if not parts:
            return ""
        return ("Cennik organizatora (tylko do pola price wydarzeń z tekstu niżej; to nie są wydarzenia):\n"
                + "\n\n".join(parts) + "\n\nKoniec cennika. Tekst z wydarzeniami:")
