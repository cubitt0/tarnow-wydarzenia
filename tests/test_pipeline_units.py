import hashlib
from datetime import datetime, timedelta

import icalendar

from tarnow_events.categorize import categorize, detect
from tarnow_events.dedup import deduplicate, merge, titles_match
from tarnow_events.ical_out import build_calendar
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.base import to_datetime
from tarnow_events.sources.facebook import find_event_ids, parse_event_page


def ev(title, start, src="a", url=None, town="Tarnów", lat=None, lon=None, prio=50, all_day=False):
    return Event(
        title=title, start=start, all_day=all_day, town=town, lat=lat, lon=lon, priority=prio,
        source=SourceRef(src, src.upper(), url or f"https://{src}.pl/{title}"),
    )


T = datetime(2026, 12, 5, 19, 0, tzinfo=TZ)


def test_titles_match():
    assert titles_match("Koncert: Kult w Tarnowie", "KULT")
    assert titles_match("Dziady – spektakl Teatru Solskiego", "Dziady")
    assert not titles_match("Kult", "Kultura")
    assert not titles_match("Jazz w Bazie", "Rock w Bazie")


def test_inflected_titles_match():
    assert titles_match("Dyskusyjny Klub Sportowy", "Spotkanie Dyskusyjnego Klubu Sportowego")
    assert not titles_match("Dyskusyjny Klub Sportowy", "Dyskusyjny Klub Książki")
    assert not titles_match("Klub Sportowy", "Spotkanie Klubu Sportowego Unia")  # one stem is not enough


def test_dedup_merges_across_sources_and_keeps_all_links():
    a = ev("Kult – koncert", T, src="ebilet", prio=40)
    b = ev("KULT", T + timedelta(minutes=30), src="venue", prio=70, lat=50.01, lon=20.98)
    c = ev("Kult", T, src="other", town="Dębica")  # different town → different event
    state: dict = {}
    out = deduplicate([a, b, c], state)
    assert len(out) == 2
    merged = next(e for e in out if len(e.all_sources()) == 2)
    assert merged.source.source_id == "venue"  # higher priority wins
    assert {r.source_id for r in merged.all_sources()} == {"ebilet", "venue"}


def test_same_facebook_event_merges_whatever_the_titles():
    a = ev("Oczami i sercem - wernisaż malarstwa, ikon i fotografii artystycznej", T, src="facebook",
           url="https://www.facebook.com/events/29083040651352149/", lat=50.02693, lon=20.99951)
    b = ev("Wernisaż: Oczami i sercem. Dwa spojrzenia wspólna pasja.", T, src="it",
           url="https://www.it.tarnow.pl/wydarzenie/wernisaz-oczami-i-sercem/", lat=50.0121, lon=20.9858)
    b.sources = [b.source, SourceRef("it", "FB", "https://www.facebook.com/events/29083040651352149/?acontext=%7B%7D")]
    out = deduplicate([a, b], {})
    assert len(out) == 1 and len(out[0].all_sources()) == 2  # the two Facebook links are one link


def test_uids_are_stable_between_runs():
    state: dict = {}
    first = deduplicate([ev("Dziady", T, src="teatr")], state)[0].uid
    # Next day a second source appears; the merged event keeps the old UID.
    second = deduplicate([ev("Dziady", T, src="teatr"), ev("Dziady spektakl", T, src="ebilet", prio=90)], state)
    assert len(second) == 1 and second[0].uid == first


def test_categories():
    assert detect("Koncert kolęd dla dzieci")[:2] == ["koncerty", "dzieci"]
    assert detect("Mecz Unia Tarnów – Stal")[0] == "sport"
    assert detect("Wernisaż wystawy malarstwa")[0] == "wystawy"
    # A trailing space in a keyword means a whole word: rock is music, Rocky is not.
    assert "koncerty" not in detect("Jestem Rocky")
    assert "koncerty" in detect("Koncert rockowy") and "koncerty" in detect("Rock & Blues Night")
    assert "koncerty" not in detect("Operator drona – pokaz")


def test_film_and_concert_pairs_resolved():
    from tarnow_events.categorize import categorize

    def cats(title, source_default="inne", source_cats=None, desc=None):
        e = ev(title, T)
        e.description = desc
        e.categories = source_cats or [source_default]
        categorize(e, source_default, from_source=e.categories != [source_default])
        return e.categories

    assert cats("Jestem Rocky (Kino Millenium (CSM))", "kino", desc="biograficzny, dramat") == ["kino"]
    assert cats("Orkiestra (Multikino)", "kino") == ["kino"]
    assert cats("Jestem Rocky / Napisy", source_cats=["kino", "koncerty"]) == ["kino"]  # AI guessed both
    assert cats("Koncert Muzyki Filmowej", "koncerty") == ["koncerty"]
    assert cats("MUZYKA Z FILMÓW ANDRZEJA WAJDY") == ["koncerty"]
    assert set(cats("Metallica: koncert w kinie – retransmisja", "kino")) == {"kino", "koncerty"}
    assert set(cats("Met Opera: Tosca – transmisja", "kino")) == {"kino", "koncerty"}
    assert set(cats("Balet Bolszoj: Dziadek do orzechów – retransmisja", "kino")) == {"kino", "teatr"}
    assert cats("Kino moralnego niepokoju", "teatr") == ["teatr"]  # a play titled after film: theatre says teatr


def test_to_datetime():
    dt, all_day = to_datetime("2026-12-05")
    assert all_day and dt.tzinfo is not None
    dt, all_day = to_datetime("2026-12-05T19:00")
    assert not all_day and dt.hour == 19
    # EventON (Arena Jaskółka): unpadded month and day, offset "+1:00". 6 January, not 1 June.
    dt, all_day = to_datetime("2027-1-6T17:00+1:00")
    assert (dt.month, dt.day, dt.hour, all_day) == (1, 6, 17, False)
    dt, all_day = to_datetime("2027-3-5")
    assert (dt.month, dt.day, all_day) == (3, 5, True)


def test_ics_roundtrip():
    e = ev("Dziady", T)
    e.uid = "x@t"
    e.sources = [e.source, SourceRef("b", "B", "https://b.pl/x")]
    cal = icalendar.Calendar.from_ical(build_calendar("Test", "d", [e]))
    vevents = [c for c in cal.walk("VEVENT")]
    assert len(vevents) == 1
    assert "https://b.pl/x" in str(vevents[0]["DESCRIPTION"])
    assert str(vevents[0]["URL"]).startswith("https://a.pl")  # no page of ours: the organiser's
    cal = icalendar.Calendar.from_ical(build_calendar("Test", "d", [e], {"x@t": "wydarzenie/dziady/"}, "https://w.pl"))
    ve = cal.walk("VEVENT")[0]
    assert str(ve["URL"]) == "https://w.pl/wydarzenie/dziady/"
    assert "Więcej: https://w.pl/wydarzenie/dziady/" in str(ve["DESCRIPTION"])


def test_facebook_parser():
    html = (
        '<script type="application/json">{"x":{"id":"123456789","name":"Quiz","start_timestamp":1796500000,'
        '"event_place":{"name":"Pub X","location":{"latitude":50.01,"longitude":20.98}},'
        '"event_description":{"text":"Opis"},'
        '"event_buy_ticket_url":"https://l.facebook.com/l.php?u=https%3A%2F%2Fbiletyna.pl%2Fquiz%2F1&h=x"},'
        ' "y":{"id":"999999999","name":"Other","start_timestamp":1}}</script>'
    )
    d = parse_event_page(html, "123456789")
    assert d["title"] == "Quiz" and d["place"] == "Pub X" and d["lat"] == 50.01
    assert d["tickets"] == "https://biletyna.pl/quiz/1"
    assert find_event_ids("see https://www.facebook.com/events/foo/bar/123456789/?x=1") == {"123456789"}


def test_collapse_daily_exhibition_but_not_weekly_class():
    from tarnow_events.series import collapse_series, is_long
    daily = [ev("Wystawa X", T + timedelta(days=d), src="muzeum") for d in (0, 1, 2, 4, 5, 6, 7, 8, 9)]
    for e in daily:
        e.categories = ["wystawy"]
    weekly = [ev("Joga", T + timedelta(days=7 * w), src="muzeum") for w in range(4)]
    out = collapse_series(daily + weekly)
    exh = [e for e in out if e.title == "Wystawa X"]
    assert len(exh) == 1 and exh[0].all_day and is_long(exh[0])
    assert len([e for e in out if e.title == "Joga"]) == 4


def test_long_counts_the_last_day():
    from datetime import datetime
    from tarnow_events.models import TZ
    from tarnow_events.series import is_long
    fair = ev("Świąteczne Targi Włoskie", datetime(2026, 12, 13, tzinfo=TZ))
    fair.all_day, fair.end = True, datetime(2026, 12, 20, tzinfo=TZ)
    assert is_long(fair)  # 13–20.12: eight days
    fair.end = datetime(2026, 12, 19, tzinfo=TZ)
    assert not is_long(fair)  # 13–19.12: a week, not longer


def test_junk_filter_and_town_names():
    from tarnow_events.categorize import is_junk
    from tarnow_events.geo import canonical_town
    for t in ["DEICHMANN: black week -50% na wybrane produkty", "Planowane wyłączenia prądu", "BMW uderzyło w tył Nissana"]:
        assert is_junk(t), t
    # Council business is listed, with who it is for (audience.py).
    for t in ["Koncert kolęd", "Komisarz Alex – spektakl dla dzieci", "Dzień otwarty w ZSM",
              "XXXI Sesja Rady Gminy Wierzchosławice", "XVII Komisja Kultury, Sportu"]:
        assert not is_junk(t), t
    assert canonical_town("Tarnow") == "Tarnów" and canonical_town("Kraków") == "Kraków"
    assert detect("Tribute to Pink Floyd")[0] == "koncerty"
    assert detect("Lotto SuperLiga: Handball Stal Mielec")[0] == "sport"


def test_rss_prefilter_needs_a_date():
    from tarnow_events.sources.rss import DATE_HINT
    assert DATE_HINT.search("Koncert odbędzie się 12 grudnia o godz. 18")
    assert DATE_HINT.search("Zapraszamy w sobotę 05.12")
    assert not DATE_HINT.search("Radni przyjęli budżet gminy na przyszły rok")


def test_daily_ai_budget_is_enforced(tmp_path):
    from tarnow_events.ai import Gemini
    from tarnow_events.config import Settings
    s = Settings.from_env()
    s.cache_dir, s.gemini_api_key, s.ai_daily_limit, s.ai_max_calls = tmp_path, "test-key", 2, 100
    g = Gemini(s)
    assert g.budget_left()
    g._count_call(); g._count_call()
    assert not g.budget_left()
    assert Gemini(s).calls_today() == 2  # persisted across runs of the same day
    assert g._generate("x") is None  # refuses without making a request


def test_consecutive_performances_are_not_collapsed():
    from tarnow_events.series import collapse_series
    shows = []
    for d, h in ((0, 18), (1, 17), (2, 17)):
        e = ev("Azoty Fiction", T.replace(hour=h) + timedelta(days=d), src="teatr")
        e.end, e.categories = e.start + timedelta(hours=3), ["teatr"]
        shows.append(e)
    out = collapse_series(shows)
    assert len(out) == 3 and not any(e.all_day for e in out)


def test_time_is_read_from_description():
    from tarnow_events.timeinfer import infer_time
    a = ev("Koncert", T.replace(hour=0), all_day=True); a.description = "Zapraszamy, godz. 18:30, wstęp wolny"
    assert infer_time(a) and a.start.hour == 18 and a.start.minute == 30 and not a.all_day
    b = ev("Spektakl", T.replace(hour=0), all_day=True); b.description = "27 listopada 18:00-21:00"
    assert infer_time(b) and b.start.hour == 18 and b.end.hour == 21
    c = ev("Warsztaty", T.replace(hour=0), all_day=True); c.description = "Grupa I 10:00, grupa II 12:00"
    assert not infer_time(c) and c.all_day  # ambiguous: stays all-day
    d = ev("Mamoteka", T.replace(hour=0), all_day=True); d.description = "Spotkanie rozpocznie się o godz. 17. Wstęp wolny."
    assert infer_time(d) and (d.start.hour, d.start.minute) == (17, 0)
    e = ev("Targ", T.replace(hour=0), all_day=True); e.description = "Targ będzie czynny od godz. 9 do 14."
    assert infer_time(e) and e.start.hour == 9 and e.end.hour == 14
    f = ev("Lodowisko", T.replace(hour=0), all_day=True); f.description = "Otwarte do godz. 21."
    assert not infer_time(f) and f.all_day  # when it closes, not when it starts
    g = ev("Miasteczko Mikołaja", T.replace(hour=0), all_day=True)
    g.description = "Uzdrowisko, godz: 09:00. Basen jest czynny w weekendy w godz. 11–21."
    assert not infer_time(g) and g.all_day  # the pool's opening hours are not the event's
    h = ev("Debata", T.replace(hour=0), all_day=True); h.description = "Wstęp wolny. Początek o 10:00."
    assert infer_time(h) and h.start.hour == 10


def test_free_entry_is_read_from_text():
    from tarnow_events.tickets import infer_free, says_free
    for text in ("Wstęp wolny.", "🎟️ WSTĘP WOLNY 🎟️", "Udział w zawodach jest bezpłatny.", "Wstęp: wolny",
                 "Bezpłatne zajęcia dla dzieci", "Darmowe wejściówki dostępne są w szkołach."):
        assert says_free(text), text
    for text in ("Wstęp wolny dla dzieci do lat 3.", "Bilety: 20 zł, wstęp wolny dla seniorów",
                 "Odbierz bezpłatną puszkę napoju", "Wstęp wolny dla posiadaczy karty", None):
        assert not says_free(text), text
    a = ev("Wernisaż", T); a.description = "Termin: 19 listopada, godzina 17:00\n\nWstęp wolny."
    assert infer_free(a) and a.price == "Wstęp wolny"
    b = ev("Koncert", T); b.price = "40 zł"; b.description = "Wstęp wolny"
    assert not infer_free(b) and b.price == "40 zł"  # the source's price wins


ARTICLE = """<html><head><meta property="og:title" content="Dziś kolejne spotkanie Mamoteki - TARNÓW"></head><body>
<header><a href="/">Tarnów</a> godz. 8:00-15:30 urząd czynny</header>
<main><section><aside>WARTO PRZECZYTAĆ <a href="/x">Koncert o godz. 19</a></aside>
<div>26.11.2026, 10:08</div><p>Już dzisiaj odbędzie się kolejne spotkanie Mamoteki.</p>
<p>Spotkanie rozpocznie się o godz. 17. Wstęp wolny.</p></section></main></body></html>"""


def test_time_and_free_entry_from_the_events_own_page(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from tarnow_events import http, images
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=ARTICLE))
    assert images.page_hints(ARTICLE) == {"h": ["17:00"], "f": True, "n": "Dziś kolejne spotkanie Mamoteki - TARNÓW",
                                         "p": None, "pr": None, "hv": images.HINTS_VERSION}
    a = ev("Spotkanie Mamoteka", T.replace(hour=0), src="tarnow", url="https://tarnow.pl/mamoteka", all_day=True)
    # A daily digest page two events link to: whose hour is it? Not used.
    b = ev("Spotkanie Mamoteki", T.replace(hour=0), src="d", url="https://d.pl/dzis", all_day=True)
    c = ev("Kiermasz ciast", T.replace(hour=0), src="d", url="https://d.pl/dzis", all_day=True)
    # A page whose heading is about something else is not this event's page.
    d = ev("Turniej szachowy", T.replace(hour=0), src="x", url="https://x.pl/mamoteka", all_day=True)
    stats = images.enrich_images([a, b, c, d], tmp_path, listing_urls=set())
    assert not a.all_day and (a.start.hour, a.start.minute) == (17, 0) and a.price == "Wstęp wolny"
    assert b.all_day and c.all_day and d.all_day and not (b.price or c.price or d.price)
    assert stats["times_from_pages"] == 1 and stats["free_from_pages"] == 1


def test_page_image_prefers_og_image():
    from tarnow_events.images import page_image
    html = '<html><head><meta property="og:image" content="/img/plakat.jpg"></head></html>'
    assert page_image(html, "https://x.pl/wydarzenie/1") == "https://x.pl/img/plakat.jpg"
    assert page_image("<html></html>", "https://x.pl/") is None


def test_listing_posters_are_matched_to_ai_events_by_alt_text():
    from tarnow_events.pictures import listing_images, listing_picture
    html = """<html><body><img src="/logo.png" alt="Centrum Sztuki Mościce">
    <div class="list">
      <img src="/Imprezy/ImageData.ashx?id=66&amp;mode=thumb" alt="Mościce na fali-Karnet">
      <img src="/Imprezy/ImageData.ashx?id=68&amp;mode=thumb" alt="Spotkanie-Mościce na fali">
      <img src="/a.jpg" alt="Plakat"><img src="/b.jpg" alt="Plakat">
      <img src="/pixel.gif" width="1" height="1" alt="Koncert noworoczny w Mościcach">
    </div></body></html>"""
    posters = listing_images(html, "https://bilety.csm.tarnow.pl/Imprezy/default.aspx")
    pic = lambda t: listing_picture(t, posters)
    assert pic("Mościce na fali – Karnet") == "https://bilety.csm.tarnow.pl/Imprezy/ImageData.ashx?id=66&mode=thumb"
    assert pic("Spotkanie: Mościce na fali") .endswith("id=68&mode=thumb")
    assert pic("Spotkanie - Mościce na fali w CSM").endswith("id=68&mode=thumb")  # the AI added words
    assert pic("Mościce na fali") is None  # fits both posters equally
    assert pic("Plakat") is None and pic("Koncert noworoczny w Mościcach") is None  # ambiguous alt; a pixel
    assert pic("Centrum Sztuki Mościce") is None  # the logo
    assert listing_images(html, "https://x.pl/", ".list") and "Centrum" not in str(listing_images(html, "https://x.pl/", ".list"))


def test_listing_thumbnail_is_the_poster_only_when_nothing_better():
    from tarnow_events.images import tidy_gallery
    csm = ev("Spotkanie - Mościce na fali", T, src="csm", prio=80)
    csm.listing_image = "https://bilety.csm.tarnow.pl/Imprezy/ImageData.ashx?id=68&mode=thumb"
    kultura = ev("Mościce na fali – Festiwal ludzi morza", T, src="kultura", prio=60)
    kultura.image = "https://kultura.tarnow.pl/wp-content/uploads/plakat.jpg"
    merged = merge([csm, kultura])
    tidy_gallery(merged)
    assert merged.image == kultura.image  # the larger copy on another site wins over the higher-priority thumbnail
    alone = ev("Mościce na fali - Karnet", T, src="csm", prio=80)
    alone.listing_image = "https://bilety.csm.tarnow.pl/Imprezy/ImageData.ashx?id=66&mode=thumb"
    tidy_gallery(alone)
    assert alone.image == alone.listing_image


def test_svg_is_a_poster_only_where_named_as_the_events_picture(tmp_path):
    import json, time
    from tarnow_events.images import enrich_images, page_image
    from tarnow_events.pictures import content_images, logo_like
    from tarnow_events.seo import _page
    poster = "https://www.biblioteka.tarnow.pl/wp-content/uploads/2026/11/Early-Stage-F8.svg"
    assert logo_like(poster) and not logo_like(poster, declared=True)
    assert logo_like("https://x.pl/logo-biblioteka.svg", declared=True)
    # Lazy-loaded featured image (src is a placeholder); the footer's SVG banners are not it.
    lazy = 'src="data:image/svg+xml;base64,PHN2Zz4="'
    html = (f'<main><img width="600" height="600" data-src="{poster}" class="wp-post-image lazyload" {lazy}>'
            f'<img width="300" height="300" data-src="https://x.pl/inna.svg" class="wp-image-1" {lazy}></main>'
            f'<footer><img width="198" height="30" data-src="https://x.pl/nprc.svg"></footer>')
    assert page_image(html, "https://www.biblioteka.tarnow.pl/wydarzenia/early-stage-633") == poster
    related = ('<main><ul class="tribe-related-events"><li><a class="url" href="https://x.pl/inne/">'
               '<img src="https://x.pl/inne.jpg" class="wp-post-image"></a></li></ul></main>')
    assert page_image(related, "https://x.pl/to/") is None  # another event's featured image
    plain = html.replace("wp-post-image", "x")
    assert page_image(plain, "https://x.pl/e") is None
    assert page_image(plain.replace("</main>", '<img data-src="/zdjecie.jpg" width="800"></main>'), "https://x.pl/e") \
        == "https://x.pl/zdjecie.jpg"  # the article's first real picture: SVG decorations are skipped
    assert content_images(f'<p><img src="{poster}"></p>', "https://x.pl/") == []
    # The source's own SVG poster (MEC media:content) survives enrichment...
    e = ev("Early Stage", T, src="biblioteka", url="https://www.biblioteka.tarnow.pl/wydarzenia/early-stage-633")
    e.image = poster
    (tmp_path / "images.json").write_text(json.dumps(
        {e.source.url: {"i": None, "t": time.time(), "k": [], "h": [], "pv": 4}}))
    enrich_images([e], tmp_path, listing_urls=set())
    assert e.image == poster
    # ...but social previews get the site's own picture: they cannot show SVG.
    page = _page("https://tarnow-wydarzenia.pl", "w/", "Early Stage", "d", "", image=poster)
    assert 'og:image" content="https://tarnow-wydarzenia.pl/og-image.png"' in page


def test_logo_repeated_across_pages_is_ignored(tmp_path):
    import json, time
    from tarnow_events.images import enrich_images
    now = time.time()
    cache = {f"https://x.pl/e/{i}": {"i": "https://x.pl/logo.png", "t": now, "k": [], "h": []} for i in range(3)}
    cache["https://x.pl/e/9"] = {"i": "https://x.pl/poster9.jpg", "t": now, "k": [], "h": []}
    (tmp_path / "images.json").write_text(json.dumps(cache))
    a = ev("A", T, src="x", url="https://x.pl/e/1")
    b = ev("B", T, src="x", url="https://x.pl/e/9")
    enrich_images([a, b], tmp_path, listing_urls=set())
    assert a.image is None and b.image == "https://x.pl/poster9.jpg"


def test_repeated_event_poster_is_not_a_logo(tmp_path):
    import json, time
    from tarnow_events.images import enrich_images, event_key
    now = time.time()
    # One exhibition, one page per day (+ a re-added "-2" copy): the same poster on all of them.
    pages = [f"https://it.pl/wydarzenie/wystawa/2026-11-{d}/" for d in (19, 20, 21, 22)]
    pages.append("https://it.pl/wydarzenie/wystawa-2/2026-11-23/")
    cache = {p: {"i": "https://it.pl/wystawa.webp", "t": now, "v": now, "k": [], "h": []} for p in pages}
    (tmp_path / "images.json").write_text(json.dumps(cache))
    a = ev("Wystawa", T, src="it", url=pages[0])
    enrich_images([a], tmp_path, listing_urls=set())
    assert a.image == "https://it.pl/wystawa.webp"
    assert event_key("https://it.pl/wydarzenie/x/2026-11-19/") == event_key("https://it.pl/wydarzenie/x-3/") \
        == "https://it.pl/wydarzenie/x"
    assert event_key("https://x.pl/e/1") != event_key("https://x.pl/e/2")


def test_dead_cached_image_makes_page_be_read_again(tmp_path, monkeypatch):
    import json, time
    from types import SimpleNamespace
    from tarnow_events import http, images
    now = time.time()
    (tmp_path / "images.json").write_text(json.dumps({
        "https://x.pl/e/1": {"i": "https://x.pl/old-hash1.jpg", "t": now - 86400, "k": [], "h": [], "p": None},
        "https://x.pl/e/2": {"i": "https://x.pl/ok.jpg", "t": now - 86400, "k": [], "h": [], "p": None,
                             "pv": images.PAGE_VERSION, "pl": images.PLACE_VERSION, "kv": images.SHOPS_VERSION},
    }))
    monkeypatch.setattr(http, "gone", lambda url: "old-hash" in url)
    page = '<meta property="og:image" content="/new-hash2.jpg">'
    fetched = []
    monkeypatch.setattr(http, "get", lambda url, **kw: fetched.append(url) or SimpleNamespace(text=page))
    a = ev("A", T, src="x", url="https://x.pl/e/1")
    b = ev("B", T, src="x", url="https://x.pl/e/2")
    stats = images.enrich_images([a, b], tmp_path, listing_urls=set())
    assert a.image == "https://x.pl/new-hash2.jpg" and b.image == "https://x.pl/ok.jpg"
    assert fetched == ["https://x.pl/e/1"] and stats["dead_images"] == 1
    cache = json.loads((tmp_path / "images.json").read_text())
    assert cache["https://x.pl/e/2"]["v"] > now - 5  # checked today, not again until tomorrow


def test_listing_town_is_corrected_from_address():
    from tarnow_events.geo import correct_tarnow, nearest_town
    assert correct_tarnow("Tarnów", "Klub Attenzione Brzesko ul. Kopernika 18d,Brzesko") == "Brzesko"
    assert correct_tarnow("Tarnów", "ulica Rynek 1, 33-300 Nowy Sącz, Polska") == "Nowy Sącz"
    assert correct_tarnow("Tarnów", "Lusławice 250, 32-840 Zakliczyn gmina") == "Lusławice"
    # Street names derived from towns, or an address that also says Tarnów, keep Tarnów.
    assert correct_tarnow("Tarnów", "Hala, ul. Dębicka 12") == "Tarnów"
    assert correct_tarnow("Tarnów", "Galeria Krakowska, ul. Krakowska 5, Tarnów") == "Tarnów"
    assert correct_tarnow("Dębica", "ul. Tarnowska 1") == "Dębica"
    assert nearest_town(49.98908, 20.61254) == "Brzesko"


def test_source_pin_far_from_tarnow_overrides_listing_town(tmp_path):
    from tarnow_events.config import SourceConfig
    from tarnow_events.geo import Geocoder
    from tarnow_events.pipeline import is_tarnow, locate
    e = ev("Impreza", T, town="Tarnów", lat=49.98908, lon=20.61254)
    cfg = SourceConfig(id="a", name="A", type="jsonld", url="https://a.pl", town="Tarnów")
    dist = locate(e, cfg, Geocoder(tmp_path, online=False), 50)
    assert 20 < dist < 35 and e.town == "Brzesko" and not is_tarnow(e)


def test_links_point_to_readable_pages():
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.sources.base import Source, is_machine_url
    for u in ["https://api.lu.ma/ics/get?entity=calendar&id=x", "https://www.halogorlice.info/rss/articles/pl",
              "https://x.pl/feed/", "https://x.pl/wp-json/tribe/events/v1/events", "https://x.pl/?format=feed&type=rss"]:
        assert is_machine_url(u), u
    for u in ["https://luma.com/enkn0pqj", "https://x.pl/feed-the-birds", "https://x.pl/plik.pdf"]:
        assert not is_machine_url(u), u
    luma = Source(SourceConfig(id="l", name="L", type="ics", url="https://api.lu.ma/ics/get?id=1"), Settings.from_env())
    e = luma.make_event(title="Meetup", start="2026-11-24T17:30", url=None,
                        description="Uzyskaj aktualne informacje na: https://luma.com/enkn0pqj\n\nAdres: Sala")
    assert e.source.url == "https://luma.com/enkn0pqj"
    assert luma.readable_url(None) == "https://lu.ma/"


def test_rss_events_link_to_their_article():
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.sources.rss import RssSource
    feed = "https://www.halogorlice.info/rss/articles/pl"
    src = RssSource(SourceConfig(id="h", name="H", type="rss", url=feed), Settings.from_env())
    arts = [(t, link, "", 0.0) for t, link in [
        ("Koncert kolęd w gorlickiej bazylice już w niedzielę", "https://h.pl/artykul/1"),
        ("Ruch wahadłowy na ul. Sienkiewicza", "https://h.pl/artykul/2"),
        ("Mecz Glinika", "https://h.pl/artykul/3"), ("Mecz Sokoła", "https://h.pl/artykul/4")]]
    arts += [("Co? Gdzie? Halo! Weekend", "https://h.pl/artykul/5", "kino wystawa pt jozef barut architekt miasta w dworze", 1.0),
             ("Co? Gdzie? Halo! Tydzień", "https://h.pl/artykul/6", "wystawa pt jozef barut architekt miasta ostatnie dni", 2.0)]
    # Round-up article: the newest one whose text names the event.
    assert src._article_url({"title": "Wystawa pt. Józef Barut. Architekt miasta"}, arts) == "https://h.pl/artykul/6"
    assert src._article_url({"title": "Koncert kolęd", "url": feed}, arts) == "https://h.pl/artykul/1"
    assert src._article_url({"title": "Mecz", "url": None}, arts) is None  # ambiguous: no guessing
    assert src._article_url({"title": "X", "url": "https://h.pl/artykul/9"}, arts) == "https://h.pl/artykul/9"


def test_rss_event_given_the_news_list_finds_its_article_among_its_batch():
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.dedup import norm_title
    from tarnow_events.sources.rss import RssSource
    # 21.12.2026: tarnow.pl's "Karuzela wenecka na rynku" pointed at the news list: its article's headline is the fair's.
    listing = "https://www.tarnow.pl/Dla-mieszkancow/Aktualnosci"
    src = RssSource(SourceConfig(id="t", name="T", type="rss", url=listing), Settings.from_env())
    fair = listing + "/Miasto/Kiermasz-swiateczny-na-rynku"
    old = listing + "/Miasto/Wkrotce-Kiermasz-Swiateczny"
    choir = listing + "/Miasto/Tarnowski-Chor-Anielski"
    arts = [("Kiermasz świąteczny na rynku", fair, norm_title(
                "Na rynku przez cały czas trwania Miasteczka Świątecznego działa karuzela wenecka. Mogą z niej "
                "skorzystać dzieci do 12. roku życia codziennie w godz. od 12 do 20."), 3.0),
            ("Tarnowski Chór Anielski", choir, norm_title("Śpiewamy kolędy na rynku przy choince."), 2.0),
            ("Wkrótce Kiermasz Świąteczny", old, norm_title("Na rynku stanie karuzela wenecka dla dzieci."), 1.0)]
    item = {"title": "Karuzela wenecka na rynku", "url": listing, "_links": {fair, choir}}
    assert src._article_url(item, arts) == fair
    # Its batch read one article: that one.
    assert src._article_url({"title": "Coś", "url": listing, "_links": {choir}}, arts) == choir
    # Batch unknown (an answer from before): as before, no guess between the two that name it.
    assert src._article_url({"title": "Karuzela wenecka na rynku", "url": listing}, arts) == listing


def test_rss_event_given_the_front_page_finds_its_article_by_word_stems():
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.dedup import norm_title
    from tarnow_events.sources.rss import RssSource
    # TEMI (WordPress REST posts): the AI answered https://www.temi.pl/ and the title in other word forms.
    src = RssSource(SourceConfig(id="temi", name="TEMI", type="rss",
                                 url="https://www.temi.pl/wp-json/wp/v2/posts?per_page=30"), Settings.from_env())
    art = "https://www.temi.pl/tarnow/dzieci-z-rodzin-zastepczych-czekaja-na-prezent-mozesz-zostac-sw-mikolajem"
    text = norm_title("Ruszyła trzecia edycja akcji „Listów do Świętego Mikołaja”, w której każdy może wybrać list.")
    arts = [("Dzieci z rodzin zastępczych czekają na prezent. Możesz zostać św. Mikołajem!", art, text, 1.0),
            ("Mikołaj na rynku", "https://www.temi.pl/tarnow/mikolaj-na-rynku", "swiety mikolaj przyjedzie na rynek", 2.0)]
    item = {"title": "Akcja 'Listy do Świętego Mikołaja'", "url": "https://www.temi.pl/"}
    assert src._article_url(item, arts) == art
    assert src._article_url({**item, "url": "https://www.temi.pl"}, arts) == art
    # Two words in other forms are not enough to pick an article.
    assert src._article_url({"title": "Listy Mikołaja", "url": "https://www.temi.pl/"}, arts) == "https://www.temi.pl/"


def test_long_description_is_cut_at_a_word_with_ellipsis():
    from tarnow_events.pipeline import DESC_CHARS, short_desc
    text = "Zapraszamy na koncert. " * 70
    out = short_desc(text)
    assert out.endswith("…") and len(out) <= DESC_CHARS + 1 and not out[:-1].endswith(("Zaprasz", " "))
    assert short_desc("Krótki opis.") == "Krótki opis." and short_desc("") is None


def test_long_description_ends_with_a_whole_paragraph_or_list_item():
    """"### Makijaże do…", the heading of a list that was cut off (1.1.2027)."""
    from tarnow_events.pipeline import DESC_CHARS, DESC_WHOLE, read_more, short_desc
    lead = "Uczymy się malować oko i usta. " * 32  # 992 letters
    items = "- Makijaż dzienny, lekki i świeży\n- Makijaż wieczorowy, mocniejszy\n"
    head = lead + "\n\n" + "Zabierz lusterko. " * 9 + "\n\n### Makijaże do wyboru\n"
    out = short_desc(head + items * 9)
    assert out.endswith("Zabierz lusterko.") and "###" not in out
    out = short_desc(lead + "\n\n" + items * 12)  # a list goes on to its last whole item
    assert out.split("\n")[-1] in items.split("\n") and DESC_CHARS - 40 < len(out) <= DESC_CHARS
    assert short_desc(lead + "\n\n**W programie:**\n\n" + "Słowo " * 200).endswith("usta.")
    # A heading after a short first paragraph, and a long text under it: cut in the text, as before.
    assert short_desc("Zapraszamy.\n\n### Program\n" + "Słowo " * 400).endswith("Słowo…")
    assert short_desc("a" * 700 + "\n\n### " + "Słowo " * 300) == "a" * 700  # never in a heading
    # Only a little left: the whole text, and no "Czytaj dalej" for it.
    whole = (lead + "\n\n" + items * 9)[:DESC_WHOLE]
    assert len(whole) > DESC_CHARS and short_desc(whole) == whole.strip()
    e = ev("Kurs", T)
    e.description = whole
    assert not read_more(e)
    e.description += "Słowo " * 20
    assert read_more(e)


def test_ticket_link_belongs_to_the_event():
    from tarnow_events.tickets import choose_ticket, free_ticket, is_ticket_url, page_ticket_candidates
    assert is_ticket_url("https://www.ebilet.pl/muzyka/rock/kult/") and is_ticket_url("https://bilety.teatr.tarnow.pl/spektakl/12")
    assert not is_ticket_url("https://biletyna.pl/") and not is_ticket_url("https://teatr.tarnow.pl/repertuar/")
    # Skrzyszów's XV Koncert Skrzyszowskich Serc sells at Evently (21.12.2026)
    assert is_ticket_url("https://app.evently.pl/events/16005-xv-koncert-skrzyszowskich-serc-skolim-elektryczne-gitary")
    for url in ("https://rezerwacja.penderecki-center.pl/wydarzenie/372", "https://ekobilet.pl/e/mode-machine-648372",
                "https://superticket.pl/bilety/please-stand-up-tarnow-2027", "https://www.artbilet.pl/metro-35-lat",
                "https://biletysokol.pl/wydarzenie/?id=169997", "https://ticketclub.pl/sick-saints-after-glam-tour-2026/",
                "https://kabaretowebilety.pl/nowy-sacz/polska-noc-kabaretowa-2027/wydarzenie/10048"):
        assert is_ticket_url(url), url
    assert not is_ticket_url("https://penderecki-center.pl/news/372")  # the centre's news, not its box office
    # Any host with "bilet" in it sells tickets; a venue's own box office even at its front page: Blue Velvet's
    # Sylwester said "Kupić online bilety.bluevelvet.pl/" and had no button (23.12.2026). A shop's front page still not.
    assert is_ticket_url("https://bilety.bluevelvet.pl/") and is_ticket_url("https://kupbilety.klub.pl")
    assert is_ticket_url("https://mojbilet.pl/wydarzenie/sylwester-2026")
    assert not is_ticket_url("https://mojbilet.pl/") and not is_ticket_url("https://tarnow.biletyna.pl/")
    e = ev("Sylwester klubowy", T); e.description = "Kupić online bilety.bluevelvet.pl/ lub https://bilety.bluevelvet.pl/."
    assert free_ticket(e) == "https://bilety.bluevelvet.pl/"
    html ="""<html><body><header><a href="https://www.ebilet.pl/teatr/inny-spektakl/">Kup</a></header>
      <article><h1>Dziady</h1><p>Bilety: <a href="https://biletyna.pl/teatr/Dziady/Tarnow">kup bilet</a></p></article>
      <footer><a href="https://www.bilety24.pl/wydarzenie/cos-innego-123">Polecamy</a></footer></body></html>"""
    cands = page_ticket_candidates(html, "https://teatr.pl/dziady")
    assert len(cands) == 3 and sum(c["c"] for c in cands) == 2  # header + footer are not the event's
    assert choose_ticket(ev("Dziady – spektakl", T), cands) == "https://biletyna.pl/teatr/Dziady/Tarnow"
    # Several shop links in the content and none names the event: no guessing.
    many = [{"u": f"https://www.ebilet.pl/x/inne-{i}/", "x": "", "c": 0, "j": 0} for i in range(3)]
    assert choose_ticket(ev("Jazz w Bazie", T), many) is None
    e = ev("Kult", T, url="https://kult.pl/trasa"); e.description = "Bilety: https://www.ebilet.pl/muzyka/rock/kult/."
    assert free_ticket(e) == "https://www.ebilet.pl/muzyka/rock/kult/"


def test_slugify_polish_and_length():
    from tarnow_events.seo import slugify
    assert slugify("Łódź – Żółć: koncert „Kult” #2") == "lodz-zolc-koncert-kult-2"
    assert slugify("!!!") == "wydarzenie"
    assert len(slugify("słowo " * 40)) <= 70 and not slugify("słowo " * 40).endswith("-")


def test_seo_pages_sitemap_and_jsonld(tmp_path):
    import json
    import re

    from tarnow_events.seo import write_seo
    a, b = ev("Koncert Kult", T, src="a"), ev("Koncert Kult", T + timedelta(hours=2), src="b")
    past = ev("Było", T - timedelta(days=3), src="c")
    cinema = ev("Seans", T, src="d")
    cinema.in_main = False
    for i, e in enumerate((a, b, past, cinema)):
        e.uid = f"uid{i}abcdef@x"
    a.cancelled, a.description = True, "Opis <b>koncertu</b>"
    pages = write_seo(tmp_path, "https://example.pl", [a, b, past, cinema], T - timedelta(days=1))
    assert pages == {"uid0abcdef@x": "wydarzenie/2026-12-05/koncert-kult/",
                     "uid1abcdef@x": "wydarzenie/2026-12-05/koncert-kult-uid1ab/"}
    html = (tmp_path / pages[a.uid] / "index.html").read_text()
    assert '<link rel="canonical" href="https://example.pl/wydarzenie/2026-12-05/koncert-kult/">' in html
    assert '<div class="desc" data-c="inne"><p>Opis &lt;b&gt;koncertu' in html and "<b>koncertu</b>" not in html
    # The style and the script are the same on every page: two files beside them, at an address that changes with them.
    assert "<style>" not in html and len(html) < 40_000
    css, js = ((tmp_path / f"strona.{x}").read_text() for x in ("css", "js"))
    version = lambda text: hashlib.sha1(text.encode()).hexdigest()[:10]  # noqa: E731
    assert f'<link rel="stylesheet" href="/strona.css?v={version(css)}">' in html
    assert f'<script src="/strona.js?v={version(js)}" defer></script>' in html and 'getElementById("share")' in js and "<script" not in js
    assert "\n.desc{--paper:" in css and "the paper is light in both themes" not in css.lower()  # whole rules, no loose comment
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html).group(1))
    assert ld["@type"] == "Event" and ld["eventStatus"].endswith("EventCancelled")
    assert ld["startDate"] == "2026-12-05T19:00:00+01:00"
    assert f'href="/{pages[b.uid]}"' in html  # same-day events link to each other
    sitemap = (tmp_path / "sitemap.xml").read_text()
    # home, zrodla, 2 events, and a page per drawn venue (venues.py)
    from tarnow_events.venues import VENUES
    assert sitemap.count("<url>") == 4 + len(VENUES) and "Było" not in sitemap and "/wydarzenia/" not in sitemap
    assert all((tmp_path / "miejsce" / v.key / "index.html").exists() for v in VENUES)
    assert not (tmp_path / "wydarzenia").exists() and 'href="/#dzien=2026-12-05"' in html
    assert "Sitemap: https://example.pl/sitemap.xml" in (tmp_path / "robots.txt").read_text()
    assert 'name="robots" content="noindex"' in (tmp_path / "404.html").read_text()


def test_screenings_get_noindex_pages_by_film_cinema_and_time(tmp_path):
    from tarnow_events.seo import film_title, home_list, write_seo
    assert film_title("Jestem Rocky (Kino Millenium (CSM))") == "Jestem Rocky"
    assert film_title("(Nie)znajomi") == "(Nie)znajomi" and film_title("JESTEM ROCKY") == "JESTEM ROCKY"

    def show(title, place, start, n):
        e = ev(title, start, src=f"s{n}")
        e.location_name, e.in_main, e.categories, e.uid = place, False, ["kino"], f"show{n}@x"
        return e
    a = show("Jestem Rocky (Kino Millenium (CSM))", "Kino Millenium (CSM)", T + timedelta(hours=1, minutes=15), 1)
    a.tickets = "https://bilety.csm.tarnow.pl/Kino/default.aspx?event_id=36993"
    b = show("Jestem Rocky (Multikino Tarnów)", "Multikino Tarnów", T + timedelta(days=1), 2)
    twin = show("Jestem Rocky (Kino Millenium (CSM))", "Kino Millenium (CSM)", T + timedelta(hours=1, minutes=15), 3)
    main = ev("Koncert Kult", T, src="m"); main.uid = "main@x"
    pages = write_seo(tmp_path, "https://example.pl", [main, a, b, twin], T - timedelta(days=1))
    assert pages["show1@x"] == "wydarzenie/2026-12-05/jestem-rocky/kino-millenium-20-15/"
    assert pages["show3@x"] == "wydarzenie/2026-12-05/jestem-rocky/kino-millenium-20-15-2/"
    assert pages["show2@x"] == "wydarzenie/2026-12-06/jestem-rocky/multikino-tarnow-19-00/"
    html = (tmp_path / pages["show1@x"] / "index.html").read_text()
    assert 'name="robots" content="noindex"' in html and "Inne seanse" in html
    assert f'href="/{pages["show2@x"]}"' in html and ">Kup bilet<" in html
    assert "jestem-rocky" not in (tmp_path / "sitemap.xml").read_text()
    assert "Rocky" not in home_list([main, a, b], pages, T - timedelta(hours=1))


def test_ads_off_by_default_and_on_with_both_ids(tmp_path):
    from tarnow_events.ads import HEAD_MARK, SLOT_MARK, apply_ads
    page = f"<head>{HEAD_MARK}</head><main>{SLOT_MARK}<footer></footer></main>"
    (tmp_path / "ads.txt").write_text("stale")
    off = apply_ads(page, tmp_path, None, None)
    assert off == "<head></head><main><footer></footer></main>" and not (tmp_path / "ads.txt").exists()
    assert "adsbygoogle" not in apply_ads(page, tmp_path, "ca-pub-123", "x\"><script>")  # malformed: stays off
    verify_only = apply_ads(page, tmp_path, "ca-pub-1234567890123456", None)  # before approval: no slot yet
    assert '<meta name="google-adsense-account" content="ca-pub-1234567890123456">' in verify_only
    assert "adsbygoogle" not in verify_only and (tmp_path / "ads.txt").exists()
    assert "<script" not in apply_ads(page, tmp_path, "ca-pub-1234567890123456", "x\"><script>")
    on = apply_ads(page, tmp_path, "ca-pub-1234567890123456", "9876543210")
    assert 'data-ad-client="ca-pub-1234567890123456"' in on and 'data-ad-slot="9876543210"' in on
    assert on.index("adsbygoogle.js") < on.index("</head>") < on.index("<ins") < on.index("<footer>")
    assert (tmp_path / "ads.txt").read_text() == "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0\n"


def test_web_all_day_end_is_exclusive_like_ical():
    # Festiwal Czekolady 27-29.11: the model keeps the last day; the page wants the day after it.
    from tarnow_events.pipeline import json_end
    e = ev("Festiwal Czekolady", T.replace(month=11, day=27, hour=0), all_day=True)
    e.end = T.replace(month=11, day=29, hour=0)
    assert json_end(e).startswith("2026-11-30T00:00")
    timed = ev("Koncert", T); timed.end = T + timedelta(hours=2)
    assert json_end(timed) == timed.end.isoformat()
    assert json_end(ev("X", T)) is None


def test_multi_day_events_from_different_sources_merge():
    from tarnow_events.dedup import deduplicate
    d = lambda day: T.replace(month=11, day=day, hour=0)
    a = ev("Festiwal Czekolady na Rynku w Tarnowie", d(27), src="ittarnow", all_day=True); a.end = d(29)
    b = ev("CzekoFest, czyli święto czekolady na rynku", d(28), src="umtarnow", all_day=True); b.end = d(29)
    # Two different exhibitions from one source, overlapping, sharing a word: stay apart.
    x = ev("Wystawa czasowa „do CIEBIE”", d(18), src="ittarnow", all_day=True); x.end = d(30)
    y = ev("Wernisaż wystawy czasowej „ZAUWAŻONE”", d(20), src="muzeum", all_day=True); y.end = d(30)
    out = deduplicate([a, b, x, y], {})
    choc = [e for e in out if "zekol" in e.title.lower()]
    assert len(choc) == 1 and choc[0].day.day == 27 and choc[0].end.day == 29
    assert {r.source_id for r in choc[0].all_sources()} == {"ittarnow", "umtarnow"}
    assert len(out) == 3


def test_daily_digest_repeating_an_exhibition_merges():
    from tarnow_events.dedup import deduplicate
    d = lambda day: T.replace(month=11, day=day, hour=0)
    # halogorlice's daily column lists the same exhibition every day, starting it on the issue's date.
    issues = [ev("Wystawa pt. Józef Barut. Architekt miasta z gruzów", d(23), src="halo", all_day=True,
                 url=f"https://halo.pl/{day}") for day in (23, 24, 25)]
    issues[1].end = issues[2].end = d(30)
    # Another exhibition from that source in the same days stays apart.
    other = ev("Pokaz filatelistyczny pt. Bohaterom Ziemi Gorlickiej", d(24), src="halo", all_day=True)
    other.end = d(30)
    for e, day in zip(issues, (23, 24, 25)):
        e.start = d(day)
    out = deduplicate([*issues, other], {})
    barut = [e for e in out if "Barut" in e.title]
    assert len(barut) == 1 and barut[0].day.day == 23 and barut[0].end.day == 30
    assert len(out) == 2


def test_same_venue_same_time_merges_differently_worded_titles():
    t = T.replace(month=11, day=27)
    arena = dict(lat=50.00907, lon=20.92941)
    a = ev("ANDRZEJKI W RYTMIE HITÓW", t, src="biletyna", **arena)
    b = ev("Wielkie Andrzejki w Tarnowie", t, src="tarnowskatv", **arena)
    # Same place and time, nothing in common: two events.
    c = ev("Wernisaż wystawy „Trigger”", t, src="muzeum", **arena)
    # Only the town centre is known: the venue is not proven.
    x = ev("Andrzejki w klubie", t, src="x", lat=50.0121, lon=20.9858)
    y = ev("Andrzejkowa potańcówka", t, src="y", lat=50.0121, lon=20.9858)
    # Cinema screenings at the same time are separate shows.
    k1 = ev("Zwierzogród 2 (dubbing)", t, src="kino1", **arena); k1.in_main = False
    k2 = ev("Zwierzogród 2 (napisy)", t, src="kino2", **arena); k2.in_main = False
    out = deduplicate([a, b, c, x, y, k1, k2], {})
    assert len(out) == 6
    andrz = [e for e in out if {r.source_id for r in e.all_sources()} == {"biletyna", "tarnowskatv"}]
    assert len(andrz) == 1


def test_same_slot_by_written_address_when_geocoding_failed():
    # Both pinned to the town centre (Nominatim found neither), but the address is the same.
    t = datetime(2026, 12, 1, 9, 0, tzinfo=TZ)
    centre = dict(lat=50.0121, lon=20.9858)
    a = ev("Kiermasz prac uczennic i uczniów Państwowego Liceum Sztuk Plastycznych im. Artura Grottgera w Tarnowie.",
           t, src="it-tarnow", **centre)
    a.address, a.location_name = "ul. Dabrowskiego 7", "Piwnica pod Gwiazdami"
    b = ev("Kiermasz „Plastyka” w Piwnicy Pod Gwiazdami", t, src="ikc-tarnow", **centre)
    b.address, b.location_name = "ul. Dąbrowskiego 7", "Piwnica Pod Gwiazdami"
    # Same time, a shared word, but a different written venue: stays apart.
    c = ev("Kiermasz świąteczny", t, src="tck", **centre)
    c.address, c.location_name = "ul. Wałowa 26", "Tarnów"
    out = deduplicate([a, b, c], {})
    assert len(out) == 2
    assert any({r.source_id for r in e.all_sources()} == {"it-tarnow", "ikc-tarnow"} for e in out)


def test_same_venue_within_the_hour_with_two_shared_words():
    """Biletomat says the concert starts at 19:00, it.tarnow gives the bands' start at 19:30; the two sources
    word the bill differently and geocode "Krakowska 2" 300 m apart. The written venue is the same."""
    t = datetime(2026, 12, 4, 19, 0, tzinfo=TZ)
    a = ev("AFTER GLAM TOUR 2026: SICK SAINTS + HYPNOSAUR I TARNÓW", t, src="biletomat", lat=50.0114876, lon=20.9845916)
    a.location_name, a.address = 'Piwnica "Przepraszam"', "Krakowska 2"
    b = ev("SICK SAINTS Hypnosaur TENETband.official", t + timedelta(minutes=30), src="it-tarnow", lat=50.012155, lon=20.9887799)
    b.location_name, b.address = "Piwnica „Przepraszam”", "Krakowska 2"
    # Same venue within the hour but only one distinctive word in common: two events.
    c = ev("Saints & Sinners – stand-up", t - timedelta(minutes=40), src="x", lat=50.012155, lon=20.9887799)
    c.location_name, c.address = "Piwnica „Przepraszam”", "Krakowska 2"
    # Two shared words within the hour, but another written venue (a club across the street): two events.
    d = ev("Hypnosaur i Saints: warsztaty gitarowe dla młodzieży", t + timedelta(minutes=50), src="y", lat=50.0140372, lon=20.9889057)
    d.location_name, d.address = "Maranto Vibe", "ul. Wałowa 26"
    out = deduplicate([a, b, c, d], {})
    assert len(out) == 3
    assert any({r.source_id for r in x.all_sources()} == {"biletomat", "it-tarnow"} for x in out)


def test_same_venue_same_time_merges_on_a_short_shared_word():
    """Biblioteka, kultura.tarnow and tarnowska.tv all list the exhibition at Traugutta 1 at 17:00; tarnowska's
    title shares only "jazz" with kultura's, four letters, which distinctive stems (five letters and up) skip."""
    t = datetime(2026, 12, 9, 17, 0, tzinfo=TZ)
    filia = dict(lat=50.00941, lon=20.92585)
    a = ev("Piotr Góryjowski", t, src="biblioteka-tarnow", **filia)
    b = ev("Piotr Góryjowski „All that jazz”", t, src="kultura-tarnow", **filia)
    c = ev("„All that jazz” – niezwykłe oblicze jazzu na wystawie fotografii w Tarnowie", t, src="tarnowska-tv", **filia)
    # Same minute, but the only shared short word is filler: two events.
    d = ev("This is not that – stand-up", t, src="csm", **filia)
    # "jazz" again, but half an hour later: one short word is not enough past the same minute.
    e = ev("Jazz Jam Session", t + timedelta(minutes=30), src="csm-klub", **filia)
    out = deduplicate([a, b, c, d, e], {})
    assert len(out) == 3
    assert any({r.source_id for r in x.all_sources()} == {"biblioteka-tarnow", "kultura-tarnow", "tarnowska-tv"}
               for x in out)


def test_same_venue_same_time_merges_an_inflected_word():
    """twoje-miasto's "Koncert kolęd Świerczkowiaków" and it.tarnow's "Kolędowanie na Starówce", both at the
    katedra at 19:00: "kolęd" begins "kolędowanie", though the six-letter stems differ."""
    t = datetime(2026, 12, 28, 19, 0, tzinfo=TZ)
    katedra = dict(lat=50.01306, lon=20.98714)
    a = ev("Koncert kolęd Świerczkowiaków", t, src="twoje-miasto-tarnow", **katedra)
    b = ev("Kolędowanie na Starówce", t, src="it-tarnow", **katedra)
    c = ev("Kolędowanie na Starówce w Katedrze", t, src="kultura-tarnow", **katedra)
    for e in (a, b, c):
        e.venue = "katedra"
    # Half an hour later the inflection alone is not enough.
    d = ev("Kolędy i pastorałki", t + timedelta(minutes=30), src="x", **katedra)
    d.venue = "katedra"
    out = deduplicate([a, b, c, d], {})
    assert len(out) == 2
    assert any({r.source_id for r in x.all_sources()} == {"twoje-miasto-tarnow", "it-tarnow", "kultura-tarnow"}
               for x in out)


def test_one_sources_two_entries_merge_only_as_copies():
    """biblioteka.tarnow lists two clubs and two trainings with near titles, 0.3 km and 1 km apart; mok-brzesko
    lists one event on its event page and in a news post."""
    t = datetime(2026, 12, 10, 15, 0, tzinfo=TZ)
    a = ev("Spotkanie Klubu", t, src="biblioteka-tarnow", url="https://b.pl/spotkanie-klubu-52", lat=50.02485, lon=21.01132)
    b = ev("Spotkanie Klubu „13”", t + timedelta(hours=1), src="biblioteka-tarnow", url="https://b.pl/spotkanie-klubu-13",
           lat=50.0272808, lon=21.008609)
    t2 = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)
    c = ev("Szkolenie RODO dla bibliotekarzy", t2, src="biblioteka-tarnow", url="https://b.pl/rodo", lat=50.0171243, lon=21.0036173)
    d = ev("Szkolenie dla bibliotek powiatu", t2, src="biblioteka-tarnow", url="https://b.pl/powiat", lat=50.0121, lon=20.9858)
    t3 = datetime(2026, 12, 11, 17, 0, tzinfo=TZ)
    brzesko = dict(town="Brzesko", lat=49.9692, lon=20.6083)
    e = ev("Premiera książki „Z dziejów Ziemi Brzeskiej”", t3, src="mok-brzesko", url="https://mok.pl/event/premiera", **brzesko)
    f = ev("Premiera książki „Z dziejów Ziemi Brzeskiej”", t3, src="mok-brzesko", url="https://mok.pl/2026/11/23/premiera", **brzesko)
    # Two sources, an inflected title and an hour apart: still the same event.
    t4 = datetime(2026, 12, 12, 18, 0, tzinfo=TZ)
    g = ev("Spotkanie Dyskusyjnego Klubu Sportowego", t4, src="it-tarnow", lat=50.0171243, lon=21.0036173)
    h = ev("Dyskusyjny Klub Sportowy", t4 + timedelta(hours=1), src="kultura-tarnow", lat=50.0171243, lon=21.0036173)
    out = deduplicate([a, b, c, d, e, f, g, h], {})
    assert len(out) == 6
    assert any(len(x.all_sources()) == 2 and x.source.source_id == "mok-brzesko" for x in out)
    assert any({r.source_id for r in x.all_sources()} == {"it-tarnow", "kultura-tarnow"} for x in out)


def test_entry_without_time_does_not_join_two_showings():
    """kupbilecik sells the play at 15:30 and 18:30; biletyna has 15:30; an aggregator, when its page is not read,
    only the date. The date-only entry matches both shows, but the two showings stay two events."""
    t = datetime(2027, 1, 23, 15, 30, tzinfo=TZ)
    hall = dict(lat=50.0087636, lon=21.000495)

    def entries():
        return [
            ev("Kłam, kręć i klękaj", t, src="kupbilecik", url="https://kb.pl/218350", **hall),
            ev("Kłam, kręć i klękaj", t + timedelta(hours=3), src="kupbilecik", url="https://kb.pl/218430", **hall),
            ev("Kłam, kręć i klękaj", t, src="biletyna", url="https://bt.pl/klam", **hall),
            ev("Tarnów: Kłam, kręć i klękaj", t.replace(hour=0, minute=0), src="allevents", all_day=True),
        ]

    for order in (entries(), entries()[::-1]):
        out = deduplicate(order, {})
        assert sorted(x.start.strftime("%H:%M") for x in out) == ["15:30", "18:30"]
        early = next(x for x in out if x.start.hour == 15)
        assert {r.url for r in early.all_sources()} >= {"https://kb.pl/218350", "https://bt.pl/klam"}


def test_multi_day_events_sharing_only_the_town_stay_apart():
    """maratonypolskie's New Year's Eve run lies inside halogorlice's year-long multi-sport contest; "Gorlicki" is
    the only word they share."""
    gorlice = dict(town="Gorlice", lat=49.655, lon=21.16)
    run = ev("XXXV Gorlicki Bieg Sylwestrowy", datetime(2026, 12, 31, tzinfo=TZ), src="maratonypolskie", all_day=True, **gorlice)
    contest = ev("XV GORLICKI WIELOBÓJ SPORTOWY", datetime(2026, 2, 3, 9, 53, tzinfo=TZ), src="halogorlice-wydarzenia", **gorlice)
    contest.end = datetime(2026, 12, 31, 9, 55, tzinfo=TZ)
    # Titles that are only the town's days do merge.
    d = lambda day: datetime(2026, 6, day, tzinfo=TZ)
    x = ev("Dni Gorlic", d(12), src="gck", all_day=True, **gorlice); x.end = d(14)
    y = ev("Dni Miasta Gorlice 2026", d(13), src="halo", all_day=True, **gorlice); y.end = d(14)
    out = deduplicate([run, contest, x, y], {})
    assert len(out) == 3
    assert any(e.title.startswith("XXXV") and e.day.day == 31 and len(e.all_sources()) == 1 for e in out)


def test_clean_address_for_nominatim():
    from tarnow_events.geo import clean_address
    assert clean_address("ul. Krakowska 4 (parter), Tarnów") == "Krakowska 4, Tarnów"
    assert clean_address("ul.Wałowa 26, Tarnów") == "Wałowa 26, Tarnów"
    assert clean_address("Ulica Mickiewicza 8, Tarnów") == "Mickiewicza 8, Tarnów"
    assert clean_address("pl. Kazimierza Wielkiego 1, Tarnów") == "pl. Kazimierza Wielkiego 1, Tarnów"
    assert clean_address("os. Legionów 7, Tarnów") == "os. Legionów 7, Tarnów"


def test_kino_marzenie_one_event_per_screening_with_ticket_link():
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
    from tarnow_events.config import SourceConfig, Settings
    from tarnow_events.sources.cinemas import KinoMarzenieSource
    # The ticket shop's day page (marzenieonline.tck.pl): each screening twice, desktop and mobile layout.
    shows = """<ul class="js-event-hours"><li><a href="/MSI/Default.aspx?event_id=37279&amp;typetran=0" class="js-link-popup"
        data-event="37279">14:00    </a></li><li><a href="/MSI/Default.aspx?event_id=37280" class="js-link-popup"
        data-event="37280">16:00</a></li></ul>"""
    html = f"""
    <div class="js-event-details-filter row movies-movie__single js-event">
      <div class="movies-movie__single__poster"><button><img src="/MSI/ImageData.ashx?id=1059&mode=thumb" alt=""></button></div>
      <h3 class="movies-movie__single__title">HOKUS: KR&#211;LESTWO MAGII</h3>
      <ul class="movies-movie__single__moreinfo"><li>czas: 109 min.</li></ul>
      <div class="d-none d-md-block">{shows}</div><div class="d-md-none">{shows}</div>
    </div>
    <div class="js-event-details-filter row movies-movie__single js-event">
      <h3 class="movies-movie__single__title">LALKA</h3>
    </div>"""
    cfg = SourceConfig(id="kino-marzenie", name="Kino Marzenie", type="kinomarzenie", url="https://www.kinomarzenie.pl/repertuar",
                       town="Tarnów", options={"main_feed": False})
    out = list(KinoMarzenieSource(cfg, Settings.from_env()).parse_day(HTMLParser(html), "2026-12-07"))
    assert [(e.start.hour, e.start.minute) for e in out] == [(14, 0), (16, 0)]  # a film without screenings is skipped
    assert out[0].tickets.startswith("https://marzenieonline.tck.pl/MSI/Default.aspx?event_id=37279&")
    assert out[0].title == "HOKUS: KRÓLESTWO MAGII (Kino Marzenie)" and out[0].description == "Seans\nczas: 109 min."
    assert out[0].image == "https://marzenieonline.tck.pl/MSI/ImageData.ashx?id=1059&mode=thumb"
    assert out[0].source.url == "https://www.kinomarzenie.pl/repertuar?start_date=2026-12-07&end_date=2026-12-07"
    assert not out[0].in_main


def test_bilety24_films_get_their_cinema_from_the_organiser_id(monkeypatch):
    from types import SimpleNamespace

    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.sources import bilety24

    def card(href, title):
        return f'''<div class="k_polecane"><a href="{href}" class="full-info" title="{title}">
          <span class="kategoria kategoria-film">FILM</span></a><span class="cenainfo">od 18,00 pln</span></div>'''
    page = (card("/kino/1225-jestem-rocky-168244?id=1", "Film: JESTEM ROCKY - 2026-11-29 17:55 - Nowy Sącz")
            + card("/kino/9999-lalka-1?id=2", "Film: LALKA - 2026-11-29 18:00 - Limanowa")
            + card("/kino/9999-lalka-1?id=3", "Film: LALKA - 2026-11-30 18:00 - Limanowa"))
    film_page = '''<script type="application/ld+json">{"@type": "Event", "location": {"@type": "Place",
      "name": "Limanowski  Dom Kultury", "address": {"streetAddress": "Bronisława Czecha 4"}}}</script>'''
    calls = []

    def fake_get(url, params=None, **kw):
        calls.append(url)
        if url == bilety24.FRAGMENT:
            return SimpleNamespace(text=page if params["page"] == 1 else "")
        return SimpleNamespace(text=film_page)
    monkeypatch.setattr(bilety24.http, "get", fake_get)
    cfg = SourceConfig(id="bilety24", name="Bilety24", type="bilety24", url="https://www.bilety24.pl/",
                       options={"venues": {1225: {"name": "Kino Sokół Nowy Sącz", "address": "ul. Długosza 3"}}})
    out = list(bilety24.Bilety24Source(cfg, Settings.from_env()).fetch())
    assert [(e.location_name, e.address) for e in out] == [
        ("Kino Sokół Nowy Sącz", "ul. Długosza 3"),
        ("Limanowski Dom Kultury", "Bronisława Czecha 4"), ("Limanowski Dom Kultury", "Bronisława Czecha 4")]
    assert sum("/kino/9999" in u for u in calls) == 1  # an unknown organiser is looked up once
    assert not any(e.in_main for e in out)


def test_kino_millenium_screenings_from_kino_tarnow_pl():
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
    from tarnow_events.config import SourceConfig, Settings
    from tarnow_events.sources.cinemas import KinoTarnowSource
    html = """
    <div class="row gx-2 gx-md-3 item-box-1"><img class="media" src="https://kino.tarnow.pl/h.jpg" alt="Hokus">
      <ul class="meta-tags"><li class="item"><span class="visually-hidden">Gatunek:</span><span>animacja</span></li></ul>
      <h3 class="display-3">Hokus: Królestwo magii</h3>
      <a class="btn btn-ticket" href="https://bilety.csm.tarnow.pl/Kino/default.aspx?event_id=7&amp;typetran=0&amp;returnlink=http://localhost/">
        <span><span class="display-4 fw-semibold"><span class="visually-hidden">2026.11.25, godzina:</span> 14:00</span>
        <span class="display-6 text-white text-uppercase ms-1">sala duża</span></span>
        <span class="display-6 text-secondary-300">2D • DUBBING</span></a>
      <a class="btn btn-ticket" href="https://bilety.csm.tarnow.pl/Kino/default.aspx?event_id=8&amp;typetran=0">
        <span><span class="display-4 fw-semibold"><span class="visually-hidden">2026.11.25, godzina:</span> 16:00</span></span></a>
    </div>"""
    cfg = SourceConfig(id="kino-millenium", name="Kino Millenium (CSM)", type="kinotarnow", url="https://kino.tarnow.pl/wydarzenia/repertuar",
                       town="Tarnów", options={"main_feed": False})
    out = list(KinoTarnowSource(cfg, Settings.from_env()).parse_day(HTMLParser(html), "2026-11-25"))
    assert [f"{e.start:%H:%M}" for e in out] == ["14:00", "16:00"]
    assert out[0].title == "Hokus: Królestwo magii (Kino Millenium (CSM))"
    assert "event_id=7" in out[0].tickets and "localhost" not in out[0].tickets
    assert out[0].description.startswith("Seans: 2D • DUBBING / sala duża")
    assert out[0].source.url == "https://kino.tarnow.pl/wydarzenia/repertuar?startDate=2026-11-25&endDate=2026-11-25"


def test_screenings_stay_separate_but_merge_across_sources():
    t = T.replace(hour=10)
    def show(src, start):
        e = ev("Lalka (Kino Sokół)", start, src=src, url=f"https://{src}.pl/lalka"); e.in_main = False
        return e
    out = deduplicate([show("filmweb", t), show("filmweb", t + timedelta(minutes=45)), show("bilety24", t)], {})
    assert len(out) == 2
    assert {r.source_id for r in out[0].all_sources()} == {"filmweb", "bilety24"}
    assert len({e.uid for e in out}) == 2


def test_theatre_links_play_page_and_falls_back_to_box_office():
    from tarnow_events.config import SourceConfig
    from tarnow_events.pipeline import apply_tickets_fallback
    from tarnow_events.sources.embedded_json import _dig
    obj = {"permalink": "https://teatr.tarnow.pl/class/x/?wcs_timestamp=1",
           "buttons": {"related_post": {"href": "https://teatr.tarnow.pl/spektakle/x/"}, "main": None}}
    assert _dig(obj, "buttons.related_post.href") == "https://teatr.tarnow.pl/spektakle/x/"
    assert _dig(obj, "buttons.main.href") is None
    box = "https://www.bilety24.pl/organizator/teatr-1151.html"
    cfgs = [SourceConfig(id="teatr", name="T", type="embedded_json", url="https://t.pl", options={"tickets_fallback": box})]
    a, b, c = ev("Dziady", T, src="teatr"), ev("Dziady", T, src="teatr"), ev("Koncert", T, src="inne")
    b.tickets = "https://www.bilety24.pl/kup-bilet-na-1151-dziady-1"
    apply_tickets_fallback([a, b, c], cfgs)
    assert a.tickets == box and b.tickets.endswith("dziady-1") and c.tickets is None


def test_filmweb_poster_is_requested_large():
    from tarnow_events.sources.cinemas import big_poster
    assert big_poster("https://fwcdn.pl/fpo/32/13/10103213/8275725.7.webp") == "https://fwcdn.pl/fpo/32/13/10103213/8275725.8.webp"
    assert big_poster("https://fwcdn.pl/fpo/32/13/10103213/8275725.2.jpg") == "https://fwcdn.pl/fpo/32/13/10103213/8275725.3.jpg"
    assert big_poster("https://example.com/a.7.webp") == "https://example.com/a.7.webp"
    assert big_poster(None) is None


def test_tribe_event_website_becomes_second_link():
    from tarnow_events.config import SourceConfig, Settings
    from tarnow_events.sources.tribe import TribeSource
    src = TribeSource(SourceConfig(id="it-tarnow", name="IT", type="tribe", url="https://www.it.tarnow.pl"), Settings.from_env())
    e = ev("Ciężarówka", T, src="it-tarnow", url="https://www.it.tarnow.pl/wydarzenie/ciezarowka/")
    src.add_website(e, "https://www.tarnow.pl/Dla-mieszkancow/Aktualnosci/Miasto/Ciezarowka")
    assert [r.url for r in e.all_sources()] == ["https://www.it.tarnow.pl/wydarzenie/ciezarowka/",
                                                "https://www.tarnow.pl/Dla-mieszkancow/Aktualnosci/Miasto/Ciezarowka"]
    assert e.all_sources()[1].source_name == "Strona wydarzenia (tarnow.pl)"
    same = ev("X", T, src="it-tarnow", url="https://www.it.tarnow.pl/wydarzenie/x/")
    src.add_website(same, "https://www.it.tarnow.pl/wydarzenie/x")
    src.add_website(same, "")
    assert len(same.all_sources()) == 1


def test_home_page_lists_coming_week_for_crawlers():
    from tarnow_events.seo import home_list
    now = T.replace(hour=12)
    soon, later, past = ev("Dziady", T, src="a"), ev("Wesele", T + timedelta(days=9), src="a"), ev("Rano", T.replace(hour=9), src="a")
    soon.uid, later.uid, past.uid = "s", "l", "p"
    html = home_list([soon, later, past], {"s": "wydarzenie/2026-12-05/dziady/", "l": "x/", "p": "y/"}, now)
    assert '<a href="wydarzenie/2026-12-05/dziady/">Dziady</a>' in html and "19:00" in html
    assert "Wesele" not in html and "Rano" not in html
    page = open("src/tarnow_events/web/kalendarz.html", encoding="utf-8").read()
    head = page.split("</head>")[0]
    assert ".js .static-list{display:none}" in head and 'classList.add("js")' in head and "<!--STATIC-LIST-->" in page


def test_every_page_has_a_preview_image():
    from tarnow_events.seo import _page
    base = "https://tarnow-wydarzenia.pl"
    plain = _page(base, "wydarzenie/x/", "Koncert", "Opis", "<p>x</p>")
    assert 'property="og:image" content="https://tarnow-wydarzenia.pl/og-image.png"' in plain
    assert 'name="twitter:card" content="summary_large_image"' in plain
    poster = _page(base, "wydarzenie/y/", "Spektakl", "Opis", "<p>y</p>", image="https://teatr.pl/plakat.jpg")
    assert 'property="og:image" content="https://teatr.pl/plakat.jpg"' in poster and "og-image.png" not in poster


def test_feeds_per_region_and_kind_for_the_subscribe_wizard(tmp_path):
    import json
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.pipeline import write_outputs
    settings = Settings(root=tmp_path, out_dir=tmp_path / "out", cache_dir=tmp_path / "cache", sources_file=tmp_path / "s.yaml",
                        gemini_api_key=None, gemini_models=[], ai_max_calls=0, ai_daily_limit=0, radius_km=50,
                        days_back=1, days_ahead=60, public_base_url="https://x.pl")
    city = ev("Koncert w mieście", T, src="a", url="https://a.pl/1", lat=50.0125, lon=20.9886)
    city.categories, city.uid = ["koncerty"], "u1"
    village = ev("Koncert na wsi", T, src="b", url="https://b.pl/1", town="Dębica", lat=50.05, lon=21.41)
    village.categories, village.uid = ["koncerty"], "u2"
    configs = [SourceConfig(id="a", name="Źródło A", type="ics", url="https://a.pl/", group="kultura"),
               SourceConfig(id="b", name="Źródło B", type="ics", url="https://b.pl/", group="region"),
               SourceConfig(id="c", name="Puste", type="ics", url="https://c.pl/", group="media")]
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "sources-catalogue.json").write_text(json.dumps([
        {"n": "Klub X", "g": "lokale", "t": "Tarnów", "u": "https://x.pl", "s": "tylko FB/IG", "o": "English note"},
        {"n": "Portal Y", "g": "media", "u": "https://y.pl", "s": "odrzucone", "o": "Site down.", "r": "Strona nie działa."},
        {"n": "Gmina Z", "g": "region", "s": "planowane", "r": "Do zrobienia."},
        {"n": "Aktywne W", "g": "kultura", "s": "aktywne"}]))
    write_outputs(settings, [city, village], configs, {"a": {"ok": True}, "b": {"ok": False, "error": "x"}})
    out = settings.out_dir
    assert b"Koncert w mie" in (out / "region/tarnow/koncerty.ics").read_bytes()
    assert b"Koncert na wsi" not in (out / "region/tarnow/koncerty.ics").read_bytes()
    assert b"Koncert na wsi" in (out / "region/okolice/koncerty.ics").read_bytes()
    cal = json.loads((out / "calendar.json").read_text())
    by_path = {f["path"]: f for f in cal["feeds"]}
    assert by_path["region/okolice/koncerty.ics"] | {} == {"path": "region/okolice/koncerty.ics", "count": 1, "group": "region",
                                                            "region": "okolice", "cat": "koncerty",
                                                            "name": by_path["region/okolice/koncerty.ics"]["name"]}
    assert by_path["tarnow.ics"]["region"] == "tarnow" and by_path["kategoria/koncerty.ics"]["region"] == "all"
    assert by_path["zrodlo/a.ics"]["label"] == "Źródło A" and by_path["zrodlo/a.ics"]["sgroup"] == "kultura"
    assert "zrodlo/c.ics" not in by_path  # nothing upcoming: not offered
    assert "Google Calendar" in cal["howto"]
    page = (out / "zrodla.html").read_text()
    assert "Gminy i miasta w okolicy" in page and "favHTML" in page and "z błędem" in page and ".ics" not in page
    # The counter opens the source's own events, each with its page on our site.
    assert 'href="https://x.pl/zrodlo/a/"' in page and "zrodlo/c/" not in page and not (out / "zrodlo/c").exists()
    of_a = (out / "zrodlo/a/index.html").read_text()
    assert "Koncert na wsi" not in of_a and 'content="noindex"' in of_a and "<b>Koncert w mieście</b>" in of_a
    assert "Strona nie działa." in page and "Site down." not in page and "Tylko Facebook lub Instagram" in page
    assert "English note" not in page and "Gmina Z" in page and "Aktywne W" not in page
    assert [a["name"] for a in cal["apps"]][:2] == ["Google Calendar", "Apple Calendar"]


def test_archive_tells_dropped_for_its_place_from_vanished(tmp_path):
    # 23.12.2026: Stary Sącz's festival, dropped as too far, was "maybe cancelled" on its page.
    import re

    from tarnow_events import archive
    from tarnow_events.seo import write_seo

    fest = ev("Festiwal", T + timedelta(days=30), src="a")
    fest.uid, fest.categories, fest.location_name = "fest@x", ["koncerty"], "Rynek"
    arch: dict = {}
    first = write_seo(tmp_path, "https://example.pl", [fest], T, arch)
    url = fest.source.url
    write_seo(tmp_path, "https://example.pl", [], T + timedelta(days=1), arch, fetched=set(), far={url})
    page = (tmp_path / first["fest@x"] / "index.html").read_text()
    note = re.search(r'<p class="note">.*?</p>', page)[0]
    assert "location_off" in note and "odbywa się poza okolicą Tarnowa. Aktualne" in note and "odwołane" not in note
    assert 'content="noindex"' in page
    # Later the listing no longer shows it at all: what we learnt stays.
    write_seo(tmp_path, "https://example.pl", [], T + timedelta(days=2), arch, fetched={"a"})
    assert "poza okolicą" in (tmp_path / first["fest@x"] / "index.html").read_text()
    # Back in the calendar (a closer place found): a live page again, the reason forgotten.
    write_seo(tmp_path, "https://example.pl", [fest], T + timedelta(days=3), arch)
    assert "why" not in arch["fest@x"]
    assert "poza okolicą" not in (tmp_path / first["fest@x"] / "index.html").read_text()


def test_archive_lets_a_page_no_longer_tracked_go_after_a_week(tmp_path):
    # 28.12.2026: a rink's timetable, left out as no event, was still opened from Google a week later.
    from tarnow_events.seo import write_seo

    def mk(title, start, uid):
        e = ev(title, start, src="a")
        e.uid, e.categories, e.location_name = uid, ["sport"], "Hala"
        return e

    def build(events, day, fetched=frozenset({"a"})):
        write_seo(tmp_path, "https://example.pl", events, T + timedelta(days=day), arch, fetched=set(fetched))
        return {uid for uid, path in first.items() if (tmp_path / path / "index.html").exists()}

    gone, back, held, shop = (mk("Lodowisko", T + timedelta(days=30), "gone@x"), mk("Mecz", T + timedelta(days=30), "back@x"),
                              mk("Koncert", T, "held@x"), mk("Kabaret", T, "shop@x"))
    arch: dict = {}
    first = write_seo(tmp_path, "https://example.pl", [gone, back, held, shop], T - timedelta(hours=5), arch)
    # The shop closes the cabaret's sale an hour before it begins.
    write_seo(tmp_path, "https://example.pl", [gone, back, held], T - timedelta(hours=1), arch, fetched={"a"})
    assert arch["shop@x"]["gone"]
    assert build([], 9, fetched=set()) == set(first)  # the source is down for days: nothing is known, all stay
    assert build([], 10) == set(first)  # gone from today, not from the day last seen
    assert build([back], 12) == set(first) and "gone_at" not in arch["back@x"]
    assert build([back], 16) == set(first)
    assert build([back], 17) == {"back@x", "held@x", "shop@x"} and "gone@x" not in arch  # both evenings took place
    assert build([], 18) == {"back@x", "held@x", "shop@x"}  # its week starts anew


def test_far_drops_reads_the_builds_place_drops(tmp_path):
    import json

    from tarnow_events import quality

    f = tmp_path / quality.DROPPED_FILE
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"items": [{"url": "u1", "reason": "too_far", "distance_km": 55.8},
                                       {"url": "u2", "reason": "elsewhere"}, {"url": "u3", "reason": "junk"}]}))
    assert quality.far_drops(tmp_path) == {"u1", "u2"}
    assert quality.far_drops(tmp_path / "none") == set()


def test_archive_keeps_past_pages_and_tells_removed_from_source_down(tmp_path):
    import re

    from tarnow_events import archive
    from tarnow_events.seo import write_seo

    def mk(title, start, src, uid):
        e = ev(title, start, src=src)
        e.uid, e.categories, e.location_name = uid, ["koncerty"], "Hala"
        return e

    held = mk("Koncert Kult", T, "a", "held@x")
    held.tickets = "https://bilety.pl/kult"
    dropped = mk("Spektakl", T + timedelta(days=5), "b", "dropped@x")
    unread = mk("Wystawa", T + timedelta(days=5), "c", "unread@x")
    moved = mk("Jarmark", T + timedelta(days=3), "a", "moved@x")
    later = mk("Koncert Dżem", T + timedelta(days=9), "a", "later@x")
    arch: dict = {}
    first = write_seo(tmp_path, "https://example.pl", [held, dropped, unread, moved, later], T - timedelta(days=1), arch)

    # Next run, after the concert: the play is no longer listed by its (working) source, the exhibition's
    # source is down, the fair moved by a day.
    moved.start += timedelta(days=1)
    now = T + timedelta(days=1)
    archive.save(arch, tmp_path / "a" / archive.FILE)
    (tmp_path / "broken.gz").write_text("<html>404</html>")  # a failed download: the other copy is used
    arch = archive.load(tmp_path / "missing.gz", tmp_path / "broken.gz", tmp_path / "a" / archive.FILE)
    pages = write_seo(tmp_path, "https://example.pl", [moved, later], now, arch, fetched={"a", "b"})

    past = (tmp_path / first["held@x"] / "index.html").read_text()
    assert "już się odbyło" in past and 'content="noindex"' not in past and "Kup bilet" not in past
    assert '"@type":"Event"' in past and "offers" not in past
    assert f'href="/{pages["later@x"]}"' in past and "Nadchodzące wydarzenia" in past  # somewhere to go instead
    gone = (tmp_path / first["dropped@x"] / "index.html").read_text()
    assert "nie ma już w źródłach" in gone and 'content="noindex"' in gone and '"@type":"Event"' not in gone
    assert "poza okolicą" not in gone
    kept = (tmp_path / first["unread@x"] / "index.html").read_text()
    assert "nie ma już" not in kept and "już się odbyło" not in kept and 'content="noindex"' not in kept
    assert pages["moved@x"] != first["moved@x"]
    old = (tmp_path / first["moved@x"] / "index.html").read_text()
    assert re.search(rf'http-equiv="refresh" content="0; url=/{re.escape(pages["moved@x"])}"', old)
    sitemap = (tmp_path / "sitemap.xml").read_text()
    assert pages["later@x"] in sitemap and first["held@x"] not in sitemap and first["dropped@x"] not in sitemap

    # A title fixed by the source keeps the address; a year on, the archive lets the concert go.
    later.title = "Koncert zespołu Dżem"
    assert write_seo(tmp_path, "https://example.pl", [later], now, arch)["later@x"] == pages["later@x"]
    write_seo(tmp_path, "https://example.pl", [later], T + timedelta(days=367), arch)
    assert "held@x" not in arch and not (tmp_path / first["held@x"]).exists()


def test_merge_keeps_every_sources_text():
    a = ev("Kult – koncert", T, src="ebilet", prio=40)
    b = ev("KULT", T, src="venue", prio=70)
    a.description, b.description = "Koncert zespołu Kult. Bilety w sprzedaży.", "Kult zagra największe przeboje."
    merged = deduplicate([a, b], {})
    assert len(merged) == 1
    assert merged[0].source_texts == [("venue", "VENUE", "Kult zagra największe przeboje."),
                                      ("ebilet", "EBILET", "Koncert zespołu Kult. Bilety w sprzedaży.")]
    assert merged[0].description == "Kult zagra największe przeboje."  # the main source's, until AI rewrites it


def test_description_texts_and_cleanup():
    from tarnow_events.describe import clean, distinct_texts

    e = ev("Mamoteka", T)
    e.source_texts = [("p", "Portal", "Dziś spotkanie Mamoteki…"),
                      ("b", "Biblioteka", "Dziś spotkanie Mamoteki w bibliotece. Zabawy dla dzieci do 3 lat."),
                      ("m", "Miasto", "Zapisy pod numerem telefonu biblioteki.")]
    assert [n for n, _ in distinct_texts(e)] == ["Biblioteka", "Miasto"]  # the lead repeats the article
    out = clean("🎉 **Koncert** zespołu — wielkie przeboje – i nowe utwory 🎸. Więcej: https://x.pl/a\n\nGodziny 18:00–20:00.")
    assert out == "**Koncert** zespołu, wielkie przeboje, i nowe utwory. Więcej:\n\nGodziny 18:00–20:00."
    assert clean("🎉🎉 —") is None
    # Markdown: the one heading level, "- " items each on its line, the line before a list keeps its colon
    md = clean("Zawody kartingowe dla dzieci i młodzieży.\n\n## Kategorie\n* mini  dla roczników\n2015 i młodszych\n• junior\n\n"
               "Zgłoszenia przez stronę __organizatora__, żeby:\n- wybrać kategorię")
    assert md == ("Zawody kartingowe dla dzieci i młodzieży.\n\n### Kategorie\n- mini dla roczników 2015 i młodszych\n- junior\n\n"
                  "Zgłoszenia przez stronę organizatora, żeby:\n- wybrać kategorię")


def test_ai_description_from_an_earlier_prompt_stays_until_redone(tmp_path):
    import json
    from tarnow_events import describe

    e = ev("Kult", T)
    e.description = "Koncert zespołu Kult."
    e.source_texts = [("a", "A", "Koncert zespołu Kult."), ("b", "B", "Kult zagra w Tarnowie przeboje z płyty Ostateczny krach.")]
    texts = describe.distinct_texts(e)
    old = describe._key(e, texts, describe.DESC_VERSIONS_BEFORE[0])
    (tmp_path / "descriptions.json").write_text(json.dumps({old: {"d": "Stary opis bez Markdown.", "t": 0}}))

    class Blocked:
        enabled, cache_dir = True, tmp_path

        def describe(self, items, short=False):
            return None

    stats = describe.improve_descriptions([e], Blocked(), T - timedelta(days=1))
    assert e.description == "Stary opis bez Markdown." and stats["descriptions_earlier"] == 1

    class Answers(Blocked):
        def describe(self, items, short=False):
            return {it["id"]: "Zespół **Kult** zagra w Tarnowie przeboje z płyty *Ostateczny krach*." for it in items}

    stats = describe.improve_descriptions([e], Answers(), T - timedelta(days=1))
    assert e.description.startswith("Zespół **Kult**") and stats["descriptions_earlier"] == 0


def test_ai_descriptions_cached_and_fallback(tmp_path):
    from tarnow_events.describe import improve_descriptions

    class FakeAI:
        enabled, cache_dir = True, tmp_path

        def __init__(self, answer):
            self.answer, self.calls = answer, []

        def describe(self, items, short=False):
            self.calls.append(items)
            return None if self.answer is None else {it["id"]: self.answer for it in items}

    def event():
        e = ev("Kult", T)
        e.description = "Koncert zespołu Kult."
        e.source_texts = [("a", "A", "Koncert zespołu Kult."), ("b", "B", "Kult zagra w Tarnowie przeboje z płyty Ostateczny krach.")]
        return e

    now = T - timedelta(days=1)
    single = ev("Solo", T)
    one = "Tylko jedno źródło opisuje ten koncert pełnym zdaniem."  # prose: rewritten too (17.12.2026)
    single.description, single.source_texts = one, [("a", "A", one)]
    e = event()
    stats = improve_descriptions([e, single], FakeAI("Zespół Kult zagra w Tarnowie przeboje — także z płyty Ostateczny krach 🎸."), now)
    assert e.description == "Zespół Kult zagra w Tarnowie przeboje, także z płyty Ostateczny krach."
    assert single.description == e.description and stats["descriptions_new"] == 2
    # Blocked the next day: the cached answer still applies.
    again = event()
    blocked = FakeAI(None)
    improve_descriptions([again], blocked, now)
    assert again.description == e.description and not blocked.calls
    # A source changed its text and the AI is blocked: the main source's description stays.
    changed = event()
    changed.source_texts[1] = ("b", "B", "Nowy tekst o koncercie zespołu Kult w Tarnowie.")
    stats = improve_descriptions([changed], blocked, now)
    assert changed.description == "Koncert zespołu Kult." and stats["descriptions_waiting"] == 1


def test_desc_cut_by_us_or_by_source():
    from tarnow_events.pipeline import DESC_CHARS, desc_cut

    lead = "Po gorąco przyjętej trasie The Best Of zapraszamy na drugą odsłonę koncertów z utworami jego idoli - Ciechowskiego, Wodec..."
    assert desc_cut(lead) and desc_cut(lead[:-3] + "…") and desc_cut(lead[:-3] + " […]")
    assert desc_cut("Słowo " * (DESC_CHARS // 5))  # too long: we cut it
    assert not desc_cut("Zapraszamy...") and not desc_cut(lead[:-3] + ".") and not desc_cut(None)


def test_excerpt_sources_mark_their_cut():
    from tarnow_events.pipeline import desc_cut, mark_excerpt

    body = "Bas może być nie tylko fundamentem sekcji rytmicznej. " * 4
    cut = mark_excerpt(body + "Bas może być pełnoprawnym")  # stops mid-sentence
    assert cut.endswith("Bas może być…") and desc_cut(cut)
    assert mark_excerpt(body + "Szczególnie, jeśli jego partnerkami są stewardessy. P").endswith("są stewardessy…")
    assert mark_excerpt(body.rstrip()) == body.rstrip()  # ends a sentence: left as it is
    assert mark_excerpt("Wejście z biletem...") == "Wejście z biletem..." and mark_excerpt(None) is None


def test_long_text_shortened_by_ai_and_no_ai_sources(tmp_path):
    from tarnow_events.describe import improve_descriptions
    from tarnow_events.pipeline import DESC_CHARS, desc_cut, read_more

    class FakeAI:
        enabled, cache_dir = True, tmp_path

        def __init__(self):
            self.sent = []

        def describe(self, items, short=False):
            self.sent += items
            return {it["id"]: "Krótszy opis wydarzenia napisany z długiego tekstu organizatora." for it in items}

    long = "Długi opis wydarzenia z programem. " * (DESC_CHARS // 30)
    venue = ev("Spektakl", T, src="venue")
    venue.description, venue.source_texts = long, [("venue", "VENUE", long)]
    info = ev("Wystawa", T, src="kept-away")
    info.description, info.source_texts = long, [("kept-away", "KEPT", long)]
    both = ev("Koncert", T, src="org")  # the kept-away source is only a second source here
    chamber = "Koncert odbędzie się w sali kameralnej Pałacu Strzeleckiego."
    both.description = chamber
    both.source_texts = [("org", "ORG", chamber), ("kept-away", "KEPT", "Inny tekst drugiego źródła.")]
    for e in (venue, info, both):
        e.desc_more = desc_cut(e.description)  # as the pipeline does before the AI
    ai = FakeAI()
    stats = improve_descriptions([venue, info, both], ai, T - timedelta(days=1), no_ai={"kept-away"})
    assert venue.description.startswith("Krótszy opis") and read_more(venue)  # shortened, still links to the source
    assert info.description == long and read_more(info)  # never sent: cut on the page as before
    # one text left without the kept-away one: rewritten from it alone, the kept-away text never sent
    assert both.description.startswith("Krótszy opis") and "Inny tekst" not in str(ai.sent)
    assert sorted(it["title"] for it in ai.sent) == ["Koncert", "Spektakl"] and stats["descriptions_new"] == 2


def test_long_texts_shortened_published_before_or_not(tmp_path):
    from tarnow_events.describe import improve_descriptions
    from tarnow_events.pipeline import DESC_CHARS

    class FakeAI:
        enabled, cache_dir = True, tmp_path

        def __init__(self, ok=True):
            self.ok, self.sent = ok, []

        def describe(self, items, short=False):
            self.sent += [it["title"] for it in items]
            return {it["id"]: f"Skrócony opis wydarzenia {it['title']} z długiego tekstu." for it in items} if self.ok else None

    long = "Długi opis wydarzenia z programem. " * (DESC_CHARS // 30)

    def event(title, uid):
        e = ev(title, T, src=title.lower())
        e.uid, e.description, e.source_texts = uid, long, [(title.lower(), title, long)]
        return e

    now = T - timedelta(days=1)
    old, fresh = event("Stary", "old@x"), event("Nowy", "new@x")
    ai = FakeAI()
    stats = improve_descriptions([old, fresh], ai, now, new={"new@x"})
    # Since 17.12.2026 an event published before is rewritten too (it kept its source's long, unstyled text).
    assert ai.sent == ["Stary", "Nowy"] and old.description.startswith("Skrócony") and fresh.description.startswith("Skrócony")
    assert stats["descriptions_long_kept"] == 0
    # New, but the allowance is used up today: it waits, and is shortened in a later build (no longer "new").
    late = event("Późny", "late@x")
    improve_descriptions([late], FakeAI(ok=False), now, new={"late@x"})
    assert late.description == long
    later = event("Późny", "late@x")
    ai = FakeAI()
    improve_descriptions([later], ai, now, new=set())
    assert ai.sent == ["Późny"] and later.description.startswith("Skrócony")


def test_html_links_feed_takes_article_links():
    from tarnow_events.sources.rss import _html_links_feed

    page = """<a href="/Dla-mieszkancow/Aktualnosci/Sport">Sport</a>
      <a href="/Dla-mieszkancow/Aktualnosci/Sport/Trzy-mecze"><img src="x.jpg"></a>
      <a href="/Dla-mieszkancow/Aktualnosci/Sport/Trzy-mecze">Trzy mecze tarnowskich futsalistów</a>
      <a href="/Dla-mieszkancow/Aktualnosci/Kultura/Recital">Recital organowy</a>
      <a href="/Dla-mieszkancow/Aktualnosci?page=2">2</a>"""
    feed = _html_links_feed([("https://www.tarnow.pl/Dla-mieszkancow/Aktualnosci", page)],
                            r"tarnow\.pl/Dla-mieszkancow/Aktualnosci/[^/?#]+/[^/?#]+/?$")
    assert [(e["title"], e["link"]) for e in feed.entries] == [
        ("Trzy mecze tarnowskich futsalistów", "https://www.tarnow.pl/Dla-mieszkancow/Aktualnosci/Sport/Trzy-mecze"),
        ("Recital organowy", "https://www.tarnow.pl/Dla-mieszkancow/Aktualnosci/Kultura/Recital")]


def test_html_links_feed_leaves_the_menu_out():
    """2.1.2027: a municipality's menu and its news have addresses of one shape (/strona/…)."""
    from tarnow_events.sources.rss import _html_links_feed
    page = """<nav><a href="/strona/historia-gminy">Historia gminy</a></nav>
      <h2 class="card-title"><a href="/strona/koncert-noworoczny">Koncert noworoczny</a></h2>"""
    feed = _html_links_feed([("https://gmina.example/aktualnosci", page)], r"/strona/", "h2.card-title a[href]")
    assert [(e["title"], e["link"]) for e in feed.entries] == [
        ("Koncert noworoczny", "https://gmina.example/strona/koncert-noworoczny")]


def test_html_links_feed_keeps_the_cards_picture():
    """A list whose cards show the event's photo (lazy-loaded) while the event's own page answers 404: the card's
    picture is the item's, also when the picture is a link of its own before the headline's."""
    from tarnow_events.pictures import feed_picture
    from tarnow_events.sources.rss import _html_links_feed

    page = """<a href="https://k.diecezja.pl/kursy/katechizacja/107" class="single-event">
        <span><strong>29.12</strong><small>WTOREK 08:00</small></span>
        <h3>Katechizacja przedmałżeńska z dniem skupienia</h3>
        <span class="single-event__cover"><img data-lazy-src="/images/15332/25d69d11.webp" alt="x" /></span></a>
      <a href="https://k.diecezja.pl/kursy/kurs/108"><img src="/images/1/a.jpg"></a>
      <a href="https://k.diecezja.pl/kursy/kurs/108">Kurs przedmałżeński</a>
      <a href="https://k.diecezja.pl/kursy/bez/109">Bez zdjęcia</a>"""
    feed = _html_links_feed([("https://diecezja.pl/wydarzenia", page)], r"diecezja\.pl/kursy/[^/]+/\d+$")
    pics = [feed_picture(e, e["link"]) for e in feed.entries]
    # Relative to the list page, where the cards are: the pictures live on the main site.
    assert pics == ["https://diecezja.pl/images/15332/25d69d11.webp", "https://diecezja.pl/images/1/a.jpg", None]
    assert feed.entries[1]["title"] == "Kurs przedmałżeński"


def test_page_image_passes_over_logo_for_the_posts_picture():
    from tarnow_events.images import page_image

    base = "https://tarnow.geminipark.pl/aktualnosci/krawczyk/"
    logo = '<meta property="og:image" content="https://tarnow.geminipark.pl/wp-content/uploads/2022/06/Logo-GEMINI-PARK.svg">'
    ld = ('<script type="application/ld+json">{"@graph":[{"@type":"BlogPosting","image":{"@type":"ImageObject",'
          '"url":"https://tarnow.geminipark.pl/wp-content/uploads/2026/11/krawczyk.jpg"}}]}</script>')
    body = '<article><img src="/ikona.png" width="24"><img src="/wp-content/uploads/plakat.jpg"></article>'
    assert page_image(logo + ld + body, base).endswith("/2026/11/krawczyk.jpg")  # the post's picture, not the logo
    assert page_image(logo + body, base) == "https://tarnow.geminipark.pl/wp-content/uploads/plakat.jpg"  # first real <img>
    assert page_image(logo, base) is None
    photo = '<meta property="og:image" content="https://teatr.pl/plakat.jpg">'
    assert page_image(photo + ld, base) == "https://teatr.pl/plakat.jpg"  # a real og:image still comes first


def test_page_image_reads_a_theme_main_content_box():
    from tarnow_events.images import page_image

    # No og:image, no <article>/<main>: the theme's .main-content holds the page's photo, beside 64 px icons
    html = ('<header><img src="/logo.png" width="182" height="110"></header><div class="container main-content">'
            '<img src="/wp-content/uploads/2026/12/zdjecie.png" width="1672" height="941" alt="">'
            '<img src="/wp-content/uploads/ikona.png" width="64" height="64"></div>')
    assert page_image(html, "https://x.pl/kurs/") == "https://x.pl/wp-content/uploads/2026/12/zdjecie.png"


def test_page_image_skips_headshots_shown_small():
    from tarnow_events.images import page_image

    # teatr.tarnow.pl's cast list: full-size files shown at 100 px; one actor's is not linked to their page.
    up = "https://teatr.tarnow.pl/wp-content/uploads/2024/03/"
    body = ('<article><div class="entry-content">'
            f'<figure><a href="https://teatr.tarnow.pl/zespol/angelika/"><img width="1811" height="2560" '
            f'src="{up}Angelika.jpg" style="width:100px;height:auto"></a></figure>'
            f'<figure><img width="300" height="424" src="{up}Matylda-Baczynska.jpg" style="width:100px;height:auto"></figure>'
            '<a href="/gallery/kopciuszek-0021.jpg"><img src="/gallery/kopciuszek-0021.jpg" width="900" style="width: 100%"></a>'
            '</div></article>')
    assert page_image(body, "https://teatr.tarnow.pl/spektakle/kopciuszek/") \
        == "https://teatr.tarnow.pl/gallery/kopciuszek-0021.jpg"


def test_page_image_takes_the_file_a_lightbox_thumbnail_links_to(tmp_path, monkeypatch):
    import json, time
    from types import SimpleNamespace
    from tarnow_events import http
    from tarnow_events.images import enrich_images, page_image

    # gminaradlow.pl: a 135 px thumbnail in a prettyPhoto link to the 667×1000 poster; og:image is the logo.
    page = "https://www.gminaradlow.pl/aktualnosci/wydarzenia//mikolajkowy-turniej-szachowy-2026,art-4620"
    thumb = "https://www.gminaradlow.pl/pro_radlow/zasoby/mini/newsy/xszachy-mikolaj.jpg.pagespeed.ic.lzW1B8tou_.jpg"
    html = ('<meta property="og:image" content="https://www.gminaradlow.pl/pro_radlow/img/gmina-radlow-logo.png">'
            '<main id="content"><div class="news-photo">'
            '<a href="/pro_radlow/zasoby/newsy/szachy-mikolaj.jpg" rel="prettyPhoto[pp_gal]">'
            '<img src="/pro_radlow/zasoby/mini/newsy/xszachy-mikolaj.jpg.pagespeed.ic.lzW1B8tou_.jpg" class="news-photo-img"></a>'
            '</div><p><a href="/regulamin.pdf"><img src="/ikony/pdf.jpg"></a></p></main>')
    full = "https://www.gminaradlow.pl/pro_radlow/zasoby/newsy/szachy-mikolaj.jpg"
    assert page_image(html, page) == full
    assert page_image(html.replace(".jpg\" rel", ".svg\" rel"), page) == thumb  # not an SVG the link opens
    # A page read before this was learnt gets read again for the larger picture.
    e = ev("Mikołajkowy Turniej Szachowy 2026", T, src="radlow", url=page)
    (tmp_path / "images.json").write_text(json.dumps(
        {page: {"i": thumb, "t": time.time(), "v": time.time(), "k": [], "h": [], "p": None, "pv": 5}}))
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=html))
    enrich_images([e], tmp_path, listing_urls=set())
    assert e.image == full


def test_description_pictures_become_the_gallery():
    from tarnow_events.pictures import content_images, same_picture
    up = "https://kultura.tarnow.pl/wp-content/uploads/"
    desc = (f'<p><img class="alignnone size-full" src="{up}harmonogram-scaled-e1792482722451.jpg" width="1681" height="2380" '
            f'srcset="{up}harmonogram-212x300.jpg 212w, {up}harmonogram-scaled-e1792482722451.jpg 1681w, {up}harmonogram-723x1024.jpg 723w"></p>'
            f'<img src="{up}harmonogram-768x1087.jpg">'  # the same picture again, smaller
            '<img class="emoji" src="https://s.w.org/images/core/emoji/16/72x72/1f389.png">'
            '<img src="/px.gif" width="1" height="1"><img src="/wp-content/uploads/logo-tck.png">'
            "<img data-src='/wp-content/uploads/cennik.jpg' src='data:image/gif;base64,R0l'>")
    assert content_images(desc, "https://kultura.tarnow.pl") == [f"{up}harmonogram-scaled-e1792482722451.jpg", f"{up}cennik.jpg"]
    assert content_images("Zwykły opis bez obrazków", "https://x.pl") == []
    assert same_picture(f"{up}plakat_a4_druk.jpg", f"{up}plakat_a4_druk-743x1024.jpg")
    assert not same_picture(f"{up}plakat_a4_druk.jpg", f"{up}harmonogram.jpg")
    # The organiser's original of the poster the calendar keeps a copy of.
    assert same_picture(f"{up}VOX-promo.jpg", "https://csm.tarnow.pl/uploads/site/event/VOX-promo.jpg")
    assert not same_picture("https://x.pl/foto-1.jpg", "https://x.pl/foto-2.jpg")
    assert same_picture(f"{up}ZDAZYC-www-1.jpg", f"{up}ZDAZYC-www.jpg", loose=True)
    assert not same_picture("https://x.pl/img.php?id=1", "https://x.pl/img.php?id=2")


def test_tribe_programme_picture_kept_beside_the_poster(monkeypatch):
    from tarnow_events.config import SourceConfig, Settings
    from tarnow_events.sources import tribe
    up = "https://kultura.tarnow.pl/wp-content/uploads/"
    item = {"title": "Fantastyczny Tarnów", "start_date": "2026-11-27 00:00:00", "end_date": "2026-11-29 23:59:59",
            "all_day": True, "url": "https://kultura.tarnow.pl/wydarzenie/84843/2026-11-27/", "excerpt": "Festiwal.",
            "description": f'<p><img src="{up}harmonogram.jpg" width="1681" height="2380"></p>',
            "image": {"url": f"{up}plakat_a4_druk.jpg"}}

    class Resp:
        def json(self):
            return {"events": [item]}
    monkeypatch.setattr(tribe.http, "get", lambda *a, **k: Resp())
    src = tribe.TribeSource(SourceConfig(id="kultura-tarnow", name="K", type="tribe", url="https://kultura.tarnow.pl"),
                            Settings.from_env())
    [e] = list(src.fetch())
    assert e.image == f"{up}plakat_a4_druk.jpg" and e.images == [f"{up}harmonogram.jpg"] and e.description == "Festiwal."


def test_gallery_merges_and_never_repeats_the_poster():
    from tarnow_events.images import tidy_gallery
    a = ev("Festiwal", T, src="a", prio=70)
    a.image, a.images = "https://a.pl/plakat.jpg", ["https://a.pl/program.jpg", "https://a.pl/plakat-743x1024.jpg"]
    b = ev("Festiwal", T, src="b", prio=40)
    b.images = ["https://a.pl/program-300x400.jpg", "https://b.pl/mapa.jpg"]
    [m] = deduplicate([a, b], {})
    tidy_gallery(m)
    assert m.image == "https://a.pl/plakat.jpg" and m.images == ["https://a.pl/program.jpg", "https://b.pl/mapa.jpg"]
    again = ev("Wystawa", T, src="d")
    again.image, again.images = "https://d.pl/up/wystawa-1.jpg", ["https://d.pl/up/wystawa.jpg", "https://d.pl/up/sala-1.jpg"]
    tidy_gallery(again)  # the poster uploaded once more under its old name is not a second picture
    assert again.images == ["https://d.pl/up/sala-1.jpg"]
    bare = ev("Warsztaty", T, src="c")
    bare.images = ["https://c.pl/1.jpg", "https://c.pl/2.jpg"]
    tidy_gallery(bare)  # no poster of its own: the first picture becomes it
    assert bare.image == "https://c.pl/1.jpg" and bare.images == ["https://c.pl/2.jpg"]


def test_event_page_shows_every_picture_at_once():
    from tarnow_events.seo import _shared, event_page
    e = ev("Festiwal fantastyki", T, src="a")
    e.uid, e.image, e.images = "u", "https://a.pl/plakat.jpg", ["https://a.pl/program.jpg"]
    html = event_page("https://tarnow-wydarzenia.pl", e, "wydarzenie/x/", [])
    assert 'data-pics="[&quot;https://a.pl/plakat.jpg&quot;, &quot;https://a.pl/program.jpg&quot;]"' in html
    assert 'class="poster cl n2"' in html and html.count('<div class="ph" data-zoom=') == 2 and 'class="more"' not in html  # both at once
    assert 'data-zoom="https://a.pl/plakat.jpg"' in html
    assert "const PICS" in _shared("https://tarnow-wydarzenia.pl")["strona.js"]
    assert '"image":["https://a.pl/plakat.jpg","https://a.pl/program.jpg"]' in html
    e.images = [f"https://a.pl/{i}.jpg" for i in range(4)]
    five = event_page("https://tarnow-wydarzenia.pl", e, "wydarzenie/x/", [])
    assert 'class="poster cl n3"' in five and five.count('<div class="ph" data-zoom=') == 3 and '<span class="more" aria-hidden="true">+2</span>' in five
    e.images = []
    assert 'data-pics="' not in event_page("https://tarnow-wydarzenia.pl", e, "wydarzenie/x/", [])


def test_comedian_without_the_word_stand_up_is_teatr():
    e = ev("Zbychu Grabowski", T, src="kupbilecik")
    e.description = ("Zapraszamy na niepowtarzalny wieczór komediowy! Ze swoim trzecim pełnym programem wystąpi dla Was "
                     "Zbychu Grabowski: prowadzący Masz Minutę, mistrz roastów do 100 osób na publiczności.")
    categorize(e, "inne", from_source=False)
    assert e.categories == ["teatr"]
    assert detect("Comedy Night w Tarnowie") == ["teatr"] and detect("Szalona komedia pomyłek") == ["teatr"]


def test_keywords_for_shanties_farce_boxing_and_no_false_matches():
    assert detect("Szanty i pieśni żeglarskie w wykonaniu West Sailors") == ["koncerty"]
    assert detect("Największe klasyki muzyki elektronicznej") == ["koncerty"]
    assert detect("Ding Dong, czyli karma wraca - farsa małżeńska") == ["teatr"]
    assert detect("Sąsiedzi Development Boxing Night") == ["sport"]
    # "męczący" is not a match (mecz), a play "wystawiany" is not an exhibition (wystawa).
    assert detect("Kabaret Skeczów Męczących") == ["teatr"]
    assert detect("Spektakl wystawiany jest w hali") == ["teatr"]
    assert detect("Wernisaż: na wystawie zobaczymy") == ["wystawy"] and detect("Mecz: Unia - Stal") == ["sport"]


def test_ticket_shop_json_page_as_embedded_json(monkeypatch):
    from types import SimpleNamespace
    from tarnow_events import http
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.sources.embedded_json import EmbeddedJsonSource
    body = ('{"events":[{"name":"A Little Winter Jazz","date":"2026-12-18T19:00:00+01:00","price":"30,00 zł","free":false,'
            '"image":"https://p.pl/bilety/uploads/jazz.jpg"},{"name":"Wernisaż","date":"2026-12-20T18:00:00+01:00",'
            '"price":"","free":true,"image":null}],"url":"https://p.pl/bilety/#wydarzenia"}')
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=body))
    cfg = SourceConfig(id="piwnica", name="Piwnica", type="embedded_json", url="https://p.pl/bilety/wydarzenia.php",
                       town="Tarnów", location={"name": "Piwnica pod Gwiazdami", "town": "Tarnów"},
                       options={"homepage": "https://p.pl/bilety/", "anchor": r'\{"name":', "title_key": "name",
                                "start_key": "date", "image_key": "image", "price_key": "price", "free_key": "free"})
    jazz, vern = list(EmbeddedJsonSource(cfg, Settings.from_env()).fetch())
    assert (jazz.title, jazz.start.hour, jazz.price, jazz.image) == ("A Little Winter Jazz", 19, "30,00 zł", "https://p.pl/bilety/uploads/jazz.jpg")
    assert jazz.source.url == "https://p.pl/bilety/"  # never the JSON itself
    assert vern.price == "Wstęp wolny" and vern.image is None


def test_known_venue_pin_beats_geocoder(tmp_path):
    from tarnow_events.config import SourceConfig
    from tarnow_events.geo import Geocoder, venue_point
    from tarnow_events.pipeline import locate
    # "Dąbrowskiego 7" alone geocodes to an estate 1.8 km away; the venue's name pins it.
    assert venue_point("Piwnica Pod Gwiazdami") == venue_point("Piwnica pod Gwiazdami") == (50.0120, 20.9928)
    assert venue_point("Osiedlowy Dom Kultury ul. Westerplatte 8 a") == venue_point("Dom Kultury Westerplatte 8a")
    assert venue_point("Najmniejszej Scenie Świata") and venue_point("Teatr Solskiego") is None
    e = ev("Kiermasz", T)
    e.location_name, e.address = "Piwnica pod Gwiazdami", "ul. Dabrowskiego 7"
    locate(e, SourceConfig(id="a", name="A", type="tribe", url="https://a.pl", town="Tarnów"), Geocoder(tmp_path, online=False), 50)
    assert (e.lat, e.lon) == (50.0120, 20.9928)


def test_page_image_skips_svg_decorations():
    from tarnow_events.images import page_image
    html = ('<main><img src="/up/svg-decor-left.svg" width="691"><img src="/up/plakat-724x1024.png" width="724">'
            '</main>')
    assert page_image(html, "https://x.pl/a/") == "https://x.pl/up/plakat-724x1024.png"


def test_feed_picture():
    from tarnow_events.pictures import feed_picture, logo_like
    enclosure = {"enclosures": [{"href": "https://x.pl/pliki/plakat.jpg", "type": "image/jpeg"}],
                 "summary": '<img src="https://x.pl/inne.jpg">'}
    assert feed_picture(enclosure, "https://x.pl/a") == "https://x.pl/pliki/plakat.jpg"
    pdf = {"enclosures": [{"href": "https://x.pl/regulamin.pdf", "type": "application/pdf"}]}
    assert feed_picture(pdf, "https://x.pl/a") is None
    wp = {"content": [{"value": '<img src="/up/logo.svg"><img src="/up/p-724x1024.png" '
                                'srcset="/up/p-212x300.png 212w, /up/p.png 1414w">'}]}
    assert feed_picture(wp, "https://x.pl/a") == "https://x.pl/up/p.png"
    icon = {"summary": '<img src="https://x.pl/asp/pliki/_db_ikonki/kondolencje.png">'}
    assert feed_picture(icon, "https://x.pl/a") is None
    # WordPress feeds turn emoji into pictures (Gemini Park's "📅 6 grudnia" became the event's poster).
    smiley = {"content": [{"value": '<p><img src="https://s.w.org/images/core/emoji/17.0.2/72x72/1f4c5.png" '
                                    'alt="📅" class="wp-smiley" style="height: 1em; max-height: 1em;" /> 6 grudnia</p>'}]}
    assert feed_picture(smiley, "https://x.pl/a") is None
    assert logo_like("https://s.w.org/images/core/emoji/17.0.2/72x72/1f4c5.png", declared=True)
    assert logo_like("https://www.it.tarnow.pl/wp-content/plugins/the-events-calendar/src/resources/images/"
                     "tribe-loading.gif", declared=True)
    assert not logo_like("https://www.it.tarnow.pl/wp-content/uploads/2026/11/plakat.jpg", declared=True)
    assert feed_picture({"media_thumbnail": [{"url": "https://x.pl/t.jpg"}]}, "https://x.pl/a") == "https://x.pl/t.jpg"


def test_rss_events_get_the_items_picture(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from tarnow_events.sources.rss import RssSource
    src = RssSource.__new__(RssSource)
    src.cfg = SimpleNamespace(id="x", options={})
    monkeypatch.setattr("tarnow_events.sources.rss.read_articles", lambda *a, **k: {})  # no pages read here
    entries = [{"link": f"https://x.pl/a/{i}", "title": f"A{i}", "summary": '<img src="https://x.pl/default.jpg">'}
               for i in range(3)]
    entries.append({"link": "https://x.pl/a/9", "title": "A9",
                    "enclosures": [{"href": "https://x.pl/plakat9.jpg", "type": "image/jpeg"}]})
    src._remember_articles(SimpleNamespace(entries=entries), tmp_path)
    assert src._pictures == {"https://x.pl/a/9": "https://x.pl/plakat9.jpg"}  # the shared one is the default


def test_sources_logo_is_not_a_poster(tmp_path):
    from tarnow_events.images import enrich_images
    a = ev("A", T, src="x", url="https://www.facebook.com/events/1")  # page not readable: nothing replaces it
    a.image = "https://img.x.pl/1225/sokol-kino-mck-logotyp.png"
    b = ev("B", T, src="x", url="https://www.facebook.com/events/2")
    b.image = "https://img.x.pl/1225/plakat.png"
    enrich_images([a, b], tmp_path, listing_urls=set())
    assert a.image is None and b.image == "https://img.x.pl/1225/plakat.png"


def test_deeper_pages_address_source_icons_from_the_base(tmp_path):
    from types import SimpleNamespace
    from tarnow_events.pipeline import copy_source_icons
    from tarnow_events.site import _favicon_js
    js = _favicon_js("https://x.pl")
    assert 'const ICON_BASE = "https://x.pl/ikony/";' in js and 'const ICON_BASE = "ikony/"' not in js
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.pl.png").write_bytes(b"png")
    copy_source_icons(tmp_path / "src", tmp_path / "out", [SimpleNamespace(url="https://www.a.pl/feed")], [])
    assert (tmp_path / "out" / "a.pl.png").read_bytes() == b"png"


class _Answer:
    def __init__(self, status, headers=None):
        self.status_code, self.headers, self.text = status, headers or {}, ""


def _short_links(monkeypatch, tmp_path, direct, proxied=None):
    """http.resolve_short with the shortener answering `direct` (url → (status, Location)) and, when
    given, the proxy's copy answering `proxied`. Returns the links the proxy was asked about."""
    from tarnow_events import http
    monkeypatch.setenv("TE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(http, "_short_cache", None)
    monkeypatch.setattr(http, "PROXY_BUNDLE", "/nowhere" if proxied is not None else "")
    calls: list[str] = []
    monkeypatch.setattr(http, "_proxy_location", lambda url: calls.append(url) or proxied[url])

    class Client:
        def get(self, url, params=None, headers=None, **kw):
            assert kw.get("follow_redirects") is False  # only the redirect is read, never the page
            status, loc = direct[url]
            return _Answer(status, {"Location": loc} if loc else {})
    monkeypatch.setattr(http, "client", lambda: Client())
    return calls


def test_short_link_resolved_through_the_proxy_when_refused(monkeypatch, tmp_path):
    from tarnow_events import http
    direct = {"https://tiny.pl/j9w7rvyq8": (403, None),  # refused
              "https://bit.ly/y": (301, "https://tiny.pl/inner"), "https://tiny.pl/inner": (403, None),
              "https://tiny.pl/gone": (404, None)}
    proxied = {"https://tiny.pl/j9w7rvyq8": (301, "https://puellaeorantes.pl/"),
               "https://tiny.pl/inner": (0, None)}  # not seen yet: nobody can tell
    calls = _short_links(monkeypatch, tmp_path, direct, proxied)
    assert http.resolve_short("https://tiny.pl/j9w7rvyq8") == "https://puellaeorantes.pl/"
    assert http.resolve_short("https://tiny.pl/gone") is None and "https://tiny.pl/gone" not in calls  # no such link
    assert http.resolve_short("https://bit.ly/y") is None and "https://tiny.pl/inner" in calls  # a chain, followed

    # Kept for good: the next run asks nobody.
    def asked_again():
        raise AssertionError("asked again")
    monkeypatch.setattr(http, "_short_cache", None)
    monkeypatch.setattr(http, "client", asked_again)
    assert http.resolve_short("https://tiny.pl/j9w7rvyq8") == "https://puellaeorantes.pl/"
    assert http.resolve_short("https://tiny.pl/gone") is None  # a miss waits a week
    assert http.short_link_gone("https://tiny.pl/gone") and not http.short_link_gone("https://bit.ly/y")


def test_tribe_short_link_becomes_the_second_link(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from tarnow_events.sources.tribe import TribeSource
    src = TribeSource.__new__(TribeSource)
    src.cfg = SimpleNamespace(id="it-tarnow")
    direct = {"https://tiny.pl/x": (301, "https://puellaeorantes.pl/"),  # a plain redirect
              "https://tiny.pl/stuck": (403, None),  # refused: kept, a browser gets there
              "https://tiny.pl/gone": (404, None),  # no such link: left out
              "https://fb.me/z": (302, "https://www.facebook.com/login/?next=…"), "https://fb.me/q": (200, None)}
    _short_links(monkeypatch, tmp_path, direct)
    e = ev("Koncerty Mikołajkowe", T, src="it-tarnow", url="https://www.it.tarnow.pl/wydarzenie/koncerty-mikolajkowe/")
    src.add_website(e, "https://tiny.pl/x")
    assert [(r.source_name, r.url) for r in e.all_sources()][1] == ("Strona wydarzenia (puellaeorantes.pl)",
                                                                   "https://puellaeorantes.pl/")
    assert src._resolve("https://tiny.pl/stuck") == "https://tiny.pl/stuck"
    assert src._resolve("https://tiny.pl/gone") is None
    stuck = ev("Jarmark", T, src="it-tarnow", url="https://www.it.tarnow.pl/wydarzenie/jarmark/")
    src.add_website(stuck, "https://tiny.pl/stuck")
    assert [(r.source_name, r.url) for r in stuck.all_sources()][1] == ("Strona wydarzenia", "https://tiny.pl/stuck")
    assert src._resolve("https://fb.me/z") == "https://fb.me/z"  # Facebook's login wall: people get through
    assert src._resolve("https://fb.me/q") == "https://fb.me/q"


FRONT_PAGE = """<html><head><title>Chór PUELLAE ORANTES</title></head><body><main class="sections_group">
<div class="entry-content"><a href="https://www.gkpge.pl/sponsoring"><img src="/up/2026/09/belka_mecenas.png" width="700"></a>
<div class="wp-block-image"><img src="/up/2026/11/2026-Koncert-Koledowy-plakat-scaled.jpg" width="700"></div>
<div class="wp-block-image"><img src="/up/2026/11/2026-Koncerty-Mikolajkowe-plakat-1-scaled.jpg" alt="" width="700"></div>
<div class="wp-block-image"><img src="/up/2025/12/Koncert-Mikolajkowy-plakat-2025.jpg" width="700"></div>
</div></main></body></html>"""


def test_front_page_gives_the_poster_named_like_the_event(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from tarnow_events import http, images
    pages = {"https://puellaeorantes.pl/": FRONT_PAGE}  # it.tarnow's own pages: no picture
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=pages.get(url, "<html><h1>x</h1></html>")))
    monkeypatch.setattr(http, "gone", lambda url: False)
    # The page's own pick is the first poster: another concert's.
    assert images.page_image(FRONT_PAGE, "https://puellaeorantes.pl/").endswith("2026-Koncert-Koledowy-plakat-scaled.jpg")
    mik = ev("Koncerty Mikołajkowe", T, src="it-tarnow", url="https://www.it.tarnow.pl/wydarzenie/koncerty-mikolajkowe/")
    mik.sources = [mik.source, SourceRef("it-tarnow", "Strona wydarzenia (puellaeorantes.pl)", "https://puellaeorantes.pl/")]
    kol = ev("Koncert Kolędowy", T + timedelta(days=20), src="it-tarnow", url="https://www.it.tarnow.pl/wydarzenie/koledy/")
    kol.sources = [kol.source, SourceRef("it-tarnow", "Strona wydarzenia (puellaeorantes.pl)", "https://puellaeorantes.pl/")]
    other = ev("Turniej szachowy", T, src="x", url="https://puellaeorantes.pl/")  # nothing named so: the page's pick
    images.enrich_images([mik, kol, other], tmp_path, listing_urls=set())
    assert mik.image == "https://puellaeorantes.pl/up/2026/11/2026-Koncerty-Mikolajkowe-plakat-1-scaled.jpg"
    assert kol.image == "https://puellaeorantes.pl/up/2026/11/2026-Koncert-Koledowy-plakat-scaled.jpg"
    assert other.image == kol.image


def test_one_sources_day_pages_of_one_event_are_one_link():
    from tarnow_events.dedup import deduplicate
    d = lambda day: T.replace(day=day, hour=0)
    # it.tarnow gives each day of a recurring event its own page; the two days merge into one event.
    days = [ev("Kupuj lokalnie na święta", d(day), src="it", all_day=True,
               url=f"https://www.it.tarnow.pl/wydarzenie/kupuj-lokalnie-na-swieta/2026-12-{day}/") for day in (12, 13)]
    other = ev("Kupuj lokalnie na święta", d(12), src="kultura", all_day=True, url="https://kultura.pl/kupuj")
    out = deduplicate([*days, other], {})
    assert len(out) == 1
    assert [r.url for r in out[0].all_sources() if r.source_id == "it"] == [days[0].source.url]
    assert any(r.source_id == "kultura" for r in out[0].all_sources())


# --- our own events (sources/private_sheet.py, the owner's private form) ---

OWN_BASE = "https://tarnow-wydarzenia.pl"


def own_event(title="Koncert w Bazie"):
    e = ev(title, T, src="redakcja", prio=100, url=f"{OWN_BASE}/")
    e.description = "Tekst właściciela."
    return e


def test_merge_keeps_the_owners_description_against_a_much_longer_one():
    own = own_event()
    other = ev("Koncert w Bazie", T, src="venue", prio=70)
    other.description = "Dłuższy tekst innego źródła. " * 6
    merged = deduplicate([own, other], {})
    assert len(merged) == 1 and merged[0].description == "Tekst właściciela."
    assert merged[0].source.source_id == "redakcja"


def test_own_source_is_left_out_of_the_ics_sources():
    e = own_event()
    e.uid = "own@t"
    e.sources = [e.source, SourceRef("b", "B", "https://b.pl/x")]
    cal = icalendar.Calendar.from_ical(build_calendar("Test", "d", [e], {"own@t": "wydarzenie/own/"}, OWN_BASE))
    desc = str(cal.walk("VEVENT")[0]["DESCRIPTION"])
    assert f"Więcej: {OWN_BASE}/wydarzenie/own/" in desc
    assert f"Wydarzenia Tarnów: {OWN_BASE}/\n" not in desc + "\n" and f"REDAKCJA: {OWN_BASE}/" not in desc
    assert "• B: https://b.pl/x" in desc
    e.sources = [e.source]
    desc = str(icalendar.Calendar.from_ical(build_calendar("Test", "d", [e], {"own@t": "wydarzenie/own/"}, OWN_BASE))
               .walk("VEVENT")[0]["DESCRIPTION"])
    assert "Źródła" not in desc


def test_own_source_row_on_the_event_page_links_the_page_itself():
    from tarnow_events.seo import event_page
    e = own_event()
    e.uid = "own@t"
    e.description = "Długi tekst właściciela. " * 80  # longer than the page's preview
    html = event_page(OWN_BASE, e, "wydarzenie/own/", [])
    assert f'<a href="{OWN_BASE}/wydarzenie/own/"><span class="fi"' in html
    assert f'href="{OWN_BASE}/" target="_blank"' not in html
    assert "Czytaj dalej" not in html and e.description.strip()[-30:] in html  # the whole text


def test_hidden_sources_are_not_listed_on_the_sources_page(tmp_path):
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.site import render_index
    settings = Settings(root=tmp_path, out_dir=tmp_path / "out", cache_dir=tmp_path / "cache",
                        sources_file=tmp_path / "s.yaml", gemini_api_key=None, gemini_models=[], ai_max_calls=0,
                        ai_daily_limit=0, radius_km=50, days_back=7, days_ahead=365, public_base_url=OWN_BASE)
    configs = [SourceConfig("redakcja", "Wydarzenia Tarnów", "private_sheet", f"{OWN_BASE}/", group="miasto",
                            options={"hidden": True}),
               SourceConfig("it-tarnow", "Tarnowskie Centrum Informacji", "tribe", "https://www.it.tarnow.pl",
                            group="miasto")]
    html = render_index(settings, [], configs, {})
    assert "Tarnowskie Centrum Informacji" in html
    assert "redakcja" not in html and "1 źródeł" in html  # counted and listed without the hidden one


def test_sources_page_shows_kept_facebook_page_pictures(tmp_path, monkeypatch):
    from tarnow_events import fbpages
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.site import render_index
    settings = Settings(root=tmp_path, out_dir=tmp_path / "out", cache_dir=tmp_path / "cache",
                        sources_file=tmp_path / "s.yaml", gemini_api_key=None, gemini_models=[], ai_max_calls=0,
                        ai_daily_limit=0, radius_km=50, days_back=7, days_ahead=365, public_base_url=OWN_BASE)
    monkeypatch.setattr(fbpages, "_have", {"klubjeden", "61500000000001"})
    configs = [SourceConfig("fb-a", "Klub Jeden", "facebook_pages", "https://www.facebook.com/KlubJeden/upcoming_hosted_events",
                            group="kultura"),
               SourceConfig("fb-b", "Klub Dwa", "facebook_posts", "https://www.facebook.com/klubdwa", group="kultura")]
    catalogue = [{"n": "Trzeci", "s": "tylko FB/IG", "g": "kultura", "fb": "https://www.facebook.com/profile.php?id=61500000000001"}]
    html = render_index(settings, [], configs, {}, catalogue=catalogue)
    assert 'data-name="Klub Jeden" data-page="klubjeden"' in html
    assert 'data-name="Trzeci" data-page="61500000000001"' in html
    assert 'data-name="Klub Dwa">' in html  # no picture kept: the Facebook logo
    assert "t.dataset.page" in html


def test_a_facebook_pages_events_and_wall_are_one_row(tmp_path):
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.site import render_index, source_pages
    settings = Settings(root=tmp_path, out_dir=tmp_path / "out", cache_dir=tmp_path / "cache",
                        sources_file=tmp_path / "s.yaml", gemini_api_key=None, gemini_models=[], ai_max_calls=0,
                        ai_daily_limit=0, radius_km=50, days_back=7, days_ahead=365, public_base_url=OWN_BASE)
    configs = [SourceConfig("fb-kosc", "Facebook - Klub gier", "facebook_pages",
                            "https://www.facebook.com/PilowanaKosc/upcoming_hosted_events", group="facebook"),
               SourceConfig("fb-kosc-posty", "Facebook - Klub gier (posty)", "facebook_posts",
                            "https://www.facebook.com/PilowanaKosc", group="facebook"),
               SourceConfig("fb-inny", "Facebook - Inny", "facebook_pages", "https://www.facebook.com/inny/upcoming_hosted_events",
                            group="facebook")]

    def event(title, *sids):
        e = ev(title, T, src=sids[0])
        e.sources = [SourceRef(s, s, f"https://x.pl/{s}/{title}") for s in sids]
        return e

    events = [event("Turniej", "fb-kosc-posty"), event("Pokaz", "fb-kosc", "fb-kosc-posty"), event("Gra", "fb-kosc")]
    stats = {"fb-kosc": {"ok": True}, "fb-kosc-posty": {"ok": False, "error": "proxy: no copy"}, "fb-inny": {"ok": True}}
    html = render_index(settings, events, configs, stats)
    assert html.count("Facebook - Klub gier") == 2  # the row: its tile and its link, once
    assert "(posty)" not in html
    assert f'<a class="n" href="{OWN_BASE}/zrodlo/fb-kosc/">3<small>wydarzenia</small></a>' in html  # "Pokaz" from both, counted once
    assert '<span class="n">0<small>wydarzeń</small></span>' in html  # nothing to open
    events[0].uid = "u1"
    pages = source_pages(settings, events, configs, stats, {"u1": "wydarzenie/turniej/"})
    assert 'href="/wydarzenie/turniej/"' in pages["fb-kosc"]
    assert 'href="https://x.pl/fb-kosc/Gra" target="_blank"' in pages["fb-kosc"]  # no page of its own: its source
    assert list(pages) == ["fb-kosc"] and pages["fb-kosc"].count('class="vli"') == 3  # as many as the counter says
    assert 'href="https://www.facebook.com/PilowanaKosc" target="_blank"' in html
    assert "proxy: no copy" in html  # one of the two failed: the row says so
    assert 'Używane <span class="h2n">2</span>' in html


# --- promotions in the outputs (promo.py) ---

def test_calendar_json_promo_entries_and_own_source_link():
    from datetime import date
    from tarnow_events import promo
    from tarnow_events.pipeline import calendar_json
    e = own_event()
    e.uid = "own@t"
    today = datetime.now(TZ).date()
    p = promo.Promo("own@t", today, today + timedelta(days=3), order=1, title="Krótki", banner="Baner.")
    later = promo.Promo("own@t", today + timedelta(days=5), today + timedelta(days=9))
    cal = calendar_json([e], [], {"own@t": "wydarzenie/own/"}, [p, later], OWN_BASE)
    assert cal["promo"] == [{"id": "own@t", "from": today.isoformat(), "to": (today + timedelta(days=3)).isoformat(),
                             "o": 1, "t": "Krótki", "d": "Baner."}]
    assert sorted(cal["promo"][0]) == ["d", "from", "id", "o", "t", "to"]
    assert cal["events"][0]["src"] == [["REDAKCJA", f"{OWN_BASE}/wydarzenie/own/"]]
    assert calendar_json([e], [])["promo"] == []


def test_a_corrected_event_shows_its_corrections_everywhere(tmp_path, monkeypatch):
    from tarnow_events import promo, sheet
    from tarnow_events.config import Settings
    from tarnow_events.pipeline import calendar_json
    from tarnow_events.seo import event_page
    e = ev("Koncert", T, src="teatr")
    e.uid, e.description, e.categories = "u@t", "Stary opis.", ["koncerty"]
    rows = [{"Adres e-mail": "o@t.pl", "Wydarzenie": f"{OWN_BASE}/wydarzenie/k/", "Początek promocji": "1.12.2026",
             "Koniec promocji": "5.12.2026", "Tytuł": "Wielki koncert", "Godzina": "20:30",
             "Kategoria": "Sport i rekreacja", "Opis": "Nowy opis właściciela."}]
    monkeypatch.setattr(sheet, "fetch_rows", lambda url, what: rows)
    settings = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                        gemini_api_key=None, gemini_models=[], ai_max_calls=0, ai_daily_limit=0, radius_km=50,
                        days_back=7, days_ahead=365, public_base_url=OWN_BASE, promo_csv="x", owner_email="o@t.pl")
    promos = promo.load(settings, {"u@t": {"path": "wydarzenie/k/"}}, [e], T.date())
    promo.apply_fixes(promos, [e], lambda x: 0.0)
    row = calendar_json([e], [], {"u@t": "wydarzenie/k/"})["events"][0]
    assert (row["t"], row["s"][11:16], row["c"], row["d"]) == ("Wielki koncert", "20:30", ["sport"], "Nowy opis właściciela.")
    html = event_page(OWN_BASE, e, "wydarzenie/k/", [])
    assert "Wielki koncert" in html and "Nowy opis właściciela." in html and "20:30" in html
    ve = icalendar.Calendar.from_ical(build_calendar("T", "d", [e], {"u@t": "wydarzenie/k/"}, OWN_BASE)).walk("VEVENT")[0]
    assert str(ve["SUMMARY"]) == "Wielki koncert" and "Nowy opis właściciela." in str(ve["DESCRIPTION"])
    assert ve["DTSTART"].dt.hour == 20 and ve["DTSTART"].dt.minute == 30


def test_saturated_accents_for_every_category():
    """--kas/--koas (the light theme's accents, kept in the dark): the date tiles and the sheet's main button."""
    from tarnow_events.seo import ICONS, _tokens, cat_vars

    tokens = _tokens()
    assert tokens.count("/*") == tokens.count("*/")  # a "*/" inside a comment's text ends it early and drops the tokens after it
    for c in ICONS:
        assert f"--kas-{c}:#" in tokens and f"--koas-{c}:#" in tokens and f"--kas:var(--kas-{c})" in cat_vars(c)


def test_page_text_of_an_always_source_is_rewritten_never_shown_raw(tmp_path):
    """A source with ai_description: always: the list gives a lead, images.full_text puts the event page's text in
    the description. That text goes to the AI even when short and the event is not new; until the answer comes the
    lead stays, not the page's raw text."""
    from tarnow_events.describe import improve_descriptions

    lead = "W grudniowy wieczór w Tarnowie będzie można przejść przez Labirynt Chartres."
    page = lead + " To trzygodzinne spotkanie łączy uważny ruch, oddech i ciszę. Poprowadzi je Sylwia Serwońska."

    class FakeAI:
        enabled, cache_dir = True, tmp_path

        def __init__(self, answer):
            self.answer, self.sent = answer, []

        def describe(self, items, short=False):
            self.sent += items
            return None if self.answer is None else {it["id"]: self.answer for it in items}

    def event(desc):
        e = ev("Medytacja Labiryntu", T, src="portal")
        e.description, e.source_texts = desc, [("portal", "Portal", lead)]
        return e

    now = T - timedelta(days=1)
    waiting = event(page)
    stats = improve_descriptions([waiting], FakeAI(None), now, new=set(), always={"portal"})
    assert waiting.description == lead and stats["descriptions_waiting"] == 1
    ai = FakeAI("Medytacja chodzona po Labiryncie Chartres, trzy godziny uważnego ruchu. Prowadzi **Sylwia Serwońska**.")
    done = event(page)
    improve_descriptions([done], ai, now, new=set(), always={"portal"})
    assert done.description.startswith("Medytacja chodzona") and "Serwońska" in ai.sent[0]["texts"][0][1]
    # Only the lead (the proxy has not brought the page yet): left as it is, nothing sent.
    only_lead, idle = event(lead), FakeAI("x" * 50)
    improve_descriptions([only_lead], idle, now, new=set(), always={"portal"})
    assert only_lead.description == lead and not idle.sent
    # Not an `always` source: its page's text is rewritten too (17.12.2026): the same texts, the same answer.
    other = event(page)
    improve_descriptions([other], FakeAI(None), now, new=set())
    assert other.description == done.description


def test_contacts_the_ai_left_out_are_put_back():
    """The AI shortens a text and drops "Zapisy i informacje: …": the source's sentence with the phone and e-mail goes
    back as the last paragraph; contacts the answer kept (written another way) are not repeated."""
    from tarnow_events.describe import with_contacts

    text = ("Spotkanie poprowadzi Sylwia Serwońska. Miejsce można zarezerwować po wpłacie pełnej kwoty. Zapisy i "
            "informacje: strefaoddechu5@gmail.com, 602 702 899. Zbiórka przy ul. Wałowej 10, tel. 14 630 03 50 w godz. pracy.")
    answer = "Medytacja chodzona po Labiryncie Chartres. Prowadzi **Sylwia Serwońska**."
    assert with_contacts(answer, [("W", text)]) == (
        answer + "\n\nZapisy i informacje: strefaoddechu5@gmail.com, 602 702 899. "
                 "Zbiórka przy ul. Wałowej 10, tel. 14 630 03 50 w godz. pracy.")
    kept = answer + " Zapisy: 602702899, STREFAODDECHU5@gmail.com, 14 630 03 50."
    assert with_contacts(kept, [("W", text)]) == kept
    assert with_contacts(answer, [("W", "Bez kontaktu. Rok 2026, kod 33-100.")]) == answer
    long = "Zapisy " + "bardzo długie zdanie " * 15 + "pod numerem 602 702 899."
    assert with_contacts(answer, [("W", long)]) == answer + "\n\nKontakt: 602 702 899."


def test_descriptions_ask_the_description_models_first(tmp_path, monkeypatch):
    """Lite models shrink every description to 2 or 3 dry sentences: describe() asks GEMINI_DESC_MODELS (the
    stronger model, then the lite ones); reading sources stays on GEMINI_MODELS. No desc models: the same list."""
    from tarnow_events import ai as ai_mod
    from tarnow_events.config import Settings

    asked: list[str] = []

    class Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"candidates": [{"content": {"parts": [{"text": '{"items": [], "events": []}'}]}}]}

    monkeypatch.setattr(ai_mod.httpx, "post", lambda url, **kw: asked.append(url.split("/models/")[1]) or Resp())
    monkeypatch.setattr(ai_mod.time, "sleep", lambda s: None)
    base = dict(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                gemini_api_key="k", gemini_models=["lite"], ai_max_calls=9, ai_daily_limit=9, radius_km=50,
                days_back=7, days_ahead=365, public_base_url=OWN_BASE)
    g = ai_mod.Gemini(Settings(**base, gemini_desc_models=["flash", "lite"]))
    g.describe([{"id": "0", "title": "T", "texts": [("Źródło", "Tekst.")]}])
    g.extract_events(text="x", source="s", url="u", default_location="")
    assert [a.split(":")[0] for a in asked] == ["flash", "lite"]
    asked.clear()
    ai_mod.Gemini(Settings(**base)).describe([{"id": "0", "title": "T", "texts": [("Źródło", "Tekst.")]}])
    assert [a.split(":")[0] for a in asked] == ["lite"]


def _quota_429(quota_id: str, delay: str = "7s"):
    class R:
        status_code, text = 429, "quota"

        @staticmethod
        def json():
            return {"error": {"code": 429, "details": [
                {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota_id}]},
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}
    return R()


def test_description_writers_side_by_side_and_lite_only_when_all_are_used_up(tmp_path, monkeypatch):
    """Each writer model has its own free tier (20/day): they take requests at once, one each, and a writer out
    of its day's quota (429 PerDay) gives way to the others; the lite fallback only after every writer. A
    per-minute 429 waits Google's retryDelay and asks the same model again."""
    import threading
    import time
    from tarnow_events import ai as ai_mod
    from tarnow_events.config import Settings

    lock, asked, in_flight, peak = threading.Lock(), [], [0], [0]
    day_gone: set[str] = {"w2"}
    minute_once = {"w3"}
    slept: list[float] = []

    class Ok:
        status_code = 200

        @staticmethod
        def json():
            return {"candidates": [{"content": {"parts": [{"text": '{"items": [{"id": "0", "description": "x"}]}'}]}}]}

    def post(url, **kw):
        model = url.split("/models/")[1].split(":")[0]
        with lock:
            asked.append(model)
            in_flight[0] += 1
            peak[0] = max(peak[0], in_flight[0])
        try:
            if model in day_gone:
                return _quota_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
            if model in minute_once:
                minute_once.discard(model)
                return _quota_429("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
            time.sleep(0.05)
            return Ok()
        finally:
            with lock:
                in_flight[0] -= 1

    monkeypatch.setattr(ai_mod.httpx, "post", post)
    real_sleep = time.sleep
    monkeypatch.setattr(ai_mod.time, "sleep", lambda s: slept.append(s) if s > 1 else real_sleep(s))
    base = dict(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                gemini_api_key="k", gemini_models=["lite"], ai_max_calls=9, ai_daily_limit=9, radius_km=50,
                days_back=7, days_ahead=365, public_base_url=OWN_BASE, ai_desc_daily_limit=99)
    g = ai_mod.Gemini(Settings(**base, gemini_desc_models=["w1", "w2", "w3"], gemini_desc_fallback=["lite"]))
    assert g.desc_parallel == 3
    item = [{"id": "0", "title": "T", "texts": [("Źródło", "Tekst.")]}]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(lambda _: g.describe(item), range(12)))
    assert all(a["0"]["d"] == "x" for a in answers)
    assert "lite" not in asked and asked.count("w2") == 1  # its day is over: asked once, never again
    assert peak[0] >= 2 and set(asked) >= {"w1", "w3"}
    assert slept == [8.0]  # w3's per-minute 429: retryDelay 7 s + 1, then w3 again
    assert asked.count("w3") >= 2

    # Every writer out of its day's quota: the lite model writes.
    day_gone.update({"w1", "w3"})
    g2 = ai_mod.Gemini(Settings(**base, gemini_desc_models=["w1", "w2", "w3"], gemini_desc_fallback=["lite"]))
    asked.clear()
    assert g2.describe(item)["0"]["d"] == "x" and asked == ["w1", "w2", "w3", "lite"]
    assert ai_mod.per_minute(Ok()) is None


def test_a_host_that_takes_no_connection_is_skipped_for_the_rest_of_the_run(monkeypatch):
    """A hosting firewall dropping the runner (12.12.2026: KEI.pl, Cyber_Folks): two tries, not three, and the
    host's other pages fail at once instead of 51 s each. Other hosts are asked as usual."""
    import httpx
    import pytest

    from tarnow_events import http

    monkeypatch.setattr(http, "_unreachable", set())
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    monkeypatch.setattr(http, "_uses_proxy", lambda url: False)
    asked = []

    class Client:
        def get(self, url, **kw):
            asked.append(url)
            if "dropped.pl" in url:
                raise httpx.ConnectTimeout("timed out")
            return httpx.Response(200, request=httpx.Request("GET", url), text="ok")

        def head(self, url, **kw):
            asked.append("HEAD " + url)
            raise httpx.ConnectError("[Errno 113] No route to host")

    monkeypatch.setattr(http, "client", lambda: Client())
    with pytest.raises(httpx.ConnectTimeout):
        http.get("https://dropped.pl/wydarzenia")
    assert asked == ["https://dropped.pl/wydarzenia"] * 2
    with pytest.raises(httpx.ConnectError):
        http.get("https://dropped.pl/wydarzenie/1", retries=0)
    assert len(asked) == 2 and not http.gone("https://dropped.pl/plakat.jpg")
    assert http.get("https://other.pl/").text == "ok"
    assert not http.gone("https://rejected.pl/a.jpg") and not http.gone("https://rejected.pl/b.jpg")
    assert asked.count("HEAD https://rejected.pl/a.jpg") == 1 and "HEAD https://rejected.pl/b.jpg" not in asked


def test_a_few_emoji_where_the_organiser_used_them():
    """Emoji stay only when the organiser's text has them (describe passes EMOJI_MAX then): at most three, never
    before the first word (the drop cap wants a letter) nor on a line with a phone number or an e-mail."""
    from tarnow_events.describe import EMOJI_MAX, clean

    answer = ("❄️ Mróz zostaje przed wejściem! 🔥 Za sterami **DJ Mario** 🎧, shisha 💨 i drinki 🍹.\n\n"
              "Rezerwacje 📞 530 909 135, mail ✉️ klub@gold.pl.\n\n### Promocje 🥂\n- Drink za 11 zł")
    out = clean(answer, EMOJI_MAX)
    assert out.startswith("Mróz zostaje przed wejściem! 🔥 Za sterami **DJ Mario** 🎧, shisha 💨 i drinki.")
    assert "📞" not in out and "✉️" not in out and "🥂" not in out
    assert clean(answer) == clean(answer, 0) and "🔥" not in clean(answer)  # no emoji in the source: none at all
    assert clean("Wieczór z 👩‍👩‍👧 rodziną i flagą 🇵🇱 przy stole, długie zdanie dla minimalnej długości.", 3).count("‍") == 2


def test_an_event_without_a_place_is_not_in_tarnow():
    """A nationwide ticket shop's Tarnów list carries a Warsaw forum and an online workshop with no place at all:
    pinned to Tarnów's centre only because of the list's city. Without a place they are not Tarnów's (the pipeline
    asks this only for sources with placeless_elsewhere)."""
    from tarnow_events.pipeline import placeless_in_tarnow
    centre = dict(lat=50.0121, lon=20.9858)
    assert placeless_in_tarnow(ev("Skromne już byłyśmy", T, src="shop", **centre))
    assert placeless_in_tarnow(ev("Szkoła Human Design", T, src="shop", town=None))
    # A place named, a drawn venue, a pin of its own, another town, or Tarnów in the title: stays.
    named = ev("Koncert", T, src="shop", **centre)
    named.location_name = "Bazylika Katedralna"
    drawn = ev("Koncert", T, src="shop", **centre)
    drawn.venue = "katedra"
    assert not placeless_in_tarnow(named) and not placeless_in_tarnow(drawn)
    assert not placeless_in_tarnow(ev("Koncert", T, src="fb", lat=50.0131, lon=20.9871))
    assert not placeless_in_tarnow(ev("Sylwester", T, src="ug", town="Szczucin", lat=50.31, lon=21.07))
    assert not placeless_in_tarnow(ev("Tarnów - koncert zespołu Ponad Chmurami", T, src="shop", **centre))
