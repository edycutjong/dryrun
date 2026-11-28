"""A slice too wide to pull is INCOMPLETE (DR3), not a hang, and the abandoned query is stopped on Neo4j.

Found by re-rehearsing a recorded trial write on the shipped code: its scope expanded 2-3 hops from every Page, `relate
pull` ran for minutes, and killing the client left the query running on the Neo4j server.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dryrun import mcp_server, slice
from dryrun.mcp_server import Service
from dryrun.neo4j_http import DEFAULT_ENV

WIDE = ["MATCH (a:Page)-[*1..4]-(x)-[r]-(b) RETURN DISTINCT x, r, b"]


def test_mcp_rehearse_answers_incomplete_on_pull_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    class _NoDB:
        def __enter__(self) -> _NoDB:
            return self

        def __exit__(self, *a: object) -> bool:
            return False

        def query(self, *a: object, **k: object) -> list[Any]:
            return []

    def prepare(run: Path, write: str, meta: dict[str, Any], pinned_dir: Path) -> None:
        run.mkdir(parents=True)

    def timeout(*a: object, **k: object) -> None:
        raise slice.PullTimeout(2.0, ["neo4j-transaction-1"])

    monkeypatch.setattr(mcp_server.pipeline, "neo4j", lambda env=None: _NoDB())
    monkeypatch.setattr(mcp_server.pipeline, "prepare", prepare)
    monkeypatch.setattr(mcp_server.pipeline, "do_pull", timeout)
    r = Service(tmp_path / "none.env", tmp_path / "pinned", tmp_path / "runs").rehearse("MATCH (p:Page) SET p.x = 1")
    assert r["verdict"] == "INCOMPLETE" and r["nothing_written"] is True and "within 2 s" in r["reasons"][0]
    saved = json.loads((tmp_path / "runs" / r["rehearsal_id"] / "pull-timeout.json").read_text())
    assert saved["terminated"] == ["neo4j-transaction-1"]


def test_pull_timeout_stops_the_query_on_neo4j(seeded, tmp_path: Path):
    from dryrun.tools import relate_bin

    if relate_bin() is None:
        pytest.skip("Relate CLI not installed (scripts/install_relate.sh)")
    out = tmp_path / "slice.rl"
    with pytest.raises(slice.PullTimeout) as e:
        slice.pull(DEFAULT_ENV, WIDE, out, seeded, timeout=2.0)
    assert e.value.terminated, "the abandoned pull query should have been found and terminated on Neo4j"
    assert not out.exists()
    sent = (tmp_path / "slice.scope.cypher").read_text()
    assert sent.startswith("/* dryrun-pull ") and WIDE[0] in sent  # the tag that let it stop only its own query
    left = seeded.query("SHOW TRANSACTIONS YIELD currentQuery RETURN currentQuery").values
    assert not any(WIDE[0][:60] in (q or "") for (q,) in left)


def test_bad_pull_timeout_value_falls_back(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DRYRUN_PULL_TIMEOUT", "120s")
    assert slice._pull_timeout() == 120.0
    monkeypatch.setenv("DRYRUN_PULL_TIMEOUT", "30")
    assert slice._pull_timeout() == 30.0


def test_timeout_message_warns_when_nothing_was_stopped():
    assert "WARNING: no matching query" in str(slice.PullTimeout(5.0, []))
    assert "Its 1 queries were stopped" in str(slice.PullTimeout(5.0, ["neo4j-transaction-1"]))


def test_init_trials_writes_the_trials_port(tmp_path: Path):
    from dryrun.cli import main

    env = tmp_path / "trials.env"
    assert main(["init", "--trials", "--env", str(env)]) == 0
    assert "NEO4J_URI=http://127.0.0.1:7485" in env.read_text()


def test_coverage_clause_1_answer_differs_before_the_write():
    """Clause 1: a pinned answer on the slice differs from Neo4j's before the write -> INCOMPLETE (not PASS)."""
    from dryrun import coverage

    cov = coverage.Coverage()
    coverage.precheck({"q1": ["a"], "q2": ["x"]}, {"q1": ["a"], "q2": ["x", "y"]}, cov)
    assert cov.complete is False
    assert [m for m in cov.to_json()["misses"] if "answer-differs" in str(m)]


class _Tx:
    """A fake Neo4j that answers SHOW TRANSACTIONS with fixed rows and records what TERMINATE was asked to stop."""

    def __init__(self, rows: list[tuple[str, str]], fail: bool = False):
        self.rows, self.fail = rows, fail
        self.terminated: list[str] = []

    def query(self, q: str, params: dict[str, Any] | None = None) -> Any:
        if self.fail:
            import httpx

            raise httpx.ConnectError("neo4j stopped answering")
        if q.startswith("TERMINATE"):
            self.terminated += (params or {})["ids"]
        return type("R", (), {"values": self.rows})()


def test_terminate_stops_only_this_pulls_tagged_queries():
    """Another session pulling the same pinned scope carries a different tag and keeps running."""
    st = WIDE[0]
    db = _Tx([("tx-mine", slice.tag("aaa111") + st), ("tx-other", slice.tag("bbb222") + st), ("tx-plain", st)])
    assert slice.terminate_scope_queries(db, [st], "neo4j", "neo4j", "aaa111") == ["tx-mine"]
    assert db.terminated == ["tx-mine"]


def test_terminate_falls_back_to_the_statement_text_when_no_tag_arrives():
    st = WIDE[0]
    db = _Tx([("tx-1", st), ("tx-2", "RETURN 1")])
    assert slice.terminate_scope_queries(db, [st], "neo4j", "neo4j", "ccc333") == ["tx-1"]


def test_pull_reads_the_time_budget_on_every_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, Any] = {}

    def fake_cli(*args: str, timeout: float | None = None) -> Any:
        seen["timeout"] = timeout
        raise slice.subprocess.TimeoutExpired("relate pull", timeout or 0)

    monkeypatch.setattr(slice, "relate_cli", fake_cli)
    monkeypatch.setattr(slice, "read_env", lambda env: {})
    monkeypatch.setenv("DRYRUN_PULL_TIMEOUT", "7")
    with pytest.raises(slice.PullTimeout):
        slice.pull(tmp_path / "none.env", WIDE, tmp_path / "slice.rl", _Tx([]))
    assert seen["timeout"] == 7.0
    assert (tmp_path / "slice.scope.cypher").read_text().startswith("/* dryrun-pull ")


def test_pull_timeout_cleans_up_and_answers_even_when_neo4j_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    out = tmp_path / "slice.rl"

    def fake_cli(*args: str, timeout: float | None = None) -> Any:
        out.write_bytes(b"partial")
        (tmp_path / "slice.rl.wal").write_bytes(b"partial")
        raise slice.subprocess.TimeoutExpired("relate pull", timeout or 0)

    monkeypatch.setattr(slice, "relate_cli", fake_cli)
    monkeypatch.setattr(slice, "read_env", lambda env: {})
    with pytest.raises(slice.PullTimeout) as e:
        slice.pull(tmp_path / "none.env", WIDE, out, _Tx([], fail=True), timeout=1.0)
    assert not out.exists() and not (tmp_path / "slice.rl.wal").exists()
    assert e.value.terminated == [] and "stopping its queries on Neo4j failed" in str(e.value)
