"""A video's post is read like any other, its cover taken as its picture (29.12.2026)."""
from datetime import date

import httpx

from tarnow_events import http
from tarnow_events.sources.facebook_posts import PostStore, parse_wall, wall_key
from test_facebook_posts import DAY, NOW, FakeAi, source, story, wall  # noqa: F401

COVER = "https://scontent/cover.jpg"


def video(pid, text, t, **kw):
    s = story(pid, text, t, video=True, **kw)
    s["attachments"][0]["styles"]["attachment"]["media"]["preferred_thumbnail"] = {"image": {"uri": COVER}}
    return s


def test_a_shared_video_gives_its_text_and_its_cover():
    band = video("500", "Już 27.11 zagramy w Tarnowie „U Jana”, Rynek 14", NOW - DAY)
    p, own, clip = parse_wall(wall(story("1", "Andrzejki już w ten piątek zespół Alergen", NOW - DAY, shared=band),
                                   story("2", "Zapraszamy", NOW - 2 * DAY, photos=["https://scontent/a.jpg"], shared=band),
                                   story("3", "Klip", NOW - 3 * DAY, video=True)))
    assert p["text"] == "Andrzejki już w ten piątek zespół Alergen\n\nJuż 27.11 zagramy w Tarnowie „U Jana”, Rynek 14"
    assert p["photos"] == [(COVER, "")] and p["cover"] and p["video"]
    assert [u for u, _ in own["photos"]] == ["https://scontent/a.jpg"] and not own["cover"]  # a photo before a cover
    assert clip["photos"] == [] and not clip["cover"]


def fetch(source, monkeypatch, ai, *stories):  # noqa: F811
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=wall(*stories), headers={"X-Proxy-Day": date.today().isoformat()}))
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    monkeypatch.setattr("tarnow_events.sources.facebook_posts._images",
                        lambda post: [(u, "image/jpeg", b"x") for u, _ in post["photos"]])
    return list(source.fetch())


def test_the_hour_is_looked_for_on_a_videos_cover(source, monkeypatch):  # noqa: F811
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [
        {"title": "Alergen", "start": "2027-01-08T20:00" if img else "2027-01-08", "category": "koncerty"}]})
    e, = fetch(source, monkeypatch, ai, video("1", "Już 8 stycznia zagramy u Was, zapraszamy!", NOW - DAY))
    assert ai.asked == [(["1"], False), (["1"], True)]
    assert e.start.hour == 20 and e.image == COVER


def test_a_video_passed_over_before_is_read_once(source, monkeypatch):  # noqa: F811
    s = story("1", "Koncert 8 stycznia o 20:00, wstęp wolny", NOW - DAY, video=True, photos=["https://scontent/a.jpg"])
    from tarnow_events.sources.facebook_posts import post_hash
    store = PostStore(source.settings.cache_dir)
    store.put("1", t=NOW - DAY, h=post_hash(parse_wall(wall(s))[0]), ev=[], why="video", k1=1,
              page=wall_key(source.cfg.url))
    store.save()
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [{"title": "Koncert", "start": "2027-01-08T20:00"}]})
    assert [e.title for e in fetch(source, monkeypatch, ai, s)] == ["Koncert"]
    assert [e.title for e in fetch(source, monkeypatch, ai, s)] == ["Koncert"]
    assert len(ai.asked) == 1


def test_posters_are_read_before_covers(source, monkeypatch):  # noqa: F811
    ai = FakeAi(lambda p, img: {"needs_image": not img, "events": []})
    fetch(source, monkeypatch, ai, video("1", "Szczegóły na plakacie, zapraszamy!", NOW - DAY),
          story("2", "Plakat mówi wszystko, zapraszamy", NOW - 2 * DAY, photos=["https://scontent/a.jpg"]))
    assert ai.asked == [(["1", "2"], False), (["2"], True), (["1"], True)]
