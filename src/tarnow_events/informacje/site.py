"""Informacje on the site: the tiles under the calendar, and the pages they open: /informacje/utrudnienia/ (the road works on
a map, web/utrudnienia.*; each work at its own address, /informacje/<date>/<slug>/), /informacje/syreny/ and
/informacje/budzet-obywatelski/ (web/informacja.*), with the sitemap. The owner's report is written to the build's cache only,
never to the site.

Nothing of it is in the calendar's way: the page carries only the chip's colours and number and a loader that fetches
informacje.js, informacje.css and informacje.json after the calendar is drawn (kalendarz.html <!--INFO-LOADER-->).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime
from html import escape
from pathlib import Path

from .. import nawigacja, wybory
from . import miasto, schronienie

WEB = Path(__file__).resolve().parent.parent / "web"
ROOT = "informacje"
WORKS = "utrudnienia"
CREST_FILE = "herb-tarnow.svg"


def _version(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def icons(js: str) -> set[str]:
    """Every Material Symbols name informacje.js draws: in its markup, in its tables (ic: "…"), as a section heading's
    icon (sec("timeline", …)) and as the choice or fallback inside an icon's span (fin ? "sports_score" : … || "info").
    A name missing here is drawn as its letters ("TIMELINE")."""
    names = set(re.findall(r'class="ms[^"]*">([a-z_]+)<', js)) | set(re.findall(r'\bic: "([a-z_]+)"', js))
    names |= set(re.findall(r'\bsec\("([a-z_]+)"', js))
    for line in js.splitlines():
        if 'class="ms' in line:
            names |= set(re.findall(r'(?:\|\||\?|:) "([a-z_]{3,})"', line))
    return names


def with_icons(page: str, names: set[str]) -> str:
    def merged(m: re.Match) -> str:
        return m.group(1) + ",".join(sorted(set(m.group(2).split(",")) | names))
    return re.sub(r"(icon_names=)([a-z0-9_,]+)", merged, page, count=1)


def crest() -> str:
    """The city's arms for the stop display, inline (Wikimedia Commons "POL Tarnów COA.svg": the arms as the city's stop
    displays show them; official symbols are free of copyright in Poland)."""
    svg = (WEB / CREST_FILE).read_text(encoding="utf-8")
    svg = re.sub(r"<\?xml.*?\?>|<!--.*?-->|<metadata.*?</metadata>|<sodipodi:namedview.*?/>|<defs.*?</defs>", "", svg, flags=re.S)
    svg = re.sub(r"\s(xmlns:\w+|sodipodi:\w+|inkscape:\w+|id|version)=\"[^\"]*\"", "", svg)
    return re.sub(r"<svg[^>]*>", '<svg class="sipe" viewBox="0 0 216.0145 262.45386" aria-hidden="true">', svg, count=1).strip()


def write_assets(out: Path, data: dict) -> dict:
    """informacje.js / .css / .json next to the calendar, each under a name with its content's hash (browsers keep
    .js for hours); returns what the page needs to know about them."""
    js = (WEB / "informacje.js").read_text(encoding="utf-8")
    css = (WEB / "informacje.css").read_text(encoding="utf-8")
    city = data.get("miasto") or {}
    payload = json.dumps({"updated": data["updated"], "utrudnienia": len(data["items"]), "syreny": city.get("syreny"), "budzety": city.get("budzet") or [],
                          "budowy": data.get("budowy") or 0, "wybory": data.get("wybory") or [], "rada": data.get("rada")},
                         ensure_ascii=False, separators=(",", ":"))
    for name, text in (("informacje.js", js), ("informacje.css", css), ("informacje.json", payload)):
        (out / name).write_text(text, encoding="utf-8")
    # The chip's colours inline: it is drawn with the calendar's chips, long before informacje.css arrives.
    m = re.search(r"/\*COLOURS\*/(.*?)/\*/COLOURS\*/", css, flags=re.S)
    chip_css = re.sub(r"/\*.*?\*/|\s*\n\s*", "", m.group(1), flags=re.S) if m else ""
    return {"js": f"/informacje.js?v={_version(js)}", "css": f"/informacje.css?v={_version(css)}",
            "json": f"/informacje.json?v={_version(payload)}", "chip_css": chip_css, "icons": icons(js)}


def slim(r: dict) -> dict:
    """A work as its page needs it (the report's fields stay out)."""
    return {k: v for k, v in r.items() if k not in ("flags",)}


def count(data: dict) -> int:
    """The chip's number, everything behind the tiles: each road work and each building site, and one for each of the other tiles
    (sirens, the budget, the council; elections when they are near). As total() in informacje.js."""
    return (len(data["items"]) + (data.get("budowy") or 0) + bool(data.get("rada")) + bool(wybory.on(data.get("wybory") or [], data["updated"][:10]))
            + miasto.tiles(data.get("miasto"), data["updated"][:10]))


def head(assets: dict, count: int, listing_page: bool = False) -> str:
    """In the head: what the calendar's first paint needs (the chip and its number), before its script runs."""
    info = json.dumps({"n": count, "js": assets["js"], "css": assets["css"], "json": assets["json"]}, ensure_ascii=False, separators=(",", ":"))
    safe = f"window.INFO={info};{'window.INFO_LIST=1;' if listing_page else ''}".replace("</", "<\\/")
    return f'<script id="info-head">{safe}</script>'


def loader() -> str:
    """At the end of the body: informacje.js and .css fetched when the calendar is done (at once on /informacje/)."""
    js = ("(()=>{if(!window.INFO)return;const go=()=>{document.head.append(Object.assign(document.createElement('link'),{rel:'stylesheet',href:INFO.css}));"
          "document.body.append(Object.assign(document.createElement('script'),{src:INFO.js}))};"
          "if(window.INFO_LIST)return go();addEventListener('load',()=>window.requestIdleCallback?requestIdleCallback(go,{timeout:3000}):setTimeout(go,300))})();")
    safe = js.replace("</", "<\\/")
    return f"<script>{safe}</script>"


def calendar_page(page: str, assets: dict, data: dict) -> str:
    """The calendar with the section: the chip's colours, the icons, the loader."""
    page = page.replace("</head>", f"<style>{assets['chip_css']}</style>\n{head(assets, count(data))}\n</head>", 1)
    page = page.replace("<!--INFO-LOADER-->", loader(), 1)
    return with_icons(page, assets["icons"])


HEAD_JS = ('(() => { if (location.pathname.startsWith("/informacje/")) history.replaceState(null, "", "/"); })();')
_RELATIVE = re.compile(r'\b(src|href)="(?![#/$]|[a-z][a-z0-9+.-]*:)([^"]+)"')


def _date(s: str | None) -> str:
    if not s or not re.fullmatch(r"\d{4}-\d\d-\d\d", s):
        return s or "?"
    d = datetime.fromisoformat(s)
    months = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września",
              "października", "listopada", "grudnia"]
    return f"{d.day} {months[d.month - 1]} {d.year}"


def listing(r: dict) -> str:
    """What a search engine (and a reader without scripts) gets: the work as text, its sources as links."""
    e = escape
    when = f"od {_date(r.get('from'))}" if r.get("from") else (r.get("from_text") or "")
    if r.get("to"):
        when += f" do {_date(r['to'])}"
    elif r.get("to_text"):
        when += f", koniec: {r['to_text']}"
    changes = "".join(f"<li><b>{e(c.get('w', ''))}</b> {e(c.get('d', ''))}</li>" for c in r.get("changes") or [])
    bus = r.get("bus") or {}  # the AI may write null for any list in it
    bus_html = (f"<h2>Komunikacja miejska</h2><p>Zmiany na liniach {e(', '.join(bus.get('lines') or []))}."
                + "".join(f" Nieczynny przystanek {e(s)}." for s in bus.get("closed_stops") or [])
                + "".join(f" {e(x.get('s') or '')}: {e(x.get('st') or '')}." for x in bus.get("rows") or []) + "</p>") if bus.get("lines") else ""
    kronika = "".join(f'<li>{e(t["d"])} · {e(t["s"])}: <a href="{e(t["u"], quote=True)}" target="_blank" rel="nofollow noopener">{e(t["title"])}</a></li>'
                      for t in r.get("timeline", []))
    return (f'<article><h1>{e(r["title"])}</h1><p>Utrudnienie w ruchu · {e(r.get("place", ""))} · {e(r.get("town", ""))}</p>'
            f'<p>{e(r.get("what", ""))}</p><p>Termin: {e(when)}</p>'
            f'{f"<h2>Co się zmieniło</h2><ul>{changes}</ul>" if changes else ""}{bus_html}'
            f'{f"<h2>Kronika</h2><ul>{kronika}</ul>" if kronika else ""}</article>')


class _Template:
    """A page of its own (web/<name>.html): its files written once under /informacje/, then an address after another. The
    calendar's sheet and informacje.js/.css are used as they are, as on /co-tu-powstaje/."""

    def __init__(self, out: Path, assets: dict, name: str, sheets: tuple[str, ...], data_url: str):
        def read(f: str) -> str:
            return (WEB / f).read_text(encoding="utf-8")
        calendar = read("kalendarz.html")
        css = re.search(r"<style>\n?(.*?)</style>", calendar, re.S)[1] + "".join(read(f"{x}.css") for x in ("informacje", *sheets, name))
        js = read(f"{name}.js").replace("/*__SPRING__*/", re.search(r"const SPRING = \{.*?\n\};", calendar, re.S)[0], 1).replace("/*__MOTYW__*/", read("motyw.js"), 1)
        self.root = out / ROOT
        self.root.mkdir(parents=True, exist_ok=True)
        for ext, text in (("css", css), ("js", js)):
            (self.root / f"{name}.{ext}").write_text(text, encoding="utf-8")
        page = nawigacja.fill(read(f"{name}.html"))
        for key, value in {"LOGO": re.search(r'class="logo"[^>]*>\s*(<svg.*?</svg>)', calendar, re.S)[1],
                           "ICONS": ",".join(sorted(assets["icons"] | icons(js) | icons(page) | {"light_mode", "dark_mode"})),
                           "CSS": f"/{ROOT}/{name}.css?v={_version(css)}", "JS": f"/{ROOT}/{name}.js?v={_version(js)}",
                           "WIDGETS": assets["js"], "DATA": data_url, "CREST": crest()}.items():
            page = page.replace(f"__{key}__", value)
        self.page = page

    def put(self, slug: str, url: str, title: str, desc: str, text: str, open_id: str = "", image: str = "", record: dict | None = None) -> None:
        """record: a work the list no longer has, carried by its own page."""
        page = self.page.replace("__REC__", json.dumps(record and slim(record), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"), 1)
        for key, value in {"URL": url, "TITLE": title, "DESC": desc[:300], "OPEN": open_id, "IMAGE": image}.items():
            page = page.replace(f"__{key}__", escape(value, quote=True))
        (self.root / slug).mkdir(parents=True, exist_ok=True)
        (self.root / slug / "index.html").write_text(page.replace("<!--TEXT-->", text, 1), encoding="utf-8")


def _page(calendar: str, url: str, title: str, desc: str, text: str, info_head: str) -> str:
    """The calendar under another address (/informacje/): its title, description, canonical address, text for search engines
    and what its script starts with (info_head)."""
    t, d, u = escape(title), escape(desc[:300], quote=True), escape(url, quote=True)
    page = calendar.replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n<script>{HEAD_JS}</script>', 1)
    page = re.sub(r"<title>.*?</title>", lambda _: f"<title>{t}</title>", page, count=1, flags=re.S)
    for attr, value in (('name="description"', d), ('property="og:title"', t), ('property="og:description"', d),
                        ('property="og:url"', u), ('name="twitter:title"', t), ('name="twitter:description"', d)):
        page = re.sub(rf'<meta {attr} content="[^"]*">', lambda _: f'<meta {attr} content="{value}">', page, count=1)
    page = re.sub(r'<link rel="canonical" href="[^"]*">', lambda _: f'<link rel="canonical" href="{u}">', page, count=1)
    page = re.sub(r'<section class="static-list".*?</section>',
                  lambda _: f'<section class="static-list" aria-label="{t}">{text}</section>', page, count=1, flags=re.S)
    page = re.sub(r'<script id="info-head">.*?</script>', lambda _: info_head, page, count=1, flags=re.S)
    return _RELATIVE.sub(lambda m: f'{m.group(1)}="/{m.group(2)}"', page)


def _links(rows: list[dict]) -> str:
    return "".join(f'<li>{escape(t["d"])} · {escape(t["s"])}: <a href="{escape(t["u"], quote=True)}" target="_blank" rel="nofollow noopener">{escape(t["title"])}</a></li>'
                   for t in rows)


SOUNDS = (("Wezwanie straży pożarnej", "3 minuty, trzy razy narasta i opada, z przerwami po 30 sekund"),
          ("Alarm dla ludności", "3 minuty, dźwięk faluje bez przerw"), ("Odwołanie alarmu", "3 minuty, jeden równy ton"),
          ("Alarm ćwiczebny", "1 minuta, jeden równy ton"), ("Próba techniczna", "kilka sekund"))


def _votes(n: int) -> str:
    few = 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14
    return f"{n} {'głos' if n == 1 else 'głosy' if few else 'głosów'}"


def shelters_text(d: dict) -> str:
    rows = "".join(f"<li>{escape(p[2])}: {schronienie.SAID[p[3]]}</li>" for p in d["points"])
    return (f"<h2>Gdzie się ukryć? Punkty schronienia w Tarnowie i powiecie tarnowskim</h2><p>Wykaz Państwowej Straży Pożarnej, stan na {_date(d['d'])}. "
            f"To zwykłe budynki lub ich części, nie schrony.</p><ul>{rows}</ul>")


def sirens_text(r: dict, shelters: dict) -> str:
    def when(t):
        hours = f", od {t['from']} do {t['to']}" if t.get("from") and t.get("to") else ""
        return f"<li>{_date(t['d'])}{hours} · {escape(miasto.WHERE.get(t['where'], ''))}. {escape(t.get('what') or '')}</li>"
    return ("<article><h1>Dlaczego wyją syreny w Tarnowie?</h1><h2>Co oznacza dźwięk syreny</h2><ul>"
            + "".join(f"<li><b>{n}</b>: {d}</li>" for n, d in SOUNDS) + "</ul><h2>Zapowiedziane testy syren</h2><ul>"
            + "".join(when(t) for t in r["tests"]) + f"</ul><h2>Kronika</h2><ul>{_links(r['timeline'])}</ul>{shelters_text(shelters)}</article>")


def budget_text(e: dict, others: list[dict]) -> str:
    dates = [("Zgłaszanie projektów", e.get("submit_from"), e.get("submit_to")), ("Głosowanie", e.get("vote_from"), e.get("vote_to")),
             ("Wyniki", None, e.get("results_date"))]
    when = "".join(f"<li>{n}: {f'od {_date(a)} do ' if a else 'do ' if n[0] == 'Z' else ''}{_date(b)}</li>" for n, a, b in dates if b)
    rows = "".join(f"<li>{escape(p['n'])}: {_votes(p['v'])}, {f'{p[chr(107)]:,}'.replace(',', ' ')} zł{' (wybrany)' if p.get('s') == 'tak' else ''}{'. ' + escape(p['r']['t'] + '. ' + p['r']['f']).strip() if p.get('r') else ''}</li>"
                   for p in e.get("projects") or [])
    more = "".join(f'<li><a href="/{ROOT}/{o["slug"]}/">Budżet Obywatelski Tarnowa {o["year"]}</a></li>' for o in others)
    return (f"<article><h1>Budżet Obywatelski Tarnowa {e['year']}</h1><h2>Terminy</h2><ul>{when}</ul>"
            f"{f'<h2>Wyniki głosowania</h2><ol>{rows}</ol>' if rows else ''}{f'<h2>Inne edycje</h2><ul>{more}</ul>' if more else ''}"
            f"<h2>Kronika</h2><ul>{_links(e['timeline'])}</ul></article>")


def write_city_pages(out: Path, base: str, data: dict, assets: dict, calendar: str) -> list[tuple[str, str, str, str]]:
    """/informacje/ (the calendar at its tiles), /informacje/syreny/, a page per edition of the citizens' budget
    (/informacje/budzet-obywatelski/2027/: it stays when the next one starts) and /informacje/budzet-obywatelski/, which
    is the newest edition's and names its page as the canonical one. Returns their sitemap entries."""
    city, root = data.get("miasto") or {}, f"{base.rstrip('/')}/{ROOT}"
    today, urls = data["updated"][:10], []
    template = _Template(out, assets, "informacja", (), assets["json"])
    shelters = city.get("schronienie") or schronienie.known(out)  # data of a build from before them: the package's list
    payload = json.dumps(schronienie.page_data(shelters), ensure_ascii=False, separators=(",", ":"))
    (out / ROOT / "schronienie.json").write_text(payload, encoding="utf-8")
    template.page = template.page.replace("__SHELTERS__", f"/{ROOT}/schronienie.json?v={_version(payload)}", 1)
    links = [(f"/{ROOT}/{WORKS}/", "Utrudnienia w ruchu"), ("/wybory/", "Gdzie głosuję? Obwody i lokale wyborcze"), ("/co-tu-powstaje/", "Co tu powstaje?")]
    links += [("/jak-kto-glosowal/", "Jak kto głosował? Rada Miejska w Tarnowie")] if data.get("rada") else []
    if r := city.get("syreny"):
        template.put("syreny", f"{root}/syreny/", "Dlaczego wyją syreny w Tarnowie? Co oznacza dźwięk i gdzie się ukryć",
                     "Czy to test czy alarm: zapowiedziane testy syren w Tarnowie i okolicy, co znaczy każdy dźwięk i co zrobić. Mapa punktów schronienia.", sirens_text(r, shelters), "syreny", "syreny")
        urls.append((f"{root}/syreny/", today, "daily", "0.7"))
        links.insert(1, (f"/{ROOT}/syreny/", "Dlaczego wyją syreny?"))
    editions = city.get("budzet") or []
    for e in editions:
        done = bool(e.get("projects"))
        title = f"Budżet Obywatelski Tarnowa {e['year']}: " + ("wyniki, projekty i głosy" if done else "terminy, zasady i głosowanie")
        desc = (f"Co wygrało w Budżecie Obywatelskim Tarnowa na {e['year']} rok: projekty, liczba głosów i kwoty"
                + (", co już gotowe, a co jeszcze powstaje." if any(p.get("r") for p in e["projects"]) else ".") if done else
                f"Budżet Obywatelski Tarnowa na {e['year']} rok: do kiedy zgłosić projekt, kiedy głosować i ile jest do podziału.")
        text, page = budget_text(e, [o for o in editions if o is not e]), f"{root}/{e['slug']}/"
        for slug in (e["slug"], "budzet-obywatelski") if e is editions[0] else (e["slug"],):
            template.put(slug, page, title, desc, text, e["id"], "budzet")
        urls.append((page, today if e is editions[0] else e.get("results_date") or today, "daily" if e is editions[0] else "yearly", "0.6" if e is editions[0] else "0.4"))
        links.append((f"/{ROOT}/{e['slug']}/", f"Budżet Obywatelski Tarnowa {e['year']}"))
    text = "<article><h1>Informacje: Tarnów i okolice</h1><ul>" + "".join(f'<li><a href="{escape(u, quote=True)}">{escape(t)}</a></li>' for u, t in links) + "</ul></article>"
    (out / ROOT / "index.html").write_text(_page(calendar, f"{root}/", "Informacje: utrudnienia w ruchu, syreny, budżet obywatelski · Tarnów",
                                                 "Utrudnienia w ruchu, testy syren alarmowych i budżet obywatelski w Tarnowie i okolicy.", text,
                                                 head(assets, count(data), listing_page=True)), encoding="utf-8")
    return [(f"{root}/", today, "daily", "0.6"), *urls]


def write_works(out: Path, base: str, data: dict, assets: dict) -> list[tuple[str, str, str, str]]:
    """/informacje/utrudnienia/ and a page per work, finished ones too (they stay, like past events): the same page with the
    work open. Returns their sitemap entries."""
    base, payload = base.rstrip("/"), json.dumps({"updated": data["updated"], "items": [slim(r) for r in data["items"]], "done": [slim(r) for r in data["done"]]},
                                                 ensure_ascii=False, separators=(",", ":"))
    template = _Template(out, assets, WORKS, ("powstaje",), f"/{ROOT}/{WORKS}.json?v={_version(payload)}")
    (out / ROOT / f"{WORKS}.json").write_text(payload, encoding="utf-8")
    rows = "".join(f'<li><a href="/{ROOT}/{escape(r["slug"], quote=True)}/">{escape(r["title"])}</a></li>' for r in data["items"] + data["done"])
    url = f"{base}/{ROOT}/{WORKS}/"
    template.put(WORKS, url, "Utrudnienia w ruchu w Tarnowie i okolicy na mapie",
                 "Remonty dróg, zamknięte ulice i objazdy w Tarnowie i okolicy na mapie: co się zmieniło, do kiedy potrwa i którędy przejechać.", f"<article><ul>{rows}</ul></article>")
    urls, listed = [(url, data["updated"][:10], "daily", "0.7")], {r["id"] for r in data["items"] + data["done"]}
    for r in data["all"]:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d/[a-z0-9-]+", r["slug"]):
            continue
        first, page = (r.get("changes") or [{}])[0], f"{base}/{ROOT}/{r['slug']}/"
        template.put(r["slug"], page, f"{r['title']} · utrudnienia w ruchu · {r.get('town') or 'Tarnów'}",
                     f"{r.get('place', '')}: {first.get('w', r.get('what', ''))}. {first.get('d', '')}".strip(), listing(r), r["id"], record=None if r["id"] in listed else r)
        live = r.get("status") != "zakonczone"
        urls.append((page, r.get("updated") or r["slug"][:10], "daily" if live else "monthly", "0.6" if live else "0.3"))
    return urls


def write_pages(out: Path, base: str, data: dict, assets: dict, calendar: str) -> list[tuple[str, str, str, str]]:
    """Every page of Informacje; returns their sitemap entries."""
    shutil.rmtree(out / ROOT, ignore_errors=True)
    return write_works(out, base, data, assets) + write_city_pages(out, base, data, assets, calendar)


def write_report(path: Path, data: dict) -> None:
    """The owner's check, as Markdown (the private repository shows it): each work, its posts, the articles judged and
    why, what the last fills changed, what could not be put on the map; and the posts judged not to be about traffic.
    Private: never written to the site."""
    def md(text) -> str:
        return re.sub(r"([\\`*_\[\]<>|])", r"\\\1", str(text or "")).replace("\n", " ")

    def link(title, url) -> str:
        return f"[{md(title or url)}]({(url or '').replace(')', '%29').replace(' ', '%20')})"

    rep, recs = data["report"], {r["id"]: r for r in data["all"] + data.get("unshown", [])}
    unshown = {r["id"] for r in data.get("unshown", [])}
    stats = " · ".join(f"{k}: {v}" for k, v in data.get("stats", {}).items())
    out = [f"# Informacje: raport\n\n{md(data['updated'])} · {md(stats)}\n",
           "Poprawki: `sources.yaml`, `informacje: poprawki` (id: `ukryj`, `polacz_z`, `usun_teksty`, `slowa`, `ustaw`).\n"]
    for w in rep["works"]:
        r = recs.get(w["id"], {})
        state = "ukryta" if w.get("hidden") else (f"połączona z `{w['merged_into']}`" + (" (samoczynnie: te same artykuły)" if w.get("auto_merged") else "")) if w.get("merged_into") else (w.get("status") or "nie wypełniona")
        media = " · **z mediów** (bez komunikatu zarządcy; `ukryj: true`, jeśli zbędna)" if w.get("media") else ""
        if w["id"] in unshown:
            media += " · **niepokazana: nic do narysowania na mapie**"
        elif r.get("quiet"):
            media += f" · **zdjęta z listy: nic nowego od {md(r['quiet'])}** (wraca z nowym artykułem)"
        out.append(f"## {md(w['name'])}\n\n`{w['id']}` · {md(w.get('town'))} · {state}{media} · wypełniona {md(w.get('filled') or 'nigdy')}"
                   f" · słowa: {md(', '.join(w.get('keywords') or []))}\n")
        out += [f"- ⚠ {md(f)}" for f in r.get("flags", [])]
        out.append("\n**Komunikaty**\n")
        out += [f"- {p['d'] or ''} {link(p['title'], p['u'])} · _{md(p.get('why'))}_" for p in w["posts"]]
        out.append("\n**Artykuły**\n")
        out += [f"- {a.get('d') or ''} {md(a.get('src'))} {link(a.get('title'), a['u'])} · "
                f"{'✔ ' + md(a.get('ty')) if a.get('about') else '✘' if 'about' in a else 'czeka'} _{md(a.get('why'))}_" for a in w["articles"]] or ["- brak"]
        out.append("\n**Ostatnie zmiany**\n")
        out += [f"- {h['d']} ({h.get('texts')} tekstów): " + "; ".join(f"{x.get('op')}: {md(x.get('what'))} ({md(x.get('why'))})" for x in h.get("diff", []))
                for h in w["history"] if h.get("diff")] or ["- brak"]
        out.append("")
    out.append("## Artykuły odrzucone przez każdą pracę\n")
    out.append("Co z nimi zrobiło odkrywanie nowych prac (tylko duże i jasno określone, tylko w wybranych miastach).\n")
    out += [f"- {o.get('d') or ''} {md(o.get('src'))} {link(o.get('title'), o['u'])} · odrzucony przez: "
            f"{', '.join(f'`{b}`' for b in o['by'])} · **{md(o['said'])}**" + (f" _{md(o.get('why'))}_" if o.get("why") else "")
            for o in rep.get("orphans", [])] or ["- brak"]
    out.append("")
    city = data.get("miasto") or {}
    out.append("## Syreny i budżet obywatelski\n")
    out.append("Poprawki: `informacje: miasto` (`ustaw: {2027: {…}}`, `testy`, `usun_testy`).\n")
    out += [f"- test syren {t['d']} {t.get('from') or ''} {t.get('to') or ''} · {md(t['where'])} · {md(t.get('what'))}" for t in (city.get("syreny") or {}).get("tests", [])]
    out += [f"- budżet {e['year']}: " + ", ".join(f"{k} {e[k]}" for k in (*miasto.DATES, "pool", "voters", "chosen") if e.get(k)) + f", projektów w tabeli {len(e.get('projects') or [])}"
            for e in city.get("budzet") or []]
    out.append("")
    out.append("## Wpisy uznane za niedotyczące ruchu\n")
    out += [f"- {s.get('d') or ''} {link(s.get('title'), s['u'])} · _{md(s.get('why'))}_" for s in rep["not_road"]] or ["- brak"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
