"""Static pages for search engines and link previews.

The calendar (index.html) is drawn by JavaScript and addresses events by #fragment, which search
engines do not index. Every upcoming event therefore also gets a plain HTML page at
/wydarzenie/<date>/<slug>/ with its own title, description, Open Graph tags and schema.org Event
data; sitemap.xml + robots.txt point crawlers at them, and the home page carries a plain list of the
coming days for crawlers that do not run JavaScript. Pages of past events stay for a year (archive.py).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import unicodedata
from datetime import date, datetime, time, timedelta
from functools import cache
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit

from .addcal import google_url, outlook_url
from .categorize import is_contest
from .contest import deadline as contest_deadline, open_ended
from .audience import ICONS as AUD_ICONS, display as audience_display
from .howto import app_icon
from .ical_out import event_ics
from .mdtext import LINK, _contacts as md_contacts, desc_html as md_desc, plain as md_plain
from . import churches, fbpages, nawigacja
from .models import CATEGORIES, TZ, Event
from .places import holiday_note, place
from .prices import Price, price_parts, shown_price
from .pictures import is_svg
from .series import is_long
from .venues import BY_KEY, VENUES, Venue, match_venue

SITE = "Wydarzenia Tarnów"
DAYS = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
MONTHS = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
          "lipca", "sierpnia", "września", "października", "listopada", "grudnia"]
# NFKD does not decompose ł; everything else (ą, ę, ó, ś, ż…) loses its diacritic there.
_TRANSLIT = str.maketrans({"ł": "l", "Ł": "L"})


def slugify(text: str, max_len: int = 70) -> str:
    text = unicodedata.normalize("NFKD", text.translate(_TRANSLIT)).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if len(slug) > max_len:
        slug = slug[:max_len].rsplit("-", 1)[0]
    return slug or "wydarzenie"


_YEAR = re.compile(r"(?:^|-)(19|20)\d{2}(?:-|$)")


def contest_base(e: Event) -> str:
    """A contest's address: "konkurs/tarnow-pelen-blasku-2026", "konkurs/rdn-rozdaje-choinki-2026". No day in it (its
    first day is when it was announced, and moves); the year of its last day of entries when the name has none, so
    next December's "RDN rozdaje choinki" gets a page of its own. "Konkurs:" leading the title is the folder already, a subtitle after a dash is left out."""
    name = re.sub(r"^\W*konkurs\w*\W+", "", e.title, flags=re.I) or e.title
    # The name before a dash's subtitle: "Tarnów Pełen Blasku 2026 – konkurs na najpiękniej przystrojony dom".
    head = re.split(r"\s[–—-]\s", name, maxsplit=1)[0]
    slug = slugify(head if len(head.split()) >= 2 else name, 64)
    year = (e.end or e.start).astimezone(TZ).year
    return f"konkurs/{slug if _YEAR.search(slug) else f'{slug}-{year}'}"


def place_bases(base: str, e: Event) -> list[str]:
    """A same-day namesake's addresses to try: with its place, then with the town too (two towns' churches of one name)."""
    if is_contest(e):  # a contest's place says nothing of it
        return []
    town = slugify(e.town, 30) if e.town else ""
    name = re.sub(r"\(.*", "", e.location_name or "").strip()
    if not name:
        return []
    place = re.sub(r"(-(i|w|we|z|ze|na|im|pw|sw|ul))+$", "", slugify(name, 45))  # not cut after "krzyza-i"
    return [f"{base}-{place}"] + ([f"{base}-{place}-{town}"] if town and not place.endswith(town) else [])


def page_paths(events: list[Event], keep: dict[str, str] | None = None) -> dict[str, str]:
    """uid -> site path ("wydarzenie/2026-11-28/koncert-kult/", a contest's "konkurs/tarnow-pelen-blasku-2026/").
    Same-day namesakes get their place's name ("pasterka-kosciol-swietego-krzyza"), then its town, only then a uid
    suffix: the 38 churches' "Pasterka" of 25.12.2026 were "pasterka-e1ee38". keep: uid -> earlier path; an event keeps its address while its date stays
    (a contest: while it is a contest), even if its title is corrected."""
    keep = keep or {}
    paths: dict[str, str] = {}
    for e in events:
        p = keep.get(e.uid)
        prefix = "konkurs/" if is_contest(e) else f"wydarzenie/{e.day.isoformat()}/"
        if p and p.startswith(prefix) and p not in paths.values():
            paths[e.uid] = p
    taken = set(paths.values())
    for e in events:
        if e.uid in paths:
            continue
        base = contest_base(e) if is_contest(e) else f"wydarzenie/{e.day.isoformat()}/{slugify(e.title)}"
        path = next((f"{b}/" for b in [base, *place_bases(base, e)] if f"{b}/" not in taken),
                    f"{base}-{re.sub(r'[^a-z0-9]', '', e.uid.lower())[:6]}/")
        taken.add(path)
        paths[e.uid] = path
    return paths


# Cinema screenings are not in the main feeds, but each still gets a page, so a shared link shows the
# poster and showtime and leads to the ticket. Hundreds of near-identical pages would only dilute
# search results, so they are noindex and stay out of the sitemap.
def is_screening(e: Event) -> bool:
    return not e.in_main and "kino" in e.categories


def film_title(title: str) -> str:
    """"Jestem Rocky (Kino Millenium (CSM))" -> "Jestem Rocky": drops a trailing (cinema), nested brackets too."""
    t = title.strip()
    if t.endswith(")"):
        depth = 0
        for i in range(len(t) - 1, -1, -1):
            depth += {")": 1, "(": -1}.get(t[i], 0)
            if depth == 0:
                if t[:i].strip():
                    t = t[:i].strip()
                break
    return t


def screening_paths(shows: list[Event], taken: set[str]) -> dict[str, str]:
    """uid -> "wydarzenie/2026-11-29/jestem-rocky/kino-millenium-csm-20-15/"; two shows at one time get -2."""
    paths: dict[str, str] = {}
    for e in shows:
        s = e.start.astimezone(TZ)
        place = slugify(re.sub(r"\(.*", "", e.location_name or "") or e.town or "kino", 30)
        base = f"wydarzenie/{s.date().isoformat()}/{slugify(film_title(e.title))}/{place}-{s:%H-%M}"
        path, n = base, 2
        while path in taken:
            path, n = f"{base}-{n}", n + 1
        taken.add(path)
        paths[e.uid] = path + "/"
    return paths


def long_date(d) -> str:
    return f"{DAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1]} {d.year}"


def when_text(e: Event) -> str:
    s = e.start.astimezone(TZ)
    end = e.end.astimezone(TZ) if e.end else None
    if e.all_day:  # the model's all-day end is the last day itself (sources/ics.py, ical_out.py)
        if end and end.date() > s.date():
            return f"{long_date(s.date())} – {long_date(end.date())}"
        return f"{long_date(s.date())}, cały dzień"
    out = f"{long_date(s.date())}, {s:%H:%M}"
    if end and end - s > timedelta(hours=20) and (end.hour, end.minute) == (0, 0):
        # Days long and ending at midnight: through the day before, as the calendar shows it (kalendarz.html), not
        # "– niedziela, 20 grudnia, 00:00" for a carousel open to Saturday night (18.12.2026)
        return f"{out} – {long_date((end - timedelta(days=1)).date())}"
    if end and end.date() == s.date():
        out += f"–{end:%H:%M}"
    elif end:
        out += f" – {long_date(end.date())}, {end:%H:%M}"
    return out


def _desc(text: str | None, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(" ,.;:–-") + "…"


def _jsonld(data: dict) -> str:
    return ('<script type="application/ld+json">'
            + json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + "</script>")


WEB = Path(__file__).parent / "web"
# Category icons and short names, as on the calendar (kalendarz.html: ICONS, SHORT).
ICONS = {"koncerty": "music_note", "teatr": "theater_comedy", "kino": "movie", "sport": "sports_soccer", "wystawy": "palette",
         "dzieci": "child_care", "spotkania": "forum", "imprezy": "nightlife", "festiwale": "festival",
         "uroczystosci": "church", "wycieczki": "hiking", "kursy": "school", "konkursy": "emoji_events",
         "inne": "event"}
SHORT = {"koncerty": "Koncerty", "teatr": "Teatr i stand-up", "kino": "Kino", "sport": "Sport", "wystawy": "Wystawy",
         "dzieci": "Dzieci", "spotkania": "Spotkania", "imprezy": "Imprezy", "festiwale": "Festiwale",
         "uroczystosci": "Uroczystości", "wycieczki": "Wycieczki", "kursy": "Kursy", "konkursy": "Konkursy",
         "inne": "Inne"}
DAYS_SHORT = ["pon", "wt", "śr", "czw", "pt", "sob", "nd"]
# Google Fonts wants the icon names sorted.
# the line above an event's sources, the same as in the calendar's window (kalendarz.html .czyt)
READ_EVENT = "Przeczytaj w\u00a0oryginale, aby uzyskać pełne informacje."
READ_CONTEST = "Aby uzyskać pełne informacje, zajrzyj do\u00a0źródła."
_ICON_NAMES = ",".join(sorted({*ICONS.values(), *AUD_ICONS, "calendar_month", "call", "confirmation_number", "chevron_left", "chevron_right", "close", "content_copy", "download", "event_available", "event_busy", "location_off",
                               "arrow_forward", "history", "location_city", "menu_book", "location_on", "mail", "museum",
                               "zoom_in", "zoom_out", "open_in_new", "redeem", "schedule",
                               "share", "featured_seasonal_and_gifts", "edit_note", "sms", "chat", "thumb_up",
                               "photo_camera", "storefront", "radio", "link", "assignment", "description", "savings",
                               "inventory_2", "how_to_vote", "category", "rule", "handshake",
                               "air", "thermostat", "water_drop"}))  # the weather line (kalendarz.html WX)
# Logo: bilet z Leliwą (herb Tarnowa), znak z favicon.svg bez kafelka; kafelek to .logo (design/logo/make.py).
LOGO_SVG = '<svg viewBox="0 0 48 48"><path fill-rule="evenodd" d="M41.9 14.3 41.5 13.6 40.9 13 40.2 12.5 39.4 12.3 8.9 12.3 8.3 12.4 7.5 12.6 7.1 13 6.5 13.6 6.2 14.1 6.1 14.6 6 15.2 6 20.4 6.7 20.5 7.4 20.7 8.1 21.1 8.6 21.5 9 22.1 9.4 22.7 9.6 23.5 9.6 24.2 9.5 24.8 9.3 25.5 8.9 26.1 8.5 26.6 7.9 27 7.3 27.4 6.6 27.5 6 27.6 6 33.1 6.1 33.7 6.3 34.2 6.8 34.9 7.3 35.2 8 35.6 8.9 35.7 39.1 35.7 39.7 35.6 40.5 35.4 40.9 35 41.3 34.6 41.8 33.9 41.9 33.4 42 32.8 42 27.6 41.2 27.5 40.5 27.3 39.9 26.9 39.3 26.4 38.9 25.9 38.6 25.2 38.4 24.4 38.4 23.7 38.5 23.1 38.7 22.5 39.1 21.9 39.6 21.3 40.1 20.9 40.7 20.6 41.3 20.5 42 20.4 42 15.2ZM21.6 19.8 20.1 17.8 20 17.6 20.1 17.5 20.2 17.4 20.3 17.4 22.8 17.7 23.8 15.4 23.9 15.2 24.1 15.2 24.3 15.4 25.2 17.7 27.7 17.4 27.8 17.4 27.9 17.5 28 17.6 27.9 17.8 26.4 19.8 27.9 21.7 28 22 27.9 22.1 27.7 22.2 25.2 21.9 24.2 24.2 24.1 24.3 23.9 24.3 23.7 24.1 22.8 21.9 20.3 22.2 20.2 22.1 20.1 22 20 21.9 20.1 21.8ZM16.3 23.3 16.7 24.6 17.3 25.6 18 26.5 18.8 27.4 19.7 28.1 20.8 28.6 21.9 29 23 29.2 24.4 29.3 25.2 29.2 25.9 29.1 27.2 28.6 27.9 28.3 28.6 27.9 29.6 27 30.5 25.9 30.9 25.3 31.3 24.6 31.7 23.2 31.8 23.1 32 23 32.2 23.1 32.4 23.3 32.4 24.3 32.4 25.4 32.2 26.2 32 27 31.7 27.8 31.3 28.5 30.9 29.2 30.4 29.9 29.8 30.5 29.2 31 28.5 31.5 27.8 31.9 27 32.2 26.2 32.5 25.4 32.7 24.6 32.8 23.8 32.8 23 32.7 22.1 32.6 21.2 32.3 20.4 32 19.7 31.6 19 31.1 18.2 30.5 17.6 29.9 17.1 29.2 16.7 28.5 16.2 27.6 15.9 26.6 15.6 25.6 15.6 24.3 15.6 23.3 15.8 23.1 16 23 16.2 23.1Z"/></svg>'
FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
         '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto+Flex:opsz,wdth,wght@8..144,25..151,100..1000&amp;display=swap">'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@20..24,400,0..1,0'
         f'&amp;icon_names={_ICON_NAMES}&amp;display=block">')


# The share panel, for browsers without a system share sheet (navigator.share): Chrome on Linux,
# Firefox on desktop. Brand marks from Simple Icons (as the calendar's Apple icon, howto.py), drawn in white.
SIMPLE_ICONS = "https://cdn.jsdelivr.net/npm/simple-icons@13.21.0/icons/{}.svg"
SHARE_TARGETS = [  # name, Simple Icons slug, brand colour, link ({u} page address, {t} title, both URL-encoded)
    ("Facebook", "facebook", "#0866ff", "https://www.facebook.com/sharer/sharer.php?u={u}"),
    ("WhatsApp", "whatsapp", "#25d366", "https://wa.me/?text={t}%20{u}"),
    ("X", "x", "var(--on-surface)", "https://x.com/intent/post?text={t}&url={u}"),
    ("Telegram", "telegram", "#26a5e4", "https://t.me/share/url?url={u}&text={t}"),
]


def share_panel(url: str, title: str) -> str:
    u, t = quote(url, safe=""), quote(title, safe="")
    apps = "".join(
        f'<a href="{escape(href.format(u=u, t=t))}" target="_blank" rel="noopener"><i style="--b:{color}">'
        f'<span class="mk" style="--m:url({SIMPLE_ICONS.format(slug)})"></span></i>{name}</a>'
        for name, slug, color, href in SHARE_TARGETS)
    apps += (f'<a href="mailto:?subject={t}&amp;body={u}"><i style="--b:var(--sec-c);color:var(--on-sec-c)">'
             '<span class="ms">mail</span></i>E-mail</a>')
    return f"""<dialog class="sh" id="share" aria-labelledby="shareT"><div class="shs">
<div class="shh"><h2 id="shareT">Udostępnij</h2><button class="ib" type="button" data-close aria-label="Zamknij"><span class="ms">close</span></button></div>
<p class="shp">{escape(title)}</p>
<div class="apps">{apps}</div>
<div class="copy"><input type="text" readonly value="{escape(url)}" aria-label="Link do wydarzenia"><button class="btn tonal" type="button" data-copy><span class="ms">content_copy</span><span>Kopiuj</span></button></div>
</div></dialog>"""


# "Dodaj do kalendarza": the apps, in the share panel's dialog. key, icon (howto.APP_ICONS), name, what it is for.
ADDCAL_APPS = [
    ("google", "google", "Google Calendar", "Android, przeglądarka"),
    ("apple", "apple", "Apple Calendar", "iPhone, iPad, Mac"),
    ("outlook", "outlook", "Outlook.com", "Hotmail, Outlook.com, Windows"),
    ("m365", "outlook", "Outlook (Microsoft 365)", "konto służbowe lub szkolne"),
    ("file", None, "Inny kalendarz", "pobierz plik .ics"),
]


def addcal_panel(e: Event, url: str, ics: str) -> str:
    """Google and Outlook get the event in the link (addcal.py), Apple and the rest its .ics beside the page.
    The page's script puts the phone's own app first, as the calendar's renderAddCal() does."""
    links = {"google": google_url(e, url), "outlook": outlook_url(e, url),
             "m365": outlook_url(e, url, "outlook.office.com"), "apple": ics, "file": ics}
    rows = []
    for k, ic, name, small in ADDCAL_APPS:
        icon = app_icon(ic) if ic else '<span class="appi ms">download</span>'
        attrs = (f' download="{slugify(e.title, 40)}.ics"' if k == "file" else "" if k == "apple"
                 else ' target="_blank" rel="noopener"')
        go = "download" if k == "file" else "chevron_right" if k == "apple" else "open_in_new"
        rows.append(f'<a href="{escape(links[k])}"{attrs} data-k="{k}">{icon}<span class="tx"><b>{name}</b>'
                    f'<small>{small}</small></span><span class="ms go">{go}</span></a>')
    return f"""<dialog class="sh" id="addcal" aria-labelledby="addcalT"><div class="shs">
<div class="shh"><h2 id="addcalT">Dodaj do kalendarza</h2><button class="ib" type="button" data-close aria-label="Zamknij"><span class="ms">close</span></button></div>
<p class="shp">{escape(e.title)} · {escape(when_text(e))}</p>
<div class="acl">{"".join(rows)}</div>
</div></dialog>"""


def cat_vars(c: str) -> str:
    c = c if c in ICONS else "inne"
    return f"--k:var(--k-{c});--ko:var(--ko-{c});--ka:var(--ka-{c});--koa:var(--koa-{c});--kas:var(--kas-{c});--koas:var(--koas-{c})"


def _calendar_block(start: str, end: str) -> str:
    """A marked block of the calendar page (kalendarz.html), from the line after `start` to `end`."""
    page = (WEB / "kalendarz.html").read_text(encoding="utf-8")
    return page.split(start, 1)[1].split("\n", 1)[1].split(end, 1)[0].strip()


@cache
def _tokens() -> str:
    """The calendar's colour tokens (light, dark, category hues): one palette for both pages."""
    return _calendar_block("/* TOKENS-START", "/* TOKENS-END */")


@cache
def _lightbox() -> tuple[str, str]:
    """The calendar's picture viewer (CSS, JS): the same zoom on both pages."""
    css = _calendar_block("/* LIGHTBOX-CSS-START", "/* LIGHTBOX-CSS-END */")
    return css[css.index("*/") + 2:].strip(), _calendar_block("// LIGHTBOX-JS-START", "// LIGHTBOX-JS-END")


@cache
def _desc_css() -> str:
    """The description's look ("Afisz", mdtext.py's markup): the same on both pages."""
    css = _calendar_block("/* DESC-CSS-START", "/* DESC-CSS-END */")
    return css[css.index("*/") + 2:].strip()  # after the rest of the marker's comment


@cache
def _boxes() -> tuple[str, str]:
    """The event sheet's "Kiedy" and "Miejsce" boxes (CSS) and the label of "Kiedy" (JS): the same on both pages."""
    return (_calendar_block("/* BOXES-CSS-START", "/* BOXES-CSS-END */"),
            _calendar_block("// WHEN-JS-START", "// WHEN-JS-END"))


# Same building blocks as the calendar (kalendarz.html): app bar, pill buttons, category chips, poster
# cards, the event sheet's info rows / description / source list. Only the layout is this page's own.
STYLE = """*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--surface);color:var(--on-surface);font:400 15px/1.5 var(--font);-webkit-font-smoothing:antialiased;overflow-x:hidden}
a{color:inherit}
:focus-visible{outline:2px solid var(--primary);outline-offset:2px;border-radius:8px}
.ms{font-family:"Material Symbols Rounded";font-weight:400;font-style:normal;font-size:20px;line-height:1;letter-spacing:normal;text-transform:none;
  display:inline-block;white-space:nowrap;direction:ltr;font-feature-settings:"liga";font-variation-settings:"FILL" 0,"opsz" 20;user-select:none;flex:none}
.ms.f{font-variation-settings:"FILL" 1,"opsz" 20}
html:not(.icons) .ms{color:transparent!important;width:1em;overflow:hidden}
/* the header as wide as the page (nawigacja): from the middle to its edges, its links a little closer */
:root{--nh:536px;--ns:6px;--ng:5px;--nf:14.5px}.nk{margin-right:-8px!important}
.wrap{max-width:1120px;margin:0 auto;padding:0 var(--gutter)}
.bar{position:sticky;top:0;z-index:20;background:color-mix(in srgb,var(--surface) 88%,transparent);backdrop-filter:blur(14px) saturate(1.4);
  -webkit-backdrop-filter:blur(14px) saturate(1.4);box-shadow:0 1px 0 var(--outline-var)}
.bar .wrap{display:flex;align-items:center;gap:12px;min-height:var(--bar-h)}
.brand{display:flex;align-items:center;gap:12px;min-width:0;margin-right:auto;text-decoration:none}
.logo{width:40px;height:40px;border-radius:12px;background:var(--primary);color:var(--on-primary);display:grid;place-items:center;flex:none}
.logo svg{width:80%;height:80%;fill:currentColor}  /* bilet z Leliwą: favicon.svg bez kafelka (design/logo) */
.brand>span:last-child{min-width:0}
.brand b{display:block;overflow:hidden;text-overflow:ellipsis;font:800 22px/1.1 var(--font);font-stretch:85%;letter-spacing:-.2px;white-space:nowrap}
.brand small{display:block;color:var(--on-surface-var);font-size:12px;line-height:16px;white-space:nowrap}
.btn{height:44px;padding:0 18px;border-radius:22px;border:1px solid var(--outline);background:transparent;color:var(--on-surface);font:550 14px/1 var(--font);
  letter-spacing:.1px;display:inline-flex;align-items:center;justify-content:center;gap:8px;flex:none;text-decoration:none;white-space:nowrap;cursor:pointer;
  transition:background-color .2s,box-shadow .2s}
.btn:hover{background:color-mix(in srgb,var(--on-surface) 8%,transparent)}
.btn .ms{font-size:18px}
.btn.tonal{border:0;background:var(--sec-c);color:var(--on-sec-c)}
.btn.tonal:hover{background:color-mix(in srgb,var(--on-sec-c) 10%,var(--sec-c))}
.btn.filled{border:0;background:var(--primary);color:var(--on-primary)}
.btn.filled:hover{background:color-mix(in srgb,var(--on-primary) 14%,var(--primary));box-shadow:var(--shadow-1)}
.bar .btn{height:40px;padding:0 16px 0 12px}
.crumbs{display:flex;align-items:center;gap:4px;flex-wrap:wrap;margin:24px 0 16px;font:650 12.5px/1.2 var(--font);letter-spacing:1.2px;
  text-transform:uppercase;color:var(--on-surface-var)}
.crumbs a{text-decoration:none;padding:4px 0}.crumbs a:hover{color:var(--on-surface);text-decoration:underline;text-underline-offset:3px}
.crumbs .ms{font-size:16px}
.ev{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:40px;align-items:start}
.poster{position:sticky;top:calc(var(--bar-h) + 20px);aspect-ratio:1;border-radius:28px;overflow:hidden;background:var(--ka);color:var(--koa);
  box-shadow:var(--shadow-1);isolation:isolate}
.poster .bg{position:absolute;inset:-24px;width:calc(100% + 48px);height:calc(100% + 48px);object-fit:cover;filter:blur(28px) saturate(1.2);opacity:.75}
.poster .fg{position:relative;display:block;width:100%;height:100%;object-fit:contain}
.poster .glyph{position:absolute;right:-24px;bottom:-40px;font-size:260px;opacity:.16;font-variation-settings:"FILL" 1}
.poster .pdate{position:absolute;left:28px;bottom:24px;display:flex;flex-direction:column}
.poster .pdate span{font:700 13px/1.2 var(--font);letter-spacing:1.4px;text-transform:uppercase;opacity:.85}
.poster .pdate b{font:850 112px/.9 var(--font);font-stretch:72%;letter-spacing:-2px;font-variant-numeric:tabular-nums;margin:6px 0 4px}
.poster:not(.noimg) .glyph,.poster:not(.noimg) .pdate{display:none}
.catrow{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:14px}
.cat{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;font-weight:700;padding:5px 11px 5px 8px;border-radius:10px;background:var(--k);color:var(--ko)}
.cat .ms{font-size:17px}
.cat.xb{background:var(--live);color:var(--on-live);padding-left:11px}
h1{margin:0;font:800 clamp(30px,4.2vw,46px)/1.05 var(--font);font-stretch:82%;letter-spacing:-.4px;overflow-wrap:anywhere;text-wrap:balance}
.x h1{text-decoration:line-through;text-decoration-thickness:3px}
.info{display:grid;gap:4px;margin:24px 0}
.row{display:grid;grid-template-columns:40px 1fr;gap:14px;align-items:center;padding:8px 0}
.row>.ms{width:40px;height:40px;border-radius:12px;background:var(--surface-c-high);color:var(--on-surface-var);display:grid;place-items:center;font-size:21px}
.row>div{min-width:0;overflow-wrap:anywhere;font-size:15.5px;font-weight:550}
.row .sub{display:block;color:var(--on-surface-var);font-size:13px;font-weight:400;margin-top:2px}
.row a{text-decoration-color:var(--outline);text-underline-offset:3px;font-weight:600}
/* The buttons as the calendar sheet's keys (kalendarz.html .key): a thick outline and a hard shadow to the side; pressed,
   they go in. The main one ("Dodaj do kalendarza"; on an archived page "Zobacz nadchodzące wydarzenia") in the category's
   saturated colour (--kas), in both themes. */
.actions{display:grid;gap:14px;margin:0 4px 32px 0}
.cta{display:flex;align-items:center;gap:12px;height:56px;padding:0 18px 0 20px;border:2px solid var(--on-surface);border-radius:14px;
  background:var(--kas);color:var(--koas);text-decoration:none;font:750 16px/1.25 var(--font);box-shadow:4px 4px 0 var(--on-surface);
  transition:transform .08s var(--ease),box-shadow .08s var(--ease),background-color .15s}
.cta:hover{background:color-mix(in srgb,var(--kas) 86%,var(--on-surface))}
.cta .ms{font-size:22px}
.cta .ext{margin-left:auto;font-size:20px;opacity:.8}
.acts{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:12px}
.act{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;min-height:80px;padding:12px 8px;border:2px solid var(--on-surface);
  border-radius:14px;background:var(--surface-c-lowest);color:var(--on-surface);font:700 13.5px/1.25 var(--font);text-align:center;text-decoration:none;
  cursor:pointer;box-shadow:4px 4px 0 var(--on-surface);transition:transform .08s var(--ease),box-shadow .08s var(--ease),background-color .15s}
.act:hover{background:var(--surface-c-high)}
.act .ms{font-size:24px}
.act.pri{background:var(--kas);color:var(--koas)}
.act.pri:hover{background:color-mix(in srgb,var(--kas) 86%,var(--on-surface))}
.act:active,.cta:active{transform:translate(4px,4px);box-shadow:0 0 0 var(--on-surface)}
.acts.one .act{flex-direction:row;min-height:52px;gap:10px}
.note{display:flex;gap:12px;align-items:flex-start;padding:14px 16px;border-radius:16px;border:1px dashed var(--outline);color:var(--on-surface);margin:0 0 14px}
.note .ms{color:var(--on-surface-var);margin-top:1px}
.desc{margin-bottom:32px}  /* the rest is the calendar's (DESC-CSS) */
#ctoast{position:fixed;left:50%;bottom:24px;z-index:50;max-width:calc(100vw - 32px);padding:12px 18px;border-radius:12px;background:var(--inverse);
  color:var(--on-inverse);font:600 14px/1.3 var(--font);box-shadow:var(--shadow-2);transform:translate(-50%,16px);opacity:0;pointer-events:none;
  transition:opacity .2s,transform .2s}
#ctoast.on{opacity:1;transform:translate(-50%,0)}
.sec{display:flex;align-items:center;gap:10px;margin:0 0 12px;font:750 12.5px/1.2 var(--font);letter-spacing:1.2px;text-transform:uppercase;color:var(--on-surface-var)}
.sec .cnt{font-weight:600;letter-spacing:0;text-transform:none;background:var(--surface-c-high);border-radius:10px;padding:2px 8px;font-size:12px}
.sec .line{flex:1;height:1px;background:var(--outline-var)}
.srcs{display:flex;flex-direction:column;gap:6px}
.srcs a{display:flex;align-items:center;gap:12px;padding:10px 14px 10px 10px;border-radius:16px;background:var(--surface-c-low);text-decoration:none;transition:background-color .2s}
.srcs a:hover{background:var(--surface-c-high)}
.srcs .fi{width:36px;height:36px;border-radius:10px;background:var(--surface-c-lowest);box-shadow:inset 0 0 0 1px var(--outline-var);display:grid;place-items:center;flex:none}
.fav{width:22px;height:22px;border-radius:5px;object-fit:contain}
.fav.av{display:inline-grid;place-items:center;background:var(--inverse);color:var(--on-inverse);font-size:12px;font-weight:800;text-transform:uppercase}
.fav.pg{border-radius:50%;box-shadow:0 0 0 1px color-mix(in srgb,var(--on-surface) 14%,transparent)}  /* a Facebook Page (fbpages.py) */
.srcs div{min-width:0;flex:1}
.srcs b{display:block;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.srcs small{display:block;color:var(--on-surface-var);font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.srcs .pri{font-size:10.5px;font-weight:750;padding:2px 7px;border-radius:8px;background:var(--sec-c);color:var(--on-sec-c);flex:none}
.srcs a>.ms{color:var(--on-surface-var);font-size:18px}
.more-sec{margin:48px 0 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:16px}
.card{display:flex;flex-direction:column;min-width:0;border-radius:20px;background:var(--surface-c-lowest);color:var(--on-surface);text-decoration:none;
  box-shadow:var(--shadow-1);transition:transform .3s var(--ease),box-shadow .3s var(--ease)}
.card:hover{transform:translateY(-3px);box-shadow:var(--shadow-2)}
.card .media{position:relative;aspect-ratio:4/3;background:var(--ka);color:var(--koa);overflow:hidden;border-radius:20px 20px 0 0}
.card .media img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transition:transform .6s var(--ease)}
.card:hover .media img{transform:scale(1.04)}
.card .media.img::before{content:"";position:absolute;inset:0;background:var(--img-scrim);z-index:1}
.card .glyph{position:absolute;right:-10px;bottom:-22px;font-size:120px;opacity:.16;font-variation-settings:"FILL" 1}
.card .media.img .glyph{display:none}
.card .lbl{position:absolute;top:10px;left:10px;z-index:2;display:inline-flex;align-items:center;gap:4px;padding:4px 9px 4px 7px;border-radius:9px;
  background:var(--k);color:var(--ko);font-size:11.5px;font-weight:700;letter-spacing:.2px}
.card .lbl .ms{font-size:15px}
.card .media:not(.img) .lbl{background:color-mix(in srgb,var(--koa) 18%,transparent);color:var(--koa)}
.card .tbig{position:absolute;left:12px;bottom:8px;z-index:2;color:#fff;font:850 28px/1 var(--font);font-stretch:75%;font-variant-numeric:tabular-nums;
  text-shadow:0 1px 8px rgb(0 0 0 / .4)}
.card .tbig small{display:block;font-size:13px;font-weight:700;font-stretch:100%;letter-spacing:.6px;text-transform:uppercase;margin-bottom:3px;opacity:.9}
.card .media:not(.img) .tbig{color:var(--koa);text-shadow:none}
.card .body{padding:12px 14px 14px;display:flex;flex-direction:column;gap:5px;min-width:0}
.card h3{margin:0;font:700 16px/1.22 var(--font);font-stretch:92%;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.card .place{display:flex;align-items:center;gap:4px;color:var(--on-surface-var);font-size:12.5px;min-width:0}
.card .place span:last-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card .place .ms{font-size:15px}
dialog.sh{border:0;padding:0;background:transparent;color:var(--on-surface);max-width:none;max-height:none;overflow:visible}
dialog.sh::backdrop{background:var(--scrim)}
dialog.sh[open]{position:fixed;inset:0;margin:auto}
.shs{width:min(460px,calc(100vw - 32px));background:var(--surface-c-low);border-radius:28px;padding:16px 20px 20px 24px;
  box-shadow:0 24px 64px rgb(0 0 0 / .3);animation:dlgIn .35s var(--ease-dec)}
@keyframes dlgIn{from{transform:translateY(16px) scale(.98);opacity:0}}
.shh{display:flex;align-items:center;gap:8px}
.shh h2{flex:1;margin:0;font:800 24px/1.1 var(--font);font-stretch:85%}
.ib{width:40px;height:40px;border-radius:20px;border:0;background:transparent;color:var(--on-surface-var);display:grid;place-items:center;cursor:pointer}
.ib:hover{background:var(--surface-c-high)}
.shp{margin:2px 0 0;color:var(--on-surface-var);font-size:13.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.apps{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px;margin:18px -8px 18px -12px}
.apps a{display:flex;flex-direction:column;align-items:center;gap:7px;padding:10px 2px;border-radius:16px;text-decoration:none;font-size:12.5px;font-weight:600}
.apps a:hover{background:var(--surface-c-high)}
.apps i{width:52px;height:52px;border-radius:50%;display:grid;place-items:center;background:var(--b);color:#fff}
.apps i .ms{font-size:24px}
.apps .mk{width:24px;height:24px;background:currentColor;-webkit-mask:var(--m) center/contain no-repeat;mask:var(--m) center/contain no-repeat}
.apps a:nth-child(3) i{color:var(--surface)}
.copy{display:flex;gap:8px;align-items:center;background:var(--surface-c-lowest);border-radius:24px;padding:4px 4px 4px 16px;
  box-shadow:inset 0 0 0 1px var(--outline-var)}
.copy input{flex:1;min-width:0;border:0;background:transparent;font:inherit;font-size:13.5px;color:var(--on-surface-var);outline:0}
.copy .btn{height:40px}
.acl{display:flex;flex-direction:column;gap:6px;margin:16px 0 2px}
.acl a{display:flex;align-items:center;gap:14px;min-height:60px;padding:8px 16px;border-radius:16px;background:var(--surface-c-lowest);
  color:var(--on-surface);text-decoration:none}
.acl a:hover{background:var(--surface-c-high)}
.acl .tx{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
.acl b{font-weight:650;font-size:15px}
.acl small{color:var(--on-surface-var);font-size:12.5px}
.acl .go{color:var(--on-surface-var);font-size:20px}
.acl .rec{box-shadow:inset 0 0 0 2px var(--primary)}
.acl .pri{font-size:11px;font-weight:700;padding:3px 8px;border-radius:8px;background:var(--sec-c);color:var(--on-sec-c);flex:none}
.appi{width:26px;height:26px;flex:none;object-fit:contain}
.appi.mono{background:var(--on-surface);-webkit-mask:var(--m) center/contain no-repeat;mask:var(--m) center/contain no-repeat}
.appi.ms{display:grid;place-items:center;font-size:22px;color:var(--on-surface-var)}
.nf{padding:48px 0 8px;max-width:640px}
.nf p{color:var(--on-surface-var);font-size:17px;margin:12px 0 24px}
.czyt{display:flex;align-items:flex-start;gap:8px;margin:0 0 12px;font:400 14.5px/1.45 var(--font);color:var(--on-surface-var)}.czyt .ms{flex:none;font-size:20px}
body>.wrap>.foot-page{margin-top:56px}
@media (max-width:860px){
  :root{--gutter:16px;--bar-h:56px}
  .bar .btn{display:none}.brand{gap:10px}  /* the calendar is in the menu */
  .brand b{font-size:min(20px,calc((100vw - 134px)/10.2))}.brand small{display:none}.logo{width:36px;height:36px;border-radius:10px}
  .crumbs{margin:14px 0 12px}
  .ev{grid-template-columns:minmax(0,1fr);gap:20px}
  .poster{position:relative;top:0;aspect-ratio:4/3;border-radius:24px}
  .poster.noimg{aspect-ratio:auto;height:148px}
  .poster .glyph{font-size:180px;bottom:-34px}
  .poster .pdate{left:20px;bottom:16px;flex-direction:row;align-items:baseline;gap:10px}
  .poster .pdate b{font-size:72px;margin:0}
  .info{margin:18px 0}
  .act{min-height:76px;padding:10px 6px;font-size:12.5px}
  .grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .card,.card .media{border-radius:16px}.card .media{border-bottom-left-radius:0;border-bottom-right-radius:0}
  .card .body{padding:10px}.card h3{font-size:14.5px}.card .tbig{font-size:23px}
  dialog.sh[open]{margin:0;inset:auto 0 0 0;width:100%}
  .shs{width:100%;border-radius:28px 28px 0 0;padding-bottom:max(20px,env(safe-area-inset-bottom,0px))}
}
@media (max-width:380px){.grid{grid-template-columns:minmax(0,1fr)}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition-duration:1ms!important}}
/* Drawn venues (venues.py): map buttons; venue pages (cards carry no grey building any more). */
.card .body{flex:1 1 auto}
/* Phones: two cards a row leave ~150px, so the place wraps to two lines instead of stopping at ten letters. */
@media (max-width:860px){.card .place{align-items:flex-start}.card .place .ms{margin-top:-1px}
  .card .place span:last-child{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow-wrap:anywhere}}
.mpills{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.mpill{display:inline-flex;align-items:center;gap:8px;padding:7px 15px 7px 10px;border-radius:999px;background:var(--sec-c);color:var(--on-sec-c);
  font-weight:650;font-size:13.5px;text-decoration:none;white-space:nowrap}
.mpill:hover{background:var(--surface-c-highest)}
.mpill img{height:20px;width:auto}
.vhero{display:grid;grid-template-columns:280px 1fr;gap:32px;align-items:end;padding:26px 30px 0;border-radius:28px 28px 0 0;
  background:linear-gradient(180deg,#e6eef4 0%,#f6f2ea 100%)}
.vhero>img{width:280px;height:280px;margin-bottom:-6px}
.vhero h1{margin:0;font:900 clamp(34px,5vw,52px)/1 var(--font);font-stretch:74%}
.vhero .vmeta{display:flex;flex-wrap:wrap;gap:16px;color:var(--on-surface-var);margin:12px 0 4px}
.vhero .vmeta span{display:inline-flex;align-items:center;gap:6px}
.vhero .mpills{margin:8px 0 26px}
.vlist{background:var(--surface-c-lowest);border-radius:0 0 28px 28px;padding:12px 30px 20px;box-shadow:var(--shadow-1)}
.vli{display:grid;grid-template-columns:84px 1fr 64px auto;gap:16px;align-items:center;padding:12px 0;border-bottom:1px solid var(--surface-c-high);
  color:inherit;text-decoration:none}
.vli:last-child{border:0}
.vli .d{font:850 28px/1 var(--font);font-stretch:78%}
.vli .d small{display:block;font:700 11.5px/1.3 var(--font);color:var(--on-surface-var);text-transform:uppercase}
.vli b{font-size:16px}
.vli .h{display:flex;align-items:center;gap:6px;flex-wrap:wrap;color:var(--on-surface-var);font-size:13px;margin-top:2px}
.vli .h .ms{font-size:15px;color:var(--ka)}
.vli .th{width:64px;height:48px;border-radius:10px;object-fit:cover;background:var(--ka)}
.vnone{color:var(--on-surface-var);padding:12px 0}
.vcredit{color:var(--on-surface-var);font-size:12px;margin:18px 0 8px}
.otiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:14px;margin:12px 0 8px}
.otile{display:flex;flex-direction:column;gap:3px;padding:10px 10px 14px;border-radius:22px;border:1px solid var(--outline-var);
  background:var(--surface-c-lowest);color:inherit;text-decoration:none;transition:transform .2s var(--ease),box-shadow .2s var(--ease)}
.otile:hover{transform:translateY(-3px);box-shadow:var(--shadow-2)}
.otile .art{display:grid;place-items:end center;aspect-ratio:1.2;border-radius:16px;overflow:hidden;margin-bottom:6px;
  background:linear-gradient(180deg,#e6eef4 0%,#f6f2ea 100%)}
.otile .art img{width:86%;margin-bottom:-3%}
.otile b{font-size:15px;line-height:1.2;padding:0 4px}
.otile small{color:var(--on-surface-var);font-size:12.5px;padding:0 4px}
:root[data-theme="dark"] .vhero,:root[data-theme="dark"] .otile .art{background:linear-gradient(180deg,#1d2733 0%,#2b2825 100%)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) .vhero,:root:not([data-theme="light"]) .otile .art{background:linear-gradient(180deg,#1d2733 0%,#2b2825 100%)}}
@media (max-width:760px){.vhero{grid-template-columns:1fr;padding:20px 18px 0}.vhero>img{width:200px;height:200px;margin:0 auto -6px;order:2}
  .vlist{padding:8px 16px 16px}.vli{grid-template-columns:64px 1fr auto}.vli .th{display:none}}
/* a source's events by day (source_page): the venue's rows in a box a day */
.zhead{display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin:0 0 8px}.zhead>div{flex:1 1 200px;min-width:0}
.zhead h1{margin:0;font:850 clamp(26px,4vw,38px)/1.05 var(--font);font-stretch:80%;overflow-wrap:anywhere}.zhead p{margin:4px 0 0;color:var(--on-surface-var)}
.zhead .fi{width:56px;height:56px;border-radius:16px;background:var(--surface-c-lowest);box-shadow:inset 0 0 0 1px var(--outline-var);display:grid;place-items:center;flex:none}
.zhead .fi:has(>.pg){background:none;box-shadow:none}.zhead .fav{width:34px;height:34px}.zhead .fav.pg{width:56px;height:56px}
.zday .sec{margin:26px 0 10px}.zday .vlist{border-radius:20px;padding:4px 20px}
.zday .d{font-size:22px}.zday .d.al{font-size:15px;line-height:1.1}.zday .d small{margin-top:3px;text-transform:none}
.zday .vli{grid-template-columns:84px 1fr auto}.zday .h{display:block}.zday .h .ms{margin-right:4px;vertical-align:-2px}
@media (max-width:760px){.zday .vlist{padding:2px 14px}.zday .vli{grid-template-columns:64px 1fr auto}.zhead .btn{width:100%}}
"""

# The visitor's theme choice on the calendar (twc:theme), before anything is drawn.
HEAD_JS = ('<script>try{const t=JSON.parse(localStorage.getItem("twc:theme"));'
           'if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}catch{}</script>')


def _tail_js(base: str) -> str:
    """Icon font ready → show icons; source favicons with the calendar's fallbacks; the share button."""
    from .site import _favicon_js  # site.py already extracts it from the calendar page
    return f"""try {{
  const ok = () => document.documentElement.classList.add("icons");
  document.fonts.load('20px "Material Symbols Rounded"', "event").then(f => {{ if (f.length) ok(); }});
  document.fonts.ready.then(() => {{ if (document.fonts.check('20px "Material Symbols Rounded"', "event")) ok(); }});
}} catch {{ document.documentElement.classList.add("icons"); }}
{_favicon_js(base)}
{_lightbox()[1]}
{_boxes()[1]}
// "Kiedy": dziś / jutro / za 3 dni / trwa / zakończone, at the visitor's time (the page is built once a day).
document.querySelectorAll(".wbox[data-s]").forEach(b => {{
  const d = b.dataset, today = new Intl.DateTimeFormat("sv-SE", {{timeZone: "Europe/Warsaw"}}).format(new Date());
  const [t, c] = whenLabel({{s: +d.s, e: +d.e, sk: d.sk, ek: d.ek, ad: d.ad === "1", now: Date.now(), today}});
  const r = b.querySelector(".wrel");
  if (t && r) {{ r.textContent = t; r.className = "wrel " + c; r.hidden = false; }}
  const h = b.querySelector(".hline"), n = h ? holidayNote(d.sk, d.ek, today) : "";  // an exhibition at a museum, library… on holidays
  if (n) {{ h.innerHTML = n; h.hidden = false; }}
  if (d.geo) WX.fill(b, {{geo: d.geo.split(",").map(Number), s: +d.s, e: +d.e, sk: d.sk, ek: d.ek, ad: d.ad === "1",
    td: d.td ? JSON.parse(d.td) : null, mt: d.mt}});  // the weather line, at the visitor's time
}});
// "Terminy" of a contest: how long entries stay open, the bars and the days gone, at the visitor's time.
document.querySelectorAll(".tbox[data-ek]").forEach(b => {{
  const today = new Intl.DateTimeFormat("sv-SE", {{timeZone: "Europe/Warsaw"}}).format(new Date());
  const [t, c] = contestLabel({{sk: b.dataset.sk, ek: b.dataset.ek, nd: "nd" in b.dataset, today}});
  const r = b.querySelector(".wrel");
  if (r) {{ r.textContent = t; r.className = "wrel " + c; r.hidden = false; }}
  b.querySelectorAll("li[data-k]").forEach(li => {{
    li.classList.toggle("past", li.dataset.k < today);
    li.querySelector(".ttile").classList.toggle("now", li.dataset.k === today);
  }});
  b.querySelectorAll(".tseg[data-a]").forEach(s => {{
    const [h, p, n] = tlSeg(s.dataset.a, s.dataset.b, today, +s.dataset.cap);
    s.innerHTML = h; s.style.setProperty("--p", p); s.style.setProperty("--n", n);
  }});
}});
document.querySelectorAll(".fi[data-site]").forEach(t => t.insertAdjacentHTML("afterbegin", favHTML(t.dataset.site, t.dataset.name, "fav", t.dataset.pic)));
// Udostępnij: the system share sheet (phones, Windows, macOS, ChromeOS); where the browser has none, our panel.
const share = document.getElementById("share");
document.querySelectorAll("[data-share]").forEach(b => b.addEventListener("click", async () => {{
  const data = {{title: b.dataset.title, url: b.dataset.url}};
  if (navigator.share && (!navigator.canShare || navigator.canShare(data))) {{
    try {{ await navigator.share(data); return; }} catch (e) {{ if (e.name === "AbortError") return; }}
  }}
  share?.showModal();
}}));
// Dodaj do kalendarza: the apps (addcal_panel), the phone's own first. Without the script the button opens the .ics.
const addcal = document.getElementById("addcal");
if (addcal) {{
  const ua = navigator.userAgent;
  const rec = /Android/i.test(ua) ? "google"
    : /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? "apple" : null;
  const r = rec && addcal.querySelector('[data-k="' + rec + '"]');
  if (r) {{ r.classList.add("rec"); r.querySelector(".tx").insertAdjacentHTML("afterend", '<span class="pri">polecane</span>'); r.parentNode.prepend(r); }}
  document.querySelectorAll("[data-addcal]").forEach(b => b.addEventListener("click", ev => {{ ev.preventDefault(); addcal.showModal(); }}));
  addcal.addEventListener("click", ev => {{
    if (ev.target === addcal || ev.target.closest("[data-close]") || ev.target.closest("[data-k]")) addcal.close();
  }});
}}
// A phone number or an e-mail in the description: a click copies it (the buttons under the text call or write).
document.querySelectorAll(".desc .ct").forEach(b => b.addEventListener("click", () => {{
  const text = b.dataset.copy, msg = `Skopiowano ${{b.dataset.ct === "call" ? "numer" : "adres"}} ${{text}}`;
  const shown = () => {{
    let n = document.getElementById("ctoast");
    if (!n) {{ n = document.createElement("div"); n.id = "ctoast"; n.setAttribute("role", "status"); document.body.append(n); }}
    n.textContent = msg; n.classList.add("on"); clearTimeout(n.t); n.t = setTimeout(() => n.classList.remove("on"), 2600);
  }};
  const fallback = () => {{
    const ta = Object.assign(document.createElement("textarea"), {{value: text}});
    ta.style.cssText = "position:fixed;opacity:0"; document.body.append(ta); ta.select();
    try {{ document.execCommand("copy"); }} catch {{}}
    ta.remove(); shown();
  }};
  navigator.clipboard?.writeText ? navigator.clipboard.writeText(text).then(shown, fallback) : fallback();
}}));
share?.addEventListener("click", ev => {{
  if (ev.target === share || ev.target.closest("[data-close]")) return share.close();
  const c = ev.target.closest("[data-copy]"); if (!c) return;
  // Copy from the selected field right away (works in every browser during the click); the clipboard API only
  // when that is refused. Its promise can hang waiting for a permission, so the label does not wait for it.
  const input = share.querySelector("input");
  input.select();
  let done = false;
  try {{ done = document.execCommand("copy"); }} catch {{}}
  if (!done) navigator.clipboard?.writeText(input.value).catch(() => {{}});
  c.lastChild.textContent = "Skopiowano"; setTimeout(() => c.lastChild.textContent = "Kopiuj", 2000);
}});
"""


@cache
def _shared(base: str) -> dict[str, str]:
    """The pages' style and script, the same on each: two files beside them, not a copy in every page (28.12.2026: 90 KB of a
    page's 108, half of the whole site). {file name: its content}."""
    return {"strona.css": "\n".join([_tokens(), nawigacja.css(), STYLE, _lightbox()[0], _boxes()[0], _desc_css()]) + "\n",
            "strona.js": _tail_js(base)}


def _address(base: str, name: str) -> str:
    """The shared file's address with its version: a changed one is fetched at once, not when the browser's copy ends."""
    return f"/{name}?v={hashlib.sha1(_shared(base)[name].encode()).hexdigest()[:10]}"


def _page(base: str, path: str, title: str, desc: str, body: str, *, image: str | None = None,
          og_type: str = "website", ld: list[dict] = (), noindex: bool = False) -> str:
    url = f"{base}/{path}"
    meta = [
        f'<title>{escape(title)}</title>',
        f'<meta name="description" content="{escape(desc)}">',
        '<meta name="robots" content="noindex">' if noindex else f'<link rel="canonical" href="{escape(url)}">',
        f'<meta property="og:site_name" content="{SITE}">',
        '<meta property="og:locale" content="pl_PL">',
        f'<meta property="og:type" content="{og_type}">',
        f'<meta property="og:title" content="{escape(title)}">',
        f'<meta property="og:description" content="{escape(desc)}">',
        f'<meta property="og:url" content="{escape(url)}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{escape(title)}">',
        f'<meta name="twitter:description" content="{escape(desc)}">',
    ]
    # The event's poster when it has one, otherwise the site's own preview image. Facebook and the
    # messengers show no SVG (the library's posters are), so those get the site's image too.
    if is_svg(image):
        image = None
    img = image or f"{base}/og-image.png"
    meta += [f'<meta property="og:image" content="{escape(img)}">', f'<meta name="twitter:image" content="{escape(img)}">',
             f'<meta property="og:image:alt" content="{escape(title)}">']
    if not image:
        meta += ['<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
                 '<meta property="og:image:type" content="image/png">']
    meta += [_jsonld(d) for d in ld]
    return f"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
{chr(10).join(meta)}
<meta name="theme-color" content="#faf8f5">
<link rel="icon" href="{base}/favicon.ico" sizes="48x48">
<link rel="icon" href="{base}/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="{base}/apple-touch-icon.png">
{HEAD_JS}
<link rel="stylesheet" href="{_address(base, "strona.css")}">
<script src="{_address(base, "strona.js")}" defer></script>
{FONTS}
</head>
<body>
<header class="bar"><div class="wrap">
<a class="brand" href="/"><span class="logo" aria-hidden="true">{LOGO_SVG}</span><span><b>Tarnów – wydarzenia</b><small>Tarnów i 50 km dookoła</small></span></a>
<a class="btn tonal" href="/" aria-label="Kalendarz"><span class="ms">calendar_month</span><span class="bt">Kalendarz</span></a>
{nawigacja.sections()}
</div></header>
{nawigacja.menu()}
<main class="wrap">
{body}
</main>
<div class="wrap">{nawigacja.footer()}</div>
</body>
</html>
"""


# Every live event page has its event as a file beside it: /wydarzenie/<day>/<slug>/wydarzenie.ics. A real
# address served as text/calendar is what makes an iPhone offer "add this event"; a download link does not.
ICS_NAME = "wydarzenie.ics"

PAST, GONE = "past", "gone"  # archived pages (archive.py): the event took place / vanished from its sources

def _linkify(text: str) -> str:
    """Escaped text with its links: a source's [words](address) as those words (mdtext.LINK), a bare web address
    shortened like on the calendar (linkify())."""
    out, pos = [], 0
    for m in LINK.finditer(text):
        if m[1]:  # [Regulamin imprez MBP (PDF 600 KB)](https://…pdf)
            url, label, tail = m[2], m[1], ""
        else:
            raw = m[0]
            url = raw.rstrip(".,;:!?)»”'")
            label, tail = re.sub(r"^https?://(www\.)?", "", url), raw[len(url):]
            if len(label) > 42:
                label = label[:40] + "…"
        out += [escape(text[pos:m.start()]), f'<a href="{escape(url)}" target="_blank" rel="noopener nofollow">{escape(label)}</a>',
                escape(tail)]
        pos = m.end()
    return "".join(out) + escape(text[pos:])


def venue_of(e: Event) -> Venue | None:
    """The drawn venue of an event: set by the pipeline; archived events (no field) are matched again."""
    if e.venue:
        return BY_KEY.get(e.venue)
    return match_venue(e) if (e.location_name or e.address) else None


MON_SHORT = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]
# A collapsed exhibition (series.py) says its usual hours at the start of its description.
USUAL = re.compile(r"^Trwa [^\n]*?, zwykle (\d{2}:\d{2}(?:–\d{2}:\d{2})?(?: i \d{2}:\d{2}(?:–\d{2}:\d{2})?)*)\.")
USUAL_LINE = re.compile(USUAL.pattern + r"\s*")


def when_box(e: Event, cat: str, museum: bool = False) -> str:
    """"Kiedy", as in the calendar's whenHTML(): the day as tiles in the category's colour (two for several days),
    the hours big beside them; the label (dziś, jutro, trwa…) is filled in by the page's script. An exhibition at a museum,
    culture centre or library (places.holiday_note) gets a line for the holidays near the visitor's day, filled in by the script too."""
    s = e.start.astimezone(TZ)
    end = e.end.astimezone(TZ) if e.end else None
    if e.all_day:  # the model's all-day end is the last day itself
        last = end.date() if end and end.date() > s.date() else s.date()
        multi, end_dt = last > s.date(), datetime.combine(last, time(23, 59, 59), TZ)
    else:
        end_dt = end or s + timedelta(hours=2)
        multi = end_dt - s > timedelta(hours=20)  # a night show ending after midnight stays one day
        last = ((end_dt - timedelta(days=1)).date() if (end_dt.hour, end_dt.minute) == (0, 0) else end_dt.date()) if multi else s.date()

    def tile(d) -> str:
        return f'<div class="wtile"><span>{DAYS_SHORT[d.weekday()]}</span><b>{d.day}</b><span>{MON_SHORT[d.month - 1]}</span></div>'

    if multi:
        usual = USUAL.match(e.description or "")
        days = (last - s.date()).days + 1
        tm = (f"zwykle {usual[1]}" if usual else f"{s:%H:%M} – {end_dt:%H:%M}" if not e.all_day
              else f"{days} dni" if days <= 14 else f"do {last.day} {MONTHS[last.month - 1]}")
        date = f"{s.day} {MONTHS[s.month - 1]} {s.year} – {last.day} {MONTHS[last.month - 1]} {last.year}"  # the tiles say the weekdays
        tiles = tile(s.date()) + '<span class="ms warr">arrow_forward</span>' + tile(last)
    else:
        tm = "cały dzień" if e.all_day else f"{s:%H:%M}" + (f" – {end:%H:%M}" if end and end.date() == s.date() else "")
        date, tiles = long_date(s.date()), tile(s.date())
    ms = lambda d: int(d.timestamp() * 1000)
    # The weather line (kalendarz.html WX): where, and for a trip where it goes (trips.py) and where it leaves from.
    wx = (f' data-geo="{e.lat:.4f},{e.lon:.4f}"' + (f' data-td="{escape(json.dumps(e.destinations, ensure_ascii=False))}" '
          f'data-mt="{escape(e.town or "Tarnów")}"' if e.destinations else "")) if e.lat is not None else ""
    return (f'<section class="wbox" style="{cat_vars(cat)}" data-s="{ms(s)}" data-e="{ms(end_dt)}" data-sk="{s.date().isoformat()}" '
            f'data-ek="{last.isoformat()}" data-ad="{int(e.all_day)}"{wx}><div class="wtiles">{tiles}</div>'
            f'<div class="wtx"><span class="plab">Kiedy</span><div class="wtime">{escape(tm)}</div><div class="wdate">{escape(date)}</div></div>'
            '<span class="wrel" hidden></span>' + ('<div class="hline" hidden></div>' if multi and museum else "") + '</section>')


_MON3 = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]


def tl_seg(a: date, b: date, today: date, cap: int) -> tuple[str, float, int]:
    """As the pages' tlSeg() (kalendarz.html): the stretch between two dates as a bar filled up to today, with dots, one
    a day while they fit, else cap spread evenly; today a knob in its place. (inner HTML, filled 0..1, dots)"""
    days = (b - a).days
    if days <= 0:
        return '<span class="fill"></span>', 1.0 if today >= b else 0.0, 0
    n = max(0, min(days - 1, cap))
    p = min(1.0, max(0.0, (today - a).days / days))
    mid = a < today < b
    out = ['<span class="fill"></span>']
    for i in range(1, n + 1):
        x = i / (n + 1)
        day = a + timedelta(days=int(x * days + 0.5))  # Math.round
        if mid and abs(x - p) < 0.5 / (n + 1):
            continue
        out.append(f'<i class="{"on" if day <= today else ""}" style="--x:{round(x, 4):g}" '
                   f'title="{"ok. " if days - 1 > cap else ""}{day.day} {_MON3[day.month - 1]}"></i>')
    if mid:
        out.append(f'<b style="--x:{round(p, 4):g}" title="dziś"></b>')
    return "".join(out), round(p, 4), n


def tl_grid(n: int, i: int) -> tuple[str, int, str, str]:
    """As tlGrid(): the grid of n dates. (columns, tile column, text columns, stretch columns) of date i."""
    cols = "var(--tw) 1fr" if n == 1 else "var(--tw) 2fr " * (n - 2) + "var(--tw) 1fr 1fr var(--tw)"
    c = 1 if n == 1 else 2 * i + 1 if i < n - 1 else 2 * n
    tc = "1 / span 2" if n == 1 else f"{c} / span 2" if i < n - 1 else f"{c - 1} / span 2"
    return cols, c, tc, f"{c + 1}" if i < n - 2 else f"{c + 1} / span 2"


def timeline_box(e: Event, links: dict[str, str] | None = None, today: date | None = None) -> str:
    """A contest's "Terminy", as in the calendar's timelineHTML(): one tile per day of its dates (contest.finish), the
    last day of entries filled, a final of its own linked to its page (links: uid -> path), between two dates a bar
    filled up to today with dots (tl_seg); the label (jeszcze 9 dni…), the bars and days gone are set again by the
    page's script at the visitor's time (data-k, data-a/b)."""
    links = links or {}
    today = today or datetime.now(TZ).date()
    last = contest_deadline(e)
    first = e.start.astimezone(TZ).date()
    days: list[dict] = []
    nd = open_ended(e)  # no last day of entries named: none is shown
    for d, what, uid, dl in (e.contest or {}).get("tl") or [[first.isoformat(), "ogłoszenie", None, 0] if nd
                                                            else [last.isoformat(), "koniec zgłoszeń", None, 1]]:
        month = len(d) == 7
        k = d + "-28" if month else d[:10]
        item = {"what": what, "uid": uid, "dl": bool(dl), "hm": d[11:16] if len(d) > 10 else ""}
        same = next((x for x in days if x["k"] == k and x["month"] == month), None)
        if same:
            same["items"].append(item)
            same["dl"] = same["dl"] or item["dl"]
        else:
            days.append({"k": k, "month": month, "dl": item["dl"], "items": [item]})

    def tile(x: dict) -> str:
        day = date.fromisoformat(x["k"])
        if x["month"]:
            return f'<div class="ttile m"><b>{_MON3[day.month - 1]}</b><span>{day.year}</span></div>'
        return (f'<div class="ttile{" now" if day == today else ""}"><span>{DAYS_SHORT[day.weekday()]}</span><b>{day.day}</b>'
                f'<span>{MON_SHORT[day.month - 1]}</span></div>')

    def line(i: dict) -> str:
        what = escape(i["what"])
        if i["uid"] and i["uid"] in links:
            what = f'<a href="/{escape(links[i["uid"]])}">{what}<span class="ms">arrow_forward</span></a>'
        hm = f'<small>{i["hm"]}</small>' if i["hm"] else ""
        return f'<span class="tw{" dlw" if i["dl"] else ""}">{hm}{what}</span>'

    n = len(days)
    cap = 7 if n == 2 else 5  # tlCap()
    lis = []
    for i, x in enumerate(days):
        cols, c, tc, sc = tl_grid(n, i)
        seg = ""
        if i < n - 1:
            a, b = date.fromisoformat(x["k"]), date.fromisoformat(days[i + 1]["k"])
            inner, p, dots = tl_seg(a, b, today, cap)
            seg = (f'<div class="tseg" data-a="{a.isoformat()}" data-b="{b.isoformat()}" data-cap="{cap}" '
                   f'style="--sc:{sc};--p:{p:g};--n:{dots}">{inner}</div>')
        past = x["k"] < today.isoformat() and not x["month"]
        lis.append(f'<li class="{"dl" if x["dl"] else ""}{" past" if past else ""}"{"" if x["month"] else f' data-k="{x["k"]}"'} '
                   f'style="--c:{c};--tc:{tc};--r:{2 * i + 1}">{tile(x)}'
                   f'<div class="tws">{"".join(line(i) for i in sorted(x["items"], key=lambda i: i["hm"]))}</div>{seg}</li>')
    return (f'<section class="tbox" style="{cat_vars("konkursy")}" data-sk="{first.isoformat()}" data-ek="{last.isoformat()}"{" data-nd" if nd else ""}>'
            '<div class="thead"><span class="plab">Terminy</span><span class="wrel" hidden></span></div>'
            f'<ol class="tline{" vert" if n >= 4 else ""}" style="--cols:{tl_grid(n, 0)[0]}">{"".join(lis)}</ol></section>')


def prize_box(e: Event) -> str:
    """A contest's prize box, as in the calendar's prizeHTML(): what there is to win, how to enter (an e-mail or phone
    becomes the description's link, mdtext), facts."""
    k = e.contest or {}
    if not k.get("pr"):
        return ""
    places = ('<div class="kw3-pl">' + "".join(f'<span><b>{escape(m)}</b>{escape(v)}</span>' for m, v in k["pl"]) + "</div>"
              if k.get("pl") else "")
    tiles = []
    for icon, words, *post in k.get("how") or []:
        if post:  # a comment or like: the post, in a new tab (contest.social)
            tiles.append(f'<a class="khtile link post" href="{escape(post[0])}" target="_blank" rel="noopener nofollow"><span class="top">'
                         f'<span class="ms">{escape(icon)}</span><small>{escape(post[1])}</small><span class="ms oi">open_in_new</span></span>'
                         f'<b>{escape(words)}</b></a>')
            continue
        found: list[tuple[str, str, str]] = []
        md_contacts(escape(words), found)
        if found:
            kind, link, label = found[0]
            tiles.append(f'<a class="khtile link" href="{escape(link)}"><span class="ms">{kind}</span>'
                         f'<small>{"Zadzwoń" if kind == "call" else "Napisz"}</small><b>{escape(label)}</b></a>')
        else:
            tiles.append(f'<span class="khtile"><span class="ms">{escape(icon)}</span>{escape(words)}</span>')
    how = ""
    if tiles or k.get("task") or k.get("rules"):
        how = ('<div class="khlab">Jak się zgłosić</div>'
               + (f'<div class="ktask"><span class="ms">assignment</span><span>{escape(k["task"])}</span></div>' if k.get("task") else "")
               + (f'<div class="khow2">{"".join(tiles)}</div>' if tiles else "")
               + (f'<a class="krules" href="{escape(k["rules"][1])}" target="_blank" rel="noopener nofollow"><span class="ms">description</span>'
                  f'{escape(k["rules"][0])}<span class="ms">open_in_new</span></a>' if k.get("rules") else ""))
    f = k.get("fa") or {}
    rows = [(i, label, f[key]) for i, label, key in (
        ("savings", "Pula nagród", "value"), ("inventory_2", "Liczba nagród", "count"), ("how_to_vote", "Wybór zwycięzcy", "pick"),
        ("category", "Kategorie", "cats"), ("rule", "Limit zgłoszeń", "limit"), ("handshake", "Fundator", "fund")) if f.get(key)]
    facts = ('<dl class="kfacts">' + "".join(f'<div><dt><span class="ms">{i}</span>{label}</dt><dd>{escape(v)}</dd></div>'
                                              for i, label, v in rows) + "</dl>") if rows else ""
    return (f'<section class="kw3" style="{cat_vars("konkursy")}"><span class="kstamp">Do wygrania</span>'
            f'<div class="kw3-row"><div class="kw3-pr">{escape(k["pr"])}</div><span class="ms f kw3-ico">featured_seasonal_and_gifts</span></div>'
            + (f'<div class="kprd">{escape(k["prd"])}</div>' if k.get("prd") else "") + places
            + (f'<div class="ksep"></div>{how}{facts}' if how or facts else "") + "</section>")


def ticket_box(p: Price | None, tickets: str | None) -> str:
    """"Bilety", as in the calendar's ticketHTML(): the tidy amount (prices.py) and the shop's button on a stub."""
    if p is None:
        return ""
    buy = (f'<div class="cstub"><a class="cbuy" href="{escape(tickets)}" target="_blank" rel="noopener nofollow">{escape(p.action)}'
           '<span class="ms">open_in_new</span></a></div>') if p.action and tickets else ""
    detail = f'<div class="cdet">{escape(p.detail)}</div>' if p.detail else ""
    return (f'<section class="cbox{" free" if p.free else ""}"><div class="cmain"><div class="cico"><span class="ms">'
            f'{"redeem" if p.free else "confirmation_number"}</span></div><div class="ctx"><span class="plab">{"Wstęp" if p.free else "Bilety"}'
            f'</span><div class="camt{" txt" if p.words else ""}">{escape(p.amount)}</div>{detail}</div></div>{buy}</section>')


def place_box(e: Event, v: Venue | None, count: int = 0) -> str:
    """"Miejsce", as in the calendar's placeHTML(): name, address, the map apps and a drawing, the venue's own
    (venues.py) or its kind of place's (places.py). A drawn venue also links its page."""
    name, addr, kind = place(e, v)
    if v:
        q, lat, lon = f"{v.name}, {v.address}", v.lat, v.lon
    else:
        q, lat, lon = (f"{name}, {addr}" if addr else f"{e.lat},{e.lon}" if e.lat is not None else name), e.lat, e.lon
    line = (f'<div class="paddr">{escape(addr)}</div>' if addr
            else '<div class="paddr unk">Dokładne miejsce nie jest podane</div>' if kind == "miasto" else "")
    more = (f'<a class="pmore" href="/miejsce/{v.key}/"><span class="ms">calendar_month</span>Wszystkie wydarzenia tutaj'
            f'{f" ({count})" if count else ""}<span class="ms">arrow_forward</span></a>') if v else ""
    art = f"/miejsca/{v.key}.svg" if v else f"/miejsca/rodzaj/{kind}.svg"
    return (f'<section class="pbox"><div class="ptx"><span class="plab">Miejsce</span><h2 class="pname">{escape(name)}</h2>{line}'
            f'{map_pills(q, lat, lon)}{more}</div><img class="part" src="{art}" alt="" width="170" height="170"></section>')


def aud_box(e: Event) -> str:
    """"Dla kogo", as in the calendar's audHTML(): one line after the boxes, the tag naming the group and the organiser's
    words; it opens to their quote and the groups when there is more to say (audience.py)."""
    a = audience_display(e.audience)
    if not a:
        return ""
    tile = (f'<span class="aud-tile age">{escape(a["y"])}</span>' if a["y"]
            else f'<span class="aud-tile"><span class="ms f">{escape(a["i"])}</span></span>')
    head = f'{tile}<span class="aud-tag">{escape(a["t"])}</span><span class="aud-line">{escape(a["l"] or "")}</span>'
    if not a["q"] and len(a["c"]) < 2:
        return f'<div class="aud acc-{a["k"]}"><div class="aud-sum">{head}</div></div>'
    chips = "".join(f'<span class="aud-chip{"" if known else " new"}"><span class="ms">{escape(i)}</span>{escape(n)}</span>'
                    for n, i, known in a["c"])
    quote = f'<div class="aud-q">„{escape(a["q"])}”</div>' if a["q"] else ""
    chips = f'<div class="aud-chips">{chips}</div>' if chips else ""
    more = f'<div class="aud-more">{quote}{chips}</div>'
    return (f'<details class="aud acc-{a["k"]}"><summary class="aud-sum">{head}<span class="ms aud-x">expand_more</span>'
            f'</summary>{more}</details>')


def map_pills(q: str, lat: float | None, lon: float | None) -> str:
    """Google Maps finds a venue by name, OpenStreetMap opens at the pin. Pill buttons with the apps' icons
    (web/mapy: Google Maps icon, public domain; OpenStreetMap logo, Ken Vermette, CC BY-SA 3.0)."""
    links = [f'<a class="mpill" href="https://www.google.com/maps/search/?api=1&amp;query={quote(q)}" target="_blank" rel="noopener">'
             '<img src="/mapy/google.svg" alt="" width="14" height="20">Mapy Google</a>']
    if lat is not None and lon is not None:
        links.append(f'<a class="mpill" href="https://www.openstreetmap.org/?mlat={lat:.5f}&amp;mlon={lon:.5f}#map=17/{lat:.5f}/{lon:.5f}" '
                     'target="_blank" rel="noopener"><img src="/mapy/openstreetmap.svg" alt="" width="20" height="20">OpenStreetMap</a>')
    return f'<span class="mpills">{"".join(links)}</span>'


def _plural(n: int) -> str:
    return "wydarzenie" if n == 1 else "wydarzenia" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "wydarzeń"


def _card(o: Event, p: str, dated: bool) -> str:
    """A poster card like the calendar's grid (cardHTML()): picture or colour block, time, title, place."""
    t = o.start.astimezone(TZ)
    c = o.categories[0] if o.categories else "inne"
    time = "Cały dzień" if o.all_day else f"{t:%H:%M}"
    day = f"<small>{DAYS_SHORT[t.weekday()]} {t.day}.{t.month:02d}</small>" if dated else ""
    img = (f'<img src="{escape(o.image)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" '
           f'onerror="this.parentNode.classList.remove(\'img\');this.remove()">') if o.image else ""
    place = o.location_line()
    return (f'<a class="card" href="/{p}" style="{cat_vars(c)}"><div class="media{" img" if o.image else ""}">{img}'
            f'<span class="ms glyph" aria-hidden="true">{ICONS.get(c, "event")}</span>'
            f'<span class="lbl"><span class="ms f">{ICONS.get(c, "event")}</span>{escape(SHORT.get(c, "Inne"))}</span>'
            f'<span class="tbig">{day}{time}</span></div>'
            f'<div class="body">'
            + f'<h3>{escape(o.title)}</h3>'
            + (f'<div class="place"><span class="ms">location_on</span><span>{escape(place)}</span></div>' if place else "")
            + '</div></a>')


def event_page(base: str, e: Event, path: str, siblings: list[tuple[Event, str]], *, screening: bool = False,
               status: str | None = None, venue_counts: dict[str, int] | None = None,
               links: dict[str, str] | None = None, why: str | None = None) -> str:
    """status PAST or GONE: an archived page; siblings are then upcoming events to go to instead. why "far": a GONE
    event the build dropped for its place (archive.py)."""
    from .pipeline import read_more, short_desc  # one cut-off rule for the calendar and these pages

    s = e.start.astimezone(TZ)
    place = e.location_line()
    v = venue_of(e)
    cats = [CATEGORIES.get(c, c) for c in e.categories]
    title = f"{'[ODWOŁANE] ' if e.cancelled else ''}{e.title} – {s.day} {MONTHS[s.month - 1]} {s.year}" \
            f"{', ' + e.town if e.town else ''} | {SITE}"
    text = md_plain(e.description)  # meta tags and schema.org get the words, without the Markdown
    desc = _desc(f"{when_text(e)}{'. ' + place if place else ''}. {text or ', '.join(cats)}", 160)
    src = e.all_sources()
    url = f"{base}/{path}"

    loc: dict = {"@type": "Place", "name": v.name if v else e.location_name or e.town or "Tarnów",
                 "address": {"@type": "PostalAddress", "addressLocality": e.town or "Tarnów",
                             "addressCountry": "PL", **({"streetAddress": e.address} if e.address else {})}}
    if e.lat is not None:
        loc["geo"] = {"@type": "GeoCoordinates", "latitude": round(e.lat, 5), "longitude": round(e.lon, 5)}
    ld: dict = {
        "@context": "https://schema.org", "@type": "Event", "name": e.title,
        "startDate": s.date().isoformat() if e.all_day else s.isoformat(),
        "eventStatus": "https://schema.org/EventCancelled" if e.cancelled else "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "location": loc, "url": url, "inLanguage": "pl",
    }
    if e.end:
        ld["endDate"] = e.end.astimezone(TZ).date().isoformat() if e.all_day else e.end.astimezone(TZ).isoformat()
    if e.description:
        ld["description"] = _desc(text, 500)
    if e.image:
        ld["image"] = [e.image, *e.images]
    if e.tickets and not status:
        ld["offers"] = {"@type": "Offer", "url": e.tickets, "availability": "https://schema.org/InStock"}
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Kalendarz", "item": f"{base}/"},
        {"@type": "ListItem", "position": 2, "name": e.title},
    ]}

    main_cat = e.categories[0] if e.categories else "inne"
    chips = "".join(f'<span class="cat" style="{cat_vars(c)}"><span class="ms f">{ICONS.get(c, "event")}</span>'
                    f'{escape(CATEGORIES.get(c, c))}</span>' for c in e.categories)
    if is_long(e) and not is_contest(e):  # a contest's weeks of entries are no long event
        chips += f'<span class="cat" style="{cat_vars("wystawy")}"><span class="ms">museum</span>trwa długo</span>'
    if e.cancelled:
        chips += '<span class="cat xb">Odwołane</span>'

    # "Kiedy", "Miejsce" and "Bilety" right under the title, as in the calendar's event sheet. The ticket shop's
    # button is in "Bilety"; an archived or cancelled event's tickets are not for sale.
    contest = is_contest(e)  # "Terminy" for "Kiedy", the prize box for "Bilety" (contest.py)
    boxes = ((timeline_box(e, links) if contest else when_box(e, main_cat, holiday_note(e, v)))
             + (place_box(e, v, (venue_counts or {}).get(v.key, 0) if v else 0) if v or e.location_name or e.address or e.town else "")
             + (prize_box(e) if contest else ticket_box(price_parts(shown_price(e), e.tickets, can_buy=not (status or e.cancelled)), e.tickets))
             + aud_box(e))

    desc_html = ""
    if e.description:
        # The usual hours of a collapsed exhibition are in "Kiedy" already.
        body = USUAL_LINE.sub("", e.description, count=1)
        if src[0].url == f"{base}/":
            # Our own event's text (sources/private_sheet.py) is whole here: there is no other page to read on.
            desc_html = md_desc(body, _linkify, cat=main_cat)
        else:
            more = (f'<a class="more" href="{escape(src[0].url)}" target="_blank" rel="noopener nofollow">Czytaj dalej'
                    f'<span class="ms">open_in_new</span></a>') if read_more(e) else ""
            desc_html = md_desc(short_desc(body) or "", _linkify, more, main_cat)

    # An archived page: one main action, full width, to the calendar's upcoming events (buying a ticket is in
    # "Bilety"). Below it the secondary actions as equal tiles in one row.
    cta = ""
    if status:
        cta = ('<a class="cta" href="/"><span class="ms">calendar_month</span>Zobacz nadchodzące wydarzenia'
               '<span class="ms ext">chevron_right</span></a>')
    acts = []
    if not status:
        acts.append(f'<a class="act" href="/#e={escape(e.uid)}"><span class="ms">calendar_month</span>'
                    '<span>Pokaż w kalendarzu</span></a>')
        if not e.cancelled:  # opens addcal_panel; without the script, the event's .ics (write_seo)
            acts.append(f'<a class="act pri" href="/{escape(path)}{ICS_NAME}" data-addcal>'
                        '<span class="ms">event_available</span><span>Dodaj do kalendarza</span></a>')
    acts.append(f'<button class="act" type="button" data-share data-url="{escape(url)}" data-title="{escape(e.title)}">'
                '<span class="ms">share</span><span>Udostępnij</span></button>')
    actions = (f'<div class="actions" style="{cat_vars(main_cat)}">{cta}<div class="acts{" one" if len(acts) == 1 else ""}" '
               f'style="--n:{len(acts)}">{"".join(acts)}</div></div>')

    note = ""
    if status == GONE and why == "far":
        # Nothing says it was cancelled: it is only outside the area this calendar covers.
        note = ('<p class="note"><span class="ms">location_off</span><span>Nie śledzimy już tego wydarzenia – odbywa się '
                'poza okolicą Tarnowa. Aktualne informacje znajdziesz na stronie organizatora.</span></p>')
    elif status == GONE:
        # Its sources no longer list it: cancelled or moved, or only gone from the listing we read (an aggregator).
        note = ('<p class="note"><span class="ms">event_busy</span><span>Tego wydarzenia nie ma już w źródłach, z których '
                'je pobieramy. Mogło zostać odwołane albo przeniesione, ale mogło też po prostu zniknąć z serwisu, '
                'który je ogłaszał. Aktualne informacje znajdziesz na stronie organizatora.</span></p>')
    elif status == PAST and not e.cancelled:
        note = '<p class="note"><span class="ms">history</span><span>To wydarzenie już się odbyło.</span></p>'

    def host(u: str) -> str:
        return (urlsplit(u).hostname or "").removeprefix("www.")

    def source_row(i: int, r) -> str:
        # Our own events (sources/private_sheet.py) name our front page as their source: that row links
        # this page itself, in the same tab.
        own = r.url == f"{base}/"
        url = f"{base}/{path}" if own else r.url
        attrs = "" if own else ' target="_blank" rel="noopener nofollow"'
        name, pic = fbpages.label(r.source_name), fbpages.shown(r)  # a Facebook Page: its bare name and picture
        return (f'<a href="{escape(url)}"{attrs}><span class="fi" data-site="{escape(url)}" data-name="{escape(name)}"'
                + (f' data-pic="{escape(pic)}"' if pic else "") + '></span>'
                f'<div><b>{escape(name)}</b><small>{escape(host(url))}</small></div>'
                + ('<span class="pri">główne</span>' if i == 0 else "")
                + ("" if own else '<span class="ms">open_in_new</span>') + '</a>')

    sources = "".join(source_row(i, r) for i, r in enumerate(src))

    more = ""
    if siblings:
        heading = "Inne seanse" if screening else "Nadchodzące wydarzenia" if status else "Tego samego dnia"
        cards = "".join(_card(o, p, bool(screening or status)) for o, p in siblings[:12])
        more = (f'<section class="more-sec"><h2 class="sec">{heading}<span class="cnt">{min(len(siblings), 12)}</span>'
                f'<span class="line"></span></h2><div class="grid">{cards}</div></section>')

    pics = [e.image, *e.images] if e.image else []
    many = len(pics) > 1  # the poster, then the description's pictures (a programme, a price list): a collage
    img = zoom = ""
    if many:
        img, zoom = collage(pics, e.title), f' data-pics="{escape(json.dumps(pics))}"'
    elif e.image:
        fail = "onerror=\"this.closest('.poster').classList.add('noimg');this.remove()\""
        img = (f'<img class="bg" src="{escape(e.image)}" alt="" referrerpolicy="no-referrer" {fail}>'
               f'<img class="fg" src="{escape(e.image)}" alt="{escape(e.title)}" referrerpolicy="no-referrer" {fail}>')
        zoom = f' data-zoom="{escape(e.image)}" data-alt="{escape(e.title)}" role="button" tabindex="0" aria-label="Powiększ zdjęcie"'
    poster = (f'<div class="poster{" noimg" if not e.image else f" cl n{min(3, len(pics))}" if many else ""}" style="{cat_vars(main_cat)}"{zoom}>{img}'
              f'<span class="ms glyph" aria-hidden="true">{ICONS.get(main_cat, "event")}</span>'
              + (f'<div class="pdate"><span>{"ogłoszony" if open_ended(e) else "zgłoszenia do"}</span><b>{dl.day}</b><span>{MONTHS[dl.month - 1]} {dl.year}</span></div></div>'
                 if (dl := (s.date() if open_ended(e) else contest_deadline(e)) if is_contest(e) else None)  # its first day is when it was announced
                 else f'<div class="pdate"><span>{DAYS[s.weekday()]}</span><b>{s.day}</b><span>{MONTHS[s.month - 1]} {s.year}</span></div></div>'))

    # The date opens that day in the calendar; a long exhibition is on today's page anyway, and an
    # archived event's day has left the calendar.
    day = "/" if is_long(e) or status or is_contest(e) else f"/#dzien={s.date().isoformat()}"
    crumb = "Konkursy" if is_contest(e) else "Wydarzenia wielodniowe" if is_long(e) else escape(long_date(s.date()))
    body = f"""<nav class="crumbs" aria-label="Okruszki"><a href="/">Kalendarz</a><span class="ms" aria-hidden="true">chevron_right</span><a href="{day}">{crumb}</a></nav>
<article class="ev{" x" if e.cancelled else ""}">
{poster}
<div class="main">
<div class="catrow">{chips}</div>
<h1>{escape(e.title)}</h1>
{boxes}
{note}{desc_html}
{actions}
<h2 class="sec">Źródła<span class="cnt">{len(src)}</span><span class="line"></span></h2>
<p class="czyt"><span class="ms" aria-hidden="true">menu_book</span>{READ_CONTEST if is_contest(e) else READ_EVENT}</p>
<div class="srcs">{sources}</div>
{churches.credit_html(e.image)}</div>
</article>
{more}
{share_panel(url, e.title)}{addcal_panel(e, url, f"/{path}{ICS_NAME}") if not status and not e.cancelled else ""}"""
    # A removed event, or a cancelled one now past, is of no use to anyone searching: drop it from the index.
    hide = screening or status == GONE or (status == PAST and e.cancelled)
    return _page(base, path, title, desc, body, image=e.image, og_type="article",
                 ld=[crumbs] if status == GONE else [ld, crumbs], noindex=hide)


def venue_page(base: str, v: Venue, items: list[tuple[Event, str]], counts: dict[str, int], screenings: int = 0) -> str:
    """/miejsce/<key>/: the venue's drawing, address and map buttons, its upcoming events as a list,
    the other drawn venues as tiles."""
    path = f"miejsce/{v.key}/"
    n = len(items)

    def li(e: Event, p: str) -> str:
        t, c = e.start.astimezone(TZ), (e.categories[0] if e.categories else "inne")
        thumb = (f'<img class="th" src="{escape(e.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" '
                 f'onerror="this.remove()">') if e.image else '<span class="th"></span>'
        return (f'<a class="vli" href="/{p}" style="{cat_vars(c)}"><span class="d">{t.day}<small>{DAYS_SHORT[t.weekday()]} · '
                f'{MONTHS[t.month - 1][:3]}</small></span><span><b>{escape(e.title)}</b><span class="h">'
                f'{"cały dzień" if e.all_day else f"{t:%H:%M}"} · <span class="ms f">{ICONS.get(c, "event")}</span>'
                f'{escape(SHORT.get(c, "Inne"))}{" · " + escape(p_) if (p_ := shown_price(e)) else ""}</span></span>{thumb}'
                '<span class="ms">chevron_right</span></a>')

    rows = "".join(li(e, p) for e, p in items) or '<p class="vnone">Na razie nie ma tu zapowiedzianych wydarzeń.</p>'
    if screenings:
        rows += f'<p class="vnone">Do tego {screenings} seansów kina – w kalendarzu, w zakładce Kino.</p>'
    tiles = "".join(
        f'<a class="otile" href="/miejsce/{o.key}/"><span class="art"><img src="/miejsca/{o.key}.svg" alt="" loading="lazy"></span>'
        f'<b>{escape(o.name)}</b><small>{f"{counts[o.key]} {_plural(counts[o.key])}" if counts.get(o.key) else "brak zapowiedzi"}</small></a>'
        for o in VENUES if o.key != v.key)
    body = f"""<nav class="crumbs" aria-label="Okruszki"><a href="/">Kalendarz</a><span class="ms" aria-hidden="true">chevron_right</span><span>Miejsca</span><span class="ms" aria-hidden="true">chevron_right</span><span>{escape(v.short)}</span></nav>
<section class="vhero"><img src="/miejsca/{v.key}.svg" alt="{escape(v.name)}" width="280" height="280"><div>
<h1>{escape(v.name)}</h1>
<div class="vmeta"><span><span class="ms">location_on</span>{escape(v.address)}</span><span><span class="ms">calendar_month</span>{n} {_plural(n)} w kalendarzu</span></div>
{map_pills(f"{v.name}, {v.address}", v.lat, v.lon)}</div></section>
<div class="vlist"><h2 class="sec">Najbliższe<span class="cnt">{n}</span><span class="line"></span></h2>{rows}</div>
<section class="more-sec"><h2 class="sec">Inne miejsca<span class="line"></span></h2><div class="otiles">{tiles}</div></section>
<p class="vcredit">Rysunek: {"na podstawie zdjęcia – " + escape(v.credit) if v.credit else "własny, na podstawie zdjęć budynku"}.
Ikona OpenStreetMap: Ken Vermette, CC BY-SA 3.0.</p>"""
    ld = {"@context": "https://schema.org", "@type": "Place", "name": v.name, "url": f"{base}/{path}",
          "address": {"@type": "PostalAddress", "streetAddress": v.address.rsplit(", ", 1)[0], "addressLocality": "Tarnów",
                      "addressCountry": "PL"},
          "geo": {"@type": "GeoCoordinates", "latitude": v.lat, "longitude": v.lon}}
    desc = f"{v.name}, {v.address}: " + (f"{n} {_plural(n)} w kalendarzu" if n else "wydarzenia w Tarnowie") + "."
    return _page(base, path, f"{v.name} – wydarzenia | {SITE}", desc, body, image=f"{base}/miejsca/{v.key}.svg", ld=[ld])


def source_page(base: str, path: str, name: str, url: str, events: list[Event], paths: dict[str, str], pic: str | None = None) -> str:
    """/zrodlo/<id>/: what one source gave, by day, opened by its counter on zrodla.html (site.source_pages). The rows are the
    venue page's, with the hour where that has the day. paths: uid -> its page here; an event without one opens its source.
    pic: a Facebook Page's key, for its picture (fbpages.py)."""
    n = len(events)

    def li(e: Event) -> str:
        t, last, c = e.start.astimezone(TZ), e.last_day, (e.categories[0] if e.categories else "inne")
        until = f"<small>do {last.day}.{last:%m}{f'.{last.year}' if last.year != t.year else ''}</small>" if last > e.day else ""
        own = e.uid in paths
        link = f'href="/{paths[e.uid]}"' if own else f'href="{escape(e.all_sources()[0].url)}" target="_blank" rel="noopener nofollow"'
        place = e.location_name or e.town or ""
        if e.town and e.town.lower() not in place.lower():
            place += f", {e.town}"
        return (f'<a class="vli" {link} style="{cat_vars(c)}"><span class="d{" al" if e.all_day else ""}">'
                f'{"cały dzień" if e.all_day else f"{t:%H:%M}"}{until}</span>'
                f'<span><b>{"[ODWOŁANE] " if e.cancelled else ""}{escape(e.title)}</b><span class="h"><span class="ms f">{ICONS.get(c, "event")}</span>'
                f'{escape(SHORT.get(c, "Inne"))}{" · " + escape(place) if place else ""}</span></span>'
                f'<span class="ms">{"chevron_right" if own else "open_in_new"}</span></a>')

    days: dict[date, list[Event]] = {}
    for e in sorted(events, key=lambda e: (e.day, not e.all_day, e.start, e.title)):
        days.setdefault(e.day, []).append(e)
    lists = "".join(f'<section class="zday"><h2 class="sec">{long_date(d)}<span class="line"></span></h2>'
                    f'<div class="vlist">{"".join(map(li, l))}</div></section>' for d, l in days.items())
    tile = f'<span class="fi" data-site="{escape(url)}" data-name="{escape(name)}"' + (f' data-pic="{escape(pic)}"' if pic else "") + "></span>"
    body = f"""<nav class="crumbs" aria-label="Okruszki"><a href="/">Kalendarz</a><span class="ms" aria-hidden="true">chevron_right</span><a href="/zrodla.html">Źródła</a></nav>
<div class="zhead">{tile}<div><h1>{escape(name)}</h1><p>{n} {_plural(n)}</p></div>
<a class="btn tonal" href="{escape(url)}" target="_blank" rel="noopener"><span class="ms">open_in_new</span>Strona źródła</a></div>
{lists}"""
    return _page(base, path, f"{name} – wydarzenia ze źródła | {SITE}", f"{name}: {n} {_plural(n)} w kalendarzu.", body, noindex=True)


def collage(pics: list[str], title: str) -> str:
    """An event's pictures side by side, three at most: the same markup as PICS.tiles() in kalendarz.html."""
    more = f'<span class="more" aria-hidden="true">+{len(pics) - 3}</span>' if len(pics) > 3 else ""
    return "".join(f'<div class="ph" data-zoom="{escape(p)}" data-alt="{escape(title)}" role="button" tabindex="0" aria-label="Powiększ zdjęcie {i} z {len(pics)}">'
                   f'<img src="{escape(p)}" alt="{escape(title) if i == 1 else ""}" decoding="async" referrerpolicy="no-referrer">{more if i == 3 else ""}</div>'
                   for i, p in enumerate(pics[:3], 1))


def related(e: Event, upcoming: list[Event], paths: dict[str, str], n: int = 6) -> list[tuple[Event, str]]:
    """Upcoming events for an archived page: same venue first, then the same kind, soonest first."""
    pool = [o for o in upcoming if not is_long(o) and o.uid != e.uid]
    venue = [o for o in pool if e.location_name and o.location_name == e.location_name]
    seen = {o.uid for o in venue}
    kind = [o for o in pool if o.uid not in seen and set(o.categories) & set(e.categories)]
    return [(o, paths[o.uid]) for o in (venue[:n // 2] + kind)[:n]]


def redirect_page(base: str, path: str, title: str) -> str:
    """The old address of an event that moved to another date: an instant redirect, read as permanent."""
    url = f"{base}/{path}"
    return (f'<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>{escape(title)}</title>'
            f'<link rel="canonical" href="{escape(url)}"><meta http-equiv="refresh" content="0; url=/{escape(path)}">'
            f'</head><body><p>Strona wydarzenia jest teraz tutaj: <a href="/{escape(path)}">{escape(title)}</a></p></body></html>')


def home_list(events: list[Event], paths: dict[str, str], now: datetime, days: int = 7) -> str:
    """Plain list of the coming days for the home page, for crawlers that do not run JavaScript.
    The page hides it before it is drawn when scripts run (html.js), so visitors never see it."""
    last = now.astimezone(TZ).date().toordinal() + days
    by_day: dict = {}
    for e in sorted((e for e in events if e.uid in paths and e.in_main and not is_long(e)), key=lambda e: (e.start, e.title)):
        if e.over_at >= now and e.day.toordinal() < last:
            by_day.setdefault(e.day, []).append(e)
    sections = "".join(
        f'<h3>{escape(long_date(d)).capitalize()}</h3><ul>'
        + "".join(f'<li>{"cały dzień" if e.all_day else f"{e.start.astimezone(TZ):%H:%M}"} '
                  f'<a href="{paths[e.uid]}">{escape(e.title)}</a>'
                  + (f' <small>{escape(e.location_line())}</small>' if e.location_line() else "") + "</li>" for e in evs)
        + "</ul>" for d, evs in by_day.items())
    return (f'<section class="static-list" aria-label="Najbliższe wydarzenia"><h1>Wydarzenia w Tarnowie i okolicach – najbliższe {days} dni</h1>'
            f'{sections}</section>')


NOT_FOUND = """<section class="nf"><h1>Nie znaleziono strony</h1>
<p>To wydarzenie mogło się już odbyć albo zmienić termin. Aktualne wydarzenia znajdziesz w kalendarzu.</p>
<a class="btn filled" href="/"><span class="ms">calendar_month</span>Otwórz kalendarz</a></section>"""


def write_seo(out: Path, base: str, events: list[Event], now: datetime, archived: dict[str, dict] | None = None,
              fetched: set[str] | None = None, far: set[str] | None = None) -> dict[str, str]:
    """Write event pages, sitemap.xml, robots.txt and 404.html. Returns uid -> path of today's events.

    archived: the page archive (archive.py), updated in place; its events that are over or gone keep
    their pages. fetched: the sources read successfully in this run (None: all). far: the source pages of events
    dropped for their place (archive.update)."""
    from .archive import update

    archived = {} if archived is None else archived
    upcoming = sorted((e for e in events if e.in_main and e.over_at >= now),
                      key=lambda e: (e.start, e.title))
    paths = page_paths(upcoming, {uid: r["path"] for uid, r in archived.items()})
    kept = update(archived, events, paths, now, fetched, far)
    # Screenings are not archived (noindex, hundreds a week), but must not take an archived address.
    shows = sorted((e for e in events if is_screening(e) and e.start >= now), key=lambda e: (e.start, e.title))
    show_paths = screening_paths(shows, {p.rstrip("/") for p in [*paths.values(), *(r["path"] for _, r in kept)]})
    shutil.rmtree(out / "wydarzenie", ignore_errors=True)  # rebuilt whole: today's events + the archive
    for name, text in _shared(base).items():
        (out / name).write_text(text, encoding="utf-8")
    by_day: dict = {}
    for e in upcoming:
        by_day.setdefault(e.day, []).append(e)
    venue_counts: dict[str, int] = {}
    for e in upcoming:
        if e.venue:
            venue_counts[e.venue] = venue_counts.get(e.venue, 0) + 1

    def write(path: str, html: str, e: Event | None = None) -> None:
        """e: a live event page's event, whose "Dodaj do kalendarza" file (ICS_NAME) goes next to it."""
        f = out / path / "index.html"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(html, encoding="utf-8")
        if e is not None:
            (f.parent / ICS_NAME).write_bytes(event_ics(e, f"{base}/{path}"))

    for e in upcoming:
        write(paths[e.uid], event_page(base, e, paths[e.uid], [(o, paths[o.uid]) for o in by_day[e.day] if o.uid != e.uid],
                                       venue_counts=venue_counts, links=paths), e)
    for e, rec in kept:
        if rec["gone"] or e.over_at < now:
            write(rec["path"], event_page(base, e, rec["path"], related(e, upcoming, paths),
                                          status=GONE if rec["gone"] else PAST, venue_counts=venue_counts,
                                          why=rec.get("why") if rec["gone"] else None))
        else:  # not listed today, but its source could not be read: the page stays as it was
            write(rec["path"], event_page(base, e, rec["path"], [(o, paths[o.uid]) for o in by_day.get(e.day, [])],
                                          venue_counts=venue_counts), e)
    pages = {*paths.values(), *show_paths.values(), *(r["path"] for _, r in kept)}
    for uid, rec in archived.items():
        for old in rec.get("old", []):
            if old not in pages:
                write(old, redirect_page(base, rec["path"], rec["event"]["title"]))
    by_film: dict = {}
    for e in shows:
        by_film.setdefault(slugify(film_title(e.title)), []).append(e)
    for e in shows:
        # Other showtimes of the film, nearest first: same cinema before other cinemas.
        others = sorted((o for o in by_film[slugify(film_title(e.title))] if o.uid != e.uid),
                        key=lambda o: (o.location_name != e.location_name, o.start))
        write(show_paths[e.uid], event_page(base, e, show_paths[e.uid], [(o, show_paths[o.uid]) for o in others],
                                            screening=True, venue_counts=venue_counts), e)
    # A page per drawn venue (venues.py) with its upcoming events; screenings are only counted.
    shutil.rmtree(out / "miejsce", ignore_errors=True)
    for v in VENUES:
        items = [(e, paths[e.uid]) for e in upcoming if e.venue == v.key]
        write(f"miejsce/{v.key}", venue_page(base, v, items, venue_counts, sum(1 for e in shows if e.venue == v.key)))
    shutil.rmtree(out / "wydarzenia", ignore_errors=True)  # the old day-by-day list page, now gone
    (out / "404.html").write_text(_page(base, "404.html", f"Nie znaleziono | {SITE}", "Nie znaleziono strony.",
                                        NOT_FOUND, noindex=True), encoding="utf-8")

    today = now.date().isoformat()
    urls = [(f"{base}/", today, "daily", "1.0"), (f"{base}/zrodla.html", today, "weekly", "0.3")]
    urls += [(f"{base}/{paths[e.uid]}", None, None, "0.6") for e in upcoming]
    urls += [(f"{base}/miejsce/{v.key}/", today, "daily", "0.5") for v in VENUES]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, mod, freq, prio in urls:
        lines.append(f"<url><loc>{escape(loc)}</loc>" + (f"<lastmod>{mod}</lastmod>" if mod else "")
                     + (f"<changefreq>{freq}</changefreq>" if freq else "") + f"<priority>{prio}</priority></url>")
    lines.append("</urlset>")
    (out / "sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {base}/sitemap.xml\n", encoding="utf-8")
    return {**paths, **show_paths}
