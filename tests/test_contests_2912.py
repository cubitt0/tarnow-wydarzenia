"""Contests on walls (user, 29.12.2026: "it's important ai doesn't just skip over them"): a food word hid those that
never say "konkurs", two posted on one day became one, and one with no closing day was over the day after its post."""
from datetime import date, datetime, timedelta

import httpx
import pytest

from tarnow_events import contest, dedup, http
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.seo import timeline_box
from tarnow_events.sources import facebook_posts as fp
from test_facebook_posts import NOW, FakeAi, source, story, wall  # noqa: F401

DAY = datetime(2026, 12, 20, tzinfo=TZ)


def made(title="Konkurs: pizza 42 cm", start=DAY, end=None, c=None, url="https://www.facebook.com/a/posts/1"):
    return Event(title=title, start=start, end=end, all_day=True, categories=["konkursy"], contest=c,
                 source=SourceRef("fb", "Facebook - A", url))


@pytest.mark.parametrize("text", [
    "Za darmo – w Bujani Pizza! Zostaw komentarz", "Zgarnij pizzę 42 cm! Oznacz znajomego", "Voucher na kolację: wylosujemy jedną osobę, udostępnij post",
    "Mikołajkowy konkurs w pizzerii", "Nagroda: deser dla dwojga"])
def test_a_contest_for_food_is_not_skipped_as_food(text):
    assert not fp.skipped(text)


@pytest.mark.parametrize("text", ["Dziś w menu pierogi, zamów z dowozem", "Rabat 20% na wszystkie burgery", "Lunch dnia: zupa i pizza"])
def test_food_alone_is_still_skipped(text):
    assert fp.skipped(text)


def test_a_contest_with_no_closing_day_stays_and_is_not_told_as_closed():
    e = made()
    contest.assume_end(e)
    assert contest.deadline(e) == date(2026, 12, 20) + timedelta(days=contest.OPEN_DAYS) and contest.open_ended(e)
    contest.assume_end(e)
    contest.finish([e])
    assert e.contest["tl"] == [["2026-12-20", "ogłoszenie", None, 0]]
    assert dedup.ident_day(e) == date(2026, 12, 20)  # its page's address does not follow the guess
    box = timeline_box(e, today=date(2026, 12, 23))
    assert "koniec zgłoszeń" not in box and " data-nd" in box


def test_a_closing_day_named_among_the_dates_is_the_end():
    e = made(c={"pr": "Pizza", "tl": [["2026-12-24", "losowanie"], ["2026-12-26", "wyniki"]]})
    contest.assume_end(e)
    assert contest.deadline(e) == date(2026, 12, 24) and not contest.open_ended(e)


def test_a_named_end_wins_over_a_guess_when_merged():
    guess, told = made(), made(end=DAY + timedelta(days=3), c={"pr": "Pizza"}, url="https://a.pl/1")
    contest.assume_end(guess)
    guess.priority, told.priority = 70, 40
    guess.source.priority = 70
    e = dedup.merge([guess, told])
    assert contest.deadline(e) == date(2026, 12, 23) and not contest.open_ended(e) and e.contest["pr"] == "Pizza"


def item(title, start, end=None):
    return {"title": title, "start": start, "end": end, "category": "konkursy"}


def test_a_reminder_is_the_same_contest_and_another_prize_is_not():
    e = made()
    assert fp.same_contest(e, item("Konkurs: duża pizza 42 cm", "2026-12-18"))
    assert not fp.same_contest(e, item("Konkurs: voucher do kina", "2026-12-20"))
    assert not fp.same_contest(e, item("Konkurs: pizza 42 cm", "2026-12-13"))                 # last week's
    assert not fp.same_contest(e, item("Konkurs: pizza 42 cm", "2026-12-17", "2026-12-19"))   # closed before


def post(text, day):
    return {"t": int(datetime(2026, 12, day, 12, tzinfo=TZ).timestamp()), "text": text}


def test_results_close_a_contest_and_a_promise_of_them_does_not():
    e = made()
    assert fp.contest_closed(e, [post("Wyniki konkursu ogłosimy w piątek!", 21), post("Zwycięzcę wylosujemy jutro", 22)]) is None
    assert fp.contest_closed(e, [post("Konkurs wygrał \nPiotr", 23), post("Zwycięzcy, gratulacje", 27)]) == date(2026, 12, 23)
    assert fp.contest_closed(e, [post("Konkurs wygrała Anna", 19)]) is None                   # an earlier contest's
    contest.close(e, date(2026, 12, 23))
    contest.assume_end(e)
    assert contest.deadline(e) == date(2026, 12, 23)


def wall_of(source, monkeypatch, ai, *stories):  # noqa: F811
    monkeypatch.setattr(http, "get", lambda url, **kw: httpx.Response(
        200, text=wall(*stories), headers={"X-Proxy-Day": date.today().isoformat()}))
    monkeypatch.setattr("tarnow_events.ai.gemini", lambda settings: ai)
    return list(source.fetch())


def test_two_contests_posted_on_one_day_are_two(source, monkeypatch):  # noqa: F811
    today = date.today().isoformat()
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [
        {"title": f"Konkurs: {'pizza' if p['id'] == '1' else 'bilety do kina'}", "start": today, "category": "konkursy"}]})
    got = wall_of(source, monkeypatch, ai, story("1", "Wygraj pizzę, skomentuj post", NOW), story("2", "Wygraj bilety, skomentuj post", NOW))
    assert sorted(e.title for e in got) == ["Konkurs: bilety do kina", "Konkurs: pizza"]


def test_a_contest_answered_with_nothing_is_asked_about_once_more(source, monkeypatch):  # noqa: F811
    today = date.today().isoformat()
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [
        {"title": "Konkurs: pizza", "start": today, "category": "konkursy"}] if p["text"].startswith(fp.CONTEST_NOTE) else []})
    s = (story("1", "Pizza za darmo! Oznacz znajomego w komentarzu", NOW), story("2", "Dowóz za darmo, koncert był piękny", NOW))
    assert [e.title for e in wall_of(source, monkeypatch, ai, *s)] == ["Konkurs: pizza"]
    assert ai.asked == [(["1", "2"], False), (["1"], False)]
    assert [e.title for e in wall_of(source, monkeypatch, ai, *s)] == ["Konkurs: pizza"] and len(ai.asked) == 2


def test_a_post_left_out_by_its_words_is_read_when_a_word_is_added(source, monkeypatch):  # noqa: F811
    s = story("1", "Zgarnij pizzę! Polub post", NOW)
    store = fp.PostStore(source.settings.cache_dir)
    store.put("1", t=NOW, h=fp.post_hash(fp.parse_wall(wall(s))[0]), ev=[], why="skip", k1=1, page=fp.wall_key(source.cfg.url))
    store.save()
    ai = FakeAi(lambda p, img: {"needs_image": False, "events": [{"title": "Konkurs: pizza", "start": date.today().isoformat(), "category": "konkursy"}]})
    assert [e.title for e in wall_of(source, monkeypatch, ai, s)] == ["Konkurs: pizza"]


def test_a_contest_for_tickets_stays_beside_the_play_it_gives_them_to():
    evening = datetime(2026, 12, 30, 18, tzinfo=TZ)
    play = Event(title="Prawda", start=evening, end=None, all_day=False, categories=["teatr"], town="Tarnów",
                 location_name="Teatr im. Ludwika Solskiego", source=SourceRef("teatr", "Teatr", "https://teatr.pl/prawda"))
    prize = made("Konkurs: podwójne zaproszenie na spektakl „Prawda”", start=evening.replace(hour=0) - timedelta(days=1),
                 end=evening.replace(hour=0), c={"pr": "Podwójne zaproszenie"})
    prize.town, prize.location_name = "Tarnów", "Teatr im. Ludwika Solskiego"
    got = dedup.deduplicate([play, prize], {})
    assert sorted(e.title for e in got) == sorted([play.title, prize.title]) and len({e.uid for e in got}) == 2
    # the same contest, filed by another source under another kind, is one
    other = Event(title="V Gminny Przegląd Kolęd", start=evening, end=None, all_day=False, categories=["koncerty"], town="Tarnów",
                  source=SourceRef("gmina", "Gmina", "https://gmina.pl/1"))
    assert not dedup.prize_and_show(made("Konkurs: V Gminny Przegląd Kolęd"), other)


def test_a_local_groups_contest_for_a_concert_far_away_is_placed_at_home():
    from types import SimpleNamespace as NS

    from tarnow_events import pipeline

    class Geo:
        def town(self, t):
            return {"Kraków": (50.06, 19.94), "Tarnów": (50.0121, 20.9858)}.get(t)

        def query(self, q):
            return (50.06, 19.94) if "Kraków" in q else None

    cfg = NS(type="facebook_posts", town="Tarnów", location=None, options={}, id="fb-grupa")
    e = made("Konkurs: podwójna wejściówka na koncert Małe TGD")
    e.town, e.location_name = "Kraków", "Kino Kijów"
    assert pipeline.locate(e, cfg, Geo(), 50) > 50
    assert pipeline.prize_elsewhere(e, cfg) and pipeline.locate(e, cfg, Geo(), 50) < 5
    assert e.town == "Tarnów" and e.location_name is None
    far = made("Koncert Małe TGD")
    far.categories = ["koncerty"]
    assert not pipeline.prize_elsewhere(far, cfg)                                   # the concert itself is far away
    assert not pipeline.prize_elsewhere(e, NS(type="facebook_posts", town=None))    # the search: all of Poland
