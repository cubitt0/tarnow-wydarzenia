"""html_ai reads each event's own page (user, 21.12.2026: the AI reads articles, never teasers): a listing's line gives
the name and the day, the event's page the hall, the hours and the price."""
import json

import httpx

from tarnow_events import http as http_mod
from tarnow_events.config import Settings, SourceConfig
from tarnow_events.sources import html_ai as html_ai_mod

LISTING = """<html><body><main><h2>Nadchodzące wydarzenia</h2>
<div class="ev"><a href="/wydarzenia/koncert-serc/">XV Koncert Skrzyszowskich Serc</a> 7 lutego 2030</div>
<div class="ev"><a href="/wydarzenia/jarmark/">Jarmark Wielkanocny</a> 12 kwietnia 2030</div>
<div class="ev"><a href="https://www.facebook.com/events/1/">Bal Karnawałowy</a> 1 lutego 2030</div>
</main></body></html>"""
CONCERT = """<html><body><main><h1>XV Koncert Skrzyszowskich Serc</h1>
<p>Już 7 lutego 2030 r. po raz XV zagra koncert charytatywny w Skrzyszowie. Wystąpią Elektryczne Gitary i Skolim.</p>
<p>Bilety w cenie 70 zł do nabycia w bibliotekach gminy.</p>
<p>7 lutego 2030 r., hala sportowa przy Szkole Podstawowej nr 1 w Skrzyszowie, godz. 18:00</p>
<aside>Polecamy też: Wieczór poezji 9 lutego 2030</aside></main></body></html>"""
FAIR = "<html><body><main><p>Jarmark</p></main></body></html>"  # too short to be an article
HALL = "hala sportowa przy Szkole Podstawowej nr 1"


def _source(tmp_path, monkeypatch, budget=True, **options):
    pages = {"https://gckib.pl/kalendarz/": LISTING, "https://gckib.pl/wydarzenia/koncert-serc/": CONCERT,
             "https://gckib.pl/wydarzenia/jarmark/": FAIR}
    fetched = []

    def get(url, **kw):
        fetched.append(url)
        return httpx.Response(200, text=pages[url])

    monkeypatch.setattr(http_mod, "get", get)

    class AI:
        cache_dir = tmp_path / "ai"
        store: dict = {}
        pages_state: dict = {}
        asked: list = []
        last_ok = True
        cache_hits = stale_reuses = 0

        def budget_left(self):
            return budget

        def load(self, key):
            return self.store.get(key)

        def page_state(self, key):
            return self.pages_state.get(key)

        def remember_page(self, key, digest, events):
            self.store[f"page-{key}-{digest}"] = events
            self.pages_state[key] = {"ts": 1.9e9, "text": digest, "result": f"page-{key}-{digest}"}

        def extract_events(self, *, text, source, url, default_location, key=None):
            AI.asked.append(text)
            if "każdy blok poniżej" in text:  # the events' own pages
                answer = [{"title": "XV Koncert Skrzyszowskich Serc", "start": "2030-02-07T18:00", "price": "70 zł",
                           "location_name": HALL, "url": "https://gckib.pl/wydarzenia/koncert-serc/"},
                          {"title": "Wieczór poezji", "start": "2030-02-09", "url": "https://gckib.pl/wydarzenia/koncert-serc/"}]
            else:  # the listing
                answer = [{"title": "XV Koncert Skrzyszowskich Serc", "start": "2030-02-07", "url": "/wydarzenia/koncert-serc/"},
                          {"title": "Jarmark Wielkanocny", "start": "2030-04-12", "url": "/wydarzenia/jarmark/"},
                          {"title": "Bal Karnawałowy", "start": "2030-02-01", "url": "https://www.facebook.com/events/1/",
                           "location_name": "Remiza OSP"}]
            if key:
                self.store[key] = answer
            return answer

    AI.cache_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(html_ai_mod, "gemini", lambda settings: AI())
    settings = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                        gemini_api_key="k", gemini_models=["m"], ai_max_calls=9, ai_daily_limit=9, radius_km=50,
                        days_back=7, days_ahead=3650, public_base_url="https://x.pl")
    cfg = SourceConfig("gckib", "GCKiB Skrzyszów", "html_ai", "https://gckib.pl/kalendarz/", town="Skrzyszów",
                       options={"ignore_jsonld": True, **options})
    return html_ai_mod.HtmlAiSource(cfg, settings), AI, fetched


def test_an_event_comes_from_its_own_page(tmp_path, monkeypatch):
    src, AI, fetched = _source(tmp_path, monkeypatch)
    events = {e.title: e for e in src.fetch()}
    concert = events["XV Koncert Skrzyszowskich Serc"]
    assert concert.location_name == HALL and concert.price == "70 zł" and concert.start.hour == 18
    assert concert.source.url == "https://gckib.pl/wydarzenia/koncert-serc/"
    assert "Wieczór poezji" not in events  # the page only recommends it
    assert events["Jarmark Wielkanocny"].start.day == 12  # its page is no article: as the listing gives it
    assert events["Bal Karnawałowy"].location_name == "Remiza OSP"  # Facebook's page is not the organiser's
    assert "https://www.facebook.com/events/1/" not in fetched
    assert sum("każdy blok poniżej" in t for t in AI.asked) == 1

    AI.asked.clear()  # next build: the pages' answers from the cache
    events = {e.title: e for e in src.fetch()}
    assert events["XV Koncert Skrzyszowskich Serc"].location_name == HALL and not AI.asked


def test_no_budget_or_opted_out_keeps_the_listing(tmp_path, monkeypatch):
    src, AI, _ = _source(tmp_path, monkeypatch, own_pages=False)
    events = {e.title: e for e in src.fetch()}
    assert events["XV Koncert Skrzyszowskich Serc"].location_name != HALL
    assert not any("każdy blok poniżej" in t for t in AI.asked)

    # Next build reads the pages, with no AI budget left: the listing's answer (cached) and its events stand.
    src2, AI2, _ = _source(tmp_path, monkeypatch, budget=False)
    AI2.store, AI2.pages_state = AI.store, AI.pages_state
    events = {e.title: e for e in src2.fetch()}
    assert set(events) == {"XV Koncert Skrzyszowskich Serc", "Jarmark Wielkanocny", "Bal Karnawałowy"}
    assert events["XV Koncert Skrzyszowskich Serc"].location_name != HALL and not AI2.asked
    pages = json.loads((tmp_path / "ai" / "rss-full-gckib.json").read_text())
    assert HALL in pages["https://gckib.pl/wydarzenia/koncert-serc/"][0]  # read, for when the budget allows
