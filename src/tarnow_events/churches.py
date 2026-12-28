"""A parish's event without any picture shows its church (owner, 26.12.2026: 124 of 142 upcoming ones had none).

The pictures were picked by the owner, one a church: web/koscioly/<source id>.webp, published under /koscioly/. Who took
each (the CC licences ask for it, on the event's page) is in koscioly.json; {} is the owner's own photo. A default is given
last, when the site is written, so any picture an event has or gets later comes before it; the quality report and the
comparison with the live site still count the event as one without a picture.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from html import escape
from pathlib import Path

from unidecode import unidecode

from .geo import norm_town
from .models import Event

FOLDER = "koscioly"
_ADDRESS = re.compile(rf"/{FOLDER}/(parafia-[a-z0-9-]+)\.webp$")


@lru_cache(maxsize=1)
def credits() -> dict[str, dict]:
    return json.loads((Path(__file__).parent / "koscioly.json").read_text(encoding="utf-8"))


def church_of(url: str | None) -> str | None:
    """The source id whose church's default picture this address is, else None."""
    m = _ADDRESS.search(url or "")
    return m[1] if m else None


def address(source_id: str, base: str) -> str | None:
    return f"{base}/{FOLDER}/{source_id}.webp" if source_id in credits() else None


# A place that is a church or a parish, not its hall or the village's school.
_CHURCH = re.compile(r"kosciol|parafi|bazylik|katedr|sanktuari")
# What people call a church besides its dedication ("w parafii XX Misjonarzy"), told apart within its town only.
_CALLED = {
    "parafia-misjonarze": r"\bmisjonarz", "parafia-filipini": r"\bfilipin", "parafia-katedra": r"\bkatedr",
    "parafia-moscice": r"\bmoscic", "parafia-terlikowka": r"\bterlikow", "parafia-klikowa": r"\bklikow",
    "parafia-tuchow-sanktuarium": r"\bsanktuari",
}


def _named(place: str, sid: str, name: str | None) -> bool:
    """The place (ascii, lower case) names this church, by its dedication or what it is called."""
    saint = re.sub(r"^(kosciol|bazylika)\s+", "", unidecode(name or "").lower())
    return bool(saint and saint in place) or bool(sid in _CALLED and re.search(_CALLED[sid], place))


def _church_at(e: Event, sid: str, parishes: dict[str, tuple[str | None, str | None]]) -> str | None:
    """The church the parish's event is at: its own, unless the event is in another town (None: a midnight Mass in the
    next village's chapel) or its place names another church of the same town ("Parafia XX Misjonarzy" in the
    notices of Terlikówka, 27.12.2026)."""
    town, name = parishes.get(sid, (None, None))
    if e.town and town and norm_town(e.town) != norm_town(town):
        return None
    place = unidecode(e.location_name or "").lower()
    if not town or not _CHURCH.search(place) or _named(place, sid, name):
        return sid
    others = [o for o, (t, n) in parishes.items() if o != sid and norm_town(t) == norm_town(town) and _named(place, o, n)]
    return others[0] if len(others) == 1 else sid


def place_at_named(events: list[Event], configs, locate) -> int:
    """An event a parish announces at another church of the town, without an address: that church's address and pin
    (it had the town's centre). locate(e) pins it by its address and returns the distance, None when not found: then the
    event stays as it was. A drawn venue has its own."""
    homes = {c.id: c for c in configs if c.id in credits()}
    parishes = names(configs)
    placed = 0
    for e in events:
        if e.address or e.venue:
            continue
        sid = next((r.source_id for r in e.all_sources() if r.source_id in homes), None)
        at = sid and _church_at(e, sid, parishes)
        address = at and at != sid and (homes[at].location or {}).get("address")
        if not address:
            continue
        before = e.lat, e.lon, e.town
        e.address, e.lat, e.lon = address, None, None
        if locate(e) is None:
            e.address, (e.lat, e.lon, e.town) = None, before
            continue
        placed += 1
    return placed


def names(configs) -> dict[str, tuple[str | None, str | None]]:
    """source id -> (its town, its church's name), of the parishes."""
    return {c.id: (c.town, (c.location or {}).get("name")) for c in configs if c.id in credits()}


def add_defaults(events: list[Event], base: str, parishes: dict[str, tuple[str | None, str | None]] | None = None) -> int:
    """Give each event without a picture the church it is at, by the first of its sources that is a parish.

    parishes: source id -> (its town, its church's name)."""
    given = 0
    for e in events:
        if e.image:
            continue
        at = (_church_at(e, r.source_id, parishes or {}) for r in e.all_sources() if r.source_id in credits())
        e.image = next((a for sid in at if sid and (a := address(sid, base))), None)
        given += bool(e.image)
    return given


def credit_html(url: str | None) -> str:
    """The line under the event's text: who took the church's photo, and its licence."""
    c = credits().get(church_of(url) or "")
    if not c:
        return ""
    by = f'<a href="{escape(c["page"])}" target="_blank" rel="noopener">{escape(c["by"])}</a>'
    lic = f', <a href="{escape(c["deed"])}" target="_blank" rel="noopener license">{escape(c["lic"])}</a>' if c.get("lic") else ""
    return f'<p class="vcredit">Zdjęcie kościoła: {by}{lic}</p>'
