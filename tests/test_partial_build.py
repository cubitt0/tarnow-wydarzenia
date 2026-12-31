"""Partial builds: fetch only some sources and take the others from the last build's snapshot; write the site again
from the last build's events (site); forget what was read about chosen sources."""

import json
from datetime import datetime, timedelta

import pytest

from tarnow_events import ai, archive, http, snapshot
from tarnow_events.config import Settings, load_sources
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import merge, read, run, site, texts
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
                    location_name=f"Sala {self.cfg.id}", town="Tarnów", lat=50.0121, lon=20.9858, priority=50, price=self.cfg.options.get("price"))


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


def test_site_writes_the_site_without_fetching(settings, monkeypatch):
    run(settings, use_ai=False)
    (settings.out_dir / "events.json").unlink()
    FETCHED.clear()
    monkeypatch.setenv("GITHUB_RUN_ID", "2")  # another run
    summary = site(settings)
    assert FETCHED == []
    assert titles(settings) == {"Koncert alfa", "Koncert beta", "Koncert gamma"}
    assert summary["mode"] == "site" and summary["published"] == 3


def test_site_without_a_snapshot_says_so(settings):
    with pytest.raises(SystemExit, match="full build"):
        site(settings)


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


@pytest.mark.parametrize("again", [lambda s: run(s, use_ai=False), site], ids=["run", "site"])
def test_every_mode_ends_with_the_proxy_on(settings, monkeypatch, tmp_path, again):
    """The workflow sets TE_PROXY_BUNDLE for every mode: a name only run() had stopped them all at the last step
    (28.12.2026)."""
    monkeypatch.setattr(http, "PROXY_BUNDLE", str(tmp_path / "none"))
    monkeypatch.setattr(http, "_bundle_info", None)
    run(settings, use_ai=False)
    (settings.out_dir / "status.json").unlink()
    assert "proxy_pages" in again(settings)
    assert json.loads((settings.out_dir / "status.json").read_text())["proxy_pages"]["wanted"] == 0


def test_calls_to_the_proxy_are_in_the_status(settings, monkeypatch, tmp_path):
    from tarnow_events import stages
    monkeypatch.setattr(http, "PROXY_BUNDLE", str(tmp_path / "none"))
    monkeypatch.setattr(http, "_bundle_info", None)

    class Called:
        stats = {"calls": 1, "asked": 3, "got": 2}

        def __init__(self, *_):
            pass

        def send(self):
            return 0

        def collect(self, wait=False):
            return set()

    monkeypatch.setattr("tarnow_events.stages.call.Calls", Called)
    assert run(settings, use_ai=False)["proxy_pages"]["called"] == {k: (4 + len(stages.CITY)) * n for k, n in Called.stats.items()}  # each of its stages: the events' four and the city's parts


def test_the_stages_as_jobs_of_their_own_give_what_one_run_gives(settings, monkeypatch):
    """Each job starts from the cache alone (the workflow), a local build hands everything on in memory."""
    run(settings, use_ai=False)
    whole = json.loads((settings.out_dir / "events.json").read_text())
    (settings.out_dir / "state.json").unlink()
    monkeypatch.setenv("GITHUB_RUN_ID", "2")
    for stage in (read, merge, texts):
        stage(settings)
    summary = site(settings)
    assert json.loads((settings.out_dir / "events.json").read_text()) == whole
    assert summary["mode"] == "full" and set(summary["stages"]) == {"sources", "merge", "texts", "site"}
    assert json.loads((settings.out_dir / "state.json").read_text())["uids"]


def test_one_event_leaves_the_others_as_they_were(settings, monkeypatch):
    run(settings, use_ai=False)
    kept = archive.load(settings.out_dir / archive.FILE)
    page = next(r["path"] for r in kept.values() if r["event"]["title"] == "Koncert beta")
    settings.sources_file.write_text(SOURCES.replace("group: kultura}\n  - {id: gamma", "group: kultura, price: '20 zł'}\n  - {id: gamma")
                                     .replace("id: alfa, name: Alfa, type: fake", "id: alfa, name: Alfa, type: fake, title: Inny"))
    FETCHED.clear()
    monkeypatch.setenv("GITHUB_RUN_ID", "2")
    read(settings, event=f"https://example.pl/{page}")
    assert FETCHED == ["beta"]
    merge(settings), texts(settings)
    summary = site(settings)
    events = {e["title"]: e for e in json.loads((settings.out_dir / "events.json").read_text())}
    assert set(events) == {"Koncert alfa", "Koncert beta", "Koncert gamma"} and events["Koncert beta"]["price"] == "20 zł"
    assert summary["mode"] == "event" and summary["published"] == 3
    with pytest.raises(SystemExit, match="no event"):
        read(settings, event="/wydarzenie/2020-01-01/nie-ma/")


def test_a_name_no_source_has_reads_nothing(settings):
    run(settings, use_ai=False)
    with pytest.raises(SystemExit, match="nothing to read"):
        read(settings, refetch={"delta"})


def test_a_part_of_the_city_that_failed_keeps_its_day(settings, monkeypatch):
    from tarnow_events import pipeline, stages
    answers = [{"ai_waiting": 2}, {"error": True}, {"ai_waiting": 0, "left": 0}]
    monkeypatch.setattr(pipeline, "build_powstaje", lambda *a: answers.pop(0))
    pipeline.city(settings, "powstaje")
    first = stages.turn(settings, "powstaje")
    assert first["waiting"] == 2 and "error" not in first
    pipeline.city(settings, "powstaje")
    assert stages.turn(settings, "powstaje") == {**first, "error": True}
    pipeline.city(settings, "powstaje")
    assert stages.turn(settings, "powstaje")["waiting"] == 0 and "error" not in stages.turn(settings, "powstaje")


def test_each_part_of_the_city_in_a_folder_of_its_own(settings, monkeypatch, tmp_path):
    from tarnow_events import stages
    monkeypatch.setenv("TE_CITY_DIR", str(tmp_path / "city"))
    assert stages.city_dir(settings, "wybory") == settings.cache_dir  # not there yet: where it was before
    (tmp_path / "city" / "wybory").mkdir(parents=True)
    assert stages.city_dir(settings, "wybory") == tmp_path / "city" / "wybory"


def test_a_run_put_together_from_its_stages(settings, monkeypatch, tmp_path):
    """The parts of the city count their AI requests apart in the workflow: added up, the events' stages share one count."""
    from tarnow_events import stages
    monkeypatch.setenv("TE_CITY_DIR", str(tmp_path / "city"))
    monkeypatch.setenv("GITHUB_RUN_ID", "5")

    def left(folder, name, run, sources, info, waiting=None):
        rec = {"run": run, "seconds": 10, "steps": {name: 10}, "ai": {"counts": {"ai_calls": sources}, "report": {
            "used": {"sources": {"run": sources, "today": 9, "limit": 320}, "informacje": {"run": info, "today": info + 1, "limit": 40}},
            "waiting": waiting or {}, "models": {"lite": {"asked": sources + info, "answered": 1}}, "exhausted": [], "run_limit": 1,
            "sections": {"run": {name: {"info": info}}, "today": {name: {"info": info}}}}}}
        (folder / "last_run").mkdir(parents=True, exist_ok=True)
        (folder / "last_run" / f"report-{name}.json").write_text(json.dumps(rec))
    left(settings.cache_dir, "sources", "5", 4, 0, {"pages": 2})
    left(settings.cache_dir, "texts", "4", 100, 0)  # an earlier run's
    left(tmp_path / "city" / "utrudnienia", "utrudnienia", "5", 0, 3)
    left(tmp_path / "city" / "powstaje", "powstaje", "5", 0, 6)
    got = stages.status(settings, stages.Stage(settings, "site", save=False), {"mode": "full"})
    assert got["mode"] == "full" and set(got["stages"]) == {"sources", "utrudnienia", "powstaje", "site"} and got["ai_calls"] == 4
    assert got["ai"]["used"] == {"sources": {"run": 4, "today": 9, "limit": 320}, "informacje": {"run": 9, "today": 11, "limit": 80}}
    assert got["ai"]["sections"]["run"]["powstaje"] == {"info": 6} and got["ai"]["waiting"] == {"pages": 2}
