/**
 * Creates the "Dodaj wydarzenie (prywatne)" Google Form and its response Sheet
 * (specifications/private-forms-promo/private-forms-promo.plan.md, Owner setup A).
 *
 * Run once at https://script.google.com (paste → Run createEventForm).
 * Apps Script cannot create a "File upload" question: add `Zdjęcia` by hand afterwards, right after
 * `Strona organizatora`: Image only, max 5 files, max 10 MB.
 * Then: Published → Responders → Manage → Responder view: Remove link (only the owner can respond);
 * Sheet → File → Share → Publish to web → the responses tab → CSV (the address goes into the
 * TE_PRIVATE_EVENTS_CSV secret, never into the repository); Drive folder
 * "Dodaj wydarzenie (prywatne) (File responses)" → anyone with the link can view.
 */
function createEventForm() {
  const CATS = [
    'Koncerty i muzyka', 'Teatr, kabaret, stand-up', 'Kino i film', 'Sport i rekreacja', 'Wystawy i muzea',
    'Dzieci i rodzina', 'Spotkania, wykłady, warsztaty, spacery', 'Imprezy, kluby, puby',
    'Festiwale, jarmarki, plenery', 'Uroczystości religijne i patriotyczne', 'Wycieczki, rajdy i pielgrzymki', 'Inne',
  ];
  const url = () => FormApp.createTextValidation()
    .setHelpText('Wklej pełny adres zaczynający się od https://').requireTextIsUrl().build();

  const form = FormApp.create('Dodaj wydarzenie (prywatne)');
  form.setDescription('Tylko dla redakcji. Wydarzenie trafi do kalendarza, na własną stronę i do kanałów .ics ' +
    'po najbliższej aktualizacji.');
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
  form.setConfirmationMessage('Zapisane. Wydarzenie pojawi się po najbliższej aktualizacji kalendarza ' +
    '(codziennie ok. 12:00). Aby coś poprawić, edytuj tę odpowiedź.');

  form.addTextItem().setTitle('Tytuł').setRequired(true)
    .setValidation(FormApp.createTextValidation().setHelpText('Za długi tytuł').requireTextLengthLessThanOrEqualTo(120).build())
    .setHelpText('Pełny tytuł wydarzenia, bez daty, cudzysłowów i „ZAPRASZAMY”.');
  form.addDateItem().setTitle('Data').setRequired(true).setIncludesYear(true).setHelpText('Dzień rozpoczęcia.');
  form.addTimeItem().setTitle('Godzina').setHelpText('Godzina rozpoczęcia. Puste = wydarzenie całodniowe.');
  form.addDateItem().setTitle('Data zakończenia').setIncludesYear(true).setHelpText('Dla wydarzeń wielodniowych.');
  form.addTimeItem().setTitle('Godzina zakończenia').setHelpText('Opcjonalnie.');
  form.addTextItem().setTitle('Miejsce').setRequired(true).setHelpText('Nazwa miejsca, np. Teatr im. L. Solskiego.');
  form.addTextItem().setTitle('Adres').setHelpText('Ulica i numer: dzięki temu pinezka na mapie trafi dokładnie.');
  form.addTextItem().setTitle('Miejscowość').setRequired(true).setHelpText('Np. Tarnów.');
  form.addListItem().setTitle('Kategoria').setChoiceValues(CATS)
    .setHelpText('Główna kategoria: decyduje o kolorze. Puste = Inne.');
  form.addCheckboxItem().setTitle('Dodatkowe kategorie').setChoiceValues(CATS)
    .setHelpText('Wydarzenie pojawi się też w tych kategoriach.');
  form.addParagraphTextItem().setTitle('Opis')
    .setHelpText('Co to jest i dla kogo; program, szczegóły, zasady wejścia. Pierwsze 1–2 zdania trafiają na baner, ' +
      'gdy wydarzenie jest promowane.');
  form.addTextItem().setTitle('Cena').setHelpText('Np. 40 zł, od 53 zł, wstęp wolny.');
  form.addTextItem().setTitle('Link do biletów').setValidation(url())
    .setHelpText('Bezpośrednio do sprzedaży tego wydarzenia, nie do strony głównej organizatora.');
  form.addTextItem().setTitle('Strona organizatora').setValidation(url())
    .setHelpText('Strona tego wydarzenia u organizatora; pojawi się jako źródło. Puste = nasza strona wydarzenia.');
  // `Zdjęcia` (file upload) goes here, by hand.
  form.addParagraphTextItem().setTitle('Linki do zdjęć')
    .setHelpText('Zamiast plików: bezpośrednie linki do obrazów (kończące się na .jpg, .png, .webp), jeden w linii. ' +
      'Te same wymagania co wyżej.');
  form.addCheckboxItem().setTitle('Odwołane').setChoiceValues(['Tak'])
    .setHelpText('Zaznacz, edytując tę odpowiedź, gdy wydarzenie odwołano: zostanie w kalendarzu z oznaczeniem „odwołane”.');
  form.addCheckboxItem().setTitle('Usuń z kalendarza').setChoiceValues(['Tak'])
    .setHelpText('Zaznacz, edytując tę odpowiedź, aby usunąć wydarzenie z kalendarza od najbliższej aktualizacji.');

  // Responses go to a Sheet with Polish dates (5.12.2026) and Warsaw time.
  const ss = SpreadsheetApp.create('Dodaj wydarzenie (odpowiedzi)');
  ss.setSpreadsheetLocale('pl_PL');
  ss.setSpreadsheetTimeZone('Europe/Warsaw');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, ss.getId());

  Logger.log('Formularz (edycja): ' + form.getEditUrl());
  Logger.log('Arkusz: ' + ss.getUrl());
}
