"""A few sentences about one member of the council, from everything the votes of the term say: their votes against their own
club, the points of their years (lata.py), how often they were there. Written by the open model after every session whose
minutes came out; the counting is done here, and each sentence names the lines it stands on. The model decides what is worth
saying, long absences too (owner, 30.12.2026); code only checks that it is so."""

from __future__ import annotations

import re
import statistics
from collections import Counter

from . import dziedziny, opis
from .lata import ANSWER, MOTIVE, majority, meant, split, turned
from .protokol import MONTHS
from .radar import TWIN, divided
from .tematy import NAMES
from .uchwaly import words

VERSION = "2"
LEAST = 20  # votes given, for anything to be said
MATTERS, EACH = 12, 2  # votes that divided the council the model gets, of one topic
MOST = 30  # votes against the club that the model gets, the rarest first
SENTENCES = (2, 5)
AGREED, SHARE = .9, 3  # a matter nearly everybody voted alike on says nothing of one person: each is given one in three of them
USUAL = 8  # points from the council's middle: such an attendance is not worth a sentence

PROMPT = """Napisz mieszkańcom Tarnowa krótki opis osoby z Rady Miejskiej: co ją wyróżnia na tle klubu i całej rady. Opisujesz całą kadencję od {since} do {until}.

Dostajesz ponumerowane dane. A: obecność, F: policzone fakty, P: sprawdzone punkty z poprzednich lat, G: głosy inne niż głos większości ({whose}), T: wszystkie głosy tej osoby, dziedzina po dziedzinie, i najważniejsze sprawy w każdej, S: głosy, które najbardziej podzieliły radę, I: projekty zgłoszone przez klub.

Jak wybierać:
- Napisz od 3 do 5 zdań, razem najwyżej 100 słów. Zacznij od tego, co najbardziej odróżnia tę osobę od innych.
- Sam zdecyduj, co jest warte wzmianki. Pomiń to, co można napisać o prawie każdym w radzie: że popiera większość uchwał, że głosowania dotyczyły budżetu albo osiedli.
- Porównaj obecność z resztą rady. Jeśli wyraźnie odbiega, na przykład ktoś opuścił wiele sesji z rzędu, to ważne dla mieszkańców: napisz o tym wprost, z liczbą sesji i datą. Jeśli jest zwyczajna, pomiń ją.
- Sprawy z dopiskiem „tak samo prawie cała rada” nie wyróżniają nikogo. Napisz najwyżej o jednej z nich. Resztę weź z tych, przy których rada albo klub głosowali różnie.
- Najlepsze są konkretne sprawy z głosów G: nazwij je i napisz, jaki był głos. Kilka głosów w podobnej sprawie połącz w jedno zdanie.
- Jeśli ta osoba głosuje jak klub zawsze albo prawie zawsze, napisz to krótko („zawsze” tylko wtedy, gdy nie ma ani jednego innego głosu, a wtedy nie „prawie”), a potem pokaż jej głosy w 3 do 5 różnych sprawach z T, S, G albo I.
- Pokaż pełny obraz. Przejrzyj każdą dziedzinę T, także te, w których rada była zgodna, i weź sprawy co najmniej z 3 różnych, i te, które ta osoba poparła, i te, które odrzuciła, jeśli takie są. Nie wybieraj samych opłat i podatków ani samych spraw miłych dla wszystkich. Co najmniej jedno zdanie niech mówi o sprawie, którą ta osoba poparła i która coś mieszkańcom dała, np. szkoła, przejście dla pieszych, pomoc dla seniorów.
- Przy opłatach, podatkach i dopłatach napisz też, czemu miały służyć, jeśli wiersz to mówi, np. „dopłata z budżetu, dzięki której opłata za śmieci nie rośnie”.

Zasady:
- Pisz tylko to, co jest w danych. Nie podawaj powodów ani ocen, nie zgaduj poglądów. Nigdy „uważa”, „chce”, „unika”, „lekceważy”.
- „Zwykle”, „stale”, „konsekwentnie” wolno napisać tylko na podstawie P albo F.
- Liczby pisz cyframi i tylko takie, które stoją w podanych wierszach. Nie licz sam.
- Nieobecność podaj jako suchy fakt, np. „Nieobecność na 5 ostatnich sesjach z rzędu, od 3 marca”, nie jako „wyróżnia się”.
- Proste, krótkie zdania, bez języka urzędowego i bez myślników. Bez nazwiska i tak, żeby pasowało do kobiety i mężczyzny: „głos przeciw”, „poparcie dla…”, „nieobecność”, „ta osoba poparła”. Nigdy samo „głosował”, „poparł”, „poparła”, „głosowała”.
- Pisz pełnymi zdaniami, w każdym ma być czasownik: „Ta osoba poparła…”, „Ta osoba wstrzymała się przy…”, „Razem z klubem ta osoba głosowała za…”, „Jej głos przeciw oznaczał…”. Nie pisz samych wyliczeń „Poparcie dla…”, „Głos przeciw…”, „Wstrzymanie się przy…”. Nie zaczynaj dwóch sąsiednich zdań tak samo.
- Najpierw dwa albo trzy zdania o tym, co ta osoba zrobiła inaczej niż {rest}. To, co głosowała tak jak wszyscy w klubie, zmieść w jednym, najwyżej dwóch zdaniach.
- Co znaczył głos, stoi po słowie „oznaczał”. Opieraj się na tym, nie na tytule. Kto głosował przeciw uchwale „Sprzeciw wobec budowy”, ten nie sprzeciwił się budowie: pisz wtedy „głos przeciw uchwale, która sprzeciwiała się budowie”.
- Tytuły spraw odmieniaj naturalnie, nie przepisuj ich w cudzysłowie.
- Każde zdanie ma „dowody”: oznaczenia wierszy, na których stoi, np. ["A2", "S5"]. Oznaczeń nie wpisuj w zdania.

Osoba: {who}
Klub: {club}

{lines}"""

SCHEMA = {"type": "OBJECT", "properties": {"zdania": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"tekst": {"type": "STRING"}, "dowody": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["tekst", "dowody"]}}}, "required": ["zdania"]}
REJECTED = "\n\nPoprzednia odpowiedź miała błędy, popraw je: {bad}"
HABIT = re.compile(r"zwykle|zazwyczaj|\bstale\b|konsekwentn|regularn|zawsze|często", re.I)
AWAY = re.compile(r"nieobecn|obecnoś|frekwenc|opuści|opuszcz", re.I)
GENDER = re.compile(r"\b(?:za)?(?:głosował|poparł|odrzucił|opuścił|wstrzymał|sprzeciwił|zgłosił|był)a?\b", re.I)
WHO = re.compile(r"\b(?:osob[aąęy]|klub|rad[ay]|większość|miasto)\b", re.I)  # "ta osoba poparła", "klub zgłosił" say nothing of anybody's sex
REST = re.compile(r"(?i),?\s*(?:(?:podczas |wtedy )?gdy|kiedy|choć|mimo że|\ba)\s+(?:cały |cała )?(?:większość|reszta|klub|rada)\b[^.,;]*")  # how the others voted, not this person
EMPTY = re.compile(r"koncentrowa|skupia|większość uchwał", re.I)
BURDEN = re.compile(r"podwyż|opłat|podat|dopłat", re.I)
MONEY = {"podatki", "budzet"}  # a text that names little else makes a club look as if it wanted nothing but charges
BESIDES = 2  # topics other than these, in a text that names charges


DID = r"(?:poparł|(?:za)?głosował|odrzucił|opuścił|wstrzymał|sprzeciwił|zgłosił)a?"
BARE = re.compile(rf"^{DID}\b|(?<=, a ){DID}\b", re.I)  # the verb of a sentence, or of its second half, with nobody before it


def nobody(text: str) -> str:
    """"Poparła dopłatę" says whether it is a man or a woman, and wrongly as often as not: "Ta osoba poparła dopłatę". The model writes so
    again when told, and four members were left without a text (31.12.2026). Any other such verb is left to be refused."""
    if WHO.search(text) or not BARE.search(text):
        return text
    text = re.sub(BARE, lambda m: f"ta osoba {m[0].lower()}{'' if m[0].endswith('a') else 'a'}", text, count=1)
    text = re.sub(rf"(?i)\b{DID}\b", lambda m: m[0] if m[0].endswith("a") else m[0] + "a", text)
    return text[0].upper() + text[1:]


def agreed(votes: list[dict], answer: str) -> bool:
    """Did nearly the whole council vote so?"""
    given = [x for v in votes for x in v["g"] if x in "ZPW"]
    return bool(given) and given.count(answer) >= AGREED * len(given)


def _day(d: str) -> str:
    y, m, x = d.split("-")
    return f"{int(x)} {MONTHS[int(m) - 1]} {y}"


def attendance(t: dict, i: int) -> dict | None:
    """Of the votes held since this person came: how many they were there for, the sessions missed whole, and how many of those
    in a row up to the last one (with the first day of them)."""
    by: dict[int, list[str]] = {}
    for v in t["V"]:
        if not v.get("taj") and v["g"][i] != "-":
            by.setdefault(v["s"], []).append(v["g"][i])
    if not by:
        return None
    days = sorted(by, key=lambda s: (t["S"][s]["d"], -s))
    gone = [all(x == "N" for x in by[s]) for s in days]
    row = next((k for k, x in enumerate(reversed(gone)) if not x), len(gone))
    of = [v["g"][i] for v in t["V"] if v["u"] and not v.get("taj") and v["g"][i] != "-"]
    return {"was": sum(x != "N" for x in of), "of": len(of), "missed": sum(gone), "sessions": len(days), "row": row, "since": t["S"][days[-row]]["d"] if row else ""}


def matters(votes: list[dict], i: int) -> list[dict]:
    """This person's votes on which the council was most divided: a few of every topic, each matter once."""
    out, count = [], Counter()
    for v in sorted((v for v in votes if v["g"][i] in "ZPW" and split(v["g"]) and not TWIN.search(v["t"] + v["full"])), key=lambda v: (-round(divided(v["g"]), 1), v["s"])):
        topic, w = min(v["te"] or ["inne"], key=lambda k: count[k]), words(v["t"])
        if len(out) < MATTERS and count[topic] < EACH and not any(len(w & words(o["t"])) >= .3 * len(w | words(o["t"])) for o in out):
            out.append(v)
            count[topic] += 1
    return out


def effects(v: dict) -> str:
    ai = v.get("ai") or {}
    return "".join(f" {head}: {ai[k][0]}" for k, head in (("plu", "Możliwa korzyść"), ("min", "Możliwy koszt")) if ai.get(k))


def lines(t: dict, i: int, notes: dict[str, list[dict]] | None = None) -> dict[str, tuple[str, dict | None]]:
    """{label: (the line as the model gets it, the vote it is, if one)}."""
    me, club = t["R"][i], t["K"][t["R"][i]["k"]]
    votes = [v for v in t["V"] if v["u"] and not v.get("taj")]
    said = [v for v in votes if v["g"][i] in "ZPW"]
    alone = club["s"] == "bez-klubu" or sum(r["k"] == me["k"] and not r.get("do") for r in t["R"]) < 3  # two have no majority
    mates = [j for j, r in enumerate(t["R"]) if alone or r["k"] == me["k"]]
    whose = "rady" if alone else "klubu"
    out: dict[str, tuple[str, dict | None]] = {}
    add = lambda k, text, v=None: out.__setitem__(f"{k}{sum(x[0] == k for x in out) + 1}", (text, v))  # noqa: E731

    a, others = attendance(t, i), [x for j, r in enumerate(t["R"]) if j != i and not r.get("do") and (x := attendance(t, j)) and x["of"]]
    if a and others:
        usual = a["row"] < 2 and abs(a["was"] * 100 / max(1, a["of"]) - statistics.median(x["was"] * 100 / x["of"] for x in others)) < USUAL
        add("A", f"{'zwyczajna, nie pisz o niej: ' if usual else ''}obecność przy {a['was']} z {a['of']} uchwał ({a['was'] * 100 // max(1, a['of'])}%); u połowy rady co najmniej {int(statistics.median(x['was'] * 100 / x['of'] for x in others))}%")
        half = int(statistics.median(x["missed"] for x in others))
        add("A", f"całe opuszczone sesje: {a['missed']} z {a['sessions']}; {f'u połowy rady najwyżej {half}' if half else 'co najmniej połowa rady nie opuściła ani jednej'}")
        if a["row"] > 1:
            add("A", f"nieobecność na {a['row']} ostatnich sesjach z rzędu, od {_day(a['since'])}; poza tą osobą tak długą nieobecność ma teraz: {sum(x['row'] >= a['row'] for x in others)}")
    c = Counter(v["g"][i] for v in said)
    add("F", f"głosy nad uchwałami: {len(said)}, w tym za {c['Z']}, przeciw {c['P']}, wstrzymanie się {c['W']}")
    other = [v for v in said if (m := majority(v["g"], mates)) and m != v["g"][i]]
    add("F", f"głos inny niż większość {whose}: {len(other)} z {len(said)}, tak samo: {sum(majority(v['g'], mates) == v['g'][i] for v in said)}{'' if other else f', czyli zawsze tak jak większość {whose}'}")
    if hard := [v for v in said if split(v["g"]) and (v.get("in") or {}).get("t") == "prez"]:
        add("F", f"projekty prezydenta, które podzieliły radę: za w {sum(v['g'][i] == 'Z' for v in hard)} z {len(hard)}")
    against = Counter(k for v in said if v["g"][i] in "PW" for k in v["te"])
    if against and (top := against.most_common(1)[0])[1] > 2:
        add("F", f"najwięcej głosów przeciw lub wstrzymań się w temacie {NAMES[top[0]]}: {top[1]} z {sum(top[0] in v['te'] for v in said)}")
    for y in me.get("lata", []):
        for k, head in (("po", "zwykle popiera"), ("od", "zwykle nie popiera")):
            for x in y.get(k, []):
                same = not alone and all((t["V"][n]["g"][j] == "Z") == (t["V"][n]["g"][i] == "Z") for n in x["v"] for j in mates if t["V"][n]["g"][j] in "ZPW")
                add("P", f"{y['y']}, {head}{' (tak samo cały klub)' if same else ''}: {x['t']}. {x['d']}", {"te": sorted({c for n in x["v"] for c in t["V"][n]["te"]})})
    for v in sorted(other, key=lambda v: v["g"].count(v["g"][i]))[:MOST]:
        g, m = v["g"], majority(v["g"], mates)
        add("G", f"{t['S'][v['s']]['d'][:4]}, głos: {ANSWER[g[i]]}, większość {whose}: {ANSWER[m]}, tak samo jak ta osoba: {g.count(g[i]) - 1} innych | {v['t']}.{meant(v, v['g'][i])} {(v.get('ai') or {}).get('o', '')}", v)
    shared = 0
    for topic, count, points in dziedziny.of_person(t, i, notes or {}):
        add("T", count, {"te": [topic]})
        for x in points:
            of = [t["V"][n] for n in x["v"]]
            if all_ := agreed(of, x["a"]):
                shared += 1
                if (shared + i) % SHARE:  # the same few everybody voted for stood in most texts (the seniors' free transport in 15 of 20, 31.12.2026)
                    continue
            add("T", f"{dziedziny.TOPICS[topic]}, {dziedziny.SAID[x['a']]} ({len(x['v'])} uchwał{', tak samo prawie cała rada' if all_ else ''}): {x['t']}. {x['d']}", {"te": [topic], "ns": x["v"], "answer": x["a"], "votes": of, "all": all_})
    against_club = {id(v) for v in other}
    for v in matters(votes, i):
        if id(v) not in against_club:
            g, m = v["g"], majority(v["g"], mates)
            add("S", f"{t['S'][v['s']]['d'][:4]}, głos: {ANSWER[g[i]]}{f' (większość {whose}: {ANSWER[m]})' if m else ''}, rada: {g.count('Z')} za, {g.count('P')} przeciw, {g.count('W')} wstrzymań | {v['t']}.{meant(v, v['g'][i])} {(v.get('ai') or {}).get('o', '')}{effects(v)}", v)
    for v in votes:
        if not alone and (v.get("in") or {}).get("t") == "klub" and v["in"]["k"] == me["k"]:
            add("I", f"{t['S'][v['s']]['d'][:4]}, projekt zgłoszony przez klub, {'przyjęty' if v['ok'] else 'odrzucony'}, głos tej osoby: {ANSWER.get(v['g'][i], 'jeszcze nie w radzie')} | {v['t']}. {(v.get('ai') or {}).get('o', '')}", v)
    return out


def checked(ans: dict, known: dict[str, tuple[str, dict | None]]) -> tuple[dict | None, list[str]]:
    """(the text and its votes, what was left out): a sentence whose lines do not say it is not kept."""
    kept, votes, gone, topics, common = [], [], [], set(), 0
    for x in ans.get("zdania") or []:
        text = re.sub(r"\s*[\[(](?:[AFPGSIT]\d+[,; ]*)+[\])]", "", opis.latin(re.sub(r"\s+", " ", str(x.get("tekst") or "")))).strip()
        text = nobody(text)
        mine = REST.sub("", text)
        named = [k for k in dict.fromkeys(re.findall(r"[AFPGSIT]\d+", " ".join(map(str, x.get("dowody") or [])))) if k in known]
        said, kinds = " ".join(known[k][0] for k in named), {k[0] for k in named}
        meta = [known[k][1] or {} for k in named]
        answers = {m.get("g_me") or m.get("answer") for m in meta}
        numbers = set(re.findall(r"\d+", text)) - set(re.findall(r"\d+", said))
        given = [(m["vote"], m["g_me"]) for m in meta if "vote" in m] + [(v, m["answer"]) for m in meta for v in m.get("votes", [])]
        bad = ("brak dowodów" if not named else "odwrócone znaczenie: to był głos przeciw uchwale, która sama czemuś się sprzeciwiała albo coś kończyła" if turned(text, given) else "bełkot" if opis.babble(text) else f"liczby spoza podanych wierszy: {', '.join(sorted(numbers))}" if numbers else "powód albo ocena" if MOTIVE.search(text)
               else "nic nie mówi o tej osobie" if EMPTY.search(text) else "zwyczaj bez P, F ani A" if HABIT.search(text) and not kinds & set("PFA") and not any(len(m.get("ns", [])) > 2 for m in meta)
               else "obecność bez wiersza A" if AWAY.search(text) and "A" not in kinds else "nie było głosu przeciw" if kinds and kinds <= set("GSIT") and None not in answers and re.search(r"(?<!s)przeciw", mine, re.I) and "P" not in answers
               else "nie było wstrzymania się" if kinds and kinds <= set("GSIT") and None not in answers and re.search(r"wstrzym", mine, re.I) and "W" not in answers else "płeć w czasowniku: napisz „ta osoba poparła” albo „głos za”" if GENDER.search(text) and not WHO.search(text) else "obce litery" if opis.foreign(text) else "po angielsku" if opis.english(text)
               else "tak głosowała prawie cała rada, a o jednej takiej sprawie już jest: wybierz sprawę, przy której głosowano różnie" if common and meta and all(m.get("all") for m in meta) else "")
        if bad or not text:
            gone.append(f"{bad}: {text[:110]}")
            continue
        common += bool(meta) and all(m.get("all") for m in meta)
        kept.append(text if text[-1] in ".!?" else text + ".")
        votes += [n for m in meta for n in ([m["n"]] if "n" in m else m.get("ns", []))]
        for m in meta:  # a rise of the property tax is about money, though it is under "Mieszkania i działki" too
            of = [v["te"] for v in m["votes"]] if m.get("votes") else [m["te"]] if "te" in m else []
            topics |= MONEY if of and all(MONEY & set(te) for te in of) else set(m.get("te", [])[:1] or (["inne"] if of else []))
    kept = kept[:SENTENCES[1]]
    if BURDEN.search(" ".join(kept)) and topics and len(topics - MONEY) < BESIDES:
        return None, [*gone, "obraz jednostronny, prawie same opłaty, podatki i budżet: dodaj konkretne sprawy z co najmniej 2 innych dziedzin T, np. ze szkół, dróg, pomocy, kultury"]
    return ({"o": " ".join(kept), "v": list(dict.fromkeys(votes))} if len(kept) >= SENTENCES[0] else None), gone


def write(ai, t: dict, i: int, notes: dict[str, list[dict]] | None = None) -> tuple[dict | None, list[str]] | None:
    """(the text or None, what was left out) of t["R"][i]; None when no answer came. t: a term as the page has it."""
    r, club = t["R"][i], t["K"][t["R"][i]["k"]]
    at = {id(v): n for n, v in enumerate(t["V"])}
    known = {k: (text, v and ({"n": at[id(v)], "g_me": v["g"][i], "te": v["te"], "vote": v} if "g" in v else v)) for k, (text, v) in lines(t, i, notes).items()}
    days = sorted(s["d"] for s in t["S"])
    ask = lambda most: PROMPT.format(  # noqa: E731
        since=_day(days[0]), until=_day(days[-1]), who=r["n"] + (f", {r['f']}" if r.get("f") else ""), club="bez klubu" if club["s"] == "bez-klubu" else club["n"],
        whose="rady" if any("większość rady" in x for x, _ in known.values()) else "klubu", rest="reszta rady" if any("większość rady" in x for x, _ in known.values()) else "reszta klubu albo rady", lines="\n".join(f"{k}: {opis.clip(x, most if k[0] in "SGI" else 600)}" for k, (x, _) in known.items()))
    for most in (600, 380, 240, 150):  # letters of a line: every line stays
        given = ask(most)
        if opis.tokens(given) <= opis.ROOM - 400:  # room for what has to be said again
            break
    gone: list[str] = []
    for _ in range(2):  # what did not hold is told once
        ans = ai.ask_info(given + (REJECTED.format(bad="; ".join(gone)[:700]) if gone else ""), SCHEMA)
        if not ans:
            return None
        out, new = checked(ans, known)
        gone += new
        if out and not new:
            break
    return out, gone


def due(t: dict, i: int) -> str | None:
    """What a text of this person is made of (it changes with every session), or None when there is too little to say."""
    if sum(v["u"] and v["g"][i] in "ZPW" for v in t["V"]) < LEAST:
        return None
    return f"{VERSION} {len(t['S'])} {max(s['d'] for s in t['S'])}"
