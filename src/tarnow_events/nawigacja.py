"""The site's name, the header's sections (wide screens), the phones' menu and the footer: written once, in the calendar's page (web/kalendarz.html), and taken from there by every
other page, so a new section of the site is added in one place."""
from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from . import nazwa

PAGE = Path(__file__).with_name("web") / "kalendarz.html"
BUTTON = '<button class="mn-b" type="button" popovertarget="menu" aria-label="Menu"><i></i><i></i><i></i></button>'


def filled(page: str) -> str:
    """The calendar's own page: the name in the phones' menu too, the address of the script that changes it (nazwa.py)."""
    return nazwa.versioned(page.replace("<!-- NAME -->", _between(page, "NAME"), 1))


def _between(page: str, what: str) -> str:
    return page.split(f"<!-- {what}-START -->", 1)[1].split(f"<!-- {what}-END -->", 1)[0].strip()


@cache
def _page() -> str:
    return filled(PAGE.read_text(encoding="utf-8"))


def css() -> str:
    """For a page without the calendar's sheet."""
    return _page().split("/* NAV-CSS-START", 1)[1].split("*/", 1)[1].split("/* NAV-CSS-END */", 1)[0].strip()


def name() -> str:
    """The ticket and the name, for a link with the class nz."""
    return _between(_page(), "NAME")


def sections() -> str:
    """The header's end on every page: the sections (wide screens) and the button of the phones' menu."""
    return _between(_page(), "NAVBAR") + BUTTON


def menu() -> str:
    return _between(_page(), "MENU")


def footer() -> str:
    """Without what is the calendar's own in its last line (when it was updated, its keys)."""
    foot = re.search(r'<footer class="foot-page">.*?</footer>', _page(), re.S)[0]
    return re.sub(r"<!--CAL-->.*?<!--/CAL-->", "", foot, flags=re.S)


def fill(page: str) -> str:
    """__NAME__ and __MENUBTN__ in the header, __MENU__ after it and __FOOTER__ in a page's template."""
    return page.replace("__NAME__", name()).replace("__MENUBTN__", sections()).replace("__MENU__", menu()).replace("__FOOTER__", footer())
