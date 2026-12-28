"""The hours of a parish's Masses on a feast day (25.12.2026).

Weekly notices often say "Msze św. jak w każdą niedzielę", and name the one hour that is different: "nie będzie Mszy św. o
godz. 20:00". Such events were on the page as "cały dzień", or at the very hour that is cancelled ("zwykle 20:00", a 16:00
and a 7:30 of others). Here the hours are the ones the notice lists, else the parish's standing Sunday timetable from its
own site (sources.yaml: masses) with the notice's changes. Masses with no known hour are not published (pipeline.py).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from .models import TZ, Event
from .planer import easter

# The days of obligation: a parish's "niedziele i święta" timetable holds without the notice saying so. Not 26 December
# and Easter Monday: there the notice has to say it.
_OBLIGATORY = {(1, 1), (1, 6), (8, 15), (11, 1), (12, 25)}
SCHOOL_YEAR = (9, 6)  # most timetables change for July and August
MAX_DAYS = 3  # "w Boże Narodzenie i II Dzień Świąt"

MASSES = re.compile(r"\bmsze\b", re.I)
FEAST = re.compile(r"\bmsze\b|\buroczysto[sś][cć]\b|\b[sś]wi[eę]to\b|\bdzie[nń] [sś]wi[aą]t|\bniedziel|\bbo[zż]e narodzenie", re.I)
# Something of its own on that day, with its own hour or none: not the day's Masses.
_OTHER = re.compile(r"pasterk|pastersk|koncert|jase[lł]k|orszak|kol[eę]d|adoracj|procesj|nieszpor|spowied|rekolekcj|szopk|"
                    r"odpust|op[lł]at|spotkan|kiermasz|[sś]piew|czuwani", re.I)

# Daytime hours, on the five minutes: "27.12" is a date. A Pasterka's midnight is an event of its own.
_HOUR = re.compile(r"(?<![\d.:])(0?[5-9]|1\d|2[01])[.:]([0-5][05])(?!\d|[.:]\d)")
_ABBR = re.compile(r"\b(św|godz|g|tj|tzn|ok|ks|bp|urocz|pw)\.(?=[\s:])", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])|\n+")
_NO = r"\bnie\s+(?:b[eę]dzie|ma|odb[eę]dzie\s+si[eę])\s+(?:\w+\s+)?msz\w*"
# "nie będzie Mszy św. o godz. 18.00", and the other way round: "natomiast Mszy św. o godz. 18.00 w tym dniu nie będzie"
_NEGATED = re.compile(_NO + r"[^\n)]*|\bmszy\b[^\n),;]*?\bnie\s+(?:b[eę]dzie|ma)\b(?!\s+(?:\w+\s+)?msz)", re.I)
_NO_AFTERNOON = re.compile(_NO + r"\s+(?:\w+\s+)?(?:po\s*po[lł]udniu|popo[lł]udniow)|\btylko\s+(?:przed\s+po[lł]udniem|do\s+po[lł]udnia)",
                           re.I)
_NO_EVENING = re.compile(_NO + r"\s+(?:\w+\s+)?wieczor", re.I)
_EXTRA = re.compile(r"\bdodatkow\w*[^.\d\n]{0,30}" + _HOUR.pattern, re.I)
_ONE = re.compile(r"\bmsz[aąy]\w*\s+(?:(?:[sś]wi[eę]t\w*|[sś]w)\s+)?o\s+(?:godz\w*\s+)?" + _HOUR.pattern, re.I)
_FIRST = re.compile(r"\bpierwsza msza[^.\d\n]{0,30}" + _HOUR.pattern, re.I)
_ELSEWHERE = re.compile(r"\bkaplic\w*[^;.)\n]*|\bnieszpor\w*[^,;)\n]*", re.I)
_SUNDAY_ORDER = re.compile(r"niedzieln\w+\s+porz[aą]dk|porz[aą]dk\w+\s+(?:niedzieln|[sś]wi[aą]teczn)|"
                           r"\bjak\s+w\s+(?:ka[zż]d[aą]\s+)?niedziel", re.I)


_SECOND_DAY = re.compile(r"(?:w\s+)?\b(?:drugi|ii)\s+dzie[nń]\s+(?:[sś]wi[aą]t|bo[zż]ego narodzenia)", re.I)


def _hm(m: tuple[str, ...]) -> str:
    return f"{int(m[0]):02d}:{m[1]}"


def _hours(text: str) -> set[str]:
    return {_hm(m) for m in _HOUR.findall(text)}


def _sentences(text: str) -> list[str]:
    return _SENTENCE.split(_ABBR.sub(r"\1", text or ""))


def _cancelled(sentences: list[str]) -> set[str]:
    return {h for s in sentences for m in _NEGATED.findall(s) for h in _hours(m)}


def obligatory(day: date) -> bool:
    return day.weekday() == 6 or (day.month, day.day) in _OBLIGATORY or day == easter(day.year) + timedelta(days=60)


def timetable(masses: dict | None, day: date) -> set[str]:
    """The parish's hours on that day: the day's own ("12-26"), a feast's off a Sunday (feast), else the Sunday ones.
    None outside the months they hold for (months: [first, last], over the new year too)."""
    if not masses:
        return set()
    first, last = masses.get("months") or SCHOOL_YEAR
    if not (first <= day.month <= last if first <= last else day.month >= first or day.month <= last):
        return set()
    feast = masses.get("feast") if day.weekday() != 6 else None
    return _hours(masses.get(f"{day:%m-%d}") or feast or masses.get("sunday") or "")


def mass_hours(text: str, day: date, masses: dict | None) -> tuple[list[str], bool]:
    """(the day's hours, are they the standing timetable's). [] when neither the text nor the timetable gives them."""
    sentences = _sentences(text)
    text = "\n".join(sentences)
    cancelled = _cancelled(sentences)
    extra = {_hm(m) for m in _EXTRA.findall(text)}
    listed = {h for s in sentences if MASSES.search(s) for h in _hours(_ELSEWHERE.sub(" ", _NEGATED.sub(" ", s)))}
    if len(listed - extra) >= 2:
        # and one a sentence of its own names: "Podczas Mszy św. o godz. 11.30 nastąpi posłanie Kolędników"
        named = {_hm(m) for s in sentences for m in _ONE.findall(_ELSEWHERE.sub(" ", _NEGATED.sub(" ", s)))}
        return sorted(listed | extra | named), False
    no_afternoon, no_evening = _NO_AFTERNOON.search(text), _NO_EVENING.search(text)
    if not (_SUNDAY_ORDER.search(text) or cancelled or no_afternoon or no_evening or obligatory(day)):
        return [], False
    hours = timetable(masses, day)
    if not hours:
        return [], False
    if no_afternoon:
        hours = {h for h in hours if h <= "13:00"}
    if no_evening:
        hours = {h for h in hours if h < "16:00"}
    if m := _FIRST.search(text):
        first = _hm(m.groups())
        hours = {h for h in hours if h > first} | {first}
    return sorted((hours - cancelled) | extra), True


def is_masses(title: str | None) -> bool:
    """The day's Masses, or a feast day a notice only names: not a Pasterka, a concert, a retreat."""
    title = title or ""
    return bool(MASSES.search(title) or FEAST.search(title) and not _OTHER.search(title))


def second_day(ev: Event) -> None:
    """ "Drugi dzień Świąt … Msze św. o 7.30" put on the 25th (two parishes, 25.12.2026) is the 26th."""
    day = ev.day
    if (day.month, day.day) == (12, 25) and ev.last_day == day and (
            _SECOND_DAY.search(ev.title or "") or _SECOND_DAY.match((ev.description or "").strip())):
        ev.start += timedelta(days=1)
        ev.end = ev.end and ev.end + timedelta(days=1)


def one_a_day(events: list[Event], homes: set[str]) -> list[Event]:
    """One parish's Masses of one day once: "Msze święte w Boże Narodzenie" and "… w Uroczystość Narodzenia Pańskiego"
    of two weeks' notices, the same hours. The one that says more stays."""
    best: dict[tuple, Event] = {}
    for e in events:
        if e.source.source_id in homes and not e.all_day and is_masses(e.title):
            key = (e.source.source_id, e.location_name, e.start, e.end)
            if key not in best or len(e.description or "") > len(best[key].description or ""):
                best[key] = e
    kept = {id(e) for e in best.values()}
    return [e for e in events if id(e) in kept or not (
        e.source.source_id in homes and not e.all_day and is_masses(e.title))]


def set_mass_hours(ev: Event, masses: dict | None) -> None:
    """The event from its first Mass to its last; hours that come from the timetable are listed in its text. One set at
    a cancelled Mass's hour, with no other known, goes back to having none."""
    if not is_masses(ev.title) or (ev.last_day - ev.day).days >= MAX_DAYS:
        return
    second_day(ev)
    day, last, text = ev.day, ev.last_day, ev.description or ""
    hours, standing = mass_hours(text, day, masses)
    if hours:
        def at(d: date, hm: str) -> datetime:
            return datetime(d.year, d.month, d.day, int(hm[:2]), int(hm[3:]), tzinfo=TZ)
        ev.start, ev.end, ev.all_day = at(day, hours[0]), at(last, hours[-1]), False
        if ev.end <= ev.start:
            ev.end = None
        if standing:
            line = ", ".join(h.lstrip("0") for h in hours)
            ev.description = f"Msze święte: {line} (według stałego porządku ze strony parafii)." + (f"\n\n{text}" if text else "")
    elif not ev.all_day and f"{ev.start.astimezone(TZ):%H:%M}" in _cancelled(_sentences(text)):
        ev.start = datetime(day.year, day.month, day.day, tzinfo=TZ)
        ev.end, ev.all_day = None, True


def without_cancelled(text: str | None) -> str:
    """The text without "nie będzie Mszy św. o godz. 20:00", for reading an hour from it (timeinfer.py)."""
    if not text or not _NEGATED.search(text):
        return text or ""
    return "\n".join(_NEGATED.sub(" ", s) for s in _sentences(text))
