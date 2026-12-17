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
