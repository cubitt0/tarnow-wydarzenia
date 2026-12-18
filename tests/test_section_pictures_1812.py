"""Reported 18.12.2026: a school's page of courses has a banner over each kind of course, its alt text only the
file's name; the seminar listed under its banner came without a picture."""

from tarnow_events.pictures import section_images, section_pictures

ICON = '<img src="/ikony/strefa.png" alt="Strefa">'
PAGE = f"""<nav>{ICON} Strefa {ICON} Strefa</nav><div class="slider"><img src="/Banner/seminarium.png" alt=""> Zapisy</div>
<main>
<img src="/grafika/bls.png" alt="bls.png"><p>Tytuł kursu: Pierwsza pomoc BLS +AED</p><p>4 stycznia 2027</p>
<img src="/grafika/zpp.png" alt="zpp.png"><p>Tytuł kursu: Zaawansowana Pierwsza Pomoc</p>
<p>Pierwsza pomoc, BLS + AED + drożność dróg oddechowych</p>
<img src="/grafika/seminarium.png" alt="seminarium.png"><p>SEMINARIUM</p>
<p>1. Wybrane zagadnienia z prawa medycznego</p><p>18.12.2026</p>
</main>"""


def test_a_course_takes_the_banner_over_its_section():
    sections = section_images(PAGE, "https://szkola.example/kursy")
    got = section_pictures(["Wybrane zagadnienia z prawa medycznego", "Pierwsza pomoc BLS + AED",
                            "Zaawansowana pierwsza pomoc", "Kurs"], sections)
    assert got == {"Wybrane zagadnienia z prawa medycznego": "https://szkola.example/grafika/seminarium.png",
                   "Pierwsza pomoc BLS + AED": "https://szkola.example/grafika/bls.png",  # its own, not where it is listed too
                   "Zaawansowana pierwsza pomoc": "https://szkola.example/grafika/zpp.png"}


def test_one_banner_over_every_event_is_the_page_s():
    page = '<img src="/top.jpg" alt=""><p>Koncert kolęd 20.12</p><p>Wieczór poezji 21.12</p>'
    assert section_pictures(["Koncert kolęd", "Wieczór poezji"], section_images(page, "https://x.example/")) == {}
