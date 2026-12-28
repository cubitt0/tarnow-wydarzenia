"""22.12.2026, pictures: a page of the event's place (a museum branch's page an exhibition links) gives the place's
pictures, never the main one while there is another (three permanent exhibitions showed their buildings); a picture
still on its site gives way to one we have a copy of (a venue's renamed upload 404ed on the list's card)."""

import json
import time
from datetime import datetime, timedelta

from tarnow_events import archive, images, mirror
from tarnow_events.images import place_page
from tarnow_events.models import TZ, Event, SourceRef

from test_pictures_2112b import BASE, artwork, event, jpeg, mine, site  # noqa: F401 - site is a fixture


def exhibition(title="Stała wystawa fragmentów „Panoramy Siedmiogrodzkiej”",
               place="Galeria „Panorama” - Oddział Muzeum Ziemi Tarnowskiej", **kw) -> Event:
    return Event(title, datetime(2027, 1, 10, tzinfo=TZ), SourceRef("city", "City", "https://city.example.org/w/1"),
                 all_day=True, location_name=place, **kw)


# --- which page is the place's ---

def test_a_page_headed_with_the_places_name_is_the_places():
    assert place_page(exhibition(), 'Galeria "Panorama"')
    assert place_page(exhibition("Muzeum Historii Tarnowa i Regionu - ekspozycja stała",
                                 "Muzeum Historii Tarnowa i Regionu"), "Muzeum Historii Tarnowa i Regionu")
    assert place_page(exhibition("Muzeum Etnograficzne w Tarnowie - Romowie. Historia i Kultura",
                                 "Muzeum Etnograficzne"), "Muzeum Etnograficzne")


def test_the_events_own_page_and_an_event_named_like_its_place_are_not():
    assert not place_page(exhibition(), "Stała wystawa fragmentów Panoramy Siedmiogrodzkiej")
    assert not place_page(exhibition(), None)
    # a fair named like its square: its page is the fair's
    assert not place_page(exhibition("Jarmark Bożonarodzeniowy", "Jarmark Bożonarodzeniowy, Rynek"),
                          "Jarmark Bożonarodzeniowy")
    assert not place_page(exhibition(place=None), 'Galeria "Panorama"')


# --- the place's page's pictures are marked ---

def test_the_places_page_gives_its_pictures_marked_as_the_places(tmp_path, monkeypatch):
    calendar, museum = "https://city.example.org/w/1", "https://museum.example.org/node/178"
    painting = "https://city.example.org/uploads/panorama.jpg"
    building = "https://museum.example.org/files/dworzec.jpg"
    hall = "https://museum.example.org/files/panorama_wystawa1024.jpg"
    entry = {"t": time.time() - 3600, "k": [], "pv": 99, "pl": 99, "hv": 99, "h": []}
    (tmp_path / "images.json").write_text(json.dumps({
        calendar: {**entry, "i": painting, "x": [], "n": "Stała wystawa fragmentów „Panoramy Siedmiogrodzkiej”"},
        museum: {**entry, "i": building, "x": [hall], "n": 'Galeria "Panorama"'}}))
    monkeypatch.setattr(images.http, "gone", lambda url: False)
    e = exhibition(image=painting, tickets="https://x.example.org/t", price="10 zł")
    e.start = datetime.now(TZ) + timedelta(days=3)
    e.sources = [e.source, SourceRef("city", "Strona wydarzenia (museum.example.org)", museum)]
    images.enrich_images([e], tmp_path, set())
    assert e.image == painting
    assert e.images == [building, hall]  # shown with it
    assert e.place_pictures == [building, hall]
    assert "place_pictures" not in archive.dump(e)  # not published


# --- the main picture is not the place's ---

def test_a_small_picture_of_the_event_keeps_its_place_before_the_places_large_photo(tmp_path, site):  # noqa: F811
    small, building = "https://city.example.org/panorama.jpg", "https://museum.example.org/dworzec.jpg"
    site[small] = jpeg(artwork(5).crop((0, 0, 990, 648)), (240, 157))
    site[building] = jpeg(artwork(6).crop((0, 0, 990, 557)), (1024, 576))
    e = event("Stała wystawa", small, [building])
    e.place_pictures = [building]
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (e.image, e.images) == (mine(small), [mine(building)])


def test_the_places_page_showing_the_events_own_poster_is_still_the_poster(tmp_path, site):  # noqa: F811
    own, places_copy = "https://city.example.org/kataryniarz.jpg", "https://museum.example.org/kataryniarz2.jpg"
    building = "https://museum.example.org/kamienice.jpg"
    poster = artwork(11)
    site[own] = jpeg(poster, (367, 538))
    site[places_copy] = jpeg(poster, (700, 990))  # the same picture, larger: the copy kept
    site[building] = jpeg(artwork(12).crop((0, 0, 990, 557)), (1024, 576))
    e = event("Ekspozycja stała", own, [building, places_copy])
    e.place_pictures = [building, places_copy]
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == mine(places_copy)
    assert e.images == [mine(building)]


def test_only_the_places_pictures_the_first_stays(tmp_path, site):  # noqa: F811
    building, hall = "https://museum.example.org/dworzec.jpg", "https://museum.example.org/sala.jpg"
    site[building] = jpeg(artwork(6).crop((0, 0, 990, 557)), (1024, 576))
    site[hall] = jpeg(artwork(7), (700, 990))
    e = event("Stała wystawa", building, [hall])
    e.place_pictures = [building, hall]
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image is not None and len(e.images) == 1


# --- a picture we have over one still on its site ---

def test_a_picture_not_copied_gives_way_to_one_copied(tmp_path, site):  # noqa: F811
    gone = "https://venue.example.org/media/event/350d56a5.jpg"  # renamed by the venue: 404
    poster = "https://city.example.org/koledowanie.jpg"
    site[poster] = jpeg(artwork(8), (990, 1400))
    e = event("Kolędowanie", gone, [poster])
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert (e.image, e.images) == (mine(poster), [gone])


def test_a_picture_not_copied_stays_when_it_is_the_only_one(tmp_path, site):  # noqa: F811
    gone = "https://venue.example.org/media/event/350d56a5.jpg"
    e = event("Kolędowanie", gone)
    mirror.mirror_pictures([e], {}, tmp_path / "out", tmp_path / "cache", BASE)
    assert e.image == gone


# --- a month with no day stays a month (a driving school's Zakliczyn course) ---

def test_weekends_in_a_course_offer_name_no_day():
    from datetime import date

    from tarnow_events.sources.base import month_only, says_day
    text = "Szkoła jazdy Zakliczyn\n styczeń 2027 r.\nGodzina 15:30\nul. Browarki 7\nJazdy także w weekendy\nWeekendowy 4100 zł"
    assert not says_day(text, date(2027, 1, 1))
    assert month_only("2027-01-01T15:30:00", text)
    assert says_day("Zapraszamy w ten weekend", date(2027, 1, 2))
    assert says_day("w najbliższym weekendzie", date(2027, 1, 2))
    calls = "Najbliższy kurs: 08 stycznia. Zacznij naukę jazdy już dzisiaj. Zapisz się na kurs już dziś!"
    assert not says_day(calls, date(2027, 1, 1))
    assert says_day("Koncert już dziś o 19:00", date(2027, 1, 1))
