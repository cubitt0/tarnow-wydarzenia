"""An event's pictures read by the AI for what its text lacks (pictures_read.py, 20.12.2026: Żegocina's jarmark said
"Szczegółowy program na 20 grudnia dostępny poniżej" and the programme was only a picture)."""

from datetime import datetime, timedelta

from tarnow_events import pictures_read
from tarnow_events.describe import improve_descriptions
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pictures_read import read_pictures, wants

NOW = datetime.now(TZ)
PROGRAMME = "- 14:00 Uroczyste rozpoczęcie\n- 16:00 Rozświetlenie Żegocińskiej Choinki\n- 18:00 Akordeoniści"


def ev(title, text, start=None, images=("https://z.pl/program.jpg",), image="https://z.pl/cover.jpg"):
    e = Event(title=title, start=start or NOW + timedelta(days=1), town="Żegocina",
              source=SourceRef("zeg", "Gmina Żegocina", "https://z.pl/a"), description=text)
    e.source_texts, e.image, e.images, e.all_day = [("zeg", "Gmina Żegocina", text)], image, list(images), True
    return e


class FakeAI:
    enabled = True

    def __init__(self, tmp_path, answer=PROGRAMME):
        self.cache_dir, self.answer, self.asked = tmp_path, answer, []

    def budget_left(self):
        return True

    def read_pictures(self, *, title, when, place, text, images):
        self.asked.append((title, len(images), text))
        return self.answer


def test_which_events_have_their_pictures_read():
    assert wants(ev("Jarmark", "Program poniżej."), NOW)  # pictures besides the poster
    assert wants(ev("Koncert", "Szczegółowy program na plakacie.", images=()), NOW)  # the text points to it
    full = "Koncert kolęd w kościele parafialnym. " * 6  # a poster alone with a text that says it (since 21.12.2026
    assert not wants(ev("Koncert", full, images=()), NOW)  # a thin text has its poster read: test_posters_2112b)
    assert not wants(ev("Jarmark", "Program poniżej.", start=NOW - timedelta(days=2)), NOW)  # over
    assert not wants(ev("Jarmark", "Program poniżej.", image=None, images=()), NOW)  # no pictures


def test_the_programme_becomes_a_text_read_once(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures_read, "_picture", lambda url, store, base: b"webp")
    ai = FakeAI(tmp_path)
    e = ev("II Żegociński Jarmark Bożonarodzeniowy", "Szczegółowy program na 20 grudnia dostępny poniżej.")
    stats = read_pictures([e], ai, tmp_path, NOW)
    assert stats["pictures_read"] == 1 and ai.asked[0][1] == 2 and "dostępny poniżej" in ai.asked[0][2]
    assert e.source_texts[-1] == ("zeg/plakat", "Gmina Żegocina, z plakatu", PROGRAMME)
    again = ev("II Żegociński Jarmark Bożonarodzeniowy", "Szczegółowy program na 20 grudnia dostępny poniżej.")
    assert read_pictures([again], ai, tmp_path, NOW)["pictures_read"] == 0 and len(ai.asked) == 1  # cached
    assert again.source_texts[-1][2] == PROGRAMME


def test_nothing_new_on_the_pictures_adds_no_text(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures_read, "_picture", lambda url, store, base: b"webp")
    e = ev("Jarmark", "Program poniżej.")
    read_pictures([e], FakeAI(tmp_path, answer=""), tmp_path, NOW)
    assert len(e.source_texts) == 1


def test_a_few_a_build_soonest_first_and_none_for_events_over(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures_read, "_picture", lambda url, store, base: b"webp")
    ai = FakeAI(tmp_path)
    events = [ev(f"Jarmark {d}", "Program poniżej.", start=NOW + timedelta(days=d)) for d in (5, 1, 3, -2)]
    stats = read_pictures(events, ai, tmp_path, NOW, per_run=2)
    assert [t for t, _, _ in ai.asked] == ["Jarmark 1", "Jarmark 3"] and stats["pictures_waiting"] == 1


def test_pictures_that_cannot_be_read_are_not_asked_about(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures_read, "_picture", lambda url, store, base: None)
    ai = FakeAI(tmp_path)
    read_pictures([ev("Jarmark", "Program poniżej.")], ai, tmp_path, NOW)
    read_pictures([ev("Jarmark", "Program poniżej.")], ai, tmp_path, NOW)
    assert ai.asked == []


def test_the_description_is_written_from_the_programme_too(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures_read, "_picture", lambda url, store, base: b"webp")
    e = ev("II Żegociński Jarmark Bożonarodzeniowy", "Już w ten weekend zapraszamy na jarmark. Szczegółowy program "
           "na 20 grudnia dostępny poniżej.")
    read_pictures([e], FakeAI(tmp_path), tmp_path, NOW)
    # The main source's page text in place of its lead (images.full_text): the programme is still sent.
    e.description = e.description + " Na Placu GS czekać będą stoiska z rękodziełem, regionalne przysmaki i wypieki."
    sent = []

    class Writer:
        enabled, cache_dir, desc_models = True, tmp_path, ["w"]

        def describe(self, items, writers_only=False):
            sent.extend(items)
            return {it["id"]: {"d": "Jarmark z programem od 14:00: występy, choinka o 16:00 i akordeoniści na koniec.",
                               "h": "14:00", "m": "w"} for it in items}

    improve_descriptions([e], Writer(), NOW)
    assert any(name.endswith(", z plakatu") and "16:00" in text for name, text in sent[0]["texts"])
    assert "16:00" in e.description and (e.start.hour, e.all_day) == (14, False)


def test_a_line_of_hashtags_then_words_is_told_at_once():
    """Ten hashtags before "Wyświetl mniej" took 119 s to tell from a line of hashtags (20.12.2026)."""
    import time
    from tarnow_events.mdtext import _TAGS_LINE
    line = ("#TSAMNKWL #TSA #HeavyMetal #PolskiRock #Koncert #LiveMusic #Rock #Metal #KoncertNaŻywo #MuzykaNaŻywo "
            "Wyświetl mniej")
    t = time.perf_counter()
    assert not _TAGS_LINE.match(line)
    assert time.perf_counter() - t < 0.1
    for yes in ("#tarnów #koncert", "#A1, #b. #Ż|#x", "#weekendwtarnowie"):
        assert _TAGS_LINE.match(yes), yes
    for no in ("#1 #2", "### Program", "#tarnów i okolice", "##", "#_"):
        assert not _TAGS_LINE.match(no), no


def test_an_all_day_event_is_on_until_the_midnight_after_its_last_day():
    from tarnow_events.models import TZ
    fair = Event(title="Jarmark", start=datetime(2026, 12, 19, tzinfo=TZ), end=datetime(2026, 12, 20, tzinfo=TZ),
                 all_day=True, source=SourceRef("c", "C", "u"))
    assert fair.over_at == datetime(2026, 12, 21, tzinfo=TZ)
    one = Event(title="Kiermasz", start=datetime(2026, 12, 20, tzinfo=TZ), all_day=True, source=SourceRef("c", "C", "u"))
    assert one.over_at == datetime(2026, 12, 21, tzinfo=TZ)
    timed = Event(title="Koncert", start=datetime(2026, 12, 20, 18, tzinfo=TZ), source=SourceRef("c", "C", "u"))
    assert timed.over_at == timed.start
    fair.image, fair.images, fair.source_texts = "https://z.pl/a.jpg", ["https://z.pl/b.jpg"], []
    assert wants(fair, datetime(2026, 12, 20, 21, tzinfo=TZ))  # its last evening: still read
