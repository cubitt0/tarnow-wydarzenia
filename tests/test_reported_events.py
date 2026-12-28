"""Cases reported on the live site (December 2026): duplicate links, wrong merges, dead pages, round-ups."""

from datetime import datetime

from tarnow_events.config import Settings, SourceConfig
from tarnow_events.dedup import deduplicate
from tarnow_events.images import drop_dead_links
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.halo_events import HaloEventsSource
from tarnow_events.sources.rss import RssSource, article_links
from tarnow_events.tickets import drop_promo_price, infer_free


def ev(title, start, src, url, prio=50, all_day=False, lat=None, lon=None, town="Tarnów"):
    return Event(title=title, start=start, all_day=all_day, town=town, lat=lat, lon=lon, priority=prio,
                 source=SourceRef(src, src.upper(), url))


D5 = datetime(2026, 12, 5, 16, 0, tzinfo=TZ)
D6 = datetime(2026, 12, 6, 0, 0, tzinfo=TZ)


def test_facebook_event_linked_by_slug_and_by_id_is_one_link():
    fb_long = ("https://www.facebook.com/events/ulica-gumniska-28-33-100-tarn%C3%B3w-polska/"
               "gala-jubileuszowa-60-lecia-sekcji-judo/1742120520205833/")
    a = ev("60-lecie sekcji judo Pałacu Młodzieży w Tarnowie", D5, "it", "https://www.it.tarnow.pl/wydarzenie/judo/", 60)
    a.sources = [a.source, SourceRef("it", "Facebook", fb_long)]
    b = ev("Gala jubileuszowa 60-lecia sekcji judo", D5, "facebook", "https://www.facebook.com/events/1742120520205833/")
    out = deduplicate([a, b], {})
    assert len(out) == 1
    fb = [r.url for r in out[0].all_sources() if "facebook" in r.url]
    assert fb == ["https://www.facebook.com/events/1742120520205833/"]


def test_two_malls_offers_on_the_same_day_stay_apart():
    # Gemini Park's Grycan offer and Tarnovia's Multikino screenings: both "Mikołajki", 4 km apart.
    a = ev("GRYCAN: słodkie Mikołajki", D6, "gemini-park", "https://tarnow.geminipark.pl/grycan/", all_day=True,
           lat=50.03025, lon=21.00238)
    b = ev("MULTIKINO: Mikołajki pełne magii", D6, "galeria-tarnovia", "https://galeria-tarnovia.com/multikino/",
           all_day=True, lat=50.00085, lon=20.95737)
    assert len(deduplicate([a, b], {})) == 2


def test_round_up_copy_merges_with_the_events_own_page_and_its_date():
    page = "https://www.halogorlice.info/wydarzenie/5466,mecz-siatkowki-gkps-gorlice-sparta-krakow"
    digest = ev("Mecz siatkówki GKPS Gorlice-Sparta Kraków", D6, "halogorlice", page, prio=30, all_day=True, town="Gorlice")
    own = ev("Mecz siatkówki GKPS Gorlice-Sparta Kraków", D5.replace(hour=18), "halogorlice-wydarzenia", page, prio=40,
             town="Gorlice")
    # Another event the round-up listed on its article (no page of its own) stays.
    other = ev("Zlot Ciężarówek Polska Południe", D6, "halogorlice", "https://www.halogorlice.info/artykul/32823",
               prio=30, all_day=True, town="Biecz")
    out = deduplicate([digest, own, other], {})
    assert len(out) == 2
    match = next(e for e in out if "GKPS" in e.title)
    assert match.start == D5.replace(hour=18) and not match.all_day


def test_round_up_events_link_the_pages_it_links():
    html = ('<p>Sobota</p><ul><li><a href="https://www.halogorlice.info/wydarzenie/5466,mecz">'
            '<strong>Mecz siatkówki GKPS Gorlice-Sparta Kraków | zapowiedzi wydarzeń - halogorlice.info</strong></a></li>'
            '<li><a href="https://www.halogorlice.info/wydarzenie/5455,pierniki">Świąteczne warsztaty piernikowe w Wapiennem'
            ' | zapowiedzi wydarzeń - halogorlice.info</a></li></ul><a href="/artykul/1">Czytaj</a>')
    article = "https://www.halogorlice.info/artykul/32823,halo-tu-weekend"
    links = article_links(html, article)
    assert links[0] == ["Mecz siatkówki GKPS Gorlice-Sparta Kraków", "https://www.halogorlice.info/wydarzenie/5466,mecz"]
    src = RssSource(SourceConfig(id="h", name="H", type="rss", url="https://www.halogorlice.info/rss/articles/pl"),
                    Settings.from_env())
    src._links = {article: links}
    assert src._own_page({"title": "Świąteczne warsztaty piernikowe"}, article).endswith("5455,pierniki")
    assert src._own_page({"title": "Zlot Ciężarówek Polska Południe"}, article) is None


HALO_PAGE = """<html><head><meta property="og:image" content="https://static2.halogorlice.info/data/events/mecz.jpg">
</head><body><h1 class="event-title">Mecz siatkówki GKPS Gorlice-Sparta Kraków | zapowiedzi wydarzeń - halogorlice.info</h1>
<div class="d-flex event-categories"><span class="category_name">Sport</span></div>
<div class="text-break event-content"><p>&nbsp;</p><p>GKPS Gorlice zaprasza na mecz siatkówki.</p>
<p><strong>Mecz siatkówki GKPS Gorlice-Sparta Kraków</strong></p><p>gdzie: <strong>hala sportowa OSiR w Gorlicach</strong></p>
<p>kiedy: <strong>5 grudnia 2026 (sobota)</strong></p><p>godz: <strong>18</strong></p></div>
<div class="event-location"><span class="event-address"></span><span class="event-city">Gorlice, małopolskie</span></div>
<div class="event-date-start"><div><small>Rozpoczęcie:</small> 05.12.2026 18:00 </div></div>
</body></html>"""


def test_portal_event_page_is_read_without_ai():
    src = HaloEventsSource(SourceConfig(id="hw", name="HW", type="halo_events", url="https://www.halogorlice.info/rss/events/pl"),
                           Settings.from_env())
    e = src.parse(HALO_PAGE, "https://www.halogorlice.info/wydarzenie/5466,mecz")
    assert e.title == "Mecz siatkówki GKPS Gorlice-Sparta Kraków"
    assert e.start == datetime(2026, 12, 5, 18, 0, tzinfo=TZ) and not e.all_day
    assert (e.location_name, e.town) == ("hala sportowa OSiR w Gorlicach", "Gorlice")
    assert e.image == "https://static2.halogorlice.info/data/events/mecz.jpg"
    assert e.description == "GKPS Gorlice zaprasza na mecz siatkówki."
    assert e.categories == ["sport"]
    # "Gdzie i jak?" is a heading, not the place.
    e = src.parse(HALO_PAGE.replace("gdzie: <strong>hala sportowa OSiR w Gorlicach</strong>", "Gdzie i jak? Zbieramy"),
                  "https://www.halogorlice.info/wydarzenie/1,x")
    assert e.location_name is None


def test_portal_event_takes_the_whole_poster_not_the_og_crop():
    # og:image is the portal's 16:9 crop: Bobowa's portrait poster lost its top and bottom (20.12.2026).
    src = HaloEventsSource(SourceConfig(id="hw", name="HW", type="halo_events", url="https://www.halogorlice.info/rss/events/pl"),
                           Settings.from_env())
    d = "https://static2.halogorlice.info/data/events/"
    page = (HALO_PAGE.replace(f"{d}mecz.jpg", f"{d}xga-16x9-mecz-halogorlice-info-17.jpg")
            .replace("<body>", f'<body><picture><img src="https://sc.4media.com/data/x/xl-baner.png"></picture>'
                               f'<picture><source srcset="{d}lg-mecz-halogorlice-info-17.webp">'
                               f'<img src="{d}xl-mecz-halogorlice-info-17.jpg" width="1140" height="1708"></picture>'))
    assert src.parse(page, "https://www.halogorlice.info/wydarzenie/5487,mecz").image == f"{d}xl-mecz-halogorlice-info-17.jpg"
    # No such <img>: the og:image after all.
    page = HALO_PAGE.replace(f"{d}mecz.jpg", f"{d}xga-16x9-mecz-halogorlice-info-17.jpg")
    assert src.parse(page, "https://www.halogorlice.info/wydarzenie/5487,mecz").image == f"{d}xga-16x9-mecz-halogorlice-info-17.jpg"


def _dated(start: str, end: str) -> str:
    return HALO_PAGE.replace("05.12.2026 18:00 </div></div>",
                             f"{start} </div></div>\n<div class=\"event-date-end\"><div><small>Zakończenie:</small> {end} </div></div>")


def test_portal_event_posted_with_the_forms_own_clock_has_no_hours():
    # The portal's form fills both fields with the moment of posting: "03.09.2026 10:40" to "03.09.2029 10:44" for a
    # clothing drive, "15.11.2026 09:38" to "15.01.2027 09:41" for an exhibition (its text: "czynna do 15 stycznia").
    src = HaloEventsSource(SourceConfig(id="hw", name="HW", type="halo_events", url="https://www.halogorlice.info/rss/events/pl"),
                           Settings.from_env())
    link = "https://www.halogorlice.info/wydarzenie/1,x"
    e = src.parse(_dated("15.11.2026 09:38", "15.01.2027 09:41"), link)
    assert e.all_day and e.start == datetime(2026, 11, 15, tzinfo=TZ) and e.end.date() == datetime(2027, 1, 15).date()
    # An end whole years after the posting is the form's "some day": no end at all.
    e = src.parse(_dated("03.09.2026 10:40", "03.09.2029 10:44"), link)
    assert e.all_day and e.start == datetime(2026, 9, 3, tzinfo=TZ) and e.end is None
    e = src.parse(_dated("24.08.2026 22:26", "24.08.2027 22:27"), link)
    assert e.all_day and e.end is None
    e = src.parse(_dated("03.02.2026 09:53", "31.12.2026 09:55"), link)  # a season of contests: its days stay
    assert e.all_day and e.end.date() == datetime(2026, 12, 31).date()
    # An exhibition's own hours stay, however long it runs.
    e = src.parse(_dated("05.12.2026 11:00", "26.02.2027 15:00"), link)
    assert not e.all_day and e.start.hour == 11 and e.end == datetime(2027, 2, 26, 15, tzinfo=TZ)
    e = src.parse(_dated("10.12.2026 18:00", "27.01.2027 18:00"), link)  # round and the same: the event's own hour
    assert not e.all_day and e.start.hour == 18
    e = src.parse(_dated("31.12.2026 11:00", "31.12.2026 11:04"), link)  # one day: its own hours, however close
    assert not e.all_day and e.end.minute == 4


def test_gone_event_page_is_replaced_by_the_sources_listing():
    dead = {"https://k.pl/kursy/150", "https://k.pl/kursy/155"}
    homes = {"diecezja": "https://diecezjatarnow.pl/wydarzenia"}
    a = ev("Katechizacja", D5, "diecezja", "https://k.pl/kursy/150")
    a.sources = [a.source, SourceRef("diecezja", "D", "https://k.pl/kursy/155")]
    assert drop_dead_links(a, dead, homes)
    assert [r.url for r in a.all_sources()] == ["https://diecezjatarnow.pl/wydarzenia"]
    # With a live link left, the dead one is just dropped.
    b = ev("Katechizacja", D5, "diecezja", "https://k.pl/kursy/150")
    b.sources = [b.source, SourceRef("it", "IT", "https://it.pl/k")]
    assert drop_dead_links(b, dead, homes) and [r.url for r in b.all_sources()] == ["https://it.pl/k"]
    c = ev("Inne", D5, "diecezja", "https://k.pl/kursy/44")
    assert not drop_dead_links(c, dead, homes)


def test_logo_is_a_word_of_the_file_name_not_part_of_a_word():
    from tarnow_events.pictures import logo_like
    assert not logo_like("https://static2.halogorlice.info/data/events/xga-16x9-mecz-halogorlice-info-1796285112.jpg")
    assert logo_like("https://bilety24.pl/img/sokol-kino-mck-logotyp.png")
    assert logo_like("https://x.pl/Logo_MOK.png") and logo_like("https://x.pl/firmalogo.jpg")
    # Evenea files every event's banner as …/event/<id>/logo/logo2_<id>_<time>.png (IPH Tarnów, 9.12.2026)
    assert not logo_like("https://cdn.evenea.pl/file/event/380818/logo/logo2_380818_20261117131430.png")


def test_ice_cream_offer_is_not_a_ticket_price():
    # Gemini Park: "kulka lodów oraz rurka z bitą śmietaną dostępne będą w specjalnej cenie 3 zł" read as "Bilety 3 zł".
    e = ev("GRYCAN: słodkie Mikołajki", D6, "gemini-park", "https://tarnow.geminipark.pl/grycan/", all_day=True)
    e.price = "3 zł"
    e.description = ("6 grudnia w lodziarnio-kawiarniach Grycan kulka lodów oraz rurka z bitą śmietaną dostępne będą "
                     "w specjalnej cenie 3 zł. Zapraszamy małych i dużych do świętowania Mikołajki w Grycanie.")
    assert drop_promo_price(e) and e.price is None
    assert not infer_free(e) and e.price is None  # an offer of 3 zł does not make it "Wstęp wolny" either


def test_real_ticket_prices_stay():
    e = ev("Koncert kolęd", D6, "x", "https://x.pl/a")
    e.price = "30 zł"
    e.description = "Bilety w promocyjnej cenie 30 zł do końca listopada."
    assert not drop_promo_price(e) and e.price == "30 zł"
    e.description = "Koncert zespołu. Kawa w kawiarni w specjalnej cenie 5 zł."
    assert not drop_promo_price(e) and e.price == "30 zł"  # 30 zł is not the offer's amount


J31 = datetime(2027, 1, 31, 18, 0, tzinfo=TZ)
PIWNICA = dict(lat=50.011363, lon=20.984212)


def _show(title, src, desc, start=J31, place="Piwnica „Przepraszam”", **geo):
    e = ev(title, start, src, f"https://{src}.pl/{len(title)}", **(geo or PIWNICA))
    e.location_name, e.description = place, desc
    return e


def test_programme_title_and_comedian_title_are_one_show():
    # KupBilecik names the comedian, twoje-miasto the programme; each description names the other.
    a = _show("Kucharz Maciej", "kupbilecik", "Kucharz Maciej w nowym programie „Kuchnia Polska”. Stand-up.")
    b = _show("Kuchnia Polska", "twoje-miasto", "Kucharz Maciej zaprasza na stand-up. Bilety od 60 zł.")
    assert len(deduplicate([a, b], {})) == 1


def test_one_shared_generic_word_at_one_venue_is_not_enough():
    # Two shows in one place at one time whose descriptions only share "program" stay apart.
    a = _show("Kucharz Maciej", "kupbilecik", "Nowy program stand-up. Bilety od 60 zł.")
    b = _show("Wieczór poezji", "twoje-miasto", "Program wieczoru: wiersze lokalnych autorów, stand-up.")
    assert len(deduplicate([a, b], {})) == 2


def test_description_match_needs_the_same_place():
    a = _show("Kucharz Maciej", "kupbilecik", "Kucharz Maciej w programie „Kuchnia Polska”.")
    b = _show("Kuchnia Polska", "twoje-miasto", "Kucharz Maciej gotuje na scenie.", place="Hala Pałacu Młodzieży",
              lat=50.0333, lon=21.0174)
    assert len(deduplicate([a, b], {})) == 2
