"""Public Facebook events, read one permalink at a time.

Port of MojBarman's FacebookEventPayloadParser. There is no API: the Graph API events edge is
partner-only. A single public event permalink, however, is server-rendered into
`<script type="application/json">` Relay payloads, which are decoded and walked here.

Event URLs come from:
  1. `events:` in this source's config (hand-curated),
  2. facebook.com/events/<id> links found in any other source's events (auto-discovered),
  3. links visitors send in through a Google Form, kept only when a whitelisted page hosts the
     event (see submissions.py).
"""

from __future__ import annotations

import html as htmllib
import json
import logging
import re
import time
import unicodedata
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .. import fbpages, http, mirror
from ..submissions import FILE as LEDGER_FILE
from ..submissions import Ledger, event_ids_in, host_match, read_csv, whitelist
from ..models import SourceRef
from .base import Source

log = logging.getLogger(__name__)

EVENT_ID_RE = re.compile(r"facebook\.com/events/(?:[^/\s\"']+/)*?(\d{6,})")
CANONICAL = "https://www.facebook.com/events/{}/"


def fb_label(place: str | None) -> str:
    """How a Facebook event names where it came from: "Facebook - Blue Velvet Club" (the Page holding it)."""
    place = " ".join(unicodedata.normalize("NFKC", place or "").split())
    return f"Facebook - {place}" if place else "Facebook"


def find_event_ids(text: str | None) -> set[str]:
    return set(EVENT_ID_RE.findall(text or ""))


def _walk(node: Any):
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            yield n
            stack.extend(n.values())
        elif isinstance(n, list):
            stack.extend(n)


def parse_event_page(html: str, event_id: str) -> dict | None:
    blocks = []
    for raw in re.findall(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html, re.S):
        try:
            blocks.append(json.loads(raw))
        except ValueError:
            continue
    # Match on the event id: the page also carries "suggested events" with identical shape.
    nodes = [n for b in blocks for n in _walk(b) if n.get("id") == event_id and len(n) > 1]
    if not nodes:
        return None
    nodes.sort(key=len, reverse=True)

    def first(key: str):
        for n in nodes:
            if n.get(key) is not None:
                return n[key]
        return None

    start = first("start_timestamp") or first("current_start_timestamp")
    if isinstance(start, str) and start.isdigit():
        start = int(start)
    end = None
    if isinstance(start, int):
        for b in blocks:
            for n in _walk(b):
                if n.get("start_timestamp") == start and isinstance(n.get("end_timestamp"), int) and n["end_timestamp"] > start:
                    end = n["end_timestamp"]
                    break
            if end:
                break

    place = None
    for n in nodes:
        p = n.get("event_place")
        if isinstance(p, dict):
            if p.get("location"):
                place = p
                break
            place = place or p
    place = place or {}
    loc = place.get("location") or {}

    desc = None
    for key in ("event_description", "description"):
        v = first(key)
        if isinstance(v, dict) and isinstance(v.get("text"), str):
            desc = v["text"]
            break
        if isinstance(v, str) and v.strip():
            desc = v
            break

    cover = None
    renderer = first("cover_media_renderer")
    if isinstance(renderer, dict):
        photo = (renderer.get("cover_photo") or {}).get("photo") or {}
        cover = (photo.get("full_image") or {}).get("uri")
        # An event with several cover pictures (EventMultiCoverMediaRenderer): the first photo of the list.
        for media in renderer.get("cover_media") or []:
            if cover:
                break
            if isinstance(media, dict) and media.get("__typename") == "Photo":
                cover = (media.get("full_image") or {}).get("uri")

    hosts: list[dict] = []
    for h in (first("event_hosts_that_can_view_guestlist") or []) + \
            ((first("event_accepted_cohosts") or {}).get("nodes") or []) + \
            [first("event_creator") or {}, first("page_as_owner") or {}]:
        if isinstance(h, dict) and h.get("id") and all(x["id"] != h["id"] for x in hosts):
            pic = (h.get("profile_picture") or {}).get("uri") if isinstance(h.get("profile_picture"), dict) else None
            hosts.append({"id": str(h["id"]), "name": h.get("name"), "url": h.get("url"), "pic": pic})

    return {
        "title": first("name"),
        "start": start,
        "end": end,
        "description": desc,
        "place": place.get("name") or place.get("contextual_name"),
        "address": (loc.get("reverse_geocode") or {}).get("street") if isinstance(loc.get("reverse_geocode"), dict) else None,
        "town": (loc.get("reverse_geocode") or {}).get("city") if isinstance(loc.get("reverse_geocode"), dict) else None,
        "lat": loc.get("latitude"),
        "lon": loc.get("longitude"),
        "image": cover,
        "online": bool(first("is_online")),
        "cancelled": bool(first("is_canceled")),
        "hosts": hosts,
        # Held by a Page (its id), not made by a person: only then is the host's picture shown (fbpages.py).
        "page_owned": bool((first("page_as_owner") or {}).get("id")),
        "tickets": _ticket_url(first("event_buy_ticket_url")),
        **host_card(html),
    }


# The page's "Poznaj organizatora" card, rendered (the proxy's copy): "Jan Kowalski · 400 minionych wydarzeń ·
# Profil · Twórca cyfrowy", "Alfa Club Tarnów · 1289 minionych wydarzeń · Strona · Klub taneczny i nocny". The page's
# data has neither the count nor the kind of the host: every host there is a "User".
_PAST = re.compile(r"(\d[\d\s\u00a0.,]*)\s*(?:minion\w*\s+wydarze\w*|past\s+events?)", re.I)
_KIND = re.compile(r"·\s*(Profil|Profile|Strona|Page)\s*·", re.I)


def host_card(html: str) -> dict:
    """{"host_past": the host's past events, "host_kind": "profile" (a person) or "page"} from the rendered card;
    nothing when the page shows no card (a direct read)."""
    m = _PAST.search(html)
    if not m:
        return {}
    after = htmllib.unescape(re.sub(r"<[^>]+>", " ", html[m.end():m.end() + 4000]))
    kind = _KIND.search(" ".join(after.split())[:200])
    past = int(re.sub(r"\D", "", m.group(1)) or 0)
    return {"host_past": past, "host_kind": ("profile" if kind[1].lower().startswith("prof") else "page") if kind else None}


SPAM_PAST = 100  # a person's profile with this many past events and none at a real place: a list of copied events
SPAM_TEXT = 80   # characters of description beyond the title: less is no description of its own


def event_spam(data: dict) -> bool:
    """An event made by a person's profile that churns out events (hundreds of past ones), placed at a town, not at a
    place: "Jesy Nelson – Święta W Nas" in "Tarnów", by a "Twórca cyfrowy" profile with 400 past events (21.12.2026).
    Without the rendered card (a direct read gives no count nor kind) the same is told from the event itself: not held
    by a Page, placed at a town alone, and no description of its own beyond its title."""
    from ..geo import KNOWN_TOWNS, norm_town

    place = (data.get("place") or "").strip()
    vague = not data.get("address") and (not place or norm_town(place) in KNOWN_TOWNS
                                         or norm_town(place) == norm_town(data.get("town")))
    if not vague:
        return False
    if data.get("host_kind"):
        return data["host_kind"] == "profile" and (data.get("host_past") or 0) >= SPAM_PAST
    text = (data.get("description") or "").replace(data.get("title") or "", "").strip()
    return not data.get("page_owned") and len(text) < SPAM_TEXT


def _ticket_url(url: Any) -> str | None:
    """The event's "Buy tickets" link, unwrapped from Facebook's l.facebook.com redirect."""
    if not isinstance(url, str) or not url.startswith("http"):
        return None
    parts = urlsplit(url)
    if parts.hostname in ("l.facebook.com", "lm.facebook.com"):
        url = (parse_qs(parts.query).get("u") or [""])[0]
    return url if url.startswith("http") else None


class FacebookSource(Source):
    type = "facebook"

    def __init__(self, cfg, settings):
        super().__init__(cfg, settings)
        self.discovered: set[str] = set()

    def fetch(self):
        files = (self.settings.out_dir / LEDGER_FILE, self.settings.cache_dir / LEDGER_FILE)
        ledger = Ledger.load(*files)
        ledger.forget_data_before(int(time.time()) - self.settings.days_back * 86400)
        self._streak = 0
        handled: set[str] = set()
        allowed = self._whitelist() if self.cfg.options.get("submissions_csv") else {}
        for event_id in ledger.recheck(allowed):
            log.info("facebook submission %s accepted: its host is on the whitelist now", event_id)
        try:
            # Accepted submissions: from the ledger, never fetched again.
            for event_id, rec in ledger.accepted().items():
                handled.add(event_id)
                ev = self._event(event_id, rec["data"])
                if ev:
                    yield ev
            if self.cfg.options.get("submissions_csv"):
                yield from self._submissions(ledger, handled, allowed)
            ids: set[str] = set(self.discovered)
            for url in self.cfg.options.get("events", []) or []:
                ids |= find_event_ids(url)
            for event_id in sorted(ids - handled):
                data = self._read(event_id)
                if data is False:
                    return
                if data:
                    ev = self._event(event_id, data)
                    if ev:
                        yield ev
        finally:
            ledger.save(*files)

    def _submissions(self, ledger: Ledger, handled: set[str], allowed: dict[str, str]):
        try:
            text = http.get(self.cfg.options["submissions_csv"], bare=True).text
        except Exception as e:  # the form's Sheet being down must not cost the other Facebook events
            log.warning("facebook submissions: sheet unreadable: %s", e)
            return
        new: list[str] = []
        for row in read_csv(text):
            for event_id in sorted(event_ids_in(row, self._resolve)):
                if event_id not in handled and not ledger.done(event_id) and event_id not in new:
                    new.append(event_id)
        limit = int(self.cfg.options.get("submissions_per_build", 20))
        if len(new) > limit:
            log.info("facebook submissions: %d new, reading %d this build", len(new), limit)
        accepted = 0
        for event_id in new[:limit]:
            handled.add(event_id)
            data = self._read(event_id)
            if data is False:
                return
            if data is None:
                ledger.retry(event_id)
                continue
            host = host_match(data["hosts"], allowed)
            if not host:
                names = ", ".join(h["name"] or h["id"] for h in data["hosts"]) or "?"
                log.info("facebook submission %s rejected: host %s not on the whitelist", event_id, names)
                ledger.reject(event_id, "organizator spoza listy stron", names, data)
                continue
            ledger.accept(event_id, data, host)
            accepted += 1
            ev = self._event(event_id, data)
            if ev:
                yield ev
        log.info("facebook submissions: %d new, %d accepted", min(len(new), limit), accepted)

    def _whitelist(self) -> dict[str, str]:
        try:
            catalogue = json.loads((self.settings.root / "docs" / "sources-catalogue.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            catalogue = []
        allowed = whitelist(catalogue, self.cfg.options.get("allowed_pages"))
        if not allowed:
            log.warning("facebook submissions: empty whitelist, every submission will be rejected")
        return allowed

    def _resolve(self, url: str) -> str | None:
        try:
            return str(http.get(url, retries=0).url)
        except Exception:
            return None

    def _read(self, event_id: str) -> dict | None | bool:
        """The event's data; None when unreadable; False after 5 unreadable in a row (stop for today)."""
        if self._streak >= 5:
            return False
        try:
            html = http.get(CANONICAL.format(event_id), headers={"Sec-Fetch-Site": "same-origin"}).text
        except Exception as e:
            log.info("facebook %s fetch failed: %s", event_id, e)
            return None
        finally:
            time.sleep(float(self.cfg.options.get("delay", 2)))
        data = parse_event_page(html, event_id)
        if data is None:
            self._streak += 1
            if self._streak >= 5:
                log.error("facebook: 5 unreadable events in a row - payload shape changed or pages not served; stopping")
                return False
            return None
        self._streak = 0
        return data

    def _event(self, event_id: str, data: dict):
        if data["online"]:
            return None
        ev = self.make_event(
            title=data["title"],
            start=data["start"],
            end=data["end"],
            url=CANONICAL.format(event_id),
            description=data["description"],
            location_name=data["place"],
            address=data["address"],
            town=data["town"],
            lat=data["lat"],
            lon=data["lon"],
            image=data["image"],
            cancelled=data["cancelled"],
        )
        if ev:
            ev.tickets = data.get("tickets")  # absent from submissions accepted before it was read
            hosts = data.get("hosts") or []
            ev.source = SourceRef(self.cfg.id, fb_label(hosts[0].get("name") if hosts else None), ev.source.url,
                                  page=host_page(data))
        return ev


# ── A page's list of upcoming events ──────────────────────────────────────────────────────────
# A Page's "upcoming events" list shows only part of it (the first few events, which for a venue is
# the next weeks). The pages come from the proxy (`proxy: render`); each card is in the page as JSON:
# {"__typename":"Event","id":…,"name":…,"is_canceled":…,"event_place":{…},"day_time_sentence":
# "Pt, 11 gru o 19:30 CET","url":…} followed by its "image". The sentence gives the date and hour;
# one that says "Jutro"/"Dzisiaj" or no date (the copy may be days old) is read from the event's
# own page instead, as the `facebook` source does.

_NO_CODE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.S | re.I)
EVENT_NODE_RE = re.compile(r'\{"__typename":"Event","id":"(\d{6,})"')
MONTHS_PL = {"sty": 1, "lut": 2, "mar": 3, "kwi": 4, "maj": 5, "cze": 6, "lip": 7, "sie": 8, "wrz": 9,
             "paź": 10, "paz": 10, "lis": 11, "gru": 12}
SENTENCE_DATE_RE = re.compile(
    r"(\d{1,2})\s+(sty|lut|mar|kwi|maj|cze|lip|sie|wrz|pa[źz]|lis|gru)\w*\.?(?:\s+(\d{4}))?(?:\s+o\s+(\d{1,2}):(\d{2}))?",
    re.I)


_LINK = re.compile(r'<a\b[^>]*href="(?:https://(?:www\.)?facebook\.com)?/events/(\d{6,})[^"]*"[^>]*>(.*?)</a>', re.S)
_CARD_IMAGE = re.compile(r'<img\b[^>]*\bsrc="(https://[^"]*fbcdn\.net/[^"]+)"')


def _text(markup: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def _last_line(markup: str) -> str:
    """The text just before a place in the page (markup cut anywhere)."""
    lines = [" ".join(ln.split()) for ln in htmllib.unescape(re.sub(r"<[^>]*>", "\n", markup)).split("\n")]
    return next((ln for ln in reversed(lines) if ln), "")


def _shown_cards(html: str) -> list[dict]:
    """The event cards as the page shows them: the page's data holds only the first eight (28.12.2026: a club with 40
    events showed 8 of them here). A card is its picture, the date's sentence, the title linking to the event, the place
    ("Wałowa 29, 33-100 Tarnów, Poland · Tarnów") and "Wydarzenie <the Page holding it>"."""
    s = _NO_CODE.sub("", html)
    links = [m for m in _LINK.finditer(s) if _text(m[2])]
    out: dict[str, dict] = {}
    for i, m in enumerate(links):
        before = s[max(0, m.start() - 6000, links[i - 1].end() if i else 0):m.start()]
        sentence = _last_line(before)
        if m[1] in out or not (SENTENCE_DATE_RE.search(sentence) or RELATIVE_RE.match(sentence)) or len(sentence) > 80:
            continue  # a link that is no card: the reading account's notices name events too
        after = s[m.end():min(m.end() + 6000, links[i + 1].start() if i + 1 < len(links) else len(s))]
        place, held, rest = after.partition("Wydarzenie <a")
        host = _text(rest[rest.find(">") + 1:rest.find("</a>")]) if held else None
        parts = [p.strip() for p in _text(place if held else "").split(" · ") if p.strip()]
        images = _CARD_IMAGE.findall(before)
        out[m[1]] = {
            "id": m[1], "title": _text(m[2]), "sentence": sentence, "host": host or None, "cancelled": False,
            "place": parts[0] if parts else None, "town": parts[-1] if len(parts) > 1 else None,
            "image": htmllib.unescape(images[-1]) if images else None,
        }
    return list(out.values())


def parse_page_listing(html: str) -> list[dict]:
    """The event cards in a Page's events list, each once: those in the page's data, then those it only shows."""
    decoder = json.JSONDecoder()
    out: dict[str, dict] = {}
    for m in EVENT_NODE_RE.finditer(html):
        try:
            node, end = decoder.raw_decode(html, m.start())
        except ValueError:
            continue
        if not isinstance(node, dict) or not node.get("name") or not node.get("day_time_sentence"):
            continue
        place = node.get("event_place") or {}
        city = ((place.get("location") or {}).get("reverse_geocode") or {}).get("city") if isinstance(place, dict) else None
        image = None
        im = re.match(r'\s*,\s*"image"\s*:\s*\{\s*"uri"\s*:\s*"((?:[^"\\]|\\.)*)"', html[end:end + 2000])
        if im:
            image = json.loads(f'"{im.group(1)}"')
        prev = out.get(m.group(1))
        if prev and (prev.get("image") or not image):
            continue
        creator = node.get("event_creator") or {}
        out[m.group(1)] = {
            "id": m.group(1), "title": node["name"], "sentence": node["day_time_sentence"],
            "host": creator.get("name") if isinstance(creator, dict) else None,
            "cancelled": bool(node.get("is_canceled")),
            "place": (place.get("contextual_name") or place.get("name")) if isinstance(place, dict) else None,
            "town": city, "image": image,
        }
    for card in _shown_cards(html):
        out.setdefault(card["id"], card)
    return list(out.values())


WEEKDAYS_PL = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")
RELATIVE_RE = re.compile(r"(?i)^\s*(dzisiaj|dziś|jutro|poniedziałek|wtorek|środa|czwartek|piątek|sobota|niedziela)"
                         r"(\s+w\s+(tym|przyszłym)\s+tygodniu)?(?:\s+o\s+(\d{1,2}):(\d{2}))?")


def sentence_dates(sentence: str, today) -> tuple | None:
    """(start, end) from "Pt, 11 gru o 19:30 CET" / "Sob, 2 sty 2027 o 19:30 CET" / "11 gru – 13 gru", and,
    as some copies give the near ones, "piątek w tym tygodniu o 21:00" / "jutro o 19:00" counted from
    `today`, which must be the day the page was fetched. None for anything else."""
    from datetime import datetime, timedelta

    from ..models import TZ

    rel = RELATIVE_RE.match(sentence)
    if rel and not SENTENCE_DATE_RE.search(sentence):
        word, _, which, hh, mm = rel.groups()
        word = word.lower()
        if word in ("dzisiaj", "dziś", "jutro"):
            day = today + timedelta(days=1 if word == "jutro" else 0)
        else:
            monday = today - timedelta(days=today.weekday())
            day = monday + timedelta(days=WEEKDAYS_PL.index(word) + (7 if (which or "").lower() == "przyszłym" else 0))
            if day < today:  # "piątek" alone: the next one
                day += timedelta(days=7)
        if hh is None:
            return day, None
        return datetime(day.year, day.month, day.day, int(hh), int(mm), tzinfo=TZ), None

    found = []
    for m in SENTENCE_DATE_RE.finditer(sentence):
        day, mon, year, hh, mm = m.groups()
        month = MONTHS_PL[mon.lower()]
        try:
            # Facebook writes the year only when it is not this one; a date long past is next year's
            # (a list read in late December, shown in January).
            dt = datetime(int(year or today.year), month, int(day), int(hh or 0), int(mm or 0), tzinfo=TZ)
            if not year and (today - dt.date()).days > 60:
                dt = dt.replace(year=dt.year + 1)
        except ValueError:
            return None
        found.append((dt, hh is not None))
    if not found:
        return None
    start, timed = found[0]
    end = found[1][0] if len(found) > 1 else None
    return (start if timed else start.date()), end


def _no_country(place: str | None) -> str:
    return re.sub(r"^(Poland|Polska),\s*|,\s*(Poland|Polska)$", "", place or "").strip()


def _is_address(place: str) -> bool:
    """Facebook's place is often just an address ("Krakowska 5, 33-100 Tarnów"): then the venue is the Page
    that holds the event (its list and its own page alike)."""
    return bool(re.search(r"\d{2}-\d{3}|^(ul\.|al\.|os\.)|^\D+ \d+[a-z]?,", place, re.I))


def host_page(data: dict) -> str | None:
    """The Page holding an event (its key, see page_key), offered with its picture to fbpages; None for an event
    a person made (no `page_as_owner`) or one read before 12.12.2026 (re-read within a week)."""
    hosts = data.get("hosts") or []
    if not data.get("page_owned") or not hosts or not hosts[0].get("url"):
        return None
    key = page_key(hosts[0]["url"])
    fbpages.offer(key, hosts[0].get("pic"))
    return key or None


def page_key(url: str) -> str:
    """A Page's name in its address ("goldangelsnightclub") or its number (profile.php?id=…, people/<name>/<id>),
    lowercased."""
    parts = urlsplit(url)
    if parts.path.rstrip("/").endswith("profile.php"):
        return (parse_qs(parts.query).get("id") or [""])[0]
    path = parts.path.strip("/").split("/")
    if path[0] == "people" and len(path) >= 3:  # a Page with no address name: /people/Piek%C5%82oniebo/61566244504738/
        return path[2]
    return path[0].lower()


def _page_name(html: str) -> str | None:
    """The Page's name in its events list ("Gold Angels | Tarnów" → "Gold Angels")."""
    m = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    return htmllib.unescape(m.group(1)).split(" | ")[0].strip() if m else None


def _same_name(a: str | None, b: str | None) -> bool:
    def norm(s):
        return " ".join(re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", s or "").lower()).split())
    return bool(a and b) and norm(a) == norm(b)


_ASKED = object()


class FacebookPagesSource(FacebookSource):
    """Upcoming events of the Facebook Pages in `url` + `pages` (each a …/upcoming_hosted_events).

    Options: `venue`: the kind of place the Page is, its events' category when neither the title nor the text names
    one (a club's band line-up, "ECON | BLINDFOLDED | SIDRIS"). `club: true`: every event there is a club night
    ("imprezy", first), whatever the title ("WINTER GLOW", "Koncert X")."""

    type = "facebook_pages"
    DETAILS_DAYS = 7      # an event's own page is read once a week at most…
    MISS_DAYS = 2         # …one that could not be read, again after two days
    DETAILS_PER_BUILD = 30  # across all the Pages' sources of one build
    # A copy read before 12.12.2026 does not say whether a Page holds the event (`page_owned`), so its Page's picture
    # is not shown: read again at the next build (user, 13.12.2026). Only the search: the Pages' events name their
    # Page from its list anyway, and their 30 reads are kept for new events.
    REREAD_WITHOUT_PAGE = False
    _reads_total = 0

    def _details(self, event_id: str) -> dict | None:
        """The event's own page (public permalink, read directly like the `facebook` source, not through the
        proxy), kept in cache/facebook_pages.json.

        Pages with `proxy_login`: their events' pages are not public, so the proxy fetches each one (the full
        page) at its next round. Read once and kept for good (as few requests as possible); until then the
        list's 173 px thumbnail stays."""
        path = self.settings.cache_dir / "facebook_pages.json"
        if not hasattr(self, "_store"):
            try:
                self._store = json.loads(path.read_text())
            except (OSError, ValueError):
                self._store = {}
        now = time.time()
        rec = self._store.get(event_id)
        # From the proxy only for the Pages with `proxy_login`; the event search's events are read directly.
        # `public_events`: only the Page's list needs the proxy's login (without it the list shows a few events), its
        # events' own pages are public: read directly.
        via_proxy = bool(self.cfg.options.get("proxy_login")) and not self.cfg.options.get("public_events") \
            and self.type == FacebookPagesSource.type
        # A proxy copy that gave nothing is asked for again at the next build, not in two days (the event may be
        # over by then): the proxy fetches a page at most about once a day anyway.
        miss_days = 0 if via_proxy else self.MISS_DAYS
        # Read without a picture (before a parser fix, or the poster added later): again after 6 hours, not a week.
        data_ok = bool(rec and rec["data"])
        # From the proxy, a copy without a picture is read again at every build: it is the proxy's copy, no request. The
        # list's crop in the poster's place (_living_picture) is no poster yet: it would have stayed for good.
        cropped = data_ok and mirror.cut_out(rec["data"].get("image"))
        poster = data_ok and bool(rec["data"].get("image")) and not cropped
        keep = (self.DETAILS_DAYS if poster else 0 if via_proxy else 0.25) if data_ok else miss_days
        stale = rec["data"] if data_ok and not via_proxy and self.REREAD_WITHOUT_PAGE \
            and "page_owned" not in rec["data"] else None
        if rec and not stale and (via_proxy and poster or now - rec["t"] < 86400 * keep):
            return rec["data"]
        # The search counts its own reads: it must not use up the Pages' budget, nor they its. A proxy page is
        # the proxy's copy (it limits itself), not a direct read: no cap, so those Pages do not wait behind the
        # others' reads.
        if not via_proxy and (self._reads_count() >= self.DETAILS_PER_BUILD or self._streak >= 5):
            return rec["data"] if rec else None
        if not via_proxy:
            self._count_read()
        if via_proxy:
            data = self._read_from_proxy(event_id)
            if data is _ASKED:  # on the proxy's next list; nothing to remember yet
                log.info("%s: event %s: asked the proxy for its page", self.cfg.id, event_id)
                return rec["data"] if rec else None
            log.info("%s: event %s from the proxy's copy: %s", self.cfg.id, event_id,
                     "no event data" if not data else "poster" if data.get("image") else "no poster")
        else:
            data = self._read(event_id) or None
        if stale:
            if not data:  # unreadable now: the old copy stays and is tried again at the next build
                return stale
            if stale.get("image") and not data.get("image"):
                # The poster the proxy's copy gave: kept, not asked for again
                data["image"] = stale["image"]
        if cropped and (not data or not data.get("image") or mirror.expired(data["image"])):
            data = rec["data"]  # nothing better came: the crop stays, and is tried again
        self._store[event_id] = {"t": now, "data": data}
        self._save_store()
        return data

    def _save_store(self) -> None:
        path = self.settings.cache_dir / "facebook_pages.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self._store, ensure_ascii=False))
        except OSError as e:
            log.warning("%s: cannot store %s: %s", self.cfg.id, path, e)

    def _living_picture(self, details: dict, card: dict) -> dict:
        """An event's data is kept long after its picture's address expires (a few days). Expired before we copied the
        picture, it never showed: a New Year's party had none for ten days while each day's list gave the
        same photo at a fresh address (24.12.2026). The list's then takes its place and is kept, so it is copied once."""
        old, new = details.get("image"), card.get("image")
        if not mirror.expired(old) or not new or mirror.expired(new):
            return details
        if not hasattr(self, "_copied"):
            self._copied = {crops: mirror.copied_photos(self.settings.cache_dir, crops) for crops in (False, True)}
        # Of a whole poster a copy of its crop is not enough: the list's crop then marks it as still to be read.
        if mirror.fb_photo(old) in self._copied[mirror.cut_out(old)]:
            return details
        log.info("%s: event %s: its picture's address expired before it was copied: the list's", self.cfg.id, card["id"])
        details["image"] = new
        self._save_store()
        return details

    def _reads_count(self) -> int:
        return FacebookPagesSource._reads_total

    def _count_read(self) -> None:
        FacebookPagesSource._reads_total += 1

    def _read_from_proxy(self, event_id: str):
        """The event's full page from the proxy's copy; _ASKED when it has none yet."""
        url = CANONICAL.format(event_id)
        http.route_via_proxy(url, render=True, host=False, login=True)
        try:
            html = http.get(url, retries=0).text
        except http.ProxyLimitReached:
            return _ASKED
        except Exception as e:
            log.info("%s: event %s not read: %s", self.cfg.id, event_id, e)
            return None
        data = parse_event_page(html, event_id)
        if data is None:
            log.info("%s: the proxy's copy of event %s has no event data", self.cfg.id, event_id)
        return data

    def fetch(self):
        from datetime import date

        self._streak = 0
        self._page_of: dict[str, str] = {}
        seen: set[str] = set()
        for page in [self.cfg.url, *(self.cfg.options.get("pages") or [])]:
            try:
                html = http.get(page)
            except Exception as e:  # one page not fetched yet must not cost the others
                log.info("%s: %s not read: %s", self.cfg.id, page, e)
                continue
            cards = parse_page_listing(html.text)
            # The Page's own picture (720 px): shown next to its events instead of Facebook's logo.
            if pic := fbpages.page_picture(html.text):
                fbpages.offer(page_key(page), *pic)
            own_name = _page_name(html.text)
            # Near dates are relative ("piątek w tym tygodniu"): to the day the proxy fetched the page.
            try:
                fetched = date.fromisoformat(html.headers.get("X-Proxy-Day", ""))
            except ValueError:
                fetched = date.today()
            if not cards and "Zaloguj" in html.text and "Wydarzenia" not in html.text:
                log.info("%s: %s shows a wall instead of the events list", self.cfg.id, page)
            for card in cards:
                if card["id"] in seen or card["cancelled"]:
                    continue
                seen.add(card["id"])
                if re.search(r"i jeszcze \d+", card["sentence"]):
                    # A series ("Śr, 9 gru o 10:00 i jeszcze 27": an exhibition's open days): the sentence names
                    # only the next day; as a one-day event it would be wrong. The organiser's site has it.
                    log.info("%s: %s is a series (%s), left out", self.cfg.id, card["title"], card["sentence"])
                    continue
                when = sentence_dates(card["sentence"], fetched)
                details = self._details(card["id"])
                if details:  # the event's own page: exact time, description, the poster in full size
                    ev = self._event(card["id"], self._living_picture(details, card))
                    if ev:
                        ev.title = unicodedata.normalize("NFKC", ev.title)
                        ev.image = ev.image or card["image"]
                        place = _no_country(ev.location_name)
                        if card["host"] and _is_address(place):  # "ul. Krakowska 11a, 33-100 Tarnów, Poland"
                            ev.location_name, ev.address = card["host"], place
                elif when is None:  # relative or unknown, and no event page: left out
                    log.info("%s: %s: date %r not understood", self.cfg.id, card["title"], card["sentence"])
                    ev = None
                else:
                    place = _no_country(card["place"])
                    is_address = _is_address(place)
                    # "𝟮𝟱𝗞 𝗣𝗔𝗥𝗧𝗬" (styled letters some clubs use) → "25K PARTY": searchable, sortable
                    ev = self.make_event(title=unicodedata.normalize("NFKC", card["title"]), start=when[0], end=when[1],
                                         url=CANONICAL.format(card["id"]),
                                         location_name=card["host"] if is_address else place,
                                         address=place if is_address else None,
                                         town=card["town"], image=card["image"])  # a 173 px thumbnail
                if ev:
                    # Credited to the venue's Page ("Facebook – Blue Velvet Club"), not to this source's name. Its
                    # picture: the host's from the event's page, else this list's Page when it made the event.
                    key = ev.source.page or (page_key(page) if not own_name or _same_name(own_name, card["host"]) else None)
                    ev.source = SourceRef(self.cfg.id, fb_label(card["host"]), ev.source.url, page=key)
                    self._page_of[ev.source.url] = page_key(page)
                    yield ev

    def venue_kind(self, ev):
        if ev.source.url not in getattr(self, "_page_of", {}):
            return None, False, False  # not one of this Page's listed events
        opts = self.cfg.options
        return opts.get("venue"), bool(opts.get("club")), bool(opts.get("kids"))


# ── Facebook's event search ("Tarnów") ────────────────────────────────────────────────────────
# The search page comes from the proxy, once a day, scrolled (proxy_scroll) so a few hundred cards load.
# The page it saves is the rendered list, no JSON: each card is a role="article" element with the event's
# link and its text (date, title, place). Only the event id is taken from it; the event itself (date, place
# and its map point) comes from the event's public page, read directly like the Pages' events. Kept only when that point lies
# within the radius: the search also lists Kraków, Rzeszów, trips and online talks.

SEARCH_CARD_RE = re.compile(r'role="article"')


def parse_search_cards(html: str) -> list[dict]:
    """The event cards of a rendered search page, in page order, each once: id and the card's text lines."""
    out: dict[str, dict] = {}
    for chunk in SEARCH_CARD_RE.split(html)[1:]:
        m = re.search(r"facebook\.com/events/(\d{8,})|href=\"/events/(\d{8,})", chunk)
        if not m:
            continue
        eid = m.group(1) or m.group(2)
        if eid in out:
            continue
        # The card's markup only: the last card runs on into the page's scripts, whose data once read as "online event"
        # and dropped a concert (25.12.2026). Whole script/style blocks out, then anything from one left open.
        body = _NO_CODE.sub("", chunk[chunk.find(">") + 1:])[:60000]
        body = re.split(r"(?i)<(?:script|style)\b", body)[0]
        body = re.sub(r"<[^>]*$", "", body)  # the next card's tag, cut in half
        text = htmllib.unescape(re.sub(r"<[^>]+>", "\n", body))
        lines = [ln.strip() for ln in text.split("\n") if len(ln.strip()) > 1][:6]
        out[eid] = {"id": eid, "lines": lines}
    return list(out.values())


ONLINE_RE = re.compile(r"(?i)\b(online event|wydarzenie online)\b")


class FacebookSearchSource(FacebookPagesSource):
    """Events found by Facebook's event search (`url`), kept when their own page places them within the radius.

    Options: `skip_hosts`: organisers whose events are left out (trainings for therapists…); `skip_titles`: a
    regular expression for titles left out ("szkolenie", "kurs …")."""

    type = "facebook_search"
    # Every listed event is read (user, 9.12.2026): a few hundred once, then each page is kept 7 days, so a build
    # reads only the new ones. Five unreadable in a row still stop it (Facebook not serving the pages).
    DETAILS_PER_BUILD = 1000
    REREAD_WITHOUT_PAGE = True
    _search_reads = 0

    def _reads_count(self) -> int:
        return FacebookSearchSource._search_reads

    def _count_read(self) -> None:
        FacebookSearchSource._search_reads += 1

    def fetch(self):
        self._streak = 0
        self._page_of = {}
        try:
            html = http.get(self.cfg.url).text
        except Exception as e:
            log.info("%s: the search page not read: %s", self.cfg.id, e)
            return
        cards = parse_search_cards(html)
        if not cards:
            log.info("%s: no event cards in the search page (an empty copy, or the page changed)", self.cfg.id)
        kept = 0
        self._far = 0
        for card in cards:
            if ONLINE_RE.search(" / ".join(card["lines"])):
                continue
            if ev := self._shown(card["id"], self._details(card["id"])):
                kept += 1
                yield ev
        log.info("%s: %d cards, %d events kept, %d outside the radius or without a place",
                 self.cfg.id, len(cards), kept, self._far)

    def _shown(self, event_id: str, data: dict | None):
        """The event of these data when it is one for the calendar."""
        from ..geo import distance_from_tarnow

        if not data or data.get("online") or data.get("cancelled"):
            return None
        if data.get("lat") is None or data.get("lon") is None \
                or distance_from_tarnow(float(data["lat"]), float(data["lon"])) > self.settings.radius_km:
            self._far += 1  # no map point, or beyond the radius: not shown (the place cannot be checked)
            return None
        hosts = {(h.get("name") or "").lower() for h in data.get("hosts") or []}
        skip_titles = self.cfg.options.get("skip_titles")
        if hosts & {h.lower() for h in self.cfg.options.get("skip_hosts") or []} \
                or (skip_titles and re.search(skip_titles, data.get("title") or "", re.I)):
            return None
        if event_spam(data):
            log.info("%s: event %s (%s) by a profile, at a town alone: left out as a copied event", self.cfg.id,
                     event_id, data.get("title"))
            self.left_out(data.get("title"), f"https://www.facebook.com/events/{event_id}/", "copied_event")
            return None
        if not data.get("image"):
            data = self._poster_from_proxy(event_id, data)
        ev = self._event(event_id, data)
        if ev:
            ev.title = unicodedata.normalize("NFKC", ev.title)
        return ev

    def look_up(self, url: str):
        """An event the search did not show this time (offlist.py; it shows other ones each day, 29.12.2026), from its own
        page: None when it is not for the calendar. LookupError when the page cannot be read."""
        event_id = next(iter(find_event_ids(url)), None)
        data = self._details(event_id) if event_id else None
        if not data:
            raise LookupError(url)
        return self._shown(event_id, data)

    def _poster_from_proxy(self, event_id: str, data: dict) -> dict:
        """Read directly, some events' pages come without their poster: those few are asked of the proxy (the
        full page), the event's own data kept until its copy comes. A copy with the poster is kept for good
        (DETAILS_DAYS), so the page leaves the proxy's list."""
        got = self._read_from_proxy(event_id)
        if got is _ASKED:
            log.info("%s: event %s has no poster: asked the proxy for its page", self.cfg.id, event_id)
            return data
        if not got or not got.get("image"):
            log.info("%s: event %s: the proxy's copy has no poster either", self.cfg.id, event_id)
            return data
        log.info("%s: event %s: poster from the proxy's copy", self.cfg.id, event_id)
        self._store[event_id] = {"t": time.time(), "data": got}
        try:
            path = self.settings.cache_dir / "facebook_pages.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self._store, ensure_ascii=False))
        except OSError as e:
            log.warning("%s: cannot store event %s: %s", self.cfg.id, event_id, e)
        return got

    def venue_kind(self, ev):
        return None, False, False
