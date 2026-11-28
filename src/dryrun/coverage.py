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
            if a != b:  # fewer: the slice misses elements; more: a negated pattern matches where the slice lacks data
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
        if a != b:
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


def _key(rec_labels: tuple[str, ...], props: dict[str, Any], keyer: Keyer) -> tuple[str, tuple[str, ...], Any] | None:
    """(label, key properties, key value) — a single-property key's value, or a tuple for a composite key."""
    for lb in rec_labels:
        ks = keyer.keys.get(lb)
        if ks and all(k in props for k in ks):
            return lb, tuple(ks), props[ks[0]] if len(ks) == 1 else tuple(props[k] for k in ks)
    return None


def degrees(conn: Any, db: Any, fp: cypher.Footprint, changes: list[Change], s0: Snapshot, keyer: Keyer,
            cov: Coverage) -> None:
    """Clause (2): relationship counts per checked node and type set, slice vs Neo4j."""
    typed = None if fp.untyped else sorted(fp.types)
    # (label, key properties) -> {key value: types or None(all)}
    want: dict[tuple[str, tuple[str, ...]], dict[Any, list[str] | None]] = {}

    def add(eid: str, all_types: bool) -> None:
        rec = s0.nodes.get(eid)
        if rec is None:
            return  # created by the write: not in Neo4j
        k = _key(rec.labels, rec.props, keyer)
        if not all_types and typed is not None and not typed:
            return  # the write names no relationship type: nothing to compare for this node
        if k is None:  # no merge key: the same node cannot be addressed on Neo4j, so its degree cannot be compared
            cov.miss("unkeyed-node", labels=list(rec.labels),
                     hint="add a uniqueness constraint for this label (relate push merges on it too)")
            return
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
    for (lb, kps), slot in sorted(want.items()):
        groups: dict[tuple[str, ...] | None, list[Any]] = {}
        for v, ts in slot.items():
            groups.setdefault(tuple(ts) if ts is not None else None, []).append(v)
        one = len(kps) == 1
        where = f"n.`{kps[0]}` = k" if one else " AND ".join(f"n.`{p}` = k[{i}]" for i, p in enumerate(kps))
        for gts, vals in groups.items():
            pat = "-[r]-" if gts is None else "-[r:" + "|".join(f"`{t}`" for t in gts) + "]-"
            q = (f"UNWIND $ks AS k MATCH (n:`{lb}`) WHERE {where} OPTIONAL MATCH (n){pat}() "
                 f"RETURN k AS k, count(r) AS c")
            ks = vals if one else [list(v) for v in vals]
            norm = (lambda x: x) if one else (lambda x: tuple(x))
            a = {norm(row["k"]): int(row["c"]) for row in conn.execute(q, {"ks": ks}).fetchall()}
            b = {norm(k): int(c) for k, c in db.query(q, {"ks": ks}).values}
            for v in vals:
                checked += 1
                if a.get(v, 0) != b.get(v, 0):
                    key = dict(zip(kps, (v,) if one else v, strict=True))
                    cov.miss("degree", label=lb, key=key, types=list(gts) if gts else "all", slice=a.get(v, 0),
                             neo4j=b.get(v, 0))
                    props = ", ".join(f"`{p}`: {cypher.literal(x)}" for p, x in key.items())
                    cov.scope_add.append(f"MATCH p = (n:`{lb}` {{{props}}}){pat}() RETURN p")
    cov.checked["degree_nodes"] = checked
