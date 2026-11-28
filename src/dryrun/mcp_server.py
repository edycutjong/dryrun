"""Dry run's MCP server (stdio): `rehearse`, `push`, `verify`.

It sits beside `relate serve --mcp stdio --read-only` (the agent's read tools on a pulled store). There is no raw write
tool: an agent's write reaches Neo4j only as rehearse → PASS → an approval bound to the record → push. Approval policy
`human` (default): a person runs `dryrun approve <run>`. Policy `auto-on-pass` exists only for the measured agent trials
and is written into every approval it makes.

Expect-widened rule (added after the agent trials): the server remembers, in its runs directory (`.unasked.json`,
so a restart does not reset it), every pinned answer a rehearsal reported as changed although the request did not
expect it. If a later rehearsal's `expect` names one of
those answers, the reply flags it, and `auto-on-pass` will not approve a PASS whose changed answers include it: a person
has to run `dryrun approve`. The agent writes `expect`, so the gate cannot tell a justified declaration from a
convenient one; this rule hands the convenient-looking ones to a person instead of trusting them. It cannot see a wide
`expect` declared before any rehearsal reported the answer, nor one sent to a server with a different runs directory.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

from dryrun import canon, pipeline, push
from dryrun.slice import PullTimeout


def _diff_rows(before: list[str], after: list[str], limit: int = 20) -> dict[str, Any]:
    b, a = Counter(before), Counter(after)
    added, removed = sorted((a - b).elements()), sorted((b - a).elements())
    return {"rows_before": len(before), "rows_after": len(after), "added": added[:limit], "removed": removed[:limit],
            "truncated": len(added) > limit or len(removed) > limit}


def note_unasked(seen: dict[str, str], out: dict[str, Any], rehearsal_id: str) -> None:
    """Remember the pinned answers this rehearsal changed without the request expecting them (first sighting wins)."""
    expect = set(out.get("expect", []))
    for qid in out.get("flipped", []):
        if qid not in expect:
            seen.setdefault(qid, rehearsal_id)


def expect_widened(seen: dict[str, str], out: dict[str, Any]) -> list[dict[str, Any]]:
    """Ids in this rehearsal's `expect` that an earlier rehearsal (this runs directory) reported as changed-unasked.

    `blocks_auto_approval` is true when the answer also changed in this rehearsal, i.e. the PASS depends on the widened
    declaration; an id that did not change here did not decide the verdict.
    """
    flipped = set(out.get("flipped", []))
    return [{"id": q, "reported_unasked_in": seen[q], "changed_here": q in flipped, "blocks_auto_approval": q in flipped}
            for q in out.get("expect", []) if q in seen]


def rehearse_reply(out: dict[str, Any], run: Path, approval: str = "human",
                   widened: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    V = out["verdict"]
    ch = out.get("changes", [])
    qs = []
    for qid in sorted(out["before"]):
        changed = qid in out.get("flipped", [])
        red = out.get("reductions", {}).get(qid, {})
        qs.append({"id": qid, "changed": changed, "expected": qid in out.get("expect", []),
                   **(_diff_rows(out["before"][qid], out["after"][qid]) if changed else {"rows": len(out["before"][qid])}),
                   **({"one_minimal_changes": red.get("kept", []), "required_by": red.get("required_by", []),
                       "reduction": red.get("status"), "reproduces_full": red.get("reproduces_full")} if changed else {})})
    gap = out.get("push_gap", [])
    widened = widened or []
    needs_person = V["verdict"] == "PASS" and any(w["blocks_auto_approval"] for w in widened)
    if V["verdict"] != "PASS":
        nxt = "revise the write and rehearse again (nothing was written to Neo4j)"
    elif needs_person:
        nxt = ("ask a person to run: dryrun approve " + str(run) + " ; expect now names "
               + ", ".join(w["id"] for w in widened if w["blocks_auto_approval"])
               + ", which an earlier rehearsal reported as changed but not expected, so no policy approves this PASS "
               "on its own; then call push")
    elif approval == "auto-on-pass":
        nxt = ("call push(rehearsal_id): this server's approval policy auto-on-pass approves a PASS, and says so in "
               "the approval it writes")
    else:
        nxt = "ask a person to run: dryrun approve " + str(run) + " ; then call push"
    return {"verdict": V["verdict"], "reasons": V["reasons"], "answers": V["answers_line"], "transport": V["transport_line"],
            "questions": qs,
            "push_gap": {"cannot_carry": len(gap), "of": len(ch),
                         "rows": [{"seq": s, "change": ch[s]["describe"], "why": ch[s]["push_reason"]} for s in gap[:25]]},
            "changes": [{"seq": c["seq"], "change": c["describe"], "pushable": c["pushable"]} for c in ch[:60]],
            "changes_total": len(ch), "coverage": {k: out["coverage"][k] for k in ("complete", "misses", "scope_add")}
            if out.get("coverage") else None, "rehearsal_id": run.name, "record": str(run / "record.rl"),
            "record_sha256": out.get("record_sha256"),
            **({"expect_widened": widened} if widened else {}),
            "next": nxt}


class Service:
    """The tool bodies, separate from the MCP wiring so tests can call them directly."""

    def __init__(self, env_file: Path, pinned_dir: Path, runs_dir: Path, approval: str = "human"):
        self.env_file, self.pinned_dir, self.runs_dir, self.approval = env_file, pinned_dir, runs_dir, approval
        # pinned id -> first rehearsal that changed it unexpected. Kept in the runs directory, so restarting the server
        # (or a second session on the same runs directory) does not forget it; a different runs directory starts empty.
        self.unasked_file = runs_dir / ".unasked.json"
        self.unasked: dict[str, str] = (json.loads(self.unasked_file.read_text(encoding="utf-8"))
                                        if self.unasked_file.exists() else {})

    def rehearse(self, write: str, params: dict[str, Any] | None = None, expect: list[str] | None = None) -> dict[str, Any]:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        rid = f"{stamp}-{hashlib.sha256((write + json.dumps(params or {}, sort_keys=True)).encode()).hexdigest()[:8]}"
        run = self.runs_dir / rid
        n = 1
        while run.exists():
            n += 1
            run = self.runs_dir / f"{rid}-{n}"
        try:
            with pipeline.neo4j(self.env_file) as db:
                db.query("RETURN 1")  # reach Neo4j before creating anything
                pipeline.prepare(run, write, {"params": params or {}, "expect": expect or []}, self.pinned_dir)
                pipeline.do_pull(run, db, self.env_file)
                out = pipeline.do_rehearse(run, db)
        except httpx.HTTPError as e:
            return unreachable(e)
        except PullTimeout as e:
            return pull_timeout_reply(e, run)
        if self.unasked_file.exists():  # another session on this runs directory may have added to it
            self.unasked = {**json.loads(self.unasked_file.read_text(encoding="utf-8")), **self.unasked}
        widened = expect_widened(self.unasked, out)
        before = dict(self.unasked)
        note_unasked(self.unasked, out, run.name)
        if self.unasked != before:
            self.unasked_file.write_text(json.dumps(self.unasked, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if widened:
            (run / "expect-widened.json").write_text(json.dumps(widened, indent=2) + "\n", encoding="utf-8")
        return rehearse_reply(out, run, self.approval, widened)

    def _run(self, rehearsal_id: str) -> Path:
        run = (self.runs_dir / rehearsal_id).resolve()
        if run.parent != self.runs_dir.resolve() or not (run / "rehearsal.json").exists():
            raise ValueError(f"unknown rehearsal_id {rehearsal_id!r}")
        return run

    def push(self, rehearsal_id: str) -> dict[str, Any]:
        run = self._run(rehearsal_id)
        reh = pipeline.load_json(run / "rehearsal.json")
        if not (run / "approval.json").exists() and self.approval == "auto-on-pass" and reh["verdict"]["verdict"] == "PASS":
            held = auto_approval_refused(run)
            if held:
                return {"pushed": False, "refused": "auto-on-pass does not approve this PASS: expect names "
                        + ", ".join(held) + ", which an earlier rehearsal on this runs directory reported as changed but "
                        "not expected. A person decides: dryrun approve " + str(run), "nothing_written": True}
            push.approve(run, reh["record_sha256"], "PASS", yes=True)
            ap = pipeline.load_json(run / "approval.json")
            ap["approved_by"] = "auto-on-pass policy (agent trial arm B)"
            (run / "approval.json").write_text(json.dumps(ap, indent=2) + "\n", encoding="utf-8")
        try:
            with pipeline.neo4j(self.env_file) as db:
                P = pipeline.do_push(run, db, self.env_file)
        except httpx.HTTPError as e:  # the push itself may have landed before Neo4j stopped answering
            return {"pushed": None, "error": f"neo4j stopped answering during push ({type(e).__name__}: {e})",
                    "hint": "the push may have landed: call verify once Neo4j answers"}
        except (PermissionError, RuntimeError, ValueError) as e:
            return {"pushed": False, "refused": str(e)}
        return {"pushed": P.get("push", {}).get("exit") == 0, "approved_by": P.get("approved_by"),
                "report": P.get("totals"), "parity": P.get("parity"), "parity_ok": P.get("parity_ok"),
                "whole_graph_equal": P.get("whole_graph", {}).get("equal"), "repush_noop": P.get("repush_noop"),
                "parity_mismatch": P.get("parity_mismatch") or None, "error": P.get("error")}

    def verify(self, rehearsal_id: str) -> dict[str, Any]:
        run = self._run(rehearsal_id)
        try:
            with pipeline.neo4j(self.env_file) as db:
                V = pipeline.do_verify(run, db)
        except httpx.HTTPError as e:
            return unreachable(e)
        out = {"parity": V["parity"], "parity_ok": V["parity_ok"], "compared_with": V["compared_with"],
               "answers_sha256": V["answers_sha256"], "record_sha256": canon.sha256_file(run / "record.rl")}
        if not V["parity_ok"]:  # DR5: the rows on each side, and the .rl repro
            out["mismatch"] = V["mismatch"]
            out["mismatch_rows"] = pipeline.load_json(Path(V["mismatch"]["json"]))
        return out


def auto_approval_refused(run: Path) -> list[str]:
    """The widened ids that keep auto-on-pass from approving this run (empty: the policy may approve)."""
    f = run / "expect-widened.json"
    if not f.exists():
        return []
    return [w["id"] for w in json.loads(f.read_text(encoding="utf-8")) if w.get("blocks_auto_approval")]


def pull_timeout_reply(e: PullTimeout, run: Path) -> dict[str, Any]:
    """DR3: a slice that cannot be pulled is an INCOMPLETE answer, never a PASS and never a hang."""
    (run / "pull-timeout.json").write_text(json.dumps({"seconds": e.seconds, "terminated": e.terminated,
                                                       "message": str(e)}, indent=2) + "\n", encoding="utf-8")
    return {"verdict": "INCOMPLETE", "reasons": [str(e)], "answers": "not asked: no slice",
            "transport": "not checked: no slice", "questions": [], "push_gap": {"cannot_carry": 0, "of": 0, "rows": []},
            "changes": [], "changes_total": 0, "coverage": {"complete": False, "misses": ["pull-timeout"], "scope_add": []},
            "rehearsal_id": run.name, "record": None, "record_sha256": None, "nothing_written": True,
            "next": "narrow the write so its slice is small (anchor on keys), then rehearse again"}


def unreachable(e: Exception) -> dict[str, Any]:
    return {"error": f"neo4j unreachable ({type(e).__name__}: {e})", "nothing_written": True,
            "hint": "start Neo4j (docker compose up -d) or fix the credentials file the server was started with"}


def build(service: Service) -> Any:
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    app = MCPServer(name="dryrun", instructions=(
        "Rehearse a Neo4j write before it lands. Call rehearse(write) first: it pulls the write's slice with relate pull, "
        "runs the write in a Relate transaction on a copy, and answers PASS / HOLD / INCOMPLETE / REFUSED with the pinned "
        "answers it changes and the changes relate push cannot carry. Nothing reaches Neo4j until a PASS is approved and "
        "push(rehearsal_id) is called."))

    @app.tool(name="rehearse", annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True),
              description="Rehearse one Cypher write (or a ;-list) against a fresh pulled slice of the Neo4j graph. "
                          "params: query parameters. expect: ids of pinned questions the request means to change. "
                          "Never writes Neo4j.")
    def rehearse(write: str, params: dict[str, Any] | None = None, expect: list[str] | None = None) -> dict[str, Any]:
        return service.rehearse(write, params, expect)

    @app.tool(name="push", annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True,
                                                       openWorldHint=True),
              description="Push an approved PASS to Neo4j with relate push, then check parity of every pinned answer, "
                          "that exactly the rehearsed changes landed, and that a second push changes nothing.")
    def push_tool(rehearsal_id: str) -> dict[str, Any]:
        return service.push(rehearsal_id)

    @app.tool(name="verify", annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
              description="Re-ask the pinned questions on Neo4j and compare them with the rehearsal's record.")
    def verify(rehearsal_id: str) -> dict[str, Any]:
        return service.verify(rehearsal_id)

    return app


def main(env_file: Path, pinned_dir: Path, runs_dir: Path, approval: str = "human") -> None:
    import logging

    logging.getLogger("httpx").setLevel(logging.WARNING)  # stdout carries the protocol; keep stderr readable
    build(Service(env_file, pinned_dir.resolve(), runs_dir.resolve(), approval)).run("stdio")
