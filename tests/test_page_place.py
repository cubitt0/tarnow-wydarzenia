from tarnow_events.images import parse_place, stated_place

COURSE = """<div class="static-text"><ul><li><strong>Kurs rozpoczyna się o godz. 15.00</strong></li></ul>
<p><strong><u>Miejsce rozpoczęcia wydarzenia</u>: Oratorium św. Kingi, pl. św. Kingi 9, </strong>
<strong>32-700 Bochnia</strong></p><p><strong>Tel. kontaktowy: 665-733-077</strong></p></div>"""


def test_course_page_place():
    assert stated_place(COURSE) == ["Oratorium św. Kingi", "pl. św. Kingi 9", "Bochnia"]


def test_parse_place_variants():
    assert parse_place("ul. Krakowska 2, Tarnów") == [None, "ul. Krakowska 2", "Tarnów"]
    assert parse_place("Kościół św. Jakuba, Brzesko") == ["Kościół św. Jakuba", None, "Brzesko"]
    assert parse_place("Sala parafialna") == ["Sala parafialna", None, None]
    assert parse_place("") is None


def test_label_must_start_the_paragraph():
    assert stated_place("<p>Zapisy do wyczerpania miejsc: formularz poniżej</p>") is None
    assert stated_place("<p>W kursie można wziąć udział niezależnie od miejsca: Tarnów</p>") is None
    assert stated_place("<li>Lokalizacja: Hala Jaskółka, ul. Traugutta 1</li>") == \
        ["Hala Jaskółka", "ul. Traugutta 1", None]
