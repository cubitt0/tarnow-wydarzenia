"""The quality report's top: what the build itself did (run_report.py)."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

from tarnow_events import quality, run_report
from tarnow_events.ai import Gemini, left_waiting
from tarnow_events.models import TZ

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=TZ)

STATUS = {
    "generated_at": NOW.isoformat(), "raw_events": 4370, "published": 1811, "seconds": 1611.2,
    "dropped": {"window": 879, "junk": 20}, "descriptions_new": 70, "descriptions_waiting_new": 12,
    "descriptions_waiting_earlier": 0, "descriptions_to_redo": 174, "audiences_waiting": 0, "pictures_waiting": 5,
    "utrudnienia": {"ai_waiting": 3}, "ai_cache_hits": 14,
    "ai": {"used": {"sources": {"run": 40, "today": 320, "limit": 320},
                    "descriptions": {"run": 23, "today": 30, "limit": 75},
                    "audiences": {"run": 1, "today": 2, "limit": 40},
                    "informacje": {"run": 0, "today": 0, "limit": 40},
                    "informacje_open": {"run": 0, "today": 0, "limit": None}},
           "waiting": {"articles": 7}, "models": {"lite": {"asked": 41, "answered": 39}}, "exhausted": ["writer"]},
    "steps": {"sources read without AI": 100.0, "AI: descriptions": 300.0, "Wybory": 0.2},
    "sources": {"venue": {"ok": True, "events": 5, "seconds": 12.5},
                "broken": {"ok": False, "events": 4, "error": "ConnectTimeout: a|b", "stale_from": 1.0},
                "copied": {"ok": False, "events": 0, "error": "old", "reused_from": 2.0}},
}


def commit(n, message):
    return {"sha": f"{n:040d}", "at": "2026-12-27T10:00:00+00:00", "message": message}


def collected(tmp_path, monkeypatch, env=None, commits=(), status=STATUS):
    (tmp_path / "events.json").write_text("[]")
    (tmp_path / "status.json").write_text(json.dumps(status))
    monkeypatch.setattr(run_report, "commits", lambda: list(commits))
    return run_report.collect(tmp_path / "events.json", env=env or {})


def test_the_top_says_time_ai_queue_events_and_failures(tmp_path, monkeypatch):
    run = collected(tmp_path, monkeypatch, {"GITHUB_EVENT_NAME": "push", "GITHUB_RUN_ID": "7", "GITHUB_REPOSITORY": "o/r"},
                    [commit(1, "Subject [build]\n\nThe body.\n\nCo-Authored-By: X")])
    md = "\n".join(run_report.markdown(run, {}))
    assert "a push with a [build] tag" in md and "https://github.com/o/r/actions/runs/7" in md
    assert "**26 min 51 s**" in md
    assert "**64** requests, **201** items in the queue" in md  # 7 + 5 + 12 + 174 + 3
    assert "| 7 articles; 5 events' posters | 40 | 320 🔴 | 320 |" in md
    assert "open model" not in md and "lite 41, 39" in md and "writer" in md
    assert "Subject [build]\n\nThe body.\n\nCo-Authored-By: X\n```" in md  # the whole message
    assert "2 of 3 read, **1** failed" in md and "ConnectTimeout: a\\|b | 4 |" in md and "copied" not in md
    assert "| AI: descriptions | 5 min 00 s | 75% |" in md and "Wybory" not in md and "venue 12 s" in md


def test_commits_since_the_last_report(tmp_path, monkeypatch):
    three = [commit(3, "Third"), commit(2, "Second"), commit(1, "First")]
    run = collected(tmp_path, monkeypatch, commits=three)
    md = "\n".join(run_report.markdown(run, {"commits": [commit(1, "First")]}))
    assert "Third" in md and "1 more since the last report" in md and "Second" in md and "First" not in md
    assert "the same code as in the last report" in "\n".join(run_report.markdown(run, {"commits": three}))
    alone = "\n".join(run_report.markdown(run, {}))
    assert "Third" in alone and "Second" not in alone


def test_a_message_with_a_code_fence_stays_whole():
    assert run_report._message(commit(1, "a\n```\nb\n```"))[2] == "````text"


def test_why_a_run_started():
    by_hand = {"GITHUB_EVENT_NAME": "workflow_dispatch"}
    assert run_report.why({"GITHUB_EVENT_NAME": "schedule"}) == "on schedule"
    assert run_report.why({**by_hand, "RUN_AGAIN": "0"}) == "by hand"
    assert "try 1" in run_report.why({**by_hand, "RUN_AGAIN": "1"})


def test_a_site_only_run_does_not_claim_the_last_builds_work(tmp_path, monkeypatch):
    run = collected(tmp_path, monkeypatch, status={**STATUS, "mode": "site"})
    md = "\n".join(run_report.markdown(run, {}))
    assert "as the last build left it" in md and "Written by it in this run" not in md and "| Events |" not in md


def test_a_held_build_is_said_to_be_held(tmp_path, monkeypatch):
    start = (datetime.now(TZ) + timedelta(days=5)).isoformat()
    live = tmp_path / "live.json"
    live.write_text(json.dumps([{"uid": str(n), "title": f"Koncert numer {n}", "start": start, "in_main": True,
                                 "sources": [{"source_id": "venue", "url": f"https://v.example.org/{n}"}]}
                                for n in range(200)]))
    (tmp_path / "events.json").write_text("[]")
    (tmp_path / "status.json").write_text(json.dumps(STATUS))
    held = run_report.markdown(run_report.collect(tmp_path / "events.json", live, {}), {})
    assert "held, not published" in "\n".join(held)
    accepted = run_report.markdown(run_report.collect(tmp_path / "events.json", live, {"TE_ACCEPT_CHANGES": "true"}), {})
    assert "accept_changes" in "\n".join(accepted) and "held, not published" not in "\n".join(accepted)


def test_the_report_opens_with_the_run_and_keeps_it_for_the_next(tmp_path, monkeypatch):
    run = collected(tmp_path, monkeypatch, commits=[commit(1, "First")])
    quality.run(tmp_path / "events.json", tmp_path / "q1", NOW, this_run=run)
    md = (tmp_path / "q1" / "quality.md").read_text()
    assert md.index("## ⏱️ This run") < md.index("poorest events")
    quality.run(tmp_path / "events.json", tmp_path / "q2", NOW, previous=tmp_path / "q1", this_run=run)
    md = (tmp_path / "q2" / "quality.md").read_text()
    assert "last report's: 26 min 51 s, full" in md and "the same code as in the last report" in md
    quality.run(tmp_path / "events.json", tmp_path / "q3", NOW)
    assert "This run" not in (tmp_path / "q3" / "quality.md").read_text()  # no status.json: as before


def test_the_ai_counts_its_use_and_what_waits(tmp_path, monkeypatch):
    settings = SimpleNamespace(gemini_api_key="k", gemini_models=["lite"], gemini_desc_models=["writer"],
                               gemini_desc_fallback=[], ai_max_calls=1, ai_daily_limit=9, ai_desc_daily_limit=5,
                               ai_aud_daily_limit=5, cache_dir=tmp_path)
    ai = Gemini(settings)
    body = {"candidates": [{"content": {"parts": [{"text": '{"items": []}'}]}}]}
    monkeypatch.setattr("tarnow_events.ai.httpx.post", lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: body))
    ai.classify("?", {})
    left_waiting(ai, "articles", 3)
    left_waiting(ai, "articles", 2)
    left_waiting(SimpleNamespace(), "articles")  # a test's stand-in
    got = ai.report()
    assert got["used"]["audiences"] == {"run": 1, "today": 1, "limit": 5}
    assert got["waiting"] == {"articles": 5} and got["models"] == {"lite": {"asked": 1, "answered": 1}}


def test_informacje_is_counted_by_section(tmp_path, monkeypatch):
    settings = SimpleNamespace(gemini_api_key="k", gemini_models=["lite"], gemini_desc_models=[], gemini_desc_fallback=[],
                               gemini_info_fallback=["open"], ai_max_calls=1, ai_daily_limit=9, ai_desc_daily_limit=5,
                               ai_aud_daily_limit=5, ai_info_daily_limit=3, cache_dir=tmp_path)
    body = {"candidates": [{"content": {"parts": [{"text": '{"items": []}'}]}}]}
    monkeypatch.setattr("tarnow_events.ai.httpx.post", lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: body))
    monkeypatch.setattr("tarnow_events.ai.time.sleep", lambda s: None)
    for _ in range(2):  # two builds of one day
        ai = Gemini(settings)
        for part, n in (("drogi", 1), ("powstaje", 2)):
            ai.section = part
            for _ in range(n):
                ai.ask_info("?", {})
        ai.classify("?", {})  # events: never in a section's count
    got = ai.report()
    # the allowance is one: first come, first served, and past it the open model
    assert got["used"]["informacje"] == {"run": 0, "today": 3, "limit": 3} and got["used"]["informacje_open"]["today"] == 3
    assert got["sections"]["today"] == {"drogi": {"info": 1, "info_open": 1}, "powstaje": {"info": 2, "info_open": 2}}
    assert got["sections"]["run"] == {"drogi": {"info_open": 1}, "powstaje": {"info_open": 2}}
    run = collected(tmp_path, monkeypatch, status={**STATUS, "ai": got, "powstaje": {"unchanged": 7}})
    md = "\n".join(run_report.markdown(run, {}))
    assert "| Road works | 1 | 1 | 0 | 2 | 1 | 0 |" in md and "| Co tu powstaje | 2 | 2 | 0 | 4 | 2 | 0 |" in md
    assert "| Citizens' budget | 0 | 0 | 0 | 0 |" in md and "| Siren tests | 0 | 0 | 0 | 0 |" in md and "| Wybory | no AI |" in md and "7 investors' sites" in md
