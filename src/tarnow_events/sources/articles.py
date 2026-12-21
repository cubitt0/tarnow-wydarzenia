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
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import documents, http
from ..htmltext import html_to_text

log = logging.getLogger(__name__)

AGAIN_DAYS = 3
KEEP_DAYS = 45
MAX_READS = 60  # pages read in one build per source; the rest in the next ones
MAX_CHARS = 6000
DOCUMENT_CHARS = 3000  # of each document the page links (documents.py), after the page's text
DOCUMENTS_PER_PAGE = 2


def read_articles(source_id: str, opts: dict, links: list[str], cache_dir: Path,
                  max_reads: int = MAX_READS) -> dict[str, str]:
    """{link: its page's own text} for these links, from the cache or read now (images.full_text "auto", or the
    source's article_selector). A page that could not be read is left out. max_reads: pages read now at most (the
    rest in the next builds)."""
    from ..images import full_text  # images imports the sources package
    from .base import document_links

    path = cache_dir / f"rss-full-{source_id}.json"  # the name since RSS first read articles (21.12.2026)
    try:
        store: dict[str, list] = json.loads(path.read_text())
    except (OSError, ValueError):
        store = {}
    now = time.time()
    links = list(dict.fromkeys(links))
    todo = [link for link in links
            if link not in store or (now - store[link][1] > AGAIN_DAYS * 86400 and not http._on_proxied_host(link))]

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
            return link, None
        if documents.kind(link, resp):  # the event's own link is a PDF or a sign-up form
            heading, text = documents.read(link, resp) or ("", "")
            return link, "\n\n".join(p for p in (heading, text) if p)[:MAX_CHARS]
        html = resp.text
        text = html_to_text(html, link, opts["article_selector"]) if opts.get("article_selector") \
            else full_text(html, "auto", link) or html_to_text(html, link)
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
            elif link in store:
                store[link][1] = now  # unreadable today: the text read before, asked again later
    store = {k: v for k, v in store.items() if now - v[1] < KEEP_DAYS * 86400}
    path.write_text(json.dumps(store, ensure_ascii=False))
    return {link: store[link][0] for link in links if link in store and store[link][0].strip()}
