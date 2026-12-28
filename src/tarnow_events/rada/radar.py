"""The questions of /jak-kto-glosowal/radar/: which votes tell the members of the council apart. Chosen by the votes alone, so a
new session changes them by itself: those that divided the council, a few from every topic, each matter once."""

from __future__ import annotations

import re
from collections import Counter

from .protokol import fold
from .tematy import TOPICS
from .uchwaly import words

EACH, ALL = 3, 24  # questions of one topic, of the whole radar
ENOUGH = 15  # fewer, and there is no radar yet (owner, 28.12.2026)
MATTER = 2  # questions about one matter (a road, a crematorium), known by the rare words they share
RARE = 12  # votes a word may stand in, to be rare
LEAST = 4  # members on the smaller side
TWIN = re.compile(r"planie finansowym|prognoz\w* finansow", re.I)  # voted together with the budget it follows


def divided(g: str) -> float:
    """0: all alike; near .5: half against half. Who abstained stands between."""
    z, p, w = (g.count(c) for c in "ZPW")
    return min(z, p + w / 2) / (z + p + w) if min(z, p + w) >= LEAST else 0


def alike(a: str, b: str) -> bool:
    both = [(x, y) for x, y in zip(a, b, strict=True) if x in "ZPW" and y in "ZPW"]
    return bool(both) and sum(x == y for x, y in both) >= .85 * len(both)


def turned(v: dict) -> bool:
    """A vote on a complaint or petition is mostly a vote to refuse it: a question that does not say so has its "yes" the wrong
    way round."""
    return bool(re.search(r"\bskarg|\bpetycj|\bwezwani", f"{v['t']} {v['full']}", re.I)) and not re.search(r"odrzuc|odm[óo]w|bezzasadn|uzna|uwzględn|oddal", v["ai"]["py"], re.I)


def stems(v: dict) -> set[str]:
    return {w[:7] for w in re.findall(r"[a-z]{7,}", fold(f"{v['t']} {v['full']}"))}


def questions(votes: list[dict]) -> list[dict]:
    """[{v: the vote's place in votes, t: its topic}], topic by topic."""
    fit = [(divided(v["g"]), i, v) for i, v in enumerate(votes) if v["u"] and not v.get("taj") and v["te"] and {"o", "za", "pr", "py"} <= set(v.get("ai") or {}) and not TWIN.search(v["t"] + v["full"]) and not turned(v)]
    common = Counter(w for v in votes if v["u"] for w in stems(v))
    rare = lambda v: {w for w in stems(v) if common[w] <= RARE}  # noqa: E731
    chosen: list[tuple[int, dict, str]] = []
    matters: list[tuple[set[str], int]] = []
    count = {k: 0 for k, *_ in TOPICS}
    for score, i, v in sorted(fit, key=lambda x: (-round(x[0], 2), x[1])):
        topic = min(v["te"], key=lambda k: count[k])
        if not score or count[topic] >= EACH or len(chosen) >= ALL:
            continue
        w = words(v["t"])
        if any((v["s"] == c["s"] and alike(v["g"], c["g"])) or len(w & words(c["t"])) >= .3 * len(w | words(c["t"])) for _, c, _ in chosen):
            continue
        same = [m for m in matters if m[0] & rare(v)]  # a vote may tie two matters into one
        if sum(m[1] for m in same) >= MATTER:
            continue
        matters = [m for m in matters if m not in same] + [(rare(v).union(*(m[0] for m in same)), 1 + sum(m[1] for m in same))]
        chosen.append((i, v, topic))
        count[topic] += 1
    order = [k for k, *_ in TOPICS]
    return [{"v": i, "t": t} for i, _, t in sorted(chosen, key=lambda c: (order.index(c[2]), c[0]))]


def asked(votes: list[dict]) -> list[dict]:
    """The radar's questions once there are enough of them."""
    q = questions(votes)
    return q if len(q) >= ENOUGH else []
