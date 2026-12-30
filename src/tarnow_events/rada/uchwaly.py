"""The papers of each vote: its signed resolution (by number), its draft (by title and day), who put the draft forward, and
the text the summary is written from. And the next session, from its notice."""

from __future__ import annotations

import html
import logging
import re
from datetime import date

from ..documents import MAX_PAGES
from .bip import article, articles, file_url, text_file
from .protokol import MONTH, NUMBER, fold, short

log = logging.getLogger(__name__)

STOP = set("projekt uchwaly uchwala uchwale sprawie rady miejskiej tarnowie gminy miasta tarnowa roku nr dnia zmiana zmieniajaca zmieniajacej oraz lata lat rok ktora ktory".split())
SAME = .55  # the share of words a vote's title and a draft's must have in common
ALIKE = .8  # the same of their first five letters, for the drafts the closer look above leaves out


def words(t: str) -> set[str]:
    return {w if w.isdigit() else w[:6] for w in re.findall(r"[a-z0-9]+", fold(re.sub(r"^\[[^\]]*\]", "", t))) if (len(w) > 2 or w.isdigit()) and w not in STOP}


def signed(listed: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for a in listed:
        if m := NUMBER.search(a["t"]):
            out.setdefault("/".join(m.groups()), a)
    return out


def match(votes: list[dict], day: str, by_number: dict[str, dict], drafts: list[dict]) -> None:
    """Gives each resolution of a session its papers: v["_u"], v["_p"] = the bulletin's articles. Where several drafts have the
    same title (plots for sale at one session), v["_q"] = all of them, and chosen() tells them apart by their text."""
    then, used = date.fromisoformat(day), {}
    near = [(a, words(a["t"])) for a in drafts if a["d"] and -45 <= (date.fromisoformat(a["d"]) - then).days <= 3]
    for v in votes:
        if not v["u"]:
            continue
        u = by_number.get(v["nr"] or "")
        if u:
            v["_u"] = u
        best = (0.0, 0, None)
        for q in (words(v["full"]), words(u["t"].split("w sprawie", 1)[-1]) if u else set()):
            for a, w in near:
                if q and w:
                    got = (len(q & w) / len(q | w), -abs((date.fromisoformat(a["d"]) - then).days), a)
                    if got[:2] > best[:2]:
                        best = got
        if best[2] and best[0] >= SAME:
            v["_p"] = best[2]
            used.setdefault(best[2]["id"], []).append(v)
    for same in used.values():
        if len(same) > 1:
            for v in same:
                if "_u" in v:
                    del v["_p"]
    # the title in another case ("Wybór" - "wyboru"), a draft put up after the session, or several of the same title
    kept = {v["_p"]["id"] for v in votes if "_p" in v}
    stems = lambda t: {w if w.isdigit() else w[:5] for w in words(t)}  # noqa: E731
    late = [(a, stems(a["t"])) for a in drafts if a["d"] and a["id"] not in kept and -45 <= (date.fromisoformat(a["d"]) - then).days <= 10]
    for v in votes:
        if v["u"] and "_p" not in v and (q := stems(v["full"])):
            fits = [a for a, w in late if len(q & w) / len(q | w) >= ALIKE]
            if len(fits) == 1 and sum(1 for o in votes if o["u"] and "_p" not in o and stems(o["full"]) == q) == 1:
                v["_p"] = fits[0]
            elif fits:
                v["_q"] = fits


def chosen(signed_text: str, texts: list[str]) -> int | None:
    """Which of several drafts became the resolution signed: the one that shares clearly more of its wording."""
    runs = lambda t: {tuple(w[k:k + 4]) for w in [re.findall(r"\w+", fold(t))] for k in range(len(w) - 3)}  # noqa: E731
    own = runs(signed_text.split("DOKUMENT PODPISANY ELEKTRONICZNIE")[0])
    got = sorted(((len(own & runs(t)) / len(own), -k) for k, t in enumerate(texts)), reverse=True) if own else []
    return -got[0][1] if got and got[0][0] >= .5 and (len(got) == 1 or got[0][0] - got[1][0] >= .1) else None


def papers(v: dict, read: dict) -> dict:
    """{u: the signed text, p: the draft, w: the voivode's decision} as links for the page. read: {article: article()}."""
    out = {}
    for k in ("u", "p"):
        a = v.get("_" + k)
        if a and (f := text_file(read[a["id"]]["files"])):
            out[k] = {"l": file_url(f[0]), "x": f[2], "b": f[3]}
    if "_u" in v and (w := next((f for f in read[v["_u"]["id"]]["files"] if "nadzorcz" in f[1].lower()), None)):
        said = read[v["_u"]["id"]].get("said", "").lower()
        out["w"] = {"l": file_url(w[0]), "x": w[2], "b": w[3], "t": "Wojewoda unieważnił część uchwały" if "nieważności w części" in said
                    else "Wojewoda unieważnił uchwałę" if "nieważności" in said else "Rozstrzygnięcie nadzorcze wojewody"}
    return out


# ── who put the draft forward ────────────────────────────────────────────────────────────────────
def note(content: str) -> str:
    """The sentence the bulletin writes on a draft's page: "Projekt uchwały jest inicjatywą Klubu Radnych …"."""
    t = re.sub(r"<h2.*?</h2>", "", html.unescape(content), flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", t).replace("\xa0", " ").split())


def whose(said: str, day: str, clubs: list[dict], chairs: list[dict]) -> dict | None:
    """{t: what kind, n: the name to show, k: the club, r: the councillor}. No sentence on the page: the president's draft.
    chairs: [{s: slug, n, od, do}], who presided and when."""
    if not said:
        return {"t": "prez", "n": "Prezydent Miasta"}
    if "inicjatyw" not in said:
        return None
    low = said.lower()
    if "klubu" in low or "koła radnych" in low:
        rest = words(re.split(r"radnych", said, maxsplit=1, flags=re.I)[-1])
        for i, c in enumerate(clubs):
            if len({w[:5] for w in words(c["n"]) | {fold(x)[:5] for x in c["n"].split()}} & {w[:5] for w in rest | {fold(x)[:5] for x in said.split()}}) >= 2:
                return {"t": "klub", "n": f"{c['typ'].split()[0]} {c['n']}", "k": i}
        return {"t": "inne", "n": "Klub radnych"}
    if "komitetu" in low:
        named = re.search(r"[–-]\s*(.+?)[”\"]", said)
        return {"t": "mieszk", "n": f"Mieszkańcy, komitet „{named[1]}”" if named else "Mieszkańcy"}
    if "grupy radnych" in low:
        return {"t": "grupa", "n": "Grupa radnych"}
    if re.search(r"\d+ radnych", low):
        return {"t": "wszyscy", "n": "Wszyscy radni"}
    if "seniora" in low:
        return {"t": "inne", "n": "Radny senior, który otwierał pierwszą sesję"}
    asked = ", na wniosek Komisji Rewizyjnej" if "wniosek" in low else ""
    if "wiceprzew" in low:
        return {"t": "wice", "n": "Wiceprzewodniczący Rady" + asked}
    if "przewodnicz" in low and "komisji" not in low.split("przewodnicz")[0]:
        c = next((c for c in chairs if c["od"] <= day and (not c.get("do") or day <= c["do"])), None)
        if not c and chairs and not 0 <= (date.fromisoformat(day) - date.fromisoformat(chairs[0]["od"])).days:  # the session that chose the first
            c = chairs[0]
        return {"t": "przew", "n": (c["f"] if c else "Przewodniczący Rady") + (" i Prezydent Miasta" if "prezydenta" in low else asked), **({"r": c["s"]} if c else {})}
    if m := re.search(r"(?:doraźnej )?Komisji (.+?)(?: Rady Miejskiej|\.?$)", said):
        n = re.sub(r"^(\w+[nw])ej\b", r"\1a", m[1]).replace("do spraw", "ds.")
        return {"t": "kom", "n": "Komisja " + n}
    return {"t": "prez", "n": "Prezydent Miasta"} if "prezydent" in low else None


def councillor(said: str, names: list[str]) -> str | None:
    """"radnego J. Kowalskiego" → "Jan Kowalski", when only one of the council fits."""
    if not (m := re.match(r"radn(?:ego|ej)\s+(\S+)\s+(.+)", said, re.I)):
        return None
    first, last, fits = fold(m[1]), fold(m[2]).split()[0], []
    for n in names:
        given, own = fold(n.split()[0]), fold(n.split()[-1])
        same = next((k for k, (a, b) in enumerate(zip(own, last, strict=False)) if a != b), min(len(own), len(last)))
        if first[0] == given[0] and (first.endswith(".") or first[:2] == given[:2]) and same >= max(3, len(own) - 2):
            fits.append(n)
    return fits[0] if len(fits) == 1 else None


def moved(by: tuple[str, str], day: str, clubs: list[dict], chairs: list[dict], names: list[str]) -> dict | None:
    """Whose motion a vote held during the session was, as whose() says it of a draft; i: they put the draft itself forward."""
    kind, said = by
    if n := councillor(said, names):
        who = {"t": "radny", "n": n}
    else:
        who = None if said.lower().startswith("radn") else whose("inicjatywa " + said, day, clubs, chairs)
    return who and {**who, "i": kind == "i"}


# ── the text a summary is written from ───────────────────────────────────────────────────────────
def words_of(data: bytes, ext: str) -> str:
    """The whole text of a file, "" of a scan. A page that cannot be read is left out alone: a plan's map has too many lines for
    the reader, and the pages around it are the text (28.12.2026: whole files were lost for one map)."""
    if ext != "pdf":
        return ""
    import io

    from pypdf import PdfReader
    try:
        leaves = list(PdfReader(io.BytesIO(data)).pages[:max(MAX_PAGES, 400)])
    except Exception as e:  # noqa: BLE001 - damaged or locked
        log.info("rada: a file not read: %s", type(e).__name__)
        return ""
    pages = []
    for n, p in enumerate(leaves, 1):
        try:
            pages.append(p.extract_text() or "")
        except Exception as e:  # noqa: BLE001 - a map, or damaged
            log.info("rada: page %d of %d not read, the rest is: %s", n, len(leaves), type(e).__name__)
    return re.sub(r"[ \t]{2,}", "  ", re.sub(r"\n{3,}", "\n\n", "\n".join(pages))).strip()


def pages_of(data: bytes) -> list[tuple[str, bytes | None]]:
    """Of each page its text and, where it is only a photograph, that as JPEG. A letter is often a typed page with the
    paper it speaks of photographed behind it."""
    import io

    from pypdf import PdfReader
    out = []
    try:
        pages = list(PdfReader(io.BytesIO(data)).pages)[:40]
    except Exception as e:  # noqa: BLE001 - damaged
        log.info("rada: a scan not opened: %s", type(e).__name__)
        return []
    for p in pages:
        try:
            text = (p.extract_text() or "").strip()
        except Exception:  # noqa: BLE001 - a map, or damaged
            text = ""
        try:
            shots = [i.image for i in p.images if i.image is not None and min(i.image.size) > 500] if len(text) < 40 else []
            if not shots:
                out.append((text, None))
                continue
            shot = max(shots, key=lambda i: i.size[0] * i.size[1]).convert("RGB")
            shot.thumbnail((1700, 2400))
            f = io.BytesIO()
            shot.save(f, "JPEG", quality=85)
            out.append((text, f.getvalue()))
        except Exception as e:  # noqa: BLE001 - a picture of a kind it does not know
            log.info("rada: a photographed page not opened: %s", type(e).__name__)
            out.append((text, None))
    return out


# ── the next session ─────────────────────────────────────────────────────────────────────────────
DAY = re.compile(r"\b(\d{1,2})\s+(" + "|".join(MONTH) + r")\s+(20\d\d)", re.I)
FORMAL = re.compile(r"^(?:Otwarcie|Zamknięcie|Rozpatrzenie wniosków w sprawie zmiany porządku|Przyjęcie protoko|Zapytania|Wnioski i oświadczenia|Wolne wnioski|Interpelacje|Sprawozdanie z działalności Prezydenta w okresie|Informacj\w+ (?:Prezydenta|Przewodnicz))", re.I)


def day_of(t: str) -> str | None:
    m = DAY.search(t)
    return f"{m[3]}-{MONTH[m[2].lower()]:02d}-{int(m[1]):02d}" if m else None


def notices(menu: str, since: str) -> list[dict]:
    """The sessions announced, from `since` on: {rom, d, typ, godz, gdzie, bip, ogl, p: [points a resolution stands under]}."""
    out = []
    for a in articles(menu, most=30):
        m = re.match(r"([IVXLC]+) (\w+) sesj", a["t"])
        if not m or (day_of(a["t"]) or "") < since:
            continue
        x = article(a["id"])
        t = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"</?(?:sup|strong|b|span)\b[^>]*>", "", x["html"]))).replace("\xa0", " ")
        head = " ".join(t.split("orządek obrad", 1)[0].split()).split("odbędzie się", 1)[-1]
        hour = re.search(r"godz(?:\.|inie)?\s*(\d{1,2})\s*[:.]?\s*([0-5]\d)?(?!\d)", head)
        place = re.search(r"\bw\s+(?:s|S)ali ([^,]+?)\s+przy\s+(ul\.\s*[^,]+?\d+\w?)(?=\s|,|$)", head)
        points = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", li)).replace("\xa0", " ").split()) for li in re.findall(r"<li[^>]*>(.*?)</li>", x["html"].split("orządek obrad", 1)[-1], re.S)]
        out.append({"rom": m[1], "typ": m[2], "d": day_of(head) or day_of(a["t"]), "bip": a["link"], "ogl": a["d"] or x["pub"],
                    "godz": f"{int(hour[1])}:{hour[2] or '00'}" if hour else None, "gdzie": f"Sala {hall(place[1])}, {hall(place[2])}" if place else None,
                    "p": [{"full": p, "t": short(p.rstrip(" .")), "u": "podjęcie uchwał" in p} for p in points if not FORMAL.match(p)]})
    return sorted(out, key=lambda s: s["d"])


def hall(name: str) -> str:
    """"Lustrzanej" → "Lustrzana", "ul. Wałowej" → "ul. Wałowa"."""
    return re.sub(r"ej\b", "a", name)


def plan(t: str, year: int) -> list[str]:
    """The days of the year's sessions, from the table in the resolution on the council's plan of work: "Styczeń 21.01.2027 r."."""
    return sorted({f"{year}-{m[2]}-{m[1]}" for m in re.finditer(
        rf"(?:Styczeń|Luty|Marzec|Kwiecień|Maj|Czerwiec|Lipiec|Sierpień|Wrzesień|Październik|Listopad|Grudzień)\s+(\d\d)\.(\d\d)\.{year}", t)})
