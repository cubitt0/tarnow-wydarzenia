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


def test_articles_known_by_headline_only_get_their_pages_text(tmp_path, monkeypatch):
    """tarnow.pl has no feed: the list gives headlines only, every stored article's text was empty and the lookup by
    title words never found one (21.12.2026). Their pages' text is stored; a teaser never replaces it again."""
    import json
    from types import SimpleNamespace

    from tarnow_events.sources import rss as rss_mod
    stalls = " Na stoiskach wyroby rękodzielnicze, ozdoby świąteczne, kosmetyki naturalne i ceramika." * 4
    pages = {FAIR: "Przypomnijmy, że do 22 grudnia na rynku dostępna jest karuzela wenecka." + stalls,
             CHOIR: "Śpiewamy kolędy na rynku przy choince." + stalls}
    asked = []

    def read(sid, opts, links, cache_dir, max_reads=60, current=None):
        asked.append(list(links))
        return {link: pages[link] for link in links if link in pages}
    monkeypatch.setattr(rss_mod, "read_articles", read)
    (tmp_path / "rss-articles-t.json").write_text(json.dumps({SOON: ["Wkrótce Kiermasz Świąteczny", "", ts(8), None, []]}))
    feed = SimpleNamespace(entries=[{"title": "Kiermasz świąteczny na rynku", "link": FAIR, "summary": ""},
                                    {"title": "Tarnowski Chór Anielski", "link": CHOIR, "summary": ""}])
    arts = src()._remember_articles(feed, tmp_path)
    texts = {link: text for _, link, text, _ in arts}
    assert "karuzela wenecka" in texts[FAIR] and "koledy" in texts[CHOIR] and texts[SOON] == ""
    item = {"title": "Karuzela wenecka na rynku", "_read": date.today()}
    assert src()._article_url(item, arts) == FAIR
    pages.clear()
    again = {link: text for _, link, text, _ in src()._remember_articles(feed, tmp_path)}
    assert "karuzela wenecka" in again[FAIR]  # the empty headline-only entry does not wipe it
    assert asked[-1] == [SOON]  # only what is still short is asked for
