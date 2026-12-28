"""Who an event is for (audience.py): the AI's answer kept, shown as one line naming the group."""

from datetime import datetime, timedelta

from tarnow_events.audience import display, normalize, tag_audiences
from tarnow_events.models import TZ, Event, SourceRef


def ev(title, text, in_main=True, start=None):
    start = start or datetime.now(TZ) + timedelta(days=3)  # to come: events over are never asked about
    e = Event(title=title, start=start, source=SourceRef("lib", "Biblioteka", "u"),
              description=text, in_main=in_main)
    e.source_texts = [("lib", "Biblioteka", text)]
    return e


def test_closed_reads_as_only_for_the_group():
    a = normalize({"access": "zamkniete", "groups": [{"key": "przedszkola",
                   "label": "dzieci z Przedszkola Publicznego nr 3 w Tarnowie"}], "quote": "zajęcia dla dzieci z Przedszkola nr 3"})
    d = display(a)
    assert d["t"] == "Tylko dla przedszkoli" and d["l"] == "dzieci z Przedszkola Publicznego nr 3 w Tarnowie"
    assert d["k"] == "tylko" and a["a"] == "zamkniete"  # the page never says "zamknięte"; the data keeps it
    assert "zamkni" not in str(d).lower()


def test_aimed_at_and_strict_tags():
    assert display(normalize({"access": "z-mysla", "groups": [{"key": "seniorzy", "label": "seniorzy"}]}))["t"] == "Dla seniorów"
    d = display(normalize({"access": "tylko", "groups": [{"key": "kobiety", "label": "kobiety"},
                                                         {"key": "poczatkujacy", "label": "od podstaw"}]}))
    assert d["t"] == "Tylko dla kobiet" and d["l"] == "od podstaw"  # "kobiety" is in the tag already
    d = display(normalize({"access": "tylko", "groups": [{"key": "dorosli-18", "label": "widzowie pełnoletni"}], "age": "18+"}))
    assert d["t"] == "Tylko dla dorosłych" and d["y"] == "18+"  # an alias of the list's key


def test_a_group_not_on_the_list_keeps_the_organisers_words():
    a = normalize({"access": "tylko", "groups": [{"key": "inne", "label": "właściciele młodych koni"}],
                   "dla": "dla właścicieli młodych koni"})
    assert a["g"][0][0] == "wlasciciele-mlodych-koni" and a["dla"] == "właścicieli młodych koni"
    d = display(a)
    assert d["t"] == "Tylko dla właścicieli młodych koni" and d["c"] == [["właściciele młodych koni", "groups", False]]


def test_nothing_said_is_no_audience():
    assert normalize({"access": "brak", "groups": []}) == {}
    assert normalize({"access": "tylko", "groups": []}) == {}  # a strict level with nobody named: nothing to show
    assert display(None) is None
    assert display(normalize({"access": "wszyscy", "groups": [], "quote": "otwarte dla wszystkich"})) is None  # data only
    assert display(normalize({"access": "z-mysla", "groups": [{"key": "wiek", "label": "widz w każdym wieku"}]})) is None
    d = display(normalize({"access": "tylko", "groups": [{"key": "szkoly", "label": "uczniowie z rocznika 2012"}], "age": "2012"}))
    assert d["y"] is None and d["t"] == "Tylko dla szkół"  # a year of birth is not an age


class FakeAI:
    enabled = True
    aud_daily_limit = 40

    def __init__(self, tmp, budget=10, answer="tylko"):
        self.cache_dir, self.budget, self.answer, self.prompts = tmp, budget, answer, []

    def aud_budget_left(self):
        return self.budget > 0

    def classify(self, prompt, schema):
        self.budget -= 1
        self.prompts.append(prompt)
        n = prompt.count("### id:")
        return {"items": [{"id": str(i), "access": self.answer, "groups": [{"key": "szkoly", "label": "uczniowie SP 12"}]}
                          for i in range(n)]}


def test_tagging_is_cached_and_waits_for_budget(tmp_path):
    events = [ev(f"Zajęcia {i}", f"zajęcia dla uczniów SP 12, grupa {i}") for i in range(30)] + [ev("Seans", "film", False)]
    ai = FakeAI(tmp_path, budget=1)
    stats = tag_audiences(events, ai)
    assert stats["audiences_new"] == 25 and stats["audiences_waiting"] == 5  # one request of 25, the rest wait
    assert events[0].audience["g"] == [["szkoly", "uczniowie SP 12"]] and events[-1].audience is None  # cinema: never
    ai2 = FakeAI(tmp_path, budget=5)
    again = [ev(f"Zajęcia {i}", f"zajęcia dla uczniów SP 12, grupa {i}") for i in range(30)]
    stats = tag_audiences(again, ai2)
    assert stats["audiences_new"] == 5 and len(ai2.prompts) == 1  # only the five not answered before
    assert all(e.audience for e in again)


def test_events_over_are_not_asked_about_and_the_soonest_go_first(tmp_path):
    now = datetime.now(TZ)
    over = ev("Wczorajsze zajęcia", "dla uczniów SP 12", start=now - timedelta(days=1))
    later = ev("Zajęcia za miesiąc", "dla seniorów", start=now + timedelta(days=30))
    soon = ev("Zajęcia jutro", "dla przedszkoli", start=now + timedelta(days=1))
    ai = FakeAI(tmp_path)
    stats = tag_audiences([over, later, soon], ai, now)
    assert stats["audiences_new"] == 2 and stats["audiences_waiting"] == 0 and over.audience is None
    assert ai.prompts[0].index("Zajęcia jutro") < ai.prompts[0].index("Zajęcia za miesiąc")


def test_same_texts_one_answer(tmp_path):
    days = [ev("Warsztaty", "dla grup przedszkolnych po rezerwacji") for _ in range(3)]
    ai = FakeAI(tmp_path)
    tag_audiences(days, ai)
    assert ai.prompts[0].count("### id:") == 1 and all(e.audience for e in days)


def test_pdf_read_under_a_stale_prompt_stands_in_without_budget(tmp_path, monkeypatch):
    from tarnow_events import ai as aimod
    from tarnow_events.config import Settings

    s = Settings.from_env()
    s.cache_dir, s.gemini_api_key = tmp_path, "k"
    g = aimod.Gemini(s)
    import hashlib
    digest = hashlib.sha256(b"%PDF").hexdigest()
    g.save("pdf-" + aimod.STALE_PROMPT_VERSIONS[0] + "-" + digest, [{"title": "Msza"}])
    monkeypatch.setattr(g, "budget_left", lambda: False)
    assert g.extract_events_pdf(pdf=b"%PDF", source="s", url="u", default_location="") == [{"title": "Msza"}]
    asked = []
    monkeypatch.setattr(g, "budget_left", lambda: True)
    monkeypatch.setattr(g, "_generate", lambda *a, **k: asked.append(1) or {"events": [{"title": "Msza", "public_event": True},
                                                                                        {"title": "Zebranie", "public_event": True}]})
    assert len(g.extract_events_pdf(pdf=b"%PDF", source="s", url="u", default_location="")) == 2 and asked


def test_an_age_limit_alone_names_no_group():
    d = display(normalize({"access": "z-mysla", "groups": [{"key": "wiek", "label": "widzowie od 10 lat"}], "age": "10+"}))
    assert d["t"] == "Od 10 lat" and d["l"] == "" and d["y"] == "10+"


def test_a_long_texts_end_is_read_too():
    from tarnow_events.audience import _texts
    e = ev("Stand-up", "Program. " * 400 + "18+ występ tylko dla widzów pełnoletnich.")
    t = _texts(e)
    assert t.startswith("Program.") and t.endswith("18+ występ tylko dla widzów pełnoletnich.") and len(t) < 2300


def test_an_earlier_answer_stands_in_while_a_long_text_waits(tmp_path):
    import json
    from tarnow_events.audience import _key_head_only, _cache_path
    e = ev("Stand-up", "Program. " * 400 + "18+ występ tylko dla widzów pełnoletnich.")
    ai = FakeAI(tmp_path, budget=0)
    _cache_path(ai).write_text(json.dumps({_key_head_only(e): {"a": "z-mysla", "g": [["dorosli", "dorośli"]]}}))
    stats = tag_audiences([e], ai)
    assert e.audience == {"a": "z-mysla", "g": [["dorosli", "dorośli"]]} and stats["audiences_waiting"] == 1
