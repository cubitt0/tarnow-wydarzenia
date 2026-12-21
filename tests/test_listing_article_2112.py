"""An event the AI gave the news list's address (tarnow.pl's carousel, 21.12.2026), from an answer kept before batches
recorded which articles they read: the article naming the title's words, the newest seen by the day the answer came."""

from datetime import date, datetime

from tarnow_events.config import Settings, SourceConfig
from tarnow_events.dedup import norm_title
from tarnow_events.models import TZ
from tarnow_events.sources.rss import RssSource

LISTING = "https://www.tarnow.pl/Dla-mieszkancow/Aktualnosci"
FAIR = LISTING + "/Miasto/Kiermasz-swiateczny-na-rynku"
SOON = LISTING + "/Miasto/Wkrotce-Kiermasz-Swiateczny"
CHOIR = LISTING + "/Miasto/Tarnowski-Chor-Anielski"


def ts(d: int) -> float:
    return datetime(2026, 12, d, 9, 0, tzinfo=TZ).timestamp()


ARTS = [("Kiermasz świąteczny na rynku", FAIR, norm_title(
            "Na rynku przez cały czas trwania Miasteczka Świątecznego działa karuzela wenecka. Mogą z niej skorzystać "
            "dzieci do 12. roku życia codziennie w godz. od 12 do 20."), ts(16)),
        ("Wkrótce Kiermasz Świąteczny", SOON, norm_title("Na rynku stanie karuzela wenecka dla dzieci."), ts(8)),
        ("Tarnowski Chór Anielski", CHOIR, norm_title("Śpiewamy kolędy na rynku przy choince."), ts(15))]


def src() -> RssSource:
    return RssSource(SourceConfig(id="t", name="T", type="rss", url=LISTING), Settings.from_env())


def test_kept_answer_with_the_list_address_takes_the_newest_article_naming_it():
    item = {"title": "Karuzela wenecka na rynku", "url": LISTING, "_read": date(2026, 12, 16)}
    assert src()._article_url(item, ARTS) == FAIR


def test_an_article_seen_after_the_answer_is_not_its_source():
    item = {"title": "Karuzela wenecka na rynku", "url": LISTING, "_read": date(2026, 12, 9)}
    assert src()._article_url(item, ARTS) == SOON


def test_two_title_words_are_not_enough_without_the_batch():
    item = {"title": "Karuzela przy choince", "url": LISTING, "_read": date(2026, 12, 16)}
    assert src()._article_url(item, ARTS) == LISTING


def test_kept_answer_with_no_address_is_the_lists_too():
    """The live carousel (21.12.2026): the AI gave no address, the event fell back to the source's page, the list."""
    item = {"title": "Karuzela wenecka na rynku", "_read": date(2026, 12, 16)}
    assert src()._article_url(item, ARTS) == FAIR
    assert src()._article_url({"title": "Karuzela przy choince", "_read": date(2026, 12, 16)}, ARTS) is None
