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

SHOP = "https://www.bilety24.pl"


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
    own = _course("Zwiedzanie Dworu Elżbiety i Krzysztofa Pendereckich", "venue", datetime(2027, 1, 16, 10, tzinfo=TZ),
                  address="Lusławice 250", town="Lusławice", place="Europejskie Centrum Muzyki")
    assert dedup.same_event(shop, own)


def test_a_title_in_capitals_shares_no_acronym():
    assert dedup._acronyms("WARSZTATY DLA DZIECI") == set() and dedup._acronyms("Koncert XV Lecia SEP") == {"SEP"}
