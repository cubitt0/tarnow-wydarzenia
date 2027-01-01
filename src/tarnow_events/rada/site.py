"""Writes /jak-kto-glosowal/ from rada/dane.json: the front page, its parts (/radni/, /kluby/, /statystyki/, /pytania/, /sesje/, /radar/) and
a page of every councillor, club, session and vote, and of everyone who puts drafts forward (/projekty/), each with its text (web/rada.js draws them, and goes from one to another without loading). A councillor or club of
several terms has one page. An address once given stays: it is made of the session's number and day and the vote's title in
the minutes."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from html import escape
from pathlib import Path

from .. import nawigacja
from . import DIR, load, okregi, pytania, uwagi
from .protokol import MONTHS
from .tematy import NAMES, TOPICS

WEB = Path(__file__).parent.parent / "web"
ROOT = "jak-kto-glosowal"
COUNCIL = "Rada Miejska w Tarnowie"
ANSWERS = (("Z", "Za"), ("P", "Przeciw"), ("W", "Wstrzymanie się"), ("B", "Bez głosu"), ("N", "Nieobecność"))
LISTED = 60  # votes named in the text of a councillor's page
MAP_FROM = 10  # questions with a place: fewer make no map
MAP_TEXT = 200  # of them named in the text of the map's page


def _day(d: str) -> str:
    y, m, x = d.split("-")
    return f"{int(x)} {MONTHS[int(m) - 1]} {y}"


def _a(url: str, text: str) -> str:
    return f'<a href="{escape(url, quote=True)}">{escape(text)}</a>'


def _told(q: dict) -> str:
    """Where a letter can be read: on the page of its matter, else in the bulletin."""
    return f"/sprawy/{q['s']}/" if q.get("s") else q["l"]


def _ul(rows) -> str:
    return "<ul>" + "".join(f"<li>{r}</li>" for r in rows) + "</ul>" if (rows := list(rows)) else ""


def _short(text: str, most: int = 155) -> str:
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


def _result(v: dict) -> str:
    if v.get("taj"):
        return "wybór dokonany" if v["ok"] else "bez rozstrzygnięcia"
    return ("przyjęta" if v["ok"] else "odrzucona") if v["u"] else ("przyjęto" if v["ok"] else "odrzucono")


def _tally(v: dict) -> str:
    return "głosowanie tajne" if v.get("taj") else ", ".join(f"{name.lower()} {v['g'].count(c)}" for c, name in ANSWERS[:3])


def icons(js: str, page: str) -> str:
    """The symbols the page draws: ms("…"), the tables' last words, the choices between two."""
    names = set(re.findall(r'\bms\("([a-z_]+)"', js)) | set(re.findall(r'class="ms[^"]*"[^>]*>([a-z_]+)<', js + page))
    for call in re.findall(r"\bms\(([^()]*?)\)", js):
        names |= set(re.findall(r'[?:]\s*"([a-z_]+)"', call))
    names |= {w for w in re.findall(r'"([a-z]+(?:_[a-z]+)+|add|check|close|pause|remove|group|person|balance|category|block|gavel|description|draft|info|lock|lightbulb|groups|handshake|leaderboard|radar|forum|schedule|search|home)"', js)}
    names |= {"brightness_auto", "light_mode", "dark_mode"} | {i for _, _, i, _ in TOPICS}
    return ",".join(sorted(names))


# ── the text of each page ────────────────────────────────────────────────────────────────────────
def pages(data: dict, more=lambda slug: "", asked_city=()):
    """(address, title, description, text, day of the last change, how important) of every page. more: what the text of a councillor's page has
    beside the votes. asked_city: every question to the city (questions)."""
    terms, now = data["terms"], data["terms"][0]
    base = f"/{ROOT}/"
    session = lambda s: f"{base}sesje/{s['s']}/"  # noqa: E731
    vote = lambda t, v: f"{session(t['S'][v['s']])}{v['a']}/"  # noqa: E731
    person = lambda r: f"{base}radni/{r['s']}/"  # noqa: E731
    club = lambda k: f"{base}kluby/{k['s']}/"  # noqa: E731
    last = next((s.get("pub") or s["d"] for t in terms for s in t["S"]), now["od"])

    voted = [t for t in terms if t["S"]]
    seated = [t for t in terms if t["R"]]
    asked = next((t for t in terms if t["Q"]), None)
    counted = next((t for t in voted if len(t["S"]) > 2 and sum(v["u"] and not v.get("taj") for v in t["V"]) >= 20), None)  # as dosc() in rada.js
    heading = lambda t: f"<h2>Kadencja {escape(t['n'].replace('-', '–'))}</h2>"  # noqa: E731
    council = "".join(heading(t) + "".join(f"<h3>{_a(club(k), k['n'])}</h3>" + _ul(_a(person(r), r["n"]) for r in t["R"] if r["k"] == i) for i, k in enumerate(t["K"])) for t in seated)
    sessions = "".join(heading(t) + _ul(_a(session(s), f"Sesja nr {s['nr']}, {_day(s['d'])}") for s in t["S"]) for t in voted)

    parts = ["<h1>Jak kto głosował?</h1>", f"<p>{COUNCIL}: każda sesja, każde głosowanie i każdy radny.</p>"]
    for n in now["next"]:
        parts.append(f"<h2>Sesja nr {n['nr']}: {_day(n['d'])}</h2>" + _ul(escape(p["t"]) for p in n["p"]))
    parts.append(_ul(_a(f"{base}{path}/", name) for path, name, there in (("radni", "Radni", seated), ("kluby", "Kluby", seated), ("statystyki", "Radni w liczbach", counted), ("pytania", "Pytania radnych do miasta", asked_city),
                                                                       ("radar", "Radar polityczny", asked), ("sesje", "Wszystkie sesje", voted)) if there))
    if voted:
        t = voted[0]
        s = next((k for k in range(len(t["S"])) if any(v["s"] == k and v["u"] for v in t["V"])), 0)
        parts.append(f"<h2>Ostatnie wyniki: {_a(session(t['S'][s]), _day(t['S'][s]['d']))}</h2>" + _ul(f"{_a(vote(t, v), v['t'])}: {_result(v)}" for v in t["V"] if v["s"] == s and v["u"]))
    yield base, "Jak kto głosował? Rada Miejska w Tarnowie", "Jak głosują radni Tarnowa: każda sesja i każda uchwała prostymi słowami, wyniki imienne, frekwencja i kluby radnych.", "".join(parts), last, "0.8"

    if seated:
        t = seated[0]
        yield (f"{base}radni/", f"Radni Tarnowa: lista | {COUNCIL}", f"Wszyscy radni Rady Miejskiej w Tarnowie w kadencji {t['n'].replace('-', '–')}: zdjęcia, kluby i głosy każdej osoby.",
               f"<h1>Radni</h1>{council}", last, "0.7")
        yield (f"{base}kluby/", f"Kluby radnych | {COUNCIL}", _short("Kluby w Radzie Miejskiej w Tarnowie: kto do nich należy, jak często głosują razem i co zgłaszają. " + ", ".join(k["n"] for k in t["K"]) + "."),
               f"<h1>Kluby</h1>{council}", last, "0.6")
    if voted:
        yield f"{base}sesje/", f"Wszystkie sesje | {COUNCIL}", "Wszystkie sesje Rady Miejskiej w Tarnowie: daty, uchwały i wyniki głosowań imiennych.", f"<h1>Sesje</h1>{sessions}", last, "0.6"
    if counted:
        t = counted
        rows = [(r, [v["g"][i] for v in t["V"] if v["u"] and not v.get("taj")]) for i, r in enumerate(t["R"])]
        yield (f"{base}statystyki/", "Radni w liczbach: frekwencja i głosy | Rada Miejska w Tarnowie",
               "Frekwencja, głosy za i przeciw, zgodność z klubem, zgłoszone projekty i pytania do miasta: wszyscy radni Tarnowa w liczbach.",
               "<h1>Radni w liczbach</h1>" + _ul(f"{_a(person(r), r['n'])}: {sum(x in 'ZPWB' for x in g)} z {sum(x != '-' for x in g)} głosowań nad uchwałami" for r, g in rows), last, "0.6")
    if asked:
        q = [(asked["V"][x["v"]]) for x in asked["Q"]]
        yield (f"{base}radar/", f"Radar polityczny: kto głosuje tak jak Ty? | {COUNCIL}", f"Odpowiedz na {len(q)} pytań o uchwały, które podzieliły radnych Tarnowa, i zobacz, kto z rady głosuje najbliżej Ciebie.",
               "<h1>Radar polityczny</h1><p>Zdecyduj w sprawach, które podzieliły Radę Miejską w Tarnowie, i porównaj odpowiedzi z głosami radnych. Głos w radzie może mieć różne powody, dlatego sprawdź też program tej osoby i jej partii albo komitetu.</p>"
               + _ul(_a(vote(asked, v), v["ai"].get("py") or v["t"]) for v in q), last, "0.7")

    if asked_city:
        yield (f"{base}pytania/", "Pytania radnych do miasta: mapa i lista | Tarnów", "O co radni Tarnowa pytali miasto: na mapie Twojej okolicy albo na liście wszystkich pytań. Dziury, chodniki, oświetlenie, szkoły i odpowiedzi urzędu.",
               "<h1>O co radni pytają miasto?</h1><p>Radni wysyłają do miasta pytania i prośby na piśmie, a miasto musi odpowiedzieć.</p>"
               + _ul(f"{_a(_told(q), q['t'])} ({escape(', '.join([*(m[2] for m in q['m']), _day(q['d'])]))})" + escape(f": {q['q']} {q['a']}" if q["q"] else "") for q in asked_city[:MAP_TEXT]), last, "0.7")

    people: dict[str, list] = {}
    clubs: dict[str, list] = {}
    authors: dict[str, list] = {}
    for t in voted:
        for i, r in enumerate(t["R"]):
            people.setdefault(r["s"], []).append((t, i, r))
        for i, k in enumerate(t["K"]):
            clubs.setdefault(k["s"], []).append((t, i, k))
        for i, a in enumerate(t["I"]):
            authors.setdefault(a["s"], []).append((t, i, a))
    for terms_of in people.values():
        name, text = terms_of[0][2]["n"], []
        for t, i, r in terms_of:
            mine = [v for v in t["V"] if v["g"][i] != "-"]
            said = [v for v in mine if v["u"] and not v.get("taj")]
            k = t["K"][r["k"]]
            years = (f"<p>{escape(" ".join(r["o"][k] for k in ("o", "q") if r["o"].get(k)))}</p>" if r.get("o") else "") + "".join(f"<h3>Rok {y['y']} w głosach</h3>" + _ul(f"{escape(x['t'])}: {escape(x['d'])}" for g in ("po", "od", "wa") for x in y.get(g, [])) for y in r.get("lata", []) if y.keys() - {"y"})
            text.append(f"<h2>Kadencja {escape(t['n'].replace('-', '–'))}: {_a(club(k), k['n'])}</h2><p>Uchwały: " + ", ".join(f"{n.lower()} {sum(v['g'][i] == c for v in said)}" for c, n in ANSWERS) + ".</p>" + years
                        + _ul(f"{_a(vote(t, v), v['t'])}: {dict(ANSWERS).get(v['g'][i], 'głos tajny').lower()}" for v in [v for v in mine if v["u"]][:LISTED]))
        t, i, r = terms_of[0]
        who = r["f"] or f"{'' if r['k'] is None else t['K'][r['k']]['n']}"
        yield (person(r), f"{name}: jak głosuje w Radzie Miejskiej w Tarnowie", _short(f"{name} ({who}): głosy za i przeciw w każdej sprawie, frekwencja i zgłoszone projekty uchwał. {COUNCIL}."),
               f"<h1>{escape(name)}</h1><p>{escape(who)}</p>" + "".join(text) + more(r["s"]), last, "0.6")
    for terms_of in clubs.values():
        k = terms_of[0][2]
        text = "".join(f"<h2>Kadencja {escape(t['n'].replace('-', '–'))}</h2>" + _ul(_a(person(r), r["n"]) for r in t["R"] if r["k"] == i) for t, i, _ in terms_of)
        yield (club(k), f"{k['n']}: jak głosuje klub w Radzie Miejskiej w Tarnowie", _short(f"{k['n']} w Radzie Miejskiej w Tarnowie: członkowie, głosy za i przeciw, zgłoszone projekty uchwał."),
               f"<h1>{escape(k['n'])}</h1>{text}", last, "0.5")

    for terms_of in authors.values():
        a, text, n = terms_of[0][2], "", 0
        for t, i, _ in terms_of:
            theirs = [v for v in t["V"] if v["u"] and i in v.get("in", {}).get("w", [])]
            n += len(theirs)
            text += f"<h2>Kadencja {escape(t['n'].replace('-', '–'))}</h2>" + _ul(f"{_a(vote(t, v), v['t'])}: {_result(v)}" for v in theirs[:LISTED])
        role = f" ({a['f']})" if a.get("f") else ""
        yield (f"{base}projekty/{a['s']}/", f"{a['n']}: zgłoszone projekty uchwał | {COUNCIL}", _short(f"{a['n']}{role}: wszystkie projekty uchwał zgłoszone w Radzie Miejskiej w Tarnowie ({n}) i to, co zdecydowali radni."),
               f"<h1>{escape(a['n'])}: zgłoszone projekty</h1><p>{escape(a.get('f') or '')}</p>{text}", last, "0.5")

    for t in voted:
        of = [[] for _ in t["S"]]
        for v in t["V"]:
            of[v["s"]].append(v)
        for s, votes in zip(t["S"], of, strict=True):
            day, changed = _day(s["d"]), s.get("pub") or s["d"]
            main = [v["t"] for v in votes if v["u"]]
            yield (session(s), f"Sesja nr {s['nr']}, {day}: wyniki głosowań | {COUNCIL}", _short(f"Jak głosowali radni Tarnowa {day}: " + ("; ".join(main[:4]) if main else "przebieg sesji") + "."),
                   f"<h1>Sesja nr {s['nr']}: {day}</h1>" + _ul(f"{_a(vote(t, v), v['t'])}: {_result(v)}, {_tally(v)}" for v in votes), changed, "0.6")
            for v in votes:
                ai = v.get("ai") or {}
                text = f"<h1>{escape(v['t'])}</h1><p>{_a(session(s), f'Sesja nr {s["nr"]}, {day}')}. {escape(v['typ'])}{f' nr {escape(v["nr"])}' if v['nr'] else ''}: {_result(v)}, {_tally(v)}.</p>"
                if ai:
                    text += f"<p>{escape(ai['o'])}</p>" + _ul(escape(x) for x in ai.get("zm", []))
                if v["full"] != v["t"]:
                    text += f"<p>{escape(v['full'])}</p>"
                for c, n in ANSWERS:
                    if who := [_a(person(r), r["n"]) for r, g in zip(t["R"], v["g"], strict=True) if g == c]:
                        text += f"<h2>{n}: {len(who)}</h2><p>{', '.join(who)}</p>"
                text += _ul(_a(v["dok"][x]["l"], n) for x, n in (("u", "Uchwała"), ("p", "Projekt uchwały"), ("w", "Rozstrzygnięcie nadzorcze wojewody")) if x in v.get("dok", {}))
                yield (vote(t, v), f"{_short(v['t'], 70)} | Jak głosowali radni Tarnowa", _short(f"{ai.get('o') or v['t']} {day}: {_result(v)}, {_tally(v)}."), text, changed, "0.5" if v["u"] else "0.2")


def beside(folder: Path, data: dict, topics: dict[str, dict] | None = None):
    """more() of pages(): how they vote in each topic (topics), the district and the committees, the letters to the city with their answers, what was said at sessions."""
    def text(slug: str) -> str:
        r = next((r for t in data["terms"] for r in t["R"] if r["s"] == slug), {})
        out = "".join(f"<h3>{escape(NAMES[k])}</h3><p>{escape(x)}</p>" for x_ in (topics or {}).get(slug, {}).values() for k, x in x_.items())
        out = (f"<h2>Jak głosuje w każdym temacie</h2>{out}" if out else "") + (f"<h2>Okręg wyborczy nr {r['okr']}</h2>" if r.get("okr") else "") + (("<h2>Komisje</h2>" + _ul(escape(k + (f" ({f})" if f else "")) for k, f in r["kom"])) if r.get("kom") else "")
        try:
            terms = list(json.loads((folder / DIR / "kontakt" / f"{slug}.json").read_text()).values())
        except (OSError, ValueError):
            return out
        letters, said = [q for t in terms for q in t["p"]], [(s, x) for t in terms for s in t["m"] for x in s["x"] if x.get("o")]
        if letters:
            out += "<h2>Pytania do miasta</h2>" + _ul(f"{_a(_told(q), q['t'])} ({_day(q['d'])})" + escape(f": {q['q']} {q['a']}" if q["q"] else "") for q in letters[:LISTED])
        if said:
            out += "<h2>Wypowiedzi na sesjach</h2>" + _ul(f"{_day(s['d'])}, {escape(x['t'])}: {escape(x['o'])}" for s, x in said[:LISTED])
        return out
    return text


def questions(folder: Path, data: dict) -> list[dict]:
    """Every question to the city, the newest first, once each: r: those who asked it. More than half have no place (1.1.2027: 459 of 826)
    and stand only on the list. None at all while too few have one: the map is the page's first view."""
    out: dict[str, dict] = {}
    for slug in dict.fromkeys(r["s"] for t in data["terms"] for r in t["R"] if r.get("np")):
        try:
            terms = json.loads((folder / DIR / "kontakt" / f"{slug}.json").read_text())
        except (OSError, ValueError):
            continue
        for q in (q for t in terms.values() for q in t["p"]):
            one = out.setdefault(f"{q['l']}#{q.get('cz', '')}", {k: q[k] for k in ("t", "typ", "d", "l", "q", "a", "w", "m", "k", "s") if k in q} | {"w": q["w"] or ("b" if not q["fa"] else "i" if q["q"] else ""), "r": []})
            one["r"] += [s for s in (slug, *q["r"]) if s not in one["r"]]
    for q in out.values():
        q["m"] = pytania.exact(q["m"], q["t"], [q["q"]])
    rows = sorted(out.values(), key=lambda q: (q["d"], q["l"]), reverse=True)
    return rows if sum(bool(q["m"]) for q in rows) >= MAP_FROM else []


def answered(folder: Path) -> dict | None:
    """The city's newest answer that has a page of its own (strony_spraw.py), for the front page: {a: address, t: what came of it, d: day,
    r: its drawing, c: its colour}."""
    from .strony_spraw import BLUE, COLOURS, drawing
    try:
        rows = json.loads((folder / DIR / "sprawy.json").read_text())
    except (OSError, ValueError):
        return None
    x = max(((o["od"], x["a"], x) for x in rows for o in x["l"] if o["od"]), default=(None, None, None), key=lambda p: p[:2])[2]
    return {"a": x["a"], "t": x["g"], "d": max(o["od"] for o in x["l"]), "r": drawing(x), "c": COLOURS.get(x["r"], BLUE)} if x else None


# ── the files ────────────────────────────────────────────────────────────────────────────────────
def _shell(css: str, js: str, payload: str) -> str:
    ver = lambda t: hashlib.sha1(t.encode()).hexdigest()[:10]  # noqa: E731
    shell = nawigacja.fill((WEB / "rada.html").read_text(encoding="utf-8"))
    for key, value in {"ICONS": icons(js, shell), "CSS": f"/{ROOT}/strona.css?v={ver(css)}",
                       "JS": f"/{ROOT}/strona.js?v={ver(js)}", "DATA": f"/{ROOT}/dane.json?v={ver(payload)}"}.items():
        shell = shell.replace(f"__{key}__", value)
    return shell


def _page(shell: str, title: str, desc: str, url: str, text: str) -> str:
    for key, value in {"TITLE": title, "DESC": desc, "URL": url}.items():
        shell = shell.replace(f"__{key}__", escape(value, quote=True))
    return shell.replace("<!--TEXT-->", f'<div class="tk">{text}</div>', 1)


def write_pages(out: Path, base: str, folder: Path) -> list[tuple[str, str, str, str]]:
    """Every page and its files; returns their sitemap entries. folder: the city's part, with its cache. No data yet (the first
    build, a cache lost): one page that says so, for the links in the footers."""
    data = load(folder)
    if not data or not any(t["S"] for t in data["terms"]):
        data = None
    calendar = (WEB / "kalendarz.html").read_text(encoding="utf-8")
    css = re.search(r"<style>\n?(.*?)</style>", calendar, re.S)[1] + "".join((WEB / f).read_text(encoding="utf-8") for f in ("powstaje.css", "rada.css", "radny.css", "mapapytan.css", "radastrona.css", "radatematy.css"))
    js = (WEB / "rada.js").read_text(encoding="utf-8").replace("/*__MOTYW__*/", (WEB / "motyw.js").read_text(encoding="utf-8"), 1)
    js += (WEB / "radny.js").read_text(encoding="utf-8").replace("/*__SPRING__*/", re.search(r"const SPRING = \{.*?\n\};", calendar, re.S)[0], 1)
    js += (WEB / "mapapytan.js").read_text(encoding="utf-8")
    js += (WEB / "radastrona.js").read_text(encoding="utf-8")
    js += (WEB / "radatematy.js").read_text(encoding="utf-8")
    js = js.replace("/*__AI__*/{}", json.dumps(uwagi.NOTES, ensure_ascii=False), 1)
    districts = okregi.public(data) if data else {"kad": {}}
    outlines = json.dumps(districts, ensure_ascii=False, separators=(",", ":"))
    if districts["kad"]:
        data.update(ok=list(districts["kad"]), okv=hashlib.sha1(outlines.encode()).hexdigest()[:8])
    asked = questions(folder, data) if data else []
    # two files: the list needs both, the map only the questions with a place
    points, others = (json.dumps(rows, ensure_ascii=False, separators=(",", ":")) for rows in ([q for q in asked if q["m"]], [q for q in asked if not q["m"]]))
    if asked:
        data["mp"] = {"n": sum(bool(q["m"]) for q in asked), "r": sum(not q["m"] for q in asked), "v": hashlib.sha1((points + others).encode()).hexdigest()[:8]}
    if data and (newest := answered(folder)):
        data["odp"] = newest
    topics: dict[str, dict] = {}  # how each councillor votes in each topic: a file of its own, loaded when a reader wants it
    for t, r in [(t, r) for t in (data or {"terms": []})["terms"] for r in t["R"] if r.get("ot")]:
        topics.setdefault(r["s"], {})[t["n"]] = r.pop("ot")
    files = {s: json.dumps(x, ensure_ascii=False, separators=(",", ":")) for s, x in topics.items()}
    for t in data["terms"] if data else []:
        for r in t["R"]:
            if t["n"] in topics.get(r["s"], {}):
                r["tv"] = hashlib.sha1(files[r["s"]].encode()).hexdigest()[:8]
    payload = json.dumps(data or {"terms": []}, ensure_ascii=False, separators=(",", ":"))
    root = out / ROOT
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    for name, body in (("strona.css", css), ("strona.js", js), ("dane.json", payload), *([("okregi.json", outlines)] if districts["kad"] else []), *([("mapa-pytan.json", points), ("pytania.json", others)] if asked else [])):
        (root / name).write_text(body, encoding="utf-8")
    if not data:
        shell = _shell(css, js, "")
        (root / "index.html").write_text(_page(shell.replace("</title>", '</title>\n<meta name="robots" content="noindex">', 1).replace('classList.add("js")', 'classList.remove("js")', 1), "Jak kto głosował? Rada Miejska w Tarnowie",
                                               "Głosowania radnych Tarnowa.", f"{base.rstrip('/')}/{ROOT}/", "<h1>Jak kto głosował?</h1><p>Zbieramy wyniki głosowań. Zajrzyj tu jutro.</p>"), encoding="utf-8")
        return []
    pictures = {k["lg"] for t in data["terms"] for k in t["K"] if k.get("lg")} | {x["foto"] for t in data["terms"] for x in [*t["R"], *t["I"]] if x.get("foto")} | {n["m"] for t in data["terms"] for s in [*t["S"], *t["next"]] for n in s["nag"] if n.get("m")} | {data.get("ik", "")}
    (root / "foto").mkdir()
    for name in sorted(pictures - {""}):
        if (f := folder / DIR / "foto" / name).exists():
            shutil.copyfile(f, root / "foto" / name)
    for part in ("kontakt", "mowy"):  # loaded by a councillor's page (radny.js)
        if (folder / DIR / part).is_dir():
            shutil.copytree(folder / DIR / part, root / part)
    (root / "tematy").mkdir()
    for s, body in files.items():
        (root / "tematy" / f"{s}.json").write_text(body, encoding="utf-8")
    shell = _shell(css, js, payload)
    urls = []
    for path, title, desc, text, changed, weight in pages(data, beside(folder, data, topics), asked):
        url = base.rstrip("/") + path
        d = out / path.strip("/")
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(_page(shell, title, desc, url, text), encoding="utf-8")
        urls.append((url, changed, "weekly" if weight >= "0.6" else "monthly", weight))
    if asked:  # its address until 1.1.2027
        from .strony_spraw import moved
        (root / "mapa-pytan").mkdir()
        (root / "mapa-pytan" / "index.html").write_text(moved(f"{base.rstrip('/')}/{ROOT}/pytania/", "Pytania radnych do miasta"), encoding="utf-8")
    return urls


def tile(folder: Path, today: str) -> dict | None:
    """What the tile in Informacje says: {next: the announced session's day and hour, last: the last one with results}."""
    data = load(folder)
    if not data or not any(t["S"] for t in data["terms"]):
        return None
    ahead = next((n for n in data["terms"][0]["next"] if n["d"] >= today), None)
    last = next(s for t in data["terms"] for s in t["S"])
    return {"last": last["d"], **({"next": ahead["d"], **({"godz": ahead["godz"]} if ahead.get("godz") else {})} if ahead else {})}
