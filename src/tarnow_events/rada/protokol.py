"""The named votes of a council session, read from its minutes (a PDF with text): who voted how, on what, with what result.

The minutes write each vote out: "Za przyjęciem uchwały głosowało 15 osób (names), przeciw były 2 osoby (names), …". Nothing
about the council is known beforehand but the names on the city's page: people() adds those who have left it since."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

from rapidfuzz import fuzz

MONTHS = "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia".split()
MONTH = {n: i for i, n in enumerate(MONTHS, 1)}
CODES = (("za", "Z"), ("przeciw", "P"), ("wstrz", "W"), ("brak", "B"), ("nieobecny", "N"))
START = re.compile(r"(?:Ż(?:aden|adna) z \w+ nie głosował\w* za [^.()]{0,120}?\(|(?:Za|Przeciw)\b[^.()]{0,260}?\bgłosował(?:o|a|y)?\s+\d+\s+(?:osób|osoby|osoba|[Rr]adn\w+)\s*\()")
NAME = re.compile(r"[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]*(?:[ -][A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]+){1,3}")
NUMBER = re.compile(r"\b([IVXLC]+)\s*/\s*(\d+)\s*/\s*(20\d\d)")
SEEN = 10  # votes a person not on the city's page must be named in to count as a councillor


# a full stop that ends a sentence, not "ul.", "Sp. z o.o.", "im. E. Szczeklika"
STOP = "".join(rf"(?<!\b{a})" for a in (r"[^\W\d_]", "ul", "al", "pl", "os", "nr", "im", "św", "ks", "bł", "dr", "Sp", "sp", "tys", "tzw", "woj", "prof", "gen", "ds", "Al", "Ul", "Pl", "Os", "Ks", "Św", "Bł", "abp", "Abp", "bp", "Bp", "kard", "Kard")) + r"\. "


def fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text.lower().replace("ł", "l")).encode("ascii", "ignore").decode()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")


def roman(r: str) -> int:
    v = [dict(I=1, V=5, X=10, L=50, C=100)[c] for c in r]
    return sum(-a if a < b else a for a, b in zip(v, v[1:] + [0], strict=True))


def clean(text: str) -> str:
    """One line, without the running heads and page numbers."""
    lines = (ln for ln in text.replace("\f", "\n").split("\n")
             if not re.fullmatch(r"\s*(?:\d+\s+)?Protokół Nr [XVILC]+/20\d\d .*sesji Rady Miejskiej w Tarnowie z .*|\s*\d+\s*", ln))
    text = re.sub(r"\s+", " ", "\n".join(lines))
    return re.sub(r" ?\d* ?Protokół Nr [XVILC]+/20\d\d \w+ sesji Rady Miejskiej w Tarnowie z (?:dnia )?\d+ \w+ 20\d\d ?r?\.?(?: \d{1,3}(?= ))?", "", text)


def _lists(text: str):
    """The names in brackets behind each vote."""
    for m in START.finditer(text):
        for q in re.finditer(r"\(([^()]*)\)", text[m.start():m.start() + 2600]):
            yield [re.sub(r"\s*-\s*", "-", x.strip()) for x in q[1].split(",")]


def people(texts: list[str], roster: list[str]) -> tuple[list[str], dict[str, str]]:
    """(every councillor of the term: the city's list first, then those who have left; {a name as misprinted or turned
    round in the minutes: the real one})."""
    seen: Counter = Counter()
    for t in texts:
        for names in _lists(t):
            if sum(bool(NAME.fullmatch(n)) for n in names) == len(names):
                seen.update(names)
    known, alias = list(roster), {}
    for name, n in seen.most_common():
        if name in known:
            continue
        words = sorted(fold(name).split())
        same = next((k for k in known if sorted(fold(k).split()) == words or fold(name).endswith(" " + fold(k))), None)
        if not same and n < SEEN:  # a misprint in a name (18.12.2025)
            same = next((k for k in known if fuzz.ratio(fold(name), fold(k)) >= 92), None)
        if same:
            alias[name] = same
        elif n >= SEEN:
            known.append(name)
    return known, alias


def _group(head: str, tail: str) -> str | None:
    """How the people in brackets voted, from the words before and after them."""
    h, t = head.lower(), tail.lower()
    if "nieobecn" in h + t:
        return "nieobecny"
    if "wstrzym" in h.split("głosu,")[-1] and "nikt nie wstrzym" not in h:
        return "wstrz"
    if re.search(r"(?<!nie był )przeciw", h) and "nikt nie był przeciw" not in h and not h.strip().startswith("przeciw przyj"):
        return "przeciw"
    if "nie odd" in h.split(",")[-1] or "nie odda" in t:
        return "brak"
    if "wstrzym" in t:
        return "wstrz"
    if "przeciw" in t:
        return "przeciw"
    return "za" if h.strip().startswith("za") and "nikt nie był" not in h else None


def session(title: str, text: str) -> dict:
    """Of the minutes' title and text: the session's number, day, kind, hours and how many came."""
    title = " ".join(title.split())
    day = re.findall(r"(\d{1,2}) (?:i \d+ )?(\w+) (20\d\d)", title)[-1]
    hours = re.search(r"trwała od (?:godziny|godz\.) (\d{3,4}) do (?:godziny|godz\.) (\d{3,4})", text)
    came = re.search(r"wzięł[oi] udział (\d+) radnych", text)
    kind = "uroczysta" if "uroczyst" in title else "nadzwyczajna" if "nadzwyczajn" in title or "nadzwyczajn" in text[:400] else "zwyczajna"
    rom = re.search(r"Nr ([XVILC]+)", title)[1]
    at = lambda h: f"{int(h[:-2])}:{h[-2:]}"  # noqa: E731
    return {"rom": rom, "nr": roman(rom), "d": f"{day[2]}-{MONTH[day[1]]:02d}-{int(day[0]):02d}", "typ": kind,
            "od": at(hours[1]) if hours else None, "do": at(hours[2]) if hours else None, "ob": int(came[1]) if came else None}


def votes(f: str, known: list[str], alias: dict[str, str]) -> tuple[list[dict], list[str]]:
    """(the session's named votes in their order, what the reading was not sure of)."""
    out, odd, last, everyone = [], [], 0, set(known)
    for m in START.finditer(f):
        i, g, end = m.start(), {}, m.start()
        for q in re.finditer(r"([^()]*?)\(([^()]*)\)(?=([^.(,]{0,60}))", f[i:i + 2600]):
            names = [re.sub(r"\s*-\s*", "-", x.strip()) for x in q[2].split(",")]
            names = [alias.get(x, x) for x in names]
            if not all(n in everyone for n in names):
                if any(n in everyone for n in names):
                    odd.append(f"names: {[x for x in names if x not in everyone]}")
                    names = [n for n in names if n in everyone]
                else:
                    if "." in q[1].strip(" .") and g:
                        break
                    continue
            if g and re.search(r"\. [A-ZŻŹŚ]", q[1]):
                break
            if (k := _group(q[1], q[3] or "")) is None:
                odd.append(f"words: {q[1][:120]}")
                continue
            g.setdefault(k, []).extend(n for n in names if n not in g.get(k, []))
            if (c := re.search(r"(\d+)\D*$", q[1])) and int(c[1]) != len(names):
                odd.append(f"{k}: {c[1]} in words, {len(names)} names")
            end = i + q.end()
        after, ctx = f[end:end + 160], f[max(last, i - 1500):i]
        u = list(re.finditer(r"Uchwała (?:Nr|nr) ([XVILC]+/\d+/20\d\d) Rady Miejskiej w Tarnowie (?:z dnia .{8,24}? r\.? )?(.*?)(?=(?:nie )?została (?:podjęta|przyjęta)|$)((?:nie )?została \w+)?", ctx))
        said = list(re.finditer(r"(?:Głosowan[oy]|Głosowanie|głosowanie|Głosowaniu poddano) (?!projektu uchwały)(.*?)$", ctx))
        point = None
        for point in re.finditer(r"Ad\. ?(\d+)\) (.{5,520}?)(?= ?[–-] ?(?:podjęcie|przyjęcie|projekt) uchw|" + STOP + r"(?=[A-ZŻŹŚ]))", f[:i]):
            pass
        # who presides is chosen by secret ballot: the names in brackets there are those given a card
        if not g.get("za") and point and re.match(r"Wybór \w*[Pp]rzewodnicz", point[2]):
            last = end
            continue
        out.append(_vote(g, known, re.sub(r"\(.*", "", m[0]), after, ctx, nr=u[-1][1] if u else None, named=u[-1][2].strip() if u else None,
                         asked=re.split(r"(?:Głosowan[oy]|Głosowanie) ", said[-1][1])[-1][-600:] if said else None, point=point[2][:420] if point else None))
        last = end
    return out, odd


def ballots(f: str) -> list[tuple[str, str]]:
    """The points of a session settled by secret ballot: (its title, all that the minutes say under it)."""
    heads = list(re.finditer(r"Ad\. ?\d+\) ", f))
    parts = [f[a.end():b] for a, b in zip(heads, [*(h.start() for h in heads[1:]), len(f)], strict=True)]
    return [(re.sub(r"^\[\w+\] ", "", re.split(r" ?[–-] ?podjęcie|" + STOP + r"(?=[A-ZŻŹŚ])", p, maxsplit=1)[0])[:300], p) for p in parts
            if not p.startswith("Zamknięcie obrad")  # with it goes the list of papers, the ballots' among them
            and re.search(r"[Ww] głosowaniu tajnym,?(?: w którym)? wzięło udział|tajn\w+ głosowan\w+ w sprawie wyboru", p)]


def tally(p: str, who) -> dict | None:
    """What the minutes say of a secret ballot: {n: how many voted, r: the votes of each round, w: the outcome}; the form
    rada.js draws. who(text): the councillor named in it, in whatever case."""
    out, chosen, n = [], [], 0
    for part in re.split(r"oddali ogółem (?=\d+ kart)", p)[1:]:
        n, now = int(re.match(r"\d+", part)[0]), {}
        said = re.split(r"Protokół (?:Nr \d+ )?[Kk]omisji", part)[0]
        for m in re.finditer(r"([^.]*?) (?:uzyska|otrzyma)\w+ (\d+) głos\w*( [„\"”]za)?([^.]*)", said):
            if name := who(m[1][-70:]):
                now[("Za: " if m[3] else "") + name] = int(m[2])
                if "wybran" in m[4] or m[3] and re.search(r"(?<!nie )wybrała na", said):
                    chosen.append(name)
        if m := re.search(r"Oddano (\d+) kart\w* z głosami nieważnymi", said):
            now["Głosy nieważne"] = int(m[1])
        if now and sum(now.values()) <= n:  # misread otherwise
            out.append(now)
    if not out:
        return None
    return {"n": n, "w": "Wybór dokonany: " + " i ".join(chosen) if chosen else "Nikogo nie wybrano", "r": out}


def chair(f: str, names: list[str]) -> str | None:
    """Who presides over the council, by how the minutes of a session call them."""
    called = Counter(m[1] for m in re.finditer(r"(?<![Ww]ice)[Pp]rzewodnicząc[ya] (?:Rady Miejskiej )?(?:w Tarnowie )?(\w+ [\w-]+)", f) if m[1] in names)
    return next((n for n, k in called.most_common(1) if k >= 3), None)


# "… - wniosek radnego J. Kowalskiego", "inicjatywa grupy radnych": who asked for a vote held during the session
ASKED = re.compile(r"\b(wnios\w+|inicjatyw\w+|zgłoszon\w+ przez)\s+(?:w sprawie [^–-]{3,90} [–-] )?((?:radn|klub|koła|grupy|komisj|doraźn|prezydent|przewodnicz|wiceprzew)\w*\b)", re.I)


def asker(full: str) -> tuple[str, str] | None:
    """("i" a draft put forward | "w" a motion, the words that say whose)."""
    if not (m := (list(ASKED.finditer(full)) or [None])[-1]):
        return None
    said = re.split(r"[;)”\"]| [–-] |, (?:po|przed) punk| w sprawie| o (?=[a-ząćęłńóśźż])|" + STOP, full[m.start(2):])[0].strip(" .,")
    return ("i" if m[1].lower().startswith("inicjatyw") else "w"), said[:120]


KINDS = (("porządku", "Porządek obrad"), ("poprawk", "Poprawka"), ("uwag", "Uwaga mieszkańców"), ("protokoł", "Protokół"), ("wniosk", "Wniosek"))


def _vote(groups: dict, known: list[str], what: str, after: str, ctx: str, *, nr, named, asked, point) -> dict:
    g: dict[str, str] = {}
    for k, c in CODES:
        for n in groups.get(k, []):
            g.setdefault(n, c)
    if not groups.get("za") and not groups.get("przeciw"):  # "wszyscy" worded oddly
        g = {n: "Z" if c == "W" else c for n, c in g.items()}
    row = "".join(g.get(n, "-") for n in known)
    resolution = "uchwał" in what
    full = re.sub(r"\s+", " ", ((point or named) if resolution else asked) or what).strip()
    if resolution:
        ok = bool(nr) or bool(re.search(r"(?<!nie )została podjęta", ctx))
    else:
        a = after.split("Głosow")[0]
        ok = not re.search(r"\bnie (?:został|przyjęt)|odrzuc", a) if re.search(r"został|odrzuc", a) else row.count("Z") > row.count("P")
    what = re.sub(r"\s*(głosował\w*|\d).*", "", what).strip()
    typ = "Uchwała" if resolution else next((b for a, b in KINDS if a in what), "Sprawa formalna")
    by = None if resolution else asker(full)
    if resolution:
        title = short(full)
    else:
        title = re.sub(r"^wnios\w+ (?:w|z|o) (?:sprawie)?:?\s*|^w sprawie:?\s*", "", full)
        if by:  # who asked has a line of its own
            title = re.sub(r"^wniosku radn\w+ .{3,60}? w sprawie:?\s+", "", title)
            title = re.sub(r"\s*[(–-]\s*(?:wniosek|inicjatywa|radn(?:ego|ej)) [^–-]{4,90}$", "", title)
        title = re.sub(r"^(\w+)([nc])ia\b", r"\1\2ie", short(title)).replace("Zwrotu ", "Zwrot ", 1)
    return {"nr": nr if resolution else None, "u": resolution, "typ": typ, "t": cut(title), "full": full[:520], "ok": ok, "g": row, **({"by": by} if by else {})}


def cut(t: str, most: int = 230) -> str:
    """A very long title ends with a whole word and "…"."""
    return t if len(t) <= most else t[:most].rsplit(" ", 1)[0].rstrip(" ,;:–-„") + "…"


def plain(t: str) -> str:
    """A title as it is shown: a spatial plan's without the words that every such title starts with, as they hid where the plan
    is. The address keeps the whole one (short())."""
    if "zagospodarowania przestrzennego" not in t:
        return t
    t = re.sub(r"(?i)\bmiejscow(?:y|ego) planu? zagospodarowania przestrzennego", lambda m: "Plan zagospodarowania" if m[0][0] == "M" else "planu zagospodarowania", t)
    t = re.sub(r"(zagospodarowania),? (?:(?:w obszarze|obszaru) miasta Tarnowa|terenu położonego w Tarnowie),?(?: obejmujący teren)?(?= )", r"\1", t)
    t = re.sub(r"\bPrzystąpienie do sporządzenia (zmiany )?(?:w części tekstowej )?(?=planu)", lambda m: "Rozpoczęcie prac nad " + ("zmianą " if m[1] else ""), t)
    return re.sub(r"(prac nad )planu", r"\1planem", t)


def short(t: str) -> str:
    """A vote's subject without the formulas around it: "zmieniająca uchwałę w sprawie …", "(z autopoprawką) – podjęcie uchwały"."""
    t = re.sub(r"\s*\((?:z|ze) (?:auto)?poprawk[^)]*\)", "", t)
    t = re.sub(r"\s*\([^)]*(?:autopopraw|poprawk)[^)]*\)?$", "", t)
    t = re.sub(r"^\[[^\]]+\]\s*|^[-–]\s*|\s*[-–]\s*podjęcie uchwały.*$", "", t)
    t = re.sub(r"\. (Opinia|Projekt).*$", "", t)
    budget, plan = r"Zmiany w budżecie miasta na \1 rok", "Zmiany w wieloletnim planie finansowym miasta"
    t = re.sub(r"^Zmiana uchwały budżetowej.*?na rok (\d+).*", budget, t)
    t = re.sub(r"^Zmiana uchwały w sprawie wieloletniej prognozy finansowej.*", plan, t)
    m = re.search(r"(poszerzeni|ograniczeni|rozszerzeni|przeniesieni|przesunięci|usunięci)\w+.{0,40}?(?:o )?punkt\w*\s*(?:nr )?(?:\[[^\]]+\])?\s*[\"„]?(.{8,})", t)
    if m and "orządk" in t and not re.match(r"(?:po|przed) punk", m[2]):
        verb = {"pos": "Dodanie do", "roz": "Dodanie do", "ogr": "Zdjęcie z", "usu": "Zdjęcie z", "prz": "Przeniesienie w"}[m[1][:3]]
        t = f"{verb} porządku obrad: " + re.split(
            r"\s*[–-]\s*podjęcie|[\"”]?\s*[-(]\s*(?:wniosek|po punkcie|przed punktem|inicjatywa)|" + STOP, m[2])[0].strip(' ."”')
    t = re.sub(r"^(?:wniosk\w+ )?w sprawie\s+", "", t)
    t = re.sub(r"^zmieniająca uchwałę budżetową.*?na rok (\d+).*", budget, t)
    t = re.sub(r"^zmieniająca uchwałę w sprawie wieloletniej prognozy finansowej.*", plan, t)
    t = re.sub(r"^zmieniająca (?:uchwałę )?w sprawie\s+", "zmiana uchwały w sprawie ", t)
    t = re.sub(r"Gmin(\w+) Miasta Tarnowa", lambda m: {"ę": "miasto", "a": "miasto", "ą": "miastem", "ie": "miastu"}.get(m[1], "miasta"), t)
    t = re.sub(r"^(Nieu|U)względnienia", r"\1względnienie", t)
    t = re.sub(r"^Zamknięcia", "Zamknięcie", t).strip(" .„'")
    t = re.sub(r"\bS\.A$", "S.A.", t) + ("”" if t.count("„") > len(re.findall("[”\"]", t)) else "")
    return t[:1].upper() + t[1:]
