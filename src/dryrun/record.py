"""The rehearsal record: one single-file `.rl` per run that plain `relate` opens.

A byte copy of the pulled slice (the graph as it was) plus nodes whose labels start with `DryRun` (architecture §7):
(:DryRunRecord)-[:REHEARSED]->(:DryRunWrite)-[:ASKED]->(:DryRunQuestion); (:DryRunWrite)-[:MAKES]->(:DryRunChange);
(:DryRunChange)-[:FLIPS]->(:DryRunQuestion); (:DryRunChange)-[:DEPENDS_ON]->(:DryRunChange);
(:DryRunRecord)-[:PUSHED]->(:DryRunPush).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from dryrun import canon


def _j(v: Any) -> str:
    return json.dumps(v, sort_keys=True, ensure_ascii=False, default=str)


def write_record(slice_path: Path, out: Path, meta: dict[str, Any], R: dict[str, Any], V: dict[str, Any],
                 questions: list[Any]) -> str:
    """Write `out` and return its SHA-256."""
    import relate

    if out.exists():
        out.unlink()
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(slice_path, out)
    conn = relate.connect(database=str(out))
    try:
        conn.autocommit = False
        conn.execute(
            "CREATE (r:DryRunRecord {id: $id, created_at: $at, verdict: $verdict, reason: $reason, answers: $answers, "
            "transport: $transport, relate_version: $rv, relate_cli_version: $rcv, neo4j_image: $img, machine: $machine, "
            "slice_sha256: $ssha, write_sha256: $wsha, trials: $trials, reduce_seconds: $rsec, seed: $seed}) "
            "CREATE (w:DryRunWrite {text: $text, params_json: $params, query_type: $qt, classification: $cls, "
            "expect: $expect}) CREATE (r)-[:REHEARSED]->(w)",
            {"id": meta["id"], "at": meta["created_at"], "verdict": V["verdict"], "reason": " | ".join(V["reasons"]),
             "answers": V["answers_line"], "transport": V["transport_line"], "rv": meta["relate_version"],
             "rcv": meta["relate_cli_version"], "img": meta["neo4j_image"], "machine": meta["machine"],
             "ssha": R.get("slice_sha256", ""), "wsha": R.get("write_sha256", ""), "seed": R.get("order", ""),
             "trials": sum(int(x.get("trials", 0)) for x in R.get("reductions", {}).values()),
             "rsec": sum(float(x.get("seconds", 0)) for x in R.get("reductions", {}).values()),
             "text": ";\n".join(R["statements"]), "params": _j(R.get("params", {})),
             "qt": ",".join(R.get("classification", {}).get("query_types", [])),
             "cls": R.get("classification", {}).get("kind", ""), "expect": R.get("expect", [])})
        reds = R.get("reductions", {})
        qrows = [{"id": q.id, "text": q.text, "sha": q.sha256, "before": _j(R["before"].get(q.id)),
                  "after": _j(R.get("after", {}).get(q.id)), "changed": q.id in R.get("flipped", []),
                  "expected": q.id in R.get("expect", []),
                  "rstatus": reds.get(q.id, {}).get("status", "not changed" if q.id not in R.get("flipped", []) else ""),
                  "rtrials": int(reds.get(q.id, {}).get("trials", 0)), "rsec": float(reds.get(q.id, {}).get("seconds", 0)),
                  "alone": reds.get(q.id, {}).get("alone_flip")} for q in questions]
        conn.execute(
            "MATCH (w:DryRunWrite) UNWIND $qs AS q CREATE (w)-[:ASKED]->(:DryRunQuestion {id: q.id, text: q.text, "
            "sha256: q.sha, before_json: q.before, after_json: q.after, changed: q.changed, expected: q.expected, "
            "reduction: q.rstatus, reduction_trials: q.rtrials, reduction_seconds: q.rsec, changes_alone_flip: q.alone})",
            {"qs": qrows})
        crows = [{"seq": c["seq"], "kind": c["kind"], "key": c["key"], "prop": c.get("prop"), "label": c.get("label"),
                  "before": _j(c.get("old") if c["kind"] not in ("NodeDelete", "RelDelete") else
                               {"labels": c.get("labels"), "type": c.get("rtype"), "props": c.get("props")}),
                  "after": _j(c.get("new") if "new" in c else (None if c["kind"] in ("NodeDelete", "RelDelete") else
                                                               {"labels": c.get("labels"), "props": c.get("props")})),
                  "describe": c["describe"], "pushable": c["pushable"], "reason": c["push_reason"]}
                 for c in R.get("changes", [])]
        if crows:
            conn.execute(
                "MATCH (w:DryRunWrite) UNWIND $cs AS c CREATE (w)-[:MAKES]->(:DryRunChange {seq: c.seq, kind: c.kind, "
                "entity: c.key, prop: c.prop, label: c.label, before_json: c.before, after_json: c.after, "
                "describe: c.describe, pushable: c.pushable, push_reason: c.reason, "
                "doc_ref: 'https://relatedb.ai/docs/reference/cli/push/'})", {"cs": crows})
        flips = []
        for qid, red in R.get("reductions", {}).items():
            for seq in red.get("kept", []):
                flips.append({"seq": seq, "q": qid, "trials": red.get("trials", 0), "seconds": red.get("seconds", 0),
                              "full": bool(red.get("reproduces_full")), "status": red.get("status", "")})
        if flips:
            conn.execute(
                "UNWIND $fs AS f MATCH (c:DryRunChange {seq: f.seq}) MATCH (q:DryRunQuestion {id: f.q}) "
                "CREATE (c)-[:FLIPS {trials: f.trials, seconds: f.seconds, reproduces_full: f.full, status: f.status}]->(q)",
                {"fs": flips})
        changes = R.get("_changes") or []
        if changes:  # the structural dependencies closure_a adds, change by change
            from dryrun.changeset import closure_a

            deps = [{"seq": i, "dep": d} for i in range(len(changes)) for d in closure_a([i], changes) if d != i]
            if deps:
                conn.execute(
                    "UNWIND $ds AS d MATCH (a:DryRunChange {seq: d.seq}) MATCH (b:DryRunChange {seq: d.dep}) "
                    "CREATE (a)-[:DEPENDS_ON]->(b)", {"ds": deps})
        conn.commit()
    finally:
        conn.close()
    return canon.sha256_file(out)


def add_push(record: Path, P: dict[str, Any]) -> str:
    import relate

    conn = relate.connect(database=str(record))
    try:
        conn.autocommit = False
        conn.execute(
            "MATCH (r:DryRunRecord) CREATE (r)-[:PUSHED]->(:DryRunPush {mode: $mode, report_json: $rep, totals_json: $tot, "
            "parity: $par, whole_graph_equal: $wg, repush_noop: $rn, at: $at})",
            {"mode": P.get("mode", "push"), "rep": _j(P.get("report")), "tot": _j(P.get("totals")),
             "par": bool(P.get("parity_ok")), "wg": bool(P.get("whole_graph", {}).get("equal")),
             "rn": bool(P.get("repush_noop")), "at": P.get("at", "")})
        conn.commit()
    finally:
        conn.close()
    return canon.sha256_file(record)
