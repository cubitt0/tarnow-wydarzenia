"""Reported 18.12.2026: a cultural centre's event page has no description; "auto" took its footer's phone list."""

from tarnow_events.images import _directory, full_text

PAGE = """<html><body><div id="icagenda"><h1>Jarmark Bożonarodzeniowy</h1><p>Data 2026-12-20 09:00</p></div>
<div id="mod-custom163" class="mod-custom custom"><p>Centrala: 14 645 66 79<br>Sekretariat: 14 645 66 79 wew. 21<br>
Dyrektor: 14 645 66 79 wew. 25<br>Dział Organizacji Imprez: 14 645 66 79 wew. 27<br>
Pracownia komputerowa: 14 645 66 79 wew. 22<br>Pracownia plastyczna: 14 645 66 79 wew. 28</p></div>
<div class="mod-custom"><p>Gminne Centrum Kultury w Żabnie<br>ul. W. Jagiełły 16<br>33-240 Żabno<br>NIP: 871-000-36-50<br>
Nr konta: 17 8589 0006 0290 0930 0752 0001</p></div>
<div class="unsupported"><p><strong>Sorry, this website uses features that your browser doesn’t support.</strong>
Upgrade to a newer version of Firefox, Chrome, Safari, or Edge and you’ll be all set.</p></div></body></html>"""


def test_no_description_is_no_description_not_the_footer():
    assert full_text(PAGE, "auto") is None


def test_a_description_with_contacts_is_still_one():
    text = ("Zapraszamy na trzeci jarmark bożonarodzeniowy z kiermaszem, stoiskami wystawców i koncertem kolęd. "
            "Zapisy wystawców: 14 645 66 79 wew. 27, biuro@ck.example, 600 100 200.")
    assert not _directory(text)
    assert full_text(f"<html><body><article><p>{text}</p></article>{PAGE[12:]}", "auto").startswith("Zapraszamy")
    assert _directory("Centrala: 14 645 66 79 Sekretariat: 14 645 66 79 wew. 21 Dyrektor: 14 645 66 79 wew. 25")


def test_an_article_s_neighbours_are_not_its_text():
    """Reported 20.12.2026: gminaradlow.pl's article ends with links to the previous and the next one."""
    text = "Burmistrz zaprasza mieszkańców gminy na Wigilię na rynku, z żywą szopką i wspólnym śpiewaniem kolęd o 13:30."
    page = (f'<html><head><title>Wigilia na Rynku - Oficjalna strona Gminy</title></head><body><h1>Aktualności</h1>'
            f'<article><p>{text}</p><p><a href="/a/1">« poprzedni</a></p><p><a href="/a/1">Zakończono projekt</a></p>'
            f'<p><a href="/a/2">następny »</a></p></article></body></html>')
    assert full_text(page, "auto", "https://g.pl/x") == text
    from tarnow_events.images import page_hints
    assert page_hints(page)["n"] == "Wigilia na Rynku"  # not the section's "Aktualności"
