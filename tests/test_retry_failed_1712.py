"""A source that fails in a build is asked once more, and failing again keeps its last good read (17.12.2026)."""
import time
from datetime import datetime

from tarnow_events import pipeline, snapshot
from tarnow_events.models import TZ, Event, SourceRef


class Cfg:
    def __init__(self, sid):
        self.id, self.type, self.options = sid, "rss", {}


class Flaky:
    def __init__(self, sid, fails):
        self.cfg, self.fails, self.calls = Cfg(sid), fails, 0

    def fetch(self):
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError("HTTPStatusError: Client error '403 Forbidden'")
        return [_ev(self.cfg.id, "Nowe")]


def _ev(sid, title):
    return Event(title=title, start=datetime(2026, 12, 20, 18, tzinfo=TZ), source=SourceRef(sid, sid, "https://x.pl/e"))


def test_second_try_and_last_good_read():
    stats, by_source, reused = {}, {}, {}
    once, twice, gone = Flaky("once", 1), Flaky("twice", 2), Flaky("old", 2)
    for s in (once, twice, gone):
        by_source[s.cfg.id] = pipeline.run_source(s, stats)
    previous = {
        "twice": {"t": time.time() - 3600, "stats": {"ok": True}, "events": [snapshot.dump(_ev("twice", "Wczorajsze"))]},
        "old": {"t": time.time() - (pipeline.STALE_DAYS + 1) * 86400, "stats": {"ok": True},
                "events": [snapshot.dump(_ev("old", "Dawne"))]},
    }
    got = pipeline.retry_failed([once, twice, gone], stats, by_source, previous, reused)
    assert sorted(e.title for e in got) == ["Nowe", "Wczorajsze"]
    assert stats["once"]["ok"] and [e.title for e in by_source["once"]] == ["Nowe"]
    assert not stats["twice"]["ok"] and stats["twice"]["events"] == 1 and "stale_from" in stats["twice"]
    assert "twice" in reused and "twice" not in by_source  # stored again with its own time
    assert not stats["old"]["ok"] and stats["old"]["events"] == 0 and "old" not in reused  # too old: nothing kept


def test_english_pm_time_on_an_allevents_page():
    from tarnow_events.timeinfer import time_candidates
    assert time_candidates("16 Dec, 2026 at 06:30 pm", bare=False) == ["18:30"]
    assert time_candidates("Wed, 16 Dec at 12:15 am", bare=False) == ["00:15"]
    assert time_candidates("Meet at 12:00 pm", bare=False) == ["12:00"]


def test_a_503_is_not_counted_against_the_days_allowance(tmp_path, monkeypatch):
    """"This model is currently experiencing high demand": Google did no work, the day's allowance stays."""
    from tarnow_events import ai as ai_mod
    from tarnow_events.config import Settings

    answers = []

    class Resp:
        def __init__(self, code, text):
            self.status_code, self.text = code, text

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}

    def post(url, **kw):
        return answers.pop(0)

    monkeypatch.setattr(ai_mod.httpx, "post", post)
    monkeypatch.setattr(ai_mod.time, "sleep", lambda s: None)
    g = ai_mod.Gemini(Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                               gemini_api_key="k", gemini_models=["lite"], ai_max_calls=9, ai_daily_limit=9,
                               radius_km=50, days_back=7, days_ahead=365, public_base_url="https://x.pl",
                               ai_desc_daily_limit=9, gemini_desc_models=["w1"]))
    busy = Resp(503, '{"error": {"code": 503, "status": "UNAVAILABLE"}}')
    answers[:] = [busy, Resp(200, '{"events": []}')]
    assert g._generate("tekst") == {"events": []}
    assert g.calls == 1 and g.calls_today() == 1  # the 503 is not counted
    answers[:] = [busy, Resp(200, '{"items": [{"id": "0", "description": "Opis."}]}')]
    assert g.describe([{"id": "0", "title": "T", "texts": [("Źródło", "Tekst.")]}])["0"]["d"] == "Opis."
    assert g.desc_calls == 1 and g._usage()["desc"] == 1


def test_a_fallback_models_answer_is_redone_by_a_writer(tmp_path):
    """The lite fallback shortens every text: its answer is shown only when not much shorter than the text, and a
    writer redoes it when one has quota; while the writers are used up, it is not asked again."""
    from datetime import timedelta
    from tarnow_events.describe import improve_descriptions

    bio = "Magdalena Prokop urodziła się w 2004 roku w Gorlicach i ukończyła liceum plastyczne w Krośnie. " * 6

    class AI:
        enabled, cache_dir, desc_models, desc_parallel = True, tmp_path, ["writer"], 1

        def __init__(self, model, ok=True):
            self.model, self.ok, self.asked = model, ok, []

        def describe(self, items, writers_only=False):
            self.asked.append(writers_only)
            if not self.ok:
                return None
            d = "Wernisaż wystawy rzeźby Magdaleny Prokop w Gorlicach." if self.model != "writer" else bio[:300] + " Długi opis od pisarza."
            return {it["id"]: {"d": d, "m": self.model} for it in items}

    def event():
        e = _ev("gck", "Wernisaż wystawy rzeźby SZEPTY")
        e.description, e.source_texts = bio, [("gck", "GCK", bio)]
        return e

    now = datetime(2026, 12, 17, 12, tzinfo=TZ)
    first = event()
    lite = AI("lite")
    improve_descriptions([first], lite, now)
    assert first.description == bio and lite.asked == [False]  # a one-line answer is not shown over the text
    busy, waiting = AI("writer", ok=False), event()
    stats = improve_descriptions([waiting], busy, now)
    assert busy.asked == [True] and waiting.description == bio and stats["descriptions_to_redo"] == 1
    good, done = AI("writer"), event()
    improve_descriptions([done], good, now)
    assert good.asked == [True] and done.description.endswith("Długi opis od pisarza.")
    again = AI("writer")
    improve_descriptions([event()], again, now)
    assert again.asked == []  # a writer's answer stays


def test_auto_text_inside_a_header_that_holds_the_article():
    from tarnow_events.images import full_text
    html = ('<html><body class="no-sidebar"><header class="site-header"><nav>Sklepy Plan centrum Aktualności</nav></header>'
            '<header><div class="headerOne__background"></div><article class="headerOne__text"><h1>Targi</h1>'
            '<div class="headerOne__textNormal"><p>Ciao, Tarnów! Na święta włoskie smaki wracają, a z nimi rodowici '
            'Włosi, którzy chętnie doradzą i opowiedzą o swoich produktach.</p><ul><li>dojrzewający parmezan i '
            'tradycyjne salami, oliwa z oliwek</li></ul></div></article></header><footer>Kontakt, polityka</footer>'
            '</body></html>')
    text = full_text(html, "auto", "https://example.pl/aktualnosci/targi/")
    assert text and text.startswith("Ciao, Tarnów!") and "parmezan" in text and "Sklepy" not in text


def test_several_sources_write_from_the_main_sources_page_text(tmp_path):
    from tarnow_events.describe import improve_descriptions
    lead = "Wernisaż wystawy rzeźby SZEPTY w Gorlickim Centrum Kultury."
    page = lead + " Magdalena Prokop urodziła się w 2004 roku w Gorlicach. Wystawa jest dedykowana pamięci Dziadka Jana." * 3
    note = "Wystawa rzeźby Magdaleny Prokop pt. Szepty, do 21 grudnia."

    class AI:
        enabled, cache_dir = True, tmp_path
        sent = []

        def describe(self, items, writers_only=False):
            AI.sent += [t for it in items for _, t in it["texts"]]
            return None

    e = _ev("gck", "Wernisaż wystawy rzeźby SZEPTY")
    e.source_texts, e.description = [("gck", "GCK", lead), ("halo", "HALO", note)], page
    improve_descriptions([e], AI(), datetime(2026, 12, 17, 12, tzinfo=TZ))
    assert any("Dziadka Jana" in t for t in AI.sent) and e.description == page  # the page's text meanwhile


def test_emoji_pictures_kept_as_emoji_in_page_text():
    from tarnow_events.images import full_text
    html = ('<article><p>Ciao, Tarnów! Na święta włoskie smaki wracają, a z nimi rodowici Włosi, którzy doradzą. '
            '<img alt="👌🏻" src="https://static.xx.fbcdn.net/images/emoji.php/v9/x.png"></p><ul>'
            '<li><img alt="🧀" src="https://static.xx.fbcdn.net/e.png"> dojrzewający parmezan i salami</li>'
            '<li><img alt="Logo sklepu" src="/logo.png"> oliwa z oliwek i suszone pomidory</li></ul></article>')
    text = full_text(html, "article")
    assert "👌🏻" in text and "🧀 dojrzewający parmezan" in text and "Logo sklepu" not in text


def test_childrens_event_is_a_meeting_only_with_grown_ups():
    from tarnow_events.categorize import refine
    def e(title, desc):
        x = _ev("lib", title)
        x.description = desc
        return x
    kids = e("Ale zima", "Co robić, gdy świat przykryje śnieg? – zajęcia dla dzieci z Przedszkola Publicznego nr 3.")
    assert refine(["dzieci", "spotkania"], kids) == ["dzieci"]
    for desc in ("Warsztaty dla dzieci od 5. roku życia oraz rodziców.", "Zapraszamy całe rodziny!",
                 "Zajęcia dla dzieci z opiekunami.", "Spotkanie dla dzieci i dorosłych.", "Maluchy z mamą lub tatą."):
        assert refine(["dzieci", "spotkania"], e("Warsztaty świąteczne", desc)) == ["dzieci", "spotkania"], desc
    assert refine(["spotkania"], e("Wykład", "O historii miasta.")) == ["spotkania"]  # no children: untouched


def test_rss_events_stay_after_their_article_leaves_the_feed(tmp_path, monkeypatch):
    """A feed of its newest posts dropped a mall's article about four Saturdays behind its shops' sales; the events
    of the article, as answered, stay until they are over (18.12.2026)."""
    import httpx
    from tarnow_events import http as http_mod
    from tarnow_events.config import Settings, SourceConfig
    from tarnow_events.sources import rss as rss_mod

    from email.utils import format_datetime
    from datetime import datetime, timezone
    published = format_datetime(datetime.now(timezone.utc))  # never old: the test is about the feed, not the date

    def feed(*items):
        body = "".join(f"<item><title>{t}</title><link>https://mall.pl/{n}</link><pubDate>{published}"
                       f"</pubDate><description>{d}</description></item>" for n, t, d in items)
        return f'<?xml version="1.0"?><rss version="2.0"><channel><title>Mall</title>{body}</channel></rss>'

    elves = ("elfy", "Fabryka Elfów", "19 grudnia 2030 tworzymy czapki, godz. 12:00-17:00, wstęp wolny.")
    sale = ("ccc", "CCC: wyprzedaż", "Do 24 grudnia 2030 rabat -50% na torby.")
    pages = {"now": feed(elves)}
    monkeypatch.setattr(http_mod, "get", lambda url, **kw: httpx.Response(200, text=pages["now"]))

    class AI:
        cache_dir = tmp_path / "ai"
        store: dict = {}
        asked = 0

        def budget_left(self):
            return True

        def load(self, key):
            return self.store.get(key)

        def extract_events(self, *, text, source, url, default_location, key=None):
            AI.asked += 1
            answer = [{"title": "Fabryka Elfów: czapki", "start": "2030-12-19T12:00", "url": "https://mall.pl/elfy"}] \
                if "Fabryka" in text else []
            self.store[key] = answer
            return answer

    AI.cache_dir.mkdir()
    monkeypatch.setattr(rss_mod, "gemini", lambda settings: AI())
    settings = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s",
                        gemini_api_key="k", gemini_models=["m"], ai_max_calls=9, ai_daily_limit=9, radius_km=50,
                        days_back=7, days_ahead=365, public_base_url="https://x.pl")
    src = rss_mod.RssSource(SourceConfig("mall", "Mall", "rss", "https://mall.pl/feed", town="Tarnów"), settings)
    assert [e.title for e in src.fetch()] == ["Fabryka Elfów: czapki"]
    pages["now"] = feed(sale)  # the article is gone from the feed
    assert [e.title for e in src.fetch()] == ["Fabryka Elfów: czapki"]
