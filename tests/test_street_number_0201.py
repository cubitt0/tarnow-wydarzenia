"""Two parties a few doors apart at one hour are two events, also when a source writes the address as the place's name."""
from datetime import datetime

from tarnow_events.dedup import deduplicate
from tarnow_events.models import TZ, Event, SourceRef


def party(sid, title, n, place, address=None, lat=50.01122, lon=20.98369):
    return Event(title=title, start=datetime(2027, 1, 2, 21, tzinfo=TZ), source=SourceRef(sid, sid, f"https://{sid}.example/{n}"),
                 location_name=place, address=address, town="Tarnów", lat=lat, lon=lon, categories=["imprezy"])


def test_an_address_written_as_the_place_s_name_tells_two_clubs_apart():
    """2.1.2027: a club's dance was told only inside the party of the club 80 m away."""
    first = party("club", "Noworoczna Dogrywka", 1, "Blue Velvet Club", "Krakowska 8, 33-100 Tarnów")
    other = party("search", "Noworoczna Potańcówka „Powrót do przeszłości”", 2, "Krakowska 2, Tarnów", lat=50.01159, lon=20.98467)
    assert len(deduplicate([first, other], {})) == 2


def test_the_same_number_written_as_the_name_is_still_one_event():
    first = party("club", "Noworoczna Dogrywka", 1, "Blue Velvet Club", "Krakowska 8, 33-100 Tarnów")
    same = party("search", "Noworoczna Dogrywka w klubie", 2, "Krakowska 8, 33-100 Tarnów, Poland")
    assert len(deduplicate([first, same], {})) == 1
