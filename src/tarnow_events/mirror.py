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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageChops, ImageFilter, ImageOps

from . import http
from .models import Event
from .pictures import embedded_hash, is_embedded

log = logging.getLogger(__name__)

try:  # iPhone photos uploaded through the owner's forms are HEIC, which Pillow cannot open on its own
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # without it a HEIC file is just an unreadable picture
    pass

FOLDER = "img"  # in the cache and on the site
MAX_SIDE = 1400  # px, longer side: posters stay readable in the lightbox
QUALITY = 80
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


def encode(data: bytes) -> bytes:
    """The picture as WebP, at most MAX_SIDE px on its longer side, upright. An SVG gives its largest
    embedded picture; anything else that is not a picture raises."""
    data = _unwrap(data)
    with Image.open(io.BytesIO(data)) as im:
        im.draft(None, (MAX_SIDE, MAX_SIDE))  # a large JPEG is decoded at a reduced scale right away
        pic = ImageOps.exif_transpose(im)  # phone photos carry their rotation in EXIF
        pic = pic.convert("RGBA" if pic.has_transparency_data else "RGB")
        pic.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        pic.save(out, "WEBP", quality=QUALITY, method=5)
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


class _Look:
    """What two copies are compared by."""

    def __init__(self, path: Path):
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

    @property
    def pixels(self) -> int:
        return self.size[0] * self.size[1]

    def same(self, other: _Look) -> bool:
        (w, h), (ow, oh) = self.size, other.size
        if abs(w * oh / (h * ow) - 1) > SAME_RATIO or (self.hash ^ other.hash).bit_count() > SAME_HASH_BITS:
            return False
        diff = ImageChops.difference(self.areas, other.areas)
        side = _AREA_SIDE // _AREA
        return max(diff.resize((side, side), Image.Resampling.BOX).tobytes()) <= SAME_AREA_DIFF


def _download(url: str) -> bytes:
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


def unsized(url: str) -> str | None:
    parts = urlsplit(url)
    path = EZ_ALIAS.sub(r"\1", SIZE_FOLDER.sub(r"\1", SIZED.sub("", parts.path)))
    return parts._replace(path=path).geturl() if path != parts.path else None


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
    wanted: dict[str, None] = {}  # today's events first: they get the per-build download budget first
    for url in [u for e in events for u in (e.image, *e.images)] + \
               [u for r in records for u in (r.get("image"), *(r.get("images") or []))] + list(extra):
        if url and url.startswith("http"):
            wanted[url] = None

    restore: list[str] = []
    todo: list[str] = []
    for url in wanted:
        if (name := own(url)) is not None:
            if not have(name):
                restore.append(url)
            continue
        entry = urls.get(url)
        # A resized copy (-272x175) taken before the original was tried first: copied once more.
        if entry and have(entry.get("f")) and not (unsized(url) and not entry.get("o")):
            continue
        if (entry is None or entry.get("f") or now - entry.get("t", 0) > RETRY_AFTER) and len(todo) < max_downloads:
            todo.append(url)

    lost = not urls  # no index: a lost cache (or the first build), so the site may already have our copies

    sizes: dict[str, list[int]] = {}  # every downloaded picture's size before shrinking (the promotion minimum)

    def copy(url: str) -> tuple[str, str | None]:
        name = file_name(url)
        if lost and fetch_back(prefix + name, quiet=True):
            return url, name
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
        urls[url] = {"f": name, "t": now, **({"o": 1} if unsized(url) else {})}
        if url in sizes:
            urls[url]["size"] = sizes[url]

    published: set[str] = set()

    def local(url: str | None) -> str | None:
        """Our address for the picture; the original while it has no copy (an inline one has no address to
        show then); None for a copy of ours that is lost."""
        if not url:
            return url
        if (name := own(url)) is not None:
            if not have(name):
                return None
        elif have(name := (urls.get(url) or {}).get("f")):
            pass
        else:
            return None if is_embedded(url) or is_private(url) else url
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

    def distinct(pics: list[str]) -> list[str]:
        """Each picture once: a later copy of an earlier one is left out, and the larger of the two is kept
        in the earlier one's place."""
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
                    if mine.pixels > theirs.pixels:
                        kept[i] = pic
                    break
            else:
                kept.append(pic)
        return kept

    def localize(image: str | None, images: list[str]) -> tuple[str | None, list[str]]:
        pics = distinct([p for p in map(local, [image, *images]) if p])
        published.update(p[len(prefix):] for p in pics if p.startswith(prefix))
        return (pics[0], pics[1:]) if image and pics else (None, pics)

    for e in events:
        e.image, e.images = localize(e.image, e.images)
    for r in records:
        r["image"], r["images"] = localize(r.get("image"), r.get("images") or [])
    # The owner's promotion pictures must be large enough for the banner. Decided here, on use, not when
    # copying: the same picture may already be an event's poster (copied in an earlier build), and an event
    # keeps a picture that is only too small for the banner. A copy measured before sizes were recorded is
    # measured from our file: it is the source's size, up to MAX_SIDE.
    too_small = 0
    for url in extra:
        pic = local(url) if url.startswith("http") else None
        extra[url] = pic if pic and pic.startswith(prefix) else None
        if not extra[url]:
            continue
        entry = urls.get(url)
        if entry is not None and not entry.get("size"):
            try:
                with Image.open(store / entry["f"]) as im:
                    entry["size"] = list(im.size)
            except Exception:  # noqa: BLE001 - unreadable: treated as unmeasured
                pass
        size = (entry or {}).get("size")
        if size and max(size) < extra_min_side:
            log.info("pictures: obraz promocji za mały (%d×%d): %s", *size, shown(url))
            extra[url] = None
            too_small += 1
            continue
        published.add(extra[url][len(prefix):])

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
    index_path.write_text(json.dumps({"urls": urls, "used": used_at}))

    remote = {u for e in events for u in (e.image, *e.images) if u and not u.startswith(prefix)}
    ok = sum(1 for _, name in copied if name)
    log.info("pictures: %d copied, %d failed, %d fetched back, %d published, %d still from their sites, "
             "%d left out as another copy of an event's picture",
             ok, len(copied) - ok, restored, len(published), len(remote), same)
    return {"pictures_copied": ok, "pictures_failed": len(copied) - ok, "pictures_fetched_back": restored,
            "pictures_published": len(published), "pictures_remote": len(remote), "pictures_same": same,
            "pictures_too_small": too_small}

