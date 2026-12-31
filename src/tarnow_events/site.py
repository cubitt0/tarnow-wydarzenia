"""zrodla.html: where the events come from and whether each source works, the sources considered and not
used (planned / rejected, with the reason, from the research catalogue), then the numbers.
Adding calendars lives in the calendar page's "Dodaj do swojego kalendarza" wizard."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from . import fbpages, nawigacja
from .models import TZ
from .submissions import page_keys

WEB = Path(__file__).parent / "web"


@cache
def _favicon_js(base: str) -> str:
    """Source icons with the same fallbacks as the calendar (our copy, Google, parent domain, letter). The
    calendar sits at the site's root; other pages are deeper, so they address the icons from the base URL."""
    page = (WEB / "kalendarz.html").read_text(encoding="utf-8")
    esc = re.search(r"^const esc = .*$", page, re.M).group(0)
    block = page.split("// FAV-JS-START", 1)[1].split("\n", 1)[1]  # from the line after the marker
    block = block.replace('const ICON_BASE = "ikony/";', f"const ICON_BASE = {json.dumps(base + '/ikony/')};", 1)
    return esc + "\n" + block.split("// FAV-JS-END", 1)[0]


def _plural(n: int) -> str:
    if n == 1:
        return "wydarzenie"
    return "wydarzenia" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "wydarzeń"


def _page(url: str | None) -> str:
    """ data-page="…" for a Facebook Page whose picture is kept (fbpages.py): the tile shows it in a circle."""
    key = next((k for k in sorted(page_keys(url)) if fbpages.has(k)), None)
    return f' data-page="{escape(key)}"' if key else ""


FB_ONLY = "Wydarzenia ogłasza tylko na Facebooku lub Instagramie, bez strony z kalendarzem."


def _unused(recs: list[dict], groups: dict[str, str]) -> str:
    """Rows for sources that are not fetched: name (linked), town, kind, and why."""
    items = ""
    for r in sorted(recs, key=lambda r: (list(groups).index(r["g"]) if r["g"] in groups else 99, (r.get("pn") or r["n"]).lower())):
        name = escape(r.get("pn") or r["n"])
        url = r.get("u") or r.get("fb")
        link = f'<a href="{escape(url)}" target="_blank" rel="noopener nofollow">{name}</a>' if url else f"<b>{name}</b>"
        where = " · ".join(x for x in (r.get("t", "") + (f" ({r['d']:.0f} km)" if r.get("d") else ""), groups.get(r["g"], "")) if x)
        why = r.get("r") or (FB_ONLY if r["s"] == "tylko FB/IG" else r.get("o", ""))
        tile = (f'<span class="fi" data-site="{escape(url)}" data-name="{name}"{_page(url)}></span>' if url
                else f'<span class="fi"><span class="fav av">{name[:1]}</span></span>')
        items += f'<li>{tile}<div>{link}<small>{escape(where)}</small><p class="why">{escape(why)}</p></div></li>'
    return f'<ul class="srcs">{items}</ul>'


@dataclass
class _Row:
    """One line of the list: a source, or a Facebook Page read twice (its events list and its posts)."""
    name: str
    url: str
    group: str
    ok: bool
    error: str | None  # None: no failure (or not fetched)
    id: str  # its first source's: the address of its page of events (source_pages)
    events: list = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.events)


FB_PAGE_TYPES = ("facebook_pages", "facebook_posts")


def _rows(configs, stats: dict, events) -> list[_Row]:
    """A Facebook Page's events list and its wall are one source to the reader: one row, its events counted once."""
    from .sources.facebook import page_key  # here: the sources import the pipeline's modules
    by_source: dict[str, list] = {}
    for e in events:
        for sid in {r.source_id for r in e.all_sources()}:
            by_source.setdefault(sid, []).append(e)
    by_page: dict[str, list] = {}
    rows: list[_Row] = []
    for c in configs:
        key = page_key(c.url) if c.type in FB_PAGE_TYPES else ""
        if key:
            by_page.setdefault(key, []).append(c)
            continue
        s = stats.get(c.id)
        rows.append(_Row(c.name, c.url, c.group, bool(s and s.get("ok")),
                         None if not s or s.get("ok") else s.get("error", ""), c.id, by_source.get(c.id, [])))
    for cs in by_page.values():
        if len(cs) == 1:
            c, s = cs[0], stats.get(cs[0].id)
            rows.append(_Row(c.name, c.url, c.group, bool(s and s.get("ok")),
                             None if not s or s.get("ok") else s.get("error", ""), c.id, by_source.get(c.id, [])))
            continue
        ids = {c.id for c in cs}
        main = next((c for c in cs if c.type == "facebook_pages"), cs[0])
        posts = next((c for c in cs if c.type == "facebook_posts"), cs[0])
        st = [stats[c.id] for c in cs if c.id in stats]
        errors = [s.get("error", "") for s in st if not s.get("ok")]
        evs = [e for e in events if ids & {r.source_id for r in e.all_sources()}]
        rows.append(_Row(main.name.removesuffix(" (posty)"), posts.url, main.group, bool(st) and not errors,
                         errors[0] if errors else None, main.id, evs))
    return rows


def source_pages(settings, events, configs, stats, paths: dict[str, str]) -> dict[str, str]:
    """A page per row of zrodla.html that has events, opened by its counter (owner, 29.12.2026): the events its
    number counts, by day. Row id -> html, served at /zrodlo/<id>/. paths: uid -> the event's page on our site; one
    without a page (a film showing that is over) links to its source. For looking things up, not for search engines."""
    from .seo import source_page
    out = {}
    for r in _rows([c for c in configs if not c.options.get("hidden")], stats, events):
        if r.events:
            pic = next((k for k in sorted(page_keys(r.url)) if fbpages.has(k)), None)
            out[r.id] = source_page(settings.public_base_url, f"zrodlo/{r.id}/", r.name, r.url, r.events, paths, pic)
    return out


def render_index(settings, events, configs, stats, groups: dict[str, str] | None = None,
                 totals: dict[str, int] | None = None, catalogue: list[dict] | None = None,
                 fb_form: str | None = None) -> str:
    """totals: event counts for the numbers section (all, tarnow, okolice, kino).
    catalogue: research records; "planowane", "odrzucone" and "tylko FB/IG" ones are listed as not used.
    fb_form: the Google Form for Facebook events (the facebook source's form_url); with it, the
    "Dodaj wydarzenie" section and the pages whose events it accepts (submissions.py)."""
    # `hidden: true` sources (the owner's private forms) are not listed anywhere here.
    configs = [c for c in configs if not c.options.get("hidden")]
    from .seo import LOGO_SVG
    base = settings.public_base_url
    now = datetime.now(TZ)
    groups = groups or {}
    totals = totals or {"all": len(events)}

    def host(u: str) -> str:
        return (urlsplit(u).hostname or "").removeprefix("www.")

    rows = _rows(configs, stats, events)
    order = list(groups) + sorted({r.group for r in rows} - set(groups))
    src_html = ""
    for g in order:
        members = sorted((r for r in rows if r.group == g), key=lambda r: r.name.lower())
        if not members:
            continue
        bad = sum(1 for r in members if r.error is not None)
        items = ""
        for r in members:
            state = ('<span class="st ok" title="Działa"></span>' if r.ok else
                     f'<span class="st err" title="{escape(r.error)}"></span>' if r.error is not None else
                     '<span class="st off" title="Wyłączone"></span>')
            count = f"{r.n}<small>{_plural(r.n)}</small>"
            count = (f'<a class="n" href="{escape(base)}/zrodlo/{escape(r.id)}/">{count}</a>' if r.n else
                     f'<span class="n">{count}</span>')
            err = f' · <span class="errt">{escape(r.error[:120])}</span>' if r.error is not None else ""
            items += (f'<li><span class="fi" data-site="{escape(r.url)}" data-name="{escape(r.name)}"{_page(r.url)}>{state}</span>'
                      f'<div><a href="{escape(r.url)}" target="_blank" rel="noopener">{escape(r.name)}</a>'
                      f'<small>{escape(host(r.url))}{err}</small></div>{count}</li>')
        badge = f'<span class="bad">{bad} z błędem</span>' if bad else ""
        src_html += (f'<details{" open" if g in ("miasto", "kultura") else ""}><summary><b>{escape(groups.get(g, g))}</b>'
                     f'<span class="cnt">{len(members)}</span>{badge}<span class="chev">⌄</span></summary>'
                     f'<ul class="srcs">{items}</ul></details>')

    catalogue = catalogue or []
    planned = [r for r in catalogue if r["s"] == "planowane"]
    rejected = [r for r in catalogue if r["s"] == "odrzucone"]
    # The catalogue's "Facebook Events" record is the Facebook source listed above.
    fb_only = [r for r in catalogue if r["s"] == "tylko FB/IG" and not r["n"].startswith("Facebook Events")]
    unused_html = ""
    if planned:
        unused_html += (f'<h2>Planowane <span class="h2n">{len(planned)}</span></h2><p class="sub">Źródła, które chcemy dodać.</p>'
                        f'<div class="box">{_unused(planned, groups)}</div>')
    if rejected or fb_only:
        unused_html += (f'<h2>Odrzucone <span class="h2n">{len(rejected) + len(fb_only)}</span></h2><p class="sub">Sprawdzone, '
                        'ale nieużywane. Ich wydarzenia często i tak trafiają do kalendarza przez inne źródła.</p>')
        for label, recs in (("Nie działają lub nie mają wydarzeń z okolicy", rejected), ("Tylko Facebook lub Instagram", fb_only)):
            if recs:
                unused_html += (f'<details><summary><b>{label}</b><span class="cnt">{len(recs)}</span><span class="chev">⌄</span>'
                                f'</summary>{_unused(recs, groups)}</details>')

    add_html = ""
    if fb_form:
        pages = sorted({(r.get("pn") or r["n"], fb) for r in catalogue
                        for fb in [r.get("fb") or (r.get("u") if page_keys(r.get("u")) else None)] if fb},
                       key=lambda x: x[0].lower())
        page_items = "".join(f'<li><div><a href="{escape(u)}" target="_blank" rel="noopener">{escape(n)}</a></div></li>' for n, u in pages)
        # Only the list: the form itself is linked from the calendar's "Wydarzenie z FB" button.
        add_html = (f'<details id="dodaj"><summary><b>Strony, których wydarzenia przyjmujemy</b><span class="cnt">{len(pages)}</span>'
                    f'<span class="chev">⌄</span></summary><ul class="srcs">{page_items}</ul></details>')

    ok = sum(1 for r in rows if r.ok)
    tiles = [(totals.get("all", len(events)), "wszystkich wydarzeń"), (totals.get("tarnow"), "w Tarnowie"),
             (totals.get("okolice"), f"w okolicach (do {int(settings.radius_km)} km)"), (totals.get("kino"), "seansów kinowych"),
             (f"{ok}/{sum(1 for r in rows if r.ok or r.error is not None)}", "źródeł działa")]
    tiles_html = "".join(f'<div class="tile"><b>{v}</b><span>{escape(label)}</span></div>' for v, label in tiles if v is not None)

    return f"""<!doctype html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Źródła wydarzeń – Wydarzenia Tarnów</title>
<meta name="description" content="Skąd pochodzą wydarzenia z Tarnowa i okolic: {len(rows)} źródeł (instytucje kultury, gminy, kina, serwisy biletowe, media), stan każdego z nich i źródła sprawdzone, ale nieużywane.">
<link rel="canonical" href="{escape(base)}/zrodla.html">
<meta property="og:site_name" content="Wydarzenia Tarnów">
<meta property="og:locale" content="pl_PL">
<meta property="og:type" content="website">
<meta property="og:title" content="Źródła wydarzeń – Wydarzenia Tarnów">
<meta property="og:description" content="Skąd pochodzą wydarzenia z Tarnowa i okolic i czy każde źródło działa.">
<meta property="og:url" content="{escape(base)}/zrodla.html">
<meta property="og:image" content="{escape(base)}/og-image.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="{escape(base)}/og-image.png">
<meta name="theme-color" content="#faf8f5">
<link rel="icon" href="{escape(base)}/favicon.ico" sizes="48x48">
<link rel="icon" href="{escape(base)}/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="{escape(base)}/apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto+Flex:opsz,wdth,wght@8..144,25..151,100..1000&display=swap">
<script>try{{const t=JSON.parse(localStorage.getItem("twc:theme"));if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}}catch{{}}</script>
<style>
:root{{--bg:#faf8f5;--card:#fff;--low:#f4f1ed;--fg:#1c1b1a;--mut:#4b4844;--line:#cdc8c2;--ink:#1c1b1a;--on-ink:#faf8f5;
  --ok:#057836;--err:#b3261e;--font:"Roboto Flex",Roboto,system-ui,-apple-system,"Segoe UI",sans-serif;color-scheme:light}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--bg:#141312;--card:#1c1b1a;--low:#201f1e;--fg:#e9e5e1;
  --mut:#cbc6c0;--line:#4a4743;--ink:#f0ece8;--on-ink:#1c1b1a;--ok:#7cd591;--err:#ffb4ab;color-scheme:dark}}}}
:root[data-theme="dark"]{{--bg:#141312;--card:#1c1b1a;--low:#201f1e;--fg:#e9e5e1;--mut:#cbc6c0;--line:#4a4743;--ink:#f0ece8;
  --on-ink:#1c1b1a;--ok:#7cd591;--err:#ffb4ab;color-scheme:dark}}
:root{{--on-surface:var(--fg);--on-surface-var:var(--mut);--outline-var:var(--line);--surface:var(--bg);--surface-c-high:var(--low);--surface-c-low:var(--low);--primary:var(--ink);--on-primary:var(--on-ink);--bar-h:64px}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:400 15px/1.5 var(--font);-webkit-font-smoothing:antialiased}}
a{{color:inherit}}
:root{{--nh:536px;--ns:6px;--ng:5px;--nf:14.5px}}.nk{{margin-right:-8px!important}}
.wrap{{max-width:1104px;margin:0 auto;padding:0 16px}}
header{{position:sticky;top:0;z-index:20;background:var(--bg);border-bottom:1px solid var(--line)}}
header .wrap{{display:flex;align-items:center;gap:12px;height:var(--bar-h)}}
.logo{{width:40px;height:40px;border-radius:12px;background:var(--primary);color:var(--on-primary);display:grid;place-items:center;flex:none}}.logo svg{{width:80%;height:80%;fill:currentColor}}
header .brand{{display:flex;align-items:center;gap:12px;margin-right:auto;font:800 22px/1.1 var(--font);font-stretch:85%;letter-spacing:-.2px;text-decoration:none;white-space:nowrap}}
header .back{{display:inline-flex;align-items:center;gap:8px;height:40px;padding:0 16px 0 12px;border-radius:20px;background:var(--line);font-weight:550;text-decoration:none}}header .back i{{width:20px;height:20px;background:currentColor;-webkit-mask:var(--i) center/contain no-repeat;mask:var(--i) center/contain no-repeat}}
@media(max-width:860px){{:root{{--bar-h:56px}}header .back{{display:none}}header .brand{{gap:10px;font-size:min(20px,calc((100vw - 134px)/10.2))}}.logo{{width:36px;height:36px;border-radius:10px}}}}
.hero{{padding:36px 0 20px}}
h1{{font:800 clamp(30px,6vw,46px)/1.04 var(--font);font-stretch:80%;letter-spacing:-.5px;margin:0 0 12px}}
.lead{{color:var(--mut);font-size:17px;max-width:640px;margin:0}}
h2{{font:800 26px/1.1 var(--font);font-stretch:85%;margin:40px 0 14px}}
details{{background:var(--card);border-radius:18px;box-shadow:inset 0 0 0 1px var(--line);margin:0 0 8px;overflow:hidden}}
summary{{display:flex;align-items:center;gap:10px;padding:14px 16px;cursor:pointer;list-style:none}}
summary::-webkit-details-marker{{display:none}}
summary b{{font-size:16px}}.cnt{{color:var(--mut);font-size:13px;font-weight:600}}
.bad{{background:var(--err);color:var(--bg);border-radius:999px;font-size:11.5px;font-weight:700;padding:2px 8px}}
.chev{{margin-left:auto;color:var(--mut);font-size:20px;line-height:1;transition:transform .2s}}
details[open] .chev{{transform:rotate(180deg)}}
.srcs{{list-style:none;margin:0;padding:0 8px 8px}}
.srcs li{{display:flex;align-items:center;gap:12px;padding:10px 8px;border-top:1px solid var(--line)}}
.srcs li div{{flex:1;min-width:0}}
.srcs li a{{font-weight:650;text-decoration:none}}.srcs li a:hover{{text-decoration:underline}}
.srcs li div small{{display:block;color:var(--mut);font-size:12.5px;overflow-wrap:anywhere}}
.srcs .n{{text-align:right;font-weight:750;font-size:16px;line-height:1.1;flex:none;min-width:64px}}
.srcs a.n small{{text-decoration:underline;text-underline-offset:2px}}.srcs li a.n{{font-weight:750}}
.srcs .n small{{display:block;color:var(--mut);font-weight:500;font-size:11.5px}}
.errt{{color:var(--err)}}
.fi{{position:relative;width:36px;height:36px;border-radius:10px;background:#fff;box-shadow:inset 0 0 0 1px var(--line);display:grid;place-items:center;flex:none}}
.fav{{width:22px;height:22px;border-radius:5px;object-fit:contain}}
/* a Facebook Page's picture (fbpages.py): the whole tile, a circle, as the calendar shows it */
.fi:has(>.pg){{background:none;border-radius:50%}}
.fav.pg{{width:36px;height:36px;border-radius:50%;object-fit:cover;box-shadow:0 0 0 1px var(--line)}}
.fav.av{{display:inline-grid;place-items:center;background:var(--ink);color:var(--on-ink);font-size:12px;font-weight:800;text-transform:uppercase}}
.st{{position:absolute;right:-3px;bottom:-3px;width:12px;height:12px;border-radius:50%;border:2px solid var(--card)}}
.st.ok{{background:var(--ok)}}.st.err{{background:var(--err)}}.st.off{{background:var(--line)}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.tile{{background:var(--card);border-radius:18px;box-shadow:inset 0 0 0 1px var(--line);padding:16px}}
.tile b{{display:block;font:800 30px/1 var(--font);font-stretch:85%;margin-bottom:6px}}
.tile span{{color:var(--mut);font-size:13px}}
.upd{{color:var(--mut);font-size:13px;margin:12px 0 0}}
.h2n{{color:var(--mut);font-size:18px;font-weight:700;margin-left:4px}}
.sub{{color:var(--mut);margin:-6px 0 14px}}
.box{{background:var(--card);border-radius:18px;box-shadow:inset 0 0 0 1px var(--line);overflow:hidden}}
.box .srcs li:first-child{{border-top:0}}
.srcs li:has(.why){{align-items:flex-start}}
.why{{margin:4px 0 0;font-size:13.5px;color:var(--fg)}}
{nawigacja.css()}
</style></head><body>
<header class="bar"><div class="wrap"><a class="brand" href="{escape(base)}/"><span class="logo" aria-hidden="true">{LOGO_SVG}</span><b>Tarnów – wydarzenia</b></a><a class="back" href="{escape(base)}/"><i class="mi-kal"></i>Kalendarz</a>{nawigacja.sections()}</div></header>
{nawigacja.menu()}
<main class="wrap">
<section class="hero">
<h1>Źródła wydarzeń</h1>
<p class="lead">Wydarzenia zbieramy z {len(rows)} stron: instytucji kultury, gmin, kin, serwisów biletowych i mediów.
Każde wydarzenie w kalendarzu ma link do swojego źródła, a powtórzenia z kilku stron są łączone w jedno.
Niżej także źródła, które sprawdziliśmy, ale (jeszcze) nie używamy.</p>
</section>
<h2>Używane <span class="h2n">{len(rows)}</span></h2>
{src_html}
{unused_html}
{add_html}
<h2>W liczbach</h2>
<div class="tiles">{tiles_html}</div>
<p class="upd">Ostatnia aktualizacja: {now:%d.%m.%Y, %H:%M}. Stan źródeł i liczby wydarzeń pochodzą z tej aktualizacji.</p>
</main>
<div class="wrap">{nawigacja.footer()}</div>
<script>
{_favicon_js(base)}
document.querySelectorAll(".fi[data-site]").forEach(t => t.insertAdjacentHTML("afterbegin", favHTML(t.dataset.site, t.dataset.name, "fav", t.dataset.page)));
</script>
</body></html>"""
