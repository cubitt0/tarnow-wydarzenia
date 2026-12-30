"""How far a long step has come, in the build's log: "rada: letters and speeches: 24/120 (20%)", a line for every tenth. The parts of
the city wait minutes for each answer of the AI, and one that says nothing until its step ends looks stuck (owner, 31.12.2026)."""
from __future__ import annotations

import logging
import threading


class Progress:
    """Call it for each thing done. Nothing to do: nothing said."""

    def __init__(self, log: logging.Logger, what: str, total: int):
        self.log, self.what, self.total, self.done, self.tenth, self.lock = log, what, total, 0, 0, threading.Lock()
        if total:
            log.info("%s: 0/%d", what, total)

    def more(self, n: int) -> None:
        """Found on the way (below zero: no longer needed)."""
        with self.lock:
            self.total += n

    def __call__(self, n: int = 1) -> None:
        with self.lock:
            self.done += n
            if (tenth := self.done * 10 // max(self.total, 1)) > self.tenth:
                self.tenth = tenth
                self.log.info("%s: %d/%d (%d%%)", self.what, self.done, self.total, self.done * 100 // max(self.total, 1))

    def end(self) -> None:
        """The step is over: said only when something is left for the next build."""
        if self.done < self.total:
            self.log.info("%s: ended at %d/%d", self.what, self.done, self.total)
