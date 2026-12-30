from __future__ import annotations

import hashlib
import logging
import time
from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from .. import contest, http
from ..ai import LEGACY_PROMPT_VERSIONS, PROMPT_VERSION, STALE_PROMPT_VERSIONS, answer_key, gemini, left_waiting
from ..htmltext import chunks, html_to_text
from ..pictures import listing_images, listing_picture, section_images, section_pictures
from ..dedup import norm_title, norm_url
from ..geo import norm_town, postal_town
from .articles import PLACE_LABEL, read_articles
from .base import (CONTEST_HINT, Source, absolutize, apply_stated_end, around_title, as_linked, expand_url,
                   is_machine_url, names_day, says_day, to_datetime, undated)
from .jsonld import JsonLdSource, extract_jsonld_events

log = logging.getLogger(__name__)

PRICE_PAGE_CHARS = 6000  # an offer page's text (its price cards: ~2500)
# Events' own pages (_from_own_pages)
OWN_BATCH_CHARS = 30000   # pages' text in one request
MIN_PAGE_CHARS = 150      # less is no article (a page that did not render, a cookie wall)
SHARED_PAGE_TITLES = 3    # a page this many events of other names link is a programme or a list: not read
OWN_TITLE_MATCH = 60      # an event from a page is the listing's when their names are this alike
OWN_PAGES_NOTE = ("Uwaga: każdy blok poniżej to strona jednego wydarzenia z listy organizatora; w nagłówku bloku "
                  "jego nazwa z listy i adres strony. Wypisz wydarzenia, które ta strona ogłasza (zwykle jedno, czasem "
                  "kilka terminów), z datą, godziną, miejscem, adresem i ceną z jej tekstu. Pomiń inne wydarzenia, "
                  "które strona tylko poleca. W polu url podaj adres z nagłówka bloku.")


def _named_as(got: dict, listing: list[dict]) -> bool:
    name = norm_title(got.get("title") or "")
    return bool(name) and any(fuzz.token_set_ratio(name, norm_title(i.get("title") or "")) >= OWN_TITLE_MATCH
                              for i in listing)


def _with_listing(got: dict, listing: list[dict], url: str) -> dict:
    """The page's event, with what only the listing says: the place, the price, the hour of the same day, the poster
    (by the listing's name of it)."""
    day = str(got.get("start") or "")[:10]
    same = [i for i in listing if str(i.get("start") or "")[:10] == day]
    name = norm_title(got.get("title") or "")
    best = max(same or listing, key=lambda i: fuzz.token_set_ratio(name, norm_title(i.get("title") or "")))
    out = {**got, "url": url, "_listed": best.get("title")}
    for field in ("location_name", "address", "town", "price", "category", "description", "end"):
        if not out.get(field) and best.get(field) and (field != "end" or same):
            out[field] = best[field]
    if not out.get("start") or (len(str(out["start"])) <= 10 and same and len(str(best.get("start") or "")) > 10):
        out["start"] = best.get("start")  # the page gives the day, the listing its hour
    return out


def _dated(item: dict, listing: list[dict], text: str, day: date) -> dict:
    """The listing's days for an event whose own page does not name the day the AI gave it. The page's text is its
    article, and a site's details box (date, hall, tickets) is not always in it: CSM's "Operetki czar" (2 January,
    18:00) came out as New Year's Day from "Nowy Rok 2027" in the prose, "Kolędowanie międzypokoleniowe" (13 January)
    as 28 December; an exhibition's page says "until 10 January" and the AI gave the day it read it (BWA's "Trigger",
    CSM's RED GALLERY, Powiat Dąbrowski's concerts, all left out by base.undated; 21.12.2026). A page naming the day
    keeps its answer (one correcting the listing names it). day: when the page was read."""
    start, _ = to_datetime(item.get("start"))
    # The very day it was read needs its date in the text: "dziś" or a weekday in the prose let the AI's stand-in for
    # a date the text lacks through (carols of 27 December came out as the 26th, 26.12.2026).
    if start is None or (names_day if start.date() == day else says_day)(text, start.date()):
        return item
    name = item.get("_listed") or item.get("title")
    best = next((i for i in listing if i.get("title") == name), None)
    listed, _ = to_datetime(best.get("start")) if best else (None, None)
    if listed is None or listed.date() == start.date() or (listed.date() == day and not says_day(text, day)):
        return item
    return {**item, "start": best["start"], "end": best.get("end")}


def _listed_days(kept: list[dict], listing: list[dict], text: str, today: date) -> tuple[list[dict], list[dict]]:
    """(the page's events, the listing's) once the listing's upcoming days the page's answer lacks are put back. The
    listing is what the organiser keeps up to date; a page can be last season's (a dance school's courses came out as
    July's), and its answer can leave out a day (a workshop of 10 January whose page adds "next: 14 February, 14
    March") or misread its year (26.12.2026). A page that names another day still to come corrects the listing."""
    def day(item, field="start"):
        got, _ = to_datetime(item.get(field)) if item.get(field) else (None, None)
        return got.date() if got else None

    back: list[dict] = []
    for item in listing:
        listed = day(item)
        if listed is None or listed < today:
            continue
        own = [k for k in kept if k.get("_listed") == item.get("title")] or kept
        if any((d := day(k)) and d <= listed <= (day(k, "end") or d) for k in own):
            continue
        misread = [k for k in own if (d := day(k)) and (d.day, d.month) == (listed.day, listed.month)]
        past = [k for k in own if (d := day(k)) is None or (day(k, "end") or d) < today]
        # A series on its page, without the listing's day: the next one, given in a box the page's text leaves out
        series = len({day(k) for k in own if day(k) and day(k) >= today}) > 1
        if misread or series or names_day(text, listed):
            kept = [k for k in kept if not any(k is x for x in misread + past)]
            kept.append({**(misread or own)[0], "start": item["start"], "end": item.get("end")})
        elif len(past) == len(own):  # an earlier edition's page: its days, hours and price are old
            kept = [k for k in kept if not any(k is x for x in past)]
            back.append(item)
    return kept, back


def _at_box(item: dict, text: str | None, default: dict, default_town: str | None) -> dict:
    """The place of the page's own box (articles.place_box) for an event the AI put at the source's default place, when
    the box names another town: the gallery's exhibition shown in Elbląg came out at the gallery's address, or in
    Tarnów under the other hall's name, in one build and not in the next (30.12.2026)."""
    if not (text or "").startswith(PLACE_LABEL):
        return item
    box = text.split("\n", 1)[0].removeprefix(PLACE_LABEL)
    town = postal_town(box)
    if not town or norm_town(town) == norm_town(default_town) \
            or norm_town(item.get("town") or default_town) != norm_town(default_town) \
            or (item.get("address") and item["address"] != default.get("address") and item["address"] not in box):
        return item
    name, _, street = box.rpartition(", ul.") if ", ul." in box else ("", "", "")
    return {**item, "location_name": name or box.split(",")[0], "address": f"ul.{street}" if street else box, "town": town}


def _page_of(got: dict, pages: list[str], by_page: dict[str, list[dict]]) -> str | None:
    """Which of a request's pages an event came from: the address it gives, else the one page, else the page the
    listing named it on."""
    url = norm_url((got.get("url") or "").split("#")[0])
    for u in pages:
        if norm_url(u) == url:
            return u
    if len(pages) == 1:
        return pages[0]
    name = norm_title(got.get("title") or "")
    scored = sorted(((max(fuzz.token_set_ratio(name, norm_title(i.get("title") or "")) for i in by_page[u]), u)
                     for u in pages), reverse=True)
    if scored and scored[0][0] >= OWN_TITLE_MATCH and (len(scored) == 1 or scored[1][0] < scored[0][0]):
        return scored[0][1]
    return None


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
      own_pages: false to take the events as the listing gives them; else each event's own page on the site is read
        and the AI extracts it from there (_from_own_pages: the article, not the listing's line)
      price_pages: pages with the organiser's price list (a URL, or {url, selector}), when the page of dates
        gives none (a driving school's next courses on its front page, the fees on its offer page): their text
        goes to the AI with each page, for the events' price only
    """

    type = "html_ai"

    def _page_key(self, page: str, version: str) -> str:
        # A listing goes by its configured address: one with today's date in it is the same listing tomorrow.
        page = self.url_templates.get(page, page)
        return hashlib.sha256(f"{version}|{self.cfg.id}|{page}".encode()).hexdigest()[:24]

    def _keys(self, page: str, version: str) -> list[str]:
        """Where this listing's answer may be stored: under its configured address, then (stored before 22.12.2026)
        under its dated address of each of the last two weeks."""
        keys = [self._page_key(page, version)]
        template = self.url_templates.get(page)
        if template and template != page:
            for back in range(1, 15):
                dated = expand_url(template, on=date.today() - timedelta(days=back))
                keys.append(hashlib.sha256(f"{version}|{self.cfg.id}|{dated}".encode()).hexdigest()[:24])
        return keys

    _forgotten = False  # forget_ai was asked for: the parts' saved answers go too, or the same text gets the same one

    def forget_ai(self) -> int:
        self._forgotten = True
        pages = [self.cfg.url, *self.cfg.options.get("pages", [])]
        return gemini(self.settings).forget_pages(
            {k for p in pages for v in (PROMPT_VERSION, *LEGACY_PROMPT_VERSIONS) for k in self._keys(p, v)})

    def _last_answer(self, ai, page: str) -> tuple[str | None, dict | None, list[dict] | None]:
        """(the prompt's version, the page as it was then, its events) of the last time the AI read this page."""
        version, state = next(((v, st) for v in (PROMPT_VERSION, *LEGACY_PROMPT_VERSIONS)
                               for k in self._keys(page, v) if (st := ai.page_state(k))), (None, None))
        return version, state, ai.load(state["result"]) if state else None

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
                if ai.any_ahead(self._last_answer(ai, page)[2]):
                    # Not "nothing on": a server's bad day, answered with 200 and an empty page. Counted as failed, the
                    # source is asked again and keeps the events it had (29.12.2026: three lost theirs).
                    raise ValueError(f"almost no text on {page}, which had events to come")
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
            version, state, previous = self._last_answer(ai, page)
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
                left_waiting(ai, "pages", int(not ai.budget_left()))
            elif ai.budget_left():
                items = []
                complete = True
                parts = [(chunk, answer_key(text=chunk, source=self.cfg.name, url=page,
                                            default_location=self.default_location_text())) for chunk in chunks(text)]
                for chunk, part in parts:
                    if self._forgotten:
                        ai.drop(part)
                    got = ai.extract_events(text=chunk, source=self.cfg.name, url=page,
                                            default_location=self.default_location_text())
                    complete = complete and ai.last_ok
                    items += got
                if complete and previous and ai.doubtful(page_key, items, previous):
                    log.info("%s: no events read from %s, which had some to come: they stay, asked again next time", self.cfg.id, page)
                    for _, part in parts:
                        ai.drop(part)
                    items, read_on = previous, date.fromtimestamp(state["ts"])
                elif complete:
                    ai.remember_page(page_key, text_hash, items)
                elif previous is not None:
                    items = previous + items
            else:
                left_waiting(ai, "pages")
                log.info("%s: no AI budget and no previous answer for %s", self.cfg.id, page)
                continue

            for item in items:  # a link to another site, answered with its path only (as_linked)
                if isinstance(item, dict):
                    item["url"] = as_linked(item.get("url"), text)
            # The AI reads text only; the cards' posters are matched to its events by their alt text.
            posters = listing_images(html, page, opts.get("selector"))
            # Else the picture over its section of the page (a banner over each kind of course)
            under = section_pictures([item.get("title") for item in items], section_images(html, page, opts.get("selector")))
            for item, own_text, own_day in self._from_own_pages(items, page, ai, refresh):
                said = around_title(own_text or text, item.get("title"))
                if undated(item.get("start"), own_day or read_on, said, item):
                    log.info("%s: %s: no date in the text, the AI gave the day it read it: left out",
                             self.cfg.id, item.get("title"))
                    continue
                if self.uncertain(item):
                    continue
                if self.month_left_out(item, said):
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
                    apply_stated_end(ev, said)
                    shown = item.get("_listed") or item.get("title")  # its title on the listing, by its poster
                    ev.listing_image = listing_picture(shown, posters) or under.get(shown)
                    yield ev

    def _own_page(self, item: dict, page: str) -> str | None:
        """The event's own page on the organiser's site, as the listing links it: not the listing (nor its
        other pages), not another site's (a Facebook event, a ticket shop), not an address for machines."""
        url = (absolutize(item.get("url"), page) or "").split("#")[0]
        if not url.startswith("http") or is_machine_url(url):
            return None
        host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        if host != (urlsplit(page).hostname or "").lower().removeprefix("www.") or not urlsplit(url).path.strip("/"):
            return None
        listings = {norm_url(u) for u in [self.cfg.url, page, *self.cfg.options.get("pages", [])]}
        return None if norm_url(url) in listings else url

    def _from_own_pages(self, items: list[dict], page: str, ai, refresh: float) -> list[tuple[dict, str | None, date | None]]:
        """(event, the text it was read from, the day it was read) for the listing's events: those whose own page
        the AI read in full come from that page, with what only the listing says (its place, price, hour, poster);
        the rest as the listing gave them (None, None). The AI reads articles, not teasers (user, 21.12.2026): a
        listing's line about an event leaves out its hall, its hours, its price.
        A page is read for events of one name only: one that several events link (a programme, a list) is not;
        an event from it counts only under a name the listing gave it (an "upcoming events" box is not this
        event). A page not read, not answered or naming none of them: the listing's events stand."""
        listed = [(item, None, None) for item in items]
        if self.cfg.options.get("own_pages") is False or not items:
            return listed
        by_page: dict[str, list[dict]] = defaultdict(list)
        for item in items:
            if own := self._own_page(item, page):
                by_page[own].append(item)
        by_page = {u: its for u, its in by_page.items()
                   if len({norm_title(i.get("title") or "") for i in its}) < SHARED_PAGE_TITLES}
        if not by_page:
            return listed
        today = date.today().isoformat()
        to_come = {u for u, its in by_page.items()  # no day: may be to come
                   if any((str(i.get("end") or i.get("start") or "")[:10] or today) >= today for i in its)}
        texts = {u: t for u, t in read_articles(self.cfg.id, self.cfg.options, list(by_page), ai.cache_dir, current=to_come).items()
                 if len(t) >= MIN_PAGE_CHARS}
        answers = self._page_answers(texts, by_page, page, ai, refresh)
        out: list[tuple[dict, str | None, date | None]] = []
        replaced: set[int] = set()
        for url, (got, day) in answers.items():
            listing = by_page[url]
            kept = [_dated(_with_listing(g, listing, url), listing, texts[url], day) for g in got if _named_as(g, listing)]
            if kept:
                kept, back = _listed_days(kept, listing, texts[url], date.today())
                out += [(k, texts[url], day) for k in kept] + [(b, None, None) for b in back]
                replaced |= {id(i) for i in listing}
        if replaced:
            log.info("%s: %d events read from their own pages (%d pages)", self.cfg.id, len(out),
                     len({u for u in answers if any(id(i) in replaced for i in by_page[u])}))
        # The page's box, whatever the AI answered: also for an event left as the listing gave it
        here = {id(i): texts.get(u) for u, its in by_page.items() for i in its}
        where = self.cfg.location or {}, (self.cfg.location or {}).get("town") or self.cfg.town
        return [(_at_box(i, own or here.get(id(i)), *where), own, day)
                for i, own, day in [*(t for t in listed if id(t[0]) not in replaced), *out]]

    def _page_answers(self, texts: dict[str, str], by_page: dict[str, list[dict]], listing: str, ai,
                      refresh: float) -> dict[str, tuple[list[dict], date]]:
        """{page: (the AI's events from it, the day it read it)}: an unchanged page's answer from the cache, as is
        one changed within refresh_hours or with no budget left; the rest asked, several pages to a request."""
        out: dict[str, tuple[list[dict], date]] = {}
        todo: list[tuple[str, str]] = []  # (page, text hash)
        previous: dict[str, tuple[list[dict], date]] = {}
        for url, text in texts.items():
            digest = hashlib.sha256(text.encode()).hexdigest()[:24]
            version, state = next(((v, st) for v in (PROMPT_VERSION, *LEGACY_PROMPT_VERSIONS)
                                   if (st := ai.page_state(self._page_key(url, "own-" + v)))), (None, None))
            prev = ai.load(state["result"]) if state else None
            if prev is not None:
                previous[url] = (prev, date.fromtimestamp(state["ts"]))
                fresh = state["text"] == digest and version not in STALE_PROMPT_VERSIONS
                if fresh or time.time() - state["ts"] < refresh or not ai.budget_left():
                    out[url] = previous[url]
                    left_waiting(ai, "pages", int(not fresh and not ai.budget_left()))
                    continue
            todo.append((url, digest))
        batches: list[list[tuple[str, str]]] = [[]]
        size = 0
        for url, digest in todo:
            if size + len(texts[url]) > OWN_BATCH_CHARS and batches[-1]:
                batches.append([])
                size = 0
            batches[-1].append((url, digest))
            size += len(texts[url])
        note = OWN_PAGES_NOTE + (f"\nUwaga do tego źródła: {self.cfg.options['ai_note']}" if self.cfg.options.get("ai_note") else "")
        for batch in batches:
            if not batch:
                continue
            if not ai.budget_left():
                left_waiting(ai, "pages", len(batch))
                out.update({u: previous[u] for u, _ in batch if u in previous})
                continue
            blocks = [f"## [{' / '.join(dict.fromkeys(i.get('title') or '' for i in by_page[u]))}]({u})\n{texts[u]}"
                      for u, _ in batch]
            text = note + "\n\n" + "\n\n".join(blocks)
            key = hashlib.sha256(("own" + PROMPT_VERSION + self.cfg.id + text).encode()).hexdigest()
            got = ai.extract_events(text=text, source=self.cfg.name, url=listing,
                                    default_location=self.default_location_text(), key=key)
            if not ai.last_ok:
                out.update({u: previous[u] for u, _ in batch if u in previous})
                continue
            per_page: dict[str, list[dict]] = {u: [] for u, _ in batch}
            for g in got:
                if (u := _page_of(g, [u for u, _ in batch], by_page)) is not None:
                    per_page[u].append(g)
            for u, digest in batch:
                ai.remember_page(self._page_key(u, "own-" + PROMPT_VERSION), digest, per_page[u])
                out[u] = (per_page[u], date.today())
        return out

    def _price_text(self) -> str:
        """The price lists of `price_pages`, as one block for the AI; a page not read is left out (the events
        come without a price rather than not at all)."""
        parts = []
        specs = self.cfg.options.get("price_pages") or []
        for spec in specs:
            spec = {"url": spec} if isinstance(spec, str) else spec
            try:
                html = http.get(spec["url"], insecure=bool(self.cfg.options.get("insecure_tls"))).text
            except Exception as e:
                log.info("%s: price page %s not read: %s", self.cfg.id, spec["url"], e)
                continue
            if text := html_to_text(html, spec["url"], spec.get("selector"))[:PRICE_PAGE_CHARS].strip():
                # Several lists (a driving school's Tarnów and Zakliczyn branches): each under its page's address,
                # which the note names for the course's town.
                parts.append(f"Strona {spec['url']}:\n{text}" if len(specs) > 1 else text)
        if not parts:
            return ""
        return ("Cennik organizatora (tylko do pola price wydarzeń z tekstu niżej; to nie są wydarzenia):\n"
                + "\n\n".join(parts) + "\n\nKoniec cennika. Tekst z wydarzeniami:")
