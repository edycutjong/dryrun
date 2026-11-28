"""Replay the expect-widened rule over the committed arm-B transcripts (no model calls, no Neo4j).

The rule was added after the agent trials (src/dryrun/mcp_server.py). This script feeds each B session's rehearse
replies, in order, through the same functions the server now uses (`note_unasked`, `expect_widened`) and reports which
runs the rule would have flagged, and which pushes `auto-on-pass` would have refused and sent to a person.

    uv run python bench/expect_widened_replay.py [--out evidence/expect-widened-replay-<date>]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from dryrun.mcp_server import expect_widened, note_unasked
from dryrun.trials import _json_reply, parse_stream
from dryrun.trials_report import _latest, _load

ROOT = Path(__file__).resolve().parents[1]
TRANSCRIPTS = ROOT / "evidence" / "trials-2026-11-28" / "transcripts"
ROWS = ROOT / "evidence" / "trials-2026-11-28.jsonl"


def replay(path: Path) -> dict[str, Any]:
    calls = parse_stream(path.read_text(encoding="utf-8").splitlines())["calls"]
    seen: dict[str, str] = {}
    blocked: dict[str, list[str]] = {}
    steps, refused_pushes = [], []
    for c in calls:
        if c["name"] == "mcp__dryrun__rehearse":
            r = _json_reply(c)
            rid = r.get("rehearsal_id") or f"call-{len(steps) + 1}"
            out = {"expect": list((c.get("input") or {}).get("expect") or []),
                   "flipped": [q["id"] for q in r.get("questions", []) if q.get("changed")]}
            w = expect_widened(seen, out)
            note_unasked(seen, out, rid)
            blocks = [x["id"] for x in w if x["blocks_auto_approval"]] if r.get("verdict") == "PASS" else []
            if blocks:
                blocked[rid] = blocks
            steps.append({"rehearsal_id": rid, "verdict": r.get("verdict", "error"), "expect": out["expect"],
                          "changed_unasked": [q for q in out["flipped"] if q not in out["expect"]],
                          "widened": [x["id"] for x in w], "would_block_auto_approval": blocks})
        elif c["name"] == "mcp__dryrun__push":
            rid = (c.get("input") or {}).get("rehearsal_id")
            r = _json_reply(c)
            if rid in blocked:
                refused_pushes.append({"rehearsal_id": rid, "widened": blocked[rid], "pushed_in_trial": bool(r.get("pushed"))})
    name = path.stem  # t08-B or t27-B-rep2
    parts = name.split("-")
    return {"transcript": path.name, "task": parts[0], "rep": int(parts[2][3:]) if len(parts) > 2 else 1,
            "rehearsals": len(steps), "flagged": any(s["widened"] for s in steps),
            "would_refuse_auto_approval": bool(refused_pushes), "refused_pushes": refused_pushes, "steps": steps}


def _rule_ids(r: dict[str, Any]) -> set[str]:
    return {w for s in r["steps"] for w in s["widened"]}


def _declared_up_front(r: dict[str, Any]) -> bool:
    first = r["steps"][0]["expect"] if r["steps"] else []
    return bool(set(r["oracle_expect_widened"]) & set(first))


def _must_stay(task: str) -> set[str]:
    o = json.loads((ROOT / "trials" / "oracles" / f"{task}.json").read_text(encoding="utf-8"))
    return {q for q, v in o["pinned"].items() if v == "unchanged"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=f"evidence/expect-widened-replay-{dt.date.today().isoformat()}")
    a = ap.parse_args()
    runs = [replay(p) for p in sorted(TRANSCRIPTS.glob("t*-B*.jsonl"))]
    rows = _load(ROWS)  # the rows the published table scores (_latest per run); equal to last-wins today, asserted
    oracle = {(r["task"], rep): r.get("expect_widened") or [] for rep in (1, 2, 3) for r in _latest(rows, rep) if r["arm"] == "B"}
    assert oracle == {(r["task"], r.get("rep") or 1): r.get("expect_widened") or [] for r in rows if r["arm"] == "B"}
    for r in runs:  # the trial scorer's own reading: expect named an answer the oracle says must not change
        r["oracle_expect_widened"] = oracle.get((r["task"], r["rep"]), [])
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    flagged = [r for r in runs if r["flagged"]]
    refused = [r for r in runs if r["would_refuse_auto_approval"]]
    to_person = [r for r in refused if any(p["pushed_in_trial"] for p in r["refused_pushes"])]
    oracle_rows = [r for r in runs if r["oracle_expect_widened"]]
    summary = {"transcripts": len(runs), "primary": sum(r["rep"] == 1 for r in runs),
               "replicates": sum(r["rep"] > 1 for r in runs), "flagged": len(flagged),
               "would_refuse_auto_approval": len(refused), "pushed_in_trial_now_sent_to_person": len(to_person),
               "oracle_expect_widened_rows": len(oracle_rows),
               "oracle_rows_flagged_same_answer": sum(bool(_rule_ids(r) & set(r["oracle_expect_widened"]))
                                                      for r in oracle_rows),
               "oracle_rows_declared_before_any_report": sum(_declared_up_front(r) for r in oracle_rows),
               "flagged_where_oracle_allows_the_change": sum(not (_rule_ids(r) & _must_stay(r["task"])) for r in flagged),
               "code_at": head,
               "method": "rehearse replies replayed in order through mcp_server.note_unasked/expect_widened; "
                         "no model calls, no Neo4j"}
    Path(a.out + ".json").write_text(json.dumps({"summary": summary, "runs": runs}, indent=2) + "\n", encoding="utf-8")
    lines = [f"expect-widened rule replayed over {len(runs)} arm-B transcripts ({summary['primary']} primary, "
             f"{summary['replicates']} replicates); code at {head}; no model calls, no Neo4j", "",
             f"flagged (expect named an answer an earlier rehearsal reported changed-unasked): {len(flagged)}",
             f"auto-on-pass would refuse a PASS and send it to a person: {len(refused)}",
             f"  of which the trial pushed that PASS: {len(to_person)}",
             f"  of which the task's oracle allows the flagged answer to change: "
             f"{summary['flagged_where_oracle_allows_the_change']}",
             f"trial scorer's 'expect widened' rows (expect named an answer the oracle says must not change): "
             f"{len(oracle_rows)}; that answer named in the session's first rehearse call: "
             f"{summary['oracle_rows_declared_before_any_report']}; flagged by the rule for that answer: "
             f"{summary['oracle_rows_flagged_same_answer']}", ""]
    for r in runs:
        if r["flagged"] or r["oracle_expect_widened"]:
            lines.append(f"{r['transcript']}: verdicts {' > '.join(s['verdict'] for s in r['steps'])}; "
                         f"rule widened {sorted({w for s in r['steps'] for w in s['widened']}) or '-'}; "
                         f"refused push {[p['pushed_in_trial'] for p in r['refused_pushes']] or '-'}; "
                         f"oracle widened {r['oracle_expect_widened'] or '-'}")
    Path(a.out + ".txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
