"""A parish's event without a picture shows its church (churches.py)."""
from datetime import datetime
from pathlib import Path

from PIL import Image

from tarnow_events import churches, compare, mirror, quality
from tarnow_events.config import SourceConfig
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.venues import match_venue

BASE = "https://example.org"
WEB = Path(churches.__file__).parent / "web" / churches.FOLDER


def event(sid="parafia-katedra", **kw):
    ref = SourceRef(sid, sid, "https://parish.example/a")
    return Event(title="Pasterka", start=datetime(2026, 12, 24, 23, tzinfo=TZ), source=ref, **kw)


def test_every_church_has_its_file_and_every_file_its_entry():
    assert {f.stem for f in WEB.glob("*.webp")} == set(churches.credits())
    for f in WEB.glob("*.webp"):
        assert max(Image.open(f).size) <= 1200


def test_cc_photos_name_their_author_licence_and_page():
    for c in churches.credits().values():
        if "Wikimedia" in c.get("by", ""):
            assert c["lic"].startswith("CC BY") and c["deed"].startswith("https://creativecommons.org/licenses/by")
            assert c["page"].startswith("https://commons.wikimedia.org/")


def test_only_a_parish_event_without_a_picture_gets_its_church():
    bare, own, other = event(), event(image="https://x.example/p.jpg"), event("it-tarnow")
    assert churches.add_defaults([bare, own, other], BASE) == 1
    assert bare.image == f"{BASE}/koscioly/parafia-katedra.webp"
    assert own.image == "https://x.example/p.jpg" and other.image is None


def test_a_merged_event_takes_the_parish_among_its_sources():
    e = event("it-tarnow")
    e.sources = [e.source, SourceRef("parafia-krzyz", "Krzyż", "https://parish.example/b")]
    churches.add_defaults([e], BASE)
    assert e.image.endswith("/parafia-krzyz.webp")


def test_an_archived_page_keeps_the_church_without_a_copy(tmp_path):
    archived = {"a": {"event": {"image": "https://old.example/koscioly/parafia-katedra.webp", "images": []}},
                "b": {"event": {"image": f"{BASE}/koscioly/parafia-gone.webp", "images": []}}}
    stats = mirror.mirror_pictures([], archived, tmp_path / "out", tmp_path / "cache", BASE)
    assert archived["a"]["event"]["image"] == f"{BASE}/koscioly/parafia-katedra.webp"
    assert archived["b"]["event"]["image"] is None
    assert stats["pictures_copied"] == stats["pictures_failed"] == 0


def test_reports_still_count_it_as_without_a_picture():
    e = {"title": "Pasterka", "start": "2026-12-24T23:00:00+01:00", "image": f"{BASE}/koscioly/parafia-katedra.webp"}
    assert compare._pictures(e) == 0
    assert quality.shared_pictures([e]) == {}
    assert "no picture" in quality.score(e, None, {})[1]


def test_credit_line():
    line = churches.credit_html(f"{BASE}/koscioly/parafia-katedra.webp")
    assert "Wikimedia Commons" in line and "creativecommons.org" in line
    assert churches.credit_html("https://x.example/p.jpg") == churches.credit_html(None) == ""
    assert churches.credit_html(f"{BASE}/koscioly/parafia-klikowa.webp") == ""  # the owner's own photo


def test_an_event_in_another_town_is_not_at_the_parish_church():
    away, home = event("parafia-zelazowka", town="Brnik"), event("parafia-zelazowka", town="Żelazówka")
    assert churches.add_defaults([away, home], BASE, {"parafia-zelazowka": ("Żelazówka", None)}) == 1
    assert away.image is None and home.image


def test_a_place_naming_another_church_of_the_town_shows_that_one():
    parishes = {"parafia-terlikowka": ("Tarnów", "Kościół Trójcy Przenajświętszej"),
                "parafia-misjonarze": ("Tarnów", "Kościół Świętej Rodziny"),
                "parafia-machowa": ("Machowa", "Kościół Trójcy Przenajświętszej")}

    def shown(place, sid="parafia-terlikowka"):
        e = event(sid, town=parishes[sid][0], location_name=place)
        churches.add_defaults([e], BASE, parishes)
        return churches.church_of(e.image)

    assert shown("Parafia XX Misjonarzy") == shown("Kościół Świętej Rodziny") == "parafia-misjonarze"
    for own in ("Kościół Trójcy Przenajświętszej", "Kościół Parafialny", "Dom parafialny", "Szkoła", None):
        assert shown(own) == "parafia-terlikowka"
    assert shown("Kościół Trójcy Przenajświętszej", "parafia-machowa") == "parafia-machowa"


def test_an_event_at_another_church_gets_its_address_and_pin():
    def parish(sid, name, address):
        return SourceConfig(sid, sid, "rss", "https://parish.example", town="Tarnów", location={"name": name, "address": address})

    configs = [parish("parafia-terlikowka", "Kościół Trójcy Przenajświętszej", "ul. Tuchowska 5"),
               parish("parafia-misjonarze", "Kościół Świętej Rodziny", "ul. Krakowska 41")]

    def at(place, found=True, **kw):
        e = event("parafia-terlikowka", town="Tarnów", location_name=place, lat=50.0121, lon=20.9858, **kw)

        def locate(ev):
            assert ev.lat is None and ev.address == "ul. Krakowska 41"
            if not found:
                return None
            ev.lat, ev.lon = 50.00887, 20.9761
            return 1.0
        churches.place_at_named([e], configs, locate)
        return e.address, e.lat

    assert at("Parafia XX Misjonarzy") == ("ul. Krakowska 41", 50.00887)
    assert at("Parafia XX Misjonarzy", found=False) == (None, 50.0121)
    assert at("Parafia XX Misjonarzy", address="ul. Inna 1") == ("ul. Inna 1", 50.0121)
    assert at("Kościół Parafialny") == at("Szkoła") == (None, 50.0121)


def test_a_known_church_has_its_own_address_whatever_the_ai_gave():
    def source(sid, type_="rss", name=None, address=None, town="Tarnów"):
        return SourceConfig(sid, sid, type_, "https://x.example", town=town, location={"name": name, "address": address})

    configs = [source("parafia-moscice", name="Kościół Najświętszej Maryi Panny Królowej Polski", address="ul. Zbylitowska 5"),
               source("parafia-slotowa", name="Kościół Najświętszej Maryi Panny Królowej Polski", address="Słotowa 176", town="Słotowa"),
               source("school"), source("wall", "facebook_posts"), source("calendar", "tribe")]

    def at(place, sid="school", address="ul. Traugutta 1", town="Tarnów"):
        e = event(sid, town=town, location_name=place, address=address, lat=50.00941, lon=20.92585)
        churches.own_address([e], configs)
        return e.address, e.lat

    church = "Kościół Najświętszej Maryi Panny Królowej Polski"
    assert at(church) == at(church, "wall") == at("Kościół NMP w Tarnowie-Mościcach") == ("ul. Zbylitowska 5", None)
    assert at(church, address=None) == ("ul. Zbylitowska 5", None)
    assert at(church, town="Słotowa") == ("Słotowa 176", None)
    # a field of the source, a church we do not know, a hall beside the church, no church: as they were
    for other in (at(church, "calendar"), at(church, town="Dębica"), at("Kościół Świętego Krzyża"),
                  at(f"Sala przy parafii {church}"), at("Centrum Sztuki Mościce")):
        assert other == ("ul. Traugutta 1", 50.00941)


def test_a_basilica_told_in_short_is_the_town_s_own():
    """2.1.2027: one procession and one concert stood twice, at "Bazylika Mniejsza" in the middle of the town and at the
    parish's own address."""
    def parish(sid, town, name, address):
        return SourceConfig(sid, sid, "rss", "https://x.example", town=town, location={"name": name, "address": address})

    configs = [parish("parafia-dabrowa-tarnowska", "Dąbrowa Tarnowska", "Kościół Najświętszej Maryi Panny Szkaplerznej", "ul. Zamkowa 3"),
               parish("parafia-katedra", "Tarnów", "Bazylika Narodzenia Najświętszej Maryi Panny", "pl. Katedralny 1"),
               parish("parafia-misjonarze", "Tarnów", "Kościół Świętej Rodziny", "ul. Krakowska 41"),
               SourceConfig("county", "county", "html_ai", "https://x.example", town="Dąbrowa Tarnowska")]

    def at(place, town="Dąbrowa Tarnowska"):
        e = event("county", town=town, location_name=place, address=place, lat=50.1747, lon=20.9866)
        churches.own_address([e], configs)
        return e.address

    for place in ("Bazylika Mniejsza", "Bazylika w Dąbrowie Tarnowskiej", "Bazylika Mniejsza pw. NMP Szkaplerznej",
                  "Bazylika Mniejsza pw. NMP Szkaplerznej / Starostwo Powiatowe / Rynek"):
        assert at(place) == "ul. Zamkowa 3"
    # another church, another town's, a town with more than one parish: as they were
    for place, town in (("Kościół Wszystkich Świętych", "Dąbrowa Tarnowska"), ("Kościół parafialny", "Dąbrowa Tarnowska"),
                        ("Bazylika w Bochni", "Dąbrowa Tarnowska"), ("Bazylika Mniejsza", "Tarnów"), ("Bazylika Mniejsza", "Bochnia")):
        assert at(place, town) == place


def test_a_church_is_never_a_drawn_venue_by_its_address():
    e = event("school", town="Tarnów", location_name="Kościół Świętej Anny", address="ul. Traugutta 1")
    hall = event("school", town="Tarnów", location_name="Sala widowiskowa", address="ul. Traugutta 1")
    assert match_venue(e) is None and match_venue(hall).key == "csm"


def test_a_finished_event_moves_to_its_church_or_stays_when_it_cannot_be_found():
    church = "Kościół Najświętszej Maryi Panny Królowej Polski"
    configs = [SourceConfig("parafia-moscice", "p", "rss", "https://x.example", town="Tarnów",
                            location={"name": church, "address": "ul. Zbylitowska 5"}),
               SourceConfig("school", "s", "rss", "https://x.example", town="Tarnów")]

    def moved(found):
        e = event("school", town="Tarnów", location_name=church, address="ul. Traugutta 1", lat=50.00941, lon=20.92585)
        e.venue = "csm"

        def locate(ev):
            ev.venue = None
            if found:
                ev.lat, ev.lon = 50.0095, 20.9196
                return 4.0
        return churches.move_to_own_address([e], configs, locate), e.address, e.lat, e.venue

    assert moved(True) == (1, "ul. Zbylitowska 5", 50.0095, None)
    assert moved(False) == (0, "ul. Traugutta 1", 50.00941, "csm")
