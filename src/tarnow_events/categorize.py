from __future__ import annotations

import re

from unidecode import unidecode

from .models import CATEGORIES, Event

# Checked in order; an event can land in several (a children's concert is muzyka + dzieci).
# Patterns match word *prefixes* on the diacritic-stripped, lowercased title + description;
# a trailing space means the word must end there ("rock " is rock, not "Rocky").
RULES: list[tuple[str, list[str]]] = [
    ("kino", ["kino", "seans", "film", "projekcj", "dkf", "pokaz filmu", "premiera filmu", "cinemarzenie", "pokaz specjalny"]),
    # Forms of "mecz", not "męczący" ("Kabaret Skeczów Męczących"): no bare "mecz" prefix.
    ("sport", ["mecz ", "meczu", "mecze ", "meczow", "meczem", "meczach", "meczami", "turniej", "bieg ", "biegi", "biegu ", "biegow", "biegacz", "maraton", "polmaraton", "zawody", "zuzel", "speedway", "handball", "superliga", "pilka reczna", "futsal", "liga mezczyzn", "liga kobiet",
               "liga", "rajd", "parkrun", "siatkow", "pilka", "pilkars", "koszykow", "triathlon", "nordic",
               "boks", "bokser", "boxing", "kickbox", "mma ", "gole piesci", "freak fight",
               # "Bobowa Biega dla Gabrysia – Sztafeta Dobra"; recreation: yoga, fitness, sauna evenings.
               "biega ", "sztafet", "joga", "jogi ", "yoga", "fitness", "zumba", "saun"]),
    # Forms of "wystawa", not of "wystawić" (a play is "wystawiany"): no bare "wystaw" prefix.
    ("wystawy", ["wystawa", "wystawy", "wystawie ", "wystawe ", "wystaw ", "wystawow", "wystawach", "wystawami", "wystawom",
                 "wystawienn", "wernisaz", "ekspozycj", "finisaz", "malarstw"]),
    ("teatr", ["spektakl", "teatr", "kabaret", "stand-up", "standup", "stand up", "monodram", "musical",
               "operetk", "balet", "przedstawieni",
               # A comedian's evening rarely says "stand-up": "wieczór komediowy", "mistrz roastów"; plays: "komedia".
               "komedi", "roast", "comedy", "farsa", "farsy", "farsie", "burlesk", "ballet", "komik",
               # A comedian's tour is "nowy program" ("Igor Kwiatkowski zaprasza na swój nowy program „Introwertyk”");
               # every one of 13 texts that said so was stand-up or cabaret (9.12.2026).
               "nowy program", "nowego program", "nowym program"]),
    ("koncerty", ["koncert", "recital", "jazz", "rock ", "rockow", "orkiestr", "filharmon", "chor ", "choru ",
                "chorow", "opera ", "opery ", "operow", "symfoni", "kwartet", "trio ", "big band", "unplugged",
                "hip-hop", "hip hop", "metal ", "metalow", "blues", "tribute", "punk ", "punkow", "muzyka z film", "muzyki z film", "muzyka filmow", "muzyki filmow", "orkiestra", "koled", "piosenk", "muzyczn", "gala operow",
                "szant", "muzyki elektroniczn", "muzyka elektroniczn", "tour ",
                # Not a bare "zespol": "Zespół Szkół", "zespół biblioteki" are no band.
                "zespol muzyczn", "zespolu muzyczn", "zespol ludow", "zespolu ludow", "zespol regionaln",
                "zespolu regionaln", "zespol piesni", "zespolu piesni", "kapel"]),
    ("dzieci", ["dla dzieci", "dzieci", "rodzinn", "rodzink", "dla rodzin", "rodzinami", "bajk", "ferie", "przedszkol",
                "malucha", "maluchow", "familijn",
                "mikolaj ", "mikolaja", "mikolajem", "mikolajowi", "mikolajki", "mikolajek"]),
    ("festiwale", ["festiwal", "jarmark", "piknik", "dni miasta", "dni gminy", "kiermasz", "targi", "festyn",
                   "swieto ", "dozynk", "fiesta", "parada", "pchli targ", "targ staroci", "gielda winyl", "gielda plyt",
                   "gielda staroci", "gielda kolekcj", "miasteczko bozonarodzeniow", "miasteczko swiateczn"]),
    ("imprezy", ["impreza", "party", "taneczn", "quiz", "karaoke", " dj", "disco", "potancowk", "andrzejki", "sylwester ",
                 "sylwestra", "sylwestrze", "bal sylwestr", "zabawa sylwestr", "noc sylwestr", "bal karnawal",
                 "zabawa karnawal", "kizomb", "salsa ", "bachat", "open mic", "dancing", "koncert zyczen"]),
    ("spotkania", ["warsztat", "wyklad", "spacer", "zwiedzani", "oprowadzani", "spotkanie autorskie", "prelekcj", "szkoleni", "konferencj", "kurs ", "kursy ", "kursu ",
                  "webinar", "spotkanie", "debat", "seminari", "dyskusyjny klub", "promocja ksiazk", "promocji ksiazk",
                  "promocja tomik", "promocji tomik", "premiera ksiazk", "premiere ksiazk"]),
    ("uroczystosci", ["msza", "nabozenstw", "uroczystosc", "rocznic", "patriotyczn", "apel pamieci", "swieto niepodleglosci", "rekolekcj", "odpust", "modlitw", "rozaniec"]),
]

# A holiday's adjective says when, not what: "Sylwestrowy Bieg" is a run, "Koncert Sylwestrowy" a concert,
# "Mikołajkowy Turniej Szachowy" chess. They count only when the text names nothing else ("Mikołajkowa Fabryka
# Elfów" is for children). The nouns ("Sylwester na Rynku", "Mikołajki", "spotkanie z Mikołajem") are in RULES.
WEAK: list[tuple[str, list[str]]] = [
    ("imprezy", ["sylwestrow", "andrzejkow"]),
    ("dzieci", ["mikolajkow"]),
    # A comedian's text, when it names nothing else; a concert or a film "z humorem" is still a concert or a film.
    ("teatr", ["humor", "zart", "smiech", "smiesz"]),
]

# Trips and pilgrimages that leave from here (PTTK's "Sabat na Babiej Górze", a parish's walk to Odporyszów): their own
# category, off on the calendar until switched on, and the only one such an event has (an event shows when any of its
# categories is on). Read from the title alone: a description's "wycieczka" (a school trip mentioned at a concert)
# would hide the event. "rajd" alone is also a car rally (sport).
TRIPS = "wycieczki"
TRIP_TITLE = re.compile(
    r"(?:^|\W)(wycieczk|pielgrzymk|rajd (piesz|gorsk|rowerow|turystyczn|pttk|kolarsk)|zlaz |zlazu |zlazie |wedrowk"
    r"|pa\W*gory dla seniora|kulig (z |do |w biesz)|wyjazd (do|na|w|z) |trekking|rowerem do |wyprawa (do|na) )"
)


# Courses one signs up for and completes in days, weeks or months (a driving licence, hairdressing, a dance course
# for couples, swimming lessons, a first-aid KPP; user, 13.12.2026), not years of school and not one evening's
# workshop (that stays "spotkania"). Off on the calendar until switched on, like trips, and only this category: a
# swimming course is not a game to watch in "Sport". From sources that list nothing else (default
# `category: kursy`), else from a title naming a course: "Kursy pływackie", "Kurs nauczyciela jogi", and since
# 18.12.2026 a training ("Szkolenie RODO dla bibliotekarzy", "Szkolenie logopedyczne"): who it is for is said
# beside it (audience.py), and trainings for one trade no longer crowd the main calendar.
COURSES = "kursy"
COURSE_TITLE = re.compile(r"(?:^|\W)(kurs|kursy|kursu|kursow|kursie|kursach|kursami|nauka plywania|nauki plywania"
                          r"|szkolenie|szkolenia|szkolen|szkoleniu|szkoleniowe|szkoleniowy"
                          r"|szkola rodzenia|szkoly rodzenia|katechez\w* przedmalzensk|nauka jazdy|nauki jazdy)(?!\w)")


# Contests one enters before a deadline (user, 21.12.2026): a giveaway on a Page or on the radio ("Wygraj bilety",
# "do wygrania choinka"), a photo, drawing or Christmas-decorations contest. Off on the calendar until switched on, and
# only this category; shown from the day it is announced to its last day of entries. Only contests for people from
# here: one for all of Poland or the whole voivodeship is dropped (OUT_OF_AREA). A contest one goes to (auditions, a
# final, a gala, the prize-giving, an exhibition of the entries) is an event in its own category (CONTEST_ATTEND).
# From the title alone only words that leave no doubt, and only for something that runs a whole day or longer: "Konkurs
# plastyczny" at 12:00 during a picnic is a children's game there. The AI tells the rest ("konkurs na szopkę").
CONTESTS = "konkursy"
# "Wygraj bilety na koncert": a giveaway whatever it is for. "rozdanie" alone is also "rozdanie nagród".
GIVEAWAY = re.compile(r"(?:^|\W)(wygraj\w*|wygrac|do wygrania|rozdajemy|giveaway)(?!\w)")
CONTEST_KIND = re.compile(
    r"(?:^|\W)(konkurs\w* (fotograficzn|plastyczn|literack|na facebooku|na fb|na instagramie|z nagrodami"
    r"|na (najpiekniej|najladniej|najlepsz|najciekawsz|najoryginalniejsz))"
    r"|(fotograficzn|plastyczn|literack|swiateczn|mikolajkow|andrzejkow|walentynkow)\w* konkurs)"
)
CONTEST_ATTEND = re.compile(
    r"(?:^|\W)(przesluchani|eliminacj|final|gala|galowy|wreczeni|rozstrzygnieci|rozdanie nagrod|wynik|laureat"
    r"|koncert|wernisaz|wystaw|turniej|zawody|mecz|bieg)"
)
OUT_OF_AREA = re.compile(r"(?:^|\W)(ogolnopolsk|miedzynarodow|miedzyszkoln\w* ogolnopolsk|wojewodzk|malopolsk"
                         r"|podkarpack|krajow|swiatow|europejsk)")
# A city's grants for organisations and a competition for a post: no contest for residents, no event.
NOT_A_CONTEST = re.compile(r"(?:^|\W)(konkurs\w* ofert|konkurs\w* na (stanowisk|dyrektor|kandydat|wolne stanowisk)"
                           r"|naborow\w* konkurs|konkurs\w* grantow|zapytani\w* ofertow)")


def is_contest_title(title: str) -> bool:
    t = " " + unidecode(title).lower() + " "
    if NOT_A_CONTEST.search(t):
        return False
    return bool(GIVEAWAY.search(t)) or (bool(CONTEST_KIND.search(t)) and not CONTEST_ATTEND.search(t))


def contest_to_attend(title: str) -> bool:
    """A contest's auditions, final, gala or prize-giving: an event one goes to, not a contest to enter."""
    t = " " + unidecode(title).lower() + " "
    return bool(CONTEST_ATTEND.search(t)) and not GIVEAWAY.search(t)


def contest_final(title: str) -> bool:
    """A contest's final, gala, prize-giving or show of the entries named as such ("Wielkie rozdawanie choinek i finał
    konkursu 'Moja Rodzina – Mój Skarb'"): an event of its own kind with "konkursy" after it (user, 21.12.2026)."""
    t = " " + unidecode(title).lower() + " "
    return "konkurs" in t and contest_to_attend(title)


def is_contest(ev) -> bool:
    """A contest one enters: "konkursy" first. After another category it marks a contest's final (contest_final)."""
    return ev.categories[:1] == [CONTESTS]


def contest_out_of_area(title: str) -> bool:
    """A contest for all of Poland, Małopolska or Podkarpacie, not for people from here (user, 21.12.2026)."""
    return bool(OUT_OF_AREA.search(" " + unidecode(title).lower()))


def exclusive(cats: list[str]) -> list[str]:
    """A contest is only a contest (see CONTESTS), a trip only a trip (TRIPS), a course only a course (COURSES).
    "konkursy" after another category is a contest's final (contest_final): it stays there, second."""
    if cats[:1] == [CONTESTS]:
        return [CONTESTS]
    for only in (TRIPS, COURSES):
        if only in cats:
            return [only] + ([CONTESTS] if CONTESTS in cats else [])
    return cats


def is_trip_title(title: str) -> bool:
    return bool(TRIP_TITLE.search(" " + unidecode(title).lower() + " "))


def is_course_title(title: str) -> bool:
    return bool(COURSE_TITLE.search(" " + unidecode(title).lower() + " "))



def _kw(k: str) -> str:
    return r"(?:^|\W)" + re.escape(k.strip()) + (r"(?!\w)" if k.endswith(" ") else "")


_COMPILED = [(cat, re.compile("|".join(_kw(k) for k in kws))) for cat, kws in RULES]
_WEAK = [(cat, re.compile("|".join(_kw(k) for k in kws))) for cat, kws in WEAK]

# Pairs that keywords alone get wrong: a film whose title sounds musical ("Orkiestra", "Jestem Rocky")
# or a concert of film music ("Koncert Muzyki Filmowej"). When an event lands in both categories of a pair,
# phrases in its title + description decide: the first rule that matches sets what it keeps. Without a
# match it keeps what the source said (a cinema says kino, a concert hall koncerty), else `default`.
PAIRS: list[tuple[tuple[str, str], list[tuple[str, tuple[str, ...]]], tuple[str, ...]]] = [
    (("kino", "koncerty"), [
        (r"muzyk\w* (z )?film|filmow\w* muzyk|soundtrack|koncert muzyki", ("koncerty",)),  # film music, played live
        (r"koncert|recital|retransmisj|transmisj|na zywo|live\b", ("kino", "koncerty")),   # concert film, live in a cinema
    ], ("kino",)),
    (("kino", "teatr"), [
        (r"retransmisj|transmisj|na zywo|live\b|national theatre|met opera|bolszoj|balet|spektakl", ("kino", "teatr")),
    ], ("kino",)),
]
_PAIRS = [(pair, [(re.compile(r"(?:^|\W)(?:" + rx + ")"), keep) for rx, keep in rules], default) for pair, rules, default in PAIRS]


def resolve_pairs(cats: list[str], text: str, trusted: set[str]) -> list[str]:
    """trusted: categories the source itself gave (not guessed from keywords)."""
    t = " " + unidecode(text).lower() + " "
    for pair, rules, default in _PAIRS:
        if not set(pair) <= set(cats):
            continue
        keep = next((k for rx, k in rules if rx.search(t)), None)
        if keep is None:
            said = [c for c in pair if c in trusted]
            keep = tuple(said) if len(said) == 1 else default
        cats = [c for c in cats if c not in pair or c in keep]
    return cats


# Not events, whatever the source says: shop promotions, incidents, outages. (Council sessions are events since
# 18.12.2026: the calendar shows them, with who they are for, audience.py.)
JUNK = re.compile(
    r"(?:^|\W)(wybory do|black ?week|black ?friday|rabat(?!k)|wyprzedaz(?!\w* (garazow|z bagaznik))"
    # A shop's promotion, not a book's ("Promocja tomiku", "promocja najnowszej książki" are author evenings).
    r"|promocj(?!\w* (\w+ )?(ksiazk|tomik|plyt|album|publikacj|powiesci|zbior|wierszy|monografi|reportaz|antologi))"
    r"|voucher|bon\w* podarunkow|kart\w* podarunkow"
    r"|-\d{2}%|wylaczeni[ae] pradu|przerwa w dostawie|zamkniecie drogi|utrudnieni|wypadek(?! przy pracy)|potracon|uderzyl"
    # "na śnieg" (get ready for snow), not "na śniegu" (a sleigh ride on the snow)
    r"|przed sadem|dyzur|przetarg|nabor|rekrutacj|godziny otwarcia|na snieg(?!u)"
    # Campaigns that run for months: something to hear about, not an event to attend. Collections with their days
    # are events (owner, 21.12.2026: a bottle collection for a sick girl, a clothing drive); one with no day is
    # left out by the date checks anyway.
    r"|kampani\w* (edukacyjn|informacyjn|spoleczn)"
    # A pool's or a rink's timetable for the holidays, an online consultation (21.12.2026). A free home survey on set
    # days and a school's phone collection for a charity are events (owner, 21.12.2026).
    r"|(basen|lodowisk|slizgawk|plywaln|aquapark)\w*\W.{0,40}harmonogram|harmonogram\w*\W.{0,40}(basen|lodowisk|slizgawk|plywaln|aquapark)"
    r"|konsultacj\w* (spoleczn|online))"
)
# A junk word that also names a show ("Dyżur Świętego Mikołaja", "Nabór do chóru – przesłuchania", "Godziny otwarcia
# szopki"): the title's kind of event wins, as a course's does (COURSE_TITLE). Not a voucher or a sale's price.
SOFT_JUNK = ("dyzur", "nabor", "rekrutacj", "godziny otwarcia", "utrudnieni", "wypadek", "promocj", "wyprzedaz", "rabat")
EVENT_TITLE = re.compile(r"(?:^|\W)(koncert(y|u|em)?\b|spektakl|komedi|przedstawieni|warsztat|kulig|przesluchani"
                         r"|przeglad|szopk|mikolaj|festyn|zabaw)")


# The holiday itself, as a town's or parish's calendar lists it ("Wigilia Bożego Narodzenia", "Boże Narodzenie
# drugi dzień"): a day, not an event. "Wigilia na Rynku" and "Orszak Trzech Króli" are events.
HOLIDAY = re.compile(
    r"^\W*(wigilia bozego narodzenia|swiet[ao] bozego narodzenia|boze narodzenie( (pierwszy|drugi) dzien)?"
    r"|(pierwszy|drugi) dzien (swiat|bozego narodzenia|wielkanocy)|nowy rok|(swieto )?trzech kroli)\W*$"
)


# A calendar's marker of the night itself, its name and the years alone, given no place: "Sylwester 2026/2027" on a
# municipality's calendar of holidays (21.12.2026). With a place it is a party: a wedding house's "Sylwester 2026/2027".
HOLIDAY_MARKER = re.compile(r"^\W*sylwester\s+\d{4}\s*(/\s*\d{2,4})?\W*$")


def is_holiday_marker(title: str, placed: bool) -> bool:
    return not placed and bool(HOLIDAY_MARKER.search(unidecode(title).lower()))


def is_junk(title: str) -> bool:
    t = unidecode(title).lower()
    if NOT_A_CONTEST.search(" " + t + " "):  # "Otwarty konkurs ofert", "Konkurs na stanowisko dyrektora"
        return True
    if COURSE_TITLE.search(" " + t + " "):  # "Rekrutacja na kurs fryzjerski", "Nabór do grupy – kurs tańca"
        return False
    if is_contest_title(title):  # "Wygraj voucher do restauracji", "Rozdajemy bony na zakupy"
        return False
    show = EVENT_TITLE.search(" " + t)
    if any(not (show and m.group(1).startswith(SOFT_JUNK)) for m in JUNK.finditer(" " + t)):
        return True
    return bool(HOLIDAY.search(t))


def _found(text: str, rules) -> list[str]:
    """Categories in the order the text names them: "Koncert Wiedeński „Operetki Czar!”" is a concert first."""
    t = " " + unidecode(text).lower() + " "
    hits = [(m.start(), i, cat) for i, (cat, rx) in enumerate(rules) if (m := rx.search(t))]
    return [cat for _, _, cat in sorted(hits)]


def detect(text: str) -> list[str]:
    return _found(text, _COMPILED) or _found(text, _WEAK)


def strong(text: str) -> list[str]:
    """Categories the text names outright (RULES, not WEAK)."""
    return _found(text, _COMPILED)


# Older cache entries and source category slugs → our calendar slugs.
ALIASES = {
    "muzyka": "koncerty", "koncert": "koncerty", "film": "kino", "edukacja": "spotkania", "religia": "uroczystosci",
    # The Events Calendar slugs used by it.tarnow.pl / kultura.tarnow.pl
    "wystawy_wernisaze": "wystawy", "spotkania": "spotkania", "warsztaty": "spotkania",
    "spacery-i-zwiedzanie": "spotkania", "kiermasze-i-jarmarki": "festiwale", "festiwale": "festiwale",
    "imprezy_plenerowe": "festiwale", "teatr_wybrane_spektakle": "teatr", "kabarety_stand_upy": "teatr",
    "kino_wybrane_projekcje": "kino", "uroczystosci-patriotyczne": "uroczystosci", "imprezy-taneczne": "imprezy",
    "sport": "sport", "dla-dzieci": "dzieci", "dzieci": "dzieci",
}


def normalize(cat: str | None) -> str | None:
    if not cat:
        return None
    cat = ALIASES.get(cat, cat)
    return cat if cat in CATEGORIES else None


# What the title names outright outranks what an aggregator or the AI guessed (a Christmas fair the AI called
# "imprezy", an exhibition's tour a concert hall's site files under concerts): a category the title does not
# name is dropped when it is one the title's category rules out.
OUTRANKS: dict[str, set[str]] = {
    "festiwale": {"imprezy", "spotkania", "wystawy"},       # "Jarmark", "Kiermasz", "Pchli targ"
    "sport": {"imprezy", "kino"},                           # "Sylwestrowy Bieg", "Wieczory saunowe" ("seans saunowy")
    "koncerty": {"imprezy", "wystawy", "spotkania"},        # "Koncert Sylwestrowy", "Kolędowanie z Grupą STOLAT"
    "teatr": {"imprezy", "wystawy"},                        # (koncerty: see STAGE_WORD below)
    "wystawy": {"teatr", "koncerty", "kino", "imprezy"},
    "spotkania": {"koncerty", "imprezy", "wystawy"},        # "Zwiedzanie Dworu", "Warsztaty", "Debata"
    "kino": {"imprezy"},
    "dzieci": {"imprezy", "uroczystosci"},                  # "Listy do Świętego Mikołaja"
}

# Blood drives and screenings are worth knowing about, but they are no meeting or show.
HEALTH = re.compile(r"(?:^|\W)(krwiodaw|oddaj\w* krew|dawc\w* krwi|zbiork\w* krwi|mammobus|mammograf"
                    r"|badani\w* (profilaktyczn|przesiewow|bezplatn)|szczepieni)")
# A town's Christmas Eve on its square (soup, stalls, carols): an outdoor gathering, like a fair.
SQUARE_EVE = re.compile(r"(?:^|\W)wigili[aie](?!\w)")
SQUARE = re.compile(r"(?:^|\W)(rynek|rynku|plac\w*)(?!\w)")
# A sale of art that runs for weeks in a gallery is an exhibition one can buy from.
ART = re.compile(r"(?:^|\W)(galeri|sztuk|artyst|tworc|prac )")
CONCERT_WORD = re.compile(r"(?:^|\W)(koncert|recital)")
STAGE_WORD = re.compile(r"(?:^|\W)(spektakl|musical|kabaret|balet|stand.?up|przedstawieni)")
CLUB = "imprezy"
# What a cinema's screening can be: a film, or a concert or a play shown on the screen (PAIRS).
SCREEN = {"kino", "koncerty", "teatr"}
# Grown-ups only: "Studenckie Mikołajki" at Alfa Club ("wstęp od 18. roku życia") is no children's Mikołajki.
ADULTS = re.compile(r"(?:^|\W)(18\s?\+|(od|powyzej|ukonczon\w*) 18\.? ?(roku|lat|r\b)|pelnolet|studenck|studentow"
                    r"|dla doroslych)")
KIDS_SAID = re.compile(r"(?:^|\W)(dla dzieci|dzieci|rodzin|malucha|maluchow|przedszkol)")
# Grown-ups come along: a children's event is a meeting too only then (user, 18.12.2026: a library's "Ale zima" for a
# kindergarten group was "dzieci" and "spotkania", the library's default).
GROWNUPS = re.compile(r"(?:^|\W)(rodzic\w*|rodzin\w*|opiekun\w*|mam[aye]|mamami|tat[aye]|tatami|dorosl\w*)(?!\w)")


def _head(text: str | None, n: int = 400) -> str:
    """The start of a description, cut between words: "przybywają święto|wać" is not "święto"."""
    text = text or ""
    return text if len(text) <= n else text[:n].rsplit(None, 1)[0]


def _days(ev: Event) -> int:
    if not ev.end:
        return 1
    return (ev.end.astimezone(ev.start.tzinfo).date() - ev.start.date()).days + 1


def refine(cats: list[str], ev: Event) -> list[str]:
    """Drop what the title rules out; the few kinds of event that are only one thing."""
    title = " " + unidecode(ev.title).lower() + " "
    if HEALTH.search(title):
        return ["inne"]
    if COURSES in cats or CONTESTS in cats:  # exclusive() keeps only it: a dance course's "imprezy" are no matter
        return cats
    place = unidecode(" ".join(p for p in (ev.location_name, ev.address) if p)).lower()
    if SQUARE_EVE.search(title) and (SQUARE.search(title) or SQUARE.search(place) or "festiwale" in cats):
        return ["festiwale"]
    if "kino" in cats and not ev.in_main:
        # A film's title says what it is about, not what one goes to: "Warsztat Świętego Mikołaja" was for children too
        # and "Modlitwa za umierających" a church service (owner, 28.12.2026: a screening is only kino).
        return [c for c in cats if c in SCREEN]
    named = strong(ev.title)
    out = [c for c in cats if c in named or not any(c in OUTRANKS.get(n, ()) for n in named)]
    head = f"{title} {unidecode(_head(ev.description)).lower()}"
    if "dzieci" in out and not KIDS_SAID.search(title) and ADULTS.search(head):
        out = [c for c in out if c != "dzieci"]
    if "dzieci" in out and "spotkania" in out and not GROWNUPS.search(head):
        out = [c for c in out if c != "spotkania"]
    # "Koncert Wiedeński „Operetki Czar!”" at a theatre, the theatre's choir's carol concert: a concert, not a play.
    if "koncerty" in out and CONCERT_WORD.search(title) and not STAGE_WORD.search(title):
        out = [c for c in out if c != "teatr"]
    # "Jezioro łabędzie – spektakl baletowy" is a play whatever a ticket shop says; "operetkowe szlagiery" may be a
    # concert, so "operetka" alone does not rule koncerty out.
    if "teatr" in out and STAGE_WORD.search(title) and "koncerty" not in named:
        out = [c for c in out if c != "koncerty"]
    # A party only when nothing better is known, or the title says so (a source's "imprezy" for a fair or a stand-up).
    if CLUB in out and CLUB not in named and any(c not in (CLUB, "inne") for c in out):
        out = [c for c in out if c != CLUB]
    days = _days(ev)
    if "wystawy" in out and days >= 7:  # an exhibition open for weeks, whatever its opening night had
        return ["wystawy"]
    if "festiwale" in out and days >= 14 and (ART.search(title) or ART.search(" " + place)):
        return ["wystawy"]
    return out or ["inne"]


# A training that also takes people who only come to listen and watch: a riding clinic's "Słuchacz 2 dni – 500 zł",
# "Zapraszamy również obserwatorów".
LISTENERS = re.compile(r"\bsluchacz\w*[^\n\d]{0,20}(?:\d{1,2} dni?\b[^\n\d]{0,10})?\d{2,4} ?zl|\d ?zl[ /–-]{0,4}sluchacz"
                       r"|\b(?:zapraszamy|rowniez|takze|jak i|w charakterze|dla)[ *]+(?:sluchaczy|obserwator\w*)")


def takes_listeners(ev: Event) -> bool:
    return bool(LISTENERS.search(unidecode(ev.description or "").lower()))


def _from_text(ev: Event) -> list[str]:
    """What the start of the description says the event is, when nothing else does. A "meeting" whose text calls it a
    course or a training is one: "Stylizacja paznokci od podstaw" was under Spotkania. Not one that takes listeners
    (LISTENERS): anybody may go and watch, and Kursy are off on the calendar at first (user, 1.1.2027)."""
    head = _head(ev.description)
    found = detect(head)[:1]
    course = found == ["spotkania"] and is_course_title(head) and not takes_listeners(ev)
    return [COURSES] if course else found


def categorize(ev: Event, source_default: str, from_source: bool,
               venue: str | None = None, club: bool = False, kids: bool = False, only: bool = False) -> None:
    """Title wins over description: 'Koncert dla dzieci' is muzyka first, dzieci second.
    venue: the kind of place a Facebook Page is (its events' category when nothing else says);
    club: the Page is a club, and every event there is a club night ("imprezy") whatever its title;
    kids: the Page is a children's place (a playroom), and every event there is for children too, after what its
    title says: a Christmas concert there is koncerty and dzieci (user, 18.12.2026).
    only: every event of the source has its category and no other, whatever the title says (only_category)."""
    if only:
        ev.categories, ev.contest = [source_default], None
        return
    title_cats = detect(ev.title)
    if is_contest_title(ev.title) and (ev.all_day or _days(ev) > 1):  # "Wygraj wycieczkę" is a contest
        title_cats.insert(0, CONTESTS)
    elif is_trip_title(ev.title):
        title_cats.insert(0, TRIPS)
    elif is_course_title(ev.title) and not takes_listeners(ev):
        title_cats.insert(0, COURSES)
    cats: list[str] = []
    if from_source:  # the source (or the AI) already classified it
        cats += [n for c in ev.categories if (n := normalize(c)) and n != "inne"]
    trusted = set(cats)
    # The text only when neither the title nor the source says what it is: a match's "spotkanie" is a game,
    # not a meeting.
    cats += title_cats or ([] if cats else _from_text(ev))
    if source_default and source_default != "inne":
        cats.append(source_default)
        trusted.add(source_default)
    if venue and not cats:
        cats.append(venue)
        trusted.add(venue)
    cats.append("inne")
    seen: list[str] = []
    for c in cats:
        if c not in seen:
            seen.append(c)
    seen = resolve_pairs(seen, f"{ev.title} {_head(ev.description)}", trusted)
    # Keep "inne" only when nothing else matched.
    # The AI's "konkursy" for a contest one goes to: its final, auditions or gala stay events of their own kind.
    # One that says how to enter is still one to enter: "Konkurs: Podwójny bilet na koncert Golec uOrkiestra" (a
    # giveaway of tickets, "like, share, comment") lost "konkursy" to its "koncert" (21.12.2026).
    entering = bool(ev.contest and (ev.contest.get("task") or ev.contest.get("how")))
    # A final keeps its own kind and gets "konkursy" second (user, 21.12.2026: the radio's Christmas-tree giveaway and
    # the final of "Moja Rodzina – Mój Skarb" in its courtyard was festiwale alone).
    final = not entering and ((CONTESTS in seen and contest_to_attend(ev.title)) or contest_final(ev.title))
    if final:
        seen = [c for c in seen if c != CONTESTS] or ["inne"]
    elif CONTESTS in seen:  # a contest to enter, whatever the source called it first
        seen = [CONTESTS]
    seen = refine([c for c in seen if c != "inne"] or ["inne"], ev)
    only = {TRIPS, COURSES, CONTESTS}
    if club and not only & set(seen):
        seen = [CLUB] + [c for c in seen if c not in (CLUB, "inne")]
    if kids and not only & set(seen) and "dzieci" not in seen:
        seen = [c for c in seen if c != "inne"] + ["dzieci"]
    ev.categories = exclusive(seen) + ([CONTESTS] if final and CONTESTS not in exclusive(seen) else [])


def recategorize_unknown(ev: Event) -> None:
    """An event left in "inne" whose full description arrived later (its own page, the AI's text)."""
    if ev.categories[:1] == ["inne"] and ev.description:  # a final's "konkursy" after it stays (contest_final)
        found = _from_text(ev)
        if found:
            ev.categories = refine(found, ev) + ev.categories[1:]
