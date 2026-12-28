"""The place of an event as the "Miejsce" box shows it (calendar sheet, event page): its name, its address and
its drawing. A drawn venue (venues.py) has its own drawing; any other place gets the drawing of its kind,
told from the words of its name and address (web/miejsca/rodzaj/<kind>.svg).

The kinds come from a look at ~800 events (design/miejsce-box/research.py): museums and galleries, culture
centres, sports halls, cinemas, libraries, market squares, restaurants, schools, theatres, parks and churches;
a place the source does not name ("Tarnów" only) is a town, anything else (a bare address, an office, a hotel)
is "inne". The first rule that matches wins, so "Kino za rogiem ZCK" is a cinema, not a culture centre, and
"Muzeum Diecezjalne" a museum, not a church.
"""

from __future__ import annotations

import re

from unidecode import unidecode

from .models import Event
from .venues import Venue

KINDS: tuple[tuple[str, str], ...] = (
    ("kino", r"\bkin[oa]\b|\bkinie\b|multikino|helios|cinema"),
    ("inne", r"galeri[ai] (handlow|tarnovi)|centrum handlow|\bch\b|gemini|(?<!hotel )tarnovia|bazar|targowisk|outlet|\bonline\b"),
    ("muzeum", r"muzeum|muzealn|skansen|zagrod|\bdwor(y|ek|u|ze)?\b|zamek|zamku|palac(?!u? mlodziezy)|kopalni|galeri|\bbwa\b|wystaw"
               r"|centrum bajki|ekspozyc|pasaz odkryc|centrum nauki"),
    ("kosciol", r"kosciol|bazylik|katedr|parafi|sanktuar|kaplic|klasztor|seminar|\bkuri[ai]\b|diecez|cerkiew|synagog|oratorium"),
    ("biblioteka", r"bibliotek|czytelni|\bmbp\b|\bfilia nr|\bfilii nr|dzial dla dzieci|centrum wiedzy"),
    # A cellar club (Piwnica pod Gwiazdami, Piwnica „Przepraszam”) is under a market square's townhouse.
    ("rynek", r"piwnic"),
    ("teatr", r"teatr|scen[ay]\b|filharmon|opera|centrum muzyki|sala koncertow|kabaret|amfiteatr"),
    ("dom-kultury", r"dom(u)? kultury|\bdk\b|centrum kultury|osrodek kultury|osrodka kultury|\b(gok|mok|zck|tck|gck|mck|mgok|ckis|cksir|rckb)\b"
                    r"|swietlic|sokol\b|centrum dialogu|centrum sztuki|dom ludowy|remiza|\bosp\b|\bmors\b|sniezka|sala lustrzan"),
    ("sport", r"\bhal[aiy]\b|stadion|boisk|orlik|\bmosir\b|\bosir\b|\btosir\b|plywalni|basen|lodowisk|\bkort|scian[kc]|sportow|silowni"
              r"|fitness|kregiel|bowling|park wodny|aquapark|ujezdzal|stadnin"),
    ("szkola", r"szkol|liceum|gimnaz|przedszkol|zespol szkol|akademi|uczelni|uniwersytet|politechn|\baula\b|instytut|centrum ksztalcenia"
               r"|placowek oswiat|centrum edukacji"),
    ("inne", r"urzad|ratusz|starostw|sala sesyjn|magistrat|centrum uslug|stowarzysz|biuro|fundacj|\bpunkt\b"),
    # Night clubs and discos have their own icon, not the café's (14.12.2026). The bare Polish "klub" stays with
    # gastro: it names seniors' and discussion clubs too.
    ("klub", r"\bclub\b|nightclub|dyskotek|\bdisco\b|klub (muzyczn|nocn|studenck)"),
    ("gastro", r"restaur|kawiarn|\bcafe\b|caffe|coffee|\bpub\b|\bbar\b|bistro|pizzer|browar|winiarn|karczm|gospod|cukierni|lodziarn"
               r"|pierogarn|\bklub\b|club|vibe|lounge|kuchni"),
    ("inne", r"hotel|\bspa\b|resort|pensjonat|zajazd|agrotur|szpital|przychodni|mammobus|sanatori|uzdrowisk"),
    ("park", r"\bpark\b|parku|ogrod|skwer|bloni|\blas\b|lesie|\bpolan(a|ie|y)\b|promenad|plaz[ay]|kapielisk|zalew|jezior|bulwar"
             r"|\bgor[ay]\b|gorze|szlak|wzgorz|rezerwat|sciezk|arboret|plener|\bstaw|dolin|tatry|beskid"),
    ("rynek", r"\brynek|rynku|\bplac\b|placu|staromiejsk|starowk|deptak|pasaz\b"),
)
_KINDS = tuple((k, re.compile(rx)) for k, rx in KINDS)
KIND_NAMES = {
    "miasto": "Miasto", "muzeum": "Muzeum, galeria", "dom-kultury": "Dom kultury", "sport": "Obiekt sportowy", "kino": "Kino",
    "biblioteka": "Biblioteka", "rynek": "Rynek, plac", "gastro": "Restauracja, kawiarnia, klub", "klub": "Klub, dyskoteka", "szkola": "Szkoła, uczelnia",
    "teatr": "Teatr, scena", "park": "Park, plener", "kosciol": "Kościół", "inne": "Miejsce",
}


def _norm(text: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", unidecode(text or "").lower()).split())


def _says(text: str, part: str) -> bool:
    """`part` is already in `text` as whole words ("Tarnów" in "Krakowska 2, Tarnów", not in "Tarnowskiej")."""
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(_norm(part))}(?![a-z0-9])", _norm(text)))


def kind_of(name: str | None, address: str | None) -> str:
    text = _norm(f"{name or ''} {address or ''}")
    return next((k for k, rx in _KINDS if rx.search(text)), "inne")


def place(e: Event, venue: Venue | None = None) -> tuple[str, str | None, str | None]:
    """(name, address line, kind) for the box. A drawn venue: its own name and address, kind None (its drawing).
    A source that gives only the town: (town, None, "miasto")."""
    if venue:
        return venue.name, venue.address, None
    town = (e.town or "").strip()
    name = (e.location_name or "").strip()
    if not name or _norm(name) == _norm(town):
        if e.address and _norm(e.address) != _norm(town):  # "ul. Krzyska 116" given as the address only
            name = e.address.strip()
        else:
            return town or "Miejsce nie jest podane", None, "miasto"
    rest: list[str] = []
    for part in (e.address, town):
        p = (part or "").strip()
        if p and not _says(name, p) and not any(_says(r, p) for r in rest):
            rest.append(p)
    return name, ", ".join(rest) or None, kind_of(name, e.address)


# The places whose exhibitions may be closed on holidays: museums and galleries, culture centres, libraries, schools.
# A place taken from a sentence as it stood there ("żywa szopka przy plebanii"): the word in the form a name has. Only
# forms that are never a name's own ("Szkoły", "Biblioteki" may be plurals).
_BASE_FORM = {
    "plebanii": "Plebania", "plebanię": "Plebania", "plebanią": "Plebania",
    "kościele": "Kościół", "kościoła": "Kościół", "kościołem": "Kościół", "kaplicy": "Kaplica", "świetlicy": "Świetlica",
    "remizie": "Remiza", "bibliotece": "Biblioteka", "szkole": "Szkoła", "sali": "Sala", "hali": "Hala", "auli": "Aula",
    "rynku": "Rynek", "parku": "Park", "placu": "Plac", "stadionie": "Stadion", "domu": "Dom", "amfiteatrze": "Amfiteatr",
    "restauracji": "Restauracja", "kawiarni": "Kawiarnia", "galerii": "Galeria", "bazylice": "Bazylika", "katedrze": "Katedra",
}
# What may follow it unchanged: not an adjective, which would need the same form ("sali gimnastycznej")
_AFTER = re.compile(r"(?:przy|w|we|na|imienia|nr|kultury|osp)\b|(?:im|pw)\.|[,(]", re.I)


def base_form(name: str | None) -> str | None:
    """"Plebanii" -> "Plebania", "Domu Kultury w Żabnie" -> "Dom Kultury w Żabnie"; any other name as it is."""
    first, _, rest = (name or "").strip().partition(" ")
    word = _BASE_FORM.get(first.lower().rstrip(","))
    if not word or rest and not first.endswith(",") and not _AFTER.match(rest):
        return name
    return word + ("," if first.endswith(",") else "") + (f" {rest}" if rest else "")


HOLIDAY_KINDS = frozenset({"muzeum", "dom-kultury", "biblioteka", "szkola"})


def holiday_note(e: Event, venue: Venue | None = None) -> bool:
    """An exhibition at a museum, gallery, culture centre, library or school (HOLIDAY_KINDS): a drawn venue by its
    name and address or marked so (venues.py), any other place by its kind. On holidays (Wigilia, Sylwester, 1 and
    11 November…) such a place may be closed, and "Kiedy" says so on the days the visitor looks (holidayNote() in
    kalendarz.html; only for several days, as the page decides). Not a church: a living nativity scene is the holiday."""
    if "wystawy" not in e.categories:
        return False
    if venue:
        return venue.institution or kind_of(venue.name, venue.address) in HOLIDAY_KINDS
    return place(e)[2] in HOLIDAY_KINDS
