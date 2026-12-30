"""What councillors say at the sessions: their speeches cut out of the minutes, by the points of the agenda, and one sentence
of each written by the model.

The minutes write whoever speaks at the start of a line, "Radna Anna Kowalska: …", and the point as "Ad. 7)". A speech ends
where anybody else begins, a guest or a director too, or where the minutes go on telling what happened."""

from __future__ import annotations

import hashlib
import logging
import re

from . import opis
from .protokol import NAME, clean, cut, fold, short

log = logging.getLogger(__name__)

LEAST = 40  # words of a speech; a shorter one is a question about order or a thank you
VERSION = "1"
LONGEST = 260  # letters of the sentence
TRIES = 3

SPEAKER = re.compile(rf"(?m)^[ \t]*((?:[A-ZŻŹĆŁŚÓĄĘŃ][^:.?!;()„”]{{1,170}}?\s)?({NAME.pattern}))\s*:(?=\s)")
POINT = re.compile(r"(?m)^[ \t]*Ad\. ?(\d{1,2})\.?\)?\s*((?:\[[^\]]{1,6}\]\s*)?[A-ZŁŚŻŹĆ„][\s\S]{8,420}?)(?=\s(?:Projekt uchwały|Przewodnicząc|Wiceprzewodnicz|Radn[ya] |Prezydent |Opinia |Materiał|Głosów|Do |W |Pan |Zał|[–-]? ?zał\.)|$(?![\s\S]))")
# the minutes' own words after a speech
TOLD = re.compile(r"(?:Głosów w dyskusji|Więcej głosów|Innych głosów|Brak (?:innych )?głosów|Nikt więcej|Przystąpiono do|Ad\. ?\d|Uchwała Nr [XLVIC]+\s*/|Na tym )|[-–]{2,} ?PRZERWA|"
                  r"(?<=[.?!…”] )(?:Wice)?[Pp]rzewodnicząc[ay] (?:Rady|obrad|[A-Z])[^.:]{0,90}?\b(?:ogłosił|poinformował|otworzył|zamkn|stwierdził|udzielił|poddał|zarządził|odczytał|zaproponował|podziękował|przekazał)")


def _lines(text: str) -> str:
    """Words broken at the end of a line put together; a hyphen of its own stays ("100-lecie", "Bora-Komorowskiego")."""
    return re.sub(r"(\w)-[ \t]*\n\s*(\w)", lambda m: m[1] + ("-" if m[2].isupper() or m[1].isdigit() else "") + m[2], text)


def heading(said: str) -> str:
    """The title of a point nobody voted on."""
    t = re.sub(r"^(?:\[[^\]]+\]\s*)+", "", " ".join(said.split()))
    f = fold(t)
    if "porzadku obrad" in f:
        return "Zmiany w porządku obrad"
    if re.match(r"(?:zapytania|interpelacje|wolne wnioski|wnioski i oswiadczenia)", f):
        return "Zapytania i wolne wnioski"
    t = re.split(r"\s*[–-]\s*(?:podjęcie|dyskusj|zał\.)", t)[0]
    t = re.split(r"(?<=\d)\. | r\. (?=[A-ZŚŻŁ])|(?<=[a-ząćęłńóśźż]{4})\. (?=[A-ZŚŻŁ])|\.$", t)[0]
    return cut(short(t) or t, 150)


def parse(raw: str, names: list[str]) -> list[dict]:
    """The points of a session at which councillors spoke: [{ad: its number, t: its title, nr: [resolutions], kto: {name: [speeches]},
    prow: [who spoke only as the one presiding]}]."""
    text = _lines(raw.replace("\f", "\n"))
    points = []
    for m in POINT.finditer(text):
        if int(m[1]) not in {p[1] for p in points}:  # the same number again: the point goes on
            points.append((m.start(), int(m[1]), m[2]))
    heads = list(SPEAKER.finditer(text))
    by: dict[int, dict] = {}
    for i, h in enumerate(heads):
        who = " ".join(h[2].split())
        name = next((n for n in names if fold(who) == fold(n) or fold(who).endswith(" " + fold(n)) or sorted(fold(who).split()) == sorted(fold(n).split())), None)
        role = " ".join((h[1] or "").split())
        if not name or re.search(r"Prezydent|Skarbnik|Sekretarz|Dyrektor|Prezes", role) or not re.search(r"[Rr]adn[ya]|[Pp]rzewodnicząc", role):
            continue  # one who left the council speaks later as a deputy of the president
        body = text[h.end():heads[i + 1].start() if i + 1 < len(heads) else h.end() + 6000]
        body = clean(body)
        body = body[:m.start()] if (m := TOLD.search(body)) else body
        body = body.strip(" -–")
        if len(body.split()) < LEAST:
            continue
        k = max((j for j, p in enumerate(points) if p[0] < h.start()), default=None)
        if k is None:
            continue
        at = by.setdefault(k, {"kto": {}, "nie": set()})
        at["kto"].setdefault(name, []).append(body)
        if not re.match(r"(?:Wice)?przewodnicząc", role, re.I) or re.search(r"[Kk]omisj|[Kk]lub", role):
            at["nie"].add(name)
    out = []
    for k, x in by.items():
        seg = text[points[k][0]:points[k + 1][0] if k + 1 < len(points) else len(text)]
        nrs = [re.sub(r"\s", "", n) for n in re.findall(r"Uchwała Nr ([XLVIC]+\s*/\s*\d+\s*/\s*20\d\d)", seg)]
        out.append({"ad": points[k][1], "t": heading(points[k][2]), "nr": list(dict.fromkeys(nrs)), "kto": x["kto"], "prow": [n for n in x["kto"] if n not in x["nie"]]})
    return out


PROMPT = """To wypowiedzi z sesji Rady Miejskiej w Tarnowie, z punktu obrad: „{title}”. Dla każdej osoby napisz mieszkańcom JEDNO zdanie o tym, co powiedziała.

Zasady:
- Do 160 znaków. Prosty, codzienny język, czas teraźniejszy, trzecia osoba, na przykład: „Pyta, dlaczego remont ma kosztować więcej niż zapowiadano.”, „Popiera program, bo daje pracę opiekunom.”, „Proponuje, żeby spółki co kwartał pokazywały wyniki.”
- Najważniejsza myśl tej osoby: o co pyta, co proponuje, co popiera albo krytykuje i dlaczego. Zdanie ma być zrozumiałe bez czytania wypowiedzi.
- Nie zaczynaj od imienia, nazwiska ani od słów „radny”, „radna”, „osoba”. Nie pisz „mówi o”, „odnosi się do”, tylko co konkretnie twierdzi.
- Tylko to, co jest w wypowiedzi. Nic nie zgaduj, nie oceniaj, nie chwal i nie wyśmiewaj. Żart albo ironii nie bierz dosłownie. Zarzut wobec kogoś podaj jako zdanie tej osoby („Zarzuca prezydentowi, że…”), nie jako fakt.
- Liczby i kwoty tylko takie jak w wypowiedzi.
- Nie podawaj nazwisk mieszkańców ani innych osób prywatnych.
- Jeśli ktoś tylko prowadzi obrady, dziękuje, wita gości albo prosi o głos, zostaw pusty tekst.

{speeches}"""
SCHEMA = {"type": "OBJECT", "properties": {"osoby": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"nr": {"type": "INTEGER"}, "zdanie": {"type": "STRING"}}, "required": ["nr", "zdanie"]}}}, "required": ["osoby"]}


def source(texts: list[str]) -> str:
    return VERSION + hashlib.sha1("\n".join(texts).encode()).hexdigest()[:8]


def good(said: str, name: str, text: str) -> str | None:
    """What is wrong with a sentence."""
    if len(said) > LONGEST:
        return "too long"
    if opis.foreign(said):
        return "letters of another alphabet"
    if bad := opis.unknown(said, opis.numbers(text)):
        return "not said: " + ", ".join(bad)
    if fold(name) in fold(said) or re.match(r"(?:radn[yaie]|osoba|pani? )\b", said, re.I):
        return "starts with who speaks"
    return None


def write(ai, title: str, speakers: list[tuple[str, list[str]]]) -> tuple[dict[str, str], list[str]] | None:
    """({name: the sentence, "" of one with nothing to tell}, what did not pass the checks). None: no answer came."""
    room = opis.ROOM - opis.tokens(PROMPT) - opis.tokens(title) - 300
    read = []
    for n, texts in speakers:
        t = "\n".join(texts)
        if opis.tokens(t) > room and (t := opis.noted(ai, title, t, opis.ROOM)) is None:
            return None
        read.append((n, t))
    groups, size = [[]], 0
    for n, t in read:  # as many people in one request as fit
        k = opis.tokens(t) + 20
        if groups[-1] and size + k > room:
            groups.append([])
            size = 0
        groups[-1].append((n, t))
        size += k
    out, gone = {}, []
    whole = dict((n, "\n".join(x)) for n, x in speakers)
    for g in groups:
        ans = ai.ask_info(PROMPT.format(title=title[:300], speeches="\n\n".join(f"=== OSOBA {i} ===\n{t}" for i, (_, t) in enumerate(g, 1))), SCHEMA)
        if not ans:
            return None
        said = {x.get("nr"): " ".join(str(x.get("zdanie") or "").split()) for x in ans.get("osoby") or [] if isinstance(x, dict)}
        for i, (n, _) in enumerate(g, 1):
            if i not in said:
                continue
            s = opis.latin(said[i])
            if s and (bad := good(s, n, whole[n])):
                gone.append(f"{n}: {bad}: {s[:80]}")
                continue
            out[n] = s
    return out, gone
