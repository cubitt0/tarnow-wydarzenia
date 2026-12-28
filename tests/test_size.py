import json
from datetime import datetime, timedelta

import icalendar
import pytest

from tarnow_events.config import Settings, SourceConfig
from tarnow_events.ical_out import build_calendar
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.size import event_size, is_multi_day, price_zl, size_parts, ticket_source_ids
from tarnow_events.venues import assign_venues, is_big_venue

T = datetime(2026, 12, 12, 19, 0, tzinfo=TZ)


def ref(sid):
    return SourceRef(sid, sid.upper(), f"https://{sid}.pl/e/1")


def ev(title="X", *, sources=("teatr",), price=None, loc=None, address=None, town="Tarnów", cats=("koncerty",),
       start=T, end=None, all_day=False):
    refs = [ref(s) for s in sources]
    e = Event(title=title, start=start, end=end, all_day=all_day, source=refs[0], sources=refs, price=price,
              location_name=loc, address=address, town=town, categories=list(cats), uid=f"{title}@t")
    assign_venues([e])
    return e


@pytest.mark.parametrize("text,zl", [
    ("od 53,00 pln", 53.0),
    ("35-60 zł", 60.0),
    ("35 zł – 60 zł", 60.0),
    ("Wstęp wolny", None),
    ("Bezpłatne", None),
    ("70 zł (do nabycia od 10.12)", 70.0),  # a date is not a price
    ("127.44 PLN", 127.44),
    ("normalny - 50 zł, ulgowy - 45 zł", 50.0),
    ("Free – 30 zł", 30.0),
    ("55 zł / 1,5 h", 55.0),
    ("10 złotych", 10.0),
    ("140zł", 140.0),
    ("0 PLN", 0.0),
    ("0", 0.0),  # a structured field with the number alone
    ("Bilety dostępne na miejscu", None),
    ("Wydarzenie biletowane", None),
    ("Bilety: 40 zł, info tel. 14 621 00 00, 12.12.2026 godz. 18", 40.0),
    ("600 zł za 15 zajęć", 40.0),  # a course paid at once
    (None, None),
])
def test_price_is_the_highest_amount_with_a_currency(text, zl):
    assert price_zl(text) == zl


def test_price_points_are_capped():
    assert size_parts(ev(price="50 zł"))["price"] == 1.0
    assert size_parts(ev(price="od 53,00 pln"))["price"] == pytest.approx(1.06)
    assert size_parts(ev(price="169 zł – 329 zł"))["price"] == 4.0
    assert size_parts(ev(price="Wstęp wolny"))["price"] == 0.0


def test_each_distinct_source_counts():
    assert size_parts(ev(sources=("teatr",)))["sources"] == pytest.approx(0.7)
    assert size_parts(ev(sources=("teatr", "it-tarnow", "teatr")))["sources"] == pytest.approx(1.4)


def test_ticket_shops_come_from_the_ticketing_group():
    configs = [
        SourceConfig("ebilet", "eBilet", "ebilet", "https://www.ebilet.pl/miasto/tarnow", group="bilety"),
        SourceConfig("biletyna-tarnow", "Biletyna", "jsonld", "https://biletyna.pl/Tarnow", group="bilety"),
        SourceConfig("biletomat", "Biletomat", "jsonld", "https://biletomat.pl/wydarzenia/w/tarnow", group="bilety"),
        SourceConfig("allevents-tarnow", "allevents", "jsonld", "https://allevents.in/tarnow", group="bilety"),
        # The venue's own box office is the organiser, not a ticket shop.
        SourceConfig("csm-moscice", "CSM", "html_ai", "https://bilety.csm.tarnow.pl/Imprezy/default.aspx", group="kultura"),
    ]
    ids = ticket_source_ids(configs)
    assert ids == {"ebilet", "biletyna-tarnow", "biletomat"}
    assert size_parts(ev(sources=("csm-moscice", "ebilet")), ids)["tickets"] == 1.0
    assert size_parts(ev(sources=("csm-moscice", "allevents-tarnow")), ids)["tickets"] == 0.0


@pytest.mark.parametrize("loc,address,town,big", [
    ("Hala widowiskowo - sportowa Pałacu Młodzieży", "ul. Gumniska 28", "Tarnów", True),
    ("Hala Gumniska", "Gumniska 28,", "Tarnów", True),
    ("hala Pałacu Młodzieży", None, "Tarnów", True),
    ("Hala Sportowo-Widowiskowa Pałacu Młodzieży w Tarnowie", "Gumińska 28", "Tarnów", True),
    ("Arena Jaskółka Tarnów", "ul. Traugutta 3B", "Tarnów", True),
    ("Centrum Sztuki Mościce", "ul. Traugutta 1", "Tarnów", True),
    ("Amfiteatr Letni", None, "Tarnów", True),
    ("Hala Widowiskowo-Sportowa Mielec", "Solskiego 1", "Mielec", True),
    ("Stadion Miejski w Mielcu", "Solskiego 1 Mielec", "Mielec", True),
    ("Park Strzelecki, Amfiteatr - MOSiR Nowy Sącz", None, "Nowy Sącz", True),
    # Small rooms of a big building, other halls, other buildings on the same street.
    ("Kino Millenium (CSM)", "ul. Traugutta 1", "Tarnów", False),
    ("Filia nr 8 Miejskiej Biblioteki Publicznej (Centrum Sztuki Mościce)", "ul. Traugutta 1", "Tarnów", False),
    ("Pałac Młodzieży w Tarnowie", "ul. Piłsudskiego 24", "Tarnów", False),
    ("Filia nr 1 MBP (hala Pałacu Młodzieży)", "ul. Gumniska 28", "Tarnów", False),
    ("Tarnowskie Centrum Dialogu", "ul. Gumniska 30", "Tarnów", False),
    ("hala Miejskiego Domu Sportu", "ul. Traugutta 5A", "Tarnów", False),
    ("Teatr im. Ludwika Solskiego", "ul. Mickiewicza 4", "Tarnów", False),
    ("Miejska Biblioteka Publiczna", "ul. Józefa Szujskiego 5", "Tarnów", False),
    ("Stadion LKS Zryw", None, "Wola Rzędzińska", False),
])
def test_big_venues(loc, address, town, big):
    e = ev(loc=loc, address=address, town=town)
    assert is_big_venue(e) is big, loc
    assert size_parts(e)["venue"] == (2.0 if big else 0.0)


def test_festival_and_multi_day():
    fest = ev(cats=("festiwale", "koncerty"), start=T, end=T + timedelta(days=2))
    assert size_parts(fest)["festival"] == 2.0 and size_parts(fest)["days"] == 1.0
    day = T.replace(hour=0)
    assert is_multi_day(ev(all_day=True, start=day, end=day + timedelta(days=1)))  # all-day: end is the last day
    assert not is_multi_day(ev(all_day=True, start=day, end=day))
    assert not is_multi_day(ev(start=T.replace(hour=21), end=T.replace(hour=21) + timedelta(hours=7)))  # until 4 a.m.
    assert not is_multi_day(ev(cats=("wystawy",), start=day, end=day + timedelta(days=4)))  # opening hours
    assert not is_multi_day(ev(cats=("festiwale",), all_day=True, start=day, end=day + timedelta(days=20)))  # dlugie.ics
    assert not is_multi_day(ev())


def test_size_sums_rounds_and_caps():
    small = ev(loc="Miejska Biblioteka Publiczna", price="Wstęp wolny", cats=("spotkania",))
    assert event_size(small) == 0.7
    # 127.44 zł (2.5488) + 3 sources (2.1) + ticket shop (1) + Hala Gumniska (2) = 7.6488
    show = ev(sources=("ebilet", "bilety24", "it-tarnow"), price="127.44 PLN", loc="Hala Gumniska", address="Gumniska 28")
    assert event_size(show, {"ebilet", "bilety24"}) == 7.6
    huge = ev(sources=("a", "b", "c", "d", "e", "ebilet"), price="300 zł", loc="Arena Jaskółka Tarnów",
              cats=("festiwale",), end=T + timedelta(days=2))
    assert event_size(huge, {"ebilet"}) == 10.0


def test_ics_has_size_on_every_event():
    a = ev("Big", sources=("ebilet",), price="127.44 PLN", loc="Hala Gumniska", address="Gumniska 28")
    a.size = 7.3
    b = ev("Small", price="Wstęp wolny")  # no size assigned yet: worked out by the writer
    raw = build_calendar("Test", "d", [a, b])
    assert b"X-WIELKOSC:7.3\r\n" in raw
    cal = icalendar.Calendar.from_ical(raw)
    sizes = {str(v["summary"]): str(v["x-wielkosc"]) for v in cal.walk("VEVENT")}
    assert sizes == {"Big": "7.3", "Small": "0.7"}


def test_feeds_and_events_json_carry_the_size(tmp_path):
    from tarnow_events import pipeline

    settings = Settings(root=tmp_path, out_dir=tmp_path / "out", cache_dir=tmp_path / "cache", sources_file=tmp_path / "s.yaml",
                        gemini_api_key=None, gemini_models=[], ai_max_calls=0, ai_daily_limit=0, radius_km=50,
                        days_back=7, days_ahead=365, public_base_url="https://w.pl")
    configs = [SourceConfig("ebilet", "eBilet", "ebilet", "https://www.ebilet.pl/miasto/tarnow", group="bilety"),
               SourceConfig("teatr", "Teatr", "ics", "https://teatr.tarnow.pl", group="kultura")]
    start = datetime.now(TZ).replace(microsecond=0) + timedelta(days=10)
    show = ev("Koncert", sources=("teatr", "ebilet"), price="35-60 zł", loc="Arena Jaskółka Tarnów", start=start)
    talk = ev("Spotkanie", price="Wstęp wolny", cats=("spotkania",), start=start)
    for e in (show, talk):
        e.lat, e.lon = 50.0121, 20.9858
    pipeline.write_outputs(settings, [show, talk], configs, {})
    data = {d["title"]: d for d in json.loads((settings.out_dir / "events.json").read_text())}
    # 60 zł (1.2) + 2 sources (1.4) + eBilet (1) + Arena Jaskółka (2)
    assert data["Koncert"]["size"] == 5.6 and data["Spotkanie"]["size"] == 0.7
    for feed in ("wszystkie.ics", "tarnow.ics", "kategoria/koncerty.ics", "zrodlo/ebilet.ics"):
        cal = icalendar.Calendar.from_ical((settings.out_dir / feed).read_bytes())
        events = cal.walk("VEVENT")
        assert events and all("X-WIELKOSC" in v for v in events), feed
    raw = (settings.out_dir / "wszystkie.ics").read_bytes()
    assert b"X-WIELKOSC:5.6\r\n" in raw and b"X-WIELKOSC:0.7\r\n" in raw
