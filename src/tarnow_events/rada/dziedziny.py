"""What a club supported and rejected, category by category, from every resolution of the term and not only the divided ones
(owner, 30.12.2026: "each category covered"). The open model reads one category a request, as all of them together are more than
it takes. A club votes nearly as one, so a category is read once for all of it; of_person() then gives each member only what they
voted for themselves. Members of no club, or of one with no majority, are read each on their own. The texts about people
(osoba.py) are written from these notes."""

from __future__ import annotations

import re

from . import opis
from .lata import MOTIVE, majority, meant, turned
from .radar import TWIN
from .tematy import NAMES

VERSION = "1"
OTHER = "inne"
TOPICS = {**NAMES, OTHER: "Inne sprawy"}
MOST = 5  # points of a category
FEW, REST = 4, 8  # fewer points than this with so many votes in none of them: the rest is read once more
TOLD = 6  # resolutions named one by one to one who missed some of a point's votes
SAME = .8  # of the votes a point names, given its way
WAYS = {"za": "Z", "przeciw": "P", "wstrzymanie": "W"}
SAID = {"Z": "ZA", "P": "PRZECIW", "W": "WSTRZYMANIE SIĘ"}

PROMPT = """Przeczytaj wszystkie głosy {who} w Radzie Miejskiej w Tarnowie w jednej dziedzinie: {topic}. Zrób z nich notatki dla kogoś, kto opisze mieszkańcom, jak głosują radni.

- Wypisz do {most} najważniejszych spraw. Najważniejsze są te, które najwięcej zmieniają w życiu mieszkańców, a nie te, które najbardziej podzieliły radę.
- Pokaż pełny obraz: i to, co dało mieszkańcom korzyść, i to, co kosztowało. Uwzględnij też głosy przeciw i wstrzymania się, jeśli są.
- Podobne uchwały połącz w jeden punkt, np. dwanaście połączeń szkół i przedszkoli to jedna sprawa.
- Nazwij sprawę konkretnie: co, gdzie, dla kogo, po co. Nie pisz „zmiany w budżecie” ani „różne uchwały”, tylko co z nich wynika.
- Co znaczył głos, stoi po słowie „oznaczał”. Opieraj się na tym, nie na tytule: uchwała może sama być sprzeciwem albo odmową. Kto głosował przeciw uchwale „Sprzeciw wobec budowy”, ten nie sprzeciwił się budowie. Pisz wtedy: „przeciw uchwale, która sprzeciwiała się budowie”.
- Pisz tylko to, co jest w danych. Bez ocen, powodów i domysłów. Liczby cyframi i tylko te z danych.
- glos: „za”, „przeciw” albo „wstrzymanie”, tak jak w danych. W jednym punkcie tylko uchwały z takim samym głosem.
- dowody: numery uchwał, na których punkt stoi, wszystkie, które pasują.
- nazwa: 2 do 7 słów. opis: jedno zdanie, najwyżej 30 słów.

Uchwały ({n}):
{votes}"""
SCHEMA = {"type": "OBJECT", "properties": {"punkty": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "nazwa": {"type": "STRING"}, "opis": {"type": "STRING"}, "glos": {"type": "STRING", "enum": list(WAYS)}, "dowody": {"type": "ARRAY", "items": {"type": "INTEGER"}}},
    "required": ["nazwa", "opis", "glos", "dowody"]}}}, "required": ["punkty"]}


def groups(t: dict) -> list[tuple[str, str, list[int]]]:
    """[(key, how the model is told of it, places in the votes)]: the clubs with a majority, then everybody else alone."""
    out = []
    for k, c in enumerate(t["K"]):
        all_ = [i for i, r in enumerate(t["R"]) if r["k"] == k]
        if c["s"] != "bez-klubu" and sum(not t["R"][i].get("do") for i in all_) > 2:
            out.append((c["s"], f"klubu {c['n']}", all_))
        else:
            out += [(t["R"][i]["s"], "jednej osoby", [i]) for i in all_]
    return out


def group_of(t: dict, i: int) -> str:
    return next(key for key, _, who in groups(t) if i in who)


def votes_of(t: dict, topic: str, who: list[int]) -> list[tuple[int, str]]:
    """[(place in t["V"], the group's answer)] of a category. The plan that is voted together with its budget is left out."""
    return [(n, a) for n, v in enumerate(t["V"]) if v["u"] and not v.get("taj") and topic in (v["te"] or [OTHER]) and not TWIN.search(v["t"] + v["full"]) and (a := majority(v["g"], who))]


def line(k: int, v: dict, answer: str, most: int) -> str:
    ai = v.get("ai") or {}
    more = "".join(f" {h}: {ai[x][0]}" for x, h in (("plu", "Możliwa korzyść"), ("min", "Możliwy koszt")) if ai.get(x))
    return opis.clip(f"#{k} głos: {SAID[answer]}{'' if v['ok'] else ', uchwała odrzucona'} | {v['t']}.{meant(v, answer)} {ai.get('o', '')}{more}", most)


def checked(ans: dict, given: list[tuple[int, str]], t: dict, text: str) -> tuple[list[dict], list[str]]:
    """(points, what was left out): each stands on votes given its way, with no number the votes do not have."""
    known, out, gone = opis.numbers(text), [], []
    for x in ans.get("punkty") or []:
        name, said = (re.sub(r"\s+", " ", opis.latin(str(x.get(k) or ""))).strip() for k in ("nazwa", "opis"))
        way = WAYS.get(x.get("glos"))
        named = [given[n - 1] for n in dict.fromkeys(x.get("dowody") or []) if isinstance(n, int) and 0 < n <= len(given)]
        good = [n for n, a in named if a == way]
        bad = ("no votes" if not named else f"{len(good)} of {len(named)} given so" if len(good) < SAME * len(named) else opis.unknown(f"{name} {said}", known) or opis.foreign(f"{name} {said}")
               or (MOTIVE.search(said) and "a motive") or (opis.babble(f"{name}. {said}") and "babble") or (opis.english(f"{name} {said}") and "English") or (turned(f"{name} {said}", [(t["V"][n], a) for n, a in named]) and "turned round"))
        if bad or not name or not said:
            gone.append(f"{bad}: {name}")
        else:
            out.append({"t": name[0].upper() + name[1:].rstrip("."), "d": said[0].upper() + said[1:], "a": way, "v": good})
    return out[:MOST], gone


def write(ai, t: dict, topic: str, told: str, who: list[int]) -> tuple[list[dict], list[str]] | None:
    """(points, what was left out) of a category; None when no answer came. The model likes to stop early (one point of 37 votes on
    schools, 30.12.2026, without the twelve mergers): then the votes that are in no point are read on their own."""
    given = votes_of(t, topic, who)
    first = _ask(ai, t, topic, told, given)
    if not first:
        return None
    points, gone = first
    rest = [x for x in given if not any(x[0] in p["v"] for p in points)]
    if len(points) < FEW and len(rest) >= REST and (more := _ask(ai, t, topic, told, rest)):
        points, gone = [*points, *more[0]][:MOST], gone + more[1]
    return points, gone


def _ask(ai, t: dict, topic: str, told: str, given: list[tuple[int, str]]) -> tuple[list[dict], list[str]] | None:
    for most in (700, 420, 260, 170, 120):  # letters of a line: every vote stays
        text = "\n".join(line(k, t["V"][n], a, most) for k, (n, a) in enumerate(given, 1))
        prompt = PROMPT.format(who=told, topic=TOPICS[topic], most=MOST, n=len(given), votes=text)
        if opis.tokens(prompt) <= opis.ROOM:
            break
    ans = ai.ask_info(prompt, SCHEMA)
    return checked(ans, given, t, text) if ans else None


def only(t: dict, ns: list[int]) -> str:
    """Said in place of a point's own sentence to one who missed a part of its votes: it may be about just those (free buses in the
    summer, of one who was away then and had voted for free buses on election days, 30.12.2026)."""
    more = f"; i {len(ns) - TOLD} podobnych" if len(ns) > TOLD else ""
    return f"Ta osoba głosowała tu tylko nad: {'; '.join(t['V'][n]['t'].rstrip('.') for n in ns[:TOLD])}{more}"


def of_person(t: dict, i: int, notes: dict[str, list[dict]]) -> list[tuple[str, str, list[dict]]]:
    """[(topic, how this person voted in it, the points that are true of them)]: a point stays when they gave most of its votes,
    and gave them its way; of one they gave in part, only their own votes are told. Every category they voted in is there, with its count, points or none. A resolution has several topics, so
    a matter may be told in more than one of them: only the first is kept."""
    out, told = [], set()
    for topic, name in TOPICS.items():
        g = [v["g"][i] for v in t["V"] if v["u"] and not v.get("taj") and topic in (v["te"] or [OTHER]) and v["g"][i] in "ZPW"]
        if not g:
            continue
        mine = []
        for x in notes.get(topic, []):
            if len(told & set(x["v"])) * 2 >= len(x["v"]):
                continue
            said = [n for n in x["v"] if t["V"][n]["g"][i] in "ZPW"]
            same = [n for n in said if t["V"][n]["g"][i] == x["a"]]
            if said and len(said) * 2 >= len(x["v"]) and len(same) >= SAME * len(said):
                mine.append({**x, "v": same, "d": x["d"] if len(same) == len(x["v"]) else only(t, same)})
                told |= set(x["v"])
        out.append((topic, f"{name}: {len(g)} głosów, za {g.count('Z')}, przeciw {g.count('P')}, wstrzymanie się {g.count('W')}", mine))
    return out


def due(t: dict, topic: str, who: list[int]) -> str | None:
    """What a category's notes are made of: they are written anew when a vote is added to it."""
    given = votes_of(t, topic, who)
    return f"{VERSION} {len(given)} {max(t['S'][t['V'][n]['s']]['d'] for n, _ in given)}" if given else None
