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
    assert html.startswith('<div class="desc" data-c="koncerty"><p class="lead"><span class="ini">K</span>oncert')
    assert "<strong>MAXIMUS</strong>" in html and "<em>Kraina lodu</em>" in html
    assert '<h3 class="dh">Program</h3><ul><li>utwory z <em>Rocky</em> i <em>Titanic</em></li>' in html
    assert html.endswith('<a class="more">Czytaj dalej</a></div>')
    assert desc_html("") == "" and desc_html("\n\n") == ""


def test_drop_cap_and_lead_rules():
    long = "Spektakl o związkach, w których szczerość szybko zamienia się w pole minowe, a bohaterowie przekonują się, że nie wiedzą wszystkiego."
    assert '<span class="ini">S</span>' in desc_html(long)
    # a quote before the first letter is kept, set apart to hang in the margin
    assert '<span class="ini"><span class="q">„</span>P</span>rawda”' in desc_html("„Prawda” " + long)
    assert "ini" not in desc_html("Krótki opis wydarzenia.")  # beside a single line it would stick out
    for start in ("XXIV Otwarte Mistrzostwa", "MOSiR zaprasza", "2026 rok"):
        assert "ini" not in desc_html(f"{start} {long}")
    assert '<p class="lead">' not in desc_html(long * 3)  # a source's long first paragraph is not set in bold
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
