"""The main page on phones (28.12.2026): the days, then search and "Filtry" in one row; the picked day's tile is its title."""

import re
from pathlib import Path

WEB = Path(__file__).parents[1] / "src/tarnow_events/web"
PAGE = (WEB / "kalendarz.html").read_text()


def test_one_search_box_and_one_set_of_filters():
    # moved between the header and the phones' row, never copied: two would each keep their own state
    for once in ('id="q"', 'id="searchBox"', 'id="where"', 'id="seg"', 'id="cats"', 'id="frow"', 'id="fltDlg"'):
        assert PAGE.count(once) == 1, once
    assert "sOpen" not in PAGE  # no second search button in the phones' header


def test_every_choice_is_in_the_panel():
    move = PAGE[PAGE.index("function placeControls()"):PAGE.index("function paintFilters()")]
    for slot, control in (("fltWhere", "where"), ("fltView", "seg"), ("fltCats", "cats")):
        assert f'id="{slot}"' in PAGE and f'at("{slot}")' in move and f'at("{control}")' in move
    assert 'data-flt="all"' in PAGE and 'data-flt="none"' in PAGE


def test_what_is_over_goes_under_the_list_on_phones():
    day = PAGE[PAGE.index("function dayView()"):PAGE.index("function plural(")]
    assert day.index("if (!phone) h += `${over}") < day.index("if (next.length) h +=") < day.index("if (phone) h += over;")


def test_the_way_to_write_to_us_starts_with_working_together():
    box = PAGE[PAGE.index('<div class="ft-cta">'):]
    assert box.index("Chcesz wypromować swoje wydarzenie?") < box.index("brakuje u nas wydarzenia") < box.index("Napisz do nas</a>")


def test_road_works_are_on_their_own_page_and_not_on_the_calendars_map():
    calendar, info, works = ((WEB / f).read_text() for f in ("kalendarz.html", "informacje.js", "utrudnienia.js"))
    assert "infoMapLayers" not in calendar + info and "infoMapPins" not in calendar + info
    assert 'href: "informacje/utrudnienia/"' in info and 'href="/informacje/utrudnienia/"' in calendar
    assert "addLines" in works


def test_every_icon_of_the_filters_is_in_the_font():
    page = (WEB / "kalendarz.html").read_text()
    names = set(re.search(r"icon_names=([a-z0-9_,]+)", page)[1].split(","))
    assert {"calendar_view_day", "calendar_view_week", "calendar_view_month"} <= names


def test_phones_cards_do_not_say_how_long_or_the_prize():
    assert "@media (max-width:860px){.lcard .until,.lcard .kprow{display:none}}" in PAGE
    assert PAGE.index(".lcard .until,.lcard .kprow{display:none}") > PAGE.index(".lcard .until{position:absolute")


def test_a_kind_on_the_maps_is_a_plain_switch():
    """Owner, 29.12.2026: a click turns its own kind on or off; it never leaves only that kind, nor turns the rest back on."""
    for f in ("utrudnienia.js", "powstaje.js"):
        assert "on.has(k) ? on.delete(k) : on.add(k); again();" in (WEB / f).read_text(), f


def test_finished_road_works_wait_switched_off():
    """Owner, 29.12.2026: the page opens without the finished works; their own switch shows them."""
    assert 'const on = new Set(["z", "u", "i"]);' in (WEB / "utrudnienia.js").read_text()
