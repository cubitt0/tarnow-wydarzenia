"""Does a short run wait for this long one? The council's runs go one at a time (they share one cache), and a whole one takes hours: when
one for chosen letters ([build: rada=…]) waits behind it, the long run stops asking, saves what it has and makes way. What it did not get to
is left for the next whole run, as when its time is up."""

from __future__ import annotations

import logging
import os
import re
import time

import httpx

log = logging.getLogger(__name__)

SHORT = re.compile(r"\brada\s*=")
JOB = "Jak kto głosował"  # the council's job in .github/workflows/city.yml
EVERY = 90  # s between two looks


class Waiting:
    """Called before every question to the AI; asks GitHub now and then. Anything wrong with the answer: nobody waits."""

    def __init__(self, env=os.environ, get=httpx.get, clock=time.monotonic):
        self.repo, self.run, self.token = env.get("GITHUB_REPOSITORY"), env.get("GITHUB_RUN_ID"), env.get("GITHUB_TOKEN")
        self.get, self.clock, self.next, self.said = get, clock, 0.0, False

    def _ask(self, path: str) -> dict:
        r = self.get(f"https://api.github.com/repos/{self.repo}/actions/{path}", headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"}, timeout=15)
        r.raise_for_status()
        return r.json()

    @staticmethod
    def _asked_for(run: dict) -> str:
        """What a run was asked for: its name when started by hand, a tag of the commit when by a push."""
        if run.get("event") == "workflow_dispatch":
            return run.get("display_title") or ""
        return " ".join(re.findall(r"\[build\s*:([^\]\n]*)\]", (run.get("head_commit") or {}).get("message") or "", re.I)) if run.get("event") == "push" else ""

    def __call__(self) -> bool:
        if self.said or not (self.repo and self.run and self.token) or self.clock() < self.next:
            return self.said
        self.next = self.clock() + EVERY
        try:
            for run in self._ask("runs?per_page=30")["workflow_runs"]:
                if run["status"] == "completed" or str(run["id"]) == self.run or not SHORT.search(self._asked_for(run)):
                    continue
                if any(j["name"].endswith(JOB) and j["status"] not in ("completed", "in_progress") for j in self._ask(f"runs/{run['id']}/jobs?per_page=50")["jobs"]):
                    log.info("run %s waits for chosen letters only: this one makes way", run["id"])
                    self.said = True
                    break
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.info("the queue of runs not read: %s", type(e).__name__)
        return self.said
