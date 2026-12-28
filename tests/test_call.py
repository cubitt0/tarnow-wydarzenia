"""Pages missed in a build are asked of the proxy at once and read in the same run (call.py)."""

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from test_proxy_bundle import EVENT, KEY, SOURCE, bundle, day, sign

from tarnow_events import call, http, pipeline

OTHER = "https://inne.example/lista"


@pytest.fixture
def site(monkeypatch, tmp_path):
    """Bundle mode without any copy, everything set up; .relay is the relay's answer, .zips the release's files."""
    s = SimpleNamespace(sent=[], relay=lambda m: {"connected": True, "acked": True, "sig": sign("wake-ack", m["id"].encode())}, zips={})
    (tmp_path / "bundle").mkdir()
    monkeypatch.setattr(http, "PROXY_BUNDLE", str(tmp_path / "bundle"))
    monkeypatch.setattr(http, "PROXY_KEY", KEY)
    monkeypatch.setattr(http, "PROXY_URL", "")
    for name in ("_proxy_urls", "_proxy_hosts", "_render_urls", "_insecure_urls", "_login_urls", "_copy_only_urls", "_gone", "_called"):
        monkeypatch.setattr(http, name, set())
    for name in ("_wanted", "_wall_urls", "_scroll_urls", "_hours_urls", "_follow_urls", "_asked_by"):
        monkeypatch.setattr(http, name, {})
    monkeypatch.setattr(http, "_bundle_info", None)
    monkeypatch.setenv("TE_CACHE_DIR", str(tmp_path / "cache"))
    for k, v in {"TE_RELAY_URL": "https://relay.example", "TE_RELAY_TOKEN": "t", "TE_PROXY_REPO": "o/r", "TE_PROXY_CACHE_TOKEN": "g"}.items():
        monkeypatch.setenv(k, v)

    def post(url, json, headers, timeout):
        assert url == "https://relay.example/wake" and headers["Authorization"] == "Bearer t"
        s.sent.append(json)
        return httpx.Response(200, json=s.relay(json), request=httpx.Request("POST", url))

    def get(url, headers, **_):
        assert headers["Authorization"] == "Bearer g"
        req = httpx.Request("GET", url)
        if url.endswith("/releases/tags/proxy"):
            return httpx.Response(200, request=req, json={"assets": [
                {"name": n, "id": i, "state": "uploaded", "size": 9} for i, n in enumerate(s.zips)]})
        return httpx.Response(200, request=req, content=list(s.zips.values())[int(url.rsplit("/", 1)[1])])
    monkeypatch.setattr(call.httpx, "post", post)
    monkeypatch.setattr(call.httpx, "get", get)
    monkeypatch.setattr(call.time, "sleep", lambda _: None)

    def answer(entries, key=KEY):
        path = tmp_path / "a.zip"
        bundle(path, entries, key=key)
        s.zips[f"call-20261228-010203-{s.sent[-1]['id']}.zip"] = path.read_bytes()
    s.answer = answer
    return s


def asked(message):
    assert message["sig"] == sign("wake", f"{message['id']}\n{message['t']}\n{message['box']}".encode())
    assert "example" not in json.dumps(message)  # the relay reads no address
    return [p["url"] for p in json.loads(http.decrypt_list(message["box"]))["urls"]]


def test_missing_pages_are_asked_for_and_read(site):
    http.route_via_proxy(SOURCE)
    calls = call.Calls()
    assert calls.send() == 1 and asked(site.sent[0]) == [SOURCE]
    with pytest.raises(http.ProxyLimitReached):  # its source fails now and is read again later
        http.get(SOURCE)
    assert calls.collect() == set()  # nothing yet, and no waiting
    site.answer([(SOURCE, "<p>lista</p>", day())])
    assert calls.collect(wait=True) == {SOURCE}
    assert http.get(SOURCE).text == "<p>lista</p>" and not http._called
    assert calls.send() == 0  # nothing missing any more
    assert calls.stats == {"calls": 1, "asked": 1, "got": 1}


def test_some_pages_keep_their_own_times(site):
    http.route_via_proxy("https://facebook.com/klub", render=True, host=False)
    http.route_via_proxy("https://a.example/zaloguj", login=True)
    http.route_via_proxy("https://a.example/szukaj", copy_only=True, hours=60)
    http._gone.add("https://a.example/nie-ma")
    http.want("https://a.example/nie-ma")
    http.want("https://www.facebook.com/events/123/")
    assert call.Calls().send() == 0 and not site.sent


def test_limits_per_site_and_build(site):
    for i in range(200):
        http.want(f"https://a{i % 7}.example/{i}")
    calls = call.Calls()
    assert calls.send() == call.PER_BUILD == len(asked(site.sent[0]))
    assert max(calls.per_host.values()) <= call.PER_HOST
    http.want("https://b.example/nowa")
    assert calls.send() == 0


@pytest.mark.parametrize("answer", [
    {"connected": False, "acked": False}, {"connected": True, "acked": False}, {"connected": True, "acked": True, "sig": "f" * 64}, {}])
def test_nobody_there_leaves_the_build_as_it_was(site, answer):
    site.relay = lambda m: answer
    http.route_via_proxy(SOURCE)
    calls = call.Calls()
    assert calls.send() == 0 and not http._called
    http.want(EVENT)
    http.route_host(EVENT)
    for _ in range(9):  # tried again before each next step, a few times at most
        assert calls.send() == 0
    assert len(site.sent) == call.MAX_SILENT and calls.collect(wait=True) == set()


def test_a_connection_lost_for_a_moment(site):
    answers = [{"connected": False}, None]
    ok = site.relay
    site.relay = lambda m: answers.pop(0) or ok(m)
    http.route_via_proxy(SOURCE)
    calls = call.Calls()
    assert calls.send() == 0 and calls.send() == 1 and asked(site.sent[1]) == [SOURCE]


def test_the_runs_next_stage_does_not_ask_again(site, tmp_path):
    http.route_via_proxy(SOURCE)
    f = tmp_path / "calls.json"
    assert call.Calls(f, "7").send() == 1
    assert call.Calls(f, "7").send() == 0
    assert call.Calls(f, "8").send() == 1  # another run does


def test_too_late_or_forged(site, monkeypatch):
    http.route_via_proxy(SOURCE)
    calls = call.Calls()
    calls.send()
    site.answer([(SOURCE, "x", day())], key="22" * 32)
    assert calls.collect(wait=True) == set() and not http.proxy_has(SOURCE) and not http._called
    http.want(EVENT)
    http.route_host(EVENT)
    assert calls.send() == 1
    now = time.time()
    monkeypatch.setattr(call.time, "time", lambda: now + call.WAIT_S + 1)
    assert calls.collect(wait=True) == set() and not http._called and not calls.pending


def test_not_set_up(site, monkeypatch):
    monkeypatch.setenv("TE_RELAY_URL", "")
    http.route_via_proxy(SOURCE)
    assert call.Calls().send() == 0 and not site.sent


class Src:
    def __init__(self, sid, url, fetch):
        self.cfg, self.fetch, self.skipped = SimpleNamespace(id=sid, url=url, options={}), fetch, []


def event(sid, title):
    return SimpleNamespace(source=SimpleNamespace(source_id=sid), title=title)


def test_only_the_sources_that_missed_a_page_are_read_again(site):
    http.route_host(EVENT)
    texts = iter([["bez opisu"], ["z opisem", "nowe"]])

    def reading():
        http.want(EVENT)
        return [event("a", t) for t in next(texts)]
    a, b = Src("a", OTHER, reading), Src("b", OTHER + "2", lambda: [event("b", "stałe")])
    stats, by = {}, {}
    events = []
    for s in (a, b):
        by[s.cfg.id] = pipeline.run_source(s, stats)
        events += by[s.cfg.id]
    assert http._asked_by == {EVENT: {"a"}}
    b.fetch = None  # would fail
    events = pipeline.read_called([a, b], {EVENT}, stats, by, events)
    assert [e.title for e in events] == ["stałe", "z opisem", "nowe"] and stats["a"]["events"] == 2 and len(by["a"]) == 2

    def broken():
        raise ValueError
    a.fetch = broken  # keeps what the first read gave
    assert pipeline.read_called([a, b], {EVENT}, stats, by, events) == events and stats["a"]["ok"]
