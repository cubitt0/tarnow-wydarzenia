"""A resolution in plain words, written by the open model from its whole text: what it is about, what it changes, what a vote
for and against meant, what may speak for it and against it; of a money resolution also its amounts. Nobody reads these before they are shown, so code does:
every number must be in the document, and what does not pass is left out (checked())."""

from __future__ import annotations

import logging
import re
import unicodedata

log = logging.getLogger(__name__)

VERSION = "2"  # 2: possible good and bad effects
ROOM = 13_500  # tokens of one request, as tokens() counts them. The open model takes 16,000 a minute (measured 28.12.2026):
# a longer request is refused however long one waits, and the model is then left alone for the whole run
LONG = 120_000  # of a quick model, in a run that may ask them (quick()): nearly every document in one request
MOST = 180_000  # characters of a budget; its tables are cut to their main lines. Any other document is read whole, in parts
MONEY = re.compile(r"budżet\w* (?:miasta|gminy)|uchwał\w+ budżetow|prognoz\w+ finansow|planie finansowym", re.I)

PROMPT = """Wyjaśnij mieszkańcom Tarnowa uchwałę Rady Miejskiej. Czyta ją każdy: uczeń, senior, osoba, która nigdy nie czytała uchwały.

Zasady:
- Pisz tylko to, co jest w tekście poniżej. Niczego nie dodawaj, nie oceniaj, nie zgaduj powodów. Jeśli tekst nie podaje powodu, nie pisz go. Wyjątkiem są pola plusy i minusy.
- Proste, krótkie zdania. Bez języka urzędowego, bez nazw ustaw i paragrafów. Trudne słowo od razu wyjaśnij.
- Zacznij od tego, co najważniejsze dla mieszkańca: co się zmieni, od kiedy, kogo dotyczy, ile kosztuje.
- Liczby, daty i kwoty przepisz dokładnie z tekstu. Kwoty możesz zaokrąglić: 1 813 213,52 zł to „1,8 mln zł”.
- Nie używaj myślników w zdaniach ani zwrotów w rodzaju „uchwała ma na celu”.

Pola odpowiedzi:
- tytul: o czym jest ta uchwała, najwyżej 70 znaków, zrozumiale, bez „w sprawie”. Przykład: „Opłata miejscowa: 3 zł za noc w Tarnowie”.
- o_co_chodzi: jedno lub dwa zdania.
- co_zmienia: {points}. Każdy punkt to jedno lub dwa zdania.
- za: co oznaczał głos za, 3 do 8 słów, małą literą, bez kropki. Przykład: „wprowadzenie opłaty 3 zł za noc”.
- przeciw: co oznaczał głos przeciw, tak samo. Przykład: „noclegi bez tej opłaty”.
- pytanie: jedno neutralne pytanie do mieszkańca o tę sprawę, najwyżej 110 znaków, tak ułożone, że odpowiedź „tak” znaczy to samo co głos za. Sprawdź to: przy skardze albo petycji głos za często znaczy odmowę. Napisz konkretnie, co się zmieni, a przy opłatach i stawkach: z ilu na ile, jeśli tekst to podaje. Osoba, która nie zna sprawy, ma od razu wiedzieć, o co chodzi: nie pytaj „czy zmienić zasady” ani „czy zmienić statut”. Nie zwracaj się do czytelnika („powinieneś”) i nie sugeruj odpowiedzi. Bez słów „uchwała”, „radni” i „rada”. Przykład: „Czy turyści powinni płacić miastu 3 zł za każdą noc?”.
- plusy i minusy: co mieszkańcy albo miasto mogą dzięki tej decyzji zyskać, a co stracić. Po 1 do 3 punktów z każdej strony, każdy to jedno krótkie zdanie, najwyżej 110 znaków. Tu wolno wyciągnąć prosty wniosek, którego tekst nie mówi, ale zawsze ostrożnie, ze słowem „może” albo „mogą”. Obie strony potraktuj tak samo poważnie: bez ocen, bez zachęcania, bez zarzutów wobec osób i partii. Nie powtarzaj tu punktów z co_zmienia i nie podawaj liczb, których nie ma w tekście. Przykład przy wyższym podatku od nieruchomości: plus „Miasto może mieć więcej pieniędzy na usługi i inwestycje.”, minus „Właściciele mieszkań i firm mogą płacić więcej.”. Puste listy zostaw tylko przy wyborze osób, skargach, petycjach i sprawach czysto formalnych. Przy każdej innej uchwale podaj obie strony, także przy inwestycjach i planach: nowa droga może skrócić dojazd, ale jej budowa może dużo kosztować i utrudnić ruch.
- grupy: {groups}

Tytuł z obrad: {title}

Tekst uchwały i jej projektu z uzasadnieniem:

{text}"""
MONEY_POINTS = "4 do 6 najważniejszych punktów, z kwotami"
MONEY_GROUPS = """kwoty z uzasadnienia, ułożone w 2 do 4 grup, na przykład „Więcej pieniędzy”, „Mniej pieniędzy”, „Przesunięte na następny rok”, „Zmiany w dochodach”. W grupie do 12 największych pozycji, każda z krótką nazwą zrozumiałą dla mieszkańca i kwotą w złotych dokładnie taką jak w tekście, bez zaokrąglania. slupki: true tylko tam, gdzie warto porównać wielkości, na przykład wydatki według dziedzin albo dług w kolejnych latach"""
OTHER_POINTS, OTHER_GROUPS = "1 do 4 punktów", "zawsze pusta lista"

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "tytul": {"type": "STRING"}, "o_co_chodzi": {"type": "STRING"},
        "co_zmienia": {"type": "ARRAY", "items": {"type": "STRING"}},
        "za": {"type": "STRING"}, "przeciw": {"type": "STRING"}, "pytanie": {"type": "STRING"},
        "plusy": {"type": "ARRAY", "items": {"type": "STRING"}}, "minusy": {"type": "ARRAY", "items": {"type": "STRING"}},
        "grupy": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "nazwa": {"type": "STRING"}, "slupki": {"type": "BOOLEAN"},
            "pozycje": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "nazwa": {"type": "STRING"}, "kwota": {"type": "NUMBER"}}, "required": ["nazwa", "kwota"]}}},
            "required": ["nazwa", "pozycje"]}},
    },
    "required": ["tytul", "o_co_chodzi", "co_zmienia", "za", "przeciw", "pytanie", "plusy", "minusy", "grupy"],
}

NOTES = """To jest część {n} z {all} długiego dokumentu Rady Miejskiej w Tarnowie: „{title}”. Wypisz z niej to, co potrzebne, żeby potem wyjaśnić mieszkańcom, co ta uchwała zmienia.

- fakty: najwyżej 12 najważniejszych zdań: co się zmienia, od kiedy, kogo dotyczy, dlaczego (tylko jeśli tekst podaje powód). Liczby i daty dokładnie z tekstu.
- kwoty: najwyżej 15 największych lub najważniejszych pozycji z kwotą w złotych dokładnie taką jak w tekście.
Tylko to, co jest w tekście. Jeśli część nic nie wnosi (podpisy, puste tabele), zostaw puste listy.

{text}"""
NOTES_SCHEMA = {"type": "OBJECT", "properties": {"fakty": {"type": "ARRAY", "items": {"type": "STRING"}}, "kwoty": SCHEMA["properties"]["grupy"]["items"]["properties"]["pozycje"]}, "required": ["fakty", "kwoty"]}

SCAN = """To zdjęcie strony {n} z {all} dokumentu Rady Miejskiej w Tarnowie. Przepisz cały tekst z tej strony, słowo w słowo, po polsku, razem z liczbami i datami. Nic nie dodawaj i nie skracaj. Mapę, rysunek, pieczęć i podpis pomiń. Gdy na stronie nie ma tekstu, zostaw pusty tekst. W polu akapity napisz, czym są napisane akapity głównej treści: „druk” albo „reka”. Podpisy, pieczątki, daty, numery i dopiski ręką na wydrukowanym piśmie nie liczą się: to nadal „druk”."""
SCAN_SCHEMA = {"type": "OBJECT", "properties": {"tekst": {"type": "STRING"}, "akapity": {"type": "STRING", "enum": ["druk", "reka"]}}, "required": ["tekst", "akapity"]}
REJECTED = """

Uwaga: poprzednią odpowiedź odrzuciliśmy, bo podała liczby, których nie ma w tekście: {bad}. Nie podawaj ich, niczego sam nie sumuj i nie zaokrąglaj. Liczb z tytułu nie powtarzaj, jeśli tekst ich nie ma."""

FALLEN = """

Najważniejsze: rada ODRZUCIŁA ten projekt. Nic z niego nie obowiązuje i nic się przez niego nie zmieniło. Pisz więc tylko, co by było, gdyby rada go przyjęła, zawsze w trybie przypuszczającym: „Miasto zbudowałoby…”, „Opłata wzrosłaby…”, „Rada sprzeciwiłaby się…”. Dotyczy to o_co_chodzi i każdego punktu w co_zmienia. Nie pisz „miasto buduje”, „zmieniają się zasady” ani „wchodzi w życie”. O tym, że projekt odrzucono, nie pisz: strona pokazuje to obok. Pola za, przeciw i pytanie napisz jak zwykle."""
AS_IF = """

Uwaga: poprzednią odpowiedź odrzuciliśmy, bo opisała odrzucony projekt tak, jakby obowiązywał. W o_co_chodzi i w każdym punkcie co_zmienia użyj trybu przypuszczającego („zbudowałoby”, „wzrosłaby”)."""
PASSED = "as if passed"
WOULD = re.compile(r"\w(?:łby|łaby|łoby|liby|łyby)\b|(?:no|to|żna|eba) by\b", re.I)

# The quick model wrote "przejazды" (28.12.2026): a letter of another alphabet inside a Polish word
CYRILLIC = {**dict(zip("абвгдеёзийклмнопрстуфыэі", "abwgdeozijklmnoprstufyei", strict=True)), "ж": "ż", "х": "ch", "ц": "c", "ч": "cz", "ш": "sz", "щ": "szcz", "ю": "ju", "я": "ja", "ь": "", "ъ": ""}
CYRILLIC = str.maketrans({**CYRILLIC, **{k.upper(): x.capitalize() for k, x in CYRILLIC.items()}})
MAY = re.compile(r"\bm(?:o(?:że|gą|gł|żliw|żna)|ógł)", re.I)  # an effect nobody has promised is only possible
TO_YOU = re.compile(r"\bpowin(?:ieneś|naś)|\b(?:chcesz|zgadzasz|popierasz|twoj\w*|ty|ciebie)\b", re.I)  # a question for everybody
_NUM = r"\d{1,3}(?:[  .]\d{3})+(?:,\d+)?|\d+(?:,\d+)?"
_SCALE = {"mld": 1e9, "mln": 1e6, "tys": 1e3}


def _value(n: str) -> float:
    return float(re.sub(r"[  .]", "", n).replace(",", "."))


def numbers(text: str) -> set[float]:
    """Every number a document gives, written any way: 5.542.601,02 · 5 542 601,02 · 23."""
    out = {_value(n) for n in re.findall(_NUM, text)}
    out |= {float(p) for n in re.findall(r"\d[\d.]*", text) for p in n.split(".") if p}  # days: 21.01.2027
    out |= {_value(n) * _SCALE[s] for n, s in re.findall(rf"({_NUM})\s*(mld|mln|tys)", text)}
    return out


def unknown(said: str, known: set[float]) -> list[str]:
    """The numbers of a sentence that the document does not have. An amount may be rounded ("1,8 mln zł"); a small count may
    stand in words there."""
    out = []
    for n, scale in re.findall(rf"({_NUM})(?:\s*(mld|mln|tys)\b)?", said):
        v, size = _value(n), _SCALE.get(scale, 1)
        if not scale and (v <= 12 or v in known):
            continue
        near = size * 10 ** -len(n.split(",")[1]) / 2 if "," in n and scale else size / 2 if scale else .5 if v >= 1000 else 0
        if not any(abs(k - v * size) <= near * 1.01 for k in known):
            out.append(f"{n} {scale}".strip())
    return out


def latin(x):
    """A text, or everything in a summary, with Cyrillic letters put into Polish ones."""
    if isinstance(x, dict):
        return {k: latin(y) for k, y in x.items()}
    return [latin(y) for y in x] if isinstance(x, list) else x.translate(CYRILLIC) if isinstance(x, str) else x


def no_consent(ai: dict | None) -> dict | None:
    """A vote against an objection is no permission yet: "zgoda na budowę spopielarni" stood by two such votes (30.12.2026). Asked of
    every summary at every build, so those already written are put right too."""
    if ai and re.match("sprzeciw wobec ", ai.get("za") or "") and re.match("zgoda |poparcie ", ai.get("pr") or ""):
        return {**ai, "pr": "brak sprzeciwu" + ai["za"][len("sprzeciw"):]}
    return ai


def babble(text: str) -> bool:
    """An answer that broke down: the smaller open model once wrote "miasto" sixty times in a row (30.12.2026)."""
    return bool(re.search(r"\b(\w+)(?:\W+\1\b){2,}", text, re.I)) or len(text.split()) > 60


def english(text: str) -> bool:
    """The open model slipped into English in the middle of a Polish answer (30.12.2026: "enlargement of the hospital's…")."""
    return bool(re.search(r"\b(?:the|of)\b", text, re.I))


def foreign(text: str) -> list[str]:
    """Words with letters of still another alphabet: nobody can read them."""
    return [w for w in text.split() if any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in w)]


def checked(ans: dict, text: str, fallen: bool = False) -> tuple[dict | None, list[str]]:
    """(the summary as the page shows it, what was left out). None: what it says it is about does not hold. Of a draft the
    council rejected (fallen) only what would have been is kept, and the summary is marked ("nie")."""
    known, gone = numbers(text), []
    tidy = lambda s: latin(re.sub(r"\s+", " ", str(s or "")).strip())  # noqa: E731

    def holds(s: str) -> bool:
        if bad := unknown(s, known) or foreign(s):
            gone.append(f"{', '.join(bad)}: {s[:90]}")
        return not bad

    def would(s: str) -> bool:
        if fallen and not WOULD.search(s):
            gone.append(f"{PASSED}: {s[:90]}")
            return False
        return True
    out = {"t": tidy(ans.get("tytul")).rstrip("."), "o": tidy(ans.get("o_co_chodzi")), "zm": [p for p in map(tidy, ans.get("co_zmienia") or []) if p and holds(p) and would(p)][:6]}
    if not out["t"] or len(out["t"]) > 110 or not holds(out["t"]):
        out.pop("t")
    if not out["o"] or not out["zm"] or not holds(out["o"]) or not would(out["o"]):
        return None, gone
    if fallen:
        out["nie"] = 1
    za, pr = (tidy(ans.get(k)).rstrip(".") for k in ("za", "przeciw"))
    if pr.lower().startswith("brak sprzeciwu") and not za.lower().startswith("sprzeciw"):  # a vote against the budget is no "lack of objection" to it (30.12.2026)
        gone.append(f"przeciw turned round: {pr}")
        pr = ""
    if za and pr and len(za) < 90 and len(pr) < 90 and holds(za) and holds(pr):
        out.update(za=za, pr=pr)
        q = tidy(ans.get("pytanie"))
        if q.endswith("?") and len(q) <= 140 and not TO_YOU.search(q) and holds(q):
            out["py"] = q
    sides = {}
    for k, name in (("plu", "plusy"), ("min", "minusy")):
        said = [p for p in map(tidy, ans.get(name) or []) if p]
        gone += [f"{name}: {p[:90]}" for p in said if not MAY.search(p) or len(p) > 160]
        sides[k] = [p for p in said if MAY.search(p) and len(p) <= 160 and holds(p)][:3]
    if all(sides.values()):  # one side alone would be advice
        out.update(sides)
    groups = []
    for g in ans.get("grupy") or []:
        rows = []
        for r in g.get("pozycje") or []:
            n, k = tidy(r.get("nazwa")), r.get("kwota")
            if not n or not isinstance(k, (int, float)) or not k:
                continue
            if any(abs(abs(k) - x) <= 1 for x in known):
                rows.append([n, round(k)])
            else:
                gone.append(f"{k}: {n[:60]}")
        if len(rows) > 1:
            plus = {k > 0 for _, k in rows}
            groups.append({"h": tidy(g.get("nazwa")), "l": rows, **({"zn": 1} if len(plus) > 1 else {"sl": 1} if g.get("slupki") and plus == {True} else {})})
    if groups:
        out["gr"] = groups[:4]
    return out, gone


def fitted(text: str) -> str:
    """A year's budget has 70 pages of tables: its articles, the line of each area of spending, and the justification."""
    if len(text) <= MOST:
        return text
    areas = [ln for ln in text.split("\n") if re.match(r"\s*\d{3}\s+[A-ZŻŹĆŁŚÓa-z][^\d]{5,90}\s[\d  .]+,\d\d\s*$", ln)]
    why = max(text.rfind("UZASADNIENIE"), text.rfind("Uzasadnienie"))
    return "\n".join([text[:60_000], "[…] Działy z tabel:", *areas[:200], "[…]", text[why:why + 90_000] if why > 60_000 else ""])


def tokens(text: str) -> int:
    """About how many the open model counts (within 8% on 11 documents): every digit and mark is one."""
    marks = len(re.findall(r"[^\w\s]|\d", text))
    return marks + round(len(re.sub(r"[\W\d]", "", text)) / 2.9)


def clip(text: str, most: int) -> str:
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


def once(text: str) -> str:
    """The draft repeats the resolution signed: each long line only the first time."""
    seen: set[str] = set()
    out = []
    for ln in text.split("\n"):
        k = re.sub(r"\s+", " ", ln).strip()
        if len(k) > 40 and k in seen:
            continue
        seen.add(k)
        out.append(ln)
    return "\n".join(out)


def parts(text: str, most: int) -> list[str]:
    """The text cut between lines into pieces that each fit."""
    out, now, size = [], [], 0
    for ln in (x for line in text.split("\n") for x in (re.findall(r".{1,4000}", line) or [""])):
        n = tokens(ln)
        if now and size + n > most:
            out.append("\n".join(now))
            now, size = [], 0
        now.append(ln)
        size += n
    return [*out, "\n".join(now)]


def noted(ai, title: str, text: str, room: int, prompt: str = NOTES) -> str | None:
    """A long document read whole, a part at a time: the facts and amounts of each."""
    pieces, out = parts(text, room - tokens(prompt) - 200), []
    for n, piece in enumerate(pieces, 1):
        ans = ai.ask_info(prompt.format(n=n, all=len(pieces), title=title[:300], text=piece), NOTES_SCHEMA)
        if ans is None:
            return None
        out.append("\n".join([f"=== Z części {n} z {len(pieces)} ===", *(str(f) for f in (ans.get("fakty") or [])[:12]),
                              *(f"{k.get('nazwa')}: {k.get('kwota')} zł" for k in (ans.get("kwoty") or [])[:15])]))
    return "\n\n".join(out)


PAPER = """To jest część {n} z {all} długiego pisma w sprawie, o którą radny pytał miasto Tarnów: „{title}”. Wypisz z niej to, co potrzebne, żeby potem wyjaśnić mieszkańcom, co miasto odpowiedziało i dlaczego.

- fakty: najwyżej 12 najważniejszych zdań: co miasto albo autor opinii ustalił, co zaleca albo odradza i dlaczego. Nazwy ulic i miejsc, liczby i daty dokładnie z tekstu.
- kwoty: najwyżej 15 najważniejszych pozycji z kwotą w złotych dokładnie taką jak w tekście.
Tylko to, co jest w tekście. Jeśli część nic nie wnosi (podpisy, puste tabele, formularze z samymi liczbami), zostaw puste listy.

{text}"""
_HEAD = re.compile(r"(?m)^(?==== .+ ===$)")
WHOLE = 2500  # characters of a paper's beginning: the city's letter itself, what comes after it is mostly attachments


def shorter(ai, title: str, text: str, room: int) -> str | None:
    """Several papers, each under its "=== … ===", made to fit: the longest ones are noted after their beginnings, the others stay as they
    are, and so do all the headings. Noted as one text the letters lost their numbers, and the model could not tell whose was which (letters
    462 and 508, 2.1.2027). None: no answer came. What cannot be made to fit comes back longer than room."""
    papers, done = [p for p in _HEAD.split(text) if p.strip()], set()
    while tokens("".join(papers)) > room:
        i = max((i for i in range(len(papers)) if i not in done and len(papers[i]) > 2 * WHOLE), key=lambda i: tokens(papers[i]), default=None)
        if i is None:
            break
        done.add(i)
        cut = papers[i].rfind("\n", 0, WHOLE) + 1 or WHOLE
        if (said := noted(ai, title, papers[i][cut:], ROOM, PAPER)) is None:
            return None
        papers[i] = f"{papers[i][:cut]}{said.replace('=== Z', '(Z').replace(' ===', ')')}\n\n"
    return "".join(papers)


def quick(ai) -> bool:
    """May the quick models still be asked in this run? Only one started by hand with an allowance for them (rada.build)."""
    return bool(getattr(ai, "info_daily_limit", 0)) and ai._info_lite_left() and any(m not in ai._exhausted for m in ai.models)


def write(ai, title: str, text: str, fallen: bool = False) -> tuple[dict | None, list[str]] | None:
    """None: no answer came (asked again in a later build). The quick models first where the run has them, with whole documents:
    the open one refuses a request that long, so it is not asked with it. fallen: the council rejected the draft."""
    if quick(ai):
        kept, ai.info_fallback = ai.info_fallback, []
        try:
            got = _write(ai, title, text, LONG, fallen)
        finally:
            ai.info_fallback = kept
        if got and got[0]:
            return got
        return _write(ai, title, text, ROOM, fallen) or got  # no answer, or one rejected twice: the open model's
    return _write(ai, title, text, ROOM, fallen)


def _write(ai, title: str, text: str, room: int, fallen: bool) -> tuple[dict | None, list[str]] | None:
    money = bool(MONEY.search(title))
    text = fitted(text) if money else text
    known = numbers(text)  # a slip in the minutes' title ("na lata 2025-2037" of a paper for 2026-2037) is not to be copied
    title = re.sub(r"\d{4,}", lambda m: m[0] if float(m[0]) in known else "…", title)
    ask = lambda t: PROMPT.format(title=title[:600], text=t, points=MONEY_POINTS if money else OTHER_POINTS, groups=MONEY_GROUPS if money else OTHER_GROUPS) + (FALLEN if fallen else "")  # noqa: E731
    read = text
    if tokens(ask(read)) > room:
        read = once(read)
    for _ in range(3):  # the notes of a very long one may need reading in parts themselves
        if tokens(ask(read)) <= room:
            break
        if (read := noted(ai, title, read, room)) is None:
            return None
    lost: list[str] = []
    for _ in range(2):  # one rejected whole is asked for once more, told what was wrong with it
        bad = [b for b in dict.fromkeys(g.split(":")[0] for g in lost) if b != PASSED]
        ans = ai.ask_info(ask(read) + (REJECTED.format(bad="; ".join(bad)[:200]) if bad else "") + (AS_IF if any(g.startswith(PASSED) for g in lost) else ""), SCHEMA)
        if not ans:
            return None
        if not money:
            ans["grupy"] = []
        out, gone = checked(ans, text, fallen)
        lost += gone
        if out or not gone:
            break
    return out, lost
