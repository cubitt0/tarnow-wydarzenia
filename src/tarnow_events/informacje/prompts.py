"""What the AI is asked for the Informacje section, and the JSON it must answer with.

Three questions:
- LINK: a road authority's post: is it about traffic on public roads (works, closures, a changed organisation of
  traffic), and which known work is it about, or does it start a new one (its name and the words to search the news
  for).
- RELEVANT: news articles found by those words: is each about this work, and what kind of entry it is.
- FILL: all of a work's texts, oldest first: everything the page shows, as things stand TODAY. It is rebuilt from
  every text each time one is added, the previous answer given for stable wording; what a later text changed or
  ended is changed or dropped, and the answer lists what changed against the previous one and why.

Bump a *_VERSION when its prompt changes: answers of an older prompt are asked again.
"""

from __future__ import annotations

LINK_VERSION = 1
DISCOVER_VERSION = 2
RELEVANT_VERSION = 4
FILL_VERSION = 3

_S = {"type": "string"}
_SN = {"type": "string", "nullable": True}
_SL = {"type": "array", "items": {"type": "string"}}
_REF = {"type": "array", "items": {"type": "string"}, "description": "id tekstów, z których to wynika"}

LINK_SCHEMA = {
    "type": "object",
    "properties": {
        "road": {"type": "boolean"},
        "work": _SN,
        "name": _SN,
        "place": _SN,
        "town": _SN,
        "keywords": _SL,
        "why": _S,
    },
    "required": ["road", "why"],
}

LINK_PROMPT = """Prowadzimy w kalendarzu wydarzeń Tarnowa (i okolic do 50 km) dział „Informacje”: utrudnienia w ruchu.
Każda INWESTYCJA (praca drogowa) ma swoją stronę, na którą zbieramy wszystkie komunikaty zarządców dróg i artykuły.

Oto nowy wpis zarządcy dróg. Odpowiedz:
- road: true, gdy wpis dotyczy ruchu na drogach publicznych: roboty drogowe, przebudowa, remont, zamknięcie ulicy
  lub pasa, zmiana organizacji ruchu, objazd, zmiana linii lub przystanków komunikacji miejskiej z powodu robót.
  false dla wszystkiego innego (godziny pracy kas, konsultacje bez prac, ogłoszenia, przetargi bez terminu robót,
  oświetlenie bez utrudnień w ruchu, wydarzenia).
- work: id znanej inwestycji z listy poniżej, gdy wpis dotyczy tej samej pracy (ta sama ulica i ten sam odcinek lub
  skrzyżowanie, kolejny etap tej samej inwestycji, inna nazwa tego samego miejsca). null, gdy to inna praca.
- Gdy road = true i work = null (nowa inwestycja):
  - name: krótka nazwa strony, po polsku, jak tytuł („Przebudowa ronda przy Owintarze”, „Remont ulicy Sosnowej”,
    „Zamknięcie drogi powiatowej w Zaczarniu”). Bez dat, bez myślników.
  - place: ulice i skrzyżowania, oddzielone „ / ” („Krakowska / Narutowicza / Sikorskiego”).
  - town: miejscowość („Tarnów”).
  - keywords: 2–5 fraz, po których szukamy artykułów o tej pracy w lokalnych mediach. Wyszukiwarka znajduje
    artykuły zawierające WSZYSTKIE słowa frazy, w dowolnej odmianie. Długie ulice mają wiele różnych prac, więc
    nazwa ulicy nigdy sama: zawsze z ulicą poprzeczną, miejscem albo nazwą projektu („Krakowska Dworcowa”,
    „Lwowska wiadukt”, „Lwowska Transport bez granic”). Dobre są też potoczne nazwy miejsca, jeśli są
    jednoznaczne („Owintar”, „Plac Drzewny”) i nazwa wsi z numerem drogi („Zaczarnie 1376K”). Nie „ulica X”,
    nie „Tarnów”, nie „remont”.
- why: jedno krótkie zdanie, dlaczego tak.

Znane inwestycje (id: nazwa · miejsce · inne nazwy):
{works}

{hint}
Wpis ({source}, {date}): {title}
{body}
"""

RELEVANT_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": _S,
                    "about": {"type": "boolean"},
                    "ty": {"type": "string", "enum": ["zmiana", "opoznienie", "zapowiedz", "komunikacja", "postep", "ogolne"]},
                    "why": _S,
                },
                "required": ["id", "about", "ty", "why"],
            },
        }
    },
    "required": ["items"],
}

RELEVANT_PROMPT = """Prowadzimy stronę jednej inwestycji drogowej i zbieramy na nią artykuły lokalnych mediów.

Inwestycja: {name}
Miejsce: {place} ({town})
Inne nazwy: {aka}
Co to za praca, z komunikatów zarządcy drogi (to jest wzór: odcinek, zakres, nazwa projektu):
{summary}

Dla każdego artykułu poniżej odpowiedz:
- about: true tylko, gdy artykuł jest o TEJ pracy: ten sam odcinek lub skrzyżowanie i ta sama inwestycja (choćby
  wspomniana w szerszym tekście, np. w przeglądzie remontów czy budżetu). Na jednej ulicy bywa kilka różnych prac na
  różnych odcinkach (np. remont przy wiadukcie i rozbudowa od innej ulicy do granicy miasta): artykuł o innym odcinku,
  innym wykonawcy czy innym projekcie to false. false także, gdy to inna miejscowość z ulicą o tej samej nazwie, albo
  ulica jest tylko wymieniona przy innej okazji (wypadek, akcja, adres).
- ty: zmiana (zmiana organizacji ruchu, zamknięcie, objazd), opoznienie (przesunięty termin, przerwane prace),
  zapowiedz (co i kiedy będzie), komunikacja (linie i przystanki), postep (postęp prac, odbiory), ogolne (inne).
- why: krótko, dlaczego tak.

Inne znane inwestycje (artykuł głównie o którejś z nich to false dla tej, nawet na tej samej ulicy):
{others}

Artykuły:
{articles}
"""

DISCOVER_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": _S,
                    "work": _SN,
                    "new": {"type": "object", "nullable": True, "properties": {
                        "name": _S, "place": _S, "town": _S, "keywords": _SL}, "required": ["name", "place", "town", "keywords"]},
                    "ty": {"type": "string", "enum": ["zmiana", "opoznienie", "zapowiedz", "komunikacja", "postep", "ogolne"]},
                    "why": _S,
                },
                "required": ["id", "why"],
            },
        }
    },
    "required": ["items"],
}

DISCOVER_PROMPT = """Prowadzimy w kalendarzu Tarnowa (i okolic do 50 km) dział „Informacje”: strony inwestycji drogowych.
Strony zakładamy z komunikatów zarządców dróg; z artykułów tylko wtedy, gdy praca jest DUŻA i JASNO OKREŚLONA.

Dla każdego artykułu poniżej odpowiedz:
- work: id znanej inwestycji z listy, gdy artykuł jest głównie o niej (ten sam odcinek lub skrzyżowanie, ta sama
  praca). ty: rodzaj wpisu (zmiana, opoznienie, zapowiedz, komunikacja, postep, ogolne).
- new: tylko gdy artykuł opisuje pracę drogową, której NIE MA na liście, a przy tym DUŻĄ i JASNO OKREŚLONĄ: przebudowa,
  remont lub budowa nazwanej ulicy, jej odcinka, skrzyżowania, wiaduktu, mostu, trwająca tygodnie lub miesiące, z
  konkretem (zakres, odcinek, daty, utrudnienia). Tylko roboty na drodze publicznej (jezdnia, chodnik, rondo,
  skrzyżowanie, most, wiadukt) w Tarnowie; nie budynki, targowiska, parkingi, sieci pod ziemią bez utrudnień w ruchu. Podaj name (krótka nazwa strony, bez dat i myślników, np. „Remont
  Lwowskiej przy wiadukcie”), place (ulice oddzielone „ / ”), town, keywords (2–5 fraz do wyszukiwania: ulica zawsze
  z ulicą poprzeczną, miejscem albo nazwą projektu). NIE zakładaj dla: jednodniowych zamknięć i wydarzeń, wypadków,
  awarii trwających godziny, planów bez terminu, dyskusji i petycji, budżetów, prac poza drogami.
- Gdy ani jedno, ani drugie: work i new puste.
- why: krótko, dlaczego.
Artykuł z dopiskiem „NIE dotyczy: id” został już przez tę inwestycję odrzucony: nie dawaj go jej (może to inna praca
na tej samej ulicy).
Nowa praca z kilku artykułów naraz: daj ją przy pierwszym, a przy kolejnych o tej samej pracy powtórz to samo „name”.

Znane inwestycje (id: nazwa · miejsce):
{works}

Artykuły:
{articles}
"""

_CHANGE = {
    "type": "object",
    "properties": {
        "k": {"type": "string", "enum": ["closed", "oneway", "narrow", "turn", "detour", "ban", "walk", "taxi", "bus", "info", "good"]},
        "w": _S,
        "d": _S,
        "geo": {"type": "array", "items": {
            "type": "object",
            "properties": {"street": _S, "from": _SN, "to": _SN, "at": _SN},
            "required": ["street"]}},
        "src": _REF,
    },
    "required": ["k", "w", "d", "src"],
}

FILL_SCHEMA = {
    "type": "object",
    "properties": {
        "title": _S,
        "place": _S,
        "short": _S,
        "aka": _SL,
        "what": _S,
        "status": {"type": "string", "enum": ["planowane", "trwa", "konczy", "zakonczone"]},
        "from": _SN,
        "from_text": _SN,
        "to": _SN,
        "to_text": _SN,
        "changes": {"type": "array", "items": _CHANGE},
        "marker": {"type": "object", "nullable": True, "properties": {
            "street": _S, "at": _SN, "t": _S}, "required": ["street", "t"]},
        "bus": {"type": "object", "nullable": True, "properties": {
            "lines": _SL,
            "closed_stops": _SL,
            "rows": {"type": "array", "items": {"type": "object", "properties": {
                "l": _SL, "s": _S, "st": {"type": "string", "enum": ["zastępczy", "dodatkowy", "objazd"]}},
                "required": ["s", "st"]}},
            "info": _SN,
            "src": _REF}, "required": ["lines", "src"]},
        "access": {"type": "object", "nullable": True, "properties": {
            "title": _S, "to": _S, "t": _S, "ic": {"type": "string", "enum": ["local_hospital", "directions_walk", "school", "church"]},
            "src": _REF}, "required": ["title", "to", "t", "ic", "src"]},
        "next": {"type": "object", "nullable": True, "properties": {"t": _S, "d": _SN, "src": _REF}, "required": ["t", "src"]},
        "milestones": {"type": "array", "items": {"type": "object", "properties": {
            "d": _SN, "t": {"type": "string", "enum": ["plan", "umowa", "start", "zmiana", "opoznienie", "koniec_plan", "koniec"]},
            "n": _S, "src": _REF}, "required": ["t", "n", "src"]}},
        "invest": {"type": "object", "properties": {
            "Zakres": _SN, "Inwestor": _SN, "Wykonawca": _SN, "Finansowanie": _SN, "Wartość": _SN, "Opóźnienie": _SN}},
        "kinds": {"type": "array", "items": {"type": "object", "properties": {
            "id": _S, "ty": {"type": "string", "enum": ["oficjalne", "zmiana", "opoznienie", "zapowiedz", "komunikacja", "postep", "ogolne"]}},
            "required": ["id", "ty"]}},
        "diff": {"type": "array", "items": {"type": "object", "properties": {
            "op": {"type": "string", "enum": ["dodano", "zmieniono", "usunieto"]}, "what": _S, "why": _S, "src": _REF},
            "required": ["op", "what", "why"]}},
    },
    "required": ["title", "place", "short", "what", "status", "changes", "milestones", "kinds", "diff"],
}

FILL_PROMPT = """Prowadzimy w kalendarzu Tarnowa stronę jednej inwestycji drogowej. Mieszkaniec ma z niej szybko
wiedzieć: kiedy, co się zmieniło na drodze DZIŚ, jak dojechać, jak jeżdżą autobusy, co dalej.

Dzisiaj jest {today}. Poniżej wszystkie teksty o tej pracy (komunikaty zarządcy dróg i artykuły), od najstarszego.
Czym jest ta praca (title, place, what, miejsce na mapie) mówią komunikaty zarządcy dróg; artykuły tylko dopowiadają
(daty, objazdy, autobusy, opóźnienia). Gdy komunikatów nie ma, mówią to artykuły. Artykuł, który mówi głównie o innej
pracy, pomijasz.
Zbuduj stan strony NA DZIŚ:
- Późniejszy tekst ma pierwszeństwo przed wcześniejszym. Co późniejszy tekst odwołał, zakończył albo zmienił, zmień
  lub usuń: zamknięcie, które się skończyło, znika ze „changes” (albo staje się k = good, gdy to ważna, gotowa część,
  np. „Nowy asfalt na Lwowskiej”); przystanek znów czynny znika z autobusów; linia, która wróciła na trasę, znika.
- Nic nie dopisuj od siebie: każdy fakt musi wynikać z tekstów; w „src” podaj id tekstów, z których wynika. Gdy teksty
  się różnią, wierz zarządcy dróg i nowszemu tekstowi.
- Historia nie znika: kamienie milowe („milestones”) zostają (umowa, start, kolejne zmiany, opóźnienia, planowany koniec).

Pola:
- title: nazwa strony (jak „Przebudowa ronda przy Owintarze”); place: ulice i skrzyżowania oddzielone „ / ”;
  short: to samo krócej, oddzielone „ · ”; aka: potoczne nazwy miejsca z tekstów; what: jedno zdanie, co się buduje.
- status: planowane (prace jeszcze nie ruszyły), trwa, konczy (planowany koniec w ciągu 30 dni albo minął, a prace
  trwają), zakonczone (tekst mówi, że zakończono i ruch wrócił).
- from / to: daty RRRR-MM-DD początku prac i planowanego końca, null gdy nieznane; from_text / to_text: słowami, gdy
  data jest tylko przybliżona („początek 2025”, „kilkanaście miesięcy”, „nie podano”).
- changes: co się zmieniło dla ruchu teraz, najważniejsze pierwsze. k: closed (zamknięta), oneway (jeden kierunek),
  narrow (zwężenie, jedna jezdnia), turn (zakaz skrętu), detour (objazd: w „d” trasa „Ulica → Ulica → Ulica”), ban
  (tonaż), walk (piesi, rowery, przejścia), taxi, bus, info, good (już gotowe). w: krótki nagłówek (do ~6 słów),
  d: jedno, dwa krótkie zdania. geo: odcinki na mapę: street = ulica (mianownik, jak w OpenStreetMap, „Krakowska”;
  droga poza miastem: jej numer, np. „1390K”),
  from / to = ulica poprzeczna lub miejsce, gdzie odcinek się zaczyna i kończy („Krasińskiego”, „granica miasta”,
  „rondo Zesłańców Sybiru”; poza miastem: nazwa miejscowości); at = JEDNA ulica poprzeczna lub miejsce, gdy to punkt
  (nie „X i Y”). Puste, gdy nie wiadomo, gdzie.
- marker: główne miejsce budowy na mapę (street + at), t: krótko co tam jest („Budowa ronda”).
- bus: tylko gdy teksty mówią o liniach lub przystankach. lines: numery linii ze zmianami; closed_stops: nieczynne
  przystanki (nazwa jak na rozkładzie, bez „Tarnów”); rows: przystanki zastępcze („zastępczy”), dodatkowe
  („dodatkowy”) i objazdy linii („objazd”: s = trasa lub ulice), l = numery linii, gdy dotyczy tylko niektórych;
  info: jedna krótka uwaga, która nie pasuje do wierszy.
- access: dojazd do ważnego miejsca (szpital, szkoła, kościół, kładka): title („Dojazd do szpitala św. Łukasza”), to:
  krótka nazwa celu na drogowskaz („Szpital św. Łukasza”), t: jak dojechać.
- next: następny zapowiedziany etap (t: co się zmieni; d: data RRRR-MM-DD, gdy znana).
- milestones: d (RRRR-MM-DD lub null), t: plan, umowa, start, zmiana, opoznienie, koniec_plan, koniec; n: krótko.
- invest: pola tablicy budowy, gdy teksty je podają (Zakres, Inwestor, Wykonawca, Finansowanie, Wartość, Opóźnienie).
- kinds: dla każdego tekstu jego rodzaj w kronice: oficjalne (komunikat zarządcy), zmiana, opoznienie, zapowiedz,
  komunikacja, postep, ogolne.
- diff: czym ta odpowiedź różni się od poprzedniej poniżej: op = dodano / zmieniono / usunieto, what = co
  (pole i krótko treść), why = co to spowodowało, src = id tekstu. Pusta lista, gdy nic się nie zmieniło.
Bez myślników jako separatorów we własnym tekście: skrzyżowania „ / ”, zakresy „od … do …”.

Poprzednia odpowiedź (zachowaj jej sformułowania, gdy nic ich nie zmienia; null przy pierwszym razie):
{previous}

Teksty:
{texts}
"""
