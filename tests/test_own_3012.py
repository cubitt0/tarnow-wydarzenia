"""Our own model, asked before Google's by the city's parts."""
import hashlib
import json

import httpx
import pytest

from tarnow_events import ai as ai_mod
from tarnow_events import own
from tarnow_events.config import Settings

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A job on GitHub, our model (its answers in w["own"]: a status, or the model's text) and Google's."""
    w = {"own": [], "asked": [], "google": 0, "now": 1000.0}
    for k, v in (("TE_AI_HOME_URL", "https://own.example/"), ("ACTIONS_ID_TOKEN_REQUEST_URL", "https://github.example/t?v=2"), ("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "job")):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TE_INFO_MINUTES", raising=False)
    said = lambda t: {"candidates": [{"content": {"parts": [{"text": t}]}}]}  # noqa: E731

    def get(url, params=None, headers=None, timeout=0):
        if "github" in url:
            assert params["v"] == "2" and headers["Authorization"] == "Bearer job"
            return httpx.Response(200, json={"value": params["audience"]}, request=httpx.Request("GET", url))
        assert url == "https://own.example/ask/7"
        now = w["own"].pop(0)
        if isinstance(now, Exception):
            raise now
        return httpx.Response(now) if isinstance(now, int) else httpx.Response(200, json=said(now))

    def post(url, content=None, headers=None, json=None, timeout=0):  # noqa: A002
        if "google" in url:
            w["google"] += 1
            return httpx.Response(200, json=said('{"a": "google"}'))
        assert headers["Authorization"] == "Bearer tarnow-ai:" + hashlib.sha256(content).hexdigest()  # a pass for this very question
        w["asked"].append(__import__("json").loads(content))
        first = w["own"].pop(0)
        return httpx.Response(first, json={"id": "7"})
    for m in (own, ai_mod):
        monkeypatch.setattr(m.httpx, "get", get)
        monkeypatch.setattr(m.httpx, "post", post)
        monkeypatch.setattr(m.time, "sleep", lambda s: None)
        monkeypatch.setattr(m.time, "monotonic", lambda: w["now"])
    s = Settings(root=tmp_path, out_dir=tmp_path, cache_dir=tmp_path, sources_file=tmp_path / "s", gemini_api_key="k", gemini_models=["lite"], ai_max_calls=9, ai_daily_limit=9,
                 radius_km=50, days_back=7, days_ahead=365, public_base_url="https://x.pl", ai_info_daily_limit=99, gemini_info_fallback=["gemma-x"])
    w["ai"] = ai_mod.Gemini(s)
    return w


def test_our_own_model_is_asked_first_and_is_not_counted_as_google_s(world):
    ai = world["ai"]
    ai.section = "rada"
    world["own"] = [202, 202, httpx.ConnectError("the line broke"), 502, '{"a": "own"}']
    assert ai.ask_info("p", SCHEMA) == {"a": "own"} and world["google"] == 0
    assert world["asked"][0]["model"] == own.TEXT and world["asked"][0]["generationConfig"]["responseSchema"] == SCHEMA
    assert world["asked"][0]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": own.BRIEF["rada"]}
    assert ai._usage().get("info") is None and ai.report()["used"]["informacje_own"]["run"] == 1 and ai.report()["models"][own.TEXT] == {"asked": 1, "answered": 1}
    world["own"] = [202, '{"a": "page"}']
    assert ai.ask_info("p", SCHEMA, [("image/jpeg", b"x")]) == {"a": "page"} and world["asked"][1]["model"] == own.PICTURES


@pytest.mark.parametrize("answers", [[503] * own.KNOCKS, [404] * own.KNOCKS, [400], [202, 500, *[500] * 30], [202, "no JSON"], [202, '{"a": "Rada 했습니다"}'], [202, 404]])
def test_without_its_answer_google_is_asked(world, answers):
    world["own"] = answers
    assert world["ai"].ask_info("p", SCHEMA) == {"a": "google"} and world["google"] == 1


def test_an_answer_beyond_it_is_google_s_to_give(world):
    world["own"] = [202, '{"a": "x"}', 202, '{"a": "y"}']
    assert world["ai"].ask_info("p", SCHEMA, None, lambda a: a["a"] == "x") == {"a": "google"} and world["ai"].ask_info("p", SCHEMA, None, lambda a: a["a"] == "x") == {"a": "y"}


def test_no_answer_from_it_can_put_the_question_off(world):
    class Later(Exception):
        pass

    def off(a):
        if a is None:
            raise Later
    world["own"] = [202, "no JSON"]
    with pytest.raises(Later):
        world["ai"].ask_info("p", SCHEMA, None, off)
    assert world["google"] == 0


def test_nobody_there_is_not_asked_again_and_again(world):
    ai = world["ai"]
    world["own"] = [*[503] * 2 * own.KNOCKS, 202, '{"a": "own"}']
    assert [ai.ask_info("p", SCHEMA)["a"] for _ in range(4)] == ["google"] * 4 and len(world["asked"]) == 2 * own.KNOCKS
    assert ai.at_once == own.AT_ONCE and not ai.own.on  # a step that starts now still goes side by side
    world["now"] += own.REST
    assert ai.ask_info("p", SCHEMA)["a"] == "own"


def test_a_short_break_of_the_line_costs_nothing(world):
    """31.12.2026: three seconds without the line, and every page of the council's questions waited for the next build."""
    ai = world["ai"]
    world["own"] = [503, httpx.ConnectError("no line"), 404, 202, 500, 503, 202, '{"a": "own"}']
    assert ai.ask_ours("p", SCHEMA) == {"a": "own"} and ai.own.on and ai.own.silent == 0 and world["google"] == 0


def test_what_nobody_else_may_answer_waits_until_it_is_back(world, monkeypatch):
    ai, slept = world["ai"], []

    def sleep(s):
        slept.append(s)
        world["now"] += s
    monkeypatch.setattr(own.time, "sleep", sleep)
    world["own"] = [*[503] * 2 * own.KNOCKS, 202, '{"a": "own"}']
    assert ai.ask_ours("p", SCHEMA) is None and ai.ask_ours("p", SCHEMA) is None and not ai.own.on
    assert ai.ask_ours("p", SCHEMA) == {"a": "own"} and max(slept) == pytest.approx(own.REST)
    world["own"] = [503] * 999  # gone for good: a few rests, then no more waiting
    for _ in range(30):
        ai.ask_ours("p", SCHEMA)
    assert sum(s > own.KNOCK for s in slept) <= own.WAITS


def test_a_page_is_put_off_also_while_our_own_model_is_left_alone(world):
    class Later(Exception):
        pass

    def off(a):
        if a is None:
            raise Later
    world["ai"].own.until = world["now"] + 60
    with pytest.raises(Later):
        world["ai"].ask_info("p", SCHEMA, [("image/jpeg", b"x")], off)
    assert world["google"] == 0 and not world["asked"]


def test_the_day_of_google_used_up_it_still_answers_and_outside_github_it_is_off(world, monkeypatch):
    ai = world["ai"]
    ai.info_daily_limit, ai.info_fallback = 0, []
    assert ai.info_budget_left()
    monkeypatch.delenv("ACTIONS_ID_TOKEN_REQUEST_URL")
    ai.own = own.Own()
    assert not ai.own.on and not ai.info_budget_left() and ai.ask_info("p", SCHEMA) is None and not world["asked"]


def test_the_time_of_a_part_ends_for_it_too(world):
    ai = world["ai"]
    ai._info_until = 999
    assert ai.ask_info("p", SCHEMA) is None and not world["asked"] and json.dumps(ai.waiting) == "{}"


def test_side_by_side_keeps_the_order_and_takes_jobs_as_there_is_room():
    import threading
    import time
    now, most, taken, lock = [0], [0], [], threading.Lock()

    def jobs():
        for i in range(12):
            taken.append(i)
            yield i

    def call(i):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(.02 if i % 3 else .05)
        with lock:
            now[0] -= 1
        return i * i
    got = own.side_by_side(3, jobs(), call)
    assert next(got) == (0, 0) and len(taken) <= 6
    assert list(got) == [(i, i * i) for i in range(1, 12)] and most[0] == 3
    most[0] = 0
    assert list(own.side_by_side(1, range(3), call)) == [(0, 0), (1, 1), (2, 4)] and most[0] == 1
