from __future__ import annotations

import logging
import re

from .. import contest, http
from ..ai import gemini
from .base import Source, absolutize

log = logging.getLogger(__name__)


class PdfAiSource(Source):
    """Annual event calendars published as PDF ("kalendarz imprez 2026"). Gemini reads the
    PDF itself; the answer is cached by the file's hash, so it costs one AI call per new file.

    `url` is either the PDF or a page linking to it. Options:
      link: regex picking the PDF link on the page (default: first link ending in .pdf)
      insecure_tls: true for sites with a broken certificate chain
      ai_note: extra instructions sent to the AI with this source's PDF only (as in rss.py)
      skip_uncertain: true leaves out rows the source marks with "?" (Source.uncertain)
    """

    type = "pdf_ai"

    def fetch(self):
        ai = gemini(self.settings)  # without a key only a cached answer can be used
        insecure = bool(self.cfg.options.get("insecure_tls"))
        resp = http.get(self.cfg.url, insecure=insecure)
        pdf_url = self.cfg.url
        if "pdf" not in resp.headers.get("content-type", ""):
            rx = re.compile(self.cfg.options.get("link", r"\.pdf$"), re.I)
            html = resp.text
            if not resp.charset_encoding:  # no charset in the header: the page's <meta> says it (a Polish file
                # name in iso-8859-2 read as UTF-8 becomes a link that is not there)
                m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', resp.content[:4096], re.I)
                try:
                    html = resp.content.decode(m.group(1).decode(), errors="replace") if m else html
                except LookupError:  # a charset Python does not know
                    pass
            links = [absolutize(h, self.cfg.url) for h in re.findall(r'href="([^"]+)"', html)]
            pdf_url = next((u for u in links if u and rx.search(u)), None)
            if not pdf_url:
                log.info("%s: no PDF link found on %s", self.cfg.id, self.cfg.url)
                return
            resp = http.get(pdf_url, insecure=insecure)
        for item in ai.extract_events_pdf(pdf=resp.content, source=self.cfg.name, url=pdf_url,
                                          default_location=self.default_location_text(),
                                          note=self.cfg.options.get("ai_note", "")):
            if self.uncertain(item):
                continue
            ev = self.make_event(
                title=item.get("title"),
                start=item.get("start"),
                end=item.get("end"),
                url=pdf_url,
                description=item.get("description"),
                location_name=item.get("location_name"),
                address=item.get("address"),
                town=item.get("town"),
                price=item.get("price"),
                categories=[item.get("category")] if item.get("category") else None,
            )
            if ev:
                ev.contest = contest.read(item.get("konkurs"), pdf_url)
                yield ev
