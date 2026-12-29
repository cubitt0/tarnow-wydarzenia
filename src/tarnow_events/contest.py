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


def open_ended(e: Event) -> bool:
    """Its text names no last day of entries: e.end is our guess (assume_end), never told as a deadline."""
    return bool((e.contest or {}).get("nd"))


def close(e: Event, last: date) -> None:
    """A contest that names no last day of entries, shown to `last`."""
    e.end = datetime.combine(last, time() if e.all_day else time(23, 59), TZ)
    e.contest = {**(e.contest or {}), "nd": 1}


def assume_end(e: Event) -> None:
    """A contest with no last day of entries was over the day after it was posted, its page saying entries closed on the
    day it was announced (29.12.2026). Shown for OPEN_DAYS, "termin niepodany" in place of a deadline."""
    if not is_contest(e) or e.end is not None:
        return
    # The AI may name the day among the contest's dates and leave `end` out.
    days = [d[:10] for d, what, *_ in (e.contest or {}).get("tl") or [] if len(d) >= 10 and _LAST_DAY.search(what)]
    if days and (last := date.fromisoformat(min(days))) >= e.start.astimezone(TZ).date():
        e.end = datetime.combine(last, time() if e.all_day else time(23, 59), TZ)
    else:
        close(e, e.start.astimezone(TZ).date() + timedelta(days=OPEN_DAYS))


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
    if not link:
        return [words]
    ig = want is _IG
    if words.strip() == (own[0] if own else None):  # the words were only the link
        words = "profil na Instagramie" if ig else "profil na Facebooku"
    caption = ("Skomentuj" if icon == "chat" else "Na Instagramie" if ig
               else "Otwórz post" if _POST.search(link) else "Na Facebooku")
    return [words, link, caption]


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
        if last and not any(d == last for d, _ in points):  # a final at 16:00 that day is no deadline
            points.append([last, "koniec zgłoszeń"])
        # No date before the deadline in the text: the day it was announced (its start, a post's publication day) opens
        # the timeline (user, 21.12.2026: the city's town-hall contest showed its deadline alone).
        first = e.start.astimezone(TZ).date().isoformat()
        if first < last and not any(d[:10] < last for d, _ in points) if last else not any(d[:10] <= first for d, _ in points):
            points.append([first, "ogłoszenie"])
        mine = {r.source_id for r in e.all_sources()}
        out = []
        for d, what in sorted(points, key=lambda p: _sort_key(p[0]))[:MAX_DATES]:
            uid = None
            if len(d) >= 10 and d != last:  # the last day of entries is no event of its own
                day = date.fromisoformat(d[:10])
                hits = [o for o in by_day.get(day, []) if mine & {r.source_id for r in o.all_sources()} and o.uid]
                uid = hits[0].uid if len(hits) == 1 else None
            out.append([d, what, uid, int(d == last)])
        c["tl"] = out
        if c.get("how"):
            c["how"] = [[h[0], *social(e, h[0], h[1])] for h in c["how"]]
        e.contest = c
