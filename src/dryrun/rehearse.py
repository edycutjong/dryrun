"""The rehearsal: classify the write, run it in one Relate transaction on a scratch copy of the slice, diff, roll back.

Order: classify (DR2: guard + `query_type` from `EXPLAIN`) → byte-copy the slice (the pulled slice is never opened for
writing, I1) → snapshot S0 + pinned answers → `autocommit = False`, the write, snapshot S1 + answers, `rollback()` →
counts and canonical hash restored (I2) → change set + counter cross-check → replay check by element id (a) and by merge
key (b) (I3) → push-gap classifier (DR1) → ddmin per flipped answer (DR4), each trial its own transaction + rollback.
"""

from __future__ import annotations

import hashlib
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dryrun import canon, cypher, pinned, pushgap
from dryrun.changeset import (
    COUNTER_OF,
    Change,
    Keyer,
    Snapshot,
    apply_a,
    canonical,
    closure_a,
    counts,
    diff,
    kind_counts,
    merge_keys,
    qname,
    rel_merge_keys,
    snapshot,
)
from dryrun.ddmin import Budget, Inconclusive, ddmin

GROUP_ABOVE = 512  # more changes than this: ddmin over (kind, label/type) groups first, then inside the kept groups


def canon_hash(snap: Snapshot, keyer: Keyer) -> str:
    n, r = canonical(snap, keyer)
    return hashlib.sha256(("\n".join(n) + "\n--\n" + "\n".join(r)).encode()).hexdigest()


@dataclass
class Classification:
    kind: str  # WRITE | READ | REFUSED | UNSUPPORTED
    query_types: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notifications: list[str] = field(default_factory=list)
    error: str = ""

    def to_json(self) -> dict[str, Any]:
        return self.__dict__.copy()


def classify(conn: Any, statements: list[str], params: dict[str, Any]) -> Classification:
    """DR2: the guard's token rules, then `query_type` of `EXPLAIN <statement>` on the store (nothing runs)."""
    cl = Classification("WRITE")
    for s in statements:
        ref, warn = cypher.guard(s)
        cl.refusals += ref
        cl.warnings += warn
    if cl.refusals:
        cl.kind = "REFUSED"
        return cl
    for s in statements:
        try:
            summ = conn.execute("EXPLAIN " + s, params).consume()
        except Exception as e:  # noqa: BLE001 - any planner error means the shape is not supported here
            cl.kind, cl.error = "UNSUPPORTED", f"{type(e).__name__}: {e}"
            return cl
        cl.query_types.append(summ.query_type)
        cl.notifications += [f"{n.get('gql_status')} {n.get('title')}" for n in (summ.notifications or [])]
    if any(t == "s" for t in cl.query_types):
        cl.kind = "REFUSED"
        cl.refusals.append("schema statement (query_type 's')")
    elif all(t == "r" for t in cl.query_types):
        cl.kind = "READ"
    return cl


def _node_match(var: str, eid: str, s0: Snapshot, s1: Snapshot, keyer: Keyer, renamed: dict[str, Any],
                params: dict[str, Any], current: dict[str, dict[str, Any]] | None = None) -> str:
    """A MATCH clause addressing a node by its merge key (path b), or by its full label set + property map if unkeyed
    (`current` holds the map as earlier changes of the same replay left it)."""
    rec = s0.nodes.get(eid) or s1.nodes[eid]
    for lb in rec.labels:
        ks = keyer.keys.get(lb)
        if ks and all(k in rec.props for k in ks):
            conds = []
            for k in ks:
                pname = f"{var}_{k}_{len(params)}"
                params[pname] = renamed.get(eid, {}).get(k, rec.props[k])
                conds.append(f"{var}.{qname(k)} = ${pname}")
            return f"MATCH ({var}:{qname(lb)}) WHERE {' AND '.join(conds)}"
    pname = f"{var}_props_{len(params)}"
    params[pname] = (current or {}).get(eid, rec.props)
    labels = "".join(f":{qname(lb)}" for lb in rec.labels if lb not in (current or {}).get(f"-labels:{eid}", ()))
    return f"MATCH ({var}{labels}) WHERE properties({var}) = ${pname}"


def apply_b(conn: Any, changes: list[Change], subset: list[int], s0: Snapshot, s1: Snapshot, keyer: Keyer) -> None:
    """Replay a subset addressed by merge key (the path the browser tab and another store use: element ids differ)."""
    from dryrun.changeset import _ORDER  # noqa: PLC0415

    idx = sorted(subset, key=lambda i: (_ORDER[changes[i].kind], i))
    renamed: dict[str, dict[str, Any]] = {}
    created: dict[str, str] = {}  # S1 element id -> element id in this store
    current: dict[str, Any] = {}  # property maps (and removed labels) as earlier changes in this replay left them
    rel_now: dict[str, dict[str, Any]] = {}  # relationship property maps after earlier RelPropSet/RelPropRemove
    for i in idx:
        c = changes[i]
        p: dict[str, Any] = {}
        if c.kind == "NodeCreate":
            labels = ":".join(qname(lb) for lb in c.labels)
            head = f"CREATE (n:{labels})" if labels else "CREATE (n)"
            row = conn.execute(f"{head} SET n = $props RETURN elementId(n) AS e", {"props": c.props}).fetchall()
            created[c.eid] = row[0]["e"]
            continue

        def m(var: str, eid: str, p: dict[str, Any] = p) -> str:
            if eid in created:
                p[f"{var}_e"] = created[eid]
                return f"MATCH ({var}) WHERE elementId({var}) = ${var}_e"
            return _node_match(var, eid, s0, s1, keyer, renamed, p, current)

        def moved(eid: str, prop: str, value: Any = None, remove: bool = False) -> None:
            if eid in created:
                return
            props = dict(current.get(eid, (s0.nodes.get(eid) or s1.nodes[eid]).props))
            if remove:
                props.pop(prop, None)
            else:
                props[prop] = value
            current[eid] = props

        if c.kind in ("PropSet", "KeyChange"):
            p["v"] = c.new
            conn.execute(f"{m('n', c.eid)} SET n.{qname(c.prop or '')} = $v", p)
            if c.kind == "KeyChange":
                renamed.setdefault(c.eid, {})[c.prop or ""] = c.new
            moved(c.eid, c.prop or "", c.new)
        elif c.kind == "PropRemove":
            conn.execute(f"{m('n', c.eid)} REMOVE n.{qname(c.prop or '')}", p)
            moved(c.eid, c.prop or "", remove=True)
        elif c.kind == "LabelAdd":
            conn.execute(f"{m('n', c.eid)} SET n:{qname(c.label or '')}", p)
        elif c.kind == "LabelRemove":
            conn.execute(f"{m('n', c.eid)} REMOVE n:{qname(c.label or '')}", p)
            current[f"-labels:{c.eid}"] = (*current.get(f"-labels:{c.eid}", ()), c.label or "")
        elif c.kind == "NodeDelete":
            conn.execute(f"{m('n', c.eid)} DELETE n", p)
        elif c.kind == "RelCreate":
            p["rp"] = c.props
            head = f"{m('a', c.start or '')} {m('b', c.end or '')} "
            conn.execute(head + f"CREATE (a)-[r:{qname(c.rtype or '')}]->(b) SET r = $rp", p)
        elif c.kind in ("RelDelete", "RelPropSet", "RelPropRemove"):
            old = s0.rels[c.eid]
            p["rp"] = rel_now.get(c.eid, old.props)
            head = (f"{m('a', c.start or '')} {m('b', c.end or '')} MATCH (a)-[r:{qname(c.rtype or '')}]->(b) "
                    f"WHERE properties(r) = $rp WITH r LIMIT 1 ")
            if c.kind == "RelDelete":
                conn.execute(head + "DELETE r", p)
            elif c.kind == "RelPropSet":
                p["v"] = c.new
                conn.execute(head + f"SET r.{qname(c.prop or '')} = $v", p)
                rel_now[c.eid] = {**p["rp"], (c.prop or ""): c.new}
            else:
                conn.execute(head + f"REMOVE r.{qname(c.prop or '')}", p)
                rel_now[c.eid] = {k: v for k, v in p["rp"].items() if k != c.prop}


def _txn(conn: Any, fn: Any) -> Any:
    conn.autocommit = False
    try:
        return fn()
    finally:
        conn.rollback()
        conn.autocommit = True


def _groups(changes: list[Change]) -> list[list[int]]:
    g: dict[tuple[str, str], list[int]] = {}
    for i, c in enumerate(changes):
        label = c.rtype or (c.labels[0] if c.labels else c.key.split("{", 1)[0])
        g.setdefault((c.kind, label), []).append(i)
    return [g[k] for k in sorted(g)]


def expected_counter(kind: str, changes: list[Change], kc: dict[str, int]) -> int:
    """What Relate's mutation counter should read for a change kind. Measured on relate 1.4.0: `labels_added` also counts
    every label of a created node (`CREATE (:A:B)` -> 2); deleting a node does not count `labels_removed`."""
    if kind == "LabelAdd":
        return kc.get(kind, 0) + sum(len(c.labels) for c in changes if c.kind == "NodeCreate")
    return kc.get(kind, 0)


def rehearse(slice_path: Path, write: str, params: dict[str, Any], questions: list[pinned.Question],
             expect: list[str], work: Path, trial_cap: int = 2000, trial_timeout: float = 5.0,
             reduce: bool = True, write_timeout: float = 60.0) -> dict[str, Any]:
    import relate

    t_start = time.perf_counter()
    statements = cypher.split_statements(write)
    slice_sha_before = canon.sha256_file(slice_path)
    work.mkdir(parents=True, exist_ok=True)
    scratch = work / ".scratch.rl"
    if scratch.exists():
        scratch.unlink()
    shutil.copyfile(slice_path, scratch)
    conn = relate.connect(database=str(scratch))
    R: dict[str, Any] = {"statements": statements, "params": params, "expect": sorted(expect),
                         "write_sha256": canon.sha256_text(write),
                         "order": "deterministic: changes sorted by kind, merge key, property, then content; no shuffle, no seed"}
    try:
        cl = classify(conn, statements, params)
        R["classification"] = cl.to_json()
        keys = merge_keys(conn)
        rel_keys = rel_merge_keys(conn)
        keyer = Keyer(keys)
        R["merge_keys"] = {k: list(v) for k, v in sorted(keys.items())}
        R["footprint"] = cypher.footprint(write, params, keys).to_json()
        base = counts(conn)
        s0 = snapshot(conn)
        h0 = canon_hash(s0, keyer)
        R["slice_canon_sha256"] = h0  # content hash (merge-key identity), equal across engines: the browser tab prints it too
        before = pinned.ask_relate(conn, questions)
        R["slice_counts"] = {"nodes": base[0], "rels": base[1]}
        R["before"] = before
        if cl.kind != "WRITE":
            R.update(changes=[], after=before, push_gap=[], reductions={}, flipped=[])
            return R

        stats: dict[str, int] = {}
        err = ""

        def run_write() -> tuple[Snapshot, dict[str, list[str]]] | None:
            nonlocal err
            conn.statement_timeout = write_timeout  # a runaway write ends as a HOLD, never a hang
            try:
                for s in statements:
                    cur = conn.execute(s, params)
                    cur.fetchall()
                    for k, v in dict(cur.stats or {}).items():
                        stats[k] = stats.get(k, 0) + int(v)
                return snapshot(conn), pinned.ask_relate(conn, questions)
            except Exception as e:  # noqa: BLE001 - the write's own error is the answer
                err = f"{type(e).__name__}: {e}"
                if "timed out" in str(e):
                    err += f" (the write's limit on the slice is {write_timeout:g} s: --write-timeout)"
                return None
            finally:
                conn.statement_timeout = None

        t = time.perf_counter()
        out = _txn(conn, run_write)
        R["write_seconds"] = round(time.perf_counter() - t, 4)
        restored = counts(conn) == base and canon_hash(snapshot(conn), keyer) == h0
        R["rollback_restored"] = restored
        R["counters"] = stats
        if out is None:
            R.update(write_error=err, changes=[], after=before, push_gap=[], reductions={}, flipped=[])
            return R
        s1, after = out
        R["after"] = after
        R["post_canon_sha256"] = canon_hash(s1, keyer)
        changes = diff(s0, s1, keyer)
        kc = kind_counts(changes)
        cc = {kind: {"change_set": expected_counter(kind, changes, kc), "counter": stats.get(ctr, 0)}
              for kind, ctr in COUNTER_OF.items() if kc.get(kind, 0) or stats.get(ctr, 0)}
        R["counter_check"] = cc
        R["counter_check_ok"] = all(v["change_set"] == v["counter"] for v in cc.values())
        R["kind_counts"] = kc
        verdicts = pushgap.classify(changes, s0, s1, keyer, rel_keys)
        R["changes"] = [{"seq": i, **c.to_json(), "describe": c.describe(), "pushable": v.carried, "push_reason": v.reason}
                        for i, (c, v) in enumerate(zip(changes, verdicts, strict=True))]
        R["push_gap"] = [i for i, v in enumerate(verdicts) if not v.carried]
        R["push_summary"] = pushgap.summary(verdicts)
        flipped = [q.id for q in questions if before[q.id] != after[q.id]]
        R["flipped"] = flipped

        # replay check (I3): all changes by element id (a) and by merge key (b) reproduce S1 canonically
        h1 = canon_hash(s1, keyer)
        allc = list(range(len(changes)))

        def replay(fn: Any) -> bool:
            try:
                return _txn(conn, lambda: (fn(), canon_hash(snapshot(conn), keyer))[1]) == h1
            except Exception:  # noqa: BLE001
                return False

        R["replay_check"] = {"by_element_id": replay(lambda: apply_a(conn, changes, allc)),
                             "by_merge_key": replay(lambda: apply_b(conn, changes, allc, s0, s1, keyer))}
        R["replay_ok"] = all(R["replay_check"].values())
        R["rollback_restored"] = R["rollback_restored"] and counts(conn) == base and \
            canon_hash(snapshot(conn), keyer) == h0

        # delta reduction per flipped answer (DR4)
        R["reductions"] = {}
        if reduce and flipped and R["replay_ok"]:
            conn.statement_timeout = trial_timeout
            qmap = {q.id: q for q in questions}
            for qid in flipped:
                R["reductions"][qid] = _reduce(conn, changes, qmap[qid], before[qid], after[qid], trial_cap)
            conn.statement_timeout = None
            R["rollback_restored"] = R["rollback_restored"] and counts(conn) == base and \
                canon_hash(snapshot(conn), keyer) == h0
        elif flipped and not R["replay_ok"]:
            R["reductions"] = {q: {"status": "change set not replayable: attribution not claimed"} for q in flipped}
        R["_s0"], R["_s1"], R["_changes"], R["_keyer"] = s0, s1, changes, keyer
        return R
    finally:
        conn.close()
        scratch.unlink(missing_ok=True)
        for extra in scratch.parent.glob(scratch.name + "*"):
            extra.unlink(missing_ok=True)
        R["slice_sha256"] = slice_sha_before
        R["slice_unchanged"] = canon.sha256_file(slice_path) == slice_sha_before
        R["seconds"] = round(time.perf_counter() - t_start, 3)


def _reduce(conn: Any, changes: list[Change], q: pinned.Question, before: list[str], after: list[str],
            cap: int) -> dict[str, Any]:
    outcomes = {"flip": 0, "no-flip": 0, "inconclusive": 0}

    def flips(sub: list[int]) -> bool:
        def body() -> bool:
            apply_a(conn, changes, sub)
            return pinned.ask_relate(conn, [q])[q.id] != before
        try:
            r = _txn(conn, body)
        except Exception as e:  # noqa: BLE001 - error or timeout: inconclusive, never proof
            outcomes["inconclusive"] += 1
            raise Inconclusive(str(e)) from e
        outcomes["flip" if r else "no-flip"] += 1
        return r

    def close(s: Any) -> list[int]:
        return closure_a(s, changes)

    t0 = time.perf_counter()
    try:
        if len(changes) > GROUP_ABOVE:
            g = ddmin(len(changes), flips, close, max_tests=cap, units=_groups(changes))
            inner = g.kept
            sub = ddmin(len(inner), lambda s: flips(close([inner[i] for i in s])),
                        lambda s: sorted(inner.index(x) for x in close([inner[i] for i in s]) if x in inner),
                        max_tests=max(1, cap - g.tests))
            red = sub
            red.kept = [inner[i] for i in sub.kept]
            red.required_by_closure = [inner[i] for i in sub.required_by_closure]
            red.tests += g.tests
            grouped = True
        else:
            red = ddmin(len(changes), flips, close, max_tests=cap)
            grouped = False
    except Budget:
        return {"status": "not reduced (budget)", "trials": sum(outcomes.values()), "cap": cap,
                "seconds": round(time.perf_counter() - t0, 4)}
    except ValueError as e:
        return {"status": f"not reduced ({e})", "trials": sum(outcomes.values())}
    if grouped:  # the inner trials applied closures over the whole change list: report (and replay) that closed set
        closed = close(red.kept)
        red.required_by_closure = sorted(set(red.required_by_closure) | (set(closed) - set(red.kept)))
        red.kept = closed
    kept_only = [i for i in red.kept if i not in red.required_by_closure]

    def full_answer() -> list[str]:
        apply_a(conn, changes, close(red.kept))
        return pinned.ask_relate(conn, [q])[q.id]

    reproduces = _txn(conn, full_answer) == after
    alone: int | None = None
    if len(changes) <= 64:  # how many single changes (with their closure) flip this answer on their own
        alone = 0
        for i in range(len(changes)):
            try:
                alone += flips(close([i]))
            except Inconclusive:
                pass
    status = "1-minimal" if red.one_minimal else f"not verified 1-minimal ({red.reason})"
    if grouped:
        status += " (grouped: minimality checked inside the kept groups)"
    if not reproduces:
        status += "; the kept set alone does not reproduce the full write's answer"
    return {"alone_flip": alone, "status": status,
            "kept": kept_only, "required_by": red.required_by_closure, "trials": red.tests,
            "seconds": round(red.seconds, 4), "one_minimal": red.one_minimal, "reproduces_full": reproduces,
            "grouped": grouped, "outcomes": outcomes, "of": len(changes)}
