"""Events the 23.12.2026 18:22 build lost, found by comparing its snapshot with the one before: a club's two trips
cut as four days long, the winter academy's first final concert joined into the second, and a ticket page's tours
linked at the centre's own site instead of the ticket shop's."""

from datetime import datetime, timedelta

from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.sources.base import as_linked


def _trip(start: datetime, end: datetime, all_day: bool = False) -> Event:
    return Event(title="Bydgoszcz, Toruń", start=start, end=end, all_day=all_day, town="Tarnów",
                 source=SourceRef("club", "Club", "https://club.example/wycieczki/bydgoszcz-torun/"))


def test_a_trip_ending_at_midnight_ends_the_day_before():
    # "26-28 lutego", leaving at 5:00: the AI's end was 1.03 0:00.
    trip = _trip(datetime(2027, 2, 26, 5, tzinfo=TZ), datetime(2027, 3, 1, tzinfo=TZ))
    assert trip.last_day == datetime(2027, 2, 28).date()
    assert (trip.last_day - trip.day).days + 1 == 3


def test_last_day_otherwise_is_the_ends_day():
    assert _trip(datetime(2027, 2, 26, tzinfo=TZ), datetime(2027, 2, 28, tzinfo=TZ), all_day=True).last_day \
        == datetime(2027, 2, 28).date()  # an all-day end is that day itself
    assert _trip(datetime(2027, 2, 26, 5, tzinfo=TZ), datetime(2027, 2, 28, 22, tzinfo=TZ)).last_day \
        == datetime(2027, 2, 28).date()
    # A party from 21:00 to midnight is that one evening.
    party = _trip(datetime(2026, 12, 31, 21, tzinfo=TZ), datetime(2027, 1, 1, tzinfo=TZ))
    assert party.last_day == datetime(2026, 12, 31).date()
    night = Event(title="Koncert", start=datetime(2027, 1, 9, tzinfo=TZ), source=SourceRef("a", "a", "https://a.example"))
    assert night.last_day == night.day  # a bare midnight start with no end


def _concert(n: str, day: datetime) -> Event:
    return Event(title=f"{n} Koncert Finałowy Zimowej Akademii Muzyki 2027", start=day.replace(hour=19),
                 town="Lusławice", location_name="Europejskie Centrum Muzyki Krzysztofa Pendereckiego, sala koncertowa",
                 lat=49.83, lon=20.57,
                 source=SourceRef("centre", "Centre", f"https://rezerwacja.example/wydarzenie/{n}"))


def test_the_first_part_of_a_series_is_not_merged_into_its_announcement():
    # Read again, the news item's title became singular: on the first concert's day, at its hour and in its hall,
    # it matched "I Koncert Finałowy…", and the whole merged into "II Koncert Finałowy…" of 29.01.
    first = datetime(2027, 1, 22, tzinfo=TZ)
    news = Event(title="Koncert finałowy uczestników Zimowej Akademii Muzyki 2027", start=first.replace(hour=19),
                 end=datetime(2027, 2, 27, tzinfo=TZ), town="Lusławice",
                 location_name="Europejskie Centrum Muzyki Krzysztofa Pendereckiego", lat=49.83, lon=20.57,
                 description="Sześć koncertów finałowych.",
                 source=SourceRef("centre", "Centre", "https://centre.example/news/121931"))
    concerts = [_concert(n, first + timedelta(weeks=i)) for i, n in enumerate(["I", "II", "III", "IV", "V", "VI"])]
    out = deduplicate([news, *concerts], {})
    assert [(e.title.split()[0], e.day.isoformat()) for e in out] == [
        (n, (first + timedelta(weeks=i)).date().isoformat()) for i, n in enumerate(["I", "II", "III", "IV", "V", "VI"])]
    one = out[0]
    assert "https://centre.example/news/121931" in {r.url for r in one.all_sources()}
    assert "https://rezerwacja.example/wydarzenie/I" not in {r.url for r in out[1].all_sources()}


def test_a_day_of_one_source_and_another_sources_copy_still_merge():
    # The rule keeps a series' parts from its announcement only: a ticket shop's copy of a concert still joins it.
    day = datetime(2027, 1, 22, 19, tzinfo=TZ)
    copy = Event(title="I Koncert Finałowy Zimowej Akademii Muzyki 2027", start=day, town="Lusławice",
                 location_name="Europejskie Centrum Muzyki", lat=49.83, lon=20.57,
                 source=SourceRef("shop", "Shop", "https://shop.example/koncert-finalowy-i"))
    assert len(deduplicate([_concert("I", day), copy], {})) == 1


PAGE = """Zwiedzanie Dworu Elżbiety i Krzysztofa Pendereckich 16.01.2027 10:00
[Kup bilet](https://www.bilety24.pl/inne/1155-dwor-w-luslawicach-zwiedzanie-172312?id=1032874)
Monika Borzym [więcej](https://penderecki-center.pl/news/121768)"""


def test_a_path_the_ai_cut_from_another_sites_link_gets_its_site_back():
    assert as_linked("/inne/1155-dwor-w-luslawicach-zwiedzanie-172312?id=1032874", PAGE) \
        == "https://www.bilety24.pl/inne/1155-dwor-w-luslawicach-zwiedzanie-172312?id=1032874"
    assert as_linked("/news/121768", PAGE) == "https://penderecki-center.pl/news/121768"


def test_other_answers_are_kept():
    assert as_linked("https://www.bilety24.pl/x", PAGE) == "https://www.bilety24.pl/x"
    assert as_linked("/news/999", PAGE) == "/news/999"  # not linked: joined to the page as before
    assert as_linked(None, PAGE) is None
    assert as_linked("news/121768", PAGE) == "news/121768"  # relative to the page: urljoin's
    twice = "[a](https://a.example/x) [b](https://b.example/x)"
    assert as_linked("/x", twice) == "/x"  # two sites end that way: unknown which
