"""Partial builds: fetch only some sources and take the others from the last build's snapshot; write the site again
from the last build's events (render); forget what was read about chosen sources."""

import json
from datetime import datetime, timedelta

import pytest

from tarnow_events import ai, http, snapshot
from tarnow_events.config import Settings, load_sources
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import render, run
from tarnow_events.sources import REGISTRY
from tarnow_events.sources.base import Source

FETCHED: list[str] = []


class FakeSource(Source):
    type = "fake"

    def fetch(self):
        FETCHED.append(self.cfg.id)
        start = (datetime.now(TZ) + timedelta(days=3)).replace(hour=18, minute=0, second=0, microsecond=0)
        title = self.cfg.options.get("title", f"Koncert {self.cfg.id}")
        yield Event(title=title, start=start, source=SourceRef(self.cfg.id, self.cfg.name, f"https://{self.cfg.id}.pl/1"),
                    location_name=f"Sala {self.cfg.id}", town="Tarnów", lat=50.0121, lon=20.9858, priority=50)


SOURCES = """
sources:
  - {id: alfa, name: Alfa, type: fake, url: "https://alfa.pl/", group: kultura}
  - {id: beta, name: Beta, type: fake, url: "https://beta.pl/", group: kultura}
  - {id: gamma, name: Gamma, type: fake, url: "https://gamma.pl/", group: sport}
"""


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setitem(REGISTRY, "fake", FakeSource)
    monkeypatch.setattr(ai, "_instance", None)

    def offline(*a, **kw):
        raise OSError("offline in tests")

    monkeypatch.setattr(http, "get", offline)
    FETCHED.clear()
    (tmp_path / "sources.yaml").write_text(SOURCES)
    s = Settings(root=tmp_path, out_dir=tmp_path / "public", cache_dir=tmp_path / "cache",
                 sources_file=tmp_path / "sources.yaml", gemini_api_key=None, gemini_models=["x"], ai_max_calls=0,
                 ai_daily_limit=0, radius_km=50, days_back=1, days_ahead=60, public_base_url="https://example.pl")
    s.out_dir.mkdir()
    s.cache_dir.mkdir()
    return s


def titles(settings) -> set[str]:
    return {e["title"] for e in json.loads((settings.out_dir / "events.json").read_text())}


def test_select_by_id_type_and_group(settings):
    configs = load_sources(settings.sources_file)
    assert snapshot.select(configs, {"alfa"}) == {"alfa"}
    assert snapshot.select(configs, {"type:fake"}) == {"alfa", "beta", "gamma"}
    assert snapshot.select(configs, {"group:sport", "beta"}) == {"beta", "gamma"}


def test_snapshot_keeps_the_whole_event():
    e = Event(title="X", start=datetime(2026, 12, 20, 18, tzinfo=TZ), end=datetime(2026, 12, 20, 20, tzinfo=TZ),
              source=SourceRef("a", "A", "https://a.pl/", page="p"), priority=70, sources=[SourceRef("a", "A", "https://a.pl/")],
              source_texts=[("a", "A", "tekst")], size=3.5, categories=["koncerty"])
    assert snapshot.restore(json.loads(json.dumps(snapshot.dump(e)))) == e


def test_partial_build_fetches_only_the_chosen_sources(settings, monkeypatch):
    run(settings, use_ai=False)
    assert sorted(FETCHED) == ["alfa", "beta", "gamma"]
    assert titles(settings) == {"Koncert alfa", "Koncert beta", "Koncert gamma"}

    # beta's listing changes; only beta is fetched, alfa's and gamma's events are the last build's.
    FETCHED.clear()
    (settings.sources_file).write_text(SOURCES.replace('group: kultura}\n  - {id: gamma',
                                                       'group: kultura, title: "Nowy koncert beta"}\n  - {id: gamma'))
    summary = run(settings, use_ai=False, refetch={"beta"})
    assert FETCHED == ["beta"]
    assert titles(settings) == {"Koncert alfa", "Nowy koncert beta", "Koncert gamma"}
    assert summary["mode"] == "sources"
    assert summary["sources"]["alfa"]["reused_from"] and "reused_from" not in summary["sources"]["beta"]


def test_a_source_new_since_the_snapshot_is_fetched(settings):
    run(settings, use_ai=False, refetch={"alfa"})  # no snapshot yet: everything is fetched
    assert sorted(FETCHED) == ["alfa", "beta", "gamma"]


def test_render_writes_the_site_without_fetching(settings):
    run(settings, use_ai=False)
    (settings.out_dir / "events.json").unlink()
    FETCHED.clear()
    summary = render(settings)
    assert FETCHED == []
    assert titles(settings) == {"Koncert alfa", "Koncert beta", "Koncert gamma"}
    assert summary["mode"] == "frontend" and summary["published"] == 3


def test_render_without_a_snapshot_says_so(settings):
    with pytest.raises(SystemExit, match="full build"):
        render(settings)


def test_forget_pages_of_the_chosen_sources(settings, monkeypatch):
    from tarnow_events import images, pipeline
    run(settings, use_ai=False)
    asked = []
    monkeypatch.setattr(pipeline, "forget_pages", lambda cache_dir, pages: asked.append(pages) or 0)
    run(settings, use_ai=False, refetch={"alfa"}, forget={"pages"})
    assert asked == [{"https://alfa.pl/1"}]
    run(settings, use_ai=False, forget={"pages"})
    assert asked[-1] is None  # a full build forgets them all

    pages = {"https://alfa.pl/1": {"i": None, "t": 1}, "https://beta.pl/1": {"i": None, "t": 1}}
    (settings.cache_dir / "images.json").write_text(json.dumps(pages))
    assert images.forget_pages(settings.cache_dir, {"https://alfa.pl/1"}) == 1
    assert json.loads((settings.cache_dir / "images.json").read_text()) == {"https://beta.pl/1": {"i": None, "t": 1}}


def test_forget_ai_of_a_feed(settings):
    from tarnow_events.config import SourceConfig
    from tarnow_events.sources.rss import RssSource
    folder = settings.cache_dir / "ai"
    folder.mkdir()
    for name in ("rss-index-alfa-v1.json", "rss-index-alfa-v2.json", "rss-index-beta-v2.json"):
        (folder / name).write_text("{}")
    src = RssSource(SourceConfig("alfa", "Alfa", "rss", "https://alfa.pl/feed"), settings)
    assert src.forget_ai() == 2
    assert sorted(f.name for f in folder.iterdir()) == ["rss-index-beta-v2.json"]
