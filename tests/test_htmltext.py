from tarnow_events.htmltext import html_to_text

# One card of tck.pl/wydarzenia: the whole card is a single link.
CARD = """<div class="row"><a class="event-v-item" href="/wydarzenia/494,jazzowa-jesien">
<div class="cover-container"><img class="media" src="/p.jpg" alt="Plakat: Jazzowa Jesień"></div>
<div class="description-container"><div class="d-flex"><span class="date"><span>11.12.2026</span></span></div>
<div class="d-flex flex-column"><h3 class="h6 title">Jazzowa Jesień w TCK: Piotr Pociask Quartet</h3>
<span class="tags"><span>Piwnice TCK</span><span>bilety: 50 zł</span></span></div></div></a></div>"""


def test_card_link_keeps_its_blocks_apart():
    text = html_to_text(CARD, "https://tck.pl/wydarzenia", "a.event-v-item", card_links=True)
    lines = text.splitlines()
    assert "11.12.2026" in lines
    assert "Jazzowa Jesień w TCK: Piotr Pociask Quartet" in lines
    assert "[więcej](https://tck.pl/wydarzenia/494,jazzowa-jesien)" in lines


def test_card_link_default_is_one_link_text():
    text = html_to_text(CARD, "https://tck.pl/wydarzenia", "a.event-v-item")
    assert text.startswith("[")
    assert "11.12.2026Jazzowa" in text.replace(" ", "")
    assert text.endswith("(https://tck.pl/wydarzenia/494,jazzowa-jesien)")


def test_plain_link_unchanged_with_card_links():
    html = '<p>Bilety: <a href="https://bilety24.pl/x">kup <b>tutaj</b></a></p>'
    assert html_to_text(html, "https://a.pl/", "p", card_links=True) == "Bilety: [kup tutaj](https://bilety24.pl/x)"
