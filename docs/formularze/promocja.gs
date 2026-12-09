/**
 * Creates the "Promocja wydarzenia" Google Form and its response Sheet
 * (specifications/private-forms-promo/private-forms-promo.plan.md, Owner setup B).
 *
 * Run once at https://script.google.com (New project → paste → Run createPromoForm).
 * Apps Script cannot create a "File upload" question: add `Zdjęcia` by hand afterwards, as the first
 * question of section 3 ("Popraw wydarzenie"): Image only, max 5 files, max 10 MB.
 * Then: Sheet → File → Share → Publish to web → the responses tab → CSV (the address goes into the
 * TE_PROMO_CSV secret, never into the repository).
 */
function createPromoForm() {
  const CATS = [
    'Koncerty i muzyka', 'Teatr, kabaret, stand-up', 'Kino i film', 'Sport i rekreacja', 'Wystawy i muzea',
    'Dzieci i rodzina', 'Spotkania, wykłady, warsztaty, spacery', 'Imprezy, kluby, puby',
    'Festiwale, jarmarki, plenery', 'Uroczystości religijne i patriotyczne', 'Wycieczki, rajdy i pielgrzymki', 'Inne',
  ];
  const url = () => FormApp.createTextValidation()
    .setHelpText('Wklej pełny adres zaczynający się od https://').requireTextIsUrl().build();
  const maxText = (n, msg) => FormApp.createTextValidation()
    .setHelpText(msg).requireTextLengthLessThanOrEqualTo(n).build();
  const maxPara = (n, msg) => FormApp.createParagraphTextValidation()
    .setHelpText(msg).requireTextLengthLessThanOrEqualTo(n).build();
  const whole = () => FormApp.createTextValidation()
    .setHelpText('Wpisz liczbę całkowitą').requireWholeNumber().build();

  const form = FormApp.create('Promocja wydarzenia');
  form.setDescription('Tylko dla redakcji. Baner pojawia się nad listą wydarzeń w dniach promocji. ' +
    'Przed wysłaniem przeczytaj „Jak przygotować promocję” w instrukcji.');
  // Verified email: the build accepts rows from TE_OWNER_EMAIL only.
  try {
    form.setEmailCollectionType(FormApp.EmailCollectionType.VERIFIED);
  } catch (e) {
    form.setCollectEmail(true);
    Logger.log('Set "Collect email addresses: Verified" by hand (' + e + ')');
  }
  form.setAllowResponseEdits(true);
  form.setLimitOneResponsePerUser(false);
  form.setShowLinkToRespondAgain(true);
  form.setPublishingSummary(false);
  form.setConfirmationMessage('Zapisane. Poprawki wydarzenia pojawią się w najbliższej aktualizacji (ok. 12:00), ' +
    'baner – w aktualizacji dzień przed początkiem promocji. Sprawdź wcześniej poleceniem promo-check.');

  // Section 1: Promocja (required)
  form.addSectionHeaderItem().setTitle('Promocja')
    .setHelpText('Wystarczą te trzy pola: baner weźmie z wydarzenia tytuł, datę, miejsce, zdjęcia, opis, ' +
      'kategorię i link do biletów. Dwie kolejne sekcje są opcjonalne.');
  form.addTextItem().setTitle('Wydarzenie').setRequired(true).setValidation(url())
    .setHelpText('Adres strony wydarzenia w naszym kalendarzu: otwórz wydarzenie → „Zobacz szczegóły” → ' +
      'skopiuj adres z paska przeglądarki. Np. https://tarnow-wydarzenia.pl/wydarzenie/2026-12-05/byc-jak-krawczyk/');
  form.addDateItem().setTitle('Początek promocji').setRequired(true).setIncludesYear(true)
    .setHelpText('Pierwszy dzień z banerem. Najlepiej 7–14 dni przed wydarzeniem.');
  form.addDateItem().setTitle('Koniec promocji').setRequired(true).setIncludesYear(true)
    .setHelpText('Ostatni dzień z banerem, zwykle dzień wydarzenia.');

  // Section 2: Baner (optional, banner only)
  form.addPageBreakItem().setTitle('Baner (opcjonalnie)')
    .setHelpText('Te pola zmieniają tylko baner, nie wydarzenie.');
  form.addTextItem().setTitle('Krótki tytuł na baner').setValidation(maxText(40, 'Za długie: baner tego nie zmieści'))
    .setHelpText('Gdy tytuł wydarzenia jest za długi na baner. Do 26 znaków mieści się w całości na telefonie. ' +
      'Bez cudzysłowów, dat i „ZAPRASZAMY”. Puste = tytuł wydarzenia.');
  form.addParagraphTextItem().setTitle('Tekst na baner').setValidation(maxPara(170, 'Za długie: baner tego nie zmieści'))
    .setHelpText('1–2 pełne zdania: co to jest i dlaczego warto przyjść. Bez daty i miejsca (baner pokazuje je sam), ' +
      'bez emoji, hasztagów i wielkich liter. Na telefonach niewidoczny. Puste = początek opisu wydarzenia.');
  form.addTextItem().setTitle('Kolejność').setValidation(whole())
    .setHelpText('Gdy trwa kilka promocji naraz: mniejsza liczba = wyświetlana wcześniej. Puste = 0.');
  form.addCheckboxItem().setTitle('Wyłącz').setChoiceValues(['Tak'])
    .setHelpText('Zaznacz, edytując tę odpowiedź, aby zdjąć baner od najbliższej aktualizacji. Poprawki wydarzenia zostają.');

  // Section 3: Popraw wydarzenie (optional, corrects the event everywhere). `Zdjęcia` (file upload) goes first, by hand.
  form.addPageBreakItem().setTitle('Popraw wydarzenie (opcjonalnie)')
    .setHelpText('Wypełnij tylko to, co chcesz zmienić: puste pole nic nie zmienia. Poprawka obowiązuje wszędzie ' +
      '(w kalendarzu, na stronie wydarzenia, w plikach .ics i na banerze) od najbliższej aktualizacji, dopóki ta ' +
      'odpowiedź istnieje, także przed początkiem i po końcu promocji. Aby cofnąć poprawkę, wyczyść pole w edycji odpowiedzi.');
  form.addParagraphTextItem().setTitle('Linki do zdjęć')
    .setHelpText('Zamiast plików: bezpośrednie linki do obrazów (kończące się na .jpg, .png, .webp), jeden w linii. ' +
      'Te same wymagania co wyżej.');
  form.addParagraphTextItem().setTitle('Opis').setHelpText('Pełny opis zamiast opisu ze źródła.');
  form.addListItem().setTitle('Kategoria').setChoiceValues(CATS)
    .setHelpText('Główna kategoria: decyduje o kolorze. Razem z dodatkowymi zastępuje kategorie wydarzenia.');
  form.addCheckboxItem().setTitle('Dodatkowe kategorie').setChoiceValues(CATS)
    .setHelpText('Wydarzenie pojawi się też w tych kategoriach.');
  form.addTextItem().setTitle('Tytuł').setValidation(maxText(120, 'Za długi tytuł'))
    .setHelpText('Nowy tytuł wydarzenia (wszędzie). Zmienia też adres strony wydarzenia.');
  form.addDateItem().setTitle('Data').setIncludesYear(true)
    .setHelpText('Nowa data rozpoczęcia. Godzina zostaje, jeśli jej nie zmienisz.');
  form.addTimeItem().setTitle('Godzina').setHelpText('Nowa godzina rozpoczęcia. Data zostaje, jeśli jej nie zmienisz.');
  form.addDateItem().setTitle('Data zakończenia').setIncludesYear(true)
    .setHelpText('Dla wydarzeń wielodniowych. Puste = koniec przesuwa się razem z początkiem.');
  form.addTimeItem().setTitle('Godzina zakończenia').setHelpText('Puste = koniec przesuwa się razem z początkiem.');
  form.addCheckboxItem().setTitle('Cały dzień').setChoiceValues(['Tak'])
    .setHelpText('Wydarzenie bez godziny, np. kiermasz przez cały dzień.');
  form.addTextItem().setTitle('Miejsce')
    .setHelpText('Nazwa miejsca, np. Teatr im. L. Solskiego. Nowe miejsce bez adresu usuwa stary adres.');
  form.addTextItem().setTitle('Adres').setHelpText('Ulica i numer.');
  form.addTextItem().setTitle('Miejscowość').setHelpText('Np. Tarnów.');
  form.addTextItem().setTitle('Cena').setHelpText('Np. 40 zł, od 53 zł, wstęp wolny.');
  form.addTextItem().setTitle('Link do biletów').setValidation(url())
    .setHelpText('Bezpośrednio do sprzedaży tego wydarzenia, nie do strony głównej organizatora.');
  form.addTextItem().setTitle('Strona organizatora').setValidation(url())
    .setHelpText('Strona tego wydarzenia u organizatora; pojawi się jako pierwsze źródło.');

  // Responses go to a Sheet with Polish dates (5.12.2026) and Warsaw time.
  const ss = SpreadsheetApp.create('Promocja wydarzenia (odpowiedzi)');
  ss.setSpreadsheetLocale('pl_PL');
  ss.setSpreadsheetTimeZone('Europe/Warsaw');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, ss.getId());

  Logger.log('Formularz (edycja): ' + form.getEditUrl());
  Logger.log('Arkusz: ' + ss.getUrl());
}
