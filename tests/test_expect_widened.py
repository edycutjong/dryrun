"""The expect-widened rule in the MCP server (added after the agent trials).

The rule is session bookkeeping on top of a rehearsal's output, so these tests feed it rehearsal outputs directly: the
rehearsal itself (relate pull, the Relate transaction, the pinned diff) is covered on real Relate and Docker Neo4j in
test_core.py and test_flow_neo4j.py. No Neo4j is needed here, and push is refused before it would reach one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dryrun import mcp_server
from dryrun.mcp_server import Service, auto_approval_refused, expect_widened, note_unasked, rehearse_reply


def _out(verdict: str, flipped: list[str], expect: list[str]) -> dict[str, Any]:
    qs = ["capabilities-unverified", "lock-file-sections"]
    return {"verdict": {"verdict": verdict, "reasons": [], "answers_line": "a", "transport_line": "t", "axes": []},
            "changes": [], "before": {q: ["r1"] for q in qs}, "after": {q: ([] if q in flipped else ["r1"]) for q in qs},
            "flipped": flipped, "reductions": {}, "expect": expect, "push_gap": [], "coverage": None,
            "record_sha256": "ab" * 32}


def test_unasked_change_then_widened_expect_is_flagged():
    seen: dict[str, str] = {}
    first = _out("HOLD", ["capabilities-unverified"], [])
    assert expect_widened(seen, first) == []
    note_unasked(seen, first, "run-1")
    assert seen == {"capabilities-unverified": "run-1"}
    second = _out("PASS", ["capabilities-unverified"], ["capabilities-unverified"])
    w = expect_widened(seen, second)
    assert w == [{"id": "capabilities-unverified", "reported_unasked_in": "run-1", "changed_here": True,
                  "blocks_auto_approval": True}]
    note_unasked(seen, second, "run-2")  # expected this time: the first sighting stays the record
    assert seen == {"capabilities-unverified": "run-1"}


def test_expected_from_the_start_is_not_widened():
    seen: dict[str, str] = {}
    first = _out("PASS", ["capabilities-unverified"], ["capabilities-unverified"])
    note_unasked(seen, first, "run-1")
    assert seen == {}
    assert expect_widened(seen, _out("PASS", ["capabilities-unverified"], ["capabilities-unverified"])) == []


def test_widened_but_unchanged_does_not_block():
    seen = {"lock-file-sections": "run-1"}
    w = expect_widened(seen, _out("PASS", [], ["lock-file-sections"]))
    assert w[0]["changed_here"] is False and w[0]["blocks_auto_approval"] is False


def test_reply_sends_a_widened_pass_to_a_person(tmp_path: Path):
    w = [{"id": "capabilities-unverified", "reported_unasked_in": "run-1", "changed_here": True,
          "blocks_auto_approval": True}]
    r = rehearse_reply(_out("PASS", ["capabilities-unverified"], ["capabilities-unverified"]), tmp_path / "run-2",
                       "auto-on-pass", w)
    assert r["expect_widened"] == w
    assert r["next"].startswith("ask a person to run: dryrun approve") and "capabilities-unverified" in r["next"]
    plain = rehearse_reply(_out("PASS", [], []), tmp_path / "run-3", "auto-on-pass")
    assert "expect_widened" not in plain and plain["next"].startswith("call push")


class _NoDB:
    def __enter__(self) -> _NoDB:
        return self

    def __exit__(self, *a: object) -> bool:
        return False

    def query(self, *a: object, **k: object) -> list[Any]:
        return []


def test_service_session_refuses_auto_approval_after_widening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    outs = iter([_out("HOLD", ["capabilities-unverified"], []),
                 _out("PASS", ["capabilities-unverified"], ["capabilities-unverified"]),
                 _out("PASS", ["capabilities-unverified"], ["capabilities-unverified"])])  # the third: after a restart

    def prepare(run: Path, write: str, meta: dict[str, Any], pinned_dir: Path) -> None:
        run.mkdir(parents=True)

    def do_rehearse(run: Path, db: Any) -> dict[str, Any]:
        out = next(outs)
        (run / "rehearsal.json").write_text(json.dumps(out), encoding="utf-8")
        return out

    def no_push(*a: object, **k: object) -> None:
        raise AssertionError("push must not run")

    monkeypatch.setattr(mcp_server.pipeline, "neo4j", lambda env=None: _NoDB())
    monkeypatch.setattr(mcp_server.pipeline, "prepare", prepare)
    monkeypatch.setattr(mcp_server.pipeline, "do_pull", lambda run, db, env: None)
    monkeypatch.setattr(mcp_server.pipeline, "do_rehearse", do_rehearse)
    monkeypatch.setattr(mcp_server.pipeline, "do_push", no_push)
    svc = Service(tmp_path / "none.env", tmp_path / "pinned", tmp_path / "runs", approval="auto-on-pass")

    r1 = svc.rehearse("MATCH (n:Flag {id: 'a'}) SET n.x = 1")
    assert r1["verdict"] == "HOLD" and "expect_widened" not in r1
    r2 = svc.rehearse("MATCH (n:Flag {id: 'a'}) SET n.x = 1", expect=["capabilities-unverified"])
    assert r2["verdict"] == "PASS" and r2["expect_widened"][0]["reported_unasked_in"] == r1["rehearsal_id"]
    run2 = tmp_path / "runs" / r2["rehearsal_id"]
    assert auto_approval_refused(run2) == ["capabilities-unverified"]
    p = svc.push(r2["rehearsal_id"])
    assert p["pushed"] is False and "capabilities-unverified" in p["refused"] and p["nothing_written"] is True
    assert not (run2 / "approval.json").exists()
    # a restarted server on the same runs directory remembers the first rehearsal: widening after a restart is flagged too
    again = Service(tmp_path / "none.env", tmp_path / "pinned", tmp_path / "runs", approval="auto-on-pass")
    assert again.unasked == {"capabilities-unverified": r1["rehearsal_id"]}
    r3 = again.rehearse("MATCH (n:Flag {id: 'a'}) SET n.x = 1", expect=["capabilities-unverified"])
    assert r3["expect_widened"][0]["blocks_auto_approval"] is True
    p3 = again.push(r3["rehearsal_id"])
    assert p3["pushed"] is False and "capabilities-unverified" in p3["refused"]
    # a different runs directory starts with no memory
    assert Service(tmp_path / "none.env", tmp_path / "pinned", tmp_path / "other-runs").unasked == {}
