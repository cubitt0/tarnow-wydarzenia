from datetime import datetime, timedelta

from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.prices import Price, price_parts

B24 = "https://www.bilety24.pl/teatr/1151-byc-jak-krawczyk-161112?id=1005639"


def test_prices_are_tidied_into_one_amount():
    assert price_parts("od 53,00 pln", B24) == Price("od 53 zł", "bilety24.pl", "Kup bilet", False)
    assert price_parts("127.44 PLN", None).amount == "127,44 zł"
    assert price_parts("35 zł – 60 zł", None) == Price("35–60 zł", None, None, False)
    # The source's own words stay under the figure when they say more.
    p = price_parts("normalny - 50 zł, ulgowy - 45 zł", None)
    assert (p.amount, p.detail) == ("45–50 zł", "normalny - 50 zł, ulgowy - 45 zł")
    assert price_parts("Bilet normalny od 12 zł do 20 zł, ulgowy od 9 zł do 15 zł", None).amount == "9–20 zł"
    assert price_parts("55 zł / 1,5 h", None).amount == "55 zł"  # "1,5 h" is not money
    assert price_parts("Free – 30 zł", None).amount == "0–30 zł"


def test_free_words_and_ticket_link_only():
    for text in ("Wstęp wolny", "Free", "0 PLN", "Udział bezpłatny"):
        assert price_parts(text, None) == Price("Wstęp wolny", None, None, True), text
    assert price_parts("Wstęp wolny", "https://competit.pl/zgloszenie/72956/") == \
        Price("Wstęp wolny", "Zapisy: competit.pl", "Zapisz się", True)
    assert price_parts("Bilety dostępne na miejscu", None) == Price("Bilety dostępne na miejscu", None, None, False, words=True)
    assert price_parts(None, "https://www.ebilet.pl/x") == Price("Bilety online", "ebilet.pl", "Kup bilet", False)
    assert price_parts("Wstęp wolny", "https://www.bilety24.pl/teatr/1151-kopciuszek-150478") == \
        Price("Wstęp wolny", "Wejściówki: bilety24.pl", "Zarezerwuj", True)  # free tickets from a shop
    assert price_parts(None, None) is None
    assert price_parts("50 zł", B24, can_buy=False).action is None  # cancelled or over: no button


def test_event_page_has_the_ticket_box_with_the_shops_button(tmp_path):
    from tarnow_events.seo import write_seo
    start = datetime(2026, 12, 5, 18, 0, tzinfo=TZ)
    e = Event(title="Być jak Krawczyk", start=start, end=start + timedelta(minutes=90), town="Tarnów",
              location_name="Teatr im. Ludwika Solskiego", price="od 53,00 pln", tickets=B24, categories=["teatr"],
              source=SourceRef("b24", "Bilety24", B24))
    e.uid = "u1abcdef@x"
    pages = write_seo(tmp_path, "https://example.pl", [e], start - timedelta(days=1))
    page = (tmp_path / pages[e.uid] / "index.html").read_text()
    assert 'class="cbox"' in page and "od 53 zł" in page and 'class="cbuy" href="https://www.bilety24.pl/' in page
    assert 'class="cta"' not in page  # the big black "Kup bilet" button is gone: it is in the box
    assert page.index('class="pbox"') < page.index('class="cbox"') < page.index('class="actions"')
