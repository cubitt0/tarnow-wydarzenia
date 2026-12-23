"""A Pasterka "24 grudnia o północy" is the night to the 25th (24.12.2026)."""

from datetime import datetime

from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.timeinfer import midnight_mass


def mass(title, start, end=None, all_day=False):
    return Event(title=title, start=start, end=end, all_day=all_day, town="Niedzieliska",
                 source=SourceRef("rdn", "RDN", "https://rdn.pl/490655/msza-w-srodku-nocy-pasterka/"))


def test_pasterka_at_midnight_of_the_24th_moves_to_the_25th():
    # RDN: "24 grudnia Mszy św. o północy przewodniczyć będzie biskup" came out as 24.12 00:00.
    e = mass("Pasterka", datetime(2026, 12, 24, 0, 0, tzinfo=TZ))
    assert midnight_mass(e) and e.start == datetime(2026, 12, 25, 0, 0, tzinfo=TZ)
    e = mass("Uroczysta Pasterka z biskupem", datetime(2026, 12, 24, 0, 0, tzinfo=TZ),
             end=datetime(2026, 12, 24, 1, 30, tzinfo=TZ))
    assert midnight_mass(e) and e.end == datetime(2026, 12, 25, 1, 30, tzinfo=TZ)


def test_a_pasterka_on_the_24th_itself_stays():
    # Kopalnia Soli Bochnia holds its Pasterka at 8:30 and 11:00 on the 24th; Podcienia's karaoke one at 23:00.
    for title, hour in (("Pasterka w Kopalni Soli Bochnia", 8), ("Pasterka i kolędowe karaoke", 23)):
        e = mass(title, datetime(2026, 12, 24, hour, 30, tzinfo=TZ))
        assert not midnight_mass(e) and e.start.day == 24
    already = mass("Pasterka", datetime(2026, 12, 25, 0, 0, tzinfo=TZ))
    assert not midnight_mass(already) and already.start.day == 25
    assert not midnight_mass(mass("Pasterka", datetime(2026, 12, 24, tzinfo=TZ), all_day=True))
    assert not midnight_mass(mass("Koncert kolęd", datetime(2026, 12, 24, 0, 0, tzinfo=TZ)))
