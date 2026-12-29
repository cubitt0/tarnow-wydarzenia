"""What a member's votes of one year say: written once, when the year's last minutes are out, by the open model from every vote
of theirs and from what it wrote of the years before, and kept (stan.json, "lata"). Each statement names the votes it stands
on; code checks those and the member's other votes of the topic, and leaves out what they do not bear out (checked()).
How often a member votes with the president, the club or the majority is only ever counted (web/rada.js), never written by the
model: on 28.12.2026 it called 7 votes of 16 "most"."""

from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import date

from . import opis
from .tematy import NAMES

log = logging.getLogger(__name__)

VERSION = "1"
LEAST = 20  # votes in the year, for a summary to say anything
WAIT = (4, 1)  # minutes not out by then are not waited for
ANSWER = {"Z": "ZA", "P": "PRZECIW", "W": "WSTRZYMANIE SIĘ", "B": "bez głosu", "N": "nieobecność"}
SIDES = ("prezydent", "własny klub", "inny klub", "przewodniczący lub komisja rady", "inni")

PROMPT = """Napisz mieszkańcom Tarnowa, co mówią głosy jednej osoby z Rady Miejskiej w {year} roku. Masz wszystkie jej głosy nad uchwałami z tego roku.

Jak czytać dane:
- Uchwały ważne dla obrazu tej osoby to te, które PODZIELIŁY radę. Jednomyślne głosy mówią mało: prawie wszyscy głosują wtedy tak samo.
- „ZA” przy skardze albo petycji często znaczy odmowę. Sprawdź „głos za znaczy”.
- Szukaj powtarzających się rzeczy: tematów, wydatków, inwestycji, opłat, szkół, osiedli, środowiska.
- Zanim napiszesz „zwykle”, sprawdź WSZYSTKIE głosy z tego tematu. Jeśli są podzielone, nie pisz o tym albo napisz, że są różne.

Zasady:
- Opieraj się tylko na danych poniżej. Nie zgaduj powodów, poglądów ani charakteru. Pisz „głosy wskazują”, „zwykle”, „raczej”, nigdy „uważa” ani „chce”.
- Nie oceniaj. Nie chwal i nie krytykuj. Nie pisz o nieobecnościach: powodów nie znamy.
- Bądź konkretny: nazwij sprawy (np. „nowe zespoły przedszkoli”, „opłata za śmieci”), a nie „różne uchwały”.
- Proste, krótkie zdania. Bez języka urzędowego i bez myślników w zdaniach. Pisz tak, żeby zdanie pasowało do kobiety i mężczyzny: „głosy”, „ta osoba”, bez nazwiska.
- Nie pisz o prezydencie, o klubie, o większości rady ani o tym, jak często ta osoba się z nimi zgadza. To liczymy osobno.
- Nie pisz, że ta osoba popiera większość uchwał: prawie każdy tak głosuje.
- Każde stwierdzenie ma „dowody”: numery głosowań z listy, które je pokazują, od 2 do 6 (w polu wazne wystarczy 1), w tym co najmniej jedno z tych, które podzieliły radę. Bez dowodów go nie pisz. Numerów nie wpisuj w zdania.
- Jeśli czegoś w głosach nie widać, zostaw pustą listę albo pusty tekst. Mniej, ale prawdziwie.

Pola odpowiedzi:
- skrot: 1 do 3 zdań: jakie sprawy wyróżniają ten rok w głosach tej osoby.
- popiera: do 4 rzeczy, które ta osoba zwykle popiera (dowody: głosy, w których je poparła).
- odrzuca: do 4 rzeczy, których zwykle nie popiera (dowody: głosy, w których ich nie poparła).
- wazne: do 3 rzeczy, które wyglądają na ważne dla tej osoby, bo głosuje w nich stale tak samo także wtedy, gdy rada jest podzielona.
- zmiana: co zmieniło się w głosach wobec wcześniejszych lat, w jakich sprawach. {change}
W listach: nazwa (2 do 6 słów), opis (jedno lub dwa zdania), dowody.

Osoba: {who}
Klub: {club}

Podsumowanie liczb z {year} roku:
{facts}

Wcześniejsze podsumowania tej osoby:
{before}

Głosowania, które podzieliły radę:
{split}

Pozostałe głosowania, prawie jednomyślne:
{rest}"""

_LIST = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"nazwa": {"type": "STRING"}, "opis": {"type": "STRING"}, "dowody": {"type": "ARRAY", "items": {"type": "INTEGER"}}},
                                    "required": ["nazwa", "opis", "dowody"]}}
_ONE = {"type": "OBJECT", "properties": {"opis": {"type": "STRING"}, "dowody": {"type": "ARRAY", "items": {"type": "INTEGER"}}}, "required": ["opis", "dowody"]}
SCHEMA = {"type": "OBJECT", "properties": {"skrot": {"type": "STRING"}, "popiera": _LIST, "odrzuca": _LIST, "wazne": _LIST, "zmiana": _ONE},
          "required": ["skrot", "popiera", "odrzuca", "wazne", "zmiana"]}
COUNTED = re.compile(r"prezydent|klub|większoś|zgodnoś|rzadko głosuje|przewodnicząc", re.I)  # said by numbers only
NOT_SAID = re.compile(r"nieobecn|unika|lekcewa|leniw|nie przychodz|\buważa|\bchce\b|\bnienawi|skrajn|radykaln", re.I)  # no motives, no verdicts


def ready(year: str, today: str, announced: list[dict]) -> bool:
    """The year is over and none of its sessions still waits for minutes (or it is April: they will not be waited for)."""
    return year < today[:4] and (not any(n["d"].startswith(year) for n in announced) or date.fromisoformat(today) >= date(int(year) + 1, *WAIT))


def split(g: str) -> bool:
    return min(g.count("Z"), g.count("P") + g.count("W")) >= 3


def side(v: dict, club: str | None, clubs: list[dict]) -> str:
    i = v.get("in")
    if not i:
        return SIDES[4]
    if i["t"] == "klub":
        return SIDES[1] if clubs[i["k"]]["s"] == club else SIDES[2]
    return SIDES[0] if i["t"] == "prez" else SIDES[3] if i["t"] in ("przew", "wice", "kom") else SIDES[4]


def majority(g: str, mates: list[int]) -> str | None:
    top = Counter(g[i] for i in mates if g[i] in "ZPW").most_common(2)
    return top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else None


def facts(votes: list[dict], me: int, mates: list[int], club: str | None, clubs: list[dict]) -> str:
    said = [v for v in votes if v["g"][me] in "ZPW"]
    hard = [v for v in said if split(v["g"])]
    c = Counter(v["g"][me] for v in said)
    out = [f"- głosy nad uchwałami: {len(said)}, w tym za {c['Z']}, przeciw {c['P']}, wstrzymanie się {c['W']}"]
    if len(mates) > 1:
        other = [v for v in hard if (m := majority(v["g"], mates)) and m != v["g"][me]]
        out.append(f"- w sprawach, które podzieliły radę ({len(hard)}), inaczej niż większość klubu: {len(other)}")
    for s in SIDES:
        of = [v for v in hard if side(v, club, clubs) == s]
        if of:
            out.append(f"- sprawy dzielące radę, projekt zgłosił {s}: {len(of)}, głos za: {sum(v['g'][me] == 'Z' for v in of)}")
    return "\n".join(out)


def line(n: int, v: dict, me: int, mates: list[int], whole: bool) -> str:
    ai, g = v.get("ai") or {}, v["g"]
    bits = [f"#{n}", ", ".join(NAMES[t] for t in v["te"]) or "inne", f"głos: {ANSWER[g[me]]}"]
    if whole:
        m = majority(g, mates) if len(mates) > 1 else None
        bits += [f"klub: {ANSWER[m]}"] if m else []
        bits += [f"rada: {g.count('Z')} za, {g.count('P')} przeciw, {g.count('W')} wstrzymań", "przyjęta" if v["ok"] else "odrzucona", f"zgłosił: {(v.get('in') or {}).get('n', 'nie podano')}"]
    text = " | ".join([*bits, v["t"]])
    if whole:
        text += f". {ai['o']}" if ai.get("o") else ""
        text += f" (głos za znaczy: {ai['za']}; przeciw: {ai['pr']})" if ai.get("za") else ""
    return text


def before(kept: dict[str, dict]) -> str:
    """The years already written, as the model gets them."""
    out = []
    for year, a in sorted(kept.items()):
        out.append(f"{year}: {a['o']}")
        for k, head in (("po", "popiera"), ("od", "nie popiera"), ("wa", "ważne")):
            out += [f"  {head}: {x['t']}. {x['d']}" for x in a.get(k, [])]
    return "\n".join(out) or "brak, to pierwszy rok"


def against(listed: list[dict], named: list[int], me: int, codes: str) -> str | None:
    """What speaks against "usually": in the topics most of the named votes share, the member's votes on which the council was
    divided go the other way too often."""
    topics = Counter(t for n in named for t in listed[n - 1]["te"])
    for t in (t for t, c in topics.items() if c * 2 > len(named)):
        of = [v["g"][me] in codes for v in listed if t in v["te"] and split(v["g"])]
        if len(of) >= 3 and sum(of) < .6 * len(of):
            return f"{sum(of)} of {len(of)} on {t}"
    return None


def checked(ans: dict, listed: list[dict], me: int, first: bool, given: str) -> tuple[dict | None, list[str]]:
    """(the summary, what was left out). What a member supports must be borne out by votes for it, what they reject by votes
    against or withheld; every number must be in what the model was given."""
    known, gone = opis.numbers(given), []
    tidy = lambda s: re.sub(r"\s*\(?#\d+(?:, ?#?\d+)*\)?", "", re.sub(r"\s+", " ", opis.latin(str(s or "")))).strip()  # noqa: E731

    def says(text: str) -> bool:
        if bad := (NOT_SAID.search(text) and "a verdict or a motive") or (COUNTED.search(text) and "counted, not written") or opis.unknown(text, known) or opis.foreign(text):
            gone.append(f"{bad}: {text[:90]}")
        return not bad

    def proof(x: dict, codes: str) -> list[int]:
        """The votes named, if most of them were cast that way; those cast otherwise are taken off."""
        named = [n for n in dict.fromkeys(x.get("dowody") or []) if isinstance(n, int) and 0 < n <= len(listed)]
        good = [n for n in named if listed[n - 1]["g"][me] in codes]
        return good[:6] if good and len(good) * 2 > len(named) else []

    def items(k: str, codes: str, most: int, least: int = 2) -> list[dict]:
        out = []
        for x in ans.get(k) or []:
            t, d = tidy(x.get("nazwa")).rstrip("."), tidy(x.get("opis"))
            if not t or not d or not says(f"{t}. {d}"):
                continue
            p = proof(x, codes)
            if len(p) >= least and any(split(listed[n - 1]["g"]) for n in p) and not (least > 1 and against(listed, p, me, codes)):
                out.append({"t": t[:1].upper() + t[1:], "d": d, "v": p})
            else:
                gone.append(f"votes do not show it ({p}{', ' + str(against(listed, p, me, codes)) if p else ''}): {k}: {t}")
        return out[:most]
    out = {"o": " ".join(s for s in re.split(r"(?<=[.!?])\s+", tidy(ans.get("skrot"))) if s and says(s)),  # a sentence at a time
           "po": items("popiera", "Z", 4), "od": items("odrzuca", "PW", 4), "wa": items("wazne", "ZPW", 3, 1)}
    x = ans.get("zmiana") or {}
    d = tidy(x.get("opis"))
    if d and not first and says(d) and len(p := proof(x, "ZPW")) > 1:
        out["zm"] = {"d": d, "v": p}
    if not (out["po"] or out["od"]):  # a picture of a year needs more than one matter
        out["o"] = ""
    return (out if out["po"] or out["od"] or out["wa"] else None), gone


def write(ai, who: str, club: str, year: str, votes: list[dict], me: int, mates: list[int], own: str | None, clubs: list[dict], kept: dict[str, dict]) -> tuple[dict | None, list[str], list[dict]] | None:
    """(the summary, what was left out, the votes its numbers mean), or None when no answer came."""
    mine = [v for v in votes if v["g"][me] in "ZPW"]
    listed = [v for v in mine if split(v["g"])]
    rest = [v for v in mine if not split(v["g"])]
    n = len(listed)
    listed += rest
    ask = lambda split, rest: PROMPT.format(  # noqa: E731
        year=year, who=who, club=club or "bez klubu", facts=facts(votes, me, mates, own, clubs), before=before(kept),
        change="To pierwszy rok tej osoby w danych: zostaw pusty tekst." if not kept else "Porównaj z wcześniejszymi podsumowaniami. Jeśli nic się nie zmieniło, napisz to jednym zdaniem.",
        split="\n".join(split) or "brak", rest="\n".join(rest) or "brak")
    whole = [line(i, v, me, mates, True) for i, v in enumerate(listed[:n], 1)]
    short = [line(i, v, me, mates, False) for i, v in enumerate(rest, n + 1)]
    for most in (400, 160, 110, 80):  # letters of a line: every vote stays, a long title is cut when the model would refuse the whole
        given = ask([ln if most == 400 else opis.clip(ln, most * 3) for ln in whole], [opis.clip(ln, most) for ln in short])
        if opis.tokens(given) <= opis.ROOM:
            break
    ans = ai.ask_info(given, SCHEMA)
    if not ans:
        return None
    out, gone = checked(ans, listed, me, not kept, given)
    return out, gone, listed
