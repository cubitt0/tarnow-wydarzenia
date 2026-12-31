"""31.12.2026: the calendar goes back as far as the page archive has events, a file a month (dawne.py)."""
import json
from datetime import datetime, timedelta

from tarnow_events import archive, dawne
from tarnow_events.models import TZ, Event, SourceRef
from tarnow_events.pipeline import calendar_row

SINCE = datetime(2026, 12, 24, 14, tzinfo=TZ)


def made(uid, start, end=None, title=None, **kw):
    return Event(title=title or f"Koncert {uid}", start=start, end=end, town="Tarnów", location_name=kw.pop("place", f"Klub {uid}"), categories=["koncerty"],
                 description="Długi opis", uid=uid, source=SourceRef("a", "A", f"https://a.pl/{uid}"), **kw)


def busy(weeks=4, first=datetime(2026, 11, 26, 19, tzinfo=TZ)):
    return [made(f"d{n}", first + timedelta(days=n // 3, minutes=n % 3)) for n in range(weeks * 21)]


def write(tmp_path, events, listed=(), **rec):
    arch = {e.uid: {"event": archive.dump(e), "path": f"wydarzenie/{e.uid}/", "gone": False, "seen": f"2026-12-20T10:00:{i % 60:02}+00:00",
                    **rec.get(e.uid, {})} for i, e in enumerate(events)}
    past = dawne.write(tmp_path, arch, set(listed), SINCE, lambda e, paths: calendar_row(e, paths, "https://x.pl"))
    months = {f.stem: json.loads(f.read_text()) for f in (tmp_path / "dawne").glob("*.json")} if past else {}
    return past, months


def test_a_file_for_each_month_back_to_the_first_whole_week(tmp_path):
    alone = made("alone", datetime(2026, 10, 3, 18, tzinfo=TZ))  # the archive's odd early page is no calendar
    past, months = write(tmp_path, [alone, *busy()])
    assert past["from"] == "2026-11-26" and past["to"] == "2026-12-24"
    assert set(past["m"]) == set(months) == {"2026-11", "2026-12"}
    assert len(months["2026-11"]) == 15 and "alone" not in str(months)


def test_only_what_the_calendar_does_not_list_itself_and_what_took_place(tmp_path):
    listed, gone = made("listed", datetime(2026, 12, 20, 18, tzinfo=TZ)), made("gone", datetime(2026, 12, 20, 18, tzinfo=TZ))
    recent, morning = made("recent", datetime(2026, 12, 26, 18, tzinfo=TZ)), made("morning", datetime(2026, 12, 24, 10, tzinfo=TZ))
    _, months = write(tmp_path, [*busy(), listed, gone, recent, morning], ["listed"], gone={"gone": True})
    ids = {r["id"] for r in months["2026-12"]}
    assert "morning" in ids and not ids & {"listed", "gone", "recent"}


def test_an_event_over_two_months_is_in_both_files_and_its_copy_in_none(tmp_path):
    show = made("show", datetime(2026, 11, 28, tzinfo=TZ), datetime(2026, 12, 3, tzinfo=TZ), all_day=True)
    at = datetime(2026, 12, 13, 10, tzinfo=TZ)
    a, b = (made(u, at, title="V Szkolny Kiermasz Bożonarodzeniowy w Zbylitowskiej Górze", place="Szkoła Podstawowa") for u in ("first", "second"))
    _, months = write(tmp_path, [*busy(), show, a, b], second={"seen": "2026-12-21T10:00:00+00:00"})
    assert all(any(r["id"] == "show" for r in m) for m in months.values())
    assert {r["id"] for r in months["2026-12"]} & {"first", "second"} == {"second"}


def test_a_row_is_short_and_leads_to_the_events_page(tmp_path):
    _, months = write(tmp_path, busy())
    row = months["2026-12"][0]
    assert row["u"].startswith("wydarzenie/") and row["src"] and "d" not in row and None not in row.values()


def test_nothing_to_go_back_to(tmp_path):
    assert write(tmp_path, [])[0] is None and not (tmp_path / "dawne").exists()
