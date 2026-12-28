from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

from .. import http
from ..htmltext import html_to_text
from ..models import TZ
from .base import Source, clean_text

log = logging.getLogger(__name__)

API = "https://bip.malopolska.pl/api/"
SITE = "https://bip.malopolska.pl/"
MONTHS = {name: n for n, name in enumerate(
    "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia".split(), 1)}
SESSION = re.compile(r"\bsesj[aię]\b", re.I)
DAY = re.compile(r"\b(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})(?:\s*r(?:oku|\.)?)?", re.I)
# "o godz. 10<sup>00</sup>" comes out as "10 00" or "1000"
HOUR = re.compile(r"godz(?:\.|inie)?\s*(\d{1,2})\s*[:.]?\s*([0-5]\d)?(?!\d)", re.I)
PLACE = re.compile(r"\bw\s+(Sali [^\n,]+?)\s+przy\s+(ul\.\s*[^\n,]+?\d+\w?)(?=\s|,|$)")
STREAM = re.compile(r"transmitowane[^\n]*?([a-z0-9-]+\.esesja\.pl)", re.I)
AGENDA = re.compile(r"porządek obrad:?", re.I)


class BipSessionsSource(Source):
    """Council sessions from a public bulletin on bip.malopolska.pl (`menu`: the number of its "Sesje Rady" list, the
    "m" part of its address). The page itself is filled by a script; the script's own JSON is read here, no AI.

    One event per session, on the day its title or its notice gives ("XLIV zwyczajna sesja … 17 grudnia 2026 r."),
    with its hour, hall and agenda. The months' committee timetables in the same list are attached PDFs: left out.
    """

    type = "bip_sessions"

    def fetch(self):
        items = http.get(f"{API}menu/{self.cfg.options['menu']}/articles",
                         params={"limit": 20, "offset": 0}).json()["articles"]
        since = datetime.now(TZ) - timedelta(days=self.settings.days_back + 1)
        for item in items:
            title = next((clean_text(f.get("value")) for f in item["columnFields"] if f.get("fieldId") == "title"), None)
            if not title or not SESSION.search(title):
                continue
            named = day_of(title)
            if named and named < since:
                continue
            try:
                article = http.get(f"{API}articles/{item['id']}").json()
            except Exception as e:  # one notice that does not open must not lose the others
                log.warning("%s: %s: %s", self.cfg.id, title, e)
                continue
            ev = self.session(title, article.get("content") or "", SITE + item["link"])
            if ev:
                yield ev
            else:
                log.warning("%s: %s: no day found", self.cfg.id, title)

    def session(self, title: str, content: str, url: str):
        # The hour's superscript minutes joined to it before the tags go.
        text = html_to_text(re.sub(r"</?(?:sup|strong|b)\b[^>]*>", "", content), url)
        head, agenda = (AGENDA.split(text, maxsplit=1) + [""])[:2]
        # The notice is corrected when a session moves, its title not always: the notice's day first.
        intro = head.split("odbędzie się", 1)[-1] if "odbędzie się" in head else ""
        day = day_of(intro) or day_of(title)
        if day is None:
            return None
        hour = HOUR.search(intro)
        if hour and int(hour[1]) < 24:
            start = day.replace(hour=int(hour[1]), minute=int(hour[2] or 0))
        else:
            start = day.date()
        place = PLACE.search(" ".join(intro.split()))
        if place and _stems(place[1]) == _stems((self.cfg.location or {}).get("name") or ""):
            place = None  # the usual hall, by its own name: "Sala Lustrzana", not the notice's "w Sali Lustrzanej"
        parts = []
        if stream := STREAM.search(" ".join(head.split())):
            parts.append(f"Transmisja: https://{stream[1]}")
        points = [p for line in agenda.split("Materiały sesyjne")[0].splitlines()
                  if (p := re.sub(r"^\s*(?:[-*•]|\d+\.)\s*", "", line).strip())]
        if points:
            parts.append("Proponowany porządek obrad:\n" + "\n".join(f"- {p}" for p in points))
        return self.make_event(
            title=DAY.sub("", title).strip(" ,-–"), start=start, url=url, description="\n\n".join(parts) or None,
            location_name=place[1] if place else None, address=place[2] if place else None)


def _stems(name: str) -> list[str]:
    return [w[:3] for w in name.lower().split()]


def day_of(text: str) -> datetime | None:
    if not (m := DAY.search(text)):
        return None
    try:
        return datetime(int(m[3]), MONTHS[m[2].lower()], int(m[1]), tzinfo=TZ)
    except ValueError:
        return None
