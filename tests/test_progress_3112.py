"""The build's log says how far a long step of the AI has come: a line for every tenth."""
import logging

from tarnow_events.progress import Progress

log = logging.getLogger("x")


def said(caplog):
    out = [r.getMessage() for r in caplog.records]
    caplog.clear()
    return out


def test_a_line_for_every_tenth(caplog):
    caplog.set_level(logging.INFO)
    step = Progress(log, "rada: letters", 120)
    for _ in range(120):
        step()
    step.end()
    assert said(caplog) == ["rada: letters: 0/120", *(f"rada: letters: {n}/120 ({n * 100 // 120}%)" for n in range(12, 121, 12))]


def test_few_things_many_at_once_and_what_is_left(caplog):
    caplog.set_level(logging.INFO)
    step = Progress(log, "a", 3)
    step(), step(False), step()
    step.end()
    assert said(caplog) == ["a: 0/3", "a: 1/3 (33%)", "a: 2/3 (66%)", "a: ended at 2/3"]
    step = Progress(log, "b", 0)
    step.end()
    assert said(caplog) == []  # nothing to do, nothing said
    step.more(40)  # found on the way
    step(25), step(15)
    step.end()
    assert said(caplog) == ["b: 25/40 (62%)", "b: 40/40 (100%)"]
