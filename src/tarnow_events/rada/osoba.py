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

VERSION = "7"
LEAST = 20  # votes given, for anything to be said
MATTERS, EACH = 12, 2  # votes that divided the council the model gets, of one topic
MOST = 30  # votes against the club that the model gets, the rarest first
SENTENCES = (2, 5)
DULL = {"rada", "skargi", "apele", "inne", "budzet"}  # topics of form, or too mixed for a position
AGREED = .9  # a matter the whole council, or the whole club, voted alike on says nothing of one person: each is given those of their own topics
USUAL = 8  # points from the council's middle: such an attendance is not worth a sentence

PROMPT = """Napisz mieszkańcom Tarnowa krótki, ogólny opis tego, jak głosuje ta osoba z Rady Miejskiej. Ktoś, kto nie śledzi sesji, ma po nim znać jej stanowisko w kolejnych dziedzinach (podatki, szkoły, plany, pomoc…) i wiedzieć, czym różni się od klubu. Opisujesz całą kadencję od {since} do {until}.

Dostajesz ponumerowane dane. A: obecność, F: policzone fakty, P: sprawdzone punkty z poprzednich lat, G: głosy inne niż głos większości ({whose}), T: wszystkie głosy tej osoby, dziedzina po dziedzinie, ze sprawdzonym opisem dziedziny i najważniejszymi sprawami, S: głosy, które najbardziej podzieliły radę, I: projekty zgłoszone przez klub.

Jak wybierać:
- Ten tekst to streszczenie opisów dziedzin z wierszy T: wybierz z nich to, co najwięcej mówi o tej osobie. Nie pisz nic, co im przeczy.
- Napisz 3 albo 4 zdania, razem najwyżej 60 słów. Jedno zdanie to jedna dziedzina, najwyżej 18 słów i najwyżej 2 rzeczy, połączone ogólnym słowem.
- W każdym takim zdaniu powiedz, jakie stanowisko w tej dziedzinie widać ze wszystkich głosów tej osoby: co w niej popiera, czemu jest przeciw, przy czym się wstrzymuje. Nie mieszaj dziedzin w jednym zdaniu.
- W dziedzinie wybierz to, o co rada się spierała. Sprawa z dopiskiem „tak samo prawie cała rada” nic o tej osobie nie mówi: weź najwyżej jedną w całym tekście.
- Wybierz dziedziny, w których stanowisko jest wyraźne i dużo mówi mieszkańcom, przede wszystkim te, w których rada się dzieliła albo ta osoba głosowała inaczej niż klub. W tym opisie zacznij od tych, jeśli coś w nich widać: {fields}.
- Pisz o kierunkach, nie o pojedynczych uchwałach. Połącz podobne głosy w jedną ogólną myśl: „podwyżki podatków i opłat”, „łączenie szkół”, „pomoc dla seniorów”, „miejskie inwestycje”. Nie wyliczaj uchwał, nie podawaj ich tytułów, kwot, dat, adresów ani nazw programów i placówek.
- Pomiń sprawy, które mieszkańcom nic nie mówią: statuty, regulaminy, raporty, składy komisji i rad, patronów, tytuły honorowe, pojedyncze skargi i petycje, plany finansowe.
- Jedną konkretną sprawę wolno nazwać tylko wtedy, gdy jest głośna w mieście i podzieliła radę, np. spopielarnia albo obwodnica.
- Weź co najmniej 3 różne dziedziny z T, każdą z dowodem z jej wierszy: i to, co ta osoba popiera, i to, czemu jest przeciw albo przy czym się wstrzymuje, jeśli coś takiego jest. Nie same opłaty i podatki ani same rzeczy miłe dla wszystkich.
- O zgodności z klubem nie pisz nic: to zdanie dopisujemy sami. Nie pisz „razem z klubem” ani „tak jak klub”.
- Jeśli w tej samej sprawie były głosy i za, i przeciw (np. jedna podwyżka odrzucona, a późniejsze poparte), powiedz o obu albo pomiń tę sprawę.
- Porównaj obecność z resztą rady. Jeśli wyraźnie odbiega, na przykład ktoś opuścił wiele sesji z rzędu, to ważne dla mieszkańców: napisz o tym wprost, z liczbą sesji i datą. Jeśli jest zwyczajna, pomiń ją.

Jak pisać:
{voice}
- {first}
- Czas teraźniejszy o tym, co powtarza się w kilku głosach: „popiera”, „jest przeciw”, „wstrzymuje się przy”. O jednym głosie czas przeszły.
- Pisz jak człowiek, który opowiada sąsiadowi, nie jak formularz. Dziedziny nie nazywaj, gdy widać ją z treści: „Popiera podwyżki podatków”, nie „W sprawach podatków popiera podwyżki podatków”. „W sprawach…” najwyżej raz w całym tekście.
- Każde zdanie zacznij inaczej, np. „Popiera…”, „Jest za…”, „Jest przeciw…”, „Głosuje za…”, „Wstrzymuje się przy…”, „Nie poparł* …”, „Przy spornej … wstrzymał* się”.
- Przykład tonu, z innego miasta, nie przepisuj z niego spraw: „Popiera budowę boisk i hal, także gdy wymaga to kredytu. Jest przeciw sprzedaży miejskich lasów. Głosuje za tańszymi biletami do muzeów, a przy nowej marinie wstrzymał* się.”
- Naturalny szyk, najpierw czasownik: „jest przeciw podwyżkom”, „popiera dopłaty”. Nigdy „przeciw jest podwyżkom”, „dopłaty popiera”, „głosuje za nad…”. Nie zaczynaj zdania od „Przeciw” ani „Za”.
- Wstrzymanie się to nie poparcie ani sprzeciw: pisz tylko „wstrzymuje się przy…”.
- Co znaczył głos, stoi w wierszu po słowie „oznaczał”. Opieraj się na tym, nie na tytule. Kto głosował przeciw uchwale „Sprzeciw wobec budowy”, o tym napisz krótko „{unbacked} sprzeciwu wobec budowy”, nic więcej, nigdy „jest przeciw sprzeciwowi” ani że jest przeciw budowie albo się na nią zgadza.
- Prosty język, bez urzędowego i bez myślników, pełne zdania z czasownikiem.

Zasady:
- Pisz tylko to, co jest w danych. Nie podawaj powodów ani ocen, nie zgaduj poglądów. Nigdy „uważa”, „chce”, „unika”, „lekceważy”, „dba o”.
- „Popiera” wolno napisać, gdy w tej sprawie były co najmniej 2 głosy za, a „jest przeciw”, gdy były co najmniej 2 głosy przeciw.
- Liczby tylko przy obecności, cyframi i takie, które stoją w wierszach. Nie licz sam.
- Nieobecność podaj jako suchy fakt, nie jako „wyróżnia się”.
- Każde zdanie ma „dowody”: oznaczenia wierszy, na których stoi, np. ["T2", "T14", "F2"]. Oznaczeń nie wpisuj w zdania.

Osoba: {who}
Klub: {club}

{lines}"""

SCHEMA = {"type": "OBJECT", "properties": {"zdania": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"tekst": {"type": "STRING"}, "dowody": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["tekst", "dowody"]}}}, "required": ["zdania"]}
# how the city's own minutes title a member (titles() in __init__.py); one they never titled is written of without a sex
VOICE = {
    "radna": "- Miasto pisze o tej osobie „radna”. Tekst stoi pod jej nazwiskiem, więc nazwiska nie podawaj, a podmiot zwykle pomijaj: „Popiera…”, „Wstrzymała się przy…”. Słowo „radna” najwyżej raz w całym tekście. Nigdy „ta osoba”.",
    "radny": "- Miasto pisze o tej osobie „radny”. Tekst stoi pod jego nazwiskiem, więc nazwiska nie podawaj, a podmiot zwykle pomijaj: „Popiera…”, „Wstrzymał się przy…”. Słowo „radny” najwyżej raz w całym tekście. Nigdy „ta osoba”.",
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
    out = re.sub(r"(?i)((?:^|, (?:a|i|ale|lecz) ))((?:przeciw|za) [^,.;]+?) (głosuje|głosowała?|jest|była?)(?=[.,;]|$)", lambda m: f"{m[1]}{m[3].lower()} {m[2].lower()[0]}{m[2][1:]}", out)
    out = re.sub(r"^Nieobecn([ya]) ", lambda m: f"Był{'a' if m[1] == 'a' else ''} nieobecn{m[1]} ", out)
    return out[:1].upper() + out[1:]


TIMES = re.compile(r"\b(?:dwu|trzy|cztero|pięcio|sześcio|kilka|kilku|wielo)krotnie|\b(?:dwa|trzy|cztery|pięć|sześć|kilka|wiele) razy", re.I)  # counted by the model, and wrongly


def complaint(text: str, given: list[tuple[dict, str]]) -> bool:
    """A complaint the council voted to call groundless, told as found right by the club, or by a member who did not vote against that
    (31.12.2026: "klub był za, uznając skargę za zasadną")."""
    of = [a for v, a in given if "bezzasadn" in ((v.get("ai") or {}).get("za") or "")]
    return bool(of) and bool(re.search(r"\bzasadn", text, re.I)) and ("P" not in of or bool(re.search(r"\b(?:klub|rada|większość)\b[^.;]*\bzasadn", text, re.I)))


# how a text begins and how it turns to what the club voted alike on: shared out in turn, for of 24 texts 15 began with "Przy" and
# nearly all went on "Razem z klubem poparł" (1.1.2027). "*": an ending for the member's title
FIRST = ("„Popiera…”", "", "„Jest za…” albo „Głosuje za…”", "od tego, czemu ta osoba jest przeciw albo przy czym się wstrzymuje, np. „Jest przeciw…”", "od dziedziny, np. „W sprawach szkół…”")
AGAINST_FIRST = 3
BEGINS = (r"popiera|poparł", r"", r"(?:jest|głosuje) za ", r"(?:jest przeciw|był|wstrzym|nie popar|sprzeciwia|odrzuc|przy )", r"w (?:\w+ )?(?:sprawach|dziedzin)")


def first(known: dict[str, tuple[str, dict | None]], i: int, refused: bool = True) -> int | None:
    """Which of FIRST this member's text begins with; None when it begins with an absence. refused: they voted against something, or
    abstained: one who never did was told to begin with it, and got "Nie poparł niczego w żadnej dziedzinie" (1.1.2027)."""
    n = i % len(FIRST)
    return None if "A3" in known else 0 if n == AGAINST_FIRST and not refused else n


DETAIL = re.compile(r"\bstatut|regulamin|\braport|skład(?:u|zie|em)?\b|patron|honorow|petycj|\bskarg|plan\w* pracy|prognoz|\bnr\b|\bul\.|ulic|rokiem\b|od 1 |zmian\w* (?:w )?budże|budże\w* (?:i|oraz) zmian|za budżetem", re.I)


NOT_BACKED = re.compile(r"(?:popar|poparci|przyj[ąę]|odrzuc)\w*(?: \w+){0,2} (?:wstrzymaniem|wstrzymując) się", re.I)  # to abstain is not to support
TAIL = re.compile(r"\b(?:poparła?|przyjęła|przyjął|odrzuciła?)(?=[.,;]|$)", re.I)  # "Dotację na remont poparł."
VERB = re.compile(r"\b\w+(?:ł|ła|ło|ły|li)\b|\b(?:jest|są|popiera|głosuje|wstrzymuje|opowiada|sprzeciwia|odrzuca|różni|zgadza|wspiera)\b", re.I)
ASIDE = re.compile(r", (?:(?:dzięki|na|w|z|do|od|przy) )?(?:któr|gdy|choć|by |aby |żeby |co |bo |więc )[^,.;]*", re.I)  # its verb is not the sentence's own
UNBACKED = {"radna": "nie poparła", "radny": "nie poparł", "": "ta osoba nie poparła"}
REJECTED = "\n\nPoprzednia odpowiedź miała błędy, popraw je: {bad}"
HABIT = re.compile(r"zwykle|zazwyczaj|\bstale\b|konsekwentn|regularn|zawsze|często", re.I)
AWAY = re.compile(r"obecn[yaieoś]|frekwenc|opuści|opuszcz", re.I)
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
CLUMSY = re.compile(r"\b(?:przeciw|za) głosował\w*(?: \w+)? nad\b|\bbo nie\b|\bbez ani jednego\b|\bnie było ani jednego\b|\b(?:za|przeciw) nad\b|\bw (?:szkołach|podatkach|drogach|mieszkaniach|planach|środowisku|pomocy|kulturze|odpadach)\b[^.]{0,40}(?:popiera|jest|wstrzym)|\bza w \d+ (?:z|na) \d+", re.I)
TWICE = re.compile(r"\b(\w{8})\w*\b.*\b\1", re.I)  # "przy spopielarni nie poparła sprzeciwu wobec budowy spopielarni"
WORDS = 24  # of one sentence
SENTENCE = re.compile(r"(?<=[.!?])(?<!\b[A-Z]\.)(?<!\bim\.)(?<!\bul\.)(?<!\bal\.)\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])")  # "Szpitala im. E. Szczeklika" is no end of one


def style(kept: list[str], begins: int | None = None) -> list[str]:
    """What reads badly though it is true: told once, and never a reason to go without a text. Every text of 31.12.2026 said "Ta osoba"
    at the head of nearly each sentence and half of them opened with the same count."""
    bad, heads = [], Counter(re.sub(r"\d+", "", " ".join(x.split()[:2 if len(x.split()[0]) < 5 else 1])).lower().strip(", ") for x in kept)  # "W" and "Przy" begin many a good sentence
    if again := [w for w, n in heads.items() if n > 1]:
        bad.append(f"kilka zdań zaczyna się tak samo („{again[0].capitalize()}…”): zacznij każde innym słowem")
    if len(re.findall(r"\bw (?:sprawach|dziedzin)", " ".join(kept), re.I)) > 1:
        bad.append("„W sprawach…” stoi kilka razy: zostaw najwyżej raz, resztę powiedz wprost, np. „Popiera podwyżki podatków”")
    if len(re.findall(r"\bta osoba\b", " ".join(kept), re.I)) > 2 or len(re.findall(r"\bradn[ya]\b", " ".join(kept), re.I)) > 1:
        bad.append("ciągle powtarza się podmiot: pomiń go albo zbuduj zdanie inaczej")
    if kept and COUNT.search(kept[0]) and not AWAY.search(kept[0]):
        bad.append("pierwsze zdanie mówi o liczbie głosów albo ogólnie o klubie: zacznij od konkretnej sprawy")
    bad += [f"nienaturalny szyk, zacznij od czasownika („był przeciw…”, „głosował za…”): {x[:90]}" for x in kept if re.match(r"(?:przeciw|za)\b", x, re.I)]
    if kept and begins is not None and not re.match(BEGINS[begins], kept[0], re.I):
        bad.append(f"pierwsze zdanie zacznij {FIRST[begins].split(', np.')[0]}")
    bad += [f"sprawa ma stać po czasowniku („poparł dotację”, nie „dotację poparł”): {x[:90]}" for x in kept if TAIL.search(x)]
    bad += [f"to samo słowo dwa razy w zdaniu, powiedz je raz: {x[:90]}" for x in kept if TWICE.search(x)]
    bad += [f"puste „co oznaczało”, usuń je: {x[:90]}" for x in kept if HOLLOW.search(x)]
    bad += [f"niezręcznie albo puste liczby, napisz prościej: {x[:90]}" for x in kept if CLUMSY.search(x)]
    bad += [f"brzmi jak odejście z klubu, napisz „inaczej niż klub”: {x[:90]}" for x in kept if LEFT.search(x)]
    bad += [f"ta sama sprawa w dwóch zdaniach, powiedz o niej raz: {x[:90]}" for x in twice(kept)]
    bad += [f"za długie zdanie, podziel je albo skróć: {x[:90]}" for x in kept if len(x.split()) > WORDS]
    return bad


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


def lines(t: dict, i: int, notes: dict[str, list[dict]] | None = None, told: dict[str, str] | None = None) -> dict[str, tuple[str, dict | None]]:
    """{label: (the line as the model gets it, the vote it is, if one)}. told: the texts on the topics (wtemacie.py)."""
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
    unlike = Counter(k for v in other for k in v["te"][:1])
    if other:
        add("F", f"inaczej niż większość {whose} najczęściej w dziedzinach: {', '.join(f'{NAMES[k]} ({n})' for k, n in unlike.most_common(3))}")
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
        add("G", f"{t['S'][v['s']]['d'][:4]}, głos: {ANSWER[g[i]]}, większość {whose}: {ANSWER[m]}{meant(v, m)}, tak samo głosowało jeszcze: {g.count(g[i]) - 1} | {v['t']}.{objection(v['t'], v['g'][i]) or meant(v, v['g'][i])} {(v.get('ai') or {}).get('o', '')}", v)
    # what the whole council or the whole club voted alike on says little of one person: each is given it from their own topics (fields), or the
    # same few matters stand in most texts (the seniors' free transport in 15 of 20, the sports school in 17 of 24, 31.12.2026)
    given = set(fields(t, i))
    for topic, count, points in dziedziny.of_person(t, i, notes or {}):
        if topic in DULL:
            continue
        mine_ = [v["g"][i] for v in said if topic in (v["te"] or [dziedziny.OTHER])]
        add("T", count + (f". Opis tej dziedziny: {told[topic]}" if (told or {}).get(topic) else ""), {"te": [topic], "share": {a: mine_.count(a) / max(1, len(mine_)) for a in "ZPW"}})
        for x in points:
            of = [t["V"][n] for n in x["v"]]
            everyone = agreed(of, x["a"])
            if topic not in given and not (x["a"] != "Z" and len(x["v"]) >= MUCH) and (everyone or not alone and all(v["g"][j] in (x["a"], "N", "-", "B") for v in of for j in mates)):
                continue
            add("T", f"{dziedziny.TOPICS[topic]}, {dziedziny.SAID[x['a']]} ({len(x['v'])} uchwał z {', '.join(sorted({t['S'][v['s']]['d'][:4] for v in of}))}{', tak samo prawie cała rada' if everyone else ''}): {x['t']}. {x['d']}{next((o for v in of if (o := objection(v['t'], v['g'][i]))), '')}", {"te": [topic], "ns": x["v"], "answer": x["a"], "votes": of, "all": everyone})
    against_club = {id(v) for v in other}
    for v in matters(votes, i):
        if id(v) not in against_club and (alone or given & set(v["te"] or [dziedziny.OTHER]) or any(v["g"][j] in "ZPW" and v["g"][j] != v["g"][i] for j in mates)):
            g, m = v["g"], majority(v["g"], mates)
            add("S", f"{t['S'][v['s']]['d'][:4]}, głos: {ANSWER[g[i]]}{f' (większość {whose}: {ANSWER[m]})' if m else ''}, rada: {g.count('Z')} za, {g.count('P')} przeciw, {g.count('W')} wstrzymań | {v['t']}.{objection(v['t'], v['g'][i]) or meant(v, v['g'][i])} {(v.get('ai') or {}).get('o', '')}{effects(v)}", v)
    for v in votes:
        if not alone and (v.get("in") or {}).get("t") == "klub" and v["in"]["k"] == me["k"]:
            add("I", f"{t['S'][v['s']]['d'][:4]}, projekt zgłoszony przez klub, {'przyjęty' if v['ok'] else 'odrzucony'}, głos: {ANSWER.get(v['g'][i], 'jeszcze nie w radzie')} | {v['t']}. {(v.get('ai') or {}).get('o', '')}", v)
    return out


def fields(t: dict, i: int) -> list[str]:
    """The topics this member's text looks at first: where they voted unlike their club, then those shared out in turn, so that members of
    a club who vote alike are not told of in the same words."""
    mates = [j for j, r in enumerate(t["R"]) if r["k"] == t["R"][i]["k"]]
    said = [v for v in t["V"] if v["u"] and not v.get("taj") and v["g"][i] in "ZPW"]
    unlike = Counter(v["te"][0] for v in said if v["te"] and (m := majority(v["g"], mates)) and m != v["g"][i])
    hard = Counter(k for v in said if split(v["g"]) for k in v["te"][:1])  # divided the council: here a position can be seen
    turn = [k for k, _ in hard.most_common() if k not in DULL]
    turn = turn[i % len(turn):] + turn[:i % len(turn)] if turn else []
    return list(dict.fromkeys([k for k, n in unlike.most_common() if k not in DULL and n > 1][:2] + turn))[:4]


FOLD = str.maketrans("ąćęłńóśźż", "acelnoszz")
COMMON = {w[:5] for w in ("popiera", "glosuje", "przeciw", "wstrzymuje", "sprawach", "sprawie", "zmiany", "nowych", "nowej", "nowe", "miejskich", "miasta", "tarnowie", "zwykle", "wiekszosci", "takich", "takze", "uchwaly", "jest", "przy", "oraz", "tych", "choc", "przez", "tego", "rejon", "ulicy", "roku", "stycznia", "budowa")}
ABOUT = {"podatki": "podatków i opłat", "budzet": "budżetu", "drogi": "dróg i autobusów", "plany": "planów zabudowy", "nieruch": "mieszkań i działek miasta", "szkoly": "szkół i przedszkoli",
         "pomoc": "pomocy i zdrowia", "odpady": "śmieci i środowiska", "kultura": "kultury i sportu", "skargi": "skarg i petycji", "rada": "pracy rady i osiedli", "apele": "apeli i stanowisk"}


def beside(t: dict, i: int) -> str:
    """How this person votes beside their club, or the council when they have none: counted, so written here and not by the model."""
    k = t["R"][i]["k"]
    alone = t["K"][k]["s"] == "bez-klubu" or sum(r["k"] == k and not r.get("do") for r in t["R"]) < 3
    mates, them = [j for j, r in enumerate(t["R"]) if alone or r["k"] == k], "większość rady" if alone else "klub"
    both_ = [(v, v["g"][i] != m) for v in t["V"] if v["u"] and not v.get("taj") and v["g"][i] in "ZPW" and (m := majority(v["g"], mates))]
    other = [v for v, x in both_ if x]
    if not both_:
        return ""
    if not other:
        return f"{('Zawsze głosuje tak jak', 'W każdym głosowaniu jest po tej samej stronie co')[i % 2]} {them}."
    top = [ABOUT[x] for x, n in Counter(x for v in other for x in v["te"][:1] if x in ABOUT).most_common(2) if n > 1]
    share = len(other) / len(both_)
    how = ("Prawie zawsze głosuje tak jak {}", "Rzadko głosuje inaczej niż {}") if share < .025 else ("Zwykle głosuje tak jak {}", "Czasem głosuje inaczej niż {}") if share < .08 else ("Dość często głosuje inaczej niż {}",) * 2
    say = how[i % 2].format(them)
    return say + (f", {'najczęściej' if 'inaczej' in say else 'a inaczej najczęściej'} w sprawach {' oraz '.join(top)}" if top else "") + "."


HABITS = (("Z", "popiera", r"\bpopiera(?:ła?)?\b|\b(?:jest|głosuje) za\b"), ("P", "jest przeciw", r"\b(?:jest|głosuje) przeciw\b|\bsprzeciwia się\b"), ("W", "wstrzymuje się", r"\bwstrzymuje się\b"))


ONCE = {"popiera": (r"\bpopiera(?:ła?)?\b", "poparł"), "jest za": (r"\bjest za\b", "był* za"), "głosuje": (r"\bgłosuje (?=za\b|przeciw\b)", "głosował* "), "jest przeciw": (r"\bjest przeciw\b", "był* przeciw"),
        "sprzeciwia się": (r"\bsprzeciwia się\b", "sprzeciwił* się"), "wstrzymuje się": (r"\bwstrzymuje się\b", "wstrzymał* się")}


def once(text: str, word: str, title: str) -> str:
    """"Jest przeciw" of one vote against is "był przeciw": true, and the sentence stays."""
    for name in {"popiera": ("popiera", "jest za", "głosuje"), "jest przeciw": ("jest przeciw", "sprzeciwia się", "głosuje")}.get(word, (word,)):
        said, past = ONCE[name]
        text = re.sub(said, past.replace("*", "a" if title == "radna" else "") + ("a" if name == "popiera" and title == "radna" else ""), text, flags=re.I)
    return text[:1].upper() + text[1:]


def some(text: str) -> str:
    """A few votes are not the whole matter: "była przeciw inwestycjom drogowym" of one who backed most of them is "przeciw niektórym"."""
    if re.search(r"niektór|większoś", text, re.I):
        return text
    text = re.sub(r"(?i)(\b(?:była?|głosowała?) przeciw )(?=\w+om\b)", r"\1niektórym ", text)
    text = re.sub(r"(?i)(\bwstrzymała? się (?:[^,.;]*? (?:i|oraz) )?przy )(?=\w+ach\b)", r"\1niektórych ", text)
    text = re.sub(r"(?i)(\bprzy (?:\w+ i )?)((?:\w+ych )?\w+ach\b[^,.;]* (?:była?|głosowała?) przeciw)", r"\1niektórych \2", text)  # one of twenty road votes
    return re.sub(r"(?i)(\bprzy )(\w+ach\b[^,.;]* wstrzymała? się)", r"\1niektórych \2", text)


def objection(title: str, answer: str) -> str:
    """How to tell of a vote on "Sprzeciw wobec …": the double "no" was told the wrong way round in every second text."""
    m = re.match(r"sprzeciw (wobec [^.(]+?)(?: przy ul\..*)?$", title.strip(), re.I)
    return "" if not m or answer not in "ZPW" else " O tym głosie pisz dokładnie tak: „" + {"Z": "popar*ł sprzeciw", "P": "nie popar*ł sprzeciwu", "W": "wstrzymał* się przy sprzeciwie"}[answer].replace("popar*ł", "poparł*") + f" {m[1]}”."


def rare(text: str, kinds: set[str], meta: list[dict]) -> str:
    """The word that tells of a habit there is one vote for: "jest przeciw" of a single vote against."""
    if kinds & set("PF"):
        return ""
    if meta and all("share" in m for m in meta):  # only how many votes a topic had: most of them have to be so
        return next((word for a, word, said in HABITS if re.search(said, text, re.I) and any(m["share"][a] < .6 for m in meta)), "")
    n = Counter()
    for m in meta:
        if a := m.get("g_me") or m.get("answer"):
            n[a] += len(m.get("ns") or [0])
    return next((word for a, word, said in HABITS if re.search(said, text, re.I) and n[a] < (2 if a == "Z" else 3)), "")  # two votes against are no stance


PLAIN = {"tarnow", "miasta", "miasto", "miejsk", "ulicy", "budowy", "budowa", "sprawi", "wobec", "nowy", "nowa", "nowe", "zmiana", "zmiany", "roku", "mln", "system", "budzet", "sprzec", "stanow", "od", "dla", "przy"}


def about(title: str) -> set[str]:
    return {w for w in words(title) if not w.isdigit()} - PLAIN


def narrow(text: str) -> bool:
    return bool(DETAIL.search(text) or re.search(r"\d", text)) and not AWAY.search(text)


def opposite(text: str, meta: list[dict], given: list[dict], least: float = .5) -> list[str]:
    """Votes of this person the sentence does not name that say the other thing of the same matter, at least that share of all: "jest
    przeciw dopłatom" of one who refused one subsidy and backed two (1.1.2027). given: [{n, t, a}], all their votes."""
    named = {n for m in meta for n in ([m["n"]] if "n" in m else m.get("ns", []))}
    for a, other, said in (("Z", "P", HABITS[0][2]), ("P", "Z", HABITS[1][2])):
        mine = [x for x in given if x["n"] in named and x["a"] == a]
        if mine and re.search(said, text, re.I) and not any(x["n"] in named and x["a"] == other for x in given):
            told = {w[:5] for w in words(text)}
            against = [x for x in given if x["a"] == other and any(len(about(x["t"]) & about(m["t"])) >= 2 and {w[:5] for w in about(x["t"]) & about(m["t"])} & told for m in mine)]
            same = [x for x in given if x["a"] == a and any(x["n"] == m["n"] or len(about(x["t"]) & about(m["t"])) >= 2 for m in mine if {w[:5] for w in about(m["t"])} & told)]
            if same and against and len(against) >= least * (len(same) + len(against)):
                return [x["t"] for x in against][:3]
    return []


CLAUSE = re.compile(r"[,;.]\s*|\s(?:a|ale|lecz|choć|natomiast)\s|\s(?:i|oraz)\s(?=(?:jest|była?|nie|popiera|poparła?|głosuje|głosowała?|wstrzym\w+|sprzeciwi\w+|odrzuc\w+)\b)")
AGAINST_IT = re.compile(r"sprzeciw|odrzuc|odm[oó]w|stanowisko w sprawie|petycj|skarg", re.I)  # to vote for it is to say no to the thing in its title


ANY_FEE = {"wyzsz", "oplat"}  # the dearer meals of a nursery are no "podwyżki opłat za śmieci"
RELIEF = re.compile(r"zwolnieni|\bulg|dopłat|dotacj|\btani|darmow|bezpłatn", re.I)


def _stems(text: str) -> set[str]:
    """The matters a text names, alike in every form: "łączeniem" and "Połączenie", "podwyżki" and "wyższe stawki"."""
    low = re.sub(r"(?:\bul\.|\bal\.|\bulic\w*) .*", "", text.lower())  # "ul. Komunalna" is no matter of "mieszkania komunalne"
    low = re.sub(r"\bplan(?:y|u|ów|om|em|ie|ach|ami)?\b", "plan", low)  # "planach" is no start of "planu"
    low = re.sub(r"\bulg(?:i|ę|ą|om|ach|ami|dze)\b", "ulga", low)
    low = re.sub(r"\b(?:po)?łącz", "łącz", re.sub(r"\bpodwyż\w*", "wyższe", low))
    return {w.translate(FOLD)[:5] for w in re.findall(r"[a-ząćęłńóśźż]{4,}", low) if w not in PLAIN} - COMMON


def _matter(title: str) -> set[str]:
    """_stems of a vote's title; new rates of a tax or a fee are its rise, though "Podatek od nieruchomości od 1 stycznia" does not say so."""
    return _stems(title) | ({"wyzsz"} if re.match(r"(?:podatek|opłat[ay]|nowe opłaty)\b", title, re.I) and re.search(r"stawk|od \d|\d zł|nowe opłaty", title, re.I) else set())


def _alike(a: set[str], b: set[str]) -> int:
    return sum(any(x.startswith(y) or y.startswith(x) for y in b) for x in a)  # "plan" and "planów", "dróg" and "drogi"


def _of_it(stems: set[str], given: list[dict], least: int = 0) -> list[dict]:
    """The votes about the thing these stems name."""
    out = [x for x in given if not AGAINST_IT.search(x["t"]) and _alike(stems, _matter(x["t"])) >= max(min(2, len(stems)), least) and _alike(stems - ANY_FEE or stems, _matter(x["t"]))]
    return [x for x in out if not RELIEF.search(x["t"])] if "wyzsz" in stems else out  # who is let off a tax says nothing of its rises


def _head(text: str) -> str:
    """The first thing named after the verb: "sieć" of "wstrzymał się przy nowej sieci szkół"."""
    after = re.split(r"(?i)\b(?:przy|przeciw|za|popiera(?:ła?)?|poparła?)\s", text, maxsplit=1)[-1]
    return next((next(iter(x)) for w in after.split() if (x := _stems(w))), "")


BACKED = re.compile(r"(?i)((?<!\bnie )\bpoparła? )(?=\w+[yi]\b)(?!niektór)([^,.;]+)")


def not_all(text: str, given: list[dict]) -> str:
    """"Poparł dopłaty" of one who backed one subsidy of three: "poparł niektóre dopłaty" (1.1.2027)."""
    def one(m):
        of = _of_it(_stems(m[2]), given) if _stems(m[2]) else []
        return m[1] + ("niektóre " if sum(x["a"] != "Z" for x in of) > sum(x["a"] == "Z" for x in of) else "") + m[2]
    return BACKED.sub(one, text)


def outvoted(text: str, given: list[dict]) -> list[str]:
    """Titles of the votes that say a habit in the sentence is not this person's: "jest za łączeniem szkół" of one who abstained
    on fifteen of sixteen (1.1.2027). Each clause against every vote about what it names; given: as in opposite()."""
    for part in CLAUSE.split(text):
        said = [a for a, _, verb in HABITS if re.search(verb, part, re.I)]
        once_ = not said and bool(re.search(r"\bwstrzymała? się\b", part, re.I))  # told as a few votes: wrong only where more were against
        said = ["W"] if once_ else said
        if len(said) != 1:
            continue
        # "przy sprzeciwie wobec spalarni oraz zmianach planów": two things, of which only the first is an objection
        for thing in re.split(r"\s(?:i|oraz)\s" + ("" if AGAINST_IT.search(part) else r"(?=(?:przy|za|przeciw|wobec|w)\s)"), part):
            stems = _stems(thing)
            if not stems or AGAINST_IT.search(re.sub(r"(?i)\bsprzeciwia się\b", "", thing)):
                continue
            said_no = [x["t"] for x in given if said[0] != "W" and x["a"] == said[0] and re.match("sprzeciw wobec", x["t"], re.I) and _alike(stems, _stems(x["t"])) >= min(2, len(stems))]
            if said_no:  # "głosuje za budową spopielarni" of one who backed the objection to it
                return said_no
            about_it = _of_it(stems, given, len(stems) - 1 if once_ else 0)
            if (head := _head(thing)) and (same := [x for x in about_it if _alike({head}, _matter(x["t"]))]):
                about_it = same  # "nowa sieć szkół i przedszkoli" is not their merging
            others = [x["t"] for x in about_it if x["a"] != said[0]]
            if once_:
                no = [x["t"] for x in about_it if x["a"] == "P"]
                if len(no) > sum(x["a"] == "W" for x in about_it):
                    return no[:3]
            elif said[0] == "W" and others and len(about_it) - len(others) < 2:  # one abstention is no habit
                return others[:3]
            elif len(about_it) >= 3 and len(others) >= len(about_it) / 2:  # a stance is what most of the votes say
                return others[:3]
    return []


NOTHING = re.compile(r"\b(?:niczego|niczemu|nicz[ey]m|nikogo)\b|\bw żadn\w+ (?:dziedzin|spraw)|\bwszystkie głosy (?:oddał|był)", re.I)  # a sentence about there being nothing to say
UNNAMED = re.compile(r"\b(?:przy|wobec|za|przeciw) (?:jej|jego|ich|tym terenie|tego terenu)\b|\bzmian\w+ w (?:szkołach|planach|podatkach|opłatach|mieście)\b", re.I)  # "przy jej planach wstrzymała się" of one who voted against them: nobody can check it, nor see what is meant
ASIDES = re.compile(r",? (?:choć|a|tak jak|podobnie jak|ale) (?:prawie )?cała rada\b[^,.;]*", re.I)
FIELD = re.compile(r"^W (?:szkołach|podatkach|opłatach|podatkach i opłatach|drogach|mieszkaniach|planach|pomocy|kulturze) (?=(?:jest|był|popiera|poparł|głos|wstrzym|nie ))", re.I)
MENDED = ((ASIDES, ""), (FIELD, ""), (re.compile(r"\bza pomocą dla\b", re.I), "za wsparciem dla"),  # "głosuje za pomocą" is "votes by means of"
          (re.compile(r"\bprzy niższej uldze na śmieci nie (poparła?) obniżki", re.I), r"nie \1 niższej ulgi na śmieci"),
          (re.compile(r" i kulturą, sportem\b"), ", kulturą i sportem"),
          # the model's own slips, found on the page on 2.1.2027
          (re.compile(r"\b(popiera(?:ła?)?|poparła?) apelu\b", re.I), r"\1 apel"), (re.compile(r"\brzadszych odbiorów\b(?=.*śmieci)", re.I), "rzadszym odbiorom"), (re.compile(r"\bnowym sieci\b"), "nowej sieci"),
          (re.compile(r"\b(osób|osobom) nie(?:pełno)?sprawn(ych|ym)\b", re.I), r"\1 niepełnosprawn\2"), (re.compile(r"\bdla nie(?:pełno)?sprawnych\b", re.I), "dla osób niepełnosprawnych"),
          (re.compile(r"^Zgadzają się\b"), "Zgadza się"), (re.compile(r"\bw (jednym|innym|innych|niektórych) głos(ie|ach)\b"), lambda m: f"w {m[1]} głosowani{'u' if m[2] == 'ie' else 'ach'}"),
          (re.compile(r"(?<=podwyżce opłaty za śmieci), (?:bo|któr\w+) utrzym\w+ [^,.;]*", re.I), ""),  # a rise does not keep a fee where it was
          (re.compile(r", (?:bo|więc|dlatego) [^,.;]*"), ""),  # why, and what came of it, is not in the votes
          (re.compile(r" im\. [A-Z]\.$"), "."), (re.compile(r"^(?:odrzuca|odrzuciła?) (?=darmow)", re.I), lambda m: f"{m[0]}petycje o "), (re.compile(r"^Utrzymuje diety\b"), "Popiera utrzymanie diet"))
HALVES = re.compile(r", (?:a|ale|lecz|natomiast) ", re.I)


def mended(text: str) -> str:
    for what, by in MENDED:
        text = what.sub(by, text)
    return text[:1].upper() + text[1:]


def _told(text: str) -> tuple[str, frozenset[str]]:
    """(how they voted, on what) of half a sentence; on nothing when it names several matters."""
    kind = next((a for a, verb in (("W", r"wstrzym"), ("P", r"przeciw|nie popar|odrzuc"), ("Z", r"popiera|popar|\bza\b|wspiera")) if re.search(verb, re.sub(r"(?i)sprzeciw", "", text), re.I)), "")
    return kind, frozenset() if re.search(r",|\s(?:i|oraz)\s", text) else frozenset(_stems(re.sub(r"(?i)\b(?:wstrzym\w+ się|nie|popar\w+|popiera\w*|wspiera\w*|głosuje|głosował\w*|był\w*|ta osoba)\b", "", text)))


def twice(sentences: list[str]) -> list[str]:
    """The sentences half of which an earlier one has told: the same vote on the same matter."""
    seen, out = set(), []
    for x in sentences:
        halves = {h for y in HALVES.split(x.rstrip(".")) if len((h := _told(y))[1]) > 1 and h[0]}
        if halves & seen:
            out.append(x)
        seen |= halves
    return out


def told_once(sentences: list[str]) -> list[str]:
    """Without the half an earlier sentence has told: "wstrzymała się przy sprzeciwie wobec budowy" stood twice in one text (2.1.2027)."""
    out: list[str] = []
    for x in sentences:
        if twice([*out, x])[-1:] == [x]:
            before = {_told(y) for z in out for y in HALVES.split(z.rstrip("."))}
            left = [y for y in HALVES.split(x.rstrip(".")) if not _told(y)[1] or _told(y) not in before]
            x = f"{left[0][:1].upper()}{left[0][1:]}." if len(left) == 1 and VERB.search(left[0]) else "" if not left else x
        out.append(x)
    return [x for x in out if x]


TAX = re.compile(r"(przeciw (?:wyższym|nowym) stawkom podatku od nieruchomości)(?! (?:na|od) )", re.I)
UNFOUNDED = re.compile(r"(przeciw uznaniu skarg\w*[^,.;]* za )(?=zasadn)", re.I)


def placed(text: str, t: dict, i: int) -> str:
    """What only the votes themselves tell: the years of the tax rates refused, beside the ones backed ("popiera podwyżki podatku, ale był
    przeciw wyższym stawkom"); that a complaint was held unfounded; the past tense for one who has left the council."""
    mine = [v for v in t["V"] if v.get("u") and v["g"][i] == "P"]
    if TAX.search(text) and (years := sorted({int(t["S"][v["s"]]["d"][:4]) + (t["S"][v["s"]]["d"][5:7] > "06") for v in mine if v["ok"] and re.search(r"podatek od nieruchomości na terenie", v["full"], re.I)})):
        text = TAX.sub(lambda m: f"{m[1]} na {', '.join(map(str, years[:-1]))}{' i ' if len(years) > 1 else ''}{years[-1]} rok", text)
    if UNFOUNDED.search(text) and any("skarg" in v["full"].lower() and "bezzasadn" in str((v.get("ai") or {}).get("za")) for v in mine):
        text = UNFOUNDED.sub(r"\1bez", text)
    if t["R"][i].get("do"):
        girl = t["R"][i].get("ty") == "radna"
        for word, (said, past) in ONCE.items():
            text = re.sub(said, lambda m, p=past.replace("*", "a" if girl else "") + ("a" if word == "popiera" and girl else ""): p[:1].upper() + p[1:] if m[0][0].isupper() else p, text, flags=re.I)
        text = re.sub(r"\bjest po tej samej stronie\b", f"był{'a' if girl else ''} po tej samej stronie", text)
    return text


def one_vote(text: str, given: list[dict], title: str) -> str:
    """"Wstrzymuje się przy obniżaniu ulgi śmieciowej" of the only vote there was on it: "wstrzymał się"."""
    for part in HALVES.split(text.rstrip(".")) if title else ():
        said = [(a, word) for a, word, verb in HABITS[1:] if re.search(verb, part, re.I)]
        if len(said) == 1 and (stems := _stems(part)) and not AGAINST_IT.search(re.sub(r"(?i)\bsprzeciwia się\b", "", part)) and [x["a"] for x in _of_it(stems, given)] == [said[0][0]]:
            new = once(part, said[0][1], title)
            text = text.replace(part, new if text.startswith(part) else new[:1].lower() + new[1:])
    return text


def sound(text: str, given: list[dict], title: str = "") -> str:
    """The sentence, or the half of it that this person's votes bear out, or "": "Jest przeciw łączeniu szkół, a przy nowej sieci szkół
    wstrzymuje się" went whole for its second half, and fourteen votes against with it (1.1.2027)."""
    wrong = lambda x: bool(NOTHING.search(x) or UNNAMED.search(x) or outvoted(REST.sub("", x), given))  # noqa: E731
    text = one_vote(not_all(mended(text), given), given, title)
    text = some(text) if title else text
    if not wrong(text):
        return text
    halves = HALVES.split(text.rstrip("."))
    good = [x for x in halves if not wrong(x) and VERB.search(x) and len(x.split()) > 2]
    half = re.sub(r"(?i)^(?:także|też|również|potem) ", "", good[0]) if len(halves) == 2 and len(good) == 1 else ""
    return half and half[:1].upper() + half[1:] + ("." if text.endswith(".") else "")


def honest(text: str, t: dict, i: int) -> str:
    """A text written before, as the page shows it: without what the votes do not bear out."""
    given = votes_of(t, i)
    said = told_once([x for x in (sound(x, given, t["R"][i].get("ty", "") if "R" in t else "") for x in SENTENCE.split(text)) if x])
    return placed(" ".join(said), t, i) if "R" in t and "S" in t else " ".join(said)


def votes_of(t: dict, i: int) -> list[dict]:
    return [{"n": n, "t": v["t"], "a": v["g"][i]} for n, v in enumerate(t["V"]) if v["u"] and not v.get("taj") and v["g"][i] in "ZPW"]


def usually(text: str) -> str:
    """"Jest przeciw podwyżkom" of one who backed one of them: "Zwykle jest przeciw podwyżkom"."""
    out = re.sub(r"\b(?:popiera|(?:jest|głosuje) (?:za|przeciw)|sprzeciwia się)\b", lambda m: "zwykle " + m[0][0].lower() + m[0][1:], text, count=1, flags=re.I)
    return text if HABIT.search(text) else out[:1].upper() + out[1:]


def sidestepped(text: str, given: list[tuple[dict, str]]) -> bool:
    """To abstain on an objection to a thing, or on refusing a petition for it, told as to abstain on the thing."""
    if not re.search(r"wstrzym", text, re.I) or re.search(r"sprzeciw|odrzuc|odm[oó]w|rezygn|petycj|wnios", text, re.I):
        return False
    said = {w[:5] for w in words(text)}
    shared = lambda v: len({w[:5] for w in about(v["t"])} & said)  # noqa: E731
    return any(a == "W" and (re.match(r"(?:sprzeciw|stanowisko w sprawie)", v["t"], re.I) and shared(v) or re.search(r"odrzuceni\w+ (?:petycji|wniosku)", v["t"], re.I) and shared(v) > 1) for v, a in given)


MUCH = 5  # votes against, or abstentions, on one matter: what a person stands for more than anything else


def strongest(known: dict[str, tuple[str, dict | None]]) -> str | None:
    """The line with the most votes against (or abstentions) on one matter: fifteen against merging schools were left out for one
    on housing allowances (1.1.2027)."""
    most = max(((len(v["ns"]), k) for k, (_, v) in known.items() if v and v.get("ns") and v.get("answer") in ("P", "W")), default=(0, ""))
    return most[1] if most[0] >= MUCH else None


def unlike(t: dict, i: int, topic: str = "") -> dict | None:
    """The matter on which this person most often did not vote for, {answer, ns, votes}, counted from the titles: the model's own groups
    hid fifteen votes against merging schools (1.1.2027). None under MUCH votes. topic: only there, any topic."""
    best: list[int] = []
    for a in "PW":
        mine = {n: _matter(v["t"]) for n, v in enumerate(t["V"]) if v["u"] and not v.get("taj") and v["g"][i] == a and (topic in v["te"] if topic else not set(v["te"][:1]) & DULL) and not AGAINST_IT.search(v["t"])}
        for stem in {x for xs in mine.values() for x in xs}:
            if len(ns := [n for n, xs in mine.items() if stem in xs]) > len(best):
                best, answer = ns, a
    return {"answer": answer, "ns": best, "te": t["V"][best[0]]["te"], "votes": [t["V"][n] for n in best]} if len(best) >= MUCH else None


def tells(text: str, much: dict, every: list[dict]) -> bool:
    """Does the text say how this person voted on that matter?"""
    verb = {"P": r"przeciw|nie popar|odrzuc|sprzeciwi", "W": r"wstrzym"}[much["answer"]]
    parts = [x for x in CLAUSE.split(text) if re.search(verb, x, re.I)]
    parts += [y for x in parts for y in re.split(r"\s(?:i|oraz)\s", x)]  # "łączeniu szkół i dodatkowym lokalizacjom"
    count = Counter(w for v in much["votes"] for w in _matter(v["t"]))
    common = {w for w, n in count.items() if n >= len(much["ns"]) / 4} | {"placo"}
    for x in parts:
        stems = _stems(x)
        if stems and all(_alike({w}, common) for w in stems) and len({v["n"] for v in _of_it(stems, every)} & set(much["ns"])) > 1:  # "szkół sportowych" are only some of the schools
            return True
    return False


ONE = """Napisz jedno zdanie, najwyżej 14 słów, o tym, jak radny miasta głosuje w jednej sprawie. Przeczytają je mieszkańcy.

{voice}
- Zacznij od „{start}”. Powiedz ogólnie, o co chodzi w tych uchwałach, np. „{start} podwyżkom biletów” albo „{start} sprzedaży lasów” (odmień, jak trzeba).
- Bez nazw placówek, numerów, liczb, dat i adresów, bez powodów i ocen.
- „dowody” to zawsze ["T1"].

T1: {line}"""


def about_much(ai, much: dict, title: str, every: list[dict]) -> str:
    """One sentence on that matter, for a text that leaves it out; "" when none holds."""
    line = f"{len(much['ns'])} uchwał, głos: {ANSWER[much['answer']]} | " + "; ".join(f"{v['t']}{meant(v, much['answer'])}" for v in much["votes"][:16])
    start = {"P": "Jest przeciw", "W": "Wstrzymuje się przy"}[much["answer"]]
    ans = ai.ask_info(ONE.format(voice=VOICE[title], start=start, line=opis.clip(line, 3000)), SCHEMA)
    out, _ = checked({"zdania": (ans or {}).get("zdania", [])[:1]}, {"T1": (line, much)}, title, votes_=every, least=1)
    return out["o"] if out and tells(out["o"], much, every) else ""


def named_(x: dict, known: dict) -> list[str]:
    return [k for k in dict.fromkeys(re.findall(r"[AFPGSIT]\d+", " ".join(map(str, x.get("dowody") or [])))) if k in known]


def checked(ans: dict, known: dict[str, tuple[str, dict | None]], title: str = "", say: list[str] | None = None, begins: int | None = None, votes_: list[dict] | None = None, least: int = SENTENCES[0], topic: bool = False) -> tuple[dict | None, list[str]]:
    """(the text and its votes, what was left out): a sentence whose lines do not say it is not kept.
    title: what the minutes call this person; say: gets what only reads badly (style). topic: a text on one topic (wtemacie.py), which may
    name a year, a petition or a matter the whole council agreed on."""
    kept, mixed, votes, gone, topics, common, single = [], [], [], [], set(), 0, 0
    for x in ans.get("zdania") or []:
        text = re.sub(r"\s*[\[(](?:[AFPGSIT]\d+[,; ]*)+[\])]", "", opis.latin(re.sub(r"\s+", " ", str(x.get("tekst") or "")))).strip()
        text = ordered(text if title else nobody(text))
        text = sound(text, votes_ or [], title) or text  # what is wrong as a whole is refused below, with the reason
        mine = REST.sub("", text)
        if title and (word := rare(mine, {k[0] for k in named_(x, known)}, [known[k][1] or {} for k in named_(x, known)])):
            text = once(text, word, title)
            mine = REST.sub("", text)
        named = named_(x, known)
        said, kinds = " ".join(known[k][0] for k in named), {k[0] for k in named}
        meta = [known[k][1] or {} for k in named]
        answers = {m.get("g_me") or m.get("answer") for m in meta}
        numbers = set(re.findall(r"\d+", text)) - set(re.findall(r"\d+", said))
        given = [(m["vote"], m["g_me"]) for m in meta if "vote" in m] + [(v, m["answer"]) for m in meta for v in m.get("votes", [])]
        bad = ("brak dowodów" if not named else "odwrócone znaczenie: to był głos przeciw uchwale, która sama czemuś się sprzeciwiała albo coś kończyła" if turned(text, given) else "odwrócone znaczenie: głos był przeciw zmianie, nie przeciw temu, co było" if inverted(mine, given) else "odwrócone znaczenie: głos za uznawał skargę za bezzasadną" if complaint(text, given) else "wstrzymanie się to nie poparcie ani odrzucenie" if NOT_BACKED.search(text) else "zdanie bez czasownika" if title and not VERB.search(ASIDE.sub("", text)) else "nie licz głosów sam: bez „trzykrotnie”, „trzy razy”" if TIMES.search(text) else "niezrozumiałe podwójne przeczenie: napisz, że poparto albo nie poparto sprzeciwu" if re.search(r"brak\w* sprzeciwu|przeciw sprzeciw", text, re.I) else "bełkot" if opis.babble(text) else f"liczby spoza podanych wierszy: {', '.join(sorted(numbers))}" if numbers else "powód albo ocena" if MOTIVE.search(text)
               else "nic nie mówi o tej osobie: pisz tylko o tym, co jest" if EMPTY.search(text) or NOTHING.search(text) else "nie wiadomo, o co chodzi: nazwij sprawę wprost, bez „jej”, „jego” i bez „zmian w szkołach”" if UNNAMED.search(text) else "zwyczaj bez P, F ani A" if HABIT.search(text) and not kinds & set("PFA") and not any("share" in m for m in meta) and not any(len(m.get("ns", [])) > 2 for m in meta)
               else "to było wstrzymanie się: napisz „wstrzymał się” albo „wstrzymała się”, nie „nie poparł”" if re.search(r"\bnie poparła?\b", mine, re.I) and answers - {None} and "P" not in answers and not kinds & set("PF")
               else f"„{few}” po jednym głosie: napisz w czasie przeszłym albo dodaj wiersze z innymi takimi głosami" if (few := rare(mine, kinds, meta))
               else f"głosy tej osoby mówią co innego ({'; '.join(most)}): sprawdź, jak głosowano najczęściej, i to napisz" if (most := outvoted(mine, votes_ or [])) else f"w tej sprawie były też głosy odwrotne ({'; '.join(two)}): napisz „przeciw niektórym…” w czasie przeszłym albo pomiń" if (two := opposite(mine, meta, votes_ or [])) else "to było wstrzymanie się przy uchwale, która się sprzeciwiała, nie przy samej sprawie" if sidestepped(mine, given) else "za szczegółowo: napisz ogólnie, o jakie sprawy chodzi, bez tytułów, liczb, dat, adresów i zmian budżetu" if narrow(text) and not topic else "obecność bez wiersza A" if AWAY.search(text) and "A" not in kinds else "nie było głosu przeciw" if kinds and kinds <= set("GSIT") and None not in answers and re.search(r"(?<!s)przeciw", mine, re.I) and "P" not in answers
               else "nie było wstrzymania się" if kinds and kinds <= set("GSIT") and None not in answers and re.search(r"wstrzym", mine, re.I) and "W" not in answers else (f"zła forma: miasto pisze „{title}”, nigdy „ta osoba”" if title else "płeć w czasowniku: napisz „ta osoba poparła” albo „głos za”") if misnamed(mine if title else text, title) else "obce litery" if opis.foreign(text) else "po angielsku" if opis.english(text)
               else "tak głosowała prawie cała rada, a o jednej takiej sprawie już jest: wybierz sprawę, przy której głosowano różnie" if common and meta and not topic and all(m.get("all") for m in meta) else "")
        if bad or not text:
            gone.append(f"{bad}: {text[:110]}")
            continue
        single += bool(named) and all(k[0] == "T" and len(m.get("ns") or []) == 1 for k, m in zip(named, meta))
        common += bool(meta) and all(m.get("all") for m in meta)
        text = some(text) if title else text
        text = re.sub(r"(?i)(\b(?:głosuje|głosowała?|jest|była?) za \w+ą \w+)ę\b", r"\1ą", text)  # "za tańszą komunikację"
        kept.append(text if text[-1] in ".!?" else text + ".")
        mixed.append(bool(opposite(mine, meta, votes_ or [], .2)))
        votes += [n for m in meta for n in ([m["n"]] if "n" in m else m.get("ns", []))]
        for m in meta:  # a rise of the property tax is about money, though it is under "Mieszkania i działki" too
            of = [v["te"] for v in m["votes"]] if m.get("votes") else [m["te"]] if "te" in m else []
            topics |= MONEY if of and all(MONEY & set(te) for te in of) else set(m.get("te", [])[:1] or (["inne"] if of else []))
    kept = kept[:SENTENCES[1]]
    if kept:  # the sentence before it may have been left out: "Wstrzymał się też przy apelu" cannot be the first
        kept[0] = re.sub(r"^((?:[^\s,]+ ){1,4}?)(?:też|także|również|natomiast) ", r"\1", kept[0])
    if say is not None:
        say += style(kept, begins)
        if (top := strongest(known)) and not set(known[top][1]["ns"]) & set(votes):
            say += [f"brakuje najważniejszego: napisz ogólnie o wierszu {top} ({len(known[top][1]['ns'])} takich głosów)"] * 2
        say += ["całe zdanie o jednej uchwale: napisz o całej dziedzinie albo o sprawie z kilkoma głosami"] * (0 if topic else single)
        if "A3" in known and not any(AWAY.search(x) for x in kept):
            say += ["brakuje zdania o nieobecności z wiersza A3, z liczbą sesji i datą"] * 3  # worse than any other fault
    kept = [usually(x) if m else x for x, m in zip(kept, mixed)]
    if least > 1 and BURDEN.search(" ".join(kept)) and topics and len(topics - MONEY) < BESIDES:
        return None, [*gone, "obraz jednostronny, prawie same opłaty, podatki i budżet: dodaj konkretne sprawy z co najmniej 2 innych dziedzin T, np. ze szkół, dróg, pomocy, kultury"]
    return ({"o": " ".join(kept), "v": list(dict.fromkeys(votes))} if len(kept) >= least else None), gone


def write(ai, t: dict, i: int, notes: dict[str, list[dict]] | None = None, told: dict[str, str] | None = None) -> tuple[dict | None, list[str]] | None:
    """(the text or None, what was left out) of t["R"][i]; None when no answer came. t: a term as the page has it."""
    r, club = t["R"][i], t["K"][t["R"][i]["k"]]
    title = r.get("ty", "")
    at = {id(v): n for n, v in enumerate(t["V"])}
    known = {k: (text, v and ({"n": at[id(v)], "g_me": v["g"][i], "te": v["te"], "vote": v} if "g" in v else v)) for k, (text, v) in lines(t, i, notes, told).items()}
    every = votes_of(t, i)
    begins = first(known, i, any(x["a"] in "PW" for x in every))
    days = sorted(s["d"] for s in t["S"])
    ask = lambda most: PROMPT.format(  # noqa: E731
        since=_day(days[0]), until=_day(days[-1]), who=r["n"] + (f", {r['f']}" if r.get("f") else ""), club="bez klubu" if club["s"] == "bez-klubu" else club["n"],
        fields=", ".join(NAMES[k] for k in fields(t, i)), first="Pierwsze zdanie zacznij " + (FIRST[begins] or FIRST[0]).replace("*", "a" if title == "radna" else "").replace("{title}", title or "ta osoba") + "." if begins is not None else "Zacznij od nieobecności z wiersza A3.", voice=VOICE[title], unbacked=UNBACKED[title],
        whose="rady" if any("większość rady" in x for x, _ in known.values()) else "klubu", rest="reszta rady" if any("większość rady" in x for x, _ in known.values()) else "reszta klubu albo rady", lines="\n".join(f"{k}: {opis.clip(x, most if k[0] in "SGI" else 700)}" for k, (x, _) in known.items()))
    if top := strongest(known):
        known[top] = (f"NAJWAŻNIEJSZE, napisz o tym: {known[top][0]}", known[top][1])
    for most in (600, 380, 240, 150):  # letters of a line: every line stays
        given = ask(most).replace("ł* ", "ła " if title == "radna" else "ł ")
        if opis.tokens(given) <= opis.ROOM - 400:  # room for what has to be said again
            break
    gone: list[str] = []
    best = None  # (how much reads badly, the text)
    for _ in range(3):  # what did not hold, or reads badly, is told twice at most
        ans = ai.ask_info(given + (REJECTED.format(bad="; ".join(gone)[:900]) if gone else ""), SCHEMA)
        if not ans:
            return None
        say: list[str] = []
        out, new = checked(ans, known, title, say, begins, every)
        if out and (best is None or len(say) <= best[0]):
            best = len(say), out
        gone += new + say
        if out and not new and not say:
            break
    if best:  # first or last, in turn
        x, own, much = best[1], beside(t, i), unlike(t, i)
        if much and not tells(x["o"], much, every) and (more := about_much(ai, much, title, every)):
            head = more.lower().split()[:3]  # "Jest przeciw łączeniu szkół sportowych" beside "… szkół i przedszkoli": once
            rest = " ".join(y for y in SENTENCE.split(x["o"]) if y.lower().split()[:3] != head)
            x.update(o=f"{rest} {more}" if begins is None else f"{more} {rest}", v=list(dict.fromkeys([*much["ns"], *x["v"]])))
        x["o"] = f"{own} {x['o']}" if begins == 1 else f"{x['o']} {own}"
    return best and best[1], gone


def due(t: dict, i: int) -> str | None:
    """What a text of this person is made of (it changes with every session), or None when there is too little to say."""
    if sum(v["u"] and v["g"][i] in "ZPW" for v in t["V"]) < LEAST:
        return None
    return f"{VERSION} {len(t['S'])} {max(s['d'] for s in t['S'])}"
