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
from .protokol import fold
from .tematy import NAMES

log = logging.getLogger(__name__)

VERSION = "1"
LEAST = 20  # votes in the year, for a summary to say anything
WAIT = (4, 1)  # minutes not out by then are not waited for
ANSWER = {"Z": "ZA", "P": "PRZECIW", "W": "WSTRZYMANIE SIĘ", "B": "bez głosu", "N": "nieobecność"}
USUALLY = .8  # of the votes on a matter, for "usually" (owner, 30.12.2026)
NEARLY_ALL = .8  # of the others voting the same, and it says nothing of one person
PLAIN = {"tarno", "miast", "miejs", "lata", "latac", "roku", "zmian", "nowe", "nowy", "nowa", "nowyc", "spraw", "rada", "rady", "oraz", "przez", "przy", "zasad", "dla"}  # words of any title, cut to 5 letters
SIDES = ("prezydent", "własny klub", "inny klub", "przewodniczący lub komisja rady", "inni")

PROMPT = """Napisz mieszkańcom Tarnowa, co mówią głosy jednej osoby z Rady Miejskiej w {year} roku. Masz wszystkie jej głosy nad uchwałami z tego roku.

Jak czytać dane:
- Uchwały ważne dla obrazu tej osoby to te, które PODZIELIŁY radę. Jednomyślne głosy mówią mało: prawie wszyscy głosują wtedy tak samo.
- „ZA” przy skardze albo petycji często znaczy odmowę. Sprawdź „głos za znaczy”.
- Szukaj powtarzających się rzeczy: tematów, wydatków, inwestycji, opłat, szkół, osiedli, środowiska.
- Zanim napiszesz „zwykle”, sprawdź WSZYSTKIE głosy z tego tematu, także te prawie jednomyślne. Jeśli mniej niż 8 na 10 jest takich samych, nie pisz o tym albo napisz, że są różne.

Zasady:
- Opieraj się tylko na danych poniżej. Nie zgaduj powodów, poglądów ani charakteru. Pisz „głosy wskazują”, „zwykle”, „raczej”, nigdy „uważa” ani „chce”.
- Nie oceniaj. Nie chwal i nie krytykuj. Nie pisz o nieobecnościach: powodów nie znamy.
- Bądź konkretny: nazwij sprawy (np. „nowe zespoły przedszkoli”, „opłata za śmieci”), a nie „różne uchwały”, „budżet miasta” ani „sprawy osiedli”: o tym głosują wszyscy.
- Najpierw szukaj spraw, w których głos tej osoby jest inny niż głos jej klubu albo większości rady. To one odróżniają ją od innych.
- Proste, krótkie zdania. Bez języka urzędowego i bez myślników w zdaniach. Pisz tak, żeby zdanie pasowało do kobiety i mężczyzny: „głosy”, „ta osoba”, bez nazwiska.
- Nie pisz o prezydencie, o klubie, o większości rady ani o tym, jak często ta osoba się z nimi zgadza. To liczymy osobno.
- Nie pisz, że ta osoba popiera większość uchwał: prawie każdy tak głosuje.
- Każde stwierdzenie ma „dowody”: numery głosowań z listy, które je pokazują, od 2 do 6, w tym co najmniej jedno z tych, które podzieliły radę. Bez dowodów go nie pisz. Numerów nie wpisuj w zdania.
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
MOTIVE = re.compile(r"\bunika|lekcewa|leniw|nie przychodz|\buważa|\bchce\b|\bnienawi|skrajn|radykaln", re.I)  # no motives, no verdicts
NOT_SAID = re.compile(rf"nieobecn|{MOTIVE.pattern}", re.I)


_NO = r"sprzeciw|odrzuc|odm[oó]w|uchyl|unieważn|znies|likwid|końc|koniec|zakończ|rezygn"
REFUSAL = re.compile(_NO, re.I)  # titles of resolutions that say no to something
AGAINST_IT = re.compile(rf"przeciw\w*\s+(?:\w+\s+){{0,2}}(?:uchwa|stanowisk|projekt|{_NO})", re.I)  # "przeciw uchwale…", "przeciw likwidacji…"
CONSENT = re.compile(r"\bzgod\w* na\b", re.I)
AGAINST_NO = re.compile(rf"przeciw\w*\s+(?:\w+,?\s+){{0,5}}(?:{_NO})", re.I)  # "przeciw uchwale, która odrzucała…"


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
        out.append(f"{year}: {a.get('o', '')}")  # taken back from the live page, it has no opening
        for k, head in (("po", "popiera"), ("od", "nie popiera"), ("wa", "ważne")):
            out += [f"  {head}: {x['t']}. {x['d']}" for x in a.get(k, [])]
    return "\n".join(out) or "brak, to pierwszy rok"


def stems(title: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{4,}", fold(title))} - PLAIN


def matter(named: list[dict], votes: list[dict]) -> list[dict]:
    """The votes on the same matter as those named: a word that half of the named titles share (at least two), and the topics most
    of them have. A topic alone is too wide (45 of the 149 resolutions of 2025 were "budżet"): it counts only when the named
    votes have no word in common."""
    said = Counter(w for v in named for w in stems(v["t"]))
    key = {w for w, c in said.items() if c > 1 and c * 2 >= len(named)}
    top = {t for t, c in Counter(t for v in named for t in v["te"]).items() if c * 2 > len(named)}
    return [v for v in votes if any(v is x for x in named) or ((not key or stems(v["t"]) & key) and (top <= set(v["te"]) if top else key))]


def against(named: list[dict], votes: list[dict], me: int, codes: str) -> str | None:
    """What speaks against a statement of what one usually does: a single vote, the member's other votes of the year on the same
    matter (the unanimous ones too: on 30.12.2026 "always against changes to the budget" stood by 12 votes of 18 for them),
    or that nearly the whole council voted so."""
    if len(named) < 2:
        return "one vote"
    of = [v["g"][me] in codes for v in matter(named, votes) if v["g"][me] in "ZPW"]
    if sum(of) < USUALLY * len(of):
        return f"{sum(of)} of {len(of)} on the matter"
    others = [[v["g"][j] in codes for v in named if v["g"][j] in "ZPW"] for j in range(len(named[0]["g"])) if j != me]
    others = [o for o in others if o]
    same = sum(sum(o) * 2 > len(o) for o in others)
    return f"{same} of {len(others)} others voted so" if others and same >= NEARLY_ALL * len(others) else None


def turned(text: str, given: list[tuple[dict, str]]) -> bool:
    """A vote against a resolution that itself refuses something, told as being against that thing: on 30.12.2026 a club that voted
    down an objection to a crematorium was said to object to it. And the other way round: a vote against a plan told as "against a
    resolution that rejected the plan". given: [(vote, the answer)]."""
    if AGAINST_NO.search(text) and any(a == "P" for _, a in given) and not any(a == "P" and REFUSAL.search(v["t"] + v.get("full", "")) for v, a in given):
        return True
    if not any(a == "P" and (REFUSAL.search(v["t"]) or ((v.get("ai") or {}).get("za") or "").startswith("sprzeciw")) for v, a in given):
        return False
    if CONSENT.search(text):  # not to object is not yet to allow
        return True
    rest = re.sub(r"(?i)nie poparł\w*\s+(?:\w+\s+){0,3}sprzeciw\w*", "", text)  # "nie poparła sprzeciwu wobec budowy" is just what the vote was
    if rest != text and any(a == "P" and not REFUSAL.search(v["t"]) for v, a in given):  # the other "against" of the sentence is another vote's
        return False
    text = rest
    return bool(re.search(r"przeciw", text, re.I)) and not AGAINST_IT.search(text)


def meant(v: dict, answer: str) -> str:
    """What one answer meant, so that nobody has to turn a double "no" around themselves."""
    ai = v.get("ai") or {}
    return f" ({'głos za' if answer == 'Z' else 'głos przeciw'} oznaczał: {ai['za' if answer == 'Z' else 'pr']})" if answer in "ZP" and ai.get("za") and ai.get("pr") else ""


def leaning(named: list[dict], me: int) -> str:
    return "Z" if sum(v["g"][me] == "Z" for v in named) * 2 > len(named) else "PW"


def sift(year: dict | None, votes: list[dict], in_year: list[dict], me: int) -> tuple[dict, list[str]]:
    """(what of a written year the page shows, what it does not): asked of every summary at every build, so a stricter rule
    needs no new writing. The opening sentences and "what changed" name no votes that could bear them out, so they are not
    shown: the page counts instead (web/rada.js)."""
    out, gone, seen = {}, [], []
    for k, codes in (("po", "Z"), ("od", "PW"), ("wa", None)):
        for x in (year or {}).get(k, []):
            named = [votes[n] for n in x["v"]]
            bad = against(named, in_year, me, codes or leaning(named, me)) or (turned(f"{x['t']} {x['d']}", [(v, v["g"][me]) for v in named]) and "turned round")
            if not bad and k == "wa" and any(len(set(x["v"]) & s) * 2 >= len(x["v"]) for s in seen):
                bad = "said already"
            if bad:
                gone.append(f"{k}: {x['t']} ({bad})")
                continue
            seen.append(set(x["v"]))
            out.setdefault(k, []).append(x)
    return out, gone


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

    def items(k: str, codes: str, most: int) -> list[dict]:
        out = []
        for x in ans.get(k) or []:
            t, d = tidy(x.get("nazwa")).rstrip("."), tidy(x.get("opis"))
            if not t or not d or not says(f"{t}. {d}"):
                continue
            p = proof(x, codes)
            named = [listed[n - 1] for n in p]
            bad = against(named, listed, me, codes if k != "wazne" else leaning(named, me)) if p else "no votes"
            if not bad and any(split(v["g"]) for v in named):
                out.append({"t": t[:1].upper() + t[1:], "d": d, "v": p})
            else:
                gone.append(f"votes do not show it ({p}, {bad or 'the council was not divided'}): {k}: {t}")
        return out[:most]
    out = {"o": " ".join(s for s in re.split(r"(?<=[.!?])\s+", tidy(ans.get("skrot"))) if s and says(s)),  # a sentence at a time
           "po": items("popiera", "Z", 4), "od": items("odrzuca", "PW", 4), "wa": items("wazne", "ZPW", 3)}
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
