"""28.12.2026: one menu and one footer, written in the calendar's page, on every page of the site."""
import re

from tarnow_events import nawigacja, powstaje, seo, wybory


def links(html):
    return re.findall(r'<a [^>]*href="([^"]+)"', html)


def test_the_menu_and_the_footer_have_the_same_sections():
    *sections, weather = links(nawigacja.footer())
    contact, *sections = sections  # the way to write to us has a box of its own, above the links
    assert links(nawigacja.menu()) == [*sections, contact] and len(sections) == 11 and "forms.gle" in contact
    assert weather == "https://open-meteo.com/"  # their licence asks for it
    assert 'id="gen"' not in nawigacja.footer() and 'id="gen"' in nawigacja._page() and "<kbd>" not in nawigacja.footer()


def test_the_header_names_sections_of_the_menu():
    header = links(nawigacja.sections())
    assert header[0] == "/" and len(header) == 8 and set(header[1:]) <= set(links(nawigacja.menu()))
    assert nawigacja.sections().endswith(nawigacja.BUTTON)


def test_every_kind_of_page_has_them(tmp_path):
    powstaje.write_pages(tmp_path, "https://x.pl", {"read": "2026-12-28", "items": []})
    wybory.write_pages(tmp_path, "https://x.pl", [])
    pages = [(tmp_path / f"{d}/index.html").read_text() for d in ("co-tu-powstaje", "wybory")]
    pages += [nawigacja.fill((nawigacja.PAGE.parent / "rada.html").read_text()), seo._page("https://x.pl", "404.html", "t", "d", "b", noindex=True)]
    for page in pages:
        assert page.count('<footer class="foot-page">') == page.count('id="menu"') == page.count('popovertarget="menu" aria-label="Menu"') == 1
        assert page.count('<nav class="nk"') == 1  # the sections in the header on wide screens (31.12.2026)
        assert not re.search(r"__(MENU|MENUBTN|FOOTER)__", page)


def test_every_template_of_a_whole_page_takes_them():
    """A new page writer has to use them too; the only exceptions are the instant redirects, of a moved event and of /sprawy/."""
    src = nawigacja.PAGE.parent.parent
    writers = {str(f.relative_to(src)): f.read_text() for f in [*src.rglob("*.py"), *src.glob("web/*.html"), *src.glob("web/sprawy/*.html")] if "<!doctype html" in f.read_text().lower()}
    assert set(writers) == {"seo.py", "site.py", "web/kalendarz.html", "web/powstaje.html", "web/wybory.html", "web/rada.html", "web/ceny.html", "web/parkowanie.html", "web/sprawy/strona.html", "rada/strony_spraw.py",
                            "web/utrudnienia.html", "web/informacja.html"}
    for name, text in writers.items():
        assert ("nawigacja.footer()" in text and "nawigacja.menu()" in text) or ("__FOOTER__" in text and "__MENU__" in text) or name in ("web/kalendarz.html", "rada/strony_spraw.py"), name
