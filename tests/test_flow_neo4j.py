"""The core flow against the real Docker Neo4j (read-only here: pull, coverage, drift). The push itself is exercised by
`dryrun demo` and bench/spike.py, whose outputs are committed; a test push would leave the demo graph off the seed."""

from __future__ import annotations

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
