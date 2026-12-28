"""Why descriptions were short (audit 21.12.2026, parts 4a, 4c, 4d): posters of thin texts, the descriptions'
allowance spent on rewrites, answers that came on one line."""

import json
from datetime import datetime, timedelta

from tarnow_events import describe, pictures_read
from tarnow_events.config import share
from tarnow_events.describe import clean, improve_descriptions
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pictures_read import read_pictures, wants

NOW = datetime.now(TZ)


class PictureAI:
    enabled = True

    def __init__(self, tmp_path):
        self.cache_dir, self.asked = tmp_path, []

    def budget_left(self):
        return True

    def read_pictures(self, *, title, when, place, text, images):
        self.asked.append(title)
        return "Rynek, od 20:00: koncert, pokaz ognia."


def _poster_event(title, text, day=1):
    e = Event(title=title, start=NOW + timedelta(days=day), town="Tarnów",
              source=SourceRef("fb", "Facebook - Klub", "https://www.facebook.com/events/1"), description=text)
    e.source_texts, e.image = [("fb", "Facebook - Klub", text)], "https://x.example/poster.jpg"
    return e


def test_a_thin_text_has_its_poster_read_a_few_a_build_soonest_first(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures_read, "_picture", lambda url, store, base: b"webp")
    assert wants(_poster_event("Sylwester", "Zapraszamy !"), NOW)
    assert not wants(_poster_event("Sylwester", "Zapraszamy na zabawę sylwestrową w klubie. " * 6), NOW)
    ai = PictureAI(tmp_path)
    events = [_poster_event(f"Sylwester {d}", "Zapraszamy !", day=d) for d in (3, 1, 2)]
    stats = read_pictures(events, ai, tmp_path, NOW, posters_per_run=2)
    assert ai.asked == ["Sylwester 1", "Sylwester 2"] and stats["pictures_read_thin"] == 2
    assert stats["pictures_waiting"] == 1
    assert events[1].source_texts[-1] == ("fb/plakat", "Facebook - Klub, z plakatu", "Rynek, od 20:00: koncert, pokaz ognia.")


def test_the_reserve_share_is_read_from_the_environment():
    assert share("0.3") == 0.3 and share("30") == 0.3 and share("25%") == 0.25 and share("2") == 0.02


def test_rewrites_of_shown_descriptions_leave_the_reserve_to_events_with_none(tmp_path):
    asked = []

    class AI:
        enabled, cache_dir, desc_models, desc_parallel = True, tmp_path, ["w"], 1

        def desc_rewrite_left(self):
            return False  # the day's allowance is down to its reserve

        def describe(self, items, writers_only=False):
            asked.extend(it["title"] for it in items)
            return {it["id"]: {"d": f"Nowy opis wydarzenia {it['title']}, napisany od nowa dla kalendarza.", "m": "w"}
                    for it in items}

    def event(title, uid):
        e = Event(title=title, start=NOW + timedelta(days=2), town="Tarnów", uid=uid,
                  source=SourceRef("s", "Źródło", f"https://s.example/{uid}"), description=f"{title}: tekst źródła.")
        e.source_texts = [("s", "Źródło", e.description)]
        return e

    (tmp_path / "descriptions.json").write_text(json.dumps({"old": {"d": "Opis napisany wcześniej.", "t": 1e12, "m": "w"}}))
    (tmp_path / "descriptions_last.json").write_text(json.dumps({"u-old": "old"}))
    shown, new = event("Koncert kolęd", "u-old"), event("Wieczór poezji", "u-new")
    stats = improve_descriptions([shown, new], AI(), NOW)
    assert asked == ["Wieczór poezji"] and shown.description == "Opis napisany wcześniej."
    assert stats["descriptions_waiting_new"] == 0 and stats["descriptions_waiting_earlier"] == 1
    assert stats["descriptions_reserve_held"] == 1 and stats["descriptions_waiting"] == 1


def test_texts_done_again_do_not_count_against_those_waiting(tmp_path, caplog):
    """27.12.2026: "70 new, -69 waiting": a fallback model's texts written again are new, but none of the queue."""
    class AI:
        enabled, cache_dir, desc_models = True, tmp_path, ["w"]

        def describe(self, items, writers_only=False):
            return {it["id"]: {"d": f"Nowy opis wydarzenia {it['title']}, napisany od nowa dla kalendarza.", "m": "w"}
                    for it in items} if writers_only else {}

    def event(n):
        e = Event(title=f"Koncert {n}", start=NOW + timedelta(days=2), town="Tarnów", uid=f"u{n}",
                  source=SourceRef("s", "Źródło", f"https://s.example/{n}"), description=f"Koncert {n}: tekst źródła.")
        e.source_texts = [("s", "Źródło", e.description)]
        return e
    events = [event(n) for n in range(4)]
    keys = [describe._key(e, describe.distinct_texts(e), describe.DESC_VERSION, describe._facts(e)) for e in events]
    (tmp_path / "descriptions.json").write_text(json.dumps({k: {"d": "Opis słabszego modelu.", "t": 1e12, "m": "lite"} for k in keys[:3]}))
    with caplog.at_level("INFO"):
        stats = improve_descriptions(events, AI(), NOW)
    assert stats["descriptions_new"] == 3 and stats["descriptions_waiting"] == 1
    assert "3 new, 1 waiting" in caplog.text


def test_an_answer_on_one_line_gets_its_heading_and_items_on_lines_of_their_own():
    one_line = ("Ekspozycję można oglądać w filii nr 8 biblioteki do 31 stycznia 2027 roku. ### Warto wiedzieć - Wstęp "
                "wolny - Wernisaż o 18:00")
    assert clean(one_line) == ("Ekspozycję można oglądać w filii nr 8 biblioteki do 31 stycznia 2027 roku.\n\n"
                               "### Warto wiedzieć\n- Wstęp wolny\n- Wernisaż o 18:00")
    assert clean("Sesja w sali narad. W porządku obrad: - Otwarcie sesji - Przyjęcie protokołu z poprzedniej sesji") \
        == "Sesja w sali narad. W porządku obrad:\n- Otwarcie sesji\n- Przyjęcie protokołu z poprzedniej sesji"
    assert "#Konkurs #Tarnów" in clean("Weź udział w naszym konkursie świątecznym! #Konkurs #Tarnów")


def test_a_cached_one_line_answer_is_repaired_not_asked_again(tmp_path):
    from tarnow_events.describe import _load
    (tmp_path / "d.json").write_text(json.dumps({"k": {"d": "Bieg w parku. ### Program - 13:00 Start biegu - 13:05 Marsz",
                                                       "t": 1.0}}))
    assert _load(tmp_path / "d.json")["k"]["d"] == "Bieg w parku.\n\n### Program\n- 13:00 Start biegu\n- 13:05 Marsz"
