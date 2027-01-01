"""Our own copies of the events' pictures.

The pages used to show each poster straight from the organiser's site, so every visitor's browser
fetched it from there: a load on small municipal and culture servers that never agreed to host our
traffic, and a broken picture whenever they renamed or removed a file. Now every picture is
downloaded once, shrunk to at most MAX_SIDE px and re-encoded as WebP (a 330 KB poster becomes
~100 KB: a year of archived pages has to fit in GitHub Pages' 1 GB), kept in cache/img/ (the
workflow's cache) and published under /img/.

Events, feeds, pages and the page archive then carry our address. A picture an earlier build
published that is missing from the cache (a lost Actions cache) is fetched back from our own site,
never from the organiser. A picture that cannot be downloaded (a network error, a
timeout) keeps its original address for now and is tried again in the next build.

Pictures from the owner's forms (sheet.py) come from Google Drive. Their addresses are private: one
without a copy is left out, never published or logged in full. Their copies must be large enough to look
sharp in the promotion banner (`extra_min_side`).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat
from unidecode import unidecode

from . import churches, http
from .models import TZ, Event
from .pictures import embedded_hash, is_embedded, named_placeholder

log = logging.getLogger(__name__)

try:  # iPhone photos uploaded through the owner's forms are HEIC, which Pillow cannot open on its own
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # without it a HEIC file is just an unreadable picture
    pass

FOLDER = "img"  # in the cache and on the site
MAX_SIDE = 1400  # px, longer side: posters stay readable in the lightbox
QUALITY = 80
# Pictures only of events over for half a year (owner, 28.12.2026): smaller copies, all of them kept. Their pages stay for a
# year, and with every picture whole they would fill GitHub Pages' 1 GB.
OLD_DAYS = 183
OLD_SIDE, OLD_QUALITY = 800, 70
MAX_BYTES = 25 * 1024 * 1024  # a download larger than this is not a poster
RETRY_AFTER = 20 * 3600  # a failed download is tried again by the next daily build
KEEP_UNUSED = 30 * 86400  # a copy no event or archived page has used for this long is deleted
MAX_DOWNLOADS = 1200  # per build; the first build copies the whole calendar and archive
WORKERS = 6
_NAME = re.compile(r"[0-9a-f]{20}\.webp")
# An SVG poster: the Tarnów library uploads each one as an Inkscape file wrapping a JPEG.
# Inkscape breaks the base64 into lines with XML entities ("...AAAE&#10;..."): those are part of it.
_EMBEDDED = re.compile(rb"data:image/(?:png|jpe?g|webp|gif);base64,((?:[A-Za-z0-9+/=\s]|&#(?:10|13|x[aAdD]);)+)")
_ACCEPT = {"Accept": "image/webp,image/png,image/jpeg,image/gif,image/*;q=0.8,*/*;q=0.5"}


def file_name(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:20] + ".webp"


_PRIVATE_HOSTS = ("drive.google.com", "docs.google.com", "drive.usercontent.google.com")


def is_private(url: str | None) -> bool:
    """An address from the owner's forms (Google Drive): published only as our copy, never as itself."""
    return bool(url) and (urlsplit(url).hostname or "") in _PRIVATE_HOSTS


def shown(url: str) -> str:
    """How an address may appear in the log: a private one only by a short hash of it."""
    return f"prywatny obraz {hashlib.sha256(url.encode()).hexdigest()[:8]}" if is_private(url) else url


def _unwrap(data: bytes) -> bytes:
    """An SVG gives its largest embedded picture; anything else is returned as it is."""
    if data.lstrip()[:1] == b"<":
        pics = [base64.b64decode(re.sub(rb"\s|&#\w+;", b"", m)) for m in _EMBEDDED.findall(data)]
        if not pics:
            raise ValueError("SVG without an embedded picture")
        data = max(pics, key=len)
    return data


def source_size(data: bytes) -> tuple[int, int]:
    """The picture's size before shrinking (width, height), read from its header only."""
    with Image.open(io.BytesIO(_unwrap(data))) as im:
        return im.size


def encode(data: bytes, side: int = MAX_SIDE, quality: int = QUALITY) -> bytes:
    """The picture as WebP, at most `side` px on its longer side, upright. An SVG gives its largest
    embedded picture; anything else that is not a picture raises."""
    data = _unwrap(data)
    with Image.open(io.BytesIO(data)) as im:
        im.draft(None, (side, side))  # a large JPEG is decoded at a reduced scale right away
        pic = ImageOps.exif_transpose(im)  # phone photos carry their rotation in EXIF
        pic = pic.convert("RGBA" if pic.has_transparency_data else "RGB")
        pic.thumbnail((side, side), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        pic.save(out, "WEBP", quality=quality, method=5)
        return out.getvalue()


# Two of an event's pictures showing the same poster: each site's copy of one file under its own name
# (it.tarnow.pl's TOK-2-1086x1536-1.webp and kultura.tarnow.pl's poster of the same concert), which
# pictures.same_picture cannot tell from the names. Compared from our copies: a gradient hash of the whole
# picture, then every 8×8 px area of both at 256×256, because posters of one series differ only in a line:
# the library's "Szkoła angielskiego z innej bajki" for two branches and dates is 2 bits apart in the hash,
# but an area of 13+; the two copies of one poster stay within 12 even when one was cut a little differently.
_HASH_SIDE = 16  # a 256-bit hash
SAME_HASH_BITS = 8
_AREA_SIDE, _AREA = 256, 8
SAME_AREA_DIFF = 12  # of 255: mean grey difference in the most different area
SAME_RATIO = 0.05
# The same poster in other colours: a print file (CMYK) turned into a web picture by two programs came out in two
# greens ("Mościce kolędują", 28.12.2026), 14 in every area of the plain background and nothing in its text. So for
# what the check above calls different, the shapes alone are compared: each picture less its own blurred self, at
# _DETAIL_SIDE px, both first brought to the smaller one's size (a sharper copy has more detail). Measured on 2,900
# pictures: a poster's two copies are mostly within 15, and one digit of the hour changed gives 28 or more. Only for
# pictures large enough to show a changed digit.
RECOLOURED_HASH_BITS = 16  # a plain background's bits are chance: other colours flip some
RECOLOURED_MIN_SIDE = 500  # px, shorter side of both
RECOLOURED_AREA_DIFF = 18
_DETAIL_SIDE, _DETAIL_AREA = 768, 8
# A crop of another picture: ticket shops and portals cut the organiser's poster to their own shapes (16:9, 2:1, a
# square), which the whole-frame comparison above never matches (a concert's poster was shown ten times, 21.12.2026).
# The narrower picture is slid along the other at the side both keep whole (_CROP_SIDE px there), and must match it
# everywhere at one place: in mean (CROP_MEAN_DIFF) and in each _CROP_AREA px square (CROP_AREA_DIFF), over at least
# CROP_COVER of the other's length. A picture with hardly any contrast (a plain background) matches anything: never.
_CROP_SIDE, _CROP_AREA = 64, 8
CROP_MEAN_DIFF = 6
CROP_AREA_DIFF = 20
CROP_COVER = 0.3
CROP_CONTRAST = 12  # grey levels, standard deviation
# Of a crop and the whole picture, the whole one is kept (the poster's date and place are on it) unless it has under
# this many pixels for each of the crop's along the side both keep.
CROP_SHARPER = 0.5


class _Look:
    """What two copies are compared by."""

    def __init__(self, path: Path):
        self.path = path
        with Image.open(path) as im:
            self.size = im.size
            grey = im.convert("L")
        small = grey.resize((_HASH_SIDE + 1, _HASH_SIDE), Image.Resampling.LANCZOS).tobytes()
        self.hash = 0
        for y in range(_HASH_SIDE):
            row = small[y * (_HASH_SIDE + 1):(y + 1) * (_HASH_SIDE + 1)]
            for x in range(_HASH_SIDE):
                self.hash = self.hash << 1 | (row[x] < row[x + 1])
        self.areas = grey.resize((_AREA_SIDE, _AREA_SIDE), Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(1.5))
        grey.thumbnail((4 * _CROP_SIDE, 4 * _CROP_SIDE), Image.Resampling.BOX)
        self.grey = grey

    @property
    def pixels(self) -> int:
        return self.size[0] * self.size[1]

    @property
    def ratio(self) -> float:
        return self.size[0] / self.size[1]

    def same(self, other: _Look) -> bool:
        """The same picture: the same frame, or one a crop of the other."""
        (w, h), (ow, oh) = self.size, other.size
        if abs(w * oh / (h * ow) - 1) > SAME_RATIO:
            return self.crop_of(other) is not None or other.crop_of(self) is not None
        bits = (self.hash ^ other.hash).bit_count()
        if bits <= SAME_HASH_BITS:
            diff = ImageChops.difference(self.areas, other.areas)
            side = _AREA_SIDE // _AREA
            if max(diff.resize((side, side), Image.Resampling.BOX).tobytes()) <= SAME_AREA_DIFF:
                return True
        return bits <= RECOLOURED_HASH_BITS and self.recoloured(other)

    def recoloured(self, other: _Look) -> bool:
        """The same shapes everywhere, whatever the colours. Reads both files again: few pairs get here."""
        if min(*self.size, *other.size) < RECOLOURED_MIN_SIDE:
            return False
        size = min(self.size, other.size)
        diff = ImageChops.difference(self._detail(size), other._detail(size))
        side = _DETAIL_SIDE // _DETAIL_AREA
        return max(diff.resize((side, side), Image.Resampling.BOX).tobytes()) <= RECOLOURED_AREA_DIFF

    def _detail(self, size: tuple[int, int]) -> Image.Image:
        """The picture's edges and letters around mid grey, without its light and dark areas."""
        with Image.open(self.path) as im:
            grey = im.convert("L")
        if grey.width > size[0]:
            grey = grey.resize(size, Image.Resampling.BOX)
        shrinks = min(size) >= _DETAIL_SIDE
        grey = grey.resize((_DETAIL_SIDE, _DETAIL_SIDE), Image.Resampling.BOX if shrinks else Image.Resampling.BICUBIC)
        grey = grey.filter(ImageFilter.GaussianBlur(1))
        return ImageChops.subtract(grey, grey.filter(ImageFilter.GaussianBlur(4)), 1, 128)

    def _scaled(self, across: bool) -> Image.Image:
        """The picture _CROP_SIDE px wide (across) or high, blurred a little: crops cut at any pixel."""
        w, h = self.size
        size = (_CROP_SIDE, max(1, round(_CROP_SIDE * h / w))) if across else (max(1, round(_CROP_SIDE * w / h)), _CROP_SIDE)
        return self.grey.resize(size, Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(0.7))

    def crop_of(self, other: _Look) -> float | None:
        """This picture is the other with its top and bottom (or its sides) cut off: how many of the other's pixels
        stand for one of this one's along the side both keep whole. None: not a crop of it."""
        across = self.ratio > other.ratio * (1 + SAME_RATIO)  # wider: the top and bottom were cut
        if not across and self.ratio >= other.ratio * (1 - SAME_RATIO):
            return None
        a, b = self._scaled(across), other._scaled(across)
        length, room = (a.height, b.height) if across else (a.width, b.width)
        if length < CROP_COVER * room or ImageStat.Stat(a).stddev[0] < CROP_CONTRAST:
            return None
        best: tuple[float, Image.Image] | None = None
        for at in range(room - length + 1):
            window = b.crop((0, at, _CROP_SIDE, at + length) if across else (at, 0, at + length, _CROP_SIDE))
            diff = ImageChops.difference(a, window)
            mean = ImageStat.Stat(diff).mean[0]
            if best is None or mean < best[0]:
                best = (mean, diff)
        assert best is not None
        mean, diff = best
        if mean > CROP_MEAN_DIFF:
            return None
        areas = diff.resize((max(1, diff.width // _CROP_AREA), max(1, diff.height // _CROP_AREA)), Image.Resampling.BOX)
        if max(areas.tobytes()) > CROP_AREA_DIFF:
            return None
        return other.size[0] / self.size[0] if across else other.size[1] / self.size[1]

    def better_copy(self, other: _Look) -> bool:
        """Of two copies of one picture, this one is to be kept: the larger one of the same frame; of a crop and the
        whole, the whole one unless it is much less sharp."""
        if (scale := other.crop_of(self)) is not None:  # the other is cut out of this one
            return scale >= CROP_SHARPER
        if (scale := self.crop_of(other)) is not None:  # this one is cut out of the other
            return scale < CROP_SHARPER
        return self.pixels > other.pixels


# The main picture, chosen from an event's pictures by how it looks, not only by which source gave it: the theatre's
# web banner (600×399) stood over the play's poster (980×1400) that a city portal gave (21.12.2026). A small banner
# gives way to a poster at least as long; a small picture to one twice its pixels and BIG_PICTURE long. Not to the
# place's picture: a city calendar's 240×157 painting of a permanent exhibition gave way to the museum branch's
# 1024×576 photo of its building (22.12.2026; Event.place_pictures).
BANNER = 1.3  # width over height: a banner
POSTER = 1.1  # at most: a poster, portrait or near-square
SMALL_BANNER = 1000  # px, longer side: a banner this small gives way to a poster
SMALL_PICTURE = 800  # px, longer side
BIG_PICTURE = 900
# One picture on this many events of one source, each of another title: the source's stock picture or its mark (a
# school's office stock photo on all of its 13 courses), never an event's main picture while it has
# another; kept when it has none.
STOCK_EVENTS = 4


def _better_main(new: _Look, main: _Look) -> bool:
    longer, main_longer = max(new.size), max(main.size)
    if main.ratio >= BANNER and new.ratio <= POSTER and main_longer < SMALL_BANNER and longer >= main_longer:
        return True
    return main_longer < SMALL_PICTURE and new.pixels >= 2 * main.pixels and longer >= BIG_PICTURE


def _download(url: str) -> bytes:
    # A site only the proxy can reach (it refuses or times out here) has its pictures copied from the proxy's copy:
    # a portal's five pictures stayed on its site, which visitors' browsers loaded from there (21.12.2026). Not in
    # the copy yet: on the proxy's next list, and tried directly meanwhile.
    if http._on_proxied_host(url) and (resp := http.from_proxy(url, render=False)) is not None:
        resp.raise_for_status()
        if len(resp.content) > MAX_BYTES:
            raise ValueError("too large")
        return resp.content
    with http.client().stream("GET", url, headers=_ACCEPT, timeout=httpx.Timeout(30.0, connect=15.0)) as r:
        r.raise_for_status()
        if int(r.headers.get("Content-Length") or 0) > MAX_BYTES:
            raise ValueError("too large")
        data = bytearray()
        for chunk in r.iter_bytes():
            data += chunk
            if len(data) > MAX_BYTES:
                raise ValueError("too large")
        return bytes(data)


# A WordPress (or similar) resized copy: plakat-272x175.png. Without the size it is the uploaded file: tried first,
# the given one when there is none (a name that only looks like a size). 10.12.2026: thumbnails were the posters.
SIZED = re.compile(r"-\d{2,4}x\d{2,4}(?=\.(?:jpe?g|png|webp|gif)(?:$|\?))", re.I)
# The gminas' CMS (skrzyszow.pl) keeps the size in a folder: /mfiles/271/3/3093/i/272-175/plakat.png, a cropped
# 272×175 thumbnail in its RSS, of /mfiles/271/3/3093/i/plakat.png. A crop is not "the same picture" to the pixel
# comparison below, so the thumbnail stood as the poster beside the organiser's full one (21.12.2026).
SIZE_FOLDER = re.compile(r"(/mfiles/(?:\d+/)+i)/\d{1,4}-\d{1,4}(?=/[^/]+$)")
# eZ Publish (tarnow.pl) names a resized copy by a folder: /storage/images/_aliases/heighten_200_filter/8/5/3/2/… is a
# 133×200 px copy of /storage/images/8/5/3/2/… (1024×1536); a news list's thumbnail stood as the poster (21.12.2026).
EZ_ALIAS = re.compile(r"(/storage/images)/_aliases/[\w-]+(?=/)")
# Symfony's LiipImagine serves a filtered copy under /media/cache/<filter>/ (or /media/cache/resolve/<filter>/) and
# the upload itself at the path after it: a culture centre's listing gave /media/cache/widen_768/media/event/79/x.jpg
# (768×432) for its /media/event/79/x.jpg (1672×941, 21.12.2026).
LIIP_CACHE = re.compile(r"/media/cache/(?:resolve/)?[\w-]+(?=/)")
# A thumbnail folder beside the upload: a county's news gives /media/assets/News/thumbnail/x.jpg as its picture, of
# /media/assets/News/x.jpg (21.12.2026). Tried first; the thumbnail stays when no such upload exists (_fetch).
THUMB_FOLDER = re.compile(r"/(?:thumbnails?|thumbs?|miniatur[ay]?)(?=/[^/]+$)", re.I)
# Facebook's CDN names the size a page shows a picture at in ctp= (s173x172 on a Page's list of events), outside
# the address's signature: without it the picture comes at its largest (the list's 173×119 card is 1590×1096).
FB_CDN = re.compile(r"(?:^|\.)fbcdn\.net$")
_CLIENT_SIZE = re.compile(r"(?:^|&)ctp=[^&]*")


def unsized(url: str) -> str | None:
    parts = urlsplit(url)
    path = THUMB_FOLDER.sub("", LIIP_CACHE.sub("", EZ_ALIAS.sub(r"\1", SIZE_FOLDER.sub(r"\1", SIZED.sub("", parts.path)))))
    query = parts.query
    if FB_CDN.search(parts.hostname or ""):
        query = _CLIENT_SIZE.sub("", query).lstrip("&")
    return parts._replace(path=path, query=query).geturl() if (path, query) != (parts.path, parts.query) else None


# Facebook signs its pictures' addresses for a few days: oe= is when this one ends (hex seconds), after it a 403. The
# file's name stays the photo's own: one photo comes under a new address on every page and every day.
_EXPIRES = re.compile(r"(?:^|&)oe=([0-9A-Fa-f]{8})(?:&|$)")


def expired(url: str | None, now: float | None = None) -> bool:
    """A Facebook picture's address past its time: nothing can be fetched from it any more."""
    parts = urlsplit(url or "")
    m = _EXPIRES.search(parts.query) if FB_CDN.search(parts.hostname or "") else None
    return bool(m) and int(m[1], 16) <= (time.time() if now is None else now)


_CUT_OUT = re.compile(r"(?:^|&)stp=c\d")


def cut_out(url: str | None) -> bool:
    """A Facebook address of a part of the photo only: a Page's list shows a square poster's middle on its cards
    (stp=c0.195.1254.865a: After Party, 1.1.2027). Signed: the whole photo cannot be had from it."""
    parts = urlsplit(url or "")
    return bool(FB_CDN.search(parts.hostname or "") and _CUT_OUT.search(parts.query))


def fb_photo(url: str | None) -> str | None:
    """The Facebook photo's file name, the same in each of its addresses; None for any other picture."""
    parts = urlsplit(url or "")
    return parts.path.rpartition("/")[2] or None if FB_CDN.search(parts.hostname or "") else None


def photo_copies(urls: dict[str, dict], store: Path) -> dict[str, str]:
    """{Facebook photo: our copy's file} from the index, the largest copy of each (a list's card is a crop)."""
    best: dict[str, tuple[int, str]] = {}
    for url, entry in urls.items():
        name = entry.get("f")
        if name and (photo := fb_photo(url)) and (store / name).exists():
            w, h = entry.get("size") or (0, 0)
            best[photo] = max(best.get(photo, (-1, "")), (w * h, name))
    return {photo: name for photo, (_, name) in best.items()}


def copied_photos(cache_dir: Path, crops: bool = False) -> set[str]:
    """The Facebook photos we have a whole copy of, under any of their addresses; crops: a list's crop is enough."""
    store = cache_dir / FOLDER
    try:
        urls = json.loads((store / "index.json").read_text()).get("urls", {})
        return set(photo_copies({u: entry for u, entry in urls.items() if crops or not cut_out(u)}, store))
    except (OSError, ValueError):
        return set()


def _fetch(url: str) -> bytes:
    """The picture behind an event's address: the file, or for a page's "#obraz-<hash>" (pictures.embedded_ref)
    the inline picture with that hash, taken out of the page."""
    if not is_embedded(url):
        if original := unsized(url):
            try:
                return _download(original)
            except Exception:  # noqa: BLE001 - no such upload: the resized one
                pass
        return _download(url)
    page, _, fragment = url.partition("#")
    for payload in _EMBEDDED.findall(_download(page)):
        if fragment.endswith(embedded_hash(payload)):
            return base64.b64decode(re.sub(rb"\s|&#\w+;", b"", payload))
    raise ValueError("the inline picture is no longer on the page")


def stock_pictures(events: list[Event]) -> set[str]:
    """The pictures one source puts on STOCK_EVENTS or more events of other titles (each title once: a play's
    performances share its poster)."""
    titles: dict[tuple[str, str], set[str]] = {}
    for e in events:
        title = " ".join(unidecode(e.title or "").lower().split())
        for url in {u for u in (e.image, *e.images) if u}:
            for sid in {r.source_id for r in e.all_sources()}:
                titles.setdefault((sid, url), set()).add(title)
    return {url for (_, url), seen in titles.items() if len(seen) >= STOCK_EVENTS}


def _is_webp(data: bytes) -> bool:
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def mirror_pictures(events: list[Event], archived: dict[str, dict], out: Path, cache_dir: Path, base: str,
                    max_downloads: int = MAX_DOWNLOADS, extra: dict[str, str | None] | None = None,
                    extra_min_side: int = 800) -> dict:
    """Point the pictures of today's events and of the archived pages (archive.py records, changed in
    place) at our copies, and publish those copies in out/img/.

    `extra`: further original addresses to copy after those (the owner's form pictures). On return each
    value is our published address, or None: not copied, or smaller than `extra_min_side` on its longer
    side. The copy itself is kept either way (an event may use it), and its size is remembered."""
    extra = {} if extra is None else extra
    store = cache_dir / FOLDER
    store.mkdir(parents=True, exist_ok=True)
    index_path = store / "index.json"
    try:
        index = json.loads(index_path.read_text())
    except (OSError, ValueError):
        index = {}
    # urls: original address -> {f: our file (None: not copied), t: when last tried}; used: file -> when last used
    urls: dict[str, dict] = index.get("urls", {})
    used_at: dict[str, float] = index.get("used", {})
    # Copies made smaller (OLD_DAYS): file -> when, or when its original was last asked for again
    small: dict[str, float] = index.get("small", {})
    now = time.time()
    prefix = f"{base}/{FOLDER}/"
    host = urlsplit(base).hostname

    def own(url: str) -> str | None:
        """Our file's name when the address is one we published (this site, or one of its earlier addresses)."""
        folder, _, name = urlsplit(url).path.rpartition("/")
        if not _NAME.fullmatch(name) or not folder.endswith(f"/{FOLDER}"):
            return None
        return name if url.startswith(prefix) or urlsplit(url).hostname == host or (store / name).exists() else None

    def have(name: str | None) -> bool:
        return bool(name) and (store / name).exists()

    records = [rec["event"] for rec in archived.values()]
    current = {u for e in events for u in (e.image, *e.images)} | set(extra)
    wanted: dict[str, None] = {}  # today's events first: they get the per-build download budget first
    for url in [u for e in events for u in (e.image, *e.images)] + \
               [u for r in records for u in (r.get("image"), *(r.get("images") or []))] + list(extra):
        if url and url.startswith("http") and not churches.church_of(url):  # ours already (an archived page's)
            wanted[url] = None

    lost = not urls  # no index: a lost cache (or the first build), so the site may already have our copies
    restore: list[str] = []
    todo: list[str] = []
    for url in wanted:
        if (name := own(url)) is not None:
            if not have(name):
                restore.append(url)
            continue
        entry = urls.get(url)
        if expired(url, now) and not lost:  # its copy, or another address's of the same photo, or none: local()
            continue
        # An old event's small copy that an event of today uses again: the whole picture once more.
        again = (entry is not None and url in current and entry.get("f") in small
                 and now - small[entry["f"]] > RETRY_AFTER)
        # A resized copy (-272x175) taken before the original was tried first: copied once more.
        if entry and have(entry.get("f")) and not again and not (unsized(url) and not entry.get("o")):
            continue
        # A picture on a site only the proxy reaches: again as soon as the proxy's copy has it, and kept on its list
        # until then.
        proxied = entry is not None and not entry.get("f") and http._on_proxied_host(url)
        if proxied and not http.proxy_has(url):
            http.want(url)
        if (entry is None or entry.get("f") or now - entry.get("t", 0) > RETRY_AFTER
                or (proxied and http.proxy_has(url))) and len(todo) < max_downloads:
            todo.append(url)

    sizes: dict[str, list[int]] = {}  # every downloaded picture's size before shrinking (the promotion minimum)

    def copy(url: str) -> tuple[str, str | None]:
        name = file_name(url)
        if lost and fetch_back(prefix + name, quiet=True):
            return url, name
        if expired(url, now):
            return url, None
        try:
            data = _fetch(url)
            try:
                sizes[url] = list(source_size(data))
            except Exception:  # noqa: BLE001 - encode() below says what is wrong with it
                pass
            (store / name).write_bytes(encode(data))
            return url, name
        except Exception as e:  # a broken or missing picture must never break the build
            # A private address is not logged, and neither is an error text that may contain it.
            log.info("pictures: cannot copy %s: %s", shown(url), type(e).__name__ if is_private(url) else e)
            return url, None

    def fetch_back(url: str, quiet: bool = False) -> bool:
        """A copy published by an earlier build, from our own site."""
        try:
            data = http.get(url, retries=0 if quiet else 1).content
            if not _is_webp(data):
                raise ValueError("not a WebP file")
            (store / urlsplit(url).path.rpartition("/")[2]).write_bytes(data)
            return True
        except Exception as e:
            if not quiet:
                log.warning("pictures: our copy %s is in neither the cache nor the site: %s", url, e)
            return False

    with ThreadPoolExecutor(WORKERS) as pool:
        copied = list(pool.map(copy, todo))
        restored = sum(pool.map(fetch_back, restore))
    for url, name in copied:
        if name is None and have((urls.get(url) or {}).get("f")):
            if urls[url]["f"] in small:
                small[urls[url]["f"]] = now
            urls[url]["o"] = 1  # its original, tried once more, cannot be had (an expired address): the copy stays
            continue
        small.pop(name, None)
        urls[url] = {"f": name, "t": now, **({"o": 1} if unsized(url) else {})}
        if url in sizes:
            urls[url]["size"] = sizes[url]
    # Every copy's size, those made before sizes were recorded too (three in four had none, so images.py's tiny()
    # never knew a 240×157 picture for one): measured from our file, which is the source's size up to MAX_SIDE.
    for entry in urls.values():
        if not entry.get("size") and have(entry.get("f")):
            try:
                with Image.open(store / entry["f"]) as im:
                    entry["size"] = list(im.size)
            except Exception:  # noqa: BLE001 - unreadable: treated as unmeasured
                pass

    published: set[str] = set()
    photos = photo_copies(urls, store)

    def local(url: str | None) -> str | None:
        """Our address for the picture; the original while it has no copy (an inline one has no address to
        show then); None for a copy of ours that is lost. A Facebook photo without a copy of this address: the
        copy of another of its addresses; None once the address has expired (a broken picture, 24.12.2026)."""
        if not url:
            return url
        if church := churches.church_of(url):
            return churches.address(church, base)
        if (name := own(url)) is not None:
            if not have(name):
                return None
        elif have(name := (urls.get(url) or {}).get("f")):
            pass
        elif name := photos.get(fb_photo(url) or ""):
            pass
        else:
            return None if is_embedded(url) or is_private(url) or expired(url, now) else url
        return prefix + name

    looks: dict[str, _Look | None] = {}
    same = 0

    def look(pic: str) -> _Look | None:
        """None for a picture still on its site (not compared) or a copy that cannot be read."""
        if not pic.startswith(prefix):
            return None
        name = pic[len(prefix):]
        if name not in looks:
            try:
                looks[name] = _Look(store / name)
            except Exception as e:
                log.info("pictures: cannot compare %s: %s", name, e)
                looks[name] = None
        return looks[name]

    def distinct(pics: list[str], poor: set[str]) -> list[str]:
        """Each picture once: a later copy of an earlier one is left out, and the larger of the two is kept
        in the earlier one's place. A picture is `poor` only when each of its copies is (the place's page showing
        the exhibition's poster too: still the poster)."""
        nonlocal same
        kept: list[str] = []
        for pic in pics:
            if pic in kept:
                continue
            mine = look(pic) if len(pics) > 1 else None
            for i, other in enumerate(kept):
                theirs = look(other) if mine else None
                if theirs and mine.same(theirs):
                    same += 1
                    if not (pic in poor and other in poor):
                        poor.discard(pic)
                        poor.discard(other)
                    if mine.better_copy(theirs):
                        kept[i] = pic
                    break
            else:
                kept.append(pic)
        return kept

    def main_first(pics: list[str], poor: set[str]) -> list[str]:
        """The event's pictures with the best one first: not a stock picture, a placeholder or the place's
        (`poor`) while there is another; one we have a copy of over one still on its site (a venue's renamed upload
        404s, and its site may refuse others' pages: a card showed no picture, its copies under it, 22.12.2026);
        a poster or a larger picture over a small banner (_better_main)."""
        good = [p for p in pics if p not in poor] or pics
        good = [p for p in good if p.startswith(prefix)] or good
        main = good[0]
        if (mine := look(main)) is not None:
            better = [(p, theirs) for p in good[1:] if (theirs := look(p)) is not None and _better_main(theirs, mine)]
            if better:
                main = max(better, key=lambda pl: (pl[1].ratio <= POSTER, pl[1].pixels))[0]
        return [main, *(p for p in pics if p != main)]

    def localize(image: str | None, images: list[str], stock: set[str] = frozenset(),
                 place: Iterable[str] = ()) -> tuple[str | None, list[str]]:
        poor = {p for u in [image, *images] if u and (u in stock or named_placeholder(u) or u in place)
                and (p := local(u))}
        pics = distinct([p for p in map(local, [image, *images]) if p], poor)
        if image and len(pics) > 1:
            pics = main_first(pics, poor)
        published.update(p[len(prefix):] for p in pics if p.startswith(prefix))
        return (pics[0], pics[1:]) if image and pics else (None, pics)

    stock = stock_pictures(events)
    if stock:
        log.info("pictures: %d stock pictures (each on %d+ events of one source): not an event's main picture "
                 "while it has another", len(stock), STOCK_EVENTS)
    for e in events:
        e.image, e.images = localize(e.image, e.images, stock, e.place_pictures)
    whole = set(published)  # the pictures shown at full size: today's events', and those of events not over for long
    cutoff = datetime.fromtimestamp(now, TZ) - timedelta(days=OLD_DAYS)
    for r in records:
        r["image"], r["images"] = localize(r.get("image"), r.get("images") or [])
        over = r.get("end") or r.get("start")
        if not over or datetime.fromisoformat(over) >= cutoff:
            whole.update(p[len(prefix):] for p in [r["image"], *r["images"]] if p and p.startswith(prefix))
    # The owner's promotion pictures must be large enough for the banner. Decided here, on use, not when
    # copying: the same picture may already be an event's poster (copied in an earlier build), and an event
    # keeps a picture that is only too small for the banner.
    too_small = 0
    for url in extra:
        pic = local(url) if url.startswith("http") else None
        extra[url] = pic if pic and pic.startswith(prefix) else None
        if not extra[url]:
            continue
        size = (urls.get(url) or {}).get("size")
        if size and max(size) < extra_min_side:
            log.info("pictures: obraz promocji za mały (%d×%d): %s", *size, shown(url))
            extra[url] = None
            too_small += 1
            continue
        published.add(extra[url][len(prefix):])
        whole.add(extra[url][len(prefix):])

    shrunk = 0
    for name in published - whole - small.keys():
        try:
            data = (store / name).read_bytes()
            if max(source_size(data)) > OLD_SIDE and len(less := encode(data, OLD_SIDE, OLD_QUALITY)) < len(data):
                (store / f"{name}.tmp").write_bytes(less)
                os.replace(store / f"{name}.tmp", store / name)  # a new file: the one published before is not changed
                shrunk += 1
            small[name] = now
        except Exception as e:  # noqa: BLE001 - the copy stays as it is
            log.info("pictures: cannot make %s smaller: %s", name, e)

    # Publish today's copies; forget the ones nothing has used for a month.
    dst = out / FOLDER
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True, exist_ok=True)
    for name in published:
        used_at[name] = now
        try:
            os.link(store / name, dst / name)  # same disk in the workflow: no second copy
        except OSError:
            shutil.copyfile(store / name, dst / name)
    stale = {f.name for f in store.glob("*.webp") if now - used_at.setdefault(f.name, now) > KEEP_UNUSED}
    for name in stale:
        (store / name).unlink(missing_ok=True)
    used_at = {n: t for n, t in used_at.items() if n not in stale and (store / n).exists()}
    urls = {u: e for u, e in urls.items()
            if (e.get("f") and e["f"] in used_at) or (not e.get("f") and now - e.get("t", 0) < KEEP_UNUSED)}
    index_path.write_text(json.dumps({"urls": urls, "used": used_at, "small": {n: t for n, t in small.items() if n in used_at}}))

    remote = {u for e in events for u in (e.image, *e.images) if u and not u.startswith(prefix)}
    ok = sum(1 for _, name in copied if name)
    log.info("pictures: %d copied, %d failed, %d fetched back, %d published, %d still from their sites, "
             "%d left out as another copy of an event's picture, %d of old events made smaller",
             ok, len(copied) - ok, restored, len(published), len(remote), same, shrunk)
    return {"pictures_copied": ok, "pictures_failed": len(copied) - ok, "pictures_fetched_back": restored,
            "pictures_published": len(published), "pictures_remote": len(remote), "pictures_same": same,
            "pictures_too_small": too_small, "pictures_shrunk": shrunk}

