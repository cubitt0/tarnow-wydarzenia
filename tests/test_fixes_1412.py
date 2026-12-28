"""Cases reported on the live site on 14.12.2026: Sylwester parties merged into the town's, a timeless copy of a
concert, an opening in a gallery Nominatim does not know, a gallery photo as an article's picture, a ticket page's
hour in its structured data, a student party tagged for children."""

from datetime import datetime

from tarnow_events.categorize import categorize
from tarnow_events.dedup import deduplicate
from tarnow_events.geo import known_place
from tarnow_events.images import page_hints, stated_time
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pictures import feed_picture

RYNEK = (50.01246, 20.98836)


def ev(title, start, src, lat=None, lon=None, all_day=False, venue=None, place=None, desc=None, prio=50, address=None):
    return Event(title=title, start=start, all_day=all_day, town="Tarnów", lat=lat, lon=lon, venue=venue,
                 location_name=place, address=address, description=desc, priority=prio,
                 source=SourceRef(src, src.upper(), f"https://{src}.pl/{abs(hash(title))}"))


def test_club_sylwesters_are_not_the_towns():
    at = datetime(2026, 12, 31, 22, 0, tzinfo=TZ)
    town = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", at, "tck", *RYNEK, venue="rynek",
              prio=80)
    clubs = [
        ev("SYLWESTER 40+", at.replace(hour=21), "fb-alfa-club", 50.01189, 20.98362, place="Alfa Club"),
        ev("Sylwester klubowy - Blue Velvet", at.replace(hour=21), "fb-blue-velvet", 50.0130, 20.9890,
           address="Krakowska 8, 33-100 Tarnów"),
        ev("Sylwester Klubowy - Gold Angels", at.replace(hour=21, minute=30), "fb-gold-angels", 50.0122, 20.9876,
           address="Krakowska 5, 33-100 Tarnów, Poland"),
        ev("SYLWESTER W HOTELU TARNOVIA", at.replace(hour=20, minute=30), "fb-hotel-tarnovia", 50.0141, 20.9839),
        ev("Sylwester 2027 - PRL PARTY!", at.replace(hour=21, minute=50), "fb-piwnica", 50.01252, 20.98790,
           venue="piwnica-przepraszam"),
    ]
    out = deduplicate([town, *clubs], {})
    assert len(out) == 6


def test_the_same_title_with_the_holiday_only_still_merges():
    at = datetime(2026, 12, 31, 21, 0, tzinfo=TZ)
    a = ev("SYLWESTER 40+", at, "fb-alfa-club", 50.01189, 20.98362)
    b = ev("Sylwester 40+", at, "allevents", 50.01189, 20.98362)
    assert len(deduplicate([a, b], {})) == 1


def test_timeless_copy_joins_the_concert_at_the_same_venue():
    day = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)
    copy = ev("Koncert Sylwestrowy 2026 - De Mono", day, "wrotatarnowa", *RYNEK, all_day=True, venue="rynek", prio=40)
    show = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day.replace(hour=22), "tck", *RYNEK,
              venue="rynek", prio=80)
    out = deduplicate([copy, show], {})
    assert len(out) == 1
    assert out[0].start.hour == 22 and not out[0].all_day
    assert {r.source_id for r in out[0].all_sources()} == {"tck", "wrotatarnowa"}


def test_midnight_copy_from_a_source_already_in_the_concert_joins_it():
    # 21.12.2026: wrotatarnowa's list gave the De Mono write-up 00:00 (no hour) and its other write-up 22:00, merged
    # into TCK's; the 00:00 one stood apart.
    day = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)
    copy = ev("Koncert Sylwestrowy 2026 – De Mono", day, "wrotatarnowa", *RYNEK, venue="rynek", prio=90)
    show = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day.replace(hour=22), "tck", *RYNEK,
              venue="rynek", prio=80)
    other = ev("Sylwester 2026 na tarnowskim rynku", day.replace(hour=22), "wrotatarnowa", *RYNEK, venue="rynek",
               prio=30)
    out = deduplicate([copy, show, other], {})
    assert len(out) == 1
    assert out[0].start.hour == 22


def test_midnight_copy_with_no_place_joins_the_concert_in_its_town():
    # 23.12.2026: wrotatarnowa's list gave the De Mono write-up 00:00 and no place, only "Tarnów" (pinned to the town's
    # centre); its other write-up (22:00, no place either) joined TCK's by its title, this one stood apart.
    day = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)
    copy = ev("Koncert Sylwestrowy 2026 – De Mono", day, "wrotatarnowa", 50.0121, 20.9858, prio=30)
    show = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day.replace(hour=22), "tck", *RYNEK,
              venue="rynek", prio=80)
    other = ev("Sylwester 2026 na tarnowskim rynku", day.replace(hour=22), "wrotatarnowa", prio=30)
    out = deduplicate([copy, show, other], {})
    assert len(out) == 1
    assert out[0].start.hour == 22


def test_placeless_copy_needs_a_name_in_common_and_the_same_town():
    day = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)
    show = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day.replace(hour=22), "tck", *RYNEK,
              venue="rynek", prio=80)
    party = ev("Sylwester 2026", day, "fb-leprikon", 50.0121, 20.9858)  # only the holiday in common
    elsewhere = ev("Koncert Sylwestrowy 2026 – De Mono", day, "wrotatarnowa")
    elsewhere.town = "Dębica"
    assert len(deduplicate([show, party], {})) == 2
    assert len(deduplicate([show, elsewhere], {})) == 2


def test_new_years_eve_all_day_to_new_year_ends_with_the_night():
    # 21.12.2026: TCK's all-day 31.12–1.01 and the timed 22:00–0:30 ran to 2 January 00:00.
    day = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)
    tck = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day, "tck", *RYNEK, all_day=True,
             venue="rynek", prio=80)
    tck.end = datetime(2027, 1, 1, 0, 0, tzinfo=TZ)
    city = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day.replace(hour=22), "it-tarnow",
              *RYNEK, venue="rynek", prio=60)
    city.end = datetime(2027, 1, 1, 0, 30, tzinfo=TZ)
    culture = ev("De Mono – Sylwester na tarnowskim Rynku.", day.replace(hour=22), "kultura-tarnow", *RYNEK,
                 venue="rynek", prio=70)
    culture.end = datetime(2026, 12, 31, 23, 59, tzinfo=TZ)
    out = deduplicate([tck, city, culture], {})
    assert len(out) == 1
    assert out[0].start == day.replace(hour=22) and not out[0].all_day
    assert out[0].end == datetime(2027, 1, 1, 0, 30, tzinfo=TZ)


def test_midnight_copy_placed_by_its_own_page_joins_after_the_merge():
    # 21.12.2026 build: the copy had no place at merge time; its page (enrich_images) put it on the Rynek.
    from tarnow_events.dedup import join_placed
    day = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)
    show = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day.replace(hour=22), "tck", *RYNEK,
              venue="rynek", prio=80)
    other = ev("Sylwester 2026 na tarnowskim rynku", day.replace(hour=22), "wrotatarnowa", *RYNEK, prio=30)
    copy = ev("Koncert Sylwestrowy 2026 – De Mono", day, "wrotatarnowa", prio=30)
    town = deduplicate([show, other], {})[0]
    [copy] = deduplicate([copy], {})
    copy.lat, copy.lon, copy.venue = *RYNEK, "rynek"
    uid = town.uid
    out = join_placed([town, copy])
    assert len(out) == 1 and out[0].uid == uid and out[0].start.hour == 22
    assert len(out[0].all_sources()) == 3


def test_midnight_entry_matching_two_shows_joins_neither():
    from tarnow_events.dedup import join_placed
    day = datetime(2027, 1, 23, 0, 0, tzinfo=TZ)
    early = ev("Kłam, kręć i klękaj", day.replace(hour=15, minute=30), "kupbilecik", *RYNEK, venue="rynek")
    late = ev("Kłam, kręć i klękaj", day.replace(hour=18, minute=30), "kupbilecik", *RYNEK, venue="rynek")
    dated = ev("Kłam, kręć i klękaj", day, "allevents", *RYNEK, venue="rynek")
    assert len(join_placed([early, late, dated])) == 3


def test_same_source_all_day_and_timed_at_one_venue_stay_apart():
    day = datetime(2026, 12, 20, 0, 0, tzinfo=TZ)
    show = ev("Wystawa Anny Kowalskiej", day, "bwa", *RYNEK, all_day=True, venue="rynek")
    opening = ev("Wernisaż: Anna Kowalska", day.replace(hour=17), "bwa", *RYNEK, venue="rynek")
    assert len(deduplicate([show, opening], {})) == 2


def test_timeless_entry_with_nothing_in_common_stays_apart():
    day = datetime(2026, 12, 20, 0, 0, tzinfo=TZ)
    fair = ev("Jarmark Bożonarodzeniowy", day, "it", *RYNEK, all_day=True, venue="rynek")
    show = ev("Koncert kolęd zespołu Arka", day.replace(hour=17), "tck", *RYNEK, venue="rynek")
    assert len(deduplicate([fair, show], {})) == 2


def test_galeria_niebieska_is_the_librarys_main_seat():
    (lat, lon), address = known_place("Galeria Niebieska")
    assert address == "ul. Krakowska 4"
    at = datetime(2026, 12, 17, 17, 0, tzinfo=TZ)
    library = ev("Monika Bielat-Sobiczewska", at, "biblioteka-tarnow", lat, lon, place="Galeria Niebieska",
                 desc="„Tam, gdzie śnieg opowiada historie” – wystawa prac. Galeria Niebieska, wernisaż 17 grudnia.")
    portal = ev("Tam, gdzie śnieg opowiada historie", at, "twoje-miasto", 50.01144, 20.98432,
                place="Galeria Niebieska Miejskiej Biblioteki Publicznej",
                desc="Wernisaż wystawy „Tam, gdzie śnieg opowiada historie” Moniki Bielat-Sobiczewskiej.")
    assert len(deduplicate([library, portal], {})) == 1


GALLERY_ITEM = (
    '<p>Ciao, Tarnów! <img height="16" width="16" src="https://static.xx.fbcdn.net/images/emoji.php/1f44c.png"></p>'
    '<figure class="wp-block-gallery has-nested-images columns-default">'
    '<figure class="wp-block-image size-large"><img width="819" height="1024" '
    'src="https://tarnow.geminipark.pl/wp-content/uploads/2026/12/wloskie26_02-819x1024.jpg"></figure></figure>'
)


def test_a_galleries_first_photo_is_not_the_articles_picture():
    page = "https://tarnow.geminipark.pl/aktualnosci/swiateczne-targi-wloskie/"
    assert feed_picture({"content": [{"value": GALLERY_ITEM}]}, page) is None
    poster = '<p><img width="800" height="800" src="https://x.pl/plakat.jpg"></p>' + GALLERY_ITEM
    assert feed_picture({"content": [{"value": poster}]}, page) == "https://x.pl/plakat.jpg"


def _page(*events):
    import json
    blocks = "".join(f'<script type="application/ld+json">{json.dumps(e)}</script>' for e in events)
    return f"<html><head>{blocks}</head><body><h1>DKC Między słowami</h1><p>Od 17 gru 17:00 do 17 gru 20:00</p></body></html>"


def test_the_hour_of_the_pages_one_structured_event():
    one = {"@type": "Event", "name": "DKC", "startDate": "2026-12-17T17:00:00+01:00", "endDate": "2026-12-17T20:00:00+01:00"}
    assert stated_time(_page(one)) == ["17:00-20:00"]
    assert page_hints(_page(one))["h"] == ["17:00-20:00"]
    assert stated_time(_page({**one, "endDate": "2026-12-18T02:00:00+01:00"})) == ["17:00"]
    assert stated_time(_page({**one, "startDate": "2026-12-17T00:00:00+01:00"})) == []
    assert stated_time(_page(one, {**one, "startDate": "2026-12-18T18:00:00+01:00"})) == []


def _cats(title, desc=None, club=False):
    e = Event(title=title, start=datetime(2026, 12, 18, 21, 0, tzinfo=TZ), description=desc,
              source=SourceRef("fb", "FB", "https://facebook.com/events/1/"))
    categorize(e, "inne", from_source=False, club=club)
    return e.categories


def test_a_student_party_is_not_for_children():
    desc = "Świąteczna studencka balanga. Obowiązuje wstęp od 18. roku życia oraz selekcja."
    assert "dzieci" not in _cats("STUDENCKIE MIKOŁAJKI", desc, club=True)
    assert "dzieci" in _cats("Mikołajki dla dzieci", "Zabawy od 18 grudnia")
    assert "dzieci" in _cats("Mikołajki w bibliotece")


PILATES = ("Kurs dla dorosłych\n\nCzas trwania kursu\nKurs trwa od 06.01.2027 do 29.01.2027.\n\nHarmonogram zajęć\n"
           "Środa 20:00 - 21:00\n\nPiątek 19:00 - 20:00\n\nCena\n200 zł")


def test_a_courses_dates_are_no_hour_and_its_timetable_gives_the_days():
    from tarnow_events.timeinfer import infer_time, time_candidates
    assert "06:01" not in time_candidates("Kurs trwa od 06.01.2027 do 29.01.2027.")
    assert time_candidates("Zajęcia 06.01 - 29.01, start o 18.30") == ["18:30"]
    wednesday = Event(title="PILATES", start=datetime(2027, 1, 6, tzinfo=TZ), all_day=True, description=PILATES,
                      source=SourceRef("aida", "AIDA", "https://taniec-aida.pl/kursy/pilates/"))
    assert infer_time(wednesday)
    assert (wednesday.start.hour, wednesday.end.hour) == (20, 21)
    friday = Event(title="PILATES", start=datetime(2027, 1, 8, tzinfo=TZ), all_day=True, description=PILATES,
                   source=SourceRef("aida", "AIDA", "https://taniec-aida.pl/kursy/pilates/"))
    assert infer_time(friday) and friday.start.hour == 19
    monday = Event(title="PILATES", start=datetime(2027, 1, 4, tzinfo=TZ), all_day=True, description=PILATES,
                   source=SourceRef("aida", "AIDA", "https://taniec-aida.pl/kursy/pilates/"))
    assert not infer_time(monday) and monday.all_day


def test_a_short_title_inside_the_other_at_the_same_venue_and_minute():
    at = datetime(2027, 1, 16, 18, 0, tzinfo=TZ)
    csm = (50.00941, 20.92585)
    ticket = ev('Spektakl "Żar"', at, "kupbilecik", *csm, venue="csm", place="Centrum Sztuki Mościce")
    own = ev("Spektakl „Żar” - Teatr Polonia", at, "csm-moscice", *csm, venue="csm", place="Centrum Sztuki Mościce",
             prio=80)
    out = deduplicate([ticket, own], {})
    assert len(out) == 1 and out[0].title == "Spektakl „Żar” - Teatr Polonia"
    # An hour apart it is two shows.
    later = ev('Spektakl "Żar"', at.replace(hour=20), "kupbilecik", *csm, venue="csm")
    assert len(deduplicate([later, ev("Spektakl „Żar” - Teatr Polonia", at, "csm-moscice", *csm, venue="csm")], {})) == 2


def test_a_timetable_in_the_pages_full_text_gives_the_days_hour():
    from tarnow_events.timeinfer import apply_time, eligible, weekday_time
    e = Event(title="PILATES", start=datetime(2027, 1, 6, tzinfo=TZ), all_day=True, description=PILATES,
              source=SourceRef("aida", "AIDA", "https://taniec-aida.pl/kursy/pilates/"))
    assert eligible(e) and (w := weekday_time(e.description, e.start.weekday())) == "20:00-21:00"
    apply_time(e, w)
    assert not e.all_day and (e.start.hour, e.end.hour) == (20, 21)


def test_prices_have_two_decimal_digits_or_none():
    from tarnow_events.prices import _money, price_parts
    assert [_money(x) for x in (40, 1537.5, 106.2, 12.99, 0.5)] == ["40", "1537,50", "106,20", "12,99", "0,50"]
    assert "1537,50 zł" in str(price_parts("1537,50 zł", None).compact())


def test_prices_with_thousands_separators():
    from tarnow_events.prices import price_parts
    amount = lambda p: price_parts(p, None).amount  # noqa: E731
    assert amount("3 600 zł") == "3600 zł"
    assert amount("3 600 zł") == "3600 zł"
    assert amount("3.600 zł") == "3600 zł"
    assert amount("1 537,50 zł") == "1537,50 zł"
    assert amount("127.44 PLN") == "127,44 zł"
    assert amount("35 – 60 zł") == "35–60 zł"
    assert amount("od 2 900 do 3 400 zł") == "2900–3400 zł"
    assert price_parts("3 600 zł", None).detail is None  # a plain amount: not repeated under the figure


def test_a_few_days_with_session_hours_say_them_in_kiedy():
    from tarnow_events.seo import USUAL, when_box
    from tarnow_events.timeinfer import session_hours

    def span(desc, last=17):
        return Event(title="Stroiki bożonarodzeniowe", start=datetime(2026, 12, 15, tzinfo=TZ),
                     end=datetime(2026, 12, last, tzinfo=TZ), all_day=True, description=desc,
                     source=SourceRef("csm", "CSM", "https://csm.tarnow.pl/w/1"))

    e = span("Data: 15,16 i 17grudnia 2026, godz. 10:00 i 11:00\n\nIlość uczestników: 30 osób")
    assert session_hours(e) == "10:00 i 11:00"
    assert session_hours(span("Jarmark czynny w godz. 10:00-18:00.")) == "10:00–18:00"
    assert session_hours(span("Warsztaty plastyczne dla dzieci.")) is None
    assert session_hours(span("godz. 10:00 i 11:00", last=15)) is None  # one day: infer_time's matter
    e.description = "Trwa 15.12–17.12.2026, zwykle 10:00 i 11:00.\n\nDekoracje…"
    assert USUAL.match(e.description)[1] == "10:00 i 11:00"
    assert "zwykle 10:00 i 11:00" in when_box(e, "dzieci")


def test_a_description_writer_that_does_not_answer_is_left_for_the_next(tmp_path, monkeypatch):
    import httpx

    from tarnow_events import ai as ai_mod
    from tarnow_events.config import Settings

    asked = []

    class Ok:
        status_code = 200

        @staticmethod
        def json():
            return {"candidates": [{"content": {"parts": [{"text": '{"items": [{"id": "0", "description": "x"}]}'}]}}]}

    def post(url, **kw):
        model = url.split("/models/")[1].split(":")[0]
        asked.append((model, kw["timeout"]))
        if model == "busy":
            raise httpx.ReadTimeout("The read operation timed out")
        return Ok()

    monkeypatch.setattr(ai_mod.httpx, "post", post)
    base = dict(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s", gemini_api_key="k",
                gemini_models=["lite"], ai_max_calls=9, ai_daily_limit=9, radius_km=50, days_back=7, days_ahead=365,
                public_base_url="https://x.pl", ai_desc_daily_limit=99)
    g = ai_mod.Gemini(Settings(**base, gemini_desc_models=["busy", "w2"]))
    item = [{"id": "0", "title": "T", "texts": [("Źródło", "Tekst.")]}]
    assert g.describe(item)["0"]["d"] == "x"
    assert asked == [("busy", ai_mod.DESC_TIMEOUT), ("w2", ai_mod.DESC_TIMEOUT)]  # one try each, not three
    # After DESC_MINUTES of writing in a run, nothing more is asked.
    g._desc_since -= ai_mod.DESC_MINUTES * 60 + 1
    asked.clear()
    assert g.describe(item) in (None, {})
    assert asked == []


def test_merged_away_event_page_redirects_to_the_event_it_joined(tmp_path):
    # 21.12.2026: after Wrota Tarnowa's De Mono joined the town's New Year's Eve, its page said "may have been cancelled".
    from tarnow_events.seo import write_seo
    day = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)
    show = ev("Sylwester na tarnowskim Rynku. De Mono gwiazdą nocy sylwestrowej!", day.replace(hour=22), "tck", *RYNEK,
              venue="rynek", prio=80)
    copy = ev("Koncert Sylwestrowy 2026 – De Mono", day, "wrotatarnowa", *RYNEK, venue="rynek", prio=30)
    show.uid, copy.uid = "show@x", "copy@x"
    for e in (show, copy):
        e.categories = ["koncerty"]
    before = datetime(2026, 12, 20, 12, 0, tzinfo=TZ)
    arch: dict = {}
    write_seo(tmp_path, "https://example.pl", [show, copy], before, arch)
    copy_path = arch["copy@x"]["path"]

    show.sources = [show.source, copy.source]  # merged
    write_seo(tmp_path, "https://example.pl", [show], before, arch)
    assert "copy@x" not in arch
    assert copy_path in arch["show@x"]["old"]
    page = (tmp_path / copy_path / "index.html").read_text()
    assert "refresh" in page and arch["show@x"]["path"] in page
