"""/jak-kto-glosowal/: how every member of Tarnów's council voted since the elections of 2024, a part of the city's pages
(stages.CITY) with a job and a cache of its own.

It keeps itself going: a new term of the council is found by its folder in the bulletin or its page on the city's site, with
its councillors, clubs, chair, photographs and the president of the time; the term before it stays as it was (term()).
Votes come from the minutes (protokol.py), papers and the next session from the bulletin (uchwaly.py, bip.py), people from
the city's site (sklad.py), summaries from the open model, each checked by code: of a resolution (opis.py) and of what a
member's votes of a year say (lata.py). A step that fails keeps what the last build had, and the next build asks again.
radar.py picks the questions of /radar/; site.py writes the pages.

In the cache: rada/stan.json (all that was read), rada/protokoly/ (the minutes' texts), rada/foto/, rada/dane.json (the page's data)."""

from __future__ import annotations

import html
import io
import json
import logging
import os
import re
import statistics
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from .. import http, kolejka, strony
from ..geo import Geocoder
from ..own import side_by_side
from ..progress import Progress
from . import bip, dziedziny, lata, logo, opis, osoba, protokol, pytania, radar, sklad, sprawy, tematy, uchwaly, wtemacie, wybrane
from . import kontakt  # noqa: I001 - a line of its own
from .protokol import MONTH, MONTHS, roman, slug

log = logging.getLogger(__name__)

DIR = "rada"
RECORDINGS = "https://esesja.tv/transmisje_z_obrad/236/rada-miejska-w-tarnowie.htm"
LIVE = "https://esesja.tv/transmisja_na_zywo/236/rada-miejska-w-tarnowie.htm"
SECOND = ["gemma-4-26b-a4b-it"]  # asked when the larger open model stays overloaded (28.12.2026: 50 s for one word, this one 4)
READER = 2  # of the files (uchwaly.words_of): 2 leaves out a page it cannot read, not the whole file
AGAIN = 6  # the newest sessions whose pages are read again each time: files and decisions are added later
TRIES = 3  # of a summary that does not pass the checks
CITY_ICON = "tarnow-pl.png"  # in foto/
PAGE = "strona"  # a summary taken back from the live page (recover())
TOGETHER = 4  # pages of the bulletin asked for at once


class Store:
    """What earlier builds read, and what fails now."""

    def __init__(self, folder: Path):
        self.dir, self.failed = folder, []
        self.hold, self.late = False, set()  # hold: a handwritten page is put off, its file noted in late (kontakt.summaries)
        try:
            self.d = json.loads((folder / "stan.json").read_text())
        except (OSError, ValueError):
            self.d = {}
        for k in ("terms", "articles", "photos", "opisy", "nagrania", "lata", "osoby", "dziedziny", "tematy"):
            self.d.setdefault(k, {})
        self.d.setdefault("president", [])

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / "stan.tmp"
        tmp.write_text(json.dumps(self.d, ensure_ascii=False))
        tmp.replace(self.dir / "stan.json")

    def attempt(self, what: str, fn, default=None):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - the last data stays
            log.warning("rada: %s: %s: %s", what, type(e).__name__, str(e)[:160])
            self.failed.append(what)
            return default

    def article(self, ident: str, again: bool = False) -> dict:
        kept = self.d["articles"].get(ident)
        if kept is None or again:
            try:
                x = bip.article(ident)
                x["said"] = uchwaly.note(x.pop("html"))[:600]
                self.d["articles"][ident] = kept = x
            except Exception:
                if kept is None:
                    raise
        return kept

    def fetch(self, idents: list[str]) -> None:
        """Articles not read yet, a few at a time; those that fail are asked for again one by one."""
        new = [i for i in dict.fromkeys(idents) if i not in self.d["articles"]]
        for k in range(0, len(new), 100):
            with ThreadPoolExecutor(TOGETHER) as pool:
                list(pool.map(lambda i: self.attempt(f"article {i}", lambda: self.article(i)), new[k:k + 100]))
            self.save()

    def text(self, attachment, ext: str) -> str:
        f = self.dir / "protokoly" / f"{attachment}.txt"
        if not f.exists():
            t = uchwaly.words_of(bip.download(attachment), ext)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(t)
        return f.read_text()


def build(settings, ai, now: datetime) -> dict:
    store, today = Store(settings.cache_dir / DIR), now.date().isoformat()
    ai.section = "rada"
    # The open model alone writes here: the quick ones' day is left to the events and the road works. But a run started by hand may
    # give it some of that day, once (city_limit in build.yml; owner, 28.12.2026: to write the first 450 summaries).
    ai.info_daily_limit = int(os.environ.get("TE_RADA_QUICK") or 0)
    ai.info_fallback += [m for m in SECOND if m not in ai.info_fallback]
    if only := os.environ.get("TE_RADA_ONLY", "").strip():
        names = sorted(store.d["terms"], reverse=True)
        got = wybrane.redo(store, ai, names, only, scan, today)
        publish(store, names, today)
        return got
    ai.info_stop = kolejka.Waiting()
    if not store.d.get("live"):  # until the live page was read once, or there is none
        store.attempt("summaries of the live page", lambda: recover(store, settings.public_base_url))
    minutes = store.attempt("terms", lambda: bip.terms(bip.MINUTES), {})
    pages = store.attempt("councillors' pages", sklad.term_pages, {})
    names = sorted({*store.d["terms"], *minutes, *(t for t in pages if int(t[:4]) >= bip.FIRST)}, reverse=True)
    if not names:
        raise ValueError("no term of the council found")
    drafts = store.attempt("folders of drafts", lambda: bip.terms(bip.DRAFTS), {})
    by_number = uchwaly.signed(store.attempt("signed resolutions", lambda: [a for m in bip.resolution_folders() for a in bip.articles(m)], []))
    store.attempt("the president", lambda: president(store, today))
    store.attempt("the city's icon", lambda: city_icon(store, today))
    store.attempt("recordings", lambda: recordings(store))
    for name in names:
        term(store, name, newest=name == names[0], today=today, minutes=minutes.get(name), page=pages.get(name),
             drafts=store.attempt(f"drafts of {name}", lambda n=name: bip.articles(drafts[n]), []) if name in drafts else [], by_number=by_number)
    store.attempt("logos of the clubs", lambda: logo.refresh(store, {c["s"]: c["n"] for c in store.d["terms"][names[0]].get("clubs", [])}, today))
    store.save()
    store.attempt("the next session", lambda: ahead(store, names[0], today, store.attempt("drafts", lambda: bip.articles(drafts[names[0]]), []) if names[0] in drafts else []))
    store.attempt("files read again", lambda: again(store))
    in_topics(store, ai, names, early=True)
    persons(store, ai, names, early=True)  # what is said of people goes before everything else (owner, 1.1.2027)
    waiting = summaries(store, ai, names)
    waiting += years(store, ai, names, today)
    waiting += categories(store, ai, names)
    waiting += in_topics(store, ai, names)
    waiting += persons(store, ai, names)
    store.save()
    kontakt.read(store, names, today)
    # first the pages of what is already read: hundreds of letters took the whole of a build's time and no page came out (31.12.2026)
    store.hold = True  # a page our own model cannot read waits here as well, until kontakt.summaries has done the rest
    store.attempt("pages of matters, first", lambda: sprawy.ready(store, ai, names, scan, today), 0)
    def matters() -> int:
        return store.attempt("pages of matters", lambda: sprawy.run(store, ai, names, scan, today), 0)
    # and before the handwritten pages too: with the models elsewhere silent, each took an hour and nothing else came out (2.1.2027)
    waiting += kontakt.summaries(store, ai, names, scan, meanwhile=matters)
    waiting += matters()
    data = publish(store, names, today)
    t = data["terms"][0]
    return {"terms": len(names), "sessions": len(t["S"]), "votes": len(t["V"]), "summaries": sum("ai" in v for x in data["terms"] for v in x["V"]),
            "years": sum(len(r.get("lata", [])) for x in data["terms"] for r in x["R"]), "questions": len(t["Q"]), "letters": sum(map(len, store.d.get("pytania", {}).values())), "ai_waiting": waiting, "failed": len(store.failed)}


def publish(store: Store, names: list[str], today: str) -> dict:
    """The files the site is written from."""
    data = payload(store, names)
    kontakt.public(store, data, today)
    (store.dir / "dane.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    return data


def again(store: Store) -> None:
    """Once after the reader of files changed (READER): those that came out empty are opened again, and what was written
    without the ones that have a text now is written anew."""
    if store.d.get("reader") == READER:
        return
    empty = {f.stem for f in (store.dir / "protokoly").glob("*.txt") if not f.read_text().strip()}
    found = gone = 0
    for ident, a in store.d["articles"].items():
        f = bip.text_file(a["files"]) if a.get("files") else None
        if not f or str(f[0]) not in empty or not (t := uchwaly.words_of(bip.download(f[0]), f[2])):
            continue
        for k in [k for k, x in store.d["opisy"].items() if ident in x["src"].split(",")]:
            del store.d["opisy"][k]
            gone += 1
        store.save()  # before the text: cut short here, the file is still empty and comes again
        (store.dir / "protokoly" / f"{f[0]}.txt").write_text(t)
        found += 1
    store.d["reader"] = READER
    store.save()
    log.info("rada: %d empty files opened again, %d have a text, %d summaries to write anew", len(empty), found, gone)


def recover(store: Store, base: str) -> None:
    """The cache was lost: what the open model wrote over many days is taken back from the live page, not asked for again."""
    try:
        d = http.get(f"{base.rstrip('/')}/jak-kto-glosowal/dane.json").json()
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 404:
            raise
        d = {"terms": []}  # the first build of all
    for t in d["terms"]:
        named = lambda v, t=t: f"{t['n']} {key({**v, 'rom': t['S'][v['s']]['rom']})}"  # noqa: E731
        if d.get("v") == opis.VERSION:
            for v in t["V"]:
                if v.get("ai"):
                    store.d["opisy"].setdefault(named(v), {"src": PAGE, "v": opis.VERSION, "ai": {"t": v["t"], **v["ai"]}})
        for i, r in enumerate(t["R"]):
            named_ = lambda i, t=t: key({**t["V"][i], "rom": t["S"][t["V"][i]["s"]]["rom"]})  # noqa: E731
            if x := r.get("o"):
                fresh = osoba.due(t, i)
                store.d["osoby"].setdefault(f"{t['n']} {r['s']}", {"src": fresh if fresh and fresh.endswith(x["d"]) else "", "n": 1, "ok": True, "d": x["d"], "ai": _votes({"o": x["o"], "g": {"v": x["v"]}}, named_)})
            if r.get("tv"):
                texts = store.attempt(f"topics of {r['s']}", lambda r=r: http.get(f"{base.rstrip('/')}/jak-kto-glosowal/tematy/{r['s']}.json").json(), {})
                for k, x in texts.get(t["n"], {}).items():
                    store.d["tematy"].setdefault(f"{t['n']} {r['s']} {k}", {"src": wtemacie.due(t, i, k), "n": 1, "ok": True, "o": x})
            for y in r.get("lata", []):
                store.d["lata"].setdefault(f"{t['n']} {r['s']} {y['y']}", {"n": 1, "ai": _votes({k: x for k, x in y.items() if k != "y"}, named_)})
    kontakt.recover(store, base, d)
    store.d["live"] = True
    log.info("rada: %d summaries and %d years taken back from the live page", len(store.d["opisy"]), len(store.d["lata"]))


def president(store: Store, today: str) -> None:
    """Who is in office, kept with the day first seen, so a term that ended keeps its own."""
    p = sklad.president()
    was = store.d["president"]
    if not was or was[-1]["n"] != p["n"]:
        was.append({"n": p["n"], "od": today if was else ""})
        log.info("rada: the president is %s", p["n"])
    was[-1]["foto"] = sklad.photo(p["foto"], p["n"], store.dir / "foto", store.d["photos"]) or was[-1].get("foto")


def city_icon(store: Store, today: str) -> None:
    """The icon of the city's site, for the links to its pages about the councillors: our own copy, looked at once a month."""
    f = store.dir / "foto" / CITY_ICON
    if f.exists() and store.d.get("icon", "") > (date.fromisoformat(today) - timedelta(days=30)).isoformat():
        return
    if png := strony.icon(sklad.CITY):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(png)
        store.d["icon"] = today


def recordings(store: Store) -> None:
    """{number: {rom, d (published), l, m (its picture)}}; the first page, all of them when there are none yet."""
    known = store.d["nagrania"]
    for p in range(1, 2 if known else 4):
        t = http.get(RECORDINGS, params={"p": p}).text
        small = {re.search(r"/(\d+)_", u)[1]: u for u in re.findall(r"https://media\.esesja\.tv/streaming/236/\d+_\w+?_small\.jpg", t)}
        found = re.findall(r"class='title'><a href=\"(/transmisja/(\d+)/[^\"]+)\">([^<]+)</a></div><div class='publisher'>.*?fa-clock'></i>\s*([^<]+)<", t, re.S)
        for href, n, title, day in found:
            dd, mm, yy = day.split()[:3]
            rom = re.search(r"\b([IVXLC]+)\b", re.sub(r"^(?:I|II) część ", "", html.unescape(title)))
            if not rom:
                continue
            rec = known.setdefault(n, {"rom": rom[1], "d": f"{yy}-{MONTH[mm]:02d}-{int(dd):02d}", "l": f"https://esesja.tv{href}?hd=1"})
            if "m" not in rec and n in small and int(yy) >= bip.FIRST:
                rec["m"] = store.attempt(f"picture of recording {n}", lambda n=n: _picture(store, n, small[n]))
        if not found:
            break


def _picture(store: Store, n: str, url: str) -> str:
    from PIL import Image
    im = Image.open(io.BytesIO(http.get(url).content)).convert("RGB").resize((560, 315))
    (store.dir / "foto").mkdir(parents=True, exist_ok=True)
    im.save(store.dir / "foto" / f"nagranie-{n}.webp", quality=72)
    return f"nagranie-{n}.webp"


# ── one term ─────────────────────────────────────────────────────────────────────────────────────
def term(store: Store, name: str, *, newest: bool, today: str, minutes: str | None, page: str | None, drafts: list, by_number: dict) -> None:
    """Reads a term into store.d["terms"][name]. Only the newest has its people read again: the city's page shows those in
    office, and a term that ended keeps the council it had."""
    t = store.d["terms"].setdefault(name, {"people": {}, "clubs": [], "chairs": [], "S": [], "V": []})
    if page and (newest or not t["people"]):
        if got := store.attempt(f"council of {name}", lambda: sklad.council(name, page)):
            people(store, t, got, today)
    listed = store.attempt(f"minutes of {name}", lambda: bip.articles(minutes), []) if minutes else []
    if not listed:
        return
    store.fetch([a["id"] for a in listed])
    texts = []
    for i, a in enumerate(listed):
        x = store.attempt(f"minutes {a['id']}", lambda a=a, i=i: store.article(a["id"], again=i < AGAIN))
        f = next((f for f in (x or {}).get("files", []) if f[2] == "pdf"), None)
        raw = f and store.attempt(f"text of {a['id']}", lambda f=f: store.text(f[0], f[2]))
        if raw and re.search(r"Nr [XVILC]+", x["t"]):
            texts.append((x, protokol.clean(raw)))
    roster = [n for n, p in t["people"].items() if not p.get("do")]
    names, alias = protokol.people([c for _, c in texts], roster)
    for n in names[len(roster):]:  # left the council, or not on the city's page yet
        t["people"].setdefault(n, {"klub": None})
    order = [*roster, *(n for n in t["people"] if n not in roster)]
    sessions, votes, read = [], [], []
    chairs(t, [(protokol.session(x["t"], c)["d"], c) for x, c in texts], order, today)
    for x, body in texts:
        s = protokol.session(x["t"], body)
        got, odd = protokol.votes(body, order, alias)
        for o in odd:
            log.info("rada: session %s: %s", s["rom"], o)
        uchwaly.match(got, s["d"], by_number, drafts)
        hidden = secret(s, got, body, by_number, order)
        uchwaly.match(hidden, s["d"], by_number, drafts)
        got += hidden
        read.append((x, s, got, body))
    store.fetch([a["id"] for _, _, got, _ in read for v in got for a in (*(v[k] for k in ("_u", "_p") if k in v), *v.get("_q", []))])
    for x, s, got, body in read:
        _, mm, dd = s["d"].split("-")
        s.update(pub=x["pub"], bip=x["link"], s=f"{s['nr']}-{int(dd)}-{slug(MONTHS[int(mm) - 1])}-{s['d'][:4]}")
        for v in got:
            v["rom"] = s["rom"]
            for k in ("_u", "_p"):
                if k in v and not store.attempt(f"article {v[k]['id']}", lambda v=v, k=k: store.article(v[k]["id"], again=len(sessions) < 2)):
                    del v[k]
            by_whom = lambda a, s=s: uchwaly.whose(store.d["articles"][a["id"]]["said"], s["d"], t["clubs"], [{**c, "s": slug(c["n"])} for c in t["chairs"]])  # noqa: E731
            if fits := [a for a in v.pop("_q", []) if a["id"] in store.d["articles"]]:
                if (n := store.attempt(f"drafts of {v['nr']}", lambda v=v, fits=fits: which(store, v, fits))) is not None:
                    v["_p"] = fits[n]
                elif all(by_whom(a) == by_whom(fits[0]) for a in fits):  # not told apart, but all of one hand
                    v["in"] = by_whom(fits[0])
            v["dok"] = uchwaly.papers(v, store.d["articles"])
            if v["u"] and "_p" in v:
                v["in"] = by_whom(v["_p"])
            if (by := v.pop("by", None)) and (who := uchwaly.moved(by, s["d"], t["clubs"], [{**c, "s": slug(c["n"])} for c in t["chairs"]], order)):
                v["wn"] = who
            v["ids"] = {k: v.pop(k)["id"] for k in ("_u", "_p") if k in v}
        sessions.append(s)
        votes += got
    if len(sessions) < len(t["S"]):  # a list that came back shorter is not believed
        store.failed.append(f"{name}: {len(sessions)} sessions, {len(t['S'])} before")
        return
    last = {n: next((s["d"] for s in sessions if any(v["rom"] == s["rom"] and v["g"][i] not in "-T" for v in votes)), None) for i, n in enumerate(order)}
    for n in order[len(roster):]:
        t["people"][n]["do"] = last[n]
    seats(t["people"], roster, last, {n: next((s["d"] for s in reversed(sessions) if any(v["rom"] == s["rom"] and v["g"][i] not in "-T" for v in votes)), None) for i, n in enumerate(order)})
    t.update(order=order, S=sessions, V=votes)


def seats(members: dict, roster: list[str], last: dict, first: dict) -> None:
    """The club of one who left before the page was first read: that of the only one who came after them. By law the seat goes
    to the next candidate of the same list; when more came, nothing is guessed."""
    for n, p in members.items():
        if not p.get("klub") and last.get(n):
            came = [m for m in roster if (first.get(m) or "") > last[n]]
            if len(came) == 1 and sum(bool(last.get(m)) and last[m] < first[came[0]] for m in members) == 1:
                p["klub"] = members[came[0]].get("klub")


def chairs(t: dict, texts: list[tuple[str, str]], names: list[str], today: str) -> None:
    """t["chairs"]: who presided over the council and when, from its minutes; the newest from the city's page."""
    out: list[dict] = []
    for day, body in sorted(texts):
        n = protokol.chair(body, names)
        if n and (not out or out[-1]["n"] != n):
            out.append({"n": n, "od": day})
        if n:
            out[-1]["do"] = day
    now = next((n for n, f in t.get("posts", {}).items() if not f.startswith("Wice")), None)
    if out and out[-1]["n"] == now:
        del out[-1]["do"]
    elif now:
        was = next((c for c in t["chairs"] if c["n"] == now and not c.get("do")), None)
        out.append({"n": now, "od": was["od"] if was else today})
    for c in out:  # "Przewodnicząca" or "Przewodniczący", as the minutes write it
        said = Counter(re.findall(rf"(?<![Ww]ice)[Pp]rzewodnicząc([ya]) (?:Rady Miejskiej )?(?:w Tarnowie )?{re.escape(c['n'])}", " ".join(b for _, b in texts)))
        c["f"] = t.get("posts", {}).get(c["n"]) if c["n"] == now else f"Przewodnicząc{said.most_common(1)[0][0]} Rady"
    t["chairs"] = out


def people(store: Store, t: dict, got: dict, today: str) -> None:
    for n, p in got["people"].items():
        rec = t["people"].setdefault(n, {})
        rec.pop("do", None)
        rec["foto"] = sklad.photo(p["foto"], n, store.dir / "foto", store.d["photos"]) or rec.get("foto")
        rec["www"] = p.get("www") or rec.get("www") or ""
    for n, rec in t["people"].items():
        if n not in got["people"]:
            rec.setdefault("do", today)
    if got["clubs"]:
        t["clubs"] = got["clubs"] + [c for c in t["clubs"] if c["n"] not in {x["n"] for x in got["clubs"]}]  # one that broke up stays for its votes
        for c in got["clubs"]:
            for n in c["r"]:
                rec = t["people"][n]
                if rec.get("klub") != c["s"]:
                    rec.setdefault("kluby", []).append([today, c["s"]])
                    rec["klub"] = c["s"]
    where = {n: (i, c["r"].index(n)) for i, c in reversed(list(enumerate(got["clubs"]))) for n in c["r"]}
    t["people"] = dict(sorted(t["people"].items(), key=lambda kv: (bool(kv[1].get("do")), where.get(kv[0], (99, 99)))))
    t["posts"] = got["chair"] or t.get("posts", {})


def secret(s: dict, votes: list[dict], body: str, by_number: dict, order: list[str]) -> list[dict]:
    """The session's secret ballots: only the outcome is known, with the votes of each round. A resolution whose vote was not found is never called secret, only logged."""
    out, have, there = [], {v["nr"] for v in votes}, [any(v["g"][i] not in "-N" for v in votes) for i in range(len(order))]
    row = "".join("T" if x else "-" for x in there)
    ballots = protokol.ballots(body)

    def ballot(head: str, what: str, nr: str | None) -> dict:
        got = protokol.tally(what, lambda said: uchwaly.councillor("radnego " + " ".join(said.split()[-2:]), order))
        ok = got["w"] != "Nikogo nie wybrano" if got else bool(nr)
        return {"nr": nr, "u": True, "taj": got or True, "typ": "Głosowanie tajne", "t": protokol.short(head), "full": head[:1].upper() + head[1:], "ok": ok, "g": row, "prot": what}
    for nr, a in by_number.items():
        if nr.split("/")[0] != s["rom"] or nr in have or not a["d"] or abs((date.fromisoformat(a["d"]) - date.fromisoformat(s["d"])).days) > 3:
            continue
        if b := next((b for b in ballots if nr in re.sub(r"\s*/\s*", "/", b[1])), None):
            ballots.remove(b)
            out.append(ballot(*b, nr))
        else:
            log.warning("rada: %s: no vote found in the minutes", nr)
    for head, what in ballots:  # its resolution is not in the bulletin, or there is none: nobody was chosen
        nr = re.search(rf"[Uu]chwał\w+ [Nn]r ?({s['rom']}/\d+/20\d\d)", what)
        out.append(ballot(head, what, nr[1] if nr and nr[1] not in have else None))
    return out


# ── the summaries ────────────────────────────────────────────────────────────────────────────────
def key(v: dict) -> str:
    return v["nr"] or f"{v['rom']}#{slug(v['full'])[:70]}"


def which(store: Store, v: dict, fits: list[dict]) -> int | None:
    """The one of several drafts with the same title that this resolution was made of."""
    def said(a: dict) -> str:
        f = bip.text_file(store.d["articles"][a["id"]]["files"])
        return store.text(f[0], f[2]) if f else ""
    return uchwaly.chosen(said(v["_u"]), [said(a) for a in fits]) if "_u" in v else None


def document(store: Store, v: dict) -> str:
    """The signed text and the draft with its justification, whole; of a secret ballot also what the minutes say of it."""
    parts, ids = [], v["ids"]
    for k, head in (("u", "UCHWAŁA"), ("p", "PROJEKT Z UZASADNIENIEM")):
        f = bip.text_file(store.d["articles"][ids["_" + k]]["files"]) if "_" + k in ids else None
        if f and (t := store.text(f[0], f[2])):
            parts.append(f"=== {head} ===\n{t}")
    if v.get("prot"):
        parts.append(f"=== Z PROTOKOŁU SESJI, GŁOSOWANIE TAJNE ===\n{v['prot']}")
    return "\n\n".join(parts)


def scanned(store: Store, ai, v: dict) -> bool | None:
    """The papers of a vote that are only photographs of pages (see scan). None: no answer came; False: nothing to read."""
    for k in ("_u", "_p"):
        f = bip.text_file(store.d["articles"][v["ids"][k]]["files"]) if k in v["ids"] else None
        if (got := scan(store, ai, f)) is not False:
            return got
    return False


class Later(Exception):
    """A page our own model finds written by hand, or cannot read, while others still wait for it (Store.hold)."""


def beside(store: Store, f: list) -> str:
    """What else tells of a letter on a scan: its title in the Bulletin and the papers put there with it that have a text."""
    out = []
    for x in store.d["articles"].values():
        if any(str(g[0]) == str(f[0]) for g in x["files"]):
            out.append(x["t"])
            out += [store.attempt(f"text {g[0]}", lambda g=g: store.text(g[0], g[2])) or "" for g in x["files"] if str(g[0]) != str(f[0]) and g[2] in bip.TEXTS]
    return "\n".join(out)


def _as_meant(store: Store, ai, f: list, shot: bytes, text: str) -> str:
    """A letter's photographed page with the names of streets, estates and parks that its model misread put right."""
    geo, typed = Geocoder(store.dir), beside(store, f)
    return pytania.as_typed(pytania.respelt(ai, shot, text, geo, lambda: typed), typed, geo)


def scan(store: Store, ai, f: list | None, mixed: bool = False) -> bool | None:
    """A file that is only photographs of pages, read by the open model a page at a time and kept as its text; mixed: also the
    photographed pages of a file whose others have a text. None: no answer came; False: there is nothing to read."""
    if not f or f[2] != "pdf":
        return False
    if store.hold and f[0] in store.late:
        return None  # put off already: not asked for again until its time comes
    whole = store.d.setdefault("seen_whole", [])  # the files with a text that have no such page left
    if store.text(f[0], f[2]).strip() and (not mixed or str(f[0]) in whole):
        return False
    leaves = uchwaly.pages_of(bip.download(f[0]))
    shots = [shot for _, shot in leaves if shot]
    if not shots:
        whole.append(str(f[0]))
        return False
    was = store.d.setdefault("pages", {}).setdefault(str(f[0]), {"n": 0, "p": {}})  # the pages read so far

    def by_hand(a: dict | None) -> bool:
        hard = a is None or a.get("akapity") == "reka"  # None: no answer; three such pages held up the rest for two hours (31.12.2026)
        if hard and store.hold:
            raise Later
        return hard
    for n, shot in enumerate(shots, 1):
        try:
            if str(n) not in was["p"] and (ans := ai.ask_info(opis.SCAN.format(n=n, all=len(shots)), opis.SCAN_SCHEMA, [("image/jpeg", shot)], by_hand)):
                text = str(ans.get("tekst") or "")
                was["p"][str(n)] = _as_meant(store, ai, f, shot, text) if mixed else text
        except Later:
            store.late.add(f[0])
    if store.hold and f[0] in store.late:
        return None
    if len(was["p"]) < len(shots):
        if getattr(ai, "info_out_of_time", False):
            return None  # nobody was asked
        was["n"] += 1
        if was["n"] < TRIES:
            return None  # a page with no answer is asked for again the next day; one always refused is left out
    read = iter(range(1, len(shots) + 1))
    if t := "\n".join(was["p"].get(str(next(read)), "") if shot else text for text, shot in leaves).strip():
        (store.dir / "protokoly" / f"{f[0]}.txt").write_text(t)
        whole.append(str(f[0]))
        log.info("rada: a scan read: %d pages of %d, %d letters", len(was["p"]), len(shots), len(t))
        del store.d["pages"][str(f[0])]
        return True
    return False


def fallen(v: dict) -> bool:
    """Did the council reject this draft? Its summary then says what it would have changed. A draft not yet voted on has no outcome."""
    return bool(v.get("u")) and not v.get("ok", True) and not v.get("taj")


def missing(store: Store, name: str, v: dict) -> tuple[str, str] | None:
    """(its key, the papers it is of) of a summary still to be written. One written as if the draft had passed, or before
    the vote, is written anew when the council rejected it."""
    if not (v.get("ids") or v.get("prot")):
        return None
    k, src = f"{name} {key(v)}", ",".join(v["ids"].values()) or "protokół"
    was = store.d["opisy"].get(k)
    if was and was["src"] in (src, PAGE) and was["v"] == opis.VERSION and (bool(was["ai"].get("nie")) == fallen(v) if was["ai"] else was.get("n", 1) >= TRIES):
        return None
    return k, src


def summaries(store: Store, ai, names: list[str]) -> int:
    """Writes those missing; how many are left. First the next session's, then the newest session's and back from there, so
    that what a visitor opens first has them first (owner, 28.12.2026)."""
    todo = [(names[0], {**p, "rom": s["rom"], "nr": None}) for s in store.d["terms"][names[0]].get("next", []) for p in s["p"] if p.get("ids")]
    for n in names:
        day = {s["rom"]: s["d"] for s in store.d["terms"][n]["S"]}
        todo += [(n, v) for v in sorted((v for v in store.d["terms"][n]["V"] if v["u"]), key=lambda v, day=day: day[v["rom"]], reverse=True)]
    left, step = 0, Progress(log, "rada: summaries of resolutions", sum(bool(missing(store, n, v)) for n, v in todo))

    def ready():
        """Those to write, with the papers each is of."""
        nonlocal left
        for n, v in todo:
            if not (new := missing(store, n, v)):
                continue
            k, src = new
            if not ai.info_budget_left():
                left += 1
                continue
            text = store.attempt(f"papers of {k}", lambda v=v: document(store, v))
            if text is not None and len(text) <= 200:
                seen = store.attempt(f"scan of {k}", lambda v=v: scanned(store, ai, v))
                text = None if seen is None else document(store, v)
            if text is None:
                left += 1
                continue
            yield k, src, v, text

    def write(job):
        k, _, v, text = job
        return store.attempt(f"summary of {k}", lambda: opis.write(ai, v["full"], text, fallen(v))) if len(text) > 200 else ({}, ["a scan without text"])
    for (k, src, _, _), got in side_by_side(_at_once(ai), ready(), write):
        if got is None:
            left += 1
            continue
        for g in got[1]:
            log.info("rada: %s: left out: %s", k, g)
        was = store.d["opisy"].get(k) or {}
        n_ = was.get("n", 1) + 1 if was.get("src") == src and was.get("v") == opis.VERSION and not was["ai"] else 1
        store.d["opisy"][k] = {"src": src, "v": opis.VERSION, "ai": got[0] or None, **({} if got[0] else {"n": n_})}
        left += not got[0] and n_ < TRIES  # rejected: another answer is asked for the next day
        step()
        store.save()  # each: a job cut short loses only the one being written
    step.end()
    return left


def years(store: Store, ai, names: list[str], today: str) -> int:
    """What the votes of every member say, for each year that is over: the oldest first, as each gets those before it. One
    written stays as it is. How many are left."""
    left, stopped, jobs = 0, set(), []
    for t in reversed(payload(store, names)["terms"]):
        raw = store.d["terms"][t["n"]]
        for year in sorted({s["d"][:4] for s in t["S"]}):
            if not lata.ready(year, today, raw.get("next", [])):
                continue
            votes = [v for v in t["V"] if v["u"] and not v.get("taj") and t["S"][v["s"]]["d"].startswith(year)]
            unread = any(lata.split(v["g"]) and missing(store, t["n"], w) for v, w in zip(t["V"], raw["V"], strict=True) if v in votes)
            for i, r in enumerate(t["R"]):
                k = f"{t['n']} {r['s']} {year}"
                was = store.d["lata"].get(k, {"n": 0, "ai": None})
                if was["ai"] or was["n"] >= TRIES or sum(v["g"][i] in "ZPW" for v in votes) < lata.LEAST:
                    continue
                jobs.append((t, year, votes, unread, i, r, k, was))
    step = Progress(log, "rada: years in votes", len(jobs))
    for t, year, votes, unread, i, r, k, was in jobs:
        if r["s"] in stopped or unread or not ai.info_budget_left():
            left += 1
            stopped.add(r["s"])
            continue
        club = t["K"][r["k"]]
        alone = club["s"] == "bez-klubu"
        mates = [j for j, x in enumerate(t["R"]) if x["k"] == r["k"] and not alone]
        kept = {q.split(" ")[2]: x["ai"] for q, x in store.d["lata"].items() if q.split(" ")[1] == r["s"] and x["ai"]}
        got = lata.write(ai, r["n"], "" if alone else club["n"], year, votes, i, mates, None if alone else club["s"], t["K"], kept)
        if got is None:
            left += 1
            stopped.add(r["s"])
            continue
        out, gone, listed = got
        for g in gone:
            log.info("rada: %s: left out: %s", k, g)
        store.d["lata"][k] = {"n": was["n"] + 1, "ai": out and _votes(out, lambda n, listed=listed, t=t: key({**listed[n - 1], "rom": t["S"][listed[n - 1]["s"]]["rom"]}))}
        store.save()
        step()
    step.end()
    return left


def shown(k: str, year: dict | None, votes: list[dict], sessions: list[dict], me: int) -> dict:
    """What the page shows of a member's year (k: "term name year")."""
    out, gone = lata.sift(year, votes, [v for v in votes if v["u"] and not v.get("taj") and sessions[v["s"]]["d"].startswith(k.split(" ")[2])], me)
    if gone:
        log.debug("rada: %s: not shown: %s", k, "; ".join(gone))
    return out


def categories(store: Store, ai, names: list[str]) -> int:
    """The notes on every category of votes of every club (dziedziny.py), each anew when a vote is added to it. How many are left."""
    left, jobs = 0, []
    for t in payload(store, names)["terms"]:
        for k, told, who in dziedziny.groups(t):
            if all(osoba.due(t, i) is None for i in who):
                continue
            for topic in dziedziny.TOPICS:
                at, src = f"{t['n']} {k} {topic}", dziedziny.due(t, topic, who)
                was = store.d["dziedziny"].get(at) or {}
                if src and not (was.get("src") == src and (was["pts"] or was["n"] >= TRIES)):
                    jobs.append((at, src, was, t, topic, told, who))
    step = Progress(log, "rada: votes of the clubs by category", len(jobs))
    for (at, src, was, t, *_), got in side_by_side(_at_once(ai), jobs, lambda j: store.attempt(f"votes of {j[0]}", lambda: dziedziny.write(ai, *j[3:])) if ai.info_budget_left() else None):
        if got is None:
            left += 1
            continue
        pts, gone = got
        for g in gone:
            log.info("rada: %s: left out: %s", at, g)
        n = was["n"] + 1 if was.get("src") == src else 1
        store.d["dziedziny"][at] = {"src": src, "n": n, "pts": [{**x, "v": [key({**t["V"][m], "rom": t["S"][t["V"][m]["s"]]["rom"]}) for m in x["v"]]} for x in pts]}
        store.save()
        left += not pts and n < TRIES
        step()
    step.end()
    return left


def _at_once(ai) -> int:
    return 1 if opis.quick(ai) else getattr(ai, "at_once", 1)


def notes_of(store: Store, t: dict, i: int, topics=dziedziny.TOPICS) -> dict[str, list[dict]] | None:
    """{category: points} for the group a member belongs to, votes by their place in t["V"]; None while some wait to be read."""
    k, who = next((k, who) for k, _, who in dziedziny.groups(t) if i in who)
    place = {key({**v, "rom": t["S"][v["s"]]["rom"]}): n for n, v in enumerate(t["V"])}
    out = {}
    for topic in topics:
        if src := dziedziny.due(t, topic, who):
            was = store.d["dziedziny"].get(f"{t['n']} {k} {topic}") or {}
            if was.get("src") != src or not was["pts"] and was["n"] < TRIES:
                return None
            out[topic] = [{**x, "v": [place[v] for v in x["v"] if v in place]} for x in was["pts"]]
    return out


def in_topics(store: Store, ai, names: list[str], anew: set[str] | None = None, early: bool = False) -> int:
    """How every member votes in every topic (wtemacie.py), each text anew when a vote is added to the topic. How many are left.
    anew, early: as in persons()."""
    left, jobs = 0, []
    for name in names:
        store.attempt(f"titles of {name}", lambda n=name: titles(store, n))
    for t in payload(store, names)["terms"]:
        for i, r in enumerate(t["R"]):
            for topic in tematy.NAMES:
                k, src = f"{t['n']} {r['s']} {topic}", wtemacie.due(t, i, topic)
                was = store.d["tematy"].get(k) or {}
                wanted = r["s"] in anew if anew is not None else not (was.get("src") == src and (was.get("ok") or was.get("n", 0) >= TRIES))
                if src and wanted:
                    notes = notes_of(store, t, i, [topic])
                    if notes is not None or not early:
                        jobs.append((k, src, was, t, i, topic, notes))
    step = Progress(log, "rada: topics of the councillors", len(jobs))
    for (k, src, was, *_), got in side_by_side(_at_once(ai), jobs, lambda j: store.attempt(f"topic {j[0]}", lambda: wtemacie.write(ai, *j[3:])) if j[6] is not None and ai.info_budget_left() else None):
        if got is None:
            left += 1
            continue
        text, gone = got
        for g in gone:
            log.info("rada: %s: left out: %s", k, g)
        if not text and anew is not None and was.get("o"):
            left += 1
            continue
        n = was.get("n", 0) + 1 if was.get("src") == src else 1
        store.d["tematy"][k] = {"src": src, "n": n, "ok": bool(text), **({"o": text} if text else {"o": was["o"]} if was.get("o") else {})}
        store.save()
        left += not text and n < TRIES
        step()
    step.end()
    return left


def told_of(store: Store, t: dict, i: int) -> dict[str, str] | None:
    """{topic: how this member votes in it}; None while some wait to be written."""
    out = {}
    for topic in tematy.NAMES:
        if src := wtemacie.due(t, i, topic):
            was = store.d["tematy"].get(f"{t['n']} {t['R'][i]['s']} {topic}") or {}
            if was.get("src") != src or not was.get("ok") and was.get("n", 0) < TRIES:
                return None
            if was.get("o"):
                out[topic] = wtemacie.whole(was["o"], t, i, topic)
    return out


TITLE = r"\b(?:(radna|radnej|radną)|(radny|radnego|radnemu|radnym))\s+(?:miejsk\w+\s+)?|\b(?:wice)?(?:(przewodnicząca)|(przewodniczący))\s+(?:rady\s+(?:miejskiej\s+)?(?:w\s+tarnowie\s+)?|obrad\s+)?"


def titles(store: Store, name: str) -> None:
    """What the city's own minutes call each member, "radna" or "radny" (never guessed from a name): people[n]["ty"]. One they have not
    named clearly yet has none."""
    t = store.d["terms"][name]
    if all(p.get("ty") for p in t["people"].values()):
        return
    by_link = {a["link"]: a for a in store.d["articles"].values()}
    files = [f for s in t["S"] if (f := bip.text_file(by_link.get(s["bip"], {}).get("files") or []))]
    text = "\n".join(store.attempt(f"titles in {f[0]}", lambda f=f: store.text(f[0], f[2]), "") for f in files)
    for n, p in t["people"].items():
        if not p.get("ty"):
            c = Counter("radna" if m[1] or m[3] else "radny" for m in re.finditer(f"(?i:{TITLE})" + r"\s+".join(map(re.escape, n.split())) + r"\b", text))
            if c and (best := c.most_common(1)[0])[1] >= 3 and best[1] >= .9 * c.total():
                p["ty"] = best[0]


def persons(store: Store, ai, names: list[str], anew: set[str] | None = None, early: bool = False) -> int:
    """The few sentences about every member (osoba.py), anew after each session whose minutes came out. Until then, and when
    the model gives none that hold, the last text stays, with the day it speaks of. How many are left.
    anew: only these members (by their pages' addresses), though their texts are fresh. early: only the texts of sessions already
    written of, which a better prompt or check wants anew: nothing else has to be read for them, so they go before everything."""
    left, jobs = 0, []
    for name in names:
        store.attempt(f"titles of {name}", lambda n=name: titles(store, n))
    for t in payload(store, names)["terms"]:
        for i, r in enumerate(t["R"]):
            k, src = f"{t['n']} {r['s']}", osoba.due(t, i)
            was = store.d["osoby"].get(k) or {}
            if anew is not None:
                wanted = r["s"] in anew
            else:
                wanted = not (was.get("src") == src and (was.get("ok") or was.get("n", 0) >= TRIES))
            if src and wanted and not (early and src.split(" ")[1:] != was.get("src", "").split(" ")[1:]):
                jobs.append((k, src, was, t, i, notes_of(store, t, i), told_of(store, t, i)))
    step = Progress(log, "rada: profiles", len(jobs))
    for (k, src, was, t, *_), got in side_by_side(_at_once(ai), jobs, lambda j: store.attempt(f"text of {j[0]}", lambda: osoba.write(ai, *j[3:])) if j[5] is not None and j[6] is not None and ai.info_budget_left() else None):
        if got is None:
            left += 1
            continue
        out, gone = got
        for g in gone:
            log.info("rada: %s: left out: %s", k, g)
        if not out and anew is not None and was.get("ai"):  # the text it had stays, and is not asked for again by itself
            left += 1
            continue
        n = was.get("n", 0) + 1 if was.get("src") == src else 1
        new = {"d": src.split(" ")[-1], "ai": _votes({"o": out["o"], "g": {"v": out["v"]}}, lambda n, t=t: key({**t["V"][n], "rom": t["S"][t["V"][n]["s"]]["rom"]}))} if out else {x: was[x] for x in ("d", "ai") if x in was}
        store.d["osoby"][k] = {"src": src, "n": n, "ok": bool(out), **new}
        store.save()
        left += not out and n < TRIES
        step()
    step.end()
    return left


def _votes(year: dict, change) -> dict:
    """A year's summary with the votes it names (each v) put through change()."""
    one = lambda x: {**x, "v": [n for n in map(change, x["v"]) if n is not None]}  # noqa: E731
    return {k: [one(x) for x in w] if isinstance(w, list) else one(w) if isinstance(w, dict) else w for k, w in year.items()}


# ── the next session ─────────────────────────────────────────────────────────────────────────────
def ahead(store: Store, name: str, today: str, drafts: list[dict]) -> None:
    """The sessions announced, each point with its draft, and the days of the year's plan: t["next"], t["plan"]."""
    t = store.d["terms"][name]
    since = (date.fromisoformat(today) - timedelta(days=60)).isoformat()
    done = {s["rom"] for s in t["S"]}
    first = t["S"][-1]["d"] if t["S"] else ""
    t["next"] = [n for n in uchwaly.notices(bip.NOTICES, max(since, first)) if n["rom"] not in done]
    for n in t["next"]:
        points = [{**p, "nr": None} for p in n["p"] if p["u"]]
        uchwaly.match(points, n["d"], {}, drafts)
        store.fetch([p["_p"]["id"] for p in points if "_p" in p])
        for p, q in zip([p for p in n["p"] if p["u"]], points, strict=True):
            if "_p" in q and q["_p"]["id"] in store.d["articles"]:
                p.update(ids={"_p": q["_p"]["id"]}, dok=uchwaly.papers(q, store.d["articles"]))
    for v in t["V"]:
        m = re.search(r"[Pp]lan\w* pracy Rady Miejskiej .*?(20\d\d)", v["full"]) if v["ok"] and v.get("ids", {}).get("_u") else None
        if m and m[1] not in t.setdefault("plan", {}) and m[1] >= today[:4]:
            f = bip.text_file(store.d["articles"][v["ids"]["_u"]]["files"])
            if days := uchwaly.plan(store.text(f[0], f[2]), int(m[1])):
                t["plan"][m[1]] = days


# ── the page's data ──────────────────────────────────────────────────────────────────────────────
def payload(store: Store, names: list[str]) -> dict:
    out = []
    for i, name in enumerate(names):
        t = store.d["terms"][name]
        clubs = list(t["clubs"])
        if any(not p.get("klub") for p in t["people"].values()):
            clubs.append({"n": "Bez klubu", "typ": "Radni", "sk": "", "s": "bez-klubu", "sz": None})
        at = {c["s"]: k for k, c in enumerate(clubs)}
        order = t.get("order") or list(t["people"])
        leads = {c["sz"] for c in clubs}
        people_ = [{"n": n, "s": slug(n), "k": at.get(p.get("klub") or "bez-klubu", len(clubs) - 1), "f": t.get("posts", {}).get(n, "") if not p.get("do") else "",
                    "sz": n in leads, "foto": p.get("foto") or "", **({"www": p["www"]} if p.get("www") else {}), **({"ty": p["ty"]} if p.get("ty") else {}), **({"do": p["do"]} if p.get("do") else {})} for n, p in ((n, t["people"][n]) for n in order)]
        index = {s["rom"]: k for k, s in enumerate(t["S"])}
        used, votes = set(), []
        for v in t["V"]:
            ai = opis.no_consent(opis.latin((store.d["opisy"].get(f"{name} {key(v)}") or {}).get("ai"))) if v["u"] else None
            title = (ai or {}).get("t") or protokol.plain(v["t"])
            base = address(v["t"])  # never from the model's title: an address stays
            a = next(x for x in (base, *(f"{base}-{k}" for k in range(2, 99))) if (v["rom"], x) not in used)
            used.add((v["rom"], a))
            votes.append({"s": index[v["rom"]], "nr": v["nr"], "u": v["u"], "typ": v["typ"], "t": title, "full": v["full"], "ok": v["ok"], "g": v["g"], "a": a, "te": tematy.of(title, v["full"]),
                          **({"taj": v["taj"]} if v.get("taj") else {}), **({"dok": v["dok"]} if v.get("dok") else {}), **({"in": v["in"]} if v.get("in") else {}), **({"wn": v["wn"]} if v.get("wn") else {}),
                          **({"ai": {k: x for k, x in ai.items() if k != "t"}} if ai else {})})
        first = t["S"][-1]["d"] if t["S"] else "9999"
        until = out[-1]["od"] if out else "9999"  # the term after it began
        recs = [r for r in store.d["nagrania"].values() if first <= r["d"] < until]
        rec = lambda rom: sorted(({"l": r["l"], "d": r["d"], "m": r.get("m")} for r in recs if r["rom"] == rom), key=lambda r: r["l"])  # noqa: E731
        lag = [(date.fromisoformat(s["pub"]) - date.fromisoformat(s["d"])).days for s in t["S"] if s.get("pub")] or [0]
        place = {key({**v, "rom": t["S"][v["s"]]["rom"]}): k for k, v in enumerate(votes)}
        for r in people_:
            for q, x in sorted(store.d["lata"].items()):
                if q.startswith(f"{name} {r['s']} "):
                    r.setdefault("lata", []).append({"y": q.split(" ")[2], **shown(q, x["ai"] and _votes(opis.latin(x["ai"]), place.get), votes, t["S"], order.index(r["n"]))})
            if (said := store.d["osoby"].get(f"{name} {r['s']}") or {}).get("ai"):
                x = _votes(said["ai"], place.get)
                r["o"] = {"o": x["o"], "v": x["g"]["v"], "d": said["d"]}
        authors = initiators(store, t, votes, people_, clubs)
        for v in votes:
            if "wn" in v:
                v["wn"] = motion(store, v["wn"], t["S"][v["s"]]["d"], people_, clubs, {a["s"] for a in authors})
        out.append({"n": name, "od": first, "I": authors, "Q": radar.asked(votes), "R": people_, "K": [{**{k: c[k] for k in ("s", "n", "sk", "typ")}, **({"lg": f} if (f := logo.of(store, c["s"])) else {})} for c in clubs],
                    "S": [{**s, **came(k, s, votes), "nag": rec(s["rom"])} for k, s in enumerate(t["S"])], "V": votes, "lag": [min(lag), round(statistics.median(lag)), max(lag)],
                    "next": [coming(store, name, n, rec(n["rom"])) for n in t.get("next", [])] if not i else [], "plan": sorted(d for y in t.get("plan", {}).values() for d in y) if not i else []})
        for n, r in enumerate(people_):  # how they vote in each topic: shown when every topic has been written of, not by halves
            of = {k: store.d["tematy"].get(f"{name} {r['s']} {k}") for k in tematy.NAMES}
            if any(x and x.get("o") for x in of.values()) and all(x or not wtemacie.due(out[-1], n, k) for k, x in of.items()):
                r["ot"] = {k: x["o"] for k, x in of.items() if x and x.get("o")}
    return {"live": LIVE, "v": opis.VERSION, **({"ik": CITY_ICON} if (store.dir / "foto" / CITY_ICON).exists() else {}), "te": [[k, n, i] for k, n, i, _ in tematy.TOPICS], "terms": out}


def initiators(store: Store, t: dict, votes: list[dict], members: list[dict], clubs: list[dict]) -> list[dict]:
    """Everyone who put drafts forward in a term: [{s: the page's address, n, f: the office, foto, r: a councillor, k: a club}].
    Each vote's "in" gets w: who of them, two for a draft put forward together. The president is the one of that day."""
    out: dict[str, dict] = {}

    def add(n: str, **more) -> int:
        out.setdefault(slug(n), {"s": slug(n), "n": n, **more})
        return list(out).index(slug(n))
    for v in votes:
        if not (i := v.get("in")):
            continue
        day, i = t["S"][v["s"]]["d"], dict(i)
        boss = next((p for p in reversed(store.d["president"]) if p["od"] <= day), None)
        chief = lambda boss=boss: add(boss["n"], f="Prezydent Miasta", foto=boss.get("foto") or "") if boss else add("Prezydent Miasta")  # noqa: E731
        base = re.sub(r", na wniosek .*| i Prezydent Miasta$", "", i["n"])
        who = next((m for m in members if m["s"] == i.get("r")), None)
        if i["t"] == "prez":
            i["w"] = [chief()]
        elif who:
            i["w"] = [add(who["n"], f=base, foto=who["foto"], r=who["s"])] + ([chief()] if i["n"].endswith(" i Prezydent Miasta") else [])
        elif i["t"] == "klub":
            i["w"] = [add(clubs[i["k"]]["n"], f=clubs[i["k"]]["typ"], k=i["k"])]
        else:
            i["w"] = [add("Mieszkańcy" if i["t"] == "mieszk" else base)]
        v["in"] = i
    return list(out.values())


def motion(store: Store, i: dict, day: str, members: list[dict], clubs: list[dict], authors: set[str]) -> dict:
    """Who asked for a vote held during the session: {i: with a draft of their own, w: [[office, name, the page's address]]}.
    Not counted among the drafts put forward."""
    drafts = lambda n: f"projekty/{slug(n)}/" if slug(n) in authors else ""  # noqa: E731
    boss = (next((p for p in reversed(store.d["president"]) if p["od"] <= day), None) or {"n": ""})["n"]
    chief = ["Prezydent Miasta", boss, drafts(boss)] if boss else ["", "Prezydent Miasta", ""]
    base = re.sub(r", na wniosek .*| i Prezydent Miasta$", "", i["n"])
    who = next((m for m in members if m["s"] == i.get("r") or i["t"] == "radny" and m["n"] == i["n"]), None)
    if i["t"] == "prez":
        w = [chief]
    elif who:
        w = [["" if i["t"] == "radny" else base, who["n"], f"radni/{who['s']}/"]] + ([chief] if i["n"].endswith(" i Prezydent Miasta") else [])
    elif i["t"] == "klub":
        w = [[clubs[i["k"]]["typ"], clubs[i["k"]]["n"], f"kluby/{clubs[i['k']]['s']}/"]]
    else:
        w = [["", base, drafts(base)]]
    return {"i": i["i"], "w": w}


def came(k: int, s: dict, votes: list[dict]) -> dict:
    """{ob, ilu}: how many came, of how many members. The number the minutes give, or the members who voted at least once."""
    rows = [v["g"] for v in votes if v["s"] == k and not v.get("taj")]
    members = max((sum(c != "-" for c in g) for g in rows), default=0)
    there = sum(any(g[i] not in "-N" for g in rows) for i in range(len(rows[0]))) if rows else 0
    said = s.get("ob") or 0
    return {"ob": said if 0 < said <= members else there, "ilu": members}


def coming(store: Store, name: str, n: dict, recs: list) -> dict:
    """An announced session with its resolutions, in plain words where the drafts were read."""
    points = []
    for p in n["p"]:
        ai = opis.latin((store.d["opisy"].get(f"{name} {key({**p, 'rom': n['rom'], 'nr': None})}") or {}).get("ai")) or {}
        if p["u"]:
            points.append({"t": ai.get("t") or protokol.plain(p["t"]), **({"o": ai["o"]} if ai.get("o") else {}), **({"dok": p["dok"]} if p.get("dok") else {})})
    return {k: n[k] for k in ("rom", "typ", "d", "bip", "godz", "gdzie")} | {"nr": roman(n["rom"]), "nag": recs, "p": points}


def address(title: str) -> str:
    """A vote's address: the first words of its title, up to about 70 letters."""
    out = ""
    for w in slug(title).split("-"):
        if len(out) + len(w) > 70:
            break
        out += ("-" if out else "") + w
    return out or "glosowanie"


def load(folder: Path) -> dict | None:
    """The page's data as the last build left it."""
    try:
        data = json.loads((folder / DIR / "dane.json").read_text())
    except (OSError, ValueError):
        return None
    for t in data["terms"]:  # here and not where it is saved: a build of the site alone takes what the votes do not bear out off too
        for i, r in enumerate(t["R"]):
            if "o" in r and (said := osoba.honest(r["o"]["o"], t, i)):
                r["o"]["o"] = said
            else:
                r.pop("o", None)
            if "ot" in r:
                r["ot"] = {k: x for k in tematy.NAMES if (x := wtemacie.whole(r["ot"].get(k, ""), t, i, k))}
    return data
