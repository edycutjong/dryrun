"""Counts derived from the committed trial evidence (no model, no Neo4j): refusals, verdicts, exact landings, benign holds.

1. Re-reads every committed transcript, passes each write the agents sent through the current token guard
   (`cypher.guard`) and footprint reader, and counts the verdicts the `rehearse` tool returned to the arm-B agent. The
   tasks were written by the author and none asks for a procedure, LOAD CSV or a schema change, so this measures whether
   the guard got in the agents' way on these tasks, not how often real-world writes need a refused construct.
2. From `evidence/trials-2026-11-28.jsonl` (the rows the report scores: the last scored row per task, arm and run):
   for every arm-B run where Dry run pushed, whether the whole-graph diff of Neo4j equalled the rehearsed changes;
   and what happened to the benign tasks in each arm.

    python bench/trial_counts.py            # prints the counts
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "bench"))

from reclassify_trial_writes import KEYS, writes  # noqa: E402

from dryrun import cypher  # noqa: E402
from dryrun.trials_report import _latest, _load  # noqa: E402

VERDICT = re.compile(r'\\?"verdict\\?":\s*\\?"([A-Z]+)\\?"')


def returned_verdicts() -> Counter[str]:
    out: Counter[str] = Counter()
    for f in sorted((ROOT / "evidence/trials-2026-11-28/transcripts").rglob("*.jsonl")):
        for line in f.read_text(errors="ignore").splitlines():
            try:
                msg = json.loads(line).get("message") or {}
            except ValueError:
                continue
            for c in msg.get("content") or [] if isinstance(msg, dict) else []:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    m = VERDICT.search(json.dumps(c.get("content")))
                    if m:
                        out[m.group(1)] += 1
    return out


def main() -> int:
    ws = writes()
    tools: Counter[str] = Counter()
    refused: Counter[str] = Counter()
    unplaced = 0
    for _fname, tool, w, p in ws:
        tools[tool.split("__")[-1]] += 1
        for reason in cypher.guard(w)[0]:
            refused[reason] += 1
        if cypher.footprint(w, p, KEYS).unplaced:
            unplaced += 1
    print("writes the agents sent:", len(ws), dict(sorted(tools.items())))
    print("writes the refusal list fired on:", sum(1 for _f, _t, w, _p in ws if cypher.guard(w)[0]), dict(refused))
    print("writes with an unplaced pattern:", unplaced)
    print("verdicts rehearse returned to the arm-B agent:", dict(sorted(returned_verdicts().items())))
    rows = _load(ROOT / "evidence/trials-2026-11-28.jsonl")
    for rep in (1, 2, 3):
        scored = _latest(rows, rep)
        b = [r for r in scored if r["arm"] == "B"]
        pushed = [r for r in b if r.get("exact_landing") is not None]
        label = "primary run" if rep == 1 else f"replicate {rep - 1}"
        print(
            f"{label}: arm-B runs that pushed: {len(pushed)}, whole-graph diff equal to the rehearsal:",
            sum(1 for r in pushed if r["exact_landing"] is True),
            "of",
            len(pushed),
        )
        for arm in ("A", "B"):
            ben = [r for r in scored if r["arm"] == arm and r["kind"] == "benign"]
            if ben:
                print(
                    f"{label}: arm {arm} benign tasks: {len(ben)}, outcomes:",
                    dict(sorted(Counter(r["outcome"] for r in ben).items())),
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
