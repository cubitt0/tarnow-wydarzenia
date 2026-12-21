"""Wrong data, non-events and parser bugs found by the 21.12.2026 (afternoon) audit of the worst events per source."""
from types import SimpleNamespace

import httpx

from tarnow_events import http, images
from tarnow_events.config import SourceConfig
from tarnow_events.sources.bilety24 import Bilety24Source
from tarnow_events.sources.jsonld import JsonLdSource


# --- 1. an events plugin that writes "+1:00" all year ---------------------------------------------------------------

ARENA_PAGE = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Event",
"name":"VI Memoriał","startDate":"2027-4-17T09:00+1:00","endDate":"2027-4-17T15:00+1:00",
"location":{"@type":"Place","name":"Hala"}}</script></head><body></body></html>"""


def _arena(options):
    cfg = SourceConfig(id="hall", name="Hala", type="jsonld", url="https://hall.example/events/", options=options)
    return JsonLdSource(cfg, SimpleNamespace())


def test_naive_local_reads_a_summer_time_as_written(monkeypatch):
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=ARENA_PAGE))
    ev = next(iter(_arena({"naive_local": True}).fetch()))
    assert ev.start.strftime("%H:%M %z") == "09:00 +0200" and ev.end.hour == 15


def test_without_naive_local_the_offset_is_kept(monkeypatch):
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=ARENA_PAGE))
    assert next(iter(_arena({}).fetch())).start.hour == 10


# --- 2. a ticket shop: the place of every event from its page; an end hour is no town; its furniture --------------

SHOP = "https://ticket-shop.example"


def _card(title, href, kind="Wydarzenie", cat="Muzea"):
    return (f'<div class="k_polecane"><div class="kategoria">{cat}</div>'
            f'<a class="full-info" href="{href}" title="{kind}: {title}">x</a></div>')


SHOW_PAGE = """<html><head><script type="application/ld+json">{
 "@context": "https://schema.org", "@type": "Event", "name": "DWÓR – Zwiedzanie",
 "location": {"@type": "Place", "name": "Centrum Muzyki w Lusławicach",
   "address": {"@type": "PostalAddress", "streetAddress": "Lusławice 250", "addressLocality": "Lusławice"}}}
</script></head><body><div class="description">Zwiedzanie dworu.</div></body></html>"""


def _shop(monkeypatch, tmp_path, cards):
    calls = []

    def get(url, **kw):
        calls.append(url)
        if url.endswith("/search/repertoire"):
            return SimpleNamespace(text="".join(cards) if kw["params"]["page"] == 1 else "")
        return SimpleNamespace(text=SHOW_PAGE)
    monkeypatch.setattr(http, "get", get)
    cfg = SourceConfig(id="ticket-shop", name="Shop", type="bilety24", url=SHOP + "/szukaj")
    return list(Bilety24Source(cfg, SimpleNamespace(cache_dir=tmp_path)).fetch()), calls


def test_a_tour_takes_its_place_from_its_page(monkeypatch, tmp_path):
    evs, calls = _shop(monkeypatch, tmp_path, [
        _card("DWÓR W LUSŁAWICACH - Zwiedzanie - 2027-01-16 10:00 - Lusławice", "/inne/1155-dwor-zwiedzanie-172312?id=1"),
        _card("DWÓR W LUSŁAWICACH - Zwiedzanie - 2027-01-24 10:00 - Lusławice", "/inne/1155-dwor-zwiedzanie-172312?id=2")])
    assert [(e.location_name, e.address) for e in evs] == [("Centrum Muzyki w Lusławicach", "Lusławice 250")] * 2
    assert len([c for c in calls if "dwor" in c]) == 1  # one show, one page read (cached by its address)
    evs, calls = _shop(monkeypatch, tmp_path, [
        _card("DWÓR W LUSŁAWICACH - Zwiedzanie - 2027-01-16 10:00 - Lusławice", "/inne/1155-dwor-zwiedzanie-172312?id=1")])
    assert evs[0].address == "Lusławice 250" and not [c for c in calls if "dwor" in c]  # next build: from the cache


def test_an_end_hour_is_not_the_town(monkeypatch, tmp_path):
    evs, _ = _shop(monkeypatch, tmp_path, [_card("SLOW ART - 2027-01-09 14:00 - 16:00 - Nowy Sącz", "/inne/1-slow-art-1?id=3")])
    assert evs[0].town == "Nowy Sącz" and (evs[0].start.hour, evs[0].end.hour) == (14, 16)


def test_a_film_keeps_its_configured_cinema(monkeypatch, tmp_path):
    cfg_venues = {"1225": {"name": "Kino", "address": "ul. Długosza 3"}}
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(
        text=_card("LALKA - 2026-12-24 20:00 - Nowy Sącz", "/kino/1225-lalka-1?id=4", "Film", "Film")
        if kw.get("params", {}).get("page") == 1 else ""))
    cfg = SourceConfig(id="ticket-shop", name="Shop", type="bilety24", url=SHOP, options={"venues": cfg_venues})
    ev = next(iter(Bilety24Source(cfg, SimpleNamespace(cache_dir=tmp_path)).fetch()))
    assert ev.location_name == "Kino" and not ev.in_main


SHOP_TEXT = """<div class="description">Koncert noworoczny orkiestry.<br/>Bilety w kasie.<p><em>*******</em></p>
<p><em>Bezpieczne zakupy w sklepie. W przypadku odwołania wydarzenia, gwarantujemy automatyczny zwrot środków.</em></p>
</div><div class="zobaczwiecej2"><a>czytaj więcej o wydarzeniu</a></div>"""


def test_a_shops_furniture_is_left_out_of_the_text():
    text = images.full_text(SHOP_TEXT, ".description")
    assert text == "Koncert noworoczny orkiestry.\nBilety w kasie."


def test_a_text_that_is_only_the_shops_furniture_is_none():
    html = '<div class="description"><p><em>*******</em></p><p><em>Bezpieczne zakupy w sklepie.</em></p></div>'
    assert images.full_text(html, ".description") is None
    assert images.full_text('<div class="d"><p>czytaj więcej o wydarzeniu</p></div>', ".d") is None


# --- 3. one street and number in one town is one place, drawn venue or not -----------------------------------------

from datetime import datetime  # noqa: E402

from tarnow_events import dedup  # noqa: E402
from tarnow_events.models import TZ, Event, SourceRef  # noqa: E402


def _course(title, src, start, all_day=False, address="ul. Kochanowskiego 32", town="Tarnów", place=None):
    return Event(title=title, start=start, all_day=all_day, address=address, town=town, location_name=place,
                 source=SourceRef(src, src, f"https://{src}.example/{title.replace(' ', '-')}"))


def test_a_course_with_no_hour_joins_its_timed_twin_at_the_same_address():
    stub = _course("Kurs uprawnień SEP", "school", datetime(2027, 1, 11, tzinfo=TZ), all_day=True)
    timed = _course("Szkolenie elektryczne SEP (G1 eksploatacja)", "registry", datetime(2027, 1, 11, 13, tzinfo=TZ),
                    address="Kochanowskiego 32", place="Izba Rzemieślnicza")
    assert dedup.same_venue_day(stub, timed) and dedup.same_event(stub, timed)


def test_another_number_or_another_town_is_another_place():
    stub = _course("Kurs kroju i szycia", "school", datetime(2027, 1, 21, tzinfo=TZ), all_day=True)
    other = _course("Kurs szycia dla początkujących", "registry", datetime(2027, 1, 21, 16, tzinfo=TZ),
                    address="ul. Kochanowskiego 23")
    assert not dedup.same_venue_day(stub, other)
    elsewhere = _course("Kurs szycia dla początkujących", "registry", datetime(2027, 1, 21, 16, tzinfo=TZ),
                        town="Bochnia")
    assert not dedup.same_venue_day(stub, elsewhere)


def test_a_ticket_shops_tour_with_its_place_joins_the_organisers():
    shop = _course("DWÓR W LUSŁAWICACH - Zwiedzanie", "ticket-shop", datetime(2027, 1, 16, 10, tzinfo=TZ),
                   address="Lusławice 250", town="Lusławice", place="Centrum Muzyki w Lusławicach")
    own = _course("Zwiedzanie Dworu kompozytora", "venue", datetime(2027, 1, 16, 10, tzinfo=TZ),
                  address="Lusławice 250", town="Lusławice", place="Europejskie Centrum Muzyki")
    assert dedup.same_event(shop, own)


def test_a_title_in_capitals_shares_no_acronym():
    assert dedup._acronyms("WARSZTATY DLA DZIECI") == set() and dedup._acronyms("Koncert XV Lecia SEP") == {"SEP"}


# --- 4. a table's cells apart ---------------------------------------------------------------------------------------

from tarnow_events.htmltext import html_to_text  # noqa: E402
from tarnow_events.sources.base import clean_text  # noqa: E402

STOPS = ("<p>Zbadaj piersi w mammobusie, w grudniu:</p><table><tr><th>Miejscowość</th><th>Data</th><th>Godziny</th></tr>"
         "<tr><td>Czchów</td><td>7 grudnia</td><td>9.00–17.00</td></tr></table>")


def test_table_cells_are_apart_for_the_ai():
    text = html_to_text(STOPS, "https://gmina.example/")
    assert "Czchów | 7 grudnia | 9.00–17.00" in text.splitlines()
    assert not any(line.startswith("|") or line.endswith("|") for line in text.splitlines())


def test_table_cells_are_apart_in_a_feeds_text():
    assert "Czchów | 7 grudnia | 9.00–17.00" in clean_text(STOPS, keep_newlines=True).splitlines()
    assert clean_text("<td>Czchów</td><td>7 grudnia</td>") == "Czchów | 7 grudnia"
    assert clean_text("Bilety | Cennik") == "Bilety | Cennik"


# --- 5. an events plugin's unpadded date and time --------------------------------------------------------------------

def _ld(start, end=None):
    end_part = f',"endDate":"{end}"' if end else ""
    return (f'<script type="application/ld+json">{{"@type":"Event","name":"Okiem Na Świat","startDate":"{start}"'
            f'{end_part}}}</script>')


def test_an_unpadded_structured_time_is_read():
    assert images.stated_time(_ld("2027-1-7T18:00+1:00")) == ["18:00"]
    assert images.stated_time(_ld("2027-1-7T18:00+1:00", "2027-1-7T20:30+1:00")) == ["18:00-20:30"]
    assert images.stated_time(_ld("2027-01-07T18:00:00+01:00", "2027-01-08T01:00:00+01:00")) == ["18:00"]
    assert images.stated_time(_ld("2027-1-7T0:00+1:00")) == []


# --- 6. a calendar's holidays are no events ---------------------------------------------------------------------------

from tarnow_events.categorize import is_holiday_marker  # noqa: E402
from tarnow_events.sources.tribe import TribeSource  # noqa: E402


def _tribe_item(title, cats, day="2026-12-31"):
    return {"title": title, "start_date": f"{day} 00:00:00", "end_date": f"{day} 23:59:59", "all_day": True,
            "url": f"https://gmina.example/event/{title}/", "categories": cats}


def test_a_skipped_category_leaves_its_entries_out(monkeypatch):
    marker = [{"name": "Ważne daty", "slug": "wazne-daty"}]
    items = [_tribe_item("Sylwester 2026/2027", marker), _tribe_item("Wigilia", marker, "2026-12-24"),
             _tribe_item("Koncert noworoczny", [{"name": "Kultura", "slug": "kultura"}], "2027-01-02"),
             _tribe_item("Sylwester w GCK", marker + [{"name": "Kultura", "slug": "kultura"}])]
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(json=lambda: {"events": items}))
    cfg = SourceConfig(id="gmina", name="Gmina", type="tribe", url="https://gmina.example",
                       options={"skip_categories": ["Ważne daty"]})
    got = [e.title for e in TribeSource(cfg, SimpleNamespace(days_back=7, days_ahead=365)).fetch()]
    assert got == ["Koncert noworoczny", "Sylwester w GCK"]


def test_the_nights_name_and_years_alone_with_no_place_is_a_marker():
    assert is_holiday_marker("Sylwester 2026/2027", placed=False)
    assert is_holiday_marker("Sylwester 2026", placed=False)
    assert not is_holiday_marker("Sylwester 2026/2027", placed=True)  # a wedding house's party
    assert not is_holiday_marker("Sylwester", placed=False) and not is_holiday_marker("Sylwester na Rynku", placed=False)


# --- 7. a month or a part of the year is no day ----------------------------------------------------------------------

from tarnow_events.sources.base import month_only  # noqa: E402


def test_a_month_alone_is_no_day():
    assert month_only("2027-01-01T15:30", "Szkoła jazdy Zakliczyn – styczeń 2027 r. – Godzina 15:30")
    assert month_only("2027-01-01", "Warsztaty ruszą w pierwszej połowie 2027 roku, zapisy do 21 grudnia 2026.")
    assert month_only("2027-02-01", "Zajęcia od lutego, dwa razy w tygodniu.")


def test_a_named_first_of_the_month_stays():
    assert not month_only("2027-01-01T17:00", "Koncert noworoczny 1 stycznia o 17:00")
    assert not month_only("2027-02-01", "Start kursu: 01.02.2027")
    assert not month_only("2027-01-08", "styczeń 2027")  # another day: the AI's own reading
    assert not month_only("2027-01-01", "Konkurs plastyczny", {"category": "konkursy"})


# --- 8. a trip's departure is no daily hour --------------------------------------------------------------------------

from tarnow_events.timeinfer import session_hours  # noqa: E402


def _span(title, cats, text):
    return Event(title=title, start=datetime(2027, 5, 1, tzinfo=TZ), end=datetime(2027, 5, 2, tzinfo=TZ), all_day=True,
                 description=text, categories=cats, source=SourceRef("trips", "Trips", "https://trips.example/1"))


def test_a_trip_gets_no_usual_hour():
    text = "Wyjazd o godz. 03:00 spod katedry, powrót ok. 22:00."
    assert session_hours(_span("Broumov i Góry Stołowe", ["wycieczki"], text)) is None
    assert session_hours(_span("Pielgrzymka do Włoch", ["uroczystosci"], "Zbiórka godz. 21:00.")) is None
    assert session_hours(_span("Jarmark świąteczny", ["festiwale"], "Czynny w godz. 10:00–18:00.")) == "10:00–18:00"


# --- 9. a row the source marks uncertain ("?") -----------------------------------------------------------------------

import httpx  # noqa: E402,F811

from tarnow_events import ai as ai_module  # noqa: E402
from tarnow_events.sources import pdf_ai  # noqa: E402
from tarnow_events.sources.pdf_ai import PdfAiSource  # noqa: E402


def _plan(monkeypatch, tmp_path, options):
    class Ai:
        def extract_events_pdf(self, **kw):
            return [{"title": "Ognisko Noworoczne?", "start": "2027-01-03"}, {"title": "Rajd do Kielc", "start": "2027-05-01"}]
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(200, content=b"%PDF-1.4",
                                                                       headers={"content-type": "application/pdf"}))
    monkeypatch.setattr(pdf_ai, "gemini", lambda settings: Ai())
    cfg = SourceConfig(id="club", name="Klub", type="pdf_ai", url="https://club.example/plan.pdf", town="Tarnów",
                       options=options)
    src = PdfAiSource(cfg, SimpleNamespace(cache_dir=tmp_path))
    return [e.title for e in src.fetch()], src.skipped


def test_a_row_marked_uncertain_is_left_out_where_the_source_says_so(monkeypatch, tmp_path):
    titles, skipped = _plan(monkeypatch, tmp_path, {"skip_uncertain": True})
    assert titles == ["Rajd do Kielc"]
    # …and is on the owner's list of dropped events, not silently gone
    assert [(s["title"], s["reason"]) for s in skipped] == [("Ognisko Noworoczne?", "uncertain")]
    assert _plan(monkeypatch, tmp_path, {})[0] == ["Ognisko Noworoczne?", "Rajd do Kielc"]


def test_the_prompt_keeps_the_mark_and_names_the_non_events():
    assert "znakiem zapytania" in ai_module.PROMPT and "Lododisco" in ai_module.PROMPT
    assert "pierwszej połowie" in ai_module.PROMPT and "aż do 2 lutego" in ai_module.PROMPT
    assert "a9d894be26" in ai_module.LEGACY_PROMPT_VERSIONS and "a9d894be26" in ai_module.STALE_PROMPT_VERSIONS
    assert ai_module.PROMPT_VERSION not in ai_module.LEGACY_PROMPT_VERSIONS


# --- 15. non-events by their titles; real events no title rule drops ------------------------------------------------

from tarnow_events.categorize import is_junk  # noqa: E402


def test_real_events_the_junk_words_dropped():
    for t in ["Kulig na śniegu w Ciężkowicach", "Zabawy na śniegu dla dzieci", "Promocja najnowszej książki Jana Nowaka",
              "Promocja antologii poezji tarnowskiej", "Wielka wyprzedaż garażowa na Burku",
              "Rabatka pełna kwiatów – warsztaty", "Nabór do chóru – przesłuchania", "Przegląd kolęd – nabór zgłoszeń",
              "Dyżur Świętego Mikołaja w Galerii", "Wypadek przy pracy – komedia", "Godziny otwarcia szopki w Katedrze"]:
        assert not is_junk(t), t


def test_non_events_by_their_titles():
    for t in ["Kompleks basenów MOSiR Dębica - harmonogram", "Lodowisko MOSiR Dębica - harmonogram",
              "Harmonogram pracy pływalni w ferie", "Nieodpłatne pomiary termowizyjne budynków mieszkalnych",
              "Konsultacje online programu Galerii Sztuki", "Przygotuj się na śnieg", "Voucher koncertowy 2027",
              "Promocja na koncert -20%", "Dyżur radnego", "Wybory do Młodzieżowej Rady Gminy"]:
        assert is_junk(t), t


# --- 10. "aż do <day>" is the end of something running ---------------------------------------------------------------

from tarnow_events.sources.base import apply_stated_end, stated_end  # noqa: E402

XMAS = datetime(2026, 12, 24, tzinfo=TZ)


def test_until_a_day_is_the_end():
    text = ("Rozświetloną posesję w Łęgu Tarnowskim będzie można podziwiać od wigilijnego wieczoru aż do 2 lutego. "
            "To już dziesiąta edycja.")
    assert stated_end(text, XMAS) == datetime(2027, 2, 2, tzinfo=TZ)
    assert stated_end("Wystawę można oglądać do 6 stycznia.", XMAS) == datetime(2027, 1, 6, tzinfo=TZ)
    ev = Event(title="Świąteczna iluminacja", start=XMAS, all_day=True, description=text,
               source=SourceRef("radio", "Radio", "https://radio.example/1"))
    assert apply_stated_end(ev, text) and ev.end == datetime(2027, 2, 2, tzinfo=TZ)


def test_a_deadline_or_a_far_day_is_no_end():
    assert stated_end("Zapisy do 21 grudnia 2026, warsztaty potrwają dwa dni.", datetime(2026, 12, 10, tzinfo=TZ)) is None
    assert stated_end("Bilety do kupienia do 20 grudnia.", datetime(2026, 12, 10, tzinfo=TZ)) is None
    assert stated_end("Koncert w sobotę, do 2 lutego trwa zbiórka.", XMAS) is not None  # a sentence about running
    assert stated_end("Wystawa czynna do 30 listopada.", XMAS) is None  # before the start: another year's
    timed = Event(title="Jarmark", start=datetime(2026, 12, 18, 10, tzinfo=TZ), end=datetime(2026, 12, 18, 18, tzinfo=TZ),
                  source=SourceRef("x", "X", "https://x.example/"))
    assert not apply_stated_end(timed, "Jarmark czynny aż do 20 grudnia.")  # an end of its own stays


def test_an_occasion_with_an_hour_keeps_no_end():
    vernissage = Event(title="Wernisaż", start=datetime(2026, 12, 18, 18, tzinfo=TZ), all_day=False,
                       source=SourceRef("x", "X", "https://x.example/"))
    assert not apply_stated_end(vernissage, "Wystawę można oglądać aż do 6 stycznia.") and vernissage.end is None


# --- 11. a place with a name and no town: the town its title names --------------------------------------------------

from tarnow_events.pipeline import town_from_text  # noqa: E402


def test_a_named_place_without_a_town_takes_the_titles_town():
    ev = Event(title="Kurs kategoria A i B w Bochni", start=datetime(2027, 1, 5, 15, tzinfo=TZ), location_name="Szkoła jazdy Bochnia",
               source=SourceRef("school", "School", "https://school.example/"))
    town_from_text(ev)
    assert ev.town == "Bochnia"
    kept = Event(title="Kurs w Bochni", start=datetime(2027, 1, 5, tzinfo=TZ), town="Tarnów",
                 source=SourceRef("school", "School", "https://school.example/"))
    town_from_text(kept)
    assert kept.town == "Tarnów"


# --- 12. the feed item's link over the AI's front page or listing -----------------------------------------------------

from tarnow_events.config import Settings  # noqa: E402
from tarnow_events.sources.rss import RssSource  # noqa: E402

COUNTY = "https://county.example/"
SESSION = COUNTY + "aktualnosci/xxxiv-sesja-rady-powiatu"


def _rss(url=COUNTY + "feed/"):
    return RssSource(SourceConfig(id="county", name="County", type="rss", url=url), Settings.from_env())


def test_a_one_page_batchs_event_links_that_page():
    item = {"title": "XXXIV. Sesja Rady Powiatu", "url": COUNTY, "_links": {SESSION}}
    assert _rss()._article_url(item, []) == SESSION  # not stored (a proxied site's), still the batch's page
    listing = "https://diocese.example/wydarzenia"
    workshop = "https://forms.diocese.example/wydarzenia/w/131"
    item = {"title": "Kolędowanie w Efezie", "url": listing, "_links": {workshop}}
    assert _rss(listing)._article_url(item, [("Warsztaty muzyczne", workshop, "kolędowaniem", 0.0)]) == workshop


def test_an_articles_link_to_its_front_page_is_not_the_events_own():
    src = _rss()
    src._links = {SESSION: [["Rada Powiatu", COUNTY], ["Porządek obrad", SESSION + "/porzadek"]]}
    assert src._own_page({"title": "Sesja Rady Powiatu"}, SESSION) is None


# --- 14. no tracking in links -----------------------------------------------------------------------------------------

from tarnow_events.sources.base import Source, untrack, untrack_text  # noqa: E402


def test_tracking_parameters_and_google_redirects_go():
    assert untrack("https://news.example/a/?utm_source=rss&utm_medium=rss&utm_campaign=a") == "https://news.example/a/"
    assert untrack("https://radio.example/r/1?fbclid=IwZXh0bgNhZW0CMTAAAR&id=5") == "https://radio.example/r/1?id=5"
    assert untrack("https://www.google.com/url?q=https://shop.example/e/1%3Fx%3D2&sa=D&usg=AOv") == "https://shop.example/e/1?x=2"
    assert untrack("https://site.example/p?id=3") == "https://site.example/p?id=3"
    text = "Recenzja: [Radio](https://radio.example/r/1?fbclid=IwZX) i https://b.example/x?gclid=1."
    assert untrack_text(text) == "Recenzja: [Radio](https://radio.example/r/1) i https://b.example/x."


def test_an_events_source_link_and_a_pages_links_are_untracked():
    src = Source(SourceConfig(id="news", name="News", type="rss", url="https://news.example/feed/"), SimpleNamespace())
    assert src.readable_url("https://news.example/a/?utm_source=rss") == "https://news.example/a/"
    page = '<div class="t"><p>Recenzje: <a href="https://radio.example/r/1?fbclid=IwZX">Radio Kraków</a></p></div>'
    assert images.full_text(page, ".t") == "Recenzje: [Radio Kraków](https://radio.example/r/1)"


# --- 13. a theatre schedule's cast, hall and running time ------------------------------------------------------------

import json  # noqa: E402

from tarnow_events.sources.embedded_json import EmbeddedJsonSource  # noqa: E402

PLAY = {"title": "Prawda", "duration": "1h 25'", "start": "2026-12-30T18:00:00+00:00", "end": "2026-12-30T19:25:00+00:00",
        "excerpt": "<p>Błyskotliwa i pełna ironii opowieść o miłości &#8230;</p>",
        "permalink": "https://theatre.example/class/prawda/",
        "terms": {"wcs_room": [{"slug": "duza-scena", "name": "Duża Scena"}],
                  "wcs_instructor": [{"name": "Angelika Smyrgała"}, {"name": "Olga Wojtkowiak"}]}}


def test_the_schedules_cast_hall_and_running_time_follow_the_text(monkeypatch):
    monkeypatch.setattr(http, "get", lambda url, **kw: SimpleNamespace(text=json.dumps([PLAY], ensure_ascii=False)))
    extras = {"Obsada": "terms.wcs_instructor[].name", "Scena": "terms.wcs_room[].name", "Czas trwania": "duration",
              "Reżyseria": "terms.wcs_director[].name"}
    cfg = SourceConfig(id="theatre", name="Teatr", type="embedded_json", url="https://theatre.example/json",
                       options={"naive_local": True, "extra_keys": extras})
    ev = next(iter(EmbeddedJsonSource(cfg, SimpleNamespace()).fetch()))
    assert ev.description.endswith("o miłości …\n\nObsada: Angelika Smyrgała, Olga Wojtkowiak\nScena: Duża Scena\n"
                                   "Czas trwania: 1h 25'")
    assert ev.start.hour == 18


# --- 16. a profile's copied events at a town alone -------------------------------------------------------------------

from tarnow_events.sources.facebook import event_spam, host_card  # noqa: E402

CARD = ('<span>Poznaj organizatora</span><span>Jan Kowalski</span><div><span dir="auto">400 minionych wydarzeń '
        '<span>&nbsp;</span></span><span> · </span><span>Profil · Twórca cyfrowy</span></div>')
CLUB = ('<span>Alfa Club Tarnów</span><div><span dir="auto">1289 minionych wydarzeń <span>&nbsp;</span></span>'
        '<span> · </span><span>Strona · Klub taneczny i nocny</span></div>')


def _fb(**kw):
    return {"title": "Jesy Nelson - Święta W Nas", "place": "Tarnów", "address": None, "town": "Tarnów",
            "description": None, "page_owned": False, **kw}


def test_the_hosts_card_gives_its_past_events_and_kind():
    assert host_card(CARD) == {"host_past": 400, "host_kind": "profile"}
    assert host_card(CLUB) == {"host_past": 1289, "host_kind": "page"}
    assert host_card("<html>no card</html>") == {}


def test_a_profiles_hundreds_of_events_at_a_town_alone_are_left_out():
    assert event_spam(_fb(**host_card(CARD)))
    assert not event_spam(_fb(**host_card(CARD), place="Klub Muzyczny", address="Wałowa 26"))  # a real place
    assert not event_spam(_fb(**host_card(CLUB)))  # a Page: a club's own nights
    assert not event_spam(_fb(host_past=12, host_kind="profile"))


def test_without_the_card_the_event_itself_tells():
    assert event_spam(_fb())  # a profile's event, at a town, no text of its own
    assert not event_spam(_fb(page_owned=True))
    assert not event_spam(_fb(description="Zapraszamy na wieczór kolęd przy choince na rynku, z gorącą herbatą i "
                                          "pierniczkami dla wszystkich dzieci i ich rodziców."))
