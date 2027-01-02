"""What councillors ask the city: their interpellations, inquiries and motions, with the city's answers, from the public bulletin.

The bulletin has a folder for every councillor; a letter signed by several stands in the folder of each, under the same number.
The model reads both letters and writes the question, the answer and what came of it; the code checks that every number and every
place it names is in the letters. A letter whose answer has come since is read anew."""

from __future__ import annotations

import json
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from .. import geo as geography
from . import bip, opis, tematy
from .protokol import fold, slug

log = logging.getLogger(__name__)

FOLDER = "314957"
VERSION = "1"
PAGE = "strona"  # a summary taken back from the live page
TRIES = 3
LOOK_FOR = 150  # days in which a letter without an answer is looked at again each time
ADDRESSES = Path(__file__).parent.parent / "web" / "wybory" / "adr" / "126301.json"
LINES = Path(__file__).parent.parent / "web" / "rada" / "ulice.json"  # scripts/ulice.py
CITY = geography.KNOWN_TOWNS["tarnow"]
WITHIN = 9.0  # km from the city's centre
SHORT = 450  # metres: a street longer than that has no one place to mark
FAR = 900  # metres from the middle of an estate: farther is not on it
CROSS = 160  # metres between the nearest houses of two streets that meet

# what came of it: key, name, icon, what it means (for the model and for the page's hint)
RESULTS = (
    ("z", "Zrobione", "task_alt", "miasto pisze, że już to zrobiło albo naprawiło, albo przekazało dokumenty, o które ktoś prosił"),
    ("p", "Zapowiedź", "hourglass_top", "miasto obiecuje, że to zrobi, albo podaje termin"),
    ("a", "Do analizy", "search", "miasto dopiero sprawdza, czeka na pieniądze, decyzję albo opinię i niczego nie obiecuje"),
    ("n", "Odmowa", "block", "miasto pisze, że tego nie zrobi albo nie może zrobić"),
    ("i", "Wyjaśnienie", "info", "odpowiedź tylko wyjaśnia albo podaje dane, bo pytanie nie było prośbą o zrobienie czegoś"),
)
KINDS = (("inter", "Interpelacja"), ("zap", "Zapytanie"), ("wnios", "Wniosek"), ("ponown", "Wniosek"))


def number(title: str) -> tuple[str, str]:
    """("757", "Interpelacja ws. przyszłości stadionu")."""
    m = re.match(r"\s*(\d+)\s*[a-z]?\s*[.)]?\s+(.*)", title, re.S)
    return (m[1].lstrip("0") or "0", " ".join(m[2].split())) if m else ("", " ".join(title.split()))


def key(n: str, title: str) -> str:
    """A letter's own name: the number alone was once given to two."""
    return f"{n} {slug(title)[:60]}"


def kind(title: str) -> str:
    f = fold(title)
    return next((n for k, n in KINDS if f.startswith(k)), "Pismo")


def plain(title: str) -> str:
    """The city's title until there is a better one: "Wniosek o zakup wentylatorów" → "O zakup wentylatorów"."""
    t = re.sub(r"^\w+(?: interpelacj\w| wnios\w+| zapytani\w)? (?:(?:ws|dot|dotycząc\w)\.? |w sprawie )", "W sprawie ", title, flags=re.I)
    t = re.sub(r"^(?:Wnios\w+|Zapytani\w|Interpelacj\w) (?=o |z )", "", t)
    return t[:1].upper() + t[1:]


# ── reading ──────────────────────────────────────────────────────────────────────────────────────
def folders() -> dict[str, list[str]]:
    """{a councillor's name: the folders with their letters}, of the term in office and of those since FIRST."""
    top = next((n for n in bip._nodes(FOLDER) if str(n["id"]) == FOLDER), {})
    out: dict[str, list[str]] = {}
    for c in top.get("children") or []:
        m = bip.TERM.search(c["name"])
        for x in ([c] if not m else (c.get("children") or []) if int(m[1]) >= bip.FIRST else []):
            out.setdefault(re.split(r"\s[-–(]", x["name"])[0].strip(), []).append(str(x["id"]))
    return out


def term_of(day: str, starts: list[tuple[str, str]]) -> str | None:
    """Whose council it was: the newest term begun by that day. starts: [(first day, term)], the newest first."""
    return next((n for d, n in starts if d <= day), None)


def read(store, names: list[str], today: str) -> None:
    """store.d["pytania"][term][key] = {a: the article, d: the day in the list, kto: [names]}. A list that did not come keeps
    what there was."""
    starts = [(f"{n[:4]}-01-01" if i == len(names) - 1 else store.d["terms"][n]["S"][-1]["d"], n) for i, n in enumerate(names) if i == len(names) - 1 or store.d["terms"][n].get("S")]
    kept = store.d.setdefault("pytania", {})
    listed: list[tuple[str, dict]] = []
    for who, ids in store.attempt("folders of questions", folders, {}).items():
        for i in ids:
            listed += [(who, a) for a in store.attempt(f"questions of {who}", lambda i=i: bip.articles(i), [])]
    if not listed:
        return
    was = {q["a"]: q for t in kept.values() for q in t.values()}
    store.fetch([a["id"] for _, a in listed])
    since = (date.fromisoformat(today) - timedelta(days=LOOK_FOR)).isoformat()
    look = []
    for _, a in listed:
        x = store.d["articles"].get(a["id"])
        old = was.get(a["id"])
        if x and old and (old["d"] != a["d"] or not own(store, x["files"])[1] and x["pub"] >= since):
            look.append(a["id"])
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda i: store.attempt(f"article {i}", lambda: store.article(i, again=True)), dict.fromkeys(look)))
    found: dict[str, dict] = {}
    for who, a in listed:
        x = store.d["articles"].get(a["id"])
        if not x or not (term := term_of(x["pub"] or a["d"], starts)):
            continue
        n, title = number(x["t"])
        q = found.setdefault(term, {}).setdefault(key(n, title), {"a": a["id"], "d": a["d"], "kto": []})
        if who not in q["kto"]:
            q["kto"].append(who)
        if len(x["files"]) > len(store.d["articles"][q["a"]]["files"]):  # of a joint letter's entries the fullest one
            q.update(a=a["id"], d=a["d"])
    for term, qs in found.items():
        if len(qs) < .9 * len(kept.get(term, {})):
            store.failed.append(f"questions of {term}: {len(qs)}, {len(kept[term])} before")
            continue
        for k, q in qs.items():  # a joint letter whose other folders did not come this time
            q["kto"] += [n for n in kept.get(term, {}).get(k, {}).get("kto", []) if n not in q["kto"]]
        kept[term] = {**kept.get(term, {}), **qs}
    log.info("rada: %d letters to the city, %d looked at again", sum(map(len, kept.values())), len(look))


def papers(files: list[list]) -> tuple[list[list], list[list]]:
    """(the letters, the answers) of an entry's files."""
    sent, got = [], []
    for f in files:
        (got if "odpow" in fold(f[1]) else sent).append(f)
    return sent, got


_OFFICE = re.compile(r"\bKRM\W{0,3}0003\.(\d+)\.20\d\d")
_ANY = re.compile(r"ponow|wnios|interp|zapyt|spraw|sesj|dotyc|ulic|miast|tarnow|radn")


def letters_named(answer: str) -> set[str]:
    """The letters an answer names by their numbers in the council's office (KRM.0003.652.2026)."""
    return {n.lstrip("0") for n in _OFFICE.findall(answer)}


def _about(title: str, answer: str) -> bool:
    """Does an answer speak of what a letter's title names? A third of its words is enough, and a title of one word tells too little."""
    words = {w[:5] for w in re.findall(r"[a-z]{5,}", fold(title)) if not _ANY.match(w)}
    have = {w[:5] for w in re.findall(r"[a-z]{5,}", fold(answer))}
    return len(words) < 2 or 3 * len(words & have) >= len(words)


def strays(store) -> None:
    """store.d["cudze"] = {an answer's file: the letter it belongs to}. The bulletin once had the answer about a handrail (652) under the
    letter about a crossing (651) as well, and 651 was summed up from it (2.1.2027). A file is another letter's only when that letter has
    the very same answer, the answer names that one's number and not this one's, and says nothing of what this letter's title names."""
    sizes: dict = {}
    for term, qs in store.d.get("pytania", {}).items():
        for k, q in qs.items():
            for f in papers((store.d["articles"].get(q["a"]) or {}).get("files") or [])[1]:
                if f[2] in bip.TEXTS:
                    sizes.setdefault((f[2], f[3]), []).append((f"{term} {k}", f))
    found = {}
    for same in sizes.values():
        if len({k for k, _ in same}) < 2:  # only then are the files worth reading
            continue
        texts = {f[0]: " ".join((store.attempt(f"text {f[0]}", lambda f=f: store.text(f[0], f[2])) or "").split()) for _, f in same}
        for k, f in same:
            title, n = k.split(" ", 2)[2].replace("-", " "), k.split(" ")[1]
            named = letters_named(texts[f[0]])
            of = next((o for o, g in same if o != k and texts[g[0]] == texts[f[0]] and o.split(" ")[1] in named), None)
            if of and n not in named and not _about(title, texts[f[0]]):
                found[str(f[0])] = of
    for f in found.keys() - store.d.get("cudze", {}).keys():
        log.info("rada: the answer %s is that of %s", f, found[f])
    store.d["cudze"] = found


def own(store, files: list[list]) -> tuple[list[list], list[list]]:
    """papers(), without the answers to other letters."""
    sent, got = papers(files)
    return sent, [f for f in got if str(f[0]) not in store.d.get("cudze", {})]


# ── the summary ──────────────────────────────────────────────────────────────────────────────────
FIELDS = """- tytul: o czym jest sprawa, do 60 znaków, bez słów „interpelacja”, „wniosek”, „zapytanie”, „w sprawie”. Z miejscem, jeśli dotyczy konkretnego miejsca. Na przykład „Dziury w ogrodzeniu szkoły przy Warzywnej”. Nazwy ulic odmieniaj: „Latarnie na ulicy Warzywnej”, nie „na ulicy Warzywna”.
- temat: jeden z: {topics}.
- pytanie: o co radny pyta albo o co prosi, jedno zdanie zakończone znakiem zapytania, do 150 znaków. Na przykład „Kiedy zostanie naprawione ogrodzenie?”.
- odpowiedz: co konkretnie odpowiedziało miasto, jedno albo dwa krótkie zdania, do 220 znaków. Najpierw to, co najważniejsze dla mieszkańca: czy to będzie, kiedy, za ile, a jeśli nie, dlaczego. {none}
- wynik: jedna litera:
{results}
- miejsca: do 3 konkretnych miejsc w Tarnowie, których dotyczy sprawa: nazwa (krótka, na przykład „Szkoła przy ul. Warzywnej 3”) i adres w mianowniku: „Warzywna 3”, skrzyżowanie „Hodowlana i Wyszyńskiego” albo sama ulica „Widok”. Gdy pismo nie podaje ulicy, w adresie wpisz nazwę miejsca. Pusta lista, gdy sprawa dotyczy całego miasta."""
RULES = """- Pisz tylko to, co jest w pismach. Nic nie zgaduj. Liczby, kwoty i daty dokładnie takie jak w piśmie.
- Nie oceniaj ani radnego, ani miasta. Bez urzędowych zwrotów i skrótów, których nikt nie zna.
- Daty podawaj z rokiem („do lipca 2026”), bo ktoś przeczyta to później."""
PRIVATE = "- Nie podawaj nazwisk mieszkańców ani innych osób prywatnych, ani ich adresów."
PROMPT = """Radny albo radna Tarnowa wysłali do miasta pismo, a miasto odpowiedziało. Streść to mieszkańcom prostym językiem, tak żeby zrozumiał je uczeń i senior.

Wypełnij pola:
""" + FIELDS + """

Zasady:
""" + RULES + """
- Gdy pismo ma wiele spraw, w tytule nazwij dwie albo trzy najważniejsze, a w pytaniu i odpowiedzi opisz najważniejszą i dodaj, ile jest pozostałych tylko wtedy, gdy są policzone w piśmie.
- Gdy pism jest kilka, liczy się ostatnia odpowiedź.
""" + PRIVATE + """

Tytuł w Biuletynie: „{title}”

{text}"""
NO_ANSWER = "Odpowiedzi jeszcze nie ma: zostaw to pole puste."
_S = {"type": "STRING"}
SCHEMA = {"type": "OBJECT", "properties": {"tytul": _S, "temat": {"type": "STRING", "enum": [k for k, *_ in tematy.TOPICS]}, "pytanie": _S, "odpowiedz": _S, "wynik": {"type": "STRING", "enum": [r[0] for r in RESULTS]},
          "miejsca": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"nazwa": _S, "adres": _S}, "required": ["nazwa", "adres"]}}},
          "required": ["tytul", "temat", "pytanie", "odpowiedz", "wynik", "miejsca"]}
TIMES = 3  # a text is asked for: the second time often mends one fault and leaves the other (letter 508, 1.1.2027)
REJECTED = "\n\nPoprzednia odpowiedź została odrzucona: {bad}. Popraw to."


_BARE = re.compile(r"\b[Cc]zy\s+(?:(?:nie|też|także|również|więc)\s+)?((?!\w*(?:ość|część|treść|sieć|pamięć|powieść|ćwierć)\b)\w{2,}ć|(?:po)?móc)(?!\w)")


# "Czy przy schodach zamontować poręcz?": the same, farther on. Not when something before it already has a person or opens a clause of its own
_LATER = re.compile(r"\b(?!\w*(?:ość|część|treść|sieć|pamięć|powieść|ćwierć|pięć|sześć|[wj]ięć|płeć|chęć|dość|choć|przejść|odpowiedź)\b)\w{2,}ć(?!\w)")
_PERSON = re.compile(r"(?i)\b(?:można|da(?:dzą)?|m[oó][gż]\w*|ma|mają|miał\w*|będ\w+|powin\w+|trzeba|należy|warto|wolno|mus\w+|zosta\w+|jest|są|był\w*|zaczn\w+|pozwal\w+|uda\w*|chc\w+|zamierza\w*|\w+uj[eą]|\w+on[oey]|"
                     r"żeby|aby|by|jak|jeśli|skoro|któr\w+|gdzie|kiedy|ile)\b")
# "Czy zajmie się przejściem…?": who will? Only the first question: after "Czy miasto naprawi…?" the next one may begin with "Czy wymieni…?"
_WHO = re.compile(r"(?i)^\W*czy\s+((?:zajmie|podejmie|naprawi|wykona|zamontuje|wprowadzi|wymieni|(?:wy|z)buduje|przeprowadzi|utworzy|stworzy|rozważy|dopuści|doświetli|ustawi|wyznaczy|zorganizuje|zapewni|wyremontuje|dokończy|"
                  r"przeanalizuje|sprawdzi|usunie|oczyści|załata|odnowi|postawi|posadzi|przywróci|wydłuży|zlikwiduje|uwzględni|zleci)(?:\s+się)?)(?!\w)")
_BODY = re.compile(r"(?i)\b(?:miasto|urząd|prezydent|zarząd|gmina|spółka|spółdzielnia|rada|straż|policja|mpk|zdik|mpec|dyrekcja|szkoła|ktoś)\b")


def bare(question: str) -> str:
    """"Czy uporządkować odcinek…": nobody asks a city so (1.1.2027). What is wrong, for the model; "" when nothing is."""
    full = "napisz pełne pytanie do miasta, z osobą, na przykład „Czy miasto naprawi…?”"
    if m := _BARE.search(question):
        return f"pytanie zaczyna się od „Czy {m[1]}”: {full}"
    parts = re.findall(r"[^?]+\?", question)
    for p in parts:
        if re.match(r"(?i)\W*czy\b", p) and (m := _LATER.search(p)) and not _PERSON.search(p[:m.start()]) and not _BODY.search(p[:m.start()]):
            return f"w pytaniu „Czy… {m[0]}” nie wiadomo, kto ma to zrobić: {full}"
    if parts and (m := _WHO.match(parts[0])) and not _BODY.search(parts[0]):
        return f"w pytaniu „Czy {m[1]}…” nie wiadomo, kto ma to zrobić: {full}"
    return ""


# "Nowy chodnik nie ma w budżecie": what there is none of stands in another case. {its first noun as it must not stand: the ending}
_THINGS = {**dict.fromkeys("remont chodnik parking projekt próg plac asfalt łącznik most mostek park".split(), "y"),
           **dict.fromkeys("budowa przebudowa rozbudowa wymiana inwestycja naprawa modernizacja nawierzchnia droga ścieżka kładka kanalizacja".split(), "a"),
           **dict.fromkeys("zadanie oświetlenie boisko przejście odwodnienie rondo".split(), "e")}
_NO_PLAN = re.compile(r"(?P<in>(?:^|[.,;:–]\s+)(?:(?:a|ale|bo|i|że|lecz|ponieważ)\s+)?(?:\w+[yiae]\s+)?(?P<of>" + "|".join(_THINGS) + r")\b[^.,;:–]{0,90}?)\s+nie ma (?P<where>w budżecie(?: miasta)?(?: na (?:20\d\d|ten|bieżący) rok)?)(?=\s*(?:[.,;:!]|$)|\s+(?:i|ale|na dzień)\b)", re.I)


# "z Spokojnej", "w wrześniu": before two consonants it is "ze" and "we" ("z szansą": sz is one; "z SP 10": said letter by letter)
_ZE = re.compile(r"(\bz|(?:^|(?<=[.?!] )|(?<=„))Z)(?= [SsŚśZzŹźŻż](?!z[aeiouyóąę])[bcćdfghjklłmnńprstwzżź])")
_WE = re.compile(r"\b([Ww])(?= [WwFf][bcćdfghjklłmnńprstwzżź])")


def mended(text: str) -> str:
    """Slips of the model that came back on several pages, put right where a page is made (2.1.2027)."""
    text = _WE.sub(r"\1e", _ZE.sub(r"\1e", text)).replace("nie zgoda na", "niezgoda na")
    return _NO_PLAN.sub(lambda m: f"{m['in']} nie jest ujęt{_THINGS[m['of'].lower()]} {m['where']}", text)


def asked(ask, check) -> tuple[dict | None, list[str]] | None:
    """A text written until check() finds nothing wrong, TIMES at most. ask(what was wrong so far): the model's answer; check(answer,
    awkward): (text or None, what is wrong). One with nothing but an awkward question is kept for when no better comes. None: no answer."""
    lost: list[str] = []
    spare = None
    for _ in range(TIMES):
        ans = ask(REJECTED.format(bad="; ".join(dict.fromkeys(lost))[:400]) if lost else "")
        if not ans:
            return (spare, lost) if spare else None
        out, bad = check(ans, False)
        lost += bad
        if out:
            return out, lost
        spare = check(ans, True)[0] or spare
    return spare, lost


def checked(ans: dict, text: str, answered: bool, awkward: bool = False) -> tuple[dict | None, list[str]]:
    """({t, k, q, a, w, m: [[name, address]]} or None, what is wrong or was left out). awkward: a question with nobody in it will do."""
    say = {k: " ".join(str(ans.get(k) or "").split()) for k in ("tytul", "pytanie", "odpowiedz")}
    say = {k: crossing(as_typed(x, text), text) for k, x in opis.latin(say).items()}
    bad, known = [], opis.numbers(text)
    if not answered:
        say["odpowiedz"] = ""
    for k, most in (("tytul", 95), ("pytanie", 230), ("odpowiedz", 330)):
        if not say[k] and (k != "odpowiedz" or answered):
            bad.append(f"puste pole {k}")
        elif len(say[k]) > most:
            bad.append(f"za długie pole {k}")
        if n := opis.unknown(say[k], known):
            bad.append(f"liczb {', '.join(n)} nie ma w pismach")
        if opis.foreign(say[k]):
            bad.append(f"obce litery w polu {k}")
    if say["pytanie"] and not say["pytanie"].endswith("?"):
        bad.append("pytanie nie kończy się znakiem zapytania")
    if not awkward and (why := bare(say["pytanie"])):
        bad.append(why)
    result = str(ans.get("wynik") or "") if answered else ""
    if answered and result not in {r[0] for r in RESULTS}:
        bad.append("nieznany wynik")
    if bad:
        return None, bad
    topic = ans.get("temat") if ans.get("temat") in tematy.NAMES else ""
    places = []
    for p in (ans.get("miejsca") or [])[:3]:
        name, where = (" ".join(str((p or {}).get(k) or "").split()) for k in ("nazwa", "adres"))
        if name and len(name) <= 70 and told(where or name, text):
            places.append([opis.latin(name), opis.latin(where or name)])
        elif name:
            bad.append(f"miejsca „{name[:50]}” nie ma w pismach")
    title = say["tytul"].rstrip(".")
    return {"t": title[:1].upper() + title[1:], "k": topic, "q": say["pytanie"], "a": say["odpowiedz"], "w": result, "m": places}, bad


def places(store, geo, ai: dict) -> None:
    """Puts the points of its places into a summary checked() let through; a place not found is left out."""
    found = [[*at, name] for name, where in ai["m"] if (at := store.attempt(f"place {where}", lambda where=where, name=name: settled(point(where, name, geo), name, geo)))]
    ai["m"] = [p for i, p in enumerate(found) if p[:2] not in [o[:2] for o in found[:i]]]


def told(where: str, text: str) -> bool:
    """Is every word of the place in the letters, in any case, and its house number?"""
    words = fold(text)
    have = {w[:max(4, len(w) - 3)] for w in re.findall(r"[a-z]{3,}", words)}
    stems = [w[:max(4, len(w) - 3)] for w in re.findall(r"[a-z]{4,}", fold(where))]
    return bool(stems) and all(any(h.startswith(s[:5]) for h in have) for s in stems) and all(re.search(rf"\b{n}\b", words) for n in re.findall(r"\d+", where))


def write(ai, title: str, text: str, answered: bool) -> tuple[dict | None, list[str]] | None:
    """None: no answer came."""
    ask = lambda t: PROMPT.format(topics=", ".join(f"{k} ({n})" for k, n, *_ in tematy.TOPICS), results="\n".join(f"  {k}: {why}" for k, _, _, why in RESULTS),  # noqa: E731
                                  none="" if answered else NO_ANSWER, title=title[:300], text=t)
    read_ = text
    for step in (opis.once, lambda t: opis.shorter(ai, title, t, opis.ROOM - 200 - opis.tokens(ask(""))), None, None):  # a letter with long papers attached is read in parts
        if opis.tokens(ask(read_)) <= opis.ROOM - 200:
            break
        read_ = step(read_) if step else opis.noted(ai, title, read_, opis.ROOM)
        if read_ is None:
            return None
    return asked(lambda wrong: ai.ask_info(ask(read_) + wrong, SCHEMA), lambda ans, awkward: checked(ans, f"{title}\n{text}", answered, awkward))


# ── the place on the map ─────────────────────────────────────────────────────────────────────────
def _metres(a, b) -> float:
    k = math.cos(math.radians(50)) * 111_320
    return math.hypot((a[0] - b[0]) * k, (a[1] - b[1]) * 111_320)


@lru_cache(1)
def _streets() -> dict[str, dict[str, tuple[float, float]]]:
    """{a street of the city: {house: (lon, lat)}}."""
    return {k.split("|")[1]: {n.upper(): (x[1], x[2]) for n, x in v.items()} for k, v in json.loads(ADDRESSES.read_text(encoding="utf-8")).items()}


# the endings of one name in its cases, without Polish letters, and what stands before some of them ("Górka", "Górce"; "Rynek", "Rynku")
_ENDS = {"", *"aeiyuo", *"ej iej ego iego emu iemu ym im ymi imi ych ich ie ia iu ii em iem om iom ow ami iami ach iach owi iowi".split(),
         *"ka ki ke ko ku ce kiem kami kach ek ga gi ge go gu dze giem eg ra re rze ry ro ru".split()}


def _stems(w: str) -> dict[str, str]:
    """{what may be left of a word without its ending: the ending}."""
    return {w[:i]: w[i:] for i in range(3, len(w) + 1) if w[i:] in _ENDS}


def _alike(a: str, b: str) -> bool:
    """One word in two cases: "hodowlana", "hodowlanej". Only the ending may differ: "Krzycka", a misread Krzyska, was taken for
    "Krzyża" and "Północna" for "Polna" (1.1.2027)."""
    same = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return a == b or same >= max(4, min(len(a), len(b)) - 2) and bool(_stems(a).keys() & _stems(b).keys())


def street(said: str) -> str | None:
    """The one street of the city meant by "Tuwima" or "Hodowlanej": every word of it, the last one the same."""
    estate = re.match(r"(?i)\s*(?:os\.|osiedl)", said)  # "Osiedle Nauczycielskie" is not Nauczycielska street, 8 km away
    said = re.sub(r"^\s*(?:(?:ul|al|os|pl)\.|ulic\w+|alej\w+|alei\b|osiedl\w+|plac\w*)\s*", "", said, flags=re.I)
    said = re.sub(r"\bDrodze\b", "Droga", said)  # "przy Czarnej Drodze": too far from "Droga" to be taken for it by its letters
    words = re.findall(r"[a-z0-9]+", fold(said))
    if not words:
        return None
    exact, near = [], []
    for name in _streets():
        have = re.findall(r"[a-z0-9]+", fold(name))
        if not have or estate and (have[0] != "osiedle" or len(have) < 2):
            continue
        if have[-1] == words[-1] and all(w in have for w in words):
            exact.append((len(have) - len(words), name))
        if abs(len(have[-1]) - len(words[-1])) <= 3 and _alike(have[-1], words[-1]) and all(any(_alike(w, h) for h in have) for w in words):
            near.append((len(have) - len(words), name))
    for hits in (exact, near):
        hits.sort()
        if hits and (len(hits) == 1 or hits[0][0] < hits[1][0]):
            return hits[0][1]
    return None


@lru_cache(1)
def _lines() -> dict[str, list]:
    return json.loads(LINES.read_text(encoding="utf-8"))


_LIST = re.compile(r"(?:\b[A-ZŁŚŻŹĆÓ][\w-]*\s+)*[A-ZŁŚŻŹĆÓ][\w-]*(?:(?:,\s*|\s+(?:i|oraz)\s+)(?:(?:ul|al)\.\s*)?[A-ZŁŚŻŹĆÓ][\w-]*(?:\s+[A-ZŁŚŻŹĆÓ][\w-]*)*)+")
_MEET = re.compile(r"(?i)\b(?:rond|skrzyżow|przejści|zbieg|sygnalizac|między)")


def _listed(title: str) -> list[str]:
    """The streets a title lists, "al. Jana Pawła II, Słonecznej i Lwowskiej": each of them must be a street."""
    for m in _LIST.finditer(title):
        parts = [re.sub(r"^(?:ul|al)\.\s*", "", p) for p in re.split(r",\s*|\s+(?:i|oraz)\s+", m[0])]
        got = [street(parts[0]) or street(parts[0].partition(" ")[2]), *map(street, parts[1:])]  # "Remont Długiej i Krótkiej"
        if all(s in _lines() for s in got):
            return list(dict.fromkeys(got))
    return []


_NAME = r"[A-ZŁŚŻŹĆÓ][\w-]*(?:\s+[A-ZŁŚŻŹĆÓ][\w-]*)*"
_CROSS = re.compile(rf"\b(?:[Ss]krzyżowani|[Zz]bieg|[Rr]ond)\w*\s+(?:ulic\w*\s+|ul\.\s*)?({_NAME}(?:(?:,\s*|\s+(?:i|oraz|z)\s+)(?:ulic\w*\s+|ul\.\s*)?{_NAME})+)")
MEET = 45  # metres between the lines of two streets that still meet: a roundabout, two carriageways


def _off(p, line) -> float:
    """Metres from a point to a line."""
    best, (kx, ky) = 1e9, (71500, 111320)
    for a, b in zip(line, line[1:], strict=False):
        dx, dy, x, y = (b[0] - a[0]) * kx, (b[1] - a[1]) * ky, (p[0] - a[0]) * kx, (p[1] - a[1]) * ky
        k = max(0, min(1, (x * dx + y * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, ((x - k * dx) ** 2 + (y - k * dy) ** 2) ** .5)
    return best


def meet(streets: list[str]) -> list[float] | None:
    """[lon, lat] where all these streets meet. None: they do not, or in two places far apart."""
    first, *others = (_lines()[s][1] for s in streets)
    found = []
    for line in first:
        for a, b in zip(line, line[1:], strict=False):
            n = max(1, round(_metres(a, b) / 5))
            for i in range(n + 1):
                p = [a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n]
                if (far := max(min(_off(p, o) for o in lines) for lines in others)) <= MEET:
                    found.append((far, p))
    if not found:
        return None
    least = min(f for f, _ in found)
    near = [p for f, p in found if f <= least + 5]
    at = [sum(p[k] for p in near) / len(near) for k in (0, 1)]
    return [round(at[0], 5), round(at[1], 5)] if all(_metres(p, at) <= 2 * MEET for p in near) else None


def crossroads(title: str, asked: list[str]) -> list | None:
    """[lon, lat, name] of the crossing a matter is about: named in its title or, when the title speaks of one, in the question."""
    if _MEET.search(title) or re.search(r"(?i)sygnalizac|przejści", title):
        for text in (title, *asked):
            for m in _CROSS.finditer(text):
                parts = [p for p in re.split(r",\s*|\s+(?:i|oraz|z)\s+", m[1])]
                parts = [re.sub(r"^(?:ulic\w*\s+|ul\.\s*)", "", p) for p in parts]
                got = [street(p) for p in parts]
                if all(s in _lines() for s in got) and len(set(got)) == len(got) and (at := meet(got)):
                    given = all(p == s or p == _lines()[s][0] or s.endswith(" " + p) and p[-1:] == "a" for p, s in zip(parts, got, strict=True))
                    return [*at, f"Skrzyżowanie{':' if given else ''} {', '.join(parts[:-1])} i {parts[-1]}"]
    return None


def exact(places: list[list], title: str = "", asked: list[str] = ()) -> list[list]:
    """A matter's places with every crossing where the streets do meet: a pin used to stand between their nearest houses, once 640 m away
    (1.1.2027). With no place at all: the crossing it is about."""
    out = []
    for lon, lat, name in places:
        parts = re.split(r",\s*|\s+i\s+", m[1]) if (m := re.match(r"(?i)skrzyżowanie:?\s+(?:ulic\s+|ul\.\s*)?(.+)", name)) else []
        got = [street(re.sub(r"^ul\.\s*", "", p)) for p in parts]
        at = meet(got) if len(got) > 1 and len(set(got)) == len(got) and all(s in _lines() for s in got) else None
        out.append([*(at or (lon, lat)), name])
    return out or [c for c in [crossroads(title, list(asked))] if c]


def whole(said: str, title: str = "") -> list | None:
    """[names, lines] of the street, or of the streets a title lists, a letter is about, for a street too long for one pin (1.1.2027: 89 of 228 pages had no map, half of
    them about a street named in the title). said: what it is about in a few words; title: where else its name may stand."""
    if (m := _ESTATE.search(title)) and fold(said)[:5] in fold(m[1]):  # an estate is never the street of its name
        return None
    for x in (said if said[:1].isupper() else "", *(m[0] for m in _NAMED.finditer(title))):
        if (one := street(x) or "") in _lines():
            names = listed if not _MEET.search(title) and one in (listed := _listed(title)) else [one]
            return [[_lines()[s][0] for s in names], [line for s in names for line in _lines()[s][1]]]
    return None


_NAMED = re.compile(r"\b(?:[Uu]l\.|[Uu]lic(?:a|y|ę|ą|ami|ach|om)?|[Aa]l\.|[Aa]lej[aiąęe]\w*)\s+((?:[A-ZŁŚŻŹĆ]\.\s*|(?:gen|ks|św|bp|dr|prof|płk|mjr|kpt)\.\s*)*[A-ZŁŚŻŹĆÓ][\w-]+(?:\s+[A-ZŁŚŻŹĆÓ][\w-]+)?)")
_ASKED = 4  # names on one page worth another look
NAME = """Na zdjęciu jest strona pisma w sprawie z Tarnowa. Nazwę ulicy przeczytano na niej jako „{said}”, ale takiej ulicy w Tarnowie nie ma. Znajdź to miejsce na stronie i przeczytaj nazwę jeszcze raz, litera po literze. Podobnie nazywają się w Tarnowie: {like}.

W polu nazwa przepisz samą nazwę tak, jak stoi w piśmie, w tym samym przypadku, bez słowa „ulica”. Gdy na stronie naprawdę jest inna nazwa niż te podobne, przepisz tę, która jest na stronie."""
NAME_SCHEMA = {"type": "OBJECT", "properties": {"nazwa": {"type": "STRING"}}, "required": ["nazwa"]}


def _apart(a: str, b: str) -> int:
    """How many letters must be changed to make one word of the other."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


_NEXT = re.compile(r"\s+(?:i|oraz|lub)\s+([A-ZŁŚŻŹĆÓ][\w-]{3,})")


def _unknown(text: str) -> list[str]:
    """The street names of a text that the city has not: "Krzyckiej", and the second of "ulic Przyjaznej i Żuławskiej"."""
    out: list[str] = []
    for m in _NAMED.finditer(text):
        whole = " ".join(m[1].split())
        said = [whole] if re.match(r"\w+\.", whole) else whole.split()[:1]
        if street(whole) or any(street(x) for x in whole.split()):
            said = []
        if after := _NEXT.match(text, m.end()):
            said += [after[1]] if not street(after[1]) else []
        for x in said:
            word = re.findall(r"[a-z0-9]+", fold(x))[-1]
            if x not in out and not any(_alike(word, h) for name in _streets() for h in re.findall(r"[a-z0-9]+", fold(name))):
                out.append(x)  # else a part of a name, or one that two streets bear
    return out


def _far(a: str, b: str) -> int:
    """How many letters apart two names are without their endings, as alike as their cases make them."""
    return min((_apart(s, t) for s, e in _stems(fold(a)).items() if len(s) > 3 for t, f in _stems(fold(b)).items() if len(t) > 3 and bool(e) == bool(f)), default=99)


def misread(text: str) -> list[tuple[str, list[str], str]]:
    """Street names the city has not, each with the streets most like it, and the one that is a single letter away when there is only
    one and it is such a name too, an adjective ("" else: "Kmicickiej" was Kmiecika, not Kmicica): a scan was likely misread. A name
    like no other is left."""
    out = []
    for said in _unknown(text):
        word = re.findall(r"[a-z0-9]+", fold(said))[-1]
        if len(word) < 5:
            continue
        lasts = [(name, x[-1]) for name in _streets() if (x := re.findall(r"[a-z0-9]+", fold(name))) and x[-1].isalpha()]
        far = sorted((_far(word, last), name) for name, last in lasts)
        near = [(n, name) for n, name in far if n <= (1 if len(word) < 9 else 2)]
        # Further ones too for the model to look for: "Warywskiej" was Warzywnej, not Waryńskiego (1.1.2027).
        like = near + [(n, name) for n, name in far if (n, name) not in near and n <= 4 and fold(name.split()[-1])[:3] == word[:3]]
        if like:
            one = near and near[0][0] == 1 and (len(near) == 1 or near[1][0] > 1) and re.fullmatch(r"\w+a", near[0][1]) and said.endswith("ej")
            out.append((said, [name for _, name in like[:4]], near[0][1] if one else ""))
    return out[:_ASKED]


def told_elsewhere(said: str, text: str, other: str) -> str:
    """The street that a letter's title or typed answer names where its scan was read as `said`, in the words of that text: "Kmiecika"
    for "Kmicickiej", "Mościckiego" for "Mostowskiej" (1.1.2027). "" when it names none like it, two as like, or the very same."""
    near: dict[str, tuple[int, str]] = {}
    here = re.findall(r"[a-z0-9]+", fold(text))
    for x in dict.fromkeys(re.findall(r"(?<!\w)[A-ZŁŚŻŹĆÓ][\w-]{3,}", other)):
        if x == said:
            return ""
        far = _far(said, x)
        if fold(x)[:1] != fold(said)[:1] or far > (len(said) - 1) // 2 or not (name := street(x)):
            continue
        if far > 2 and any(_alike(fold(x), h) for h in here):  # the scan names that street too: this is another one
            continue
        near[name] = min(near.get(name, (99, "")), (far, x))
    best = sorted(near.values())
    return best[0][1] if best and (len(best) == 1 or best[0][0] < best[1][0]) else ""


def _base(said: str) -> str:
    """A street's name as the map has it: "Krzyckiej" → "Krzycka"."""
    return re.sub(r"(?<=[kg])iej$|ej$", "a", said)


def _in_case(name: str, said: str) -> str:
    """A street's name in the case of the word it stands for: Krzyska for "Krzyckiej" is "Krzyskiej"."""
    if name.endswith("a") and " " not in name and re.search(r"ej$", said):
        return name[:-1] + ("iej" if name[-2] in "kg" else "ej")
    return name


def _on_map(said: str, geo) -> bool:
    """Is there such a street after all, with no house on it? Also when nobody answers: then nothing is changed."""
    hits = geo.named(_base(said))  # with "ulica" before it nothing is found
    word = re.findall(r"[a-z0-9]+", fold(_base(said)))[-1]
    return hits is None or any(h["k"] == "highway" and any(_alike(word, x) for x in re.findall(r"[a-z0-9]+", fold(h["n"]))) for h in hits)


def _halves(shot: bytes) -> list[tuple[str, bytes]]:
    """The page in two pictures, upper and lower, one reaching into the other: its letters are larger for the model."""
    import io

    from PIL import Image
    im, out = Image.open(io.BytesIO(shot)), []
    w, h = im.size
    for top, end in ((0, int(h * .55)), (int(h * .45), h)):
        f = io.BytesIO()
        im.crop((0, top, w, end)).save(f, "JPEG", quality=90)
        out.append(("image/jpeg", f.getvalue()))
    return out


def respelt(ai, shot: bytes, text: str, geo, other=lambda: "") -> str:
    """The text of a photographed page with the street names the city has not put right. other(): the letter's title and its typed
    papers; a street like it named there is the one meant. Else the scan is looked at once more; the model often reads the same again
    ("Krzyckiej" for Krzyskiej, 1.1.2027): then the one street a single letter away is meant, when there is only one."""
    unknown = [x for x in _unknown(text) if not _on_map(x, geo)]
    if not unknown:
        return text
    typed, near = other(), {said: (like, sure) for said, like, sure in misread(text)}
    for said in unknown:
        if name := told_elsewhere(said, text, typed):
            name = _in_case(name, said) if name == street(name) else name  # "Żurawia" → "Żurawiej"; Kmiecika is a surname in its case
        elif said not in near:
            continue
        else:
            like, sure = near[said]
            got = ai.ask_info(NAME.format(said=said, like=", ".join(like)), NAME_SCHEMA, _halves(shot), lambda a: False) or {}
            name = re.sub(r"^(?:ul\.|ulic\w+)\s*", "", " ".join(str(got.get("nazwa") or "").split())).strip(" .,„”\"")
            if not (name and street(name) in like):
                if not sure or street(name):  # it read another street that is there, not like this one: nobody knows
                    continue
                name = _in_case(sure, said)
        log.info("rada: a street read as %s is %s", said, name)
        text = re.sub(rf"(?<!\w){re.escape(said)}(?!\w)", name, text)
    return text


_AREA = re.compile(r"(?i)^\s*(os\.|osiedl\w*|park(?:u|iem)?\b|skwer\w*|plant(?:y|ach|ami)?\b|pl\.|plac(?:u|em)?\b(?!\s+(?:zabaw|parking|budow|przy|przed|za|między|manewr)))\s*(.+)")
_ESTATE = re.compile(r"\b((?:[Oo]s\.|[Oo]siedl\w*)\s+[A-ZĄĆĘŁŃÓŚŹŻ].*)")
_KIND = {"os": ("Osiedle", "place"), "park": ("Park", "leisure"), "skwer": ("Skwer", "leisure"), "plant": ("Planty", "leisure"), "pl": ("Plac", "")}  # what the map calls them; a square: by its name alone
_HOUSE = re.compile(r"\s+\d+\s*[a-zA-Z]?(?:\s*[-–/].*)?$")
_SMALL = {"im", "imienia", "gen", "generala", "ks", "ksiedza", "sw", "swietego", "ul", "nr", "w", "na", "przy", "tarnow", "tarnowie"}


def area(said: str, geo) -> list[float] | None:
    """The middle of an estate, a park or a square: only what the map has under that name and of that kind. []: it knows none.
    None: no answer now."""
    m = _AREA.match(said)
    rest = re.split(r"\s*[,(]|\s+(?:przy|między|pomiędzy|od|obok|koło|w|na)\s", m[2])[0].strip()
    rest = _HOUSE.sub("", rest)
    if fold(m[1]).startswith("os"):  # "na osiedlu Nauczycielskim", "osiedla Zielonego": the map knows "Nauczycielskie", "Zielone"
        rest = re.sub(r"^(\w{3,}?)(?:(?<=[sc]k)i(?:m|ego)|ym|ego)\b", lambda x: x[1] + ("ie" if x[1][-1] == "k" else "e"), rest)
    words = [w for w in re.findall(r"[a-z0-9]+", fold(rest)) if len(w) > 1 and w not in _SMALL]
    if not words:
        return []
    kind = next(k for k in _KIND if fold(m[1]).startswith(k))
    word, of = _KIND[kind]
    near = []
    for asked in (f"{word} {rest}", *([rest] if kind == "os" else [])):  # "osiedle Krzyż": the map has a district "Krzyż"
        if (hits := geo.named(asked)) is None:
            return None
        for h in hits:
            have = re.findall(r"[a-z0-9]+", fold(h["n"]))
            if geography.haversine_km(*h["at"], *CITY) > WITHIN or not all(any(w == x if asked == rest else _alike(w, x) for x in have) for w in words):
                continue  # without "osiedle" only the very name: "Koszyckie" is not the village Koszyce
            at = [round(x, 5) for x in h["at"][::-1]]
            if h["k"] == of:
                return at
            if have[0].startswith(kind):  # a square; a bus stop with the estate's own name stands on it
                near.append(at)
        if near:
            return near[0]
    return []


_NAME_WORD = re.compile(r"(?<!\w)[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{4,}(?!\w)")
_OF_AREA = re.compile(r"\b([Oo]s\.|[Oo]siedl\w*|[Pp]ark(?:u|iem)?|[Ss]kwer\w*|[Pp]lant(?:y|ach|ami)?|[Pp]l\.|[Pp]lac(?:u|em)?|[Rr]ond\w+)\s+[„\"]?([A-ZĄĆĘŁŃÓŚŹŻ][^\W\d_]{4,})")


def _marked(w: str, t: str) -> str:
    """A word with the Polish marks of the same name as it is typed: "Grąbówka" and "Grabówce" give "Grabówka". Its ending and its ó
    stay, they change with the case ("Kraków", "Krakowa"), and a mark goes only for a word typed with some other one: "Sosnina" was
    typed in haste."""
    n = min(len(w), len(t)) - 2
    if n < 4 or fold(w)[:n] != fold(t)[:n] or not _alike(fold(w), fold(t)):
        return w
    apart = [i for i in range(n) if w[i].lower() != t[i].lower() and fold(w[i]) != "o"]
    if not apart or any(fold(t[i]) == t[i].lower() for i in apart) and fold(t) == t.lower():
        return w
    return "".join(t[i] if i in apart else x for i, x in enumerate(w))


_CROSSING = re.compile(r"(?i:\b(?:zbieg|skrzyżowani|połączeni|styk)\w*)\s+(?:(?:ul\.|ulic\w*)\s+)?(?:[A-ZĄĆĘŁŃÓŚŹŻ][\w.]*\s+){0,3}z\s+(?:(?:ul\.|ulicą)\s+)?([A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{3,}a)(?!\w|\s+[A-ZĄĆĘŁŃÓŚŹŻ])")


def crossing(text: str, typed: str) -> str:
    """"do zbiegu z Hodowlana" → "z Hodowlaną", when the letter has the word so (1.1.2027). "z Wilsona" is a surname's own case; a name of two
    words ("Czarna Droga") is left."""
    return _CROSSING.sub(lambda m: m[0][:-1] + "ą" if re.search(rf"(?<!\w){m[1][:-1]}ą(?!\w)", typed) else m[0], text)


def as_typed(text: str, typed: str, geo=None) -> str:
    """A scan's text with the names its model misspelt written as the letter's title and the typed papers have them: "Grąbówka" for
    Grabówka (1.1.2027), where only the Polish marks differ; and, asked of the map (geo), an estate, a park or a square the city has
    not, a letter or two from the one that is typed after such a word. What is typed in both ways, or in neither, is left."""
    have = dict.fromkeys(_NAME_WORD.findall(typed))

    def marks(m: re.Match) -> str:
        ways = {_marked(m[0], t) for t in have if fold(t)[:4] == fold(m[0])[:4] and _alike(fold(t), fold(m[0]))}
        return ways.pop() if len(ways) == 1 else m[0]

    text = _NAME_WORD.sub(marks, text)
    if not geo:
        return text
    areas = dict.fromkeys(m[2] for m in _OF_AREA.finditer(typed))
    for kind, said in dict.fromkeys(m.groups() for m in _OF_AREA.finditer(text)):
        if any(_alike(fold(said), fold(t)) for t in have) or street(said):
            continue
        near = sorted((far, t) for t in areas if fold(t)[:1] == fold(said)[:1] and (far := _far(said, t)) <= (1 if len(said) < 9 else 2))
        if len(near) == 1 and (not _AREA.match(f"{kind} {said}") or area(f"{kind} {said}", geo) == []):
            t = near[0][1]
            log.info("rada: a name read as %s is %s", said, t)
            text = re.sub(rf"(?<!\w){re.escape(said)}(?!\w)", t, text)
    return text


_CAPS = r"[A-ZĄĆĘŁŃÓŚŹŻ][\w-]*"
_ROAD = rf"(?:(?:gen|ks|św|bp|dr|prof|płk|mjr|kpt|[A-ZŁŚ])\.\s*)*{_CAPS}(?:\s+(?:i\s+)?{_CAPS}){{0,3}}"
_END = rf"(?:(?:skrzyżowani\w+|zbiegu|połączenia)\s+(?:z|ze)\s+)?(?:(?:ul\.|ulic\w*|al\.|alei|aleją)\s+)?((?:[Rr]onda\s+)?{_ROAD})"
_STRETCH = re.compile(rf"(?:\b(?:ul\.|[Uu]lic\w+|al\.|[Aa]lei)\s+)({_ROAD})[^.;:?!]{{0,40}}?\s*,?\s*(?:\bod\s+{_END}\s+do\s+{_END}|\bmiędzy\s+{_END}\s+(?:a|i)\s+{_END})")
NEAR_END = 250  # metres from a roundabout to the nearest house of the street that leaves it


def stretch(text: str, geo) -> list[list]:
    """Both ends of the stretch of a street a letter is about, [[lon, lat, name]]: "ul. Mościckiego od Ronda Żołnierzy Wyklętych do
    zbiegu z ul. Hodowlaną". [] unless the letter names one stretch and each of its ends is found."""
    found: dict[tuple, list[list]] = {}
    for m in _STRETCH.finditer(" ".join(re.sub(r"\s+w\s+Tarnowie\b", "", text).split())):
        road, ends = street(m[1]), [x for x in m.groups()[1:] if x]
        if not road:
            continue
        out = []
        for end in ends:
            if re.match(r"(?i)ronda\s", end):
                name = "Rondo " + end.split(None, 1)[1]
                hits = [h for h in geo.named(name) or [] if fold(h["n"]) == fold(name)]
                at = [round(hits[0]["at"][1], 5), round(hits[0]["at"][0], 5)] if hits else None
                if at and min(_metres(at, h) for h in _streets()[road].values()) > NEAR_END:
                    at = None
            else:
                other = street(end)
                at = point(f"{road} i {other}", "") if other and other != road else None
                name = f"Skrzyżowanie: {road} i {other}"
            if at:
                out.append([*at, name])
        found[(road, *(x[2] for x in out))] = out
    ways = list(found.values())
    return ways[0] if len(ways) == 1 and len(ways[0]) == 2 and ways[0][0][:2] != ways[0][1][:2] else []


def settled(at: list[float] | None, name: str, geo) -> list[float] | None:
    """A point looked at again with the place's own name: an estate, a park or a square is where the map has it, and a thing
    "na osiedlu X" is not far from it."""
    if _AREA.match(name):
        got = area(name, geo)
        if got is None or at and _HOUSE.search(name) and (not got or _metres(at, got) <= FAR):  # "Osiedle Zielone 5": the house itself
            return at
        return got or None
    if at and (m := _ESTATE.search(name)) and (got := area(m[1], geo)) and _metres(at, got) > FAR:
        return got
    return at


def point(where: str, name: str, geo=None) -> list[float] | None:
    """[lon, lat] of a place: a house, the crossing of two streets, a short street, else what the map knows under its name.
    None when it is not sure: no mark is better than a wrong one."""
    where = re.sub(r",?\s*(?:\d\d-\d{3}\s*)?Tarn[oó]w\w*$", "", where).strip()
    if m := re.fullmatch(r"(.*?[^\W\d].*?)\s+(\d+\s*[a-zA-Z]?)(?:\s*[-–/,].*)?", where):
        if (s := street(m[1])) and (at := _streets()[s].get(re.sub(r"\s", "", m[2]).upper())):
            return list(at)
    if len(two := [s for s in map(street, re.split(r"\s+i\s+|\s*[/–]\s*|\s*,\s*|\s+z\s+(?:ul\.)?", where)) if s]) == 2 and two[0] != two[1]:
        if all(s in _lines() for s in two) and (at := meet(two)):
            return at
        a, b = min(((a, b) for a in _streets()[two[0]].values() for b in _streets()[two[1]].values()), key=lambda ab: _metres(*ab))
        if _metres(a, b) <= CROSS:
            return [round((a[0] + b[0]) / 2, 5), round((a[1] + b[1]) / 2, 5)]
        return None
    if geo and (said := next((x for x in (name, where) if _AREA.match(x)), None)):
        return area(said, geo) or None
    if s := street(where):
        houses = list(_streets()[s].values())
        mid = [sum(p[k] for p in houses) / len(houses) for k in (0, 1)]
        best = min(houses, key=lambda p: _metres(p, mid))
        return list(best) if max(_metres(p, best) for p in houses) <= SHORT else None
    known = geography.known_place(where) or geography.known_place(name)
    at = known[0] if known else geo.query(f"{where}, Tarnów") if geo and len(where) > 5 and not re.search(r"\b(?:ul|al)\.|ulic", where) else None
    if not at or geography.haversine_km(*at, *CITY) > WITHIN or geography.haversine_km(*at, *CITY) < .02:  # the city itself: not found
        return None
    return [round(at[1], 5), round(at[0], 5)]
