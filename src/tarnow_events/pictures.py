"""Pictures inside an event's description and telling one picture from another (sizes of one WordPress upload)."""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Iterable
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from unidecode import unidecode


# A picture pasted into the page itself as src="data:image/jpeg;base64,…" (Pałac Młodzieży puts every
# poster in its articles and feed this way). It gets an address: the page's, with "#obraz-" and a hash of
# the picture. The mirror (mirror.py) downloads the page, takes the picture with that hash out of it and
# publishes our copy; until then the event shows no picture. Smaller inline pictures are lazy-loading
# placeholders and icons.
EMBEDDED_MIN = 20_000  # base64 characters, ~15 KB
EMBEDDED = "obraz-"
_DATA_IMG = re.compile(r"data:image/(?:png|jpe?g|webp|gif);base64,", re.I)


def embedded_hash(payload: str | bytes) -> str:
    if isinstance(payload, str):
        payload = payload.encode()
    return hashlib.sha256(re.sub(rb"\s|&#\w+;", b"", payload)).hexdigest()[:16]  # "&#10;": a line break


def embedded_ref(src: str) -> str | None:
    """"#obraz-<hash>" for an inline picture large enough to be a poster, to join to the page's address."""
    m = _DATA_IMG.match(src)
    if not m or len(src) - m.end() < EMBEDDED_MIN:
        return None
    return "#" + EMBEDDED + embedded_hash(src[m.end():])


def is_embedded(url: str | None) -> bool:
    return bool(url) and urlsplit(url).fragment.startswith(EMBEDDED)


def logo_like(img: str, declared: bool = False, pages: Iterable[str] = ()) -> bool:
    """A site's mark, not an event's picture: "logo" in the file name, or an SVG (logos, banners and
    decorations are) found among a page's pictures. Sites that put their logo in og:image (Gemini Park)
    still have the post's picture.
    declared: the source names it as the event's picture (a feed's media:content, og:image, WordPress's
    featured image). Then an SVG is a poster: the Tarnów library (and it.tarnow re-posting it) uploads every
    poster as an Inkscape SVG wrapping a JPEG.
    pages: the event's pages. A declared picture named after one of them is the event's own, "logo" or not: a
    club's mark as its meeting's featured image ("literacka-kawiarenka_logo2.svg" on
    /wydarzenia/literacka-kawiarenka-4); a site's logo never carries one event's name."""
    folder, _, name = urlsplit(img).path.lower().rpartition("/")
    if _EVENT_LOGO_FOLDER.search(folder):  # one event's own banner, whatever the shop calls it
        return False
    if declared and any(named_after(img, page) for page in pages):
        return False
    # Category icons a CMS puts on every news item of a kind (biecz.pl: /asp/pliki/_db_ikonki/kondolencje.png),
    # and emoji: WordPress feeds turn each into an <img> (s.w.org/images/core/emoji/17.0.2/72x72/1f4c5.png).
    return (name.endswith(".svg") and not declared) or named_placeholder(img) or bool(_ICON_FOLDER.search(folder))


def named_placeholder(img: str) -> bool:
    """Named as a site's mark or its stand-in for a missing picture: logo, placeholder, default, no image."""
    folder, _, name = urlsplit(img).path.lower().rpartition("/")
    return not _EVENT_LOGO_FOLDER.search(folder) and bool(_LOGO.search(name) or _PLACEHOLDER.search(name))


# "logo" as a word of the file name (logo.png, mck-logotyp.png, firmalogo.jpg), not inside one: every
# picture of halogorlice.info is named "…-halogorlice-info-<n>.jpg".


def named_after(img: str, page: str) -> bool:
    """The picture's file name carries two or more words of the page's address (its last part: the event's slug)."""
    slug = urlsplit(page).path.rstrip("/").rpartition("/")[2]
    words = {w for w in re.split(r"[^a-z]+", unidecode(slug).lower()) if len(w) >= 4}
    plain = unidecode(urlsplit(img).path.lower().rpartition("/")[2])
    return len(words) >= 2 and sum(w in plain for w in words) >= 2


# Where lazy-loading themes keep an <img>'s picture, with a placeholder (or nothing) in src. zegocina.pl's CMS uses
# data-lazyimage: its articles' programmes went unseen (20.12.2026).
LAZY_ATTRS = ("data-src", "data-lazy-src", "data-lazyimage", "data-original")


def img_attr(a: dict) -> str:
    """An <img>'s picture as written in its attributes (`a`): a lazy-loading attribute first, then src."""
    return next((s for k in (*LAZY_ATTRS, "src") if (s := (a.get(k) or "").strip())), "")


# A site's script serving its uploads resized: zegocina.pl's thumbmaker.php?src=…&w=1448 and joinimage.php?images=….
_RESIZER = re.compile(r"/[\w-]*(?:thumb|image|img|resize)[\w-]*\.php$", re.I)


def unwrap_resizer(url: str) -> str:
    """The upload itself for a resizer script's address (absolute): one picture under one name, whatever size the page
    asked for (the article's cover in its text is og:image's picture, not a second one)."""
    parts = urlsplit(url)
    if not _RESIZER.search(parts.path):
        return url
    query = parse_qs(parts.query)
    for key in ("src", "images", "image", "img", "file"):
        inner = (query.get(key) or [""])[0].strip()
        if inner and "," not in inner and _IMG_EXT.search(inner):  # joinimage.php joins several: no single upload
            return quote(urljoin(url, inner), safe=":/?&=%#+~@!$'()*,;")
    return url


def is_svg(img: str | None) -> bool:
    return bool(img) and urlsplit(img).path.lower().endswith(".svg")


# Also a WordPress plugin's or theme's own files: interface, not uploads (The Events Calendar's
# tribe-loading.gif spinner sits on every it.tarnow event page without a picture).
_LOGO = re.compile(r"(?:^|[^a-z])logo|logo(?:typ|[^a-z]|$)")
# A site's stand-in where an event has no picture: a church portal's listing cards show /static/placeholder.webp, a
# ticket shop's "not-found" image (21.12.2026); default.jpg, no-image.png, brak-zdjecia.jpg elsewhere.
_PLACEHOLDER = re.compile(r"placeholder|(?:^|[^a-z])(?:no[-_]?(?:image|img|photo|picture)|brak[-_]?(?:zdj|obraz|foto)"
                          r"|not[-_]?found|default(?:[^a-z]|$))")
_ICON_FOLDER = re.compile(r"ikon|icon|emoji|/wp-content/(?:plugins|themes)/")
# Evenea keeps each event's banner as /file/event/380818/logo/logo2_380818_20261117131430.png: an event's
# folder, not the site's mark.
_EVENT_LOGO_FOLDER = re.compile(r"/events?/\d+/logo$")


# WordPress serves one upload under several names: plakat.jpg, plakat-743x1024.jpg, plakat-scaled.jpg,
# plakat-scaled-e1792482722451.jpg (edited in the media library).
_WP_VARIANT = re.compile(r"(?:-\d+x\d+|-scaled|-e\d{9,})+(?=\.\w+$)")
_REUPLOAD = re.compile(r"-\d{1,2}(?=\.\w+$)")
_SIZE_NAME = re.compile(r"\d{2,5}x\d{2,5}(?:\.\w+)?")


def _key(url: str, loose: bool) -> str:
    # The file name only: a description often embeds the organiser's original (csm.tarnow.pl/uploads/…/x.jpg)
    # of the poster the calendar keeps a copy of (kultura.tarnow.pl/wp-content/uploads/x.jpg).
    parts = urlsplit(url)
    name = _WP_VARIANT.sub("", parts.path.rsplit("/", 1)[-1].lower())
    if _SIZE_NAME.fullmatch(name):
        # Named by its size only (samorzad.gov.pl's /photo/format/<id>/resolution/1920x810): the picture's id is the
        # longest part of its path; every size of one photo shares it, no two photos do.
        name = max(parts.path.lower().split("/")[:-1], key=len) or name
    if loose:  # the same file uploaded again: plakat-1.jpg
        name = _REUPLOAD.sub("", name)
    if is_embedded(url):  # pictures pasted into one page share its address
        name += "#" + parts.fragment
    return f"{name}?{parts.query}" if parts.query else name


def same_picture(a: str | None, b: str | None, loose: bool = False) -> bool:
    """The same picture, maybe in another size or on another site. loose: also when uploaded again (-1, -2):
    for the poster, not among the extra pictures, where foto-1.jpg and foto-2.jpg are two different ones."""
    return bool(a and b) and _key(a, loose) == _key(b, loose)


IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
_ATTR = re.compile(r"""([\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")
MAX_IMAGES = 8


_GALLERY = re.compile(r"""<(?:figure|div|ul)\b[^>]*\bclass\s*=\s*["'][^"']*\b(?:wp-block-gallery|gallery|tiled-gallery)\b""", re.I)


def _in_gallery(body: str) -> bool:
    """The body's first real picture is inside a gallery block (WordPress's wp-block-gallery & co.)."""
    gallery = _GALLERY.search(body)
    if not gallery:
        return False
    for tag in IMG_TAG.finditer(body):
        a = {m[0].lower(): html.unescape(m[1] or m[2] or m[3]) for m in _ATTR.findall(tag.group(0))}
        if _img_url(a, "https://x/"):
            return tag.start() > gallery.start()
    return False


def content_images(text: str | None, base: str) -> list[str]:
    """The pictures inside an event's description HTML (a programme, a price list, more posters), largest
    size of each. Icons, emoji, tracking pixels and logos are left out."""
    found: list[str] = []
    for tag in IMG_TAG.findall(text or ""):
        a = {m[0].lower(): html.unescape(m[1] or m[2] or m[3]) for m in _ATTR.findall(tag)}
        url = _img_url(a, base)
        if url and not any(same_picture(url, f) for f in found):
            found.append(url)
    return found[:MAX_IMAGES]


def _img_url(a: dict, base: str) -> str | None:
    """An <img>'s picture (attributes `a`), largest size of a srcset; None for icons, emoji, tracking pixels,
    logos and inline placeholders. A poster pasted in as inline data is the page's address + embedded_ref()."""
    if any((a.get(d) or "").isdigit() and int(a[d]) < 150 for d in ("width", "height")) \
            or any(c in (a.get("class") or "") for c in ("emoji", "wp-smiley")):
        return None
    best, best_w = img_attr(a), 0
    for cand in (a.get("data-srcset") or a.get("srcset") or "").split(","):
        parts = cand.split()
        if len(parts) == 2 and parts[1][:-1].isdigit() and parts[1].endswith("w") and int(parts[1][:-1]) > best_w:
            best, best_w = parts[0], int(parts[1][:-1])
    best = best.strip()
    if best.startswith("data:"):
        best = embedded_ref(best) or ""
    if not best:
        return None
    url = unwrap_resizer(urljoin(base, best))
    return None if logo_like(url) else url


def _words(text: str) -> tuple[str, ...]:
    return tuple(re.sub(r"[^a-z0-9]+", " ", unidecode(text).lower()).split())


def listing_images(page_html: str, base: str, selector: str | None = None) -> dict[tuple[str, ...], str]:
    """The posters on an events listing, by the words of their alt text: a ticket shop's card shows
    <img alt="Mościce na fali-Karnet">, while the AI reading the page's text only gets the title.
    An alt used for different pictures (a "plakat" on every card) tells nothing and is left out."""
    tree = HTMLParser(page_html)
    roots = (tree.css(selector) if selector else []) or [tree.root]
    found: dict[tuple[str, ...], str] = {}
    ambiguous: set[tuple[str, ...]] = set()
    for root in roots:
        for node in root.css("img"):
            a = node.attributes
            key = _words(a.get("alt") or a.get("title") or "")
            url = _img_url(a, base)
            if not key or not url:
                continue
            if key in found and not same_picture(found[key], url):
                ambiguous.add(key)
            found.setdefault(key, url)
    return {k: v for k, v in found.items() if k not in ambiguous}


def _contains(longer: tuple[str, ...], shorter: tuple[str, ...]) -> bool:
    n = len(shorter)
    return any(longer[i:i + n] == shorter for i in range(len(longer) - n + 1))


def listing_picture(title: str | None, posters: dict[tuple[str, ...], str]) -> str | None:
    """The listing's poster for an event: alt text equal to its title, else one containing it or contained
    in it (the AI shortens or adds a word) when the shorter has 3+ words. Two different posters fitting
    equally well: none."""
    words = _words(title or "")
    if not words:
        return None
    if words in posters:
        return posters[words]
    fits = [(len(k), url) for k, url in posters.items()
            if min(len(k), len(words)) >= 3 and (_contains(words, k) or _contains(k, words))]
    if not fits:
        return None
    best = max(n for n, _ in fits)
    urls = {url for n, url in fits if n == best}
    return urls.pop() if len(urls) == 1 else None


def section_images(page_html: str, base: str, selector: str | None = None) -> list[tuple[tuple[str, ...], str]]:
    """The pictures that head a listing's sections, each with the words of the text under it up to the next
    picture: a school's page of courses shows a banner over each kind ("bannnerseminarium.png" over "SEMINARIUM
    … 1. Wybrane zagadnienia z prawa medycznego 18.12.2026", 18.12.2026), its alt text only the file's name.
    A picture shown more than once on the page (the menu's icons) heads nothing; the same file in another folder
    (the banner again in the page's slider) is another picture."""
    tree = HTMLParser(page_html)
    roots = (tree.css(selector) if selector else []) or [tree.root]
    out: list[tuple[tuple[str, ...], str]] = []
    for root in roots:
        body = root.html or ""
        tags = list(IMG_TAG.finditer(body))
        urls = [_img_url({k.lower(): v1 or v2 or v3 for k, v1, v2, v3 in _ATTR.findall(m.group(0))}, base)
                for m in tags]
        for i, (m, url) in enumerate(zip(tags, urls)):
            if not url or logo_like(url) or urls.count(url) > 1:
                continue
            end = tags[i + 1].start() if i + 1 < len(tags) else len(body)
            text = html.unescape(re.sub(r"<[^>]+>", " ", body[m.end():end]))
            if words := _words(text):
                out.append((words, url))
    return out


def section_pictures(titles: list[str | None], sections: list[tuple[tuple[str, ...], str]]) -> dict[str, str]:
    """{title: the picture over the section whose text names it}; named in several, the one naming it nearest its top
    ("Pierwsza pomoc BLS + AED" heads its own section and is listed inside the advanced course's). Only when the events
    fall under two pictures or more: one picture over all of them is the page's banner, not theirs."""
    found: dict[str, str] = {}
    for title in titles:
        words = _words(title or "")
        if len(words) < 2:
            continue
        at = [(i, url) for key, url in sections
              for i in [next((i for i in range(len(key) - len(words) + 1) if key[i:i + len(words)] == words), -1)]
              if i >= 0]
        first = min((i for i, _ in at), default=-1)
        urls = {url for i, url in at if i == first}
        if len(urls) == 1:
            found[title] = urls.pop()
    return found if len(set(found.values())) >= 2 else {}


_IMG_EXT = re.compile(r"\.(?:jpe?g|png|webp|gif|avif)(?:$|\?)", re.I)


def feed_picture(entry, base: str) -> str | None:
    """A feed item's own picture: an image enclosure or media:content (usually full size), else the first real
    picture in its HTML (largest size), else media:thumbnail. `entry` is a feedparser entry or a dict like one."""
    for m in [*(entry.get("enclosures") or []), *(entry.get("media_content") or [])]:
        url = (m.get("href") or m.get("url") or "").strip()
        kind = (m.get("type") or m.get("medium") or "").lower()
        if url and (kind.startswith("image") or (not kind and _IMG_EXT.search(url))) \
                and not logo_like(url, declared=True):
            return urljoin(base, url)
    bodies = [c.get("value", "") for c in entry.get("content") or []] + [entry.get("summary") or ""]
    for body in bodies:
        if pics := content_images(body, base):
            if _in_gallery(body):
                # A gallery's first photo is one of many (Gemini Park's "Świąteczne Targi Włoskie": jars on a
                # stand); the article's page shows its poster above it, and enrich_images reads it (14.12.2026).
                return None
            return pics[0]
    for m in entry.get("media_thumbnail") or []:
        if (url := (m.get("url") or "").strip()) and not logo_like(url, declared=True):
            return urljoin(base, url)
    return None
