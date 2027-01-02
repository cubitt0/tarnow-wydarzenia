"""The handwritten pages are read last of all: with the models elsewhere silent they took the whole build (2.1.2027)."""
from pathlib import Path

from test_rada_radny_3012 import TYPED, Ai, store  # noqa: F401

from tarnow_events import rada
from tarnow_events.rada import kontakt


def _handwritten(store, monkeypatch, ai, order):  # noqa: F811
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    monkeypatch.setattr(kontakt, "WAVE", 1)
    monkeypatch.setattr(rada.bip, "download", lambda n: n)
    monkeypatch.setattr(rada.uchwaly, "pages_of", lambda n: [("", b"1")] if n == 81 else [("Pismo", None)])
    (store.dir / "protokoly").mkdir(exist_ok=True)

    def ask(prompt, schema, pictures=None, unless=None):
        if not pictures:
            order.append("letter")
            return Ai.ask_info(ai, prompt, schema)
        order.append("own model")
        unless(None)
        order.append("the slow one")
        return {"tekst": "46 przęseł ogrodzenia do naprawy. " * 9, "akapity": "druk"}
    ai.ask_info = ask


def test_everything_else_is_done_before_the_pages_put_off(store, monkeypatch):  # noqa: F811
    ai, order = Ai(store.world), []
    _handwritten(store, monkeypatch, ai, order)
    page = next(f for x in store.d["articles"].values() for f in x["files"] if f[0] == 81)

    def meanwhile():
        order.append("pages of matters")
        assert rada.scan(store, ai, page, mixed=True) is None  # it waits, and our own model is not asked for it again
    assert kontakt.summaries(store, ai, ["2024-2029"], rada.scan, meanwhile) == 0 and not store.failed and not store.hold
    assert order == ["own model", "letter", "letter", "pages of matters", "own model", "the slow one", "letter"]


def test_with_nothing_put_off_there_is_no_meanwhile(store):  # noqa: F811
    kontakt.read(store, ["2024-2029"], "2024-07-12")
    assert kontakt.summaries(store, Ai(store.world), ["2024-2029"], TYPED, lambda: 1 / 0) == 0 and not store.hold


def test_a_page_put_off_before_the_letters_is_read_in_the_end(store, monkeypatch):  # noqa: F811
    """The first pages of matters came upon one such page, and the whole council waited 43 minutes (2.1.2027)."""
    ai, order = Ai(store.world), []
    _handwritten(store, monkeypatch, ai, order)
    page = next(f for x in store.d["articles"].values() for f in x["files"] if f[0] == 81)
    store.hold = True
    assert rada.scan(store, ai, page, mixed=True) is None and order == ["own model"]
    assert kontakt.summaries(store, ai, ["2024-2029"], rada.scan) == 0 and not store.failed
    assert order.count("the slow one") == 1 and order.index("the slow one") > order.index("letter")
    src = (Path(rada.__file__)).read_text()
    assert src.index("waiting = summaries(") < src.index("store.hold = True") < src.index("sprawy.ready(")
