"""Read the events' own pages once and take from them what the sources did not give us:
the picture (og:image & co.), a ticket-shop link (see tickets.py), and from the page's text the
start time of an "all-day" event and whether entry is free. A news listing often shows only the
article's lead ("Dziś spotkanie Mamoteki"); the hour and "Wstęp wolny" are in the article itself.
Text hints are used only when the page is about this one event: no other event links to it and its
heading shares a word with the event's title.

Runs after dedup, so each real-world event is looked up once. Results (including "nothing
found") are cached for 30 days. A picture that one site returns for 3+ different pages is its
logo or a default banner, not the event's poster, and is ignored for that site. The dated pages
of one repeated event (Tribe calendars: /wydarzenie/opowiesc-wigilijna-2/2026-12-11/) count as one page.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from unidecode import unidecode

import httpx

from . import http
from .dedup import link_key
from .geo import FAR_CITIES, canonical_town, known_place, norm_town, place_named, town_in_text, town_named
from .models import Event, SourceRef
from .pictures import embedded_ref, is_svg, logo_like, same_picture
from .sources.base import is_machine_url
from .sources.jsonld import extract_jsonld_events
from .tickets import STOP, choose_ticket, free_ticket, is_ticket_url, page_ticket_candidates, says_free
from .timeinfer import apply_time, eligible, time_candidates

log = logging.getLogger(__name__)

TTL = 30 * 86400
CHECK_EVERY = 20 * 3600  # a little under a day, so the daily build always re-checks
SKIP_HOSTS = {"www.facebook.com", "facebook.com", "api.lu.ma", "calendar.google.com"}
LOGO_REPEATS = 3
TINY = 500  # px, the longer side: a thumbnail, not a poster
_OCCURRENCE = re.compile(r"(?:-\d+)?(?:/\d{4}-\d{2}-\d{2})?/?$")


def event_key(page: str) -> str:
    """The page without its occurrence date and WordPress's "-2" slug suffix: every show of a
    repeated event (and its re-added copies) shares one poster, which is not the site's logo."""
    return _OCCURRENCE.sub("", page)  # query kept: ?id=5 and ?id=6 are different events


ARTICLE_TYPES = {"Article", "BlogPosting", "NewsArticle", "WebPage", "ImageObject"}
PAGE_VERSION = 6  # bump when page_image() learns something: pages read before are read again for a picture
# Bump when stated_place() learns something: the pages of events without a place are read again (2: "Gdzie:",
# a line of its own, coordinates, the "Kiedy i gdzie" paragraph - 10.12.2026).
PLACE_VERSION = 2
# A page read without a picture, its event to come, is read again after this (tarnow.pl adds an article's graphic
# hours after the text: a daily wait left the civil defence training without one, 10.12.2026).
NO_PICTURE_EVERY = 3 * 3600
# 5: a page that answers 404/410 is marked gone ("g") and the event links its source's listing instead.
# 6: a lightbox's thumbnail gives the full-size file it links to (UPGRADED_IN: their pictures are read again too).
UPGRADED_IN = 6


def tidy_gallery(ev: Event) -> None:
    """After the poster is settled: it is not repeated among the extra pictures, and an event with no
    poster of its own gets its listing's thumbnail, else the first of them."""
    if not ev.image:
        ev.image = ev.listing_image
    ev.images = [i for i in ev.images if not same_picture(i, ev.image, loose=True) and not logo_like(i)]
    if not ev.image and ev.images:
        ev.image = ev.images.pop(0)


def _jsonld_images(html: str) -> list[str]:
    """Pictures the page's structured data gives for itself: an article's image (SEO plugins put the post's
    picture there), the page's primary image."""
    tree = HTMLParser(html)
    found: list[str] = []

    def url_of(v) -> str | None:
        if isinstance(v, list):
            v = v[0] if v else None
        if isinstance(v, dict):
            v = v.get("url") or v.get("contentUrl")
        return v if isinstance(v, str) and v.strip() else None

    def walk(node) -> None:
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            if ({*t} if isinstance(t, list) else {t}) & ARTICLE_TYPES:
                for key in ("image", "primaryImageOfPage", "thumbnailUrl", "contentUrl"):
                    if (img := url_of(node.get(key))):
                        found.append(img)
            walk(node.get("@graph"))

    for script in tree.css('script[type="application/ld+json"]'):
        try:
            walk(json.loads(script.text() or ""))
        except ValueError:
            continue
    return found


def page_image(html: str, url: str) -> str | None:
    """The event's picture on its page: og:image & co., then the structured data's (an event's, then the
    article's), then WordPress's featured image, then the article's first real picture. Logo-like ones are
    passed over; an SVG only where the page names it as its picture (all but the last kind)."""
    tree = HTMLParser(html)
    declared: list[str] = []
    for sel, attr in (('meta[property="og:image"]', "content"), ('meta[property="og:image:url"]', "content"),
                      ('meta[name="twitter:image"]', "content"), ('link[rel="image_src"]', "href")):
        node = tree.css_first(sel)
        if node and (node.attributes.get(attr) or "").strip():
            declared.append(node.attributes[attr].strip())
    for ev in extract_jsonld_events(html):
        img = ev.get("image")
        if isinstance(img, list):
            img = img[0] if img else None
        if isinstance(img, dict):
            img = img.get("url")
        if isinstance(img, str) and img:
            declared.append(img)
    declared += _jsonld_images(html)
    # The post's featured image. Lists of other posts reuse the class (The Events Calendar's related events
    # on it.tarnow): only one on the page, not linking elsewhere, not in a sidebar or a related list.
    featured = [n for n in tree.css("img.wp-post-image") if _own(n, url)]
    if len(featured) == 1 and (src := _img_src(featured[0].attributes)):
        declared.append(src)
    found = [src for src, _ in _content_pictures(tree, url, limit=1)]
    pictures = [(urljoin(url, c), True) for c in declared] + [(urljoin(url, c), False) for c in found]
    return next((p for p, d in pictures if not logo_like(p, declared=d)), None)


def _content_pictures(tree, url: str, limit: int) -> list[tuple[str, str]]:
    """(picture, alt text) of the page's own content, in page order: no thumbnails, logos, linked-out ones."""
    out: list[tuple[str, str]] = []
    for node in tree.css("article img, main img, .entry-content img, .post img"):
        a = node.attributes
        src = _lightbox_target(node) or _img_src(a)
        # A thumbnail by its attributes or by the size the page shows it at (a cast list's 100 px headshots
        # of a full-size file: style="width:100px;height:auto" on teatr.tarnow.pl).
        small = any((a.get(d) or "").isdigit() and int(a[d]) < 150 for d in ("width", "height")) \
            or any(int(px) < 150 for px in _STYLE_PX.findall(a.get("style") or ""))
        # Elementor themes put SVG decorations before the post's picture (kultura.ciezkowice.pl).
        if src and not small and not logo_like(src) and _own(node, url) and src not in (s for s, _ in out):
            out.append((src, (a.get("alt") or "").strip()))
            if len(out) >= limit:
                break
    return out


_STYLE_PX = re.compile(r"(?:^|;)\s*(?:max-)?(?:width|height)\s*:\s*(\d+)px", re.I)


def page_pictures(html: str, url: str, limit: int = 15) -> list[list[str]]:
    """The page's content pictures with their alt texts, for a page that shows several events' posters
    (an organiser's front page an "event website" field leads to): see matching_picture()."""
    return [[urljoin(url, src), alt] for src, alt in _content_pictures(HTMLParser(html), url, limit)]


def matching_picture(ev: Event, pictures: list[list[str]]) -> str | None:
    """The picture whose file name or alt text names this event ("2026-Koncerty-Mikolajkowe-plakat.jpg"
    for "Koncerty Mikołajkowe"): two of the title's words, or its only one. The first best one wins
    (front pages put the newest first)."""
    want = _stems(ev.title)
    if not want:
        return None
    best, score = None, 0
    for src, alt in pictures:
        name = unquote(urlparse(src).path.rsplit("/", 1)[-1])
        s = len(want & _stems(f"{name} {alt}"))
        if s > score:
            best, score = src, s
    return best if score >= min(2, len(want)) else None


_NOT_OWN = re.compile(r"sidebar|widget-area|related|polecane|podobne|similar|cookie|breadcrumb|comment|komentarz", re.I)
_MEDIA_LINK = re.compile(r"\.(?:jpe?g|png|webp|gif|avif|svg)(?:$|\?)", re.I)


def _own(node, page: str) -> bool:
    """A picture of the page's own content: not inside a link to another page (a lightbox's link to the
    picture's file is fine), a sidebar or a related list. Not TEXT_CHROME: Elementor calls every block a widget."""
    n = node.parent
    while n is not None and n.tag not in ("body", "html"):
        a = n.attributes
        href = (a.get("href") or "").strip() if n.tag == "a" else ""
        if href and not href.startswith("#") and not _MEDIA_LINK.search(href) \
                and urljoin(page, href).rstrip("/") != page.rstrip("/"):
            return False
        if _NOT_OWN.search(f'{a.get("class") or ""} {a.get("id") or ""}') or n.tag in ("aside", "nav", "footer"):
            return False
        n = n.parent
    return True


def _lightbox_target(node) -> str | None:
    """The full-size file a picture's lightbox opens: gminaradlow.pl shows a 135 px thumbnail
    (zasoby/mini/newsy/x….jpg) inside <a href="zasoby/newsy/plakat.jpg">."""
    n = node.parent
    while n is not None and n.tag not in ("body", "html"):
        if n.tag == "a":
            href = (n.attributes.get("href") or "").strip()
            return href if _MEDIA_LINK.search(href) and not is_svg(href) else None
        n = n.parent
    return None


def _img_src(a: dict) -> str | None:
    """An <img>'s picture; lazy-loading themes keep it in data-src and a data: placeholder in src. A poster
    pasted in as inline data is "#obraz-<hash>" (pictures.embedded_ref), joined to the page's address by the caller."""
    src = next((s for k in ("data-src", "data-lazy-src", "src") if (s := (a.get(k) or "").strip())), None)
    return embedded_ref(src) if src and src.startswith("data:") else src


# Not the page's own content: menus, sidebars with other articles, cookie bars.
TEXT_DROP = "script, style, noscript, svg, iframe, form, nav, footer, header, aside, template"
TEXT_CHROME = re.compile(r"sidebar|widget|cookie|breadcrumb|related|polecane|social|menu|comment|komentarz", re.I)


def page_text(html: str) -> tuple[str, str]:
    """(heading, main text) of an event's page, without menus and sidebars."""
    tree = HTMLParser(html)
    heading = ""
    for sel, attr in (('meta[property="og:title"]', "content"), ("h1", None), ("title", None)):
        node = tree.css_first(sel)
        heading = (node.attributes.get(attr) or "") if (node and attr) else (node.text() if node else "")
        if heading.strip():
            break
    for n in tree.css(TEXT_DROP):
        n.decompose()
    for n in reversed(tree.css("[class], [id]")):  # innermost first: no touching a removed node's children
        attrs = n.attributes
        if n.tag not in ("html", "body", "main", "article") and \
                TEXT_CHROME.search(f"{attrs.get('class') or ''} {attrs.get('id') or ''}"):
            n.decompose()
    root = tree.body or tree.root
    return " ".join(heading.split()), " ".join((root.text(separator=" ") if root else "").split())


def page_hints(html: str) -> dict:
    """Cache fields: h = start times the page states (cued ones only), f = says entry is free, n = heading,
    p = the place it states under a label ([name, address, town], stated_place())."""
    heading, text = page_text(html)
    return {"h": time_candidates(text, bare=False), "f": says_free(text), "n": heading[:200],
            "p": stated_place(html)}


# The place an event's page names under a label, for events whose source names none: the diocese's listing
# gives only the course's title, its page says "Miejsce rozpoczęcia wydarzenia: Oratorium św. Kingi,
# pl. św. Kingi 9, 32-700 Bochnia". Only a paragraph or list item that starts with the label counts.
_PLACE_LABEL = re.compile(r"^(?:miejsce(?:\s+(?:rozpocz\w*|spotka\w*|zbiórki|wydarzenia|imprezy|kursu|zajęć))*"
                          r"|lokalizacja|gdzie)\s*:\s*(.+)$", re.I)
_STREET = re.compile(r"^(?:ul|al|pl|os|plac|aleja|aleje|osiedle|rynek)\b\.?|\d", re.I)
_POSTAL = re.compile(r"\b\d{2}-\d{3}\s+(.+)$")


def parse_place(value: str) -> list[str | None] | None:
    """"Oratorium św. Kingi, pl. św. Kingi 9, 32-700 Bochnia" → [name, address, town]; None for no place."""
    value = " ".join(value.split()).strip(" .;")
    if not 3 <= len(value) <= 160:
        return None
    town = None
    m = _POSTAL.search(value)
    if m:
        town, value = m.group(1).strip(" ,."), value[:m.start()].strip(" ,")
    town = town or town_in_text(value)
    parts = [p.strip() for p in value.split(",") if p.strip()]
    address = next((p for p in parts if _STREET.search(p)), None)
    names = [p for p in parts if p != address and norm_town(p) != norm_town(town)]
    if not (names or address):
        return None
    return [names[0] if names else None, address, canonical_town(town)]


_BR = re.compile(r"<br\s*/?>", re.I)
# "Miejsce: FFw Tarnow (współrzędne: 53.778, 12.016)": Tarnow in Mecklenburg, 650 km away (wrotatarnowa, 12.2026).
_COORDS = re.compile(r"\(?\s*(?:współrzędne|wspolrzedne|gps)\s*:?\s*(-?\d{1,2}\.\d+)\s*[,;]\s*(-?\d{1,3}\.\d+)\s*\)?", re.I)


def _labelled_place(line: str) -> list | None:
    m = _PLACE_LABEL.match(line)
    if not m:
        return None
    value = m.group(1)
    c = _COORDS.search(value)
    if c:
        value = (value[:c.start()] + value[c.end():]).strip()
    place = parse_place(value) if value else None
    if c:
        return [*(place or [None, None, None]), float(c.group(1)), float(c.group(2))]
    return place


def stated_place(html: str) -> list | None:
    """[name, address, town] (+ [lat, lon] when the page gives coordinates) the page states: under a label
    ("Miejsce:", "Gdzie:"), on its own line or paragraph; else in the paragraph after a "Kiedy i gdzie…?"
    heading, when that names a known Tarnów place ("w Sali Lustrzanej w Tarnowie") or a far city ("w hali AGH
    w Krakowie": the event is not ours, and goes)."""
    tree = HTMLParser(html)
    for node in tree.css("p, li, dd, td"):
        for part in _BR.split(node.html or ""):
            line = " ".join(HTMLParser(part).text(separator=" ").split())
            if line and (place := _labelled_place(line)):
                return place
    for head in tree.css("h2, h3, h4"):
        if "gdzie" not in head.text().lower():
            continue
        para = head.next
        while para is not None and para.tag not in ("p", "h2", "h3", "h4"):
            para = para.next
        if para is None or para.tag != "p":
            continue
        text = " ".join(para.text(separator=" ").split())
        if name := place_named(text):
            hit = known_place(name)
            return [name, hit[1] if hit else None, "Tarnów"]
        if (town := town_named(text)) in FAR_CITIES:
            return [None, None, town]
    return None


# Full description from an event's page, for sources that send only its start (sources.yaml: full_text).
FULL_TEXT_MAX = 4000      # kept in the cache; the page shows up to pipeline.DESC_CHARS
FULL_TEXT_WANTED = 1000   # a description shorter than this (or cut, "…") is completed from the page
_FOOTER = re.compile(r"\s*(Also )?check out other .*$", re.I | re.S)  # allevents.in's appended links
_CUT_MARK = re.compile(r"(\.\.\.|…|\[(…|\.\.\.)\])\s*$")


def full_text(html: str, spec) -> str | None:
    """The description block of an event page. spec: a CSS selector, or {selector, drop: CSS of blocks to
    remove (reviews), min_paragraph: shorter <p> are labels ("Czas trwania: 60 min", cast names), not prose,
    skip: regex of paragraphs to leave out (a long price list)}."""
    spec = {"selector": spec} if isinstance(spec, str) else spec
    node = HTMLParser(html).css_first(spec["selector"])
    if node is None:
        return None
    for n in node.css(", ".join(filter(None, ["script, style, noscript, svg, iframe, form", spec.get("drop")]))):
        n.decompose()
    tidy = lambda t: " ".join((t or "").split())
    min_len = int(spec.get("min_paragraph", 0))
    if min_len:  # prose paragraphs only
        skip = re.compile(spec["skip"], re.I) if spec.get("skip") else None
        text = "\n\n".join(t for t in (tidy(p.text(separator=" ")) for p in node.css("p"))
                           if len(t) >= min_len and not (skip and skip.search(t)))
    else:  # the whole block (text may sit outside <p>, split by <br>), with its paragraph and line breaks
        raw = re.sub(r"(?i)<br\s*/?>", "\n", node.html or "")
        raw = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n\n", raw)
        lines = [tidy(line) for line in (HTMLParser(raw).body or HTMLParser(raw).root).text(separator="").split("\n")]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    text = _FOOTER.sub("", text).strip()
    return text[:FULL_TEXT_MAX] or None


def wants_full_text(ev: Event) -> bool:
    d = (ev.description or "").strip()
    return not ev.cancelled and (len(d) < FULL_TEXT_WANTED or bool(_CUT_MARK.search(d)))


def _stems(title: str) -> set[str]:
    # Five-letter stems, so "Mamoteki" in the title matches "Mamoteka" on the page.
    return {w[:5] for w in re.findall(r"[a-z0-9]+", unidecode(title).lower()) if len(w) >= 5 and w not in STOP}


def about(ev: Event, heading: str | None) -> bool:
    return bool(heading) and bool(_stems(ev.title) & _stems(heading))


def drop_dead_links(ev: Event, dead: set[str], homes: dict[str, str]) -> bool:
    """An event page that is gone (the diocese's listing still links courses it removed) is not shown: the
    event keeps its other links, or, with none left, links its source's listing page. True if changed."""
    refs = ev.all_sources()
    if not any(r.url in dead for r in refs):
        return False
    new = [r for r in refs if r.url not in dead]
    if not new:
        for r in refs:
            home = homes.get(r.source_id)
            ref = SourceRef(r.source_id, r.source_name, home) if home else r
            if all(link_key(ref.url) != link_key(x.url) for x in new):
                new.append(ref)
    ev.sources, ev.source = new, new[0]
    return True


def enrich_images(events: list[Event], cache_dir: Path, listing_urls: set[str], max_fetches: int = 250,
                  max_checks: int = 400, full_text: dict | None = None, homes: dict[str, str] | None = None) -> dict:
    """Fill ev.image and ev.tickets from the events' pages, and complete cut descriptions of the sources in
    full_text ({source id: spec of full_text()}). Links to pages that are gone are replaced (drop_dead_links;
    homes: {source id: its listing page}).
    Cache entry: {i: image, t: fetched at, k: ticket links, v: image last seen alive, d: full description,
    g: the page answered 404/410}."""
    full_text = full_text or {}
    path = cache_dir / "images.json"
    try:
        raw: dict = json.loads(path.read_text())
    except (OSError, ValueError):
        raw = {}
    # Entries written before ticket links were read are [image, time]: their pages get one more look.
    cache: dict[str, dict] = {k: (v if isinstance(v, dict) else {"i": v[0], "t": v[1]}) for k, v in raw.items()}
    now = time.time()

    # Which image does each site hand out for many different pages? That one is the logo.
    per_host: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for page, entry in cache.items():
        if entry.get("i"):
            per_host[urlparse(page).hostname or ""][entry["i"]].add(event_key(page))

    def is_logo(page: str, img: str) -> bool:
        return len(per_host[urlparse(page).hostname or ""][img]) >= LOGO_REPEATS

    def readable(page: str) -> bool:
        host = urlparse(page).hostname or ""
        # Evenea is a ticket shop, but its /wydarzenie/ page is the event's own: the hour its listing lacks.
        own_page = host.removeprefix("www.") == "evenea.pl" and urlparse(page).path.startswith("/wydarzenie/")
        return page.startswith("http") and host not in SKIP_HOSTS and page not in listing_urls \
            and not is_machine_url(page) and (own_page or not is_ticket_url(page)) \
            and not http.is_short_link(page)  # kept unresolved because the shortener blocks scripts

    free = 0
    for ev in events:
        if not ev.tickets:
            ev.tickets = free_ticket(ev)
            free += bool(ev.tickets)

    # Sizes of the pictures copied before (mirror.py's index): a source's picture under TINY px on its longer side
    # (Radłów's 135 px thumbnail; its article has the 707×1000 poster) is replaced by its page's, when it has one.
    try:
        copied = json.loads((cache_dir / "img" / "index.json").read_text()).get("urls", {})
    except (OSError, ValueError):
        copied = {}

    def tiny(img: str | None) -> bool:
        size = (copied.get(img or "") or {}).get("size")
        return bool(size) and max(size) < TINY

    def wants(ev: Event) -> tuple[bool, bool]:
        # A source's own picture can be the organiser's logo too (Bilety24: sokol-kino-mck-logotyp.png).
        need_img = not ev.image or logo_like(ev.image, declared=True) or is_logo(ev.source.url, ev.image) \
            or tiny(ev.image)
        return need_img, not ev.tickets and not ev.cancelled

    def wants_text(ev: Event) -> bool:
        return not ev.cancelled and (eligible(ev) or not ev.price)

    def wants_place(ev: Event) -> bool:  # the source named no place: the pin is its town's centre
        return not (ev.location_name or ev.address or ev.venue)

    # A page several events link to (a daily digest, a programme) cannot tell whose time it states.
    linked: dict[str, int] = defaultdict(int)
    for ev in events:
        for page in {ref.url for ref in ev.all_sources()}:
            linked[page] += 1

    # Sites rename re-uploaded pictures (BWA adds a new hash), so a cached URL can start to 404
    # within the 30 days. Check the pictures in use once a day; a dead one sends its page to be re-read.
    to_check: dict[str, list[str]] = defaultdict(list)
    for ev in events:
        if not wants(ev)[0]:
            continue
        for ref in ev.all_sources():
            entry = cache.get(ref.url)
            if entry and entry.get("i") and readable(ref.url) and now - entry.get("v", entry["t"]) > CHECK_EVERY:
                to_check[entry["i"]].append(ref.url)
    checks = list(to_check)[:max_checks]
    dead_images = 0
    with ThreadPoolExecutor(8) as pool:
        for img, dead in zip(checks, pool.map(http.gone, checks)):
            dead_images += dead
            for page in to_check[img]:
                if dead:  # forget the picture and re-read the page in this run
                    cache[page].update(i=None, t=0)
                    per_host[urlparse(page).hostname or ""][img].discard(event_key(page))
                else:
                    cache[page]["v"] = now

    # Pages to (re)read, in event order, up to the per-run cap; the rest wait for the next runs.
    todo: list[str] = []
    # Pages whose picture was found before a lightbox's thumbnail led to its full-size file: read again after
    # the pages that must be, in the cap's room left. Not through the proxy: its requests are counted per month.
    upgrade: list[str] = []
    for ev in events:
        need_img, need_tk = wants(ev)
        need_text = wants_text(ev)
        need_place = wants_place(ev)
        if not (need_img or need_tk or need_text or need_place):
            continue
        for ref in ev.all_sources():
            page = ref.url
            if not readable(page) or page in todo:
                continue
            entry = cache.get(page)
            # Entries from before text hints were read have no "h": their pages get one more look. A page read with
            # no picture is read again daily while its event is to come (tarnow.pl adds an article's graphic
            # later, 12.12.2026); not on the tablet's list, which stays short.
            if entry is None or now - entry["t"] > TTL or (need_tk and "k" not in entry) \
                    or (need_text and "h" not in entry and linked[page] == 1) \
                    or (need_place and entry.get("pl", 1) < PLACE_VERSION and linked[page] == 1) \
                    or (need_img and entry.get("pv", 1) < PAGE_VERSION  # read before page_image() improved,
                        and (not entry.get("i") or logo_like(entry["i"], declared=True) or is_logo(page, entry["i"]))) \
                    or (need_img and not entry.get("i") and not entry.get("g") and now - entry["t"] > NO_PICTURE_EVERY
                        and ev.start.timestamp() > now and not http._on_proxied_host(page)):
                if len(todo) < max_fetches:
                    todo.append(page)
            elif need_img and entry.get("i") and entry.get("pv", 1) < UPGRADED_IN \
                    and not http._on_proxied_host(page) and page not in upgrade:
                upgrade.append(page)

    # Pages with a full description to take (ticket shops' pages too: there it is the event's own text).
    desc_spec: dict[str, object] = {}
    for ev in events:
        if not wants_full_text(ev):
            continue
        for ref in ev.all_sources():
            page = ref.url or ""
            host = urlparse(page).hostname or ""
            if ref.source_id in full_text and page.startswith("http") and host not in SKIP_HOSTS \
                    and page not in listing_urls and not is_machine_url(page) \
                    and not http.is_short_link(page):  # a play's page serves every show
                desc_spec[page] = full_text[ref.source_id]
                entry = cache.get(page)
                if (entry is None or now - entry["t"] > TTL or "d" not in entry) and page not in todo \
                        and len(todo) < max_fetches:
                    todo.append(page)

    todo += [page for page in upgrade if page not in todo][:max(0, max_fetches - len(todo))]

    def read(page: str) -> tuple[str, dict]:
        try:
            html = http.get(page, retries=0).text
            several = page_pictures(html, page)  # kept only where there is a choice to make
            desc = {"d": full_text_of(html, desc_spec[page])} if page in desc_spec else {}
            return page, {"i": page_image(html, page), "t": now, "k": page_ticket_candidates(html, page),
                          "pv": PAGE_VERSION, "pl": PLACE_VERSION, **page_hints(html), **desc, **({"c": several} if len(several) > 1 else {})}
        except Exception as e:
            if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (404, 410) \
                    and not http._on_proxied_host(page):
                log.info("images: %s is gone (%s)", page, e.response.status_code)
                return page, {"i": None, "t": now, "k": [], "pv": PAGE_VERSION, "g": 1}
            # Sites that refuse GitHub's IPs (proxied sources) land here: their pictures must come from the feed.
            log.info("images: cannot read %s: %s", page, e)
            old = cache.get(page, {})
            return page, {"i": old.get("i"), "t": now, "k": old.get("k", []), "pv": PAGE_VERSION,
                          **{k: old[k] for k in ("h", "f", "n", "c", "d", "p", "pl") if k in old}}

    with ThreadPoolExecutor(8) as pool:
        for page, entry in pool.map(read, todo):
            cache[page] = entry
            if entry["i"]:
                per_host[urlparse(page).hostname or ""][entry["i"]].add(event_key(page))

    dead = {page for page, entry in cache.items() if entry.get("g")}
    dead_links = sum(drop_dead_links(ev, dead, homes or {}) for ev in events)

    filled = found = timed = free_entry = placed = 0
    for ev in events:
        need_img, need_tk = wants(ev)
        need_place = wants_place(ev)
        small = ev.image if need_img and tiny(ev.image) else None  # kept when the page has nothing else
        if need_img:
            ev.image = None
        for ref in ev.all_sources():
            entry = cache.get(ref.url)
            if not entry or not readable(ref.url):
                continue
            # A page that is not about this event (the organiser's front page a short link led to) shows
            # several posters: the one named like the event, not simply the first (another concert's).
            named = matching_picture(ev, entry["c"]) if need_img and not ev.image and entry.get("c") \
                and not about(ev, entry.get("n")) else None
            if named:
                ev.image = named
                filled += 1
            elif need_img and not ev.image and entry.get("i") and not is_logo(ref.url, entry["i"]) \
                    and not logo_like(entry["i"], declared=True):
                ev.image = entry["i"]
                filled += 1
            if need_tk and not ev.tickets and entry.get("k"):
                ev.tickets = choose_ticket(ev, entry["k"])
                found += bool(ev.tickets)
            if linked[ref.url] == 1 and about(ev, entry.get("n")):
                if eligible(ev) and len(entry.get("h") or []) == 1:
                    timed += apply_time(ev, entry["h"][0])
                if not ev.price and entry.get("f") and not ev.tickets:
                    ev.price = "Wstęp wolny"
                    free_entry += 1
                if need_place and entry.get("p"):
                    # Located again by the pipeline (lat/lon cleared, or the page's own coordinates), in the page's
                    # town if it names one; too far, it goes.
                    name, address, town, *point = entry["p"]
                    ev.location_name, ev.address, ev.town = name or ev.location_name, address, town or ev.town
                    ev.lat, ev.lon = point if len(point) == 2 else (None, None)
                    need_place = False
                    placed += 1
        if small and not ev.image:  # the page had no picture of its own: the thumbnail stays
            ev.image = small
    # Cut descriptions completed from the event's own page, when that page is about this event and says more.
    completed = 0
    for ev in events:
        if not wants_full_text(ev):
            continue
        for ref in ev.all_sources():
            entry = cache.get(ref.url or "")
            text = entry.get("d") if entry and ref.url in desc_spec else None
            if text and about(ev, entry.get("n") or ev.title) and len(text) > len((ev.description or "").strip()) + 40:
                ev.description = text
                completed += 1
                break
    path.write_text(json.dumps(cache))
    return {"image_pages_fetched": len(todo), "images_filled": filled, "dead_images": dead_images,
            "descriptions_from_pages": completed, "dead_links": dead_links,
            "tickets_from_sources": free, "tickets_from_pages": found, "times_from_pages": timed,
            "free_from_pages": free_entry, "places_from_pages": placed}


full_text_of = full_text  # enrich_images() has a parameter of that name
