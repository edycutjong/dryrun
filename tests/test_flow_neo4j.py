"""The core flow against the real Docker Neo4j (read-only here: pull, coverage, drift). The push itself is exercised by
`dryrun demo` and bench/spike.py, whose outputs are committed; a test push would leave the demo graph off the seed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dryrun import pinned, pipeline, push, slice
from dryrun.neo4j_http import DEFAULT_ENV

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.neo4j


def _relate_cli_or_skip() -> None:
    from dryrun.tools import relate_bin

    if relate_bin() is None:
        pytest.skip("Relate CLI not installed (scripts/install_relate.sh)")


def test_pull_counts_match_and_coverage_complete(seeded, tmp_path: Path):
    neo4j = seeded
    _relate_cli_or_skip()
    run = tmp_path / "run"
    text, spec = pipeline.load_write(ROOT / "writes" / "demo-revised.cypher")
    pipeline.prepare(run, text, spec, ROOT / "pinned")
    P = pipeline.do_pull(run, neo4j, DEFAULT_ENV)
    assert P["counts_match"] and P["constraints_in_slice"] == 11
    out = pipeline.do_rehearse(run, neo4j)
    assert out["coverage"]["complete"], out["coverage"]["misses"]
    assert out["flipped"] == ["flags-of-push"]
    assert out["verdict"]["verdict"] == "PASS"
    assert (run / "record.rl").exists() and (run / "rehearsal.json").exists()


def test_incomplete_when_the_slice_misses_the_anchor(neo4j, tmp_path: Path):
    """DR3: a keyed anchor that exists on Neo4j but not in the slice must never pass vacuously."""
    _relate_cli_or_skip()
    run = tmp_path / "run"
    pipeline.prepare(run, "MATCH (f:Flag {id: 'push-batch-size'}) SET f.note = 'x'", {"expect": []}, ROOT / "pinned")
    slice.pull(DEFAULT_ENV, ["MATCH (c:Command) RETURN c"], run / "slice.rl", neo4j)
    out = pipeline.do_rehearse(run, neo4j)
    clauses = {m["clause"] for m in out["coverage"]["misses"]}
    assert out["verdict"]["verdict"] == "INCOMPLETE"
    assert {"anchor-count", "answer-differs"} <= clauses
    assert out["coverage"]["scope_add"]


def test_drift_check_sees_a_moved_graph(neo4j):
    qs = [q for q in pinned.load(ROOT / "pinned") if q.id == "undocumented-flags"]
    now = pinned.ask_neo4j(neo4j, qs)
    assert push.drift_check(neo4j, {"nodes": {}, "created": []}, qs, now) == []
    moved = push.drift_check(neo4j, {"nodes": {}, "created": []}, qs, {"undocumented-flags": ['["ghost"]']})
    assert moved and moved[0].startswith("graph moved since pull")
    exists = push.drift_check(neo4j, {"nodes": {}, "created": [["Flag", "id", "push-query"]]}, qs, now)
    assert exists and "already exists" in exists[0]


def _run_with_slice(tmp_path: Path, neo4j, write: str, statements: list[str], expect: list[str] | None = None,
                    pinned_ids: list[str] | None = None) -> dict:
    import shutil

    run = tmp_path / "run"
    pdir = ROOT / "pinned"
    if pinned_ids is not None:
        pdir = tmp_path / "pinned"
        pdir.mkdir()
        for q in pinned_ids:
            shutil.copy(ROOT / "pinned" / f"{q}.cypher", pdir)
    pipeline.prepare(run, write, {"expect": expect or []}, pdir)
    slice.pull(DEFAULT_ENV, statements, run / "slice.rl", neo4j)
    return pipeline.do_rehearse(run, neo4j)


def test_incomplete_label_count(neo4j, tmp_path: Path):
    _relate_cli_or_skip()
    out = _run_with_slice(tmp_path, neo4j, "MATCH (t:Term) SET t.reviewed = true",
                          ["MATCH (t:Term) WHERE t.id STARTS WITH 's' RETURN t"], pinned_ids=["capabilities-unverified"])
    assert out["verdict"]["verdict"] == "INCOMPLETE"
    assert "label-count" in {m["clause"] for m in out["coverage"]["misses"]}


def test_incomplete_degree(neo4j, tmp_path: Path):
    _relate_cli_or_skip()
    out = _run_with_slice(tmp_path, neo4j, "MATCH (f:Flag {id: 'push-batch-size'})<-[:DOCUMENTS]-(p:Page) SET f.seen = true",
                          ["MATCH (f:Flag {id: 'push-batch-size'}) RETURN f"], pinned_ids=["capabilities-unverified"])
    assert out["verdict"]["verdict"] == "INCOMPLETE"
    assert "degree" in {m["clause"] for m in out["coverage"]["misses"]}


def test_incomplete_scope_count(neo4j, tmp_path: Path):
    _relate_cli_or_skip()
    out = _run_with_slice(tmp_path, neo4j, "MATCH (t:Term {id: 'store'}) SET t.reviewed = true",
                          ["MATCH (t:Term {id: 'store'}) RETURN t"], pinned_ids=["term-pages-store"])
    clauses = {m["clause"] for m in out["coverage"]["misses"]}
    assert out["verdict"]["verdict"] == "INCOMPLETE" and "scope-count" in clauses


def test_incomplete_unplaced_pattern(neo4j, tmp_path: Path):
    _relate_cli_or_skip()
    run = tmp_path / "run"
    pipeline.prepare(run, "MATCH (n) WHERE n.id = 'push-batch-size' SET n.seen = true", {"expect": []}, ROOT / "pinned")
    pipeline.do_pull(run, neo4j, DEFAULT_ENV)
    out = pipeline.do_rehearse(run, neo4j)
    assert out["verdict"]["verdict"] == "INCOMPLETE"
    assert "unplaced-pattern" in {m["clause"] for m in out["coverage"]["misses"]}


def test_push_refusals_without_pushing(seeded, tmp_path: Path):
    _relate_cli_or_skip()
    run = tmp_path / "run"
    text, spec = pipeline.load_write(ROOT / "writes" / "demo-revised.cypher")
    pipeline.prepare(run, text, spec, ROOT / "pinned")
    pipeline.do_pull(run, seeded, DEFAULT_ENV)
    assert pipeline.do_rehearse(run, seeded)["verdict"]["verdict"] == "PASS"
    with pytest.raises(PermissionError, match="no approval"):
        pipeline.do_push(run, seeded, DEFAULT_ENV)
    pipeline.do_approve(run, yes=True)
    (run / "write.cypher").write_text(text + "\nWITH 1 AS x RETURN x\n", encoding="utf-8")
    with pytest.raises(PermissionError, match="changed since"):
        pipeline.do_push(run, seeded, DEFAULT_ENV)
    (run / "write.cypher").write_text(text, encoding="utf-8")
    ap = (run / "approval.json").read_text().replace(pipeline.load_json(run / "approval.json")["record_sha256"], "0" * 64)
    (run / "approval.json").write_text(ap)
    with pytest.raises(PermissionError, match="not bound"):
        pipeline.do_push(run, seeded, DEFAULT_ENV)


def test_mcp_service_rehearse_verify_and_refused_push(neo4j, tmp_path: Path):
    _relate_cli_or_skip()
    from dryrun.mcp_server import Service

    svc = Service(DEFAULT_ENV, ROOT / "pinned", tmp_path / "runs")
    r = svc.rehearse("MATCH (f:Flag {id: 'push-batch-size'}) DETACH DELETE f", expect=["flags-of-push"])
    assert r["verdict"] == "HOLD" and r["push_gap"]["cannot_carry"] == r["push_gap"]["of"] == 5
    assert svc.verify(r["rehearsal_id"])["parity_ok"]  # nothing was written: Neo4j still answers as before the write
    assert "only a PASS" in svc.push(r["rehearsal_id"])["refused"]


def test_verify_reports_parity_mismatch_with_a_repro(seeded, tmp_path: Path):
    """Error state (DR5): the committed demo run says its revised write was pushed; on the seed it was not, so the
    pinned answers on Neo4j differ from the rehearsal's post-state. verify exits 1, names the question, saves the rows on
    each side and a tiny .rl repro that plain relate opens."""
    import shutil

    import relate

    from dryrun import cli

    run = tmp_path / "demo"
    shutil.copytree(ROOT / "runs" / "demo", run, ignore=shutil.ignore_patterns("*.rl"))
    rc = cli.main(["verify", str(run)])
    assert rc == 1
    rows = json.loads((run / "parity-mismatch.json").read_text())
    assert [r["question"] for r in rows] == ["flags-of-push"]
    assert rows[0]["only_expected"] or rows[0]["only_neo4j"]
    conn = relate.connect(database=str(run / "parity-mismatch.rl"), read_only=True)
    try:
        got = conn.execute("MATCH (m:DryRunParityMismatch) RETURN m.question AS q").fetchall()
        assert [r["q"] for r in got] == ["flags-of-push"]
    finally:
        conn.close()


def test_mcp_verify_returns_the_mismatch_rows(seeded, tmp_path: Path):
    """DR5 over MCP: verify on a run whose push is not on the seeded graph returns parity_ok false WITH the rows."""
    import shutil

    from dryrun.mcp_server import Service
    from dryrun.neo4j_http import DEFAULT_ENV

    runs = tmp_path / "runs"
    shutil.copytree(ROOT / "runs" / "demo", runs / "demo", ignore=shutil.ignore_patterns("slice.rl"))
    # runs/*/record.rl is gitignored; the committed copy of this run's record is records/demo-pass.rl
    shutil.copy(ROOT / "records" / "demo-pass.rl", runs / "demo" / "record.rl")
    out = Service(DEFAULT_ENV, ROOT / "pinned", runs).verify("demo")
    assert out["parity_ok"] is False
    assert [r["question"] for r in out["mismatch_rows"]] == ["flags-of-push"]
    assert out["mismatch"]["repro"].endswith("parity-mismatch.rl")


def test_incomplete_node_pattern_with_inline_where_call(neo4j, tmp_path: Path):
    """Before the fix this write rehearsed on a slice chosen for `Term` alone and could PASS: the `Page` pattern with
    an inline `WHERE toLower(...)` never reached the footprint. Now it is INCOMPLETE, naming the pattern."""
    _relate_cli_or_skip()
    run = tmp_path / "run"
    write = "MATCH (t:Term {id: 'store'}) MATCH (p:Page WHERE toLower(p.id) STARTS WITH 'docs') SET p.seen = true"
    pipeline.prepare(run, write, {"expect": []}, ROOT / "pinned")
    pipeline.do_pull(run, neo4j, DEFAULT_ENV)
    out = pipeline.do_rehearse(run, neo4j)
    assert out["verdict"]["verdict"] == "INCOMPLETE"
    assert "unplaced-pattern" in {m["clause"] for m in out["coverage"]["misses"]}
