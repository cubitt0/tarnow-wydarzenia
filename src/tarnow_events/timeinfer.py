"""Give a time to "all-day" events whose description (or own page) states one.

Many sources only fill the date field and put the hour in prose: "godz. 18:00", "start 19.30",
"18:00-21:00", "rozpocznie się o godz. 17", "od godz. 9 do 14". A one-day all-day event with
exactly one such time (or one range) gets it.
"""

from __future__ import annotations

import re
from datetime import timedelta

from .categorize import TRIPS, is_trip_title
from .masses import without_cancelled
from .models import TZ, Event

H, M = r"([01]?\d|2[0-3])", r"([0-5]\d)"
GODZ = r"(?:godz\.?|godzin(?:ie|ach|ami|a|ę|y|i)\b)"  # "o godzinie 17:00" (Evenea, 11.12.2026)
# Not a date: "06.01 - 29.01", "od 06.01.2027" (a course's run read as 6:01, 14.12.2026).
NOT_DATE = r"(?![.]\d)"
RANGE = re.compile(rf"(?<![\d.]){H}[:.]{M}{NOT_DATE}\s*[-–—]\s*{H}[:.]{M}\b{NOT_DATE}")
# "od godz. 9 do 14", "w godz. 10.00-15.00", "godz. 17-19"
SPAN = re.compile(rf"(?:\bod\s+|\bw\s+){GODZ}\s*:?\s*{H}(?:[:.]{M})?\s*(?:do|[-–—])\s*(?:{GODZ}\s*)?{H}(?:[:.]{M})?(?![\d:])", re.I)
# "do godz. 21" is when it ends, not when it starts.
NOT_END = r"(?<![Dd]o )(?<![Dd]o\xa0)"
CUED = re.compile(rf"{NOT_END}(?:{GODZ}|o\s+godz\.?|start(?:\s+o)?|pocz[aą]tek(?:\s+o)?|od)\s*:?\s*{H}[:.]{M}\b{NOT_DATE}", re.I)
HOUR = re.compile(rf"{NOT_END}\b{GODZ}\s*:?\s*{H}(?:[:.]{M})?(?![\d:])", re.I)  # "o godz. 17"
BARE = re.compile(rf"(?<![\d.:/-]){H}:{M}(?![\d:])")
# English event pages: "16 Dec, 2026 at 06:30 pm" (an author's evening listed all day, 17.12.2026).
AT_AMPM = re.compile(r"\bat\s+(0?[1-9]|1[0-2])[:.]([0-5]\d)\s*([ap])\.?m\b", re.I)


# An office's or a shop's hours in a page's header or footer ("Poniedziałek - Piątek 7:30 -15:30", "Godziny
# otwarcia: pn–pt 8–16"): when the organiser is open, not when the event starts ("Dni otwarte 10–14" is an event). A course site's events all
# became 7:30–15:30 from its header (13.12.2026).
_DAY = r"(?:poniedzia\w*|pon\.?|pn\.?|wtor\w*|wt\.?|[sś]rod\w*|[sś]r\.?|czwart\w*|czw\.?|pi[aą]t\w*|pt\.?|sobot\w*|sob\.?)"
OPEN_HOURS = re.compile(
    rf"(?:godziny\s+(?:otwarcia|pracy)|biuro\s+czynne|sekretariat\s+czynny)\s*:?\s*(?:{_DAY}\s*[-–—]\s*{_DAY}\s*:?\s*)?"
    rf"(?:w\s+{GODZ}\s*|od\s+)?{H}(?:[:.]{M})?\s*(?:do|[-–—])\s*{H}(?:[:.]{M})?"
    rf"|{_DAY}\s*[-–—]\s*{_DAY}\s*:?\s*(?:w\s+{GODZ}\s*|od\s+)?{H}(?:[:.]{M})?\s*(?:do|[-–—])\s*{H}(?:[:.]{M})?",
    re.I)


def time_candidates(text: str, bare: bool = True) -> list[str]:
    """Distinct start times stated in the text: ["18:30"] or ["18:00-21:00"]; several = ambiguous.
    bare=False ignores times without a cue word (a page's "26.11.2026, 10:08" is its publication time).
    Opening hours (OPEN_HOURS) are no event's time."""
    text = OPEN_HOURS.sub(" ", without_cancelled(text))
    ranges = {_hm(h1, m1) + "-" + _hm(h2, m2) for h1, m1, h2, m2 in RANGE.findall(text)}
    ranges |= {_hm(h1, m1) + "-" + _hm(h2, m2) for h1, m1, h2, m2 in SPAN.findall(text)}
    cued = {_hm(h, m) for h, m in CUED.findall(text)} | {_hm(h, m) for h, m in HOUR.findall(text)}
    cued |= {_hm(str(int(h) % 12 + (12 if ap.lower() == "p" else 0)), m) for h, m, ap in AT_AMPM.findall(text)}
    if len(ranges) == 1:
        # One range, unless another cued hour says otherwise ("godz. 9:00 … basen czynny w godz. 11–21").
        return sorted(ranges | (cued - {r.split("-")[0] for r in ranges}))
    if cued:
        return sorted(cued)
    if bare:
        return sorted({_hm(h, m) for h, m in BARE.findall(text)})
    return []


# A weekly timetable: "Środa 20:00 - 21:00", "Piątek 19:00 - 20:00" (a course's two classes a week).
_WEEKDAYS = (r"poniedzia\w*|pon\.|pn\.", r"wtor\w*|wt\.", r"[sś]rod\w*|[sś]r\.", r"czwart\w*|czw\.", r"pi[aą]t\w*|pt\.",
             r"sobot\w*|sob\.", r"niedziel\w*|niedz\.|nd\.")
SCHEDULE = re.compile(rf"(?<!\w)({'|'.join(_WEEKDAYS)})\s*:?\s*(?:w\s+)?(?:{GODZ}\s*:?\s*)?"
                      rf"{H}[:.]{M}\s*[-–—]\s*{H}[:.]{M}\b", re.I)
_WEEKDAY_RX = [re.compile(rf"^(?:{d})$", re.I) for d in _WEEKDAYS]


def weekday_time(text: str, weekday: int) -> str | None:
    """The range a weekly timetable gives the event's weekday (0 = Monday), when it names at least two days."""
    found: dict[int, set[str]] = {}
    for day, h1, m1, h2, m2 in SCHEDULE.findall(text or ""):
        i = next((n for n, rx in enumerate(_WEEKDAY_RX) if rx.match(day)), None)
        if i is not None:
            found.setdefault(i, set()).add(_hm(h1, m1) + "-" + _hm(h2, m2))
    if len(found) < 2 or len(found.get(weekday, ())) != 1:
        return None
    return next(iter(found[weekday]))


# "godz. 10:00 i 11:00", "o 9:30, 11:00 oraz 12:30": the sessions of a workshop run on several days.
SESSIONS = re.compile(rf"{GODZ}\s*:?\s*({H}[:.]{M}(?:\s*(?:,|i|oraz)\s*{H}[:.]{M})+)\b", re.I)
SESSION_SPAN_DAYS = 14


def session_hours(ev: Event) -> str | None:
    """The daily hours of an all-day event over a few days, as its text states them: "10:00 i 11:00" (two sessions a
    day, 15–17.12: a Christmas wreath workshop for kindergartens, 15.12.2026) or one range "10:00–18:00" (a fair's
    opening hours). None for one day (infer_time handles it), longer runs, or no stated hours."""
    if not ev.all_day or not ev.end:
        return None
    if TRIPS in ev.categories or is_trip_title(ev.title):
        # A trip's hours are its departure and return, not a daily timetable: "Trwa 01.05–02.05.2027, zwykle 03:00."
        # on a coach trip, "zwykle 21:00" on a 12-day pilgrimage (21.12.2026).
        return None
    days = (ev.end.date() - ev.start.date()).days
    if not 1 <= days < SESSION_SPAN_DAYS:
        return None
    text = OPEN_HOURS.sub(" ", without_cancelled(ev.description))
    if m := SESSIONS.search(text):
        found = sorted({_hm(h, mi) for h, mi in re.findall(rf"{H}[:.]{M}", m.group(1))})
    else:
        found = time_candidates(text, bare=False)
    if not 1 <= len(found) <= 3:
        return None
    return " i ".join(found).replace("-", "–")


# A trip's programme states its hours: leaving, arriving, the way back ("Godz. 07:30. Wyjazd z Tarnowa z parkingu
# przy dworcu", arrival 10:00, back 15:30, home 17:30: 25 of 41 trips were all-day, 21.12.2026). The start is the hour
# of the line that says it leaves: "wyjazd", "zbiórka", "odjazd", "wyjście", "wyruszamy", before or after the hour.
_LEAVE = r"(?:wyjazd\w*|zbi[oó]rk\w*|odjazd\w*|wyj[sś]ci\w*|wyrusz\w*)"
_BACK = re.compile(r"powr[oó]t|powrot", re.I)
DEPARTURE = re.compile(
    rf"(?:{GODZ}\s*:?\s*)?(?<![\d.:]){H}[:.]{M}{NOT_DATE}\b\.?\s*[-–—:,]?\s*({_LEAVE}[^.\n]{{0,25}})"
    rf"|({_LEAVE}[^.\d\n]{{0,40}}?)(?:{GODZ}|o|ok\.?|około|:|[-–—])\s*:?\s*{H}[:.]{M}{NOT_DATE}\b", re.I)


def departure_time(text: str | None) -> str | None:
    """The hour a trip leaves at, from its first line that says so (not "wyjazd w drogę powrotną", the way back)."""
    for m in DEPARTURE.finditer(text or ""):
        if m.group(3) is not None and not _BACK.search(m.group(3)):
            return _hm(m.group(1), m.group(2))
        if m.group(4) is not None and not _BACK.search(m.group(4)):
            return _hm(m.group(5), m.group(6))
    return None


def eligible(ev: Event) -> bool:
    return ev.all_day and not (ev.end and ev.end.date() != ev.start.date())


def infer_time(ev: Event, text: str | None = None, bare: bool = True) -> bool:
    if not eligible(ev):
        return False
    text = text if text is not None else f"{ev.title}\n{ev.description or ''}"
    if scheduled := weekday_time(text, ev.start.weekday()):
        return apply_time(ev, scheduled)
    found = time_candidates(text, bare)
    return len(found) == 1 and apply_time(ev, found[0])


# What a poster was read to say (pictures_read.py): "Godzina rozpoczęcia: 20:00", "Start: 20:00".
_BEGINS = re.compile(rf"\b(?:{GODZ}\s+)?(?:rozpocz[eę]ci\w*|pocz[aą]tek|start)\s*(?:imprezy|wydarzenia|koncertu|zabawy)?"
                     rf"\s*[:–-]?\s*(?:o\s+)?(?:{GODZ}\s*)?{H}[:.]{M}\b{NOT_DATE}", re.I)
_ALONE = re.compile(rf"[-–•*\s]*(?:{GODZ}\s*:?\s*)?{H}[:.]{M}\s*\.?\s*", re.I)  # a line of its own: "Godzina: 20:00"


def time_from_poster(ev: Event, info: str) -> bool:
    """The hour printed on an all-day event's poster. It waited for the description to be written again, which is
    rationed, and for the AI to think of it: a New Year's Eve party stood as all day, its poster saying 20:00
    (29.12.2026). Only an hour named as the start, or alone in its line, and only one: any other hour there was more often
    another day's, another showing's or the doors' (11 of 19 posters whose event's hour was known)."""
    if not eligible(ev) or TRIPS in ev.categories or is_trip_title(ev.title) or "konkursy" in ev.categories:
        return False
    found = {_hm(h, m) for line in info.splitlines() for h, m in _BEGINS.findall(line)} \
        or {_hm(*m.groups()) for line in info.splitlines() if (m := _ALONE.fullmatch(line))}
    return len(found) == 1 and apply_time(ev, found.pop())


def apply_time(ev: Event, value: str) -> bool:
    start, _, end = value.partition("-")
    h, m = map(int, start.split(":"))
    ev.start = ev.start.replace(hour=h, minute=m, second=0, microsecond=0)
    ev.end = None
    ev.all_day = False
    if end:
        h2, m2 = map(int, end.split(":"))
        e = ev.start.replace(hour=h2, minute=m2)
        ev.end = e if e > ev.start else e + timedelta(days=1)
    return True


PASTERKA = re.compile(r"\bpasterk", re.I)


def midnight_mass(ev: Event) -> bool:
    """A Pasterka at 00:00-03:00 on 24 December is the night of the 24th to the 25th: "24 grudnia Mszy św. o północy"
    read as the midnight that begins the 24th (RDN's Niedzieliska, 24.12.2026). One held on the 24th itself (Kopalnia
    Soli Bochnia's at 8:30 and 11:00, a 22:00 one) stays where it is."""
    if ev.all_day or not PASTERKA.search(ev.title or ""):
        return False
    start = ev.start.astimezone(TZ)
    if (start.month, start.day) == (12, 25) and start.hour >= 18:
        # "Boże Narodzenie … Pasterka o 22.00" under the 25th: the evening before it (Rychwałd, 24.12.2026)
        ev.start -= timedelta(days=1)
        if ev.end:
            ev.end -= timedelta(days=1)
        return True
    if (start.month, start.day) != (12, 24) or start.hour >= 3:
        return False
    ev.start += timedelta(days=1)
    if ev.end and ev.end.astimezone(TZ).date() <= start.date():
        ev.end += timedelta(days=1)
    return True


NEW_YEAR = re.compile(r"fajerwerk|sztuczn\w* ogni|pirotechni|(powitani|przywitani)\w* nowego roku", re.I)


def new_years_midnight(ev: Event) -> bool:
    """Fireworks "31 grudnia, punktualnie o północy" read as the midnight that begins the 31st: the one that ends it
    (28.12.2026). By its title only: a party's 00:00 is a list's way to say "no hour"."""
    start = ev.start.astimezone(TZ)
    if ev.all_day or (start.month, start.day, start.hour, start.minute) != (12, 31, 0, 0) \
            or not NEW_YEAR.search(ev.title or "") or not re.search(r"p[óo][łl]noc", ev.description or "", re.I):
        return False
    ev.start += timedelta(days=1)
    if ev.end and ev.end <= ev.start:
        ev.end = None
    return True


def this_years_start(ev: Event) -> bool:
    """A weekly notice's "od Wigilii do Trzech Króli" given the right end and a start years back (Jadowniki's crib:
    24.12.2024-6.01.2027): the start goes to the last such day before the end. Only for sources that write of the
    weeks ahead (sources.yaml: first_seen)."""
    if not ev.end or (ev.end - ev.start).days < 365:
        return False
    start = ev.start
    for year in range(ev.end.year, start.year, -1):
        try:
            moved = start.replace(year=year)
        except ValueError:  # 29 February
            continue
        if moved <= ev.end:
            ev.start = moved
            return True
    return False


def _hm(h: str, m: str) -> str:
    return f"{int(h):02d}:{int(m or 0):02d}"
