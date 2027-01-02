"""What a councillor's page has beside the votes: their questions to the city (pytania.py), their speeches (mowy.py), their
electoral district and committees (okregi.py). Read, summed up and written into files of their own, one a councillor
(kontakt/<name>.json) and one a session with the whole speeches (mowy/<session>.json): a visitor loads them only when a part
that needs them is opened."""

from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter

import httpx

from .. import http
from ..geo import Geocoder
from ..own import side_by_side
from ..progress import Progress
from . import bip, dopiski, mowy, okregi, pytania, sprawy
from .protokol import slug

log = logging.getLogger(__name__)

PAGE = pytania.PAGE
TRIES = 3
WAVE = 15  # letters and points of sessions done together, then saved


def read(store, names: list[str], today: str) -> None:
    """The councillors' pages and the letters. No AI."""
    store.attempt("councillors' own pages", lambda: okregi.read(store, store.d["terms"][names[0]], today))
    store.attempt("questions to the city", lambda: pytania.read(store, names, today))
    store.save()


def speeches(store, name: str) -> list[dict]:
    """The sessions of a term, the newest first: [{rom, s, d, bip, p: the points at which councillors spoke}]. Read once in a build."""
    known = store.__dict__.setdefault("spoken", {})
    if name not in known:
        t, out = store.d["terms"][name], []
        by_link = {a["link"]: a for a in store.d["articles"].values()}
        for s in t["S"]:
            f = next((f for f in by_link.get(s["bip"], {}).get("files", []) if f[2] == "pdf"), None)
            raw = f and store.attempt(f"speeches of {s['rom']}", lambda f=f: store.text(f[0], f[2]))
            out.append({**{k: s[k] for k in ("rom", "s", "d", "bip")}, "p": mowy.parse(raw, t.get("order") or list(t["people"])) if raw else []})
        known[name] = out
    return known[name]


# ── the summaries ────────────────────────────────────────────────────────────────────────────────
def source(store, q: dict) -> str:
    """The files a letter's summary is of, in the bulletin's order, without an answer that belongs to another letter."""
    files = store.d["articles"][q["a"]]["files"]
    return f"{pytania.VERSION}:" + ",".join(str(f[0]) for f in files if str(f[0]) not in store.d.get("cudze", {}))


def letter_due(store, k: str, q: dict) -> str | None:
    """The files a summary still to be written is of."""
    files = [f for l in pytania.own(store, store.d["articles"][q["a"]]["files"]) for f in l]
    src = source(store, q)
    was = store.d.setdefault("pisma", {}).get(k)
    if not files or was and (was["src"] == src and (was["ai"] or was["n"] >= TRIES) or was["src"] == PAGE and bool(was["ai"]["w"]) == bool(pytania.own(store, files)[1])):
        return None
    return src


def written(store, x: dict, read: dict) -> str | None:
    """The letter's papers and those of its answer, as one text. read: what became of its scans (scan's answer for each file);
    None: a page of one still waits."""
    parts, days = [], store.d.get("odp_dni", {})
    for head, by, files in zip(("PISMO DO MIASTA", "ODPOWIEDŹ MIASTA"), ("p", ""), pytania.own(store, x["files"]), strict=True):
        if files and (d := days.get(f"{by}{files[0][0]}")):  # "końcem drugiego kwartału br.": of which year
            head += f", {sprawy.day_of(d)}"
        for n, f in enumerate(files, 1):
            if f[2] not in bip.TEXTS:
                continue
            if read.get(f[0]) is None:
                return None
            if t := store.text(f[0], f[2]).strip():
                parts.append(f"=== {head}{f' {n}' if len(files) > 1 else ''}: {f[1]} ===\n{t}")
    if parts and (hint := dopiski.note(pytania.key(*pytania.number(x["t"])))):
        parts.append(hint)
    return "\n\n".join(parts)


def still(had: list[list], text: str, geo) -> list[list]:
    """Of the places a letter had, those its text, read anew, still names and the map still has there. A place named from a misread word
    is gone with it."""
    return [[*at, name] for *at, name in had if pytania.told(name, text) and pytania.settled(at, name, geo) == at]


def keep_letter(store, geo, k: str, q: dict, src: str, out: tuple | None) -> bool:
    """Keeps the summary of one letter. False: it still waits."""
    if out is None:
        return False
    n, _ = pytania.number(store.d["articles"][q["a"]]["t"])
    for g in out[1]:
        log.info("rada: question %s: %s", n, g)
    was = store.d["pisma"].get(k) or {}
    tries = was.get("n", 0) + 1 if was.get("src") == src else 1
    if out[0]:
        pytania.places(store, geo, out[0])
        if not out[0]["m"]:  # a street too long for one pin: the two ends of the stretch the letter names
            x = store.d["articles"][q["a"]]
            sent = [store.attempt(f"text {f[0]}", lambda f=f: store.text(f[0], f[2])) or "" for f in pytania.papers(x["files"])[0] if f[2] in bip.TEXTS]
            out[0]["m"] = store.attempt(f"the stretch of {k}", lambda: pytania.stretch("\n".join(sent), geo)) or []
        if not out[0]["m"] and (had := (was.get("ai") or {}).get("m")):
            out[0]["m"] = store.attempt(f"the places {k} had", lambda: still(had, written(store, x, dict.fromkeys((f[0] for f in x["files"]), False)) or "", geo)) or []
    store.d["pisma"][k] = {"src": src, "n": tries, "ai": out[0]}
    return bool(out[0]) or tries >= TRIES


def settle(store, geo) -> None:
    """Every place of every letter looked at again with its own name: an estate once stood on the street of the same name, 8 km away
    (30.12.2026). The answers are kept, so a build asks only about new names."""
    for k, p in store.d.get("pisma", {}).items():
        if p.get("ai") and not p["ai"].get("m") and (at := dopiski.PLACES.get(k.partition(" ")[2])):
            p["ai"]["m"] = [list(x) for x in at]
    for ai in [p.get("ai") or {} for p in store.d.get("pisma", {}).values()] + [x for p in store.d.get("czesci", {}).values() for x in p["ai"]]:
        if not ai.get("m"):
            continue
        new = []
        for lon, lat, name in ai["m"]:
            at = pytania.settled([lon, lat], name, geo)
            if at != [lon, lat]:
                log.info("rada: place %s: %s, not %s", name, at, [lon, lat])
            if at and at not in [o[:2] for o in new]:
                new.append([*at, name])
        ai["m"] = new


def silent(store, k: str, p: dict) -> list[tuple[str, list[str]]]:
    """Those who spoke at a point and have no sentence yet: [(name, speeches)]."""
    was = store.d.setdefault("mowy", {}).setdefault(k, {"src": {}, "ai": {}, "n": {}})
    out = []
    for n, texts in p["kto"].items():
        s, src = slug(n), mowy.source(texts)
        if not (was["src"].get(s) in (src, PAGE) and (s in was["ai"] or was["n"].get(s, 0) >= TRIES)):
            out.append((n, texts))
    return out


def keep_point(store, k: str, todo: list, got: tuple | None) -> bool:
    """Keeps the sentences of one point of a session. False: some still wait."""
    if got is None:
        return False
    for g in got[1]:
        log.info("rada: %s: left out: %s", k, g)
    was, done = store.d["mowy"][k], True
    for n, texts in todo:
        s, src = slug(n), mowy.source(texts)
        was["n"][s] = was["n"].get(s, 0) + 1 if was["src"].get(s) == src else 1
        was["src"][s] = src
        was["ai"].pop(s, None)
        if n in got[0]:
            was["ai"][s] = got[0][n]
        done &= n in got[0] or was["n"][s] >= TRIES
    return done


def summaries(store, ai, names: list[str], scan, meanwhile=None) -> int:
    """Writes those missing, of the newest letters and sessions first, each saved at once. meanwhile: what is done before the pages put
    off are read, if there are any. How many are left."""
    todo = []
    store.attempt("answers of other letters", lambda: pytania.strays(store))
    for name in names:
        for k, q in store.d.get("pytania", {}).get(name, {}).items():
            if q["a"] in store.d["articles"] and (src := letter_due(store, f"{name} {k}", q)):
                todo.append((store.d["articles"][q["a"]]["pub"] or q["d"], 1, f"{name} {k}", (q, src)))
        for s in speeches(store, name):
            todo += [(s["d"], 0, f"{name} {s['rom']} {p['ad']}", p) for p in s["p"] if silent(store, f"{name} {s['rom']} {p['ad']}", p)]
    todo.sort(key=lambda x: x[:3], reverse=True)
    geo, left, n, step = Geocoder(store.dir), 0, getattr(ai, "at_once", 1), Progress(log, "rada: letters and speeches", len(todo))

    def write(job):
        k, is_letter, x = job
        if not is_letter:
            return store.attempt(f"summary of {k}", lambda: mowy.write(ai, x["t"], silent(store, k, x)))
        art = store.d["articles"][x[0]["a"]]
        text = store.attempt(f"papers of {k}", lambda: written(store, art, read))
        if text is None:
            return None
        title = pytania.number(art["t"])[1]
        return store.attempt(f"summary of {k}", lambda: pytania.write(ai, title, text, bool(pytania.own(store, art["files"])[1]))) if len(text) > 200 else (None, ["a letter without text"])
    store.attempt("places of the letters", lambda: settle(store, geo))
    # The scans of the next letters are read first, together: one model reads pages, another writes, and changing them takes time
    # Handwritten pages go to a bigger model elsewhere, which can take an hour over one: last, so that nothing waits for them (30.12.2026)
    jobs, late = [(k, is_letter, x) for _, is_letter, k, x in todo], []

    def waves():
        store.hold = True
        for i in range(0, len(jobs), WAVE):
            yield jobs[i:i + WAVE]
        if late and meanwhile:
            meanwhile()
        store.hold = False
        for i in range(0, len(late), WAVE):
            yield late[i:i + WAVE]
    for wave in waves():
        if not ai.info_budget_left():
            left += len(wave)
            continue
        files = {f[0]: f for _, is_letter, x in wave if is_letter for f in store.d["articles"][x[0]["a"]]["files"] if f[2] in bip.TEXTS}
        read = {f[0]: got for f, got in side_by_side(n, files.values(), lambda f: store.attempt(f"scan {f[0]}", lambda: scan(store, ai, f, mixed=True)))}
        if store.hold:
            put_off = [j for j in wave if j[1] and store.late & {f[0] for f in store.d["articles"][j[2][0]["a"]]["files"]}]
            late += put_off
            wave = [j for j in wave if j not in put_off]
        asked = ((k, is_letter, x) for k, is_letter, x in wave)
        for (k, is_letter, x), got in side_by_side(n, asked, write):
            done = keep_letter(store, geo, k, *x, got) if is_letter else keep_point(store, k, silent(store, k, x), got)
            left += not done
            step(bool(done))
        store.save()
    step.end()
    return left


def recover(store, base: str, data: dict) -> None:
    """The cache was lost: the summaries on the live page are taken back."""
    pisma, said = store.d.setdefault("pisma", {}), store.d.setdefault("mowy", {})
    for s in dict.fromkeys(r["s"] for t in data["terms"] for r in t["R"] if r.get("kv")):
        try:
            d = http.get(f"{base.rstrip('/')}/jak-kto-glosowal/kontakt/{s}.json").json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("rada: %s: not taken back: %s", s, str(e)[:100])
            continue
        for term, x in d.items():
            for q in x["p"]:
                if q.get("cz"):  # one matter of a letter that holds several
                    parts = store.d.setdefault("czesci", {}).setdefault(f"{term} {pytania.key(q['n'], q['full'])}", {"src": PAGE, "n": 1, "got": bool(q["fa"]), "ai": []})["ai"]
                    if q["cz"] not in [p["cz"] for p in parts]:
                        parts.append({k: q[k] for k in ("cz", "t", "k", "q", "a", "w", "m")})
                        parts.sort(key=lambda p: p["cz"])
                elif q.get("q"):
                    pisma.setdefault(f"{term} {pytania.key(q['n'], q['full'])}", {"src": PAGE, "n": 1, "ai": {k: q[k] for k in ("t", "k", "q", "a", "w", "m")}})
            for ses in x["m"]:
                for p in ses["x"]:
                    if p.get("o"):
                        was = said.setdefault(f"{term} {ses['rom']} {p['ad']}", {"src": {}, "ai": {}, "n": {}})
                        was["src"].setdefault(s, PAGE)
                        was["ai"].setdefault(s, p["o"])
    try:
        sprawy.recover(store, http.get(f"{base.rstrip('/')}/sprawy/sprawy.json").json())
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("rada: the pages of matters: not taken back: %s", str(e)[:100])
    log.info("rada: %d letters and %d points of sessions taken back from the live page", len(pisma), len(said))


# ── the page's data ──────────────────────────────────────────────────────────────────────────────
def questions(store, name: str, people: dict[str, str], pages: dict[str, str] | None = None) -> dict[str, list[dict]]:
    """{address of a councillor's page: their letters, the newest first}. people: {name: address}. pages: {a letter: the address of its
    matter's page (sprawy.py)}. A letter cut into its matters is one row for each, numbered (cz)."""
    pages = pages or {}
    out: dict[str, list[dict]] = {}
    for k, q in store.d.get("pytania", {}).get(name, {}).items():
        x = store.d["articles"].get(q["a"])
        who = [people[n] for n in q["kto"] if n in people]
        if not x or not who or not x["files"]:
            continue
        n, title = pytania.number(x["t"])
        ai = (store.d.get("pisma", {}).get(f"{name} {k}") or {}).get("ai")
        sent, got = pytania.own(store, x["files"])
        if ai and not got and ai["w"]:  # summed up from an answer that belongs to another letter
            ai = {**ai, "a": "", "w": ""}
        if ai and got and not ai["w"]:  # the answer has come, the summary not yet
            ai = None
        day = next((d for f in sent if (d := store.d.get("odp_dni", {}).get(f"p{f[0]}"))), "")  # the letter's own, as on its matter's page
        one = {"n": n, "typ": pytania.kind(title), "d": day or x["pub"] or q["d"], "full": title, "l": x["link"], "fq": [f[0] for f in sent], "fa": [f[0] for f in got],
               **({**ai, **{f: pytania.mended(ai[f]) for f in ("t", "q", "a")}} if ai else {"t": pytania.plain(title), "k": (pytania.tematy.of(title, "") or [""])[0], "q": "", "a": "", "w": "", "m": []})}
        parts = (store.d.get("czesci", {}).get(f"{name} {k}") or {}).get("ai") if sprawy.BUNDLE.search(title) else None
        rows = [{**one, **p, "w": p["w"] if got else "", "a": p["a"] if got else "", "cz": i, **({"s": s} if (s := pages.get(f"{name} {k}#{i}")) else {})} for i, p in enumerate(parts, 1)] if parts else [{**one, **({"s": s} if (s := pages.get(f"{name} {k}")) else {})}]
        for s in who:
            out.setdefault(s, []).extend({**r, "r": [o for o in who if o != s]} for r in rows)
    for rows in out.values():
        rows.sort(key=lambda q: (q["d"], int(q["n"] or 0)), reverse=True)
    return out


ASKS = {"podatki": "podatki i opłaty", "budzet": "budżet", "drogi": "drogi, chodniki i autobusy", "plany": "plany zabudowy i budowy", "nieruch": "mieszkania i działki miasta", "szkoly": "szkoły i przedszkola",
        "pomoc": "pomoc i zdrowie", "odpady": "śmieci i zieleń", "kultura": "kulturę i sport", "rada": "sprawy osiedli"}
ASKED = 10  # letters, for "najczęściej pyta" to mean anything


def asks(rows: list[dict]) -> tuple[list[str], str]:
    """(the topics of most of a member's letters, a sentence on the first of them or ""): counted, not written by the model."""
    of = Counter(q["k"] for q in rows if q["k"])
    top = [k for k, n in of.most_common(2) if n > 1]
    clear = top and top[0] in ASKS and len(rows) >= ASKED and of.total() * 2 >= len(rows) and of[top[0]] >= .4 * of.total() and [*of.values()].count(of[top[0]]) == 1
    return top, f"Miasto najczęściej pyta o {ASKS[top[0]]}." if clear else ""


def public(store, data: dict, today: str = "9999-12-31") -> None:
    """Writes kontakt/, mowy/ and sprawy.json (the matters with a page of their own), and adds to every councillor in data: np, nm (how many letters, points of sessions), kv (the
    version of their file), okr, kom."""
    files: dict[str, dict] = {}
    whole: dict[str, dict] = {}
    pages = store.attempt("pages of matters", lambda: sprawy.public(store, [t["n"] for t in data["terms"]], {t["n"]: {r["n"]: r["s"] for r in t["R"]} for t in data["terms"]}, today), [])
    (store.dir / "sprawy.json").write_text(json.dumps(pages, ensure_ascii=False, separators=(",", ":")))
    links = sprawy.addresses(pages)
    for t in data["terms"]:
        raw = store.d["terms"][t["n"]]
        people = {r["n"]: r["s"] for r in t["R"]}
        asked = questions(store, t["n"], people, links)
        votes = {v["nr"]: i for i, v in enumerate(t["V"]) if v["nr"]}
        spoken: dict[str, list[dict]] = {}
        for s in speeches(store, t["n"]):
            of: dict[str, list[dict]] = {}
            for p in s["p"]:
                was = store.d.get("mowy", {}).get(f"{t['n']} {s['rom']} {p['ad']}") or {"ai": {}}
                v = next((votes[n] for n in p["nr"] if n in votes), None)
                for n, texts in p["kto"].items():
                    o = was["ai"].get(slug(n))
                    if n not in people or o == "" or o is None and n in p["prow"]:  # only presided over the session
                        continue
                    of.setdefault(slug(n), []).append({"ad": p["ad"], "t": p["t"], **({"v": v} if v is not None else {}), **({"o": o} if o else {})})
                    whole.setdefault(s["s"], {}).setdefault(slug(n), {})[str(p["ad"])] = texts
            for who, rows in of.items():
                spoken.setdefault(who, []).append({"rom": s["rom"], "s": s["s"], "d": s["d"], "bip": s["bip"], "x": rows})
        prof = {n: p["prof"] for n, p in raw["people"].items() if p.get("prof")}
        longer = okregi.same({k for p in prof.values() for k, _ in p["kom"]})
        for r in t["R"]:
            p, m = asked.get(r["s"], []), spoken.get(r["s"], [])
            if p or m:
                files.setdefault(r["s"], {})[t["n"]] = {"p": p, "m": m}
                r.update(np=sum(q.get("cz", 1) == 1 for q in p), nm=sum(len(s["x"]) for s in m))
                top, say = asks(p)
                r.update({"pk": top} if top else {})
                if say and "o" in r:
                    r["o"]["q"] = say
            if x := prof.get(r["n"]):
                r.update({"okr": x["okr"]} if x["okr"] else {}, **({"kom": [[longer.get(k, k), f] for k, f in x["kom"]]} if x["kom"] else {}))
    for folder, rows in (("kontakt", files), ("mowy", whole)):
        d = store.dir / folder
        d.mkdir(parents=True, exist_ok=True)
        for f in d.glob("*.json"):
            if f.stem not in rows:
                f.unlink()
        for k, x in rows.items():
            body = json.dumps(x, ensure_ascii=False, separators=(",", ":"))
            (d / f"{k}.json").write_text(body)
            if folder == "kontakt":
                for t in data["terms"]:
                    for r in t["R"]:
                        if r["s"] == k:
                            r["kv"] = hashlib.sha1(body.encode()).hexdigest()[:8]
