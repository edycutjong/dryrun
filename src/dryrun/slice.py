"""Slice selection and `relate pull` (architecture §3): question scopes ∪ the write's footprint, one pull into a fresh `.rl`.

The slice's node and relationship counts are checked against Neo4j's distinct elements for the same statements; a slice
over `--max-slice` relationships or 50 MB is INCOMPLETE "slice too large", never truncated.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dryrun import cypher
from dryrun.changeset import counts
from dryrun.pinned import Question
from dryrun.tools import relate_cli

MAX_SLICE_RELS = 200_000
MAX_SLICE_BYTES = 50 * 1024 * 1024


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


def pull(env_file: Path, statements: list[str], out: Path, db: Any, max_slice: int = MAX_SLICE_RELS) -> PullResult:
    """`relate pull` into a fresh `.rl` (refused if it exists: pull writes into an empty database only)."""
    import relate

    if out.exists():
        raise FileExistsError(f"{out} exists: a pull writes into a fresh store")
    out.parent.mkdir(parents=True, exist_ok=True)
    qfile = out.with_suffix(".scope.cypher")
    qfile.write_text(";\n".join(statements) + "\n", encoding="utf-8")
    t0 = time.perf_counter()
    p = relate_cli("pull", "--from", str(env_file), "--query", str(qfile), "--database", str(out))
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
