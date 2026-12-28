"""Pages that are gone (404/410) are not asked for in every build; and no test reaches the network."""
import json
import socket
import time
from datetime import datetime, timedelta

import httpx
import pytest

from tarnow_events import images
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources import articles

URL = "https://s.example/a"


@pytest.fixture
def asked(monkeypatch):
    calls = []

    def get(url, **kw):
        calls.append(url)
        raise httpx.HTTPStatusError("404", request=httpx.Request("GET", url), response=httpx.Response(404))
    monkeypatch.setattr(articles.http, "get", get)
    return calls


def age(path, days):
    store = json.loads(path.read_text())
    for v in store.values():
        v[1 if isinstance(v, list) else "t"] -= days * 86400
    path.write_text(json.dumps(store))


def test_a_gone_article_is_asked_for_again_only_while_announced(asked, tmp_path):
    read = lambda current: articles.read_articles("s", {}, [URL], tmp_path, current=current)  # noqa: E731
    assert read({URL}) == {} and read({URL}) == {} and asked == [URL]  # once a day at most
    age(tmp_path / "rss-full-s.json", 2)
    read(set())
    assert asked == [URL]  # no longer announced: never again
    read({URL})
    assert asked == [URL, URL]


def test_a_gone_article_keeps_the_text_read_before(asked, tmp_path):
    (tmp_path / "rss-full-s.json").write_text(json.dumps({URL: ["Tekst artykułu", time.time() - 4 * 86400]}))
    for _ in range(2):
        assert articles.read_articles("s", {}, [URL], tmp_path, current=set()) == {URL: "Tekst artykułu"}
    assert asked == [URL]


@pytest.mark.parametrize("days, again", [(3, 2), (-3, 1)])
def test_a_gone_event_page_is_read_again_only_while_its_event_is_to_come(asked, tmp_path, days, again):
    def build():
        e = Event(title="Koncert", start=datetime.now(TZ) + timedelta(days=days), town="Tarnów",
                  source=SourceRef("s", "Źródło", URL), description="Tekst.")
        images.enrich_images([e], tmp_path, set(), full_text={"s": "auto"}, homes={"s": "https://s.example/"})
        return e
    build()
    build()
    assert len(asked) == 1
    age(tmp_path / "images.json", 2)
    assert build().source.url != URL and len(asked) == again


def test_no_test_reaches_the_network():
    with pytest.raises(OSError, match="no network in tests"):
        socket.create_connection(("example.com", 443))
    with pytest.raises(OSError, match="no network in tests"):
        socket.socket().connect(("192.0.2.1", 443))
