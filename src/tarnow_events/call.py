"""Pages the build misses, asked of the proxy at once and read in the same run.

Without this a missed page only goes on proxy-wanted.json, and the next build has it. Here the build posts the list to a
relay the proxy is connected to (TE_RELAY_URL, TE_RELAY_TOKEN), carries on with the other sources, and takes the pages
from the zip the proxy leaves in the private repository's release (TE_PROXY_REPO, TE_PROXY_CACHE_TOKEN), named after the
call. The list is encrypted and signed (http.encrypt_list), the answer signed: the relay can neither read nor make one.

Anything wrong (not set up, nobody there, too late) leaves the build as it was: older copies now, the pages on the
proxy's list for the next build.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import tempfile
import time
from collections import Counter
from pathlib import Path

import httpx

from . import http

log = logging.getLogger(__name__)

WAIT_S = 12 * 60      # how long after a call its pages are waited for
POLL_S = 10
PER_BUILD = 80        # pages asked for in one build
PER_HOST = 20         # of one site; the rest are on the usual list
MAX_CALLS = 3         # answered ones in one stage: at its start, before failed sources are read again, after it (pipeline.py)
MAX_SILENT = 3        # unanswered ones in one stage: the proxy may only have lost its connection for a moment
ZIP_MAX = 200 * 1024 * 1024
API = "https://api.github.com"


def _host(url: str) -> str:
    return http._host(url).removeprefix("www.")


class Calls:
    """One build's calls. send() asks for what is missing now, collect() takes in what came."""

    def __init__(self, file: Path | None = None, run: str = ""):
        env = {k: os.environ.get(k, "").strip() for k in
               ("TE_RELAY_URL", "TE_RELAY_TOKEN", "TE_PROXY_REPO", "TE_PROXY_CACHE_TOKEN")}
        self.relay, self.token, self.repo, self.github = env.values()
        self.on = all(env.values()) and bool(http.PROXY_KEY) and http._bundle_mode()
        # Counted over the run, whose stages may be separate jobs: kept in the cache under the run's number.
        self.file, self.run = file, run
        before = self._before()
        self.asked: set[str] = set(before)
        self.per_host: Counter = Counter(map(_host, before))
        self.silent = 0
        self.pending: dict[str, tuple[set[str], float]] = {}  # call id: (its pages, until when they are waited for)
        self.stats = {"calls": 0, "asked": 0, "got": 0}

    def _before(self) -> list[str]:
        try:
            kept = json.loads(self.file.read_text()) if self.file else {}
        except (OSError, ValueError):
            return []
        return kept.get("asked", []) if kept.get("run") == self.run else []

    def _remember(self) -> None:
        if self.file:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps({"run": self.run, "asked": sorted(self.asked)}))

    def missing(self) -> list[dict]:
        """The pages this build has no recent copy of, those of the sources themselves first. Not Facebook's, nor any page
        read signed in, nor those the proxy reads at times of their own (searches every few days): they keep them."""
        own = [{"url": u, **({"render": True} if u in http._render_urls else {}),
                **({"insecure": True} if u in http._insecure_urls else {})} for u in sorted(http._proxy_urls)]
        slow = http._login_urls | http._copy_only_urls | set(http._wall_urls) | set(http._scroll_urls) \
            | set(http._hours_urls) | set(http._follow_urls)
        out, room = [], PER_BUILD - len(self.asked)
        for w in own + list(http._wanted.values()):
            url = w["url"]
            if url in self.asked or url in slow or w.keys() & {"login", "wall", "scroll", "hours", "follow"} or url in http._gone \
                    or _host(url).endswith(("facebook.com", "fb.me")) or http.proxy_has(url):
                continue
            if len(out) >= room or self.per_host[_host(url)] >= PER_HOST:
                continue
            self.asked.add(url)
            self.per_host[_host(url)] += 1
            out.append(w)
        return out

    def send(self) -> int:
        """Asks the proxy for what is missing; how many pages it took on. Never raises."""
        if not self.on or self.silent >= MAX_SILENT or self.stats["calls"] >= MAX_CALLS + self.silent or not (pages := self.missing()):
            return 0
        now = time.time()
        call_id, t, until = secrets.token_hex(16), int(now * 1000), int((now + WAIT_S) * 1000)
        box = http.encrypt_list(json.dumps({"v": 1, "until": until, "urls": pages}, ensure_ascii=False))
        body = {"id": call_id, "t": t, "box": box, "sig": http._sign("wake", f"{call_id}\n{t}\n{box}".encode())}
        self.stats["calls"] += 1
        try:
            r = httpx.post(f"{self.relay}/wake", json=body, headers={"Authorization": f"Bearer {self.token}"}, timeout=35)
            r.raise_for_status()
            answer = r.json()
        except (httpx.HTTPError, ValueError) as e:
            answer = {"why": type(e).__name__}
        sure = answer.get("acked") and hmac.compare_digest(str(answer.get("sig") or ""), http._sign("wake-ack", call_id.encode()))
        if not sure:
            self.silent += 1  # tried again before the next step; its pages may be asked for again then
            for p in pages:
                self.asked.discard(p["url"])
                self.per_host[_host(p["url"])] -= 1
            log.warning("proxy: called for %d pages, no answer (%s): older copies until it answers", len(pages),
                        answer.get("why") or ("connected" if answer.get("connected") else "not connected"))
            return 0
        urls = {p["url"] for p in pages}
        self.pending[call_id] = (urls, now + WAIT_S)
        http._called.update(urls)
        self._remember()
        self.stats["asked"] += len(urls)
        log.info("proxy: called for %d pages missing here (%d sites)", len(urls), len({_host(u) for u in urls}))
        return len(urls)

    def collect(self, wait: bool = False) -> set[str]:
        """The pages that have come (now in the cache, http.proxy_has); wait: until every call is answered or its time is
        up. A page not asked for any more may go to the live proxy again."""
        came: set[str] = set()
        while self.pending:
            for call_id, name, asset in self._zips():
                urls, _ = self.pending.pop(call_id)
                got = self._load(name, asset) & urls
                came |= got
                http._called.difference_update(urls)
                log.info("proxy: %d of the %d pages called for came", len(got), len(urls))
            for call_id, (urls, until) in list(self.pending.items()):
                if time.time() > until:
                    del self.pending[call_id]
                    http._called.difference_update(urls)
                    log.warning("proxy: %d pages called for did not come in time", len(urls))
            if not wait or not self.pending:
                break
            time.sleep(POLL_S)
        self.stats["got"] += len(came)
        return came

    def _get(self, path: str, accept: str = "application/vnd.github+json") -> httpx.Response:
        r = httpx.get(API + path, headers={"Authorization": f"Bearer {self.github}", "Accept": accept}, timeout=60,
                      follow_redirects=True)
        r.raise_for_status()
        return r

    def _zips(self) -> list[tuple[str, str, int]]:
        """[(call id, file name, asset id)] of the calls answered so far."""
        try:
            assets = self._get(f"/repos/{self.repo}/releases/tags/proxy").json()["assets"]
            return [(i, a["name"], a["id"]) for a in assets for i in list(self.pending)
                    if a["name"].endswith(f"-{i}.zip") and a.get("state") == "uploaded" and a["size"] <= ZIP_MAX]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.info("proxy: the answers cannot be listed now: %s", type(e).__name__)  # not the address: a private repository
            return []

    def _load(self, name: str, asset: int) -> set[str]:
        try:
            body = self._get(f"/repos/{self.repo}/releases/assets/{asset}", "application/octet-stream").content
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / Path(name).name
                path.write_bytes(body)
                return http.load_zip(path)
        except httpx.HTTPError as e:
            log.warning("proxy: an answer could not be downloaded: %s", type(e).__name__)
            return set()


def waiting_sources(sources, came: set[str], asked_by: dict[str, set[str]]) -> list:
    """The sources to read again: those that asked for a page that came, or whose own site it is on."""
    hosts = {_host(u) for u in came}
    ids = set().union(*(asked_by.get(u, set()) for u in came)) if came else set()
    return [s for s in sources if s.cfg.id in ids
            or {_host(u) for u in [s.cfg.url, *(s.cfg.options.get("pages") or [])] if u} & hosts]
