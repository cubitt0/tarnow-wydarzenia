"""Tarnów venues with their own illustration (web/miejsca/<key>.svg, drawn in design/ikony-miejsc).

An event belongs to a venue when, in Tarnów, its location names the venue ("Kino Millenium (CSM)") or gives
the venue's street with the exact house number ("ul. Westerplatte 8 a" - the building, not the street:
Traugutta 1 is CSM, 3B the Arena, 5A another hall; Wałowa 25 is MCA, 26 a club across the street).
Coordinates alone count only for standalone buildings outside the old town, and only when the location
does not give another address. A matched event takes the venue's coordinates (sources geocode some
addresses to the town centre).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from unidecode import unidecode

from .models import Event


@dataclass(frozen=True)
class Venue:
    key: str
    name: str
    short: str
    address: str
    lat: float
    lon: float
    names: str = ""                          # regex on the normalised location text
    streets: tuple[tuple[str, str], ...] = ()  # (street, number with letter), normalised: ("westerplatte", "8a")
    not_names: str = ""                      # a location that also says this is another building
    near_m: int = 0                          # match by coordinates alone within this distance (0: never)
    credit: str = ""                         # the photo the drawing follows (shown on the venue's page)
    big: bool = False                        # a large hall or stage: its events are big ones (size.py)
    small_rooms: str = ""                    # ...except in these rooms of the building (regex, normalised)
    institution: bool = False                # a museum, gallery or culture house its name does not show (places.HOLIDAY_KINDS)


VENUES: tuple[Venue, ...] = (
    # "Rynek" named first wins over the address after it: merged copies and Facebook give the square another
    # street ("Rynek, Wałowa 16" - the Arteka gallery's; "tarnowski Rynek, ul. Staszica 3") or repeat it ("Tarnów
    # Rynek, Rynek"). Not a house number: "Rynek 9" is a house on the square (same_street sends it on).
    Venue("rynek", "Rynek – Ratusz", "Rynek", "Rynek 1, Tarnów", 50.01246, 20.98836,
          names=r"^(na )?(tarnow )?(tarnowski\w* )?ryn(ek|ku)( tarnow| w tarnowie)*($| (?!\d))|\bratusz\b", streets=(("rynek", "1"),), credit="Kacper Szymański, Wikimedia Commons, CC BY-SA 4.0"),
    Venue("teatr", "Teatr im. Ludwika Solskiego", "Teatr", "ul. Mickiewicza 4, Tarnów", 50.01581, 20.98735,
          names=r"\bteatr\b.*\bsolskiego\b", streets=(("mickiewicza", "4"),), near_m=30, credit="Wikimedia Commons, CC BY-SA 4.0"),
    Venue("csm", "Centrum Sztuki Mościce", "CSM", "ul. Traugutta 1, Tarnów", 50.00941, 20.92585,
          names=r"centrum sztuki moscice|\bcsm\b|kino millenium|\bfilia nr 8\b", streets=(("traugutta", "1"),), near_m=60, credit="Przemysław Sroka, Wikimedia Commons, CC0",
          big=True, small_rooms=r"kino millen+ium|\bfilia\b|bibliotek|\bmbp\b|kameraln|galeri|foyer|\bhol\b"),
    Venue("arena", "Arena Jaskółka", "Arena Jaskółka", "ul. Traugutta 3B, Tarnów", 50.00907, 20.92941,
          names=r"jaskolk", streets=(("traugutta", "3b"),), near_m=50, credit="Arena Tarnów, Wikimedia Commons, CC BY-SA 4.0", big=True),
    Venue("akademia", "Akademia Tarnowska", "Akademia Tarnowska", "ul. Mickiewicza 8, Tarnów", 50.01682, 20.99064,
          names=r"akademi[aie]j? tarnowsk", streets=(("mickiewicza", "8"),), near_m=40, credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0"),
    Venue("kino-marzenie", "Kino Marzenie", "Kino Marzenie", "ul. Staszica 4, Tarnów", 50.01180, 20.98335,
          names=r"kino marzenie", streets=(("staszica", "4"),), credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 3.0"),
    Venue("gemini-park", "Gemini Park", "Gemini Park", "ul. Nowodąbrowska 127, Tarnów", 50.03025, 21.00238,
          names=r"gemini park|\bhelios\b", streets=(("nowodabrowska", "127"),), near_m=90, credit="Gemini park, Wikimedia Commons, CC BY-SA 4.0"),
    Venue("tarnovia", "Galeria Tarnovia – Multikino", "Multikino", "ul. Krakowska 149, Tarnów", 50.00085, 20.95737,
          # Hotel Tarnovia (ul. Kościuszki 10) is another building: its salsa nights are not at the mall.
          names=r"tarnovia|multikino", not_names=r"\bhotel|kosciuszki", streets=(("krakowska", "149"),), near_m=90,
          credit="KGGucwa, Wikimedia Commons, CC BY-SA 3.0"),
    Venue("amfiteatr", "Amfiteatr Letni", "Amfiteatr", "ul. Kopernika, Tarnów", 50.01338, 20.98502,
          names=r"\bamfiteatr", credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0", big=True),
    Venue("katedra", "Bazylika katedralna", "Katedra", "pl. Katedralny, Tarnów", 50.01306, 20.98714,
          names=r"\bkatedra\b|bazylika katedraln", not_names=r"muzeum", credit="Marcin Konsek i Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0"),
    Venue("dworzec", "Galeria „Panorama” – Dworzec PKP", "Dworzec / Panorama", "pl. Dworcowy 4, Tarnów", 50.00567, 20.97426,
          names=r"galeria .?panorama|dworzec (pkp|kolejowy)", streets=(("dworcowy", "4"),), near_m=40, credit="Kacper Szymański, Wikimedia Commons, CC BY-SA 4.0", institution=True),
    Venue("zsm", "Sala koncertowa ZSM", "ZSM", "ul. Lippóczy'ego 4, Tarnów", 50.02385, 20.98406,
          names=r"szkol muzycznych|sala koncertowa zsm", streets=(("lippoczyego", "4"),), near_m=40, credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0"),
    Venue("odk-westerplatte", "Dom Kultury Westerplatte", "DK Westerplatte", "ul. Westerplatte 8a, Tarnów", 50.02734, 21.00868,
          names=r"dom kultury westerplatte|dom\.?ku westerplatte|\bfilia nr 17\b",
          streets=(("westerplatte", "8a"),), near_m=40),
    Venue("bwa", "BWA – Pałacyk Strzelecki", "BWA", "ul. Słowackiego 1, Tarnów", 50.01821, 20.98404,
          names=r"\bbwa\b|palacyk(u|iem)? strzeleck", streets=(("slowackiego", "1"),), credit="Aparat.tarnowski, Wikimedia Commons, CC BY-SA 4.0", institution=True),
    Venue("muzeum-etnograficzne", "Muzeum Etnograficzne", "Muzeum Etnograficzne", "ul. Krakowska 10, Tarnów", 50.01084, 20.98329,
          names=r"muzeum etnograficzne", streets=(("krakowska", "10"),), credit="Michał Bulsa, Wikimedia Commons, CC0", institution=True),
    Venue("palac-mlodziezy", "Pałac Młodzieży", "Pałac Młodzieży", "ul. Piłsudskiego 24, Tarnów", 50.01723, 20.98624,
          names=r"palac(u)? mlodziezy", not_names=r"\bhal[ia]\b|gumniska", streets=(("pilsudskiego", "24"),), institution=True),
    Venue("mca", "MCA – Multimedialne Centrum Artystyczne", "MCA", "ul. Wałowa 25, Tarnów", 50.01381, 20.98784,
          names=r"multimedialne centrum artystyczne|\bmca\b", streets=(("walowa", "25"),), credit="Jamnik z Tarnowa, Wikimedia Commons, CC BY-SA 4.0", institution=True),
    # Oddział Muzeum Okręgowego w dawnej wartowni koszar; pod tym samym 27A jest też gabinet weterynaryjny.
    Venue("rcep", "Regionalne Centrum Edukacji o Pamięci", "Centrum Edukacji o Pamięci", "ul. Mościckiego 27A, Tarnów", 50.01209, 20.97437,
          names=r"centrum edukacji o pamieci|\brcep\b", not_names=r"weteryn|zwierzat", streets=(("moscickiego", "27a"),), institution=True),
    # Dawny gmach Kasy Oszczędności: sala na piętrze od Wałowej; pod tym samym 10 jest Centrum Przedsiębiorczości.
    Venue("sala-lustrzana", "Sala Lustrzana", "Sala Lustrzana", "ul. Wałowa 10, Tarnów", 50.01322, 20.98600,
          names=r"\bsala lustrzan|\bsali lustrzanej\b", streets=(("walowa", "10"),), credit="Kacper Szymański, Wikimedia Commons, CC BY-SA 4.0"),
    # Neogotycka willa, dawniej Pałac Ślubów (USC); obok, pod 28, hala Pałacu Młodzieży.
    Venue("centrum-dialogu", "Tarnowskie Centrum Dialogu", "Centrum Dialogu", "ul. Gumniska 30, Tarnów", 50.00849, 21.00139,
          names=r"centrum dialogu|palac(u)? slubow", streets=(("gumniska", "30"),), credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0"),
    # Park z Mauzoleum gen. Bema (rysunek); „Pałacyk Strzelecki” to BWA (wyżej), „Bema 20” to galeria na ul. Bema.
    Venue("park-strzelecki", "Park Strzelecki", "Park Strzelecki", "Park Strzelecki, Tarnów", 50.02079, 20.98638,
          names=r"\bpark(u|iem)? strzeleck|\bogrod(zie|u)? strzeleck|mauzoleum\b.{0,30}\bbema\b",
          credit="Kacper Szymański, Wikimedia Commons, CC BY-SA 4.0"),
    # Oddział Muzeum Ziemi Tarnowskiej (dawniej Muzeum Okręgowe) w kamienicach Rynek 20 i 21; siedziba muzeum
    # (Rynek 3) i Galeria „Panorama” to inne budynki.
    Venue("muzeum-historii", "Muzeum Historii Tarnowa i Regionu", "Muzeum Historii Tarnowa", "Rynek 20–21, Tarnów", 50.01291, 20.98840,
          names=r"muzeum historii tarnowa", streets=(("rynek", "20"), ("rynek", "21")),
          credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0", institution=True),
    # Siedziba Muzeum Ziemi Tarnowskiej (dawniej Muzeum Okręgowe): żółta kamienica z podcieniami i napisem MUZEUM.
    # Sama nazwa muzeum nie wystarcza (to też Ratusz, Muzeum Etnograficzne, RCEP, Galeria „Panorama”…): tylko
    # „siedziba” albo adres Rynek 3.
    Venue("muzeum-ziemi", "Muzeum Ziemi Tarnowskiej – siedziba", "Muzeum Ziemi Tarnowskiej", "Rynek 3, Tarnów", 50.01244, 20.98761,
          names=r"\bsiedzib\w* muzeum\b|\bmuzeum (ziemi tarnowskiej|okregowe\w*)( w tarnowie)? siedzib",
          streets=(("rynek", "3"),), credit="Kacper Szymański, Wikimedia Commons, CC BY-SA 4.0", institution=True),
    # Park z pałacem Sanguszków w Gumniskach (rysunek: pałac); inny „pałac Sanguszków” bywa w mieście – stąd not_names.
    Venue("park-sanguszkow", "Park Sanguszków", "Park Sanguszków", "ul. Sanguszków 28, Tarnów", 50.00528, 21.00699,
          names=r"\bpark(u|iem)? sanguszk|\bpalac(u|em)? sanguszk", not_names=r"sobieskiego|starostw",
          streets=(("sanguszkow", "28"),), credit="Januszk57, Wikimedia Commons, CC BY-SA 4.0"),
    # "Hala widowiskowo-sportowa Pałacu Młodzieży", "Hala Gumniska", "hala Pałacu Młodzieży, ul. Gumniska 28" (też
    # „Gumińska 28”); duża sala – poza filią biblioteki w tym budynku. Rysunek wg zdjęcia z fotopolska.eu (bez wolnej licencji).
    Venue("hala-palacu-mlodziezy", "Hala Widowiskowo-Sportowa Pałacu Młodzieży", "Hala Pałacu Młodzieży", "ul. Gumniska 28, Tarnów",
          50.00876, 21.00050, names=r"\bhal\w*\b.{0,40}\b(palac\w* mlodziezy|gumnisk)",
          streets=(("gumniska", "28"), ("guminska", "28")),
          big=True, small_rooms=r"\bfilia\b|bibliotek|\bmbp\b"),
    # Wieża ciśnień na os. Jasna (zbiornik toroidalny, zabytek); niedostępna, ale bywa tłem wydarzeń i spacerów.
    Venue("bania", "Bania – wieża ciśnień", "Bania", "os. Jasna, Tarnów", 50.02475, 21.00668,
          names=r"\b(tarnowsk\w* )?bani[aei]?\b", credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0"),
    # Staw Kantoria i Przystań Kantoria (rysunek: taras kawiarni, boisko, leżaki – wg zdjęcia bez wolnej licencji); Hotel Kantoria (Piłsudskiego 28A)
    # to inny budynek.
    Venue("kantoria", "Przystań Kantoria", "Kantoria", "Przystań Kantoria, ul. Piłsudskiego, Tarnów", 50.02441, 20.98946,
          names=r"\bkantori", not_names=r"\bhotel"),
    # Ogród społeczny na podwórku przy Krętej 10 (róg Bramy Pilzneńskiej i Żydowskiej), prowadzony przez Tęczowy
    # Tarnów; pod tym samym adresem Tarnowskie Centrum Równości. Rysunek wg zdjęć stowarzyszenia (bez wolnej licencji).
    Venue("ogrod-jednego-drzewa", "Ogród Jednego Drzewa", "Ogród Jednego Drzewa", "ul. Kręta 10, Tarnów", 50.01283, 20.99018,
          names=r"\bogrod\w* jednego drzewa", streets=(("kreta", "10"), ("kretej", "10"))),
    # Bima – ocalała część Starej Synagogi (XVI w.) na placu Żydowskim; inne synagogi (np. „Chaduschim”, Krakowska 4)
    # to inne miejsca, stąd tylko „Bima”, „Stara Synagoga” i sam plac.
    Venue("bima", "Bima Starej Synagogi", "Bima", "Plac Żydowski (ul. Żydowska), Tarnów", 50.01331, 20.98967,
          names=r"\bbim(a|y|ie|e|ah)\b|\bstar(a|ej|ą) synagog|\bplac(u|em)? zydowsk|skwer(ze)? starej synagogi",
          credit="Marcin Konsek, Wikimedia Commons, CC BY-SA 4.0"),
    # Dom Książków (1977, proj. Wojciech Pietrzyk) – modernistyczna willa, otwierana na Dni Dziedzictwa; kupuje ją NID.
    Venue("dom-ksiazkow", "Dom Książków – modernistyczna willa", "Dom Książków", "ul. Chopina 16, Tarnów", 50.01406, 20.97949,
          names=r"\b(dom(u|em)?|will\w*) ksiazkow\b|\bksiazkow\w*\b.{0,3}\bwill", streets=(("chopina", "16"),),
          credit="Andrzej Otrębski, Wikimedia Commons, CC BY-SA 4.0"),
    # Siedziba Tarnowskiego Centrum Kultury, najstarsza kamienica przy Rynku: Galeria TCK, Piwnice TCK, kawiarnia
    # Leliwa. TCK prowadzi też Kino Marzenie i DK Westerplatte (wyżej, więc ich adresy wygrywają), dlatego sama nazwa
    # TCK liczy się tylko bez innego adresu; galeria i piwnice TCK – zawsze.
    Venue("galeria-tck", "Galeria TCK – Tarnowskie Centrum Kultury", "Galeria TCK", "Rynek 5, Tarnów", 50.01215, 20.98768,
          names=r"\b(galeri\w*|piwnic\w*) (tck|tarnowskiego centrum kultury)\b|^(tarnow )?(tck|tarnowskie centrum kultury)( tarnow)?$",
          streets=(("rynek", "5"),), credit="Aktron, Wikimedia Commons, CC BY-SA 3.0", institution=True),
    # Klub w ceglanej piwnicy (rysunek: tunel do sceny, wg zdjęć wnętrza bez wolnej licencji). „Pub Przepraszam” przy
    # Rynku 17 to inny lokal; pod Krakowską 2 jest też bank.
    Venue("piwnica-przepraszam", "Piwnica „Przepraszam”", "Piwnica „Przepraszam”", "ul. Krakowska 2, Tarnów", 50.01151, 20.98464,
          names=r"\bpiwnic\w* (studenck\w* )?przepraszam|\bklub\w* przepraszam", not_names=r"\bbank|millennium",
          streets=(("krakowska", "2"),)),
)
BY_KEY = {v.key: v for v in VENUES}

_ZNAK = Path(__file__).parent / "web" / "miejsca" / "znak"


def watermark(key: str) -> str:
    """Path of the drawing used small and grey (calendar cards, map pins): a scene drawn edge to edge (Kantoria,
    Ogród Jednego Drzewa) has a version without its background in miejsca/znak/; any other venue its own drawing."""
    return f"miejsca/znak/{key}.svg" if (_ZNAK / f"{key}.svg").exists() else f"miejsca/{key}.svg"


@dataclass(frozen=True)
class BigPlace:
    """A large hall, arena or open-air stage with no drawing (size.py). Matched like a Venue: a name on the
    normalised location text, or the exact street and house number."""
    name: str
    names: str = ""
    streets: tuple[tuple[str, str], ...] = ()
    not_names: str = ""
    tarnow: bool = False  # only in Tarnów (the address exists elsewhere too)


BIG_PLACES: tuple[BigPlace, ...] = (
    BigPlace("Stadion Miejski w Tarnowie (Unia Tarnów)", streets=(("zbylitowska", "3"),), tarnow=True),
    # The kind of building, anywhere: a town's sports arena (Mielec), an amphitheatre, a stadium.
    BigPlace("hala widowiskowo-sportowa", names=r"\bhal\w* (widowiskowo sportow|sportowo widowiskow)"),
    BigPlace("amfiteatr", names=r"\bamfiteatr"),
    BigPlace("stadion", names=r"\bstadion", not_names=r"\b(lks|luks|gks|uks|szkoln\w*)\b"),
)

# "ul.", "ulica Romualda", "al.", "pl." ... before a street; a house number with an optional letter ("8 a", "3B").
_PREFIX = re.compile(r"\b(ul|ulica|al|aleja|aleje|os|osiedle|pl|plac)\b\.?\s*")
_ADDR = re.compile(r"([a-z][a-z]+)\s*(\d{1,4})\s?([a-z])?\b(?![./]\d)")


def norm(text: str | None) -> str:
    t = unidecode(text or "").lower().replace("’", "'").replace("`", "'").replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9./ ]+", " ", t).split())


def addresses(text: str) -> set[tuple[str, str]]:
    """(street, number+letter) pairs in a normalised location: "westerplatte 8 a" -> ("westerplatte", "8a")."""
    t = _PREFIX.sub(" ", text)
    return {(street, num + (letter or "")) for street, num, letter in _ADDR.findall(t)}


def _place_text(ev: Event) -> str:
    """Normalised name + address; an address that only repeats the name ("Rynek", "Rynek") counts once, so
    anchored names like the Rynek's still match."""
    name, addr = norm(ev.location_name), norm(ev.address)
    return " ".join(p for p in (name, addr if addr != name else "") if p)


def _in_tarnow(ev: Event, text: str) -> bool:
    town = norm(ev.town)
    return town == "tarnow" or (not town and "tarnow" in text)


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111.2
    dx = (lon2 - lon1) * 111.2 * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


# A church is never one of the drawn buildings: with a drawn one's address, the address is wrong ("Kościół … Królowej
# Polski, ul. Traugutta 1" was shown as CSM, 29.12.2026).
_CHURCH = re.compile(r"^(kosciol|bazylika|katedra|sanktuarium|parafia|kaplica)\b")


def match_venue(ev: Event) -> Venue | None:
    text = _place_text(ev)
    if not _in_tarnow(ev, text):
        return None
    found = addresses(text)
    church = bool(_CHURCH.search(norm(ev.location_name)))
    for v in VENUES:
        if v.not_names and re.search(v.not_names, text):
            continue
        if v.names and re.search(v.names, text):
            # A name with another building's number on the same street ("Pałacu..., Gumniska 28") is not this one.
            same_street = {a for a in found if any(a[0] == s for s, _ in v.streets)}
            if not same_street or same_street & set(v.streets):
                return v
        if set(v.streets) & found and not church:
            return v
    # Coordinates alone: only when the location names no street at all ("Tarnów, ul. Wałowa" geocoded to the
    # station is the street, not the station).
    if ev.lat is None or ev.lon is None or found or _PREFIX.search(text):
        return None
    near = [(v, _km(ev.lat, ev.lon, v.lat, v.lon) * 1000) for v in VENUES if v.near_m]
    v, dist = min(near, key=lambda x: x[1])
    return v if dist <= v.near_m else None


def is_big_venue(ev: Event) -> bool:
    """A large hall, arena or stage: a drawn venue marked big (CSM except its cinema and small rooms, Arena
    Jaskółka, the Amfiteatr), or one of BIG_PLACES. Needs ev.venue set (assign_venues)."""
    text = _place_text(ev)
    v = BY_KEY.get(ev.venue or "")
    if v:
        return v.big and not (v.small_rooms and re.search(v.small_rooms, text))
    found = addresses(text)
    for p in BIG_PLACES:
        if (p.tarnow and not _in_tarnow(ev, text)) or (p.not_names and re.search(p.not_names, text)):
            continue
        if (p.names and re.search(p.names, text)) or set(p.streets) & found:
            return True
    return False


def assign_venues(events: list[Event]) -> int:
    """Set ev.venue (and the venue's coordinates) for events at a drawn venue. Returns how many matched."""
    n = 0
    for ev in events:
        v = match_venue(ev)
        ev.venue = v.key if v else None
        if v:
            ev.lat, ev.lon = v.lat, v.lon
            n += 1
    return n
