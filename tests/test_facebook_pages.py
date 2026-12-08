"""A Facebook Page's upcoming-events list, as the Polish proxy's WebView reads it (logged out)."""

import json
from datetime import date, datetime

from tarnow_events.models import TZ
from tarnow_events.sources.facebook import parse_page_listing, sentence_dates

CARD = ('{"__typename":"Event","id":"2602444163551539","name":"Koncert: Piotr Pociask Quartet | Jazzowa Jesie\\u0144 w TCK",'
        '"is_canceled":false,"event_creator":{"__typename":"User","name":"Tarnowskie Centrum Kultury"},'
        '"event_place":{"__typename":"FreeformPlace","contextual_name":"Rynek 5, 33-100 Tarn\\u00f3w, Poland",'
        '"location":{"reverse_geocode":{"city":"Tarn\\u00f3w"}}},"day_time_sentence":"Pt, 11 gru o 19:30 CET",'
        '"url":"https:\\/\\/www.facebook.com\\/events\\/2602444163551539\\/"},'
        '"image":{"uri":"https:\\/\\/scontent-waw2-2.xx.fbcdn.net\\/v\\/poster.png?oe=6B1E6921"}')


def test_cards_are_read_from_the_page_json():
    html = f"<script>{{\"edges\":[{{\"node\":{{\"id\":\"x\",\"node\":{CARD}}}}}]}}</script>"
    [card] = parse_page_listing(html + html)  # the same card twice in the page: once
    assert card["title"] == "Koncert: Piotr Pociask Quartet | Jazzowa Jesień w TCK"
    assert card["place"] == "Rynek 5, 33-100 Tarnów, Poland" and card["town"] == "Tarnów"
    assert card["image"].startswith("https://scontent-waw2-2.xx.fbcdn.net/") and not card["cancelled"]


def test_sentences():
    today = date(2026, 12, 8)
    assert sentence_dates("Pt, 11 gru o 19:30 CET", today) == (datetime(2026, 12, 11, 19, 30, tzinfo=TZ), None)
    assert sentence_dates("Sob, 2 sty 2027 o 19:30 CET", today)[0] == datetime(2027, 1, 2, 19, 30, tzinfo=TZ)
    assert sentence_dates("Pt, 11 gru", today) == (date(2026, 12, 11), None)
    start, end = sentence_dates("11 gru o 18:00 – 13 gru o 22:00", today)
    assert (start.day, end.day, end.hour) == (11, 13, 22)
    # signed in, the near ones are relative, counted from the day the page was fetched (Tue 8.12)
    assert sentence_dates("piątek w tym tygodniu o 21:00", today)[0] == datetime(2026, 12, 11, 21, 0, tzinfo=TZ)
    assert sentence_dates("niedziela w tym tygodniu o 17:00", today)[0].day == 13
    assert sentence_dates("wtorek w przyszłym tygodniu o 18:00", today)[0].day == 15
    assert sentence_dates("jutro o 19:00", today)[0] == datetime(2026, 12, 9, 19, 0, tzinfo=TZ)
    assert sentence_dates("Wydarzenie trwa", today) is None
    assert sentence_dates("Śr, 6 sty o 18:00", date(2026, 12, 28))[0].year == 2027
