"""Delta debugging (ddmin) over a write's change set, with the 1-minimality re-check.

`flips(subset)` answers: does applying closure(subset) on the pre-state change the answer? It may raise `Inconclusive`
(the trial errored or timed out): an inconclusive trial counts as "no flip", so its chunk is kept, and it is never
counted as proof. The result K is 1-minimal over the closure when every re-check trial is conclusive: removing any one
change of K (and re-closing) no longer flips the answer. It is never claimed to be the smallest such set.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field


class Inconclusive(Exception):
    """A trial that errored or timed out."""


class Budget(Exception):
    """The trial cap was reached before the reduction finished."""


@dataclass
class Reduction:
    kept: list[int]
    tests: int
    seconds: float
    one_minimal: bool
    required_by_closure: list[int] = field(default_factory=list)  # members re-added by the closure
    inconclusive: int = 0
    reason: str = ""  # why not verified 1-minimal, when one_minimal is False


def ddmin(n: int, flips: Callable[[list[int]], bool], closure: Callable[[Sequence[int]], list[int]],
          max_tests: int = 5000, units: list[list[int]] | None = None) -> Reduction:
    """`units` (optional) groups changes: ddmin runs over the units, and K is the closure of the kept units' changes."""
    t0 = time.perf_counter()
    tests = 0
    inconclusive = 0
    cache: dict[tuple[int, ...], bool | None] = {}
    groups = units if units is not None else [[i] for i in range(n)]

    def expand(us: Sequence[int]) -> list[int]:
        return closure(sorted({c for u in us for c in groups[u]}))

    def run(c: tuple[int, ...]) -> bool | None:
        nonlocal tests, inconclusive
        if c not in cache:
            if tests >= max_tests:
                raise Budget(f"trial cap {max_tests} reached")
            tests += 1
            try:
                cache[c] = flips(list(c))
            except Inconclusive:
                inconclusive += 1
                cache[c] = None
        return cache[c]

    def test(us: Sequence[int]) -> bool:
        return bool(run(tuple(expand(us))))

    cur = list(range(len(groups)))
    if not test(cur):
        raise ValueError("the whole change set does not flip the answer")
    gran = 2
    while len(cur) >= 2:
        size = max(1, len(cur) // gran)
        parts = [cur[i:i + size] for i in range(0, len(cur), size)]
        reduced = False
        for p in parts:
            if test(p):
                cur, gran, reduced = list(p), 2, True
                break
        if not reduced:
            for p in parts:
                comp = [x for x in cur if x not in p]
                if comp and test(comp):
                    cur, gran, reduced = comp, max(gran - 1, 2), True
                    break
        if not reduced:
            if gran >= len(cur):
                break
            gran = min(len(cur), gran * 2)
    kept = expand(cur)
    one_min, reason = True, ""
    req: list[int] = []
    for x in kept:
        rest = [y for y in kept if y != x]
        if x in closure(rest):
            req.append(x)
            continue
        out = run(tuple(closure(rest)))
        if out is None:
            one_min, reason = False, "a re-check trial was inconclusive (error or timeout)"
        elif out:
            one_min, reason = False, "removing one kept change still flips the answer"
    return Reduction(kept, tests, time.perf_counter() - t0, one_min, req, inconclusive, reason)
