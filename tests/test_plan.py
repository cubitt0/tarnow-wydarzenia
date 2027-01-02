"""What a run of the build does (scripts/ci/plan.py): never more than it was asked for."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("plan", Path(__file__).parents[1] / "scripts/ci/plan.py")
plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan)


def planned(tmp_path, **env):
    f = tmp_path / "out"
    f.write_text("")
    code = plan.main({"GITHUB_OUTPUT": str(f), **env})
    got = dict(line.split("=", 1) for line in f.read_text().splitlines())
    return code, {k for k, v in got.items() if v == "true"}, got


def push(tmp_path, message):
    return planned(tmp_path, GITHUB_EVENT_NAME="push", MESSAGE=message)


@pytest.mark.parametrize("message, does", [
    ("A change", set()),
    ("A change [build: tests]", set()),
    ("A change [build]", {"events", "site", "city", "utrudnienia", "budzet", "syreny", "powstaje", "wybory", "rada", "ceny", "parkowanie"}),
    ("A change [build: site]", {"site"}),
    ("A change\n\nIts body. [build: deploy]", {"deploy"}),
    ("[build: events] x", {"events", "site"}),
    ("[build: city]", {"city", "utrudnienia", "budzet", "syreny", "powstaje", "wybory", "rada", "ceny", "parkowanie"}),
    ("[build: powstaje]", {"city", "powstaje"}),
    ("[build: ceny]", {"city", "ceny"}),
    ("[build: parkowanie]", {"city", "parkowanie"}),
    ("[build: informacje]", {"city", "utrudnienia", "budzet", "syreny"}),
    ("[build: budzet, syreny]", {"city", "budzet", "syreny"}),
    ("[build: site, wybory]", {"site", "city", "wybory"}),
    ("[build: site] and [build: wybory]", {"site", "city", "wybory"}),
    ("[build:Events]", {"events", "site"}),
])
def test_a_tag_does_only_what_it_says(tmp_path, message, does):
    code, on, _ = push(tmp_path, message)
    assert code == 0 and on == does


def test_sources_one_event_and_a_runs_site(tmp_path):
    _, on, got = push(tmp_path, "x [build: source=alfa, source=type:ics]")
    assert on == {"events", "site"} and got["sources"] == "alfa,type:ics"
    _, on, got = push(tmp_path, "x [build: event=https://example.pl/wydarzenie/2027-01-03/koncert/]")
    assert on == {"events", "site"} and got["event"] == "https://example.pl/wydarzenie/2027-01-03/koncert/"
    _, on, got = planned(tmp_path, GITHUB_EVENT_NAME="workflow_dispatch", WHAT="deploy=123")
    assert on == {"deploy"} and got["run_id"] == "123"


@pytest.mark.parametrize("what", ["sit", "", "source=", "source=a b", "source=$(id)", "site=1", "events, source=a", "event=/a/, event=/b/",
                                  "deploy, site", "deploy=x", "mode=site"])
def test_what_is_not_understood_stops_the_run(tmp_path, what):
    code, on, _ = planned(tmp_path, GITHUB_EVENT_NAME="workflow_dispatch", WHAT=what)
    assert code == 1 and not on


def test_the_citys_turns():
    today = date(2027, 1, 10)
    done = {"done": "2027-01-08", "waiting": 0}
    assert plan.due({p: done for p in plan.CITY}, today) == []
    assert plan.due({"utrudnienia": {**done, "waiting": 3}, "powstaje": {**done, "error": True}, "wybory": {"done": "2027-01-07"}}, today) == list(plan.CITY)
    assert plan.due({"utrudnienia": done, "powstaje": done}, today) == ["budzet", "syreny", "wybory", "rada", "ceny", "parkowanie"]


def test_the_days_build(tmp_path, monkeypatch):
    monkeypatch.setattr(plan, "live_city", lambda site: {p: {"done": "2999-01-01", "waiting": p == "powstaje"} for p in plan.CITY})
    assert planned(tmp_path, GITHUB_EVENT_NAME="schedule")[1] == {"events", "site", "city", "powstaje"}
