"""What a councillor's page has beside the votes: their questions to the city (pytania.py), their speeches (mowy.py), their
electoral district and committees (okregi.py). Read, summed up and written into files of their own, one a councillor
(kontakt/<name>.json) and one a session with the whole speeches (mowy/<session>.json): a visitor loads them only when a part
that needs them is opened."""

from __future__ import annotations

import hashlib
import json
import logging

import httpx

from .. import http
from ..geo import Geocoder
from . import bip, mowy, okregi, pytania
from .protokol import slug

log = logging.getLogger(__name__)

PAGE = pytania.PAGE
TRIES = 3
SAY_EVERY = 10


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
def letter_due(store, k: str, q: dict) -> str | None:
    """The files a summary still to be written is of."""
    files = store.d["articles"][q["a"]]["files"]
    src = f"{pytania.VERSION}:" + ",".join(str(f[0]) for f in files)
    was = store.d.setdefault("pisma", {}).get(k)
    if not files or was and (was["src"] == src and (was["ai"] or was["n"] >= TRIES) or was["src"] == PAGE and bool(was["ai"]["w"]) == bool(pytania.papers(files)[1])):
        return None
    return src


def letter(store, ai, geo, scan, k: str, q: dict, src: str) -> bool:
    """Writes the summary of one letter. False: it still waits."""
    x = store.d["articles"][q["a"]]
    sent, got = pytania.papers(x["files"])
    parts = []
    for head, files in (("PISMO DO MIASTA", sent), ("ODPOWIEDŹ MIASTA", got)):
        for n, f in enumerate(files, 1):
            if f[2] not in bip.TEXTS:
                continue
            if len((store.text(f[0], f[2])).strip()) < 40 and scan(store, ai, f) is None:
                return False
            if t := store.text(f[0], f[2]).strip():
                parts.append(f"=== {head}{f' {n}' if len(files) > 1 else ''}: {f[1]} ===\n{t}")
    text = "\n\n".join(parts)
    n, title = pytania.number(x["t"])
    out = pytania.write(ai, title, text, bool(got)) if len(text) > 200 else (None, ["a letter without text"])
    if out is None:
        return False
    for g in out[1]:
        log.info("rada: question %s: %s", n, g)
    was = store.d["pisma"].get(k) or {}
    tries = was.get("n", 0) + 1 if was.get("src") == src else 1
    if out[0]:
        places = [[*at, name] for name, where in out[0]["m"] if (at := store.attempt(f"place {where}", lambda where=where, name=name: pytania.point(where, name, geo)))]
        out[0]["m"] = [p for i, p in enumerate(places) if p[:2] not in [o[:2] for o in places[:i]]]
    store.d["pisma"][k] = {"src": src, "n": tries, "ai": out[0]}
    return bool(out[0]) or tries >= TRIES


def silent(store, k: str, p: dict) -> list[tuple[str, list[str]]]:
    """Those who spoke at a point and have no sentence yet: [(name, speeches)]."""
    was = store.d.setdefault("mowy", {}).setdefault(k, {"src": {}, "ai": {}, "n": {}})
    out = []
    for n, texts in p["kto"].items():
        s, src = slug(n), mowy.source(texts)
        if not (was["src"].get(s) in (src, PAGE) and (s in was["ai"] or was["n"].get(s, 0) >= TRIES)):
            out.append((n, texts))
    return out


def point(store, ai, k: str, p: dict) -> bool:
    """The sentences of one point of a session. False: some still wait."""
    todo = silent(store, k, p)
    got = mowy.write(ai, p["t"], todo)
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


def summaries(store, ai, names: list[str], scan) -> int:
    """Writes those missing, of the newest letters and sessions first, each saved at once. How many are left."""
    todo = []
    for name in names:
        for k, q in store.d.get("pytania", {}).get(name, {}).items():
            if q["a"] in store.d["articles"] and (src := letter_due(store, f"{name} {k}", q)):
                todo.append((store.d["articles"][q["a"]]["pub"] or q["d"], 1, f"{name} {k}", (q, src)))
        for s in speeches(store, name):
            todo += [(s["d"], 0, f"{name} {s['rom']} {p['ad']}", p) for p in s["p"] if silent(store, f"{name} {s['rom']} {p['ad']}", p)]
    todo.sort(key=lambda x: x[:3], reverse=True)
    geo, left, made = Geocoder(store.dir), 0, 0
    for _, is_letter, k, x in todo:
        if not ai.info_budget_left():
            left += 1
            continue
        done = store.attempt(f"summary of {k}", (lambda k=k, x=x: letter(store, ai, geo, scan, k, *x)) if is_letter else (lambda k=k, x=x: point(store, ai, k, x)), False)
        left += not done
        made += bool(done)
        store.save()
        if made and made % SAY_EVERY == 0:
            log.info("rada: %d letters and points of sessions summed up", made)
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
                if q.get("q"):
                    pisma.setdefault(f"{term} {pytania.key(q['n'], q['full'])}", {"src": PAGE, "n": 1, "ai": {k: q[k] for k in ("t", "k", "q", "a", "w", "m")}})
            for ses in x["m"]:
                for p in ses["x"]:
                    if p.get("o"):
                        was = said.setdefault(f"{term} {ses['rom']} {p['ad']}", {"src": {}, "ai": {}, "n": {}})
                        was["src"].setdefault(s, PAGE)
                        was["ai"].setdefault(s, p["o"])
    log.info("rada: %d letters and %d points of sessions taken back from the live page", len(pisma), len(said))


# ── the page's data ──────────────────────────────────────────────────────────────────────────────
def questions(store, name: str, people: dict[str, str]) -> dict[str, list[dict]]:
    """{address of a councillor's page: their letters, the newest first}. people: {name: address}."""
    out: dict[str, list[dict]] = {}
    for k, q in store.d.get("pytania", {}).get(name, {}).items():
        x = store.d["articles"].get(q["a"])
        who = [people[n] for n in q["kto"] if n in people]
        if not x or not who or not x["files"]:
            continue
        n, title = pytania.number(x["t"])
        ai = (store.d.get("pisma", {}).get(f"{name} {k}") or {}).get("ai")
        sent, got = pytania.papers(x["files"])
        if ai and got and not ai["w"]:  # the answer has come, the summary not yet
            ai = None
        one = {"n": n, "typ": pytania.kind(title), "d": x["pub"] or q["d"], "full": title, "l": x["link"], "fq": [f[0] for f in sent], "fa": [f[0] for f in got],
               **(ai or {"t": pytania.plain(title), "k": (pytania.tematy.of(title, "") or [""])[0], "q": "", "a": "", "w": "", "m": []})}
        for s in who:
            out.setdefault(s, []).append({**one, "r": [o for o in who if o != s]})
    for rows in out.values():
        rows.sort(key=lambda q: (q["d"], int(q["n"] or 0)), reverse=True)
    return out


def public(store, data: dict) -> None:
    """Writes kontakt/ and mowy/, and adds to every councillor in data: np, nm (how many letters, points of sessions), kv (the
    version of their file), okr, kom."""
    files: dict[str, dict] = {}
    whole: dict[str, dict] = {}
    for t in data["terms"]:
        raw = store.d["terms"][t["n"]]
        people = {r["n"]: r["s"] for r in t["R"]}
        asked = questions(store, t["n"], people)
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
                r.update(np=len(p), nm=sum(len(s["x"]) for s in m))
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
