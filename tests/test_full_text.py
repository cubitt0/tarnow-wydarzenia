import json
from datetime import datetime
from types import SimpleNamespace

from tarnow_events import http, images
from tarnow_events.models import TZ, Event, SourceRef

T = datetime(2026, 12, 5, 19, 0, tzinfo=TZ)
PROSE = ("Spektakl „Kopciuszek” to adaptacja klasycznej bajki, która od stuleci mimo zmieniającego się świata "
         "rozpala wyobraźnię dzieci. Opowieść o Kopciuszku, jego przyjaciołach i balu, na który wszyscy czekają, "
         "pełna muzyki, humoru i ciepła.")
THEATRE = f"""<html><head><meta property="og:title" content="Kopciuszek – Teatr"></head><body><nav>Repertuar</nav>
<div class="entry-content"><p>Kopciuszek</p><p>Czas trwania: 60 min</p><p>Bilety: NORMALNY: 50 zł ULGOWY: 40 zł RODZINNY: 40 zł przy zakupie min 3 biletów SZKOLNY: 40 zł* PEŁNY CENNIK</p>
<p>{PROSE}</p><p>Premiera odbyła się 30 maja 2026 na Dużej Scenie.</p><p>Obsada:</p><p>Książę</p>
<div class="glsr-reviews-wrap"><p>Świetny spektakl – pełen humoru, muzyki i pięknej scenografii. Bardzo dobra gra aktorów
i świetna zabawa dla całej rodziny, polecamy wszystkim widzom.</p></div></div></body></html>"""
AGGREGATOR = """<html><head><meta property="og:title" content="Aiya w Maranto Vibe"></head><body>
<div class="event-description-html"><p>Aiya zagra u nas w grudniu! Wieczór pełen dobrej muzyki i spotkań przy barze.</p>
<p>Wstęp wolny, zapraszamy od 19:00.</p> Also check out other Music events in Tarnow, Entertainment events in Tarnow.</div>
</body></html>"""


def _ev(title, src, url, desc):
    return Event(title=title, start=T, all_day=False, town="Tarnów", description=desc,
                 source=SourceRef(src, src, url))


def test_full_text_keeps_prose_and_drops_labels_and_reviews():
    spec = {"selector": ".entry-content", "min_paragraph": 100, "drop": ".glsr-reviews-wrap", "skip": "^Bilety"}
    assert images.full_text(THEATRE, spec) == PROSE
    assert images.full_text(AGGREGATOR, ".event-description-html") == (
        "Aiya zagra u nas w grudniu! Wieczór pełen dobrej muzyki i spotkań przy barze.\n\nWstęp wolny, zapraszamy od 19:00.")
    assert images.full_text("<html><body><p>nic</p></body></html>", ".missing") is None


def test_cut_descriptions_are_completed_from_the_event_page(tmp_path, monkeypatch):
    """Sources that send only the start of a description (a theatre, an aggregator, ticket shops): the text
    on the event's own page replaces the excerpt, read once and cached with the page."""
    pages = {"https://teatr.example/spektakle/kopciuszek/": THEATRE,
             "https://aggregator.example/tarnow/aiya-w-maranto-vibe/1": AGGREGATOR}
    fetched = []
    monkeypatch.setattr(http, "get", lambda url, **kw: fetched.append(url) or SimpleNamespace(text=pages[url]))
    spec = {"teatr": {"selector": ".entry-content", "min_paragraph": 100, "drop": ".glsr-reviews-wrap", "skip": "^Bilety"},
            "aggregator": ".event-description-html"}
    a = _ev("Kopciuszek", "teatr", "https://teatr.example/spektakle/kopciuszek/",
            "„Kopciuszek” w Teatrze im. Ludwika Solskiego to pełna uroku historia o sile marzeń…")
    b = _ev("Aiya w Maranto Vibe", "aggregator", "https://aggregator.example/tarnow/aiya-w-maranto-vibe/1",
            "Aiya zagra u nas w grudniu! Wieczór pełen…")
    c = _ev("Koncert bez opcji", "other", "https://other.pl/e/1", "Krótko…")
    stats = images.enrich_images([a, b, c], tmp_path, listing_urls=set(), full_text=spec)
    assert a.description == PROSE
    assert b.description.startswith("Aiya zagra u nas w grudniu! Wieczór pełen dobrej muzyki") and "check out" not in b.description
    assert c.description == "Krótko…"
    assert stats["descriptions_from_pages"] == 2
    assert "d" in json.loads((tmp_path / "images.json").read_text())["https://teatr.example/spektakle/kopciuszek/"]

    # Next build: the page is cached, nothing is downloaded again, the text is still completed.
    fetched.clear()
    a2 = _ev("Kopciuszek", "teatr", "https://teatr.example/spektakle/kopciuszek/", "„Kopciuszek” w Teatrze…")
    images.enrich_images([a2], tmp_path, listing_urls=set(), full_text=spec)
    assert a2.description == PROSE and "https://teatr.example/spektakle/kopciuszek/" not in fetched


def test_page_text_does_not_replace_a_longer_description(tmp_path, monkeypatch):
    long_desc = "Pełny opis ze źródła. " * 60
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=AGGREGATOR))
    e = _ev("Aiya w Maranto Vibe", "aggregator", "https://aggregator.example/tarnow/aiya/2", long_desc)
    images.enrich_images([e], tmp_path, listing_urls=set(), full_text={"aggregator": ".event-description-html"})
    assert e.description == long_desc


# A portal's event page, trimmed: the list gives only a ~110-character lead, the page has the write-up.
PORTAL_SPEC = {"selector": "article.article-content > div.mb-6:not(.not-prose)",
              "drop": ".plug, .related-box", "skip": "^(Link do wydarzenia|Źródło:)"}
PORTAL = """<html><head><meta property="og:title" content="Medytacja Labiryntu w Tarnowie"></head><body>
<article class="article-content"><div class="mb-6 not-prose"><h1>Medytacja Labiryntu w Tarnowie</h1>
<span>28 października 2026</span><span>2 min czytania</span></div>
<div class="mb-6"><p>W grudniowy wieczór w Tarnowie będzie można przejść przez Labirynt Chartres w formie medytacji
chodzonej. To trzygodzinne spotkanie łączy uważny ruch, oddech i chwilę ciszy.</p>
<h2>Medytacja Labiryntu: data, miejsce i zapisy</h2>
<p><strong>Kiedy:</strong> sobota, 12 grudnia 2026 roku, godz. 18:00–21:00<br><strong>Gdzie:</strong> piwnica
restauracji Ftarowski, Tarnów</p>
<p>Zapisy i informacje: <strong><a href="/cdn-cgi/l/email-protection" class="__cf_email__"
data-cfemail="5724232532313638333332343f226217303a363e3b7934383a">[email&#160;protected]</a></strong>,
<strong>602 702 899</strong>.</p>
<p class="plug">Więcej lokalnych informacji z Tarnowa jest na <a href="https://portal.example/">portal.example</a>.</p>
<div class="related-box not-prose"><p class="related-label">Powiązany artykuł</p><a
href="/20261202163594/medytacja"><div class="related-content"><p class="related-title">Labirynt
w piwnicy Ftarowskiego</p></div></a></div>
<p>Spotkanie poprowadzi Sylwia Serwońska.</p>
<p><a href="https://www.facebook.com/events/1653858539777745/">Link do wydarzenia na Facebooku</a></p>
<p>Źródło: miasto.example</p></div>
<div class="article-author-callout">Autor: info_wydarzenia</div>
<h2>Nadchodzące wydarzenia</h2><p>Szalone Nożyczki w Tarnowie</p></article></body></html>"""


def test_portal_write_up_without_its_plug_and_with_the_email():
    text = images.full_text(PORTAL, PORTAL_SPEC)
    assert text.startswith("W grudniowy wieczór") and "18:00–21:00" in text and "Ftarowski" in text
    assert "strefaoddechu5@gmail.com" in text and "protected" not in text  # the data-cfemail address, decoded
    assert "Sylwia Serwońska" in text
    for gone in ("Więcej lokalnych", "Link do wydarzenia", "Autor", "Nadchodzące", "Szalone", "2 min czytania",
                 "Powiązany", "Labirynt w piwnicy", "Źródło"):
        assert gone not in text


def test_always_source_page_text_is_never_shown_on_another_sources_event(tmp_path, monkeypatch):
    """An event also on a source with ai_description: always: that source's write-up is not shown as the
    description under the other source's name. It goes to the AI as that source's own text instead; the event
    keeps its own text."""
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=PORTAL))
    own = "Medytacja chodzona w Labiryncie Chartres, w piwnicy restauracji Ftarowski."
    e = _ev("Medytacja Labiryntu w Tarnowie", "organizer", "https://organizer.example/wydarzenie/labirynt/", own)
    lead = "W grudniowy wieczór w Tarnowie będzie można przejść przez Labirynt…"
    e.sources = [e.source, SourceRef("portal", "Portal", "https://portal.example/wydarzenie/labirynt")]
    e.source_texts = [("organizer", "organizer", own), ("portal", "Portal", lead)]
    stats = images.enrich_images([e], tmp_path, listing_urls=set(), full_text={"portal": PORTAL_SPEC},
                                 ai_only={"portal"})
    assert e.description == own and stats["descriptions_from_pages"] == 0
    texts = dict((sid, t) for sid, _, t in e.source_texts)
    assert texts["organizer"] == own and texts["portal"].startswith("W grudniowy wieczór")
    assert "Sylwia Serwońska" in texts["portal"]

    # The portal's own event: its page is the description, which describe.py swaps for the lead until the AI rewrites it.
    w = _ev("Medytacja Labiryntu w Tarnowie", "portal", "https://portal.example/wydarzenie/labirynt", lead)
    images.enrich_images([w], tmp_path, listing_urls=set(), full_text={"portal": PORTAL_SPEC},
                         ai_only={"portal"})
    assert "Sylwia Serwońska" in w.description


def test_pages_from_the_proxy_at_most_a_few_new_a_build(tmp_path, monkeypatch):
    """A proxied site: its pages come from the proxy, which is asked for at most FULL_TEXT_PROXY_NEW it has no
    copy of per build, the soonest events first; pages it has count for nothing."""
    from datetime import timedelta

    have = "https://portal.example/wydarzenie/e-99"
    monkeypatch.setattr(http, "_on_proxied_host", lambda url: "portal.example" in url)
    monkeypatch.setattr(http, "proxy_has", lambda url: url == have)
    asked = []
    monkeypatch.setattr(http, "get", lambda url, **kw: asked.append(url) or SimpleNamespace(text=PORTAL))
    n = images.FULL_TEXT_PROXY_NEW
    evs = [Event(title="Medytacja Labiryntu w Tarnowie", start=T + timedelta(days=n + 5 - i), all_day=False,
                 town="Tarnów", description="W grudniowy wieczór…",
                 source=SourceRef("portal", "P", f"https://portal.example/wydarzenie/e-{i}")) for i in range(n + 5)]
    evs.append(_ev("Medytacja Labiryntu w Tarnowie", "portal", have, "W grudniowy wieczór…"))
    images.enrich_images(evs, tmp_path, listing_urls=set(), full_text={"portal": PORTAL_SPEC})
    pages = {u for u in asked}
    assert have in pages and len(pages - {have}) == n
    assert "https://portal.example/wydarzenie/e-0" not in pages  # the latest of them waits
    assert "https://portal.example/wydarzenie/e-5" in pages


def test_price_stated_under_a_label_on_the_event_page():
    """A portal's list gives no price; its page says "Cena: …" (also "Bilety:", "Wstęp:"). Only an amount in zł
    or free entry counts."""
    page = ('<p><strong>Kiedy:</strong> sobota<br><strong>Cena:</strong> 295 zł przy wpłacie do 10 października 2026 '
            'roku; 395 zł od 10 października.</p>')
    assert images.stated_price(page) == "295 zł przy wpłacie do 10 października 2026 roku; 395 zł od 10 października"
    assert images.stated_price("<ul><li>Wstęp: bezpłatny</li></ul>") == "Bezpłatny"
    assert images.stated_price("<p>Bilety: 30 zł normalny, 20 zł ulgowy</p>") == "30 zł normalny, 20 zł ulgowy"
    assert images.stated_price("<p>Bilety: w kasie teatru</p>") is None
    assert images.stated_price("<p>Cena biletów zależy od rzędu: 30 zł</p>") is None  # no label at the start
    assert images.page_hints(PORTAL.replace("Ftarowski, Tarnów</p>", "Ftarowski, Tarnów<br>Cena: 295 zł.</p>"))["pr"] == "295 zł"


def test_end_time_from_the_page_when_the_source_gives_only_the_start(tmp_path, monkeypatch):
    from datetime import timedelta

    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=PORTAL))
    e = _ev("Medytacja Labiryntu w Tarnowie", "portal", "https://portal.example/wydarzenie/m", "W grudniowy…")
    e.start = T.replace(hour=18)
    images.enrich_images([e], tmp_path, listing_urls=set(), full_text={"portal": PORTAL_SPEC})
    assert e.start.hour == 18 and e.end == e.start + timedelta(hours=3)
    assert e.location_name == "piwnica restauracji Ftarowski"
    other = _ev("Medytacja Labiryntu w Tarnowie", "portal", "https://portal.example/wydarzenie/m2", "W grudniowy…")
    other.start = T.replace(hour=17)  # the page's range starts at another hour: left as it is
    images.enrich_images([other], tmp_path, listing_urls=set(), full_text={"portal": PORTAL_SPEC})
    assert other.start.hour == 17 and other.end is None
