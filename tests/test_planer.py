import re
from datetime import date, datetime, timedelta
from pathlib import Path

from tarnow_events import planer
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import planner_audience

FRI = datetime(2026, 12, 18, 14, 0, tzinfo=TZ)
JS = (Path(planer.__file__).parent / "web" / "planer.js").read_text(encoding="utf-8")


def ev(title, start, cats=("koncerty",), *, in_main=True, end=None, audience=None):
    src = SourceRef("s", "S", "https://s.pl/e")
    return Event(title=title, start=start, end=end, source=src, categories=list(cats), uid=f"{title}@t", in_main=in_main,
                 location_name="Teatr", town="Tarnów", audience=audience)


def test_easter_and_the_feasts_after_it():
    assert planer.easter(2026) == date(2026, 4, 5)
    assert planer.easter(2027) == date(2027, 3, 28)
    a, b = planer.OCCASIONS["boze-cialo"][1](2027)  # Thursday to Sunday
    assert (a.date(), b.date()) == (date(2027, 5, 27), date(2027, 5, 31))


def test_occasions_come_ten_days_before_and_go_when_over():
    assert set(planer.occasions(FRI)) == {"swieta"}
    assert set(planer.occasions(datetime(2027, 5, 25, 10, tzinfo=TZ))) == {"dzien-matki", "boze-cialo", "dzien-dziecka"}  # the question shows the 2 nearest
    assert "sylwester" in planer.occasions(datetime(2027, 1, 1, 3, tzinfo=TZ))  # the night is not over yet
    assert "sylwester" not in planer.occasions(datetime(2027, 1, 1, 7, tzinfo=TZ))


def test_windows_weekend_from_friday_evening_or_the_rest_of_it():
    w = planer.windows(FRI)
    assert w["weekend"][0] == datetime(2026, 12, 18, 17, tzinfo=TZ) and w["weekend"][1] == datetime(2026, 12, 21, tzinfo=TZ)
    sun = planer.windows(datetime(2026, 12, 20, 11, tzinfo=TZ))
    assert sun["weekend"] == (datetime(2026, 12, 20, 11, tzinfo=TZ), datetime(2026, 12, 21, tzinfo=TZ))


def test_the_pages_and_the_script_agree_on_occasions_and_moods():
    js_occ = re.findall(r'^\s*\["([a-z0-9-]+)", "[^"]+", "[a-z_]+", y =>', JS, re.M)
    assert js_occ == list(planer.OCCASIONS)
    assert re.findall(r'\{ v: "([a-z-]+)", cat: "([a-z]+)"', JS) == list(planer.MOODS.items())


def test_every_icon_of_the_script_is_in_the_font():
    used = set(re.findall(r'icon: "([a-z0-9_]+)"', JS))
    used |= set(re.findall(r'"ms(?: f)?(?: pl-[a-z]+)?">([a-z0-9_]+)<', JS))
    used |= set(re.findall(r'^\s*\["[^"]+", "[^"]+", "([a-z0-9_]+)"', JS, re.M))  # occasions, groups, ages
    used |= set(re.findall(r'\b[a-z]+: "([a-z_]+)"', re.search(r"const CAT_ICON = \{(.*?)\};", JS, re.S).group(1)))
    assert used and used <= planer.ICONS, sorted(used - planer.ICONS)


def test_with_icons_keeps_the_names_sorted_and_unique():
    html = '<link href="https://fonts.googleapis.com/css2?family=Material+Symbols+Rounded&amp;icon_names=zoom_in,close,map&amp;display=block">'
    names = re.search(r"icon_names=([a-z0-9_,]+)", planer.with_icons(html)).group(1).split(",")
    assert names == sorted(names) and len(names) == len(set(names)) and {"zoom_in", "map", "shuffle"} <= set(names)


def test_the_audience_keys_go_to_the_planner():
    e = ev("Katechizacja", FRI, ("spotkania",), audience={"a": "tylko", "g": [["narzeczeni", "narzeczeni"]], "q": "dla narzeczonych"})
    au = planner_audience(e)
    assert au["g"] == ["narzeczeni"] and au["a"] == "tylko" and au["t"].startswith("Tylko dla")
    assert planner_audience(ev("X", FRI, audience={"a": "wszyscy", "g": []})) is None


CALENDAR = """<!doctype html><html><head><meta charset="utf-8"><title>Kalendarz</title>
<meta name="description" content="Wszystko"><link rel="canonical" href="https://t.pl/">
<meta property="og:title" content="K"><meta property="og:url" content="https://t.pl/">
<link rel="icon" href="favicon.ico"><link rel="stylesheet" href="planer.css?v=1"></head>
<body><header><a href="#top">x</a><a href="https://t.pl/zrodla.html">z</a></header>
<main><section class="static-list" aria-label="Najbliższe"><h1>Najbliższe 7 dni</h1></section></main>
<script src="data.js?v=1"></script><script src="planer.js?v=1" defer></script><script>const u = `miejsce/${k}/`;</script></body></html>"""


def test_pages_are_the_calendar_with_their_own_list_and_go_in_the_sitemap(tmp_path):
    (tmp_path / "404.html").write_text('<html><head><meta charset="utf-8"></head><body>nf</body></html>')
    (tmp_path / "sitemap.xml").write_text('<urlset>\n</urlset>\n')
    sat = datetime(2026, 12, 19, 19, tzinfo=TZ)
    events = [ev("Kolędy od środy", FRI - timedelta(days=2), end=sat + timedelta(days=1)), ev("Koncert kolęd", sat),
              ev("Diuna 2D", sat, ("kino",), in_main=False), ev("Diuna dubbing", sat + timedelta(hours=2), ("kino",), in_main=False)]
    paths = {e.uid: f"wydarzenie/2026-12-19/{i}/" for i, e in enumerate(events)}
    urls = planer.write_pages(tmp_path, "https://t.pl", events, paths, FRI, CALENDAR)
    page = (tmp_path / "co-robic/weekend/muzyka/index.html").read_text()
    head = page[:page.index("</head>")]
    # the calendar, at "/" before anything else loads, under the planner; its own head; its list in the calendar's slot
    assert head.index("PLANER_PATH") < head.index("<title>") and 'history.replaceState(null, "", "/")' in head
    assert 'classList.add("pl-boot")' in head and "<title>Koncerty i muzyka w Tarnowie w weekend" in head
    assert '<link rel="canonical" href="https://t.pl/co-robic/weekend/muzyka/">' in head
    assert '<meta property="og:url" content="https://t.pl/co-robic/weekend/muzyka/">' in head and "Najbliższe 7 dni" not in page
    assert 'src="/data.js?v=1"' in page and 'href="/favicon.ico"' in page and 'href="/planer.css?v=1"' in page
    assert 'href="#top"' in page and 'href="https://t.pl/zrodla.html"' in page and "`miejsce/${k}/`" in page
    listing = page[page.index('<section class="static-list"'):]
    assert "Koncert kolęd" in listing and listing.index("Kolędy od środy") > listing.index("Trwa dłużej")  # began before
    film = (tmp_path / "co-robic/weekend/film/index.html").read_text()
    assert "2 seanse" in film and film.count("Diuna</a>") == 1
    assert 'name="robots" content="noindex"' in (tmp_path / "co-robic/weekend/klub/index.html").read_text()
    locs = [u for u, *_ in urls]
    assert "https://t.pl/co-robic/" in locs and "https://t.pl/co-robic/weekend/muzyka/" in locs
    assert "https://t.pl/co-robic/weekend/klub/" not in locs and "https://t.pl/co-robic/swieta/" not in locs  # nothing on then
    planer.add_to_sitemap(tmp_path, urls)
    assert "co-robic/weekend/muzyka/" in (tmp_path / "sitemap.xml").read_text()
    planer.patch_404(tmp_path)
    nf = (tmp_path / "404.html").read_text()
    assert nf.index('location.replace("/co-robic/?d="') < nf.index("</head>")


def test_assets_get_the_light_poster_colours(tmp_path):
    a = planer.write_assets(tmp_path)
    js = (tmp_path / "planer.js").read_text()
    assert "/*POSTER-TOKENS*/" not in js and "--k-koncerty:" in js and a["js"].startswith("planer.js?v=")
