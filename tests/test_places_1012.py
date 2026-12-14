"""Events shown only as "Tarnów" (10.12.2026): library branches, places named on the event's page or in its text,
a team's hall from its other home games, a loose title, events that are not in Tarnów at all."""

from datetime import datetime
from types import SimpleNamespace

from tarnow_events.dedup import fuller_title
from tarnow_events.geo import Geocoder, known_place, place_named
from tarnow_events.images import stated_place
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import borrow_home_halls, described_place, is_tarnow, locate
from tarnow_events.venues import match_venue


def ev(title, sid="s", **kw):
    return Event(title=title, start=datetime(2026, 12, 10, 15, tzinfo=TZ), source=SourceRef(sid, sid, f"https://x/{title}"),
                 **kw)


def test_library_branches_by_number():
    assert known_place("Filia nr 12")[1] == "ul. Klikowska 6"
    assert known_place("Filia nr 13")[1] == "ul. Starodąbrowska 4"
    assert known_place("Filia nr 1")[1] == "ul. Gumniska 28"  # not nr 12 or 13
    assert known_place("Czytelnia Czasopism")[1] == "ul. Krakowska 4"
    assert known_place("ul. Ks. W. Bajdy 27")[1] == "ul. Ks. Wojciecha Bajdy 27"
    assert known_place("Filia nr 21") is None


def test_branch_gets_its_address_and_pin(tmp_path):
    e = ev("Spotkanie Klubu", location_name="Filia nr 12", town="Tarnów")
    cfg = SimpleNamespace(town="Tarnów")
    locate(e, cfg, Geocoder(tmp_path, online=False), 50)
    assert e.address == "ul. Klikowska 6" and (e.lat, e.lon) == known_place("Filia nr 12")[0]


def test_pin_just_outside_the_city_takes_the_nearer_town(tmp_path):
    cfg = SimpleNamespace(town="Tarnów")
    # Facebook gave no town, the source's "Tarnów" stood in; the pin is 8.8 km west, in Wierzchosławice (13.12.2026)
    yoga = ev("Aktywnie Charytatywna Joga", location_name="Gminne Centrum Kultury w Wierzchosławicach", town="Tarnów",
              lat=50.013878364274, lon=20.862951140356)
    locate(yoga, cfg, Geocoder(tmp_path, online=False), 50)
    assert yoga.town == "Wierzchosławice" and not is_tarnow(yoga)
    dwor = ev("Dworskie Zimowe Smaki", location_name="Dworska 1, 33-113 Zgłobice, Poland", town="Tarnów",
              lat=49.97, lon=20.93)
    locate(dwor, cfg, Geocoder(tmp_path, online=False), 50)
    assert dwor.town == "Zgłobice"  # the postal code's town, not the nearest known one (Wojnicz)
    moscice = ev("Koncert", location_name="Centrum Sztuki Mościce", town="Tarnów", lat=50.0155, lon=20.9330)
    locate(moscice, cfg, Geocoder(tmp_path, online=False), 50)
    assert moscice.town == "Tarnów"  # inside the city


def test_village_at_the_city_edge_is_not_tarnow():
    # Facebook's place "Zbylitowska Góra", pinned 5.9 km from the Rynek, took the source's "Tarnów" (14.12.2026)
    from tarnow_events.geo import correct_tarnow
    assert correct_tarnow("Tarnów", "Zbylitowska Góra") == "Zbylitowska Góra"
    assert correct_tarnow("Tarnów", "Łętowice 227B, Tarnów") == "Łętowice"
    assert correct_tarnow("Tarnów", "Centrum Sztuki Mościce, ul. Traugutta 1") == "Tarnów"
    koszyce = ev("Spotkanie", location_name="Centrum Historii i Sztuki w Koszycach Małych", town="Koszyce Małe",
                 lat=50.0, lon=21.05)
    assert not is_tarnow(koszyce)
    assert is_tarnow(ev("Koncert", town=None, lat=50.0155, lon=20.9330))  # no town: the distance says


def test_rynek_w_tarnowie_is_the_rynek():
    e = ev("Koncert Sylwestrowy", location_name="Rynek w Tarnowie", town="Tarnów", lat=50.0121, lon=20.9858)
    assert match_venue(e).key == "rynek"


PORTAL = '<article><h2 id="x">{h}</h2><p>{p}</p></article>'


def test_place_on_its_own_line():
    html = ("<p><strong>Kiedy:</strong> sobota, 12 grudnia 2026 roku, godz. 18:00<br><strong>Gdzie:</strong> piwnica "
            "restauracji Ftarowski, Tarnów<br><strong>Cena:</strong> 295 zł</p>")
    assert stated_place(html) == ["piwnica restauracji Ftarowski", None, "Tarnów"]


def test_place_in_the_where_paragraph():
    html = PORTAL.format(h="Kiedy i gdzie odbędzie się wręczenie nagród?",
                        p="Wydarzenie zaplanowano na <strong>10 grudnia 2026 roku</strong> w <strong>Sali Lustrzanej w "
                          "Tarnowie</strong>.")
    assert stated_place(html) == ["Sala Lustrzana", "ul. Wałowa 10", "Tarnów"]
    assert place_named("w Sali Lustrzanej") == "Sala Lustrzana"


def test_far_city_in_the_where_paragraph():
    html = PORTAL.format(h="Kiedy i gdzie odbędzie się wydarzenie?",
                        p="Zawody zaplanowano na sobotę. Miejscem spotkania będzie ścianka wspinaczkowa w hali sportowej "
                          "Akademii Górniczo-Hutniczej w Krakowie. Organizatorem jest AZS Kraków.")
    assert stated_place(html) == [None, None, "Kraków"]


def test_coordinates_of_another_tarnow():
    html = ("<p>9 stycznia (sobota), godz. 14:00<br>Miejsce: FFw Tarnow (współrzędne: 53.778264642695, 12.01621055603)"
            "<br>Bilety/wstęp: brak informacji</p>")
    place = stated_place(html)
    assert place[0] == "FFw Tarnow" and place[3:] == [53.778264642695, 12.01621055603]


def test_place_from_the_text_when_facebook_says_only_the_city():
    e = ev("Listy starego diabła do młodego / Tarnów", location_name="Tarnów", town="Tarnów", lat=50.0123, lon=20.989,
           description="Monodram.\n\n📍 Sala Koncertowa Zespołu Szkół Muzycznych w Tarnowie, Tarnów\n\n📅 17.12.2026")
    assert described_place(e)
    assert e.location_name == "Sala Koncertowa Zespołu Szkół Muzycznych w Tarnowie" and e.lat is None
    game = ev("TROP LIGA", location_name="Tarnów", town="Tarnów", lat=50.0123, lon=20.989,
              description="Kiedy: piątek\nGdzie: Tarnów\nCena: 149 zł")
    assert not described_place(game) and game.lat == 50.0123
    venue = ev("Koncert", location_name="Maranto Vibe", town="Tarnów", description="📍 Gdzie indziej 5, Tarnów")
    assert not described_place(venue)  # the source named a place: it stays


def test_a_pinned_note_is_not_a_place():
    # Facebook's freeform place "Tarnów, plac Sobieskiego" lost to the text's "📌 Już niebawem spotykamy się…" (13.12.2026)
    square = ev("13 grudnia - manifestacja w Tarnowie", location_name="Tarnów, plac Sobieskiego", town="Tarnów",
                lat=50.01202, lon=20.9848, description="❗ Wychodzimy na ulice!\n\n📌 Już niebawem spotykamy się w Tarnowie na "
                                                         "manifestacji\n\n📌 Tarnów, plac Sobieskiego")
    assert not described_place(square) and square.location_name == "Tarnów, plac Sobieskiego"
    note = ev("Manifestacja", location_name="Tarnów", town="Tarnów", lat=50.0123, lon=20.989,
              description="📌 Już niebawem spotykamy się w Tarnowie na manifestacji")
    assert not described_place(note) and note.location_name == "Tarnów"
    street = ev("Spotkanie", location_name="Tarnów", town="Tarnów", lat=50.0123, lon=20.989,
                description="📌 ul. Wałowa 10, Tarnów")
    assert described_place(street) and street.address == "ul. Wałowa 10"
    labelled = ev("Spotkanie", location_name="Tarnów", town="Tarnów", lat=50.0123, lon=20.989,
                  description="📌 Miejsce: Klub Muzyczny Kaczka, Tarnów")
    assert described_place(labelled) and labelled.location_name == "Klub Muzyczny Kaczka"


def test_home_hall_from_the_teams_other_game():
    known = ev("AZS PWSZ Tarnów - Pogorzanka Pogorzyce", sid="sport", categories=["sport"],
               location_name="hala Akademii Tarnowskiej", address="ul. Mickiewicza 8", town="Tarnów")
    bare = ev("AZS PWSZ Tarnów - SKS Futsal Team II Wierzbno", sid="sport", categories=["sport"], town="Tarnów")
    other = ev("TS Iskra Tarnów - KS Tyniec", sid="sport", categories=["sport"], town="Tarnów")
    assert borrow_home_halls([bare, known, other]) == 1
    assert bare.address == "ul. Mickiewicza 8" and other.location_name is None


def test_loose_title_gives_way():
    first = ev("Spotkanie Klubu „13”", priority=80)
    short = ev("Spotkanie o Małgorzacie Hillar")
    long = ev("Spotkanie Klubu Literackiego „13” o Małgorzacie Hillar w Tarnowie")
    assert fuller_title(first, [first, short, long]) == "Spotkanie o Małgorzacie Hillar"
    play = ev("Dziady", priority=80)
    assert fuller_title(play, [play, ev("Spektakl Dziady w Teatrze")]) == "Dziady"
