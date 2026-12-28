"""The lead's review of the 21.12b work on the last build's snapshot: a feed's tracked links and the hour most
sources agree on."""

import json
import time
from datetime import datetime, timedelta

from tarnow_events import images
from tarnow_events.dedup import merge
from tarnow_events.models import TZ, Event, SourceRef


def test_a_page_read_under_its_tracked_address_still_gives_its_picture(tmp_path, monkeypatch):
    # The pipeline strips "?utm_source=rss…" from a feed's links; the pages were read and cached under the tracked
    # address, so two trips lost their posters until their pages were read again.
    tracked = "https://club.example/2026/10/trip/?utm_source=rss&utm_medium=rss&utm_campaign=trip"
    page = "https://club.example/2026/10/trip/"
    (tmp_path / "images.json").write_text(json.dumps({tracked: {
        "i": "https://club.example/uploads/trip.jpg", "t": time.time(), "k": [], "pv": 6, "h": [], "n": "Trip"}}))
    monkeypatch.setattr(images.http, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no network")))
    ev = Event(title="Trip", start=datetime(2027, 8, 27, tzinfo=TZ), all_day=True, tickets="x",
               source=SourceRef("club", "Club", page))
    images.enrich_images([ev], tmp_path, set())
    assert ev.image == "https://club.example/uploads/trip.jpg"
    assert page in json.loads((tmp_path / "images.json").read_text())


def _show(source: str, hour: int) -> Event:
    start = datetime(2027, 10, 16, hour, tzinfo=TZ)
    return Event(title="Musical", start=start, end=start + timedelta(hours=3), source=SourceRef(source, source,
                 f"https://{source}.example/musical"))


def test_the_hour_three_sources_agree_on_beats_a_venue_alone():
    # The venue's page says 18:00 (its time zone set wrong); three ticket shops say 19:00.
    ev = merge([_show("venue", 18), _show("shop-a", 19), _show("shop-b", 19), _show("shop-c", 19)])
    assert ev.start.hour == 19 and ev.end.hour == 22 and ev.source.source_id == "venue"


def test_one_other_source_does_not_move_the_first_ones_hour():
    assert merge([_show("venue", 18), _show("shop-a", 19)]).start.hour == 18
    assert merge([_show("venue", 18), _show("shop-a", 19), _show("shop-b", 19)]).start.hour == 18  # doors or start?
    assert merge([_show("venue", 18), _show("shop-a", 18), _show("shop-b", 19), _show("shop-c", 19)]).start.hour == 18


def test_two_courses_at_one_centre_on_one_day_share_only_the_word_course():
    # The training centre's car-painting course (no hour) joined its medical-registrar course (15:30) on "kurs" alone.
    from tarnow_events import dedup

    def course(title, hour=None, src="school"):
        start = datetime(2027, 1, 18, hour or 0, 30 if hour else 0, tzinfo=TZ)
        return Event(title=title, start=start, all_day=hour is None, address="ul. Kochanowskiego 32", town="Tarnów",
                     source=SourceRef(src, src, f"https://{src}.example/{title.replace(' ', '-')}"))
    assert not dedup.same_venue_day(course("Kurs lakiernika samochodowego"), course("Kurs rejestratorki medycznej", 15))
    assert dedup.same_venue_day(course("Kurs rejestratorki medycznej"), course("Rejestratorka medyczna", 8, "registry"))


def test_an_exhibition_of_a_month_is_on_all_month_not_left_out():
    from tarnow_events.sources.base import month_only, month_span
    gallery = {"title": 'RED GALLERY - odsłona grudniowa: Natalia Radysiuk - "Brzemię"', "start": "2026-12-01"}
    text = "Grudniowa odsłona RED GALLERY: prace Natalii Radysiuk."
    assert month_only(gallery["start"], text, gallery)  # no day in the text…
    assert month_span(gallery["start"], text, gallery) == ("2026-12-01", "2026-12-31")  # …but it is on all December
    # a workshop with a month alone stays out, and so does an exhibition with no month named
    assert month_span("2027-01-01", "Warsztaty szycia w styczniu", {"title": "Warsztaty szycia w MDK"}) is None
    assert month_span("2027-01-01", "w pierwszej połowie 2027", {"title": "Wystawa prac uczniów"}) is None
    # the end the text gives wins over the month's last day
    assert month_span("2027-02-01", "luty i marzec", {"title": "Wystawa zimowa", "end": "2027-03-15"}) == \
        ("2027-02-01", "2027-03-15")


def test_the_source_keeps_the_exhibition_and_leaves_the_workshop_out():
    from types import SimpleNamespace
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.base import Source

    src = Source(SourceConfig(id="gallery", name="Gallery", type="html_ai", url="https://gallery.example/"),
                 SimpleNamespace(cache_dir=None))
    show = {"title": "RED GALLERY - odsłona grudniowa", "start": "2026-12-01"}
    assert not src.month_left_out(show, "Grudniowa odsłona galerii.")
    assert (show["start"], show["end"]) == ("2026-12-01", "2026-12-31") and not src.skipped
    assert src.month_left_out({"title": "Warsztaty szycia", "start": "2027-01-01"}, "w styczniu")
    assert [s["reason"] for s in src.skipped] == ["month_only"]


# ---- places put far away by a namesake (owner's review of the dropped list, 21.12.2026) ----

def test_the_geocoder_takes_the_nearest_namesake_and_asks_an_old_far_answer_once_more(tmp_path, monkeypatch):
    import httpx

    from tarnow_events import geo
    near, far = (49.93, 20.93), (53.5, 14.6)  # a village by Tarnów and its namesake by Szczecin
    calls = []

    def fake_get(url, params=None, **kw):
        calls.append(params["q"])
        hits = [{"lat": str(far[0]), "lon": str(far[1])}, {"lat": str(near[0]), "lon": str(near[1])}]
        return httpx.Response(200, json=hits, request=httpx.Request("GET", url))
    monkeypatch.setattr(geo.httpx, "get", fake_get)
    monkeypatch.setattr(geo.time, "sleep", lambda s: None)
    g = geo.Geocoder(tmp_path)
    g.db.execute("INSERT INTO geo VALUES (?, ?)", ("Olszyny, Polska", json.dumps(list(far))))  # an earlier answer
    assert g.query("Olszyny, Polska") == near and calls == ["Olszyny, Polska"]
    assert g.query("Olszyny, Polska") == near and len(calls) == 1  # asked once, kept
    g.db.execute("INSERT INTO geo VALUES (?, ?)", ("Rynek, Bochnia", json.dumps([49.969, 20.430])))
    assert g.query("Rynek, Bochnia") == (49.969, 20.430) and len(calls) == 1  # a near answer is not asked again


def test_a_capital_is_not_its_hamlet_namesake():
    from tarnow_events.geo import nearest_hit
    hamlet, capital = (49.72, 21.05), (52.23, 21.01)
    assert nearest_hit("Warszawa, Polska", [hamlet, capital], [0.133, 0.8]) == capital
    villages = [(49.6, 20.4), (49.93, 20.93)]  # two villages of one name, as likely: the nearer
    assert nearest_hit("Jurków, Polska", villages, [0.319, 0.286]) == (49.93, 20.93)


def test_an_answer_far_from_the_town_the_query_names_is_that_town():
    from tarnow_events.geo import KNOWN_TOWNS, nearest_hit
    assert nearest_hit("ul. Józefa Bema, Tarnów", [(50.6, 21.9)]) == KNOWN_TOWNS["tarnow"]
    assert nearest_hit("ul. Józefa Bema, Tarnów", [(50.02, 20.99)]) == (50.02, 20.99)


def test_a_pin_abroad_or_far_from_its_own_near_address_gives_way():
    from tarnow_events.config import SourceConfig
    from tarnow_events.pipeline import locate

    class Geo:
        def town(self, town):
            return (50.0121, 20.9858) if town == "Tarnów" else None

        def query(self, q):
            return (50.02, 20.99) if "Bema" in q else None
    cfg = SourceConfig(id="city", name="City", type="tribe", url="https://city.example", town="Tarnów")
    market = Event(title="Bazar", start=datetime(2026, 12, 20, 9, tzinfo=TZ), address="ul. Józefa Bema", town="Tarnów",
                   lat=50.6, lon=21.9, source=SourceRef("city", "City", "https://city.example/bazar"))
    assert locate(market, cfg, Geo(), 50) < 5
    bonfire = Event(title="Tannenbaumfeuer in Tarnow", start=datetime(2027, 1, 9, 14, tzinfo=TZ), town="Tarnów",
                    lat=53.67, lon=12.6, source=SourceRef("city", "City", "https://city.example/ogien"))
    assert locate(bonfire, cfg, Geo(), 50) < 5


def test_a_ticket_shops_show_of_a_play_takes_the_theatres_poster_and_spelling():
    from tarnow_events.dedup import share_productions

    def show(title, day, src, image, place):
        return Event(title=title, start=datetime(2027, 3, day, 11, tzinfo=TZ), town="Tarnów", location_name=place,
                     image=image, source=SourceRef(src, src, f"https://{src}.example/{day}"))
    theatre = [show("Księga lasu", d, "theatre", "https://theatre.example/plakat.jpg", "Teatr im. Ludwika Solskiego")
               for d in (4, 5)]
    shop = show("KSIĘGA LASU", 6, "shop", "https://shop.example/thumb_306x205.jpg", "Teatr im. L. Solskiego")
    elsewhere = show("Księga lasu", 7, "shop", "https://shop.example/other.jpg", "Dom Kultury Mościce")
    assert share_productions([*theatre, shop, elsewhere]) >= 1
    assert shop.title == "Księga lasu" and "https://theatre.example/plakat.jpg" in shop.images
    assert "https://theatre.example/plakat.jpg" not in elsewhere.images  # another hall: another production
    generic = [show("Koncert", 8, "a", "https://a.example/1.jpg", "Hala"), show("Koncert", 9, "b", "https://b.example/2.jpg", "Hala")]
    assert share_productions(generic) == 0


def test_the_owners_events_are_no_junk():
    from tarnow_events.categorize import is_junk
    for t in ["Nieodpłatne pomiary termowizyjne budynków mieszkalnych", "Samochodowa Wyprzedaż z Bagażników",
              "Akcja charytatywna: Oddaj stary telefon – podaruj pomoc"]:
        assert not is_junk(t), t
    assert is_junk("Wielka wyprzedaż -50% w galerii")
    for t in ["Zbiórka butelek dla Nikoli", "Akcja charytatywna - zbieramy butelki dla Nikoli w Lipinkach",
              "Butelkowa akcja dla Nikoli Woźniak", "Zbiórka odzieży dla Nikolki"]:
        assert not is_junk(t), t  # collections with their days are events


def test_a_thumbnail_folder_points_at_the_upload():
    from tarnow_events.mirror import unsized
    assert unsized("https://county.example/media/assets/News/thumbnail/badanie-kamera-jpg.jpg") == \
        "https://county.example/media/assets/News/badanie-kamera-jpg.jpg"
    assert unsized("https://site.example/thumbnails/2026/x.jpg") is None  # a folder of the upload's path, not beside it


def test_a_placeless_events_poster_gives_its_town(tmp_path, monkeypatch):
    from tarnow_events import poster_place

    class Ai:
        enabled, cache_dir = True, tmp_path

        def __init__(self, answer):
            self.answer, self.asked = answer, 0

        def budget_left(self):
            return True

        def read_place(self, **kw):
            self.asked += 1
            return self.answer
    monkeypatch.setattr(poster_place, "_picture", lambda url, store, base: b"webp")
    now = datetime(2026, 12, 21, 12, tzinfo=TZ)

    def carols():
        return Event(title="Gminne Kolędowanie – Trzciana", start=datetime(2026, 12, 27, 17, tzinfo=TZ),
                     image="https://radio.example/plakat.jpg", source=SourceRef("radio", "Radio", "https://radio.example/e"))
    ai = Ai({"place": "Kościół parafialny", "address": "", "town": "Trzciana"})
    found = poster_place.PosterPlaces(ai, tmp_path, now)
    ev = carols()
    assert found.place(ev) and ev.town == "Trzciana" and ev.location_name == "Kościół parafialny"
    found.save()
    again = poster_place.PosterPlaces(ai, tmp_path, now)
    assert again.place(carols()) and ai.asked == 1  # the poster is read once
    online = poster_place.PosterPlaces(Ai({"place": "online", "address": "", "town": ""}), tmp_path / "x", now)
    assert not online.place(Event(title="Webinar", start=datetime(2026, 12, 28, tzinfo=TZ), image="https://o.example/p.jpg",
                                  source=SourceRef("o", "O", "https://o.example")))


def test_online_or_far_city_is_not_no_place():
    from tarnow_events.pipeline import placeless_reason

    def ev(title, desc=""):
        return Event(title=title, start=datetime(2026, 12, 18, 19, tzinfo=TZ), description=desc,
                     source=SourceRef("p", "P", "https://p.example"))
    assert placeless_reason(ev("Szkoła Human Design – webinar")) == "elsewhere"
    assert placeless_reason(ev("Koncert w ramach Pomorski Jazz", "Klub Żak w Gdańsku, ul. Grunwaldzka 195")) == "elsewhere"
    assert placeless_reason(ev("Jasełka Bożonarodzeniowe")) == "no_location"


def test_report_ids_to_copy():
    from tarnow_events import quality
    now = datetime(2026, 12, 21, 18, 7, tzinfo=TZ)
    events = [{"uid": "a", "title": "Księga lasu", "start": "2026-12-28T11:00:00+01:00", "end": None, "all_day": False,
               "categories": ["teatr"], "description": "", "image": None, "images": [], "sources": [
                   {"source_id": "theatre", "url": "https://t.example/a"}]}]
    dropped = {"generated_at": now.isoformat(), "items": [
        {"title": "Jasełka", "start": "2027-01-10T18:00:00+01:00", "source": "radio", "reason": "no_location"},
        {"title": "Webinar", "start": "2026-12-18T10:00:00+01:00", "source": "portal", "reason": "elsewhere"}]}
    report, _ = quality.build(events, now, quality.Pictures(None), dropped=dropped)
    assert report["worst"][0]["id"] == "2112-1807-W1"
    assert [i["id"] for i in report["dropped"]["items"]] == ["2112-1807-D1", "2112-1807-D2"]
    md = quality.markdown(report)
    assert "| `2112-1807-D2` |" in md and "Online or in a far city" in md


def test_club_nights_over_christmas_stay_apart():
    from tarnow_events.dedup import merge_spans

    def night(title, day, src):
        start = datetime(2026, 12, day, 21, tzinfo=TZ)
        return Event(title=title, start=start, end=start + timedelta(hours=7), town="Tarnów", lat=50.0121, lon=20.9858,
                     source=SourceRef(src, src, f"https://{src}.example/{day}"))
    nights = [night("XMAS EVENT — Drugi Dzień Świąt", 26, "club-a"), night("GÓRALSKA NOC DISCO POLO 1. DZIEŃ ŚWIĄT", 25, "club-a"),
              night("ŚWIĄTECZNY RESET (1 DZIEŃ ŚWIĄT)", 25, "club-b"), night("XMAS RELOADED: SANTA SAYS PARTY - WIGILIA", 24, "club-b"),
              night("VERY MARRY CHRISTMAS PARTY", 24, "club-c")]
    out = merge_spans(nights)
    assert len(out) == 5 and sorted(e.start.day for e in out) == [24, 24, 25, 25, 26]


def test_one_article_read_twice_is_one_event():
    from tarnow_events.dedup import same_event
    article = "https://mall.example/aktualnosci/kolejny-raz-gramy-razem-z-wielka-orkiestra-swiatecznej-pomocy/"

    def final(title, url=article, venue="mall"):
        return Event(title=title, start=datetime(2027, 1, 31, tzinfo=TZ), all_day=True, venue=venue, town="Tarnów",
                     source=SourceRef("mall", "Mall", url))
    assert same_event(final("35. Finał WOŚP w Gemini Park Tarnów"), final("35. Finał Wielkiej Orkiestry Świątecznej Pomocy"))
    listing = "https://mall.example/wydarzenia"
    assert not same_event(final("Finał konkursu plastycznego", listing), final("Finał turnieju szachowego", listing))
    from tarnow_events.dedup import same_article_twice
    assert not same_article_twice(final("Finał WOŚP w galerii"), final("Finał turnieju w hali", venue="hall"))


def test_a_course_retitled_by_the_ai_is_not_reported_gone():
    from tarnow_events.compare import compare
    now = datetime(2026, 12, 21, 22, tzinfo=TZ)

    def course(uid, title, url):
        return {"uid": uid, "title": title, "start": "2027-01-02T17:30:00+01:00", "end": None, "in_main": True,
                "description": "", "categories": ["kursy"], "sources": [{"source_id": "school", "url": url}]}
    old = [course("a", "Weekendowy kurs tańca dla dorosłych (I stopień)", "https://school.example/")]
    new = [course("b", "Weekendowy dla dorosłych - I stopień", "https://school.example/kurs-weekendowy.html")]
    assert compare(old, new, now)["lost"] == []


def test_a_source_that_leads_fewer_events_but_stays_is_not_worse():
    from tarnow_events import quality
    now = datetime(2026, 12, 21, 22, tzinfo=TZ)

    def concert(n, first):
        others = [s for s in ("shop-a", "shop-b") if s != first]
        return {"uid": f"u{n}", "title": f"Koncert {n}", "start": f"2027-01-{n:02d}T19:00:00+01:00", "end": None,
                "all_day": False, "categories": ["koncerty"], "description": "x" * 300, "image": None, "images": [],
                "sources": [{"source_id": s, "url": f"https://{s}.example/{n}"} for s in (first, *others)]}
    before, _ = quality.build([concert(n, "shop-a") for n in range(1, 13)], now, quality.Pictures(None))
    after, _ = quality.build([concert(n, "shop-b") for n in range(1, 13)], now, quality.Pictures(None), previous=before)
    assert "shop-a" not in (after["changes"].get("sources_worse") or {})


def test_one_parish_notice_read_twice_is_one_mass():
    # Parafia Mościce's Sunday notices gave two entries for one mass: both "Kościół NMP Królowej Polski w
    # Tarnowie-Mościcach" at 10:00 on 27.12, one with its address, one at the town's centre (23.12.2026).
    from tarnow_events.dedup import same_event
    notices = "https://www.parafiamoscice.pl/iv-niedziela-adwentu-20-12-2026-r/"
    church = "Kościół NMP Królowej Polski w Tarnowie-Mościcach"

    def mass(title, desc, hour=10, address=None, lat=50.0121, lon=20.9858):
        return Event(title=title, start=datetime(2026, 12, 27, hour, tzinfo=TZ), location_name=church, address=address,
                     town="Tarnów", lat=lat, lon=lon, description=desc, source=SourceRef("parafia", "Parafia", notices))
    a = mass("Msza św. w intencji małżeństw jubilatów", "W intencji par świętujących 25-lecie, 50-lecie i 60-lecie ślubu.",
             address="ul. Zbylitowska 5", lat=50.0095017, lon=20.9196081)
    b = mass("Msza św. z okazji 25-lecia, 50-lecia i 60-lecia ślubu",
             "Msza w intencji małżeństw świętujących jubileusz. Zapraszamy Czcigodnych Jubilatów.")
    assert same_event(a, b)
    # The same notices' mass at another hour is another mass.
    assert not same_event(a, mass("Msza św. dla dzieci", "Msza z udziałem dzieci.", hour=12))
