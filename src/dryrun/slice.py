"""Slice selection and `relate pull` (architecture §3): question scopes ∪ the write's footprint, one pull into a fresh `.rl`.

The slice's node and relationship counts are checked against Neo4j's distinct elements for the same statements; a slice
over `--max-slice` relationships or 50 MB is INCOMPLETE "slice too large", never truncated.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dryrun import cypher
from dryrun.changeset import counts
from dryrun.neo4j_http import read_env
from dryrun.pinned import Question
from dryrun.tools import relate_cli

MAX_SLICE_RELS = 200_000
MAX_SLICE_BYTES = 50 * 1024 * 1024


def _pull_timeout() -> float:
    """DRYRUN_PULL_TIMEOUT in seconds (default 120; the demo's pulls take under 1 s). A bad value falls back to 120."""
    try:
        v = float(os.environ.get("DRYRUN_PULL_TIMEOUT", "120"))
        return v if v > 0 else 120.0
    except ValueError:
        return 120.0


PULL_TIMEOUT = _pull_timeout()  # the value at import, for reference; pull() reads the variable again on every call


class PullTimeout(RuntimeError):
    """`relate pull` did not finish within the budget: the scope is too wide to rehearse (DR3: INCOMPLETE, not PASS)."""

    def __init__(self, seconds: float, terminated: list[str], stop_error: str = ""):
        self.seconds, self.terminated = seconds, terminated
        stopped = (f"Its {len(terminated)} queries were stopped on Neo4j." if terminated else
                   f"WARNING: stopping its queries on Neo4j failed ({stop_error}); check SHOW TRANSACTIONS, "
                   "they may still be running."
                   if stop_error else
                   "WARNING: no matching query was found on Neo4j to stop; check SHOW TRANSACTIONS, it may still be running.")
        super().__init__(f"relate pull did not finish within {seconds:g} s, so nothing was rehearsed and nothing was "
                         f"written. {stopped} A variable-length scope from many nodes can enumerate far more paths than the "
                         "graph has relationships: anchor the write on keys, or raise DRYRUN_PULL_TIMEOUT.")


def tag(nonce: str) -> str:
    """The comment each scope statement carries to Neo4j, so a timed-out pull stops its own queries and no one else's."""
    return f"/* dryrun-pull {nonce} */ "


def terminate_scope_queries(db: Any, statements: list[str], user: str, database: str, nonce: str = "") -> list[str]:
    """Stop the abandoned pull's queries on Neo4j: killing the client leaves them running on the server.

    Only transactions of the pull's own user, on its database, whose text carries this pull's tag (another session
    pulling the same pinned scope carries a different one). If no transaction carries the tag (a Relate version that
    stopped sending comments), it falls back to transactions whose text contains a whole scope statement.
    """
    stmts = [st.strip() for st in statements if st.strip()]
    rows = db.query("SHOW TRANSACTIONS YIELD transactionId, currentQuery, username, database "
                    "WHERE username = $u AND database = $d RETURN transactionId, currentQuery", {"u": user, "d": database}).values
    ids = [tid for tid, q in rows if q and nonce and tag(nonce) in q]
    if not ids:
        ids = [tid for tid, q in rows if q and any(st in q for st in stmts)]
    if ids:
        db.query("TERMINATE TRANSACTIONS $ids", {"ids": ids})
    return ids


@dataclass
class PullResult:
    statements: list[str]
    seconds: float
    stdout: str
    slice_nodes: int
    slice_rels: int
    neo4j_nodes: int
    neo4j_rels: int
    bytes: int
    too_large: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def counts_match(self) -> bool:
        return (self.slice_nodes, self.slice_rels) == (self.neo4j_nodes, self.neo4j_rels)

    def to_json(self) -> dict[str, Any]:
        return {"statements": self.statements, "seconds": round(self.seconds, 3), "stdout": self.stdout,
                "slice": {"nodes": self.slice_nodes, "rels": self.slice_rels},
                "neo4j_same_statements": {"nodes": self.neo4j_nodes, "rels": self.neo4j_rels},
                "counts_match": self.counts_match, "bytes": self.bytes, "too_large": self.too_large, "notes": self.notes}


def select(questions: list[Question], fp: cypher.Footprint, scope_add: list[str] | None = None) -> list[str]:
    """The pull statement list: every question's scope, then the write footprint, then any `--scope-add`; de-duplicated."""
    stmts: list[str] = []
    for q in questions:
        stmts += q.scopes()
    stmts += cypher.pull_statements(fp)
    stmts += scope_add or []
    seen, out = set(), []
    for s in stmts:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def element_ids(values: Any, nodes: set[str], rels: set[str]) -> None:
    """Collect element ids from Query API JSON values (nodes, relationships, paths as alternating lists)."""
    if isinstance(values, dict):
        if "elementId" in values:
            (rels if "type" in values and "startNodeElementId" in values else nodes).add(values["elementId"])
            return
        for v in values.values():
            element_ids(v, nodes, rels)
    elif isinstance(values, list):
        for v in values:
            element_ids(v, nodes, rels)


def neo4j_distinct(db: Any, statements: list[str]) -> tuple[int, int]:
    nodes: set[str] = set()
    rels: set[str] = set()
    for s in statements:
        element_ids(db.query(s).values, nodes, rels)
    return len(nodes), len(rels)


def relate_distinct(conn: Any, statement: str) -> tuple[int, int]:
    nodes: set[str] = set()
    rels: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            if "element_id" in v:
                (rels if "type" in v else nodes).add(v["element_id"])
                return
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for r in conn.execute(statement).fetchall():
        walk(r.to_dict())
    return len(nodes), len(rels)


def pull(env_file: Path, statements: list[str], out: Path, db: Any, max_slice: int = MAX_SLICE_RELS,
         timeout: float | None = None) -> PullResult:
    """`relate pull` into a fresh `.rl` (refused if it exists: pull writes into an empty database only)."""
    import relate

    if out.exists():
        raise FileExistsError(f"{out} exists: a pull writes into a fresh store")
    out.parent.mkdir(parents=True, exist_ok=True)
    qfile = out.with_suffix(".scope.cypher")
    nonce = secrets.token_hex(6)  # the file holds exactly what was sent, tag included
    qfile.write_text(";\n".join(tag(nonce) + st.strip() for st in statements) + "\n", encoding="utf-8")
    t0 = time.perf_counter()
    budget = _pull_timeout() if timeout is None else timeout
    try:
        p = relate_cli("pull", "--from", str(env_file), "--query", str(qfile), "--database", str(out), timeout=budget)
    except subprocess.TimeoutExpired:
        ids: list[str] = []
        err = ""
        try:
            env = read_env(env_file)
            ids = terminate_scope_queries(db, statements, env.get("NEO4J_USERNAME", "neo4j"),
                                          env.get("NEO4J_DATABASE", "neo4j"), nonce)
        except Exception as e:  # Neo4j may be the reason the pull hung: still answer INCOMPLETE, say what was not stopped
            err = f"{type(e).__name__}: {str(e)[:200]}"
        finally:
            for f in out.parent.glob(out.name + "*"):  # the partial store and its sidecars
                if f.is_file():
                    f.unlink(missing_ok=True)
        raise PullTimeout(budget, ids, err) from None
    secs = time.perf_counter() - t0
    if p.returncode != 0:
        raise RuntimeError(f"relate pull exited {p.returncode}: {p.stderr.strip()[:800]}")
    ro = relate.connect(database=str(out), read_only=True)
    try:
        n, r = counts(ro)
    finally:
        ro.close()
    nn, nr = neo4j_distinct(db, statements)
    size = out.stat().st_size
    res = PullResult(statements, secs, p.stdout.strip(), n, r, nn, nr, size)
    if r > max_slice or size > MAX_SLICE_BYTES:
        res.too_large = True
        res.notes.append(f"slice too large: {r} relationships (cap {max_slice}), {size} bytes (cap {MAX_SLICE_BYTES})")
    return res
