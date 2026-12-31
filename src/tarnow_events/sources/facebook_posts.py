"""Events announced in a Facebook Page's posts (its wall), not as Facebook Events.

Many venues (pubs, play centres, game clubs) only post: "Karaoke w ten piątek od 20:00" with a poster. The proxy
opens the Page's wall, scrolls back POSTS_DAYS days and saves what Facebook sent while it scrolled: its own JSON
(the first posts in the page, the next ones from each scroll's request), so nothing depends on the page's markup.
This module reads the posts from it and asks the AI which of them announce events.

Every post is asked about once: its id and a hash of its text are kept (cache/facebook_posts.json) with the
answer, so a wall read again tomorrow costs only its new posts. Never asked: posts older
than POSTS_DAYS, and posts with a skip word (menus, food, promotions, job offers…) and no event word. A post whose
text points to its poster ("szczegóły na plakacie") is asked again with its pictures. A video is read as any post,
its cover its picture.

Only for Pages that do not use Facebook Events (those are read from their events list, `facebook_pages`): a
`facebook_posts` source whose url is the Page itself. Options:
  posts_skip: a regular expression: this Page's posts that match it are never asked about (whatever they say).
  posts_keep: a regular expression added to the event words for this Page's posts.
  posts_days: how many days back its posts are read (POSTS_DAYS): a restaurant puts up its New Year's Eve dinner
    three weeks ahead.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlsplit, urlunsplit

from unidecode import unidecode

from .. import contest, http
from ..categorize import is_contest
from ..models import POST_SUMMARY, SourceRef
from .articles import read_articles
from .base import CONTEST_HINT, to_datetime
from .facebook import FacebookPagesSource, fb_label, page_key

log = logging.getLogger(__name__)

POSTS_DAYS = 7
KEEP_DAYS = 45          # a post's answer is remembered this long after it was published
POSTS_PER_CALL = 8
MAX_TEXT = 3000         # characters of one post sent to the AI
MAX_IMAGES = 10         # pictures sent with one post: a month's timetable is a cover, a page a week and the classes' posters
MAX_IMAGE_BYTES = 4 * 1024 * 1024
STORE = "facebook_posts.json"
TZ_NAME = "Europe/Warsaw"

# Not an event unless an event word is there too: a restaurant's lunch, its delivery app, a job offer.
SKIP_WORDS = re.compile(
    r"(?i)\b(menu|lunch\w*|obiad\w*|dani[ea] dnia|zestaw\w* dnia|zup[aey]|pizz\w*|burger\w*|kebab\w*|sushi|pierog\w*|"
    r"deser\w*|ciast\w*|śniadani\w*|na wynos|dow[oó]z\w*|dostaw\w*|zam[oó]wie\w*|zam[oó]w\b|pyszne\.pl|glovo|wolt|"
    r"uber ?eats|rabat\w*|promocj\w*|kod\w* rabat\w*|voucher\w*|bon\w* podarunk\w*|kart\w* podarunk\w*|"
    r"godzin\w* otwarcia|nieczynn\w*|zatrudni\w*|prac[aęy]\b|rekrutacj\w*|szukamy\b|catering\w*|"
    r"przyjęci\w* okolicznościow\w*|imprez\w* okolicznościow\w*|komuni\w*|wesel\w*|rezerwacj\w* stolik\w*)")
EVENT_WORDS = re.compile(
    r"(?i)\b(koncert\w*|wyst[eę]p\w*|zagra\w*|live\b|dj\b|karaoke|quiz\w*|turniej\w*|warsztat\w*|spotkani\w*|"
    r"wystaw\w*|wernisaż\w*|pokaz\w*|seans\w*|potańc\w*|zabaw[ay]\b|sylwest\w*|andrzejk\w*|bal\b|"
    r"festyn\w*|jarmark\w*|kiermasz\w*|mecz\w*|transmisj\w*|bilet\w*|wstęp\w*|zapis\w*|wydarzeni\w*|impreza\b|"
    r"imprez[aęy] (?:taneczn|klubow|sylwestr|andrzejk|halloween)\w*|wieczór\w*|wieczor\w*|jam session|stand-?up|"
    r"kabaret\w*|degustacj\w*|premier\w*|godz\.|\d{1,2}[.:]\d{2}\b|\d{1,2}\.\d{1,2}\b|"
    # A contest is asked about too, its prize a voucher or a pizza (categorize.CONTESTS, 21.12.2026), also one that
    # never says "konkurs": "Za darmo – w Bujani Pizza…" (29.12.2026).
    r"konkurs\w*|wygraj\w*|wygrać|wygrywa\w*|do wygrania|rozdaj\w*|rozdanie|giveaway|losowani\w*|losuj\w*|wylosuj\w*|"
    r"zgarnij\w*|zgarnąć|nagrod\w*|za darmo|oznacz(?:cie|yć)?\b|udostępnij\w*|w komentarz\w*)")
# A contest's results: whoever posts them has closed it (contest_closed).
RESULTS = re.compile(r"(?i)\b(wyniki? (?:nasz\w+ )?(?:konkurs|losowani|rozdani)\w*|konkurs\w* wygra(?:ł|li|ła|ły|wa|ywa\w*)\b|"
                     r"zwyci[eę](?:zc|żc|żyni)\w*|(?:konkurs|zabaw)\w* (?:został\w* )?(?:zakończon|rozstrzygnię)\w*|"
                     r"nagrod\w* (?:trafia|wędruje|otrzymuj|wygrywa)\w*|rozstrzygnięci\w* konkurs\w*)")


def wall_kind(url: str) -> str:
    """"page" (a Page's wall), "group" (a group's posts: /groups/<id>) or "search" (Facebook's post search,
    /search/posts?q=…, read in the proxy's morning round, not as a wall)."""
    path = urlsplit(url).path
    return "search" if path.startswith("/search/") else "group" if path.startswith("/groups/") else "page"


def wall_key(url: str) -> str:
    """What the store files a wall's posts under: a Page's key, "group:<id>", "search:<query>"."""
    kind, parts = wall_kind(url), urlsplit(url)
    if kind == "group":
        return "group:" + parts.path.strip("/").split("/")[1]
    if kind == "search":
        return "search:" + (parse_qs(parts.query).get("q") or [""])[0].lower()
    return page_key(url)


def wall_url(url: str) -> str:
    """The Page itself from its events list's address (…/upcoming_hosted_events, profile.php?id=…&sk=…); a group or
    a search as it is (a search's query is its address)."""
    parts = urlsplit(url)
    if wall_kind(url) != "page":
        return f"https://www.facebook.com{parts.path.rstrip('/')}" + (f"?{parts.query}" if parts.query else "")
    if parts.path.rstrip("/").endswith("profile.php"):
        pid = (parse_qs(parts.query).get("id") or [""])[0]
        return f"https://www.facebook.com/profile.php?id={pid}"
    path = re.sub(r"/(upcoming_hosted_events|past_hosted_events|events)/?$", "", parts.path.rstrip("/"))
    return f"https://www.facebook.com{path}"


# ── the proxy's copy of a wall ───────────────────────────────────────────────────────────────
# {"v": 1, "url", "title", "xhr": [each scroll's answer, newline-separated JSON documents],
#  "html": the page's <script type="application/json"> blocks that hold posts,
#  "dom": what each post showed on screen, its "Wyświetl więcej" opened: {text, date ("poniedziałek, 14 grudnia
#         2026 o 12:11" when written out), links, imgs [[address, description]], video, who, cut (still cut short
#         after opening it)}}
# The page can show a post the feed's data does not carry (one shared from Instagram): such posts come from "dom".
# A post whose text still ends in "… Wyświetl więcej" is cut: it is never read as if whole (wall_events).
SEE_MORE = re.compile(r"\s*…?\s*(Wyświetl więcej|Zobacz więcej|See more)\s*$")


def _documents(copy: dict) -> list[Any]:
    out = []
    for text in copy.get("xhr") or []:
        for line in str(text).split("\n"):
            line = line.strip()
            if line.startswith("{"):
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    for raw in re.findall(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', copy.get("html") or "", re.S):
        try:
            out.append(json.loads(raw))
        except ValueError:
            pass
    return out


def _walk(node: Any, skip: tuple[str, ...] = ()):
    """Every dict inside node, in the order of the document: a post's photos come first to last (taken from the
    end, a timetable's events all got its last page for picture, 17.12.2026)."""
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            yield n
            stack.extend(reversed([v for k, v in n.items() if k not in skip]))
        elif isinstance(n, list):
            stack.extend(reversed(n))


def _feed_stories(doc: Any) -> list[dict]:
    """The wall's own posts: the nodes of `timeline_list_feed_units` (a shared post's original is inside its
    `attached_story`, not a post of this wall). Each scroll's answer streams them: the first in
    data.node.timeline_list_feed_units.edges, each next one as its own line whose `path` ends in
    [timeline_list_feed_units, edges, N] and whose data is that edge."""
    out = []
    path = doc.get("path") if isinstance(doc, dict) else None
    if isinstance(path, list) and len(path) >= 2 and path[-2] == "edges" and "timeline_list_feed_units" in path:
        node = ((doc.get("data") or {}).get("node")) or {}
        if node.get("__typename") == "Story" and node.get("post_id"):
            out.append(node)
    for n in _walk(doc):
        units = n.get("timeline_list_feed_units")
        if isinstance(units, dict):
            for edge in units.get("edges") or []:
                node = (edge or {}).get("node") or {}
                if node.get("__typename") == "Story" and node.get("post_id"):
                    out.append(node)
    return out


def _any_stories(doc: Any) -> list[dict]:
    """Posts wherever they are in the data, not a Page's timeline: a group's feed, the post search's results
    (edges[N].rendering_strategy.view_model.click_model.story). A post with its id and time, not one shared inside
    another (attached_story) nor a bare reference to one (no time)."""
    out = []
    stack = [doc]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            if n.get("__typename") == "Story" and n.get("post_id") and n.get("creation_time"):
                out.append(n)
                continue
            stack.extend(v for k, v in n.items() if k != "attached_story")
        elif isinstance(n, list):
            stack.extend(n)
    return out


# A post card as the page shows it (aria-posinset): its header (author, "jest w:", "Obserwuj", the date twice, "Grono
# odbiorców"), its text, its footer (reactions, "Komentarz", "Udostępnij").
_CARD_HEAD = re.compile(r"(?i)^(obserwuj|dołącz|jest w:?|grono odbiorców.*|treści utworzone przez si|wyświetl więcej|·)$")
_CARD_FOOT = re.compile(r"(?i)^(wszystkie reakcje:?|lubię to!?|komentarz|udostępnij|napisz komentarz.*|zobacz więcej komentarzy.*"
                        r"|najtrafniejsze|wyświetl \d+ (odpowiedź|odpowiedzi|komentarz\w*))$")


def _whole_text(lines: list[str]) -> list[str]:
    """A card's text: the page holds its start cut with "…", then "m.me" and a first name (not the post's: the
    share box's, maybe the reading account's own), then the whole text. The whole text, with the place line before
    the cut one (a check-in: "Tarnów, województwo małopolskie"); without it, what comes before "m.me"."""
    cut = next((i for i, l in enumerate(lines) if l.endswith("…") and len(l) > 3), None)
    if cut is not None:
        start = lines[cut][:-1].strip()[:30]
        whole = next((j for j in range(cut + 1, len(lines)) if lines[j].startswith(start)), None)
        if whole is not None:
            return lines[:cut] + lines[whole:]
    stop = next((i for i, l in enumerate(lines) if l == "m.me"), None)
    return lines[:stop] if stop is not None else lines


def _lines(node) -> list[str]:
    lines = [l.strip() for l in node.text(separator="\n").split("\n")] if node else []
    return [l for l in lines if len(l) > 1 and l != "Facebook"]


def _card_text(card, body: list[str]) -> tuple[str, bool]:
    """A card's text by the names Facebook gives its parts, and whether it is cut: story_message is the text as shown,
    description (of the share box) the whole of it when shown cut; the share box's other words ("m.me", a first name),
    the buttons and the counts are not the post's. body: what follows the date, for a card without those names."""
    message = _lines(card.css_first('[data-ad-rendering-role="story_message"]'))
    if not message:
        if card.css_first("[data-ad-rendering-role]"):  # pictures without a text
            return "", False
        text = "\n".join(_whole_text(body))
        return text, text.endswith("…")
    shown = "\n".join(message)
    text = SEE_MORE.sub("", shown).strip()
    cut = text != shown.strip()
    if cut:
        whole = "\n".join(_lines(card.css_first('[data-ad-rendering-role="description"]')))
        if len(_letters(whole)) > len(_letters(text)) and _letters(whole).startswith(_letters(text)):
            text, cut = whole, False
    named = {l for part in card.css("[data-ad-rendering-role]") for l in _lines(part)}
    before = body[:next((i for i, l in enumerate(body) if l in named), 0)]  # a check-in's place, before every named part
    return "\n".join([*before, text]), cut


def html_cards(html: str) -> list[dict]:
    """The post cards of a rendered page (the proxy's morning round saves the page as it shows: the post search) in the
    form of a wall copy's "dom": {text, date, links, imgs, video, who}. A card scrolled past is empty: left out."""
    from selectolax.lexbor import LexborHTMLParser

    out = []
    for card in LexborHTMLParser(html).css("[aria-posinset]"):
        lines = _lines(card)
        at = next((i for i, l in enumerate(lines) if _CARD_DATE.fullmatch(l)), None)
        if at is None:
            continue
        body = []
        for l in lines[at + 1:]:
            if _CARD_FOOT.match(l):
                break
            if not _CARD_HEAD.match(l):
                body.append(l)
        text, cut = _card_text(card, body)
        links = []
        for a in card.css("a[href]"):
            h = re.sub(r"[?&]__(cft|tn)__.*$", "", a.attributes.get("href") or "")
            h = "https://www.facebook.com" + h if h.startswith("/") else h
            if h.startswith("http") and h not in links:
                links.append(h)
        imgs = [[im.attributes.get("src"), im.attributes.get("alt") or ""] for im in card.css("img")
                if "/t39.30808-6/" in (im.attributes.get("src") or "")]  # the post's photos (not faces, not emoji)
        out.append({"text": text, "cut": cut, "date": lines[at], "links": links, "imgs": imgs, "video": False,
                    "who": re.sub(r"\s+jest w:.*$", "", lines[0]) if at else None})
    return out


def _first(node: dict, key: str, skip: tuple[str, ...] = ("attached_story",)):
    for n in _walk(node, skip):
        v = n.get(key)
        if v not in (None, "", [], {}):
            return v
    return None


def _shared(node: dict) -> dict | None:
    """The post this one shares. Its data has the original in several places: the outer `attached_story` often holds
    only its parts' names, the text and the photos are in one deeper (28.12.2026: 15 of 17 shared posts had lost them).
    The one that says most, with the photos of the one that has most."""
    found = [n["attached_story"] for n in _walk(node) if isinstance(n.get("attached_story"), dict)]
    if not found:
        return None
    best = max(found, key=lambda s: len(_message(s)))
    pictures = max(found, key=lambda s: (len(_photos(s)), s is best))
    return best if pictures is best else {**best, "attachments": pictures.get("attachments")}


def _message(node: dict | None) -> str:
    # The post's own text, else that of a reel it carries (a contest post had its reel's text for its own, 28.12.2026).
    for more in (("attachments",), ()):
        for n in _walk(node or {}, ("attached_story", "feedback", "comment_list_renderer", *more)):
            m = n.get("message")
            if isinstance(m, dict) and m.get("text"):
                return str(m["text"])
    return ""


def _photo_ids(node: dict) -> list[str]:
    return [str(n["id"]) for n in _walk(node.get("attachments") or []) if n.get("__typename") == "Photo" and n.get("id")]


def _photos(node: dict) -> list[tuple[str, str]]:
    """(picture address, Facebook's description of it) of the post's photos, the largest version of each."""
    out: dict[str, tuple[str, str]] = {}
    for n in _walk(node.get("attachments") or []):
        if n.get("__typename") != "Photo" or not n.get("id"):
            continue
        img = next((n[k] for k in ("viewer_image", "photo_image", "image", "large_share_image")
                    if isinstance(n.get(k), dict) and n[k].get("uri")), None)
        if img and n["id"] not in out:
            out[n["id"]] = (img["uri"], str(n.get("accessibility_caption") or ""))
    return list(out.values())


def _video_cover(node: dict | None) -> list[tuple[str, str]]:
    """The still a video is shown with, in a photo's form: often the poster, or a frame with the day and the hour."""
    for n in _walk((node or {}).get("attachments") or []):
        for k in ("preferred_thumbnail", "thumbnailImage"):
            v = n.get(k)
            uri = (v.get("image") or v).get("uri") if isinstance(v, dict) and isinstance(v.get("image") or v, dict) else None
            if uri:
                return [(str(uri), "")]
    return []


def _web_link(node: dict | None) -> str | None:
    """The page a post shares (its link preview's address), not a Facebook one."""
    for n in _walk((node or {}).get("attachments") or []):
        if n.get("__typename") == "ExternalWebLink" and (u := str(n.get("url") or "")).startswith("http") \
                and "facebook.com" not in u:
            return u
    return None


def _share_image(node: dict | None) -> str | None:
    """The picture of a post's link preview (the shared page's own, as Facebook copied it): an article's poster."""
    for n in _walk((node or {}).get("attachments") or []):
        if n.get("__typename") == "GenericAttachmentMedia":
            for k in ("flexible_height_share_image", "large_share_image"):  # the first is not cropped to 1.91:1
                if isinstance(n.get(k), dict) and n[k].get("uri"):
                    return str(n[k]["uri"])
    return None


_TEXT_LINK = re.compile(r"https?://(?![^/\s]*facebook\.com)[^\s<>\"']+[^\s<>\"'.,;:!?)]")
# Facebook shows a long address shortened, "https://example.app/.../fc0f4001-5926-4ce8-bf98...": not an address.
_SHORTENED = re.compile(r"/\.\.\./|/…/")


def _whole(link: str | None) -> str | None:
    """A remembered link, unless it is one Facebook shortened (remembered before _text_link() knew them)."""
    return None if not link or _SHORTENED.search(link) else link


def _text_link(text: str) -> str | None:
    """The first whole address written in a post's text, not one Facebook shortened for showing."""
    for m in _TEXT_LINK.finditer(text or ""):
        after = text[m.end():m.end() + 3]
        if not _SHORTENED.search(m.group(0)) and not after.startswith(("...", "…")):
            return m.group(0)
    return None


def _unwrap(u: str) -> str:
    """A link as Facebook's redirect (l.facebook.com/l.php?u=…) gives it: the page it leads to."""
    parts = urlsplit(u)
    if (parts.hostname or "").lower().endswith("facebook.com") and parts.path == "/l.php":
        return (parse_qs(parts.query).get("u") or [""])[0]
    return u


def _href_link(links: list[str]) -> str | None:
    """The first page outside Facebook a post links to, as its link's href gives it: Facebook's redirect
    (l.facebook.com/l.php?u=…) is undone."""
    for u in links:
        u = _unwrap(u)
        host = (urlsplit(u).hostname or "").lower()
        if u.startswith("http") and host and not host.endswith(("facebook.com", "fb.me", "fbcdn.net", "instagram.com")):
            return u
    return None


# An address the screen shows shortened: its end cut ("https://example.org/koncert/Nazwa/Tarnow...") or its middle
# ("https://example.app/.../87a1db2c-6897..."). The post's link data holds it whole.
_CUT_LINK = re.compile(r"(?:https?://)?(?:www\.)?[\w-]+(?:\.[\w-]+)+/\S*?(?:\.\.\.|…)(?=\s|$)")


def _bare(u: str) -> str:
    return re.sub(r"(?i)^(?:https?://)?(?:www\.)?", "", u)


def expand_links(text: str, targets: list[str]) -> str:
    """The post's text with each shortened address replaced by the whole one among targets (its links' hrefs,
    Facebook's redirect undone, or the addresses in the post's data) that it is the start of; one with no match
    stays as it is."""
    whole = [u for u in (_unwrap(t) for t in targets if t) if u.startswith("http") and not _SHORTENED.search(u)
             and "facebook.com" not in (urlsplit(u).hostname or "")]
    if not whole or not text:
        return text

    def full(m: re.Match) -> str:
        shown = _bare(re.sub(r"(?:\.\.\.|…)$", "", m.group(0)))
        pattern = "/(?:.*/)?".join(re.escape(part) for part in re.split(r"/(?:\.\.\.|…)/", shown))
        return next((u for u in whole if re.match(pattern, _bare(u), re.I)), m.group(0))

    return _CUT_LINK.sub(full, text)


def _link_data(node: dict | None) -> list[str]:
    """The addresses a post's data holds for its links: its text's links (message ranges) and its link preview."""
    out = []
    for n in _walk(node or {}):
        if isinstance(n.get("external_url"), str):
            out.append(n["external_url"])
        if n.get("__typename") in ("ExternalUrl", "ExternalWebLink") and isinstance(n.get("url"), str):
            out.append(n["url"])
    return out


VIDEO_RE = re.compile(r'"__typename":\s*"(Video|Reel\w*)"|"is_playable":\s*true|Reels?StyleRenderer|/reel/|/videos/')


def parse_wall(text: str, anywhere: bool = False) -> list[dict]:
    """The posts in the proxy's copy of a wall, newest first: id, t (published, epoch), url, text, photos
    [(address, description)], video, events (ids of Facebook Events it carries), actor. anywhere: posts wherever the
    data holds them (a group's, the post search's), not only a Page's timeline. A rendered page (the post search, in the
    morning round) is read too: its data and its post cards."""
    if text.lstrip().startswith("<"):
        copy, anywhere = {"html": text, "dom": html_cards(text)}, True
    else:
        copy = json.loads(text)
    posts: dict[str, dict] = {}
    for doc in _documents(copy):
        for node in _feed_stories(doc) + (_any_stories(doc) if anywhere else []):
            pid = str(node["post_id"])
            t = node.get("creation_time") or _first(node, "creation_time")
            own = _message(node)
            shared = _shared(node)
            text_parts = [own] + ([_message(shared)] if shared and _message(shared) != own else [])
            text_parts = [expand_links(t, _link_data(node)) for t in text_parts]
            photos = _photos(node) + (_photos(shared) if shared else [])
            cover = [] if photos else _video_cover(node) or _video_cover(shared)
            attachments = json.dumps(node.get("attachments") or [], ensure_ascii=False)
            post = {
                "id": pid,
                "t": int(t) if isinstance(t, (int, float, str)) and str(t).isdigit() else None,
                "url": node.get("permalink_url") or _first(node, "wwwURL") or _first(node, "url"),
                "text": "\n\n".join(p for p in text_parts if p).strip(),
                "photos": photos or cover,
                "cover": bool(cover),
                "video": bool(VIDEO_RE.search(attachments) or VIDEO_RE.search(str(node.get("permalink_url") or ""))
                              or (shared and VIDEO_RE.search(json.dumps(shared.get("attachments") or [])))),
                "events": sorted({str(n["id"]) for n in _walk(node.get("attachments") or [])
                                  if n.get("__typename") == "Event" and n.get("id")}),
                "actor": ((node.get("actors") or [{}])[0] or {}).get("name"),
                "photo_ids": _photo_ids(node) + (_photo_ids(shared) if shared else []),
                # A link post (an article about a Christmas-tree sale): the page it shares and its preview picture.
                "link": _web_link(node) or _web_link(shared) or _text_link(own),
                "link_img": _share_image(node) or _share_image(shared),
            }
            old = posts.get(pid)
            if not old or len(post["text"]) + len(post["photos"]) > len(old["text"]) + len(old["photos"]):
                posts[pid] = post
    out = sorted(posts.values(), key=lambda p: -(p["t"] or 0))
    return out + _screen_posts(copy.get("dom") or [], out)


MONTHS = {m: i + 1 for i, m in enumerate(("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca",
                                           "sierpnia", "września", "października", "listopada", "grudnia"))}
SHOWN_DATE_RE = re.compile(r"(\d{1,2}) (\w+) (\d{4}) o (\d{1,2}):(\d{2})")
_CARD_DATE = re.compile(r"\w+, " + SHOWN_DATE_RE.pattern)  # "wtorek, 24 listopada 2026 o 14:59"


def _shown_date(text: str | None) -> int | None:
    from zoneinfo import ZoneInfo
    m = SHOWN_DATE_RE.search(text or "")
    if not m or m.group(2) not in MONTHS:
        return None
    try:
        return int(datetime(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)), int(m.group(4)), int(m.group(5)),
                            tzinfo=ZoneInfo(TZ_NAME)).timestamp())
    except ValueError:
        return None


def _letters(text: str) -> str:
    """Text compared without emoji, punctuation and spacing (the screen drops emoji, the data keeps them)."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").lower())


def _screen_posts(shown: list, feed: list[dict]) -> list[dict]:
    """The posts the page showed that the feed's data does not hold (same text, link or photo: the same post)."""
    texts = [_letters(p["text"]) for p in feed]
    urls = {p["url"] for p in feed if p["url"]}
    photo_ids = {i for p in feed for i in p.get("photo_ids", [])}
    out = []
    # A post read before its "Wyświetl więcej" was opened, and after: the cut copy is the start of the whole one.
    shown = [d for d in shown if isinstance(d, dict)]
    cut: set[int] = set()
    for d in shown:
        raw = str(d.get("text") or "").strip()
        d["text"] = SEE_MORE.sub("", raw).strip()
        if d.get("cut") or d["text"] != raw:
            cut.add(id(d))
    whole = [_letters(d["text"]) for d in shown]
    shown = [d for i, d in enumerate(shown)
             # not a post of pictures alone: its empty text is the start of any other (El Paso's posters, 29.12.2026)
             if not whole[i] or not any(j != i and len(w) > len(whole[i]) and w.startswith(whole[i]) for j, w in enumerate(whole))]
    for d in shown:
        text = d["text"]
        links = [str(u) for u in d.get("links") or []]
        # Facebook's own (the post, its photos, an event), not the pages it links to (their hrefs: _href_link)
        fb = [u for u in links if (urlsplit(u).hostname or "").endswith("facebook.com") and urlsplit(u).path != "/l.php"]
        fbids = {m.group(1) for u in fb if (m := re.search(r"fbid=(\d+)", u))}
        key = _letters(text)[:60]
        if (key and any(key in t for t in texts)) or urls & set(links) or fbids & photo_ids:
            continue
        if not key and not d.get("imgs"):
            continue
        post_url = next((u for u in fb if re.search(r"/posts/|/permalink|story_fbid", u)), None)
        full = expand_links(text, links)
        out.append({
            "id": "s" + hashlib.sha256((text or " ".join(links)).encode()).hexdigest()[:16],
            "t": _shown_date(d.get("date")),
            "url": post_url or next((u for u in fb if "fbid=" in u), None),
            "text": full,
            "photos": [(str(i[0]), str(i[1] if len(i) > 1 else "")) for i in d.get("imgs") or [] if i],
            "video": bool(d.get("video")),
            "events": sorted({m.group(1) for u in fb if (m := re.search(r"/events/(\d+)", u))}),
            "actor": d.get("who"),
            "photo_ids": sorted(fbids),
            "link": _href_link(links) or _text_link(full),
            "link_img": None,  # the screen's pictures (link previews too) are its photos
            "screen": True,
            **({"cut": True} if id(d) in cut else {}),
        })
    return out


def post_address(url: str | None) -> str | None:
    """The page of a post the screen linked (its permalink without a comment's part, or its photo's page)."""
    if not url or not http.FB_POST.search(url):
        return None
    parts = urlsplit(url)
    q = parse_qs(parts.query)
    keep = {k: q[k][0] for k in ("story_fbid", "id", "fbid", "set") if q.get(k)}
    return urlunsplit(("https", "www.facebook.com", parts.path, urlencode(keep), ""))


def whole_text(page: str, cut: str) -> str | None:
    """A cut post's whole text from its own page: the post in the page's data whose text begins as the cut one
    does, else the page's text from the cut one's first line on, up to the post's footer."""
    start = _letters(cut)
    if len(start) < 8:
        return None
    try:
        posts = parse_wall(page, anywhere=True)
    except ValueError:
        posts = []
    for q in posts:
        if len(_letters(q["text"])) > len(start) and _letters(q["text"]).startswith(start):
            return q["text"]
    if not page.lstrip().startswith("<"):
        return None
    from selectolax.lexbor import LexborHTMLParser
    tree = LexborHTMLParser(page)
    for node in tree.css("script, style, noscript, template"):  # the page's code and data, never the post's text
        node.decompose()
    body = tree.body
    lines = [l.strip() for l in (body.text(separator="\n") if body else "").split("\n") if l.strip()]
    first = _letters(cut.split("\n")[0])
    at = next((i for i, l in enumerate(lines) if first and _letters(l).startswith(first)), None)
    if at is None:
        return None
    taken = []
    for l in lines[at:]:
        if _CARD_FOOT.match(l) or re.fullmatch(r"(?i)wyświetl mniej|see less", l):
            break
        taken.append(l)
    text = "\n".join(taken)
    return text if len(_letters(text)) > len(start) and _letters(text).startswith(start) else None


def _opened(src, post: dict) -> str | None:
    """The whole text of a post its wall showed cut: the proxy's copy of the post's own page (asked with the login mark,
    as the wall is). Without a copy yet the page goes on the proxy's list; None meanwhile."""
    url = post_address(post.get("url"))
    if not url:
        return None
    resp = http.from_proxy(url, render=True, login=True)
    if resp is None:
        log.info("%s: a post cut short: asked the proxy for its page %s", src.cfg.id, url)
        return None
    return whole_text(resp.text, post["text"])


# ── what was asked before ────────────────────────────────────────────────────────────────────


class PostStore:
    """post id -> {t: published, h: text hash, ev: the AI's events (None: not asked yet), why, url and img (a post
    with events), pictures (asked with them), more (to be asked with them)}."""

    def __init__(self, cache_dir):
        self.path = cache_dir / STORE
        try:
            self.data: dict[str, dict] = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}
        cutoff = time.time() - KEEP_DAYS * 86400
        self.data = {k: v for k, v in self.data.items() if (v.get("t") or v.get("seen") or 0) >= cutoff}

    def get(self, pid: str) -> dict | None:
        return self.data.get(pid)

    def put(self, pid: str, **rec) -> None:
        self.data[pid] = {**rec, "seen": int(time.time())}

    def same_text(self, page: str, h: str) -> dict | None:
        """An answer for the same text on the same Page (a post published again under a new id)."""
        return next((r for r in self.data.values() if r.get("page") == page and r.get("h") == h
                     and r.get("ev") is not None and not r.get("more") and r.get("why") != "video"), None)

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False))
        except OSError as e:
            log.warning("facebook posts: cannot store %s: %s", self.path, e)


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def skipped(text: str, skip: re.Pattern | None = None, keep: re.Pattern | None = None) -> bool:
    """A skip word (food, promotions, jobs…) and no event word; or the Page's own skip pattern (`posts_skip`), which
    no event word overrides (a timetable of a course's lessons is full of hours)."""
    if skip and skip.search(text):
        return True
    return bool(SKIP_WORDS.search(text)) and not (EVENT_WORDS.search(text) or (keep and keep.search(text)))


def _day(t: int) -> date:
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(t, ZoneInfo(TZ_NAME)).date()


def _post_text(post: dict) -> str:
    """What the AI reads: the post's text, then Facebook's description of each photo (it often reads the poster's
    text: "Może być zdjęciem przedstawiającym tekst „KARAOKE 12.12”")."""
    captions = [c for _, c in post["photos"] if c and "Brak dostępnego opisu" not in c]
    text = unicodedata.normalize("NFKC", post["text"])[:MAX_TEXT]
    if post["photos"]:
        text += f"\n[{len(post['photos'])} zdj.]" + "".join(f"\n[zdjęcie: {c}]" for c in captions[:4])
    return text.strip()


POSTERS_MIN = 2


def posters(post: dict) -> bool:
    """Several pictures with text on them ("Może być ilustracją przedstawiającą tekst"): a month's timetable, a week's
    programme. When the text says nothing of events, the pictures are read all the same (the text's model once said
    they were not needed for a timetable of 26 classes, 17.12.2026)."""
    return sum("tekst" in (c or "").lower() for _, c in post["photos"]) >= POSTERS_MIN


def fill_from_older(ev, item: dict, post: dict, sid: str, label: str, same: bool = False) -> None:
    """What an older post of the Page says of the same event and the newest does not: its price, its end, its text and
    poster. El Paso's holiday hours named its New Year's Eve dinner; the price and the menu were on the poster of
    two weeks before (29.12.2026). Only an event of the same name: two at one hour can be two events. same: a contest
    known to be the same one (same_contest): on from the older post, to the day either names."""
    if ev is None or not same and _letters(ev.title) != _letters(item.get("title")):
        return
    ev.price = ev.price or item.get("price") or None
    if same:
        start, _ = to_datetime(item["start"])
        end, _ = to_datetime(item.get("end"))
        ev.start, ev.end = min(ev.start, start), ev.end or end
        ev.contest = ev.contest or contest.read(item.get("konkurs"), post.get("link"))
    if not ev.end and item.get("end"):
        end, day = to_datetime(item["end"])
        ev.end = end if end and not day and end > ev.start else None
    if ev.source_texts:  # else its description is its text, taken below when the older one says more
        known, said = {t for _, _, t in ev.source_texts}, (item.get("description") or "").strip()
        more = post_texts(post["text"], said, sid, label) or ([(sid, f"{label}{POST_SUMMARY}", said)] if said else [])
        ev.source_texts = [*ev.source_texts, *(t for t in more if t[2] not in known)]
    if len(item.get("description") or "") > len(ev.description or ""):
        ev.description = item["description"]
    if (pic := _picture(post, item)) and pic != ev.image and pic not in ev.images:
        ev.images = [*ev.images, pic]


# A post that asks people to do something for a chance of a prize. Each alone is not enough ("dostawa za darmo").
_PRIZE = re.compile(r"(?i)\b(konkurs\w*|wygra(?:j|jcie|ć|nia|cie|sz)\b|do wygrania|zgarnij\w*|zgarnąć|rozdaj\w*|rozdanie|giveaway|"
                    r"(?:wy)?losuj\w*|losowani\w*|nagrod[aęyą]\b|nagród\b|za darmo)")
_ENTER = re.compile(r"(?i)\b(komentarz\w*|skomentuj\w*|polub\w*|udostępni\w*|oznacz(?:cie|yć)?\b|zgłoś\w*|zgłosze\w*|weź\w* udział|"
                    r"wzięcia udziału|wziąć udział|odpowiedz\w*|napisz\w*|prześlij\w*|wyślij\w*|regulamin\w*)")
CONTEST_NOTE = ("[Uwaga: ten post może być konkursem albo rozdaniem (nagroda za komentarz, polubienie, udostępnienie, oznaczenie "
                "albo zgłoszenie). Jeśli tak jest i termin nie minął, wypisz go z category \"konkursy\", także bez terminu.]\n")


def looks_like_contest(text: str) -> bool:
    return bool(_PRIZE.search(text) and _ENTER.search(text)) and not (RESULTS.search(text) and not RESULTS_LATER.search(text))


def _contest_words(title: str | None) -> set[str]:
    """What a contest's title says of it, by the words' stems: "Konkurs: pizza 42 cm" → {"pizza", "42"}."""
    return {w[:5] for w in re.findall(r"\w+", (title or "").lower())
            if (len(w) > 3 or w.isdigit()) and not w.startswith("konkurs")}


def same_contest(ev, item: dict) -> bool:
    """An older post (item) of the wall about the contest `ev`: a reminder of it, not another contest. Its start is the
    day of the post, so the days cannot tell; the prize's name does, unless the older one had closed by then."""
    start, _ = to_datetime(item.get("start"))
    end, _ = to_datetime(item.get("end"))
    if start is None or item.get("category") != contest.CONTESTS or not 0 <= (ev.start - start).days < contest.OPEN_DAYS:
        return False
    if end is not None and (end.date() < ev.start.date() or ev.end is not None and end.date() != ev.end.date()):
        return False
    if end is None and (ev.start - start).days >= 7:  # a weekly giveaway of the same voucher
        return False
    a, b = _contest_words(ev.title), _contest_words(item.get("title"))
    return bool(a and b) and len(a & b) >= 0.6 * min(len(a), len(b))


# …and not a promise of them: "wyniki konkursu ogłosimy w piątek", "zwycięzcę wylosujemy".
RESULTS_LATER = re.compile(r"(?i)\b(wygraj|ogłosimy|podamy|poznamy|poznacie|wylosujemy|wybierzemy|nagrodzimy|wyłonimy|ogłoszenie wyników|"
                           r"(?:zostan|będ)[ąie]\w* (?:ogłoszon|wylosowan|wyłonion|wybran)\w*)")


def contest_closed(ev, posts: list[dict]) -> date | None:
    """The day a contest with no closing day was over: the first later post of the wall that gives a contest's results.
    Trzy Oliwki: the contest on 3.12, "Konkurs wygrał Piotr…" on 8.12."""
    first = _day(int(ev.start.timestamp()))
    days = [d for p in posts if p.get("t") and (d := _day(p["t"])) > first
            and RESULTS.search(text := p.get("text") or "") and not RESULTS_LATER.search(text)]
    return min(days, default=None)


def hour_on_picture(events: list[dict], post: dict) -> bool:
    """An event the text gives no hour for, from a post with a picture with text on it: the poster may say it.
    Szczęście's "widzimy się już 26 grudnia… koncertem Wojciecha Jackowca" came out all day; its holiday poster says
    "Koncert Wojciech Jackowiec 18:30", and the AI, though asked to, did not ask for the picture (23.12.2026). A
    contest has no hour (its days are when to enter). A video's cover has no description to say it holds text."""
    return any(len(str(e.get("start") or "")) <= 10 and e.get("category") != "konkursy" for e in events) \
        and (bool(post.get("cover")) or any("tekst" in (c or "").lower() for _, c in post["photos"]))


def post_hash(post: dict, legacy: bool = False) -> str:
    """What tells a post read before from a new or changed one: its text, with its photos' descriptions (what the
    AI reads); a post of a few words by its pictures too (every poster posted without text would otherwise be "the
    same text" as the first one). legacy: its photos in the order they were taken before 17.12.2026 (last to
    first), so the posts read then are known still and not asked again."""
    if legacy:
        post = {**post, "photos": post["photos"][::-1], "photo_ids": (post.get("photo_ids") or [])[::-1]}
    text = _post_text(post)
    return text_hash(text if len(post["text"]) >= 40 else text + "|" + " ".join(
        post.get("photo_ids") or [u.split("?")[0] for u, _ in post["photos"]]) + ("|video" if post["video"] else ""))


# ── reading a wall ───────────────────────────────────────────────────────────────────────────


class WallReader:
    """One build's AI requests for posts, across every Page (a cap of their own, inside the AI's daily one)."""

    # Only against a loop: every wall with a new post takes a request, and there are over fifty walls (29.12.2026: at 15
    # the last walls' posts waited for the next day). The AI's daily allowance is ai.budget_left().
    CALLS_PER_BUILD = 90
    IMAGE_CALLS_PER_BUILD = 30
    calls = 0
    image_calls = 0


ARTICLE_CHARS = 3500  # of the page a post links, read with the post


def _article_link(p: dict) -> str | None:
    """The page a post links, when it is one to read: not Facebook's or a video's, not a shortened address."""
    link = p.get("link") or ""
    host = (urlsplit(link).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if not link.startswith("http") or http.is_short_link(link) or re.search(
            r"(^|\.)(facebook\.com|fb\.com|fb\.me|messenger\.com|instagram\.com|tiktok\.com|youtube\.com|youtu\.be|spotify\.com|wa\.me|t\.me)$", host):
        return None
    return link


def only_mentioned(item: dict, post: dict) -> bool:
    """The post shares an article about something else, which names this event on the way: RDN's "Fajerwerki pod lupą
    policji. Za sprzedaż petard dzieciom grozi nawet więzienie" gave the town's New Year's Eve the picture and the link of
    a report on fireworks (31.12.2026). Told by the headline in the article's address, when it has one: none of its words
    is in the event's title or place, or a name in its description (a band's). An address of numbers, or of a venue's own
    section, says nothing."""
    if item.get("category") == contest.CONTESTS or not (link := _article_link(post)):
        return False
    headline = max((_plain_words(part) for part in urlsplit(link).path.split("/")), key=len, default=set())
    names = " ".join(re.findall(r"(?<=[\w,„] )[A-ZĄĆĘŁŃÓŚŹŻ]\w+|(?<=„)\w+", item.get("description") or ""))  # not a sentence's first word
    return len(headline) >= HEADLINE_WORDS and not headline & _plain_words(f"{item.get('title')} {item.get('location_name')} {names}")


HEADLINE_WORDS = 5  # of an article's address, for it to be a headline: "co-sie-dzieje" is a venue's list of events


def _plain_words(text: str) -> set[str]:
    """Words of four letters and more by their first five, no Polish letters; the town's name tells no event from another."""
    return {w[:5] for w in re.findall(r"[a-z]{4,}", unidecode(unquote(text)).lower()) if not w.startswith("tarn")}


def _undated_contest(rec: dict | None) -> bool:
    """Answered with a contest that has no last day, the page its post links not read with it (before 29.12.2026)."""
    return bool(rec) and not rec.get("art") and any(e.get("category") == contest.CONTESTS and not e.get("end") for e in rec.get("ev") or [])


def wall_events(src: FacebookPagesSource, url: str, seen_events: set[str]):
    """The events announced in the posts of the Page at `url` (the proxy's copy of its wall), then the
    Facebook Events its posts carry that `seen_events` does not hold yet."""
    from ..ai import gemini, left_waiting

    try:
        resp = http.get(url, retries=0)
    except http.ProxyLimitReached:
        log.info("%s: asked the proxy for the wall %s", src.cfg.id, url)
        return
    except Exception as e:
        log.info("%s: wall %s not read: %s", src.cfg.id, url, e)
        return
    kind = wall_kind(url)
    try:
        posts = parse_wall(resp.text, anywhere=kind != "page")
    except ValueError:
        log.info("%s: the proxy's copy of %s is not a wall", src.cfg.id, url)
        return
    try:
        fetched = date.fromisoformat(resp.headers.get("X-Proxy-Day", ""))
    except ValueError:
        fetched = date.today()
    opts = src.cfg.options
    # The post search's results reach weeks back, and a contest stays open for weeks (posts_days).
    days = int(opts.get("posts_days") or POSTS_DAYS)
    cutoff = fetched - timedelta(days=days)
    only = set(opts.get("posts_only") or [])  # the categories kept: the post search wants its contests alone
    skip = re.compile(opts["posts_skip"], re.I) if opts.get("posts_skip") else None
    keep = re.compile(opts["posts_keep"], re.I) if opts.get("posts_keep") else None
    # A group's or the search's posts are written by many, people among them: the source is named after the group or
    # the search, never after a poster, and has no Page picture (fbpages).
    own_name = src.cfg.name.removeprefix("Facebook - ")
    page = own_name if kind != "page" else next((p["actor"] for p in posts if p["actor"]), None) or own_name
    store = PostStore(src.settings.cache_dir)
    ai = gemini(src.settings)
    key = wall_key(url)
    # The search's posts come from all over Poland: no default town, the author named for the AI to place it.
    where = ("brak (posty z całej Polski: miejscowość z posta albo z nazwy autora; gdy jej nie ma, town = null)"
             if kind == "search" else src.default_location_text())

    def remember(p: dict, h: str, ev: list, why: str, **more) -> None:
        # the post's link and picture too: its events stay listed after the post leaves the days read (below)
        plain = {"photo": 1} if p["photos"] and _no_text_on(p["photos"][0][1]) else {}
        link = {**plain, "url": p["url"], "img": _picture(p), "link": p.get("link"), "text": p["text"][:MAX_TEXT]} if ev else {}
        # a cut post's whole text, read from its own page: not asked of the proxy again
        whole = {"whole": p["text"][:MAX_TEXT]} if p.get("opened") else {}
        art = {"art": 1} if articles.get(_article_link(p)) else {}
        store.put(p["id"], t=p["t"] or int(time.time()), h=h, ev=ev, why=why, page=key, k1=1, **link, **whole, **art,
                  **more)

    # A post read off the screen without its date written out: shown among this week's posts, so it is recent.
    recent = [p for p in posts if (p["t"] and _day(p["t"]) >= cutoff) or (not p["t"] and p.get("screen"))]
    # The page a post links is read with it, not the post alone: RDN's post said a festival takes entries, its article
    # until when, and where and when the festival is (29.12.2026).
    links = [link for p in recent if (link := _article_link(p)) and not skipped(p["text"], skip, keep)
             and ((rec := store.get(p["id"])) is None or rec.get("ev") is None or _undated_contest(rec))]
    articles = read_articles(src.cfg.id, {}, links, src.settings.cache_dir) if links else {}
    ask: list[dict] = []
    answered: list[tuple[dict, list[dict]]] = []
    attached: list[str] = []
    twins: list[tuple[dict, str]] = []
    counts = {"video": 0, "skip": 0, "known": 0, "cut": 0}
    for p in recent:
        attached += [e for e in p["events"] if e not in seen_events and e not in attached]
        if p.get("cut"):
            # Its text cut short ("… Wyświetl więcej"): never read as if whole. It waits for the whole text, from the
            # post's own page (the proxy's copy) or from the wall read again.
            whole = (store.get(p["id"]) or {}).get("whole") or _opened(src, p)
            if not whole:
                counts["cut"] += 1
                continue
            p.update(text=whole, opened=True, link=p.get("link") or _text_link(whole))
        text = _post_text(p)
        if kind == "search" and p.get("actor"):
            text = f"Autor: {p['actor']}\n{text}"
        h, h_before = post_hash(p), post_hash(p, legacy=True)
        rec = store.get(p["id"])
        # Answered "no event" before contests were read, the post naming one: asked once more (base.CONTEST_HINT).
        again = bool(rec) and rec.get("ev") == [] and not rec.get("k1") and bool(CONTEST_HINT.search(p["text"]))
        # Videos were not read before 29.12.2026: 26 of 159 posts, contests and a concert among them.
        again = again or bool(rec) and rec.get("why") == "video"
        # Left out by its words alone, and no longer: a word was added since (contests that never say "konkurs").
        again = again or bool(rec) and rec.get("why") == "skip" and len(p["text"]) >= 15 and not skipped(p["text"], skip, keep)
        again = again or _undated_contest(rec) and bool(articles.get(_article_link(p)))
        if article := articles.get(_article_link(p)):
            text += f"\n\n[Strona, do której post odsyła: {p['link']}]\n{article[:ARTICLE_CHARS]}"
        if rec and rec.get("h") in (h, h_before) and rec.get("ev") is not None and not rec.get("more") and not again:
            if rec.get("sent"):
                p["sent"] = rec["sent"]
            elif ((len(rec["ev"]) > 1 or rec.get("why") == "no picture") and len(p["photos"]) > 1) \
                    or hour_on_picture(rec["ev"], p):
                # Several events, several pictures, read before the AI said which picture is whose (a month's
                # timetable gave every event its cover, 17.12.2026), or its pictures could not be read: once more with
                # them; its answer stays until then.
                day = _day(p["t"]).isoformat() if p["t"] else f"nieznany (przed {fetched.isoformat()})"
                ask.append({"post": p, "id": p["id"], "day": day, "text": text, "h": h, "more": True,
                            "fallback": rec["ev"]})
                counts["known"] += 1
                continue
            if p["photos"] and _no_text_on(p["photos"][0][1]):
                rec["photo"] = 1  # for when the post leaves the days read (for_its_events)
            answered.append((p, rec["ev"]))
            counts["known"] += 1
            continue
        if not rec and (twin := store.same_text(key, h)):
            remember(p, h, twin["ev"], "same text")
            answered.append((p, twin["ev"]))
            counts["known"] += 1
            continue
        counts["video"] += bool(p["video"])
        if p["events"] and len(p["text"]) < 40:  # "X created an event": the event itself is read below
            remember(p, h, [], "event")
            continue
        if (len(p["text"]) < 15 and not p["photos"]) or skipped(p["text"], skip, keep):
            remember(p, h, [], "skip")
            counts["skip"] += 1
            continue
        if any(a["h"] == h for a in ask):  # the same text twice in these days: asked once, answer shared
            twins.append((p, h))
            continue
        day = _day(p["t"]).isoformat() if p["t"] else f"nieznany (w ostatnich dniach przed {fetched.isoformat()})"
        ask.append({"post": p, "id": p["id"], "day": day, "text": text, "h": h,
                    "more": bool(rec and rec.get("more")),
                    # waiting for its picture for the hour only: listed meanwhile, as the text gave it
                    **({"fallback": rec["ev"]} if rec and rec.get("more") and rec.get("h") in (h, h_before)
                       and rec.get("ev") and hour_on_picture(rec["ev"], p) else {})})

    # New posts, several to a request
    for i in range(0, len(ask), POSTS_PER_CALL):
        batch = [a for a in ask[i:i + POSTS_PER_CALL] if not a["more"]]
        if not batch:
            continue
        if WallReader.calls >= WallReader.CALLS_PER_BUILD or not ai.budget_left():
            log.info("%s: %d posts wait for the next build (AI budget)", src.cfg.id, len(ask) - i)
            break
        WallReader.calls += 1
        got = ai.read_posts(batch, source=page, default_location=where)
        if got is None:
            break
        # The AI passes over some contests now and then (a giveaway with no date, one time in two, 29.12.2026): a post
        # that reads like one and was answered with nothing is asked about once more, the contest pointed out.
        missed = [{**a, "text": CONTEST_NOTE + a["text"]} for a in batch if looks_like_contest(a["post"]["text"])
                  and not (got.get(a["id"]) or {}).get("events")]
        if missed and ai.budget_left():
            WallReader.calls += 1
            got = {**got, **{k: r for k, r in (ai.read_posts(missed, source=page, default_location=where) or {}).items()
                             if r.get("events")}}
        for a in batch:
            r = got.get(a["id"]) or {"needs_image": False, "events": []}
            more = (r["needs_image"] or (not r["events"] and (posters(a["post"]) or not _letters(a["post"]["text"])))
                    or hour_on_picture(r["events"], a["post"])) and bool(a["post"]["photos"])
            remember(a["post"], a["h"], r["events"], "ai", more=more)
            a["more"] = more
            a["read"] = not more
            if more and not r["needs_image"] and hour_on_picture(r["events"], a["post"]):
                a["fallback"] = r["events"]  # listed without its hour until its picture is read
            if not more:
                answered.append((a["post"], r["events"]))

    # Posts whose poster says what the text does not: once more, with their pictures
    for a in sorted(ask, key=lambda a: bool(a["post"].get("cover"))):  # the few picture requests: posters before videos' covers
        if not a["more"]:
            continue
        if WallReader.image_calls >= WallReader.IMAGE_CALLS_PER_BUILD or not ai.budget_left():
            break
        sent = _images(a["post"])
        if not sent:
            a["read"] = True
            if "fallback" not in a:
                remember(a["post"], a["h"], [], "no picture")
            continue
        WallReader.image_calls += 1
        a["post"]["sent"] = [uri for uri, _, _ in sent]  # the AI's "picture" counts these, from 1
        got = ai.read_posts([a], source=page, default_location=where,
                            images=[(mime, data) for _, mime, data in sent])
        if got is None:
            break
        a["read"] = True
        events = (got.get(a["id"]) or {}).get("events") or []
        if not events and a.get("fallback"):  # asked again and found nothing: what it found before stays,
            # read with the pictures (not asked again every build, each time one of the few picture requests)
            remember(a["post"], a["h"], a["fallback"], "ai+img", pictures=True, sent=a["post"]["sent"])
            answered.append((a["post"], a["fallback"]))
            a["done"] = True
            continue
        remember(a["post"], a["h"], events, "ai+img", pictures=True, sent=a["post"]["sent"])
        answered.append((a["post"], events))
        a["done"] = True
    left_waiting(ai, "posts", sum(not a.get("read") for a in ask))
    for a in ask:  # asked again with pictures but not answered in this build: the earlier answer meanwhile
        if a.get("fallback") and not a.get("done"):
            answered.append((a["post"], a["fallback"]))
    for p, h in twins:
        if twin := store.same_text(key, h):
            remember(p, h, twin["ev"], "same text")
            answered.append((p, twin["ev"]))
    store.save()

    # Posts older than the days read: their events, as answered then, stay until KEEP_DAYS (a post of 8 December
    # announcing 31 December is still listed on the 20th). Events already over are dropped later, as any source's.
    shown = {p["id"] for p, _ in answered} | {a["id"] for a in ask}
    by_id = {p["id"]: p for p in posts}
    for pid, rec in list(store.data.items()):
        if rec.get("page") == key and rec.get("ev") and pid not in shown and not rec.get("more"):
            # Remembered before links were kept: the wall's copy still shows the post (an article's picture, 15.12.2026).
            whole = by_id.get(pid) or {}
            img = rec.get("img") or _picture(whole)
            answered.append(({"id": pid, "t": rec.get("t"), "url": rec.get("url"),
                              "text": whole.get("text") or rec.get("text") or "",
                              "link": _whole(rec.get("link")) or whole.get("link"), "sent": rec.get("sent"),
                              "photos": [(img, PLAIN_PHOTO if rec.get("photo") else "")] if img else []}, rec["ev"]))

    found = 0
    taken: dict[str, Any] = {}  # start -> its event (None: not made)
    # Newest post first: a Page that posts its programme again (each post naming the same nights) gives each night
    # once, as its latest post tells it. Two events of one Page at the same minute are one event.
    answered.sort(key=lambda pi: -(pi[0]["t"] or 0))
    for told, items in answered:
        told = for_its_events(told, items)
        for item in items:
            # An article about something else lends the event it mentions none of its link, its text or its picture
            # (but for one the AI was shown and named for this event).
            p = {**told, "text": "", "link": None, "link_img": None, "photos": []} if only_mentioned(item, told) else told
            if only and item.get("category") not in only:
                continue
            when = str(item.get("start") or "")[:16]
            if item.get("category") == contest.CONTESTS:
                # "do końca tego tygodnia": from the day of this very post, also when the AI's answer left it out
                if not item.get("end") and p.get("t") and (last := contest.said_end(p.get("text"), _day(p["t"]))):
                    item = {**item, "end": last.isoformat()}
                # Its start is the day of its post: two contests posted on one day are two, a reminder a day later is none.
                if known := next((e for e in taken.values() if e and is_contest(e) and same_contest(e, item)), None):
                    fill_from_older(known, item, p, src.cfg.id, fb_label(page), same=True)
                    continue
                when = f"{when} {contest.CONTESTS} {p['id']} {item.get('title')}"
            if when in taken:
                fill_from_older(taken[when], item, p, src.cfg.id, fb_label(page))
                continue
            taken[when] = None
            pic = _picture(p, item)
            ev = src.make_event(
                title=item.get("title"), start=item.get("start"), end=item.get("end"),
                url=p["url"] or url, description=item.get("description") or p["text"][:1500],
                location_name=item.get("location_name"), address=item.get("address"), town=item.get("town"),
                price=item.get("price"), image=pic, images=_more_photos(p, items, pic),
                categories=[item.get("category")] if item.get("category") else None,
            )
            if ev:
                ev.contest = contest.read(item.get("konkurs"), p.get("link"))
                ev.title = unicodedata.normalize("NFKC", ev.title)
                ev.source = SourceRef(src.cfg.id, fb_label(page), ev.source.url, page=key if kind == "page" else None)
                ev.source_texts = post_texts(p["text"], item.get("description"), src.cfg.id, fb_label(page))
                if p.get("link"):  # the article the post shares: its page is read too (picture, hour, text)
                    host = (urlsplit(p["link"]).hostname or "").removeprefix("www.")
                    ev.sources = [ev.source, SourceRef(src.cfg.id, host or p["link"], p["link"])]
                if isinstance(getattr(src, "_page_of", None), dict) and kind == "page":  # the venue's kind (venue_kind)
                    src._page_of[ev.source.url] = key
                found += 1
                taken[when] = ev
    for ev in taken.values():
        if ev and is_contest(ev) and not ev.end and (over := contest_closed(ev, [
                p for p in posts if not any(i.get("category") == contest.CONTESTS for i in (store.get(p["id"]) or {}).get("ev") or [])])):
            contest.close(ev, over)
    yield from (ev for ev in taken.values() if ev)
    log.info("%s: wall %s: %d posts in %d days (%d known, %d asked, %d of the new ones videos, %d skipped, %d cut short and waiting "
             "for their whole text), %d events", src.cfg.id, url, len(recent), days, counts["known"], len(ask),
             counts["video"], counts["skip"], counts["cut"], found)

    # Facebook Events shared in the posts (another organiser's, at this venue): read like the event search's
    for eid in attached[:10]:
        seen_events.add(eid)
        data = src._details(eid)
        if not data or data.get("online") or data.get("cancelled"):
            continue
        if not _near(src, data):
            continue
        ev = src._event(eid, data)
        if ev:
            ev.title = unicodedata.normalize("NFKC", ev.title)
            yield ev


def _near(src, data: dict) -> bool:
    from ..geo import distance_from_tarnow
    if data.get("lat") is None or data.get("lon") is None:
        return False
    return distance_from_tarnow(float(data["lat"]), float(data["lon"])) <= src.settings.radius_km


def _picture(post: dict, item: dict | None = None) -> str | None:
    """The picture the AI named for this event (item "picture": its number among the pictures sent with the post: a
    week's page of a month's timetable, a class's own poster), else the post's first photo, else its link preview's
    picture. All of a timetable's events got its cover, or another week's page (17.12.2026)."""
    sent = post.get("sent") or []
    n = (item or {}).get("picture")
    if isinstance(n, int) and 1 <= n <= len(sent) and sent[n - 1]:
        return sent[n - 1]
    return post["photos"][0][0] if post.get("photos") else post.get("link_img")


PLAIN_PHOTO = "Może być zdjęciem"  # how Facebook's own description of a picture begins


def _no_text_on(caption: str | None) -> bool:
    """Facebook describes the picture and names no text on it: a photo, not a poster or a programme. False when unknown."""
    c = (caption or "").lower()
    return c.startswith("może być") and "tekst" not in c


# A post's own words that its photos show what already was, for photos with no description (an older post's, from the store).
_WAS = re.compile(r"\btak by[łl]o\b|fotorelacj|wi[ęe]cej zdj[ęe][ćc]", re.I)


def for_its_events(post: dict, items: list[dict]) -> dict:
    """The post with the pictures its events may take. One telling of events at several places, under photos of what
    already was, lends them none: carol singers' walk of the day before stood at Golec uOrkiestra's concert (29.12.2026).
    A picture with text on it (a poster, the week's programme) stays, as does one the AI named for one place's events
    alone, and all of a place's own post about its own events."""
    def place(item: dict) -> str:
        return (item.get("location_name") or "").strip().lower()

    if len({place(i) for i in items} - {""}) < 2 or not post.get("photos"):
        return post
    was = bool(_WAS.search(post.get("text") or ""))
    plain = {u.split("?")[0] for u, caption in post["photos"]
             if _no_text_on(caption) or was and (not caption or "Brak dostępnego opisu" in caption)}
    sent = [u if u.split("?")[0] not in plain or len({place(i) for i in items if i.get("picture") == n}) == 1 else None
            for n, u in enumerate(post.get("sent") or [], 1)]
    return {**post, "sent": sent, "photos": [ph for ph in post["photos"] if ph[0].split("?")[0] not in plain]}


def _more_photos(post: dict, items: list, main: str | None) -> list[str]:
    """The post's other photos, for an event that has the post to itself (a poster and its programme), or one of a
    timetable with more events than photos (a month's classes on five weekly pages: each class showed one page, the
    others went unseen, 21.12.2026). A post of several posters, as many as its events, gives each event its own only."""
    photos = [u for u, _ in post.get("photos") or [] if u and u != main]
    return photos if len(items) == 1 or len(items) > len(post.get("photos") or []) else []


POST_TEXT_MIN = 40  # shorter: "Zapraszamy! 🎄" says nothing the AI's summary does not


def post_texts(post: str | None, summary: str | None, sid: str, name: str) -> list[tuple[str, str, str]]:
    """What describe.py writes the event's description from: the post as the organiser wrote it (its voice, its
    story; the reading AI keeps only a few sentences, 17.12.2026), then that AI's summary of this one event (which of
    the post's events it is, and what its pictures say). Until the description comes, the page shows the post tidied
    when it is this event's alone (describe.summarised_post), else the summary."""
    post = (post or "").strip()
    if len(post) < POST_TEXT_MIN:
        return []  # the summary alone, as the event's own text (dedup.merge)
    out = [(sid, name, post[:MAX_TEXT])]
    if summary and summary.strip():
        out.append((sid, f"{name}{POST_SUMMARY}", summary.strip()))
    return out


def _images(post: dict) -> list[tuple[str, str, bytes]]:
    """(address, mime type, bytes) of the post's pictures that could be read."""
    out = []
    for uri, _ in post["photos"][:MAX_IMAGES]:
        try:
            r = http.client().get(uri, timeout=30)
        except Exception as e:
            log.info("facebook posts: picture not read: %s", e)
            continue
        mime = r.headers.get("content-type", "").split(";")[0].strip()
        if r.status_code == 200 and mime.startswith("image/") and len(r.content) <= MAX_IMAGE_BYTES:
            out.append((uri, mime, r.content))
        else:
            log.info("facebook posts: picture not read: HTTP %s, %s, %d B", r.status_code, mime, len(r.content))
    return out


class FacebookPostsSource(FacebookPagesSource):
    """Only the posts of the Page at `url` (one with no Facebook Events: it announces them in posts)."""

    type = "facebook_posts"

    def forget_ai(self) -> int:
        store, key = PostStore(self.settings.cache_dir), wall_key(wall_url(self.cfg.url))
        gone = [pid for pid, rec in store.data.items() if rec.get("page") == key]
        for pid in gone:
            del store.data[pid]
        store.save()
        return len(gone)

    def fetch(self):
        self._streak = 0
        self._page_of = {}
        yield from wall_events(self, wall_url(self.cfg.url), set())

