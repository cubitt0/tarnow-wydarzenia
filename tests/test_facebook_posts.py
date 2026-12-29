"""Events from a Facebook Page's posts: the proxy's copy of its wall (Facebook's own JSON), read by the AI once
per post."""

import json
import re
import time
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from tarnow_events import http
from tarnow_events.config import SourceConfig
from tarnow_events.sources import facebook_posts
from tarnow_events.sources.facebook_posts import (FacebookPostsSource, WallReader, parse_wall, skipped,
                                                   wall_url)

NOW = int(time.time())
DAY = 86400


def story(pid, text, t, photos=(), video=False, event=None, shared=None):
    attachments = []
    for i, uri in enumerate(photos):
        attachments.append({"styles": {"attachment": {"media": {
            "__typename": "Photo", "id": f"{pid}{i}", "photo_image": {"uri": uri},
            "accessibility_caption": "Może być zdjęciem przedstawiającym tekst „KARAOKE”"}}}})
    if video:
        attachments.append({"styles": {"__typename": "StoryAttachmentFBReelsStyleRenderer",
                                       "attachment": {"media": {"__typename": "Video", "id": "9"}}}})
    if event:
        attachments.append({"target": {"__typename": "Event", "id": event}})
    node = {"__typename": "Story", "post_id": pid, "creation_time": t, "actors": [{"name": "Pub Pod Gwiazdami"}],
            "permalink_url": f"https://www.facebook.com/pubpodgwiazdami/posts/pfbid{pid}",
            "comet_sections": {"content": {"story": {"message": {"text": text}}}}, "attachments": attachments}
    if shared:
        node["attached_story"] = shared
    return node


def wall(*stories):
    """A scroll's answer as Facebook streams it: the first post inside the feed, each next one on its own line."""
    first, *rest = stories
    lines = [{"data": {"node": {"__typename": "User", "timeline_list_feed_units": {"edges": [{"node": first}]}}}}]
    lines += [{"label": "x$stream$y", "path": ["node", "timeline_list_feed_units", "edges", i + 1],
               "data": {"node": s}} for i, s in enumerate(rest)]
    return json.dumps({"v": 1, "xhr": ["\n".join(json.dumps(x) for x in lines)], "html": ""})


def test_wall_url_from_the_events_list():
    assert wall_url("https://www.facebook.com/pubpodgwiazdami/upcoming_hosted_events") == \
        "https://www.facebook.com/pubpodgwiazdami"
    assert wall_url("https://www.facebook.com/profile.php?id=615&sk=upcoming_hosted_events") == \
        "https://www.facebook.com/profile.php?id=615"
    assert wall_url("https://www.facebook.com/pubpodgwiazdami") == "https://www.facebook.com/pubpodgwiazdami"


def test_posts_from_every_streamed_line():
    original = story("500", "Oryginał innej strony", NOW - 9 * DAY)
    posts = parse_wall(wall(
        story("1", "Karaoke w piątek od 20:00", NOW - DAY, photos=["https://scontent/a.jpg"]),
        story("2", "Zobaczcie nasz nowy klip", NOW - DAY, video=True),
        story("3", "", NOW - 2 * DAY, event="777"),
        story("4", "Udostępniamy:", NOW - 3 * DAY, shared=original),
    ))
    assert [p["id"] for p in posts] == ["1", "2", "3", "4"]  # the shared original is not a post of this wall
    assert posts[0]["photos"] == [("https://scontent/a.jpg", "Może być zdjęciem przedstawiającym tekst „KARAOKE”")]
    assert posts[0]["url"].endswith("/posts/pfbid1") and posts[0]["actor"] == "Pub Pod Gwiazdami"
    assert [p["video"] for p in posts] == [False, True, False, False]
    assert posts[2]["events"] == ["777"]
    assert posts[3]["text"] == "Udostępniamy:\n\nOryginał innej strony"


def test_skip_words_only_without_event_words():
    assert skipped("Dziś na lunch zupa dnia i pierogi!")
    assert skipped("Zamówienia z dowozem przez naszą aplikację")
    assert not skipped("Koncert w sobotę o 20:00, a przed nim nasze menu świąteczne")
    assert not skipped("Zapraszamy w piątek")  # nothing to skip: the AI decides
    # a New Year's Eve party with a long menu is still a party
    assert not skipped("31 grudnia zapraszamy Was na Sylwestra z DJ-em, dobrym menu i planem na długą noc. "
                       "Danie główne z karty: burger, pizza lub sałatka. Cena: 349 zł/os.")
    assert skipped("Czy Mikołaj powinien zostawić Wam rózgę? Lunch w naszej restauracji Was uratuje")
    # the Page's own pattern wins over event words: a course's lesson timetable
    timetable = "Harmonogram kursu tańca na grudzień\n2 grudnia godzina 19.30 - Starszaki"
    assert not skipped(timetable)
    assert skipped(timetable, skip=re.compile(r"(?i)harmonogram kursu"))


class FakeAi:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def budget_left(self):
        return True

    def read_posts(self, posts, *, source, default_location, images=None):
        self.asked.append(([p["id"] for p in posts], bool(images)))
        return {p["id"]: self.answers(p, images) for p in posts}


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(WallReader, "calls", 0)
    monkeypatch.setattr(WallReader, "image_calls", 0)
    cfg = SourceConfig(id="fb-posts-pub", name="Facebook - Pub Pod Gwiazdami", type="facebook_posts",
                       url="https://www.facebook.com/pubpodgwiazdami", town="Tarnów")
    return FacebookPostsSource(cfg, SimpleNamespace(cache_dir=tmp_path, radius_km=50.0))


def test_each_post_asked_once_and_lunch_never(source, monkeypatch):
    text = wall(
        story("1", "KARAOKE w ten piątek od 20:00, wstęp wolny", NOW - DAY, photos=["https://scontent/a.jpg"]),
        story("2", "Zobaczcie nasz nowy klip z koncertu!", NOW - DAY, video=True),
        story("3", "Dziś na lunch zupa dnia i schabowy", NOW - DAY),
        story("4", "Koncert dawno temu", NOW - 30 * DAY),
        story("5", "KARAOKE w ten piątek od 20:00, wstęp wolny", NOW - 2 * DAY, photos=["https://scontent/a.jpg"]),
    )
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [
        {"title": "Karaoke", "start": "2026-12-18T20:00", "category": "imprezy", "public_event": True,
         "price": "Wstęp wolny"}] if p["id"] in ("1", "5") else []})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    events = list(source.fetch())
    assert ai.asked == [(["1", "2"], False)]  # one request, a video in it; the same text again (5) reuses its answer
    # the same night in two posts: once, from the newer post
    assert [(e.title, e.source.source_name, e.image) for e in events] == [
        ("Karaoke", "Facebook - Pub Pod Gwiazdami", "https://scontent/a.jpg")]
    assert events[0].source.url.endswith("/posts/pfbid1")
    list(source.fetch())
    assert len(ai.asked) == 1  # read again: nothing new is asked


def test_poster_asked_with_its_pictures(source, monkeypatch):
    text = wall(story("1", "Zapraszamy w sobotę! 🎸", NOW - DAY, photos=["https://scontent/p.jpg"]))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    monkeypatch.setattr(facebook_posts, "_images", lambda post: [(post["photos"][0][0], "image/jpeg", b"jpg")])
    ai = FakeAi(lambda p, img: {"needs_image": not img, "events": [
        {"title": "Koncert X", "start": "2026-12-19T20:00", "category": "koncerty", "public_event": True}] if img else []})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert [e.title for e in source.fetch()] == ["Koncert X"]
    assert ai.asked == [(["1"], False), (["1"], True)]
    list(source.fetch())
    assert len(ai.asked) == 2


def test_no_copy_yet_asks_the_proxy(source, monkeypatch):
    def refuse(url, **kw):
        raise http.ProxyLimitReached("asked")
    monkeypatch.setattr(http, "get", refuse)
    assert list(source.fetch()) == []


def test_a_post_only_the_screen_shows():
    """A post shared from Instagram is on the page but not in the feed's data: read from the screen."""
    copy = json.loads(wall(story("1", "Lunch dnia 🍲 zupa i schabowy", NOW - DAY, photos=["https://scontent/l.jpg"])))
    copy["dom"] = [
        {"text": "Lunch dnia zupa i schabowy", "date": None, "links": [], "imgs": [], "video": False},  # the same
        {"text": "Sylwester w Pubie 🥂\n31 grudnia zapraszamy na Sylwestra z DJ-em. Cena: 349 zł/os.",
         "date": "wtorek, 8 grudnia 2026 o 18:05",
         "links": ["https://www.facebook.com/photo/?fbid=555&set=pcb.1"],
         "imgs": [["https://scontent/s.jpg", "Może być zdjęciem przedstawiającym tekst"]], "video": False},
        {"text": "", "date": None, "links": ["https://www.facebook.com/photo/?fbid=10&set=x"], "imgs": [], "video": False},
        # the same post before its "Wyświetl więcej" was opened
        {"text": "Sylwester w Pubie 🥂\n31 grudnia zapra… Wyświetl więcej", "date": None, "links": [], "imgs": [],
         "video": False},
    ]
    posts = parse_wall(json.dumps(copy))
    assert [p["id"] for p in posts][0] == "1" and len(posts) == 2
    extra = posts[1]
    assert extra["screen"] and extra["text"].startswith("Sylwester w Pubie")
    assert datetime_of(extra["t"]) == "2026-12-08 18:05"
    assert extra["url"] == "https://www.facebook.com/photo/?fbid=555&set=pcb.1"
    assert extra["photos"] == [("https://scontent/s.jpg", "Może być zdjęciem przedstawiającym tekst")]


def datetime_of(t):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(t, ZoneInfo("Europe/Warsaw")).strftime("%Y-%m-%d %H:%M")


def test_an_undated_screen_post_is_asked_as_recent(source, monkeypatch):
    copy = json.loads(wall(story("1", "Dziś na lunch zupa dnia", NOW - DAY)))
    copy["dom"] = [{"text": "Sylwester z DJ-em 31 grudnia, cena 349 zł", "date": None, "links": [], "imgs": [],
                    "video": False}]
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=json.dumps(copy), headers={"X-Proxy-Day": date.today().isoformat()}))
    seen_days = []
    ai = FakeAi(lambda p, img: seen_days.append(p["day"]) or {"needs_image": False, "events": [
        {"title": "Sylwester", "start": "2026-12-31T20:00", "category": "imprezy", "public_event": True}]})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert [e.title for e in source.fetch()] == ["Sylwester"]
    assert seen_days[0].startswith("nieznany")
    list(source.fetch())
    assert len(ai.asked) == 1


def test_an_announcement_stays_after_its_post_is_older_than_the_days_read(source, monkeypatch):
    sylwester = story("7", "Sylwester z DJ-em 31 grudnia, 349 zł", NOW - 2 * DAY, photos=["https://scontent/s.jpg"])
    later = wall(story("8", "Karaoke w piątek od 20:00", NOW - DAY))
    copies = iter([wall(sylwester), later])
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=next(copies), headers={"X-Proxy-Day": date.today().isoformat()}))
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [
        {"title": "Sylwester" if p["id"] == "7" else "Karaoke", "start": "2026-12-31T20:00" if p["id"] == "7"
         else "2026-12-18T20:00", "category": "imprezy", "public_event": True}]})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert [e.title for e in source.fetch()] == ["Sylwester"]
    # a week on: the wall read no longer reaches the Sylwester post, its event stays (not asked again)
    events = list(source.fetch())
    assert sorted(e.title for e in events) == ["Karaoke", "Sylwester"]
    sylw = next(e for e in events if e.title == "Sylwester")
    assert sylw.source.url.endswith("/posts/pfbid7") and sylw.image == "https://scontent/s.jpg"
    assert [ids for ids, _ in ai.asked] == [["7"], ["8"]]


def test_posters_without_text_are_each_asked(source, monkeypatch):
    text = wall(story("1", "", NOW - DAY, photos=["https://scontent/karaoke.jpg"]),
                story("2", "", NOW - 2 * DAY, photos=["https://scontent/quiz.jpg"]))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    monkeypatch.setattr(facebook_posts, "_images",
                        lambda post: [(post["photos"][0][0], "image/jpeg", post["photos"][0][0].encode())])
    def answer(p, img):
        if not img:
            return {"needs_image": True, "events": []}
        title = "Karaoke" if p["id"] == "1" else "Quiz"
        return {"needs_image": False, "events": [{"title": title, "start": "2026-12-18T20:00" if title == "Karaoke"
                                                  else "2026-12-19T20:00", "category": "imprezy", "public_event": True}]}
    ai = FakeAi(answer)
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert sorted(e.title for e in source.fetch()) == ["Karaoke", "Quiz"]


def link_story(pid, text, t, url, image):
    node = story(pid, text, t)
    node["attachments"] = [{"media": {"__typename": "GenericAttachmentMedia", "id": "77"}, "styles": {"attachment": {
        "media": {"__typename": "GenericAttachmentMedia", "id": "77",
                  "flexible_height_share_image": {"uri": image, "width": 526, "height": 526},
                  "large_share_image": {"uri": image + "&crop", "width": 526, "height": 275}},
        "story_attachment_link_renderer": {"attachment": {"web_link": {"__typename": "ExternalWebLink", "url": url}}},
        "action_links": [{"__typename": "LinkOpenActionLink", "url": "https://l.facebook.com/l.php?u=x"}]}}}]
    return node


def test_a_link_posts_event_has_the_articles_picture_and_page(source, monkeypatch):
    article = "https://kaplanowka.pl/blog/choinka-tarnow-gdzie-kupic/"
    posts = parse_wall(wall(link_story("7", "Choinka w Tarnowie – gdzie kupić? 16 grudnia akcja „Choinka dla Życia”.",
                                       NOW - DAY, article, "https://scontent/share.jpg")))
    assert posts[0]["link"] == article and posts[0]["link_img"] == "https://scontent/share.jpg"
    assert posts[0]["photos"] == []

    def copy(age):
        return wall(link_story("7", "Choinka w Tarnowie – gdzie kupić? 16 grudnia akcja „Choinka dla Życia”.",
                               NOW - age * DAY, article, "https://scontent/share.jpg"))

    text = copy(1)
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [
        {"title": "Akcja Choinka dla Życia", "start": "2026-12-16T07:15", "category": "inne", "public_event": True}]})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    (e,) = list(source.fetch())
    assert e.image == "https://scontent/share.jpg"
    assert [r.url for r in e.all_sources()] == [e.source.url, article]
    assert e.all_sources()[1].source_name == "kaplanowka.pl"
    # Older than the days read: the remembered answer keeps the picture and the article.
    text = copy(10)
    (e,) = list(source.fetch())
    assert e.image == "https://scontent/share.jpg" and e.all_sources()[1].url == article


def test_shortened_link_not_taken_and_href_undone():
    from tarnow_events.sources.facebook_posts import _href_link, _text_link, _whole
    text = "Świąteczny turniej, zapraszamy 🙂 https://example.app/.../fc0f4001-5926-4ce8-bf98..."
    assert _text_link(text) is None and _whole("https://example.app/.../fc0f4001-5926-4ce8-bf98") is None
    assert _text_link("Zapisy: https://melee.gg/T/1.") == "https://melee.gg/T/1"
    links = ["https://www.facebook.com/hashtag/turniej",
             "https://l.facebook.com/l.php?u=https%3A%2F%2Fexample.app%2Ft%2Ffc0f4001-5926-4ce8-bf98-1234&h=AT0"]
    assert _href_link(links) == "https://example.app/t/fc0f4001-5926-4ce8-bf98-1234"


def test_event_picture_named_by_the_ai_and_post_texts():
    from tarnow_events.sources.facebook_posts import _picture, post_texts
    post = {"photos": [("cover.jpg", ""), ("w1.jpg", "")], "sent": ["cover.jpg", "w1.jpg", "w4.jpg", "class.jpg"]}
    assert _picture(post, {"picture": 4}) == "class.jpg"
    assert _picture(post, {"picture": 9}) == _picture(post, {}) == "cover.jpg"
    long = "Harmonogram zajęć na grudzień jest gotowy, wybierzcie coś dla siebie!"
    assert post_texts(long, "Zajęcia dla dzieci 0,5-1 rok.", "venue", "Venue") == [
        ("venue", "Venue", long), ("venue", "Venue, o tym wydarzeniu", "Zajęcia dla dzieci 0,5-1 rok.")]
    assert post_texts("Zapraszamy! 🎄", "Warsztaty.", "venue", "Venue") == []


def test_timetable_post_read_before_pictures_were_matched_is_asked_again(source, monkeypatch):
    """A post with several events and several pictures, answered before the AI named each event's picture: asked
    once more with all its pictures, and each event gets the one named for it; never a third time."""
    photos = ["https://scontent/cover.jpg", "https://scontent/week.jpg", "https://scontent/class.jpg"]
    text = wall(story("1", "Harmonogram grudnia gotowy, wybierzcie coś dla siebie!", NOW - DAY, photos=photos))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    monkeypatch.setattr(facebook_posts, "_images", lambda post: [(u, "image/jpeg", b"jpg") for u, _ in post["photos"]])
    two = [{"title": "Zajęcia A", "start": "2026-12-21T11:30", "public_event": True},
           {"title": "Zajęcia B", "start": "2026-12-21T12:30", "public_event": True}]
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": two})  # the first reading: no pictures named
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    first = list(source.fetch())
    assert {e.image for e in first} == {photos[0]}  # the cover for both
    named = [{**two[0], "picture": 3}, {**two[1], "picture": 2}]
    ai.answers = lambda p, img: {"needs_image": False, "events": named if img else two}
    again = {e.title: e.image for e in source.fetch()}
    assert again == {"Zajęcia A": photos[2], "Zajęcia B": photos[1]} and ai.asked[-1] == (["1"], True)
    asked = len(ai.asked)
    assert {e.title: e.image for e in source.fetch()} == again and len(ai.asked) == asked  # not asked a third time


def test_a_post_read_with_its_photos_in_the_old_order_is_known_still():
    from tarnow_events.sources.facebook_posts import post_hash
    post = {"text": "Harmonogram grudnia gotowy, wybierzcie coś dla siebie!", "video": False,
            "photos": [("a.jpg", "Może być grafiką przedstawiającą choinka"), ("b.jpg", "Może być tekstem")],
            "photo_ids": ["1", "2"]}
    old_order = {**post, "photos": post["photos"][::-1], "photo_ids": ["2", "1"]}
    assert post_hash(post, legacy=True) == post_hash(old_order) != post_hash(post)


def test_a_post_whose_pictures_could_not_be_read_is_asked_again(source, monkeypatch):
    photos = ["https://scontent/cover.jpg", "https://scontent/week.jpg"]
    text = wall(story("1", "Harmonogram grudnia gotowy, wybierzcie coś dla siebie!", NOW - DAY, photos=photos))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    pictures = []
    monkeypatch.setattr(facebook_posts, "_images", lambda post: list(pictures))
    one = [{"title": "Zajęcia A", "start": "2026-12-21T11:30", "public_event": True, "picture": 2}]
    ai = FakeAi(lambda p, img: {"needs_image": not img, "events": one if img else []})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert list(source.fetch()) == []  # the pictures could not be read
    pictures[:] = [(u, "image/jpeg", b"jpg") for u in photos]
    assert [(e.title, e.image) for e in source.fetch()] == [("Zajęcia A", photos[1])]


def test_timetable_pictures_read_when_the_text_gives_no_events(source, monkeypatch):
    photos = ["https://scontent/cover.jpg", "https://scontent/week.jpg"]
    text = wall(story("1", "Harmonogram grudnia gotowy, wybierzcie coś dla siebie!", NOW - DAY, photos=photos))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    monkeypatch.setattr(facebook_posts, "_images", lambda post: [(u, "image/jpeg", b"jpg") for u, _ in post["photos"]])
    one = [{"title": "Zajęcia A", "start": "2026-12-21T11:30", "public_event": True, "picture": 2}]
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": one if img else []})  # "pictures not needed"
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert [(e.title, e.image) for e in source.fetch()] == [("Zajęcia A", photos[1])]  # the captions say "tekst"


CONCERT_TEXT = "A my widzimy się już 26 grudnia! Świąteczne spotkanie rozpoczniemy koncertem Wojciecha Jackowca!"


def _concert_wall(monkeypatch):
    text = wall(story("1", CONCERT_TEXT, NOW - DAY, photos=["https://scontent/plakat.jpg"]))
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=text, headers={"X-Proxy-Day": date.today().isoformat()}))
    monkeypatch.setattr(facebook_posts, "_images", lambda post: [(u, "image/jpeg", b"jpg") for u, _ in post["photos"]])


DAY_ONLY = [{"title": "Koncert Wojciecha Jackowca", "start": "2026-12-26", "category": "koncerty", "public_event": True}]
AT_1830 = [{**DAY_ONLY[0], "start": "2026-12-26T18:30", "picture": 1}]


def test_an_event_without_an_hour_is_read_again_with_its_poster(source, monkeypatch):
    # Szczęście, 23.12.2026: the text gave the day, the poster "Koncert Wojciech Jackowiec 18:30"; the AI did not
    # ask for the picture.
    _concert_wall(monkeypatch)
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": AT_1830 if img else DAY_ONLY})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert [(e.title, e.start.hour, e.start.minute, e.all_day) for e in source.fetch()] == [
        ("Koncert Wojciecha Jackowca", 18, 30, False)]
    assert ai.asked == [(["1"], False), (["1"], True)]
    list(source.fetch())
    assert len(ai.asked) == 2  # never a third time


def test_waiting_for_its_poster_the_event_is_listed_as_the_text_gave_it(source, monkeypatch):
    _concert_wall(monkeypatch)
    monkeypatch.setattr(WallReader, "image_calls", WallReader.IMAGE_CALLS_PER_BUILD)  # this build's pictures used up
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": AT_1830 if img else DAY_ONLY})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    assert [(e.title, e.start.day) for e in source.fetch()] == [("Koncert Wojciecha Jackowca", 26)]
    assert [(e.title, e.start.hour) for e in source.fetch()] == [("Koncert Wojciecha Jackowca", 0)]  # still waiting
    monkeypatch.setattr(WallReader, "image_calls", 0)  # the next build
    assert [(e.title, e.start.hour) for e in source.fetch()] == [("Koncert Wojciecha Jackowca", 18)]
    assert ai.asked == [(["1"], False), (["1"], True)]


def test_a_post_answered_before_is_read_again_once_with_its_poster(source, monkeypatch):
    # Answered all day by the earlier rule; the poster read once, its answer kept even when it finds nothing.
    _concert_wall(monkeypatch)
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": DAY_ONLY})
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    monkeypatch.setattr(facebook_posts, "hour_on_picture", lambda events, post: False)
    list(source.fetch())
    monkeypatch.undo()
    _concert_wall(monkeypatch)
    monkeypatch.setattr(WallReader, "calls", 0)
    monkeypatch.setattr(WallReader, "image_calls", 0)
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    ai.answers = lambda p, img: {"needs_image": False, "events": [] if img else DAY_ONLY}  # the poster: nothing
    assert [e.title for e in source.fetch()] == ["Koncert Wojciecha Jackowca"]
    assert ai.asked == [(["1"], False), (["1"], True)]
    assert [e.title for e in source.fetch()] == ["Koncert Wojciecha Jackowca"] and len(ai.asked) == 2


def test_a_contest_is_not_read_again_for_an_hour():
    from tarnow_events.sources.facebook_posts import hour_on_picture
    post = {"photos": [("a.jpg", "Może być zdjęciem przedstawiającym tekst")]}
    assert not hour_on_picture([{"title": "Konkurs: voucher", "start": "2026-12-23", "category": "konkursy"}], post)
    assert hour_on_picture(DAY_ONLY, post)
    assert not hour_on_picture(AT_1830, post)
    assert not hour_on_picture(DAY_ONLY, {"photos": [("a.jpg", "Może być zdjęciem przedstawiającym choinka")]})
