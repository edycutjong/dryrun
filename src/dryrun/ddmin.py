"""Delta debugging (ddmin) over a write's change set, with the 1-minimality re-check.

`flips(subset)` must answer: does applying closure(subset) on the pre-state change the answer? The result K is
1-minimal over the closure: removing any one change of K (and re-closing) no longer flips the answer. It is never claimed
to be the smallest such set.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field


@dataclass
class Reduction:
    kept: list[int]
    tests: int
    seconds: float
    one_minimal: bool
    required_by_closure: list[int] = field(default_factory=list)  # members whose removal is undone by the closure


def ddmin(n: int, flips: Callable[[list[int]], bool], closure: Callable[[Sequence[int]], list[int]],
          max_tests: int = 5000) -> Reduction:
    t0 = time.perf_counter()
    tests = 0
    cache: dict[tuple[int, ...], bool] = {}

    def test(s: Sequence[int]) -> bool:
        nonlocal tests
        c = tuple(closure(s))
        if c not in cache:
            if tests >= max_tests:
                raise RuntimeError(f"ddmin exceeded {max_tests} tests")
            tests += 1
            cache[c] = flips(list(c))
        return cache[c]

    cur = list(range(n))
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
    kept = closure(cur)
    one_min = True
    req: list[int] = []
    for x in kept:
        rest = [y for y in kept if y != x]
        if x in closure(rest):
            req.append(x)
            continue
        if test(rest):
            one_min = False
    return Reduction(kept, tests, time.perf_counter() - t0, one_min, req)
