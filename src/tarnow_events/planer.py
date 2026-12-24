""""Co robić?", the planner: a few questions, one at a time, and a plan from the calendar's events (web/planer.js).

The questions run in the browser on the calendar's data (data.js). Here the site gets:

- planer.js / planer.css next to the pages, the share poster's light colours baked into the script;
- /co-robic/ pages for search engines and shared links: the start, the four times (dzis, jutro, weekend, tydzien),
  each time × each mood (/co-robic/weekend/muzyka/) and the occasions that are near (/co-robic/swieta/). Each is a plain
  list of what is on, and opens the planner with those answers; a combination with nothing on today is noindex;
- 404.html opening the planner for every other /co-robic/… address (more answers, pinned dates: weekend-2026-12-19);
- the sitemap entries of the indexed pages, and the planner's icons in every page's icon font.

The times, moods and occasions repeat planer.js's (windows(), MOODS, OCCASIONS): keep them in step.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from .categorize import is_contest
from .models import CATEGORIES, TZ, Event
from .prices import shown_price
from .series import is_long

WEB = Path(__file__).parent / "web"
ROOT = "co-robic"
# Every Material Symbols name planer.js draws (tests/test_planer.py checks the script against it).
ICONS = {
    "ac_unit", "accessible", "all_inclusive", "arrow_back", "arrow_forward", "backpack", "beach_access", "bedtime", "bloodtype",
    "calendar_month", "card_membership", "celebration", "chair", "check", "chevron_right", "child_care", "church", "close",
    "confirmation_number", "content_copy", "date_range", "diamond", "directions_car", "directions_run", "diversity_1",
    "do_not_disturb_on", "download", "egg", "elderly", "electric_bolt", "event", "expand_more", "family_restroom", "fast_forward",
    "favorite", "festival", "flag", "forest", "forum", "groups", "hiking", "ios_share", "local_fire_department", "local_florist",
    "location_city", "location_on", "movie", "museum", "music_note", "my_location", "nightlife", "palette", "park", "payments",
    "person", "piano", "pin_drop", "queue_music", "quiz", "redeem", "restart_alt", "school", "shuffle", "skateboarding",
    "sports", "sports_soccer", "stadium", "star", "stroller", "theater_comedy", "today", "toys", "wb_sunny", "wb_twilight",
    "weekend", "woman", "work",
}
# The navbar's button: a poster column (design/planer, "słup ogłoszeniowy"), drawn like Material Symbols Rounded.
SLUP_SVG = ('<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true"><path d="M12 2.2v1.6"/><path d="M6.2 8.2c0-2.6 2.6-4.3 5.8-4.3s5.8 1.7 5.8 4.3z"/>'
            '<path d="M7.6 8.2v12.6M16.4 8.2v12.6"/><path d="M5.4 21h13.2"/><rect x="10" y="11.2" width="4" height="5.2" rx=".6" stroke-width="1.7"/></svg>')

# key → (category, the mood as a heading); planer.js MOODS
MOODS = {
    "muzyka": "koncerty", "scena": "teatr", "film": "kino", "sztuka": "wystawy", "jarmarki": "festiwale", "ruch": "sport",
    "wiedza": "spotkania", "klub": "imprezy", "za-miasto": "wycieczki", "kursy": "kursy", "dla-dzieci": "dzieci",
    "uroczystosci": "uroczystosci",
}
WHEN = {"dzis": "dziś", "jutro": "jutro", "weekend": "w weekend", "tydzien": "w tym tygodniu"}
DAYS = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
DAYS_SHORT = ["pn", "wt", "śr", "cz", "pt", "sb", "nd"]
MONTHS = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października",
          "listopada", "grudnia"]


def easter(y: int) -> date:
    """Easter Sunday (Meeus/Jones/Butcher), as planer.js easter()."""
    a, b, c = y % 19, y // 100, y % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    return date(y, (h + l_ - 7 * m + 114) // 31, (h + l_ - 7 * m + 114) % 31 + 1)


def _at(d: date, hour: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hour, tzinfo=TZ)


# key → (label, year → [from, to)); planer.js OCCASIONS
OCCASIONS = {
    "nowy-rok": ("Nowy Rok", lambda y: (_at(date(y, 1, 1)), _at(date(y, 1, 2)))),
    "trzech-kroli": ("Trzech Króli", lambda y: (_at(date(y, 1, 6)), _at(date(y, 1, 7)))),
    "dzien-babci": ("Dzień Babci i Dziadka", lambda y: (_at(date(y, 1, 21)), _at(date(y, 1, 23)))),
    "walentynki": ("Walentynki", lambda y: (_at(date(y, 2, 14)), _at(date(y, 2, 15)))),
    "dzien-kobiet": ("Dzień Kobiet", lambda y: (_at(date(y, 3, 8)), _at(date(y, 3, 9)))),
    "wielkanoc": ("Wielkanoc", lambda y: (_at(easter(y) - timedelta(1)), _at(easter(y) + timedelta(2)))),
    "majowka": ("Majówka", lambda y: (_at(date(y, 5, 1)), _at(date(y, 5, 4)))),
    "dzien-matki": ("Dzień Matki", lambda y: (_at(date(y, 5, 26)), _at(date(y, 5, 27)))),
    "dzien-dziecka": ("Dzień Dziecka", lambda y: (_at(date(y, 6, 1)), _at(date(y, 6, 2)))),
    "boze-cialo": ("Boże Ciało", lambda y: (_at(easter(y) + timedelta(60)), _at(easter(y) + timedelta(64)))),
    "noc-swietojanska": ("Noc świętojańska", lambda y: (_at(date(y, 6, 23), 16), _at(date(y, 6, 25)))),
    "15-sierpnia": ("15 sierpnia", lambda y: (_at(date(y, 8, 15)), _at(date(y, 8, 16)))),
    "halloween": ("Halloween", lambda y: (_at(date(y, 10, 31), 16), _at(date(y, 11, 1), 6))),
    "wszystkich-swietych": ("Wszystkich Świętych", lambda y: (_at(date(y, 11, 1)), _at(date(y, 11, 3)))),
    "11-listopada": ("Święto Niepodległości", lambda y: (_at(date(y, 11, 11)), _at(date(y, 11, 12)))),
    "andrzejki": ("Andrzejki", lambda y: (_at(date(y, 11, 29), 16), _at(date(y, 11, 30), 6))),
    "mikolajki": ("Mikołajki", lambda y: (_at(date(y, 12, 6)), _at(date(y, 12, 7)))),
    "swieta": ("W święta", lambda y: (_at(date(y, 12, 24)), _at(date(y, 12, 27)))),
    "sylwester": ("Sylwester", lambda y: (_at(date(y, 12, 31), 16), _at(date(y + 1, 1, 1), 6))),
}


def windows(now: datetime) -> dict[str, tuple[datetime, datetime]]:
    """The four times of "Kiedy?" (planer.js windows()), from now."""
    now = now.astimezone(TZ)
    t0 = now.date()
    dow = now.weekday()  # Monday 0
    if dow >= 5:
        weekend = (now, _at(t0 + timedelta(7 - dow)))
    else:
        sat = t0 + timedelta(5 - dow)
        weekend = (max(now, _at(t0, 17)) if dow == 4 else _at(sat), _at(sat + timedelta(2)))
    return {"dzis": (now, _at(t0 + timedelta(1))), "jutro": (_at(t0 + timedelta(1)), _at(t0 + timedelta(2))),
            "weekend": weekend, "tydzien": (now, _at(t0 + timedelta(7)))}


def occasions(now: datetime) -> dict[str, tuple[str, datetime, datetime]]:
    """The occasions "Kiedy?" offers now: from 10 days before until they are over (planer.js occasions(), the fixed ones)."""
    out = {}
    for key, (label, span) in OCCASIONS.items():
        for y in (now.year - 1, now.year, now.year + 1):
            a, b = span(y)
            if b > now and a - now < timedelta(days=10):
                out[key] = (label, max(a, now), b)
    return out


def _end(e: Event) -> datetime:
    return e.end or e.start + timedelta(hours=2)


def _film(title: str) -> str:
    return re.sub(r"\s+(2D|3D|dubbing|napisy|ATMOS).*$", "", re.sub(r"\s*[-–(].*$", "", title), flags=re.I).strip()


def _plural(n: int, one: str, few: str, many: str) -> str:
    return one if n == 1 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def _version(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def with_icons(html: str) -> str:
    """The page's Material Symbols font with the planner's icons too (Google Fonts wants the names sorted)."""
    def merged(m: re.Match) -> str:
        return m.group(1) + ",".join(sorted(set(m.group(2).split(",")) | ICONS))
    return re.sub(r"(icon_names=)([a-z0-9_,]+)", merged, html, count=1)


def write_assets(out: Path) -> dict[str, str]:
    """planer.js and planer.css next to the pages; returns their versioned addresses (the browser keeps .js for hours)."""
    from .seo import _tokens  # the calendar's colour tokens
    tokens = _tokens()
    light = tokens[tokens.index(":root{") + 6:tokens.index("}", tokens.index(":root{"))]
    light = " ".join(line.strip() for line in re.sub(r"/\*.*?\*/", "", light, flags=re.S).splitlines() if line.strip())
    js = (WEB / "planer.js").read_text(encoding="utf-8").replace('"/*POSTER-TOKENS*/"', json.dumps(light.rstrip(";")), 1)
    css = (WEB / "planer.css").read_text(encoding="utf-8")
    (out / "planer.js").write_text(js, encoding="utf-8")
    (out / "planer.css").write_text(css, encoding="utf-8")
    return {"js": f"planer.js?v={_version(js)}", "css": f"planer.css?v={_version(css)}"}


def calendar_page(page: str, assets: dict[str, str]) -> str:
    """The calendar with the planner: its button is in the template; here the versioned files and the icons."""
    page = page.replace('href="planer.css"', f'href="{assets["css"]}"', 1).replace('src="planer.js"', f'src="{assets["js"]}"', 1)
    return with_icons(page)


# Until the planner is drawn (the calendar's data is ~2 MB), a page that opens it shows the paper and the poster column,
# not its list for search engines underneath, also while the planner grows over it (it covers the page until it closes).
# Only with scripts on; if the planner never comes, the list after 10 s.
_SLUP_MASK = ("data:image/svg+xml," + SLUP_SVG.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
              .replace('stroke="currentColor"', 'stroke="black"').replace('"', "'")
              .replace("<", "%3C").replace(">", "%3E").replace("#", "%23"))
LOADING_CSS = ("html.pl-boot body>*:not([class^='pl-']){visibility:hidden}"
               "html.pl-boot::after{content:'';position:fixed;left:50%;top:50%;width:56px;height:56px;margin:-28px;background:var(--on-surface);"
               f'-webkit-mask:url("{_SLUP_MASK}") center/contain no-repeat;mask:url("{_SLUP_MASK}") center/contain no-repeat;'
               "opacity:.2;animation:pl-boot 1.1s ease-in-out infinite alternate}"
               "@keyframes pl-boot{to{opacity:.55;transform:scale(1.06)}}"
               "@media (prefers-reduced-motion:reduce){html.pl-boot::after{animation:none;opacity:.4}}"
               "html.pl-boot.pl-on::after{animation:none}")
LOADING_JS = 'const h = document.documentElement; h.classList.add("pl-boot"); setTimeout(() => h.classList.contains("pl-on") || h.classList.remove("pl-boot"), 10000);'


# First thing in the head of a /co-robic/ page: the planner's address is noted (or the one 404.html passed on, ?d=),
# and the page becomes the calendar's own address, so the calendar under the planner works as it does at "/" and
# closing the planner just shows it. planer.js puts the planner's address back.
HEAD_JS = ('(() => { const d = new URLSearchParams(location.search).get("d") || "";'
           ' window.PLANER_PATH = d.startsWith("/co-robic/") ? d : location.pathname; history.replaceState(null, "", "/"); })();')
# src="data.js", href="favicon.ico": absolute, since the page is not at the root (resolved before the script above runs)
_RELATIVE = re.compile(r'\b(src|href)="(?![#/$]|[a-z][a-z0-9+.-]*:)([^"]+)"')


def on_calendar(calendar: str, url: str, title: str, desc: str, listing: str, noindex: bool) -> str:
    """A /co-robic/ page: the calendar (index.html as built) with the planner opening over it, its own title, description
    and address, and its list for search engines where the calendar has its own (hidden once scripts run)."""
    t, d, u = escape(title), escape(desc, quote=True), escape(url, quote=True)
    page = calendar.replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n<script>{HEAD_JS}</script>\n'
                            f'<style>{LOADING_CSS}</style><script>{LOADING_JS}</script>', 1)
    page = re.sub(r"<title>.*?</title>", f"<title>{t}</title>", page, count=1, flags=re.S)
    for attr, value in (('name="description"', d), ('property="og:title"', t), ('property="og:description"', d),
                        ('property="og:url"', u), ('name="twitter:title"', t), ('name="twitter:description"', d)):
        page = re.sub(rf'<meta {attr} content="[^"]*">', f'<meta {attr} content="{value}">', page, count=1)
    canon = '<meta name="robots" content="noindex">' if noindex else f'<link rel="canonical" href="{u}">'
    page = re.sub(r'<link rel="canonical" href="[^"]*">', canon, page, count=1)
    page = re.sub(r'<section class="static-list".*?</section>',
                  lambda _: f'<section class="static-list" aria-label="{t}">{listing}</section>', page, count=1, flags=re.S)
    return _RELATIVE.sub(lambda m: f'{m.group(1)}="/{m.group(2)}"', page)


def patch_404(out: Path) -> None:
    """A /co-robic/… address no page was written for (more answers, pinned dates): 404.html hands it to /co-robic/,
    which is the calendar with the planner (?d=…), before anything is drawn."""
    f = out / "404.html"
    if not f.exists():
        return
    go = ('<script>if (location.pathname.startsWith("/co-robic/")) { document.documentElement.style.visibility = "hidden";'
          ' location.replace("/co-robic/?d=" + encodeURIComponent(location.pathname)); }</script>')
    f.write_text(f.read_text(encoding="utf-8").replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + go, 1), encoding="utf-8")


def add_to_sitemap(out: Path, urls: list[tuple[str, str, str, str]]) -> None:
    f = out / "sitemap.xml"
    if not f.exists() or not urls:
        return
    lines = "".join(f"<url><loc>{escape(loc)}</loc><lastmod>{mod}</lastmod><changefreq>{freq}</changefreq><priority>{prio}</priority></url>\n"
                    for loc, mod, freq, prio in urls)
    f.write_text(f.read_text(encoding="utf-8").replace("</urlset>", lines + "</urlset>", 1), encoding="utf-8")


PAGE_CSS = """<style>
.plp-intro{max-width:70ch;color:var(--on-surface-var);margin:0 0 18px}
.plp-start{display:inline-flex;align-items:center;gap:8px;height:48px;padding:0 22px;border-radius:24px;background:var(--on-surface);color:var(--surface);
  font-weight:700;text-decoration:none;margin:0 0 26px}
.plp-moods{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 26px}
.plp-moods a{display:inline-flex;align-items:center;gap:6px;min-height:36px;padding:0 14px;border-radius:18px;border:2px solid var(--on-surface);
  color:var(--on-surface);text-decoration:none;font-weight:650;font-size:14px}
.plp-moods a[aria-current]{background:var(--on-surface);color:var(--surface)}
.plp-list{list-style:none;margin:0 0 28px;padding:0}
.plp-list li{display:grid;grid-template-columns:86px 1fr;gap:12px;padding:10px 0;border-bottom:1px solid var(--outline-var)}
.plp-list time{font-weight:800;font-variant-numeric:tabular-nums}
.plp-list a{font-weight:650;color:var(--on-surface)}
.plp-list small{display:block;color:var(--on-surface-var)}
.plp-day{margin:20px 0 4px;font:750 12.5px/1.2 var(--font);letter-spacing:1.2px;text-transform:uppercase;color:var(--on-surface-var)}
h1.plp-h1{font:900 clamp(40px,8vw,76px)/1.04 var(--font);font-stretch:30%;text-transform:uppercase;margin:8px 0 14px}
</style>"""


def write_pages(out: Path, base: str, events: list[Event], paths: dict[str, str], now: datetime,
                calendar: str) -> list[tuple[str, str, str, str]]:
    """The /co-robic/ pages, each the calendar (index.html as built) with the planner over it; returns the sitemap
    entries of those that list something."""
    from .seo import SITE

    shutil.rmtree(out / ROOT, ignore_errors=True)
    now = now.astimezone(TZ)
    today = now.date().isoformat()
    # A contest is entered, not gone to at a time: no plan lists it.
    live = [e for e in events if not e.cancelled and _end(e) > now and e.uid in paths and not is_contest(e)]
    times = {k: (WHEN[k], a, b) for k, (a, b) in windows(now).items()}
    times |= {k: (label, a, b) for k, (label, a, b) in occasions(now).items()}
    urls: list[tuple[str, str, str, str]] = []

    def listed(a: datetime, b: datetime, mood: str | None) -> list[Event]:
        cat = MOODS.get(mood)
        return sorted((e for e in live if e.start < b and _end(e) > a and (cat is None or cat in e.categories)
                       and (e.in_main or cat == "kino")), key=lambda e: (e.start, e.title))

    def items(evs: list[Event], film: bool, a: datetime) -> str:
        if film:  # one line per film: its showings counted, the first one linked
            by: dict[str, list[Event]] = {}
            for e in evs:
                by.setdefault(_film(e.title).lower(), []).append(e)
            rows = sorted(by.values(), key=len, reverse=True)[:30]
            return '<ul class="plp-list">' + "".join(
                f'<li><time>{len(r)} {_plural(len(r), "seans", "seanse", "seansów")}</time><span><a href="/{paths[r[0].uid]}">{escape(_film(r[0].title))}</a>'
                f'<small>{escape(", ".join(sorted({e.location_line() or "" for e in r} - {""})[:3]))}</small></span></li>' for r in rows) + "</ul>"
        # what began before the time asked about is "Trwa dłużej", not a line under a day already past
        short = [e for e in evs if not is_long(e) and e.start >= a][:40]
        longer = [e for e in evs if is_long(e) or e.start < a][:10]
        html, day = "", None
        for e in short:
            t = e.start.astimezone(TZ)
            if t.date() != day:
                day = t.date()
                html += ('</ul>' if html else "") + f'<h3 class="plp-day">{DAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]}</h3><ul class="plp-list">'
            html += (f'<li><time>{"cały dzień" if e.all_day else f"{t:%H:%M}"}</time><span><a href="/{paths[e.uid]}">{escape(e.title)}</a>'
                     f'<small>{escape(e.location_line() or "")}{" · " + escape(p) if (p := shown_price(e)) else ""}</small></span></li>')
        html += "</ul>" if html else ""
        if longer:
            html += '<h3 class="plp-day">Trwa dłużej</h3><ul class="plp-list">' + "".join(
                f'<li><time>do {_end(e).astimezone(TZ):%d.%m}</time><span><a href="/{paths[e.uid]}">{escape(e.title)}</a>'
                f'<small>{escape(e.location_line() or "")}</small></span></li>' for e in longer) + "</ul>"
        return html

    def write(path: str, title: str, h1: str, intro: str, evs: list[Event], when: str | None, mood: str | None, a: datetime) -> None:
        n = len({_film(e.title).lower() if "kino" in e.categories else e.uid for e in evs})
        moods = "".join(
            f'<a href="/{ROOT}/{when}/{m}/"{" aria-current=page" if m == mood else ""}>{escape(CATEGORIES[c])}</a>'
            for m, c in MOODS.items()) if when else ""
        times_nav = "".join(f'<a href="/{ROOT}/{k}/"{" aria-current=page" if k == when else ""}>{escape(w.capitalize())}</a>'
                            for k, (w, _, _) in times.items())
        body = (f'{PAGE_CSS}<nav class="plp-crumbs" aria-label="Okruszki"><a href="/">Kalendarz</a> › '
                f'<a href="/{ROOT}/">Co robić?</a></nav><h1 class="plp-h1">{escape(h1)}</h1><p class="plp-intro">{escape(intro)}</p>'
                f'<a class="plp-start" href="/{path}">Zaplanuj w kilku pytaniach</a>'
                f'<nav class="plp-moods" aria-label="Kiedy">{times_nav}</nav>'
                + (f'<nav class="plp-moods" aria-label="Na co masz ochotę">{moods}</nav>' if moods else "")
                + (items(evs, mood == "film", a) if evs else '<p class="plp-intro">Na razie nic tu nie ma. Zajrzyj do kalendarza albo wybierz inny dzień.</p>'))
        first = ", ".join(e.title for e in evs[:3] if "kino" not in e.categories)
        desc = (f"{n} {_plural(n, 'propozycja', 'propozycje', 'propozycji')} w Tarnowie i do 50 km" + (f": {first}" if first else "")
                + ". Odpowiedz na kilka pytań i dostaniesz plan.") if n else "Kilka pytań i plan wyjścia z kalendarza wydarzeń Tarnowa."
        html = on_calendar(calendar, f"{base}/{path}", f"{title} | {SITE}", desc[:300], body, noindex=not n and path != f"{ROOT}/")
        f = out / path / "index.html"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(html, encoding="utf-8")
        if n or path == f"{ROOT}/":
            urls.append((f"{base}/{path}", today, "daily", "0.5" if mood else "0.7"))

    week = times["tydzien"]
    write(f"{ROOT}/", "Co robić w Tarnowie? Planer wyjścia", "Co robić w Tarnowie?",
          "Kilka pytań, jedno na ekranie: kiedy, na co masz ochotę, z kim. Na końcu plan z wydarzeń w Tarnowie i do 50 km, "
          "do udostępnienia znajomym.", listed(week[1], week[2], None), None, None, week[1])
    for when, (phrase, a, b) in times.items():
        occasion = when not in WHEN
        h1 = f"Co robić {phrase}?" if not occasion else f"{phrase}: co robić?"
        write(f"{ROOT}/{when}/", f"Co robić w Tarnowie {phrase}?" if not occasion else f"{phrase} w Tarnowie: co robić?", h1,
              f"Wydarzenia w Tarnowie i okolicach {phrase if not occasion else '– ' + phrase.lower()}: koncerty, teatr, kino, sport, wystawy.",
              listed(a, b, None), when, None, a)
        if occasion:
            continue
        for mood, cat in MOODS.items():
            label = CATEGORIES[cat]
            write(f"{ROOT}/{when}/{mood}/", f"{label} w Tarnowie {phrase}", f"{label} {phrase}",
                  f"{label}: Tarnów i 50 km dookoła, {phrase}.", listed(a, b, mood), when, mood, a)
    return urls
