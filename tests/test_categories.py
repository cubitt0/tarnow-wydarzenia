"""Categories: what the title names outranks guesses; clubs, blood drives, long exhibitions, holidays."""

from datetime import datetime, timedelta

from tarnow_events.categorize import categorize, detect, is_junk
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.config import SourceConfig
from tarnow_events.sources.facebook import page_key

T = datetime(2026, 12, 12, 19, 0, tzinfo=TZ)


def cats(title, source_cats=None, default="inne", desc=None, place=None, days=1, venue=None, club=False, kids=False):
    e = Event(title=title, start=T, end=T + timedelta(days=days - 1) if days > 1 else None,
              source=SourceRef("a", "A", "https://a.pl/x"), description=desc, location_name=place)
    e.categories = source_cats or [default]
    categorize(e, default, from_source=e.categories != [default], venue=venue, club=club, kids=kids)
    return e.categories


def test_holiday_adjectives_are_weak():
    assert detect("III Sylwestrowy Bieg Sanguszków") == ["sport"]
    assert detect("Koncert Sylwestrowy") == ["koncerty"]
    assert detect("Mikołajkowy Turniej Szachowy")[0] == "sport" and "dzieci" not in detect("Mikołajkowy Turniej")
    assert detect("Mikołajkowa Fabryka Elfów") == ["dzieci"]  # nothing else named: the adjective counts
    assert detect("Sylwester na Rynku w Szczucinie") == ["imprezy"]
    assert "dzieci" in detect("Spotkanie ze Świętym Mikołajem")
    assert detect("MIKOŁAJKOWY WIECZÓR Z KIZOMBĄ") == ["imprezy"]


def test_keywords_no_false_matches():
    assert "dzieci" not in detect("150 zabytków na 150 lecie apteki rodziny Fusków")
    assert "koncerty" not in detect("Zespół Szkół im. Kopernika zaprasza")
    assert detect("Wieczory saunowe") == ["sport"]
    assert detect("Koncert Wiedeński „Operetki Czar!”")[0] == "koncerty"  # in the order the title names them
    assert detect("Pchli Targ w Pałacu Długoszów") == ["festiwale"]
    assert detect("Premiera książki „Z dziejów Ziemi Brzeskiej”") == ["spotkania"]


def test_title_outranks_source_guesses():
    assert cats("Jarmark Bożonarodzeniowy w Żabnie", ["imprezy"]) == ["festiwale"]  # the AI's "imprezy"
    assert cats("Tarnowskie Targi Budowlane", ["imprezy", "wystawy"]) == ["festiwale"]
    assert cats("Koncert Sylwestrowy", ["koncerty", "imprezy"]) == ["koncerty"]
    assert cats("Zwiedzanie Dworu Pendereckich", ["wystawy", "koncerty"]) == ["spotkania"]
    assert cats("Kolędowanie z Grupą Muzyczną STOLAT", ["wystawy"]) == ["koncerty"]
    assert cats("„Jezioro łabędzie” – spektakl baletowy", ["teatr", "koncerty"]) == ["teatr"]
    assert set(cats("Wiedeńskie polki i operetkowe szlagiery", ["koncerty", "teatr"])) == {"koncerty", "teatr"}
    assert cats("W blasku Betlejem | Noworoczny Koncert Kolęd Chóru SOLski", default="teatr") == ["koncerty"]
    # A party only when nothing better is known: a comedian the AI called "imprezy" is teatr (from the text).
    assert cats("Kacper Ruciński - Szósty raz ci mówię", ["imprezy", "teatr"]) == ["teatr"]
    assert cats("Tannenbaumfeuer – ognisko choinek", ["imprezy"]) == ["imprezy"]
    assert cats("Prawda | pokaz sylwestrowy", default="teatr") == ["teatr"]


def test_text_is_only_a_fallback():
    # A match report's "spotkanie" is the game.
    assert cats("AZS PWSZ Tarnów - Pogorzanka Pogorzyce", ["sport"], desc="Spotkanie w hali Akademii") == ["sport"]
    assert cats("Klimakterium 2", desc="x " * 196 + "przybywają świętować") == ["inne"]  # cut between words


def test_health_is_inne():
    assert cats("Akcja krwiodawstwa w Tarnowie", ["spotkania"]) == ["inne"]
    assert cats("Mikołajki z Sercem – Akcja Krwiodawstwa", ["dzieci"]) == ["inne"]
    assert cats("Mammobus w Wojniczu – bezpłatne badania mammograficzne") == ["inne"]


def test_long_exhibitions_and_art_sales():
    assert cats("Wernisaż wystawy „Wszystkiego szczyt”", default="spotkania", days=60) == ["wystawy"]
    assert cats("Katarzyna Kocot – Malarstwo", ["teatr"], days=40) == ["wystawy"]
    assert set(cats("Wernisaż wystawy fotografii", default="spotkania")) == {"wystawy", "spotkania"}  # the night
    assert cats("Świąteczny kiermasz sztuki w „Artece”", days=60) == ["wystawy"]
    assert cats("Kiermasz prac tarnowskich artystów", place="Galeria TSP", days=60) == ["wystawy"]
    assert cats("Świąteczny Kiermasz w Gorlicach", days=5) == ["festiwale"]


def test_christmas_eve_on_the_square_is_a_gathering():
    assert cats("Wigilia Tarnowska na Rynku", ["imprezy", "koncerty"]) == ["festiwale"]
    assert cats("Gorlicka Wigilia", ["uroczystosci"], place="Gorlicki Rynek") == ["festiwale"]
    assert cats("Opowieść wigilijna", default="teatr") == ["teatr"]


def test_clubs_and_venues():
    assert cats("❄️ ICE & VELVET 🥂", club=True) == ["imprezy"]
    assert cats("Koncert: DJ Antoine", club=True)[0] == "imprezy"
    assert cats("STARA CZACHA DYMI: FUTRO Z RYBY ✠ THELEMA", venue="koncerty") == ["koncerty"]
    assert cats("KARAOKE w Piwnicy", venue="koncerty") == ["imprezy"]  # the title says what it is
    assert cats("Stand-up: Kuba Wu", venue="koncerty") == ["teatr"]


def test_childrens_place_is_always_for_children():
    # A playroom's Christmas concert: a concert first, for children too.
    assert cats("Koncert świąteczny z Misiem Mozartem", venue="dzieci", kids=True) == ["koncerty", "dzieci"]
    assert cats("Bliżej przyrody - ślady i tropy", venue="dzieci", kids=True) == ["dzieci"]
    # Its parents' evening said "for grown-ups", still the playroom's: dzieci too.
    assert "dzieci" in cats("Przerwa na przygodę! - fantasy rpg dla dorosłych", venue="dzieci", kids=True)
    assert cats("Sensoplastyka", venue="dzieci", kids=True) == ["dzieci"]
    # Without the option, the place's kind is only the fallback.
    assert cats("Koncert świąteczny z Misiem Mozartem", venue="dzieci") == ["koncerty"]


def test_holidays_and_vouchers_are_no_events():
    for t in ["Wigilia Bożego Narodzenia", "Święta Bożego Narodzenia", "Boże Narodzenie drugi dzień",
              "Voucher koncertowy ECM KP 2027"]:
        assert is_junk(t), t
    for t in ["Orszak Trzech Króli", "Wigilia na Radłowskim Rynku", "Promocja tomiku Anny Kowalskiej",
              "Promocja książki „Polacy”", "Koncert Bożonarodzeniowy"]:
        assert not is_junk(t), t
    assert is_junk("Promocja -20% na buty")


def test_facebook_page_key():
    assert page_key("https://www.facebook.com/goldangelsnightclub/upcoming_hosted_events") == "goldangelsnightclub"
    assert page_key("https://www.facebook.com/profile.php?id=61585022370398&sk=upcoming_hosted_events") == "61585022370398"


def test_comedian_from_the_text():
    desc = ("🎤 Igor Kwiatkowski zaprasza na swój nowy program „Introwertyk”! Czekają Cię absurdalne historie o bigosie "
            "w kinie, czarodziejach w kuchni i niecodziennych sposobach na podryw. Humor, dystans i świetna zabawa!")
    assert cats("Igor Kwiatkowski - Introwertyk", desc=desc) == ["teatr"]
    assert cats("Łukasz Wolski - Testy nowego programu") == ["teatr"]
    assert detect("Wieczór pełen humoru i dobrej zabawy") == ["teatr"]
    assert detect("Koncert pełen humoru") == ["koncerty"]  # humour is weak: a concert stays a concert


def test_screening_does_not_merge_with_a_play_of_the_same_name():
    from tarnow_events.dedup import deduplicate
    play = Event(title="Opowieść wigilijna", start=T, source=SourceRef("bilety24", "B", "https://b.pl/1"),
                 town="Tarnów", lat=50.0121, lon=20.9858, location_name="Teatr")  # pinned to the town centre
    film = Event(title="Ebenezer Scrooge. Opowieść wigilijna (Multikino Tarnów)", start=T,
                 source=SourceRef("filmweb", "F", "https://f.pl/1"), town="Tarnów", lat=50.001192, lon=20.957393,
                 location_name="Multikino Tarnów", in_main=False)
    assert len(deduplicate([play, film], {})) == 2
    # The same screening a ticket shop lists among its events: one building, one event.
    shop = Event(title="LA PERRA", start=T, source=SourceRef("tm", "T", "https://t.pl/1"), town="Tarnów",
                 location_name="Kino Marzenie")
    kino = Event(title="LA PERRA (Kino Marzenie)", start=T, source=SourceRef("km", "K", "https://k.pl/1"),
                 town="Tarnów", location_name="Kino Marzenie", in_main=False)
    assert len(deduplicate([shop, kino], {})) == 1


def test_a_course_told_only_by_its_text():
    """"Mani&Gel - Stylizacja paznokci od podstaw" stood under Spotkania (user, 1.1.2027)."""
    nails = "Mani&Gel - Stylizacja paznokci od podstaw"
    assert cats(nails, desc="Kurs Mani&Gel. Zapraszamy na szkolenie dla początkujących.") == ["kursy"]
    assert cats("Tygodniowa szkoła stylizacji paznokci", desc="Zapraszamy na profesjonalny, 5-dniowy kurs stylizacji paznokci!") == ["kursy"]
    assert cats(nails, desc="Zapraszamy na warsztaty.") == ["spotkania"]
    assert cats("Wykład o historii", desc="Po wykładzie zaprosimy na szkolenie.") == ["spotkania"]  # the title says what it is
    assert cats("Muzyczny wieczór", ["koncerty"], desc="Kurs tańca i koncert.") == ["koncerty"]  # so does the source


def test_a_training_that_takes_listeners_stays_a_meeting():
    """A riding clinic: most come to watch the trainer, and Kursy are off on the calendar at first (user, 1.1.2027)."""
    lead = "Zapraszamy na dwudniowe szkolenie z trenerem jazdy.\n\n" + "Praca w małych grupach. " * 30
    for said in ("🐴 Jeździec - 1600 zł\n👤 Słuchacz 2 dni – 550 zł", "Słuchacz - 350 zł", "1700 zł jeździec / 500 zł słuchacz",
                 "✅ Zapraszamy również obserwatorów", "Dzieci zapraszamy w charakterze słuchaczy."):
        assert cats("JOE TURNER - Praca z młodym koniem", desc=lead + said) == ["spotkania"], said
    horse = "ALEX JARMUŁA - szkolenie Polska Szkoła Jazdy"  # its title says so too
    assert cats(horse, desc=lead + "Cena regularna – 900 zł\n👥 Słuchacz - 350 zł") == ["spotkania"]
    assert cats(horse, desc=lead) == ["kursy"]
    assert cats(horse, default="kursy", desc=lead + "Słuchacz - 350 zł") == ["kursy"]  # a source of courses only
    for said in ("Cena: 850 zł od osoby", "Słuchacze studiów dostają zniżkę.", "Polecamy słuchaczom szkół."):
        assert cats("Masaż logopedyczny", desc=lead + said) == ["kursy"], said
