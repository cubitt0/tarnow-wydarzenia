"""Facebook Pages' pictures: shown in a circle instead of Facebook's logo next to the events they hold.

A source of a Facebook event names its Page (SourceRef.page: the Page's address name, "goldangelsnightclub",
or its number). The picture comes, best first, from:

  1. the Page's events list, which the home tablet reads anyway (the fb-* sources): og:image, 720 px;
  2. Facebook's public picture address, graph.facebook.com/<name>/picture (no login, one image, not a page):
     320 px. Asked for by the Page's number, a Page of the new kind gives Facebook's grey silhouette instead
     (checked 12.12.2026): that one is not kept;
  3. the Page itself, opened by the home tablet (signed out) when (2) gave the silhouette: og:image, 720 px.
     The build puts the Page on the tablet's list (at most TABLET_PER_BUILD new ones), the next build takes
     the picture from its copy; until then, and when that fails, the small one of (4);
  4. the event's own page, which names its host with a 40 px picture (80 px signed in).

Only Pages: an event whose page has no `page_as_owner` was made by a person, who keeps Facebook's logo.
Facebook's picture links expire and would tell Facebook about every visitor, so each picture is downloaded,
shrunk to 96 px (three times the largest icon on the site) and kept in cache/fb_pages/; the build publishes
the ones its events use as ikony/fb/<key>.jpg. A picture is fetched again after 30 days (the Page may change
it); a small one is upgraded when a better one is offered, or by (2) at most once a week. So the tablet opens
a Page about once a month (user, 12.12.2026: sharp pictures are worth these Facebook page loads).
"""

from __future__ import annotations

import io
import json
import logging
import re
import shutil
import time
from pathlib import Path

from . import http

log = logging.getLogger(__name__)

SIZE = 96              # px kept and published
GOOD = 96              # a picture this large needs no upgrade
REFRESH_DAYS = 30      # a kept picture is fetched again after this
GRAPH_RETRY_DAYS = 7   # (2) for a Page it gave nothing, or a small picture, again after this
GRAPH_PER_BUILD = 40   # (2) requests in one build at most
GRAPH = "https://graph.facebook.com/{}/picture?width=320&height=320"
TABLET_PER_BUILD = 10  # (3) Pages newly put on the tablet's list in one build at most
TABLET_WAIT_DAYS = 4   # (3) a Page still without a copy after this: given up until the next refresh
# The file Facebook answers with for a Page it gives no picture by number (the grey silhouette).
SILHOUETTE = "84628273_176159830277856"
FB_PREFIX = re.compile(r"^Facebook\s*-\s*(?=\S)")

# key → (picture URL, its size in px): the best one offered while the sources ran (cleared by resolve()).
_offered: dict[str, tuple[str, int]] = {}
# The Pages with a picture kept, as resolve() found them: the ones the pages show.
_have: set[str] = set()


def shown(ref) -> str | None:
    """The Page whose picture stands for this source (SourceRef), when there is one."""
    page = getattr(ref, "page", None)
    return page if page and page in _have else None


def picture_size(url: str) -> int:
    """The size Facebook's picture link asks for ("…ctp=s40x40…", "stp=…_s720x720…"); 0 when not named."""
    m = re.search(r"[_=&?]s(\d+)x(\d+)", url or "")
    return min(int(m.group(1)), int(m.group(2))) if m else 0


def offer(key: str | None, url: str | None, size: int | None = None) -> None:
    """A picture of the Page `key` seen while reading its pages; the largest one of the build is kept."""
    if not key or not url or not url.startswith("https://"):
        return
    size = size or picture_size(url)
    if size > _offered.get(key, ("", -1))[1]:
        _offered[key] = (url, size)


def page_picture(html: str) -> tuple[str, int] | None:
    """The Page's own picture in its events list: og:image (720 px), else profilePicLarge (320 px)."""
    import html as htmllib
    m = re.search(r'<meta property="og:image" content="([^"]+)"', html)
    if m:
        url = htmllib.unescape(m.group(1))
        if "fbcdn.net" in url:
            return url, picture_size(url) or 720
    m = re.search(r'"profilePicLarge":\{"uri":"((?:[^"\\]|\\.)*)"', html)
    if m:
        url = json.loads(f'"{m.group(1)}"')
        return url, picture_size(url) or 320
    return None


def page_url(key: str) -> str:
    """The Page's own address: by its number (a Page with no address name) or its name."""
    return f"https://www.facebook.com/profile.php?id={key}" if key.isdigit() else f"https://www.facebook.com/{key}"


def label(name: str) -> str:
    """How the site names a Facebook source: its Page alone ("Gold Angels"; "facebook.com" stands under it)."""
    return FB_PREFIX.sub("", name)


def _dir(settings) -> Path:
    return settings.cache_dir / "fb_pages"


def _store_path(settings) -> Path:
    return settings.cache_dir / "fb_pages.json"


def _download(url: str) -> tuple[bytes, int] | None:
    """A picture shrunk to SIZE px as JPEG, and its own size; None when there is none (or only the silhouette)."""
    from PIL import Image

    try:
        resp = http.get(url, bare=True, retries=1)
    except Exception as e:
        log.info("fb pages: %s not read: %s", url[:80], e)
        return None
    if SILHOUETTE in str(resp.url):
        return None
    try:
        im = Image.open(io.BytesIO(resp.content)).convert("RGB")
    except Exception as e:
        log.info("fb pages: %s is not a picture: %s", url[:80], e)
        return None
    px = min(im.size)
    im.thumbnail((SIZE, SIZE), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue(), px


def resolve(keys: set[str], settings, kept: set[str] = frozenset()) -> set[str]:
    """Makes sure each Page in `keys` (today's events) has a picture kept, when one can be had; `kept` (the
    archive's) only when one already is. Returns the keys that have one, which shown() then answers for."""
    path, folder = _store_path(settings), _dir(settings)
    try:
        store = json.loads(path.read_text())
    except (OSError, ValueError):
        store = {}
    folder.mkdir(parents=True, exist_ok=True)
    now, asked, to_tablet, got = time.time(), 0, 0, {"page": 0, "graph": 0, "tablet": 0, "event": 0}
    for key in sorted(keys):
        if not re.fullmatch(r"[\w.-]+", key):
            continue
        rec, file = store.get(key) or {}, folder / f"{key}.jpg"
        have = rec.get("px", 0) if file.exists() else 0
        stale = now - rec.get("t", 0) > REFRESH_DAYS * 86400
        url, size = _offered.get(key, ("", 0))
        new = how = None
        # the size a link names can be more than the picture behind it (a 180 px one "s320x320"): "o" keeps the
        # size offered last time, so the same picture is not fetched again at every build
        better = size > max(have, rec.get("o", 0) if have else 0)
        if size >= GOOD and (better or stale):  # 1: the Page's events list
            new, how = _download(url), "page"
        if not new and (have < GOOD or stale) and now - rec.get("g", 0) > GRAPH_RETRY_DAYS * 86400 \
                and asked < GRAPH_PER_BUILD:  # 2: Facebook's picture address
            asked += 1
            rec["g"] = now
            new, how = _download(GRAPH.format(key)), "graph"
            rec["gx"] = 0 if new else now  # nothing (the silhouette): the tablet may open the Page
        # 3: the Page opened by the tablet, after (2) gave the silhouette. "tb": put on its list (while it has
        # no copy, the Page stays there); "td": its copy used, or given up waiting: not asked again for a month
        waiting = bool(rec.get("tb")) and now - rec["tb"] < TABLET_WAIT_DAYS * 86400
        if not waiting and rec.get("tb"):
            rec["tb"], rec["td"] = 0, now
        if not new and not waiting and (have < GOOD or stale) and rec.get("gx") \
                and now - rec.get("td", 0) > REFRESH_DAYS * 86400 and to_tablet < TABLET_PER_BUILD:
            to_tablet += 1
            rec["tb"], waiting = now, True
        if not new and waiting and (resp := http.from_tablet(page_url(key))):
            rec["tb"], rec["td"] = 0, now
            pic = page_picture(resp.text)
            if pic:
                new, how = _download(pic[0]), "tablet"
            else:
                log.info("fb pages: the tablet's copy of %s has no picture", page_url(key))
        if not new and url and better:  # 4: the event page's small picture
            new, how = _download(url), "event"
        if new and new[1] >= have:
            file.write_bytes(new[0])
            rec.update(t=now, px=new[1], src=how, o=size if how != "graph" else rec.get("o", 0))
            got[how] += 1
        elif have and stale:
            rec["t"] = now  # nothing better: the kept one stays another month
        store[key] = rec
    _offered.clear()
    try:
        path.write_text(json.dumps(store, ensure_ascii=False, sort_keys=True))
    except OSError as e:
        log.warning("fb pages: cannot store %s: %s", path, e)
    have = {k for k in keys if (folder / f"{k}.jpg").exists()}
    _have.clear()
    _have.update(have | {k for k in kept if re.fullmatch(r"[\w.-]+", k) and (folder / f"{k}.jpg").exists()})
    log.info("fb pages: %d of %d Pages have a picture; new: %d from their events lists, %d from graph.facebook.com "
             "(%d asked), %d from the tablet's copies (%d Pages put on its list), %d from event pages", len(have),
             len(keys), got["page"], got["graph"], asked, got["tablet"], to_tablet, got["event"])
    return have


def publish(settings, out: Path) -> None:
    """The pictures resolve() found, next to the pages as ikony/fb/<key>.jpg (after the source icons are copied)."""
    dst = out / "ikony" / "fb"
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True, exist_ok=True)
    for key in _have:
        src = _dir(settings) / f"{key}.jpg"
        if src.exists():
            shutil.copyfile(src, dst / f"{key}.jpg")
