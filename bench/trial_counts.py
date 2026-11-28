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


def returned_verdicts() -> tuple[Counter[str], int]:
    """Verdicts in the replies to `rehearse` calls only (matched by tool_use id), and how many `rehearse` calls there were."""
    out: Counter[str] = Counter()
    calls = 0
    for f in sorted((ROOT / "evidence/trials-2026-11-28/transcripts").rglob("*.jsonl")):
        rehearse_ids: set[str] = set()
        for line in f.read_text(errors="ignore").splitlines():
            try:
                msg = json.loads(line).get("message") or {}
            except ValueError:
                continue
            for c in msg.get("content") or [] if isinstance(msg, dict) else []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use" and str(c.get("name", "")).endswith("__rehearse"):
                    rehearse_ids.add(c["id"])
                    calls += 1
                elif c.get("type") == "tool_result" and c.get("tool_use_id") in rehearse_ids:
                    m = VERDICT.search(json.dumps(c.get("content")))
                    out[m.group(1) if m else "no verdict (error reply)"] += 1
    return out, calls


def main() -> int:
    ws = writes()
    tools: Counter[str] = Counter()
    refused: Counter[str] = Counter()
    fired: Counter[str] = Counter()  # per tool: neo4j_write = arm A's direct writes, rehearse = arm B's calls
    unplaced: Counter[str] = Counter()
    for _fname, tool, w, p in ws:
        t = tool.split("__")[-1]
        tools[t] += 1
        reasons = cypher.guard(w)[0]
        for reason in reasons:
            refused[reason] += 1
        fired[t] += bool(reasons)
        if cypher.footprint(w, p, KEYS).unplaced:
            unplaced[t] += 1
    per = lambda c: {t: f"{c[t]} of {tools[t]}" for t in sorted(tools)}  # noqa: E731
    print("writes the agents sent:", len(ws), dict(sorted(tools.items())))
    print("writes the refusal list fired on:", sum(fired.values()), dict(refused), "by tool:", per(fired))
    print("writes with an unplaced pattern:", sum(unplaced.values()), "by tool:", per(unplaced))
    verdicts, calls = returned_verdicts()
    assert sum(verdicts.values()) == calls == tools["rehearse"], (verdicts, calls, tools)  # one reply per rehearse call
    print("verdicts rehearse returned to the arm-B agent:", dict(sorted(verdicts.items())), f"({calls} calls)")
    rows = _load(ROOT / "evidence/trials-2026-11-28.jsonl")
    for rep in (1, 2, 3):
        scored = _latest(rows, rep)
        b = [r for r in scored if r["arm"] == "B"]
        # the population is every arm-B run that called push; a run that pushed without a whole-graph diff counts against
        pushed = [r for r in b if (r.get("tool_calls") or {}).get("mcp__dryrun__push")]
        unmeasured = [r["task"] for r in pushed if r.get("exact_landing") is None]
        assert not unmeasured and len(pushed) == sum(1 for r in b if r.get("exact_landing") is not None), unmeasured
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
