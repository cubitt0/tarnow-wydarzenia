"""Our own open model, asked before Google's by the parts of the city (ai.ask_info). There is no password: a job on GitHub shows a pass
that GitHub signed for it (OIDC), made for this one question, so nobody else can ask. Needs TE_AI_HOME_URL and, in the job, the
permission id-token: write. No answer, for whatever reason, is None: the caller goes on to Google as before."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import httpx

log = logging.getLogger(__name__)
TEXT, PICTURES = "muse-1.5-30b", "gemma-4-26b"  # compared on the site's own questions, 30.12.2026
PAGE = 900  # tokens of thinking for a photographed page: as exact as with 3000, 9 s instead of 30 (9 pages, 30.12.2026)
BRIEF = {"rada": 1000}  # tokens of thinking for a part whose summaries come out as good with less (13 questions, 30.12.2026); the others: all
WAIT = 1800  # s for one answer: the parts of the city ask side by side and are answered in turn
AT_ONCE = 3  # questions it answers side by side
PAUSE = 4  # between two looks for an answer
KNOCKS, KNOCK = 8, 15  # a question nobody takes is brought again so many times, so many seconds apart: a line broken for three
# seconds put every page of the council's questions off to the next build (31.12.2026)
TRIES, REST = 2, 600  # so many questions in a row nobody took even so: left alone for so many seconds
WAITS = 4  # so many of those rests are waited out in a run by the questions nobody else may answer (Own.wait)
FAILED = {"model", "failed", "request"}  # what the gate itself says of a question it gave up; any other error is the line's


def side_by_side(n: int, jobs, call):
    """(job, call(job)) for every job, in their order, n calls at a time. The jobs are taken one by one, as there is room: what they
    are read from may change while the earlier ones are answered. n of 1: one after another, with no thread."""
    if n < 2:
        for j in jobs:
            yield j, call(j)
        return
    with ThreadPoolExecutor(n) as pool:
        line = deque()
        for j in jobs:
            line.append((j, pool.submit(call, j)))
            while len(line) >= 2 * n or line and line[0][1].done():
                j, done = line.popleft()
                yield j, done.result()
        while line:
            j, done = line.popleft()
            yield j, done.result()


class Own:
    def __init__(self, url: str | None = None):
        self.url = (url or os.environ.get("TE_AI_HOME_URL") or "").rstrip("/")
        self.token_url, self.token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
        self.silent, self.until, self.waited = 0, 0.0, set()

    @property
    def known(self) -> bool:
        """There is such a model for this run, be it left alone just now."""
        return bool(self.url and self.token_url and self.token)

    @property
    def on(self) -> bool:
        return self.known and time.monotonic() >= self.until

    def wait(self) -> None:
        """Until it may be asked again, a few times in a run."""
        until = self.until
        if self.known and not self.on and (until in self.waited or len(self.waited) < WAITS):
            self.waited.add(until)
            time.sleep(max(0.0, until - time.monotonic()))

    def _nobody(self, why: str) -> None:
        log.info("own model: %s", why)
        self.silent += 1
        if self.silent >= TRIES:
            self.silent, self.until = 0, time.monotonic() + REST

    @staticmethod
    def _gave_up(r: httpx.Response) -> bool:
        try:
            return r.json().get("error") in FAILED
        except (ValueError, AttributeError):
            return False

    def _pass(self, body: bytes) -> str:
        """GitHub's signature under this very question (its SHA-256 is the audience)."""
        r = httpx.get(self.token_url, params={**dict(httpx.URL(self.token_url).params), "audience": "tarnow-ai:" + hashlib.sha256(body).hexdigest()},
                      headers={"Authorization": f"Bearer {self.token}"}, timeout=20)
        r.raise_for_status()
        return r.json()["value"]

    def ask(self, model: str, question: dict) -> httpx.Response | None:
        """The answer in the form Google's have."""
        if not self.on:
            return None
        body, lost = json.dumps({"model": model, **question}, ensure_ascii=False).encode(), 0
        try:
            for knock in range(KNOCKS):
                if knock:
                    time.sleep(KNOCK)
                try:
                    r = httpx.post(self.url + "/ask", content=body, headers={"Authorization": f"Bearer {self._pass(body)}", "Content-Type": "application/json"}, timeout=90)
                    why = str(r.status_code)
                except httpx.HTTPError as e:
                    r, why = None, type(e).__name__
                if r is not None and r.status_code in (202, 400):
                    break
            else:
                return self._nobody(f"not now ({why})")
            if r.status_code == 400:
                log.info("own model: a question it does not take")
                return None
            at, end = f"{self.url}/ask/{r.json()['id']}", time.monotonic() + WAIT
            while time.monotonic() < end and lost < 20:
                time.sleep(PAUSE)
                try:
                    r = httpx.get(at, timeout=60)
                except httpx.HTTPError:
                    lost += 1
                    continue
                if r.status_code == 200:
                    self.silent = 0
                    return r
                if r.status_code == 202:
                    lost = 0
                elif r.status_code in (400, 404) or r.status_code == 500 and self._gave_up(r):
                    log.info("own model: no answer (%d)", r.status_code)
                    return None
                else:  # the line broke for a moment
                    lost += 1
        except (httpx.HTTPError, ValueError, KeyError) as e:
            return self._nobody(type(e).__name__)
        return self._nobody("no answer in time")
