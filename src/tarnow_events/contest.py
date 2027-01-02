"""Contests one enters (categorize.CONTESTS) as the calendar and the event pages show them (user's design, 21.12.2026):
the timeline in place of "Kiedy" (its dates, the last day of entries among them, a final or gala of its own linked),
and the prize box: what there is to win, how to enter (an e-mail or phone becomes a link, as in descriptions) and a
few facts. From what the AI read (ai.EVENT_SCHEMA "konkurs"), only what the text says.

Event.contest: {"pr": prize, "prd": one line about it, "pl": [[place, prize]], "tl": [[day, what, uid, deadline]],
"task", "how": [[icon, words, link?, caption?]], "rules": [label, url], "fa": {"value", "count", "pick", "cats", "limit", "fund"}}.
A comment, like or Instagram way to enter links the post it is under (finish(): link and the tile's caption).
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from urllib.parse import urljoin

from unidecode import unidecode

from .categorize import CONTESTS, is_contest
from .models import TZ, Event

# How one enters → its tile's icon (Material Symbols; also in the pages' icon font, kalendarz.html and seo.py).
HOW_ICONS = {"formularz": "edit_note", "email": "mail", "telefon": "call", "sms": "sms", "komentarz": "chat",
             "facebook": "thumb_up", "instagram": "photo_camera", "osobiscie": "storefront", "antena": "radio",
             "poczta": "mail", "strona": "link", "inne": "assignment"}
# Ways to enter done on a post (user, 21.12.2026: they open the post in a new tab, as an e-mail or phone tile writes or calls).
_FB = re.compile(r"^https?://([a-z0-9-]+\.)?(facebook|fb)\.com/", re.I)
_IG = re.compile(r"^https?://([a-z0-9-]+\.)?instagram\.com/", re.I)
_SOCIAL = {"chat": _FB, "thumb_up": _FB, "photo_camera": _IG}
_POST = re.compile(r"/posts/|/permalink|story_fbid|/videos?/|/photos?/|/reel/|/p/")
_DAY = re.compile(r"^\d{4}-\d{2}(?:-\d{2}(?:T\d{2}:\d{2})?)?$")
MAX_DATES, MAX_HOW, MAX_PLACES = 6, 4, 6
_LAST_DAY = re.compile(r"(?i)koniec|zgłosze|termin|losowani|wynik")
OPEN_DAYS = 14  # how long a contest that names no last day of entries is shown, from the day it was posted
FIRST_COME_DAYS = 2  # one whose prize goes to whoever is first: gone within hours, as a rule (owner, 29.12.2026)


def _s(value, n: int) -> str | None:
    """One line of the AI's words, cut between words at n characters; None when empty."""
    if not isinstance(value, str):
        return None
    t = re.sub(r"\s+", " ", value).strip(" .;,")
    if not t or t.lower() in ("null", "brak", "none", "-"):
        return None
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def _rules(url, page: str | None) -> list[str] | None:
    if not isinstance(url, str) or not url.strip():
        return None
    u = urljoin(page or "", url.strip())
    if not u.startswith(("http://", "https://")):
        return None
    ext = re.search(r"\.(pdf|docx?|odt)(?:$|\?)", u, re.I)
    return [f"Regulamin ({ext[1].upper() if ext[1].lower() == 'pdf' else '.' + ext[1].lower()})" if ext else "Regulamin", u]


def read(k: dict | None, page: str | None = None) -> dict | None:
    """The AI's "konkurs" object as Event.contest (without the timeline's deadline and links: finish()). None without
    a prize: the box would have nothing to say."""
    if not isinstance(k, dict) or not (pr := _s(k.get("prize"), 80)):
        return None
    out: dict = {"pr": pr}
    if prd := _s(k.get("prize_detail"), 120):
        out["prd"] = prd
    pl = [[a, b] for p in (k.get("places") or [])[:MAX_PLACES] if isinstance(p, dict)
          and (a := _s(p.get("place"), 16)) and (b := _s(p.get("prize"), 40))]
    if pl:
        out["pl"] = pl
    tl = [[d, w] for x in (k.get("dates") or [])[:MAX_DATES * 2] if isinstance(x, dict)
          and isinstance(d := x.get("date"), str) and _DAY.match(d.strip()) and (w := _s(x.get("what"), 60))]
    if tl:
        out["tl"] = [[d.strip(), w] for d, w in tl]
    if task := _s(k.get("task"), 160):
        out["task"] = task
    how = [[HOW_ICONS.get(str(h.get("kind")), "assignment"), t] for h in (k.get("how") or [])[:MAX_HOW]
           if isinstance(h, dict) and (t := _s(h.get("text"), 90))]
    if how:
        out["how"] = how
    if rules := _rules(k.get("rules_url"), page):
        out["rules"] = rules
    fa = {key: v for key, src, n in (("value", "value", 60), ("count", "count", 60), ("pick", "winner", 60),
                                     ("cats", "categories", 120), ("limit", "limit", 80), ("fund", "sponsor", 80))
          if (v := _s(k.get(src), n))}
    if fa:
        out["fa"] = fa
    return out


def _sort_key(d: str) -> str:
    return d if len(d) > 7 else d + "-32"  # a month ("2027-01") after its days


# "do końca tego tygodnia", "do niedzieli", "do jutra": a last day told from the day the text came out.
_WEEK = ("poniedzialku", "wtorku", "srody", "czwartku", "piatku", "soboty", "niedzieli")
_MONTHS = ("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "wrzesnia", "pazdziernika", "listopada", "grudnia")
_REL = re.compile(rf"\bdo\s+(?:konca\s+(?P<which>\w+ego\s+)?(?P<span>tygodnia|weekendu|miesiaca|roku|{'|'.join(_MONTHS)})"
                  rf"|(?:(?:najblizsz|t)\w+\s+)?(?P<day>{'|'.join(_WEEK)})|(?P<near>jutra|dzis|dzisiaj))\b")
# "do 30 listopada 2026 r.", "do dnia 30.11.2026", "do piątku, 8 stycznia"
_ABS = re.compile(rf"\bdo\s+(?:(?:{'|'.join(_WEEK)})\W{{1,3}})?(?:dnia\s+)?(?P<d>\d{{1,2}})(?:\.\s?(?P<m>0?[1-9]|1[0-2])(?!\d)"
                  rf"|\.?\s*(?P<name>{'|'.join(_MONTHS)}))(?:\.?\s?(?P<y>20\d\d))?")
_ENTRY = re.compile(r"odpowied|zglos|zglasz|czeka|koment|konkurs|zabaw|udzial|glos|czas|trwa|prac[ey]|nadsyl|wysyl|przysyl|typ(?:y|ow|uj)|termin|losow|losuj|wynik|graj")
_NOT_ENTRY = re.compile(r"realiz|wykorzyst|wazn|odbior|odebr|odbier|promocj|rabat|otwart|czynn|wystaw|zamow|menu|dostaw|dowoz")
MAX_AHEAD = 92  # a last day told like this is near; further it is something else's


def said_end(text: str | None, day: date) -> date | None:
    """The last day of entries a contest's text of `day` gives, as a date or by words alone. "Czekamy do końca tego tygodnia" of
    Thursday 24.12 is Sunday 27.12; the AI left it out and the contest was shown for two weeks (29.12.2026). Only from
    a sentence about entering: a voucher "do wykorzystania do końca roku" and "od poniedziałku do piątku" say no deadline."""
    for s in re.split(r"(?<=[.!?])\s+|\n+", unidecode(text or "").lower()):
        if _NOT_ENTRY.search(s) or not _ENTRY.search(s) and len(s) > 40:
            continue
        for m in _ABS.finditer(s):
            month = int(m["m"]) if m["m"] else _MONTHS.index(m["name"]) + 1
            for year in [int(m["y"])] if m["y"] else [day.year, day.year + 1]:
                try:
                    last = date(year, month, int(m["d"]))
                except ValueError:
                    continue
                if m["y"] or 0 <= (last - day).days <= MAX_AHEAD:  # with its year it may be over: closed
                    return last
        for m in _REL.finditer(s):
            if re.search(r"\bod\s+\w+\s+$", s[:m.start()]):
                continue
            later = bool(re.match(r"przyszl|nastepn|kolejn", m["which"] or ""))
            if m["near"]:
                last = day + timedelta(days=m["near"] == "jutra")
            elif m["day"]:
                last = day + timedelta(days=(_WEEK.index(m["day"]) - day.weekday()) % 7 or 7)
            elif m["span"] in ("tygodnia", "weekendu"):
                last = day + timedelta(days=6 - day.weekday() + 7 * later)
            elif m["span"] == "roku":
                last = date(day.year + later, 12, 31)
            else:
                month = _MONTHS.index(m["span"]) + 1 if m["span"] != "miesiaca" else (day.month + later - 1) % 12 + 1
                year = day.year + (month < day.month)
                last = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
            if 0 <= (last - day).days <= MAX_AHEAD:
                return last
    return None


# "Szkolny konkurs na…", "konkurs szkolny": one school's own, its pupils only (the AI is told to leave them out, and
# let ZSEO's "Najlepszy Polonista" through, 29.12.2026). Not "międzyszkolny", nor one open to others too.
_SCHOOL = re.compile(r"\bszkoln(?:y|ym|ego|emu)\s+(?:\w+\s+){0,2}?konkurs|\bkonkurs(?:u|ie|em|owi)?\s+szkoln(?:y|ym|ego|emu)\b")
_OPEN = re.compile(r"miedzyszkoln|mieszkanc|innych szkol|spoza szkol|osmoklas|szkol podstawowych|charakter otwart|otwart\w+ dla")
# "Akcja została zakończona, wszystkie bilety zostały już rozdane"; not "konkurs zostanie rozstrzygnięty 5 stycznia"
_OVER = re.compile(r"\b(?:akcja|konkurs|zabawa|rozdanie)\s+(?:(?!zostan|bedzie|beda)\w+\s+){0,2}(?:zakonczon|rozstrzygniet)(?:y|a|e)\b(?!\s+(?:zostan|bedzie))"
                   r"|\bwszystkie\s+(?:\w+\s+){0,2}(?:zostaly\s+)?(?:juz\s+)?rozdane\b|\bbilety\s+(?:zostaly\s+)?(?:juz\s+)?rozdane\b")


def over(text: str | None) -> bool:
    """A contest's text says it has ended: "[ROZDANIE ZAKOŃCZONE]", "BILETY ROZDANE"."""
    return bool(_OVER.search(" ".join(unidecode(text or "").lower().split())))


# "Zagłosuj na ulubioną dekorację" for "tytuł najpiękniejszej dekoracji": readers only vote, a town's decoration wins
_VOTE = re.compile(r"\b(?:za|od)?glosuj|\bglosowani|\bplebiscyt|\boddaj\w*\s+glos")
_ONLY_A_TITLE = re.compile(r"(?:tytul|miano|wyroznieni|uznani|satysfakcj|brak)\w*\b")
_COLLECTION = re.compile(r"\bzbiork\w*|\bsiepomaga|\bwplat\w*\s+na\b|\bcharytatywn")
_TO_WIN = re.compile(r"\bkonkurs|\bwygra|\blosowan|\blosuj|\bnagrod")


def nothing_to_win(e: Event) -> bool:
    """A poll whose winner is none of its voters, or a collection of money, taken for a contest (30.12.2026)."""
    c = {k: unidecode(str((e.contest or {}).get(k) or "")).lower() for k in ("pr", "task")}
    title = unidecode(e.title).lower()
    if _VOTE.search(f"{title} {c['task']}") and _ONLY_A_TITLE.match(c["pr"]):
        return True
    return bool(_COLLECTION.search(f"{title} {c['task']}") and not _TO_WIN.search(f"{title} {c['task']} {c['pr']}"))


_RESULTS = re.compile(r"\bwynik|\brozstrzygni|\bwybor zwyciez|\bogloszenie zwyciez")


def end_by_results(e: Event) -> None:
    """Nobody enters once the winners are known: a contest with its results on 30.12 was shown as open to 10.01."""
    days = {d[:10] for d, what, *_ in (e.contest or {}).get("tl") or [] if len(d) >= 10 and _RESULTS.search(unidecode(what).lower())}
    if len(days) != 1 or e.end is None:
        return
    last = date.fromisoformat(days.pop())
    if e.start.astimezone(TZ).date() <= last < deadline(e):
        e.contest = {k: v for k, v in e.contest.items() if k != "nd"}
        _ends(e, last)


def not_to_enter(e: Event) -> str | None:
    """Why nobody reading can enter this contest, by its own texts: "contest_school" (one school's pupils only),
    "contest_none" (nothing to win) or "contest_over" (its text says it has ended); None for a contest open to enter."""
    if nothing_to_win(e):
        return "contest_none"
    t = " ".join(unidecode("\n".join([e.title, e.description or "", *(x[2] for x in e.source_texts)])).lower().split())
    if _SCHOOL.search(t) and not _OPEN.search(t):
        return "contest_school"
    return "contest_over" if (e.contest or {}).get("over") or over(t) else None


def open_ended(e: Event) -> bool:
    """Its text names no last day of entries: e.end is our guess (assume_end), never told as a deadline."""
    return bool((e.contest or {}).get("nd"))


def close(e: Event, last: date) -> None:
    """A contest that names no last day of entries, shown to `last`."""
    e.end = datetime.combine(last, time() if e.all_day else time(23, 59), TZ)
    e.contest = {**(e.contest or {}), "nd": 1}


def _ends(e: Event, last: date, today: date | None = None) -> None:
    e.end = datetime.combine(last, time() if e.all_day else time(23, 59), TZ)
    if e.start > e.end:  # closed before the day we read of it, or its first day is the show's: one enters it already now
        # (a carollers' review of 24.01, entries to 11.01, was listed on 11.01 alone, the last day to enter, 2.1.2027)
        e.start = datetime.combine(min(last, today or datetime.now(TZ).date()), time(), TZ)
        e.contest = {**(e.contest or {}), "ua": 1}  # the day it was announced is not known: none is told (finish)


def end_from_page(e: Event, text: str | None) -> bool:
    """A contest with a guessed end gets the last day its own page gives. A school's news named no day and linked TCK's
    page, "do 30 listopada 2026 r.": a contest closed for a month was shown as just announced (29.12.2026)."""
    if not (is_contest(e) and open_ended(e)):
        return False
    if over(text):  # the portal wrote it into the article days later
        e.contest = {**e.contest, "over": 1}  # left out by the pipeline (not_to_enter)
    if not (last := said_end(text, e.start.astimezone(TZ).date())):
        return False
    e.contest = {k: v for k, v in e.contest.items() if k != "nd"} or None
    _ends(e, last)
    return True


_DOES = r"(?:\w+\s+){0,3}?(?:s?komentuj|napisz|zadzwoni|dodzwoni|odpowie|odpisz|zglosz?|wysl|przysl|przyjd|pojawi|odgadn|poda)"
_FIRST_COME = re.compile(rf"\bkto pierwszy\W+ten lepszy|\bjako pierws\w+\s+{_DOES}"
                         rf"|\bpierwsz\w+\s+(?:\w+\s+){{0,2}}osob\w*\W+ktor\w+\s+{_DOES}")


def first_come(e: Event) -> bool:
    """The prize goes to whoever is first: "Kto pierwszy, ten lepszy!", "osoba, która jako pierwsza skomentuje post"."""
    words = [e.title, e.description or "", str((e.contest or {}).get("task") or ""), *(x[2] or "" for x in e.source_texts)]
    return bool(_FIRST_COME.search(" ".join(unidecode("\n".join(words)).lower().split())))


def assume_end(e: Event) -> None:
    """A contest with no last day of entries was over the day after it was posted, its page saying entries closed on the
    day it was announced (29.12.2026). Shown for OPEN_DAYS (FIRST_COME_DAYS when the first to enter wins), "termin niepodany" in place of a deadline."""
    if not is_contest(e) or e.end is not None:
        return
    # The AI may name the day among the contest's dates and leave `end` out.
    days = [d[:10] for d, what, *_ in (e.contest or {}).get("tl") or [] if len(d) >= 10 and _LAST_DAY.search(what)]
    first = e.start.astimezone(TZ).date()
    last = date.fromisoformat(min(days)) if days else None
    if last is None or last < first:
        last = said_end(e.description, first)
    if last:
        _ends(e, last)
    else:
        close(e, first + timedelta(days=FIRST_COME_DAYS if first_come(e) else OPEN_DAYS))


def deadline(e: Event) -> date:
    """A contest's last day of entries: its end (an all-day end is the last day itself), else its only day."""
    return (e.end or e.start).astimezone(TZ).date()


def social(e: Event, icon: str, words: str) -> list[str]:
    """A way to enter on Facebook or Instagram: [words, link, caption] with the post (the contest's source there, or
    the link the words are), or [words] when the contest came from elsewhere."""
    want = _SOCIAL.get(icon)
    if not want:
        return [words]
    own = re.search(r"https?://\S+", words)
    link = own[0] if own and want.match(own[0]) else next((r.url for r in e.all_sources() if want.match(r.url or "")), None)
    ig = want is _IG
    if not link and ig and (name := re.fullmatch(r"@([\w.]{2,30})", words.strip(), re.A)):  # the profile the words name
        link = f"https://www.instagram.com/{name[1]}/"
    if not link:
        return [words]
    if words.strip() == (own[0] if own else None):  # the words were only the link
        words = "profil na Instagramie" if ig else "profil na Facebooku"
    caption = ("Skomentuj" if icon == "chat" else "Na Instagramie" if ig
               else "Otwórz post" if _POST.search(link) else "Na Facebooku")
    return [words, link, caption]


_CLOSES = re.compile(r"\b(koniec|termin|ostatni dzien)\b.*\b(zglosz|nadsyl|przyjm|nabor|zapis|sklad)|^zgloszenia do\b")


def _closes(d: str, what: str, last: str | None) -> bool:
    """This date of the timeline is the last day of entries, given with its hour ("do 11 stycznia do godz. 15:00")."""
    return bool(last) and len(d) > 10 and d[:10] == last and bool(_CLOSES.search(unidecode(what).lower()))


def finish(events: list[Event]) -> None:
    """Every contest's timeline as both pages draw it: its dates in order, the last day of entries marked (added when
    the text named none), at most MAX_DATES; a date of its own on which the same source reports an event (the final in
    the radio's courtyard, the laureates' gala) links that event by its UID."""
    by_day: dict[date, list[Event]] = defaultdict(list)
    for o in events:
        if not is_contest(o):
            by_day[o.day].append(o)
    for e in events:
        if not is_contest(e):
            continue
        c = dict(e.contest or {})
        last = None if open_ended(e) else deadline(e).isoformat()
        points = [list(p[:2]) for p in c.get("tl") or []]
        if any(_closes(d, what, last) for d, what in points):  # the deadline stood twice, with its hour and without (2.1.2027)
            points = [p for p in points if p != [last, "koniec zgłoszeń"]]
        elif last and not any(d == last for d, _ in points):  # a final at 16:00 that day is no deadline
            points.append([last, "koniec zgłoszeń"])
        # No date before the deadline in the text: the day it was announced (its start, a post's publication day) opens
        # the timeline (user, 21.12.2026: the city's town-hall contest showed its deadline alone).
        first = e.start.astimezone(TZ).date().isoformat()
        if c.get("ua"):
            pass
        elif first < last and not any(d[:10] < last for d, _ in points) if last else not any(d[:10] <= first for d, _ in points):
            points.append([first, "ogłoszenie"])
        mine = {r.source_id for r in e.all_sources()}
        out = []
        for d, what in sorted(points, key=lambda p: _sort_key(p[0]))[:MAX_DATES]:
            uid, closes = None, d == last or _closes(d, what, last)
            if len(d) >= 10 and not closes and what != "ogłoszenie":  # neither the last day of entries nor its announcement is an event
                day = date.fromisoformat(d[:10])
                hits = [o for o in by_day.get(day, []) if mine & {r.source_id for r in o.all_sources()} and o.uid]
                uid = hits[0].uid if len(hits) == 1 else None
            out.append([d, what, uid, int(closes)])
        c["tl"] = out
        if c.get("how"):
            c["how"] = [[h[0], *social(e, h[0], h[1])] for h in c["how"]]
        e.contest = c
