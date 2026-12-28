"""A parish's free events carry no "Wstęp wolny"; the planner still counts them as free (25.12.2026)."""

from datetime import datetime

import pytest

from tarnow_events.ical_out import _description
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.prices import plainly_free, price_parts, shown_price


@pytest.mark.parametrize("source, price, tickets, shown", [
    ("parafia-a", "Wstęp wolny", None, None),
    ("parafia-a", None, None, None),
    ("parafia-a", "20 zł", None, "20 zł"),
    ("parafia-a", "Wstęp wolny", "https://forms.gle/x", "Wstęp wolny"),  # a sign-up keeps its button
    ("dom-kultury", "Wstęp wolny", None, "Wstęp wolny"),
])
def test_shown(source, price, tickets, shown):
    e = Event("Pasterka", datetime(2026, 12, 25, tzinfo=TZ), SourceRef(source, "x", "https://x.example/"), price=price, tickets=tickets)
    assert shown_price(e) == shown
    assert plainly_free(e) is (price is not None and shown is None)
    assert ("Bilety:" in _description(e)) is (shown is not None)
    if price == "Wstęp wolny":
        assert price_parts(e.price, e.tickets).free  # the planner's "Za darmo"
