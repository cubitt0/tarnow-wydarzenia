"""Events shown only as "Tarnów" (10.12.2026): library branches, places named on the event's page or in its text,
a team's hall from its other home games, a loose title, events that are not in Tarnów at all."""

from datetime import datetime
from types import SimpleNamespace

from tarnow_events.dedup import fuller_title
from tarnow_events.geo import Geocoder, known_place, place_named
from tarnow_events.images import stated_place
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import borrow_home_halls, described_place, locate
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


def test_rynek_w_tarnowie_is_the_rynek():
    e = ev("Koncert Sylwestrowy", location_name="Rynek w Tarnowie", town="Tarnów", lat=50.0121, lon=20.9858)
    assert match_venue(e).key == "rynek"


WROTA = '<article><h2 id="x">{h}</h2><p>{p}</p></article>'


def test_place_on_its_own_line():
    html = ("<p><strong>Kiedy:</strong> sobota, 12 grudnia 2026 roku, godz. 18:00<br><strong>Gdzie:</strong> piwnica "
            "restauracji Ftarowski, Tarnów<br><strong>Cena:</strong> 295 zł</p>")
    assert stated_place(html) == ["piwnica restauracji Ftarowski", None, "Tarnów"]


def test_place_in_the_where_paragraph():
    html = WROTA.format(h="Kiedy i gdzie odbędzie się wręczenie nagród?",
                        p="Wydarzenie zaplanowano na <strong>10 grudnia 2026 roku</strong> w <strong>Sali Lustrzanej w "
                          "Tarnowie</strong>.")
    assert stated_place(html) == ["Sala Lustrzana", "ul. Wałowa 10", "Tarnów"]
    assert place_named("w Sali Lustrzanej") == "Sala Lustrzana"


def test_far_city_in_the_where_paragraph():
    html = WROTA.format(h="Kiedy i gdzie odbędzie się wydarzenie?",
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


def test_home_hall_from_the_teams_other_game():
    known = ev("AZS PWSZ Tarnów - Pogorzanka Pogorzyce", sid="sport", categories=["sport"],
               location_name="hala Akademii Tarnowskiej", address="ul. Mickiewicza 8", town="Tarnów")
    bare = ev("AZS PWSZ Tarnów - SKS Futsal Team II Wierzbno", sid="sport", categories=["sport"], town="Tarnów")
    other = ev("TS Iskra Tarnów - KS Tyniec", sid="sport", categories=["sport"], town="Tarnów")
    assert borrow_home_halls([bare, known, other]) == 1
    assert bare.address == "ul. Mickiewicza 8" and other.location_name is None


def test_loose_title_gives_way():
    lib = ev("Spotkanie Klubu „13”", priority=80)
    tm = ev("Spotkanie o Małgorzacie Hillar")
    wrota = ev("Spotkanie Klubu Literackiego „13” o Małgorzacie Hillar w Tarnowie")
    assert fuller_title(lib, [lib, tm, wrota]) == "Spotkanie o Małgorzacie Hillar"
    play = ev("Dziady", priority=80)
    assert fuller_title(play, [play, ev("Spektakl Dziady w Teatrze")]) == "Dziady"
