"""A parish notice's event that the AI dated a year too early (26.12.2026): put on its day, not left out as a report."""
from datetime import date, datetime

from tarnow_events.models import TZ
from tarnow_events.sources.rss import full_dates, right_year


def ts(*a):
    return datetime(*a, tzinfo=TZ).timestamp()


def test_full_dates_in_headlines():
    assert full_dates("4 niedziela Adwentu 20.12.2026 r.") == [date(2026, 12, 20)]
    assert full_dates("CZWARTA NIEDZIELA ADWENTU 20 GRUDZIEŃ 2026") == [date(2026, 12, 20)]
    assert full_dates("w niedzielę 27.12. o 11:00") == [] and full_dates("31.02.2026") == []


def test_a_day_without_a_year():
    item = {"title": "Parafialne jubileusze małżeńskie", "start": "2025-12-27T11:00", "end": "2025-12-27T12:00"}
    got = right_year(item, "4 niedziela Adwentu 20.12.2026 r.", "W niedzielę 27.12. na Mszy św. o godz. 11:00", None)
    assert (got["start"], got["end"]) == ("2026-12-27T11:00", "2026-12-27T12:00")
    assert right_year(item, "Ogłoszenia", "W niedzielę 27.12.", ts(2026, 12, 20, 8))["start"] == "2026-12-27T11:00"


def test_the_parish_wrote_the_old_year():
    said = "W najbliższy piątek, 1 stycznia, z Maryją wejdziemy w Nowy Rok Pański 2026."
    got = right_year({"start": "2026-01-01T07:00"}, "Niedziela Świętej Rodziny - 27 grudnia 2026", said, None)
    assert got["start"] == "2027-01-01T07:00"


def test_left_as_they_were():
    def same(start, headline, text="", published=None, **kw):
        item = {"start": start, **kw}
        return right_year(item, headline, text, published) is item
    assert same("2026-12-27", "Ogłoszenia 20.12.2026")                      # right already
    assert same("2026-01-06", "Ogłoszenia 4.01.2026", "6 stycznia", ts(2026, 12, 24))  # an old notice, seen only now
    assert same("2025-12-27", "Ogłoszenia 20.12.2026", "jak 27 grudnia 2025 roku")     # the text says that year
    assert same("2026-12-24", "Ogłoszenia 27.12.2026")                      # last week's: a report
    assert same("2026-05-03", "Ogłoszenia 20.12.2026")                      # too far ahead for a weekly notice
    assert same("2025-12-27", "Ogłoszenia") and same(None, "Ogłoszenia 20.12.2026")    # nothing to count from
    assert same("2024-02-29", "Ogłoszenia 20.02.2025")


def test_end_already_in_the_right_year():
    got = right_year({"start": "2025-12-31T23:00", "end": "2027-01-01T01:00"}, "27.12.2026", "", None)
    assert (got["start"], got["end"]) == ("2026-12-31T23:00", "2027-01-01T01:00")
