"""Reported 20.12.2026: events whose text gives no date were put on the day the AI read them: Ryglice's list of yearly
events ("Dożynki Gminne", a June festival) and an article about Michał Bajor's recital, all "today"."""

from datetime import date

from tarnow_events.sources.base import says_day, undated

DAY = date(2026, 12, 20)  # a Sunday


def test_a_text_naming_the_day_in_any_usual_way():
    for text in ("Koncert 20 grudnia o 18:00", "Jarmark 18–20 grudnia na rynku", "w dniach 19-20 grudnia",
                 "Termin: 20.12.2026", "termin 20 12", "2026-12-20", "Zapraszamy w niedzielę!", "dziś wieczorem",
                 "Już w ten weekend serdecznie zapraszamy", "Karuzela czynna codziennie do 22 grudnia"):
        assert says_day(text, DAY), text


def test_a_text_without_the_day():
    for text in ("Impreza cykliczna Dożynki Gminne.", "Michał Bajor wystąpi z recitalem Jeszcze…",
                 "Koncert 21 grudnia", "Spotkanie 2.12", "120 lat tradycji"):
        assert not says_day(text, DAY), text


def test_only_an_event_on_the_day_it_was_read_is_doubted():
    assert undated("2026-12-20", DAY, "Impreza cykliczna Dożynki Gminne.")
    assert undated("2026-12-20T00:00", DAY, "Michał Bajor wystąpi z recitalem.")
    assert not undated("2026-12-20T18:00", DAY, "Koncert w niedzielę o 18:00")
    assert not undated("2027-10-01", DAY, "Michał Bajor wystąpi 1 października")  # another day: as it was
    assert not undated(None, DAY, "")


def test_a_text_pointing_to_its_programme_gets_that_page_as_a_second_link():
    from types import SimpleNamespace
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.base import Source, details_link
    article = ("https://bochnianin.pl/166132/kiermasz-bozonarodzeniowy-w-bochni-2026-swiateczne-atrakcje-na-rynku-"
               "od-18-do-20-grudnia-program/")
    text = ("W dniach 18-20 grudnia na Rynku w Bochni odbędzie się Kiermasz Bożonarodzeniowy. W programie znalazły się "
            f"świąteczne stoiska. Szczegółowy program [TUTAJ]({article}).")
    src = Source(SourceConfig(id="b", name="Bochnianin", type="rss", url="https://bochnianin.pl/"), SimpleNamespace())
    ev = src.make_event(title="Kiermasz", start="2026-12-18", url="https://bochnianin.pl/events/kiermasz/", description=text)
    assert [r.url for r in ev.all_sources()] == ["https://bochnianin.pl/events/kiermasz/", article]
    assert ev.sources[1].source_name == "Szczegóły (bochnianin.pl)"
    # A sign-up form is read since 21.12.2026 (documents.py): its description gives the hours and the price
    assert details_link("Zapisy: [formularz](https://forms.gle/x).", None) == "https://forms.gle/x"
    assert details_link("Regulamin i program: [regulamin](https://x.pl/regulamin.pdf).", None) is None  # the rules
    assert details_link("Plakat z programem: [plakat](https://x.pl/plakat.jpg).", None) is None  # a picture
    assert details_link("Więcej informacji [na stronie](https://ck.pl/a).", "https://ck.pl/a") is None  # itself


def test_word_forms_roman_months_and_the_text_around_a_listing_s_title():
    """Review 21.12.2026: "Sobótkowe" read as Saturday, "20.XII" not read as a date, one "dziś" on a page let all through."""
    from tarnow_events.sources.base import around_title
    sat = date(2026, 12, 19)
    assert not says_day("Sobótkowe Święto Młodości", sat) and says_day("w sobotę wieczorem", sat)
    assert not says_day("Koncert w Śródmieściu", date(2026, 12, 23)) and says_day("w środę", date(2026, 12, 23))
    assert says_day("Koncert 20.XII.2026", DAY) and says_day("20 XII", DAY) and not says_day("20.XI", DAY)
    page = ("Dożynki Gminne. Impreza cykliczna, coroczne święto plonów w Ryglicach. " + "x " * 600 +
            "Jarmark dziś na rynku od 10:00.")
    assert not says_day(around_title(page, "Dożynki Gminne"), DAY)  # the other event's "dziś" is far away
    assert says_day(around_title(page, "Jarmark na rynku"), DAY)
    assert around_title("tekst", "Nieobecny Tytuł") == "tekst"
