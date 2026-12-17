"""Descriptions in a little Markdown (mdtext.py): blocks, the page's HTML, plain text for calendars and meta tags."""
from tarnow_events.mdtext import blocks, desc_html, plain

AI = """Koncert Muzyki Filmowej prezentuje słynne motywy z dramatów, komedii i filmów akcji. Występuje orkiestra **MAXIMUS** pod dyrekcją **Michała Kocimskiego**.

### Program

- utwory z *Rocky* i *Titanic*
- *Mam tę moc* z filmu *Kraina lodu*"""


def test_blocks_paragraphs_headings_lists():
    assert [k for k, _ in blocks(AI)] == ["p", "h", "ul"]
    assert blocks("### Zapisy\n- do piątku\n- przez ActiveNow")[0] == ("h", "Zapisy")
    # a source's "- a\n\n- b" is one list; its "* " items too; the line before a list stays a paragraph
    src = "Wyjazd będzie okazją, żeby:\n\n- odpuścić,\n\n- poczuć spokój,\n\n* zebrać energię."
    assert blocks(src) == [("p", "Wyjazd będzie okazją, żeby:"), ("ul", ["odpuścić,", "poczuć spokój,", "zebrać energię."])]
    assert blocks("Kategorie:\n- mini\n- junior") == [("p", "Kategorie:"), ("ul", ["mini", "junior"])]
    assert blocks("Linia\ndruga linia") == [("p", "Linia\ndruga linia")]


def test_desc_html():
    html = desc_html(AI, more='<a class="more">Czytaj dalej</a>', cat="koncerty")
    assert html.startswith('<div class="desc" data-c="koncerty"><p><span class="ini">K</span>oncert')
    assert "<strong>MAXIMUS</strong>" in html and "<em>Kraina lodu</em>" in html
    assert '<h3 class="dh">Program</h3><ul><li>utwory z <em>Rocky</em> i <em>Titanic</em></li>' in html
    assert html.endswith('<a class="more">Czytaj dalej</a></div>')
    assert desc_html("") == "" and desc_html("\n\n") == ""


def test_drop_cap_and_no_bold_paragraph():
    long = "Spektakl o związkach, w których szczerość szybko zamienia się w pole minowe, a bohaterowie przekonują się, że nie wiedzą wszystkiego."
    assert '<span class="ini">S</span>' in desc_html(long)
    # a quote before the first letter is kept, set apart to hang in the margin
    assert '<span class="ini"><span class="q">„</span>P</span>rawda”' in desc_html("„Prawda” " + long)
    assert "ini" not in desc_html("Krótki opis wydarzenia.")  # beside a single line it would stick out
    for start in ("XXIV Otwarte Mistrzostwa", "MOSiR zaprasza", "2026 rok"):
        assert "ini" not in desc_html(f"{start} {long}")
    # no paragraph is set in bold, short or long: a one-paragraph description would be bold from end to end
    assert 'class="lead"' not in desc_html("Krótki opis wydarzenia.") + desc_html(long * 3)
    # an unmatched "**" (a text cut by the page) disappears; a lone asterisk in a source's text stays
    assert "**" not in desc_html("Koncert zespołu **Kult i przyjaciele…") and "5 * 3" in desc_html("Wynik 5 * 3 i tyle.")


def test_links_are_escaped_and_linkified():
    from tarnow_events.seo import _linkify

    html = desc_html('Zapisy: https://activenow.io/x "**ważne**" <b>', _linkify)
    assert '<a href="https://activenow.io/x"' in html and "&lt;b&gt;" in html and "<strong>ważne</strong>" in html


def test_plain():
    assert plain(AI) == ("Koncert Muzyki Filmowej prezentuje słynne motywy z dramatów, komedii i filmów akcji. Występuje "
                         "orkiestra MAXIMUS pod dyrekcją Michała Kocimskiego.\n\nProgram\n\n• utwory z Rocky i Titanic\n"
                         "• Mam tę moc z filmu Kraina lodu")
    assert plain(None) is None and plain("Zwykły tekst.") == "Zwykły tekst."


def test_phone_numbers_and_emails():
    import re

    from tarnow_events.mdtext import CONTACT, digits, phone_label

    def found(text):
        return [(m[1] or re.sub(r"\D", "", m[3])) for m in CONTACT.finditer(digits(text))]

    # how the sources write them (all seen in real descriptions)
    assert found("nr telefonu 794698074.") == ["794698074"]
    assert found("pod numerem 602 794 991 lub 795-095-519, 696 074 055") == ["602794991", "795095519", "696074055"]
    assert found("tel. 14 656 09 62 ; tel.: +48 14 633 46 04; (14) 630 03 50") == ["146560962", "146334604", "146300350"]
    assert found("rezerwacje. tel: 𝟓𝟏𝟓 𝟐𝟔𝟐 𝟔𝟕𝟒") == ["515262674"] and found("kasa@csm.tarnow.pl.") == ["kasa@csm.tarnow.pl"]
    # what is not a phone number
    for text in ("12.12.2026 (sobota)", "33-100 Tarnów", "Filia nr 17, ul. Krakowska 4", "w latach 1848-49",
                 "konto 12 1020 3456 0000 7890 1234 5678", "id=1157789613499995", "od 1 500 000 zł", "godz. 12:00-15:00"):
        assert found(text) == [], text
    assert phone_label(None, "794698074") == "794 698 074" and phone_label("+48 ", "146334604") == "+48 14 633 46 04"


def test_contacts_in_the_description():
    from tarnow_events.seo import _linkify

    text = ("Zapisy: 794698074 albo kasa@csm.tarnow.pl.\n\n- telefon 794 698 074 (ten sam)\n- strona https://x.pl/e/123456789\n\n"
            "Rezerwacje: (14) 630 03 50")
    html = desc_html(text, _linkify, more='<a class="more">Czytaj dalej</a>')
    # in the text: a button that copies (the number written as people write it)
    assert ('<button type="button" class="ct" data-ct="call" data-copy="794 698 074" title="Kliknij, aby skopiować" '
            'aria-label="Kopiuj numer 794 698 074">794 698 074</button>') in html
    assert 'data-ct="mail" data-copy="kasa@csm.tarnow.pl"' in html and html.count('class="ct"') == 4
    assert 'href="https://x.pl/e/123456789"' in html and 'data-copy="123 456 789"' not in html  # a link stays a link
    # under the text, before "Czytaj dalej": each contact once, as a link that calls or writes
    buttons = html[html.index('<div class="cbtns">'):html.index('<a class="more">')]
    assert buttons.count('class="cbtn"') == 3
    assert '<a class="cbtn" href="tel:+48794698074"><span class="ms">call</span><span><small>Zadzwoń</small>794 698 074</span></a>' in buttons
    assert 'href="mailto:kasa@csm.tarnow.pl"' in buttons and 'href="tel:+48146300350"' in buttons and "<small>Napisz</small>" in buttons
    assert "cbtns" not in desc_html("Opis bez kontaktu, tylko z datą 12.12.2026 i adresem 33-100 Tarnów.")
    assert plain("tel: 𝟓𝟏𝟓 𝟐𝟔𝟐 𝟔𝟕𝟒") == "tel: 515 262 674"


def test_facebook_styled_letters_become_plain():
    from tarnow_events.mdtext import unstyle

    # CSM's posts: bold words with a plain "ł" inside, "/" between them; the run becomes one **bold**
    text = "--------\n𝐁𝐢𝐮𝐫𝐨 𝐎𝐛𝐬ł𝐮𝐠𝐢 𝐊𝐥𝐢𝐞𝐧𝐭𝐚 / 𝐊𝐚𝐬𝐚\n* e-mail: kasa@csm.tarnow.pl"
    assert unstyle(text) == "--------\n**Biuro Obsługi Klienta / Kasa**\n* e-mail: kasa@csm.tarnow.pl"
    assert unstyle("Zapisy: 𝘸 𝘤𝘪𝘢𝘨𝘶 𝘵𝘺𝘨𝘰𝘥𝘯𝘪𝘢.") == "Zapisy: *w ciagu tygodnia*."  # italic, the dot stays outside
    assert unstyle("tel: 𝟓𝟏𝟓 𝟐𝟔𝟐 𝟔𝟕𝟒") == "tel: 515 262 674"  # digits: plain, not bold
    assert unstyle("𝐗𝐌𝐀𝐒 𝐏𝐀𝐑𝐓𝐘 w Tarnovii", mark=False) == "XMAS PARTY w Tarnovii"  # a title: no formatting
    assert unstyle("Zwykły tekst, m² i ﬁ zostają.") == "Zwykły tekst, m² i ﬁ zostają." and unstyle(None) is None
    html = desc_html(unstyle(text))
    assert "<strong>Biuro Obsługi Klienta / Kasa</strong>" in html


def test_hashtags():
    from tarnow_events.seo import _linkify

    text = ("Szare Dachy wracają!\n\nZdjęcia wrzucajcie z #TarnówGra, a o 20:00 #SzareDachyLive. Nie: #1, ##, "
            "https://x.pl/#/strona, kod &#39; i [#link](https://x.pl/a).\nZapraszamy!\n#tarnów #koncert, #rock\n#mościce\n\n"
            "**#wyróżniony** w zdaniu")
    html = desc_html(text, _linkify, cat="koncerty")
    assert 'z <span class="ht"><i>#</i>TarnówGra</span>, a o' in html and '<span class="ht"><i>#</i>SzareDachyLive</span>.' in html
    assert html.count('class="ht"') == 7  # not "#1", "##", the address or the link's words
    # the hashtag lines after "Zapraszamy!" become a paragraph of their own, a row without the commas
    assert ("Zapraszamy!</p><p class=\"hts\"><span class=\"ht\"><i>#</i>tarnów</span> <span class=\"ht\"><i>#</i>koncert</span> "
            "<span class=\"ht\"><i>#</i>rock</span> <span class=\"ht\"><i>#</i>mościce</span></p>") in html
    assert '<strong><span class="ht"><i>#</i>wyróżniony</span></strong>' in html
    assert blocks("#a #b") == [("p", "#a #b")] and plain("Hej #tarnów") == "Hej #tarnów"
    assert 'class="hts"' not in desc_html("Hej #tarnów, zapraszamy\n#1 w Polsce")  # lines with other words stay text
