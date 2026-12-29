from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Warsaw")
WEEKDAYS = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")


def with_weekday(day: str) -> str:
    """"2026-12-24" → "2026-12-24 (czwartek)", as the AI is told a day: it cannot count weekdays, and "do końca
    tygodnia" or "w piątek" is counted from one (29.12.2026). Anything that is no day stays as it is."""
    try:
        return f"{day} ({WEEKDAYS[date.fromisoformat(day).weekday()]})"
    except ValueError:
        return day

# How a source text that is the reading AI's summary of one event of a Facebook post is named (after the source's
# own name: "Facebook - konkursy, o tym wydarzeniu"); the post itself is the text named without it. The description
# prompt (ai.DESC_PROMPT) refers to it by these words, and the texts' names are part of the descriptions' cache keys.
POST_SUMMARY = ", o tym wydarzeniu"

# Tarnów Rynek - the centre of the 50 km radius.
TARNOW_LAT = 50.0121
TARNOW_LON = 20.9858

CATEGORIES = {
    "koncerty": "Koncerty i muzyka",
    "teatr": "Teatr, kabaret, stand-up",
    "kino": "Kino i film",
    "sport": "Sport i rekreacja",
    "wystawy": "Wystawy i muzea",
    "dzieci": "Dzieci i rodzina",
    "spotkania": "Spotkania, wykłady, warsztaty, spacery",
    "imprezy": "Imprezy, kluby, puby",
    "festiwale": "Festiwale, jarmarki, plenery",
    "uroczystosci": "Uroczystości religijne i patriotyczne",
    "wycieczki": "Wycieczki, rajdy i pielgrzymki",
    "kursy": "Kursy i szkolenia",
    "konkursy": "Konkursy i rozdania",
    "inne": "Inne",
}


@dataclass
class SourceRef:
    """One place an event was seen. Every published event keeps all of them."""

    source_id: str
    source_name: str
    url: str
    # A Facebook Page that holds the event (its address name, "goldangelsnightclub", or number): the site shows
    # the Page's picture and its bare name for this source (fbpages.py). None for everything else.
    page: str | None = None


@dataclass
class Event:
    title: str
    start: datetime  # tz-aware; for all-day events the time part is 00:00 local
    source: SourceRef
    end: datetime | None = None
    all_day: bool = False
    description: str | None = None
    location_name: str | None = None
    address: str | None = None
    town: str | None = None
    lat: float | None = None
    lon: float | None = None
    image: str | None = None
    # More pictures from the description (a festival's programme, a price list): shown under it, the poster excluded.
    images: list[str] = field(default_factory=list)
    # Pictures from a page of the event's place, not of the event (a museum branch's page an exhibition links: the
    # building's photo, 22.12.2026): shown with the others, never the main one while there is another (mirror.py).
    # Not published (events.json, archive).
    place_pictures: list[str] = field(default_factory=list)
    # A listing card's thumbnail (html_ai): the poster only when no source and no page has a picture,
    # since the same event's poster elsewhere is usually larger (CSM's 260×380 vs kultura.tarnow.pl's 753×1065).
    listing_image: str | None = None
    price: str | None = None
    tickets: str | None = None  # where to buy tickets (a ticket shop's page for this event)
    categories: list[str] = field(default_factory=list)
    cancelled: bool = False
    # Filled by dedup: every source that reported this event, primary first.
    sources: list[SourceRef] = field(default_factory=list)
    uid: str | None = None
    # Source priority: official organiser > venue > aggregator. Higher wins on merge.
    priority: int = 50
    # False for high-volume sources (cinema showtimes): category/source feeds only, not the main ones.
    in_main: bool = True
    # Filled by dedup: (source id, source name, its own description) of every merged source that had one,
    # primary first. describe.py writes one description from them. Not published (events.json, archive).
    source_texts: list[tuple[str, str, str]] = field(default_factory=list)
    # The description is not the whole story: it was cut (by us or the source), shortened by AI, or the main
    # source asks for it (read_more: always). The page then links "Czytaj dalej" to the main source.
    desc_more: bool = False
    venue: str | None = None  # a drawn Tarnów venue (venues.py), its key
    # How big the event is, 0-10 (size.py; X-WIELKOSC in the feeds, "size" in events.json). Not priority.
    size: float | None = None
    # Who it is for, when its organiser says so (audience.py): {"a": access, "g": [[key, words]], "dla", "age", "q"}.
    audience: dict | None = None
    # A contest one enters (contest.py): its prize, how to enter, facts and dates, as the AI read them.
    contest: dict | None = None
    # Where a trip goes (trips.py): [[name, lat, lon], …] in visiting order; its place is the meeting point. The weather
    # line under "Kiedy" shows the meeting point at departure and these by day.
    destinations: list | None = None

    @property
    def day(self) -> date:
        return self.start.astimezone(TZ).date()

    @property
    def last_day(self) -> date:
        """Its last day. A timed end at midnight is the night after that day: a club's trip of "26-28 lutego" read as
        26.02 5:00 to 1.03 0:00 lasts three days, not four, and the rule for trips of at most three dropped it
        (23.12.2026)."""
        end = (self.end or self.start).astimezone(TZ)
        last = end.date()
        if not self.all_day and self.end and end.time() == time() and self.end > self.start:
            last -= timedelta(days=1)
        return max(last, self.day)

    @property
    def over_at(self) -> datetime:
        """When it is over: an all-day event at the midnight after its last day (an all-day end is that day itself,
        the 19-20 December fair ends "2026-12-20"), a timed one at its end, else at its start. Counted from its start,
        a fair was over on its last day: its programme picture was never read (20.12.2026)."""
        if self.all_day:
            last = (self.end or self.start).astimezone(TZ).date()
            return datetime.combine(last + timedelta(days=1), time(), tzinfo=TZ)
        return self.end or self.start

    def all_sources(self) -> list[SourceRef]:
        return self.sources or [self.source]

    def location_line(self) -> str | None:
        parts = [p for p in (self.location_name, self.address, self.town) if p]
        # Avoid "Teatr, ul. X, Tarnów, Tarnów" when the address already ends with the town.
        out: list[str] = []
        for p in parts:
            if not any(p.lower() in o.lower() for o in out):
                out.append(p)
        return ", ".join(out) or None
