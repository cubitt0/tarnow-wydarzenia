"""A listing whose address carries today's date ("?start={today}") keeps its stored answer from day to day: on a
day with no AI budget left an arts centre's listing gave 0 events (22.12.2026), its answer filed under the day
before's address."""
import hashlib
import time
from datetime import date, timedelta
from types import SimpleNamespace

from tarnow_events.ai import PROMPT_VERSION
from tarnow_events.config import SourceConfig
from tarnow_events.sources import html_ai
from tarnow_events.sources.base import expand_url
from tarnow_events.sources.html_ai import HtmlAiSource

TEMPLATE = "https://centre.example/wydarzenia?start={today}&end={today+365}"
PAGE = "<html><body><main>" + "<p>Koncert kolęd w sali głównej, 10 stycznia 2027, godz. 18:00.</p>" * 3 + "</main></body></html>"
EVENT = {"title": "Koncert kolęd", "start": "2027-01-10T18:00", "url": None}


class FakeAi:
    def __init__(self, stored: dict):
        self.stored, self.cache_hits, self.stale_reuses, self.last_ok = stored, 0, 0, True

    def page_state(self, key):
        return self.stored.get(key)

    def load(self, result):
        return result

    def budget_left(self):
        return False

    def remember_page(self, key, text_hash, items):
        self.stored[key] = {"text": text_hash, "result": items, "ts": time.time()}


def source():
    return HtmlAiSource(SourceConfig(id="centre", name="Centre", type="html_ai", url=TEMPLATE, options={}),
                        SimpleNamespace())


def run(monkeypatch, stored):
    ai = FakeAi(stored)
    monkeypatch.setattr(html_ai, "gemini", lambda settings: ai)
    monkeypatch.setattr(html_ai.http, "get", lambda url, **kw: SimpleNamespace(text=PAGE))
    monkeypatch.setattr(HtmlAiSource, "_from_own_pages", lambda self, items, page, ai, refresh: [(i, None, None) for i in items])
    return list(source().fetch())


def test_same_key_every_day():
    s = source()
    assert s.cfg.url == expand_url(TEMPLATE) and "{today" not in s.cfg.url
    assert s._page_key(s.cfg.url, PROMPT_VERSION) == s._page_key(TEMPLATE, PROMPT_VERSION)


def test_answer_under_yesterdays_address_still_found(monkeypatch):
    yesterday = expand_url(TEMPLATE, on=date.today() - timedelta(days=1))
    key = hashlib.sha256(f"{PROMPT_VERSION}|centre|{yesterday}".encode()).hexdigest()[:24]
    stored = {key: {"text": "other", "result": [EVENT], "ts": time.time() - 86400}}
    events = run(monkeypatch, stored)
    assert [e.title for e in events] == ["Koncert kolęd"]


def test_nothing_stored_nothing_given(monkeypatch):
    assert run(monkeypatch, {}) == []
