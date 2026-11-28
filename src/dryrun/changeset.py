"""Snapshots of a Relate store, the change set between two snapshots, and replay of any subset of it.

The change set is the diff S0 -> S1 of one store inside one rehearsal transaction, matched by element id (a byte copy and
a rollback keep element ids). Identity across engines is the merge key (label + key properties from the store's
uniqueness constraints), never an element id.

Path (a) replays a subset addressed by element id on the pre-state (used by the in-process trials and the reduction).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

Props = dict[str, Any]


def jdump(v: Any) -> str:
    """Canonical JSON for a value: sorted keys, no whitespace, non-JSON values as strings."""
    return json.dumps(v, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def qname(name: str) -> str:
    """A label, type or property name as a Cypher identifier (always backticked, backticks doubled)."""
    return "`" + name.replace("`", "``") + "`"


@dataclass(frozen=True)
class NodeRec:
    labels: tuple[str, ...]
    props: Props


@dataclass(frozen=True)
class RelRec:
    type: str
    start: str  # element id
    end: str
    props: Props


@dataclass
class Snapshot:
    nodes: dict[str, NodeRec]
    rels: dict[str, RelRec]

    def counts(self) -> tuple[int, int]:
        return len(self.nodes), len(self.rels)


def _uniqueness(conn: Any, entity: str) -> dict[str, tuple[str, ...]]:
    """label/type -> key properties from the store's uniqueness constraints. Rows are sorted, so a label with two
    uniqueness constraints always gets the same one (the first in sort order), whatever order the engine lists them in."""
    rows = sorted((tuple(r.get("labelsOrTypes") or []), tuple(r.get("properties") or []))
                  for r in conn.execute("SHOW CONSTRAINTS").fetchall()
                  if r.get("entityType") == entity and "UNIQUENESS" in str(r.get("type", "")))
    out: dict[str, tuple[str, ...]] = {}
    for labels, props in rows:
        for label in labels:
            out.setdefault(label, props)
    return out


def merge_keys(conn: Any) -> dict[str, tuple[str, ...]]:
    """label -> key properties, from the store's node uniqueness constraints (what relate push merges on)."""
    return _uniqueness(conn, "NODE")


def rel_merge_keys(conn: Any) -> dict[str, tuple[str, ...]]:
    """relationship type -> key properties, from relationship uniqueness constraints (push behaviour not measured)."""
    return _uniqueness(conn, "RELATIONSHIP")


def snapshot(conn: Any) -> Snapshot:
    nodes: dict[str, NodeRec] = {}
    for row in conn.execute("MATCH (n) RETURN n").fetchall():
        n = row["n"]
        nodes[n.element_id] = NodeRec(tuple(sorted(n.labels)), dict(n.properties))
    rels: dict[str, RelRec] = {}
    for row in conn.execute("MATCH ()-[r]->() RETURN r").fetchall():
        r = row["r"]
        rels[r.element_id] = RelRec(r.type, r.start_node_element_id, r.end_node_element_id, dict(r.properties))
    return Snapshot(nodes, rels)


def counts(conn: Any) -> tuple[int, int]:
    n = conn.execute("MATCH (n) RETURN count(n) AS c").fetchall()[0]["c"]
    r = conn.execute("MATCH ()-[r]->() RETURN count(r) AS c").fetchall()[0]["c"]
    return int(n), int(r)


class Keyer:
    """Merge-key identity of nodes: `Label{k=v,...}` for the first keyed label (sorted), else the full property map."""

    def __init__(self, keys: dict[str, tuple[str, ...]]):
        self.keys = keys

    def key_of(self, rec: NodeRec) -> str | None:
        for label in rec.labels:
            props = self.keys.get(label)
            if props and all(p in rec.props for p in props):
                return f"{label}{jdump({p: rec.props[p] for p in props})}"
        return None

    def ident(self, rec: NodeRec) -> str:
        return self.key_of(rec) or ("~" + jdump({"labels": list(rec.labels), "props": rec.props}))


def canonical(snap: Snapshot, keyer: Keyer) -> tuple[list[str], list[str]]:
    """Engine-independent form of a snapshot: sorted node lines and a sorted multiset of relationship lines."""
    ident = {eid: keyer.ident(rec) for eid, rec in snap.nodes.items()}
    nodes = sorted(jdump([ident[eid], list(rec.labels), rec.props]) for eid, rec in snap.nodes.items())
    rels = sorted(jdump([r.type, ident[r.start], ident[r.end], r.props]) for r in snap.rels.values())
    return nodes, rels


@dataclass
class Change:
    # NodeCreate NodeDelete PropSet PropRemove KeyChange LabelAdd LabelRemove RelCreate RelDelete RelPropSet RelPropRemove
    kind: str
    eid: str  # element id of the node or relationship (S1 id for creates, S0 id otherwise)
    key: str  # merge-key identity for nodes; "TYPE(a)->(b)" for relationships
    prop: str | None = None
    old: Any = None
    new: Any = None
    label: str | None = None
    rtype: str | None = None
    start: str | None = None  # element ids of relationship endpoints
    end: str | None = None
    labels: tuple[str, ...] = ()
    props: Props = field(default_factory=dict)

    def describe(self) -> str:
        if self.kind in ("PropSet", "KeyChange", "RelPropSet"):
            a, b = clip_pair(self.old, self.new)
            return f"{self.kind} {self.key}.{self.prop}: {a} -> {b}"
        if self.kind in ("PropRemove", "RelPropRemove"):
            return f"{self.kind} {self.key}.{self.prop} (was {jdump(self.old)})"
        if self.kind in ("LabelAdd", "LabelRemove"):
            return f"{self.kind} {self.key} :{self.label}"
        return f"{self.kind} {self.key}"

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": self.kind, "key": self.key}
        for f_ in ("prop", "old", "new", "label", "rtype"):
            v = getattr(self, f_)
            if v is not None:
                d[f_] = v
        if self.kind in ("NodeCreate", "NodeDelete"):
            d["labels"], d["props"] = list(self.labels), self.props
        if self.kind in ("RelCreate", "RelDelete"):
            d["props"] = self.props
        return d


def diff(s0: Snapshot, s1: Snapshot, keyer: Keyer) -> list[Change]:
    out: list[Change] = []
    ident0 = {e: keyer.ident(r) for e, r in s0.nodes.items()}
    ident1 = {e: keyer.ident(r) for e, r in s1.nodes.items()}
    ident = {**ident0, **ident1}

    for eid, rec in s1.nodes.items():
        if eid not in s0.nodes:
            out.append(Change("NodeCreate", eid, ident1[eid], labels=rec.labels, props=rec.props))
    for eid, rec in s0.nodes.items():
        if eid not in s1.nodes:
            out.append(Change("NodeDelete", eid, ident0[eid], labels=rec.labels, props=rec.props))
            continue
        new = s1.nodes[eid]
        keyprops = {p for label in rec.labels for p in keyer.keys.get(label, ())}
        for p in sorted(set(rec.props) | set(new.props)):
            a, b = rec.props.get(p, _MISSING), new.props.get(p, _MISSING)
            if (a is _MISSING) == (b is _MISSING) and jdump(a) == jdump(b):  # 1, 1.0 and true differ
                continue
            if b is _MISSING:
                out.append(Change("PropRemove", eid, ident0[eid], prop=p, old=a))
            elif p in keyprops:
                out.append(Change("KeyChange", eid, ident0[eid], prop=p, old=None if a is _MISSING else a, new=b))
            else:
                out.append(Change("PropSet", eid, ident0[eid], prop=p, old=None if a is _MISSING else a, new=b))
        for label in sorted(set(new.labels) - set(rec.labels)):
            out.append(Change("LabelAdd", eid, ident0[eid], label=label))
        for label in sorted(set(rec.labels) - set(new.labels)):
            out.append(Change("LabelRemove", eid, ident0[eid], label=label))

    def rkey(r: RelRec) -> str:
        return f"{r.type}({ident[r.start]})->({ident[r.end]})"

    for eid, r in s1.rels.items():
        if eid not in s0.rels:
            out.append(Change("RelCreate", eid, rkey(r), rtype=r.type, start=r.start, end=r.end, props=r.props))
    for eid, r in s0.rels.items():
        if eid not in s1.rels:
            out.append(Change("RelDelete", eid, rkey(r), rtype=r.type, start=r.start, end=r.end, props=r.props))
            continue
        new_r = s1.rels[eid]
        for p in sorted(set(r.props) | set(new_r.props)):
            a, b = r.props.get(p, _MISSING), new_r.props.get(p, _MISSING)
            if (a is _MISSING) == (b is _MISSING) and jdump(a) == jdump(b):  # 1, 1.0 and true differ
                continue
            if b is _MISSING:
                out.append(Change("RelPropRemove", eid, rkey(r), prop=p, old=a, rtype=r.type, start=r.start, end=r.end))
            else:
                out.append(Change("RelPropSet", eid, rkey(r), prop=p, old=None if a is _MISSING else a, new=b,
                                  rtype=r.type, start=r.start, end=r.end))  # endpoints: push gap, scope, replay (b)
    # content breaks ties (parallel relationships, identical unkeyed creates): the order never depends on engine row order
    out.sort(key=lambda c: (_ORDER[c.kind], c.key, c.prop or "", c.label or "", jdump(c.props or None), jdump(c.new),
                            jdump(c.old)))
    return out


def clip_pair(old: Any, new: Any, width: int = 36) -> tuple[str, str]:
    """Two values for one screen line: long strings are cut to a window around their first difference."""
    a, b = jdump(old), jdump(new)
    if len(a) <= 2 * width and len(b) <= 2 * width:
        return a, b
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    lo = max(0, i - width)

    def win(t: str) -> str:
        hi = min(len(t), i + width)
        return ("…" if lo > 0 else "") + t[lo:hi] + ("…" if hi < len(t) else "")

    return win(a), win(b)


class _Missing:
    def __repr__(self) -> str:
        return "<missing>"


_MISSING: Any = _Missing()
_ORDER = {k: i for i, k in enumerate(
    ["NodeCreate", "KeyChange", "PropSet", "PropRemove", "LabelAdd", "LabelRemove", "RelCreate", "RelPropSet",
     "RelPropRemove", "RelDelete", "NodeDelete"])}

COUNTER_OF = {
    "NodeCreate": "nodes_created", "NodeDelete": "nodes_deleted",
    "RelCreate": "relationships_created", "RelDelete": "relationships_deleted",
    "LabelAdd": "labels_added", "LabelRemove": "labels_removed",
}


def kind_counts(changes: Iterable[Change]) -> dict[str, int]:
    return dict(Counter(c.kind for c in changes))


def closure_a(subset: Iterable[int], changes: Sequence[Change]) -> list[int]:
    """Structural dependencies only: RelCreate -> the NodeCreate of a new endpoint; NodeDelete -> its RelDeletes."""
    created = {c.eid: i for i, c in enumerate(changes) if c.kind == "NodeCreate"}
    rel_dels: dict[str, list[int]] = {}
    for i, c in enumerate(changes):
        if c.kind == "RelDelete":
            for end in (c.start, c.end):
                if end is not None:
                    rel_dels.setdefault(end, []).append(i)
    out = set(subset)
    stack = list(out)
    while stack:
        i = stack.pop()
        c = changes[i]
        deps: list[int] = []
        if c.kind == "RelCreate":
            deps = [created[e] for e in (c.start, c.end) if e in created]
        elif c.kind == "NodeDelete":
            deps = rel_dels.get(c.eid, [])
        for d in deps:
            if d not in out:
                out.add(d)
                stack.append(d)
    return sorted(out)


def apply_a(conn: Any, changes: Sequence[Change], subset: Iterable[int]) -> None:
    """Replay a (closed) subset by element id on the pre-state, inside the caller's open transaction."""
    idx = sorted(subset, key=lambda i: (_ORDER[changes[i].kind], i))
    idmap: dict[str, str] = {}
    for i in idx:
        c = changes[i]
        k = c.kind
        if k == "NodeCreate":
            labels = ":".join(qname(lb) for lb in c.labels)
            head = f"CREATE (n:{labels})" if labels else "CREATE (n)"
            row = conn.execute(f"{head} SET n = $p RETURN elementId(n) AS e", {"p": c.props}).fetchall()
            idmap[c.eid] = row[0]["e"]
        elif k in ("PropSet", "KeyChange"):
            conn.execute(f"MATCH (n) WHERE elementId(n) = $e SET n.{qname(c.prop or '')} = $v", {"e": c.eid, "v": c.new})
        elif k == "PropRemove":
            conn.execute(f"MATCH (n) WHERE elementId(n) = $e REMOVE n.{qname(c.prop or '')}", {"e": c.eid})
        elif k == "LabelAdd":
            conn.execute(f"MATCH (n) WHERE elementId(n) = $e SET n:{qname(c.label or '')}", {"e": c.eid})
        elif k == "LabelRemove":
            conn.execute(f"MATCH (n) WHERE elementId(n) = $e REMOVE n:{qname(c.label or '')}", {"e": c.eid})
        elif k == "RelCreate":
            a = idmap.get(c.start or "", c.start)
            b = idmap.get(c.end or "", c.end)
            conn.execute(
                f"MATCH (a) WHERE elementId(a) = $a MATCH (b) WHERE elementId(b) = $b "
                f"CREATE (a)-[r:{qname(c.rtype or '')}]->(b) SET r = $p",
                {"a": a, "b": b, "p": c.props},
            )
        elif k == "RelPropSet":
            conn.execute(f"MATCH ()-[r]->() WHERE elementId(r) = $e SET r.{qname(c.prop or '')} = $v",
                         {"e": c.eid, "v": c.new})
        elif k == "RelPropRemove":
            conn.execute(f"MATCH ()-[r]->() WHERE elementId(r) = $e REMOVE r.{qname(c.prop or '')}", {"e": c.eid})
        elif k == "RelDelete":
            conn.execute("MATCH ()-[r]->() WHERE elementId(r) = $e DELETE r", {"e": c.eid})
        elif k == "NodeDelete":
            conn.execute("MATCH (n) WHERE elementId(n) = $e DELETE n", {"e": c.eid})
        else:  # pragma: no cover - every kind is handled above
            raise ValueError(k)
