"""Contests (konkursy): their own category, off by default; only for people from here; a contest's final stays an event."""

from datetime import datetime

from tarnow_events.categorize import categorize, contest_out_of_area, contest_to_attend, is_contest_title, is_junk
from tarnow_events.models import CATEGORIES, TZ, Event, SourceRef

D20 = datetime(2026, 12, 20, tzinfo=TZ)
D30 = datetime(2026, 12, 30, tzinfo=TZ)


def ev(title, cats=None, start=D20, end=D30, all_day=True, desc=None):
    e = Event(title=title, start=start, end=end, all_day=all_day, town="Tarnów", lat=50.0121, lon=20.9858,
              source=SourceRef("a", "a", "https://a.pl/x"))
    e.description = desc
    e.categories = cats or ["inne"]
    return e


def test_category_exists():
    assert "konkursy" in CATEGORIES


def test_contest_titles():
    for t in ("Wygraj podwójne zaproszenie na spektakl „Terapia dla par”", "KONKURS! WYGRAJ PODWÓJNY BILET NA KONCERT SKOLIMA!",
              "Do wygrania choinka!", "Rozdajemy bilety na Kabaret Moralnego Niepokoju", "Andrzejkowy konkurs",
              "Konkurs fotograficzny „Migawki Starówki”", "Konkurs na najpiękniej przystrojony dom",
              "Świąteczny konkurs w Serwisie Rozbitek", "Wygraj voucher do restauracji"):
        assert is_contest_title(t), t
    for t in ("Konkurs recytatorski – przesłuchania", "Gala finałowa konkursu piosenki",
              "Wręczenie nagród i wernisaż wystawy - Gorlicki Konkurs Szopek Bożonarodzeniowych 2026",
              "Otwarty konkurs ofert na realizację zadań publicznych", "Konkurs na stanowisko dyrektora szkoły",
              "Koncert kolęd", "Turniej szachowy"):
        assert not is_contest_title(t), t


def test_giveaway_for_a_concert_is_a_contest_not_a_concert():
    e = ev("Wygraj bilety na koncert Skolima w Dębicy", cats=["koncerty"])
    categorize(e, "inne", from_source=True)
    assert e.categories == ["konkursy"]


def test_contest_saying_how_to_enter_stays_one_whatever_its_title_names():
    # 21.12.2026: no "wygraj" in the title, "koncert" in it, but the AI read how to enter (like, share, comment).
    e = ev("Konkurs: Podwójny bilet na koncert Golec uOrkiestra", cats=["konkursy"])
    e.contest = {"pr": "Podwójny bilet na koncert Golec uOrkiestra", "task": "Polub post, udostępnij go i skomentuj",
                 "how": [["chat", "W komentarzu napisz, z kim wybierzesz się na koncert"]]}
    categorize(e, "inne", from_source=True)
    assert e.categories == ["konkursy"]
    gala = ev("Koncert laureatów konkursu kolęd", cats=["konkursy"], start=datetime(2027, 1, 10, 18, tzinfo=TZ),
              end=None, all_day=False)
    gala.contest = {"pr": "Statuetka"}  # a prize, but no way to enter: one goes there
    categorize(gala, "koncerty", from_source=True)
    assert "konkursy" not in gala.categories


def test_title_alone_needs_a_whole_day():
    # "Konkurs plastyczny" at 12:00 during a picnic: a children's game there, not a contest to send work to.
    e = ev("Konkurs plastyczny dla dzieci", start=datetime(2026, 12, 20, 12, tzinfo=TZ), end=None, all_day=False)
    categorize(e, "inne", from_source=False)
    assert "konkursy" not in e.categories


def test_ai_contest_is_only_a_contest():
    e = ev("Tarnów Pełen Blasku 2026", cats=["konkursy", "festiwale"])
    categorize(e, "festiwale", from_source=True)
    assert e.categories == ["konkursy"]


def test_ai_contest_to_attend_stays_an_event():
    # The AI's "konkursy" for a final: one goes there, it keeps the source's own category.
    e = ev("Konkurs kolęd „Od Juniora do Seniora” – gala laureatów", cats=["konkursy"],
           start=datetime(2027, 1, 10, 18, tzinfo=TZ), end=None, all_day=False)
    categorize(e, "koncerty", from_source=True)
    assert "konkursy" not in e.categories and "koncerty" in e.categories
    assert contest_to_attend("Przesłuchania konkursu recytatorskiego")
    assert not contest_to_attend("Wygraj bilety na finał")


def test_contest_beats_a_trip_and_a_course():
    for title in ("Wygraj wycieczkę do Zakopanego", "Wygraj kurs językowy"):
        e = ev(title)
        categorize(e, "inne", from_source=False)
        assert e.categories == ["konkursy"], title


def test_kids_venue_contest_stays_a_contest():
    e = ev("Mikołajkowy konkurs plastyczny")
    categorize(e, "dzieci", from_source=False, kids=True)
    assert e.categories == ["konkursy"]


def test_contest_out_of_area():
    for t in ("Ogólnopolski konkurs plastyczny „Mój sąd, moja sprawiedliwość”", "III Wojewódzki Konkurs Historyczny",
              "Małopolski Konkurs Czytelniczy", "Międzynarodowy konkurs fotograficzny"):
        assert contest_out_of_area(t), t
    for t in ("XXI Powiatowy Konkurs Szopek Bożonarodzeniowych", "31. Regionalny Konkurs Kolęd i Pastorałek",
              "Tarnów Pełen Blasku 2026", "Gminny Konkurs Szopek"):
        assert not contest_out_of_area(t), t


def test_grants_and_posts_are_junk_giveaways_are_not():
    assert is_junk("Otwarty konkurs ofert na 2027 rok")
    assert is_junk("Konkurs na stanowisko dyrektora MOK")
    assert not is_junk("Wygraj voucher na pizzę")       # "voucher" alone is a shop's promotion
    assert not is_junk("Rozdajemy bony podarunkowe – konkurs")
    assert is_junk("Black Friday – rabaty do -50%")


def test_social_crop_gives_way_to_the_whole_poster():
    # ugdebica.pl: og:image is the poster cut to 1200×630, the article links the whole poster (21.12.2026).
    from tarnow_events.images import page_image
    page = """<html><head><meta property="og:image" content="https://ug.pl/files/cache/a/937420983_n.jpg"></head><body>
      <article><a data-toggle="lightbox" href="/files/cache/b/937420983_n.webp"><img src="/files/cache/c/937420983_n.webp"
      width="600" height="850"></a></article></body></html>"""
    assert page_image(page, "https://ug.pl/aktualnosci/x.html") == "https://ug.pl/files/cache/b/937420983_n.webp"
    # WordPress: og:image is the upload itself, the text a resized copy: og:image stays.
    wp = """<html><head><meta property="og:image" content="https://k.pl/wp-content/uploads/plakat.jpg"></head><body>
      <article><img src="https://k.pl/wp-content/uploads/plakat-1024x683.jpg" width="1024" height="683"></article></body></html>"""
    assert page_image(wp, "https://k.pl/x/") == "https://k.pl/wp-content/uploads/plakat.jpg"
    # Its social crop gives way to the upload in the text.
    crop = wp.replace("plakat.jpg\"></head>", "plakat-1200x630.jpg\"></head>").replace("plakat-1024x683.jpg", "plakat.jpg")
    assert page_image(crop, "https://k.pl/x/") == "https://k.pl/wp-content/uploads/plakat.jpg"


def test_contest_audience_has_its_own_key_and_note():
    from tarnow_events import audience
    e = ev("Konkurs kolęd „Od Juniora do Seniora”", cats=["konkursy"], desc="Konkurs dla przedszkolaków, uczniów, rodzin i seniorów.")
    other = ev("Konkurs kolęd „Od Juniora do Seniora”", cats=["koncerty"], desc="Konkurs dla przedszkolaków, uczniów, rodzin i seniorów.")
    assert audience._key(e) != audience._key(other)
    assert "KTO MOŻE WZIĄĆ UDZIAŁ" in audience.CONTEST_NOTE


def test_contest_pages_have_their_own_address():
    from tarnow_events.seo import page_paths
    a = ev("Tarnów Pełen Blasku 2026 – konkurs na najpiękniej przystrojony dom", cats=["konkursy"])
    b = ev("RDN rozdaje choinki", cats=["konkursy"], end=datetime(2026, 12, 22, tzinfo=TZ))
    c = ev("Konkurs: podwójne zaproszenie na spektakl „Terapia dla par”", cats=["konkursy"])
    d = ev("Koncert kolęd", cats=["koncerty"], end=None, all_day=False)
    for e, uid in ((a, "a"), (b, "b"), (c, "c"), (d, "d")):
        e.uid = uid
    p = page_paths([a, b, c, d])
    assert p["a"] == "konkurs/tarnow-pelen-blasku-2026/"
    assert p["b"] == "konkurs/rdn-rozdaje-choinki-2026/"   # the year of its last day, for next year's edition
    assert p["c"] == "konkurs/podwojne-zaproszenie-na-spektakl-terapia-dla-par-2026/"
    assert p["d"] == "wydarzenie/2026-12-20/koncert-koled/"
    e = ev("Konkurs kolęd i pastorałek „Od Juniora do Seniora” – zgłoszenia", cats=["konkursy"]); e.uid = "e"
    assert page_paths([e])["e"] == "konkurs/koled-i-pastoralek-od-juniora-do-seniora-2026/"
    # kept while it is a contest, whatever its first day
    assert page_paths([a], {"a": "konkurs/stary-adres/"})["a"] == "konkurs/stary-adres/"


def test_contest_is_known_by_its_deadline():
    # Its first day is the day a page about it was read when the text does not say: the UID must not move with it.
    from tarnow_events.dedup import deduplicate
    state: dict[str, str] = {}
    first = deduplicate([ev("RDN rozdaje choinki", cats=["konkursy"], start=datetime(2026, 12, 20, tzinfo=TZ))], state)
    again = deduplicate([ev("RDN rozdaje choinki", cats=["konkursy"], start=datetime(2026, 12, 21, tzinfo=TZ))], state)
    assert first[0].uid == again[0].uid
    # two sources that name different first days are one contest
    x = ev("Tarnów Pełen Blasku 2026", cats=["konkursy"], start=datetime(2026, 11, 30, tzinfo=TZ))
    y = ev("Tarnów Pełen Blasku 2026", cats=["konkursy"], start=datetime(2026, 12, 1, tzinfo=TZ))
    y.source = SourceRef("b", "b", "https://b.pl/y")
    assert len(deduplicate([x, y], {})) == 1


AI_KONKURS = {
    "prize": "Nagrody rzeczowe", "prize_detail": None, "places": [{"place": "I", "prize": "1000 zł"}, {"place": "", "prize": "x"}],
    "dates": [{"date": "2027-01-29", "what": "wyniki"}, {"date": "28 grudnia", "what": "zły format"},
              {"date": "2027-01", "what": "jury"}],
    "task": "Pokaż świąteczne dekoracje domu", "how": [{"kind": "formularz", "text": "formularz i zdjęcie"},
                                                    {"kind": "email", "text": "promocja@um.bochnia.pl"}],
    "rules_url": "/files/regulamin.pdf", "value": None, "count": "null", "winner": "ocena jury", "categories": None,
    "limit": None, "sponsor": None,
}


def test_contest_read_keeps_only_what_the_text_says():
    from tarnow_events import contest
    c = contest.read(AI_KONKURS, "https://bochnia.pl/aktualnosci/x")
    assert c["pr"] == "Nagrody rzeczowe" and "prd" not in c
    assert c["pl"] == [["I", "1000 zł"]]                       # a place without its name is left out
    assert c["tl"] == [["2027-01-29", "wyniki"], ["2027-01", "jury"]]  # "28 grudnia" is no date we can draw
    assert c["how"] == [["edit_note", "formularz i zdjęcie"], ["mail", "promocja@um.bochnia.pl"]]
    assert c["rules"] == ["Regulamin (PDF)", "https://bochnia.pl/files/regulamin.pdf"]
    assert c["fa"] == {"pick": "ocena jury"}                    # "null" and None are nothing
    assert contest.read({"prize": " "}) is None and contest.read(None) is None


def test_contest_timeline_marks_the_deadline_and_links_its_final():
    from tarnow_events import contest
    e = ev("RDN rozdaje choinki", cats=["konkursy"], start=datetime(2026, 11, 26, tzinfo=TZ), end=datetime(2026, 12, 22, tzinfo=TZ))
    e.uid = "k"
    e.contest = {"pr": "Żywa choinka", "tl": [["2026-11-26", "pierwsze choinki"], ["2026-12-22T16:00", "finał"]]}
    final = ev("Wielkie rozdawanie drzewek", cats=["festiwale"], start=datetime(2026, 12, 22, 16, tzinfo=TZ), end=None, all_day=False)
    final.uid = "f"
    other = ev("Koncert", cats=["koncerty"], start=datetime(2026, 12, 22, 18, tzinfo=TZ), end=None, all_day=False)
    other.uid, other.source = "o", SourceRef("inny", "inny", "https://inny.pl/")
    contest.finish([e, final, other])
    assert e.contest["tl"] == [["2026-11-26", "pierwsze choinki", None, 0], ["2026-12-22", "koniec zgłoszeń", None, 1],
                               ["2026-12-22T16:00", "finał", "f", 0]]
    contest.finish([e, final, other])  # again (a re-render from the snapshot): the same
    assert len(e.contest["tl"]) == 3
    # a contest without the AI's box still gets its deadline
    bare = ev("Wygraj bilety na koncert", cats=["konkursy"], start=datetime(2026, 12, 20, tzinfo=TZ), end=datetime(2026, 12, 23, tzinfo=TZ))
    contest.finish([bare])
    # its start (the day it was posted) opens the timeline when the text names no earlier date
    assert bare.contest == {"tl": [["2026-12-20", "ogłoszenie", None, 0], ["2026-12-23", "koniec zgłoszeń", None, 1]]}


def test_contest_boxes_on_the_event_page():
    from datetime import date
    from tarnow_events import contest
    from tarnow_events.seo import prize_box, timeline_box
    e = ev("Bochnia pełna blasku", cats=["konkursy"], start=datetime(2026, 12, 14, tzinfo=TZ), end=datetime(2026, 12, 28, tzinfo=TZ))
    e.contest = contest.read(AI_KONKURS, "https://bochnia.pl/x")
    contest.finish([e])
    t = timeline_box(e, today=date(2026, 12, 21))
    assert 'data-ek="2026-12-28"' in t and t.count('class="ttile') == 4 and 'class="dl"' in t  # + its announcement
    p = prize_box(e)
    assert 'href="mailto:promocja@um.bochnia.pl"' in p and "Napisz" in p     # the e-mail as the description's link
    assert "Wybór zwycięzcy" in p and "Regulamin (PDF)" in p
    e.contest = {"tl": e.contest["tl"]}
    assert prize_box(e) == ""                                                 # no prize, no box


def test_contest_page_header_says_its_deadline():
    from tarnow_events import contest
    from tarnow_events.seo import event_page
    e = ev("Tarnów Pełen Blasku", cats=["konkursy"], start=datetime(2026, 12, 1, tzinfo=TZ), end=datetime(2026, 12, 30, tzinfo=TZ))
    e.uid, e.contest = "k", {"pr": "Nagrody"}
    contest.finish([e])
    page = event_page("https://x.pl", e, "konkurs/tarnow-pelen-blasku-2026/", [])
    assert "<span>zgłoszenia do</span><b>30</b>" in page        # not the day it was announced
    assert ">Konkursy</a>" in page and "Wydarzenia wielodniowe" not in page and "trwa długo" not in page
    assert 'class="tbox"' in page and 'class="kw3"' in page


def test_post_search_page_and_kinds():
    from tarnow_events.sources.facebook_posts import parse_wall, wall_key, wall_kind, wall_url
    u = "https://www.facebook.com/search/posts?q=konkurs%20tarn%C3%B3w"
    assert wall_kind(u) == "search" and wall_url(u) == u and wall_key(u) == "search:konkurs tarnów"
    assert wall_key("https://www.facebook.com/groups/437883213512794") == "group:437883213512794"
    assert wall_kind("https://www.facebook.com/TarnowMojeM") == "page"
    page = """<html><body><div aria-posinset="1"><span>Sklep X</span><span>Obserwuj</span>
      <span>wtorek, 24 listopada 2026 o 14:59</span><span>Grono odbiorców: Publiczne</span>
      <div>KONKURS! Wygraj voucher …</div><div>m.me</div><div>Jan</div>
      <div>KONKURS! Wygraj voucher na pizzę</div><div>Napisz w komentarzu do 30.11.</div>
      <img src="https://scontent.xx.fbcdn.net/v/t39.30808-6/1.jpg" alt="plakat"><span>Lubię to!</span><span>Udostępnij</span>
      </div></body></html>"""
    posts = parse_wall(page)
    assert len(posts) == 1 and posts[0]["actor"] == "Sklep X"
    assert posts[0]["text"] == "KONKURS! Wygraj voucher na pizzę\nNapisz w komentarzu do 30.11."   # no "m.me", no "Jan"
    assert posts[0]["photos"] and posts[0]["t"]
    from tarnow_events.sources.facebook_posts import skipped
    assert not skipped("KONKURS! Wygraj voucher na pizzę")   # a contest is asked about
