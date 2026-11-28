"""The INCOMPLETE rule (DR3): does the pulled slice hold everything the write and the pinned questions read?

INCOMPLETE, never PASS, when (1) a pinned answer on the slice differs from Neo4j before the write; (2) a node the write can
expand from (anchors and nodes closer to them than the pattern length) or a node the change set names has, for a type the
write names (every type for an untyped pattern, and for a node the write deletes or re-keys), fewer relationships in the
slice than in Neo4j; (3) a label bound without a key literal, or reached by an unbounded pattern, has fewer nodes in the
slice; (4) a key-literal anchor binds a different number of nodes; (5) a question's scope returns fewer elements on the slice.
All checks run on the read-only slice (pre-write) and on Neo4j through the Query API.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from dryrun import cypher
from dryrun.changeset import Change, Keyer, Snapshot
from dryrun.pinned import Question
from dryrun.slice import neo4j_distinct, relate_distinct


@dataclass
class Coverage:
    complete: bool = True
    misses: list[dict[str, Any]] = field(default_factory=list)
    checked: dict[str, int] = field(default_factory=dict)
    scope_add: list[str] = field(default_factory=list)

    def miss(self, clause: str, **detail: Any) -> None:
        self.complete = False
        self.misses.append({"clause": clause, **detail})

    def to_json(self) -> dict[str, Any]:
        return {"complete": self.complete, "misses": self.misses, "checked": self.checked, "scope_add": self.scope_add}


def precheck(slice_answers: dict[str, list[str]], neo4j_answers: dict[str, list[str]], cov: Coverage) -> None:
    for qid, a in slice_answers.items():
        if a != neo4j_answers.get(qid):
            cov.miss("answer-differs", question=qid, slice_rows=len(a), neo4j_rows=len(neo4j_answers.get(qid, [])))
    cov.checked["questions"] = len(slice_answers)


def scope_counts(conn: Any, db: Any, questions: list[Question], cov: Coverage) -> None:
    n = 0
    for q in questions:
        for s in q.scopes():
            n += 1
            a, b = relate_distinct(conn, s), neo4j_distinct(db, [s])
            if a[0] < b[0] or a[1] < b[1]:
                cov.miss("scope-count", question=q.id, statement=s, slice=list(a), neo4j=list(b))
                cov.scope_add.append(s)
    cov.checked["scope_statements"] = n


def anchors_and_labels(conn: Any, db: Any, fp: cypher.Footprint, cov: Coverage) -> None:
    for u in fp.unplaced:  # the slice cannot be chosen for a pattern no label places: never claim it is complete
        cov.miss("unplaced-pattern", detail=u, hint="name a label on the node (or a keyed anchor) so the slice can hold it")
    labels_whole = {a.label for a in fp.anchors if a.key is None}
    if fp.unbounded:
        labels_whole |= fp.labels
    for lb in sorted(labels_whole):
        q = f"MATCH (n:`{lb}`) RETURN count(n) AS c"
        a = int(conn.execute(q).fetchall()[0]["c"])
        b = int(db.query(q).scalar())
        if a < b:
            cov.miss("label-count", label=lb, slice=a, neo4j=b)
            cov.scope_add.append(f"MATCH (n:`{lb}`) RETURN n")
    for an in fp.anchors:
        if an.key is None:
            continue
        where = " AND ".join(f"n.`{k}` = {cypher.literal(v)}" for k, v in an.key.items())
        q = f"MATCH (n:`{an.label}`) WHERE {where} RETURN count(n) AS c"
        a = int(conn.execute(q).fetchall()[0]["c"])
        b = int(db.query(q).scalar())
        if a != b:
            cov.miss("anchor-count", label=an.label, key=an.key, slice=a, neo4j=b)
            cov.scope_add.append(f"MATCH (n:`{an.label}`) WHERE {where} RETURN n")
    cov.checked["whole_labels"] = len(labels_whole)
    cov.checked["keyed_anchors"] = sum(1 for a in fp.anchors if a.key is not None)


def _key(rec_labels: tuple[str, ...], props: dict[str, Any], keyer: Keyer) -> tuple[str, str, Any] | None:
    for lb in rec_labels:
        ks = keyer.keys.get(lb)
        if ks and len(ks) == 1 and ks[0] in props:
            return lb, ks[0], props[ks[0]]
    return None


def degrees(conn: Any, db: Any, fp: cypher.Footprint, changes: list[Change], s0: Snapshot, keyer: Keyer,
            cov: Coverage) -> None:
    """Clause (2): relationship counts per checked node and type set, slice vs Neo4j."""
    typed = None if fp.untyped else sorted(fp.types)
    # (label, keyprop) -> {key value: types or None(all)}
    want: dict[tuple[str, str], dict[Any, list[str] | None]] = {}

    def add(eid: str, all_types: bool) -> None:
        rec = s0.nodes.get(eid)
        if rec is None:
            return  # created by the write: not in Neo4j
        k = _key(rec.labels, rec.props, keyer)
        if k is None:
            cov.checked["unkeyed_skipped"] = cov.checked.get("unkeyed_skipped", 0) + 1
            return
        if not all_types and typed is not None and not typed:
            return  # the write names no relationship type: nothing to compare for this node
        slot = want.setdefault((k[0], k[1]), {})
        if all_types or typed is None:
            slot[k[2]] = None
        elif k[2] not in slot:
            slot[k[2]] = typed

    # anchors and nodes closer to them than the pattern length (in the slice)
    if fp.length > 0 and (fp.types or fp.untyped):
        rel = "" if fp.untyped else ":" + "|".join(f"`{t}`" for t in sorted(fp.types))
        hop = f"-[{rel}*0..{fp.length - 1}]-" if fp.length > 1 else ""
        for an in fp.anchors:
            where = ""
            if an.key:
                where = " WHERE " + " AND ".join(f"a.`{k}` = {cypher.literal(v)}" for k, v in an.key.items())
            q = (f"MATCH (a:`{an.label}`){hop}(n){where} RETURN DISTINCT elementId(n) AS e" if hop
                 else f"MATCH (a:`{an.label}`){where} RETURN elementId(a) AS e")
            for row in conn.execute(q).fetchall():
                add(row["e"], False)
    for c in changes:
        heavy = c.kind in ("NodeDelete", "KeyChange")
        if c.kind in ("RelCreate", "RelDelete", "RelPropSet", "RelPropRemove"):
            add(c.start or "", False)
            add(c.end or "", False)
        else:
            add(c.eid, heavy)
    checked = 0
    for (lb, kp), slot in sorted(want.items()):
        groups: dict[tuple[str, ...] | None, list[Any]] = {}
        for v, ts in slot.items():
            groups.setdefault(tuple(ts) if ts is not None else None, []).append(v)
        for ts, vals in groups.items():
            pat = "-[r]-" if ts is None else "-[r:" + "|".join(f"`{t}`" for t in ts) + "]-"
            q = (f"UNWIND $ks AS k MATCH (n:`{lb}`) WHERE n.`{kp}` = k OPTIONAL MATCH (n){pat}() "
                 f"RETURN k AS k, count(r) AS c")
            a = {row["k"]: int(row["c"]) for row in conn.execute(q, {"ks": vals}).fetchall()}
            b = {k: int(c) for k, c in db.query(q, {"ks": vals}).values}
            for v in vals:
                checked += 1
                if a.get(v, 0) < b.get(v, 0):
                    cov.miss("degree", label=lb, key={kp: v}, types=list(ts) if ts else "all", slice=a.get(v, 0),
                             neo4j=b.get(v, 0))
                    cov.scope_add.append(f"MATCH p = (n:`{lb}` {{`{kp}`: {cypher.literal(v)}}}){pat}() RETURN p")
    cov.checked["degree_nodes"] = checked
