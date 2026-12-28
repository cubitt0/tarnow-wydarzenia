"""The AI's limits when several jobs of one build share the key (28.12.2026)."""
from __future__ import annotations

import json

from tarnow_events import ai as ai_mod
from tarnow_events.config import Settings


class Answer:
    def __init__(self, status: int, body: dict):
        self.status_code, self.body, self.text = status, body, json.dumps(body)

    def json(self):
        return self.body


def refused(quota: str) -> Answer:
    return Answer(429, {"error": {"details": [{"violations": [{"quotaId": quota}]}, {"retryDelay": "20s"}]}})


OK = Answer(200, {"candidates": [{"content": {"parts": [{"text": '{"items": []}'}]}}]})


def gemini(tmp_path, monkeypatch, answers):
    asked, slept = [], []
    monkeypatch.setattr(ai_mod.httpx, "post", lambda url, **kw: asked.append(url.split("/models/")[1].split(":")[0]) or answers.pop(0))
    monkeypatch.setattr(ai_mod.time, "sleep", slept.append)
    g = ai_mod.Gemini(Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s", gemini_api_key="k",
                               gemini_models=["one", "two"], ai_max_calls=9, ai_daily_limit=9, radius_km=50, days_back=7,
                               days_ahead=365, public_base_url="https://x.pl", gemini_desc_models=["one"], ai_desc_daily_limit=9))
    return g, asked, slept


def test_the_minutes_limit_is_waited_out_and_the_model_stays(tmp_path, monkeypatch):
    # Events and the parts of the city ask side by side: a full minute, many times over, is not the end of the day.
    g, asked, slept = gemini(tmp_path, monkeypatch, [refused("GenerateRequestsPerMinute")] * 6 + [OK])
    assert g.classify("?", {}) == {"items": []}
    assert asked == ["one"] * 7 and slept.count(21.0) == 6
    assert not g._exhausted and g.report()["used"]["audiences"]["today"] == 1  # what was refused is not counted


def test_the_days_limit_moves_on_to_the_next_model(tmp_path, monkeypatch):
    g, asked, _ = gemini(tmp_path, monkeypatch, [refused("GenerateRequestsPerDay"), OK])
    assert g.classify("?", {}) == {"items": []}
    assert asked == ["one", "two"] and g._exhausted == {"one"}


def test_a_part_of_the_city_stops_asking_in_time_to_hand_over(tmp_path, monkeypatch):
    monkeypatch.setenv("TE_INFO_MINUTES", "270")
    g, asked, _ = gemini(tmp_path, monkeypatch, [])
    assert g.info_budget_left() and not g.info_out_of_time
    g._info_until -= 270 * 60 + 1
    assert not g.info_budget_left() and g.info_out_of_time and g.ask_info("?", {}) is None and asked == []
    assert g.aud_budget_left()  # the events' own allowances have no end


def test_the_time_ends_between_two_tries_too(tmp_path, monkeypatch):
    """A slow model's tries, up to 5 minutes each, do not go on past the part's time (28.12.2026)."""
    monkeypatch.setenv("TE_INFO_MINUTES", "270")
    busy = Answer(503, {"error": {"message": "high demand"}})
    g, asked, slept = gemini(tmp_path, monkeypatch, [busy] * 30)
    g.info_fallback, g.info_daily_limit = ["open", "open-small"], 0
    monkeypatch.setattr(ai_mod.time, "sleep", lambda s: slept.append(s) or (len(asked) == 2 and setattr(g, "_info_until", 0)))
    assert g.ask_info("?", {}) is None and asked == ["open"] * 2 and g.info_out_of_time
