"""Gemini-based extraction of events from unstructured text (HTML pages, posts, articles).

Every call is cached on disk by a hash of (prompt, input), so a page that did not change since
yesterday costs nothing. That is what keeps the daily run inside the free tier.
"""

from __future__ import annotations

import hashlib
import os
import json
import logging
import re
import threading
import time
from datetime import date

import httpx

from . import own
from .config import Settings
from .models import with_weekday

log = logging.getLogger(__name__)
_ODD = re.compile("[\u0370-\u03ff\u0590-\u1cff\u2e80-\ud7ff]")  # an open model slips a letter of another alphabet in now and then

BASE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

EVENT_SCHEMA = {
    "type": "object",
    "properties": {
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "start": {"type": "string", "description": "ISO 8601 local time, YYYY-MM-DDTHH:MM or YYYY-MM-DD if no time"},
                    "end": {"type": "string", "nullable": True},
                    "location_name": {"type": "string", "nullable": True},
                    "address": {"type": "string", "nullable": True},
                    "town": {"type": "string", "nullable": True},
                    "url": {"type": "string", "nullable": True, "description": "link to the event's own page if present in the text"},
                    "description": {"type": "string", "nullable": True},
                    "price": {"type": "string", "nullable": True},
                    "public_event": {"type": "boolean", "description": "true for every event someone attends, also one for a single "
                                     "group (a class, a club, invited guests); false for what is not an event"},
                    "category": {
                        "type": "string",
                        "description": "koncerty: koncerty i muzyka na żywo; teatr: spektakle, kabarety, stand-up; "
                                       "kino: seanse i projekcje filmów; wystawy: wystawy, wernisaże, muzea; "
                                       "sport: mecze, zawody, biegi, zajęcia ruchowe; dzieci: wydarzenia dla dzieci "
                                       "i rodzin; spotkania: spotkania autorskie, wykłady, warsztaty, zwiedzanie, "
                                       "spacery; imprezy: tylko imprezy taneczne, kluby, puby, karaoke, quizy, "
                                       "potańcówki, sylwester (NIE jarmarki, kiermasze, festyny ani koncerty); "
                                       "festiwale: festiwale, jarmarki, kiermasze, festyny, pikniki, targi, plenery; "
                                       "uroczystosci: msze, nabożeństwa, uroczystości religijne i patriotyczne; "
                                       "konkursy: konkurs, do którego się zgłasza albo wysyła coś do terminu "
                                       "(rozdanie biletów, \"wygraj\", konkurs fotograficzny, plastyczny, na "
                                       "dekoracje; NIE przesłuchania, finał ani gala, na które się przychodzi); "
                                       "inne: wszystko inne (np. akcje krwiodawstwa, badania)",
                        "enum": ["koncerty", "teatr", "kino", "wystawy", "sport", "dzieci", "spotkania",
                                 "imprezy", "festiwale", "uroczystosci", "konkursy", "inne"],
                    },
                    "konkurs": {
                        "type": "object", "nullable": True,
                        "description": "tylko przy category konkursy (inaczej null); tylko to, co tekst mówi",
                        "properties": {
                            "prize": {"type": "string", "description": "co do wygrania, krótko: 'Żywa choinka', "
                                      "'Podwójne zaproszenie na spektakl', '1000 zł', 'Nagrody rzeczowe'"},
                            "prize_detail": {"type": "string", "nullable": True,
                                             "description": "jedna linijka o nagrodzie: 'z dostawą do domu'"},
                            "places": {"type": "array", "nullable": True, "description": "nagrody za miejsca",
                                       "items": {"type": "object", "properties": {
                                           "place": {"type": "string", "description": "I, II, III, wyróżnienie"},
                                           "prize": {"type": "string"}}, "required": ["place", "prize"]}},
                            "dates": {"type": "array", "nullable": True,
                                      "description": "daty z tekstu: koniec zgłoszeń, przesłuchania, losowanie, "
                                                     "wyniki, gala, wręczenie nagród",
                                      "items": {"type": "object", "properties": {
                                          "date": {"type": "string", "description": "YYYY-MM-DD, YYYY-MM-DDTHH:MM "
                                                   "albo sam miesiąc YYYY-MM"},
                                          "what": {"type": "string", "description": "krótko: 'koniec zgłoszeń', "
                                                   "'przesłuchania', 'gala laureatów'"}}, "required": ["date", "what"]}},
                            "task": {"type": "string", "nullable": True,
                                     "description": "co trzeba zrobić albo przysłać, jednym zdaniem"},
                            "how": {"type": "array", "nullable": True, "description": "jak się zgłosić, krok po kroku",
                                    "items": {"type": "object", "properties": {
                                        "kind": {"type": "string", "enum": ["formularz", "email", "telefon", "sms",
                                                 "komentarz", "facebook", "instagram", "osobiscie", "antena",
                                                 "poczta", "strona", "inne"]},
                                        "text": {"type": "string", "description": "krótko; adres e-mail albo numer "
                                                 "telefonu dosłownie, gdy tekst go podaje"}}, "required": ["kind", "text"]}},
                            "rules_url": {"type": "string", "nullable": True, "description": "link do regulaminu"},
                            "value": {"type": "string", "nullable": True, "description": "łączna wartość nagród"},
                            "count": {"type": "string", "nullable": True, "description": "ile nagród: '6 nagród'"},
                            "winner": {"type": "string", "nullable": True, "description": "jak jest wybierany "
                                       "zwycięzca: 'ocena jury', 'losowanie', 'głosowanie', 'zabawy na antenie'"},
                            "categories": {"type": "string", "nullable": True, "description": "kategorie konkursu"},
                            "limit": {"type": "string", "nullable": True, "description": "limit zgłoszeń"},
                            "sponsor": {"type": "string", "nullable": True, "description": "fundator nagród"},
                        },
                        "required": ["prize"],
                    },
                },
                # "konkurs" required (null when no contest): left optional, the model often left a contest's prize out
                # (Tarnów Pełen Blasku came without it, 21.12.2026).
                "required": ["title", "start", "category", "public_event", "konkurs"],
            },
        }
    },
    "required": ["events"],
}

PROMPT = """Jesteś parserem wydarzeń dla publicznego kalendarza "co się dzieje w Tarnowie i okolicy".
Dzisiaj jest {today}. Z poniższego tekstu strony "{source}" ({url}) wypisz wydarzenia, na które
mieszkaniec może PRZYJŚĆ: koncerty, spektakle, kabarety, seanse, wystawy, mecze i zawody, biegi, warsztaty,
wykłady, spotkania autorskie, festiwale, jarmarki, pikniki, imprezy, potańcówki, quizy, zwiedzanie z przewodnikiem,
uroczystości otwarte dla publiczności.

Wypisz też wydarzenia dla jednej grupy albo zamknięte: zajęcia dla konkretnej klasy lub przedszkola, spotkania
klubu i jego członków, sesje rad i komisji, uroczystości dla zaproszonych, szkolenia dla jednej branży. Kalendarz
pokazuje je z dopiskiem, dla kogo są: public_event=true, a w description napisz wyraźnie, dla kogo jest wydarzenie
(słowami tekstu, np. "dla dzieci z Przedszkola nr 3", "dla członków klubu").

Wypisz też konkursy dla mieszkańców, do których można się zgłosić (category "konkursy"): rozdania biletów i nagród
("wygraj", "do wygrania"), konkursy fotograficzne, plastyczne, literackie, na najpiękniejsze dekoracje, szopkę,
stroik. start = dzień ogłoszenia konkursu albo początku zgłoszeń (gdy go nie znasz: dzień publikacji tekstu, a gdy
i tego nie znasz: {today}), end = ostatni dzień zgłoszeń (sama data). town: miejscowość organizatora. W description:
nagroda, kto może wziąć udział i jak się zgłosić. Pomiń konkurs ogólnopolski, wojewódzki, małopolski, podkarpacki
albo międzynarodowy (kalendarz pokazuje tylko konkursy dla ludzi z okolicy), konkurs, którego termin zgłoszeń
minął, i konkurs tylko dla uczniów jednej szkoły. Przesłuchania, finał, gala albo wręczenie nagród konkursu to
osobne wydarzenie, na które się przychodzi: wypisz je z jego własną datą i kategorią (np. koncerty), nie "konkursy".
Przy konkursie wypełnij też pole konkurs (nagroda, daty, jak się zgłosić, fakty): tylko to, co tekst mówi wprost.

NIE są wydarzeniami (pomiń je albo ustaw public_event=false):
- wypadki, kolizje, przestępstwa, rozprawy sądowe, interwencje służb, pogoda,
- wyłączenia prądu/wody, utrudnienia drogowe, remonty, przetargi, nabory, rekrutacje, otwarte konkursy ofert
  (dotacje dla organizacji), konkursy na stanowisko, wyniki konkursów,
- dyżury i godziny przyjęć urzędników, wewnętrzna organizacja (przyjazdy, wyjazdy, początek zajęć, sesja egzaminacyjna),
- promocje sklepów, wyprzedaże, black week, godziny otwarcia, oferty stałe,
- godziny otwarcia i harmonogramy pływalni, lodowisk, bibliotek, muzeów i urzędów, także na święta i ferie
  (wydarzeniem jest tylko nazwana impreza z własnym terminem, np. "Lododisco 29 grudnia, 18:00–21:00"),
- oferta dostępna codziennie albo przez cały sezon (zwiedzanie z audioprzewodnikiem, wstęp do muzeum, seanse w
  stałych godzinach) bez jednego konkretnego wydarzenia,
- usługi i zapisy dla mieszkańców bez dnia i miejsca: dopłaty, wnioski, ankiety i konsultacje społeczne online;
  wydarzeniem jest spotkanie, postój albo usługa z podanymi dniami i miejscem (np. mammobus 7 grudnia 9:00–17:00
  przy hali sportowej, bezpłatne pomiary termowizyjne domów od 21 stycznia do 22 marca ze zgłoszeniem w starostwie),
- zapisy drużyn albo uczestników do ligi, turnieju czy zajęć, gdy tekst nie podaje dnia i miejsca rozgrywek lub
  spotkania; wybory, imieniny, rocznice bez uroczystości,
- relacje z wydarzeń, które już się odbyły (przed {today}).

Zasady:
- Data wydarzenia musi wynikać z treści. Data publikacji artykułu NIE jest datą wydarzenia.
- Sam miesiąc albo część roku ("styczeń 2027", "w pierwszej połowie 2027 roku", "od stycznia", "wiosną") to NIE
  jest data: pomiń takie wydarzenie, nie wpisuj pierwszego dnia miesiąca.
- Jeśli rok nie jest podany, przyjmij najbliższą przyszłą datę.
- Wydarzenie wielodniowe: start = pierwszy dzień, end = ostatni dzień. Także gdy już trwa: targi "od 10 do 20
  grudnia" mają start = 10 grudnia, nawet jeśli dziś jest 13 grudnia (nie zamieniaj startu na dzisiejszą datę).
- Wielodniowe z godzinami na każdy dzień ("codziennie w godz. od 12 do 20"): start = pierwszy dzień z godziną
  otwarcia, end = ostatni dzień z godziną zamknięcia (np. start 2026-12-10T12:00, end 2026-12-22T20:00).
- Coś, co już trwa, a tekst podaje tylko koniec ("do 22 grudnia na rynku dostępna jest karuzela"): start = dzień
  publikacji tekstu (a gdy go nie znasz, {today}), end = ten ostatni dzień.
- Gdy tekst mówi, do kiedy coś będzie trwało albo czynne ("od Wigilii aż do 2 lutego", "wystawę można oglądać do
  6 stycznia"), end = ten dzień, także gdy start to inny dzień.
- Atrakcja wspomniana przy innym wydarzeniu (karuzela, lodowisko, wystawa przy jarmarku): osobne wydarzenie
  z JEJ datami i godzinami, z jej własnego zdania, nigdy z dat i godzin wydarzenia, przy którym ją wspomniano.
- Jeden tekst może zapowiadać kilka wydarzeń (np. kilka meczów, koncertów albo spotkań w różnych dniach lub
  miejscach): wypisz każde osobno, z jego własną datą, godziną i miejscem. Nie łącz ich w jedno wydarzenie
  na cały weekend albo tydzień.
- Pomiń krótką zapowiedź, z której nie wynika dzień ani miejsce poszczególnych wydarzeń (np. sam wstęp
  "w weekend zagrają trzy nasze drużyny").
- Godziny w czasie lokalnym (Polska), bez strefy. Brak godziny = sama data YYYY-MM-DD.
- title: nazwa wydarzenia w mianowniku. Gdy tekst podaje ją tylko w zdaniu, w innym przypadku ("zaprasza do udziału
  w Dębickim Miasteczku Bożonarodzeniowym"), przepisz w mianowniku całą nazwę, każde słowo ("Dębickie Miasteczko
  Bożonarodzeniowe", nie "Dębickie Miasteczko Bożonarodzeniowy").
- Pozycję, którą źródło samo oznacza jako niepewną znakiem zapytania przy nazwie ("Ognisko Noworoczne?",
  "Narty?"), wypisz z tym znakiem zapytania na końcu title.
- url: link do strony tego wydarzenia, jeśli występuje w tekście (linki są w formacie [tekst](adres)).
- description: po polsku, wszystko, co tekst mówi o tym jednym wydarzeniu: co to jest, kto występuje (z
  nazwiskami), program, historia i powód wydarzenia, klimat, dla kogo, co w cenie, zapisy i warunki. Zachowaj
  zdania i obrazy organizatora, nie streszczaj do jednego zdania. Tekst o kilku wydarzeniach: tylko to, co dotyczy
  tego jednego, i to, co wspólne (zapisy, ceny). Najwyżej 1500 znaków.
- town: miejscowość, w której wydarzenie się odbywa. Mecz wyjazdowy albo wydarzenie w innym mieście: podaj
  tamtą miejscowość (np. "zagra w Kobierzycach" to Kobierzyce), nie miasto drużyny ani organizatora.
  Domyślne miejsce, jeśli tekst nie podaje innego: {default_location}.
- price: tylko cena biletu, wstępu albo udziału (np. "30 zł", "normalny 40 zł, ulgowy 30 zł", "Wstęp wolny").
  Cena towaru albo usługi w promocji (lody, napoje, rabat w sklepie, "w specjalnej cenie 3 zł") to NIE jest
  cena biletu: wtedy price = null.
Tekst:
---
{text}
---"""


# Changes whenever the prompt or schema changes: new questions are asked under the new rules.
PROMPT_VERSION = hashlib.sha256((PROMPT + json.dumps(EVENT_SCHEMA, sort_keys=True)).encode()).hexdigest()[:10]
# Earlier versions whose saved answers stay in use until their page, feed item or PDF changes. Without this a
# prompt edit would drop every saved answer at once, and the daily budget (60) cannot re-read ~90 AI sources
# in a day: their events would vanish until it did. Add the old PROMPT_VERSION here when editing the prompt.
LEGACY_PROMPT_VERSIONS = ("ff8925466e", "c0c74427f3", "58988d3cd0", "2474443497", "acb3ad8823", "5db24a299f",
                          "2b5b5dfb5f", "d58ec9647a", "a1fe5a9c03", "a9d894be26",
                          # 21.12.2026 evening: only dated services for residents are events now; the answers stand
                          # (not stale): a page read again gets the new wording
                          "402f1aef1c")
# Earlier versions whose answers are only a stand-in: a source with any left of the day's budget asks again, unchanged
# page or not (18.12.2026: events for one group were left out before "c0c74427f3"; all sources are read again over
# a few days, the most important first, and keep their old answers meanwhile). "ff8925466e": an attraction named
# beside a bigger event took that event's days, and a daily "12 to 20" was lost (a carousel "do 22 grudnia" shown
# 16 to 20 December, 18.12.2026).
STALE_PROMPT_VERSIONS = ("ff8925466e", "c0c74427f3", "58988d3cd0", "2474443497", "acb3ad8823", "5db24a299f",
                         "2b5b5dfb5f", "d58ec9647a", "a1fe5a9c03", "a9d894be26")
# d58ec9647a: contests were skipped (user, 21.12.2026: every page read again now, whatever the budget costs);
# a1fe5a9c03: a contest's prize could be missing.
# a9d894be26: opening hours, daily offers, residents' services and sign-ups, team registrations read as events; a month
# or a part of the year made the 1st; an end "aż do 2 lutego" missed; a row marked "?" lost its mark (21.12.2026, afternoon
# audit). Asked again as the day's budget allows; the old answers stand in meanwhile.

# Posts from a Facebook Page's wall (facebook_posts.py): several in one request, each with the day it was
# published (its "w piątek" is the Friday after that day). For each post: its events, or none; needs_image when the
# post points to its picture for what matters (a poster with the date and the line-up) and the text alone does not
# say it: that post is then asked again with its pictures (POST_IMAGE_PROMPT).
POSTS_SCHEMA = {
    "type": "object",
    "properties": {
        "posts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "needs_image": {"type": "boolean"},
                    "events": {"type": "array", "items": {
                        **EVENT_SCHEMA["properties"]["events"]["items"],
                        "properties": {
                            **EVENT_SCHEMA["properties"]["events"]["items"]["properties"],
                            "picture": {"type": "integer", "nullable": True,
                                        "description": "number of the attached picture that shows this event"},
                        },
                    }},
                },
                "required": ["id", "needs_image", "events"],
            },
        }
    },
    "required": ["posts"],
}

POSTS_RULES = """To są posty ze ściany strony "{source}" na Facebooku (miejsce lub organizator; domyślne miejsce
wydarzeń, jeśli post nie podaje innego: {default_location}). Dzisiaj jest {today}. Przy każdym poście jest dzień
jego publikacji: daty względne ("w ten piątek", "jutro", "w sobotę") licz od dnia publikacji, nie od dzisiaj. "Do końca tygodnia" i "do końca
weekendu" to niedziela tygodnia, w którym post opublikowano (post z czwartku 2026-12-24: 2026-12-27), "do końca
miesiąca" to jego ostatni dzień, "do piątku" to najbliższy piątek po publikacji.

Wypisz wydarzenia, na które mieszkaniec może PRZYJŚĆ, zapowiedziane w poście: koncerty, występy, imprezy,
karaoke, quizy, turnieje, warsztaty, spotkania, wystawy, pokazy, seanse, zabawy, potańcówki, festyny, jarmarki,
mecze, zajęcia otwarte z konkretnym terminem.

Post NIE zapowiada wydarzenia (events = []), gdy jest:
- menu, danie dnia, lunch, promocja, rabat, zamówienia, dowóz, nowa karta, godziny otwarcia, zamknięcie lokalu,
  także godziny otwarcia podane jako zaproszenie ("w święta zapraszamy na wspólne spotkania: 25.12 od 16:00"),
- oferta stała bez konkretnego terminu (wynajem sali, organizacja przyjęć, urodziny na zamówienie, vouchery),
- jedzenie na wynos albo półmiski do zamówienia, także na święta i sylwestra,
- ogłoszenie o pracy, życzenia świąteczne, podziękowania, wyniki konkursu,
- relacja albo zdjęcia z wydarzenia, które już się odbyło (przed dniem publikacji albo przed {today}),
- stałe zajęcia ("w każdy wtorek") bez daty konkretnego spotkania.

Kolacja, degustacja, bal albo brunch na jeden konkretny dzień (sylwestrowa, walentynkowa, degustacja win) to
wydarzenie, także gdy post albo plakat podaje jej menu. Dzień może wynikać z nazwy: sylwestrowa = 31 grudnia,
walentynkowa bez innej daty = 14 lutego. price: cena od osoby. Menu wpisz do description.

Konkurs ogłoszony w poście ("wygraj", "do wygrania", "rozdajemy bilety", konkurs w komentarzach, fotograficzny,
plastyczny) to wydarzenie z category "konkursy": start = dzień publikacji posta, end = ostatni dzień zgłoszeń, gdy
post go podaje, także słowami ("czekamy do końca tygodnia", "do niedzieli"; inaczej null); gdy podaje tylko dzień losowania albo ogłoszenia wyników, end = ten dzień. Konkurs bez
żadnego terminu wypisz tak samo, z end = null: data wydarzenia nie musi wtedy wynikać z posta. Nie pomijaj
konkursu, bo nagrodą jest jedzenie albo voucher (pizza, kolacja, deser), bo organizuje go restauracja albo sklep, ani
dlatego, że post nie używa słowa konkurs: liczy się to, że coś można wygrać albo dostać za darmo za komentarz,
polubienie, udostępnienie, oznaczenie znajomego lub zadanie. Rabat, "druga pizza gratis" i darmowy dowóz dla każdego
kupującego to promocja, nie konkurs. title: "Konkurs: " i nagroda albo nazwa konkursu ("Konkurs: podwójne zaproszenie na
spektakl „Terapia dla par”"). description: nagroda, jak wziąć udział, do kiedy. Pomiń konkurs ogólnopolski albo
ogłoszony przez firmę spoza okolicy, i ten, którego termin już minął. Wypełnij pole konkurs (nagroda, daty, jak się
zgłosić): tylko to, co post mówi wprost. Przy innych wydarzeniach konkurs = null.
Przegląd, festiwal, finał albo gala konkursu w podanym dniu, na które można przyjść, to osobne wydarzenie: wypisz je
też, z jego datą, godziną, miejscem i kategorią (np. koncerty), obok konkursu z terminem zgłoszeń.

Pod postem może być treść strony, do której post odsyła: czytaj ją jak dalszy ciąg posta (terminy, godziny, miejsce,
zasady). Miejsce wydarzenia podane w poście albo na tej stronie ma pierwszeństwo przed domyślnym.

Zasady:
- Data wydarzenia musi wynikać z posta. Dzień publikacji NIE jest datą wydarzenia, chyba że post mówi "dziś".
- Jeśli rok nie jest podany, przyjmij najbliższą datę po dniu publikacji.
- Jeden post może zapowiadać kilka wydarzeń (np. program weekendu): wypisz każde osobno.
- Godziny w czasie lokalnym (Polska), bez strefy. Brak godziny = sama data YYYY-MM-DD.
- title: krótka nazwa wydarzenia (np. "Koncert zespołu X", "Karaoke Night"), nie pierwsze zdanie posta; w mianowniku,
  każde słowo nazwy ("na Jarmarku Świątecznym" → "Jarmark Świąteczny").
- description: po polsku, wszystko, co post mówi o tym jednym wydarzeniu: co to jest, program, kto prowadzi lub
  występuje, dla kogo i w jakim wieku, co w cenie, zapisy i warunki; także to, co post mówi wspólnie o kilku swoich
  wydarzeniach (zapisy, ceny, limit miejsc). Nie streszczaj do jednego zdania; najwyżej 900 znaków.
- price: tylko cena biletu lub wstępu ("Wstęp wolny", "20 zł"); cena jedzenia lub napojów to NIE jest cena biletu.
- town: miejscowość wydarzenia; url: null (link do posta dodamy sami).
- needs_image: true tylko wtedy, gdy post ma zdjęcie, a tekst odsyła do niego, jest zbyt krótki, by
  stwierdzić termin wydarzenia (np. "Zapraszamy w sobotę! 🎸" z plakatem, "szczegóły na plakacie"), albo nie
  podaje godziny ani ceny wydarzenia, które plakat może podawać. Gdy tekst wystarcza albo post wyraźnie nie
  dotyczy wydarzenia: false.
- picture: null (numery zdjęć mają znaczenie tylko wtedy, gdy zdjęcia są dołączone).
- Pole id przepisz dokładnie z nagłówka posta."""

POSTS_PROMPT = POSTS_RULES + "\n\nPosty:\n{posts}"

POST_IMAGE_PROMPT = POSTS_RULES + """

Ten jeden post ma dołączone zdjęcia (plakaty, grafiki), w kolejności od 1: odczytaj z nich termin, miejsce,
wykonawców i cenę. needs_image ustaw na false.
- description: także to, co zdjęcia mówią o tym wydarzeniu (opis zajęć z plakatu, wiek, prowadzący, cena,
  zapisy), własnymi słowami, ale bez skracania do jednego zdania.
- picture (zamiast null): numer zdjęcia, które pokazuje właśnie to wydarzenie. Najlepiej jego własny plakat albo
  grafika z jego opisem; gdy takiej nie ma, strona harmonogramu, na której jest jego dzień (nie okładka i nie
  tydzień, w którym go nie ma). null, gdy żadne zdjęcie go nie pokazuje.

Post:
{posts}"""

POSTS_VERSION = hashlib.sha256((POSTS_PROMPT + POST_IMAGE_PROMPT + json.dumps(POSTS_SCHEMA, sort_keys=True))
                               .encode()).hexdigest()[:10]

# One description written from what several sources say about the same event (describe.py).
DESC_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "description": {"type": "string"},
                    "price": {"type": "string", "nullable": True,
                              "description": "ticket, entry or participation price the texts state, else null"},
                    "time": {"type": "string", "nullable": True,
                             "description": "HH:MM the event starts, when the texts state one start, else null"},
                    "place": {"type": "string", "nullable": True,
                              "description": "the hall, building or site the texts name, when Miejsce gives only the town, else null"},
                    "address": {"type": "string", "nullable": True,
                                "description": "that place's street and number, when the texts state them, else null"},
                },
                "required": ["id", "description"],
            },
        }
    },
    "required": ["items"],
}

DESC_PROMPT = """Piszesz opisy wydarzeń do publicznego kalendarza "Wydarzenia Tarnów", jak redaktor dobrego afisza:
z charakterem. Ton i energia opisu idą za organizatorem: impreza klubowa brzmi jak impreza, wieczór poezji jak
wieczór poezji. Każde wydarzenie poniżej opisuje jedna albo kilka stron: długi tekst organizatora albo tylko zdanie
czy kilka punktów. Dla każdego napisz JEDEN opis po polsku na podstawie ich tekstów. Pola Miejsce i Źródło mówią,
gdzie się odbywa i kto je podaje (organizator, jego profil albo portal z wydarzeniami).

Opis ma dwie zalety naraz: oddaje duszę wydarzenia i podaje fakty tak, żeby dało się je szybko znaleźć.

Dusza: zachowaj to, co sprawia, że chce się przyjść, jeśli tekst to mówi: historię i powód wydarzenia (dla kogo
zbiórka, która to edycja, skąd pomysł, co się zdarzyło wcześniej), klimat i obietnicę organizatora ("zima na
zewnątrz, ogień na parkiecie"), to, co wyjątkowe, i zachęty dla niepewnych ("nie trzeba być biegaczem"). Przepisz
je własnymi słowami w tonie źródła. Jedno lub dwa krótkie, najlepsze zdania organizatora możesz przytoczyć
dosłownie w cudzysłowie „…”.

Energia: oddaj temperaturę tekstu. Gdy organizator się nakręca (klub, koncert, otwarcie, turniej), opis też ma
pazur: krótkie, dynamiczne zdania, jego mocne słowa i superlatywy o własnej imprezie („najgorętsze brzmienia”,
„najgrubsza impreza zimy”, „do samego rana”), jego hasło albo obietnica w cudzysłowie, wykrzyknik raz lub dwa.
Pierwsze zdanie takiego opisu wchodzi od razu z najmocniejszym hakiem (hasło, obietnica, powód do przyjścia),
nie z urzędowym "Klub X zapowiada imprezę". Gdy tekst mówi do czytelnika („Szykujcie się…”), opis
też może. Energię niosą słowa i rytm zdań, nie WIELKIE LITERY; emoji tylko jako przyprawa (zasady niżej).
Nie wygładzaj zabawy na sprawozdanie
("przygotował imprezę pod hasłem przełamywania chłodu" zamiast "mróz zostaje przed wejściem"). Spokojny,
rzeczowy albo uroczysty tekst zostaje taki: nie dodawaj entuzjazmu, którego w nim nie ma.

Fakty: to, co praktyczne (program, co w cenie, dla kogo, wiek, zasady, zapisy, co zabrać, dress code, promocje
z kwotami i hasłem, terminy), podaj wyraźnie, nie zakopane w długich zdaniach. Gdy jest ich 3 lub więcej, daj je jako listę.

Jeden tekst o kilku wydarzeniach (post z harmonogramem miesiąca, program dnia, kilka grup zajęć, kilka terminów):
opisz tylko to wydarzenie, którego tytuł podano, i dodaj to, co tekst mówi o wszystkich naraz (o organizatorze
i miejscu, zapisy, ceny, limit miejsc, co dalej). Tekst nazwany „…, o tym wydarzeniu” mówi, które to wydarzenie
i co o nim wiadomo (także z plakatu); tekst nazwany „…, cały program” to program całego cyklu, z którego bierzesz
tylko ten dzień i to, co wspólne (wstęp, godziny, dla kogo, klimat). O innych wydarzeniach z tekstu nie pisz,
najwyżej jednym zdaniem, że są częścią cyklu. Tekst nazwany „…, cały artykuł” to artykuł, z którego wzięto to
wydarzenie, często o czymś większym (karuzela wspomniana w artykule o kiermaszu): weź z niego wszystko o tym
wydarzeniu (terminy, godziny, dla kogo, wstęp) i dodaj jedno lub dwa zdania kontekstu, czego jest częścią albo
przy czym się odbywa (np. "Karuzela stoi na rynku przy Miasteczku Świątecznym").
Programu, oferty ani szczegółów tamtego wydarzenia nie opisuj: ma swój opis.

To nie jest streszczenie. Opowiedz wydarzenie tak, jak opowiada je organizator, tylko czytelniej: zachowaj
większość jego treści, jego obrazy i mocne zdania, i rozpisz ją na krótkie akapity. Najpierw 2 do 4 krótkich
akapitów prozy (kto, o czym, dlaczego, jaka historia, jaki klimat), każdy o jednej rzeczy; dopiero potem, jeśli
trzeba, jedna lub dwie listy z praktycznymi konkretami (np. "Promocje" i "Rezerwacje"). Opowieść (bohaterowie spektaklu, historia miejsca, sylwetki prelegentów, powód zbiórki) zostaje
w akapitach, nie w punktach. W liście nie powtarzaj tego, co już jest w prozie.

Przykład (wymyślony, tylko po to, by pokazać ton). Tekst źródła: "🎶 Po 3 latach przerwy WRACAMY! 🎶 Chór
Cantilena znów zaśpiewa w Mościcach! Przygotowaliśmy kolędy z całego świata, od Polski po Ukrainę i Meksyk 🌍
Zobaczycie też nasze najmłodsze chórzystki, które śpiewają z nami dopiero od września ❤️ Zabierzcie bliskich
i śpiewajcie z nami! Zbieramy na nowe stroje."
Sucho (tak NIE): "Koncert kolęd w wykonaniu Chóru Cantilena. W programie kolędy z różnych krajów. Podczas
koncertu prowadzona jest zbiórka."
Z duszą (tak): "**Chór Cantilena** wraca do Mościc po trzech latach przerwy, z kolędami z całego świata: od
polskich, przez ukraińskie, po meksykańskie. Po raz pierwszy zaśpiewają najmłodsze chórzystki, w zespole
dopiero od września.\n\nChórzyści zachęcają, by przyjść z bliskimi i śpiewać razem z nimi. Podczas koncertu
zbierają na nowe stroje."
Opis "z duszą" nie dodaje niczego spoza tekstu, ale zachowuje to, co w nim żywe: powrót po latach, debiut
najmłodszych, zaproszenie do wspólnego śpiewu.

Drugi przykład (wymyślony), tekst klubu: "⚡ BASS ATTACK vol. 3 ⚡ WRACAMY z jeszcze mocniejszym nagłośnieniem!!! 🔊
Za deckami DJ Kortez, na mikrofonie MC Rafi 🎧 Do 23:00 piwo 6 zł na hasło BASS 🍺 Dress code: sportowo, bez
marynarek 😎 Ściany będą się trzęsły, obiecujemy! 🔥 Zapraszamy, będzie się działo!"
Grzecznie (tak NIE): "Klub organizuje trzecią edycję imprezy Bass Attack. Muzykę zagra DJ Kortez, a imprezę
poprowadzi MC Rafi. Obowiązują promocje na wybrane napoje oraz dress code."
Z energią (tak): "*Bass Attack* wraca po raz trzeci, i to z jeszcze mocniejszym nagłośnieniem! ⚡\n\nZa deckami
**DJ Kortez**, na mikrofonie **MC Rafi**, a klub obiecuje jedno: „Ściany będą się trzęsły” 🔥\n\nDo 23:00 piwo
kosztuje 6 zł na hasło „BASS”. Dress code: sportowo, bez marynarek."
Zostaje obietnica, rytm, konkret (kwota, hasło) i dwa emoji organizatora tam, gdzie niosą klimat; odpada tylko
formułka "zapraszamy, będzie się działo".

Zasady:
- Tylko to, co jest w podanych tekstach. Niczego nie dopisuj i nie zgaduj: ani faktów, ani nastroju, ani zachęt,
  których tekst nie ma. Nie uzupełniaj imion, nazw ani faktów z własnej wiedzy (jeśli tekst podaje samo
  nazwisko, zostaw samo nazwisko).
- Kalendarz sam nie ocenia ludzi ani spraw: opinie i przekonania organizatora (także polityczne i religijne)
  przypisz jemu ("organizatorzy zapowiadają…", "jak piszą organizatorzy…") albo przytocz w cudzysłowie.
  Obietnica zabawy i klimatu (gorący parkiet, noc do rana, ściany się trzęsą) to nie opinia: oddaj ją w tonie
  organizatora albo w cudzysłowie, bez dopisywania przy każdym zdaniu, kto tak twierdzi.
- Krótki tekst (zdanie lub dwa albo same punkty: "Wpisowe: 20 PLN / Start: 17:30 / Format: Swiss"): opis tak
  długi, jak jego treść, czasem jedno pełne zdanie, które mówi, czym jest wydarzenie i kto je prowadzi lub
  organizuje (jeśli tekst to mówi). Każdy konkret zostaje: wpisowe, format i zasady turnieju, nagrody, co zabrać,
  terminy zgłoszeń; obce terminy (Swiss, Best of 3, Redraft) mogą zostać po angielsku. Nie wyjaśniaj pojęć (czym są
  szachy, planetarium, gra), nie rozwijaj skrótów i nie dopisuj programu, prowadzących, wieku ani atmosfery,
  których tekst nie podaje. Ton zostaje: "Hej! Zapraszamy na piątkowy wieczór KARAOKE! Do Waszej dyspozycji
  4 mikrofony" to "Piątkowy wieczór karaoke: cztery mikrofony, scena i miejsce do tańca!", nie "Wieczór karaoke
  organizowany w klubie".
- Miejsce z pola Miejsce możesz nazwać ("w Centrum Sztuki Mościce"), bez ulicy. Źródło nazwij tylko, jeśli to
  organizator, nie portal.
- Kilka źródeł: połącz to, co najciekawsze ze wszystkich, bez powtórzeń. Jeśli źródła sobie przeczą, pomiń tę
  informację.
- Długość: prawie cała treść tekstu o tym wydarzeniu (bez ozdobników, powtórzeń, emoji, danych z ramki, formułek
  i stopek sklepów z biletami), najwyżej 1500 znaków. Czytelnik ma znaleźć w opisie wszystko, czego szuka, bez
  wychodzenia ze strony. Tekst z historią, opisem, programem albo ofertą daje zwykle 800 do 1500 znaków; krótki
  tekst daje krótki opis, nie rozdmuchuj go. Odpada to, co puste, nie to, co konkretne albo żywe: zdanie
  z klimatem, zaproszenie, zachęta dla niepewnych, oferta lóż, fotorelacja po imprezie zostają.
- Uważaj, kto jest kim: bohaterów spektaklu nie myl z aktorami, organizatora z wykonawcą, miejsca wydarzenia
  z siedzibą organizatora.
- Zachowaj nazwiska i nazwy (autor, reżyser, wykonawcy, prowadzący, bohaterowie, organizatorzy) i konkretne
  szczegóły (wiek, roczniki, kategorie, terminy, warunki). Skracaj powtórzenia i puste ogólniki, nie fakty
  ani to, co nadaje wydarzeniu charakter.
- Pomiń datę, godzinę, adres, cenę i telefon (kalendarz pokazuje je obok), chyba że teksty podają coś więcej
  (kilka terminów, harmonogram, ulgi, warunki wstępu, wstęp za zamówienie przy barze).
- Pierwszy akapit to 1 lub 2 pełne zdania (z orzeczeniem, nie sam równoważnik "Impreza X, podczas której…"):
  czym jest wydarzenie i co w nim najciekawsze. Nie zaczynaj od "X zaprasza". Nie zaczynaj kolejnych zdań
  od "Organizatorzy": najwyżej raz lub dwa w opisie. Akapity krótkie, 1 do 2 zdań: nowa myśl to nowy akapit,
  oddzielony pustą linią. Proza z 3 lub więcej zdań to co najmniej 2 akapity: pierwszy to sam hak (powitanie,
  obietnica, najciekawsza rzecz), dalej szczegóły. Energiczny tekst może mieć akapit z jednego zdania, jak
  u organizatora. Powitanie albo pożegnanie organizatora z charakterem („Ciao, Tarnów!”, „Buon appetito!”)
  zostaje; odpada tylko pusta formułka.
- Poprawna polszczyzna: obce słowa tylko te, które są w tekście (nazwy, tańce, terminy).
- Formatowanie Markdown, oszczędnie i tylko tam, gdzie pomaga czytać:
  - **pogrubienie**: 1 do 3 rzeczy, na które czytelnik spojrzy najpierw: nazwy wykonawców, zespołów,
    prowadzących, artystów; gdy ich nie ma, najmocniejsze konkrety (główna atrakcja, „rodowici Włosi”,
    „sycylijskie cannoli”, „wstęp wolny”, „4 mikrofony”). Każde to kilka słów; nigdy całe zdanie, akapit
    ani pierwsze zdanie opisu. Opis z dwoma akapitami lub więcej ma co najmniej jedno pogrubienie;
  - *kursywa*: tytuły dzieł (spektakl, film, książka, utwór, wystawa), zamiast cudzysłowu;
  - lista punktowana (każda pozycja w osobnym wierszu, od "- "): tylko gdy tekst wylicza 3 lub więcej rzeczy,
    najwyżej dwie listy w opisie, każda najwyżej 7 pozycji. Pozycje krótkie, bez kropki na końcu;
  - nagłówek "### " z 1 do 3 słów (np. "Program", "Zapisy", "Promocje", "Warto wiedzieć"): tylko nad listą,
    najwyżej 2 (po jednym nad każdą listą), nigdy na początku opisu.
  Formatowanie nie dodaje treści: nagłówek i lista porządkują tylko to, co tekst mówi wprost ("Co zabrać"
  tylko z rzeczami, które tekst każe zabrać).
  Nic poza tym: bez linków, tabel, cytatów blokowych, obrazów, kodu, poziomych linii i nagłówków # lub ##.
- Emoji: gdy organizator ich używa, opis też ma od 1 do 3, tam, gdzie niosą klimat (❄️ przy mroźnej
  imprezie, 🔥 przy obietnicy, 🧀 przy serach na liście), najlepiej te, których użył organizator, także na
  początku pozycji listy, jeśli on tak pisze. Nigdy na początku opisu, przy telefonie, mailu, adresie ani
  godzinie i nie zamiast słów. Gdy organizator pisze bez emoji, opis też. Bez innych symboli graficznych i bez pisania WIELKIMI LITERAMI (poza skrótami
  i nazwami tak zapisywanymi).
- Bez pustych formułek ("serdecznie zapraszamy", "nie przegap", "wyjątkowe wydarzenie", "niezapomniane
  wrażenia/wspomnienia", "fantastyczna zabawa", "do zobaczenia"), bez wezwań do klikania, udostępniania
  i obserwowania profili. Konkretna obietnica i mocne słowa samego organizatora o jego wydarzeniu to nie
  formułka: zostają, najlepiej w jego słowach.
- Narracja w trzeciej osobie albo bezosobowo ("nie trzeba umieć tańczyć"); gdy źródło zwraca się do czytelnika,
  opis też może ("szykuj się na…"). Słowa organizatora w pierwszej osobie ("mamy dla Was") tylko w cudzysłowie.
{fields}
Wydarzenia:
"""

# The answer's other fields (DESC_SCHEMA): what the event's own fields miss is taken from them
# (describe.py: a price written only in prose, "Koszt udziału wynosi 65 zł od osoby", 17.12.2026).
FIELDS_RULES = """- price: cena biletu, wstępu albo udziału, jeśli teksty ją podają ("65 zł", "normalny 40 zł, ulgowy 30 zł",
  "Wstęp wolny"); cena jedzenia, napojów, towaru albo karnetu na później to nie cena wydarzenia. Inaczej null.
- time: godzina rozpoczęcia tego wydarzenia (HH:MM), jeśli teksty podają jedną; kilka godzin albo żadna: null.
- place: gdy pole Miejsce podaje tylko miejscowość albo go nie ma, a teksty mówią dokładniej, gdzie się odbywa: nazwa
  tego miejsca, tak jak w tekście ("hala sportowa przy Szkole Podstawowej nr 1 im. Jana Pawła II", "Dom Ludowy w
  Woli Rzędzińskiej", "Rynek"). Bez daty, godziny i ceny. Pole Miejsce podaje już miejsce, teksty nie mówią więcej
  albo podają kilka miejsc: null.
- address: ulica i numer tego miejsca, jeśli teksty je podają ("ul. Szkolna 5"); inaczej null.
- Pole id przepisz dokładnie z nagłówka wydarzenia.
"""
DESC_PROMPT = DESC_PROMPT.replace("{fields}", FIELDS_RULES)

DESC_VERSION = hashlib.sha256((DESC_PROMPT + json.dumps(DESC_SCHEMA, sort_keys=True)).encode()).hexdigest()[:10]
# Earlier prompts' versions, newest first: while an event waits to be described again with the current prompt, its
# description from one of these stays (describe.py), instead of the source's own text. "ef87bc4c5f": Markdown but
# matter-of-fact, which kept the facts and lost the hook, the backstory and the organiser's voice (2026-12-12).
# "d9617ab602": plain text, before the Markdown (2026-12). "dbc87d9d42": before the answer gave the place (21.12.2026).
DESC_VERSIONS_BEFORE = ("dbc87d9d42", "c17be928d6", "adcddc8836", "db878a8e8d", "a424bca909", "ef245dcc21", "e542249e19", "ef87bc4c5f", "d9617ab602")
# An event's pictures read for what its text lacks (pictures_read.py): a programme under "program dostępny poniżej",
# a timetable, the hours or prices printed on a poster (20.12.2026).
# Where an event takes place, when only its poster says (poster_place.py): the place, its address and town as printed.
PLACE_SCHEMA = {
    "type": "object",
    "properties": {"place": {"type": "string"}, "address": {"type": "string"}, "town": {"type": "string"}},
    "required": ["place", "address", "town"],
}
PLACE_PROMPT = """Plakat wydarzenia z kalendarza Tarnowa i okolic. Odczytaj z obrazu, GDZIE się ono odbywa: nazwę
miejsca (np. "Kościół parafialny", "Dom Kultury", "Remiza OSP"), adres (ulica i numer, jeśli jest) i miejscowość.
Tylko to, co jest na obrazie; nic nie zgaduj. Pusty tekst dla tego, czego obraz nie podaje. Wydarzenie online:
place = "online".

Wydarzenie: {title}
Tekst: {text}
"""
PLACE_VERSION = hashlib.sha256((PLACE_PROMPT + json.dumps(PLACE_SCHEMA, sort_keys=True)).encode()).hexdigest()[:10]
PICTURES_SCHEMA = {
    "type": "object",
    "properties": {"info": {"type": "string"}},
    "required": ["info"],
}
PICTURES_PROMPT = """Kalendarz wydarzeń Tarnowa i okolic. Załączone obrazy to plakaty, programy i grafiki wydarzenia
opisanego niżej. Przepisz z obrazów to, czego jego tekst NIE podaje, a co przyda się odwiedzającemu:
- program z godzinami, każdy punkt w osobnej linii: "- 14:30–15:15 Występ zespołu „Zagórzańskie Iskry”";
- godziny rozpoczęcia i zakończenia, ceny i bilety, miejsce, zapisy, kontakt, inne dni tego wydarzenia;
- wykonawców, prowadzących, atrakcje wypisane na plakacie.
Pisz po polsku, rzeczowo, tylko to, co jest na obrazach; nic nie zgaduj i nie dopisuj. Nie powtarzaj tego, co tekst
już mówi, ani tytułu i daty, ani haseł reklamowych ("Zapraszamy!"), logo i nazw sponsorów. Obraz o innym
wydarzeniu albo o dniu spoza tego wydarzenia pomiń. Gdy wydarzenie trwa kilka dni, a program na obrazie dotyczy
jednego z nich, zacznij go linią z tym dniem: "Program na niedzielę 20 grudnia:".
Gdy obrazy nie dodają nic (sam tytuł, data, ozdobna grafika, zdjęcie): info to pusty tekst.

Wydarzenie: {title}
Kiedy: {when}
Miejsce: {place}
Tekst wydarzenia:
{text}
"""
PICTURES_VERSION = hashlib.sha256((PICTURES_PROMPT + json.dumps(PICTURES_SCHEMA, sort_keys=True)).encode()).hexdigest()[:10]
# Short texts had a prompt of their own until 17.12.2026 (dry, no emoji, 1 to 3 sentences): its answers, keyed with
# the event's place and source (describe._facts), stay the same way until the one prompt's answer comes.
SHORT_VERSIONS_BEFORE = ("s3feda9a57",)


class Gemini:
    def __init__(self, settings: Settings):
        self.key = settings.gemini_api_key
        self.models = [m.strip() for m in settings.gemini_models if m.strip()]
        # Descriptions want a model that writes well: the lite ones shrink every text to 2 or 3 dry sentences
        # whatever the prompt asks. Each writer has its own free tier (~20/day): they write side by side, one
        # request each at a time (desc_parallel), and the lite fallback only once every writer is used up.
        writers = [m.strip() for m in settings.gemini_desc_models if m.strip()]
        self.desc_models = writers or self.models
        self.desc_fallback = [m.strip() for m in settings.gemini_desc_fallback if m.strip() and m.strip() not in writers]
        self.desc_parallel = len(writers) or 1
        self._model_locks: dict[str, threading.Lock] = {}
        self._count_lock = threading.Lock()
        self.max_calls = settings.ai_max_calls
        self.cache_dir = settings.cache_dir / "ai"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.calls = 0
        self.cache_hits = 0
        self.stale_reuses = 0
        self.last_ok = True  # did the last extract_events call get a real (or cached) answer?
        # Daily cap across all runs of the day (pushes, manual runs), persisted next to the cache.
        self.daily_limit = settings.ai_daily_limit
        # Descriptions (describe.py) have their own, smaller allowance: they must not take the sources' calls.
        self.desc_daily_limit = settings.ai_desc_daily_limit
        # Of it, this share is kept for events with no description yet (describe.py: desc_rewrite_left)
        self.desc_reserve = getattr(settings, "ai_desc_reserve", 0.3)
        self.desc_calls = 0
        # Audiences (audience.py): an allowance of their own on the sources' models.
        self.aud_daily_limit = settings.ai_aud_daily_limit
        self.aud_calls = 0
        # Informacje (informacje/): road works read, linked and filled, on an allowance of their own; the first year
        # is read once by a run with a raised allowance (TE_AI_INFO_DAILY_LIMIT).
        self.info_daily_limit = getattr(settings, "ai_info_daily_limit", 40)
        # Its last resort (gemma-4-31b-it): asked only once the lite models are used up or unavailable. Measured
        # 23.12.2026: as good on a road notice, 26 s an answer against 1, often "high demand" (503) for minutes, and
        # the JSON format only through responseJsonSchema (plain JSON Schema). Patient: longer waits, more tries.
        self.info_fallback = [m.strip() for m in getattr(settings, "gemini_info_fallback", []) if m.strip()]
        self.info_calls = 0
        self.info_open_calls = 0
        # Which part of Informacje asks now ("miasto", "drogi", "powstaje": they run one after another), and what each
        # asked in this run: {part: {"info": lite models, "info_open": open model}}. One allowance for all, the report
        # shows them apart.
        self.section = ""
        self.own, self.own_calls = own.Own(), 0  # our own model: asked first by the city's parts, uncounted
        self.by_section: dict[str, dict[str, int]] = {}
        # For the owner's report (run_report.py): what found no allowance in this run, and each model's requests
        self.waiting: dict[str, int] = {}
        self.by_model: dict[str, dict[str, int]] = {}
        self._usage_path = self.cache_dir / "usage.json"
        # Google counts per project: a new key's day starts from 0, whatever the key before it used (28.12.2026).
        self._key_tag = hashlib.sha256(f"usage:{self.key}".encode()).hexdigest()[:8] if self.key else ""
        self._pages_path = self.cache_dir / "pages.json"
        try:
            self._pages: dict[str, dict] = json.loads(self._pages_path.read_text())
        except (OSError, ValueError):
            self._pages = {}
        self._lock = threading.Lock()
        self._last_call = 0.0
        self._exhausted: set[str] = set()
        # A part of the city stops asking so long after its start (TE_INFO_MINUTES), in time to save and hand over what it
        # has: GitHub would cut the job. What is left goes on the next day. Not set: no end.
        minutes = os.environ.get("TE_INFO_MINUTES")
        self._info_until = time.monotonic() + float(minutes) * 60 if minutes else None
        self.info_out_of_time = False
        self.info_stop = None  # a function: True once this part is to stop before its time (kolejka.Waiting)

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    # ---- budget -------------------------------------------------------------------------

    def _usage(self) -> dict:
        try:
            u = json.loads(self._usage_path.read_text())
        except (OSError, ValueError):
            u = {}
        today = {"date": date.today().isoformat(), "key": self._key_tag}
        return u if all(u.get(k) == v for k, v in today.items()) else {**today, "calls": 0}

    def calls_today(self) -> int:
        return self._usage()["calls"]

    def budget_left(self) -> bool:
        return self.enabled and self.calls < self.max_calls and self.calls_today() < self.daily_limit

    def desc_budget_left(self) -> bool:
        return self.enabled and self._usage().get("desc", 0) < self.desc_daily_limit

    def desc_rewrite_left(self) -> bool:
        """Room for rewriting a description an event shows already (an earlier prompt's, earlier texts', a fallback
        model's): the day's allowance less the share kept for events with none (desc_reserve)."""
        return self.enabled and self._usage().get("desc", 0) < self.desc_daily_limit * (1 - self.desc_reserve)

    def aud_budget_left(self) -> bool:
        return self.enabled and self._usage().get("aud", 0) < self.aud_daily_limit

    def info_budget_left(self) -> bool:
        """Room for one more Informacje request: on the lite models within their allowance, or on the open models'
        (which is not counted against it: ~14 000 a day; INFO_FALLBACK_DAILY only guards against a loop)."""
        if self._info_until is not None and time.monotonic() > self._info_until:
            if not self.info_out_of_time:
                log.info("AI: this part's time is up, the rest is read the next day")
            self.info_out_of_time = True
            return False
        if self.info_stop and self.info_stop():
            self.info_out_of_time = True
            return False
        return self.enabled and (self.own.on or self._info_lite_left() or self._info_fallback_left())

    def _info_lite_left(self) -> bool:
        return self._usage().get("info", 0) < self.info_daily_limit

    def _info_fallback_left(self) -> bool:
        return bool(self.info_fallback) and self._usage().get("info_open", 0) < INFO_FALLBACK_DAILY

    def _add(self, kind: str, n: int) -> None:
        """One request more (or less, n=-1) in this run and in today's count."""
        if kind == "aud":
            self.aud_calls += n
        elif kind == "info":
            self.info_calls += n
        elif kind == "info_open":
            self.info_open_calls += n
        elif kind == "info_own":
            self.own_calls += n
        else:
            self.calls += n
        if kind.startswith("info") and self.section:
            mine = self.by_section.setdefault(self.section, {})
            mine[kind] = max(0, mine.get(kind, 0) + n)
        with self._count_lock:
            self._count_call(kind, n)

    def report(self) -> dict:
        """This run's AI use for status.json: per allowance the requests of the run, of the day and the day's limit;
        what waits for a later build; each model's requests and answers; the models that refused more."""
        u = self._usage()
        used = {"sources": (self.calls, u.get("calls", 0), self.daily_limit),
                "descriptions": (self.desc_calls, u.get("desc", 0), self.desc_daily_limit),
                "audiences": (self.aud_calls, u.get("aud", 0), self.aud_daily_limit),
                "informacje": (self.info_calls, u.get("info", 0), self.info_daily_limit),
                "informacje_open": (self.info_open_calls, u.get("info_open", 0), None),
                "informacje_own": (self.own_calls, u.get("info_own", 0), None)}
        return {"used": {k: {"run": run, "today": today, "limit": limit} for k, (run, today, limit) in used.items()},
                "run_limit": self.max_calls, "waiting": dict(self.waiting),
                "sections": {"run": self.by_section, "today": u.get("sections", {})}, "models": self.by_model,
                "exhausted": sorted(self._exhausted)}

    def classify(self, prompt: str, schema: dict) -> dict | None:
        """One audience request (audience.py), on the sources' models within the audiences' allowance."""
        return self._generate(prompt, schema=schema, kind="aud")

    def ask_info(self, prompt: str, schema: dict, pictures: list[tuple[str, bytes]] | None = None, unless=None) -> dict | None:
        """One request of the city's parts, with pictures (mime type, bytes) if there are any: our own model's answer (not one
        that unless() finds beyond it), else one of the sources' models within the city's own allowance. unless(None): ours gave
        no answer, or is left alone just now; it may raise, to put the question off."""
        import base64
        parts = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}} for mime, data in pictures or []]
        ours = self.own.known and self.info_budget_left()
        if (got := self._ask_own(prompt, parts, schema)) is not None and not (unless and unless(got)):
            return got
        if ours and got is None and unless:
            unless(None)
        return self._generate(prompt, parts or None, schema=schema, kind="info")

    def ask_ours(self, prompt: str, schema: dict, brief: bool = False) -> dict | None:
        """A question only our own model may answer, thinking as long as it needs unless it is an easy one (brief): the pages of questions, whose texts from the others were
        too short to be of use (owner, 31.12.2026). None: no answer now, asked again in a later build."""
        self.own.wait()  # nobody else may answer it
        return self._ask_own(prompt, [], schema, brief=brief)

    @property
    def at_once(self) -> int:
        """How many of the city's questions are worth asking side by side (Google's models take one at a time, whoever asks). A step
        reads it once: with our own model left alone for ten minutes just then, it went one by one for hours (31.12.2026)."""
        return own.AT_ONCE if self.own.known else 1

    def _ask_own(self, prompt: str, parts: list[dict], schema: dict, brief: bool = True) -> dict | None:
        if not self.own.on or not self.info_budget_left():
            return None
        model = own.PICTURES if parts else own.TEXT
        with self._count_lock:
            count = self.by_model.setdefault(model, {"asked": 0, "answered": 0})
            count["asked"] += 1
        self._add("info_own", 1)
        think = own.PAGE if parts else own.BRIEF.get(self.section) if brief else None
        short = {"thinkingConfig": {"thinkingBudget": think}} if think else {}
        resp = self.own.ask(model, {"contents": [{"parts": [{"text": prompt}, *parts]}],
                                    "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "responseSchema": schema, **short}})
        got = self._parse(model, resp) if resp is not None else None
        if isinstance(got, dict) and (odd := _ODD.search(json.dumps(got, ensure_ascii=False))):
            log.info("own model: a foreign letter in the answer (%s), asked elsewhere", odd[0])
            got = None
        if not isinstance(got, dict):
            return None
        with self._count_lock:
            count["answered"] += 1
        return got

    def _count_call(self, kind: str = "calls", n: int = 1) -> None:
        u = self._usage()
        u[kind] = max(0, u.get(kind, 0) + n)
        if kind.startswith("info") and self.section:
            mine = u.setdefault("sections", {}).setdefault(self.section, {})
            mine[kind] = max(0, mine.get(kind, 0) + n)
        self._usage_path.write_text(json.dumps(u))

    # ---- per-page memory: what the AI last said about a page, and when -------------------

    def page_state(self, page_key: str) -> dict | None:
        return self._pages.get(page_key)

    def remember_page(self, page_key: str, text_hash: str, events: list[dict]) -> None:
        result_key = f"page-{page_key}-{text_hash}"
        self.save(result_key, events)
        self._pages[page_key] = {"ts": time.time(), "text": text_hash, "result": result_key}
        self._pages_path.write_text(json.dumps(self._pages))

    def forget_pages(self, keys) -> int:
        """Forget what the AI said about these pages (run --forget ai): they are read again at the next fetch."""
        gone = [k for k in keys if self._pages.pop(k, None) is not None]
        if gone:
            self._pages_path.write_text(json.dumps(self._pages))
        return len(gone)

    def save(self, key: str, events: list[dict]) -> None:
        (self.cache_dir / f"{key}.json").write_text(json.dumps(events, ensure_ascii=False))

    def extract_events(
        self, *, text: str, source: str, url: str, default_location: str, key: str | None = None
    ) -> list[dict]:
        prompt = PROMPT.format(
            today=with_weekday(date.today().isoformat()), source=source, url=url,
            default_location=default_location or "brak", text=text,
        )
        # The cache key leaves out today's date so an unchanged page is not re-sent daily;
        # the date filter downstream drops anything that has since passed.
        key = key or answer_key(text=text, source=source, url=url, default_location=default_location)
        cached = self.load(key)
        if cached is not None:
            self.cache_hits += 1
            self.last_ok = True
            return cached

        result = self._generate(prompt)
        self.last_ok = result is not None
        if result is None:
            return []
        events = [e for e in result.get("events", []) if e.get("public_event", True)]
        (self.cache_dir / f"{key}.json").write_text(json.dumps(events, ensure_ascii=False))
        return events

    def drop(self, key: str) -> None:
        """A saved answer is taken away, so the same question is really asked again."""
        (self.cache_dir / f"{key}.json").unlink(missing_ok=True)

    @staticmethod
    def any_ahead(events: list[dict] | None) -> bool:
        today = date.today().isoformat()
        return any(str(e.get("end") or e.get("start") or "")[:10] >= today for e in events or [])

    def doubtful(self, what: str, got: list[dict], before: list[dict] | None) -> bool:
        """An answer with no events for a text (what: an article's or a page's own name) whose last answer had some still
        ahead: the last one stays and the next build asks again. Believed when it is the same EMPTY_TRIES times in a row.
        A club's whole feed was read again under a new prompt, no event came of it, and its trips were off the calendar
        for a week (28.12.2026)."""
        with self._count_lock:
            path = self.cache_dir / "empty-answers.json"
            try:
                tries: dict[str, int] = json.loads(path.read_text())
            except (OSError, ValueError):
                tries = {}
            n = tries.pop(what, 0) + 1
            unsure = not got and n < EMPTY_TRIES and self.any_ahead(before)
            if unsure:
                tries[what] = n
            path.write_text(json.dumps(tries))
        return unsure

    def load(self, key: str) -> list[dict] | None:
        path = self.cache_dir / f"{key}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def extract_events_pdf(self, *, pdf: bytes, source: str, url: str, default_location: str,
                           note: str = "") -> list[dict]:
        """Annual event calendars published as PDF: Gemini reads the PDF directly. Cached by file hash (and by the
        source's note, when it has one: a changed note is a new question)."""
        digest = hashlib.sha256(pdf).hexdigest()
        if note:
            digest += "-" + hashlib.sha256(note.encode()).hexdigest()[:12]
        key = "pdf-" + PROMPT_VERSION + "-" + digest
        cached = self.load(key)
        stale = None  # read under a stale prompt (STALE_PROMPT_VERSIONS): kept until the budget allows asking again
        for old in LEGACY_PROMPT_VERSIONS:  # the same file read under an earlier prompt: no new call
            if cached is None and (got := self.load("pdf-" + old + "-" + digest)) is not None:
                if old not in STALE_PROMPT_VERSIONS:
                    cached = got
                elif stale is None:
                    stale = got
        if cached is not None:
            self.cache_hits += 1
            return cached
        if not self.budget_left():
            return stale or []
        prompt = PROMPT.format(today=with_weekday(date.today().isoformat()), source=source, url=url,
                               default_location=default_location or "brak",
                               text=(f"Uwaga do tego źródła: {note}\n\n" if note else "") + "(treść w załączonym pliku PDF)")
        import base64
        result = self._generate(prompt, extra_parts=[{"inline_data": {"mime_type": "application/pdf",
                                                                      "data": base64.b64encode(pdf).decode()}}])
        if result is None:
            return stale or []
        events = [e for e in result.get("events", []) if e.get("public_event", True)]
        self.save(key, events)
        return events

    def read_posts(self, posts: list[dict], *, source: str, default_location: str,
                   images: list[tuple[str, bytes]] | None = None) -> dict[str, dict] | None:
        """posts: {id, day (publication, YYYY-MM-DD), text}. images: (mime type, bytes) of the one post's pictures,
        when it is asked again with them. Returns post id -> {needs_image, events} (only public events), or None
        when no answer came (no key, budget used up, an error): the posts are asked again at a later build."""
        blocks = "\n\n".join(f"### id: {p['id']}\nOpublikowano: {with_weekday(p['day'])}\n{p['text']}" for p in posts)
        template = POST_IMAGE_PROMPT if images else POSTS_PROMPT
        prompt = template.format(source=source, default_location=default_location or "brak",
                                 today=with_weekday(date.today().isoformat()), posts=blocks)
        import base64
        parts = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}}
                 for mime, data in images or []]
        result = self._generate(prompt, parts or None, schema=POSTS_SCHEMA)
        if result is None:
            return None
        out = {}
        for r in result.get("posts") or []:
            pid = str(r.get("id", "")).strip()
            if pid:
                out[pid] = {"needs_image": bool(r.get("needs_image")) and not images,
                            "events": [e for e in r.get("events") or [] if e.get("public_event", True)]}
        return out

    def read_pictures(self, *, title: str, when: str, place: str, text: str,
                      images: list[tuple[str, bytes]]) -> str | None:
        """What an event's pictures (mime type, bytes) say that its text does not (pictures_read.py), within the
        sources' allowance on their models. "" when they add nothing; None when no answer came."""
        import base64
        prompt = PICTURES_PROMPT.format(title=title, when=when, place=place or "brak", text=text or "(brak)")
        parts = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}} for mime, data in images]
        result = self._generate(prompt, parts, schema=PICTURES_SCHEMA)
        return None if result is None else (result.get("info") or "").strip()

    def read_place(self, *, title: str, text: str, images: list[tuple[str, bytes]]) -> dict | None:
        """Where an event's poster (mime type, bytes) says it takes place: {place, address, town}, empty strings for
        what it does not say (poster_place.py), within the sources' allowance. None when no answer came."""
        import base64
        prompt = PLACE_PROMPT.format(title=title, text=text or "(brak)")
        parts = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}} for mime, data in images]
        result = self._generate(prompt, parts, schema=PLACE_SCHEMA)
        if result is None:
            return None
        return {k: (result.get(k) or "").strip() for k in ("place", "address", "town")}

    def describe(self, items: list[dict], writers_only: bool = False) -> dict[str, dict] | None:
        """items: {id, title, texts: [(source name, text)], facts: {label: value}}. Returns id -> {d: description, p: price, h: start time "HH:MM",
        pl: place, ad: its address (each only when the texts state it, else None), m: the model that wrote it; or None when no answer came (no key,
        budget used up, quota or network error): the caller keeps what it has."""
        blocks = []
        for it in items:
            texts = "\n\n".join(f"[{name}]\n{text}" for name, text in it["texts"])
            facts = "".join(f"{k}: {v}\n" for k, v in (it.get("facts") or {}).items())
            blocks.append(f"### id: {it['id']}\nTytuł: {it['title']}\n{facts}{texts}")
        prompt = DESC_PROMPT
        result = self._generate_desc(prompt + "\n\n".join(blocks), schema=DESC_SCHEMA, writers_only=writers_only)
        if result is None:
            return None
        return {str(r.get("id", "")).strip(): {"d": r.get("description") or "", "p": r.get("price"), "h": r.get("time"),
                                                "pl": r.get("place"), "ad": r.get("address"), "m": result.get("model")}
                for r in result.get("items", [])}

    def _post(self, model: str, prompt: str, extra_parts: list[dict] | None, schema: dict,
              timeout: float = 120) -> httpx.Response:
        with self._count_lock:
            count = self.by_model.setdefault(model, {"asked": 0, "answered": 0})
            count["asked"] += 1
        # The open models (Gemma) take the format only as plain JSON Schema; the Gemini models as their own schema.
        fmt = {"responseJsonSchema": json_schema(schema)} if model in self.info_fallback else {"responseSchema": schema}
        resp = httpx.post(
            BASE.format(model=model),
            # Header, not ?key=: URLs end up in exception messages and proxy logs.
            headers={"x-goog-api-key": self.key},
            json={
                "contents": [{"parts": [{"text": prompt}, *(extra_parts or [])]}],
                "generationConfig": {
                    "temperature": 0,
                    "responseMimeType": "application/json",
                    **fmt,
                },
            },
            timeout=max(timeout, 300) if model in self.info_fallback else timeout,
        )
        if resp.status_code == 200:
            with self._count_lock:
                count["answered"] += 1
        return resp

    def _post_paced(self, *args, **kwargs) -> httpx.Response:
        """_post(), waiting out the limit of requests a minute. The key's minute is shared by the jobs that run side by side
        (events and the parts of the city), so being told to wait says nothing about the model's day."""
        for _ in range(MINUTE_WAITS):
            resp = self._post(*args, **kwargs)
            if resp.status_code != 429 or (delay := per_minute(resp)) is None:
                return resp
            log.info("Gemini %s: per-minute limit, %.0f s", args[0], delay)
            time.sleep(delay)
        return self._post(*args, **kwargs)

    @staticmethod
    def _parse(model: str, resp: httpx.Response) -> dict | None:
        try:
            parts = resp.json()["candidates"][0]["content"]["parts"]
            # Thinking models may prepend thought parts; the answer is the non-thought text.
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return json.loads(text)
        except (KeyError, IndexError, ValueError) as e:
            log.warning("Gemini %s unparseable response: %s%s", model, e, why_no_answer(resp))
            return None

    def _generate(self, prompt: str, extra_parts: list[dict] | None = None, *,
                  schema: dict = EVENT_SCHEMA, kind: str = "calls") -> dict | None:
        """Reading a source: one request at a time down GEMINI_MODELS, within the sources' allowance (kind "calls"),
        or the audiences' (kind "aud", audience.py)."""
        if not self.key:
            return None
        left = {"aud": self.aud_budget_left, "info": self.info_budget_left}.get(kind, self.budget_left)
        # Informacje's open models count apart ("info_open"), never against its allowance: each model checks its own
        def room(model: str) -> bool:
            if kind != "info":
                return left()
            return self._info_fallback_left() if model in self.info_fallback else self._info_lite_left()

        def count(model: str) -> str:
            return "info_open" if kind == "info" and model in self.info_fallback else kind
        with self._lock:  # serialise: the free tier is ~15 requests/minute per project
            if not left():
                if kind == "calls":
                    log.warning("AI budget exhausted (run %d/%d, today %d/%d); reusing previous answers",
                                self.calls, self.max_calls, self.calls_today(), self.daily_limit)
                return None
            models = self.models + (self.info_fallback if kind == "info" else [])
            for attempt, model in ((a, m) for m in models for a in range(6 if m in self.info_fallback else 3)):
                if model in self._exhausted:
                    continue
                if kind == "info" and not left():  # the part's time may end between two tries of a slow model
                    return None
                if not room(model):  # retries count too; the lite allowance spent: the open models still may
                    if kind == "info":
                        continue
                    return None
                wait = 4.5 - (time.monotonic() - self._last_call)
                if wait > 0:
                    time.sleep(wait)
                self._last_call = time.monotonic()
                self._add(count(model), 1)
                try:
                    resp = self._post_paced(model, prompt, extra_parts, schema)
                except httpx.HTTPError as e:
                    log.warning("Gemini %s transport error: %s", model, e)
                    continue
                if resp.status_code == 503:  # "high demand": Google did no work, the day's allowance is not spent
                    self._add(count(model), -1)
                if resp.status_code in (429, 404):
                    log.info("Gemini %s unavailable (%s), next model", model, resp.status_code)
                    self._exhausted.add(model)
                    continue
                slow = model in self.info_fallback
                if resp.status_code in (500, 503) and attempt < (5 if slow else 2):
                    # "Model overloaded" spikes pass within seconds (the open models' within minutes); retry it.
                    time.sleep((20 if slow else 10) * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    log.warning("Gemini %s HTTP %s: %s", model, resp.status_code, resp.text[:300])
                    continue
                if (result := self._parse(model, resp)) is not None:
                    return result
            return None

    def _free_model(self, tried: set[str], writers_only: bool = False) -> str | None:
        """A description model with quota left and no request of ours in flight, held until released: the first
        writer free (waiting while they are all busy), a fallback model only once every writer is used up (never with
        writers_only). None: nothing left to ask."""
        while True:
            with self._count_lock:
                left = [m for m in self.desc_models if m not in self._exhausted and m not in tried]
                if not writers_only:
                    left = left or [m for m in self.desc_fallback if m not in self._exhausted and m not in tried]
                if not left:
                    return None
                for m in left:
                    if self._model_locks.setdefault(m, threading.Lock()).acquire(blocking=False):
                        return m
            time.sleep(0.5)

    def _generate_desc(self, prompt: str, *, schema: dict, writers_only: bool = False) -> dict | None:
        """A describe() call, counted against the descriptions' own allowance. Safe to call from several
        threads (describe.py runs desc_parallel at once): each takes a model of its own. After DESC_MINUTES of
        writing in a run, no new requests: the rest wait for the next build (a busy model kept one at 25 minutes)."""
        if not self.key:
            return None
        with self._count_lock:
            self._desc_since = getattr(self, "_desc_since", None) or time.monotonic()
        tried: set[str] = set()
        while model := self._free_model(tried, writers_only):
            if time.monotonic() - self._desc_since > DESC_MINUTES * 60:
                log.info("AI descriptions: %d minutes of writing in this run, the rest wait for the next", DESC_MINUTES)
                self._model_locks[model].release()
                return None
            try:
                for attempt in range(3):
                    with self._count_lock:  # checked and counted at once: retries count too
                        if not self.desc_budget_left():
                            log.info("AI description budget used up (%d/day); sources' own descriptions stay",
                                     self.desc_daily_limit)
                            return None
                        self.desc_calls += 1
                        self._count_call("desc")
                    try:
                        # A batch of ten takes the slower writers a minute or two.
                        resp = self._post_paced(model, prompt, None, schema, timeout=DESC_TIMEOUT)
                    except httpx.HTTPError as e:
                        # A model that does not answer in time is busy: the next one, not the same again.
                        log.warning("Gemini %s transport error: %s", model, e)
                        break
                    if resp.status_code == 503:  # "high demand": no work done, the allowance is not spent
                        with self._count_lock:
                            self.desc_calls -= 1
                            self._count_call("desc", -1)
                    if resp.status_code in (429, 404):
                        log.info("Gemini %s unavailable (%s), next model", model, resp.status_code)
                        self._exhausted.add(model)
                        break
                    if resp.status_code in (500, 503) and attempt < 2:
                        time.sleep(10 * (attempt + 1))
                        continue
                    if resp.status_code != 200:
                        log.warning("Gemini %s HTTP %s: %s", model, resp.status_code, resp.text[:300])
                        continue
                    if (result := self._parse(model, resp)) is not None:
                        return {**result, "model": model}
            finally:
                self._model_locks[model].release()
            tried.add(model)
        return None


DESC_TIMEOUT = 150  # seconds for one description request (300 kept a build waiting 5 minutes a time, 15.12.2026)
DESC_MINUTES = 90  # minutes of description writing per run, within the 180 of its job (events.yml)
MINUTE_WAITS = 10  # waits of up to a minute for one request, before the model is left alone for the run


EMPTY_TRIES = 3  # answers with no events in a row before the ones known are given up (Gemini.doubtful)
INFO_FALLBACK_DAILY = int(os.environ.get("TE_AI_INFO_OPEN_DAILY_LIMIT", "10000"))  # a loop guard only


def json_schema(schema):
    """Our response schema (OpenAPI's subset: "nullable") as plain JSON Schema (a type list with "null")."""
    if isinstance(schema, list):
        return [json_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: json_schema(v) for k, v in schema.items() if k != "nullable"}
    if schema.get("nullable") and "type" in out:
        out["type"] = [out["type"], "null"]
    return out


def why_no_answer(resp: httpx.Response) -> str:
    """What Google says about an answer without (whole) text: " (MAX_TOKENS)", " (SAFETY)"...; "" when it does not."""
    try:
        data = resp.json()
        why = (data.get("promptFeedback") or {}).get("blockReason") or data["candidates"][0].get("finishReason")
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return ""
    return f" ({why})" if why else ""


def per_minute(resp: httpx.Response) -> float | None:
    """Seconds to wait when a 429 is a per-minute limit (Google's QuotaFailure names the quota, RetryInfo the
    wait); None when it is the day's (or does not say): the model is done for this run."""
    try:
        details = resp.json()["error"].get("details") or []
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    ids = [v.get("quotaId", "") for d in details for v in d.get("violations") or []]
    if not ids or any("PerDay" in i for i in ids):
        return None
    delay = next((str(d["retryDelay"]) for d in details if d.get("retryDelay")), "30s")
    try:
        return min(60.0, float(delay.rstrip("s"))) + 1
    except ValueError:
        return 31.0


def left_waiting(ai, what: str, n: int = 1) -> None:
    """n sources' items ("pages", "articles", "posts") the AI should have read in this run and did not."""
    if n and (waiting := getattr(ai, "waiting", None)) is not None:
        waiting[what] = waiting.get(what, 0) + n


_instance: Gemini | None = None


def answer_key(*, text: str, source: str, url: str, default_location: str) -> str:
    return hashlib.sha256((PROMPT + source + url + default_location + text).encode()).hexdigest()


def gemini(settings: Settings) -> Gemini:
    global _instance
    if _instance is None:
        _instance = Gemini(settings)
    return _instance

