"""A few sentences on how one member votes in one topic ("Zobacz według tematu" on their page), and the text about the whole person
is then made from them (owner, 1.1.2027). Written by the open model from the club's notes on the topic (dziedziny.py), given only
where they are true of this person, and from their own votes that stand out; every sentence goes through the checks of osoba.py."""

from __future__ import annotations

import re
from collections import Counter

from . import dziedziny, opis, osoba
from .lata import ANSWER, meant, split
from .radar import TWIN
from .tematy import NAMES

VERSION = "1"
LEAST = 3  # votes in a topic, for anything to be said of it
SINGLE = 14  # votes told one by one beside the matters
SENTENCES = 3
FEW = 3  # votes against or abstentions that a text may not leave out

# what the council votes on every year and everybody asks about: told by the votes, not by the model (1.1.2027: one backed the rates of
# 2025 and refused the next two, and no sentence of the model's said both). {topic: [(the resolution, the same told by the model, its name
# after "poparł", "był przeciw", "przy" and, the second time, after the same three, the word before the year)]}
_YEARLY = r"^\W*(?:\[\w+\]\s*)?"
YEARLY = {
    "podatki": [(re.compile(_YEARLY + r"podatek od nieruchomości na terenie", re.I), re.compile(r"podat\w+ od nieruchomości", re.I),
                 ("nowe stawki podatku od nieruchomości", "nowym stawkom podatku od nieruchomości", "nowych stawkach podatku od nieruchomości"), ("stawki", "stawkom", "stawkach"), "na")],
    "budzet": [(re.compile(_YEARLY + r"uchwała budżetowa\b", re.I), re.compile(r"budże\w+ (?:miasta |tarnowa |miasta tarnowa )?na (?:rok )?20\d\d|plan\w* finansow", re.I),
                ("budżet miasta", "budżetowi miasta", "budżecie miasta"), ("budżet", "budżetowi", "budżecie"), "na"),
               (re.compile(_YEARLY + r"udzielenie prezydentowi\b.*absolutorium", re.I), re.compile(r"absolutori|wotum", re.I),
                ("absolutorium dla prezydenta", "absolutorium dla prezydenta", "absolutorium dla prezydenta"), ("absolutorium",) * 3, "za")],
}
DAY = re.compile(r",? (?:od|z|do) (?:dnia )?\d{1,2} [a-ząćęłńóśźż]+ \d{4}(?: roku| r\.)?")  # "od 1 września 2026 roku" in every sentence

PROMPT = """Napisz mieszkańcom Tarnowa, jak ta osoba z Rady Miejskiej głosuje w jednym temacie: {topic}. Tekst stoi na jej stronie pod nagłówkiem z nazwą tematu, więc nazwy tematu nie powtarzaj.

Dostajesz ponumerowane wiersze. T: ile było głosów w tym temacie i najważniejsze sprawy, S: pojedyncze głosy, które czymś się wyróżniają.

Jak wybierać:
- {howmany} Jedno zdanie to najwyżej 2 sprawy i najwyżej 20 słów.
- Najpierw to, co widać w wielu głosach, potem najważniejsze wyjątki. Powiedz i o tym, co ta osoba popiera, i o tym, czemu była przeciw albo przy czym się wstrzymała, jeśli coś takiego jest.
- Wybierz to, co najwięcej zmienia w życiu mieszkańców. Pomiń statuty, regulaminy, składy komisji i sprawy formalne, chyba że nic innego nie ma.
- Nazwij sprawy konkretnie, ale po ludzku: „podwyżka podatku od nieruchomości na 2026 rok”, „łączenie szkół i przedszkoli”, „darmowe przejazdy dla seniorów”. Nie przepisuj tytułów uchwał, nie podawaj adresów ani długich list.
- Gdy w tej samej sprawie były głosy i za, i przeciw, powiedz o obu, np. „Poparł* niższe ceny biletów, ale był* przeciw nowym strefom”. Tak samo, gdy o jednej rzeczy było kilka uchwał, np. raz o jej budowie, a raz o sprzeciwie wobec niej.
- Dat i lat nie podawaj. Kwotę podaj tylko wtedy, gdy to cena albo opłata dla mieszkańca.
- Zmiany budżetu w ciągu roku pomiń, chyba że nic innego nie ma.
- O klubie i reszcie rady nie pisz nic.

Jak pisać:
{voice}
- Czas teraźniejszy o tym, co powtarza się w kilku głosach: „popiera”, „jest przeciw”, „wstrzymuje się przy”. O jednym głosie czas przeszły: „poparł*”, „był* przeciw”, „wstrzymał* się przy”.
- Pisz jak człowiek, który opowiada sąsiadowi. Każde zdanie zacznij inaczej. Najpierw czasownik: „jest przeciw podwyżkom”, nigdy „przeciw jest podwyżkom” ani „dopłaty popiera”.
- Wstrzymanie się to nie poparcie ani sprzeciw: pisz tylko „wstrzymał* się przy…”.
- Co znaczył głos, stoi w wierszu po słowie „oznaczał”. Opieraj się na tym, nie na tytule. Kto głosował przeciw uchwale „Sprzeciw wobec budowy”, o tym napisz krótko „{unbacked} sprzeciwu wobec budowy”, nic więcej.
- Prosty język, bez urzędowego i bez myślników.

Zasady:
- Pisz tylko to, co jest w danych. Bez powodów, ocen i domysłów. Nigdy „uważa”, „chce”, „dba o”.
- „Popiera” wolno napisać, gdy w tej sprawie były co najmniej 2 głosy za, a „jest przeciw”, gdy było kilka głosów przeciw.
- Liczby i lata tylko takie, które stoją w wierszach. Nie licz głosów.
- Każde zdanie ma „dowody”: oznaczenia wierszy, na których stoi, np. ["T2", "S1"]. Oznaczeń nie wpisuj w zdania.

{begun}{lines}"""
BEGUN = "Tekst zaczyna się już od zdania: „{said}” Tej sprawy nie powtarzaj, napisz o innych.\n\n"
DOES = re.compile(r"\b(?:przyzna|ustali|wprowadzi|przekaza|utworzy|zmieni|obniży|podnios|podniós|ogłosi|zdecydowa)(?:ł|ła)\b", re.I)  # a member votes, the council decides
NO = r"przeciw|nie popar|odrzuc|wstrzym"
YES = r"\bpopiera|(?<!nie )\bpoparł|\b(?:jest|głos\w+|był\w*) za\b"


def votes_of(t: dict, i: int, topic: str) -> list[int]:
    """Places in t["V"] of this person's votes in the topic, as the page counts them."""
    return [n for n, v in enumerate(t["V"]) if v["u"] and not v.get("taj") and topic in v["te"] and v["g"][i] in "ZPW"]


def yearly(t: dict, i: int, topic: str) -> tuple[str, list[int]]:
    """(the sentences on the matters voted every year, or "", their votes)."""
    out, all_ = [], []
    girl = "a" if t["R"][i].get("ty") == "radna" else ""
    for what, _, first, next_, when in YEARLY.get(topic, []):
        by: dict[str, list[int]] = {}
        ns = [n for n in votes_of(t, i, topic) if what.search(t["V"][n]["full"]) and t["V"][n]["ok"]]
        for n in sorted(ns, key=lambda n: t["S"][t["V"][n]["s"]]["d"]):
            day, named = t["S"][t["V"][n]["s"]]["d"], re.search(r"20\d\d", t["V"][n]["full"])
            by.setdefault(t["V"][n]["g"][i], []).append(int(named[0]) if named else int(day[:4]) + (day[5:7] > "06"))  # voted in autumn, for the year to come
        say = []
        for a, years in by.items():
            name = f"{(next_ if say else first)['ZPW'.index(a)]} {when} {', '.join(map(str, years[:-1]))}{' i ' if len(years) > 1 else ''}{years[-1]} rok"
            say.append({"Z": f"poparł{girl} {name}", "P": f"był{girl} przeciw {name}", "W": f"wstrzymał{girl} się przy {name}"}[a])
        text = "".join((", ale " if k == 1 else ", a potem ") + x if k else x for k, x in enumerate(say))
        out += [text[:1].upper() + text[1:] + "."] if text else []
        all_ += ns
    return " ".join(out), all_


def whole(text: str, t: dict, i: int, topic: str) -> str:
    """What the page shows: the sentence of yearly() first, then what the votes bear out of the model's text."""
    said, _ = yearly(t, i, topic)
    return " ".join(x for x in (said, osoba.honest(text.removeprefix(said).strip(), t, i)) if x)


def again(text: str, topic: str) -> bool:
    return any(said.search(text) for _, said, *_ in YEARLY.get(topic, []))


def plainer(text: str, topic: str, said: str) -> str:
    """Without days, and without a sentence on what yearly() has told."""
    kept = [x for x in re.split(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])", DAY.sub("", text)) if not (said and again(x, topic))]
    return " ".join(kept)


def due(t: dict, i: int, topic: str) -> str | None:
    """What a text is made of: it is written anew when a vote is added to the topic. None when there is too little to say."""
    ns = votes_of(t, i, topic)
    return f"{VERSION} {len(ns)} {max(t['S'][t['V'][n]['s']]['d'] for n in ns)}" if len(ns) >= LEAST and osoba.due(t, i) else None


def lines(t: dict, i: int, topic: str, notes: dict[str, list[dict]]) -> dict[str, tuple[str, dict]]:
    """{label: (the line as the model gets it, what osoba.checked() holds a sentence against)}."""
    ns = votes_of(t, i, topic)
    c, out = Counter(t["V"][n]["g"][i] for n in ns), {}
    told = set(yearly(t, i, topic)[1])
    add = lambda k, text, meta: out.__setitem__(f"{k}{sum(x[0] == k for x in out) + 1}", (text, {"te": [topic], **meta}))  # noqa: E731
    add("T", f"głosy w tym temacie: {len(ns)}, za {c['Z']}, przeciw {c['P']}, wstrzymanie się {c['W']}", {"share": {a: c[a] / len(ns) for a in "ZPW"}})
    for x in next((p for k, _, p in dziedziny.of_person(t, i, {topic: notes.get(topic, [])}) if k == topic), []):
        if set(x["v"]) <= told:
            continue
        of = [t["V"][n] for n in x["v"]]
        told |= set(x["v"])
        add("T", f"{dziedziny.SAID[x['a']]} ({len(of)} uchwał z {', '.join(sorted({t['S'][v['s']]['d'][:4] for v in of}))}): {x['t']}. {x['d']}{next((o for v in of if (o := osoba.objection(v['t'], x['a']))), '')}", {"ns": x["v"], "answer": x["a"], "votes": of})
    # then the votes in no matter: first those not given for, then those that divided the council
    rest = [n for n in ns if n not in told and not TWIN.search(t["V"][n]["t"] + t["V"][n]["full"])]
    for n in sorted(rest, key=lambda n: (t["V"][n]["g"][i] == "Z", not split(t["V"][n]["g"]), t["V"][n]["s"]))[:SINGLE]:
        v = t["V"][n]
        add("S", f"{t['S'][v['s']]['d'][:4]}, głos: {ANSWER[v['g'][i]]}{'' if v['ok'] else ', uchwała odrzucona'} | {v['t']}.{osoba.objection(v['t'], v['g'][i]) or meant(v, v['g'][i])} {(v.get('ai') or {}).get('o', '')}", {"n": n, "g_me": v["g"][i], "vote": v})
    return out


def lacks(text: str, c: Counter) -> list[str]:
    """Half of the picture left out: what they refused, or what they backed."""
    out = []
    if c["P"] + c["W"] >= FEW and not re.search(NO, text, re.I):
        out.append("brakuje tego, czemu ta osoba była przeciw albo przy czym się wstrzymała")
    if c["Z"] >= FEW and not re.search(YES, text, re.I):
        out.append("brakuje tego, co ta osoba popiera")
    return out


def write(ai, t: dict, i: int, topic: str, notes: dict[str, list[dict]]) -> tuple[str, list[str]] | None:
    """(the text or "", what was left out); None when no answer came."""
    title, every = t["R"][i].get("ty", ""), osoba.votes_of(t, i)
    known = lines(t, i, topic, notes)
    said, told = yearly(t, i, topic)
    c = Counter(t["V"][n]["g"][i] for n in votes_of(t, i, topic) if n not in told)
    if top := osoba.strongest(known):
        known[top] = (f"NAJWAŻNIEJSZE, napisz o tym: {known[top][0]}", known[top][1])
    for most in (480, 300, 200, 130):  # letters of a line: every line stays
        given = PROMPT.format(topic=NAMES[topic], voice=osoba.VOICE[title], unbacked=osoba.UNBACKED[title], howmany="Napisz 1 zdanie." if c.total() < 6 else "Napisz 2 albo 3 zdania, razem najwyżej 45 słów.",
                              begun=BEGUN.format(said=said) if said else "", lines="\n".join(f"{k}: {opis.clip(x, most)}" for k, (x, _) in known.items())).replace("ł*", "ła" if title == "radna" else "ł")
        if opis.tokens(given) <= opis.ROOM - 400:
            break
    gone: list[str] = []
    best = None  # (how much reads badly, the text)
    for _ in range(4):
        ans = ai.ask_info(given + (osoba.REJECTED.format(bad="; ".join(gone)[:900]) if gone else ""), osoba.SCHEMA)
        if not ans:
            return None
        ans["zdania"] = [x for x in ans.get("zdania") or [] if not (said and again(str(x.get("tekst")), topic))]  # told already
        say: list[str] = []
        out, new = osoba.checked(ans, known, title, say, None, every, least=1, topic=True)
        if out:
            out["o"] = plainer(out["o"], topic, said)
        if out and out["o"]:
            say += lacks(out["o"], c) + (["ta osoba tylko głosuje: napisz „poparł” albo „popiera”, nie „przyznał”, „ustalił”, „wprowadził”"] if DOES.search(out["o"]) else [])
            if best is None or len(say) < best[0]:
                best = len(say), out["o"]
        gone += new + say
        if out and out["o"] and not new and not say:
            break
    if not best:
        return "", gone
    text, much = best[1], osoba.unlike(t, i, topic)
    if much and not osoba.tells(f"{said} {text}", much, every) and (more := osoba.about_much(ai, much, title, every)):
        text = f"{more} {text}"
    return " ".join(re.split(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])", text)[:SENTENCES + 1]), gone
