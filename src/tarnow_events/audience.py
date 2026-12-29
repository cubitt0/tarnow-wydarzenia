"""Who an event is for ("Dla kogo"): read from its texts by the AI, shown as one line on the event's page and sheet.

An event for one class, a club's members or a council session is listed like any other; what its organiser says
about who it is for goes in `Event.audience`:

    {"a": access, "g": [[group key, the organiser's words], …], "dla": "…", "age": "18+", "q": "a short quote"}

access: "wszyscy" (the text says anyone is welcome), "z-mysla" (aimed at a group, anyone may come), "tylko" (only
people of the group: an age, women, a booked school group) or "zamkniete" (one group set in advance: a class, a
club, invited guests). The page never says "zamknięte": both strict levels read "Tylko dla szkół"; the data keeps
them apart for whoever wants to filter. Groups are keys from GROUPS (for grouping and, later, recommendations) with
the organiser's own words beside them; a group not on the list keeps a key of its own and its "dla …" phrase from
the text: nothing is folded into "inne".

One request reads ~25 events (the sources' models, an allowance of its own: TE_AI_AUD_DAILY_LIMIT); answers are kept
by the event's texts, so an unchanged event is never asked again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime

from unidecode import unidecode

from .ai import Gemini
from .models import TZ, Event

log = logging.getLogger(__name__)

# key -> (the group's name, Material Symbols icon, its form after "dla"). Grown from the audit of every source
# (18.12.2026): 333 events for a group, 91 names for the groups, these 32 cover them.
GROUPS: dict[str, tuple[str, str, str]] = {
    "dzieci": ("dzieci", "child_care", "dzieci"),
    "maluchy": ("maluchy", "stroller", "maluchów"),
    "przedszkola": ("przedszkola", "toys", "przedszkoli"),
    "szkoly": ("szkoły i uczniowie", "school", "szkół"),
    "studenci": ("studenci", "school", "studentów"),
    "mlodziez": ("młodzież", "skateboarding", "młodzieży"),
    "rodziny": ("rodziny", "family_restroom", "rodzin"),
    "rodzice": ("rodzice", "escalator_warning", "rodziców"),
    "dorosli": ("dorośli", "person", "dorosłych"),
    "seniorzy": ("seniorzy", "elderly", "seniorów"),
    "kobiety": ("kobiety", "woman", "kobiet"),
    "mezczyzni": ("mężczyźni", "man", "mężczyzn"),
    "pary": ("pary", "favorite", "par"),
    "narzeczeni": ("narzeczeni", "diamond", "narzeczonych"),
    "single": ("single", "person_heart", "singli"),
    "poczatkujacy": ("początkujący", "school", "początkujących"),
    "specjalisci": ("specjaliści i branża", "work", "specjalistów"),
    "mieszkancy": ("mieszkańcy", "home_pin", "mieszkańców"),
    "czlonkowie": ("członkowie", "card_membership", "członków"),
    "grupy-zorganizowane": ("grupy zorganizowane", "groups", "grup zorganizowanych"),
    "niepelnosprawni": ("osoby z niepełnosprawnością", "accessible", "osób z niepełnosprawnością"),
    "radni": ("radni i samorząd", "account_balance", "radnych"),
    "mundurowi": ("służby i strażacy", "local_fire_department", "służb i strażaków"),
    "zawodnicy": ("zawodnicy i drużyny", "sports", "zawodników"),
    "uczestnicy-programu": ("uczestnicy programu", "assignment_ind", "uczestników programu"),
    "laureaci": ("laureaci konkursu", "emoji_events", "laureatów"),
    "zaproszeni": ("zaproszeni goście", "mail", "zaproszonych gości"),
    "potrzebujacy": ("osoby samotne i potrzebujące", "volunteer_activism", "osób samotnych i potrzebujących"),
    "podopieczni": ("podopieczni placówek", "local_hospital", "podopiecznych"),
    "wierni": ("wierni i wspólnoty", "church", "wiernych"),
    "duchowni": ("duchowni i alumni", "church", "duchownych"),
    "krwiodawcy": ("krwiodawcy", "bloodtype", "krwiodawców"),
    # Only an age limit ("spektakl dla widzów od 10 lat"): everyone that old, adults too. Shown "Od 10 lat".
    "wiek": ("od określonego wieku", "cake", "widzów w tym wieku"),
}
# Names the AI gives instead of the list's keys.
ALIASES = {"uczniowie": "szkoly", "szkola": "szkoly", "klasy": "szkoly", "przedszkolaki": "przedszkola",
           "mieszkancy-gminy": "mieszkancy", "mieszkancy-miasta": "mieszkancy", "mieszkancy-powiatu": "mieszkancy",
           "dorosli-18": "dorosli", "pelnoletni": "dorosli", "emeryci": "seniorzy", "branza": "specjalisci",
           "przedsiebiorcy": "specjalisci", "nauczyciele": "specjalisci", "samorzadowcy": "radni", "straz": "mundurowi",
           "strazacy": "mundurowi", "alumni": "duchowni", "klerycy": "duchowni", "grupy": "grupy-zorganizowane"}
ACCESS = ("wszyscy", "z-mysla", "tylko", "zamkniete")

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "access": {"type": "string", "enum": ["brak", *ACCESS]},
                    "groups": {"type": "array", "items": {
                        "type": "object",
                        "properties": {"key": {"type": "string"}, "label": {"type": "string"}},
                        "required": ["key", "label"]}},
                    "dla": {"type": "string", "nullable": True},
                    "age": {"type": "string", "nullable": True},
                    "quote": {"type": "string", "nullable": True},
                },
                "required": ["id", "access", "groups"],
            },
        }
    },
    "required": ["items"],
}

PROMPT = """Kalendarz wydarzeń Tarnowa pokazuje przy wydarzeniu, dla kogo jest, ale TYLKO wtedy, gdy organizator
mówi to wprost. Dla każdego wydarzenia niżej ustal pole access:
- "brak": tekst nie mówi, dla kogo jest wydarzenie. Tak jest w większości wydarzeń. Kategoria, tytuł ("Bajkowe
  przedpołudnie"), miejsce albo domysł to za mało. To też "brak":
  - zwykłe zaproszenie publiczności: "zapraszamy wszystkich chętnych", "zapraszamy mieszkańców gminy i gości",
    "czekamy na Dębiczan", "dla całych rodzin" na jarmarku, festynie, koncercie albo w sylwestra,
  - miłośnicy, fani, pasjonaci czegoś ("dla miłośników kizomby", "dla fanów jazzu"): to zainteresowanie, nie grupa,
  - wykonawcy, zawodnicy i uczestnicy konkursu, przeglądu, turnieju albo zawodów (kategorie kobiet i mężczyzn,
    juniorzy, soliści, zespoły, szkoły zgłaszające uczniów): mówią, kto występuje, nie kto może przyjść oglądać,
  - jedna atrakcja większego wydarzenia (Mikołaj z prezentami dla dzieci na jarmarku, kącik dla dzieci): grupę
    podaj tylko wtedy, gdy całe wydarzenie jest dla niej,
  - bilety ulgowe dla seniorów, zapisy, limit miejsc, "w każdym wieku".
- "wszyscy": tekst podkreśla, że każdy jest mile widziany ("otwarte dla wszystkich, niezależnie od wieku").
- "z-mysla": całe wydarzenie jest skierowane do grupy, choć przyjść może każdy ("zajęcia dla seniorów", "spektakl
  dla dzieci od 5 lat", "konsultacje dla mieszkańców gminy w sprawie programu", "szkolenie dla logopedów"). Sesje rad i komisji są jawne: "z-mysla", grupa
  mieszkancy ("mieszkańcy gminy X, obrady jawne").
- "tylko": przyjść mogą tylko osoby z grupy ("tylko dla pełnoletnich", "18+", "tylko panie", "wyłącznie dla osób bez
  pary", "warsztaty dla grup przedszkolnych po rezerwacji", "dla narzeczonych").
- Sama granica wieku bez innej grupy ("spektakl dla widzów powyżej 10 roku życia", "od 16 lat"): grupa "wiek"
  (label np. "widzowie od 10 lat") i age ("10+"); nie "dzieci" ani "mlodziez", bo dorośli też mogą przyjść.
  Wiek 18+ ("tylko dla pełnoletnich") to grupa "dorosli".
- "zamkniete": jedna, z góry ustalona grupa: konkretna klasa, przedszkole, szkoła, klub i jego członkowie, pacjenci
  oddziału, zaproszeni goście ("zajęcia dla dzieci z Przedszkola nr 3", "spotkanie członków Koła Emerytów").

groups (gdy access nie jest "brak" ani "wszyscy"): grupy, do których wydarzenie jest skierowane, najważniejsza
pierwsza. key: jeden z kluczy: {keys}. Gdy żaden nie pasuje, nowy klucz z małych liter bez polskich znaków
(np. "wlasciciele-koni"), nigdy "inne". label: słowa organizatora, krótko, w mianowniku ("dzieci z Przedszkola
Publicznego nr 3 w Tarnowie", "mieszkańcy gminy Ryglice", "widzowie pełnoletni").
dla: pierwsza grupa po słowie "dla", w dopełniaczu, jak w tekście ("dla właścicieli młodych koni"), bez "dla".
age: wiek, jeśli tekst go podaje: "18+", "5–10", "60+", "0–12 mies."; rocznik ("rocznik 2012") to nie wiek;
inaczej null.
quote: najkrótszy fragment tekstu, który mówi, dla kogo jest wydarzenie, dosłownie, do 120 znaków; przy "brak" null.
Pole id przepisz dokładnie.

Wydarzenia:
{events}"""

BATCH = 25
TEXT_CHARS = 1400
# A long text's end too: ticket shops close with the rules of entry ("18+ występ tylko dla widzów pełnoletnich" at
# character 1290 of a stand-up's text was past the cut, 18.12.2026).
TAIL_CHARS = 800
VERSION = hashlib.sha256((PROMPT + json.dumps(SCHEMA, sort_keys=True)).encode()).hexdigest()[:8]


def _texts(e: Event) -> str:
    """What the sources say about the event, as fetched (before describe.py rewrites the description)."""
    texts = list(dict.fromkeys(t for _, _, t in e.source_texts if t)) or [e.description or ""]
    text = "\n".join(texts)
    if len(text) <= TEXT_CHARS + TAIL_CHARS:
        return text
    return text[:TEXT_CHARS] + "\n[…]\n" + text[-TAIL_CHARS:]  # the start says what it is, the end who may come


# A contest one enters (categorize.CONTESTS): who may take part is who it is for ("Konkurs dla przedszkolaków,
# uczniów, rodzin i seniorów"), where the prompt's rule for a contest's performers says "brak" (it is about one to
# watch). Said beside that event alone, not in PROMPT: a new PROMPT would ask again about every event (21.12.2026).
CONTEST = "konkursy"
CONTEST_NOTE = ("Rodzaj: konkurs, do którego się zgłasza (nie wydarzenie do oglądania). Tu access i groups mówią, "
                "KTO MOŻE WZIĄĆ UDZIAŁ, a zasada o wykonawcach i uczestnikach konkursu tego wydarzenia nie dotyczy: "
                "„konkurs dla przedszkolaków, uczniów, rodzin i seniorów” → z-mysla, grupy przedszkola, szkoly, "
                "rodziny, seniorzy; „tylko dla mieszkańców Bochni” → tylko, mieszkancy; konkurs bez warunków → brak.")


def _key(e: Event) -> str:
    contest = "|konkurs" if CONTEST in e.categories else ""  # its own answer, not the one from before the note
    return hashlib.sha256(f"{VERSION}{contest}|{e.title}|{_texts(e)}".encode()).hexdigest()[:20]


def _key_head_only(e: Event) -> str:
    """The key of answers given before 18.12.2026's TAIL_CHARS: the first TEXT_CHARS only."""
    texts = list(dict.fromkeys(t for _, _, t in e.source_texts if t)) or [e.description or ""]
    return hashlib.sha256(f"{VERSION}|{e.title}|{chr(10).join(texts)[:TEXT_CHARS]}".encode()).hexdigest()[:20]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", unidecode(text or "").lower()).strip("-")[:40]


def normalize(item: dict) -> dict:
    """The AI's answer as Event.audience; {} when the text says nothing about who the event is for."""
    access = item.get("access")
    if access not in ACCESS:
        return {}
    groups = []
    for g in item.get("groups") or []:
        label = re.sub(r"\s+", " ", str(g.get("label") or "")).strip(" .,;")[:140]
        key = slug(str(g.get("key") or ""))
        key = ALIASES.get(key, key)
        if not key or key == "inne":
            key = slug(label)
        if key and label and [key, label] not in groups:
            groups.append([key, label])
    if access != "wszyscy" and not groups:
        return {}
    out = {"a": access, "g": groups}
    for field in ("dla", "age", "quote"):
        if (v := re.sub(r"\s+", " ", str(item.get(field) or "")).strip()) and v.lower() not in ("null", "brak"):
            out["q" if field == "quote" else field] = v[:160]
    if out.get("dla", "").lower().startswith("dla "):
        out["dla"] = out["dla"][4:]
    return out


# Not a group: whoever reads it, or whoever comes. A sauna's "JESTEŚ TUTAJ DLA SIEBIE" stood as the group its New
# Year's Eve is for, a parish ball "również dla Ciebie" as one for adults, a play as for "publiczność teatralna" (29.12.2026).
_ANYONE = {"widzowie", "widz", "publicznosc", "zainteresowani", "chetni", "wszyscy", "kazdy", "goscie", "uczestnicy",
           "milosnicy", "fani", "pasjonaci"}
_READER = re.compile(r"\b(?:siebie|ciebie|was|wasz\w*|tobie|ty)\b")
_READER_ONLY = re.compile(r"(?:.*\bdla\s+)?(?:siebie|ciebie|was|kazdego|kazdy|wszystkich|wszyscy)(?:\s+(?:chetnych|chetni|zainteresowanych|zainteresowani|gosci))?")


def _is_group(key: str, label: str) -> bool:
    said = " ".join(re.findall(r"\w+", unidecode(label).lower()))
    if _READER_ONLY.fullmatch(said):
        return False
    return key in GROUPS or not (key in _ANYONE or _READER.search(said))


def named_groups(aud: dict | None) -> dict | None:
    """The answer with its real groups only; None when none is left: the text names no group. Answers kept from
    earlier builds pass through it too."""
    if not aud or not aud.get("g"):
        return aud or None
    groups = [g for g in aud["g"] if _is_group(*g)]
    if groups == aud["g"]:
        return aud
    if not groups:
        return None
    return {k: v for k, v in aud.items() if k != "dla" or groups[0] == aud["g"][0]} | {"g": groups}


def _cache_path(ai: Gemini):
    return ai.cache_dir / "audience.json"


def tag_audiences(events: list[Event], ai: Gemini, now: datetime | None = None) -> dict:
    """Event.audience for every event of the main calendar (cinema showtimes are left out), from the cache or the
    AI, soonest events first. An event under way or over gets its cached answer only, never a new request (as its
    description: describe.py), so the day's allowance goes to events to come (20.12.2026).
    Returns the build's stats: audiences_new (asked now), audiences_waiting (for a later build), audiences."""
    now = now or datetime.now(TZ)
    path = _cache_path(ai)
    try:
        cache: dict[str, dict] = json.loads(path.read_text())
    except (OSError, ValueError):
        cache = {}
    todo: list[tuple[str, Event]] = []
    for e in sorted(events, key=lambda e: e.start):
        if not e.in_main:
            continue
        k = _key(e)
        if k in cache:
            e.audience = named_groups(cache[k])
        else:
            # Read before a long text's end was sent too (TAIL_CHARS): that answer stands in until this one comes.
            e.audience = named_groups(cache.get(_key_head_only(e)))
            if e.over_at >= now:
                todo.append((k, e))
    asked = 0
    keys = list(dict.fromkeys(k for k, _ in todo))  # a series' days with the same texts: one answer
    by_key: dict[str, list[Event]] = {}
    for k, e in todo:
        by_key.setdefault(k, []).append(e)
    keys_list = "; ".join(f"{k} ({v[0]})" for k, v in GROUPS.items())
    for i in range(0, len(keys), BATCH):
        batch = keys[i:i + BATCH]
        if not ai.enabled or not ai.aud_budget_left():
            break
        blocks = []
        for n, k in enumerate(batch):
            e = by_key[k][0]
            place = ", ".join(p for p in (e.location_name, e.town) if p)
            note = f"{CONTEST_NOTE}\n" if CONTEST in e.categories else ""
            blocks.append(f"### id: {n}\nTytuł: {e.title}\nMiejsce: {place}\n{note}{_texts(e)}")
        result = ai.classify(PROMPT.replace("{keys}", keys_list).replace("{events}", "\n\n".join(blocks)), SCHEMA)
        if result is None:
            break
        answered = {str(r.get("id", "")).strip(): r for r in result.get("items") or []}
        for n, k in enumerate(batch):
            if (r := answered.get(str(n))) is None:
                continue  # left out of the answer: asked again next time
            cache[k] = normalize(r)
            for e in by_key[k]:
                e.audience = named_groups(cache[k])
            asked += 1
    if asked:
        path.write_text(json.dumps(cache, ensure_ascii=False))
    waiting = len(keys) - asked
    if waiting:
        log.info("audiences: %d events wait for a later build (allowance %d/day)", waiting, ai.aud_daily_limit)
    return {"audiences_new": asked, "audiences_waiting": waiting,
            "audiences": sum(1 for e in events if e.audience)}


# ---- how the page shows it (seo.py, the calendar's sheet: the same words from calendar.json) -----------------------

# "18+", "5–10", "0–12 mies.", "60 +": an age of up to two digits.
AGE = re.compile(r"\d{1,2}\s*(\+|[–-]\s*\d{1,2})?(\s*(lat|lata|mies\.?|miesięcy))?\s*\+?")


def _gen(aud: dict) -> str:
    key, label = aud["g"][0]
    if key in GROUPS:
        return GROUPS[key][2]
    return aud.get("dla") or label


def display(aud: dict | None) -> dict | None:
    """The line "Dla kogo" as both pages draw it: t the tag ("Tylko dla szkół"), l the organiser's words without what
    the tag says, i the icon, y the age, q the quote, c the groups' chips [name, icon, on the list], k the colour."""
    if not aud or aud.get("a") not in ACCESS:
        return None
    access, groups = aud["a"], aud.get("g") or []
    if access == "wszyscy" or not groups:
        return None  # "everyone welcome" is what every event says: kept in the data, not shown
    if aud.get("age") and not AGE.fullmatch(aud["age"]):
        aud = {**aud, "age": None}  # "2012" (a year of birth), "w każdym wieku"
    if groups[0][0] == "wiek" and not aud.get("age"):
        return None  # an age limit with no age: nothing to say
    gen = _gen(aud)
    tag = ("Tylko dla " if access in ("tylko", "zamkniete") else "Dla ") + gen
    if groups[0][0] == "wiek" and (n := re.match(r"\d+", aud.get("age") or "")):
        tag = f"Od {n[0]} lat"  # everyone that old: no group to name
        gen = groups[0][1]
    said = {gen.lower(), *(GROUPS[groups[0][0]][0].lower() for _ in [0] if groups[0][0] in GROUPS)}
    rest = [label for _, label in groups if label.lower() not in said]
    rest = [x for x in rest if not any(x.lower() in o.lower() and x != o for o in rest)]
    chips = []
    for key, label in groups:
        name = GROUPS[key][0] if key in GROUPS else re.sub(r"\s*\(.*", "", label)
        chip = [name, GROUPS.get(key, ("", "groups"))[1], key in GROUPS]
        if chip not in chips:
            chips.append(chip)
    return {"t": tag, "l": " · ".join(rest), "i": GROUPS.get(groups[0][0], ("", "groups"))[1], "y": aud.get("age"),
            "q": aud.get("q"), "c": chips, "k": "tylko" if access == "zamkniete" else access}


ICONS = sorted({v[1] for v in GROUPS.values()} | {"groups", "public", "expand_more"})
