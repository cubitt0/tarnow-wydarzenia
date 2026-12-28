"""A wall post the screen showed cut short ("… Wyświetl więcej") is never read as if whole: it waits, and its own page
goes on the proxy's list, its whole text used once the proxy's copy has it. Addresses the screen shows shortened
("https://example.org/koncert/Nazwa/Tarnow...") are replaced by the whole ones from the post's link data. A partial
build can name "via:proxy": every source the proxy fetches for."""

import json
import time
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import http, snapshot
from tarnow_events.config import SourceConfig
from tarnow_events.sources.facebook_posts import (FacebookPostsSource, WallReader, expand_links, parse_wall,
                                                   post_address, whole_text)

NOW = int(time.time())
DAY = 86400
POST = "https://www.facebook.com/venue/posts/pfbid0abc"


def feed_story(pid, text, t):
    return {"__typename": "Story", "post_id": pid, "creation_time": t, "actors": [{"name": "Klub"}],
            "permalink_url": f"https://www.facebook.com/venue/posts/pfbid{pid}",
            "comet_sections": {"content": {"story": {"message": {"text": text}}}}, "attachments": []}


def wall_copy(dom, *stories):
    lines = [{"data": {"node": {"__typename": "User", "timeline_list_feed_units": {
        "edges": [{"node": s} for s in stories]}}}}]
    return json.dumps({"v": 1, "xhr": ["\n".join(json.dumps(x) for x in lines)], "html": "", "dom": dom})


CUT = {"text": "Jak dobrze znasz Tarnów? \nM… Wyświetl więcej", "date": None,
       "links": [f"{POST}?comment_id=1893555811995229", "https://www.facebook.com/photo/?fbid=77&set=a.1"],
       "imgs": [["https://scontent/q.jpg", ""]], "video": False}
WHOLE = ("Jak dobrze znasz Tarnów?\nMamy dla Was quiz o mieście! Czwartek 7 stycznia, godz. 19:00, sala na piętrze. "
         "Drużyny do 5 osób, zapisy w wiadomości.")


def test_a_cut_screen_post_is_marked_and_its_page_known():
    posts = parse_wall(wall_copy([CUT], feed_story("1", "Dziś zamknięte", NOW - DAY)))
    cut = [p for p in posts if p.get("screen")]
    assert len(cut) == 1 and cut[0]["cut"] and cut[0]["text"] == "Jak dobrze znasz Tarnów? \nM…".removesuffix("…")
    # the comment's part of the permalink left out: the post's own page
    assert post_address(cut[0]["url"]) == POST
    assert post_address("https://www.facebook.com/photo/?fbid=77&set=a.1&__tn__=x") == \
        "https://www.facebook.com/photo/?fbid=77&set=a.1"
    # the app marks one it could not open as cut too, its text without the marker
    marked = parse_wall(wall_copy([{**CUT, "text": "Turniej szachowy w sobotę, zapisy do", "cut": True}],
                                  feed_story("1", "Dziś zamknięte", NOW - DAY)))
    assert marked[-1]["cut"]


def test_the_whole_text_from_the_posts_own_page():
    page = ('<html><body><div>Klub</div><script type="application/json">'
            + json.dumps({"require": [{"__typename": "Story", "post_id": "9", "creation_time": NOW - DAY,
                                       "message": {"text": WHOLE}}]})
            + "</script></body></html>")
    assert whole_text(page, "Jak dobrze znasz Tarnów? \nM") == WHOLE
    # without the data, the page's text from the cut post's first line to its footer
    shown = ("<html><body><div>Klub</div><div>Jak dobrze znasz Tarnów?</div><div>Mamy dla Was quiz o mieście!</div>"
             "<div>Czwartek 7 stycznia, godz. 19:00</div><div>Lubię to!</div><div>Komentarz</div></body></html>")
    assert whole_text(shown, "Jak dobrze znasz Tarnów? \nM") == \
        "Jak dobrze znasz Tarnów?\nMamy dla Was quiz o mieście!\nCzwartek 7 stycznia, godz. 19:00"
    assert whole_text(shown, "Zupełnie inny post o czymś") is None
    # no footer before the page's scripts: their data never joins the post's text
    unended = ("<html><body><div>Jak dobrze znasz Tarnów?</div><div>Mamy dla Was quiz o mieście!</div>"
               '<script>{"require":[["ScheduledServerJS"]]}</script><style>.a{b:c}</style></body></html>')
    assert whole_text(unended, "Jak dobrze znasz Tarnów? \nM") == "Jak dobrze znasz Tarnów?\nMamy dla Was quiz o mieście!"


class FakeAi:
    def __init__(self):
        self.asked = []

    def budget_left(self):
        return True

    def read_posts(self, posts, *, source, default_location, images=None):
        self.asked += [p["text"] for p in posts]
        return {p["id"]: {"needs_image": False, "events": [
            {"title": "Quiz o Tarnowie", "start": "2027-01-07T19:00", "category": "imprezy", "public_event": True}]
            if "quiz" in p["text"] else []} for p in posts}


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(WallReader, "calls", 0)
    monkeypatch.setattr(WallReader, "image_calls", 0)
    cfg = SourceConfig(id="fb-posts-venue", name="Facebook - Klub", type="facebook_posts",
                       url="https://www.facebook.com/venue", town="Tarnów")
    return FacebookPostsSource(cfg, SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))


def test_a_cut_post_waits_for_its_page_then_is_read_whole(source, monkeypatch, caplog):
    copy = wall_copy([CUT], feed_story("1", "Dziś zamknięte, zapraszamy jutro", NOW - DAY))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=copy, headers={"X-Proxy-Day": date.today().isoformat()}))
    ai = FakeAi()
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    asked: list[tuple[str, bool]] = []
    page: dict[str, str] = {}

    def from_proxy(url, render=True, login=False):
        asked.append((url, login))
        return httpx.Response(200, text=page[url]) if url in page else None

    monkeypatch.setattr(http, "from_proxy", from_proxy)
    caplog.set_level("INFO")
    assert list(source.fetch()) == []
    assert not any("Jak dobrze" in t for t in ai.asked)  # never asked about the cut text
    assert asked == [(POST, True)]  # its own page asked for, with the login mark
    assert "1 cut short and waiting" in caplog.text

    # the proxy's copy came: the whole text is read, and kept (not asked of the proxy again)
    page[POST] = ('<html><body><script type="application/json">' + json.dumps(
        {"x": {"__typename": "Story", "post_id": "9", "creation_time": NOW - DAY, "message": {"text": WHOLE}}})
        + "</script></body></html>")
    events = list(source.fetch())
    assert [e.title for e in events] == ["Quiz o Tarnowie"]
    assert any(t.startswith("Jak dobrze znasz Tarnów?\nMamy dla Was quiz") for t in ai.asked)
    del page[POST]
    asked.clear()
    assert [e.title for e in source.fetch()] == ["Quiz o Tarnowie"]
    assert asked == []


def test_shortened_addresses_replaced_by_the_whole_ones():
    text = "Ponad Chmurami\nTarnów, 03.12.2027 19.00\nBilety: https://tickets.example.org/koncert/Ponad-Chmurami/Tarnow..."
    href = ("https://l.facebook.com/l.php?u=https%3A%2F%2Ftickets.example.org%2Fkoncert%2FPonad-Chmurami%2FTarnow"
            "%3Futm_source%3Dx&h=AT0")
    whole = "https://tickets.example.org/koncert/Ponad-Chmurami/Tarnow?utm_source=x"
    assert expand_links(text, [href]).endswith("Bilety: " + whole)
    # the middle cut out
    assert expand_links("zapisy tutaj: https://hub.example.app/.../87a1db2c-6897-4d0f-a7d6... \nPrzypominamy",
                        ["https://hub.example.app/pl/turnieje/87a1db2c-6897-4d0f-a7d6-1234/rejestracja"]) == \
        "zapisy tutaj: https://hub.example.app/pl/turnieje/87a1db2c-6897-4d0f-a7d6-1234/rejestracja \nPrzypominamy"
    # no whole address that it begins: it stays as shown
    assert expand_links(text, ["https://other.example.org/a"]) == text

    # a screen post: its link's href gives the whole address, which is also its link
    posts = parse_wall(wall_copy([{"text": text, "date": None, "links": [href], "imgs": [], "video": False}],
                                 feed_story("1", "Dziś zamknięte", NOW - DAY)))
    assert posts[-1]["text"].endswith(whole) and posts[-1]["link"] == whole
    # a feed post: the address in its data
    story = feed_story("2", text, NOW - DAY)
    story["comet_sections"]["content"]["story"]["message"]["ranges"] = [
        {"entity": {"__typename": "ExternalUrl", "url": href, "external_url": whole}}]
    assert parse_wall(wall_copy([], story))[0]["text"].endswith(whole)


def test_a_cut_post_page_is_put_on_the_list_signed_in(monkeypatch, tmp_path):
    monkeypatch.setattr(http, "PROXY_BUNDLE", str(tmp_path / "none"))
    monkeypatch.setattr(http, "PROXY_KEY", "00" * 32)
    monkeypatch.setattr(http, "_bundle_info", {})
    monkeypatch.setattr(http, "_wanted", {})
    monkeypatch.setenv("TE_CACHE_DIR", str(tmp_path / "cache"))
    assert http.from_proxy(POST, render=True, login=True) is None
    assert http._wanted[POST] == {"url": POST, "render": True, "login": True}
    http._login_urls.discard(POST)
    http._render_urls.discard(POST)
    # and a copy of such a page in the proxy's zip is taken, though routed only while the walls are read
    assert http.FB_POST.search(POST) and http.FB_POST.search("https://www.facebook.com/photo/?fbid=1&set=a.2")
    assert not http.FB_POST.search("https://www.facebook.com/venue")


def test_sources_the_proxy_fetches_for():
    configs = [SourceConfig(id="venue", name="V", type="html_ai", url="https://venue.example.org/", options={"proxy": True}),
               SourceConfig(id="page", name="P", type="facebook_pages", url="https://www.facebook.com/p",
                            options={"proxy": "render"}),
               SourceConfig(id="wall", name="W", type="facebook_posts", url="https://www.facebook.com/w"),
               SourceConfig(id="portal", name="N", type="rss", url="https://portal.example.org/feed")]
    assert snapshot.select(configs, {"via:proxy"}) == {"venue", "page", "wall"}
    assert snapshot.select(configs, {"via:proxy", "portal"}) == {"venue", "page", "wall", "portal"}
