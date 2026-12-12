"""Descriptions in a little Markdown: paragraphs (a blank line between them), "### " headings, "- " lists ("* " and
"•" too), **bold** and *italic*. The AI writes it (describe.py, ai.DESC_PROMPT); the sources' own texts follow the
same rules, so their "- " lines become lists as well. Nothing else is Markdown here: links stay plain addresses.

desc_html() is the description on the event pages (seo.py); the calendar's descHTML() (kalendarz.html) renders
the same in its event sheet: keep the two in step. plain() is the text for what cannot show formatting:
calendar files and links, meta tags, the promotion banner.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from html import escape

LI = re.compile(r"^\s*[-*•]\s+")
HEAD = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
# Applied to escaped text (desc_html) and to raw text (plain): a quote is either '"' or "&quot;".
BOLD = re.compile(r"\*\*(?=\S)([^*\n]+?)\*\*")
ITALIC = re.compile(r"(^|[\s(„]|&quot;|\")\*(?=[^\s*])([^*\n]+?)\*(?=$|[\s.,;:!?)”]|&quot;|\")")
LEAD_MAX = 280  # a longer first paragraph (a source's own text) is not set in bold
DROP_MIN = 120  # nor is a drop cap put on a shorter one: it would stand beside a single line
# "XXIV Mistrzostwa", "MOSiR zaprasza", "2026": a big first letter would read as a word of its own
_NO_DROP = re.compile(r"^(\d|\w*[A-ZĄĆĘŁŃÓŚŹŻ]\w*[A-ZĄĆĘŁŃÓŚŹŻ])")
_INITIAL = re.compile(r"^((?:<(?:strong|em)>)*)((?:„|&quot;|«|\()*)(\w)")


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
        out.append(("p", "\n".join(l.strip() for l in lines)))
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
    paragraph in bold (if short) with a drop cap (if long enough), then `more` (the "Czytaj dalej" link)."""
    bs = blocks(text)
    if not bs:
        return ""
    first = _bare(bs[0][1]) if bs[0][0] == "p" else ""
    word = re.sub(r"^[„\"«(]+", "", first).split(" ", 1)[0]
    drop = len(first) >= DROP_MIN and not _NO_DROP.match(word)
    parts: list[str] = []
    for i, (kind, val) in enumerate(bs):
        if kind == "h":
            parts.append(f'<h3 class="dh">{inline(linkify(val))}</h3>')
        elif kind == "ul":
            parts.append("<ul>" + "".join(f"<li>{inline(linkify(it))}</li>" for it in val) + "</ul>")
        else:
            html = inline(linkify(val)).replace("\n", "<br>")
            if i == 0 and drop:
                html = _INITIAL.sub(_initial, html, count=1)
            lead = i == 0 and len(first) <= LEAD_MAX
            parts.append(f'<p class="lead">{html}</p>' if lead else f"<p>{html}</p>")
    return f'<div class="desc" data-c="{escape(cat)}">{"".join(parts)}{more}</div>'


def plain(text: str | None) -> str | None:
    """The text without its Markdown: headings as their words, list items after "• ", no asterisks."""
    if not text:
        return text
    t = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]+(.+?)[ \t]*#*$", r"\1", text)
    t = re.sub(r"(?m)^[ \t]*[-*•][ \t]+", "• ", t)  # not \s: it would take the blank line before
    t = ITALIC.sub(r"\1\2", BOLD.sub(r"\1", t))
    return t.replace("**", "")
