"""HTML → compact text with links kept as [text](href), for feeding pages to the LLM."""

from __future__ import annotations

import re
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser, LexborNode as Node

DROP = "script, style, noscript, svg, iframe, form, nav, footer, header, template"
BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "article", "section", "br", "dd", "dt", "time"}
BLOCK_CSS = ", ".join(sorted(BLOCK - {"br", "time"}))


def html_to_text(html: str, base_url: str, selector: str | None = None, card_links: bool = False) -> str:
    """card_links: a link wrapping a whole card (date, title, venue, price as separate blocks) keeps those
    blocks on their own lines, its address after them; otherwise a link's text is joined into one line."""
    tree = HTMLParser(html)
    root: Node | None = None
    if selector:
        nodes = tree.css(selector)
        if nodes:
            # Concatenate all matches - e.g. every ".event-item" on a listing page.
            return "\n\n".join(_render(n, base_url, card_links) for n in nodes).strip()
    for n in tree.css(DROP):
        n.decompose()
    root = tree.css_first("main") or tree.body or tree.root
    return _render(root, base_url, card_links) if root else ""


def _render(node: Node, base_url: str, card_links: bool = False) -> str:
    out: list[str] = []

    def walk(n: Node) -> None:
        tag = n.tag
        if tag == "-text":
            out.append(n.text(deep=False))
            return
        if tag in ("script", "style", "noscript", "svg"):
            return
        if tag == "a":
            text = " ".join(n.text().split())
            href = n.attributes.get("href") or ""
            if card_links and n.css_first(BLOCK_CSS):
                # TCK's cards: "11.12.2026Więcej o wydarzeniu: Jazzowa Jesień…Piwnice TCKbilety: 50 zł" read as one
                # word salad, and the AI skipped some of them.
                out.append("\n")
                child = n.child
                while child is not None:
                    walk(child)
                    child = child.next
                if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                    out.append(f"\n[więcej]({urljoin(base_url, href)})\n")
                return
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")) and text:
                out.append(f"[{text}]({urljoin(base_url, href)})")
            elif text:
                out.append(text)
            return
        if tag == "img":
            alt = (n.attributes.get("alt") or "").strip()
            if alt:
                out.append(f" {alt} ")
            return
        if tag == "time" and n.attributes.get("datetime"):
            out.append(f" [{n.attributes['datetime']}] ")
        if tag in BLOCK:
            out.append("\n")
        child = n.child
        while child is not None:
            walk(child)
            child = child.next
        if tag in BLOCK:
            out.append("\n")
        if tag in ("td", "th"):  # a table's cells apart: "Czchów7 grudnia9.00–17.00" read as one word
            out.append(" | ")

    walk(node)
    text = "".join(out)
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", text)
    return "\n".join(line.strip(" |") for line in text.splitlines()).strip()  # no cell mark at a row's ends


def chunks(text: str, size: int = 25000) -> list[str]:
    """Split on paragraph boundaries so one event is not cut in half."""
    if len(text) <= size:
        return [text]
    parts, cur, cur_len = [], [], 0
    for para in text.split("\n\n"):
        if cur_len + len(para) > size and cur:
            parts.append("\n\n".join(cur))
            cur, cur_len = [], 0
        cur.append(para[:size])
        cur_len += len(para) + 2
    if cur:
        parts.append("\n\n".join(cur))
    return parts
