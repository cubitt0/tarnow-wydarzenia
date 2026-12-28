"""XV Koncert Skrzyszowskich Serc (21.12.2026): GCKiB Skrzyszów's feed gives a two-line excerpt ending "[…]"; the AI
read only that and gave the concert no hall, hour or price, all in the article. The AI reads articles, never teasers:
RSS items with only a summary are read from their page, and the description's answer names the place a source left
at the town."""
import json
from datetime import datetime, timezone
from email.utils import format_datetime

import httpx

from tarnow_events import http as http_mod
from tarnow_events.config import Settings, SourceConfig
from tarnow_events.describe import improve_descriptions, vague_place
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import place_from_description
from tarnow_events.sources import rss as rss_mod

HALL = "hala sportowa przy Szkole Podstawowej nr 1 im. Jana Pawła II"
SKRZYSZOW = (49.9927, 21.0646)


def _ev(place="Skrzyszów", address=None, lat=None, lon=None):
    e = Event(title="XV Koncert Skrzyszowskich Serc", start=datetime(2027, 2, 7, tzinfo=TZ), all_day=True,
                 town="Skrzyszów", location_name=place, address=address, lat=lat, lon=lon,
                 description="XV koncert charytatywny w Skrzyszowie. Wystąpią SKOLIM oraz ELEKTRYCZNE GITARY.",
                 source=SourceRef("gckib-skrzyszow", "GCKiB Skrzyszów", "https://gckib-skrzyszow.pl/a/"))
    e.source_texts = [("gckib-skrzyszow", "GCKiB Skrzyszów", e.description)]
    return e


class DescAI:
    enabled, desc_models = True, ["w"]

    def __init__(self, tmp_path, place, address=None):
        self.cache_dir, self.place, self.address = tmp_path, place, address

    def describe(self, items, writers_only=False):
        return {it["id"]: {"d": "Koncert charytatywny: **Elektryczne Gitary** i **Skolim**.", "h": "18:00", "p": "70 zł",
                           "pl": self.place, "ad": self.address, "m": "w"} for it in items}


def test_the_description_names_the_hall_the_source_left_at_the_town(tmp_path):
    e = _ev()
    assert vague_place(e)
    improve_descriptions([e], DescAI(tmp_path, HALL), datetime(2026, 12, 21, tzinfo=TZ))
    assert e.location_name == HALL and e.price == "70 zł" and e.start.hour == 18

    named = _ev(place="Dom Kultury w Skrzyszowie")  # a source's own place stays
    assert not vague_place(named)
    improve_descriptions([named], DescAI(tmp_path, HALL), datetime(2026, 12, 21, tzinfo=TZ))
    assert named.location_name == "Dom Kultury w Skrzyszowie"

    again = _ev()  # the town again is no place
    again.title = "XVI Koncert Skrzyszowskich Serc"
    improve_descriptions([again], DescAI(tmp_path, "Skrzyszów"), datetime(2026, 12, 21, tzinfo=TZ))
    assert again.location_name == "Skrzyszów"


class Geo:
    def __init__(self, found):
        self.found = found

    def town(self, name):
        return SKRZYSZOW if name == "Skrzyszów" else None

    def query(self, q):
        return self.found.get(q)


def test_an_event_placed_by_its_description_moves_on_the_map():
    hall = (49.9951, 21.0702)
    e = _ev(lat=SKRZYSZOW[0], lon=SKRZYSZOW[1])  # at the town's centre: its fallback pin
    before = {id(e): (e.location_name, e.address, e.lat, e.lon, e.town)}
    e.location_name = HALL
    assert place_from_description([e], before, {}, Geo({f"{HALL}, Skrzyszów": hall}), 50) == 1
    assert (e.lat, e.lon) == hall and e.location_name == HALL

    far = _ev(lat=SKRZYSZOW[0], lon=SKRZYSZOW[1])  # found only far away and the town unknown: as it was
    before = {id(far): (far.location_name, far.address, far.lat, far.lon, far.town)}
    far.location_name, far.town = "Hala Stulecia", "Wrocław"
    assert place_from_description([far], before, {}, Geo({"Hala Stulecia, Wrocław": (51.107, 17.077)}), 50) == 0
    assert far.location_name == "Skrzyszów" and far.town == "Skrzyszów" and (far.lat, far.lon) == SKRZYSZOW


ARTICLE = ("<html><body><main><h1>Zapraszamy na XV Koncert Skrzyszowskich Serc</h1>"
           "<p>Już 7 lutego 2030 r. po raz XV zagra koncert charytatywny w Skrzyszowie pod patronatem Wójta Gminy.</p>"
           "<p>Bilety w cenie 70 zł do nabycia w bibliotekach na terenie gminy Skrzyszów.</p>"
           f"<p>7 lutego 2030 r., {HALL} w Skrzyszowie</p><p>18 – Elektryczne Gitary</p></main></body></html>")
TEASER = "Już 7 lutego 2030 r. po raz XV zagra koncert charytatywny w Skrzyszowie pod patronatem Wójta Gminy. [&#8230;]"


def _source(tmp_path, monkeypatch, budget=True):
    published = format_datetime(datetime.now(timezone.utc))
    feed = (f'<?xml version="1.0"?><rss version="2.0"><channel><title>GCKiB</title><item><title>Zapraszamy na XV '
            f'Koncert Skrzyszowskich Serc</title><link>https://gckib.pl/koncert/</link><pubDate>{published}</pubDate>'
            f'<description>{TEASER}</description></item></channel></rss>')
    fetched = []

    def get(url, **kw):
        fetched.append(url)
        return httpx.Response(200, text=feed if url.endswith("/feed/") else ARTICLE)

    monkeypatch.setattr(http_mod, "get", get)

    class AI:
        cache_dir = tmp_path / "ai"
        store: dict = {}
        texts: list = []

        def budget_left(self):
            return budget

        def load(self, key):
            return self.store.get(key)

        def extract_events(self, *, text, source, url, default_location, key=None):
            AI.texts.append(text)
            answer = [{"title": "XV Koncert Skrzyszowskich Serc", "start": "2030-02-07T18:00" if HALL in text else "2030-02-07",
                       "url": "https://gckib.pl/koncert/", "location_name": HALL if HALL in text else "Skrzyszów"}]
            self.store[key] = answer
            return answer

    AI.cache_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(rss_mod, "gemini", lambda settings: AI())
    settings = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                        gemini_api_key="k", gemini_models=["m"], ai_max_calls=9, ai_daily_limit=9, radius_km=50,
                        days_back=7, days_ahead=365, public_base_url="https://x.pl")
    cfg = SourceConfig("gckib", "GCKiB Skrzyszów", "rss", "https://gckib.pl/feed/", town="Skrzyszów")
    return rss_mod.RssSource(cfg, settings), AI, fetched


def test_a_feed_teaser_is_read_from_its_article(tmp_path, monkeypatch):
    src, AI, fetched = _source(tmp_path, monkeypatch)
    [e] = list(src.fetch())
    assert HALL in AI.texts[0] and "[…]" not in AI.texts[0] and "[&#8230;]" not in AI.texts[0]
    assert e.location_name == HALL and e.start.hour == 18
    assert fetched == ["https://gckib.pl/feed/", "https://gckib.pl/koncert/"]

    fetched.clear()  # next build: the article from the cache, the answer from the AI's
    asked = len(AI.texts)
    [e] = list(src.fetch())
    assert fetched == ["https://gckib.pl/feed/"] and len(AI.texts) == asked and e.location_name == HALL


def test_an_answer_from_the_teaser_stands_in_until_the_article_is_read(tmp_path, monkeypatch):
    src, AI, _ = _source(tmp_path, monkeypatch)
    src.cfg.options["fetch_full"] = False  # before: the teaser only
    [e] = list(src.fetch())
    assert e.location_name == "Skrzyszów"

    del src.cfg.options["fetch_full"]
    src2, AI2, _ = _source(tmp_path, monkeypatch, budget=False)  # no AI budget today: the teaser's answer meanwhile
    AI2.store = AI.store
    [e] = list(src2.fetch())
    assert e.title == "XV Koncert Skrzyszowskich Serc" and e.location_name == "Skrzyszów"
    assert json.loads((tmp_path / "ai" / "rss-full-gckib.json").read_text())["https://gckib.pl/koncert/"][0]


def test_an_articles_last_answer_stands_in_when_its_text_changed_and_no_budget_is_left(tmp_path, monkeypatch):
    src, AI, _ = _source(tmp_path, monkeypatch)
    [e] = list(src.fetch())
    assert e.location_name == HALL
    # next build: the text made of the article differs (here: the source's note), and the day's budget is spent
    src2, AI2, _ = _source(tmp_path, monkeypatch, budget=False)
    AI2.store = AI.store
    src2.cfg.options["ai_note"] = "to gminne centrum kultury."
    events = list(src2.fetch())
    assert [x.title for x in events] == ["XV Koncert Skrzyszowskich Serc"] and events[0].location_name == HALL
