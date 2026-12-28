"""An answer with no events for a text that had some to come: the ones known stay and the next build asks again
(a club's trips were off the calendar for a week after its feed was read again, 28.12.2026)."""

from datetime import date, datetime, timedelta
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from tarnow_events import ai as ai_mod
from tarnow_events.config import Settings, SourceConfig
from tarnow_events.models import TZ
from tarnow_events.sources import html_ai as html_mod
from tarnow_events.sources import rss as rss_mod

FEED = "https://klub.example.org/feed/"
PAGE = "https://klub.example.org/kalendarz"
SOON = (date.today() + timedelta(days=60)).isoformat()
LATER = (date.today() + timedelta(days=90)).isoformat()
PAST = (date.today() - timedelta(days=5)).isoformat()


def link(name: str) -> str:
    return f"https://klub.example.org/{name}/"


def event(title: str, day: str, url: str) -> dict:
    return {"title": title, "start": day, "url": url, "location_name": "Klub", "town": "Tarnów", "public_event": True}


def feed(*posts: tuple[str, str]) -> bytes:
    when = format_datetime(datetime.now(TZ) - timedelta(days=2))
    items = "".join(f"<item><title>{t}</title><link>{link(n)}</link><pubDate>{when}</pubDate>"
                    f"<description>{t}: wyjazd {SOON}, zapisy w klubie do {LATER}.</description></item>" for n, t in posts)
    return f'<rss version="2.0"><channel><title>K</title>{items}</channel></rss>'.encode()


@pytest.fixture
def club(tmp_path, monkeypatch):
    """.answers: what the AI says next (None: the request fails), .asked: how many requests there were."""
    settings = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                        gemini_api_key="k", gemini_models=["m"], ai_max_calls=100, ai_daily_limit=100, radius_km=50,
                        days_back=7, days_ahead=365, public_base_url="https://x.example.org")
    c = SimpleNamespace(settings=settings, answers=[], asked=0, body=feed(("morze", "Wczasy nad morzem"), ("gory", "Wyjazd w góry")))

    def generate(self, prompt, *a, **k):
        c.asked += 1
        got = c.answers.pop(0)
        return None if got is None else {"events": got}
    monkeypatch.setattr(ai_mod.Gemini, "_generate", generate)
    monkeypatch.setattr(ai_mod.Gemini, "budget_left", lambda self, *a, **k: True)
    for mod in (rss_mod, html_mod):
        monkeypatch.setattr(mod, "gemini", ai_mod.Gemini)
        monkeypatch.setattr(mod.http, "get", lambda url, **k: SimpleNamespace(content=c.body, text=str(c.body)))

    def read(*answers, forget=False, kind=rss_mod.RssSource, url=FEED, **options):
        c.answers[:] = answers
        src = kind(SourceConfig("klub", "Klub", "rss", url, options=options), settings)
        if forget:
            src.forget_ai()
        return sorted(e.title for e in src.fetch())
    c.read = lambda *a, **k: read(*a, fetch_full=False, **k)
    c.page = lambda *a, **k: read(*a, kind=html_mod.HtmlAiSource, url=PAGE, refresh_hours=0, own_pages=False, **k)
    return c


SEA, HILLS = event("Wczasy nad morzem", SOON, link("morze")), event("Wyjazd w góry", LATER, link("gory"))
BOTH = ["Wczasy nad morzem", "Wyjazd w góry"]


def test_the_same_feed_asked_again_with_no_events_keeps_the_known_ones(club):
    assert club.read([SEA, HILLS]) == BOTH
    assert club.read() == BOTH and club.asked == 1  # nothing new: no request
    assert club.read([], forget=True) == BOTH and club.asked == 2  # really asked, not the saved answer
    assert club.read([SEA, HILLS]) == BOTH and club.asked == 3  # asked again by itself
    assert club.read() == BOTH and club.asked == 3


def test_no_events_three_times_in_a_row_is_believed(club):
    club.read([SEA, HILLS])
    assert club.read([], forget=True) == BOTH
    assert club.read([]) == BOTH
    assert club.read([]) == []
    assert club.read() == [] and club.asked == 4  # and not asked any more


def test_only_the_article_that_lost_its_events_is_asked_again(club):
    club.read([SEA, HILLS])
    assert club.read([HILLS], forget=True) == BOTH
    assert club.read([SEA]) == BOTH and club.asked == 3
    assert club.read() == BOTH and club.asked == 3


def test_a_new_answer_with_other_events_is_taken_at_once(club):
    club.read([SEA, HILLS])
    moved = event("Wczasy nad jeziorem", SOON, link("morze"))
    assert club.read([moved, HILLS], forget=True) == ["Wczasy nad jeziorem", "Wyjazd w góry"]


def test_past_events_and_articles_that_never_had_any_are_not_asked_again(club):
    club.read([event("Wczasy nad morzem", PAST, link("morze"))])
    club.read([], forget=True)
    club.read()
    assert club.asked == 2


def test_an_event_with_the_feeds_address_is_not_every_articles(club):
    """The other article of the old answer never had an event: it is not taken for one that lost its own."""
    club.read([{**SEA, "url": FEED}])
    assert club.read([{**SEA, "url": FEED}], forget=True) == BOTH[:1]
    assert club.read() == BOTH[:1] and club.asked == 2


def test_a_failed_request_keeps_the_known_events(club):
    club.read([SEA, HILLS])
    assert club.read(None, forget=True) == BOTH
    assert club.read([SEA, HILLS]) == BOTH and club.asked == 3


def page(note: str) -> str:
    return f"<html><body><main><h1>Kalendarz klubu</h1><p>{note} Wczasy nad morzem {SOON}, zapisy w biurze klubu do {LATER}.</p></main></body></html>"


def test_a_page_with_no_events_read_keeps_the_known_ones(club):
    club.body = page("Zapraszamy.")
    assert club.page([{**SEA, "url": PAGE}]) == BOTH[:1]
    club.body = page("Zapraszamy wszystkich.")
    assert club.page([]) == BOTH[:1]
    assert club.page([]) == BOTH[:1] and club.asked == 3
    assert club.page([]) == []
    assert club.page() == [] and club.asked == 4


def test_a_page_forgotten_on_purpose_is_really_asked_again(club):
    club.body = page("Zapraszamy.")
    assert club.page([]) == []
    assert club.page([{**SEA, "url": PAGE}], forget=True) == BOTH[:1] and club.asked == 2
