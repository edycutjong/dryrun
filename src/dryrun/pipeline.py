"""One code path for the CLI and the MCP server: pull → rehearse (coverage, verdict, record) → approve → push → parity.

A run directory holds everything a run produced, so it replays without Docker: write.cypher + write.json (params, expect),
pinned/ (the questions as asked), slice.rl (+ slice.scope.cypher, pull.json), coverage.json, rehearsal.json, record.rl,
approval.json, push-scope.cypher, push-plan.txt, push.json, verify.json.
"""

from __future__ import annotations

import datetime as dt
import json
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

from dryrun import NEO4J_IMAGE, RELATE_VERSION, canon, coverage, cypher, pinned, push, record, rehearse, slice, verdict
from dryrun.changeset import merge_keys
from dryrun.neo4j_http import DEFAULT_ENV, Neo4j, read_env
from dryrun.tools import relate_cli_version


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def machine() -> str:
    cpu = ""
    try:
        cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return f"{platform.system()} {platform.machine()} {cpu or platform.processor()}".strip()


def meta(run_id: str) -> dict[str, Any]:
    import relate

    return {"id": run_id, "created_at": now(), "relate_version": getattr(relate, "__version__", RELATE_VERSION),
            "relate_cli_version": relate_cli_version(), "neo4j_image": NEO4J_IMAGE, "machine": machine()}


def save(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_write(path: Path) -> tuple[str, dict[str, Any]]:
    """A write file and its optional sidecar `<name>.json` {"params": {}, "expect": [], "task": ""}."""
    side = path.with_suffix(".json")
    spec = load_json(side) if side.exists() else {}
    return path.read_text(encoding="utf-8"), spec


def prepare(run: Path, write_text: str, spec: dict[str, Any], pinned_dir: Path) -> None:
    run.mkdir(parents=True, exist_ok=True)
    (run / "write.cypher").write_text(write_text, encoding="utf-8")
    save(run / "write.json", {"params": spec.get("params", {}), "expect": spec.get("expect", []),
                              "task": spec.get("task", "")})
    pd = run / "pinned"
    if pd.exists():
        shutil.rmtree(pd)
    shutil.copytree(pinned_dir, pd)


def run_inputs(run: Path) -> tuple[str, dict[str, Any], list[str], list[pinned.Question]]:
    spec = load_json(run / "write.json")
    return (run / "write.cypher").read_text(encoding="utf-8"), spec.get("params", {}), spec.get("expect", []), \
        pinned.load(run / "pinned")


def do_pull(run: Path, db: Neo4j, env_file: Path, scope_add: list[str] | None = None,
            max_slice: int = slice.MAX_SLICE_RELS) -> dict[str, Any]:
    import relate

    write, params, _expect, qs = run_inputs(run)
    for q in qs:
        pinned.declare(q)
    keys = {r[0][0]: tuple(r[1]) for r in db.query(
        "SHOW CONSTRAINTS YIELD entityType, type, labelsOrTypes, properties "
        "WHERE entityType = 'NODE' AND type CONTAINS 'UNIQUENESS' RETURN labelsOrTypes, properties").values}
    fp = cypher.footprint(write, params, keys)
    stmts = slice.select(qs, fp, scope_add)
    out = run / "slice.rl"
    if out.exists():
        out.unlink()
    res = slice.pull(env_file, stmts, out, db, max_slice)
    ro = relate.connect(database=str(out), read_only=True)
    try:
        res_keys = merge_keys(ro)
        for q in qs:
            pinned.declare(q, ro)
    finally:
        ro.close()
    P = {**res.to_json(), "footprint": fp.to_json(), "constraints_in_slice": len(res_keys), "at": now(),
         "source": {"endpoint": db.base.split("/db/")[0], "database": db.base.split("/db/")[1].split("/")[0]},
         "meta": meta(run.name)}
    save(run / "pull.json", P)
    return P


def do_rehearse(run: Path, db: Neo4j | None, trial_cap: int = 2000, trial_timeout: float = 5.0,
                expect_override: list[str] | None = None, record_name: Path | None = None,
                write_timeout: float = 60.0) -> dict[str, Any]:
    """Rehearse the run's write on its slice. `db` None = replay: coverage is read from the recorded coverage.json."""
    import relate

    write, params, expect, qs = run_inputs(run)
    if expect_override is not None:
        expect = expect_override
    slice_rl = run / "slice.rl"
    R = rehearse.rehearse(slice_rl, write, params, qs, expect, run, trial_cap=trial_cap, trial_timeout=trial_timeout,
                          write_timeout=write_timeout)
    cov_json: dict[str, Any] | None
    pull_info = load_json(run / "pull.json") if (run / "pull.json").exists() else {}
    if db is not None:
        cov = coverage.Coverage()
        if pull_info.get("too_large"):
            cov.miss("slice-too-large", detail=pull_info.get("notes"))
        if pull_info and not pull_info.get("counts_match", False):
            cov.miss("pull-counts", slice=pull_info.get("slice"), neo4j=pull_info.get("neo4j_same_statements"))
        ro = relate.connect(database=str(slice_rl), read_only=True)
        try:
            coverage.precheck(R["before"], pinned.ask_neo4j(db, qs), cov)
            coverage.scope_counts(ro, db, qs, cov)
            fp = cypher.footprint(write, params, {k: tuple(v) for k, v in R.get("merge_keys", {}).items()})
            coverage.anchors_and_labels(ro, db, fp, cov)
            if "_s0" in R:
                coverage.degrees(ro, db, fp, R["_changes"], R["_s0"], R["_keyer"], cov)
        finally:
            ro.close()
        cov_json = {**cov.to_json(), "at": now(), "source": "live"}
        save(run / "coverage.json", cov_json)
    elif (run / "coverage.json").exists() and (run / "rehearsal.json").exists() and \
            _same_inputs(load_json(run / "rehearsal.json"), write, params, slice_rl):
        cov_json = {**load_json(run / "coverage.json"), "source": "replayed from the recorded live run"}
    else:
        cov_json = None
    V = verdict.decide(R, cov_json)
    M = meta(run.name)
    rec_path = run / "record.rl"
    rec_sha = record.write_record(slice_rl, rec_path, M, R, V, qs)
    if record_name is not None:
        record_name.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rec_path, record_name)
    public = {k: v for k, v in R.items() if not k.startswith("_")}
    out = {**public, "verdict": V, "coverage": cov_json, "meta": M, "record_sha256": rec_sha,
           "write_sha256": canon.sha256_text(write), "params_sha256": canon.sha256_text(json.dumps(params, sort_keys=True)),
           "pull": {k: pull_info.get(k) for k in
                                                              ("seconds", "slice", "neo4j_same_statements", "counts_match")}}
    if db is not None:
        save(run / "rehearsal.json", out)
        (run / "approval.json").unlink(missing_ok=True)
    out["_R"] = R
    return out


def _same_inputs(reh: dict[str, Any], write: str, params: dict[str, Any], slice_rl: Path) -> bool:
    """Recorded coverage applies only to the same write, parameters and slice bytes."""
    return reh.get("write_sha256") == canon.sha256_text(write) and \
        reh.get("params_sha256") == canon.sha256_text(json.dumps(params, sort_keys=True)) and \
        reh.get("slice_sha256") == canon.sha256_file(slice_rl)


def do_approve(run: Path, yes: bool) -> dict[str, Any]:
    reh = load_json(run / "rehearsal.json")
    cur = canon.sha256_file(run / "record.rl")
    if cur != reh["record_sha256"]:
        raise PermissionError("record.rl changed since the rehearsal: rehearse again")
    return push.approve(run, reh["record_sha256"], reh["verdict"]["verdict"], yes)


def do_push(run: Path, db: Neo4j, env_file: Path) -> dict[str, Any]:
    reh = load_json(run / "rehearsal.json")
    if reh["verdict"]["verdict"] != "PASS":
        raise PermissionError(f"verdict is {reh['verdict']['verdict']}: only a PASS is pushed")
    text_now, params_now, _e, _q = run_inputs(run)
    if canon.sha256_text(text_now) != reh["write_sha256"] or \
            canon.sha256_text(json.dumps(params_now, sort_keys=True)) != reh.get("params_sha256") or \
            canon.sha256_file(run / "slice.rl") != reh["slice_sha256"]:
        raise PermissionError("the write, its parameters or the slice changed since the approved rehearsal")
    ap_path = run / "approval.json"
    if not ap_path.exists():
        raise PermissionError("no approval.json: run `dryrun approve RUN` first")
    ap = load_json(ap_path)
    if ap.get("record_sha256") != reh["record_sha256"] or canon.sha256_file(run / "record.rl") != reh["record_sha256"]:
        raise PermissionError("approval is not bound to this record (hash mismatch)")
    if (run / "push.json").exists() and load_json(run / "push.json").get("ok"):
        raise PermissionError("already pushed (push.json): re-run the rehearsal for a new push")
    write, params, _expect, qs = run_inputs(run)
    R = rehearse.rehearse(run / "slice.rl", write, params, qs, reh["expect"], run, reduce=False)
    if change_ids(R["changes"]) != change_ids(reh["changes"]) or R["post_canon_sha256"] != reh.get("post_canon_sha256"):
        raise PermissionError("the change set or the post-state differs from the approved rehearsal")
    if R["push_gap"]:
        raise PermissionError("push gap is not empty")
    P = push.push_and_parity(run, env_file, db, run / "slice.rl", R["statements"], params, R["_changes"], R["_s0"],
                             R["_s1"], R["_keyer"], qs, reh["before"], reh["after"])
    P["approved_by"] = ap["approved_by"]
    P["record_sha256_approved"] = ap["record_sha256"]
    if "report" in P:
        P["record_sha256_after"] = record.add_push(run / "record.rl", P)
    save(run / "push.json", P)
    return P


def do_verify(run: Path, db: Neo4j) -> dict[str, Any]:
    reh = load_json(run / "rehearsal.json")
    _w, _p, _e, qs = run_inputs(run)
    pushed = (run / "push.json").exists() and load_json(run / "push.json").get("ok")
    target = reh["after"] if pushed else reh["before"]
    V = push.verify(db, qs, target)
    V["compared_with"] = "rehearsal post-state (pushed)" if pushed else "rehearsal pre-state (not pushed)"
    if not V["parity_ok"]:
        V["mismatch"] = parity_mismatch(run, qs, target, V.pop("_now"))
    else:
        V.pop("_now", None)
    save(run / "verify.json", V)
    return V


def parity_mismatch(run: Path, qs: list[pinned.Question], expected: dict[str, list[str]],
                    now: dict[str, list[str]]) -> dict[str, Any]:
    """DR5: a mismatch is a finding, never hidden: the rows on each side, saved as JSON and as a tiny `.rl` repro that
    plain `relate` opens (`MATCH (m:DryRunParityMismatch) RETURN m.question, m.only_expected, m.only_neo4j`)."""
    import relate

    rows = []
    for q in qs:
        if q.id in expected and expected[q.id] != now.get(q.id):
            exp, got = expected[q.id], now.get(q.id, [])
            rows.append({"question": q.id, "cypher": q.text, "expected_rows": len(exp), "neo4j_rows": len(got),
                         "only_expected": sorted(set(exp) - set(got))[:50], "only_neo4j": sorted(set(got) - set(exp))[:50]})
    repro = run / "parity-mismatch.rl"
    if repro.exists():
        repro.unlink()
    conn = relate.connect(database=str(repro))
    try:
        for r in rows:
            conn.execute("CREATE (:DryRunParityMismatch {question: $q, cypher: $c, expected_rows: $e, neo4j_rows: $n, "
                         "only_expected: $oe, only_neo4j: $on})",
                         {"q": r["question"], "c": r["cypher"], "e": r["expected_rows"], "n": r["neo4j_rows"],
                          "oe": r["only_expected"], "on": r["only_neo4j"]}).fetchall()
    finally:
        conn.close()
    save(run / "parity-mismatch.json", rows)
    return {"questions": [r["question"] for r in rows], "json": str(run / "parity-mismatch.json"), "repro": str(repro)}


def change_ids(changes: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """A change set's identity for comparisons: kind, merge key, property, label and the new value."""
    return [(c["kind"], c["key"], c.get("prop"), c.get("label"), c.get("rtype"),
             json.dumps([c.get("new"), c.get("labels"), c.get("props")], sort_keys=True, default=str)) for c in changes]


def neo4j(env_file: Path | None = None) -> Neo4j:
    return Neo4j(read_env(env_file or DEFAULT_ENV))


def summary(out: dict[str, Any]) -> str:
    """The screen: verdict, the two axes, flipped answers with their 1-minimal changes, the push gap."""
    V = out["verdict"]
    lines = [f"verdict: {V['verdict']}" + (f"  (held on: {', '.join(V['axes'])})" if V["axes"] else ""),
             f"  {V['answers_line']}", f"  {V['transport_line']}"]
    for r in V["reasons"]:
        lines.append(f"  - {r}")
    cov = out.get("coverage")
    if cov is None:
        lines.append("  coverage: not checked (no Neo4j)")
    else:
        lines.append(f"  coverage: {'complete' if cov.get('complete') else 'INCOMPLETE'} ({cov.get('source', 'live')}; "
                     + ", ".join(f"{k} {v}" for k, v in sorted(cov.get("checked", {}).items())) + ")")
        for m in cov.get("misses", [])[:8]:
            lines.append(f"    miss: {json.dumps(m, default=str)[:200]}")
        if cov.get("scope_add"):
            lines.append(f"    re-run with --scope-add (into a fresh run): {cov['scope_add'][0]}")
    ch = out.get("changes", [])
    for qid in out.get("flipped", []):
        tag = "expected" if qid in out.get("expect", []) else "UNASKED"
        b, a = out["before"][qid], out["after"][qid]
        lines.append(f"  changed [{tag}] {qid}: {len(b)} rows -> {len(a)} rows")
        red = out.get("reductions", {}).get(qid)
        if red and "kept" in red:
            lines.append(f"    {red['status']} ({red['trials']} trials, {red['seconds']:.3f} s): removing any one of these no "
                         f"longer changes that answer" + ("" if red["reproduces_full"] else
                                                         "; they flip it, but not the way the full write did"))
            for s in red["kept"][:5]:
                lines.append(f"      L{s:02d} {ch[s]['describe']}")
            if red.get("alone_flip") and red["alone_flip"] > 1:
                lines.append(f"      ({red['alone_flip']} of the {len(ch)} changes each change this answer on their own)")
            for s in red.get("required_by", [])[:5]:
                lines.append(f"      required by: L{s:02d} {ch[s]['describe']}")
        elif red:
            lines.append(f"    {red.get('status')}")
    gap = out.get("push_gap", [])
    if gap:
        kinds: dict[str, int] = {}
        for s in gap:
            kinds[ch[s]["kind"]] = kinds.get(ch[s]["kind"], 0) + 1
        lines.append(f"  push cannot carry {len(gap)} of {len(ch)} ("
                     + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])) + "):")
        for s in gap[:6]:
            lines.append(f"      L{s:02d} {ch[s]['describe']}  ({ch[s]['push_reason']})")
        if len(gap) > 6:
            lines.append(f"      … {len(gap) - 6} more (rehearsal.json)")
    lines.append(f"  record: {out.get('record_sha256', '')[:12]}…  ({out.get('seconds', 0):.2f} s)")
    return "\n".join(lines)
