"""Merges that took two events for one, found in the 21.12.2026 build's snapshot: two exhibitions of one museum
joined by the museum's name in their titles, and a winter academy's six weekly final concerts absorbed into the
news item that announced them."""

from datetime import datetime, timedelta

from tarnow_events.dedup import absorb_days, merge, merge_spans, same_event
from tarnow_events.models import TZ, Event, SourceRef

MUSEUM = "Siedziba Muzeum Ziemi Tarnowskiej"


def _exhibition(source: str, title: str, first: datetime, last: datetime, place: str = MUSEUM) -> Event:
    return Event(title=title, start=first, end=last, all_day=True, location_name=place, town="Tarnów",
                 lat=50.0123, lon=20.9886, source=SourceRef(source, source, f"https://{source}.example/{hash(title)}"))


def test_two_exhibitions_of_one_museum_are_not_joined_by_its_name():
    # Two city portals list both, each with its own page; only "Ziemi" of the museum's name was common.
    first, last = datetime(2026, 12, 14, tzinfo=TZ), datetime(2026, 12, 31, tzinfo=TZ)
    evs = [
        _exhibition("museum", "Renata Stadler „Reminiscencje” – wystawa w Muzeum Ziemi Tarnowskiej",
                    datetime(2026, 11, 23, tzinfo=TZ), datetime(2027, 1, 1, tzinfo=TZ)),
        _exhibition("portal-a", "Renata Stadler „Reminiscencje” – nowa wystawa w Muzeum Ziemi Tarnowskiej", first, last),
        _exhibition("portal-b", "„Przeszłość wypalona ogniem” – wystawa archeologiczna w Muzeum Ziemi Tarnowskiej",
                    first, last, place="Muzeum Ziemi Tarnowskiej"),
    ]
    out = merge_spans(evs)
    assert sorted(e.title[:20] for e in out) == ["Renata Stadler „Remi", "„Przeszłość wypalona"]


def test_an_exhibition_named_only_by_its_venue_still_merges():
    # Two sources' "Galeria Panorama" for the gallery's permanent show: the venue's words are all the title has.
    first, last = datetime(2026, 12, 14, tzinfo=TZ), datetime(2027, 4, 30, tzinfo=TZ)
    out = merge_spans([
        _exhibition("a", "Galeria Panorama Siedmiogrodzka", first, last, place="Galeria Panorama Siedmiogrodzka"),
        _exhibition("b", "Panorama Siedmiogrodzka", first, last, place="Galeria „Panorama Siedmiogrodzka”"),
    ])
    assert len(out) == 1


def _concert(n: str, day: datetime) -> Event:
    start = day.replace(hour=19)
    return Event(title=f"{n} Koncert Finałowy Zimowej Akademii Muzyki 2027", start=start, town="Lusławice",
                 location_name="Europejskie Centrum Muzyki", lat=49.83, lon=20.57,
                 source=SourceRef("centre", "Centre", f"https://rezerwacja.example/wydarzenie/{n}"))


def test_numbered_concerts_of_a_series_stay_their_own_events():
    # The centre's news item gave the series 22.01–26.02; each concert has its own page and day.
    first = datetime(2027, 1, 22, tzinfo=TZ)
    series = Event(title="Koncerty Finałowe Uczestników Zimowej Akademii Muzyki 2027", start=first.replace(hour=19),
                   end=datetime(2027, 2, 26, 20, tzinfo=TZ), town="Lusławice", location_name="Europejskie Centrum Muzyki",
                   lat=49.83, lon=20.57, description="Sześć koncertów finałowych.",
                   source=SourceRef("centre", "Centre", "https://centre.example/news/121931"))
    concerts = [_concert(n, first + timedelta(weeks=i)) for i, n in enumerate(["I", "II", "III", "IV", "V", "VI"])]
    out = absorb_days([series, *concerts])
    assert sorted(e.title.split()[0] for e in out) == ["I", "II", "III", "IV", "V", "VI"]
    one = next(e for e in out if e.title.startswith("I "))
    # The announcement is no five-week event: its link and text go with the first concert, which keeps its own day.
    assert one.start == first.replace(hour=19) and one.end is None
    assert "https://centre.example/news/121931" in {r.url for r in one.all_sources()}


def test_days_of_one_fair_still_join_it():
    # "Dębickie Miasteczko Bożonarodzeniowe - sobota" and "- niedziela" are days of the 18–20.12 fair.
    fair = Event(title="Dębickie Miasteczko Bożonarodzeniowe", start=datetime(2026, 12, 18, tzinfo=TZ),
                 end=datetime(2026, 12, 20, tzinfo=TZ), all_day=True, town="Dębica",
                 source=SourceRef("organiser", "Organiser", "https://mok.example/miasteczko"))
    days = [Event(title=f"Dębickie Miasteczko Bożonarodzeniowe - {d}", start=datetime(2026, 12, n, 12, tzinfo=TZ),
                  town="Dębica", source=SourceRef("portal", "Portal", f"https://d24.example/{d}"))
            for d, n in (("sobota", 19), ("niedziela", 20))]
    assert len(absorb_days([fair, *days])) == 1


def _stadium(source: str, title: str, place: str, lat: float, lon: float, town: str = "Tarnów") -> Event:
    return Event(title=title, start=datetime(2027, 3, 29, tzinfo=TZ), all_day=True, location_name=place, town=town, lat=lat, lon=lon,
                 source=SourceRef(source, source, f"https://{source}.example/{hash(title)}"))


def test_one_tournament_told_by_two_papers_without_an_hour_is_one():
    a = _stadium("a", "Turniej żużlowy z okazji stulecia Mościc i 70-lecia tarnowskiego żużla", "Stadion w Mościcach", 50.0087, 20.9247)
    b = _stadium("b", "Międzynarodowy turniej indywidualny żużla", "Stadion Miejski w Tarnowie-Mościcach", 50.0121, 20.9858)
    assert same_event(a, b) and same_event(b, a)
    assert (merged := merge([b, a])).lat == 50.0087 and len(merged.all_sources()) == 2  # not on the Rynek


def test_other_things_at_a_stadium_that_day_stay_apart():
    a = _stadium("a", "Międzynarodowy turniej indywidualny żużla", "Stadion w Mościcach", 50.0087, 20.9247)
    for title, place, town in (("Turniej piłkarski juniorów", "Stadion Miejski w Tarnowie-Mościcach", "Tarnów"),
                               ("Żużlowe zawody par", "Stadion Miejski w Tarnowie-Mościcach", "Tarnów"),
                               ("Turniej par żużla", "Stadion w Mościcach", "Rzeszów")):
        assert not same_event(a, _stadium("b", title, place, 50.0121, 20.9858, town)), (title, place, town)
