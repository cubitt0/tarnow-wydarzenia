"""Restaurants' walls: a Page's own look-back (posts_days), and a dinner on a set day is an event (29.12.2026)."""
import json

from tarnow_events import http
from tarnow_events.ai import POSTS_PROMPT
from tarnow_events.config import load_sources
from tarnow_events.sources.facebook_posts import POSTS_DAYS, parse_wall


def test_a_page_is_scrolled_back_its_own_days_and_a_group_a_week(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "_wall_urls", {})
    f = tmp_path / "sources.yaml"
    f.write_text("""sources:
  - {id: a, name: A, type: facebook_posts, url: "https://www.facebook.com/a", posts_days: 21}
  - {id: b, name: B, type: facebook_posts, url: "https://www.facebook.com/b"}
  - {id: g, name: G, type: facebook_posts, url: "https://www.facebook.com/groups/1", posts_days: 30}
""", encoding="utf-8")
    load_sources(f)
    assert http._wall_urls == {"https://www.facebook.com/a": 21, "https://www.facebook.com/b": POSTS_DAYS,
                               "https://www.facebook.com/groups/1": POSTS_DAYS}


def test_a_dinner_on_a_set_day_is_an_event_and_takeaway_is_not():
    assert "sylwestrowa = 31 grudnia" in POSTS_PROMPT and "półmiski do zamówienia" in POSTS_PROMPT


def test_a_post_of_pictures_alone_is_kept_beside_others():
    photo = "https://www.facebook.com/photo/?fbid=11&set=pcb.10"
    shown = [{"text": "", "date": "piątek, 11 grudnia 2026 o 10:16", "links": [photo], "imgs": [["https://x.example/a.jpg", ""]]},
             {"text": "Zapraszamy na", "date": None, "links": [], "imgs": []},
             {"text": "Zapraszamy na koncert w sobotę", "date": None, "links": [], "imgs": []}]
    posts = parse_wall(json.dumps({"v": 1, "xhr": [], "html": "", "dom": shown}))
    assert [p["text"] for p in posts] == ["", "Zapraszamy na koncert w sobotę"]
    assert posts[0]["photos"] and posts[0]["url"] == photo and posts[0]["t"]
