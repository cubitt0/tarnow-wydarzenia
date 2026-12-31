"""/co-tu-powstaje/: the bigger things being built in Tarnów, from the state's register of building permits, on a map.

Facts are official only: GUNB's register of permits (RWDZ, one file per voivodeship, new every night) and the plots'
outlines from GUGiK (ULDK). A permit is a consent, not a building site: the page never says that work has begun. The AI
only shortens the register's wording into a name and a kind; the newspapers are the Kronika under the facts, searched
every KRONIKA_DAYS. No register says that a building is finished: the articles do (their sentence is kept and has to be in
the text), or the owner (powstaje.json: stan). The county's register of buildings (EGiB) only points at a new building on
the plot, for the owner's report: it has some before they are finished, some long after. Finished places leave the map and
the list after HIDE_DAYS, their addresses stay. A place keeps its address once given. powstaje.json: names, plots and texts checked by hand, the
page's start when neither the register nor the AI can be reached.

Own page, own map; from the calendar only a link in the footer (owner, 26.12.2026: not among Informacje)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import re
import shutil
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from . import http, inwestor, nawigacja, projekty, przetargi, strony
from .informacje import fetch
from .progress import Progress

log = logging.getLogger(__name__)

WEB = Path(__file__).with_name("web")
SEED = Path(__file__).with_name("powstaje.json")
FILE = "powstaje/site.json"
ROOT = "co-tu-powstaje"
REGISTER = "https://wyszukiwarka.gunb.gov.pl/pliki_pobranie/wynik_malopolskie.zip"
ULDK = "https://uldk.gugik.gov.pl/"
TERYT = "1263"  # the city
SINCE = "2024-01-01"
KRONIKA_DAYS = 3
KRONIKA_VERSION = 4  # bump when KRONIKA or its check changes: the texts already kept are read once more
MENTION, SHORT_TEXT = 3, 600  # sentences about a building that make an article one about it, but in a text of so few letters
SITE_DAYS, SITE_RETRY, SITE_SECONDS = 60, 4, 200  # the investor's address on the web: looked for again after so many days, found or not; seconds: for the addresses, never the AI's reading
SITE_VERSION = 1
FACTS_DAYS = 14
ICON_RETRY = 14  # days, for a site without a usable icon
OSM_DAYS = 3
OSM_VERSION = 2
NAMES_MAX = 4  # names of one place its articles are searched by, besides the investor and the street
KRONIKA_PER_BUILD = 20
# a newspaper read by the proxy, page by page: each place less often, only so many places waiting for its copies at a time
SLOW_DAYS, SLOW_WAITING, SLOW_PATIENCE, SLOW_ARTICLES = 14, 12, 10, 6
SLOW_VERSION = 1  # bump to have every place searched for there again
NAMES_PER_ASK = 12
PLOTS_PER_SITE = 60
PLOT_RETRY_DAYS = 14  # a plot not found (divided since, the service down): asked again this much later
READ_SECONDS = 240  # a build waits no longer than this for the register, and for the plots
MIN_M3 = 1500
ONE_MAX_M3 = 100_000  # a single building's volume beyond it is a slip in the register (204 361 m3 of a "budynek usługowy"): not shown. A hall (XVIII) may have it
# houses (category I) are news as an estate: so many in one permit by a company, more by a private person or when the register
# names nobody (owner, 28.12.2026). Their volume says nothing: it is one house's, or made up.
HOUSES, HOUSES_PRIVATE = 4, 6
PRIVATE, UNNAMED = "firma prywatna", "nie podano w rejestrze"
BUILDINGS = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/EGIB/WFS/UslugaZbiorcza"
BUILDINGS_DAYS = 7
MIN_BUILDING = 60  # m2 on the ground: sheds and substations are nobody's news
HIDE_DAYS = 183  # finished this long ago: out of the map and the list
OFFER_DAYS = 14  # the investor's own words (inwestor.py) are read again this often
OFFER_SECONDS = 240  # one place's wait for its servers; the AI's time is not counted
OFFER_RETRY = 2  # days, when the investor's site or price file did not answer
OFFER_PATIENCE = 6  # days an answer on its way is waited for, before the place is shown without it
OFFER_VERSION = 4  # bump when inwestor.py reads more: every site is read again
HAS = {"winda": "winda", "garaz": "garaż podziemny", "plac": "plac zabaw", "komorki": "komórki lokatorskie", "uslugi": "lokale usługowe", "slonce": "fotowoltaika", "zielen": "zieleń",
       "rowery": "miejsce na rowery", "monitoring": "monitoring", "balkony": "balkony lub tarasy", "ogrodki": "ogródki", "restauracja": "restauracja", "konferencje": "sale konferencyjne", "silownia": "siłownia", "spa": "spa", "basen": "basen",
       "sklepy": "sklepy", "biura": "biura", "magazyn": "magazyn", "ladowanie": "ładowanie aut elektrycznych"}
SILENT_DAYS = 3 * 365  # an extension or a new use shows in no register: this long after its permit, unless the articles say more
NO_STREET = re.compile(r"(?i)\bul(?:\.|icy) \d+$")  # "Przychodnia przy ulicy 7": the register had a number for the street, asked again without it
VERSION = 1  # bump when NAMES changes: every place is asked again
TYPES = {"m": "Mieszkania", "u": "Sklepy i usługi", "p": "Publiczne", "f": "Firmy i hale"}
# The register's categories worth a look: flats, shops, industry, offices, public buildings, health, hotels, sport.
KINDS = {"I": "m", "XIII": "m", "XVII": "u", "XVIII": "f", "XVI": "f", "IX": "p", "XI": "p", "XII": "p", "XIV": "u", "XV": "p", "V": "p"}
SMALL = re.compile(r"(?i)garaż\w* (blasz|wolnost)|totem|reklam|toalet|wind[yęa]\b|docieplen|termomodern|elewacj|instalacj\w* (gaz|elektr|wentyl|klimat|fotow|wewn)|"
                   r"klimatyzac|balkon|wymian[aę]|remont|pochyln|dźwig|kotłown|schod[óy]w")
# what comes with the building: "budowa pięciu budynków wraz z instalacjami wewnętrznymi" is no installation (28.12.2026)
ALONG = re.compile(r"(?i)\bwraz\b|\bz (?:niezbędn\w+ )?(?:instalacj|infrastruktur|wewnętrzn|zewnętrzn)")
PUBLIC = re.compile(r"(?i)gmina|akademia|muzeum|szpital|zakład karny|zespół|miejski|województw|skarb państwa|politechnika|parafia|towarzystw\w* budown")
COMPANY = inwestor.COMPANY_FORM
PERSONAL = re.compile(r"(?i)s\. ?c\b|cywilna|prowadząc|reprezent")

NAMES_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "string"}, "nazwa": {"type": "string"}, "rodzaj": {"type": "string", "enum": list(TYPES)}, "pokaz": {"type": "boolean"},
    "slowa": {"type": "array", "items": {"type": "string"}}}, "required": ["id", "nazwa", "rodzaj", "pokaz"]}}}, "required": ["items"]}
NAMES = """Prowadzimy stronę „Co tu powstaje?” o większych budowach w Tarnowie. Poniżej wpisy z państwowego rejestru pozwoleń na budowę, z urzędowymi
nazwami. Dla każdego id podaj:
nazwa: krótka i zrozumiała nazwa po polsku, do 45 znaków, mówiąca co to jest i, gdy się zmieści, gdzie („Trzy bloki przy Wierzbowej”, „Hala magazynowa
  przy Mroźnej”, „Rozbudowa szkoły przy Norwida”). Tylko z tego, co jest we wpisie. Znaną markę lub instytucję z pola inwestor możesz podać („Dino przy
  Kąpielowej”), nazwisk osób nigdy. Zwykła pisownia (nie wielkie litery), bez myślników jako przerywników.
rodzaj: m = mieszkania, u = sklepy, usługi, gastronomia, hotele, p = publiczne (szkoły, zdrowie, kultura, sport, uczelnie, urzędy), f = firmy, hale, magazyny, biura.
pokaz: false dla drobnych robót, które mieszkańca nie obchodzą (przeróbki wewnątrz budynku, instalacje, zmiany bez nowej funkcji), inaczej true.
slowa: najwyżej dwie frazy, po których znajdzie się w gazecie artykuły właśnie o tej budowie („Młyn Szancera”, „park handlowy Lwowska”). Tylko charakterystyczne;
  gdy nic takiego nie ma (zwykły blok, magazyn), pusta lista.

{items}"""

KRONIKA_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "nr": {"type": "integer"}, "o_tym": {"type": "boolean"}, "rodzaj": {"type": "string", "enum": ["ogolne", "zapowiedz", "postep", "opoznienie", "zmiana"]},
    "stan": {"type": "string", "enum": ["przed", "budowa", "gotowe", "brak"]}, "plan": {"type": "string"}, "cytat": {"type": "string"},
    "budowy": {"type": "array", "items": {"type": "object", "properties": {"co": {"type": "string"}, "ulica": {"type": "string"}, "numer": {"type": "string"}, "miejscowosc": {"type": "string"},
        "zdan": {"type": "integer"}, "ta": {"type": "boolean"}}, "required": ["co", "ulica", "numer", "miejscowosc", "zdan", "ta"]}}, "nazwy": {"type": "array", "items": {"type": "string"}}},
    "required": ["nr", "budowy", "o_tym", "rodzaj", "stan"]}}}, "required": ["items"]}
KRONIKA = """Które z tych artykułów są o tej jednej budowie w Tarnowie?

Budowa: {name} ({place}). Inwestor: {investor}. Nazwa urzędowa: {official}
{known}
budowy: najpierw wypisz każdą budowę (istniejącą lub planowaną), o której pisze artykuł, także te w innych miejscach: co to jest (kilka słów: „blok komunalny, 88 mieszkań”),
  jej ulica (bez „ul.”), numer domu i miejscowosc dokładnie z artykułu, puste, gdy ich nie podaje; dzielnica Tarnowa to miejscowosc Tarnów; zdan: ile zdań artykułu jest o niej;
  ta: true tylko, gdy to na pewno budowa, o którą pytam: zgadza się i miejsce, i rodzaj budynku z nazwy urzędowej. Ta sama ulica nie wystarcza: blok nie jest rozbudową poradni,
  a budynek pod innym numerem to inna budowa.
o_tym: true tylko, gdy ta budowa (jej plany, przebieg, otwarcie, spór o nią) jest głównym tematem artykułu albo jego dużą częścią. Wzmianka, inna
budowa (także podobna, przy innej ulicy albo w innej miejscowości, choćby artykuł przypominał też tę), wydarzenie w gotowym już budynku albo coś z innego miasta to false.
rodzaj: zapowiedz (plany, przed budową), postep (prace trwają), opoznienie, zmiana (zmiana planów, rezygnacja), ogolne (reszta).
stan: co artykuł mówi o tej budowie w dniu publikacji. gotowe = tekst wprost pisze, że całość już otwarto, oddano do użytku albo że budynek działa („otwarto”, „od dziś
  czynny”, „pierwsi lokatorzy odebrali klucze”). Zapowiedź otwarcia, „prawie gotowy”, koniec jednego etapu, sam budynek bez wyposażenia to jeszcze budowa.
  budowa = tekst wprost pisze, że roboty na tej budowie już się zaczęły i trwają. przed = tekst wprost pisze, że roboty jeszcze się nie zaczęły: trwa przetarg, wybór wykonawcy
  albo przygotowania. brak = tekst o tym nie mówi. Gdy artykuł jest o kilku miejscach, liczy się tylko to, co pisze o tej budowie.
plan: zapowiadane otwarcie całości, gdy tekst je podaje: RRRR-MM-DD, RRRR-MM albo RRRR; inaczej puste.
cytat: przy gotowe, budowa i przed jedno zdanie z artykułu, słowo w słowo, z którego to wynika.
nazwy: gdy o_tym = true, nazwy własne, którymi artykuł nazywa tę budowę albo jej teren („Browar Miejski”, dawna fabryka znana mieszkańcom), w mianowniku.
  Nie: nazwa firmy, ulicy, dzielnicy, miasta ani zwykły opis („nowe osiedle”). Gdy takich nie ma: pusta lista.

{texts}"""

# works that are only on their way ("trwają przygotowania do remontu" was read as works under way, 27.12.2026)
NOT_BEGUN = re.compile(r"(?i)przygotow|przetarg|planowan|planuj|zamierza|rozpoczn|ma (?:się )?(?:ruszyć|rozpocząć|powstać)|mają (?:się )?(?:ruszyć|rozpocząć)|wkrótce|niebawem|\bruszy\b|\bruszą\b|jeszcze nie|"
                       r"będzie (?:budowa|remont)|zostanie|zostaną|wyłoni|poszuk")

_PL = str.maketrans("ąćęłńóśźż", "acelnoszz")


def written(title: str, street: str) -> str:
    """A title the model gave in small letters alone ("park handlowy przy lwowskiej", 31.12.2026), with its first letter and the names of
    its street put right."""
    if title != title.lower():
        return title
    roads = [w.lower().translate(_PL) for w in re.findall(r"\w{4,}", street)]
    out = re.sub(r"\w{4,}", lambda m: m[0].capitalize() if any(m[0].translate(_PL)[:n] == w[:n] for w in roads for n in [min(5, max(3, len(w) - 2))]) else m[0], title)
    return out[:1].upper() + out[1:]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower().translate(_PL).replace("’", "")).strip("-")[:70].strip("-")


def _day(s: str) -> str:
    s = (s or "")[:10]
    return s if re.fullmatch(r"\d{4}-\d\d-\d\d", s) else ""


def street(s: str) -> str:
    """"7" alone is no street, only a number typed in its place."""
    return s.strip() if re.search(r"[^\W\d_]{2}", s) else ""


# ── the register ─────────────────────────────────────────────────────────────────────────────────
def read_register(source) -> list[dict]:
    """The city's permits worth showing, newest first, one per decision with all its plots. source: the zip."""
    found: dict[tuple, dict] = {}
    with zipfile.ZipFile(source) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        with io.TextIOWrapper(z.open(name), encoding="utf-8-sig", errors="replace", newline="") as f:
            first = f.readline()
            sep = max(";#|", key=first.count)
            cols = first.strip().lower().split(sep)
            need = ("numer_gunb", "data_wydania_decyzji", "nazwa_inwestor", "kategoria", "nazwa_zam_budowlanego", "numer_dzialki")
            if any(c not in cols for c in need):
                raise ValueError("the register's columns have changed")
            for values in csv.reader(f, delimiter=sep):
                if len(values) != len(cols):
                    continue
                r = dict(zip(cols, values))
                if (r["terc"].startswith(TERYT) or r["jednosta_numer_ew"].startswith(TERYT)) and _day(r["data_wydania_decyzji"]) >= SINCE:
                    _permit(found, r)
    # a private person's name is dropped here: it is never kept, here or in the cache
    return sorted(({**p, "inw": investor(p["inw"])} for p in found.values() if _worth(p)), key=lambda p: (p["d"], p["id"]), reverse=True)


def _permit(found: dict, r: dict) -> None:
    text = lambda k: re.sub(r"\s+", " ", r.get(k) or "").strip()  # noqa: E731
    try:
        m3 = float(text("kubatura").replace(" ", "").replace(",", "."))
    except ValueError:
        m3 = 0.0
    p = found.setdefault((text("nazwa_organu"), text("numer_decyzji_urzedu"), _day(r["data_wydania_decyzji"])), {
        "id": text("numer_gunb"), "d": _day(r["data_wydania_decyzji"]), "w": _day(r["data_wplywu_wniosku"]), "nr": text("numer_decyzji_urzedu"),
        "org": text("nazwa_organu"), "inw": text("nazwa_inwestor"), "kat": text("kategoria"), "rob": text("nazwa_zamierzenia_bud"),
        "of": text("nazwa_zam_budowlanego"), "ul": street(f"{text('ulica')} {text('nr_domu')}"), "m3": 0.0, "dz": []})
    p["m3"] = max(p["m3"], m3)
    # the unit's number is mistyped now and then (123601_1): the permit is the city's all the same
    unit = text("jednosta_numer_ew") if text("jednosta_numer_ew").startswith(TERYT) else "126301_1"
    plot = f"{unit}.{text('obreb_numer')}.{text('numer_dzialki').split(' ')[0].strip(',;')}"
    if text("numer_dzialki") and plot not in p["dz"]:
        p["dz"].append(plot)


def _worth(p: dict) -> bool:
    """Big enough and new: no single houses, pipes, inside jobs. The register may name no investor (a private person): the
    building is shown all the same (owner, 29.12.2026)."""
    if p["kat"] == "I":
        n, firm = inwestor.houses(p["of"]), investor(p["inw"]) not in (PRIVATE, UNNAMED)
        # a company's "kompleks budynków" without a number is an estate too
        return p["rob"].startswith("budowa now") and (n >= (HOUSES if firm else HOUSES_PRIVATE) or not n and firm and bool(re.search(r"(?i)kompleks|osiedl", p["of"])))
    grown = p["rob"].startswith(("budowa now", "rozbudowa")) or re.search(r"(?i)zmian\w+ sposobu", p["of"])
    return bool(p["kat"] in KINDS and p["m3"] >= MIN_M3 and grown and not SMALL.search(ALONG.split(p["of"])[0]))


def houses_name(p: dict) -> str:
    """An estate of houses is named by code, "16 domów, ul. Platanowa": all of it is in the permit, and with the AI out of reach
    half of them were not on the page (28.12.2026). A changed design may be for some of the houses only: without the number."""
    n = 0 if re.search(r"(?i)zamienn|zmian|zamian", p["of"]) else inwestor.houses(p["of"])
    what = "Domy" if not n else f"{n} {'domy' if n % 10 in (2, 3, 4) and n not in (12, 13, 14) else 'domów'}"
    if p["ul"]:
        return f"{what}, ul. {p['ul']}"
    if investor(p["inw"]) in (PRIVATE, UNNAMED):
        return what
    firm = re.split(r"(?i)[\s,]+(?:sp(?:\.|ółka|\b)|s\. ?a\b)", investor(p["inw"]))[0]
    return f"{what}, " + re.sub(r"[^\W\d_]+", lambda m: m[0] if len(m[0]) < 4 and m[0] != "DOM" else m[0].capitalize(), firm)[:40]


def investor(name: str) -> str:
    """Companies and public bodies by name; a person's own business without the person's name."""
    if name in ("", UNNAMED):
        return UNNAMED
    if PERSONAL.search(name) or not (COMPANY.search(name) or PUBLIC.search(name)):
        return PRIVATE
    return re.sub(r'["„”]', "", name).strip()


def buildings_on(gml: str, rings: list[list]) -> list[str]:
    """Ids of the register's buildings (EGiB, positions "latitude longitude") whose middle lies on one of the plots."""
    out = []
    for m in re.findall(r"<ms:budynki .*?</ms:budynki>", gml, re.S):
        pos, bid = re.search(r"<gml:posList[^>]*>([^<]+)", m), re.search(r"ID_BUDYNKU>([^<]+)<", m)
        n = [float(v) for v in pos[1].split()] if pos else []
        ring = [[n[i + 1], n[i]] for i in range(0, len(n) - 1, 2)]
        if not bid or len(ring) < 4:
            continue
        area = abs(sum((a[0] - ring[0][0]) * (b[1] - ring[0][1]) - (b[0] - ring[0][0]) * (a[1] - ring[0][1]) for a, b in zip(ring, ring[1:]))) / 2 * 111_200 * 71_600
        middle = [(min(p[k] for p in ring) + max(p[k] for p in ring)) / 2 for k in (0, 1)]
        if area >= MIN_BUILDING and any(projekty.inside(middle, r) for r in rings):
            out.append(bid[1])
    return sorted(out)


def _words(s: str) -> str:
    return " ".join(re.findall(r"\w+", s.lower()))


def search_words(r: dict, own: list[str]) -> list[str]:
    """What a place's articles are searched by: its own phrases, else the investor's brand and the street ("Dino Kąpielowa"),
    the street alone when the investor is a private person's business."""
    if own:
        return own
    road = max(re.findall(r"[^\W\d_]{4,}", r["ul"]), key=len, default="")
    if r["inw"] in (PRIVATE, UNNAMED):
        return [f"budowa {road}"] if road else []
    first = next((w for w in strony.brand(r["inw"]) if len(w) > 2), "")
    name = next((w for w in re.findall(r"[^\W_]+", r["inw"].replace("'", "")) if inwestor.fold(w) == first and first not in strony.COMMON), "")
    if name and not road and len(name) < 5:
        return []  # "MAK Tarnów", "JAKA Tarnów": half the newspaper
    return [f"{name} {road or 'Tarnów'}"] if name else [f"budowa {road}"] if road else []


def any_ending(phrase: str) -> str:
    """A phrase for the newspapers' search, which looks for the letters as given: "Kąpielowa" is not in "przy Kąpielowej"."""
    return " ".join(re.sub(r"(?:ego|ej|ie|[aeiouyąęó])$", "", w) if len(w) > 5 else w for w in phrase.split())


def phrase(name: str) -> str:
    """A name for the newspapers' search: its words together, the last one without its ending."""
    first, _, last = name.rpartition(" ")
    last = re.sub(r"[aeiouyąęó]$", "", last) if len(last) > 3 else last
    return f'"{first} {last}"' if first else last


def called(name: str, text: str) -> bool:
    """The text says the name, in any case: "Tarnowskie Sady" is in "na Tarnowskich Sadach"."""
    words = [re.sub(r"(?:ie|[aeiouy])$", "", w) if len(w) > 3 else w for w in re.findall(r"\w+", inwestor.fold(name))]
    return bool(words) and bool(re.search(r"\b" + r"\W+".join(re.escape(w) + (r"\w{0,4}" if len(w) > 2 else r"\b") for w in words), inwestor.fold(text)))


def names_of(said: list[str], title: str, uls: list[str]) -> list[str]:
    """The names worth searching by: proper ones, each once, not the street's again nor words any building has."""
    out: dict[str, str] = {}
    common = przetargi.GENERIC | przetargi.stems(" ".join(uls)) | przetargi.stems("osiedle apartamenty mieszkania rezydencja inwestycja nowe domy bloki park handlowy centrum galeria hotel biurowiec hala magazyn")
    for n in said:
        n = projekty.PLAIN.sub("", " ".join((n or "").split()).strip(' „”".,'))
        alone = re.sub(r"(?i)[\s,]+(?:w )?tarn[óo]w(?:ie)?$", "", n)
        n = alone if len(alone) > 5 or " " in alone else n  # "Aura Tarnów" stays whole: every weather report has "aura"
        key = projekty.bare(n)
        if 6 <= len(key) <= 40 and n[:1].isupper() and przetargi.stems(n) - common and key != projekty.bare(title):
            out.setdefault(key, n)
    return list(out.values())[:NAMES_MAX]


_BARE = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")
_ADJECTIVE = re.compile(r"[A-Z]\w*(?:(?<![Bb]ud)ow|sk|ck|[^n]n)a")


def _said(word: str) -> str:
    """A pattern for a word of a search as a text without Polish letters may have it. A name like an adjective ("Środkowa") keeps
    its capital letter and has its own endings only: it is not in "brak środków"."""
    word = word.translate(_BARE)
    stem = re.escape(any_ending(word))
    if _ADJECTIVE.fullmatch(word):
        return rf"\b{word[0]}(?i:{re.escape(word[1:-1])}(?:a|i?ej|e)\b)"
    return rf"\b(?i:{stem})"


def road_said(road: str, text: str) -> bool:
    return bool(re.search(_said(road), text.translate(_BARE)))


def speaks_of(phrase: str, text: str) -> bool:
    """The phrase's words begin words of the text, a few sentences apart at most: the newspapers' search finds them anywhere,
    also inside other words."""
    text, words = text.translate(_BARE), [_said(w) for w in phrase.split()]
    return any(all(re.search(w, text[max(0, m.start() - 400):m.end() + 400]) for w in words) for m in re.finditer(words[-1], text)) if words else False


def same_building(x: dict, ul: str, body: str) -> bool:
    """The AI's yes to an article, held against its own list of the buildings the article writes of: ours is among them, with
    more than a mention, and those on our street do not all stand under another number (30.12.2026: ten articles about a
    block at Krzyska 13 were on the page of a clinic at Krzyska 17A)."""
    if not x.get("o_tym") or not (built := x.get("budowy") or []):
        return bool(x.get("o_tym"))
    ours = [b for b in built if b.get("ta")]
    if not ours or len(body) > SHORT_TEXT and max(b.get("zdan") or 0 for b in ours) < MENTION:
        return False
    number, road = re.search(r"\d+", ul), max(re.findall(r"[^\W\d_]{4,}", ul), key=len, default="")
    there = {n[0] for b in built if road and road_said(road, (b.get("ulica") or "").title()) and (n := re.search(r"\d+", b.get("numer") or ""))}
    return not number or not there or number[0] in there


def proven(state: str, quote: str, title: str, body: str, about: set[str]) -> str:
    """The AI's word on how the building stands, only with the article's own sentence for it, one that says so and stands
    beside this building's name (about: its words' stems)."""
    proof, text = _words(quote), _words(f"{title} {body}")
    if state not in ("przed", "budowa", "gotowe") or len(proof) <= 12 or (at := text.find(proof)) < 0:
        return ""
    if state == "budowa" and NOT_BEGUN.search(quote):
        return ""
    near = przetargi.stems(f"{title} {text[max(0, at - 350):at + len(proof) + 350]}")
    return state if not about or about & near else ""


def with_tender(now: dict, t: dict) -> dict:
    """The public tender's word beside the articles'. Carried out is finished; no contractor yet is no building site, whatever
    an older article says; a signed contract is more than a permit."""
    b = t.get("b")
    if not b:
        return now
    src = {"u": przetargi.PAGE.format(b["id"]), "n": "Biuletyn Zamówień Publicznych"}
    if b["s"] == "gotowe":
        return now if now.get("s") == "gotowe" and now.get("u") else {"s": "gotowe", "d": b["done"], **src}
    if now.get("s") == "gotowe":
        return now
    if b["s"] == "umowa":
        return now if now.get("s") == "budowa" else {"s": "umowa", "d": b.get("sign") or b["last"], **src}
    if now.get("s") == "budowa" and now["d"] > b["last"]:
        return now
    return {"s": "przetarg", "d": b["last"], **src, **({"plan": now["plan"]} if now.get("plan") else {})}


def state_of(hand: dict | None, texts: dict, today: date) -> dict:
    """Under construction or finished ("s"), since when ("d"), who says so ("u", "n"), the planned opening ("plan"). The owner's
    "finished" stands; else the newest article that says how it is. {} when nobody does."""
    if hand and hand["s"] == "gotowe":
        return hand
    said = [{"s": t["st"], "d": t["d"], "u": u, "n": t["s"]} for u, t in texts.items() if t.get("o") and t.get("st")] + ([hand] if hand else [])
    if not said:
        return {}
    said.sort(key=lambda x: (x["d"], x["s"] == "gotowe"), reverse=True)
    if said[0]["s"] == "gotowe":  # since the first article of the opening, not the last one to mention it
        return [x for n, x in enumerate(said) if all(y["s"] == "gotowe" for y in said[:n + 1])][-1]
    plans = [(t["d"], t["plan"]) for t in [*texts.values(), hand or {}] if t.get("plan") and t.get("o", True)]
    plan = max(plans)[1] if plans else ""
    return {**{k: v for k, v in said[0].items() if k != "plan"}, **({"plan": plan} if plan and plan >= today.isoformat()[:len(plan)] else {})}


def sites(permits: list[dict]) -> list[list[dict]]:
    """Permits of one place together (a shared plot: the changed design, the next stage), the newest first."""
    groups: list[list[dict]] = []
    for p in permits:
        mine = [g for g in groups if any(set(p["dz"]) & set(q["dz"]) for q in g)]
        for g in mine[1:]:
            mine[0].extend(g)
            groups.remove(g)
        if mine:
            mine[0].append(p)
        else:
            groups.append([p])
    return [sorted(g, key=lambda p: (p["d"], p["id"]), reverse=True) for g in groups]


# ── all of it ────────────────────────────────────────────────────────────────────────────────────
class Powstaje:
    def __init__(self, cache_dir: Path, ai, geo, now: datetime, news: list[dict], directory: str = ""):
        self.directory = directory  # the settings' page with the estates and their points (projekty.py)
        self.dir, self.ai, self.geo, self.now = cache_dir / "powstaje", ai, geo, now
        self.news = fetch.kept_in(news, self.dir)
        self.unchanged = 0  # investors' sites that say what they said at the last reading: the AI was not asked
        self.today = now.date()
        self.left = 0  # what this run could not get to: the next day's goes on with it (stages.save_turn)
        seed = json.loads(SEED.read_text(encoding="utf-8"))
        try:
            self.state = json.loads((self.dir / "state.json").read_text())
        except (OSError, ValueError):
            self.state = {}
        self.stan = seed.get("stan", {})
        for key in ("permits", "plots", "names", "slugs", "places", "kronika"):
            self.state.setdefault(key, seed.get(key, [] if key == "permits" else {}))
        self.state.setdefault("read", seed["read"])
        for p in self.state["permits"]:  # read before the rule: the register's file is read again only when it is a new one
            p["ul"] = street(p["ul"])
        for key in ("plots", "names", "kronika"):  # checked by hand after the state was made: wins
            self.state[key] = {**self.state[key], **{k: v for k, v in seed[key].items() if k not in self.state[key] or key == "names" and v.get("own")}}
        self.state.setdefault("buildings", {})
        self.state.setdefault("offers", {})
        for key in ("asked", "tenders", "sites", "facts", "osm", "no_icon", "registered", "projects", "points", "links", "answers"):
            self.state.setdefault(key, {})
        self.bulletin = przetargi.Bulletin(self.dir / "przetargi.json", self.today)

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / "state.tmp"
        tmp.write_text(json.dumps(self.state, ensure_ascii=False))
        tmp.replace(self.dir / "state.json")

    def read(self) -> None:
        """The register's file when it is a new one (36 MB, once a night). On any trouble the last read stays."""
        try:
            until = time.monotonic() + READ_SECONDS
            head = http.client().head(REGISTER, timeout=20)
            head.raise_for_status()
            mark = head.headers.get("last-modified", "")
            if mark and mark == self.state.get("mark"):
                return
            with tempfile.TemporaryFile() as f:
                with http.client().stream("GET", REGISTER, timeout=30) as r:
                    r.raise_for_status()
                    for chunk in r.iter_bytes():
                        if time.monotonic() > until:  # a trickle never times out by itself
                            raise TimeoutError(f"the register takes over {READ_SECONDS} s")
                        f.write(chunk)
                f.seek(0)
                permits = read_register(f)
            if len(permits) < 0.7 * len(self.state["permits"]):
                raise ValueError(f"only {len(permits)} permits, {len(self.state['permits'])} before")
            made = datetime.strptime(mark, "%a, %d %b %Y %H:%M:%S GMT").date() if mark else self.today
            self.state.update(permits=permits, mark=mark, read=made.isoformat())
        except Exception as e:  # noqa: BLE001
            log.warning("co tu powstaje: rejestr nieodczytany, zostaje stan z %s: %s", self.state["read"], str(e)[:200])

    def outline(self, plot: str) -> list | None:
        r = http.client().get(ULDK, params={"request": "GetParcelById", "id": plot, "result": "geom_wkt", "srid": "4326"}, timeout=15)
        m = re.search(r"POLYGON\s*\(\((.*?)\)", r.text)
        return [[round(float(c), 6) for c in p.split()[:2]] for p in m[1].lstrip("(").split(",")] if m else None

    def plots(self, groups: list[list[dict]]) -> None:
        old = (self.today - timedelta(days=PLOT_RETRY_DAYS)).isoformat()
        want = [d for g in groups for d in g[0]["dz"][:PLOTS_PER_SITE] if not isinstance(self.state["plots"].get(d), list)
                and self.state["plots"].get(d, "") < old]

        until = time.monotonic() + READ_SECONDS

        def one(plot):
            if time.monotonic() > until:
                return plot, None  # next build
            try:
                return plot, self.outline(plot) or self.today.isoformat()
            except Exception:  # noqa: BLE001
                return plot, None  # the service: next build
        with ThreadPoolExecutor(4) as pool:
            self.state["plots"].update({k: v for k, v in pool.map(one, want[:400]) if v})

    def buildings(self, recs: list[dict]) -> None:
        """A building new in the county's register on a place's plots, looked for every BUILDINGS_DAYS: noted for the owner."""
        old = (self.today - timedelta(days=BUILDINGS_DAYS)).isoformat()
        turn = [r for r in recs if r["g"] and r.get("st") != "gotowe" and self.state["buildings"].get(r["id"], {}).get("at", "") <= old]
        until = time.monotonic() + READ_SECONDS

        def one(r):
            if time.monotonic() > until:
                return r["id"], None
            xs, ys = [c[0] for g in r["g"] for c in g], [c[1] for g in r["g"] for c in g]
            try:
                a = http.client().get(BUILDINGS, timeout=20, params={"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "ms:budynki", "COUNT": 2000,
                                      "SRSNAME": "urn:ogc:def:crs:EPSG::4326", "BBOX": f"{min(ys)},{min(xs)},{max(ys)},{max(xs)},urn:ogc:def:crs:EPSG::4326"})
                a.raise_for_status()
                return r["id"], buildings_on(a.text, r["g"]) if "FeatureCollection" in a.text else None
            except Exception:  # noqa: BLE001
                return r["id"], None  # the service: next build
        with ThreadPoolExecutor(4) as pool:
            for slug, ids in pool.map(one, turn):
                if ids is None:
                    continue
                was = self.state["buildings"].get(slug)
                mine = self.state["buildings"][slug] = {**(was or {}), "at": self.today.isoformat(), "ids": sorted({*ids, *(was or {}).get("ids", [])})}
                if was and set(ids) - set(was["ids"]):
                    mine["new"] = self.today.isoformat()

    def rings(self, p: dict) -> list[list]:
        return [r for d in p["dz"][:PLOTS_PER_SITE] if isinstance(r := self.state["plots"].get(d), list)]

    def _point(self, at: list) -> dict | None:
        """Today's plot under a point, its number and outline: the permit's own numbers are gone once plots are joined or divided."""
        r = http.client().get(ULDK, params={"request": "GetParcelByXY", "xy": f"{at[0]},{at[1]},4326", "result": "id,geom_wkt", "srid": "4326"}, timeout=15)
        m = re.search(r"(\d{6}_\d\.\d+\.[^|\s]+)\|.*?POLYGON\s*\(\((.*?)\)", r.text, re.S)
        return {"plot": m[1], "ring": [[round(float(c), 6) for c in p.split()[:2]] for p in m[2].lstrip("(").split(",")]} if m else None

    def projects(self, groups: list[list[dict]]) -> None:
        """Which place is which estate of the maps (projekty.py): kept once found, an estate sold out leaves the maps."""
        got, today = self.state["projects"], self.today.isoformat()
        if self.directory and got.get("at", "") <= (self.today - timedelta(days=OSM_DAYS)).isoformat():
            try:
                try:
                    _, raw, code = inwestor.read(self.directory)
                    text = raw.decode(code, "replace")
                except Exception:  # noqa: BLE001
                    text = r.text if (r := http.from_proxy(self.directory, render=False)) else ""
                if found := projekty.read_directory(text):
                    got.update(at=today, list=found)
            except Exception as e:  # noqa: BLE001
                log.info("co tu powstaje: spis osiedli nieodczytany: %s", type(e).__name__)
        every = projekty.together([*got.get("list", []), *projekty.read_map(self.state["osm"].get("sites", []))])
        points, key = self.state["points"], lambda p: f"{p['at'][0]},{p['at'][1]}"

        def one(p):
            try:
                return key(p), self._point(p["at"])
            except Exception:  # noqa: BLE001
                return key(p), None  # the service: next build
        with ThreadPoolExecutor(4) as pool:
            points.update({k: v for k, v in pool.map(one, [p for p in every if key(p) not in points][:60]) if v})
        every = [{**p, **points.get(key(p), {})} for p in every]
        recs = []
        for g in map(self.shown, groups):
            if r := self.record(g):
                rings, web = self.rings(g[0]), inwestor.company(r["inw"])
                recs.append({"id": r["id"], "t": r["t"], "inw": r["inw"], "dz": [d for q in g for d in q["dz"]], "uls": [q["ul"] for q in g], "g": rings, "exact": bool(rings),
                             "at": self._middle(rings) or self.place(r["id"], g[0]), "web": self.state["registered"].get(web) or self.state["sites"].get(web, {}).get("u", "")})
        new = projekty.matched(every, recs)
        taken = {projekty.bare(p["n"]) for p in new.values()}
        self.state["links"] = {**{k: p for k, p in self.state["links"].items() if projekty.bare(p["n"]) not in taken}, **new}
        self.save()
        log.info("co tu powstaje: nazwy z map: %d osiedli, %d miejsc z nazwą", len(every), len(self.state["links"]))

    def names(self, slug: str, title: str, uls: list[str]) -> list[str]:
        """What the place is called besides the register's name: by its investor, on the maps, in the articles."""
        return names_of([self.state["offers"].get(slug, {}).get("n", ""), self.state["facts"].get(slug, {}).get("n", ""), self.state["links"].get(slug, {}).get("n", ""),
                         *self.state["kronika"].get(slug, {}).get("names", [])], title, uls)

    def offers(self, recs: list[dict], groups: dict[str, list[dict]]) -> None:
        """What the investors of the blocks of flats say, by themselves and checked by code (inwestor.py)."""
        old = (self.today - timedelta(days=OFFER_DAYS)).isoformat()
        links = self.state["links"]
        flats = [{**r, "uls": [q["ul"] for q in groups[r["id"]]]} for r in recs
                 if r["t"] == "m" and re.search(r"(?i)mieszkaln", r["of"]) and (r["inw"] not in (PRIVATE, UNNAMED) or links.get(r["id"], {}).get("dev")) and not r.get("hide")]
        for r in flats:
            p = links.get(r["id"], {})  # the estate's own names lead to its company, site and street
            r.update(l=p.get("n", ""), known=r.get("names", []), web=p.get("web", ""), others=[q["n"] for k, q in links.items() if k != r["id"]], firms=[n for n in (p.get("dev"), p.get("n")) if n],
                     uls=[*r["uls"], *([p["street"]] if p.get("street") and any(r["uls"]) else [])])
        # two places of one company in one street cannot be told apart by it
        key = lambda r: (inwestor.company(r["inw"]), inwestor.street(r["ul"]))  # noqa: E731
        many = [key(r) for r in flats]
        turn = [r for r in flats if many.count(key(r)) == 1 and ((o := self.state["offers"].get(r["id"], {})).get("at", "") <= old or o.get("v") != OFFER_VERSION or o.get("l", "") != r["l"])]
        for r in turn:
            r["asked"] = {k: list(v) for k, v in self.state["asked"].get(r["id"], {}).items()}  # its price files, asked of the proxy
            r["kept"] = dict(self.state["answers"].get(r["id"], {}))
            r["patient"] = self.state["offers"].get(r["id"], {}).get("w", self.today.isoformat()) > (self.today - timedelta(days=OFFER_PATIENCE)).isoformat()
        waiting = unread = 0
        found = inwestor.look(turn, self.ai, self.today, OFFER_SECONDS)
        self.state["asked"].update({r["id"]: {k: list(v) for k, v in list(r["asked"].items()) if v} for r in turn})
        self.state["registered"].update({inwestor.company(r["inw"]): r["registered"] for r in turn if r.get("registered")})
        self.state["answers"].update({r["id"]: dict(r["kept"]) for r in turn if r["kept"]})
        self.unchanged += sum(bool(r.get("same")) for r in turn)
        own = {r["id"]: r["own"] for r in turn if r.get("own")}
        led = {r["id"]: r["l"] for r in turn}
        for slug, got in found.items():
            if got.get("wait"):  # what is known stays; asked again in the next build
                waiting += 1
                self.state["offers"].setdefault(slug, {}).setdefault("w", self.today.isoformat())
                continue
            part, was = got.pop("part", 0), self.state["offers"].get(slug, {})
            unread += bool(part)
            if got.get("u") and got["u"] == was.get("u"):  # the same estate, a reading that quoted less: what it said before still stands
                got = {**{k: was[k] for k in ("m", "k", "p", "s", "h") if k in was}, **({"plan": was["plan"]} if inwestor.ahead(was.get("plan"), self.today) and "g" not in got else {}), **got}
            at = (self.today - timedelta(days={0: 0, 1: OFFER_DAYS - OFFER_RETRY, 2: OFFER_DAYS}[part])).isoformat()
            if part and was.get("u"):  # half an answer adds to what is known, it does not take its place
                got = {**was, **got} if got.get("u") and (got["u"] == was["u"] or was["u"].startswith("https://dane.gov.pl/")) else was
            if got.get("g"):
                got["gd"] = was.get("gd") or self.today.isoformat()
            self.state["offers"][slug] = {**got, "at": at, "v": OFFER_VERSION, **({"l": led[slug]} if led.get(slug) else {}), **({"web": web} if (web := own.get(slug) or was.get("web")) else {})}

        self.left += waiting
        log.info("co tu powstaje: strony inwestorów: %d do sprawdzenia, %d czeka na odpowiedź, %d przeczytanych w części, %d miejsc z danymi", len(turn), waiting, unread,
                 sum(bool(o.get("u")) for o in self.state["offers"].values()))

    def tenders(self, recs: list[dict]) -> None:
        """Which public tenders are this building's: a tender is judged once."""
        self.left += not self.bulletin.read()
        todo = [(r, mine) for r in recs if r["inw"] not in (PRIVATE, UNNAMED) and (mine := self._tenders(r))]
        step = Progress(log, "co tu powstaje: przetargi", len(todo))
        for r, mine in todo:
            was = self.state["tenders"].get(r["id"], {})
            if was.get("v") != przetargi.VERSION:
                was = {}
            fresh = was.get("at", "") > (self.today - timedelta(days=przetargi.AGAIN_DAYS)).isoformat()
            known = {t: role for t, role in was.get("is", {}).items() if role or fresh}
            self.state["tenders"][r["id"]] = {"v": przetargi.VERSION, "at": was["at"] if fresh else self.today.isoformat(), "is": przetargi.chosen(r, mine, self.ai, known)}
            step(self.ai.info_budget_left())
        step.end()
        self.save()

    def _tenders(self, r: dict) -> dict:
        return self.bulletin.about(r["inw"], (date.fromisoformat(r["first"]) - timedelta(days=3 * 365)).isoformat())

    def websites(self, recs: list[dict]) -> None:
        """Every investor's own address, and what it says about a building that is not flats (those: offers)."""
        until, days, today = time.monotonic() + SITE_SECONDS, lambda n: (self.today - timedelta(days=n)).isoformat(), self.today.isoformat()
        turn = [r for r in recs if r["inw"] not in (PRIVATE, UNNAMED) and not r.get("hide")]
        sites, known = self.state["sites"], self.state["facts"]

        def registered(r):
            return self.state["registered"].get(inwestor.company(r["inw"]), "")

        def fresh(r):
            s = sites.get(inwestor.company(r["inw"]), {})
            # "none" kept before 27.12.2026 may have been a lookup that failed: looked for once more
            return s.get("v") == SITE_VERSION and s["at"] > days(SITE_DAYS if s.get("u") else SITE_RETRY) and bool(s.get("u") or s.get("none") and not registered(r))

        def address(r):
            if time.monotonic() > until:
                return None
            near = [u for x in self.state["osm"].get("sites", []) if abs(x["at"][0] - r["at"][0]) < inwestor.NEAR and abs(x["at"][1] - r["at"][1]) < inwestor.NEAR for u in x.get("web", [])]
            try:
                return strony.find_site(r["inw"], self.bulletin.web(r["inw"]) or registered(r), near)
            except Exception as e:  # noqa: BLE001
                log.info("co tu powstaje: adres strony, %s: %s", r["id"], str(e)[:160])
                return None

        def words(r):  # the AI reads: no limit on it
            try:
                return strony.facts(r, sites[inwestor.company(r["inw"])]["u"], readings[r["id"]], self.today)
            except Exception as e:  # noqa: BLE001
                log.info("co tu powstaje: strona inwestora, %s: %s", r["id"], str(e)[:160])
                return None
        new = {inwestor.company(r["inw"]): r for r in reversed(turn) if not fresh(r)}
        with ThreadPoolExecutor(4) as pool:
            for key, url in zip(new, pool.map(address, new.values())):
                if url is not None:
                    sites[key] = {"u": url or sites.get(key, {}).get("u", ""), "at": today, "v": SITE_VERSION, **({} if url else {"none": True})}
            ask = [r for r in turn if r["t"] != "m" and sites.get(inwestor.company(r["inw"]), {}).get("u")
                   and not ((f := known.get(r["id"], {})).get("v") == SITE_VERSION and f["at"] > days(FACTS_DAYS))]
            readings = {r["id"]: inwestor.Reading(self.ai, dict(self.state["answers"].get(r["id"], {}))) for r in ask}
            step = Progress(log, "co tu powstaje: strony firm o budowach", len(ask))
            for r, got in zip(ask, pool.map(words, ask)):
                step(got is not None)
                if got is not None:
                    known[r["id"]] = {**got, "at": today, "v": SITE_VERSION}
            step.end()
            self.state["answers"].update({i: x.kept for i, x in readings.items() if x.kept})
            self.unchanged += sum(x.same for x in readings.values())
        self.save()
        log.info("co tu powstaje: strony firm: %d z %d, dane o budowie z %d", sum(bool(s.get("u")) for s in self.state["sites"].values()), len(self.state["sites"]),
                 sum(bool(f.get("u")) for f in self.state["facts"].values()))

    def icons(self, recs: list[dict]) -> None:
        """The investors' sites' own icons, for the links to them: fetched once, kept beside the state."""
        folder, old = self.dir / "ikony", (self.today - timedelta(days=ICON_RETRY)).isoformat()
        folder.mkdir(parents=True, exist_ok=True)
        want = {strony.host_of(u): u for r in recs for u in (r.get("site"), r.get("offer", {}).get("u")) if u}
        todo = {h: u for h, u in want.items() if not (WEB / "ikony" / f"{h}.png").exists() and not (folder / f"{h}.png").exists() and self.state["no_icon"].get(h, "") <= old}
        with ThreadPoolExecutor(6) as pool:
            for host, png in zip(todo, pool.map(strony.icon, todo.values())):
                if png:
                    (folder / f"{host}.png").write_bytes(png)
                    self.state["no_icon"].pop(host, None)
                else:
                    self.state["no_icon"][host] = self.today.isoformat()

    def building_sites(self) -> None:
        if self.state["osm"].get("at", "") > (self.today - timedelta(days=OSM_DAYS)).isoformat() and self.state["osm"].get("v") == OSM_VERSION:
            return
        try:
            self.state["osm"] = {"at": self.today.isoformat(), "v": OSM_VERSION, "sites": strony.building_sites()}
        except Exception as e:  # noqa: BLE001
            log.info("co tu powstaje: place budowy z OpenStreetMap nieodczytane: %s", str(e)[:160])

    def name_places(self, groups: list[list[dict]]) -> None:
        tried: set[str] = set()
        for i in [i for i, n in self.state["names"].items() if not n.get("own") and NO_STREET.search(n["n"])]:
            del self.state["names"][i]
        for p in (p for g in groups for p in g if p["kat"] == "I" and not self.state["names"].get(p["id"], {}).get("own")):
            self.state["names"][p["id"]] = {"n": houses_name(p), "t": "m", "pokaz": True, "v": VERSION, "slowa": []}
        while todo := [p for g in groups if (p := self.shown(g)[0])["id"] not in tried and self.state["names"].get(p["id"], {}).get("v") != VERSION and not self.state["names"].get(p["id"], {}).get("own")]:
            tried |= {p["id"] for p in todo}  # small works do not count: the place's permit before them is asked about next
            if not self._name(todo):
                self.left += len(todo)
                return

    def shown(self, g: list[dict]) -> list[dict]:
        """A place's permits without those for small works, when there are others: a repair of 2026 hid the plant built before it."""
        return [p for p in g if self.state["names"].get(p["id"], {}).get("pokaz", True)] or g

    def _name(self, todo: list[dict]) -> bool:
        step = Progress(log, "co tu powstaje: nazwy budów", len(todo))
        for i in range(0, len(todo), NAMES_PER_ASK):
            if not self.ai.info_budget_left():
                step.end()
                return False
            part = todo[i:i + NAMES_PER_ASK]
            lines = "\n".join(f"id {n}: {p['of']} | roboty: {p['rob']} | inwestor: {investor(p['inw'])} | ulica: {p['ul'] or 'brak'}" for n, p in enumerate(part))
            ans = self.ai.ask_info(NAMES.format(items=lines), NAMES_SCHEMA) or {}
            for x in ans.get("items", []):
                if str(x.get("id", "")).isdigit() and int(x["id"]) < len(part) and (x.get("nazwa") or "").strip():
                    self.state["names"][part[int(x["id"])]["id"]] = {
                        "n": re.sub(r"\s+[–—-]\s+", ", ", x["nazwa"].strip())[:60], "t": x["rodzaj"], "pokaz": x["pokaz"] is not False, "v": VERSION,
                        "slowa": [w.strip() for w in x.get("slowa") or [] if len(w.strip()) > 5][:2]}
            self.save()
            step(len(part))
        return True

    @staticmethod
    def _middle(rings: list[list]) -> list | None:
        xs, ys = [c[0] for r in rings for c in r], [c[1] for r in rings for c in r]
        return [round((min(xs) + max(xs)) / 2, 6), round((min(ys) + max(ys)) / 2, 6)] if rings else None

    def record(self, g: list[dict]) -> dict | None:
        """at: None when nobody knows where it is (records() leaves it out)."""
        p, first = g[0], g[-1]
        name = next((n for q in g if (n := self.state["names"].get(q["id"]))), None)
        if name and not name.get("pokaz", True):
            return None
        title = name["n"] if name else p["of"][:1].upper() + p["of"][1:].lower()[:58]
        slug = next((s for q in g if (s := self.state["slugs"].get(q["id"]))), None)
        if not slug:
            if not name:
                return None  # an address is for good: it waits for the name
            slug, n = slugify(title), 2
            while slug in self.state["slugs"].values():
                slug, n = f"{slugify(title)}-{n}", n + 1
        for q in g:
            self.state["slugs"][q["id"]] = slug
        rings, link = self.rings(p), self.state["links"].get(slug, {})
        whole = len(rings) >= 0.5 * len(p["dz"][:PLOTS_PER_SITE])
        at = self._middle(rings)
        today = not rings and bool(link)  # the permit's plots are gone: today's one under the estate's point
        if today:
            rings, whole, at = [link["ring"]] if link.get("ring") else [], True, [round(c, 6) for c in link["at"]]
        at = at or self.place(slug, p)
        inside = re.search(r"(?i)przebud|zmian\w+ sposobu", p["of"][:70])  # the whole building's volume, not the work's
        steps = [{"d": first["w"], "t": "wniosek", "n": "wniosek"}] if first["w"] else []
        steps += [{"d": q["d"], "t": "pozwolenie" if q is first else "zmiana", "n": "pozwolenie" if q is first else "nowe pozwolenie"} for q in reversed(g)]
        texts = self.state["kronika"].get(slug, {}).get("texts", {})
        inw = investor(p["inw"])
        tender = przetargi.summary(self._tenders({"inw": inw, "first": first["d"]}), roles, self.today, first["d"]) if (roles := self.state["tenders"].get(slug, {}).get("is")) else {}
        now = with_tender(state_of(self.stan.get(slug), texts, self.today), tender)
        offer = {k: v for k, v in (self.state["offers"].get(slug) or self.state["facts"].get(slug) or {}).items() if k not in ("at", "v", "w", "l")}
        ready, own_web = offer.pop("gd", ""), offer.pop("web", "")
        # finished, but since when nobody says: "d" is the day it was noticed here, for hiding it later, never shown (owner, 28.12.2026)
        noticed = now.get("s") == "gotowe" and not now.get("u")
        if offer.get("g") and now.get("s") != "gotowe":
            noticed = not ready or bool(self.state["offers"].get(slug))  # a site about flats gives no day; the others' page or sentence does
            now = {"s": "gotowe", "d": ready or self.today.isoformat(), "u": offer["u"], "n": "strona inwestora"}
        # a building site drawn on the plot after the permit: less than an article's word, more than none
        if not now and (site := max((x for x in self.state["osm"].get("sites", []) if x["d"] >= first["d"] and any(projekty.inside(x["at"], r) for r in rings)), key=lambda x: x["d"], default=None)):
            now = {"s": "budowa", "d": site["d"], "u": site["u"], "n": "OpenStreetMap"}
        grown = re.search(r"(?i)rozbud|nadbud|przebud|zmian\w+ sposobu", p["of"]) and not re.match(r"(?i)\W*(budow|projekt zamienny\W+budow)", p["of"])
        silent = grown and now.get("s") not in ("budowa", "przetarg", "umowa") and (self.today - date.fromisoformat(p["d"])).days > SILENT_DAYS
        hide = now.get("s") == "gotowe" and (self.today - date.fromisoformat(now["d"])).days > HIDE_DAYS or silent
        if now.get("s") == "gotowe":
            steps.append({"d": "", "t": "koniec", "n": "gotowe", "was": 1} if noticed else {"d": now["d"], "t": "koniec", "n": "gotowe"})
        elif len(now.get("plan", "")) == 10:
            steps.append({"d": now["plan"], "t": "koniec", "n": "otwarcie"})
        extra = {"st": now.get("s", ""), "sd": now.get("d", ""), "su": now.get("u", ""), "sn": now.get("n", ""), "plan": now.get("plan", ""),
                 "nd": bool(noticed), "cisza": bool(silent), "hide": bool(hide), "ew": self.state["buildings"].get(slug, {}).get("new", "")}
        if not inwestor.ahead(offer.get("plan", ""), self.today):
            offer.pop("plan", None)
        if today:
            extra["ap"] = 1
        if p["kat"] == "I":
            extra["dom"] = 1
        if names := self.names(slug, title, [q["ul"] for q in g]):
            extra["names"] = names
        if site := self.state["sites"].get(inwestor.company(inw), {}).get("u") or own_web:
            extra["site"] = site
        if tender:
            extra["bzp"] = tender
        if offer.get("u"):
            extra["offer"] = {**offer, **({"pt": plan_text(offer["plan"])} if offer.get("plan") else {})}
        return {"id": slug, "title": written(title, p["ul"]), "t": name["t"] if name else KINDS[p["kat"]], "at": at, "g": rings if whole else [], "d": p["d"], "first": first["d"],
                "ul": p["ul"], "inw": investor(p["inw"]), "of": p["of"], "m3": round(p["m3"]) if p["m3"] < (1e6 if p["kat"] == "XVIII" or re.search(r"(?i)budynków|zespo[łl]", p["of"]) else ONE_MAX_M3) and not inside and p["kat"] != "I" else 0, "nr": p["nr"], "org": p["org"],
                "dz": p["dz"], "milestones": steps, **{k: v for k, v in extra.items() if v},
                "timeline": sorted(({"d": t["d"], "s": t["s"], "title": t["title"], "u": u, "ty": t.get("ty", "ogolne")} for u, t in texts.items() if t.get("o")),
                                   key=lambda t: t["d"], reverse=True)}

    def place(self, slug: str, p: dict) -> list | None:
        """Where a place without a plot on today's map is, roughly: its street."""
        if slug not in self.state["places"] and p["ul"] and self.geo:
            at = self.geo.query(f"{p['ul']}, Tarnów")
            if at:
                self.state["places"][slug] = [round(at[1], 6), round(at[0], 6)]
        return self.state["places"].get(slug)

    def kronika(self, recs: list[dict], groups: dict[str, list[dict]]) -> None:
        """The newspapers' texts about each place, every KRONIKA_DAYS; the AI reads each new text whole, once."""
        due = (self.today - timedelta(days=KRONIKA_DAYS)).isoformat()
        words = {r["id"]: search_words(r, next((n["slowa"] for q in groups[r["id"]] if (n := self.state["names"].get(q["id"])) and n.get("slowa")), [])) for r in recs}
        # "Arche Młyn Szancera" finds nothing that "Młyn Szancera" does not
        names = {r["id"]: [n for n in r.get("names", []) if not any(przetargi.stems(w) <= przetargi.stems(n) for w in words[r["id"]])] for r in recs}
        own, words = words, {i: [*w, *names[i]] for i, w in words.items()}
        self._slow_news(recs, words)
        fetch.update_archives(self.news)
        quick_sites = {s["id"] for s in self.news if s.get("type", "wordpress") == "wordpress" or fetch.local(s)}
        slow = lambda k: k.get("slow", {}).get("w")  # noqa: E731
        old = lambda t: t.get("o") and t.get("v") != KRONIKA_VERSION  # noqa: E731
        turn = sorted((r for r in recs if words[r["id"]] and not r.get("hide") and ((k := self.state["kronika"].get(r["id"], {})).get("at", "") <= due or k.get("q") != words[r["id"]] or not quick_sites <= set(k.get("sites", [])) or slow(k) or any(map(old, k["texts"].values())))),
                      # first the places whose articles were judged by an older question: a wrong one is on their page
                      key=lambda r: ((k := self.state["kronika"].get(r["id"], {})) == {} or not any(map(old, k["texts"].values())), k.get("at", "")))
        waiting = [r for r in recs if words[r["id"]] and slow(self.state["kronika"].get(r["id"], {}))]
        for site in self.news:  # asked for now: a place past this build's share, or past the AI's allowance, waited for days
            if site.get("type") == "search_page":
                for r in waiting:
                    fetch.ask_searches(site, words[r["id"]])
        done, now = 0, turn[:KRONIKA_PER_BUILD] + [r for r in turn[KRONIKA_PER_BUILD:] if r in waiting]
        step = Progress(log, "co tu powstaje: artykuły o budowach", len(now))
        for r in now:
            if not self.ai.info_budget_left():
                break
            mine = self.state["kronika"].setdefault(r["id"], {"texts": {}})
            # a text that was not about the place is read again only when it has a name the place was not known by then
            learned = [n for n in names[r["id"]] if n not in mine.get("q", [])]
            anew = lambda t: not mine["texts"].get(t.url, {}).get("o") and any(called(n, f"{t.title} {t.body}") for n in learned)  # noqa: B023, E731
            unread = {u for u, t in mine["texts"].items() if old(t)}
            about = przetargi.stems(f"{r['title']} {r['ul']} {' '.join(words[r['id']])}") - przetargi.GENERIC
            again = mine.get("at") and not unread and mine.get("q") == words[r["id"]]
            quick = not again or mine["at"] <= due or not quick_sites <= set(mine.get("sites", []))  # else only the slow newspaper's turn
            whole_past = datetime.combine(date.fromisoformat(groups[r["id"]][-1]["w"] or r["first"]) - timedelta(days=200), datetime.min.time())
            lately = datetime.combine(date.fromisoformat(_day(mine["at"])) - timedelta(days=5), datetime.min.time()) if again else whole_past
            new, whole, searched = {}, True, False
            for site in self.news:
                kind = site.get("type", "wordpress")
                if kind == "search_page" and slow(mine):
                    texts, found = fetch.news_search({**site, "max_articles": SLOW_ARTICLES}, words[r["id"]], whole_past)
                    if found or mine["slow"]["w"] <= (self.today - timedelta(days=SLOW_PATIENCE)).isoformat():
                        searched = True
                    new.update({t.url: t for t in texts if t.url not in mine["texts"] or t.url in unread})
                    continue
                if site["id"] not in quick_sites or not quick:
                    continue
                # a site the place was never searched in (added later) is asked for its whole past, and one searched here always
                since = lately if site["id"] in mine.get("sites", []) and not fetch.local(site) else whole_past
                try:
                    texts, found = fetch.news_search(site, [*map(any_ending, own[r["id"]]), *map(phrase, names[r["id"]])], since)
                except Exception as e:  # noqa: BLE001
                    log.debug("co tu powstaje: %s: %s", site.get("id"), str(e)[:120])
                    whole = False
                    continue
                whole = whole and found
                about_it = lambda t: any(speaks_of(w, f"{t.title} {t.body}") for w in own[r["id"]]) or any(called(n, f"{t.title} {t.body}") for n in names[r["id"]])  # noqa: B023, E731
                for t in texts:
                    if t.url in unread and not about_it(t):  # taken once by a wider search: not about the place, no need to ask
                        mine["texts"][t.url] = {**mine["texts"][t.url], "o": False, "st": "", "v": KRONIKA_VERSION}
                    elif t.url in unread or anew(t) or t.url not in mine["texts"] and about_it(t):
                        new[t.url] = t
            todo = sorted(new.values(), key=lambda t: t.date, reverse=True)[:30]
            for i in range(0, len(todo), 5):
                part = todo[i:i + 5]
                ans = self.ai.info_budget_left() and self.ai.ask_info(KRONIKA.format(name=r["title"], place=r["ul"] or "Tarnów", investor=r["inw"], official=r["of"],
                    known=f"Bywa nazywana: {', '.join(r['names'])}\n" if r.get("names") else "", texts="\n\n".join(
                    f"### nr {n} · {t.date}\n{t.title}\n{t.body[:7000]}" for n, t in enumerate(part))), KRONIKA_SCHEMA)
                if not ans:
                    whole = searched = False  # the articles not judged yet are kept nowhere: the slow newspaper is read once more too
                    break
                said = {x.get("nr"): x for x in ans.get("items", [])}
                for n, t in enumerate(part):
                    if n in said:
                        x = said[n]
                        x["o_tym"] = same_building(x, r["ul"], t.body)
                        st = proven(x.get("stan") or "", x.get("cytat") or "", t.title, t.body, about)
                        plan = x.get("plan") or ""
                        if x.get("o_tym"):
                            mine["names"] = names_of([*mine.get("names", []), *(w for w in x.get("nazwy") or [] if called(w, f"{t.title} {t.body}") and not projekty.same_company(w, r["inw"]))], r["title"], [r["ul"]])
                        mine["texts"][t.url] = {"d": t.date, "s": t.name, "title": t.title, "o": bool(x.get("o_tym")), "v": KRONIKA_VERSION, "ty": x.get("rodzaj") or "ogolne",
                                                "st": st, **({"plan": plan} if re.fullmatch(r"20\d\d(-\d\d){0,2}", plan) else {})}
                    else:
                        whole = False
            if searched:
                mine["slow"] = {"at": self.today.isoformat(), "v": SLOW_VERSION}
            if whole:
                for u in unread:  # out of the search's reach: nothing more to learn from it
                    if old(mine["texts"][u]):
                        mine["texts"][u] = {"st": "", **mine["texts"][u], "v": KRONIKA_VERSION}
                if quick:
                    mine["at"], mine["q"], mine["sites"] = self.today.isoformat(), words[r["id"]], sorted(quick_sites)
                done += not slow(mine)
            self.save()
            step(self.ai.info_budget_left())
        step.end()
        self.left += len(turn) - done

    def _slow_news(self, recs: list[dict], words: dict[str, list[str]]) -> None:
        """Whose turn it is to be searched for in the newspaper that is read through the proxy, the newest permits first."""
        if not any(s.get("type") == "search_page" for s in self.news):
            return
        state = lambda r: self.state["kronika"].setdefault(r["id"], {"texts": {}}).setdefault("slow", {})  # noqa: E731
        shown = [r for r in recs if words[r["id"]] and not r.get("hide")]
        room = SLOW_WAITING - sum(bool(state(r).get("w")) for r in shown)
        old = (self.today - timedelta(days=SLOW_DAYS)).isoformat()
        last = lambda r: state(r).get("at", "") if state(r).get("v") == SLOW_VERSION else ""  # noqa: E731
        for r in sorted((r for r in shown if not state(r).get("w") and last(r) <= old), key=last)[:max(0, room)]:
            state(r)["w"] = self.today.isoformat()

    def records(self, groups: list[list[dict]]) -> tuple[list[dict], dict]:
        recs, by = [], {}
        for g in map(self.shown, groups):
            if (r := self.record(g)) and r["at"]:
                recs.append(r)
                by[r["id"]] = g
        return sorted(recs, key=lambda r: (r["d"], r["id"]), reverse=True), by

    def run(self, online: bool = True) -> dict:
        if online:
            self.read()
        groups = sites(self.state["permits"])
        if online:
            self.plots(groups)
            self.save()
            self.name_places(groups)
            self.building_sites()
            self.projects(groups)
            recs, by = self.records(groups)
            self.kronika(recs, by)
            self.buildings(self.records(groups)[0])
            self.tenders(self.records(groups)[0])
            self.offers(*self.records(groups))
            self.websites(self.records(groups)[0])
            self.icons(self.records(groups)[0])
        recs, _ = self.records(groups)
        if online:
            self.save()
        return {"read": self.state["read"], "items": recs, "left": self.left + getattr(self.ai, "info_out_of_time", False)}


def build(settings, ai, geo, now: datetime, news: list[dict], directory: str = "") -> dict:
    """The page's data, kept in the cache for write_pages and the site; never breaks the build."""
    try:
        ai.section = "powstaje"
        place = Powstaje(settings.cache_dir, ai, geo, now, news, directory)
        data = place.run()
    except Exception:  # noqa: BLE001
        log.exception("co tu powstaje: ostatnie dane")
        return {"error": True}
    f = settings.cache_dir / FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({k: v for k, v in data.items() if k != "left"}, ensure_ascii=False))
    return {"places": len(data["items"]), "outlined": sum(bool(r["g"]) for r in data["items"]), "texts": sum(len(r["timeline"]) for r in data["items"]), "finished": sum(r.get("st") == "gotowe" for r in data["items"]),
            "to_check": sum(bool(r.get("ew")) and r.get("st") != "gotowe" for r in data["items"]), "read": data["read"], "unchanged": place.unchanged, "left": data["left"]}


def load(cache_dir: Path, now: datetime) -> dict:
    """The last build's data; before the first one, what is checked by hand (no network, no AI)."""
    try:
        return json.loads((cache_dir / FILE).read_text())
    except (OSError, ValueError):
        return Powstaje(cache_dir, None, None, now, []).run(online=False)


# ── the pages ────────────────────────────────────────────────────────────────────────────────────
MONTHS = ("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia")


def _date(s: str) -> str:
    d = date.fromisoformat(s)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def _plan(s: str) -> str:
    names = ("styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień")
    return _date(s) if len(s) == 10 else f"{names[int(s[5:7]) - 1]} {s[:4]}" if len(s) == 7 else s


def plan_text(s: str) -> str:
    return f"{s[6]}. kwartał {s[:4]}" if "Q" in s else _plan(s)


def offer_rows(o: dict) -> list[tuple[str, str]]:
    """The investor's words, as such: never mixed with the register's facts."""
    return [(k, v) for k, v in (("Nazwa inwestycji", o.get("n", "")), ("Mieszkania", str(o.get("m") or "")), *((k.capitalize(), v) for k, v in o.get("f", [])), ("Stan budowy", "budynek gotowy" if o.get("g") else ""), ("Planowane oddanie", o.get("pt", "")),
                                ("Powierzchnia mieszkań", "{}–{} m²".format(*o["s"]) if o.get("s") else ""), ("Kondygnacje", str(o.get("k") or "")), ("Miejsca parkingowe", str(o.get("p") or "")),
                                ("W budynku", ", ".join(HAS[k] for k in o.get("h", []) if k in HAS)),
                                ("Mieszkania w cenniku", f"{o['c']} (cennik z {_date(o['cd'][:10])})" if o.get("c") else "")) if v]


def state_text(r: dict) -> str:
    if r.get("st") == "gotowe":
        return "gotowe"
    if r.get("st") == "budowa":
        return "w budowie" + (f", planowane otwarcie: {_plan(r['plan'])}" if r.get("plan") else "")
    if r.get("st") == "umowa":
        return "umowa z wykonawcą podpisana"
    if r.get("st") == "przetarg":
        return "wykonawca jeszcze nie wybrany" if r.get("bzp", {}).get("b", {}).get("s") != "cisza" else "ogłoszony przetarg na wykonawcę"
    if r.get("st") == "przed":
        return "prace jeszcze się nie zaczęły"
    return "pozwolenie wydane, brak informacji o budowie"


def money(v: float) -> str:
    return f"{round(v):,} zł".replace(",", " ")


def tender_rows(t: dict) -> list[tuple[str, str]]:
    b, p = t.get("b", {}), t.get("p", {})
    day = lambda x, k: _date(x[k]) if x.get(k) else ""  # noqa: E731
    return [(k, v) for k, v in (
        ("Wykonawca", b.get("who", "")), ("Wartość umowy", money(b["val"]) if b.get("val") else ""), ("Umowa podpisana", day(b, "sign")), ("Termin", day(b, "due") if not b.get("done") else ""),
        ("Roboty wykonano", day(b, "done")), ("Zapłacono", money(b["paid"]) if b.get("paid") else ""), ("Oferty", str(b.get("offers") or "")),
        ("Przetarg ogłoszono", day(b, "d") if b.get("s") in ("przetarg", "cisza", "off") else ""), ("Wcześniejsze przetargi bez umowy", str(t.get("off") or "")),
        ("Projekt", ", ".join(x for x in (p.get("who", ""), money(p["val"]) if p.get("val") else "", f"umowa z {day(p, 'sign')}" if p.get("sign") else "") if x))) if v]


def place_text(r: dict) -> str:
    rows = [("Adres", f"ul. {r['ul']}, Tarnów" if r["ul"] else "Tarnów"), ("Inwestor", r["inw"]), ("Pozwolenie", f"nr {r['nr']} z {_date(r['d'])}"), ("Wydał", r["org"]),
            ("Stan", state_text(r)), ("Nazwa w rejestrze", r["of"])]
    news = "".join(f'<li>{_date(t["d"])} · {escape(t["s"])}: <a href="{escape(t["u"], quote=True)}" target="_blank" rel="nofollow noopener">{escape(t["title"])}</a></li>' for t in r["timeline"])
    if o := r.get("offer"):
        offer = "<h3>Co podaje inwestor</h3><ul>" + "".join(f"<li>{k}: {escape(v)}</li>" for k, v in offer_rows(o)) + f'<li><a href="{escape(o["u"], quote=True)}" target="_blank" rel="nofollow noopener">Źródło</a></li></ul>'
    else:
        offer = ""
    if b := r.get("bzp"):
        offer = ("<h3>Przetarg i umowa</h3><ul>" + "".join(f"<li>{k}: {escape(v)}</li>" for k, v in tender_rows(b))
                 + f'<li><a href="{przetargi.PAGE.format((b.get("b") or b["p"])["id"])}" target="_blank" rel="nofollow noopener">Biuletyn Zamówień Publicznych</a></li></ul>') + offer
    if u := r.get("site"):
        offer += f'<p><a href="{escape(u, quote=True)}" target="_blank" rel="nofollow noopener">Strona inwestora</a></p>'
    return (f"<article><h2>{escape(r['title'])}</h2><ul>" + "".join(f"<li>{k}: {escape(v)}</li>" for k, v in rows) + "</ul>" + offer
            + (f"<h3>Kronika</h3><ul>{news}</ul>" if news else "") + f'<p><a href="/{ROOT}/">Co tu powstaje? Wszystkie miejsca</a></p></article>')


def write_pages(out: Path, base: str, data: dict, icons: Path | None = None) -> list[tuple[str, str, str, str]]:
    """The page, one address per place, their files; returns the sitemap's entries. The calendar's own style sheet and
    informacje.js/.css are used as they are: the detail's widgets are Informacje's, drawn by the same code."""
    from .informacje import site as info_site
    calendar = (WEB / "kalendarz.html").read_text(encoding="utf-8")
    # "</style>" first closes the calendar's main sheet; planer.css and Informacje's follow as on the calendar
    css = re.search(r"<style>\n?(.*?)</style>", calendar, re.S)[1] + (WEB / "informacje.css").read_text(encoding="utf-8") + (WEB / "powstaje.css").read_text(encoding="utf-8")
    widgets, js = (WEB / "informacje.js").read_text(encoding="utf-8"), (WEB / "powstaje.js").read_text(encoding="utf-8")
    spring = re.search(r"const SPRING = \{.*?\n\};", calendar, re.S)[0]
    js = js.replace("/*__SPRING__*/", spring, 1).replace("/*__MOTYW__*/", (WEB / "motyw.js").read_text(encoding="utf-8"), 1)
    # the icons the build fetched, beside the ones kept in the repo; the page asks only for those that are there
    hosts = {strony.host_of(u) for r in data["items"] for u in (r.get("site"), r.get("offer", {}).get("u")) if u}
    (out / "ikony").mkdir(parents=True, exist_ok=True)
    for h in hosts:
        for folder in filter(None, (icons, WEB / "ikony")):  # the repo's wins
            if (folder / f"{h}.png").exists():
                shutil.copy(folder / f"{h}.png", out / "ikony" / f"{h}.png")
    data = {**data, "icons": sorted(h for h in hosts if (out / "ikony" / f"{h}.png").exists())}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    root = out / ROOT
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    ver = lambda t: hashlib.sha1(t.encode()).hexdigest()[:10]  # noqa: E731
    for name, text in (("strona.css", css), ("strona.js", js), ("dane.json", payload)):
        (root / name).write_text(text, encoding="utf-8")
    if not (out / "informacje.js").exists():
        (out / "informacje.js").write_text(widgets, encoding="utf-8")
    page = nawigacja.fill((WEB / "powstaje.html").read_text(encoding="utf-8"))
    logo = re.search(r'class="logo"[^>]*>\s*(<svg.*?</svg>)', calendar, re.S)[1]
    icons = ",".join(sorted(info_site.icons(widgets) & {"timeline", "newspaper", "menu_book", "verified", "open_in_new", "flag", "fork_right", "construction", "hourglass_bottom", "event_upcoming",
                                                        "sports_score", "directions_bus"} | {"photo_library", "grid_view", "inventory_2", "handshake"} | info_site.icons(js) | info_site.icons(page)))
    for key, value in {"LOGO": logo, "ICONS": icons, "CSS": f"/{ROOT}/strona.css?v={ver(css)}", "JS": f"/{ROOT}/strona.js?v={ver(js)}", "WIDGETS": f"/informacje.js?v={ver(widgets)}",
                       "DATA": f"/{ROOT}/dane.json?v={ver(payload)}"}.items():
        page = page.replace(f"__{key}__", value)
    base = base.rstrip("/")

    def put(path: Path, url: str, title: str, desc: str, text: str, open_id: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        html = page
        for key, value in {"URL": url, "TITLE": title, "DESC": desc[:300], "OPEN": open_id}.items():
            html = html.replace(f"__{key}__", escape(value, quote=True))
        (path / "index.html").write_text(html.replace("<!--TEXT-->", text, 1), encoding="utf-8")
    links = "".join(f'<li><a href="/{ROOT}/{r["id"]}/">{escape(r["title"])}</a></li>' for r in data["items"] if not r.get("hide"))
    put(root, f"{base}/{ROOT}/", "Co tu powstaje? Nowe budowy w Tarnowie na mapie",
        "Mapa pozwoleń na budowę w Tarnowie: bloki, osiedla domów, sklepy, hale, szkoły i inne większe inwestycje. Co ma powstać, gdzie i kto buduje, z państwowego rejestru.",
        f"<article><ul>{links}</ul></article>", "")
    urls = [(f"{base}/{ROOT}/", data["read"], "daily", "0.7")]
    for r in data["items"]:
        where = f"ul. {r['ul']}, Tarnów" if r["ul"] else "Tarnów"
        put(root / r["id"], f"{base}/{ROOT}/{r['id']}/", f"{r['title']} · co tu powstaje · Tarnów",
            f"{r['title']}, {where}. Pozwolenie na budowę z {_date(r['d'])}. Inwestor: {r['inw']}. Działka na mapie, terminy i artykuły.", place_text(r), r["id"])
        urls.append((f"{base}/{ROOT}/{r['id']}/", max([r["d"], *(t["d"] for t in r["timeline"][:1])]), "weekly", "0.5"))
    return urls
