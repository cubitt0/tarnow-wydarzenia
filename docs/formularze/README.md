# The owner's forms: own events and promotions

Two private Google Forms that only the site's owner can submit:

- **„Dodaj wydarzenie (prywatne)”**: an event of our own. It appears in the calendar, gets its own
  page and goes into every `.ics` feed, like an event from any source (`sources.yaml` → `redakcja`).
- **„Promocja wydarzenia”**: a banner above the calendar's list for an event that is already in the
  calendar. Its optional section 3 corrects the event itself: pictures, description, categories, title,
  dates, place, price, ticket link.

The build reads each form's response Sheet as a published CSV and keeps only rows sent from the owner's
Google account. Everyone else's rows are ignored.

Both forms already exist in the owner's account. They were built on 2026-12-09 by the two Apps
Scripts in this folder. This guide is the reference for what they contain, for building them again,
and for preparing a promotion that looks good.

Files in this folder:

| File | What it is |
|---|---|
| [`dodaj-wydarzenie.gs`](dodaj-wydarzenie.gs) | Apps Script that creates the event form and its Sheet, every question and help text included |
| [`promocja.gs`](promocja.gs) | the same for the promotion form |
| [`naglowek-wydarzenie.png`](naglowek-wydarzenie.png), [`naglowek-promocja.png`](naglowek-promocja.png) | form header images, 1600×400 (source: [`scripts/form-header.html`](../../scripts/form-header.html), re-render with `scripts/render_form_header.sh wydarzenie` / `promocja`) |
| [`baner-komputer.png`](baner-komputer.png), [`baner-telefon.png`](baner-telefon.png) | the banner, with each part labelled with the form field it comes from |

![event form header](naglowek-wydarzenie.png)
![promotion form header](naglowek-promocja.png)

Building both forms takes about 10 minutes with the scripts, or about 30 minutes by hand.

---

## 1. Event form: „Dodaj wydarzenie (prywatne)”

### 1.1 Create it

**With the script (recommended).**
1. Open <https://script.google.com> → **New project**.
2. Paste [`dodaj-wydarzenie.gs`](dodaj-wydarzenie.gs) and **Save**.
3. Run `createEventForm`. On the first run: **Review permissions** → your account → *Google hasn't
   verified this app* → **Advanced** → **Go to … (unsafe)** → **Allow**. The script is your own, so
   this is safe.
4. The execution log shows the form's and the Sheet's addresses. Run the script **once**: a second run
   creates a second form.
5. Apps Script cannot create a file-upload question, so add `Zdjęcia` by hand, right after
   `Strona organizatora` (the table below).

**By hand.**
1. <https://forms.google.com> → **Blank form**. Title: `Dodaj wydarzenie (prywatne)`. Do not link it
   anywhere.
2. Description:
   > Tylko dla redakcji. Wydarzenie trafi do kalendarza, na własną stronę i do kanałów .ics po najbliższej aktualizacji.
3. Add the questions in the table below, titles exactly as written (the build finds answers by
   title). The help text goes in each question's description (**⋮** → **Description**), word for word.

### 1.2 Settings (both ways)

- **Settings → Responses**
  - **Collect email addresses: Verified**: sign-in is required, and the account's real address is recorded.
  - **Allow response editing: On**: an edit changes the same Sheet row, and the next build uses it.
  - **Limit to 1 response: Off**.
- **Settings → Presentation**
  - Confirmation message:
    > Zapisane. Wydarzenie pojawi się po najbliższej aktualizacji kalendarza (codziennie ok. 12:00). Aby coś poprawić, edytuj tę odpowiedź.
  - **Show link to submit another response: On**.
- **Published → Responders → Manage → Responder view → Remove link** (it then reads "Restricted").
  Only people with access can open the form, which means only you. The build's own email check stays
  as a second lock.
- **Theme** (palette icon):
  - Header: upload [`naglowek-wydarzenie.png`](naglowek-wydarzenie.png).
  - Colour `#1C1B1A`, background "Light", font "Basic". The header tells you at a glance which of the
    two forms is open.

### 1.3 Questions

Every `Date` question: **⋮ → Include year: on**. Every `Time` question is "Time", not "Duration".

| # | Title | Type | Required | Validation / settings | Help text (verbatim) |
|---|---|---|---|---|---|
| 1 | `Tytuł` | Short answer | yes | Length → Maximum character count 120, error `Za długi tytuł` | `Pełny tytuł wydarzenia, bez daty, cudzysłowów i „ZAPRASZAMY”.` |
| 2 | `Data` | Date | yes | include year | `Dzień rozpoczęcia.` |
| 3 | `Godzina` | Time | no | — | `Godzina rozpoczęcia. Puste = wydarzenie całodniowe.` |
| 4 | `Data zakończenia` | Date | no | include year | `Dla wydarzeń wielodniowych.` |
| 5 | `Godzina zakończenia` | Time | no | — | `Opcjonalnie.` |
| 6 | `Miejsce` | Short answer | yes | — | `Nazwa miejsca, np. Teatr im. L. Solskiego.` |
| 7 | `Adres` | Short answer | no | — | `Ulica i numer: dzięki temu pinezka na mapie trafi dokładnie.` |
| 8 | `Miejscowość` | Short answer | yes | — | `Np. Tarnów.` |
| 9 | `Kategoria` | Dropdown | no | the 12 options below | `Główna kategoria: decyduje o kolorze. Puste = Inne.` |
| 10 | `Dodatkowe kategorie` | Checkboxes | no | the 12 options below | `Wydarzenie pojawi się też w tych kategoriach.` |
| 11 | `Opis` | Paragraph | no | — | `Co to jest i dla kogo; program, szczegóły, zasady wejścia. Pierwsze 1–2 zdania trafiają na baner, gdy wydarzenie jest promowane.` |
| 12 | `Cena` | Short answer | no | — | `Np. 40 zł, od 53 zł, wstęp wolny.` |
| 13 | `Link do biletów` | Short answer | no | Text → URL, error `Wklej pełny adres zaczynający się od https://` | `Bezpośrednio do sprzedaży tego wydarzenia, nie do strony głównej organizatora.` |
| 14 | `Strona organizatora` | Short answer | no | Text → URL, same error | `Strona tego wydarzenia u organizatora; pojawi się jako źródło. Puste = nasza strona wydarzenia.` |
| 15 | `Zdjęcia` | File upload | no | Allow only specific file types: **Image**; max **5** files; max **10 MB** | `Pierwsze to główny plakat. 1–3 obrazy, pionowe (4:5 lub 2:3), co najmniej 1400 px na dłuższym boku, JPG lub PNG. Bez zrzutów ekranu, zdjęć wydrukowanego plakatu i grafik z ramką.` |
| 16 | `Linki do zdjęć` | Paragraph | no | — | `Zamiast plików: bezpośrednie linki do obrazów (kończące się na .jpg, .png, .webp), jeden w linii. Te same wymagania co wyżej.` |
| 17 | `Odwołane` | Checkboxes | no | one option: `Tak` | `Zaznacz, edytując tę odpowiedź, gdy wydarzenie odwołano: zostanie w kalendarzu z oznaczeniem „odwołane”.` |
| 18 | `Usuń z kalendarza` | Checkboxes | no | one option: `Tak` | `Zaznacz, edytując tę odpowiedź, aby usunąć wydarzenie z kalendarza od najbliższej aktualizacji.` |

`Kategoria` and `Dodatkowe kategorie` options, exactly and in this order (they match `CATEGORIES` in
`src/tarnow_events/models.py`):
`Koncerty i muzyka`, `Teatr, kabaret, stand-up`, `Kino i film`, `Sport i rekreacja`, `Wystawy i muzea`,
`Dzieci i rodzina`, `Spotkania, wykłady, warsztaty, spacery`, `Imprezy, kluby, puby`,
`Festiwale, jarmarki, plenery`, `Uroczystości religijne i patriotyczne`, `Wycieczki, rajdy i pielgrzymki`,
`Inne`.

Adding the file-upload question shows "Let respondents upload files to Drive": **Continue**.

### 1.4 Sheet, CSV and pictures folder

1. **Responses → Link to Sheets → Create a new spreadsheet.** The script has already done this.
2. In the Sheet: **File → Settings**:
   - **Locale: Polska**, so dates read as `5.12.2026`;
   - **Time zone: (GMT+01:00) Warsaw**.
3. **File → Share → Publish to web**:
   - choose the responses tab (in a Polish Sheet it is called `Liczba odpowiedzi: 1`), not "Entire document";
   - choose **Comma-separated values (.csv)**;
   - **Publish** → **OK**.
   Copy the address: it is the `TE_PRIVATE_EVENTS_CSV` secret (section 3). Never paste it into any file
   in the repository.
4. Drive: the folder `Dodaj wydarzenie (prywatne) (File responses)` → **Share → General access:
   Anyone with the link → Viewer**. Without this the build cannot download uploaded pictures. They are
   then skipped, never published as Drive links.

`Zdjęcia` was added after the Sheet was linked, so it is the Sheet's last column. That does not
matter: the build finds columns by title.

---

## 2. Promotion form: „Promocja wydarzenia”

Only three answers are required: the event's link and the promotion's first and last day. The banner
takes everything else from the event. Section 2 changes only the banner. Section 3 corrects the
event itself, everywhere.

### 2.1 Create it

Same as 1.1, with [`promocja.gs`](promocja.gs) and the function `createPromoForm`. Add `Zdjęcia` by hand as
the **first question of section 3** (row 8 below).

By hand: title `Promocja wydarzenia`, description:
> Tylko dla redakcji. Baner pojawia się nad listą wydarzeń w dniach promocji. Przed wysłaniem przeczytaj „Jak przygotować promocję” w instrukcji.

### 2.2 Settings

As 1.2, except:
- Confirmation message:
  > Zapisane. Poprawki wydarzenia pojawią się w najbliższej aktualizacji (ok. 12:00), baner – w aktualizacji dzień przed początkiem promocji. Sprawdź wcześniej poleceniem promo-check.
- Header: [`naglowek-promocja.png`](naglowek-promocja.png).

### 2.3 Questions, in three sections

Sections are added with the **Add section** icon. Every `Date` question: include year.

**Section 1 `Promocja`.** Section description:
> Wystarczą te trzy pola: baner weźmie z wydarzenia tytuł, datę, miejsce, zdjęcia, opis, kategorię i link do biletów. Dwie kolejne sekcje są opcjonalne.

| # | Title | Type | Req. | Validation / settings | Help text (verbatim) |
|---|---|---|---|---|---|
| 1 | `Wydarzenie` | Short answer | yes | Text → URL | `Adres strony wydarzenia w naszym kalendarzu: otwórz wydarzenie → „Zobacz szczegóły” → skopiuj adres z paska przeglądarki. Np. https://tarnow-wydarzenia.pl/wydarzenie/2026-12-05/byc-jak-krawczyk/` |
| 2 | `Początek promocji` | Date | yes | — | `Pierwszy dzień z banerem. Najlepiej 7–14 dni przed wydarzeniem.` |
| 3 | `Koniec promocji` | Date | yes | — | `Ostatni dzień z banerem, zwykle dzień wydarzenia.` |

**Section 2 `Baner (opcjonalnie)`.** Section description:
> Te pola zmieniają tylko baner, nie wydarzenie.

| # | Title | Type | Req. | Validation / settings | Help text (verbatim) |
|---|---|---|---|---|---|
| 4 | `Krótki tytuł na baner` | Short answer | no | Length → Maximum character count 40 | `Gdy tytuł wydarzenia jest za długi na baner. Do 20 znaków mieści się w całości na telefonie. Bez cudzysłowów, dat i „ZAPRASZAMY”. Puste = tytuł wydarzenia.` |
| 5 | `Tekst na baner` | Paragraph | no | Length → Maximum character count 170 | `1–2 pełne zdania: co to jest i dlaczego warto przyjść. Bez daty i miejsca (baner pokazuje je sam), bez emoji, hasztagów i wielkich liter. Na telefonach niewidoczny. Puste = początek opisu wydarzenia.` |
| 6 | `Kolejność` | Short answer | no | Number → Whole number | `Gdy trwa kilka promocji naraz: mniejsza liczba = wyświetlana wcześniej. Puste = 0.` |
| 7 | `Wyłącz` | Checkboxes | no | one option: `Tak` | `Zaznacz, edytując tę odpowiedź, aby zdjąć baner od najbliższej aktualizacji. Poprawki wydarzenia zostają.` |

**Section 3 `Popraw wydarzenie (opcjonalnie)`.** Section description:
> Wypełnij tylko to, co chcesz zmienić: puste pole nic nie zmienia. Poprawka obowiązuje wszędzie (w kalendarzu, na stronie wydarzenia, w plikach .ics i na banerze) od najbliższej aktualizacji, dopóki ta odpowiedź istnieje, także przed początkiem i po końcu promocji. Aby cofnąć poprawkę, wyczyść pole w edycji odpowiedzi.

| # | Title | Type | Req. | Validation / settings | Help text (verbatim) |
|---|---|---|---|---|---|
| 8 | `Zdjęcia` | File upload | no | Image; max 5 files; max 10 MB | `Zastępują zdjęcia wydarzenia wszędzie; pierwsze to główny plakat. 1–3 obrazy, pionowe (4:5 lub 2:3), co najmniej 1400 px na dłuższym boku, JPG lub PNG. Mniejsze niż 800 px nie zostaną użyte. Bez zrzutów ekranu, zdjęć wydrukowanego plakatu i grafik z ramką.` |
| 9 | `Linki do zdjęć` | Paragraph | no | — | `Zamiast plików: bezpośrednie linki do obrazów (kończące się na .jpg, .png, .webp), jeden w linii. Te same wymagania co wyżej.` |
| 10 | `Opis` | Paragraph | no | — | `Pełny opis zamiast opisu ze źródła.` |
| 11 | `Kategoria` | Dropdown | no | the 12 options of 1.3 | `Główna kategoria: decyduje o kolorze. Razem z dodatkowymi zastępuje kategorie wydarzenia.` |
| 12 | `Dodatkowe kategorie` | Checkboxes | no | the 12 options of 1.3 | `Wydarzenie pojawi się też w tych kategoriach.` |
| 13 | `Tytuł` | Short answer | no | Length → Maximum character count 120, error `Za długi tytuł` | `Nowy tytuł wydarzenia (wszędzie). Adres strony wydarzenia zostaje.` |
| 14 | `Data` | Date | no | — | `Nowa data rozpoczęcia. Godzina zostaje, jeśli jej nie zmienisz.` |
| 15 | `Godzina` | Time | no | — | `Nowa godzina rozpoczęcia. Data zostaje, jeśli jej nie zmienisz.` |
| 16 | `Data zakończenia` | Date | no | — | `Dla wydarzeń wielodniowych. Puste = koniec przesuwa się razem z początkiem.` |
| 17 | `Godzina zakończenia` | Time | no | — | `Puste = koniec przesuwa się razem z początkiem.` |
| 18 | `Cały dzień` | Checkboxes | no | one option: `Tak` | `Wydarzenie bez godziny, np. kiermasz przez cały dzień.` |
| 19 | `Miejsce` | Short answer | no | — | `Nazwa miejsca, np. Teatr im. L. Solskiego. Nowe miejsce bez adresu usuwa stary adres.` |
| 20 | `Adres` | Short answer | no | — | `Ulica i numer.` |
| 21 | `Miejscowość` | Short answer | no | — | `Np. Tarnów.` |
| 22 | `Cena` | Short answer | no | — | `Np. 40 zł, od 53 zł, wstęp wolny.` |
| 23 | `Link do biletów` | Short answer | no | Text → URL | `Bezpośrednio do sprzedaży tego wydarzenia, nie do strony głównej organizatora.` |
| 24 | `Strona organizatora` | Short answer | no | Text → URL | `Strona tego wydarzenia u organizatora; pojawi się jako pierwsze źródło.` |

Validation error texts:
- URL: `Wklej pełny adres zaczynający się od https://`
- length: `Za długie: baner tego nie zmieści` (on `Tytuł`: `Za długi tytuł`)
- number: `Wpisz liczbę całkowitą`

Google Forms cannot check that the end is not before the start. The build skips such a row, and
`promo-check` reports it.

### 2.4 Sheet, CSV and pictures folder

As 1.4. The CSV address is the `TE_PROMO_CSV` secret. The folder is
`Promocja wydarzenia (File responses)`.

---

## 3. Secrets

Set once per repository. Each command asks for the value, and the value is not saved in shell history:

```sh
gh secret set TE_PRIVATE_EVENTS_CSV   # CSV address from 1.4
gh secret set TE_PROMO_CSV            # CSV address from 2.4
gh secret set TE_OWNER_EMAIL          # the Google account you submit the forms from
```

The workflow passes them to the "Build feeds" step only (`.github/workflows/build.yml`).

For local runs (`promo-check`, `scripts/preview.py`), put the same three lines in `.env`. It is
git-ignored. Never put them in `.env.example`.

---

## 4. Jak przygotować promocję (what the banner does with each field)

![the banner on a computer, labelled](baner-komputer.png)

![the banner on a phone, labelled](baner-telefon.png)

On a phone the banner has no category tag and no banner text: the picture and the title do the work. A title
of up to 20 characters always fits in two lines there; longer ones are cut, depending on their words.

| Banner part | Where it comes from | Space it gets | Guidance |
|---|---|---|---|
| Picture, computer | The event's pictures, or `Zdjęcia` from section 3, which replace them everywhere. | Right 44 % of the banner, about 330 px tall. Shown whole, never cropped. Its blurred colours fill the banner's background. | Upright poster, 4:5 or 2:3. At least 1400 px on the longer side: copies are made at 1400 px, and under 800 px is rejected. Strong, saturated colours tint the background best; a mostly white poster gives a grey banner. |
| Picture, phone | As above. | A 112 px wide thumbnail. | The subject must read at thumbnail size: a face, a logo or a big title, not small print. |
| More pictures | As above. | Each picture shows for 4.5 s, crossfading. | 1–3. A second picture can be a photo of the performers or of the previous edition, not another version of the same poster. |
| Title | `Krótki tytuł na baner`, else the event's title (or `Tytuł` from section 3). | 56 px condensed capitals. About 20 characters per line on computers; at most 2 lines (about 13 characters each) on phones. | 20 characters or fewer is ideal, 40 at most. Shorten a long source title for the banner ("Koncert zespołu X w ramach cyklu Y" → "X"). Correct it with `Tytuł` only when it is wrong everywhere. |
| Category tag and colour | The event's first category, or `Kategoria` from section 3. | One tag on computers. | Check that the colour fits the poster; the main category decides it. |
| Banner text | `Tekst na baner`, else the first sentences of the event's description (or of `Opis`). | 3 lines (about 170 characters) on computers; hidden on phones. | One or two full sentences ending with a full stop: what it is and why go. No date or place, no emoji, hashtags or capitals. |
| Date, time, place | The event, or section 3. | One line under the title. | Check them on the event's page before promoting. If they are wrong, fix them in section 3. |
| Buttons | "Zobacz wydarzenie" always; "Kup bilet" when the event (or section 3) has a ticket link. | — | A ticket link straight to this event's sale page, not the organiser's home page. |
| Several promotions | — | Each stays at least 7 s, longer with more pictures. ‹ › and swipe switch by hand. | At most 3–4 at the same time; with more, each one is seen less. `Kolejność` puts the most important first. |

What makes a promotion look cheap, and so should be avoided:
- screenshots (phone status bar, browser frame), photos of a printed poster or of a screen;
- small pictures enlarged, collages, white or black borders, watermarks;
- landscape banners full of small text;
- a title in quotes or capitals with exclamation marks, "ZAPRASZAMY", a date repeated in the title;
- an event with a wrong time or place, or without a ticket link when tickets are sold.

Checklist before sending:
1. Open the event's page: date, time, place, poster, description and category. Anything wrong goes
   into section 3.
2. The poster is sharp and upright. If not, put a better one into `Zdjęcia` (section 3).
3. The title fits in 20 characters, or `Krótki tytuł na baner` is set.
4. `Tekst na baner` is 1–2 full sentences, or the description's start reads well on its own.
5. The ticket link opens this event's sale.

How visitors see it:
- The banner shows on the promotion's days, by the visitor's own date.
- It enters the site in the noon build the day before `Początek promocji`.
- With several promotions it switches on its own; ‹ ›, the dots, swipe and the ← → keys switch by
  hand, which stops the automatic switching for that page view.
- **✕** closes all promotions until the visitor closes the browser.

---

## 5. Jak sprawdzić

**Own events**, with the three values in `.env`. This prints each event the build would publish:

```sh
docker compose run --rm scraper check redakcja
```

**Promotions.** The banner appears in the build the day before `Początek promocji`, and corrections
appear in the next build. To see what the build will do now:

```sh
docker compose run --rm scraper promo-check
```

It checks the rows against the live site's page archive. `--site` checks another copy of the site.
It publishes nothing and makes no map lookups. Example:

```text
Promocje: 2 wierszy właściciela z wydarzeniem w kalendarzu (https://tarnow-wydarzenia.pl).
  ! wiersz 4: nie ma w kalendarzu wydarzenia „wydarzenie/2026-01-01/nie-ma/”

Wiersz 2 · Być jak Krawczyk · /wydarzenie/2027-01-21/byc-jak-krawczyk/
  promocja: 09.12.2026 – 21.01.2027 · baner widoczny dziś
  baner: tytuł „Być jak Krawczyk” (16 znaków) · tekst: 42 znaków
  zmiana: cena: od 53,00 pln → 99 zł
  zmiana: termin: 21.01.2027 18:00 – 21.01.2027 19:30 → 21.01.2027 20:30 – 21.01.2027 22:00
  zmiana: zdjęcia: 1 z formularza
  zdjęcie 1: 300×200 – za małe
  zdjęcie 2: 1000×1500 – użyte
  uwaga: pominięte zdjęcia z formularza: 1 (za małe lub nie do pobrania)

Wiersz 3 · Akademicka Liga Wspinaczkowa – druga edycja · /wydarzenie/2026-12-12/akademicka-liga-wspinaczkowa-druga-edycja/
  promocja: 10.12.2026 – 20.12.2026 · baner od jutra
  baner: tytuł „Akademicka Liga Wspinaczkowa – druga edycja” (43 znaków) · tekst: 147 znaków
  uwaga: tytuł na banerze ma 43 znaków (na telefonie mieści się 20)
```

Fix the response (edit it in the form) and run the check again.

**The whole site, locally, from live data, without fetching any source:**

```sh
docker compose run --rm -e TE_PUBLIC_BASE_URL=http://localhost:8091 \
  -v ./scripts:/app/scripts:ro --entrypoint python scraper scripts/preview.py
python3 -m http.server 8091 --directory public   # → http://localhost:8091
```

---

## 6. Edycja i usuwanie

- **To change anything**, edit your response: the form's **Responses** tab → the response → edit, or
  the link in the confirmation email. The next build uses the edited row.
- **An own event:**
  - tick `Odwołane` to keep it in the calendar marked cancelled;
  - tick `Usuń z kalendarza` to take it out. The row can stay.
- **A promotion:**
  - tick `Wyłącz` to take the banner down;
  - or set `Koniec promocji` to yesterday.
  Either way the corrections from section 3 stay while the row exists. To undo a correction, clear
  that field.
- **Deleting a response** in the form does not delete its Sheet row: delete the row in the Sheet.

---

## 7. Co jest publiczne

- **Public:** the published events (title, date, place, description, pictures as our own copies,
  price, ticket link, organiser's page), the promotions that are live or start tomorrow, and the
  corrections, since they become part of the event.
- **Never public:** the two Sheet addresses, your email, and Drive links to your pictures. The build
  publishes only its own copies of the pictures. A picture it cannot copy is left out, and the log
  names it only by a short hash.
- **The published CSVs** can be read by anyone who has their address, so keep the addresses secret.
  They live only in the GitHub secrets and your `.env`.

---

## 8. Gdy coś nie działa

| What you see | Likely cause | What to do |
|---|---|---|
| An event or promotion does not appear at all | The row was sent from another Google account, or `TE_OWNER_EMAIL` does not match | Send it from the account in `TE_OWNER_EMAIL`; `check redakcja` / `promo-check` show what the build sees |
| `promo-check`: „nie ma w kalendarzu wydarzenia” | The link was copied from the source or from the calendar's address bar with `#e=…`, not from the event's own page; or the event is over | Open the event → „Zobacz szczegóły” → copy that address |
| A picture is not shown | The Drive folder is not shared "anyone with the link"; the picture is under 800 px (promotion); or it is HEIC and could not be read | Share the folder (1.4); upload a larger JPG or PNG; `promo-check` shows each picture's size |
| The old picture stays | None of the new pictures could be used | `promo-check` → „zdjęcie N: … – za małe / nie do pobrania” |
| The banner shows a day late or early | It follows the visitor's local date and enters the site in the build the day before | Wait for the noon build; check `Początek promocji` |
| The status page shows „arkusz nieczytelny” | The Sheet was unpublished or the CSV address changed | Publish again (1.4 / 2.4) and update the secret |
