"""Descriptions in a little Markdown: paragraphs (a blank line between them), "### " headings, "- " lists ("* " and
"•" too), **bold** and *italic*. The AI writes it (describe.py, ai.DESC_PROMPT); the sources' own texts follow the
same rules, so their "- " lines become lists as well. Links: a bare address, or [words](address) where the source
linked words to a page ("Regulamin imprez MBP (PDF 600 KB)", images.full_text keeps them); nothing else is Markdown.

Phone numbers and e-mail addresses in the text are found too: underlined in the text, where a click copies them
(the page's script), and once more as buttons under the text ("Zadzwoń", "Napisz": tel: and mailto: links).
Hashtags ("#TarnówGra") are printed in the category's colour and do nothing; a paragraph of hashtags only (Facebook
posts end with a dozen) becomes one loose row of them.

desc_html() is the description on the event pages (seo.py); the calendar's descHTML() (kalendarz.html) renders
the same in its event sheet: keep the two in step. plain() is the text for what cannot show formatting:
calendar files and links, meta tags, the promotion banner.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from html import escape

LI = re.compile(r"^\s*[-*•]\s+")
HEAD = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
# Applied to escaped text (desc_html) and to raw text (plain): a quote is either '"' or "&quot;".
BOLD = re.compile(r"\*\*(?=\S)([^*\n]+?)\*\*")
ITALIC = re.compile(r"(^|[\s(„]|&quot;|\")\*(?=[^\s*])([^*\n]+?)\*(?=$|[\s.,;:!?)”]|&quot;|\")")
DROP_MIN = 120  # nor is a drop cap put on a shorter one: it would stand beside a single line
# "XXIV Mistrzostwa", "MOSiR zaprasza", "2026": a big first letter would read as a word of its own
_NO_DROP = re.compile(r"^(\d|\w*[A-ZĄĆĘŁŃÓŚŹŻ]\w*[A-ZĄĆĘŁŃÓŚŹŻ])")
_INITIAL = re.compile(r"^((?:<(?:strong|em)>)*)((?:„|&quot;|«|\()*)(\w)")
# "𝟓𝟏𝟓 𝟐𝟔𝟐 𝟔𝟕𝟒": Facebook posts write numbers in "bold" mathematical digits; plain digits read and dial the same
_MATH_DIGIT = re.compile("[\U0001D7CE-\U0001D7FF]")
_EMAIL = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
# 9 digits, as Polish numbers are written: "794698074", "602 794 991", "795-095-519", "14 630 03 50", "(14) 656 09 62",
# with "+48 " or "0048" before. Not a part of a longer number, a date ("12.12.2026"), a postcode or a house number.
_PHONE = (r"(?<![\w+])(?<!\d[.,/-])((?:\+|00)48[ \u00a0]?)?"
          r"(\(?\d{2}\)?[ .-]?\d{3}[ .-]?\d{2}[ .-]?\d{2}|\d{3}[ .-]?\d{3}[ .-]?\d{3})(?![\w-]?\d)")
CONTACT = re.compile(f"({_EMAIL})|{_PHONE}")
_MOBILE = re.compile(r"^(45|50|51|53|57|60|66|69|72|73|78|79|88)")
# A link: [words](address) (group 1 the words, 2 the address), or a bare address (neither group). One pattern, so the
# address inside a [words](address) is not linked a second time. The calendar's linkify() uses the same.
LINK = re.compile(r'\[([^\[\]\n]{1,200})\]\((https?://[^\s()<>"]+)\)|https?://[^\s<>"]+')
# "#TarnówGra", "#weekendwtarnowie": a word after "#" with a letter in it; not "#1", "&#39;", "##" or "/#/" in an address
_TAG = r"#\w*[^\W\d_]\w*"
HASHTAG = re.compile(rf"(?<![\w&#/])({_TAG})")
# a line of hashtags only, maybe with commas or dots between them. Possessive (a hashtag is its whole word, checked to
# have a letter by a lookahead): with _TAG's overlapping \w* the engine tried every split of every tag before failing,
# and ten hashtags before "Wyświetl mniej" took 119 s, twice a build (20.12.2026: 4 of the build's minutes).
_TAGS_LINE = re.compile(r"^(?:#(?=\w*[^\W\d_])\w++[\s,.;·|]*+)+$")
_MD_LINK = re.compile(r'\[([^\[\]\n]{1,200})\]\((https?://[^\s()<>"]+)\)')


# "𝐁𝐢𝐮𝐫𝐨 𝐎𝐛𝐬ł𝐮𝐠𝐢 𝐊𝐥𝐢𝐞𝐧𝐭𝐚 / 𝐊𝐚𝐬𝐚": Facebook posts "bold" text with mathematical letters, which show in another font,
# are skipped by search and read out letter by letter. The generators have no "ł", so it sits plain inside the word.
_MATH = "[\U0001D400-\U0001D7FF]"
_STYLED_WORD = rf"[^\W_]*{_MATH}[^\W_]*"
_STYLED_RUN = re.compile(rf"{_STYLED_WORD}(?:[ \t/&,.:;'’!?–-]+{_STYLED_WORD})*")


def unstyle(text: str | None, mark: bool = True) -> str | None:
    """Mathematical letters and digits as plain ones; with mark, a run of bold letters in **bold** and of italic
    ones in *italic* (titles: mark=False, they have no formatting)."""
    if not text or not re.search(_MATH, text):
        return text

    def run(m: re.Match) -> str:
        names = [unicodedata.name(c, "") for c in m[0] if re.match(_MATH, c) and c.isalpha()]
        plain = unicodedata.normalize("NFKC", m[0])
        if not mark or not names:  # digits only ("𝟓𝟏𝟓 𝟐𝟔𝟐 𝟔𝟕𝟒"): just plain digits
            return plain
        if any("BOLD" in n for n in names):
            return f"**{plain}**"
        return f"*{plain}*" if any("ITALIC" in n for n in names) else plain
    return _STYLED_RUN.sub(run, text)


def digits(text: str) -> str:
    """Mathematical digits ("𝟓𝟏𝟓") as plain ones."""
    return _MATH_DIGIT.sub(lambda m: str((ord(m[0]) - 0x1D7CE) % 10), text)


def phone_label(prefix: str | None, number: str) -> str:
    """9 digits as people write them: a mobile "794 698 074", a landline with its area code "14 630 03 50"."""
    if _MOBILE.match(number):
        grouped = f"{number[:3]} {number[3:6]} {number[6:]}"
    else:
        grouped = f"{number[:2]} {number[2:5]} {number[5:7]} {number[7:]}"
    return ("+48 " if prefix else "") + grouped


def _contacts(html: str, found: list[tuple[str, str, str]]) -> str:
    """Phone numbers and e-mails in escaped text (outside its links) as buttons that copy them; each one also
    goes into `found` as (kind, link, label), once."""
    def one(m: re.Match) -> str:
        if m[1]:
            kind, link, label = "mail", f"mailto:{m[1]}", m[1]
        else:
            number = re.sub(r"\D", "", m[3])
            kind, link, label = "call", f"tel:+48{number}", phone_label(m[2], number)
        if link not in (f[1] for f in found):
            found.append((kind, link, label))
        what = "numer" if kind == "call" else "adres"
        return (f'<button type="button" class="ct" data-ct="{kind}" data-copy="{label}" title="Kliknij, aby skopiować" '
                f'aria-label="Kopiuj {what} {label}">{label.replace(" ", chr(160))}</button>')
    parts = re.split(r"(<a\b[^>]*>.*?</a>)", html, flags=re.S)
    return "".join(part if i % 2 else CONTACT.sub(one, part) for i, part in enumerate(parts))


def hashtag(tag: str) -> str:
    """"#TarnówGra" printed: the word in the category's colour, its "#" lighter."""
    return f'<span class="ht"><i>#</i>{tag[1:]}</span>'


def _hashtags(html: str) -> str:
    """Hashtags in escaped text, outside its links and tags."""
    parts = re.split(r"(<a\b[^>]*>.*?</a>|<[^>]+>)", html, flags=re.S)
    return "".join(part if i % 2 else HASHTAG.sub(lambda m: hashtag(m[1]), part) for i, part in enumerate(parts))


def tags_only(text: str) -> bool:
    """A paragraph made of hashtags only."""
    return all(_TAGS_LINE.match(l.strip()) for l in text.split("\n"))


def contact_buttons(found: list[tuple[str, str, str]]) -> str:
    """Under the text: "Zadzwoń" (tel:) and "Napisz" (mailto:) with the number or the address."""
    if not found:
        return ""
    return '<div class="cbtns">' + "".join(
        f'<a class="cbtn" href="{escape(link)}"><span class="ms">{kind}</span>'
        f'<span><small>{"Zadzwoń" if kind == "call" else "Napisz"}</small>{escape(label)}</span></a>'
        for kind, link, label in found) + "</div>"


def blocks(text: str) -> list[tuple[str, object]]:
    """("h", heading) / ("ul", [items]) / ("p", paragraph with its line breaks), in order."""
    out: list[tuple[str, object]] = []
    for b in re.split(r"\n\s*\n", text or ""):
        lines = [l for l in b.strip().split("\n") if l.strip()]
        if not lines:
            continue
        h = HEAD.match(lines[0].strip())
        if h:
            out.append(("h", h[1]))
            lines = lines[1:]
            if not lines:
                continue
        k = next((i for i, l in enumerate(lines) if LI.match(l)), -1)
        if k >= 0 and all(LI.match(l) for l in lines[k:]):
            if k:
                out.append(("p", "\n".join(lines[:k])))
            items = [LI.sub("", l).strip() for l in lines[k:]]
            if not k and out and out[-1][0] == "ul":
                out[-1][1].extend(items)  # "- a\n\n- b" is one list
            else:
                out.append(("ul", items))
            continue
        lines = [l.strip() for l in lines]
        k = len(lines)
        while k and _TAGS_LINE.match(lines[k - 1]):
            k -= 1
        if 0 < k < len(lines):  # "…zapraszamy!\n#tarnów #koncert": the hashtags in a paragraph of their own
            out.append(("p", "\n".join(lines[:k])))
            lines = lines[k:]
        out.append(("p", "\n".join(lines)))
    return out


def inline(html: str) -> str:
    """**bold** and *italic* in escaped text. An unmatched "**" (a text cut mid-phrase) is dropped."""
    html = BOLD.sub(r"<strong>\1</strong>", html)
    return ITALIC.sub(r"\1<em>\2</em>", html).replace("**", "")


def _initial(m: re.Match) -> str:
    """The drop cap: the first letter; a quote before it goes in its own span (it hangs in the margin)."""
    quote = f'<span class="q">{m[2]}</span>' if m[2] else ""
    return f'{m[1]}<span class="ini">{quote}{m[3]}</span>'


def _bare(text: str) -> str:
    return text.replace("*", "")


def desc_html(text: str, linkify: Callable[[str], str] = escape, more: str = "", cat: str = "inne") -> str:
    """The description as the page shows it: <div class="desc"> with paragraphs, headings and lists, the first
    paragraph in bold (if short) with a drop cap (if long enough), the contacts' buttons, then `more` (the
    "Czytaj dalej" link)."""
    bs = blocks(digits(text or ""))
    found: list[tuple[str, str, str]] = []

    def html_of(s: str) -> str:
        return inline(_hashtags(_contacts(linkify(s), found)))

    if not bs:
        return ""
    first = _bare(bs[0][1]) if bs[0][0] == "p" else ""
    word = re.sub(r"^[„\"«(]+", "", first).split(" ", 1)[0]
    drop = len(first) >= DROP_MIN and not _NO_DROP.match(word)
    parts: list[str] = []
    for i, (kind, val) in enumerate(bs):
        if kind == "h":
            parts.append(f'<h3 class="dh">{html_of(val)}</h3>')
        elif kind == "ul":
            parts.append("<ul>" + "".join(f"<li>{html_of(it)}</li>" for it in val) + "</ul>")
        elif tags_only(val):
            parts.append('<p class="hts">' + " ".join(hashtag(t) for t in HASHTAG.findall(val)) + "</p>")
        else:
            html = html_of(val).replace("\n", "<br>")
            if i == 0 and drop:
                html = _INITIAL.sub(_initial, html, count=1)
            parts.append(f"<p>{html}</p>")  # no paragraph in bold: only the words the text sets in **bold** (17.12.2026)
    return f'<div class="desc" data-c="{escape(cat)}">{"".join(parts)}{contact_buttons(found)}{more}</div>'


def plain(text: str | None) -> str | None:
    """The text without its Markdown: headings as their words, list items after "• ", no asterisks, a link as
    its words with the address after them in brackets."""
    if not text:
        return text
    t = _MD_LINK.sub(r"\1 (\2)", digits(text))
    t = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]+(.+?)[ \t]*#*$", r"\1", t)
    t = re.sub(r"(?m)^[ \t]*[-*•][ \t]+", "• ", t)  # not \s: it would take the blank line before
    t = ITALIC.sub(r"\1\2", BOLD.sub(r"\1", t))
    return t.replace("**", "")
