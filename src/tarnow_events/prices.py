"""The price as the "Bilety" box shows it (calendar sheet, event page): one tidy amount, the source's own words
when they say more, and the button to the ticket shop or the sign-up form.

Sources write prices every which way ("od 53,00 pln", "127.44 PLN", "35 zł – 60 zł", "normalny - 50 zł, ulgowy -
45 zł"); the box shows "od 53 zł", "127,44 zł", "35–60 zł", "45–50 zł". Built once here: the calendar gets the
parts in calendar.json ("pb"), the event pages (seo.py) render the same parts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .tickets import is_ticket_url

# Free entry (the calendar's priceHTML() and seo.py use the same words).
FREE = re.compile(r"^(0([.,]0+)?\s*(zł|pln)?$|free|bezp[łl]at|wst[eę]p (wolny|bezp|darm)|wej[sś]cie (wolne|bezp|darm)|wolny"
                  r"|udzia[łl] bezp|darmow)", re.I)
# A number, thousands grouped or not: "3 600" and "3.600" are 3600 (a driving course read as 600 zł, 15.12.2026),
# "127.44" and "53,00" have grosze.
_NUM = r"(?:\d{1,3}(?:[ \u00a0\u202f.]\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
# An amount: a number followed by zł/PLN, or the first number of a range that ends in zł ("35 – 60 zł", "od 12 do 20 zł").
_AMOUNT = re.compile(rf"(?<![\d.,])({_NUM})(?=\s*(?:zł|pln|[–-]\s*{_NUM}\s*(?:zł|pln)|do\s+\d))", re.I)
# Just an amount or a range: nothing worth repeating under the tidy figure.
_SIMPLE = re.compile(rf"(?i)\s*(od\s*)?{_NUM}\s*(zł|pln)?(\s*[–-]\s*{_NUM}\s*(zł|pln))?\s*")


def _number(text: str) -> float:
    """"3 600" → 3600, "3.600" → 3600, "127.44" → 127.44, "1 537,50" → 1537.5."""
    t = re.sub(r"[ \u00a0\u202f]", "", text)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d{1,2})?", t):
        t = t.replace(".", "")
    return float(t.replace(",", "."))


@dataclass(frozen=True)
class Price:
    amount: str              # the big figure: "od 53 zł", "35–60 zł", "Wstęp wolny", or the source's words
    detail: str | None       # the source's own words when they say more, and/or the shop's name
    action: str | None       # the button: "Kup bilet", "Zapisz się" (None: no link, or the event is off)
    free: bool
    words: bool = False      # the amount is the source's words, no figure in them ("Bilety dostępne na miejscu")

    def compact(self) -> list:
        """For calendar.json: [amount, detail, action, free, words]."""
        return [self.amount, self.detail, self.action, int(self.free), int(self.words)]


def plainly_free(e) -> bool:
    """A parish's free event: nobody expects to pay for a Mass, so no "Wstęp wolny" on it (owner, 25.12.2026). The price
    itself stays, for the planner's "Za darmo". One with tickets or a sign-up keeps its box, and so does a paid one."""
    return bool(e.price and not e.tickets and e.all_sources()[0].source_id.startswith("parafia-")
                and (p := price_parts(e.price, None)) and p.free)


def shown_price(e) -> str | None:
    """The price as the pages and calendars show it."""
    return None if plainly_free(e) else e.price


def _money(x: float) -> str:
    """40 → "40", 1537.5 → "1537,50": whole złoty without grosze, otherwise always two digits."""
    s = f"{x:.2f}"
    return (s[:-3] if s.endswith(".00") else s).replace(".", ",")


def price_parts(price: str | None, tickets: str | None, *, can_buy: bool = True) -> Price | None:
    """None when there is neither a price nor a ticket link. can_buy=False (cancelled, already over): no button."""
    if not price and not tickets:
        return None
    link = tickets if can_buy else None
    host = (urlsplit(tickets).hostname or "").removeprefix("www.") if tickets else ""
    if not price:
        return Price("Bilety online", host or None, "Kup bilet" if link else None, False)
    text = price.strip()
    paid = [_number(n) for n in _AMOUNT.findall(text)]
    paid = [n for n in paid if n > 0]
    if FREE.match(text) and not paid:
        # A free event in a ticket shop gives out free tickets; any other link is a sign-up form.
        shop = is_ticket_url(tickets)
        return Price("Wstęp wolny", (f"Wejściówki: {host}" if shop else f"Zapisy: {host}") if tickets else None,
                     ("Zarezerwuj" if shop else "Zapisz się") if link else None, True)
    if not paid:
        return Price(text, host or None, "Kup bilet" if link else None, False, words=True)
    lo, hi = (0.0 if FREE.match(text) else min(paid)), max(paid)  # "Free – 30 zł"
    amount = f"{_money(lo)} zł" if lo == hi else f"{_money(lo)}–{_money(hi)} zł"
    if lo == hi and re.match(r"(?i)od\b", text):
        amount = "od " + amount
    own = None if _SIMPLE.fullmatch(text) else text
    return Price(amount, " · ".join(p for p in (own, host) if p) or None, "Kup bilet" if link else None, False)
