from __future__ import annotations

import html
import logging
import re
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

from dateutil import parser as dtparser
from unidecode import unidecode

from .. import documents
from ..config import Settings, SourceConfig
from ..pictures import content_images
from ..models import TZ, Event, SourceRef

AI_READ = {"html_ai", "rss", "pdf_ai", "facebook_posts"}  # sources whose events the AI read from a text

log = logging.getLogger(__name__)


class Source:
    """One configured source. Subclasses implement fetch() and yield Events."""

    type: str = ""

    def __init__(self, cfg: SourceConfig, settings: Settings):
        self.cfg = cfg
        self.settings = settings
        # Items the source left out before reading them ({title, url, reason}), for the owner's quality report.
        self.skipped: list[dict] = []
        # A listing's address as configured, by its address today: one with a date in it ("?start={today}")
        # is another address every day, and what is stored for it goes by the configured one.
        self.url_templates: dict[str, str] = {}
        cfg.url = self._expand(cfg.url)
        if cfg.options.get("pages"):
            cfg.options["pages"] = [self._expand(u) for u in cfg.options["pages"]]

    def _expand(self, url: str) -> str:
        today = expand_url(url)
        self.url_templates.setdefault(today, url)
        return today

    def fetch(self) -> Iterable[Event]:  # pragma: no cover - interface
        raise NotImplementedError

    def forget_ai(self) -> int:
        """Drop the AI's stored answers for this source, so its next fetch asks again (run --forget ai). Returns
        how many were dropped; sources without the AI have none."""
        return 0

    def venue_kind(self, ev: Event) -> tuple[str | None, bool, bool]:
        """(the category of the place this event was listed by, whether every event there is a club night, whether
        every event there is for children too) – see categorize(): Facebook Pages of clubs and venues."""
        return None, False, False

    # --- helpers shared by all adapters -------------------------------------------------

    def ref(self, url: str | None, description: str | None = None) -> SourceRef:
        return SourceRef(self.cfg.id, self.cfg.name, self.readable_url(url, description))

    def readable_url(self, url: str | None, description: str | None = None) -> str:
        """The link people click must open a page they can read, never the feed/API we scraped.
        Order: the event's own link, a link from its description, the configured homepage,
        the source page itself, the site's front page."""
        url = untrack(absolutize(url, self.cfg.url))
        # link_rewrite: [[pattern, replacement], …], a site's link to an item of a list it fills by script made the
        # item's own page ("…/news#119860" → "…/news/119860": the full text and the pictures, 21.12.2026)
        for pattern, replacement in self.cfg.options.get("link_rewrite") or []:
            url = re.sub(pattern, replacement, url) if url else url
        if url and not is_machine_url(url):
            return url
        for found in URL_RE.findall(description or ""):
            found = found.rstrip(".,;:!?)»”'\"")
            if not is_machine_url(found):
                return found
        home = self.cfg.options.get("homepage")
        if home:
            return home
        if not is_machine_url(self.cfg.url):
            return self.cfg.url
        parts = urlsplit(self.cfg.url)
        host = parts.netloc.removeprefix("api.")
        return f"{parts.scheme}://{host}/"

    def make_event(
        self,
        *,
        title: str | None,
        start: Any,
        url: str | None = None,
        end: Any = None,
        all_day: bool | None = None,
        description: str | None = None,
        location_name: str | None = None,
        address: str | None = None,
        town: str | None = None,
        lat: Any = None,
        lon: Any = None,
        image: str | None = None,
        images: list[str] | None = None,
        price: str | None = None,
        categories: list[str] | None = None,
        cancelled: bool = False,
    ) -> Event | None:
        """images: extra pictures; by default the ones inside an HTML description."""
        title = clean_text(title)
        start_dt, start_all_day = to_datetime(start)
        if not title or start_dt is None:
            return None
        end_dt, end_day = to_datetime(end) if end else (None, False)
        if end_dt is not None and end_day and not start_all_day:
            # A timed start and a last day without its hour ("2026-12-20"): the event runs through that day, to the
            # midnight after it, as the calendar reads a midnight end. Read as its first minute, the last day was lost
            # (a carousel to 20 December shown "do niedzieli, 00:00", 18.12.2026). Its first day only: no end.
            end_dt = end_dt + timedelta(days=1) if end_dt.date() > start_dt.date() else None
        if end_dt is not None and not end_day and not start_all_day and self.cfg.type in AI_READ \
                and end_dt.date() > start_dt.date() and end_dt.time() == start_dt.time():
            # The AI gave the last day the first day's hour: "19–20 grudnia, Start: godz. 14:00" came back as ending
            # on the 20th at 14:00, the hour the programme began (20.12.2026). The text names no end: the whole day.
            end_dt = datetime.combine(end_dt.date() + timedelta(days=1), time(), tzinfo=end_dt.tzinfo)
        if end_dt is not None and (end_dt < start_dt or end_dt == start_dt and not (start_all_day if all_day is None else all_day)):
            end_dt = None  # a timed end equal to the start is a form's default: the event was over as it began (2.01.2027)
        loc = self.cfg.location or {}
        # The source's default address belongs to its default place: an event elsewhere (a branch at another
        # building) keeps no address rather than the default one, and is geocoded by its own name.
        own_place = clean_text(location_name)
        elsewhere = bool(own_place and loc.get("name")) and not (_place_words(own_place) & _place_words(loc["name"]))
        ev = Event(
            title=title,
            start=start_dt,
            end=end_dt,
            all_day=start_all_day if all_day is None else all_day,
            source=self.ref(url, description),
            description=clean_text(description, keep_newlines=True),
            location_name=clean_text(location_name) or loc.get("name"),
            address=clean_text(address) or (None if elsewhere else loc.get("address")),
            town=clean_town(town) or loc.get("town") or self.cfg.town,
            lat=to_float(lat) if lat is not None else (None if elsewhere else loc.get("lat")),
            lon=to_float(lon) if lon is not None else (None if elsewhere else loc.get("lon")),
            image=absolutize(image, self.cfg.url),
            images=[u for u in (absolutize(i, self.cfg.url) for i in images) if u] if images is not None
            else content_images(description, self.cfg.url),
            price=clean_text(price),
            categories=[c for c in (categories or []) if c] or [self.cfg.category],
            cancelled=cancelled,
            priority=self.cfg.priority,
            in_main=bool(self.cfg.options.get("main_feed", True)),
        )
        if (link := details_link(ev.description, ev.source.url)):
            host = (urlsplit(link).hostname or "").removeprefix("www.")
            name = documents.label(link) if documents.is_document(link) else f"Szczegóły ({host})"
            ev.sources = [ev.source, SourceRef(self.cfg.id, name, link)]
        if (page := event_page(title, self.cfg.options.get("event_pages"))) and all(r.url != page for r in ev.all_sources()):
            host = (urlsplit(page).hostname or "").removeprefix("www.")
            ev.sources = [*ev.all_sources(), SourceRef(self.cfg.id, f"Szczegóły ({host})", page)]
        return ev

    def left_out(self, title: str | None, url: str | None, reason: str) -> None:
        """An item read and left out: on the owner's list of dropped events (pipeline → quality), never published."""
        self.skipped.append({"title": title or "", "url": url, "reason": reason})

    def month_left_out(self, item: dict, text: str | None) -> bool:
        """month_only: left out (and on the owner's list), but an exhibition naming its month is shown through it
        (month_span: its start and end set on the item)."""
        if not month_only(item.get("start"), text, item):
            return False
        if span := month_span(item.get("start"), text, item):
            item["start"], item["end"] = span
            log.info("%s: %s: an exhibition of a month: on %s to %s", self.cfg.id, item.get("title"), *span)
            return False
        log.info("%s: %s: the text gives a month or a part of the year, no day: left out", self.cfg.id,
                 item.get("title"))
        self.left_out(item.get("title"), item.get("url"), "month_only")
        return True

    def uncertain(self, item: dict) -> bool:
        """skip_uncertain: true: the source marks a row it is not sure of with a "?" ("Ognisko Noworoczne?" in a club's
        yearly plan) and such rows are no events yet. The source's note asked the AI to skip them; it wrote the title
        without the mark instead and the club's tentative bonfire was published (21.12.2026). The AI keeps the mark
        (ai.PROMPT), this leaves the row out."""
        if self.cfg.options.get("skip_uncertain") and (item.get("title") or "").rstrip().endswith("?"):
            log.info("%s: %s: marked uncertain by the source: left out", self.cfg.id, item.get("title"))
            self.left_out(item.get("title"), item.get("url"), "uncertain")
            return True
        return False

    def default_location_text(self) -> str:
        loc = self.cfg.location or {}
        parts = [loc.get("name"), loc.get("address"), loc.get("town") or self.cfg.town]
        return ", ".join(p for p in parts if p)


TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"[ \t ​]+")


def clean_text(text: str | None, keep_newlines: bool = False) -> str | None:
    if text is None:
        return None
    text = str(text)
    if "<" in text:
        text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", text)
        text = re.sub(r"(?i)</t[dh]>", " | ", text)  # a table's cells apart (a mobile clinic's stops: town, day, hours)
        text = TAG_RE.sub("", text)
    text = html.unescape(text)
    text = WS_RE.sub(" ", text)
    if keep_newlines:
        text = re.sub(r"\n\s*\n+", "\n\n", "\n".join(_line_ends(line) for line in text.splitlines()))
    else:
        text = _line_ends(" ".join(text.split()))
    text = text.strip()
    return text or None


def _line_ends(line: str) -> str:
    """A line without the cell marks at its ends (clean_text: a table's row "Czchów | 7 grudnia | 9.00–17.00 |")."""
    return re.sub(r"^(?:\s*\|\s+)+|(?:\s+\|\s*)+$", "", line.strip()) if "|" in line else line.strip()


def _place_words(name: str) -> set[str]:
    """Words that tell a place apart ("Teatr im. Ludwika Solskiego" ~ "Teatr Solskiego"; not the town)."""
    words = {w for w in re.findall(r"\w{3,}", name.lower())}
    return words - {"tarnów", "tarnowie", "tarnowa", "ul", "al", "im", "pl"}


def expand_url(url: str, on: date | None = None) -> str:
    """Date placeholders for listing URLs: {today}, {today+60}, {year}, {month}, {next_month}, {next_year}
    (as on the day given, else today)."""
    today = on or date.today()
    nm_year, nm = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)

    def repl(m: re.Match) -> str:
        name, delta = m.group(1), m.group(2)
        if name == "today":
            return (today + timedelta(days=int(delta or 0))).isoformat()
        return str({"year": today.year, "month": today.month, "next_month": nm, "next_year": nm_year}[name])

    return re.sub(r"\{(today|year|month|next_month|next_year)([+-]\d+)?\}", repl, url)


def clean_town(town: str | None) -> str | None:
    """'33-100 Tarnów' → 'Tarnów'."""
    t = clean_text(town)
    if not t:
        return None
    t = re.sub(r"^\d{2}-\d{3}\s*", "", t).strip(" ,")
    return t or None


def to_float(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def to_datetime(v: Any) -> tuple[datetime | None, bool]:
    """Returns (tz-aware datetime in Europe/Warsaw, is_all_day)."""
    if v is None or v == "":
        return None, False
    if isinstance(v, datetime):
        dt = v
        all_day = False
    elif isinstance(v, date):
        return datetime.combine(v, time.min, TZ), True
    elif isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, TZ), False
    else:
        s = str(v).strip()
        s = re.sub(r"T(\d{2}:\d{2}(?::\d{2})?)([+-])(\d):(\d{2})$", r"T\1\g<2>0\3:\4", s)  # EventON: +1:00
        # EventON also leaves month and day unpadded ("2027-1-6T17:00"): read day-first, that was 1 June.
        s = re.sub(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?=T|$)", lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}", s)
        all_day = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", s))
        try:
            dt = dtparser.isoparse(s) if re.match(r"\d{4}-\d{2}-\d{2}", s) else dtparser.parse(s, dayfirst=True)
        except (ValueError, OverflowError):
            return None, False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ), all_day


def absolutize(url: str | None, base: str) -> str | None:
    if not url:
        return None
    url = url.strip()
    if url.startswith(("http://", "https://")):
        return url
    if url.startswith(("mailto:", "tel:", "javascript:", "#")):
        return None
    return urljoin(base, url)


def as_linked(url: str | None, text: str) -> str | None:
    """The address as the page's text links it, when the AI gave only its path: Lusławice's ticket page links its
    tours at bilety24.pl ("https://www.bilety24.pl/inne/1155-dwor-w-luslawicach-zwiedzanie-172312?id=1032874"), the
    AI answered "/inne/1155-…?id=1032874", and joined to the page's own address it was a page that does not exist
    (23.12.2026). Kept as given when no link or several of different sites end that way."""
    if not url or not (url := url.strip()).startswith("/") or url.startswith("//"):
        return url
    hits = set()
    for link in _TEXT_URL.findall(text or ""):
        parts = urlsplit(link)
        if parts.path + (f"?{parts.query}" if parts.query else "") == url:
            hits.add(link)
    return hits.pop() if len(hits) == 1 else url


URL_RE = re.compile(r"https?://[^\s<>\"']+")
MACHINE_URL = re.compile(
    r"\.(?:ics|xml|json|rss|atom)(?:[?#]|$)|/(?:rss|feed|atom|ical|ics|wp-json|api)(?:/|[?#]|$)"
    r"|[?&](?:format=feed|ical=|outlook-ical|feed=)|//api\.",
    re.I,
)


# Tracking added to links (a newsletter's utm_*, Facebook's fbclid, Google's gclid) and Google's redirect around a link
# ("https://www.google.com/url?q=…"): a theatre's press links ended "?fbclid=IwZXh0…", a news feed's every link
# "?utm_source=rss&utm_medium=rss&utm_campaign=…" (21.12.2026).
_TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|igshid|_hsenc|_hsmi)$", re.I)
_GOOGLE_REDIRECT = re.compile(r"^https?://(?:www\.)?google\.[a-z.]+/url\?", re.I)
_TEXT_URL = re.compile(r"https?://[^\s<>\"'()\[\]]+")


def untrack(url: str | None) -> str | None:
    """The link without its tracking parameters, and the target of a Google redirect."""
    if not url or "?" not in url:
        return url
    if _GOOGLE_REDIRECT.match(url):
        query = dict(parse_qsl(urlsplit(url).query))  # values come unquoted
        target = query.get("q") or query.get("url")
        if target and target.startswith(("http://", "https://")):
            url = target
    parts = urlsplit(url)
    if not parts.query:
        return url
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    kept = [(k, v) for k, v in pairs if not _TRACKING.match(k)]
    if len(kept) == len(pairs):
        return url
    return urlunsplit(parts._replace(query=urlencode(kept)))


def untrack_text(text: str | None) -> str | None:
    """Every link in a text untracked (untrack)."""
    if not text or "http" not in text:
        return text
    def one(m: re.Match) -> str:
        url = m[0].rstrip(".,;:!?»”")  # a sentence's end is not the link's
        return (untrack(url) or url) + m[0][len(url):]
    return _TEXT_URL.sub(one, text)


def is_machine_url(url: str | None) -> bool:
    """Feeds, calendar files and APIs: useful to us, unreadable for a person."""
    return bool(url and MACHINE_URL.search(url))


# The AI must give every event a start; for a text with no date it gave the day it read it: Ryglice's list of yearly
# events (dożynki, a June festival) and a concert article without its date were all "today" (20.12.2026).
_MONTHS = ("stycz|styczen", "lut", "marc|marzec", "kwiet", "maj", "czerw", "lip", "sierp", "wrzes", "pazdziern", "listopad",
           "grud")
_ROMAN = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii")
# A weekday's own forms, whole words: "Sobótkowe" is no Saturday, "Śródmieście" no Wednesday (21.12.2026).
_WEEKDAYS = ("poniedzialek|poniedzialku|poniedzialki", "wtorek|wtorku|wtorki", "sroda|srode|srody|srodzie",
             "czwartek|czwartku|czwartki", "piatek|piatku|piatki", "sobota|sobote|soboty|sobocie",
             "niedziela|niedziele|niedzieli")
# Not a call to sign up ("Zapisz się już dziś", "Zacznij naukę jazdy już dzisiaj"), "weekendy" or "weekendowy"
# ("Jazdy także w weekendy") or "najbliższy kurs": a driving school's front page said all of them, and its
# "Zakliczyn – styczeń 2027 r." course was published for New Year's Day (22.12.2026).
_RELATIVE = re.compile(r"\bdzis\b|\bdzisiaj|\bdzisiejsz|\bweekend(?:zie)?\b|\btego dnia|\bjuz trwa|\btrwa\b|\bcodziennie"
                       r"|\bnajblizsz\w*\s+(?:weekend|sobot|niedziel|piat|czwart|srod|wtor|poniedzial|dni)")
_CALL = re.compile(r"\b(?:zapisz|zacznij|zadzwon|rozpocznij|dolacz|zarezerwuj|kup)\b[^.!?\n]{0,40}")
AROUND = 700  # characters of a listing's text around the event's title that may name its day


def says_day(text: str | None, day: date) -> bool:
    """The text names this day: "20 grudnia", "18–20 grudnia", "20.12", "20.XII", "2026-12-20", its weekday ("w
    niedzielę"), or a relative word ("dziś", "w ten weekend", "codziennie"). Matched loosely, on purpose: only a text
    with no word of it is doubted."""
    t = unidecode(text or "").lower()
    d, m = day.day, day.month
    near = rf"(?<!\d)0?{d}(?:\s*[-–]\s*\d{{1,2}})?"
    return bool(re.search(rf"{near}\s*(?:[.\-/ ]\s*0?{m}(?!\d)|(?:{_MONTHS[m - 1]})|[.\-/ ]\s*{_ROMAN[m - 1]}\b)", t)
                or day.isoformat() in t or re.search(rf"\b(?:{_WEEKDAYS[day.weekday()]})\b", t)
                or _RELATIVE.search(_CALL.sub(" ", t)))


def names_day(text: str | None, day: date) -> bool:
    """The text names this very date ("10 stycznia", "10.01.2027", "2027-01-10"), with no other year beside it. Strict,
    unlike says_day: a weekday or "dziś" does not count."""
    t = unidecode(text or "").lower()
    if day.isoformat() in t:
        return True
    d, m = day.day, day.month
    found = re.finditer(rf"(?<![\d.])0?{d}(?:\s*[-–]\s*\d{{1,2}})?\s*(?:[.\-/ ]\s*0?{m}(?!\d)|(?:{_MONTHS[m - 1]})\w*"
                        rf"|[.\-/ ]\s*{_ROMAN[m - 1]}\b)[.,\-/ ]*(20\d\d)?", t)
    return any(f.group(1) in (None, str(day.year)) for f in found)


def around_title(text: str | None, title: str | None, chars: int = AROUND) -> str:
    """The parts of a listing's text near the event's title (two of its words), where the listing gives its day: a page
    of several events names other days elsewhere, and its "dziś" may be another event's. The whole text when the
    title is not found in it."""
    t = text or ""
    words = [w for w in re.findall(r"\w{4,}", title or "") if not w.isdigit()][:2]
    if not words:
        return t
    pattern = re.compile(r"\W+".join(re.escape(w) for w in words) if len(words) > 1 else re.escape(words[0]), re.I)
    spans = [t[max(0, m.start() - chars):m.end() + chars] for m in pattern.finditer(t)]
    return "\n".join(spans) if spans else t


# A text that names a contest: its answer from before contests were read (categorize.CONTESTS, 21.12.2026) is asked
# again once, when the budget allows (html_ai, rss, facebook_posts); the earlier answer stands in meanwhile.
CONTEST_HINT = re.compile(r"(?i)\bkonkurs|\bwygraj|do wygrania|\brozdajemy|giveaway")


def undated(start: str | None, read_on: date, text: str | None, item: dict | None = None) -> bool:
    """An AI-read event on the very day its text was read, a day the text never names: the AI's stand-in for a date
    the text did not give. Such an event is left out. Not a contest (item: the AI's answer): its first day is the day
    it was read when the text does not say (ai.PROMPT), and it is known by its last day of entries (dedup.ident_day)."""
    if item and item.get("category") == "konkursy":
        return False
    start_dt, _ = to_datetime(start)
    return start_dt is not None and start_dt.date() == read_on and not says_day(text, read_on)


# "od wigilijnego wieczoru aż do 2 lutego", "wystawę można oglądać do 6 stycznia": the last day of something running.
# "do" alone only in a sentence about it running or being open, never a deadline ("zapisy do 21 grudnia").
_UNTIL = re.compile(r"\b(az\s+)?do\s+(\d{1,2})(?:\.|\s+)(stycz\w*|lut\w*|marc\w*|kwiet\w*|maj\w*|czerw\w*|lip\w*|sierp\w*"
                    r"|wrzes\w*|pazdzier\w*|listopad\w*|grud\w*|\d{1,2}\b)")
_RUNS = re.compile(r"trwa|potrwa|czynn|otwart|podziwia|oglada|ogladac|zwiedza|prezentowan|wystaw|ekspozycj|iluminac"
                   r"|rozswietl|dekorac|ozdob|kiermasz|jarmark|lodowisk|karuzel")
_DEADLINE = re.compile(r"zapis|zglosz|zglasza|rejestrac|nabor|bilet|przedsprzedaz|termin|wniosk|formularz|nadsyla|przyjmuj")
UNTIL_DAYS = 150


def stated_end(text: str | None, start: datetime) -> datetime | None:
    """The last day a text gives for something running from `start` ("aż do 2 lutego"): a single-day event with no end
    whose text says how long it runs. An illumination open "od wigilijnego wieczoru aż do 2 lutego" was shown on
    24.12 alone (21.12.2026). The nearest such day after the start, within UNTIL_DAYS."""
    t = unidecode(text or "").lower()
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", t):
        for m in _UNTIL.finditer(sentence):
            if not m.group(1) and (not _RUNS.search(sentence) or _DEADLINE.search(sentence)):
                continue
            word = m.group(3)
            month = int(word) if word.isdigit() else next((i + 1 for i, rx in enumerate(_MONTHS)
                                                           if re.match(rf"(?:{rx})", word)), 0)
            if not 1 <= month <= 12:
                continue
            first = start.astimezone(TZ).date()
            for year in (first.year, first.year + 1):
                try:
                    last = date(year, month, int(m.group(2)))
                except ValueError:
                    break
                if 0 < (last - first).days <= UNTIL_DAYS:
                    return datetime.combine(last, time(), TZ)
    return None


def apply_stated_end(ev: Event, text: str | None) -> bool:
    """An all-day event with no end gets the last day its text states (stated_end). Not one with an hour: that is one
    occasion (a vernissage at 18:00 whose text says the exhibition runs to 6 January)."""
    if ev.end is not None or not ev.all_day or not (last := stated_end(text, ev.start)):
        return False
    ev.end = last
    return True


_FIRST_OF = re.compile(r"\bpierwsz\w+ z (?:dwoch|trzech|czterech|pieciu|szesciu|kilku|cyklu|serii)\b[^.\n]{0,60}?"
                       r"\b(?:spotka|koncert|wystep|spektakl|pokaz|wieczor|warsztat|wyklad|seans|projekcj|spacer|zajec)")


def first_of_several(ev: Event) -> bool:
    """An event "from 3 to 24 January" whose text says it is the first of two meetings: two days three weeks apart, in
    two churches, that a portal's calendar gave as one long event (30.12.2026). It is on its first day; the others are
    events of their own. True when the end was dropped."""
    if not ev.end or (ev.end.astimezone(TZ).date() - ev.start.astimezone(TZ).date()).days < 2 \
            or not any(_FIRST_OF.search(unidecode(t or "").lower())
                       for t in (ev.description, *(text for _, _, text in ev.source_texts))):
        return False
    ev.end = None
    return True


def month_only(start: str | None, text: str | None, item: dict | None = None) -> bool:
    """An AI-read event on the first of a month its text never names: the AI's day for a month or a part of the year
    alone. A driving school's "Zakliczyn – styczeń 2027 r. – Godzina 15:30" and a village's "Warsztaty ruszą
    w pierwszej połowie 2027 roku" were both published for New Year's Day (21.12.2026). Such an event is left out:
    no day is known. Not a contest, whose first day may be the day it was read (see undated)."""
    if item and item.get("category") == "konkursy":
        return False
    start_dt, _ = to_datetime(start)
    return start_dt is not None and start_dt.day == 1 and not says_day(text, start_dt.date())



# The months as a text names them ("grudzień", "grudnia", "odsłona grudniowa"), by their stems.
_MONTH_STEMS = ("stycz", "lut", "mar[zc]", "kwie", "maj", "czerw", "lip", "sierp", "wrze[sś]", "pa[zź]dziern",
                "listopad", "grud")
# An exhibition, a gallery's showing: on for its whole month when the text gives the month alone.
_EXHIBITION = re.compile(r"wystaw|ekspozycj|galeri|ods[lł]on|wernisa|instalacj", re.I)


def month_span(start: str | None, text: str | None, item: dict | None = None) -> tuple[str, str] | None:
    """A month_only event that is an exhibition naming its month ("RED GALLERY – odsłona grudniowa"): on from the
    month's first day to its last (or the end the text gives), not left out: a gallery's December showing is on all
    December (21.12.2026). None for anything else: no day is known."""
    item = item or {}
    if not (_EXHIBITION.search(item.get("title") or "") or item.get("category") == "wystawy"):
        return None
    first, _ = to_datetime(start)
    if first is None:
        return None
    words = f"{item.get('title') or ''} {text or ''}"
    if not re.search(rf"\b{_MONTH_STEMS[first.month - 1]}", words, re.I):
        return None
    nxt = date(first.year + first.month // 12, first.month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    end, _ = to_datetime(item.get("end"))
    if end is not None and first.date() < end.date():
        last = end.date()
    return first.date().isoformat(), last.isoformat()

# A text that sends readers to another page for the details ("Szczegółowy program [TUTAJ](…)"): that page is the
# event's second link, read like its own page (images.enrich_images: its text, hours and pictures). Bochnianin's
# calendar entry for the Bochnia fair said three sentences and linked the article with the programme and its
# pictures as "TUTAJ" (20.12.2026).
_DETAILS = re.compile(r"szczeg[oó][lł]|program|harmonogram|wi[eę]cej (?:informacji|o\b)|pe[lł]n[ya] (?:opis|informacj)", re.I)
_MD_LINK = re.compile(r"\[([^\]\n]{1,80})\]\((https?://[^\s()]+)\)")
_NOT_PAGE = re.compile(r"\.(?:jpe?g|png|webp|gif|svg|docx?|xlsx?|zip)(?:$|\?)|facebook\.com|instagram\.com|youtube\.com|"
                       r"mailto:|tel:", re.I)


# A document a text links is read like a page (documents.py): a PDF the sentence or the link calls the programme, the
# offer, the details ("Szczegółowy harmonogram (PDF)"), and a sign-up form, whose description gives the hours and the
# price. Not the rules, a consent, an application or a price list for everything: nothing of the event's own.
_DOC_WORDS = re.compile(r"ofert|plakat|ulotk|zaproszeni|informacj", re.I)
_NOT_DETAILS = re.compile(r"regulamin|rodo|klauzul|zgod[ayę]\b|o[sś]wiadcze|wniosek|deklaracj|karta zg[lł]osze|statut|"
                          r"sprawozdani|zarz[aą]dzeni|uchwa[lł]|cennik|polityk", re.I)


def details_links(text: str | None, own: str | None) -> list[str]:
    """The pages and documents sentences of the text link for the event's details (programme, schedule, more
    information, a sign-up form), in the text's order."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        words = _MD_LINK.sub(r"\1", sentence)
        for m in _MD_LINK.finditer(sentence):
            url = m[2]
            if _NOT_PAGE.search(url) or url in out \
                    or url.split("#")[0].rstrip("/") == (own or "").split("#")[0].rstrip("/"):
                continue
            doc = documents.kind(url)
            if doc and _NOT_DETAILS.search(f"{m[1]} {unquote(url.rsplit('/', 1)[-1])}"):
                continue
            if doc == "form" or _DETAILS.search(words) or (doc == "pdf" and _DOC_WORDS.search(words)):
                out.append(url)
    return out


def event_page(title: str | None, pages: dict[str, str] | None) -> str | None:
    """sources.yaml event_pages {regex on the title: page}, the first that matches: the page of an event its listing
    does not link (a school's timetable links two of its seven courses; the others have pages of their own, with the
    course's text and photo). That page becomes the event's second link, read like its own page (images.py)."""
    for rx, page in (pages or {}).items():
        if title and re.search(rx, title, re.I):
            return page
    return None


def details_link(description: str | None, own: str | None) -> str | None:
    """The page (or document) a sentence of the text links for the event's details."""
    return next(iter(details_links(description, own)), None)


def document_links(text: str | None, own: str | None) -> list[str]:
    """The documents (PDFs, sign-up forms) a page's text links for the event's details."""
    return [url for url in details_links(text, own) if documents.is_document(url)]
