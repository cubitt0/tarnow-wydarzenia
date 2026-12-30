"""Where a councillor was elected and in which committees they sit, from the city's page about them, and the council's electoral
districts on a map.

The outlines are a file in the package, made by hand once a term (web/rada/okregi.json: the election commissioner's decision,
drawn along the addresses of the polling districts it names). A term without its own districts in that file has no map, so the
districts of an earlier council are never shown for a new one."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path

from . import sklad
from .protokol import roman

log = logging.getLogger(__name__)

SHAPES = Path(__file__).parent.parent / "web" / "rada" / "okregi.json"
EVERY = 6  # days between two readings of the pages
DISTRICT = re.compile(r"\bz okręgu (?:wyborczego )?(?:nr )?([IVXLC]+|\d+)\b")
MEMBER = re.compile(r"[-–•] ((?:Doraźn\w+ )?Komisj\w+ .{4,120}?) Rady Miejskiej w Tarnowie(?:\s*[-–]\s*((?:wice)?przewodnicząc\w+))?")


def committee(said: str) -> str:
    """"Doraźnej Komisji do spraw Osiedli" → "Komisja ds. Osiedli"; "Komisji Ekonomicznej" → "Komisja Ekonomiczna"."""
    t = re.sub(r"^Doraźn\w+ ", "", " ".join(said.split())).replace("do spraw", "ds.")
    t = re.sub(r"^Komisj\w+", "Komisja", t, count=1, flags=re.I)
    return re.sub(r"^(Komisja \w+?)ej\b", r"\1a", t)


def profile(text: str) -> dict:
    """{okr: the district's number, kom: [[committee, the post in it or ""]]} from the text of a councillor's page."""
    m = DISTRICT.search(text)
    kom: dict[str, str] = {}
    for q in MEMBER.finditer(text):
        kom.setdefault(committee(q[1]), q[2] or "")
    return {"okr": (int(m[1]) if m[1].isdigit() else roman(m[1])) if m else None, "kom": [[k, f] for k, f in kom.items()]}


def read(store, t: dict, today: str) -> None:
    """The page of everyone in office, once in a few days. A page that says nothing keeps what was read from it before."""
    if t.get("prof", "") > (date.fromisoformat(today) - timedelta(days=EVERY)).isoformat():
        return
    asked = [(n, p) for n, p in t["people"].items() if p.get("www") and not p.get("do")]
    good = 0
    for n, p in asked:
        got = store.attempt(f"page of {n}", lambda p=p: profile(sklad.text(sklad._main(sklad.page(p["www"])))))
        if got and (got["okr"] or got["kom"]):
            p["prof"] = got
            good += 1
    if good >= len(asked) / 2:
        t["prof"] = today
    log.info("rada: %d of %d councillors' pages read", good, len(asked))


def same(names: set[str]) -> dict[str, str]:
    """{a committee's shortened name: its whole one}: one page calls "Komisja Strategii Rozwoju Miasta" without the last word."""
    out = {}
    for n in names:
        longer = [x for x in names if x.startswith(n + " ")]
        if len(longer) == 1:
            out[n] = longer[0]
    return out


def shapes() -> dict:
    return json.loads(SHAPES.read_text(encoding="utf-8"))


def public(data: dict) -> dict:
    """What both pages draw (/jak-kto-glosowal/ and /wybory/): {term: {zr, okr: {number: its outline and its councillors}}} of the
    terms whose districts are known; "teraz": the term in office, when it is one of them."""
    known, out = shapes(), {}
    for t in data["terms"]:
        if t["n"] not in known or not any(r.get("okr") for r in t["R"]):
            continue
        out[t["n"]] = {"zr": known[t["n"]]["zr"], "okr": {
            n: {**o, "kto": [{"s": r["s"], "n": r["n"], "k": t["K"][r["k"]]["n"], "foto": r["foto"]} for r in sorted(t["R"], key=lambda r: r["n"].split()[-1]) if str(r.get("okr")) == n]}
            for n, o in known[t["n"]]["okr"].items()}}
    now = data["terms"][0]["n"] if data["terms"] else ""
    return {**({"teraz": now} if now in out else {}), "kad": out}
