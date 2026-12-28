"""Facebook Pages' pictures: shown in a circle instead of Facebook's logo next to the events they hold.

A source of a Facebook event names its Page (SourceRef.page: the Page's address name, "goldangelsnightclub",
or its number). The picture comes, best first, from:

  1. the Page's events list, which the proxy reads anyway (the fb-* sources): og:image, 720 px;
  2. Facebook's public picture address, graph.facebook.com/<name>/picture (one image, not a page):
     320 px. Asked for by the Page's number, a Page of the new kind gives Facebook's grey silhouette instead
     (checked 12.12.2026): that one is not kept;
  3. the Page itself, read by the proxy when (2) gave the silhouette: og:image, 720 px.
     The build puts the Page on the proxy's list (at most PROXY_PER_BUILD new ones), the next build takes
     the picture from its copy; until then, and when that fails, the small one of (4);
  4. the event's own page, which names its host with a 40 px picture.

Only Pages: an event whose page has no `page_as_owner` was made by a person, who keeps Facebook's logo.
Facebook's picture links expire and would tell Facebook about every visitor, so each picture is downloaded once,
shrunk to 96 px (three times the largest icon on the site) and kept in cache/fb_pages/, also published with
its index as ikony/fb/ (a build whose cache was lost copies them back from the site, not from Facebook).

A kept picture is not fetched again because time passed (a Page's old picture is good enough, and fewer
requests are better): a Page's next events use it as it is. It changes only when the Page's events list
(read anyway) shows another picture, a download from Facebook's image server, and a small one (4) is upgraded
by (2) at most once a month and by (3) at most once in KEEP_DAYS. A picture no event of the site has used for
KEEP_DAYS (three months, user) is deleted; the archive's pages of older events show Facebook's logo instead.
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
KEEP_DAYS = 90         # a picture no event has used for this long is deleted
GRAPH_RETRY_DAYS = 30  # (2) for a Page it gave nothing, or only a small picture, again after this
GRAPH_PER_BUILD = 40   # (2) requests in one build at most
GRAPH = "https://graph.facebook.com/{}/picture?width=320&height=320"
PROXY_PER_BUILD = 10  # (3) Pages newly put on the proxy's list in one build at most
PROXY_WAIT_DAYS = 4   # (3) a Page still without a copy after this: given up (again after KEEP_DAYS)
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


def has(key: str) -> bool:
    """A picture of the Page `key` is kept (after resolve())."""
    return key in _have


def picture_file(url: str) -> str:
    """The picture's own name in Facebook's link ("907436281_1807459514720559_…_n"): the same at every size,
    another one when the Page changes its picture."""
    m = re.search(r"/([^/?]+?)\.(?:jpg|jpeg|png|webp|avif|gif)(?:\?|$)", url or "")
    return m.group(1) if m else ""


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


# Words that stand first in a Facebook address of no Page: "facebook.com/search/posts?q=…" is not the Page "search".
NO_PAGES = {"", "p", "search", "groups", "events", "people", "watch", "profile.php"}


def page_url(key: str) -> str:
    """The Page's own address: by its number (a Page with no address name) or its name."""
    return f"https://www.facebook.com/profile.php?id={key}" if key.isdigit() else f"https://www.facebook.com/{key}"


def label(name: str) -> str:
    """How the site names a Facebook source: its Page alone ("Gold Angels"; "facebook.com" stands under it).
    A lowercase word after the prefix is no Page but what the source searches ("Facebook - konkursy", "Facebook -
    wyszukiwarka wydarzeń"): that name stays whole (user, 21.12.2026)."""
    rest = FB_PREFIX.sub("", name)
    return name if rest[:1].islower() else rest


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


def _restore(settings) -> dict:
    """The kept pictures and their index from the site itself (ikony/fb/), when the build's cache was lost."""
    base = (getattr(settings, "public_base_url", "") or "").rstrip("/")
    if not base.startswith("https://"):
        return {}
    try:
        store = http.get(f"{base}/ikony/fb/index.json", bare=True, retries=1).json()
    except Exception as e:
        log.info("fb pages: no index on the site to restore from: %s", e)
        return {}
    folder, back = _dir(settings), 0
    for key in list(store):
        try:
            if not re.fullmatch(r"[\w.-]+", key):
                raise ValueError("not a key")
            (folder / f"{key}.jpg").write_bytes(http.get(f"{base}/ikony/fb/{key}.jpg", bare=True, retries=1).content)
            back += 1
        except Exception:
            store.pop(key, None)
    log.info("fb pages: the cache had no pictures: %d copied back from the site", back)
    return store


def resolve(keys: set[str], settings) -> set[str]:
    """Makes sure each Page in `keys` (today's events) has a picture kept, when one can be had. Returns the ones
    that have one; shown() answers for every kept picture (the archive's pages show theirs while it is kept)."""
    path, folder = _store_path(settings), _dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        store = json.loads(path.read_text())
    except (OSError, ValueError):
        store = _restore(settings)
    now, asked, to_proxy, got = time.time(), 0, 0, {"page": 0, "graph": 0, "proxy": 0, "event": 0}
    for key in sorted(keys):
        if key in NO_PAGES or not re.fullmatch(r"[\w.-]+", key):
            continue
        rec, file = store.get(key) or {}, folder / f"{key}.jpg"
        rec["u"] = now  # used today: kept KEEP_DAYS from now
        have = rec.get("px", 0) if file.exists() else 0
        url, size = _offered.get(key, ("", 0))
        new = how = None
        from_url, from_size = url, size  # where the new picture comes from (the proxy's: its own link)
        # the size a link names can be more than the picture behind it (a 180 px one "s320x320"): "o" keeps the
        # size offered last time, so the same picture is not fetched again at every build
        better = size > max(have, rec.get("o", 0) if have else 0)
        # the Page's list shows another picture than the kept one: the Page changed it (no page load to see that)
        changed = have and rec.get("f") and picture_file(url) not in ("", rec["f"])
        if size >= GOOD and (better or changed):  # 1: the Page's events list
            new, how = _download(url), "page"
        if not new and have < GOOD and now - rec.get("g", 0) > GRAPH_RETRY_DAYS * 86400 \
                and asked < GRAPH_PER_BUILD:  # 2: Facebook's picture address
            asked += 1
            rec["g"] = now
            new, how = _download(GRAPH.format(key)), "graph"
            rec["gx"] = 0 if new else now  # nothing (the silhouette): the proxy may read the Page
        # 3: the Page read by the proxy, after (2) gave the silhouette. "tb": put on its list (while it has
        # no copy, the Page stays there); "td": its copy used, or given up waiting: not asked again for KEEP_DAYS
        waiting = bool(rec.get("tb")) and now - rec["tb"] < PROXY_WAIT_DAYS * 86400
        if not waiting and rec.get("tb"):
            rec["tb"], rec["td"] = 0, now
        if not new and not waiting and have < GOOD and rec.get("gx") \
                and now - rec.get("td", 0) > KEEP_DAYS * 86400 and to_proxy < PROXY_PER_BUILD:
            to_proxy += 1
            rec["tb"], waiting = now, True
        if not new and waiting and (resp := http.from_proxy(page_url(key))):
            rec["tb"], rec["td"] = 0, now
            pic = page_picture(resp.text)
            if pic:
                new, how, from_url, from_size = _download(pic[0]), "proxy", pic[0], pic[1]
            else:
                log.info("fb pages: the proxy's copy of %s has no picture", page_url(key))
        if not new and url and better:  # 4: the event page's small picture
            new, how = _download(url), "event"
        if new and (new[1] >= have or how == "page"):
            file.write_bytes(new[0])
            rec.update(t=now, px=new[1], src=how)
            if how != "graph":
                rec.update(o=from_size, f=picture_file(from_url))
            got[how] += 1
        store[key] = rec
    _offered.clear()
    gone = [k for k, rec in store.items() if now - rec.setdefault("u", rec.get("t", now)) > KEEP_DAYS * 86400]
    for key in gone:
        (folder / f"{key}.jpg").unlink(missing_ok=True)
        del store[key]
    try:
        path.write_text(json.dumps(store, ensure_ascii=False, sort_keys=True))
    except OSError as e:
        log.warning("fb pages: cannot store %s: %s", path, e)
    _have.clear()
    _have.update(k for k in store if (folder / f"{k}.jpg").exists())
    have = {k for k in keys if k in _have}
    log.info("fb pages: %d of %d Pages have a picture (%d kept, %d unused for %d days deleted); new: %d from their events "
             "lists, %d from graph.facebook.com (%d asked), %d from the proxy's copies (%d Pages put on its list), "
             "%d from event pages", len(have), len(keys), len(_have), len(gone), KEEP_DAYS, got["page"], got["graph"],
             asked, got["proxy"], to_proxy, got["event"])
    return have


def publish(settings, out: Path) -> None:
    """Every kept picture next to the pages as ikony/fb/<key>.jpg, with the index (after the source icons are
    copied): the archive's pages use them, and a build that lost its cache takes them back from here."""
    dst = out / "ikony" / "fb"
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True, exist_ok=True)
    for key in _have:
        shutil.copyfile(_dir(settings) / f"{key}.jpg", dst / f"{key}.jpg")
    try:
        store = json.loads(_store_path(settings).read_text())
    except (OSError, ValueError):
        store = {}
    (dst / "index.json").write_text(json.dumps({k: v for k, v in store.items() if k in _have}, sort_keys=True))
