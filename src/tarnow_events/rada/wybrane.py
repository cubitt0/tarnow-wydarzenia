"""Chosen things of the council done anew, and nothing else of it (scripts/ci/plan.py).
[build: rada=radni]: the texts about the councillors, whole and by topic, that wait to be written; [build: rada=<councillor, as in their page's address>]:
theirs, though it is fresh. [build: rada=<letter's number or page's address>]: letters to the city. Their scans are read again, then the letters' summaries, their places and the pages they are told on. What does
not come out this time stays as it was. Whatever else waits, waits for the next whole run."""

from __future__ import annotations

import logging
import re
from copy import deepcopy

from ..geo import Geocoder
from . import bip, kontakt, pytania, sprawy, uchwaly

log = logging.getLogger(__name__)

PEOPLE = "radni"
AGAIN = "again"  # as the source of a text: none has it, so the text is written anew


def address(said: str) -> str:
    """"https://…/sprawy/2026-03-24/wysypiska/" → "2026-03-24/wysypiska"."""
    return re.sub(r"^.*?sprawy/", "", said.split("?")[0].split("#")[0]).strip("/")


def chosen(store, names: list[str], said: str) -> list[str]:
    """The letters meant, by the names they are kept under. A number is looked for in the newest term that has it; given to two
    letters, it means both. Raises ValueError when there is no such letter or page."""
    out: list[str] = []
    for word in said.replace(",", " ").split():
        if word.isdigit():
            found = next((ks for t in names if (ks := [f"{t} {k}" for k in store.d.get("pytania", {}).get(t, {}) if k.startswith(f"{word} ")])), [])
        else:
            top = next((k for k, x in store.d.get("sprawy", {}).items() if x.get("adr") == address(word)), None)
            found = [k.split("#")[0] for k in {top, *store.d.get("sprawy_do", {})} if sprawy.root(store, k) == top] if top else []
        if not found:
            raise ValueError(f"no letter or page {word!r}")
        out += sorted(found)
    return list(dict.fromkeys(out))


def _read_again(store, ai, scan, f: list) -> bool:
    """A file's photographed pages read anew; the text it had stays when they cannot be. False: an answer is still missing."""
    if f[2] != "pdf" or not any(shot for _, shot in uchwaly.pages_of(bip.download(f[0]))):
        return True
    kept, name, whole = store.text(f[0], f[2]), str(f[0]), store.d.setdefault("seen_whole", [])
    path = store.dir / "protokoly" / f"{name}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    was_whole = name in whole
    whole[:] = [x for x in whole if x != name]
    store.d.get("pages", {}).pop(name, None)
    if store.attempt(f"scan {name}", lambda: scan(store, ai, f, mixed=True)):
        return True
    path.write_text(kept)
    if was_whole:
        whole.append(name)
    return False


def _letter(store, ai, scan, geo, k: str) -> bool:
    """One letter read and summed up anew."""
    term, _, name = k.partition(" ")
    q = store.d["pytania"][term][name]
    x = store.attempt(f"article {q['a']}", lambda: store.article(q["a"], again=True)) or store.d["articles"][q["a"]]
    files = [f for f in x["files"] if f[2] in bip.TEXTS]
    if not all([store.attempt(f"scan {f[0]}", lambda f=f: _read_again(store, ai, scan, f), False) for f in files]):
        return False
    title = pytania.number(x["t"])[1]
    if sprawy.BUNDLE.search(title) and k in store.d.get("czesci", {}):
        store.d["czesci"][k].update(src=AGAIN, n=0)  # sprawy.split() cuts it anew
    text = kontakt.written(store, x, {f[0]: False for f in files}) or ""
    if len(text) < 200:
        return False
    was = deepcopy(store.d.setdefault("pisma", {}).get(k))
    src = kontakt.source(store, q)
    done = kontakt.keep_letter(store, geo, k, q, src, store.attempt(f"summary of {k}", lambda: pytania.write(ai, title, text, bool(pytania.own(store, x["files"])[1]))))
    if done and store.d["pisma"][k]["ai"]:
        return True
    if was:
        store.d["pisma"][k] = was
    return False


def people(store, names: list[str], said: str) -> tuple[set[str], str]:
    """(the councillors meant, by their pages' addresses; what is left of the words)."""
    from . import payload
    words = said.replace(",", " ").split()
    plain = [w for w in words if w != PEOPLE and not w.isdigit()]
    known = {r["s"] for t in payload(store, names)["terms"] for r in t["R"]} if plain else set()
    slug = lambda w: w.split("?")[0].strip("/").rsplit("/", 1)[-1] if "/radni/" in w else w  # noqa: E731
    return {slug(w) for w in plain if slug(w) in known}, " ".join(w for w in words if w != PEOPLE and slug(w) not in known)


def texts_of_people(store, ai, names: list[str], anew: set[str], waiting: bool) -> int:
    """The texts about the chosen councillors, and with "radni" all that wait. How many did not come out."""
    from . import categories, in_topics, persons
    left = categories(store, ai, names)  # what they are written from
    for write in (in_topics, persons):  # the text about a person is made from those on the topics
        left += (write(store, ai, names, anew=anew) if anew else 0) + (write(store, ai, names) if waiting else 0)
    return left


def redo(store, ai, names: list[str], said: str, scan, today: str) -> dict:
    """{only: how many things, left: how many did not come out}. Raises ValueError when no letter did."""
    anew, rest = people(store, names, said)
    everyone = PEOPLE in said.replace(",", " ").split()
    log.info("rada: only %s", ", ".join([*sorted(anew), *([PEOPLE] if everyone else []), *([rest] if rest else [])]))
    left = texts_of_people(store, ai, names, anew, everyone) if anew or everyone else 0
    store.save()
    if not rest:
        return {"only": len(anew) + everyone, "left": left}
    got = letters(store, ai, names, rest, scan, today)
    return {"only": got["only"] + len(anew) + everyone, "left": got["left"] + left}


def letters(store, ai, names: list[str], said: str, scan, today: str) -> dict:
    ks = chosen(store, names, said)
    log.info("rada: only %s", "; ".join(ks))
    n, geo = getattr(ai, "at_once", 1), Geocoder(store.dir)
    store.attempt("answers of other letters", lambda: pytania.strays(store))
    left = [k for k in ks if not store.attempt(f"letter {k}", lambda k=k: _letter(store, ai, scan, geo, k), False)]
    store.attempt("places of the letters", lambda: kontakt.settle(store, geo))
    store.save()
    if len(left) == len(ks):
        raise ValueError(f"no letter came out: {said}")
    sprawy.split(store, ai, names, n, scan, only=set(ks))
    links = store.d.setdefault("sprawy_do", {})
    rows = {k: r for k, r in sprawy.letters(store, names).items() if k in links or r["z"] in ks}
    sprawy.link(store, ai, rows, n)
    tops = {top for top, l in sprawy.matters(store, rows).items() if any(r["z"] in ks and r["z"] not in left for r in l)}
    for top in tops & set(store.d.setdefault("sprawy", {})):
        store.d["sprawy"][top].update(src=AGAIN, n=0)
    missed = sprawy.texts(store, ai, rows, n, today, scan, only=tops)
    store.save()
    if left or missed:
        log.warning("rada: not done: %s; pages still waiting: %d", "; ".join(left) or "no letter", missed)
    return {"only": len(ks), "left": len(left) + missed}
