"""Dry run's MCP server (stdio): `rehearse`, `push`, `verify`.

It sits beside `relate serve --mcp stdio --read-only` (the agent's read tools on a pulled store). There is no raw write
tool: an agent's write reaches Neo4j only as rehearse → PASS → an approval bound to the record → push. Approval policy
`human` (default): a person runs `dryrun approve <run>`. Policy `auto-on-pass` exists only for the measured agent trials
and is written into every approval it makes.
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


def _diff_rows(before: list[str], after: list[str], limit: int = 20) -> dict[str, Any]:
    b, a = Counter(before), Counter(after)
    added, removed = sorted((a - b).elements()), sorted((b - a).elements())
    return {"rows_before": len(before), "rows_after": len(after), "added": added[:limit], "removed": removed[:limit],
            "truncated": len(added) > limit or len(removed) > limit}


def rehearse_reply(out: dict[str, Any], run: Path, approval: str = "human") -> dict[str, Any]:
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
    return {"verdict": V["verdict"], "reasons": V["reasons"], "answers": V["answers_line"], "transport": V["transport_line"],
            "questions": qs,
            "push_gap": {"cannot_carry": len(gap), "of": len(ch),
                         "rows": [{"seq": s, "change": ch[s]["describe"], "why": ch[s]["push_reason"]} for s in gap[:25]]},
            "changes": [{"seq": c["seq"], "change": c["describe"], "pushable": c["pushable"]} for c in ch[:60]],
            "changes_total": len(ch), "coverage": {k: out["coverage"][k] for k in ("complete", "misses", "scope_add")}
            if out.get("coverage") else None, "rehearsal_id": run.name, "record": str(run / "record.rl"),
            "record_sha256": out.get("record_sha256"),
            "next": (("call push(rehearsal_id): this server's approval policy auto-on-pass approves a PASS, and says so in "
                      "the approval it writes") if approval == "auto-on-pass" else
                     ("ask a person to run: dryrun approve " + str(run) + " ; then call push")) if V["verdict"] == "PASS"
            else "revise the write and rehearse again (nothing was written to Neo4j)"}


class Service:
    """The tool bodies, separate from the MCP wiring so tests can call them directly."""

    def __init__(self, env_file: Path, pinned_dir: Path, runs_dir: Path, approval: str = "human"):
        self.env_file, self.pinned_dir, self.runs_dir, self.approval = env_file, pinned_dir, runs_dir, approval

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
        return rehearse_reply(out, run, self.approval)

    def _run(self, rehearsal_id: str) -> Path:
        run = (self.runs_dir / rehearsal_id).resolve()
        if run.parent != self.runs_dir.resolve() or not (run / "rehearsal.json").exists():
            raise ValueError(f"unknown rehearsal_id {rehearsal_id!r}")
        return run

    def push(self, rehearsal_id: str) -> dict[str, Any]:
        run = self._run(rehearsal_id)
        reh = pipeline.load_json(run / "rehearsal.json")
        if not (run / "approval.json").exists() and self.approval == "auto-on-pass" and reh["verdict"]["verdict"] == "PASS":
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
