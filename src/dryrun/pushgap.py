"""The push-gap classifier (DR1): can `relate push` carry each change of a rehearsal?

Rules follow the push reference (docs/reference/cli/push, relate 1.4.0) under the flags Dry run uses:
`--query <scope> --rel-mode keyed --nodes-update add --rels-update add --unkeyed-labels skip`. Measured live against
Neo4j: keyed PropSet, unkeyed-type RelCreate, NodeDelete/RelDelete (not propagated) and parallel collapse by
bench/spike.py (evidence/spike-2026-11-28.md); keyed NodeCreate, LabelAdd and RelPropSet (carried), PropRemove (not
carried), KeyChange (a second node, the old one stays), a create missing its merge-key value (the push aborts, exit 1)
and RelDelete by bench/pushgap_matrix.py (evidence/pushgap-matrix-2026-11-28.json). Not measured, and so never treated as
carried: LabelRemove, RelPropRemove, relationship-key types, unkeyed labels (the data has none).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from dryrun.changeset import Change, Keyer, Snapshot


@dataclass
class Verdict:
    change: Change
    carried: bool
    reason: str


def classify(changes: Sequence[Change], s0: Snapshot, s1: Snapshot, keyer: Keyer,
             rel_keys: dict[str, tuple[str, ...]] | None = None) -> list[Verdict]:
    rel_keys = rel_keys or {}
    out: list[Verdict] = []

    def keyed(eid: str | None) -> bool:  # a single-property merge key: the push scope is built on one key property
        rec = s1.nodes.get(eid or "") or s0.nodes.get(eid or "")
        if rec is None or keyer.key_of(rec) is None:
            return False
        return all(len(keyer.keys[lb]) == 1 for lb in rec.labels if lb in keyer.keys)

    # (type, start, end) -> number of relationships in S1, to spot parallel relationships (keyed mode collapses them)
    par: dict[tuple[str, str, str], int] = {}
    for r in s1.rels.values():
        trio = (r.type, r.start, r.end)
        par[trio] = par.get(trio, 0) + 1

    for c in changes:
        k = c.kind
        if k == "NodeCreate":
            ok = keyed(c.eid)
            rec = s1.nodes.get(c.eid)
            keyed_label = rec is not None and any(lb in keyer.keys for lb in rec.labels)
            out.append(Verdict(c, ok, "MERGE on the label's merge key" if ok else
                               ("lacks a value for its label's merge key: the push aborts mid-batch" if keyed_label
                                else "label has no merge key: skipped")))
        elif k in ("NodeDelete", "RelDelete"):
            out.append(Verdict(c, False, "push never deletes on the remote"))
        elif k == "KeyChange":
            out.append(Verdict(c, False, "merge-key property changed: push MERGEs a second node and the old one stays"))
        elif k == "LabelAdd" and c.label in keyer.keys and not all(
                p in (s1.nodes[c.eid].props if c.eid in s1.nodes else {}) for p in keyer.keys[c.label]):
            out.append(Verdict(c, False, "the added label has a merge key the node has no value for: the push aborts "
                                         "mid-batch"))
        elif k in ("PropSet", "LabelAdd"):
            ok = keyed(c.eid)
            out.append(Verdict(c, ok, "SET n += props on the keyed node" if ok else "node has no merge key: skipped"))
        elif k == "PropRemove":
            out.append(Verdict(c, False, "--nodes-update add keeps remote-only properties"))
        elif k == "LabelRemove":
            out.append(Verdict(c, False, "push generates no REMOVE of a label"))
        elif k in ("RelCreate", "RelPropSet"):
            if not (keyed(c.start) and keyed(c.end)):
                out.append(Verdict(c, False, "an endpoint has no merge key: not written"))
                continue
            rk = rel_keys.get(c.rtype or "")
            if rk:
                rel = s1.rels.get(c.eid)
                ok = rel is not None and all(p in rel.props for p in rk)
                out.append(Verdict(c, False, "relationship-key type: push behaviour not measured, so not treated as carried"
                                   if ok else "relationship key missing: the push aborts"))
                continue
            rel = s1.rels.get(c.eid)
            n = par.get((rel.type, rel.start, rel.end), 0) if rel else 0
            if n > 1:
                out.append(Verdict(c, False, f"{n} parallel {c.rtype} between the same nodes collapse into one on the remote, "
                                              "with every copy's properties merged onto it (SET r += row.props)"))
            else:
                out.append(Verdict(c, True, "keyed mode without a key: the one relationship of its type between the "
                                            "two nodes"))
        elif k == "RelPropRemove":
            out.append(Verdict(c, False, "--rels-update add keeps remote-only properties"))
        else:  # pragma: no cover
            out.append(Verdict(c, False, f"unknown change kind {k}"))
    return out


def summary(verdicts: Sequence[Verdict]) -> str:
    n = sum(not v.carried for v in verdicts)
    return f"push cannot apply {n} of {len(verdicts)} changes" if n else f"push can apply all {len(verdicts)} changes"
