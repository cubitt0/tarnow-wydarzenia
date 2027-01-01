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

VERSION = "4"
LEAST = 20  # votes given, for anything to be said
MATTERS, EACH = 12, 2  # votes that divided the council the model gets, of one topic
MOST = 30  # votes against the club that the model gets, the rarest first
SENTENCES = (2, 5)
AGREED, SHARE = .9, 3  # a matter the whole council, or the whole club, voted alike on says nothing of one person: each is given those of one topic in three
USUAL = 8  # points from the council's middle: such an attendance is not worth a sentence

PROMPT = """Napisz mieszkańcom Tarnowa krótki opis osoby z Rady Miejskiej: co ją wyróżnia na tle klubu i całej rady. Opisujesz całą kadencję od {since} do {until}.

Dostajesz ponumerowane dane. A: obecność, F: policzone fakty, P: sprawdzone punkty z poprzednich lat, G: głosy inne niż głos większości ({whose}), T: wszystkie głosy tej osoby, dziedzina po dziedzinie, i najważniejsze sprawy w każdej, S: głosy, które najbardziej podzieliły radę, I: projekty zgłoszone przez klub.

Jak wybierać:
- Napisz od 3 do 5 zdań, razem najwyżej 80 słów. Jedno zdanie to jedna myśl, najwyżej 25 słów i najwyżej 3 sprawy.
- {start}
- Najpierw dwa albo trzy zdania o tym, co było inaczej niż {rest}: konkretne sprawy z G i jaki był głos. Kilka głosów w podobnej sprawie połącz. To, co cały klub głosował tak samo, zmieść w jednym, najwyżej dwóch zdaniach.
- Sam zdecyduj, co jest warte wzmianki. Pomiń to, co można napisać o prawie każdym w radzie: że popiera większość uchwał, że głosowania dotyczyły budżetu albo osiedli. „Zmiany w budżecie” albo „plan finansowy” nic mieszkańcom nie mówią: napisz o nich tylko wtedy, gdy wiersz mówi, o co konkretnie chodziło.
- Liczbę głosów innych niż klub podaj tylko wtedy, gdy coś mówi (bardzo dużo, prawie nic albo zero), i nigdy w pierwszym zdaniu. „Zawsze jak klub” wolno napisać tylko wtedy, gdy nie ma ani jednego innego głosu.
- Porównaj obecność z resztą rady. Jeśli wyraźnie odbiega, na przykład ktoś opuścił wiele sesji z rzędu, to ważne dla mieszkańców: napisz o tym wprost, z liczbą sesji i datą. Jeśli jest zwyczajna, pomiń ją.
- Sprawy z dopiskiem „tak samo prawie cała rada” nie wyróżniają nikogo. Napisz najwyżej o jednej z nich.
- Pokaż pełny obraz: sprawy z co najmniej 3 różnych dziedzin, i te poparte, i te odrzucone, jeśli takie są. Nie wybieraj samych opłat i podatków ani samych spraw miłych dla wszystkich. Co najmniej jedno zdanie niech mówi o poparciu sprawy, która coś mieszkańcom dała. Weź taką, jaka jest w wierszach tej osoby, nie pierwszą z brzegu.
- Przy opłatach, podatkach i dopłatach napisz też, czemu miały służyć, jeśli wiersz to mówi.
- Rok głosu i rok, od którego coś obowiązuje, to dwie różne rzeczy. Nie pisz „w 2025 roku” o głosie z 2024 roku nad stawkami od 2025 roku.

Jak pisać:
{voice}
- {first}
- O sprawach, w których głos był taki jak klubu, zacznij od „{along}”. Każde zdanie zacznij innym słowem i zbuduj inaczej niż poprzednie.
- Pełne zdania z czasownikiem, nie wyliczenia „Poparcie dla…”, „Głos przeciw…”.
- Skutek głosu podaj tylko wtedy, gdy nie wynika z samej sprawy. Nigdy „co oznaczało brak…”, „oznaczało odrzucenie…”, „oznaczało pozostawienie…”: kto głosował przeciw podwyżce, ten był przeciw podwyżce, i to wystarczy.
- Co znaczył głos, stoi w wierszu po słowie „oznaczał”. Opieraj się na tym, nie na tytule. Kto głosował przeciw uchwale „Sprzeciw wobec budowy”, o tym napisz krótko „{unbacked} sprzeciwu wobec budowy”, nic więcej, i nigdy, że był przeciw budowie albo na nią się zgodził.
- O głosie innym niż klub pisz „inaczej niż klub”, „choć klub był za”, nie „odejście od klubu” ani „odbieganie”.
- Naturalny szyk, najpierw czasownik: „był przeciw podwyżce”, „głosował za dopłatą”, „był nieobecny na…”. Nigdy „przeciw był podwyżce”, „przeciw głosował nad…”, „za głosował”, „nieobecny był”. Nie zaczynaj zdania od „Przeciw” ani „Za”. Sprawa stoi po czasowniku: „poparł dotację na remont”, nigdy „dotację na remont poparł”.
- Wstrzymanie się to nie poparcie ani sprzeciw: pisz tylko „wstrzymał się przy…”.
- „Choć” łącz tylko z tym, jak w tej samej sprawie głosował klub albo rada, nigdy z inną sprawą. Jeśli głosy były zawsze takie jak klubu, wystarczy krótkie zdanie, bez wyjaśniania i bez pełnej nazwy klubu.
- Nie podawaj, ile głosów za było w dziedzinie („za w 57 na 61”): nic to mieszkańcom nie mówi.
- Prosty język, bez urzędowego i bez myślników. Tytuły spraw odmieniaj naturalnie i skracaj, nie przepisuj ich w cudzysłowie.

Zasady:
- Pisz tylko to, co jest w danych. Nie podawaj powodów ani ocen, nie zgaduj poglądów. Nigdy „uważa”, „chce”, „unika”, „lekceważy”.
- „Zwykle”, „stale”, „konsekwentnie” wolno napisać tylko na podstawie P albo F.
- Liczby pisz cyframi i tylko takie, które stoją w podanych wierszach. Nie licz sam: żadnego „trzykrotnie” ani „dwa razy”.
- Nieobecność podaj jako suchy fakt, z liczbą i datą, nie jako „wyróżnia się”.
- Każde zdanie ma „dowody”: oznaczenia wierszy, na których stoi, np. ["A2", "S5"]. Oznaczeń nie wpisuj w zdania.

Osoba: {who}
Klub: {club}

{lines}"""

SCHEMA = {"type": "OBJECT", "properties": {"zdania": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"tekst": {"type": "STRING"}, "dowody": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["tekst", "dowody"]}}}, "required": ["zdania"]}
# how the city's own minutes title a member (titles() in __init__.py); one they never titled is written of without a sex
VOICE = {
    "radna": "- Miasto pisze o tej osobie „radna”. Tekst stoi pod jej nazwiskiem, więc nazwiska nie podawaj, a podmiot zwykle pomijaj: „Poparła…”, „Wstrzymała się przy opłacie miejscowej…”, „Głosowała za…”. Słowo „radna” najwyżej raz w całym tekście. Nigdy „ta osoba”.",
    "radny": "- Miasto pisze o tej osobie „radny”. Tekst stoi pod jego nazwiskiem, więc nazwiska nie podawaj, a podmiot zwykle pomijaj: „Poparł…”, „Wstrzymał się przy opłacie miejscowej…”, „Głosował za…”. Słowo „radny” najwyżej raz w całym tekście. Nigdy „ta osoba”.",
    "": "- Bez nazwiska i tak, żeby pasowało do kobiety i mężczyzny: „ta osoba poparła…”, „głos tej osoby był przeciw…”. Nigdy samo „głosował”, „poparł”, „poparła”. „Ta osoba” najwyżej dwa razy w całym tekście.",
}
KEPT = r"pozostawieni|utrzymani|zachowani|brak"
AGAINST_KEPT = re.compile(rf"przeciw\w*\s+(?:\w+\s+){{0,2}}(?:{KEPT})", re.I)  # what a vote against led to, told as what it was against


def inverted(text: str, given: list[tuple[dict, str]]) -> bool:
    """"Against keeping the old rules" of a vote against the new ones (31.12.2026)."""
    return bool(AGAINST_KEPT.search(text)) and not any(a == "P" and re.search(KEPT, v["t"] + " " + ((v.get("ai") or {}).get("za") or ""), re.I) for v, a in given)


TURNED = re.compile(r"(^|, (?:a|i|ale|oraz) |\b(?:oraz|i|a) )(przeciw|za|nieobecn[ya]) ((?:był|głosował)a?)((?: (?:też|także|również|natomiast|jednak))?)(?= (?!klub|większość|rada))", re.I)


def ordered(text: str) -> str:
    """"Przeciw był dopłacie" is "Był przeciw dopłacie" (owner, 31.12.2026)."""
    out = TURNED.sub(lambda m: f"{m[1]}{m[3].lower()}{m[4]} {m[2].lower()}", text)
    return out[:1].upper() + out[1:]


TIMES = re.compile(r"\b(?:dwu|trzy|cztero|pięcio|sześcio|kilka|kilku|wielo)krotnie|\b(?:dwa|trzy|cztery|pięć|sześć|kilka|wiele) razy", re.I)  # counted by the model, and wrongly


def complaint(text: str, given: list[tuple[dict, str]]) -> bool:
    """A complaint the council voted to call groundless, told as found right by the club, or by a member who did not vote against that
    (31.12.2026: "klub był za, uznając skargę za zasadną")."""
    of = [a for v, a in given if "bezzasadn" in ((v.get("ai") or {}).get("za") or "")]
    return bool(of) and bool(re.search(r"\bzasadn", text, re.I)) and ("P" not in of or bool(re.search(r"\b(?:klub|rada|większość)\b[^.;]*\bzasadn", text, re.I)))


# how a text begins and how it turns to what the club voted alike on: shared out in turn, for of 24 texts 15 began with "Przy" and
# nearly all went on "Razem z klubem poparł" (1.1.2027). "*": an ending for the member's title
FIRST = ("od czasownika, np. „Wstrzymał* się przy…”, „Był* przeciw…”, „Głosował* za…”", "od klubu, np. „Klub był za…, a {title} wstrzymał* się”", "od roku tego głosu, np. „W 2025 roku był* przeciw…”",
         "od słów „Inaczej niż klub” albo „Inaczej niż większość rady”", "od słowa „Przy”, np. „Przy opłacie miejscowej wstrzymał* się…”")
BEGINS = (r"(?:wstrzym|był|głosow|poparł|nie poparł|odrzuc)", r"(?:klub|większość|rada)", r"w (?:\w+ )?20\d\d", r"inaczej niż", r"przy ")
ALONG = ("Tak jak klub", "Razem z klubem", "Zgodnie z klubem", "Wspólnie z klubem")


def first(known: dict[str, tuple[str, dict | None]], i: int) -> int | None:
    """Which of FIRST this member's text begins with; None when it begins with an absence, or nothing was voted unlike the others."""
    return None if "A3" in known or not any(k[0] == "G" for k in known) else i % len(FIRST)


NOT_BACKED = re.compile(r"(?:popar|poparci|przyj[ąę]|odrzuc)\w*(?: \w+){0,2} (?:wstrzymaniem|wstrzymując) się", re.I)  # to abstain is not to support
TAIL = re.compile(r"\b(?:poparła?|przyjęła|przyjął|odrzuciła?)(?=[.,;]|$)", re.I)  # "Dotację na remont poparł."
VERB = re.compile(r"\b\w+(?:ł|ła|ło|ły|li)\b|\b(?:jest|są)\b", re.I)
ASIDE = re.compile(r", (?:(?:dzięki|na|w|z|do|od|przy) )?(?:któr|gdy|choć|by |aby |żeby |co |bo |więc )[^,.;]*", re.I)  # its verb is not the sentence's own
UNBACKED = {"radna": "nie poparła", "radny": "nie poparł", "": "ta osoba nie poparła"}
REJECTED = "\n\nPoprzednia odpowiedź miała błędy, popraw je: {bad}"
HABIT = re.compile(r"zwykle|zazwyczaj|\bstale\b|konsekwentn|regularn|zawsze|często", re.I)
AWAY = re.compile(r"nieobecn|obecnoś|frekwenc|opuści|opuszcz", re.I)
GENDER = re.compile(r"\b(?:za)?(?:głosował|poparł|odrzucił|opuścił|wstrzymał|sprzeciwił|zgłosił|był)a?\b", re.I)
WHO = re.compile(r"\b(?:osob[aąęy]|klub|rad[ay]|większość|miasto)\b", re.I)  # "ta osoba poparła", "klub zgłosił" say nothing of anybody's sex
OTHERS = re.compile(r"\b(?:klub|rad[ay]|większość|miasto|prezydent)\b", re.I)
REST = re.compile(r"(?i)^(?:większość )?(?:klubu?|rada|rady)\b[^,.;]*, (?:a|ale) |(?<=klub), któr\w+ [^,.;]*|,?\s*(?:(?:podczas |wtedy )?gdy|kiedy|choć|mimo że|\ba)\s+(?:cały |cała )?(?:większość|reszta|klub|rada)\b[^.,;]*")  # how the others voted, not this person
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


def misnamed(text: str, title: str) -> bool:
    """Is a member the minutes title "radna" told of as a man, or the other way round? text: without how the others voted."""
    if not title:
        return bool(GENDER.search(text)) and not WHO.search(text)
    return bool(re.search(r"\bt(?:a|ą|ej|ę) osob", text, re.I) or re.search(r"\bradny\b" if title == "radna" else r"\bradna\b", text, re.I)) or not OTHERS.search(text) and any(
        m[0].lower().endswith("a") != (title == "radna") for m in GENDER.finditer(text))


COUNT = re.compile(r"\d+ (?:z|na|razy) \d+|\d+ razy", re.I)
HOLLOW = re.compile(r"oznacza\w+\s+(?:\w+\s+)?(?:brak|odrzuceni|pozostawieni|utrzymani|uwzględnieni|niewprowadz)", re.I)  # "przeciw zmianom, co oznaczało ich odrzucenie"
LEFT = re.compile(r"(?:odesz\w+|odszed\w*|odst[ąę]pi\w+|odbiega\w*) od (?:\w+ )?klub|od klubu (?:odesz|odszed)", re.I)  # nobody left the club
CLUMSY = re.compile(r"\b(?:przeciw|za) głosował\w*(?: \w+)? nad\b|\bbo nie\b|\bbez ani jednego\b|\bnie było ani jednego\b|\b(?:za|przeciw) nad\b|\bza w \d+ (?:z|na) \d+", re.I)
WORDS = 32  # of one sentence


def style(kept: list[str], begins: int | None = None) -> list[str]:
    """What reads badly though it is true: told once, and never a reason to go without a text. Every text of 31.12.2026 said "Ta osoba"
    at the head of nearly each sentence and half of them opened with the same count."""
    bad, heads = [], Counter(re.sub(r"\d+", "", " ".join(x.split()[:2 if len(x.split()[0]) < 5 else 1])).lower().strip(", ") for x in kept)  # "W" and "Przy" begin many a good sentence
    if again := [w for w, n in heads.items() if n > 1]:
        bad.append(f"kilka zdań zaczyna się tak samo („{again[0].capitalize()}…”): zacznij każde innym słowem")
    if len(re.findall(r"\bta osoba\b", " ".join(kept), re.I)) > 2 or len(re.findall(r"\bradn[ya]\b", " ".join(kept), re.I)) > 1:
        bad.append("ciągle powtarza się podmiot: pomiń go albo zbuduj zdanie inaczej")
    if kept and COUNT.search(kept[0]) and not AWAY.search(kept[0]):
        bad.append("pierwsze zdanie mówi o liczbie głosów albo ogólnie o klubie: zacznij od konkretnej sprawy")
    bad += [f"nienaturalny szyk, zacznij od czasownika („był przeciw…”, „głosował za…”): {x[:90]}" for x in kept if re.match(r"(?:przeciw|za)\b", x, re.I)]
    if kept and begins is not None and not re.match(BEGINS[begins], kept[0], re.I):
        bad.append(f"pierwsze zdanie zacznij {FIRST[begins].split(', np.')[0]}")
    bad += [f"sprawa ma stać po czasowniku („poparł dotację”, nie „dotację poparł”): {x[:90]}" for x in kept if TAIL.search(x)]
    bad += [f"puste „co oznaczało”, usuń je: {x[:90]}" for x in kept if HOLLOW.search(x)]
    bad += [f"niezręcznie albo puste liczby, napisz prościej: {x[:90]}" for x in kept if CLUMSY.search(x)]
    bad += [f"brzmi jak odejście z klubu, napisz „inaczej niż klub”: {x[:90]}" for x in kept if LEFT.search(x)]
    bad += [f"za długie zdanie, podziel je albo skróć: {x[:90]}" for x in kept if len(x.split()) > WORDS]
    return bad


def opening(known: dict[str, tuple[str, dict | None]], i: int) -> str:
    """What the text begins with, chosen here: left to the model, two dozen texts began alike."""
    if "A3" in known:
        return "Zacznij od nieobecności z wiersza A3."
    own = [k for k, (x, m) in known.items() if k[0] == "G" and m and not MONEY & set(m["te"][:1])] or [k for k in known if k[0] == "G"]
    if own:
        return f"Pierwsze zdanie ma być o konkretnej sprawie, najbardziej własnej dla tej osoby: wybierz z {', '.join(own[:4])}. Nie zaczynaj od liczb ani od ogólnego zdania o klubie."
    rest = [k for k, (x, m) in known.items() if k[0] in "SI" and m and not MONEY & set(m["te"][:1])] or [k for k in known if k[0] in "ST"]
    return f"Pierwsze zdanie ma być o konkretnej sprawie z wiersza {rest[i % len(rest)]}, a drugie krótkie: „Głos był zawsze taki jak większości klubu.”" if rest else "Zacznij od konkretnej sprawy."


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
            add("A", f"nieobecność na {a['row']} ostatnich sesjach z rzędu, od {_day(a['since'])}; innych z tak długą nieobecnością: {sum(x['row'] >= a['row'] for x in others)}")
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
        add("G", f"{t['S'][v['s']]['d'][:4]}, głos: {ANSWER[g[i]]}, większość {whose}: {ANSWER[m]}{meant(v, m)}, tak samo głosowało jeszcze: {g.count(g[i]) - 1} | {v['t']}.{meant(v, v['g'][i])} {(v.get('ai') or {}).get('o', '')}", v)
    # what the whole council or the whole club voted alike on says little of one person: each is given it from every third topic, or the
    # same few matters stand in most texts (the seniors' free transport in 15 of 20, the sports school in 17 of 24, 31.12.2026)
    given = {k for n, k in enumerate(dziedziny.TOPICS) if not (n + i) % SHARE}
    for topic, count, points in dziedziny.of_person(t, i, notes or {}):
        add("T", count, {"te": [topic]})
        for x in points:
            of = [t["V"][n] for n in x["v"]]
            everyone = agreed(of, x["a"])
            if topic not in given and (everyone or not alone and all(v["g"][j] in (x["a"], "N", "-", "B") for v in of for j in mates)):
                continue
            add("T", f"{dziedziny.TOPICS[topic]}, {dziedziny.SAID[x['a']]} ({len(x['v'])} uchwał z {', '.join(sorted({t['S'][v['s']]['d'][:4] for v in of}))}{', tak samo prawie cała rada' if everyone else ''}): {x['t']}. {x['d']}", {"te": [topic], "ns": x["v"], "answer": x["a"], "votes": of, "all": everyone})
    against_club = {id(v) for v in other}
    for v in matters(votes, i):
        if id(v) not in against_club and (alone or given & set(v["te"] or [dziedziny.OTHER]) or any(v["g"][j] in "ZPW" and v["g"][j] != v["g"][i] for j in mates)):
            g, m = v["g"], majority(v["g"], mates)
            add("S", f"{t['S'][v['s']]['d'][:4]}, głos: {ANSWER[g[i]]}{f' (większość {whose}: {ANSWER[m]})' if m else ''}, rada: {g.count('Z')} za, {g.count('P')} przeciw, {g.count('W')} wstrzymań | {v['t']}.{meant(v, v['g'][i])} {(v.get('ai') or {}).get('o', '')}{effects(v)}", v)
    for v in votes:
        if not alone and (v.get("in") or {}).get("t") == "klub" and v["in"]["k"] == me["k"]:
            add("I", f"{t['S'][v['s']]['d'][:4]}, projekt zgłoszony przez klub, {'przyjęty' if v['ok'] else 'odrzucony'}, głos: {ANSWER.get(v['g'][i], 'jeszcze nie w radzie')} | {v['t']}. {(v.get('ai') or {}).get('o', '')}", v)
    return out


def checked(ans: dict, known: dict[str, tuple[str, dict | None]], title: str = "", say: list[str] | None = None, begins: int | None = None) -> tuple[dict | None, list[str]]:
    """(the text and its votes, what was left out): a sentence whose lines do not say it is not kept.
    title: what the minutes call this person; say: gets what only reads badly (style)."""
    kept, votes, gone, topics, common = [], [], [], set(), 0
    for x in ans.get("zdania") or []:
        text = re.sub(r"\s*[\[(](?:[AFPGSIT]\d+[,; ]*)+[\])]", "", opis.latin(re.sub(r"\s+", " ", str(x.get("tekst") or "")))).strip()
        text = ordered(text if title else nobody(text))
        mine = REST.sub("", text)
        named = [k for k in dict.fromkeys(re.findall(r"[AFPGSIT]\d+", " ".join(map(str, x.get("dowody") or [])))) if k in known]
        said, kinds = " ".join(known[k][0] for k in named), {k[0] for k in named}
        meta = [known[k][1] or {} for k in named]
        answers = {m.get("g_me") or m.get("answer") for m in meta}
        numbers = set(re.findall(r"\d+", text)) - set(re.findall(r"\d+", said))
        given = [(m["vote"], m["g_me"]) for m in meta if "vote" in m] + [(v, m["answer"]) for m in meta for v in m.get("votes", [])]
        bad = ("brak dowodów" if not named else "odwrócone znaczenie: to był głos przeciw uchwale, która sama czemuś się sprzeciwiała albo coś kończyła" if turned(text, given) else "odwrócone znaczenie: głos był przeciw zmianie, nie przeciw temu, co było" if inverted(mine, given) else "odwrócone znaczenie: głos za uznawał skargę za bezzasadną" if complaint(text, given) else "wstrzymanie się to nie poparcie ani odrzucenie" if NOT_BACKED.search(text) else "zdanie bez czasownika" if title and not VERB.search(ASIDE.sub("", text)) else "nie licz głosów sam: bez „trzykrotnie”, „trzy razy”" if TIMES.search(text) else "bełkot" if opis.babble(text) else f"liczby spoza podanych wierszy: {', '.join(sorted(numbers))}" if numbers else "powód albo ocena" if MOTIVE.search(text)
               else "nic nie mówi o tej osobie" if EMPTY.search(text) else "zwyczaj bez P, F ani A" if HABIT.search(text) and not kinds & set("PFA") and not any(len(m.get("ns", [])) > 2 for m in meta)
               else "obecność bez wiersza A" if AWAY.search(text) and "A" not in kinds else "nie było głosu przeciw" if kinds and kinds <= set("GSIT") and None not in answers and re.search(r"(?<!s)przeciw", mine, re.I) and "P" not in answers
               else "nie było wstrzymania się" if kinds and kinds <= set("GSIT") and None not in answers and re.search(r"wstrzym", mine, re.I) and "W" not in answers else (f"zła forma: miasto pisze „{title}”, nigdy „ta osoba”" if title else "płeć w czasowniku: napisz „ta osoba poparła” albo „głos za”") if misnamed(mine if title else text, title) else "obce litery" if opis.foreign(text) else "po angielsku" if opis.english(text)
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
    if kept:  # the sentence before it may have been left out: "Wstrzymał się też przy apelu" cannot be the first
        kept[0] = re.sub(r"^((?:[^\s,]+ ){1,4}?)(?:też|także|również|natomiast) ", r"\1", kept[0])
    if say is not None:
        say += style(kept, begins)
    if BURDEN.search(" ".join(kept)) and topics and len(topics - MONEY) < BESIDES:
        return None, [*gone, "obraz jednostronny, prawie same opłaty, podatki i budżet: dodaj konkretne sprawy z co najmniej 2 innych dziedzin T, np. ze szkół, dróg, pomocy, kultury"]
    return ({"o": " ".join(kept), "v": list(dict.fromkeys(votes))} if len(kept) >= SENTENCES[0] else None), gone


def write(ai, t: dict, i: int, notes: dict[str, list[dict]] | None = None) -> tuple[dict | None, list[str]] | None:
    """(the text or None, what was left out) of t["R"][i]; None when no answer came. t: a term as the page has it."""
    r, club = t["R"][i], t["K"][t["R"][i]["k"]]
    title = r.get("ty", "")
    at = {id(v): n for n, v in enumerate(t["V"])}
    known = {k: (text, v and ({"n": at[id(v)], "g_me": v["g"][i], "te": v["te"], "vote": v} if "g" in v else v)) for k, (text, v) in lines(t, i, notes).items()}
    begins = first(known, i)
    days = sorted(s["d"] for s in t["S"])
    ask = lambda most: PROMPT.format(  # noqa: E731
        since=_day(days[0]), until=_day(days[-1]), who=r["n"] + (f", {r['f']}" if r.get("f") else ""), club="bez klubu" if club["s"] == "bez-klubu" else club["n"],
        start=opening(known, i), first="Pierwsze zdanie zacznij " + FIRST[begins].replace("*", "a" if title == "radna" else "").replace("{title}", title or "ta osoba") + "." if begins is not None else "Pierwsze zdanie nie zaczyna się od „Przy”.", along=ALONG[i % len(ALONG)], voice=VOICE[title], unbacked=UNBACKED[title],
        whose="rady" if any("większość rady" in x for x, _ in known.values()) else "klubu", rest="reszta rady" if any("większość rady" in x for x, _ in known.values()) else "reszta klubu albo rady", lines="\n".join(f"{k}: {opis.clip(x, most if k[0] in "SGI" else 600)}" for k, (x, _) in known.items()))
    for most in (600, 380, 240, 150):  # letters of a line: every line stays
        given = ask(most)
        if opis.tokens(given) <= opis.ROOM - 400:  # room for what has to be said again
            break
    gone: list[str] = []
    best = None  # (how much reads badly, the text)
    for _ in range(2):  # what did not hold, or reads badly, is told once
        ans = ai.ask_info(given + (REJECTED.format(bad="; ".join(gone)[:900]) if gone else ""), SCHEMA)
        if not ans:
            return None
        say: list[str] = []
        out, new = checked(ans, known, title, say, begins)
        if out and (best is None or len(say) <= best[0]):
            best = len(say), out
        gone += new + say
        if out and not new and not say:
            break
    return best and best[1], gone


def due(t: dict, i: int) -> str | None:
    """What a text of this person is made of (it changes with every session), or None when there is too little to say."""
    if sum(v["u"] and v["g"][i] in "ZPW" for v in t["V"]) < LEAST:
        return None
    return f"{VERSION} {len(t['S'])} {max(s['d'] for s in t['S'])}"
