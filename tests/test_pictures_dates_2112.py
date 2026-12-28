"""Checked 21.12.2026 after a build: PTTK's trips lost their pictures and texts to one bad read of the site,
powiatbrzeski.pl's thermal-imaging article showed its 260 px copy, and CSM's and BWA's events read from their own
pages got wrong days (the page's text had no date) or were left out (an exhibition's page names no start)."""

from datetime import date

from tarnow_events.images import _kept_from, page_image
from tarnow_events.sources.html_ai import _dated

ARTICLE = "https://www.powiatbrzeski.pl/aktualnosc/6693,nieodplatne-pomiary-termowizyjne"
PB = """<html><head><meta property="og:image" content="https://www.powiatbrzeski.pl/media/assets/News/thumbnail/termo-jpg.jpg">
</head><body><article><h1>Nieodpłatne pomiary termowizyjne</h1>
<img src="/media/assets/News/thumbnailS/termo-jpg.jpg" alt="Nieodpłatne pomiary" class="float-right imgNewsContent"
 data-open="imgCarousel"><p>Starostwo zaprasza mieszkańców powiatu na bezpłatne badanie budynku kamerą termowizyjną.</p>
</article><div id="imgCarousel"><img src="/media/assets/News/termo-jpg.jpg" alt="Nieodpłatne pomiary"></div></body></html>"""


def test_a_thumbnail_folders_picture_gives_the_full_file_the_page_refers_to():
    assert page_image(PB, ARTICLE) == "https://www.powiatbrzeski.pl/media/assets/News/termo-jpg.jpg"
    alone = PB.replace('<div id="imgCarousel"><img src="/media/assets/News/termo-jpg.jpg" alt="Nieodpłatne pomiary"></div>', "")
    assert "/thumbnail" in page_image(alone, ARTICLE)  # not referred to: no guessing


def test_a_read_finding_nothing_keeps_what_was_read_before():
    old = {"i": "https://tarnow.pttk.pl/plakat.png", "x": ["https://tarnow.pttk.pl/trasa.png"], "d": "Program. " * 80}
    new = {"i": None, "x": [], "d": "Just a moment...", "t": 2}
    kept = _kept_from(old, new, "https://tarnow.pttk.pl/wycieczki/katowice/")
    assert kept["i"] == old["i"] and kept["x"] == old["x"] and kept["d"] == old["d"] and kept["t"] == 2
    fresh = {"i": "https://tarnow.pttk.pl/nowy.png", "d": "Program. " * 70}
    assert _kept_from(old, fresh, "p") == fresh  # a new picture and most of the text: the new read stands


LISTED = [{"title": "Operetki czar - Gala Noworoczna", "start": "2027-01-02T18:00"},
          {"title": "Grzegorz Kwiek „Trigger”", "start": "2026-11-27", "end": "2027-01-10"}]


def test_an_own_pages_day_counts_only_when_the_page_names_it():
    prose = "Zapraszamy na Wielką Galę Noworoczną „Operetki czar” - muzyczne powitanie Nowego Roku 2027!"
    got = {"title": "Operetki czar - Gala Noworoczna", "start": "2027-01-01", "_listed": "Operetki czar - Gala Noworoczna"}
    assert _dated(got, LISTED, prose, date(2026, 12, 21))["start"] == "2027-01-02T18:00"
    told = prose + " Szczegóły: 02.01.2027, godz. 18:00."
    moved = {**got, "start": "2027-01-02T18:00"}
    assert _dated(moved, LISTED, told, date(2026, 12, 21)) == moved
    fixed = {**got, "start": "2027-01-03T18:00"}  # the page corrects the listing: it names its day
    assert _dated(fixed, LISTED, prose + " Koncert odbędzie się 3 stycznia.", date(2026, 12, 21))["start"] == \
        "2027-01-03T18:00"


def test_an_exhibitions_page_naming_no_start_keeps_the_listings_days():
    got = {"title": "Grzegorz Kwiek „Trigger”", "start": "2026-12-21", "_listed": "Grzegorz Kwiek „Trigger”"}
    out = _dated(got, LISTED, "Wystawa potrwa do stycznia. Zapraszamy do galerii.", date(2026, 12, 21))
    assert (out["start"], out["end"]) == ("2026-11-27", "2027-01-10")
