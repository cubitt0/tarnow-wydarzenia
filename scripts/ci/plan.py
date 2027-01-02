"""What a run of the build does: the workflow's first job (.github/workflows/build.yml).

A push does what its last commit's tag says, a run by hand what its field `what` says, in the same words:

  [build]                  everything: every source, the city's pages, the site
  [build: tests]           the tests alone (as a push without a tag)
  [build: site]            the site written from what is saved: no source, no AI
  [build: deploy]          the last finished site published as it is; deploy=<run id>: that run's
  [build: events]          every source read
  [build: source=<id>]     only this source; also type:<type>, group:<group>; several: source=a, source=b
  [build: event=<page>]    only this event, by its page's address
  [build: city]            all the city's pages; utrudnienia, budzet, syreny, powstaje, wybory, rada, ceny, parkowanie: one of
                           them;
                           informacje: the first three
  [build: rada=radni]      of the council only the texts about the councillors, whole and by topic, that wait; rada=<councillor, as in
                           their page's address>: theirs alone, though it is fresh
  [build: rada=<letter>]   of the council only this letter to the city and its page, by its number or the page's address, read and written
                           anew; several: rada=611, rada=268. A whole run of the council still going makes way for it

Parts are joined with commas. The day's scheduled build reads every source, and those parts of the city whose turn it is:
every CITY_DAYS days, or the day after one that left something waiting or failed. An unknown word stops the run before
anything is read. Standard library only: nothing is installed for it."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

CITY = ("utrudnienia", "budzet", "syreny", "powstaje", "wybory", "rada", "ceny", "parkowanie")
TOGETHER = {"city": CITY, "informacje": ("utrudnienia", "budzet", "syreny")}  # a word for several of them
CITY_DAYS = 3
TAG = re.compile(r"\[build(?:\s*:([^\]\n]*))?\]", re.I)
SOURCE = re.compile(r"(?:(?:type|group|via):)?[A-Za-z0-9_.-]+")
PAGE = re.compile(r"[A-Za-z0-9/_.:-]+")
EVERYTHING = "events, city"


class Unknown(ValueError):
    pass


def parse(what: str) -> dict:
    """The words of a tag, or of the field `what`, as a plan."""
    plan = {"events": False, "sources": [], "event": "", "city": [], "site": False, "deploy": False, "run_id": "", "rada_only": []}
    words = [w.strip() for w in what.split(",") if w.strip()]
    if not words:
        raise Unknown("nothing asked for")
    for word in words:
        key, _, value = (p.strip() for p in word.partition("="))
        key = key.lower()
        if key == "source" and SOURCE.fullmatch(value):
            plan["sources"].append(value)
        elif key == "event" and PAGE.fullmatch(value):
            if plan["event"]:
                raise Unknown("one event at a time")
            plan["event"] = value
        elif key == "rada" and PAGE.fullmatch(value):
            plan["rada_only"].append(value)
        elif key == "deploy" and (not value or value.isdigit()):
            plan.update(deploy=True, run_id=value)
        elif value or "=" in word:
            raise Unknown(f"unknown: {word!r}")
        elif key == "all":
            plan.update(events=True, city=list(CITY))
        elif key in CITY or key in TOGETHER:
            plan["city"] = [p for p in CITY if p in plan["city"] or p in TOGETHER.get(key, (key,))]
        elif key in ("events", "site"):
            plan[key] = True
        elif key != "tests":  # they run whatever is asked
            raise Unknown(f"unknown: {word!r}")
    if sum((plan["events"], bool(plan["sources"]), bool(plan["event"]))) > 1:
        raise Unknown("events, source= and event= are three ways to read the events: one of them")
    if plan["rada_only"]:
        if "rada" in plan["city"]:
            raise Unknown("rada reads the whole council, rada= only some of it: one of them")
        plan["city"] = [p for p in CITY if p in plan["city"] or p == "rada"]
    if plan["deploy"] and len(words) > 1:
        raise Unknown("deploy publishes what is finished: it goes alone")
    return plan


def of_message(message: str) -> str:
    """What a commit's message asks for: its tags' words together, "tests" without one."""
    tags = [m[1] for m in TAG.finditer(message)]
    return ", ".join(EVERYTHING if t is None else t for t in tags) or "tests"


def due(city: dict, today: date) -> list[str]:
    """The parts of the city whose turn it is. city: status.json's, of the live site."""
    out = []
    for part in CITY:
        rec = city.get(part) or {}
        try:
            old = (today - date.fromisoformat(rec["done"])).days >= CITY_DAYS
        except (KeyError, TypeError, ValueError):
            old = True
        if old or rec.get("waiting") or rec.get("error"):
            out.append(part)
    return out


def live_city(site: str) -> dict:
    try:
        with urllib.request.urlopen(f"{site}/status.json", timeout=30) as r:
            return json.load(r).get("city") or {}
    except (OSError, ValueError) as e:
        print(f"::warning::the live site does not say when the city was read ({type(e).__name__}): all of it is read")
        return {}


def main(env=os.environ) -> int:
    event = env.get("GITHUB_EVENT_NAME", "")
    try:
        if event == "schedule":
            what = ", ".join(["events", *due(live_city(env.get("SITE", "")), datetime.now(ZoneInfo("Europe/Warsaw")).date())])
        else:
            what = of_message(env.get("MESSAGE", "")) if event == "push" else env.get("WHAT", "")
        what = " ".join(what.split())
        plan = parse(what)
    except Unknown as e:
        print(f"::error::{e}. What can be asked for: scripts/ci/plan.py")
        return 1
    reads = plan["events"] or bool(plan["sources"]) or bool(plan["event"])
    out = {"what": what, "events": reads, "sources": ",".join(plan["sources"]), "event": plan["event"], "deploy": plan["deploy"],
           "run_id": plan["run_id"], "rada_only": " ".join(plan["rada_only"]), "site": plan["site"] or reads, "city": bool(plan["city"]), **{p: p in plan["city"] for p in CITY}}
    text = "".join(f"{k}={str(v).lower() if isinstance(v, bool) else v}\n" for k, v in out.items())
    print(text, end="")
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
