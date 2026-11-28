"""Export a committed run for the browser tab (`site/try/`): the slice as loadable rows, the pinned questions, and each
write's change set with merge-key-addressed statements per change.

Relate WASM has no transaction API (docs/reference/api/wasm, "Transactions"), so the tab rebuilds the slice per click from
these rows. Its element ids differ from the slice's, so every change is addressed by merge key (architecture §4, path b).
Before anything is written, the export proves on a scratch copy of the slice, inside a rolled-back Relate transaction, that
(1) the write as one statement and (2) the exported statements, applied in order, both reproduce the rehearsal's
post-state (canonical hash), and that the change set equals the committed `rehearsal.json`.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from dryrun import canon, cypher, pinned, pushgap
from dryrun.changeset import _ORDER, Change, Keyer, Snapshot, diff, merge_keys, qname, snapshot
from dryrun.rehearse import _txn, canon_hash

Stmt = dict[str, Any]  # {"q": cypher, "p": params}


def _match(var: str, eid: str, s0: Snapshot, s1: Snapshot, keyer: Keyer, renamed: dict[str, dict[str, Any]],
           p: dict[str, Any]) -> str:
    rec = s0.nodes.get(eid) or s1.nodes[eid]
    for lb in rec.labels:
        ks = keyer.keys.get(lb)
        if ks and all(k in rec.props for k in ks):
            conds = []
            for k in ks:
                name = f"{var}_{k}"
                p[name] = renamed.get(eid, {}).get(k, rec.props[k])
                conds.append(f"{var}.{qname(k)} = ${name}")
            return f"MATCH ({var}:{qname(lb)}) WHERE {' AND '.join(conds)}"
    p[f"{var}_props"] = rec.props
    labels = "".join(f":{qname(lb)}" for lb in rec.labels)
    return f"MATCH ({var}{labels}) WHERE properties({var}) = ${var}_props"


def statement_for(c: Change, s0: Snapshot, s1: Snapshot, keyer: Keyer, renamed: dict[str, dict[str, Any]]) -> Stmt:
    """One change as one parameterized statement addressed by merge key (a created node by its own merge key)."""
    p: dict[str, Any] = {}

    def m(var: str, eid: str) -> str:
        return _match(var, eid, s0, s1, keyer, renamed, p)

    k = c.kind
    if k == "NodeCreate":
        p["props"] = c.props
        q = f"CREATE (n:{':'.join(qname(lb) for lb in c.labels)}) SET n = $props"
    elif k in ("PropSet", "KeyChange"):
        p["v"] = c.new
        # a KeyChange is matched by its old key; every other change on that node by the new one
        q = (_match("n", c.eid, s0, s1, keyer, {}, p) if k == "KeyChange" else m("n", c.eid)) + \
            f" SET n.{qname(c.prop or '')} = $v"
    elif k == "PropRemove":
        q = f"{m('n', c.eid)} REMOVE n.{qname(c.prop or '')}"
    elif k == "LabelAdd":
        q = f"{m('n', c.eid)} SET n:{qname(c.label or '')}"
    elif k == "LabelRemove":
        q = f"{m('n', c.eid)} REMOVE n:{qname(c.label or '')}"
    elif k == "NodeDelete":
        q = f"{m('n', c.eid)} DELETE n"
    elif k == "RelCreate":
        p["rp"] = c.props
        q = f"{m('a', c.start or '')} {m('b', c.end or '')} CREATE (a)-[r:{qname(c.rtype or '')}]->(b) SET r = $rp"
    elif k in ("RelDelete", "RelPropSet", "RelPropRemove"):
        p["rp"] = s0.rels[c.eid].props
        head = (f"{m('a', c.start or '')} {m('b', c.end or '')} MATCH (a)-[r:{qname(c.rtype or '')}]->(b) "
                f"WHERE properties(r) = $rp WITH r LIMIT 1 ")
        if k == "RelDelete":
            q = head + "DELETE r"
        elif k == "RelPropSet":
            p["v"] = c.new
            q = head + f"SET r.{qname(c.prop or '')} = $v"
        else:
            q = head + f"REMOVE r.{qname(c.prop or '')}"
    else:  # pragma: no cover
        raise ValueError(f"unknown change kind {k}")
    return {"q": q, "p": p}


def requires(changes: list[Change]) -> list[list[int]]:
    """Direct dependencies per change, closure_b (architecture §4): a RelCreate needs the NodeCreate of a new endpoint, a
    NodeDelete needs the RelDelete of each of its relationships, and any change on a node with a KeyChange needs it."""
    created = {c.eid: i for i, c in enumerate(changes) if c.kind == "NodeCreate"}
    keychg: dict[str, list[int]] = {}
    rel_dels: dict[str, list[int]] = {}
    for i, c in enumerate(changes):
        if c.kind == "KeyChange":
            keychg.setdefault(c.eid, []).append(i)
        if c.kind == "RelDelete":
            for e in (c.start, c.end):
                if e is not None:
                    rel_dels.setdefault(e, []).append(i)
    out: list[list[int]] = []
    for i, c in enumerate(changes):
        deps: set[int] = set()
        if c.kind == "RelCreate":
            deps |= {created[e] for e in (c.start, c.end) if e in created}
        if c.kind == "NodeDelete":
            deps |= set(rel_dels.get(c.eid, []))
        nodes = [c.start, c.end] if c.kind.startswith("Rel") else [c.eid]
        for e in nodes:
            deps |= {j for j in keychg.get(e or "", []) if j != i}
        out.append(sorted(deps))
    return out


def slice_rows(s0: Snapshot, keyer: Keyer) -> dict[str, Any]:
    """The slice as grouped rows the tab loads with UNWIND: nodes per label set, relationships per (type, endpoint keys)."""
    nodes: dict[str, dict[str, Any]] = {}
    key_of: dict[str, tuple[str, str, Any]] = {}
    for eid, rec in sorted(s0.nodes.items(), key=lambda kv: keyer.ident(kv[1])):
        g = nodes.setdefault(":".join(rec.labels), {"labels": list(rec.labels), "rows": []})
        g["rows"].append(rec.props)
        for lb in rec.labels:
            ks = keyer.keys.get(lb)
            if ks and len(ks) == 1 and ks[0] in rec.props:
                key_of[eid] = (lb, ks[0], rec.props[ks[0]])
                break
        else:
            raise ValueError(f"node without a single-property merge key: {keyer.ident(rec)} (the tab needs one)")
    rels: dict[str, dict[str, Any]] = {}
    for _eid, r in sorted(s0.rels.items(), key=lambda kv: (kv[1].type, keyer.ident(s0.nodes[kv[1].start]),
                                                            keyer.ident(s0.nodes[kv[1].end]), canon.jdump(kv[1].props))):
        a, b = key_of[r.start], key_of[r.end]
        g = rels.setdefault(f"{r.type}|{a[0]}.{a[1]}|{b[0]}.{b[1]}",
                            {"type": r.type, "a": [a[0], a[1]], "b": [b[0], b[1]], "rows": []})
        g["rows"].append([a[2], b[2], r.props])
    return {"nodes": list(nodes.values()), "rels": list(rels.values())}


def load_statements(rows: dict[str, Any], keys: dict[str, tuple[str, ...]]) -> list[Stmt]:
    """The statements that rebuild the slice in an empty store (the tab runs exactly these, in order)."""
    out: list[Stmt] = [{"q": f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{qname(lb)}) REQUIRE n.{qname(k[0])} IS UNIQUE",
                        "p": {}} for lb, k in sorted(keys.items()) if len(k) == 1]
    for g in rows["nodes"]:
        out.append({"q": f"UNWIND $rows AS p CREATE (n:{':'.join(qname(x) for x in g['labels'])}) SET n = p",
                    "p": {"rows": g["rows"]}})
    for g in rows["rels"]:
        (la, ka), (lb, kb) = g["a"], g["b"]
        out.append({"q": f"UNWIND $rows AS r MATCH (a:{qname(la)} {{{qname(ka)}: r[0]}}) "
                         f"MATCH (b:{qname(lb)} {{{qname(kb)}: r[1]}}) CREATE (a)-[x:{qname(g['type'])}]->(b) SET x = r[2]",
                    "p": {"rows": g["rows"]}})
    return out


def export_write(conn: Any, s0: Snapshot, keyer: Keyer, qs: list[pinned.Question], write: str, params: dict[str, Any],
                 recorded: dict[str, Any], before: dict[str, list[str]]) -> dict[str, Any]:
    statements = cypher.split_statements(write)
    if len(statements) != 1:
        raise ValueError("the tab applies a write as one statement (DR8)")

    def run_write() -> tuple[Snapshot, dict[str, list[str]]]:
        conn.execute(statements[0], params).fetchall()
        return snapshot(conn), pinned.ask_relate(conn, qs)

    s1, after = _txn(conn, run_write)
    h1 = canon_hash(s1, keyer)
    changes = diff(s0, s1, keyer)
    verdicts = pushgap.classify(changes, s0, s1, keyer)
    renamed: dict[str, dict[str, Any]] = {}
    for c in changes:
        if c.kind == "KeyChange":
            renamed.setdefault(c.eid, {})[c.prop or ""] = c.new
    stmts = [statement_for(c, s0, s1, keyer, renamed) for c in changes]
    order = sorted(range(len(changes)), key=lambda i: (_ORDER[changes[i].kind], i))

    def replay() -> str:
        for i in order:
            conn.execute(stmts[i]["q"], stmts[i]["p"]).fetchall()
        return canon_hash(snapshot(conn), keyer)

    replay_ok = _txn(conn, replay) == h1
    checks = {
        "post_canon_sha256_equals_record": h1 == recorded.get("post_canon_sha256"),
        "change_descriptions_equal_record": [c.describe() for c in changes] == [c["describe"] for c in recorded["changes"]],
        "answers_after_equal_record": after == recorded["after"],
        "statements_replay_reproduce_post_state": replay_ok,
    }
    if not all(checks.values()):
        raise AssertionError(f"export does not reproduce the committed rehearsal: {checks}")
    deps = requires(changes)

    def closure(i: int) -> set[int]:
        on, stack = {i}, [i]
        while stack:
            for d in deps[stack.pop()]:
                if d not in on:
                    on.add(d)
                    stack.append(d)
        return on

    # per changed answer: the changes that change it on their own (each with its dependencies), by merge-key statements
    alone: dict[str, list[int]] = {}
    flipped = [q for q in qs if before[q.id] != after[q.id]]
    for q in flipped:
        alone[q.id] = []
        for i in range(len(changes)):
            on = closure(i)

            def trial(on: set[int] = on, q: pinned.Question = q) -> bool:
                for j in order:
                    if j in on:
                        conn.execute(stmts[j]["q"], stmts[j]["p"]).fetchall()
                return pinned.ask_relate(conn, [q])[q.id] != before[q.id]

            if _txn(conn, trial):
                alone[q.id].append(i)
    return {
        "alone_flips": alone,
        "statement": statements[0], "params": params,
        "post_canon_sha256": h1,
        "after": after,
        "changes": [{"n": i + 1, "kind": c.kind, "key": c.key, "prop": c.prop, "label": c.label,
                     "describe": c.describe(), "carried": v.carried,
                     "reason": v.reason, "requires": deps[i], "stmt": stmts[i]}
                    for i, (c, v) in enumerate(zip(changes, verdicts, strict=True))],
        "apply_order": order,
        "checks": checks,
    }


def export_scenario(run: Path, writes: list[dict[str, Any]]) -> dict[str, Any]:
    """`writes`: [{"id", "title", "run": Path of the run whose rehearsal.json records it}] all on `run`'s slice."""
    import relate

    with tempfile.TemporaryDirectory() as td:
        scratch = Path(td) / "scratch.rl"
        shutil.copyfile(run / "slice.rl", scratch)
        conn = relate.connect(database=str(scratch))
        try:
            keys = merge_keys(conn)
            keyer = Keyer(keys)
            s0 = snapshot(conn)
            qs = pinned.load(run / "pinned")
            before = pinned.ask_relate(conn, qs)
            out_writes = []
            for w in writes:
                # a write recorded on another run's slice (same scope, same seed) must still reproduce that record here
                rec = canon_load(w["run"] / "rehearsal.json")
                wj = canon_load(w["run"] / "write.json")
                entry = export_write(conn, s0, keyer, qs, (w["run"] / "write.cypher").read_text(encoding="utf-8"),
                                     wj.get("params") or {}, rec, before)
                entry.update(id=w["id"], title=w["title"], task=wj.get("task", ""), expect=sorted(wj.get("expect") or []),
                             recorded={k: rec.get(k) for k in ("verdict", "flipped", "push_summary", "reductions",
                                                                "kind_counts", "meta")},
                             recorded_from=f"{w['run'].name}/rehearsal.json")
                out_writes.append(entry)
            rows = slice_rows(s0, keyer)
            return {
                "scenario": run.name,
                "slice": {"from": f"runs/{run.name}/slice.rl", "nodes": len(s0.nodes), "rels": len(s0.rels),
                          "canon_sha256": canon_hash(s0, keyer), "file_sha256": canon.sha256_file(run / "slice.rl"),
                          "load": load_statements(rows, keys)},
                "merge_keys": {k: list(v) for k, v in sorted(keys.items())},
                "pinned": [{"id": q.id, "why": q.why, "text": q.text} for q in qs],
                "before": before,
                "writes": out_writes,
            }
        finally:
            conn.close()


def canon_load(path: Path) -> Any:
    import json

    return json.loads(path.read_text(encoding="utf-8"))
