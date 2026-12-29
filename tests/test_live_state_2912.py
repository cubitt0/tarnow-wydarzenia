"""What a build takes over from the live site (scripts/ci/live_state.py): without it the build stops (owner, 29.12.2026)."""

import gzip
import importlib.util
import json
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("live_state", ROOT / "scripts/ci/live_state.py")
live_state = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live_state)

GOOD = {"/state.json": b'{"uids": {"a": "b"}}',
        "/archive.json.gz": gzip.compress(b'{"events": {"b": {}}}'),
        "/submissions.json": b'{"events": {}}',
        "/events.json": b'[{"uid": "b"}]'}


class Site(BaseHTTPRequestHandler):
    def __init__(self, files, asked, *args):
        self.files, self.asked = files, asked
        super().__init__(*args)

    def do_GET(self):
        self.asked.append((self.path, self.headers["User-Agent"]))
        answer = self.files.get(self.path, 404)
        if isinstance(answer, list):  # one answer a try
            answer = answer.pop(0)
        self.send_response(answer if isinstance(answer, int) else 200)
        self.end_headers()
        self.wfile.write(b"<!DOCTYPE html>" if isinstance(answer, int) else answer)

    def log_message(self, *args):
        pass


@pytest.fixture
def run(tmp_path):
    servers = []

    def go(changed=None, **env):
        asked = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Site, {**GOOD, **(changed or {})}, asked))
        servers.append(server)
        Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        code = live_state.main(str(tmp_path / "public"), {"SITE": f"http://127.0.0.1:{server.server_port}", **env}, waits=(0, 0))
        return code, asked

    yield go
    for s in servers:
        s.shutdown()
        s.server_close()


def test_everything_is_taken_over(run, tmp_path):
    code, asked = run()
    assert code == 0
    for name in ("state.json", "archive.json.gz", "submissions.json"):
        assert (tmp_path / "public" / name).read_bytes() == GOOD[f"/{name}"]
    assert (tmp_path / "live-events.json").read_bytes() == GOOD["/events.json"]
    assert all("tarnow-wydarzenia" in agent for _, agent in asked)


@pytest.mark.parametrize("name", ["/state.json", "/archive.json.gz", "/events.json"])
@pytest.mark.parametrize("answer", [403, 404, 500, b"", b"<!DOCTYPE html>", b"{}", b"[]", gzip.compress(b'{"events": {}}')[:20]])
def test_a_file_that_is_not_read_stops_the_build(run, tmp_path, capsys, name, answer):
    code, _ = run({name: answer})
    assert code == 1
    assert f"::error::{name[1:]} of the live site was not read" in capsys.readouterr().out
    assert not (tmp_path / "public" / name[1:]).exists() and (name != "/events.json" or not (tmp_path / "live-events.json").exists())


@pytest.mark.parametrize("name, empty", [("/state.json", b'{"uids": {}}'), ("/archive.json.gz", gzip.compress(b'{"events": {}}'))])
def test_an_empty_one_stops_it_too(run, name, empty):
    assert run({name: empty})[0] == 1


def test_only_the_submissions_may_be_missing(run):
    assert run({"/submissions.json": 404})[0] == 0
    assert run({"/submissions.json": 403})[0] == 1


def test_a_passing_trouble_is_waited_out(run):
    code, asked = run({"/state.json": [503, 404, GOOD["/state.json"]]})
    assert code == 0 and [p for p, _ in asked].count("/state.json") == 3


def test_a_site_nobody_answers_for_stops_the_build(tmp_path):
    assert live_state.main(str(tmp_path / "public"), {"SITE": "http://127.0.0.1:9"}, waits=()) == 1


def test_an_earlier_run_can_still_be_published(run, capsys):
    """The way out when the site itself has lost the files."""
    assert run({"/state.json": 404, "/archive.json.gz": 404}, STATE_OPTIONAL="true")[0] == 0
    said = capsys.readouterr().out
    assert "::warning::state.json" in said and "::error::" not in said


def test_the_build_uses_it():
    """No job may go back to a download that falls back to an empty state."""
    action = (ROOT / ".github/actions/prepare/action.yml").read_text()
    assert "scripts/ci/live_state.py public" in action and '{"uids":{}}' not in action
    assert "scripts/ci/live_state.py" in (ROOT / ".github/workflows/build.yml").read_text()
