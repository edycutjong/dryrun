"""Approve → push → parity (DR5), on the push path the spike proved (evidence/spike-2026-11-28.md).

approved store (a fresh byte copy of the slice with the write committed) → keyed push scope → drift check on Neo4j →
`relate push --dry-run` plan → `relate push --json` → pinned answers re-asked on Neo4j must equal the rehearsal's
post-state → whole-graph check: Neo4j's canonical diff across the push equals the slice's canonical diff, exactly → a
second identical push must leave Neo4j's canonical graph unchanged.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from dryrun import canon, pinned
from dryrun.changeset import Change, Keyer, NodeRec, RelRec, Snapshot, canonical, qname, snapshot
from dryrun.tools import relate_cli

PUSH_FLAGS = ["--rel-mode", "keyed", "--nodes-update", "add", "--rels-update", "add", "--unkeyed-labels", "skip"]


def approve(run: Path, record_sha: str, verdict: str, yes: bool, stdin_tty: bool | None = None) -> dict[str, Any]:
    """The human act (W8). Refuses a non-PASS; refuses a non-TTY stdin unless `--yes`; asks for the record hash prefix."""
    if verdict != "PASS":
        raise PermissionError(f"verdict is {verdict}: only a PASS can be approved")
    widened = run / "expect-widened.json"
    if widened.exists():  # written by the MCP server's expect-widened rule: show the person what they are deciding
        for w in json.loads(widened.read_text(encoding="utf-8")):
            if w.get("blocks_auto_approval"):
                print(f"note: the request's expect names {w['id']}, which rehearsal {w['reported_unasked_in']} "
                      "reported as changed but not expected", file=sys.stderr)
    tty = sys.stdin.isatty() if stdin_tty is None else stdin_tty
    if yes:
        by = "--yes"
    else:
        if not tty:
            raise PermissionError("approval needs a person at a terminal (or an explicit --yes for an unattended run)")
        typed = input(f"APPROVE? type the first 8 characters of the record SHA-256 ({record_sha[:8]}…): ").strip()
        if typed != record_sha[:8]:
            raise PermissionError("not approved")
        by = "tty"
    a = {"record_sha256": record_sha, "approved_by": by, "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    (run / "approval.json").write_text(json.dumps(a, indent=2) + "\n", encoding="utf-8")
    return a


def approved_store(slice_path: Path, out: Path, statements: list[str], params: dict[str, Any]) -> None:
    import relate

    if out.exists():
        out.unlink()
    shutil.copyfile(slice_path, out)
    conn = relate.connect(database=str(out))
    try:
        conn.autocommit = False
        for s in statements:
            conn.execute(s, params).fetchall()
        conn.commit()
    finally:
        conn.close()


def _key(rec: NodeRec, keyer: Keyer) -> tuple[str, str, Any]:
    for lb in rec.labels:
        ks = keyer.keys.get(lb)
        if ks and len(ks) == 1 and ks[0] in rec.props:
            return lb, ks[0], rec.props[ks[0]]
    raise ValueError(f"node {rec.labels} has no single-property merge key (composite keys are not built)")


def scope(changes: list[Change], s0: Snapshot, s1: Snapshot, keyer: Keyer) -> tuple[str, dict[str, Any]]:
    """The keyed push scope and the drift set: touched nodes by key; created/updated relationships by endpoint keys."""
    nodes: dict[tuple[str, str], set[str]] = {}
    rels: dict[tuple[str, str, str, str, str], set[tuple[str, str]]] = {}
    drift: dict[str, Any] = {"nodes": {}, "created": [], "rels": []}

    def rec(eid: str) -> NodeRec:
        return s1.nodes.get(eid) or s0.nodes[eid]

    def note(eid: str) -> tuple[str, str, Any]:
        lb, kp, v = _key(rec(eid), keyer)
        nodes.setdefault((lb, kp), set()).add(json.dumps(v))
        if eid in s0.nodes:
            drift["nodes"][json.dumps([lb, kp, v])] = s0.nodes[eid].props
        else:
            drift["created"].append([lb, kp, v])
        return lb, kp, v

    for c in changes:
        if c.kind in ("NodeCreate", "PropSet", "LabelAdd"):
            note(c.eid)
        elif c.kind in ("RelCreate", "RelPropSet"):
            la, pa, va = note(c.start or "")
            lb, pb, vb = note(c.end or "")
            rels.setdefault((la, pa, c.rtype or "", lb, pb), set()).add((json.dumps(va), json.dumps(vb)))
            pulled = sorted(json.dumps(r.props, sort_keys=True) for r in s0.rels.values()
                            if r.type == c.rtype and r.start == c.start and r.end == c.end)
            drift["rels"].append([la, pa, va, c.rtype, lb, pb, vb, pulled])
        else:
            raise ValueError(f"{c.kind} is not push-applicable: never in a push scope")
    stmts = [f"MATCH (n:{qname(lb)}) WHERE n.{qname(kp)} IN [{', '.join(sorted(vs))}] RETURN n"
             for (lb, kp), vs in sorted(nodes.items())]
    for (la, pa, t, lb, pb), pairs in sorted(rels.items()):
        rows = ", ".join(f"[{a}, {b}]" for a, b in sorted(pairs))
        stmts.append(f"UNWIND [{rows}] AS k MATCH (a:{qname(la)} {{{qname(pa)}: k[0]}})-[r:{qname(t)}]->"
                     f"(b:{qname(lb)} {{{qname(pb)}: k[1]}}) RETURN a, r, b")
    return ";\n".join(stmts) + "\n", drift


def neo4j_snapshot(db: Any) -> Snapshot:
    nodes = {e: NodeRec(tuple(sorted(lb)), p) for e, lb, p in
             db.query("MATCH (n) RETURN elementId(n), labels(n), properties(n)").values}
    rels = {e: RelRec(t, a, b, p) for e, t, a, b, p in db.query(
        "MATCH (a)-[r]->(b) RETURN elementId(r), type(r), elementId(a), elementId(b), properties(r)").values}
    return Snapshot(nodes, rels)


def canon_diff(before: tuple[list[str], list[str]], after: tuple[list[str], list[str]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for i, name in ((0, "nodes"), (1, "rels")):
        b, a = Counter(before[i]), Counter(after[i])
        out[f"{name}_added"] = sorted((a - b).elements())
        out[f"{name}_removed"] = sorted((b - a).elements())
    return out


def drift_check(db: Any, drift: dict[str, Any], questions: list[pinned.Question],
                pre_answers: dict[str, list[str]]) -> list[str]:
    """[] when Neo4j still matches the pull for everything the push will send; else the reasons to HOLD."""
    problems = []
    now = pinned.ask_neo4j(db, questions)
    moved = [q for q in pre_answers if now.get(q) != pre_answers[q]]
    if moved:
        problems.append(f"graph moved since pull: pinned answers differ on Neo4j ({', '.join(moved)})")
    for k, props in drift["nodes"].items():
        lb, kp, v = json.loads(k)
        rows = db.query(f"MATCH (n:{qname(lb)}) WHERE n.{qname(kp)} = $v RETURN properties(n)", {"v": v}).values
        if len(rows) > 1:
            problems.append(f"key not unique on Neo4j: {lb}.{kp}={v!r} matches {len(rows)} nodes")
        elif not rows or rows[0][0] != props:
            problems.append(f"graph moved since pull: {lb}.{kp}={v!r} differs from the pulled values")
    for la, pa, va, t, lb, pb, vb, pulled in drift.get("rels", []):
        rows = db.query(f"MATCH (a:{qname(la)})-[r:{qname(t)}]->(b:{qname(lb)}) WHERE a.{qname(pa)} = $a AND "
                        f"b.{qname(pb)} = $b RETURN properties(r)", {"a": va, "b": vb}).values
        if sorted(json.dumps(r[0], sort_keys=True) for r in rows) != pulled:
            problems.append(f"graph moved since pull: {t} between {la}.{pa}={va!r} and {lb}.{pb}={vb!r} differs from the pull")
    for lb, kp, v in drift["created"]:
        if db.query(f"MATCH (n:{qname(lb)}) WHERE n.{qname(kp)} = $v RETURN count(n)", {"v": v}).scalar():
            problems.append(f"graph moved since pull: {lb}.{kp}={v!r} already exists on Neo4j")
    return problems


def run_push(env_file: Path, store: Path, scope_file: Path, dry: bool) -> dict[str, Any]:
    args = ["push", "--to", str(env_file), "--database", str(store), "--query", str(scope_file), *PUSH_FLAGS, "--json"]
    if dry:
        args.append("--dry-run")
    t0 = time.perf_counter()
    p = relate_cli(*args)
    secs = time.perf_counter() - t0
    try:
        report: Any = json.loads(p.stdout)
    except json.JSONDecodeError:
        report = {"raw_stdout": p.stdout[-4000:]}
    return {"exit": p.returncode, "seconds": round(secs, 3), "report": report, "stderr": p.stderr[-2000:],
            "command": "relate " + " ".join(a if a != str(env_file) else "<neo4j.env>" for a in args)}


def totals(report: Any) -> dict[str, int]:
    tot = {"created": 0, "updated": 0, "skipped": 0}
    for e in (report.get("entities", []) if isinstance(report, dict) else []):
        tot["created"] += int(e.get("created", 0))
        tot["updated"] += int(e.get("updated", 0))
        sk = e.get("skipped", 0)
        tot["skipped"] += sum(int(v) for v in sk.values()) if isinstance(sk, dict) else int(sk or 0)
    return tot


def push_and_parity(run: Path, env_file: Path, db: Any, slice_path: Path, statements: list[str], params: dict[str, Any],
                    changes: list[Change], s0: Snapshot, s1: Snapshot, keyer: Keyer, questions: list[pinned.Question],
                    pre_answers: dict[str, list[str]], post_answers: dict[str, list[str]]) -> dict[str, Any]:
    approved = run / "approved.rl"
    try:  # the approved store holds the write committed: never leave it behind, whatever path returns
        return _push_and_parity(run, env_file, db, slice_path, statements, params, changes, s0, s1, keyer, questions,
                                pre_answers, post_answers, approved)
    finally:
        approved.unlink(missing_ok=True)


def _push_and_parity(run: Path, env_file: Path, db: Any, slice_path: Path, statements: list[str], params: dict[str, Any],
                     changes: list[Change], s0: Snapshot, s1: Snapshot, keyer: Keyer, questions: list[pinned.Question],
                     pre_answers: dict[str, list[str]], post_answers: dict[str, list[str]], approved: Path) -> dict[str, Any]:
    import relate

    P: dict[str, Any] = {"mode": "push"}
    approved_store(slice_path, approved, statements, params)
    ro = relate.connect(database=str(approved), read_only=True)
    try:
        approved_canon = canonical(snapshot(ro), keyer)
    finally:
        ro.close()
    if approved_canon != canonical(s1, keyer):
        P["error"] = "the approved store differs from the rehearsal's post-state"
        return P
    text, drift = scope(changes, s0, s1, keyer)
    scope_file = run / "push-scope.cypher"
    scope_file.write_text(text, encoding="utf-8")
    P["scope_statements"] = text.count(";\n") + 1
    problems = drift_check(db, drift, questions, pre_answers)
    P["drift"] = problems
    if problems:
        P["error"] = "HOLD: " + problems[0]
        return P
    plan = run_push(env_file, approved, scope_file, dry=True)
    (run / "push-plan.txt").write_text(_plan_text(plan), encoding="utf-8")
    P["plan_exit"] = plan["exit"]
    before = neo4j_snapshot(db)
    canon_before = canonical(before, keyer)
    res = run_push(env_file, approved, scope_file, dry=False)
    P["push"] = {k: res[k] for k in ("exit", "seconds", "command")}
    P["report"] = res["report"]
    P["totals"] = totals(res["report"])
    if res["exit"] != 0:
        P["error"] = f"relate push exited {res['exit']}: {res['stderr'][:400]}"
    after_snap = neo4j_snapshot(db)
    canon_after = canonical(after_snap, keyer)
    # parity on the pinned questions
    now = pinned.ask_neo4j(db, questions)
    P["parity"] = {q: now[q] == post_answers[q] for q in post_answers}
    P["parity_ok"] = all(P["parity"].values())
    P["parity_mismatch"] = {q: {"neo4j": now[q], "rehearsal": post_answers[q]} for q, ok in P["parity"].items() if not ok}
    # whole-graph check: exactly the rehearsed changes landed, nothing else
    landed = canon_diff(canon_before, canon_after)
    expected = canon_diff(canonical(s0, keyer), canonical(s1, keyer))
    P["whole_graph"] = {"equal": landed == expected,
                        "landed": {k: len(v) for k, v in landed.items()},
                        "expected": {k: len(v) for k, v in expected.items()}}
    if landed != expected:
        P["whole_graph"]["diff"] = {"landed": landed, "expected": expected}
    # re-push: must leave Neo4j's canonical graph unchanged. Only after a push that landed exactly what was rehearsed:
    # after a failed push or a mismatch, a second write to Neo4j would bury the finding (DR5).
    if res["exit"] == 0 and P["parity_ok"] and landed == expected:
        again = run_push(env_file, approved, scope_file, dry=False)
        canon_again = canonical(neo4j_snapshot(db), keyer)
        P["repush"] = {"exit": again["exit"], "totals": totals(again["report"]),
                       "canonical_unchanged": canon_again == canon_after}
        P["repush_noop"] = again["exit"] == 0 and canon_again == canon_after
    else:
        P["repush"] = {"skipped": "the push failed or did not land exactly the rehearsed changes"}
        P["repush_noop"] = False
    P["neo4j_counts"] = {"before": {"nodes": len(before.nodes), "rels": len(before.rels)},
                         "after": {"nodes": len(after_snap.nodes), "rels": len(after_snap.rels)}}
    P["at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    P["ok"] = not P.get("error") and P["parity_ok"] and P["whole_graph"]["equal"] and P["repush_noop"]
    return P


def _plan_text(plan: dict[str, Any]) -> str:
    lines = ["# relate push --dry-run: a plan, not a push (nothing was written)", f"# {plan['command']}",
             f"# exit {plan['exit']}", ""]
    lines.append(json.dumps(plan["report"], indent=2, sort_keys=True))
    return "\n".join(lines) + "\n"


def verify(db: Any, questions: list[pinned.Question], post_answers: dict[str, list[str]]) -> dict[str, Any]:
    now = pinned.ask_neo4j(db, questions)
    par = {q: now[q] == post_answers[q] for q in post_answers}
    return {"parity": par, "parity_ok": all(par.values()),
            "at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "answers_sha256": canon.sha256_text(json.dumps(now, sort_keys=True)), "_now": now}
