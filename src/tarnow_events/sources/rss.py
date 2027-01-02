from __future__ import annotations

import calendar
import hashlib
import json
import logging
import re
import time
from urllib.parse import urlparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import feedparser

from .. import contest, documents, http
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from ..ai import LEGACY_PROMPT_VERSIONS, PROMPT_VERSION, STALE_PROMPT_VERSIONS, gemini, left_waiting
from ..htmltext import html_to_text
from ..models import TZ
from ..pictures import content_images, feed_picture, logo_like
from ..categorize import is_junk
from rapidfuzz import fuzz
from unidecode import unidecode

from ..dedup import norm_title, norm_url
from .articles import read_articles
from .base import (CONTEST_HINT, Source, absolutize, apply_stated_end, around_title, clean_text, is_machine_url,
                   to_datetime, undated)

log = logging.getLogger(__name__)

BATCH_CHARS = 40000

# An article worth asking the AI about mentions a date or a time somewhere.
DATE_HINT = re.compile(
    r"\b\d{1,2}[./-]\d{1,2}\b|\b\d{1,2}\s+(stycz|lut|mar|kwie|maj|czerw|lip|sierp|wrze|pa[zź]dz|listop|grud)\w*"
    r"|\bgodz\.?\s*\d|\b\d{1,2}:\d{2}\b|\b(poniedzia|wtor|[sś]rod|czwart|pi[aą]t|sobot|niedziel)\w*",
    re.I,
)


ARTICLE_DAYS = 45
TEASER_CHARS = 300  # a stored article shorter than this is its teaser: its page is read for the words in it
FILL_READS = 40  # such pages read in one build per source (cached ones are free)
LOGO_REPEATS = 3


def is_report(ev, published: float | None) -> bool:
    """The article came out after the event: a one-day event, over an hour after its start (after midday for one
    without an hour); one running several days, after its end (an exhibition still open is news to come)."""
    if not published:
        return False
    start = ev.start.timestamp()
    if ev.end and ev.end.date() > ev.start.date():
        return published > ev.over_at.timestamp()  # an all-day fair's last day is still news (Event.over_at)
    return published > start + (12 * 3600 if ev.all_day else 3600)


NOTICE_DAYS = 60  # a weekly notice names nothing further ahead than this
_FULL_DATE = re.compile(r"(?<!\d)(\d{1,2})[.\s/-]+(\d{1,2}|[a-ząćęłńóśźż]{3,})[.\s/-]+(20\d\d)(?!\d)", re.I)
_MONTH_STEMS = ("sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paz", "lis", "gru")


def full_dates(text: str | None) -> list[date]:
    """The days a text gives with their year: "27.12.2026", "20 grudzień 2026", "4-niedziela-adwentu-20-12-2026-r"."""
    out = []
    for d, m, y in _FULL_DATE.findall(text or ""):
        month = int(m) if m.isdigit() else next((i for i, stem in enumerate(_MONTH_STEMS, 1)
                                                 if unidecode(m).lower().startswith(stem)), 0)
        try:
            out.append(date(int(y), month, int(d)))
        except ValueError:
            continue
    return out


def right_year(item: dict, headline: str | None, text: str | None, published: float | None) -> dict:
    """A weekly notice's event that the AI put in a wrong year, on its day this time; else the item as it was.
    "W niedzielę 27.12." has no year, and a parish wrote "piątek, 1 stycznia … Nowy Rok Pański 2026" in its notice for
    27.12.2026: both came back as a year before, and is_report left them out as long past (26.12.2026).
    Counted from the day in the notice's headline, else from the day it came out: the same day a year later has to
    follow within NOTICE_DAYS. Not when the text itself gives the day with the earlier year (an old notice, a memory).
    A headline far ahead of the day it came out has a wrong year of its own, and its events are a year too late: a
    parish's "27. 12. 2027" of December 2026 put a Mass on 31.12.2027 (2.1.2027)."""
    start, _ = to_datetime(item.get("start"))
    said = full_dates(headline)
    if start is None or not (said or published):
        return item
    came = datetime.fromtimestamp(published, TZ).date() if published else None
    since = said[0] if said else came
    step = 1
    if said and came and (since - came).days > NOTICE_DAYS:
        step = -1
        try:
            since = since.replace(year=since.year - 1)
        except ValueError:
            return item
        if abs((since - came).days) > NOTICE_DAYS:
            return item  # not a year off: some other day
    try:
        right = start.date().replace(year=start.year + step)
    except ValueError:  # 29 February
        return item
    if not 0 <= (right - since).days <= NOTICE_DAYS or start.date() in full_dates(text):
        return item

    def moved(v):
        return re.sub(r"^\d{4}", lambda y: str(int(y[0]) + step), str(v))
    out = {**item, "start": moved(item["start"])}
    end, _ = to_datetime(item.get("end"))
    if end is not None and (end.date() < right if step == 1 else end.date() >= start.date()):
        out["end"] = moved(item["end"])
    return out


class RssSource(Source):
    """RSS/Atom of a news or events section.

    Feed items are usually *announcements*, not structured events: the event date sits in the
    prose. New items are batched and handed to Gemini. Each item remembers which batch answered
    for it, so tomorrow only items never seen before cost an AI call.

    Options:
      max_age_days: ignore items published longer ago than this (default 30)
      fetch_full: fetch each item's page for the full text in every build. Without it, an item that brings only a
        summary (no content: WordPress's excerpt ending "[…]") is read from its page anyway, cached (articles.py);
        false: never
      max_items: newest N items considered per run (default 40)
      format: "wp_json" when `url` is a WordPress /wp-json/wp/v2/posts endpoint instead of a feed;
        "html_links" when `url` is a news page with no feed: its links matching `follow` (regex) are the
        items, and each one's page is read for the text (fetch_full is implied)
      follow: (html_links) regex for the article links on the page
      list_selector: (html_links) CSS selector for the links themselves, where the menu's addresses look like the
        articles' (everything is /strona/…)
      article_selector: CSS selector for the article on its page (fetch_full), so menus do not use up the
        6000 characters sent along
      only_titles: regex (case and Polish letters ignored); only items whose headline matches it are read, so a
        busy feed costs AI calls only for what we want from it
      only_text: regex (case and Polish letters ignored) the item's text must match, else it is not read
        (e.g. a trip only when it starts in Tarnów)
      pages: (html_links, wp_json) more lists whose articles are items too (page 2, 3… of the list, another search);
        wp_json: an article on several lists counts once, and max_items keeps the newest of all of them
      ai_note: extra instructions sent to the AI with this source's text only
      first_seen: true gives the AI the day a build first saw an article that comes with no date of its own

    Items with a junk title (accidents, promotions, outages) or without any date or time
    in their text are dropped before the AI sees them.
    """

    type = "rss"

    def _skip(self, entry, reason: str) -> None:
        self.skipped.append({"title": clean_text(entry.get("title")) or "", "url": entry.get("link"), "reason": reason})

    def forget_ai(self) -> int:
        gone = list((self.settings.cache_dir / "ai").glob(f"rss-index-{self.cfg.id}-*.json"))
        for f in gone:  # the items' answers stay on disk, unreachable: every item is asked again
            f.unlink()
        return len(gone)

    def fetch(self):
        ai = gemini(self.settings)  # without a key: cached answers only, no new calls
        opts = self.cfg.options
        if opts.get("format") == "wp_json":
            feed = _wp_json_feed([p for page in [self.cfg.url, *opts.get("pages", [])]
                                  for p in http.get(page, bare=True).json()], merged=bool(opts.get("pages")))
        elif opts.get("format") == "html_links":
            feed = _html_links_feed([(page, http.get(page, insecure=bool(opts.get("insecure_tls"))).text)
                                     for page in [self.cfg.url, *opts.get("pages", [])]], opts["follow"],
                                    opts.get("list_selector"))
        else:
            feed = feedparser.parse(http.get(self.cfg.url, insecure=bool(opts.get("insecure_tls"))).content)
        cutoff = datetime.now(TZ) - timedelta(days=int(opts.get("max_age_days", 30)))

        index_path = ai.cache_dir / f"rss-index-{self.cfg.id}-{PROMPT_VERSION}.json"
        index: dict[str, str] = json.loads(index_path.read_text()) if index_path.exists() else {}
        # Items read under an earlier prompt keep their answers (articles do not change); new ones get the new prompt.
        # A stale prompt's answers (STALE_PROMPT_VERSIONS) only stand in until the budget allows asking again.
        current = dict(index)  # answers under this prompt (the rest are earlier prompts')
        stale_index: dict[str, str] = {}
        for old in LEGACY_PROMPT_VERSIONS:
            old_path = ai.cache_dir / f"rss-index-{self.cfg.id}-{old}.json"
            if old_path.exists():
                if old in STALE_PROMPT_VERSIONS:
                    stale_index = {**json.loads(old_path.read_text()), **stale_index}
                else:
                    index = {**json.loads(old_path.read_text()), **index}
        fallback: dict[str, str] = {}  # item key -> the stale answer it keeps until it is asked again
        # An article's last answer by its link, whatever text it was read from: when the text we make of it changes
        # (table cells kept apart, a linked PDF appended) and no budget is left, it stands in meanwhile. Without it
        # a town centre's five articles gave no events for a day (21.12.2026).
        by_link_path = ai.cache_dir / f"rss-links-{self.cfg.id}.json"
        by_link: dict[str, str] = json.loads(by_link_path.read_text()) if by_link_path.exists() else {}

        batch_keys: list[str] = []  # batches whose cached answers cover already-seen items
        fresh: list[tuple[str, str]] = []  # (item key, text) not yet sent to the AI
        links_of: dict[str, set[str]] = defaultdict(set)  # batch key -> the articles it read, in this feed
        in_feed = {e.get("link") for e in feed.entries if e.get("link")}
        skipped = 0
        self.skipped = []
        articles = self._remember_articles(feed, ai.cache_dir)
        # When each article came out: the feed's date, else when a build first saw it (articles kept longer).
        self._published = {a[1]: a[3] for a in articles}
        for entry in feed.entries:
            when = entry.get("published_parsed") or entry.get("updated_parsed")
            if entry.get("link") and when:
                self._published[entry["link"]] = calendar.timegm(when)
        only = re.compile(opts["only_titles"]) if opts.get("only_titles") else None
        needs = re.compile(opts["only_text"]) if opts.get("only_text") else None
        note = f"Uwaga do tego źródła: {opts['ai_note']}\n\n" if opts.get("ai_note") else ""
        unmatched = 0
        blocks: dict[str, str] = {}  # article -> what the AI was given of it (its full text when fetched), base.undated
        texts = self._full_articles([
            e for e in feed.entries[: int(opts.get("max_items", 40))]
            if e.get("link") and not e.get("content") and opts.get("fetch_full") is None
            and opts.get("format") != "html_links" and not is_junk(e.get("title") or "")
            and not (only and not only.search(unidecode(clean_text(e.get("title")) or "").lower()))
            and not ((pub := e.get("published_parsed") or e.get("updated_parsed")) and datetime(*pub[:6], tzinfo=TZ) < cutoff)],
            ai.cache_dir)
        for entry in feed.entries[: int(opts.get("max_items", 40))]:
            if is_junk(entry.get("title") or ""):
                skipped += 1
                self._skip(entry, "junk_before_ai")
                continue
            if only and not only.search(unidecode(clean_text(entry.get("title")) or "").lower()):
                continue
            published = entry.get("published_parsed") or entry.get("updated_parsed")
            if published and datetime(*published[:6], tzinfo=TZ) < cutoff:
                continue
            body = entry.get("summary", "")
            if entry.get("content"):
                body = entry.get("content")[0].get("value", body)
            if (opts.get("fetch_full") or opts.get("format") == "html_links") and entry.get("link"):
                try:
                    link, page = entry["link"], http.get(entry["link"], insecure=bool(opts.get("insecure_tls")))
                    if documents.kind(link, page):  # the list links PDFs, not pages: a parish's weekly notices
                        body = "\n\n".join(p for p in documents.read(link, page) or () if p)[:6000]
                    else:
                        body = html_to_text(page.text, link, opts.get("article_selector"))[:6000]
                except Exception as e:
                    log.info("%s: full text %s failed: %s", self.cfg.id, entry.get("link"), e)

            # A list gives no dates, and weekly notices say "we wtorek" and no year: the AI took 2025 and all of a
            # parish's events were past ones (24.12.2026). The day we first saw it stays the same in every build.
            first = self._published.get(entry.get("link") or "") if opts.get("first_seen") else None
            seen_on = f"około {datetime.fromtimestamp(first, TZ).date().isoformat()}" if first else ""

            def block_of(text):
                return (f"## [{clean_text(entry.get('title'))}]({entry.get('link')})\n"
                        f"Opublikowano: {entry.get('published', '') or seen_on}\n{(clean_text(text, keep_newlines=True) or '')[:8000]}")
            teaser = block_of(body)
            # The article, not the feed's teaser: the AI read GCKiB Skrzyszów's two lines and gave its concert no hall,
            # hour or price, all three in the article (21.12.2026)
            full = texts.get(entry.get("link") or "")
            block = blocks[entry.get("link") or ""] = block_of(full) if full else teaser
            if not DATE_HINT.search(block):
                skipped += 1
                self._skip(entry, "no_date_before_ai")
                continue
            if needs and not text_matches(needs, block):
                unmatched += 1
                continue
            item_key = hashlib.sha256((note + block).encode()).hexdigest()[:32]
            again = item_key not in current and bool(CONTEST_HINT.search(block)) and ai.budget_left()
            if item_key in index and ai.load(index[item_key]) is not None and not again:
                if index[item_key] not in batch_keys:
                    batch_keys.append(index[item_key])
                links_of[index[item_key]].add(entry.get("link") or "")
                if entry.get("link"):
                    by_link[entry["link"]] = index[item_key]
            else:
                fresh.append((item_key, block))
                links_of["fresh:" + item_key].add(entry.get("link") or "")
                if again and item_key in index and ai.load(index[item_key]) is not None:
                    fallback[item_key] = index[item_key]
                elif item_key in stale_index and ai.load(stale_index[item_key]) is not None:
                    fallback[item_key] = stale_index[item_key]
                elif block != teaser and (was := hashlib.sha256((note + teaser).encode()).hexdigest()[:32]) in index \
                        and ai.load(index[was]) is not None:
                    fallback[item_key] = index[was]  # its answer from the teaser, until the article is read
                elif (prior := by_link.get(entry.get("link") or "")) and ai.load(prior) is not None:
                    fallback[item_key] = prior  # its text changed since: the last answer until it is read again

        # Batch the new items (~15 articles per call).
        batches: list[list[tuple[str, str]]] = [[]]
        size = 0
        for item in fresh:
            if size + len(item[1]) > BATCH_CHARS and batches[-1]:
                batches.append([])
                size = 0
            batches[-1].append(item)
            size += len(item[1])

        if skipped:
            log.info("%s: %d items skipped before AI (junk title or no date)", self.cfg.id, skipped)
        if unmatched:
            log.info("%s: %d items skipped before AI (text does not match only_text)", self.cfg.id, unmatched)
        def answered(key: str, got: list[dict] | None, links=None) -> list[dict]:
            """The batch's events with the day its answer came ("_read"): a date the AI made up is that day; and the
            articles the batch read ("_links", filled in as the batch is matched to them: the same set)."""
            path = ai.cache_dir / f"{key}.json"
            day = date.fromtimestamp(path.stat().st_mtime) if path.exists() else date.today()
            batch = links_of[key] if links is None else set(links)
            return [{**it, "_read": day, "_links": batch} for it in got or []]

        items: list[dict] = []
        for key in batch_keys:
            items += answered(key, ai.load(key))
        waiting = 0
        # The articles each earlier answer was read from: an event is taken for one article's only among all of them.
        read_from: dict[str, set[str]] = defaultdict(set)
        for link, k in by_link.items():
            read_from[k].add(link)
        for item_key, k in fallback.items():
            read_from[k] |= links_of.get("fresh:" + item_key, set())

        def of_article(answers: list[dict], link: str) -> list[dict]:
            return [it for it in answers if norm_url(self._article_url(it, articles) or "") == norm_url(link)]

        for batch in batches:
            if not batch:
                continue

            def earlier_answers(batch=batch) -> int:
                """Not read now: the articles' old answers stand in until another build asks again. -> those with none"""
                none = 0
                for item_key, _ in batch:
                    if fb := fallback.get(item_key):
                        if fb not in batch_keys:
                            batch_keys.append(fb)
                            items.extend(answered(fb, ai.load(fb)))
                        links_of[fb] |= links_of.pop("fresh:" + item_key, set())
                    else:
                        none += 1
                return none
            if not ai.budget_left():
                left_waiting(ai, "articles", len(batch))
                waiting += earlier_answers()  # unseen items wait for tomorrow's budget
                continue
            text = note + "\n\n".join(b for _, b in batch)
            key = hashlib.sha256(("rss" + PROMPT_VERSION + self.cfg.id + text).encode()).hexdigest()
            while ai.load(key) is not None:  # asked before, yet no item keeps it: forgotten on purpose, or doubted (below)
                key = hashlib.sha256((key + "again").encode()).hexdigest()  # really asked again, the old answer left as is
            result = ai.extract_events(
                text=text, source=self.cfg.name, url=self.cfg.url,
                default_location=self.default_location_text(), key=key,
            )
            if ai.load(key) is None:  # no answer
                earlier_answers()
            else:  # only index items whose batch really got an answer
                got = answered(key, result, set().union(*(links_of.get("fresh:" + k, ()) for k, _ in batch)))
                for item_key, _ in batch:
                    link = next(iter(links_of.get("fresh:" + item_key, ())), "")
                    if link and (fb := fallback.get(item_key)):
                        before = of_article(answered(fb, ai.load(fb), read_from[fb]), link)
                        if ai.doubtful(f"{self.cfg.id} {link}", of_article(got, link), before):
                            log.info("%s: no events read from an article that had some to come: they stay, asked again next time", self.cfg.id)
                            items += before
                            links_of[fb] |= links_of.pop("fresh:" + item_key)
                            continue
                    index[item_key] = key
                    for link in links_of.get("fresh:" + item_key, ()):
                        by_link[link] = key
                    links_of[key] |= links_of.pop("fresh:" + item_key, set())
            items += answered(key, result)
        if waiting:  # without this line a source short of budget looks like one with nothing on
            log.info("%s: no AI budget, %d new items wait for the next run", self.cfg.id, waiting)
        index_path.write_text(json.dumps(index))
        by_link_path.write_text(json.dumps({k: v for k, v in by_link.items() if ai.load(v) is not None}))
        items += self._gone_from_feed(ai, links_of, in_feed, index, answered)

        folded = self._parts_of_whole(items, articles)
        seen: set[tuple] = set()
        for item in items:
            ident = (item.get("title"), item.get("start"))
            if ident in seen or id(item) in folded:
                continue
            seen.add(ident)
            url = self._article_url(item, articles)
            article = url
            said = " ".join([blocks.get(article or "", ""), next((a[2] for a in articles if a[1] == article), ""),
                             item.get("title") or "", item.get("description") or ""])
            if opts.get("first_seen"):  # weekly notices (parishes)
                headline = next((a[0] for a in articles if a[1] == article), "")
                fixed = right_year(item, headline, said, self._published.get(article or ""))
                if fixed is not item:
                    log.info("%s: %s: %s read in a wrong year, now %s", self.cfg.id, item.get("title"),
                             item.get("start"), fixed["start"])
                    item = fixed
            if item.get("_read") and undated(item.get("start"), item["_read"], said, item):
                log.info("%s: %s: no date in the text, the AI gave the day it read it: left out",
                         self.cfg.id, item.get("title"))
                continue
            if self.uncertain(item):
                continue
            if item.get("_read") and self.month_left_out(item, said):
                continue
            url = self._own_page(item, url) or url
            ev = self.make_event(
                title=item.get("title"),
                start=item.get("start"),
                end=item.get("end"),
                url=url,
                image=self._pictures.get(url or ""),
                description=item.get("description"),
                location_name=item.get("location_name"),
                address=item.get("address"),
                town=item.get("town"),
                price=item.get("price"),
                categories=[item.get("category")] if item.get("category") else None,
            )
            if ev:
                ev.contest = contest.read(item.get("konkurs"), url)
                apply_stated_end(ev, around_title(said, ev.title))
            if ev and is_report(ev, self._published.get(article or "")):
                # An article about an event that had already happened ("zapalono świece [zdjęcia]"): only events
                # to come are taken from news; the event itself comes from its organiser.
                log.info("%s: %s (%s): the article came out after the event, a report: left out",
                         self.cfg.id, ev.title, ev.start.date())
                continue
            if ev:
                yield ev


    def _full_articles(self, entries, cache_dir) -> dict[str, str]:
        """{link: the article's own text} for feed items that bring only a summary (articles.read_articles), when the
        page says more than the summary (not a page that would not render, a cookie wall)."""
        texts = read_articles(self.cfg.id, self.cfg.options, [e["link"] for e in entries], cache_dir)
        summaries = {e["link"]: clean_text(e.get("summary") or "") or "" for e in entries}
        return {link: t for link, t in texts.items() if len(t.strip()) > len(summaries[link].strip())}

    def _parts_of_whole(self, items: list[dict], articles: list[tuple[str, str, str, float]]) -> set[int]:
        """ids of the items that are parts of their article's whole event: the AI gives the day under the article's
        own headline ("Pilzno: kiermasz, wspólna wigilia i rejestracja dawców szpiku", 8 to 13) and also its
        parts in those hours ("Kiermasz świąteczny w Pilźnie", "Gminne spotkanie wigilijne w Pilźnie", 10 to 13):
        three events on the calendar for one morning on one square (18.12.2026). The whole stays, it says it all;
        parts on other days, or outside its hours, are events of their own."""
        headline = {link: norm_title(t) for t, link, _, _ in articles if t}
        by_article: dict[str, list[dict]] = defaultdict(list)
        for item in items:
            by_article[self._article_url(item, articles) or ""].append(item)
        out: set[int] = set()
        for link, group in by_article.items():
            head = headline.get(link)
            if not head or len(group) < 3:
                continue

            def span(item):
                start, _ = to_datetime(item.get("start"))
                end = to_datetime(item.get("end"))[0] if item.get("end") else None
                return start, end or start

            for whole in group:
                if fuzz.token_set_ratio(norm_title(whole.get("title") or ""), head) < 90:
                    continue
                w0, w1 = span(whole)
                if w0 is None:
                    continue
                # Its day, from its start; to its end, when it has one (else the whole day)
                parts = [it for it in group if it is not whole and (sp := span(it))[0] is not None
                         and sp[0].date() == w0.date() and w0 <= sp[0] and (not whole.get("end") or sp[1] <= w1)]
                if len(parts) >= 2:
                    log.info("%s: %s: its %d parts are folded into it", self.cfg.id, whole.get("title"), len(parts))
                    out |= {id(it) for it in parts}
                    break
        return out

    def _gone_from_feed(self, ai, links_of: dict[str, set[str]], in_feed: set[str], index: dict[str, str],
                        answered=lambda key, got, links=None: got or []) -> list[dict]:
        """The events of articles no longer in the feed, as they were answered, for ARTICLE_DAYS after the feed last
        listed them: a feed of its ten newest posts dropped a mall's "Fabryka Elfów" (four Saturdays) behind its
        shops' sales before its last Saturday came (18.12.2026). A batch with an article still in the feed is not
        taken again: that article's current answer stands for it."""
        path = ai.cache_dir / f"rss-kept-{self.cfg.id}.json"
        now = time.time()
        used = {k for k in links_of if not k.startswith("fresh:")}
        if path.exists():
            kept: dict[str, dict] = json.loads(path.read_text())
        else:  # the first build that keeps them: every answer the source has, of articles the feed no longer lists
            kept = {k: {"t": now, "links": []} for k in set(index.values()) if k not in used}
        for key in used:
            kept[key] = {"t": now, "links": sorted(set(kept.get(key, {}).get("links", [])) | links_of[key])}
        kept = {k: v for k, v in kept.items() if now - v["t"] < ARTICLE_DAYS * 86400}
        path.write_text(json.dumps(kept))
        out: list[dict] = []
        for key, v in kept.items():
            if key not in used and not (set(v["links"]) & in_feed):
                out += answered(key, ai.load(key), v["links"])
        if out:
            log.info("%s: %d events from articles no longer in the feed", self.cfg.id, len(out))
        return out

    def _remember_articles(self, feed, cache_dir) -> list[tuple[str, str, str, float]]:
        """Articles (headline, link, normalised text, first seen) kept for ARTICLE_DAYS: feeds hold
        only the newest ~30 items, but cached AI answers keep referring to older ones."""
        path = cache_dir / f"rss-articles-{self.cfg.id}.json"
        store: dict[str, list] = json.loads(path.read_text()) if path.exists() else {}
        now = time.time()
        for e in feed.entries:
            link = e.get("link")
            if not link:
                continue
            body = e.get("summary", "")
            if e.get("content"):
                body = e.get("content")[0].get("value", body)
            text = norm_title(clean_text(body) or "")[:20000]
            old = store.get(link, [None, None, now])
            if len(old[1] or "") > len(text):  # the article's page read before (below): not its feed's teaser again
                text = old[1]
            store[link] = [clean_text(e.get("title")) or "", text, old[2], feed_picture(e, link), article_links(body, link)]
        store = {k: v for k, v in store.items() if now - v[2] < ARTICLE_DAYS * 86400}
        # Articles known by a teaser or by nothing (a news page with no feed gives headlines only: tarnow.pl's 160 were
        # all empty, so no answer with the list's address ever found its article by the words in it, 21.12.2026): their
        # own pages' text, from the cached reader (articles.py: a few dozen pages a build, each read once).
        # Newest first; not a proxied site's (only the proxy's copy is read, and old pages would fill its list).
        short = sorted((link for link, v in store.items()
                        if len(v[1] or "") < TEASER_CHARS and not http._on_proxied_host(link)),
                       key=lambda link: -store[link][2])
        if short:
            for link, page in read_articles(self.cfg.id, self.cfg.options, short, cache_dir, FILL_READS,
                                            current={e.get("link") for e in feed.entries}).items():
                if len(page := norm_title(page)[:20000]) > len(store[link][1] or ""):
                    store[link][1] = page
        path.write_text(json.dumps(store, ensure_ascii=False))
        # The item's own picture, for the events read from it. One that 3+ articles share is the site's default.
        # Checked again here: articles gone from the feed keep the picture stored when the rules were older.
        pics = {link: v[3] for link, v in store.items() if len(v) > 3 and v[3] and not logo_like(v[3], declared=True)}
        uses = Counter(pics.values())
        self._pictures = {link: p for link, p in pics.items() if uses[p] < LOGO_REPEATS}
        self._links = {link: v[4] for link, v in store.items() if len(v) > 4 and v[4]}
        return [(v[0], link, v[1], v[2]) for link, v in store.items()]

    _told: set = set()  # items whose missing article was logged (the lookup runs twice per item)

    def _article_url(self, item: dict, articles: list[tuple[str, str, str, float]]) -> str | None:
        """The AI sometimes answers with the feed URL or the site's front page instead of the article's (also
        in answers already cached). Find the article: by headline, else the newest one whose text names
        the event (weekly round-ups like "Co? Gdzie? Halo!" list many events)."""
        url = absolutize(item.get("url"), self.cfg.url)
        if url and url != self.cfg.url and not is_machine_url(url) and urlparse(url).path.strip("/"):
            return url
        # Only the articles its batch read (~15), when known: the AI saw no other.
        batch = {norm_url(u) for u in item.get("_links") or () if u}  # www. or not: tarnow.pl links both ways
        if len(batch) == 1:
            # A batch of one page: every event in it is that page's, stored or not (a county's council session got
            # the site's front page from the AI, its article's agenda never read; a diocese's second event of a
            # workshop page pointed at the listing, 21.12.2026).
            return next(u for u in item["_links"] if u)
        every = articles
        articles = [a for a in articles if norm_url(a[1]) in batch] or articles
        want = norm_title(item.get("title") or "")
        if not want or not articles:
            return url
        scored = sorted(((fuzz.token_set_ratio(want, norm_title(t)), link) for t, link, _, _ in articles), reverse=True)
        if scored[0][0] >= 70 and not (len(scored) > 1 and scored[1][0] == scored[0][0] and scored[1][1] != scored[0][1]):
            return scored[0][1]
        # Its article was read again in another batch, the answer kept is the earlier one's: the article whose headline is
        # the event's title, among all of them. Six events of one portal linked its front page (29.12.2026).
        same = {link for t, link, _, _ in every if len(want) >= 12 and fuzz.ratio(want, norm_title(t)) >= 90}
        if len(same) == 1:
            return same.pop()
        if len(want) >= 6:
            mentions = [(seen, link) for _, link, text, seen in articles if want in text]
            if not mentions and len(want) >= 12:
                mentions = [(seen, link) for _, link, text, seen in articles if fuzz.partial_ratio(want, text) >= 92]
            stems = _stem_run(want)
            if not mentions and stems.count(" ") >= 2:  # the title's words in other forms: three of them at least
                mentions = [(seen, link) for _, link, text, seen in articles if f" {stems} " in f" {_stem_run(text)} "]
            if mentions:
                return max(mentions)[1]
        if batch:
            # The batch's article naming most of the title's words, in any order and form: tarnow.pl's "Kiermasz
            # świąteczny na rynku" has "Na rynku … karuzela wenecka" for the AI's "Karuzela wenecka na rynku", whose
            # page was the news list (21.12.2026). Two words at least, one article alone with the most.
            words = {w for w in _stem_run(want).split() if len(w) == 4}
            scored = sorted(((len(words & set(_stem_run(text).split())), link) for _, link, text, _ in articles),
                            reverse=True)
            if scored and scored[0][0] >= 2 and (len(scored) == 1 or scored[1][0] < scored[0][0]):
                return scored[0][1]
        elif (read := item.get("_read")) and (
                not url or urlparse(url).path.rstrip("/") == urlparse(self.cfg.url).path.rstrip("/")):
            # The news list's address, its batch unknown (an answer kept from before batches were recorded): the article
            # naming three of the title's words or more; of several, the newest one seen by the day the answer came.
            # No address at all is the list's too: the event's link falls back to the source's page (readable_url),
            # and tarnow.pl's "Karuzela wenecka na rynku" kept pointing at the list after dcf98fa (21.12.2026).
            words = {w for w in _stem_run(want).split() if len(w) == 4}
            until = datetime.combine(read, datetime.max.time()).timestamp()
            hits = [(seen, link) for _, link, text, seen in articles
                    if seen <= until and len(words & set(_stem_run(text).split())) >= max(3, len(words) - 1)]
            if hits:
                hits.sort(reverse=True)
                if len(hits) == 1 or hits[1][0] < hits[0][0]:
                    return hits[0][1]
            told = (self.cfg.id, item.get("title"), item.get("start"))
            if told not in self._told:  # why: the articles naming the title's words, and when each was first seen
                self._told.add(told)
                log.info("%s: %s: no article names %d of its title's words by %s (%d stored): %s", self.cfg.id,
                         item.get("title"), max(3, len(words) - 1), read, len(articles),
                         "; ".join(f"{datetime.fromtimestamp(s):%d.%m} {link}" for s, link in hits[:3]) or "none")
        told = (self.cfg.id, item.get("title"), item.get("start"))
        if batch and told not in self._told:  # why an event still has no article: the batch's articles and scores
            self._told.add(told)
            log.info("%s: %s: no article among the %d its batch read (%d stored): %s", self.cfg.id, item.get("title"),
                     len(batch), len(articles), "; ".join(f"{n} {link}" for n, link in scored[:3]) if want else "")
        return url

    def _own_page(self, item: dict, article: str | None) -> str | None:
        """A round-up article ("Halo tu weekend") links each event it lists to the event's own page: that page
        (its poster, its hour) is the event's link, not the article."""
        links = getattr(self, "_links", {}).get(article or "")
        want = norm_title(item.get("title") or "")
        if not links or not want:
            return None
        scored = sorted(((fuzz.token_set_ratio(want, norm_title(text)), href) for text, href in links), reverse=True)
        best, href = scored[0]
        if best < OWN_PAGE_MATCH or (len(scored) > 1 and scored[1][0] == best and scored[1][1] != href):
            return None
        # Not a site's front page: an article's link to its own site ("Powiat Tarnowski") named like the event
        return href if urlparse(href).path.strip("/") else None


OWN_PAGE_MATCH = 85


def _stem_run(text: str) -> str:
    """A normalised text's words cut to four letters: an article's "akcji listów Świętego Mikołaja" and the AI's
    "Akcja 'Listy do Świętego Mikołaja'" are both "akcj list swie miko"."""
    return " ".join(w[:4] for w in text.split())


def article_links(html: str, page: str) -> list[list[str]]:
    """[headline, url] of the links in an article's text, the portal's " | zapowiedzi wydarzeń - …" suffix
    dropped: the pages of the events a round-up lists."""
    if not html or "<a" not in html:
        return []
    out: list[list[str]] = []
    for a in HTMLParser(html).css("a[href]"):
        href = absolutize(a.attributes.get("href"), page)
        text = " ".join(a.text().split()).split(" | ")[0].strip()
        if href and href.startswith("http") and href.split("#")[0] != page and len(text) >= 8 \
                and not is_machine_url(href) and [text, href] not in out:
            out.append([text, href])
    return out[:80]


def text_matches(pattern: re.Pattern, text: str) -> bool:
    """only_text: the pattern is written without Polish letters, in lower case ("zbiorka … tarnow")."""
    return bool(pattern.search(unidecode(text).lower()))


def _html_links_feed(pages: list[tuple[str, str]], follow: str, selector: str | None = None):
    """News pages with no feed (format: html_links; `url` and its `pages`, as (address, html)) → feed entries:
    each link matching `follow` (and `selector`), with its headline and the card's picture (as media_content, so
    feed_picture takes it): diecezjatarnow's cards show the course's photo while its own page answers 404 (18.12.2026). The text is read
    from the article itself (fetch_full); a page with a bigger picture replaces a thumbnail (images.py: TINY)."""
    from types import SimpleNamespace

    pattern = re.compile(follow)
    entries: dict[str, dict] = {}
    for base, html in pages:
        for a in HTMLParser(html).css(selector or "a[href]"):
            href = absolutize(a.attributes.get("href"), base)
            if not href or not pattern.search(href):
                continue
            title = " ".join(a.text().split())
            pics = content_images(a.html, base)
            if href not in entries or (title and not entries[href]["title"]):  # a picture link has no headline
                entries[href] = {"title": title, "link": href, "summary": "",
                                 "media_content": entries.get(href, {}).get("media_content", [])}
            if pics and not entries[href]["media_content"]:
                entries[href]["media_content"] = [{"url": pics[0], "medium": "image"}]
    return SimpleNamespace(entries=list(entries.values()))


def _wp_json_feed(posts: list[dict], merged: bool = False):
    """WordPress REST posts → the subset of feedparser's shape this adapter reads. The posts may come from several
    searches (`pages`): each article once, the newest first."""
    from types import SimpleNamespace
    import time as _time

    entries = []
    seen: set[str] = set()
    for p in posts:
        if p.get("link"):
            if p["link"] in seen:
                continue
            seen.add(p["link"])
        try:
            ts = _time.strptime(p.get("date_gmt") or p.get("date"), "%Y-%m-%dT%H:%M:%S")
        except (TypeError, ValueError):
            ts = None
        entries.append({
            "title": (p.get("title") or {}).get("rendered"),
            "link": p.get("link"),
            "summary": (p.get("excerpt") or {}).get("rendered", ""),
            "content": [{"value": (p.get("content") or {}).get("rendered", "")[:8000]}],
            "published": p.get("date"),
            "published_parsed": ts,
        })
    if merged:  # one list keeps the order its address asks for
        entries.sort(key=lambda e: e["published_parsed"] or _time.gmtime(0), reverse=True)
    return SimpleNamespace(entries=entries)

