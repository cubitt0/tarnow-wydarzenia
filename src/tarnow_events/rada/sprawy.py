"""A matter: every letter of the councillors about one thing, with the city's answers, told as a short talk on a page of its own
(/sprawy/<day of the first question>/<words>/, strony_spraw.py).

A letter with a short summary (kontakt.py) is first put beside the earlier ones it may belong to, and the model says whether it does.
Then the whole matter is written. A page is made only when the city has answered at least once. A letter with everything a councillor
said at a session ("Wnioski z … sesji") holds several matters: it is cut into them, and each goes the same way, after all the others.
Only our own model writes here (ai.ask_ours)."""

from __future__ import annotations

import io
import logging
import re
from collections import Counter
from datetime import date

from ..geo import Geocoder
from ..own import side_by_side
from ..progress import Progress
from . import bip, dopiski, opis, pytania
from .protokol import MONTHS, fold, slug

log = logging.getLogger(__name__)

VERSION, LINK_VERSION, SPLIT_VERSION = "1", "1", "1"
PAGE = pytania.PAGE
TRIES = 3
WAVE = 9
MOST = 6  # letters in one matter
BESIDE = 6  # earlier matters one letter is put beside
LATE = 60  # days from the letter's own day to the bulletin
NEAR = 150  # metres between the places of two letters worth comparing
COMMON = 20  # a word in more letters than that says nothing about the matter
BUNDLE = re.compile(r"(?i)^\s*wnios\w+\s+z\s+.*\bsesji\b")

# the drawing of the page: web/miejsca/rodzaj/<name>.svg
PICTURES = ("przejscie", "urzad", "woda", "chodnik", "smieci", "latarnia", "przystanek", "parking", "plac-zabaw", "rower", "ulica", "osiedle", "zwierzeta", "park", "sport", "szkola", "rynek", "dom-kultury", "biblioteka",
            "muzeum", "kosciol", "miasto")

PROMPT = """Radni Tarnowa pisali do miasta w jednej sprawie, a miasto odpowiadało. Zrób z tego krótką rozmowę dla mieszkańców: pytanie i odpowiedź, prostym językiem, tak żeby zrozumiał ją uczeń i senior. Zmieść wszystko, co ważne, ale zwięźle: bez powtórzeń i bez tłumaczenia, o czym jest pismo.

Wypełnij pola:
- tytul: o czym jest sprawa, do 50 znaków, bez nazwy miasta. Tak, jak mieszkaniec wpisałby to w wyszukiwarkę: „Tor saneczkowy przy Wojska Polskiego”.
- google: tytuł do wyszukiwarki, do 65 znaków: sprawa i to, co z niej wynika.
- lead: jedno zdanie do 110 znaków: co z tego wynika dziś dla mieszkańca. Widać je tylko w wynikach Google, nie na stronie.
- wstep: krótki kontekst przed pytaniem, dwa albo trzy zdania do 300 znaków: czym jest to miejsce albo sprawa, co się dzieje i kogo to dotyczy, co było wcześniej. Bez odpowiedzi miasta: ona jest niżej. Bez „radny zwrócił się” i „sprawa dotyczy”.
- listy: po jednym na każde pismo radnego, od najstarszego:
  - pismo: numer podany przy piśmie,
  - pytanie: o co radny zapytał, streszczone jako pełne, poprawne pytania do miasta („Czy miasto wykona pomiar hałasu?”, nie „Czy wykonać pomiar?”), nie jako cytat z radnego: od jednego do trzech krótkich pytań, razem do 260 znaków. Wszystkie ważne pytania z pisma. Możesz zacząć od jednego krótkiego zdania o tym, co się dzieje, jeśli bez niego pytanie jest niezrozumiałe. Bez „radny pyta” i bez „czy możliwe jest”.
  - odpowiedz: od jednego do trzech akapitów, razem do 550 znaków. Pierwsze zdanie od razu odpowiada na pytanie. Potem powody, liczby i terminy. Pisz wprost („Tor jest zamknięty, bo”), bez „miasto poinformowało, że” i nie w pierwszej osobie. Gdy na coś ważnego nie ma odpowiedzi, powiedz to jednym krótkim zdaniem. Pusta lista, gdy pismo jeszcze czeka na odpowiedź.
- liczba: jedna liczba, która najwięcej mówi mieszkańcowi o tej sprawie: ile („50 000 zł”) i czego (do 45 znaków). Kwota, liczba spraw albo osób. Oba pola puste, gdy takiej nie ma: długość ulicy, liczba adresów i liczba obserwujących się nie liczą.
- daty: do 3 ważnych zdarzeń w tej sprawie poza samymi pismami, od najstarszego: kiedy („listopad 2026”) i co (do 45 znaków). Tylko to, co się wydarzyło konkretnego dnia, w miesiącu albo w roku, a nie liczby zebrane przez cały rok. Data w przyszłości tylko przy tym, co dopiero się wydarzy: „2027: miasto wróci do sprawy”, a nie „2027: złożono wniosek”.
- slowo: hasło do wyszukiwarki gazety: jedno, dwa albo najwyżej trzy słowa, najkrótsze, które wystarczą, żeby znaleźć tę sprawę w Tarnowie. Gdy rzecz jest w mieście jedna, sama jej nazwa: „tor saneczkowy”, bez ulicy. Gdy sprawa dotyczy ulicy, nazwa ulicy w takiej formie, w jakiej pisze się o niej w gazetach: „Kotulskiej”.
- adres: słowa do adresu strony, małymi literami, z myślnikami, bez polskich znaków i bez nazwy miasta, do 45 znaków. Te same formy słów co w tytule: „strona-azylu-dla-zwierzat”.
- obrazek: jaki rysunek najlepiej pasuje do sprawy. „miasto”, gdy nic innego nie pasuje.

Zasady:
- Pisz tylko to, co jest w pismach. Nic nie zgaduj. Liczby, kwoty i daty dokładnie takie jak w piśmie.
- Nie oceniaj ani radnych, ani miasta. Zwykłe słowa zamiast urzędowych: „budowa”, a nie „realizacja zadania”. Skrót urzędu albo spółki rozwiń („miejska spółka komunalna”, a nie „MPGK”). Bez oznaczeń technicznych: „cichsza nawierzchnia”, a nie „nawierzchnia ścieralna SMA 8”, i bez kilometrażu drogi („km 1+700”).
- Daty podawaj z rokiem: „w 2026 roku”, nigdy „w tym roku” ani „w przyszłym roku”. Nie podawaj nazwisk.
- Dzisiaj jest {today}.

{text}"""
_S = {"type": "STRING"}


def _obj(**fields) -> dict:
    return {"type": "OBJECT", "properties": fields, "required": list(fields)}


def _list(of: dict) -> dict:
    return {"type": "ARRAY", "items": of}


SCHEMA = _obj(tytul=_S, google=_S, lead=_S, wstep=_S, listy=_list(_obj(pismo=_S, pytanie=_S, odpowiedz=_list(_S))), liczba=_obj(ile=_S, czego=_S), daty=_list(_obj(kiedy=_S, co=_S)), slowo=_S, adres=_S,
              obrazek={"type": "STRING", "enum": list(PICTURES)})

SAME = """Radni Tarnowa piszą do miasta. Sprawdź, czy nowe pismo jest o tej samej sprawie co któreś z innych.

Ta sama sprawa to ta sama rzecz w tym samym miejscu i ta sama prośba albo ten sam problem: na przykład drugie pytanie o remont tej samej ulicy. Dwie różne rzeczy przy jednej ulicy (chodnik i latarnie) albo ta sama prośba w dwóch miejscach to osobne sprawy.

Nowe pismo:
{new}

Inne pisma:
{others}

W polu nr podaj numer pisma o tej samej sprawie albo 0, gdy żadne nie pasuje albo nie masz pewności."""
SAME_SCHEMA = _obj(nr={"type": "INTEGER"})

SPLIT = """Radny albo radna Tarnowa zgłosili na sesji kilka spraw naraz, a miasto odpowiedziało na nie w jednym liście. Rozdziel je: każda sprawa osobno, w kolejności z pisma, najwyżej {most}. Napisz o nich mieszkańcom prostym językiem, tak żeby zrozumiał je uczeń i senior.

Dwa punkty połącz tylko wtedy, gdy dotyczą tej samej rzeczy. Pomiń podziękowania, oświadczenia i poparcie bez żadnego pytania ani prośby.

Dla każdej sprawy wypełnij pola:
""" + pytania.FIELDS + """

Zasady:
""" + pytania.RULES + """
- Pisz o jednej sprawie tak, jakby pozostałych nie było.
- Gdy miasto nie odniosło się do jakiejś sprawy, zostaw jej pole odpowiedz puste.
""" + pytania.PRIVATE + """

{text}"""
SPLIT_SCHEMA = _obj(sprawy=_list(pytania.SCHEMA))
PARTS = 12


def day_of(d: str) -> str:
    y, m, x = d.split("-")
    return f"{int(x)} {MONTHS[int(m) - 1]} {y}"


# ── the letters ──────────────────────────────────────────────────────────────────────────────────
def letters(store, names: list[str]) -> dict[str, dict]:
    """{name: one letter, or one matter of a letter that holds several}, those with a short summary, the oldest first."""
    out = []
    for term in names:
        for k, q in store.d.get("pytania", {}).get(term, {}).items():
            x, k = store.d["articles"].get(q["a"]), f"{term} {k}"
            if not x or not x["files"]:
                continue
            n, title = pytania.number(x["t"])
            sent, got = pytania.papers(x["files"])
            one = {"k": k, "n": n, "d": x["pub"] or q["d"], "full": title, "a": q["a"], "files": x["files"], "fq": [f[0] for f in sent], "fa": [f[0] for f in got], "kto": q["kto"], "typ": pytania.kind(title)}
            if BUNDLE.search(title):
                out += [{**one, "k": f"{k}#{i}", "z": k, "ai": p, "got": bool(got and p["a"])} for i, p in enumerate((store.d.get("czesci", {}).get(k) or {}).get("ai") or [], 1)]
            elif ai := (store.d.get("pisma", {}).get(k) or {}).get("ai"):
                out.append({**one, "z": k, "ai": ai, "got": bool(got)})
    out.sort(key=lambda r: (r["d"], int(r["n"] or 0), r["k"]))
    return {r["k"]: r for r in out}


_EVERYWHERE = re.compile(r"tarnow|ulic|miast|osiedl|plac|przy|remont|napraw|budow|przebudow")


def _words(r: dict) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z0-9]{4,}", fold(f"{r['ai']['t']} {' '.join(m[2] for m in r['ai']['m'])}")) if not _EVERYWHERE.match(w)}


def root(store, k: str) -> str:
    """The first letter of the matter a letter belongs to."""
    links = store.d.get("sprawy_do", {})
    while (up := (links.get(k) or {}).get("do")) and up != k:
        k = up
    return k


def matters(store, rows: dict[str, dict]) -> dict[str, list[dict]]:
    """{its first letter's name: its letters, the oldest first}, of the letters already compared with the others."""
    out: dict[str, list[dict]] = {}
    for k, r in rows.items():
        if k in store.d.get("sprawy_do", {}):
            top = root(store, k)
            out.setdefault(top if top in rows else k, []).append(r)
    for l in out.values():
        if len(l) > 1:
            store.attempt(f"answers of {l[0]['k']}", lambda l=l: joint(store, l))
        for r in l:  # an answer to a letter of another matter is none
            if r["got"] and not pytania.own(store, r["files"])[1]:
                r["got"], r["stray"] = False, True
    return out


def joint(store, l: list[dict]) -> None:
    """The city sometimes puts one and the same answer under two letters. It is told once, under the letter it names by its number or its day, else
    under the newest; the others get r["same"], that letter's name, and count as not answered on their own."""
    told_, groups = [r for r in l if r["got"] and "#" not in r["k"]], {}
    sizes = {r["k"]: tuple(f[3] for f in pytania.papers(r["files"])[1]) for r in told_}
    for r in told_:
        if list(sizes.values()).count(sizes[r["k"]]) > 1:  # only then are the files worth reading
            text = " ".join(" ".join(store.text(f[0], f[2]) for f in pytania.papers(r["files"])[1] if f[2] in bip.TEXTS).split())
            if text:
                groups.setdefault(text, []).append(r)
    for text, same in groups.items():
        days = {_iso(m) for m in _DATE.finditer(text[:1500])}
        numbers = pytania.letters_named(text)
        named = [r for r in same if r["n"] in numbers] or [r for r in same if asked_on(store, r) in days]
        of = named[0] if len(named) == 1 else same[-1]
        for r in same:
            if r is not of:
                r["got"], r["same"] = False, of["k"]


def labels(l: list[dict]) -> dict[str, str]:
    """{a letter's name: what the model is to call it}: its number, and a letter after it when the bulletin gave one number to two."""
    often = Counter(r["n"] for r in l)
    seen: Counter = Counter()
    out = {}
    for r in l:
        out[r["k"]] = r["n"] + (chr(97 + seen[r["n"]]) if often[r["n"]] > 1 else "")
        seen[r["n"]] += 1
    return out


def beside(rows: dict[str, dict], known: dict[str, list[dict]], new: list[str]) -> dict[str, list[str]]:
    """{a letter not compared yet: the matters it may belong to, the likeliest first (each named by its first letter), or an earlier new letter}."""
    words = {k: _words(r) for k, r in rows.items()}
    often = Counter(w for ws in words.values() for w in ws)
    own = {k: {w for w in ws if often[w] <= COMMON} for k, ws in words.items()}
    spots = {k: [m[:2] for m in r["ai"]["m"]] for k, r in rows.items()}
    out = {}
    for i, k in enumerate(new):
        found = []
        for of, mine in [(top, [r["k"] for r in l]) for top, l in known.items() if len(l) < MOST] + [(o, [o]) for o in new[:i]]:
            if any(rows[o]["z"] == rows[k]["z"] for o in mine):  # the letter was cut in two because these are two matters
                continue
            near = any(pytania._metres(a, b) <= NEAR for o in mine for a in spots[o] for b in spots[k])
            if score := max(len(own[k] & own[o]) for o in mine) + near:
                found.append((-score, of))
        out[k] = [of for _, of in sorted(found)[:BESIDE]]
    return out


def _told(r: dict) -> str:
    where = ", ".join(m[2] for m in r["ai"]["m"])
    return f"„{r['ai']['t']}”. {r['ai']['q']}{f' Miejsce: {where}.' if where else ''}"


def link(store, ai, rows: dict[str, dict], n: int) -> int:
    """Puts every new letter beside those it may belong to. How many are left."""
    links = store.d.setdefault("sprawy_do", {})
    new = [k for k in rows if k not in links]
    todo = beside(rows, matters(store, rows), new)
    step, left = Progress(log, "rada: letters put together", len(todo)), 0

    def ask(k):
        if not todo[k]:
            return ""
        if not ai.info_budget_left():
            return None
        got = store.attempt(f"the matter of {k}", lambda: ai.ask_ours(SAME.format(new=_told(rows[k]), others="\n".join(f"{i}. {_told(rows[o])}" for i, o in enumerate(todo[k], 1))), SAME_SCHEMA, brief=True))
        if not got:
            return None
        nr = got.get("nr")
        return todo[k][nr - 1] if isinstance(nr, int) and 0 < nr <= len(todo[k]) else ""
    for i, (k, to) in enumerate(side_by_side(n, new, ask), 1):
        if to is None or to and to not in links:  # the one it belongs to waits itself
            left += 1
            continue
        if to and sum(root(store, o) == root(store, to) for o in links) >= MOST:
            to = ""
        links[k] = {"v": LINK_VERSION, "do": to}
        step()
        if i % 30 == 0:
            store.save()
    step.end()
    store.save()
    return left


# ── the text of a matter ─────────────────────────────────────────────────────────────────────────
_DATE = re.compile(r"(\d{1,2})[. ]+(\d{1,2}|[a-ząćęłńóśźż]{3,12})[. ]+(20\d\d)")


def _iso(m: re.Match) -> str:
    mon = int(m[2]) if m[2].isdigit() else next((i for i, x in enumerate(MONTHS, 1) if fold(x)[:4] == fold(m[2])[:4]), 0)
    try:
        return date(int(m[3]), mon, int(m[1])).isoformat()
    except ValueError:
        return ""


def _dated(text: str) -> str:
    """The day a letter is dated with in its heading: "Tarnów, dnia 29 października 2026 r.", "Wiadomość e-mail z 16.12.2026 r."."""
    m = re.search(r"(?i)(?:Tarn[oó]w,?|e-mail z)\s*(?:dnia|dn\.)?\s*" + _DATE.pattern, text[:1200])
    return _iso(_DATE.search(m[0].lower())) if m else ""  # "PAŹDZIERNIKA" too


def asked_on(store, r: dict) -> str:
    """The day the letter was written: the one it is dated with, or the one the city's answer gives; else the day it was put in the bulletin."""
    known, files = store.d.setdefault("odp_dni", {}), [x for x in r["files"] if x[2] in bip.TEXTS]
    if not files or not r["fq"]:
        return r["d"]
    if (k := f"p{r['fq'][0]}") not in known:
        fits = lambda d: d and 0 <= (date.fromisoformat(r["d"]) - date.fromisoformat(d)).days <= LATE  # noqa: E731

        def look() -> str:
            for f in [x for x in files if x[0] in r["fq"]][:1]:
                if fits(d := _dated(store.text(f[0], f[2]))):
                    return d
            for f in [x for x in files if x[0] in r["fa"]][:1]:
                if d := next((d for m in _DATE.finditer(store.text(f[0], f[2])[:700]) if fits(d := _iso(m))), ""):
                    return d
            return ""
        if (d := store.attempt(f"day of the letter {r['fq'][0]}", look)) is None:
            return r["d"]
        if not d and not r["fa"]:
            return r["d"]  # the answer may tell it later
        known[k] = d
    return known[k] or r["d"]


def answered_on(store, r: dict, today: str) -> str:
    """The day of the city's answer: the one it is dated with, else the day its file was made. "": not known."""
    if not r["fa"]:
        return ""
    known, f, since = store.d.setdefault("odp_dni", {}), str(r["fa"][0]), asked_on(store, r)
    if f not in known:
        def look() -> str:
            head = store.text(r["fa"][0], next(x[2] for x in r["files"] if x[0] == r["fa"][0]))[:1200]
            if since <= (d := _dated(head)) <= today:
                return d
            from pypdf import PdfReader
            made = (PdfReader(io.BytesIO(bip.download(r["fa"][0]))).metadata or {}).get("/CreationDate") or ""
            d = f"{made[2:6]}-{made[6:8]}-{made[8:10]}" if re.match(r"D:20\d{6}", str(made)) else ""
            return d if since <= d <= today else ""
        missed = store.__dict__.setdefault("no_day", set())  # asked once in a build
        if f in missed or (d := store.attempt(f"day of the answer {f}", look)) is None:
            missed.add(f)
            return ""
        known[f] = d
    return known[f]


def source(l: list[dict]) -> str:
    twice = "b:" if len({r["n"] for r in l}) < len(l) or any(r.get("same") for r in l) else ""  # one number or one answer given to two letters: read anew 1.1.2027
    return f"{VERSION}:{twice}" + ";".join(f"{r['k'].rpartition('#')[2] if '#' in r['k'] else ''}{','.join(str(f[0]) for f in r['files'])}" for r in l)


def due(store, top: str, l: list[dict]) -> str | None:
    """The files a text still to be written is of. None: it is written, or the city has not answered yet."""
    if not any(r["got"] for r in l):
        return None
    src, was = source(l), store.d.setdefault("sprawy", {}).get(top)
    if was and (was["src"] == src and (was["ok"] or was["n"] >= TRIES) or was["src"] == PAGE and [(x["k"], bool(x["o"])) for x in was["ai"]["l"]] == [(r["k"], r["got"]) for r in l]):
        return None
    return src


def told(store, l: list[dict], today: str) -> str:
    """Every letter of the matter and its answer, the oldest first."""
    out, names = [], labels(l)
    for r in l:
        only = f". Z tego pisma i z odpowiedzi opisz tylko jedną sprawę: „{r['ai']['t']}”. Pozostałe pomiń" if "#" in r["k"] else ""
        sent, got = pytania.papers(r["files"])
        n, state = names[r["k"]], "" if r["got"] else f", bez osobnej odpowiedzi: miasto dało tę samą co na nr {names[r['same']]}, pole odpowiedz zostaw puste" if r.get("same") else ", jeszcze bez odpowiedzi"
        for head, files in ((f"PISMO nr {n}, {day_of(asked_on(store, r))}{state}{only}", sent), (f"ODPOWIEDŹ na nr {n}" + (f", {day_of(d)}" if (d := answered_on(store, r, today)) else ""), [] if r.get("same") else got)):
            for i, f in enumerate([f for f in files if f[2] in bip.TEXTS]):
                if t := store.text(f[0], f[2]).strip():
                    out.append(f"=== {head if not i else 'ZAŁĄCZNIK'} ===\n{t}")
        if hint := dopiski.note(r["k"].partition(" ")[2]):
            out.append(hint)
    return "\n\n".join(out)


_CODES = re.compile(r"(?i)\bkm\s*\d+\s*\+\s*\d+|\bSMA\s*\d|\b\d{1,3}\+\d{3}\b")
_WHO = re.compile(r"(?i)\bradn(?:y|a|i|ego|ej)\s+(?:pyta|prosi|zapyta|zwróci|wnosi|wnioskuj)")
_YEARLY = re.compile(r"(?i)łącznie|przez cały rok|w ciągu roku|\d+\s+(?:interwencj|zgłosze|kontrol|mandat|spraw|patrol)")
_DONE = re.compile(r"(?i)\b(?:złożon|wykonan|zakończon|otwart|przeprowadzon|zbudowan|podpisan|wydan|odebran)[oaey]\b|\bpowstał|\bzłożył|\bzakończył")
_DULL = re.compile(r"(?i)\badres|obserwuj|\bdługoś|\bmetr|\bkilometr|\bkm\b|\d\s*m\b|\bnumer")
_SMALL = {"w", "we", "z", "ze", "na", "o", "i", "a", "do", "od", "po", "za", "przy", "dla", "ul", "ulica", "ulicy", "pod", "nad", "oraz", "u", "im"}
_CITY = re.compile(r"\btarnow\w*")


def words_of(title: str, said: str) -> str:
    """The words of the page's address: the model's, when each stands in the title in that very form; else the title's own."""
    have = slug(title).split("-")
    mine = [w for w in slug(said).split("-") if w and not _CITY.match(w)]
    if not mine or any(w not in have for w in mine) or len("-".join(mine)) > 55:
        mine = [w for w in have if w not in _SMALL and not _CITY.match(w)] or have
    out = ""
    for w in mine:
        if len(out) + len(w) > 50 and out:
            break
        out = f"{out}-{w}" if out else w
    while (m := re.search(r"-([a-z]+)$", out)) and m[1] in _SMALL:
        out = out[:m.start()]
    return out


def year_of(said: str) -> int:
    return max((int(y) for y in re.findall(r"\b(20\d\d)\b", said)), default=0)


def ahead(said: str, today: str) -> bool:
    """Is a day like "listopad 2027" or "2027" still to come? This very year or month is not."""
    y, mon = year_of(said), next((i for i, m in enumerate(("sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paz", "lis", "gru"), 1) if re.search(rf"\b{m}", fold(said))), 0)
    return y > int(today[:4]) or y == int(today[:4]) and mon > int(today[5:7])


def checked(ans: dict, l: list[dict], text: str, days: set[str], today: str, awkward: bool = False) -> tuple[dict | None, list[str]]:
    """(the page's text or None, what is wrong or was left out). days: those of the letters and answers."""
    say = lambda x: pytania.crossing(pytania.as_typed(opis.latin(" ".join(str(x or "").split())), text), text)  # noqa: E731
    bad, known = [], opis.numbers(text)
    out = {"t": say(ans.get("tytul")).rstrip("."), "g": say(ans.get("google")).rstrip("."), "e": say(ans.get("lead")), "s": say(ans.get("wstep")), "l": []}
    given = {re.sub(r"^nr|\s", "", str(x.get("pismo") or "").lower()).lstrip("0"): x for x in ans.get("listy") or [] if isinstance(x, dict)}
    names = labels(l)
    for r in l:
        n = names[r["k"]]
        x = given.get(n) or (ans["listy"][0] if len(l) == 1 and len(ans.get("listy") or []) == 1 else None)
        if not x:
            bad.append(f"brakuje pisma nr {n}")
            continue
        o = [p for p in map(say, x.get("odpowiedz") or []) if p] if r["got"] else []
        out["l"].append({"k": r["k"], "n": r["n"], "q": say(x.get("pytanie")), "o": o})
        if r["got"] and not o:
            bad.append(f"pusta odpowiedź na pismo nr {n}")
        if "?" not in out["l"][-1]["q"]:
            bad.append(f"w polu pytanie pisma nr {n} nie ma pytania")
        if not awkward and (why := pytania.bare(out["l"][-1]["q"])):
            bad.append(why)
    pairs = [(x["q"], *x["o"]) for x in out["l"] if x["o"]]
    if len(set(pairs)) < len(pairs):
        bad.append("to samo pytanie i ta sama odpowiedź przy dwóch pismach: każde pismo ma swoje")
    fields = [("tytul", out["t"], 75), ("google", out["g"], 90), ("lead", out["e"], 190), ("wstep", out["s"], 460), *(("pytanie", x["q"], 420) for x in out["l"]), *(("odpowiedz", " ".join(x["o"]), 900) for x in out["l"] if x["o"])]
    people = {fold(w) for r in l for n in r["kto"] for w in n.split()[1:] for w in w.split("-") if len(w) > 3}
    for k, t, most in fields:
        if not t:
            bad.append(f"puste pole {k}")
        if len(t) > most:
            bad.append(f"za długie pole {k}")
        if n := opis.unknown(t, known):
            bad.append(f"liczb {', '.join(n)} nie ma w pismach")
        if opis.foreign(t) or opis.english(t):
            bad.append(f"obce słowa w polu {k}")
        if re.search(r"\b(\w+)(?:\W+\1\b){2,}", t, re.I):
            bad.append(f"powtórzone słowa w polu {k}")
        if m := _CODES.search(t):
            bad.append(f"oznaczenie techniczne „{m[0]}”")
        if m := _WHO.search(t):
            bad.append(f"„{m[0]}” w polu {k}")
        if said := people & set(re.findall(r"[a-z]+", fold(t))):
            bad.append(f"nazwisko w polu {k}: {', '.join(sorted(said))}")
    if bad:
        return None, bad
    out["t"] = out["t"][:1].upper() + out["t"][1:]
    num = {k: say((ans.get("liczba") or {}).get(k)).rstrip(".") for k in ("ile", "czego")}
    if num["ile"] and num["czego"] and re.search(r"\d", num["ile"]) and len(num["ile"]) <= 22 and len(num["czego"]) <= 70 and not opis.unknown(" ".join(num.values()), known) and not _DULL.search(" ".join(num.values())):
        out["n"] = [num["ile"], num["czego"]]
    elif num["ile"]:
        bad.append(f"liczba „{num['ile']} {num['czego']}”")
    out["d"] = []
    for x in (ans.get("daty") or [])[:4]:
        when, what = say((x or {}).get("kiedy")).rstrip("."), say((x or {}).get("co")).rstrip(".")
        whole = _DATE.search(when)
        if not when or not what:
            continue
        if not year_of(when) or len(what) > 75 or len(when) > 30 or opis.unknown(f"{when} {what}", known) or _YEARLY.search(what) or whole and _iso(whole) in days or ahead(when, today) and _DONE.search(what) or opis.foreign(what) or people & set(re.findall(r"[a-z]+", fold(what))):
            bad.append(f"data „{when}: {what}”")
        elif [when, what] not in out["d"] and len(out["d"]) < 3:
            out["d"].append([when, what])
    key = [w for w in re.sub(r"[„”\"]", "", say(ans.get("slowo"))).split()][:3]
    while key and fold(key[-1]).strip(".") in _SMALL:
        key.pop()
    out["h"] = " ".join(key) or " ".join(out["t"].split()[:2])
    out["r"] = ans.get("obrazek") if ans.get("obrazek") in PICTURES else "miasto"
    out["adr"] = words_of(out["t"], str(ans.get("adres") or ""))
    return out, bad


def write(store, ai, l: list[dict], today: str) -> tuple[dict | None, list[str]] | None:
    """None: no answer came."""
    text = told(store, l, today)
    days = {d for r in l for d in (r["d"], asked_on(store, r), answered_on(store, r, today)) if d}
    ask, read = (lambda t: PROMPT.format(today=day_of(today), text=t)), text
    for step in (opis.once, lambda t: opis.shorter(ai, l[0]["ai"]["t"], t, opis.ROOM - 1200 - opis.tokens(ask(""))), None, None):
        if opis.tokens(ask(read)) <= opis.ROOM - 1200:
            break
        read = step(read) if step else opis.noted(ai, l[0]["ai"]["t"], read, opis.ROOM)
        if read is None:
            return None
    return pytania.asked(lambda wrong: ai.ask_ours(ask(read) + wrong, SCHEMA),
                         lambda ans, awkward: checked(ans, l, f"{text}\n{' '.join(labels(l).values())}", days, today, awkward))


def keep(store, top: str, l: list[dict], src: str, got: tuple | None) -> bool:
    """Keeps the text of one matter; its address, once given, stays. False: it still waits."""
    if got is None:
        return False
    for g in got[1]:
        log.info("rada: matter %s: %s", l[0]["n"], g)
    was = store.d["sprawy"].get(top) or {}
    tries = was.get("n", 0) + 1 if was.get("src") == src else 1
    out = got[0]
    if not out:
        store.d["sprawy"][top] = {**was, "src": src, "n": tries, "ok": False, "ai": was.get("ai")}
        return tries >= TRIES
    words, taken = out.pop("adr"), {x["adr"] for k, x in store.d["sprawy"].items() if k != top and x.get("adr")}
    adr = was.get("adr") or f"{asked_on(store, l[0])}/{words}"
    n, plain = 2, adr
    while adr in taken:
        adr, n = f"{plain}-{n}", n + 1
    store.d["sprawy"][top] = {"src": src, "n": tries, "ok": True, "adr": adr, "ai": out}
    return True


def texts(store, ai, rows: dict[str, dict], n: int, today: str, scan, only: set[str] | None = None) -> int:
    """Writes the matters still to be written, those with the newest letters first; only: of these alone. How many are left."""
    todo = [(l[-1]["d"], top, l, src) for top, l in matters(store, rows).items() if (only is None or top in only) and (src := due(store, top, l))]
    todo.sort(key=lambda x: x[:2], reverse=True)
    step, left = Progress(log, "rada: pages of matters", len(todo)), 0
    for i in range(0, len(todo), WAVE):
        wave = todo[i:i + WAVE]
        if not ai.info_budget_left():
            left += len(wave)
            continue
        files = {f[0]: f for *_, l, _ in wave for r in l for f in r["files"] if f[2] in bip.TEXTS}  # read before, unless the cache was lost
        read = {f: store.attempt(f"scan {f}", lambda x=x: scan(store, ai, x, mixed=True)) for f, x in files.items()}
        ready = [w for w in wave if all(read.get(f[0]) is not None for r in w[2] for f in r["files"] if f[2] in bip.TEXTS)]
        left += len(wave) - len(ready)
        for (_, top, l, src), got in side_by_side(n, ready, lambda w: store.attempt(f"the page of {w[1]}", lambda: write(store, ai, w[2], today))):
            done = keep(store, top, l, src, got)
            left += not done
            step(bool(done))
        store.save()
    step.end()
    return left


def _alike(a: dict, b: dict) -> bool:
    x, y = _words({"ai": a}), _words({"ai": b})
    return len(x & y) * 2 >= max(1, min(len(x), len(y)))


def same_places(old: list[dict], new: list[dict]) -> list[dict]:
    """The matters of a letter cut anew, each under the number it had before."""
    left, out = list(new), []
    for o in old:
        out.append(next((p for p in left if _alike(o, p)), None))
        if out[-1]:
            left.remove(out[-1])
    out = [p or (left.pop(0) if left else None) for p in out]
    return [p for p in out if p] + left


# ── letters that hold several matters ────────────────────────────────────────────────────────────
def split(store, ai, names: list[str], n: int, scan, only: set[str] | None = None) -> int:
    """Cuts them into their matters, each with a short summary of its own; only: of these letters alone. How many are left."""
    kept, todo, geo, left = store.d.setdefault("czesci", {}), [], Geocoder(store.dir), 0
    for term in names:
        for k, q in store.d.get("pytania", {}).get(term, {}).items():
            x = store.d["articles"].get(q["a"])
            if not x or not x["files"] or not BUNDLE.search(pytania.number(x["t"])[1]) or only is not None and f"{term} {k}" not in only:
                continue
            k, src = f"{term} {k}", f"{SPLIT_VERSION}:" + ",".join(str(f[0]) for f in x["files"])
            was = kept.get(k)
            if not (was and (was["src"] == src and (was["ai"] or was["n"] >= TRIES) or was["src"] == PAGE and was["got"] == bool(pytania.papers(x["files"])[1]))):
                todo.append((x["pub"] or q["d"], k, x, src))
    todo.sort(key=lambda t: t[:2], reverse=True)
    step = Progress(log, "rada: letters with several matters", len(todo))

    def cut(job):
        _, k, x, _ = job
        texts_ = [(head, store.text(f[0], f[2]).strip()) for head, files in zip(("PISMO DO MIASTA", "ODPOWIEDŹ MIASTA"), pytania.papers(x["files"]), strict=True) for f in files if f[2] in bip.TEXTS]
        text = "\n\n".join(f"=== {head} ===\n{t}" for head, t in texts_ if t)
        if len(text) < 200:
            return [], ["a letter without text"]
        ask = SPLIT.format(most=PARTS, topics=", ".join(f"{t} ({name})" for t, name, *_ in pytania.tematy.TOPICS), results="\n".join(f"  {r}: {why}" for r, _, _, why in pytania.RESULTS), none="", text=text)
        if opis.tokens(ask) > opis.ROOM + 4000:  # the matters stand one after another: what does not fit is left out
            ask = ask[:int(len(ask) * (opis.ROOM + 4000) / opis.tokens(ask))]
        got = ai.ask_ours(ask, SPLIT_SCHEMA)
        if not got:
            return None
        out, lost = [], []
        for one in (got.get("sprawy") or [])[:PARTS]:
            ok, bad = pytania.checked(one, text, bool(str(one.get("odpowiedz") or "").strip()))
            lost += bad
            if ok and ok["t"] not in [o["t"] for o in out]:
                out.append(ok)
        return out, lost
    for i in range(0, len(todo), WAVE):
        wave = todo[i:i + WAVE]
        if not ai.info_budget_left():
            left += len(wave)
            continue
        read = {t[1]: [store.attempt(f"scan {f[0]}", lambda f=f: scan(store, ai, f, mixed=True)) for f in t[2]["files"] if f[2] in bip.TEXTS] for t in wave}
        ready = [t for t in wave if None not in read[t[1]]]
        left += len(wave) - len(ready)
        for (_, k, x, src), got in side_by_side(n, ready, lambda t: store.attempt(f"the matters of {t[1]}", lambda: cut(t))):
            if got is None:
                left += 1
                continue
            for g in got[1]:
                log.info("rada: matters of %s: %s", pytania.number(x["t"])[0], g)
            was = kept.get(k) or {}
            for p in got[0]:
                pytania.places(store, geo, p)
            got = (same_places(was.get("ai") or [], got[0]), got[1])
            for i in range(1, len(was.get("ai") or []) + 1):  # an address stays only with the matter it was given to
                if i > len(got[0]) or not _alike(was["ai"][i - 1], got[0][i - 1]):
                    store.d.get("sprawy", {}).pop(f"{k}#{i}", None)
            again = was.get("n", 0) + 1 if was.get("src") == src else 1
            kept[k] = {"src": src, "n": again, "got": bool(pytania.papers(x["files"])[1]), "ai": got[0]}
            for old in [o for o in store.d.get("sprawy_do", {}) if o.startswith(f"{k}#")]:  # cut anew: compared anew, the addresses stay with the first letters
                store.d["sprawy_do"].pop(old)
            left += not got[0] and again < TRIES
            step(bool(got[0]) or again >= TRIES)
        store.save()
    step.end()
    return left


def ready(store, ai, names: list[str], scan, today: str) -> int:
    """The matters of the plain letters read so far. How many questions are left."""
    n = getattr(ai, "at_once", 1)
    rows = letters(store, names)
    return link(store, ai, rows, n) + texts(store, ai, rows, n, today, scan)


def run(store, ai, names: list[str], scan, today: str) -> int:
    """The matters of the plain letters first, then those of the letters that hold several. How many questions are left."""
    n = getattr(ai, "at_once", 1)
    left = ready(store, ai, names, scan, today)
    left += split(store, ai, names, n, scan)
    rows = letters(store, names)
    return left + link(store, ai, rows, n) + texts(store, ai, rows, n, today, scan)


# ── the page's data ──────────────────────────────────────────────────────────────────────────────
def public(store, names: list[str], people: dict[str, dict[str, str]], today: str) -> list[dict]:
    """Every matter with a page, the newest first. people: {term: {name: the address of their profile}}."""
    rows, out = letters(store, names), []
    for top, l in matters(store, rows).items():
        x = store.d.get("sprawy", {}).get(top)
        if not x or not x.get("ai") or not x.get("adr"):
            continue
        by, of = {r["k"]: r for r in l}, []
        for one in x["ai"]["l"]:
            if r := by.get(one["k"]):
                if r.get("same") or r.get("stray"):
                    one = {**one, "o": []}
                one = {**one, "q": pytania.mended(one["q"]), "o": [pytania.mended(p) for p in one["o"]]}
                of.append({"k": r["k"], "n": r["n"], "d": asked_on(store, r), "od": answered_on(store, r, today) if one["o"] else "", "q": one["q"], "o": one["o"], "fq": r["fq"][:1], "fa": r["fa"] if one["o"] or r.get("same") else [], **({"z": asked_on(store, by[r["same"]])} if r.get("same") else {}), "l": store.d["articles"][r["a"]]["link"],
                           "typ": r["typ"], "w": r["ai"]["w"], "kad": r["k"].split(" ", 1)[0], "kto": [people.get(r["k"].split(" ", 1)[0], {})[p] for p in r["kto"] if p in people.get(r["k"].split(" ", 1)[0], {})]})
        if not any(o["o"] for o in of):
            continue
        last = [r["ai"] for r in l if r["k"] in {o["k"] for o in of}]
        out.append({"a": x["adr"], **{k: pytania.mended(x["ai"][k]) if k in "tges" else x["ai"][k] for k in ("t", "g", "e", "s", "h", "r")}, "d": [[when, pytania.mended(what)] for when, what in x["ai"]["d"]], **({"n": x["ai"]["n"]} if x["ai"].get("n") else {}), "k": next((r["k"] for r in reversed(last) if r["k"]), ""), "w": next((o["w"] for o in reversed(of) if o["w"]), "i"),
                    "m": next((r["m"] for r in reversed(last) if r["m"]), []), "l": of, "z": max(max(o["d"], o["od"]) for o in of)})
    out.sort(key=lambda x: (x["z"], x["a"]), reverse=True)
    return out


def addresses(pages: list[dict]) -> dict[str, str]:
    """{a letter, or one matter of it: the address of its page}."""
    return {o["k"]: x["a"] for x in pages for o in x["l"]}


def recover(store, pages: list[dict]) -> None:
    """The cache was lost: the matters on the live site, and their addresses, are taken back."""
    links, kept = store.d.setdefault("sprawy_do", {}), store.d.setdefault("sprawy", {})
    for x in pages:
        top = x["l"][0]["k"]
        if top in kept:
            continue
        for o in x["l"]:
            links.setdefault(o["k"], {"v": LINK_VERSION, "do": "" if o["k"] == top else top})
        kept[top] = {"src": PAGE, "n": 1, "ok": True, "adr": x["a"], "ai": {**{k: x[k] for k in ("t", "g", "e", "s", "d", "h", "r")}, **({"n": x["n"]} if x.get("n") else {}), "l": [{k: o[k] for k in ("k", "n", "q", "o")} for o in x["l"]]}}
