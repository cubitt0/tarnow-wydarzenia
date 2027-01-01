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
from datetime import datetime
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from unidecode import unidecode

import httpx

from . import contest, documents, http
from .categorize import TRIPS, is_contest
from .dedup import link_key
from .mdtext import CONTACT
from .geo import FAR_CITIES, canonical_town, distance_from_tarnow, known_place, norm_town, place_named, town_in_text, town_named
from .models import Event, SourceRef
from .pictures import MAX_IMAGES, embedded_ref, img_attr, is_svg, logo_like, named_after, same_picture, unwrap_resizer
from .sources.base import document_links, is_machine_url, untrack
from .sources.jsonld import extract_jsonld_events
from .tickets import SHOPS_VERSION, STOP, choose_ticket, free_ticket, is_ticket_url, page_ticket_candidates, says_free
from .timeinfer import apply_time, departure_time, eligible, time_candidates

log = logging.getLogger(__name__)

TTL = 30 * 86400
CHECK_EVERY = 20 * 3600  # a little under a day, so the daily build always re-checks
SKIP_HOSTS = {"www.facebook.com", "facebook.com", "api.lu.ma", "calendar.google.com"}
LOGO_REPEATS = 3
TINY = 500  # px, the longer side: a thumbnail, not a poster
CROPPED_THUMB = re.compile(r"/thumb_\d+_\d+_\d+_\d+_\d+_crop\.\w+$", re.I)
_OCCURRENCE = re.compile(r"(?:-\d+)?(?:/\d{4}-\d{2}-\d{2})?/?$")


def event_key(page: str) -> str:
    """The page without its occurrence date and WordPress's "-2" slug suffix: every show of a
    repeated event (and its re-added copies) shares one poster, which is not the site's logo."""
    return _OCCURRENCE.sub("", page)  # query kept: ?id=5 and ?id=6 are different events


ARTICLE_TYPES = {"Article", "BlogPosting", "NewsArticle", "WebPage", "ImageObject"}
PAGE_VERSION = 8  # bump when page_image() learns something: pages read before are read again for a picture
# 7: "i2", the page's own content picture, for a page whose og:image is the site's (honorata.pl's og-honorata.jpg on
#    every course page, the course's photo beside it)
# 8: content pictures in .main-content too (the Salient theme has no <article>/<main>: a course page's photo)
# Bump when stated_place() learns something: the pages of events without a place are read again (2: "Gdzie:",
# a line of its own, coordinates, the "Kiedy i gdzie" paragraph - 10.12.2026).
PLACE_VERSION = 2
# A page read without a picture, its event to come, is read again after this (a site may add an article's graphic
# hours after the text: a daily wait left an event without one).
NO_PICTURE_EVERY = 3 * 3600
# A page read without a description, its event to come, is read again after this: Centrum Sztuki Mościce puts up an
# event's page with its date and poster first and its text days later; read on its first day, seven of its events kept
# only their titles for the cache's 30 days (20.12.2026).
NO_TEXT_EVERY = 20 * 3600
# 5: a page that answers 404/410 is marked gone ("g") and the event links its source's listing instead.
# 6: a lightbox's thumbnail gives the full-size file it links to (UPGRADED_IN: their pictures are read again too).
UPGRADED_IN = 6


def tidy_gallery(ev: Event) -> None:
    """After the poster is settled: it is not repeated among the extra pictures, and an event with no
    poster of its own gets its listing's thumbnail, else the first of them."""
    if not ev.image and not (ev.listing_image and logo_like(ev.listing_image, declared=True)):
        ev.image = ev.listing_image  # not a site's stand-in for "no picture" (a listing card's placeholder.webp)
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
    content = [urljoin(url, src) for src, _ in _content_pictures(tree, url, limit=8)]
    found = content[:1] or (article_pictures(html, url)[:1] if is_fragment(html) else [])
    declared = [_uncropped(urljoin(url, d), content) for d in declared]
    pictures = [(urljoin(url, c), True) for c in declared] + [(urljoin(url, c), False) for c in found]
    chosen = next((p for p, d in pictures if not logo_like(p, declared=d, pages=[url])), None)
    return _full_twin(chosen, html, url) if chosen else None


def _kept_from(old: dict, new: dict, page: str) -> dict:
    """A page read again keeps what the read before found when this one found it gone: a site answering a build with
    another page (a bot check, an error page with "200 OK") took the picture and the text of every PTTK trip, 24 of
    them, until each was read again (21.12.2026). An article rarely loses its picture or most of its text."""
    out = dict(new)
    if new.get("doc"):  # read before as a page: a form's screenshot and Google's footer are nothing to keep
        return out
    if old.get("i") and not new.get("i"):
        out.update({k: old[k] for k in ("i", "i2", "x", "c") if k in old})
        log.info("images: %s shows no picture now: the one read before stays", page)
    if len((old.get("d") or "").strip()) > 2 * len((new.get("d") or "").strip()) and old.get("d"):
        out.update({k: old[k] for k in ("d", "dv") if k in old})
        log.info("images: %s has less than half its text now: the text read before stays", page)
    return out


# A resized copy's folder: powiatbrzeski.pl's /News/thumbnailS/x.jpg (260 px) for /News/x.jpg (3401 px).
_THUMB_DIR = re.compile(r"/(?:thumbnails?[a-z]?|thumbs?|mini|small|miniatur[a-z]*)/", re.I)
_REFS = re.compile(r"""(?:src|href|content|data-[\w-]+)\s*=\s*["']([^"'\s]+)""", re.I)


def _full_twin(pic: str, html: str, url: str) -> str:
    """The full-size file of a picture in a thumbnail folder, when the page itself refers to it (a carousel or a
    lightbox its script opens, no <a> around the thumbnail): powiatbrzeski.pl's article showed its 260 px copy
    floating by the text, the carousel it opens has the 3401 px one (21.12.2026)."""
    if not _THUMB_DIR.search(urlparse(pic).path):
        return pic
    full = urlparse(_THUMB_DIR.sub("/", pic, count=1))
    for m in _REFS.finditer(html):
        ref = urlparse(urljoin(url, m[1]))
        if ref.path == full.path and ref.netloc == full.netloc:
            return ref.geturl()
    return pic


# A resized copy's suffix (WordPress: plakat-1024x683.jpg, plakat-1200x630.jpg).
_SIZED = re.compile(r"-\d{2,4}x\d{2,4}$")


def _stem(url: str) -> str:
    name = unquote(urlparse(url).path.rsplit("/", 1)[-1]).lower()
    return name.rsplit(".", 1)[0] if "." in name else name


def _uncropped(declared: str, content: list[str]) -> str:
    """The article's own copy of the page's declared picture, when the declared one is a social crop of it: a gmina's
    og:image was its carol contest's poster cut to 1200×630, the poster whole in the article (ugdebica.pl,
    21.12.2026). The same file name, but the article's copy is no resized one (WordPress's og:image "x.jpg" stays
    itself beside the text's "x-1024x683.jpg"; its "x-1200x630.jpg" gives way to the text's "x.jpg")."""
    base = _SIZED.sub("", _stem(declared))
    for c in content:
        stem = _stem(c)
        if c != declared and stem == base and not _SIZED.search(stem) and len(base) >= 6:
            return c
    return declared


def is_fragment(html: str) -> bool:
    """A piece of a page, not a page: no <html> or <body> (a popup's content, penderecki-center.pl/news/ID)."""
    head = html[:2000].lower()
    return "<html" not in head and "<body" not in head


def _content_pictures(tree, url: str, limit: int) -> list[tuple[str, str]]:
    """(picture, alt text) of the page's own content, in page order: no thumbnails, logos, linked-out ones."""
    out: list[tuple[str, str]] = []
    # .main-content: the Salient theme's content box, with no <article> or <main> (a driving school's course pages)
    for node in tree.css("article img, main img, .entry-content img, .post img, .main-content img"):
        a = node.attributes
        src = _lightbox_target(node) or _img_src(a)
        src = unwrap_resizer(urljoin(url, src)) if src and not src.startswith("#") else src
        # Elementor themes put SVG decorations before the post's picture (kultura.ciezkowice.pl).
        if src and not _small(a) and not logo_like(src) and _own(node, url) and src not in (s for s, _ in out):
            out.append((src, (a.get("alt") or "").strip()))
            if len(out) >= limit:
                break
    return out


_STYLE_PX = re.compile(r"(?:^|;)\s*(?:max-)?(?:width|height)\s*:\s*(\d+)px", re.I)


def _small(a: dict) -> bool:
    """A thumbnail by its attributes or by the size the page shows it at (a cast list's 100 px headshots
    of a full-size file: style="width:100px;height:auto" on teatr.tarnow.pl)."""
    return any((a.get(d) or "").isdigit() and int(a[d]) < 150 for d in ("width", "height")) \
        or any(int(px) < 150 for px in _STYLE_PX.findall(a.get("style") or ""))


# Pictures in these are not the article's own: a slider of the venue's other events or of last year's photos
# (csm.tarnow.pl's "swiper"), a gallery.
_NOT_ARTICLE = re.compile(r"swiper|slider|carousel|gallery|galeria|owl-", re.I)
# A funding notice's banner under every article of a site ("stopka na stronę o dofinansowaniu2.jpg"), EU logos.
_FUNDING = re.compile(r"stopka|dofinans|fundusz|belka|logotyp", re.I)


def article_pictures(html: str, url: str) -> list[str]:
    """The pictures inside the page's article (of its <article>s, the one with the most text) in page order: the
    programme under the text, a second poster. Żegocina's jarmark article (20.12.2026): its cover was the 19th's
    fair, the 20th's programme was the picture below "Szczegółowy program … dostępny poniżej", never shown.
    Not those in a slider or gallery, linked to another page, thumbnails, logos or a funding notice's banner."""
    tree = HTMLParser(html)
    articles = tree.css("article")
    # No <article>: the block of its text (the Kallyas theme's itemBody), pictures among its paragraphs; a page that is
    # a fragment (a popup's content, no <html> or <body>) is all article.
    article = max(articles, key=lambda n: len(" ".join((n.text() or "").split()))) if articles \
        else tree.body if is_fragment(html) else auto_block(html)
    if article is None:
        return []
    out: list[str] = []
    for node in article.css("img"):
        n, inside = node.parent, False
        while n is not None and n.mem_id != article.mem_id:
            if _NOT_ARTICLE.search(f'{n.attributes.get("class") or ""} {n.attributes.get("id") or ""}'):
                inside = True
                break
            n = n.parent
        src = _lightbox_target(node) or _img_src(node.attributes)
        if inside or not src or src.startswith("#") or _small(node.attributes) or not _own(node, url):
            continue
        pic = unwrap_resizer(urljoin(url, src))
        if logo_like(pic) or _FUNDING.search(unquote(pic.rsplit("/", 1)[-1])) or any(same_picture(pic, p) for p in out):
            continue
        out.append(pic)
    return out[:MAX_IMAGES]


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


_NOT_OWN = re.compile(r"(?<!right_)(?<!left_)sidebar|widget-area|related|polecane|podobne|similar|cookie|breadcrumb|comment|komentarz", re.I)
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
    src = img_attr(a) or None
    return embedded_ref(src) if src and src.startswith("data:") else src


# Not the page's own content: menus, sidebars with other articles, cookie bars.
TEXT_DROP = "script, style, noscript, svg, iframe, form, nav, footer, header, aside, template"
TEXT_CHROME = re.compile(r"(?<!right_)(?<!left_)sidebar|widget|cookie|breadcrumb|related|polecane|social|menu|comment|komentarz", re.I)


def page_text(html: str) -> tuple[str, str]:
    """(heading, main text) of an event's page, without menus and sidebars."""
    tree = HTMLParser(html)
    heading = ""
    # h2 last: a page fragment a site fills its popups with has neither <h1> nor <title> (penderecki-center.pl/news/ID)
    for sel, attr in (('meta[property="og:title"]', "content"), ("h1", None), ("title", None), ("h2", None)):
        node = tree.css_first(sel)
        heading = (node.attributes.get(attr) or "") if (node and attr) else (node.text() if node else "")
        if sel == "title":  # "Wigilia na Radłowskim Rynku - Oficjalna strona Miasta i Gminy Radłów": the site's name off
            heading = re.split(r"\s+[-|–]\s+", heading.strip())[0]
        if heading.strip() and not _SECTION.match(heading.strip()):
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
    p = the place it states under a label ([name, address, town], stated_place()), pr = the price it states
    under a label (stated_price())."""
    heading, text = page_text(html)
    return {"h": stated_time(html) or time_candidates(text, bare=False), "f": says_free(text), "n": heading[:200],
            "p": stated_place(html), "pr": stated_price(html), "hv": HINTS_VERSION,
            **({"w": leaves} if (leaves := departure_time(text)) else {})}


def document_entry(page: str, resp, now: float) -> dict:
    """The cache entry of a document (documents.py) read as an event's page: its text and what the text states (the
    hours, a price), never a picture: a form's preview is a screenshot of the form."""
    heading, text = documents.read(page, resp) or ("", "")
    return {"i": None, "x": [], "t": now, "k": [], "kv": SHOPS_VERSION, "pv": PAGE_VERSION, "pl": PLACE_VERSION,
            "hv": HINTS_VERSION, "doc": documents.VERSION, "n": heading[:200], "h": time_candidates(text, bare=False),
            "f": says_free(text), "p": None, "pr": price_in_text(text) or documents.price(text),
            "w": departure_time(text), "d": text[:FULL_TEXT_MAX] or None, "dv": TEXT_VERSION}


# 2: the time of the page's one structured event (14.12.2026). 3: English "at 06:30 pm" (17.12.2026).
# "w", a trip's departure hour (timeinfer.departure_time, 21.12.2026), comes without a new version: pages read before
# give it from their text ("d").
# 4: a section's name in <h1> ("Aktualności") is no heading: the <title> is (20.12.2026).
# 5: an unpadded structured time ("2027-1-7T18:00+1:00", 21.12.2026).
HINTS_VERSION = 5
# The site's section, not the page's heading: gminaradlow.pl's articles have <h1>Aktualności</h1>, the article's title
# in <title>; read as "Aktualności", the page was about no event and its text, hour and pictures went unused.
_SECTION = re.compile(r"^(aktualno[sś]ci|wydarzenia|kalendarz\w*|kalendarium|imprezy|og[lł]oszenia|komunikaty|"
                      r"wiadomo[sś]ci|news|blog|artyku[lł]y|strona g[lł][oó]wna|informacje)$", re.I)
# EventON writes month, day and hour unpadded: "2027-1-7T18:00+1:00" (an event page's 18:00 was lost, 21.12.2026).
_ISO_TIME = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})[T ](\d{1,2}):(\d{2})")


def stated_time(html: str) -> list[str]:
    """The start (and end, on the same day) of the page's one event in its structured data: Evenea's
    "startDate": "2026-12-17T17:00:00+01:00", while its text says "Od 17 gru 17:00" with no cue word. Midnight is
    a date without a time. Several events on the page (a programme, a venue's list): nothing."""
    events = extract_jsonld_events(html)
    if len(events) != 1:
        return []
    start = _iso_time(events[0].get("startDate"))
    if not start or start[1] == (0, 0):
        return []
    value = "%02d:%02d" % start[1]
    end = _iso_time(events[0].get("endDate"))
    if end and end[0] == start[0] and end[1] > start[1]:
        value += "-%02d:%02d" % end[1]
    return [value]


def _iso_time(value) -> tuple[tuple[int, int, int], tuple[int, int]] | None:
    """((year, month, day), (hour, minute)) of a structured date and time, padded or not."""
    m = _ISO_TIME.match(str(value or "").strip())
    return (tuple(map(int, m.group(1, 2, 3))), tuple(map(int, m.group(4, 5)))) if m else None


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
# "Miejsce: FFw Tarnow (współrzędne: 53.778, 12.016)": Tarnow in Mecklenburg, 650 km away.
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


def _labelled_lines(html: str):
    """Each paragraph, list item or table cell of the page, and each of their lines split by <br>, as plain text."""
    for node in HTMLParser(html).css("p, li, dd, td"):
        for part in _BR.split(node.html or ""):
            if line := " ".join(HTMLParser(part).text(separator=" ").split()):
                yield line


# "Cena: 295 zł przy wpłacie do 10 października 2026 roku; 395 zł od 10 października." (an event page whose list
# gives no price), "Bilety: 30 zł", "Wstęp: bezpłatny", "Wpisowe: 20 PLN (booster od gracza)" (a card shop's
# tournament), "🎟️ Bilety - 30zł" (a band's Facebook event, a dash for the colon). Only a line that starts with the
# label counts, and only an amount in zł or free entry: "Bilety: w kasie teatru" is not a price.
_PRICE_LABEL = re.compile(r"^(?:cen[ay](?:\s+(?:bilet(?:u|ów)|wstępu))?|koszt(?:\s+udziału)?|bilety?|wstęp|wejście|opłata"
                          r"|wpisowe)\s*(?::|\s[-–—])\s*(.+)$", re.I)
_PRICE_VALUE = re.compile(r"\d\s*(?:zł|pln)\b|bezpłat|wstęp wolny|wolny|darmow", re.I)
_BULLET = re.compile(r"^[\W_]+")  # "🎟️ Bilet: 40 zł", "- Wpisowe: 20 PLN"


def _labelled_price(lines) -> str | None:
    for line in lines:
        m = _PRICE_LABEL.match(_BULLET.sub("", line))
        if m and _PRICE_VALUE.search(value := m.group(1).strip(" .;")) and len(value) <= 200:
            return value[0].upper() + value[1:] if not value[0].isdigit() else value
    return None


def stated_price(html: str) -> str | None:
    return _labelled_price(_labelled_lines(html))


def price_in_text(text: str | None) -> str | None:
    """The price a description states on a line of its own, as stated_price() reads a page: "🎟️ Bilet: 40 zł
    (jeden bilet daje wstęp na wszystkie 3 parkiety)" (Facebook events give no price field)."""
    return _labelled_price(" ".join(line.split()) for line in (text or "").split("\n")) if text else None


def stated_place(html: str) -> list | None:
    """[name, address, town] (+ [lat, lon] when the page gives coordinates) the page states: under a label
    ("Miejsce:", "Gdzie:"), on its own line or paragraph; else in the paragraph after a "Kiedy i gdzie…?"
    heading, when that names a known Tarnów place ("w Sali Lustrzanej w Tarnowie") or a far city ("w hali AGH
    w Krakowie": the event is not ours, and goes)."""
    for line in _labelled_lines(html):
        if place := _labelled_place(line):
            return place
    tree = HTMLParser(html)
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
MAX_TEXT_FETCHES = 200    # pages read for their text in one build, besides max_fetches for pictures and hints
MAX_DOCUMENTS = 30        # documents a page links (documents.py) read in one build; the rest in the next ones
DOCUMENTS_PER_PAGE = 2
# Bump when full_text() reads more, or a source's full_text spec drops more: pages read before for their text are
# read again (a proxied site's only from the proxy's copy at hand). 2: links kept as [words](address). 3: a
# portal's related-article box and source line left out. 4: "auto" for every AI-read source and another site's page
# a source links, "headerOne__text" no longer taken for a header (17.12.2026). 5: emoji pictures kept as emoji.
# 6: Elementor's "elementor-widget" blocks and "sidebar-none" pages read (18.12.2026).
# 8: an article's links to the previous and the next one ("« poprzedni", "następny »") left out (20.12.2026).
# 7: no spinners or the post's date, Kallyas's "right_sidebar" column read: debica.pl's articles began "15 grudnia 2026 / Loading..."
#    (a read-aloud button's spinner, 20.12.2026).
# 9: a shop's furniture (asterisks, safe-shopping note, "czytaj więcej") left out, a <p> starts a paragraph (21.12.2026).
TEXT_VERSION = 9
# allevents.in's appended links: "Also check out other …", "You may also like the following events from …:"
_FOOTER = re.compile(r"\s*((Also )?check out other |You may also like the following\b).*$", re.I | re.S)
_CUT_MARK = re.compile(r"(\.\.\.|…|\[(…|\.\.\.)\])\s*$")
# A shop's furniture in an event's text, all of it or its end: a row of asterisks, its safe-shopping note, its
# "czytaj więcej o wydarzeniu" toggle (a ticket shop's pages whose description is only these, 21.12.2026).
_BOILERPLATE = re.compile(r"^(?:[*=~_•·.\-–—\s]{3,}|(?:czytaj|zobacz|pokaż) więcej(?: o wydarzeniu)?(?:\s*/\s*zwiń)?|zwiń"
                          r"|bezpieczne zakupy\b.*|gwarantujemy (?:automatyczny )?zwrot\b.*)$", re.I | re.S)
# Pages read for their text on a proxied site: at most this many the proxy has no copy of are asked for per site
# and build, the soonest events first.
FULL_TEXT_PROXY_NEW = 15
# E-mail protection hides addresses ("[email protected]"), XOR-ed with the first byte, in data-cfemail.
_CF_EMAIL = re.compile(r'<(a|span)\b[^>]*\bdata-cfemail="([0-9a-fA-F]+)"[^>]*>.*?</\1>', re.S)


def _cf_email(hexed: str) -> str:
    try:
        raw = bytes.fromhex(hexed)
        return bytes(b ^ raw[0] for b in raw[1:]).decode()
    except (ValueError, IndexError, UnicodeDecodeError):
        return ""


# full_text: auto, for sites without a selector of their own: the block whose paragraphs hold the most text, as
# readers do. Left out first: page furniture, and blocks named like it (cookie banners, menus, footers, an
# accessibility overlay's statement, "related articles").
_AUTO_DROP = "script, style, noscript, svg, iframe, form, nav, header, footer, aside, template, button, select"
# "header" and "footer" as a word of a class ("site-header", "header__inner"), not inside one: an article's text in
# "headerOne__text" was dropped as the page's header (17.12.2026).
# Not Elementor's wrappers of every block ("elementor-widget-container") nor a page without a sidebar
# ("sidebar-none sidebar-divider-off"): a mall's whole article went with them (18.12.2026).
# Nor the JNews theme's "entry-content no-share": the text of every article of RDN's (29.12.2026).
# Nor the Kallyas theme's content column "right_sidebar col-sm-8" (the layout: a sidebar to its right): the culture
# centre of Żegocina's articles had no text (20.12.2026).
_AUTO_NOISE = re.compile(r"cookie|consent|gdpr|\brodo|newsletter|(?<!no-)share|social|comment|(?<!right_)(?<!left_)sidebar(?!-none|-divider)|breadcrumb|menu"
                         r"|(?<!elementor-)widget|related"
                         r"|(?:^|(?<=[\s_-]))(?:footer|header)(?=$|[\s_-])|\bnav|banner|popup|modal|advert|reklam|polecan|zobacz-tez"
                         r"|(?:^|\s)tags?(?:$|\s)|login|stopka"
                         r"|polityk|aghai|accessib|dostepnosc|\bselect"
                         r"|unsupported|outdated|browser"  # "Sorry, this website uses features that your browser…"
                         r"|spinner"  # its "Loading..." for screen readers
                         r"|post__data|post-date|entry-date|posted-on|(?:^|\s)data(?:$|\s)", re.I)  # the post's date
AUTO_MIN = 80  # a shorter block is no description
# An article's own furniture: "Data publikacji: 28.09.2026 r.", "opublikowano: 10.12.2026", "oprac. WTZ w Kupieninie".
_AUTO_SKIP = re.compile(r"^(data publikacji|opublikowano|data dodania|dodano|autor|oprac\.|fot\.|źródło:)", re.I)
# The article's end: its links to the previous and the next article, each with its title as a link of its own
# ("[« poprzedni](…)", "[Zakończono realizację projektu…](…)", "[następny »](…)", "[« Wróć do kategorii](…)").
_AUTO_END = re.compile(r"^\[?(«|‹|poprzedni\b|następny\b|wróć\b|powrót\b)", re.I)


def _remove(nodes: list) -> None:
    """Each node out of its tree; one inside another goes with it and is never touched after that."""
    ids = {n.mem_id for n in nodes}

    def inside_other(n) -> bool:
        p = n.parent
        while p is not None:
            if p.mem_id in ids:
                return True
            p = p.parent
        return False
    for n in [n for n in nodes if not inside_other(n)]:
        n.decompose()


SENTENCE_WORDS = 8  # "auto" text has one line of this many words at least, a sentence (an account number is none)
_WORD = re.compile(r"[^\W\d_]{2,}")
DIRECTORY_WORDS = 5  # fewer words than this per phone number or e-mail: a list of contacts, not a description


def _directory(text: str) -> bool:
    """A site's list of contacts ("Centrala: 14 645 66 79 / Sekretariat: … wew. 21 / Dyrektor: … wew. 25"): it was
    the only text block on a cultural centre's event page with no description and became the event's (18.12.2026)."""
    n = len(CONTACT.findall(text))
    rest = CONTACT.sub(" ", text)
    sentence = any(len(_WORD.findall(part)) >= SENTENCE_WORDS for part in re.split(r"[.:;!?\n]", rest))
    return n >= 3 and not sentence and len(_WORD.findall(rest)) < DIRECTORY_WORDS * n


def auto_block(html: str):
    tree = HTMLParser(html)
    # A <header> holding the <article> is the post's own top, not the site's (a mall's news page, 17.12.2026).
    _remove([n for n in tree.css(_AUTO_DROP) if not (n.tag == "header" and n.css_first("article"))])
    _remove([n for n in tree.css("[class], [id]") if n.tag not in ("html", "body", "main", "article")
             and _AUTO_NOISE.search(f'{n.attributes.get("class") or ""} {n.attributes.get("id") or ""}')])
    score: dict[int, float] = defaultdict(float)
    nodes: dict[int, object] = {}
    for p in tree.css("p, li, div, td"):  # a programme is often a list
        # A <div> counts for its own text only (lines split by <br>), not its children's.
        text = " ".join((p.text(deep=p.tag != "div") or "").split())
        if len(text) < (60 if p.tag == "div" else 40) or _directory(text):
            continue
        parent = p.parent
        while parent is not None and parent.tag in ("ul", "ol", "li", "tr", "tbody", "table", "span", "strong", "b", "em"):
            parent = parent.parent
        for k, weight in ((parent, 1.0), (parent.parent if parent is not None else None, 0.5)):
            if k is not None:
                nodes[k.mem_id] = k
                score[k.mem_id] += len(text) * weight
    if not score:
        return None
    best = nodes[max(score, key=score.get)]
    return best if len(" ".join(best.text().split())) >= AUTO_MIN else None


_LINK_WORDS = re.compile(r"\[([^\[\]\n]*)\]\([^()\s]*\)")


def _keep_links(node, base: str | None) -> None:
    """Links in the text as [words](address), so the page shows them (mdtext.LINK): "Prosimy o zapoznanie się
    z [Regulaminem imprez MBP (PDF 600 KB)](…/regulamin.pdf)". Not mail or phone links (their text says it), nor
    words that are the address itself, nor a link back to the page."""
    for a in node.css("a[href]"):
        words = " ".join(a.text(separator=" ").split()).replace("[", "(").replace("]", ")")
        href = untrack(urljoin(base or "", (a.attributes.get("href") or "").strip())) or ""
        if not words or not href.startswith(("http://", "https://")) or re.match(r"(?i)(https?://|www\.)", words) \
                or href.split("#")[0] == (base or "").split("#")[0] or any(c in href for c in " ()<>\""):
            continue
        a.replace_with(f"[{words}]({href})")


# An emoji pasted from Facebook or drawn by WordPress is a picture: <img alt="🧀" src="…/emoji.php/…">.
_EMOJI_ALT = re.compile("^[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\U0001F1E6-\U0001F1FF"
                        "\u20E3\uFE0F\u200D]{1,8}$")


def _keep_emoji(node) -> None:
    """Emoji pictures as the emoji their alt names, so the text keeps the organiser's emoji (the description may use
    them: a mall's 🧀 and 🍰 were lost as pictures, 17.12.2026)."""
    for img in node.css("img"):
        alt = (img.attributes.get("alt") or "").strip()
        if _EMOJI_ALT.match(alt):
            img.replace_with(alt)


# A loading spinner's text for screen readers ("Loading..."), whatever selector the source gives. Not all text for screen
# readers: kino.tarnow.pl's labels ("Gatunek:", "Czas trwania:") are.
_HIDDEN = "[class*=spinner]"


def full_text(html: str, spec, base: str | None = None) -> str | None:
    """The description block of an event page (base: its address, for its links). spec: a CSS selector, or
    {selector, drop: CSS of blocks to remove (reviews), min_paragraph: shorter <p> are labels ("Czas trwania:
    60 min", cast names), not prose, skip: regex of paragraphs to leave out (a long price list, a "link to the
    event on Facebook")}. The selector "auto": the page's block with the most prose (auto_block()).
    Read by enrich_images(), not here: keep (true: the page's text goes after the event's own, which stays: a
    course's dates and price), only (regex: just the pages whose address matches are read for text) and linked
    (true: those pages were picked for the event by its source, so their heading need not name it)."""
    spec = {"selector": spec} if isinstance(spec, str) else spec
    if html.lstrip().startswith("%PDF"):  # a programme in a PDF is no event page
        return None
    html = _CF_EMAIL.sub(lambda m: _cf_email(m.group(2)), html)
    node = auto_block(html) if spec["selector"] == "auto" else HTMLParser(html).css_first(spec["selector"])
    if node is None:
        return None
    for n in node.css(", ".join(filter(None, ["script, style, noscript, svg, iframe, form", _HIDDEN, spec.get("drop")]))):
        n.decompose()
    _keep_links(node, base)
    _keep_emoji(node)
    tidy = lambda t: " ".join((t or "").split())
    min_len = int(spec.get("min_paragraph", 0))
    skip = re.compile(spec["skip"], re.I) if spec.get("skip") else _AUTO_SKIP if spec["selector"] == "auto" else None
    words = lambda t: _LINK_WORDS.sub(r"\1", t)  # skip and min_paragraph see a link's words, not its address
    if min_len:  # prose paragraphs only
        text = "\n\n".join(t for t in (tidy(p.text(separator=" ")) for p in node.css("p"))
                           if len(words(t)) >= min_len and not (skip and skip.search(words(t))))
    else:  # the whole block (text may sit outside <p>, split by <br>), with its paragraph and line breaks
        raw = re.sub(r"(?i)<br\s*/?>", "\n", node.html or "")
        # A paragraph starts a paragraph too: text outside any <p> ran into the next one ("…center.pl*******")
        raw = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>|<p\b", lambda m: "\n\n" + (m[0] if m[0][1] != "/" else ""), raw)
        lines = [tidy(line) for line in (HTMLParser(raw).body or HTMLParser(raw).root).text(separator="").split("\n")]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
        if skip:
            text = "\n\n".join(p for p in text.split("\n\n") if not skip.search(words(p.strip())))
    text = _FOOTER.sub("", text).strip()
    text = "\n\n".join(p for p in text.split("\n\n") if not _BOILERPLATE.match(words(p).strip())).strip()
    if spec["selector"] == "auto":
        paragraphs = text.split("\n\n")
        end = next((i for i, p in enumerate(paragraphs) if i and _AUTO_END.match(p.strip())), len(paragraphs))
        text = "\n\n".join(paragraphs[:end]).strip()
    if spec["selector"] == "auto" and not any(len(_WORD.findall(line)) >= SENTENCE_WORDS for line in text.split("\n")):
        # Only short lines: the site's address, account number or contacts, not a description (a cultural centre's
        # event page with none gave its footer's phone list, then its address and NIP, 18.12.2026)
        return None
    return text[:FULL_TEXT_MAX] or None


def _spec_selector(spec) -> str:
    return spec if isinstance(spec, str) else spec.get("selector", "")


ARTICLE = ", cały artykuł"  # a source text's name suffix: the article an event was read from, context only (ai.DESC_PROMPT)


def wants_full_text(ev: Event) -> bool:
    d = (ev.description or "").strip()
    return not ev.cancelled and (len(d) < FULL_TEXT_WANTED or bool(_CUT_MARK.search(d)) or is_contest(ev) and contest.open_ended(ev))


def _stems(title: str) -> set[str]:
    # Five-letter stems, so "Mamoteki" in the title matches "Mamoteka" on the page.
    return {w[:5] for w in re.findall(r"[a-z0-9]+", unidecode(title).lower()) if len(w) >= 5 and w not in STOP}


def about(ev: Event, heading: str | None) -> bool:
    return bool(heading) and bool(_stems(ev.title) & _stems(heading))


def mostly_about(ev: Event, heading: str | None) -> bool:
    """The heading names most of the event's title, not one word of it: "Kiermasz świąteczny na rynku" shares only
    "rynku" with "Karuzela wenecka na rynku", and that article about the whole fair was shown raw as the carousel's
    text (20.12.2026). For an article the AI read events from: unless it is mostly about this one, it is context."""
    want = _stems(ev.title)
    return bool(want) and 2 * len(want & _stems(heading or "")) >= len(want)


def named_by(ev: Event, heading: str | None) -> bool:
    """The page's heading is the event's series: two of its words or more, and half of them at least, are in the
    event's title ("Mikołajkowa Fabryka Elfów" in "Mikołajkowa Fabryka Elfów - własne mikołajkowe czapki"; a page
    titled "Brzask - warsztaty" does not name "Stroiki - warsztaty dla przedszkoli")."""
    words = _stems(heading or "")
    common = words & _stems(ev.title)
    return len(common) >= 2 and 2 * len(common) >= len(words)


def place_page(ev: Event, heading: str | None) -> bool:
    """The page is the event's place's, not the event's: its heading names the place and nothing else ('Galeria
    "Panorama"' for an exhibition at "Galeria „Panorama” - Oddział Muzeum Ziemi Tarnowskiej"). Its pictures are the
    building's photos (22.12.2026). Not when the title is the place's name too (a fair named like its square)."""
    words, place = _stems(heading or ""), _stems(ev.location_name or "")
    return bool(words) and words <= place and bool(_stems(ev.title) - place)


def names_each(titles: set[str], heading: str | None) -> bool:
    """The heading names every one of these titles by what sets it apart from the others: "LADY STYLING SALSA/BACHATA"
    names "Lady Styling Bachata od podstaw" (bachata) and "Lady Styling Salsa" (salsa). A series' name over its days
    does not: "Mikołajkowa Fabryka Elfów" says nothing of "… - pierniczki" or "… - czapki" (each day's own)."""
    words = _stems(heading or "")
    stems = [_stems(t) for t in titles]
    common = set.intersection(*stems) if stems else set()
    return bool(stems) and all(len(s & words) >= 2 and 2 * len(s & words) >= len(words) and (s - common) & words
                               for s in stems)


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
            ref = replace(r, url=home) if home else r
            if all(link_key(ref.url) != link_key(x.url) for x in new):
                new.append(ref)
    ev.sources, ev.source = new, new[0]
    return True


def forget_pages(cache_dir: Path, pages: set[str] | None) -> int:
    """Forget what was read from these event pages (all of them: None), so they are read again: pictures, ticket
    links, hours, places, texts (run --forget pages). The per-run cap still applies: many pages take a few builds."""
    path = cache_dir / "images.json"
    try:
        raw: dict = json.loads(path.read_text())
    except (OSError, ValueError):
        return 0
    gone = [p for p in raw if pages is None or p in pages]
    for p in gone:
        del raw[p]
    path.write_text(json.dumps(raw, ensure_ascii=False))
    return len(gone)


def enrich_images(events: list[Event], cache_dir: Path, listing_urls: set[str], max_fetches: int = 250,
                  max_checks: int = 400, full_text: dict | None = None, homes: dict[str, str] | None = None,
                  ai_only: set[str] | frozenset[str] = frozenset(),
                  articles: set[str] | frozenset[str] = frozenset(),
                  resellers: set[str] | frozenset[str] = frozenset(), radius_km: float = float("inf")) -> dict:
    """Fill ev.image and ev.tickets from the events' pages, and complete cut descriptions of the sources in
    full_text ({source id: spec of full_text()}). Links to pages that are gone are replaced (drop_dead_links;
    homes: {source id: its listing page}). ai_only: sources whose page text is never shown as it is
    (ai_description: always): on another source's event it replaces only that
    source's own text in ev.source_texts, for the AI to write from (describe.py); the event keeps its text.
    articles: sources whose events the AI read from a news article: an article about more than this event (a
    carousel in an article about a Christmas fair) is never this event's text, it goes to the AI as context
    ("…, cały artykuł", ARTICLE).
    Cache entry: {i: image, t: fetched at, k: ticket links, v: image last seen alive, d: full description,
    g: the page answered 404/410, x: the pictures in its article (article_pictures)}."""
    full_text = full_text or {}
    path = cache_dir / "images.json"
    try:
        raw: dict = json.loads(path.read_text())
    except (OSError, ValueError):
        raw = {}
    # Entries written before ticket links were read are [image, time]: their pages get one more look.
    cache: dict[str, dict] = {k: (v if isinstance(v, dict) else {"i": v[0], "t": v[1]}) for k, v in raw.items()}
    # Pages read under a tracked address (a feed's "?utm_source=rss…") are the events' untracked links now
    # (pipeline: untrack): kept under the new address, or what they gave (a trip's poster, its text) waits for a re-read.
    for page in [p for p in cache if untrack(p) != p]:
        cache.setdefault(untrack(page), cache[page])
        del cache[page]
    now = time.time()

    # Which image does each site hand out for many different pages? That one is the logo.
    per_host: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for page, entry in cache.items():
        if entry.get("i"):
            per_host[urlparse(page).hostname or ""][entry["i"]].add(event_key(page))

    per_host2: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))  # the same for "i2"
    for page, entry in cache.items():
        if entry.get("i2"):
            per_host2[urlparse(page).hostname or ""][entry["i2"]].add(event_key(page))

    def is_logo(page: str, img: str) -> bool:
        # A series' own picture on each of its pages ("literacka-kawiarenka_logo2.svg" on every meeting of the
        # club) is not the site's, however often it repeats.
        return len(per_host[urlparse(page).hostname or ""][img]) >= LOGO_REPEATS and not named_after(img, page)

    def own_picture(page: str, entry: dict) -> str | None:
        """The page's content picture, when its declared one is the site's: not one the site repeats too."""
        img = entry.get("i2")
        if not img or logo_like(img) or len(per_host2[urlparse(page).hostname or ""][img]) >= LOGO_REPEATS:
            return None
        return img

    def readable(page: str) -> bool:
        host = urlparse(page).hostname or ""
        # Evenea is a ticket shop, but its /wydarzenie/ page is the event's own: the hour its listing lacks.
        own_page = host.removeprefix("www.") == "evenea.pl" and urlparse(page).path.startswith("/wydarzenie/")
        return page.startswith("http") and host not in SKIP_HOSTS and page not in listing_urls \
            and not is_machine_url(page) and (own_page or not is_ticket_url(page)) \
            and not http.is_short_link(page)  # short links are kept unresolved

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
        # A listing's cropped card (an October CMS resizer's thumb_<id>_450_300_0_0_crop.png):
        # the event's page shows the picture whole (thumb_<id>_800_0_0_0_auto.png, 21.12.2026).
        return bool(size) and max(size) < TINY or bool(img and CROPPED_THUMB.search(img))

    def wants(ev: Event) -> tuple[bool, bool]:
        # A source's own picture can be the organiser's logo too (Bilety24: sokol-kino-mck-logotyp.png).
        need_img = not ev.image or logo_like(ev.image, declared=True, pages=[r.url for r in ev.all_sources()]) \
            or is_logo(ev.source.url, ev.image) \
            or tiny(ev.image)
        return need_img, not ev.tickets and not ev.cancelled

    def wants_text(ev: Event) -> bool:
        return not ev.cancelled and (eligible(ev) or not ev.price)

    def wants_place(ev: Event) -> bool:  # the source named no place: the pin is its town's centre
        return not (ev.location_name or ev.address or ev.venue)

    # A page several events link to (a daily digest, a programme) cannot tell whose time it states.
    linked: dict[str, int] = defaultdict(int)
    titles: dict[str, set[str]] = defaultdict(set)
    for ev in events:
        for page in {ref.url for ref in ev.all_sources()}:
            linked[page] += 1
            titles[page].add(" ".join(unidecode(ev.title).lower().split()))

    def pictured_by(page: str) -> bool:
        """The page's pictures are its events': one event links it, or every event linking it has one title (a play's
        performances all link the play's page: its poster never reached any of them, 21.12.2026). Not its hour."""
        return linked[page] == 1 or len(titles[page]) == 1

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

    def still_gone(entry: dict, ev: Event) -> bool:
        """A page that answered 404/410: asked for again once a day while its event is to come, never once it is over."""
        return bool(entry.get("g")) and (ev.over_at.timestamp() <= now or now - entry["t"] <= NO_TEXT_EVERY)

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
            if entry and still_gone(entry, ev):
                continue
            # Entries from before text hints were read have no "h": their pages get one more look. A page read with
            # no picture is read again daily while its event is to come (a site may add an article's graphic
            # later); not on the proxy's list, which stays short.
            if entry is None or now - entry["t"] > TTL or (need_tk and "k" not in entry) \
                    or (documents.is_document(page) and entry.get("doc", 0) < documents.VERSION) \
                    or (need_text and "h" not in entry and linked[page] == 1) \
                    or (need_place and entry.get("pl", 1) < PLACE_VERSION and linked[page] == 1) \
                    or (eligible(ev) and entry.get("hv", 1) < HINTS_VERSION and linked[page] == 1
                        and (not http._on_proxied_host(page) or http.proxy_has(page) or ref.source_id in full_text)) \
                    or (need_img and entry.get("pv", 1) < PAGE_VERSION  # read before page_image() improved,
                        and (not entry.get("i") or logo_like(entry["i"], declared=True, pages=[page])
                             or is_logo(page, entry["i"]))) \
                    or (need_img and not entry.get("i") and not entry.get("g") and now - entry["t"] > NO_PICTURE_EVERY
                        and ev.start.timestamp() > now and not http._on_proxied_host(page)):
                if len(todo) < max_fetches:
                    todo.append(page)
            elif need_img and entry.get("i") and entry.get("pv", 1) < UPGRADED_IN \
                    and not http._on_proxied_host(page) and page not in upgrade:
                upgrade.append(page)
            elif need_tk and entry.get("kv") != SHOPS_VERSION and linked[page] == 1 \
                    and not http._on_proxied_host(page) and page not in upgrade:
                # Its ticket links were picked with an older list of shops: Evently's link on GCKiB Skrzyszów's
                # article was not one (21.12.2026)
                upgrade.append(page)

    # Pages with a full description to take (ticket shops' pages too: there it is the event's own text), with an
    # allowance of their own: the pictures' pages used up max_fetches first, and a page the new rules read differently
    # waited builds for its turn (17.12.2026).
    desc_spec: dict[str, object] = {}
    texts_read = 0
    for ev in events:
        if not wants_full_text(ev):
            continue
        for ref in ev.all_sources():
            page = ref.url or ""
            host = urlparse(page).hostname or ""
            # A contest whose text names no last day: its own page may, whatever the source's settings (contest.end_from_page)
            wanted = full_text.get(ref.source_id) or ("auto" if is_contest(ev) and contest.open_ended(ev) else None)
            only = wanted.get("only") if isinstance(wanted, dict) else None
            if wanted and page.startswith("http") and host not in SKIP_HOSTS \
                    and page not in listing_urls and not is_machine_url(page) \
                    and not (only and not re.search(only, page)) \
                    and not http.is_short_link(page):  # a play's page serves every show
                desc_spec[page] = wanted
                home = (urlparse((homes or {}).get(ref.source_id) or "").hostname or "").removeprefix("www.")
                if isinstance(desc_spec[page], str) and home and host.removeprefix("www.") != home:
                    # Another site's page the source links ("Strona wydarzenia (…)"): the source's own selector is
                    # for its own pages (17.12.2026: a stub "Szczegóły wkrótce" next to the article that said it all).
                    desc_spec[page] = {"selector": "auto", "elsewhere": True}
                entry = cache.get(page)
                if entry and still_gone(entry, ev):
                    continue
                # Read by an older full_text(): again, through the proxy only from its copy at hand (the
                # rest waits for the TTL there).
                older = entry is not None and entry.get("dv", 1) < TEXT_VERSION \
                    and (not http._on_proxied_host(page) or http.proxy_has(page))
                # No text yet, its event to come: a site may add it days after the page (NO_TEXT_EVERY).
                empty = entry is not None and "d" in entry and not entry["d"] and now - entry["t"] > NO_TEXT_EVERY \
                    and ev.over_at.timestamp() > now and (not http._on_proxied_host(page) or http.proxy_has(page))
                # A PDF or a form read before documents were (documents.py): its text was none, or Google's footer.
                undocumented = entry is not None and documents.is_document(page) and entry.get("doc", 0) < documents.VERSION
                # A contest open to entries with no last day: its page says when it is over ("BILETY ROZDANE"), looked at daily
                open_contest = entry is not None and is_contest(ev) and contest.open_ended(ev) and now - entry["t"] > NO_TEXT_EVERY \
                    and (not http._on_proxied_host(page) or http.proxy_has(page))
                # Asked of the site itself while the proxy's copy was on its way, which gave an empty page: the copy now at
                # hand is read at once. A contest's last day was on it, eight seconds too late (29.12.2026).
                came = entry is not None and "d" in entry and not entry["d"] and not entry.get("pc") \
                    and http._on_proxied_host(page) and http.proxy_has(page)
                if (entry is None or now - entry["t"] > TTL or "d" not in entry or older or empty or undocumented or open_contest or came) \
                        and page not in todo and texts_read < MAX_TEXT_FETCHES:
                    todo.append(page)
                    texts_read += 1

    # Pages read for their text on a proxied site: the proxy is asked for a few new ones a build,
    # those of the soonest events; the rest wait for later builds' lists (each page stays wanted until it comes).
    soonest: dict[str, datetime] = {}
    for ev in events:
        for ref in ev.all_sources():
            soonest[ref.url] = min(soonest.get(ref.url, ev.start), ev.start)
    from_proxy = sorted((p for p in todo if p in desc_spec and http._on_proxied_host(p) and not http.proxy_has(p)),
                         key=lambda p: soonest[p])
    per_site: dict[str, int] = defaultdict(int)
    for page in from_proxy:
        host = urlparse(page).hostname or ""
        per_site[host] += 1
        if per_site[host] > FULL_TEXT_PROXY_NEW:
            todo.remove(page)

    # Pages read before their article's pictures were kept ("x"), their events to come: in the room left too.
    for ev in events:
        if ev.over_at.timestamp() <= now:
            continue
        for ref in ev.all_sources():
            entry = cache.get(ref.url)
            if entry is not None and "x" not in entry and not entry.get("g") and pictured_by(ref.url) \
                    and readable(ref.url) and ref.url not in upgrade \
                    and (not http._on_proxied_host(ref.url) or http.proxy_has(ref.url)):
                upgrade.append(ref.url)

    todo += [page for page in upgrade if page not in todo][:max(0, max_fetches - len(todo))]

    def read(page: str) -> tuple[str, dict]:
        copy = {"pc": 1} if http._on_proxied_host(page) and http.proxy_has(page) else {}  # read from the proxy's copy
        try:
            resp = http.get(page, retries=0)
            if documents.kind(page, resp):
                return page, _kept_from(cache.get(page) or {}, document_entry(page, resp, now), page)
            html = resp.text
            several = page_pictures(html, page)  # kept only where there is a choice to make
            main = page_image(html, page)
            # The first picture of the page's own content: used when "i" turns out to be the site's (is_logo)
            own = next((p for p, _ in several if p != main), None)
            desc = {"d": full_text_of(html, desc_spec[page], page), "dv": TEXT_VERSION} if page in desc_spec else {}
            entry = {"i": main, **({"i2": own} if own else {}), "x": article_pictures(html, page), "t": now,
                     "k": page_ticket_candidates(html, page), "kv": SHOPS_VERSION,
                     "pv": PAGE_VERSION, "pl": PLACE_VERSION, **page_hints(html), **desc, **copy, **({"c": several} if len(several) > 1 else {})}
            return page, _kept_from(cache.get(page) or {}, entry, page)
        except Exception as e:
            if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (404, 410) \
                    and not http._on_proxied_host(page):
                log.info("images: %s is gone (%s)", page, e.response.status_code)
                return page, {"i": None, "t": now, "k": [], "kv": SHOPS_VERSION, "pv": PAGE_VERSION, "g": 1}
            # Proxied sources' pages that cannot be read land here: their pictures must come from the feed.
            log.info("images: cannot read %s: %s", page, e)
            old = cache.get(page, {})
            if documents.is_document(page):  # never a picture of a document's (a form's screenshot)
                old = {k: v for k, v in old.items() if k not in ("i", "i2", "x", "c")}
            return page, {"i": old.get("i"), "t": now, "k": old.get("k", []), "pv": PAGE_VERSION, "x": old.get("x", []),
                          # i2 too: a site whose own picture is its logo has the course's photo there (honorata.pl's
                          # five courses lost theirs when the site timed out, 21.12.2026)
                          **{k: old[k] for k in ("i2", "h", "f", "n", "c", "d", "dv", "p", "pl", "pr") if k in old}}

    with ThreadPoolExecutor(8) as pool:
        for page, entry in pool.map(read, todo):
            cache[page] = entry
            if entry["i"]:
                per_host[urlparse(page).hostname or ""][entry["i"]].add(event_key(page))
            if entry.get("i2"):
                per_host2[urlparse(page).hostname or ""][entry["i2"]].add(event_key(page))

    # Documents the text of a page about this one event links for its details (sources.base.document_links): a
    # timetable in a PDF, a sign-up form whose description gives the hours and the price. Each is one more link of the
    # event, read like its pages (documents.py), and its text joins that page's (docs_of): a rural group's article gave
    # its activity's hours and school only in the PDF it linked (21.12.2026). Up to MAX_DOCUMENTS read a build.
    docs_of: dict[str, list[str]] = defaultdict(list)
    doc_todo: list[str] = []
    for ev in events:
        if not wants_full_text(ev):
            continue
        for ref in list(ev.all_sources()):
            entry = cache.get(ref.url)
            if not entry or entry.get("doc") or not entry.get("d") or linked[ref.url] != 1 or ref.url not in desc_spec \
                    or not about(ev, entry.get("n") or ev.title):
                continue
            for link in document_links(entry["d"], ref.url)[:DOCUMENTS_PER_PAGE]:
                if any(r.url == link for r in ev.all_sources()) or not readable(link):
                    continue
                ev.sources = [*ev.all_sources(), SourceRef(ref.source_id, documents.label(link), link)]
                docs_of[ref.url].append(link)
                linked[link] += 1
                titles[link].add(" ".join(unidecode(ev.title).lower().split()))
                desc_spec[link] = {"selector": "document", "linked": True}
                doc = cache.get(link)
                if (doc is None or now - doc["t"] > TTL or doc.get("doc", 0) < documents.VERSION) \
                        and link not in doc_todo and len(doc_todo) < MAX_DOCUMENTS:
                    if http._on_proxied_host(link) and not http.proxy_has(link):
                        http.want(link)  # its copy comes with the proxy's next pages
                    else:
                        doc_todo.append(link)
    with ThreadPoolExecutor(8) as pool:
        for page, entry in pool.map(read, doc_todo):
            cache[page] = entry
    from_pages = {link for links in docs_of.values() for link in links}

    def with_documents(page: str, text: str) -> str:
        """The page's text, then the documents it links for the details."""
        for link in docs_of.get(page, []):
            doc = cache.get(link) or {}
            if doc.get("d") and doc["d"].strip() not in text:
                text = f"{text}\n\n{doc['d'].strip()}"
        return text

    dead = {page for page, entry in cache.items() if entry.get("g")}
    dead_links = sum(drop_dead_links(ev, dead, homes or {}) for ev in events)

    filled = found = timed = free_entry = placed = priced = pictured = 0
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
            if documents.is_document(ref.url):  # a form's preview is a screenshot of the form, a PDF has no picture
                entry = {**entry, "i": None, "i2": None, "c": None, "x": []}
            # A page of the event's place (a museum branch's): its pictures are the building's, never the poster
            # while the event has another (mirror.py).
            before = {ev.image, *ev.images} if place_page(ev, entry.get("n")) else None
            # A page that is not about this event (the organiser's front page a short link led to) shows
            # several posters: the one named like the event, not simply the first (another concert's).
            named = matching_picture(ev, entry["c"]) if need_img and not ev.image and entry.get("c") \
                and not about(ev, entry.get("n")) else None
            if named:
                ev.image = named
                filled += 1
            elif need_img and not ev.image and entry.get("i") and not is_logo(ref.url, entry["i"]) \
                    and not logo_like(entry["i"], declared=True, pages=[ref.url]):
                ev.image = entry["i"]
                filled += 1
            elif need_img and not ev.image and (pic := own_picture(ref.url, entry)):
                ev.image = pic
                filled += 1
            if before is not None and ev.image not in before:
                ev.place_pictures.append(ev.image)
            if need_tk and not ev.tickets and entry.get("k"):
                ev.tickets = choose_ticket(ev, entry["k"])
                found += bool(ev.tickets)
            # A document's heading is not known (a PDF's) or its form's title: its own link's, about the event
            if pictured_by(ref.url) and about(ev, entry.get("n") or (ev.title if entry.get("doc") else None)):
                # Each page's picture and its article's (a programme below the text), from every page about the event:
                # the first page's alone left the gmina's programme out. The same poster twice: mirror.distinct.
                own = entry.get("i") if entry.get("i") and not is_logo(ref.url, entry["i"]) \
                    and not logo_like(entry["i"], declared=True, pages=[ref.url]) else None
                # A ticket shop's page adds nothing, a portal's its article's pictures but not its cover: theirs are
                # the organiser's poster in their own crops (21.12.2026).
                if ref.source_id in resellers or is_ticket_url(ref.url):
                    own = None
                article = [] if is_ticket_url(ref.url) else entry.get("x") or []
                if ref.source_id in resellers and own is None and article:
                    article = [p for p in article if not same_picture(p, entry.get("i"))]
                added = [p for p in [own, *article]
                         if p and not any(same_picture(p, q) for q in [ev.image, *ev.images])]
                ev.images += added[:max(0, MAX_IMAGES - len(ev.images))]
                if before is not None:
                    ev.place_pictures += [p for p in ev.images if p not in before and p not in ev.place_pictures]
                pictured += bool(added)
                if linked[ref.url] > 1:  # a play's page, its performances' hours and prices of their own
                    continue
                if eligible(ev) and len(entry.get("h") or []) == 1:
                    timed += apply_time(ev, entry["h"][0])
                elif eligible(ev) and TRIPS in ev.categories and \
                        (leaves := entry.get("w") or departure_time(entry.get("d"))):
                    # A trip's programme of several hours: the one it leaves at ("Godz. 07:30. Wyjazd z Tarnowa")
                    timed += apply_time(ev, leaves)
                elif not ev.all_day and not ev.end and len(entry.get("h") or []) == 1 \
                        and entry["h"][0].startswith(f"{ev.start:%H:%M}-"):
                    # The source gives the start only, the page "18:00–21:00": its end.
                    timed += apply_time(ev, entry["h"][0])
                if not ev.price and entry.get("pr"):
                    ev.price = entry["pr"]
                    priced += 1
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
                elif entry.get("p") and len(entry["p"]) == 5 and distance_from_tarnow(*entry["p"][3:]) > radius_km:
                    # The place has a name, and the page's own coordinates of it lie far away: "FFw Tarnow", the fire
                    # station of a Tarnow in Germany (1.1.2027). The pipeline decides (stated_far).
                    ev.lat, ev.lon = entry["p"][3:]
        if small and not ev.image:  # the page had no picture of its own: the thumbnail stays
            ev.image = small
    # Cut descriptions completed from the event's own page, when that page is about this event and says more.
    completed = 0
    for ev in events:
        if not wants_full_text(ev):
            continue
        for ref in ev.all_sources():
            if ref.url in from_pages:
                continue  # its text came with the page that links it (with_documents)
            entry = cache.get(ref.url or "")
            text = _FOOTER.sub("", entry.get("d") or "").strip() if entry and ref.url in desc_spec else None
            if text and _directory(text):  # read before contact lists were left out (18.12.2026)
                text = None
            if text:
                text = with_documents(ref.url, text)[:FULL_TEXT_MAX + documents.MAX_CHARS]
                if about(ev, entry.get("n") or ev.title):
                    contest.end_from_page(ev, text)
            # A page found by "auto" that events of other names link to is a list or a programme, not this event's
            # text (one series' days, "Brzask" on the 16th and the 17th, share their page).
            # Not a page the source named as the event's own on another site: a fair's two runs under two names link
            # one article (17.12.2026); its heading must still name the event (an organiser's front page does not).
            elsewhere = isinstance(desc_spec.get(ref.url), dict) and desc_spec[ref.url].get("elsewhere")
            # Not a page whose heading names each of them (a dance school's "LADY STYLING SALSA/BACHATA" for its
            # two courses, "Lady Styling Bachata" and "Lady Styling Salsa": the offer of both, 21.12.2026).
            shared = len(titles[ref.url]) > 1 and _spec_selector(desc_spec[ref.url]) == "auto" and not elsewhere \
                and not names_each(titles[ref.url], entry.get("n")) if text else False
            # linked: the source picked this page for the event (tribe.py course_pages: "Kurs kategoria D" →
            # "Kurs prawo jazdy kat. D"), whatever words its heading uses
            chosen = isinstance(desc_spec.get(ref.url), dict) and desc_spec[ref.url].get("linked")
            if text and shared and named_by(ev, entry.get("n")) and len(text) > len((ev.description or "").strip()) + 40:
                # A series' programme, each day under its own name ("Mikołajkowa Fabryka Elfów": pierniczki on the
                # 5th, czapki on the 19th): never shown as the day's text, but the AI writes the day's description
                # from it, with the day's own text (18.12.2026).
                if all(t != text for _, _, t in ev.source_texts):
                    ev.source_texts = ev.source_texts + [(ref.source_id, f"{ref.source_name}, cały program", text)]
                continue
            if text and ref.source_id in articles and not elsewhere \
                    and (shared or not mostly_about(ev, entry.get("n") or ev.title)) \
                    and len(text) > len((ev.description or "").strip()) + 40:
                # The article it was read from, about more than this event: the AI gets it for the event's own
                # facts the extraction left out and a sentence of context (a carousel "do 22 grudnia, codziennie
                # 12-20" from an article about a Christmas fair, given 16 to 20 December and two lines, 18.12.2026).
                if all(t != text for _, _, t in ev.source_texts):
                    ev.source_texts = ev.source_texts + [(ref.source_id, f"{ref.source_name}{ARTICLE}", text)]
                continue
            if text and not shared and (chosen or about(ev, entry.get("n") or ev.title)) \
                    and len(text) > len((ev.description or "").strip()) + 40:
                if ref.source_id in ai_only and ref.source_id != ev.all_sources()[0].source_id:
                    # An `always` source's write-up is not shown under another source's name: it goes to the AI as
                    # that source's text, and another page may still complete the description.
                    own = [(sid, name, t) for sid, name, t in ev.source_texts if sid != ref.source_id]
                    ev.source_texts = own + [(ref.source_id, ref.source_name, text)]
                    continue
                spec = desc_spec[ref.url]
                if isinstance(spec, dict) and spec.get("keep") and ev.description:
                    # A course's own facts (when it starts, days, price: the AI's summary of a timetable, the
                    # "Kurs: 18.01–02.02.2027." line) stay first; the page's description of the course follows.
                    ev.description = f"{ev.description.strip()}\n\n{text}"
                else:
                    ev.description = text
                completed += 1
                break
    # The page's text may name the shop the source's lead did not: GCKiB Skrzyszów's feed gave two lines, its article
    # "Bilety … do nabycia: https://app.evently.pl/events/16005-…" (21.12.2026).
    for ev in events:
        if not ev.tickets and not ev.cancelled and (url := free_ticket(ev)):
            ev.tickets = url
            free += 1
    path.write_text(json.dumps(cache))
    return {"image_pages_fetched": len(todo), "images_filled": filled, "dead_images": dead_images,
            "descriptions_from_pages": completed, "dead_links": dead_links,
            "tickets_from_sources": free, "tickets_from_pages": found, "times_from_pages": timed,
            "free_from_pages": free_entry, "places_from_pages": placed, "prices_from_pages": priced,
            "pictures_from_articles": pictured, "documents_read": len(doc_todo),
            "documents_linked": len(from_pages)}


full_text_of = full_text  # enrich_images() has a parameter of that name
