"""The text of events' own pages, for the AI to extract from: the article, never a feed's or a listing's teaser
(user, 21.12.2026: GCKiB Skrzyszów's feed gave two lines; the hall, the hours and the price were in the article).

Read once and kept for KEEP_DAYS, read again after AGAIN_DAYS (an organiser adds the hall or the hours later).
A proxied site's page only from the proxy's copy: nothing is asked of it live, and a page it has no copy of goes on
its next list (http.from_proxy).
A PDF or a sign-up form is read as the document it is (documents.py), and the documents a page links for the event's
details (a timetable in a PDF) are read with it: their text follows the page's."""

from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import documents, http
from ..htmltext import html_to_text

log = logging.getLogger(__name__)

AGAIN_DAYS = 3
GONE_AGAIN_DAYS = 1  # a page that answered 404/410, its event still announced: the site may bring it back
KEEP_DAYS = 45
MAX_READS = 60  # pages read in one build per source; the rest in the next ones
MAX_CHARS = 6000
DOCUMENT_CHARS = 3000  # of each document the page links (documents.py), after the page's text
DOCUMENTS_PER_PAGE = 2
PLACE_LABEL = "Miejsce: "  # the line place_box puts before a page's text
_POSTAL_LINE = re.compile(r"\b\d{2}-\d{3}\s+[A-ZĄĆĘŁŃÓŚŹŻ]")
_BOX_LINES = 15  # after the heading


def place_box(html: str, link: str, text: str) -> str | None:
    """The place a page gives in a box between its heading and its article ("Centrum Sztuki Galeria EL", "ul.
    Kuśnierska 6, 82-300 Elbląg"): the article's block leaves it out, and the AI, told no other place, gave the
    organiser's own (an exhibition in Elbląg shown in Tarnów, 30.12.2026). Known by its postal code; None when the
    page has no such line there, or the article says it itself."""
    heading = HTMLParser(html).css_first("main h1, article h1, h1")
    title = " ".join(heading.text().split()) if heading else ""
    if not title:
        return None
    lines = [s for line in html_to_text(html, link).split("\n") if (s := " ".join(line.split()).strip("#* "))]
    at = next((i for i, line in enumerate(lines) if line == title), None)
    if at is None:
        return None
    start = " ".join(text.split())[:60]
    before = None
    for line in lines[at + 1:at + 1 + _BOX_LINES]:
        if len(line) > 200 or (start and line.startswith(start)):
            return None  # the article has begun
        if _POSTAL_LINE.search(line):
            if line in text:
                return None
            named = before if before and len(before) <= 100 and not before.endswith(":") and not re.search(r"\d{4}", before) else None
            return ", ".join(p for p in (named, line) if p)
        before = line
    return None


def forget_articles(source_id: str, cache_dir: Path) -> int:
    """Have this source's articles read again at its next fetch (run --forget pages). Their texts stay until then: a
    page that cannot be read today keeps the one it had."""
    path = cache_dir / f"rss-full-{source_id}.json"
    try:
        store = json.loads(path.read_text())
    except (OSError, ValueError):
        return 0
    due = time.time() - (AGAIN_DAYS + 1) * 86400
    for entry in store.values():
        entry[1] = min(entry[1], due)
    path.write_text(json.dumps(store, ensure_ascii=False))
    return len(store)


def read_articles(source_id: str, opts: dict, links: list[str], cache_dir: Path,
                  max_reads: int = MAX_READS, current: set[str] | None = None) -> dict[str, str]:
    """{link: its page's own text} for these links, from the cache or read now (images.full_text "auto", or the
    source's article_selector). A page that could not be read is left out. max_reads: pages read now at most (the
    rest in the next builds). current: the links still announced or to come (None: all); any other page that is gone
    (404/410) is not asked for again: 54 of them were, in every build (27.12.2026)."""
    from ..images import full_text  # images imports the sources package
    from .base import document_links

    path = cache_dir / f"rss-full-{source_id}.json"  # the name since RSS first read articles (21.12.2026)
    try:
        store: dict[str, list] = json.loads(path.read_text())
    except (OSError, ValueError):
        store = {}
    now = time.time()
    links = list(dict.fromkeys(links))

    def due(link: str) -> bool:
        if link not in store:
            return True
        if http._on_proxied_host(link):
            return False
        gone = len(store[link]) > 2  # [text read before or "", when, 1]
        if gone and current is not None and link not in current:
            return False
        return now - store[link][1] > (GONE_AGAIN_DAYS if gone else AGAIN_DAYS) * 86400
    todo = [link for link in links if due(link)]
    missing: set[str] = set()

    def fetch(link: str):
        if http._on_proxied_host(link):
            return http.from_proxy(link, render=False)
        return http.get(link, insecure=bool(opts.get("insecure_tls")))

    def read(link: str) -> tuple[str, str | None]:
        try:
            resp = fetch(link)
            if resp is None:
                return link, None
        except Exception as e:  # noqa: BLE001
            log.info("%s: page %s not read: %s", source_id, link, e)
            if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (404, 410):
                missing.add(link)
            return link, None
        if documents.kind(link, resp):  # the event's own link is a PDF or a sign-up form
            heading, text = documents.read(link, resp) or ("", "")
            return link, "\n\n".join(p for p in (heading, text) if p)[:MAX_CHARS]
        html = resp.text
        text = html_to_text(html, link, opts["article_selector"]) if opts.get("article_selector") \
            else full_text(html, "auto", link) or html_to_text(html, link)
        if text and not opts.get("article_selector") and (box := place_box(html, link, text)):
            text = f"{PLACE_LABEL}{box}\n\n{text}"
        text = (text or "")[:MAX_CHARS]
        # The documents it links for the details, read with it: a timetable's hours and place only in its PDF
        for doc in document_links(text, link)[:DOCUMENTS_PER_PAGE]:
            try:
                got = documents.read(doc, resp) if (resp := fetch(doc)) is not None else None
            except Exception as e:  # noqa: BLE001 - the page's text without it
                log.info("%s: document %s not read: %s", source_id, doc, e)
                continue
            if got and got[1]:
                text += f"\n\n[{documents.label(doc)}]\n{got[1][:DOCUMENT_CHARS]}"
        return link, text

    with ThreadPoolExecutor(4) as pool:
        for link, text in pool.map(read, todo[:max_reads]):
            if text is not None:
                store[link] = [text, now]
            elif link in missing:
                store[link] = [store[link][0] if link in store else "", now, 1]
            elif link in store:
                store[link][1] = now  # unreadable today: the text read before, asked again later
    store = {k: v for k, v in store.items() if now - v[1] < KEEP_DAYS * 86400}
    path.write_text(json.dumps(store, ensure_ascii=False))
    return {link: store[link][0] for link in links if link in store and store[link][0].strip()}
