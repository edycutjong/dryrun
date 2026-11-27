"""The round-trip spike: pull a real slice from Neo4j, rehearse an agent's write in a Relate transaction, reduce,
classify the push gap, push the approved state, check parity, re-push, and confirm a rehearsed delete does not
propagate. Every number it prints is measured in this run and written to evidence/spike-<date>.{json,md}.

    docker compose up -d neo4j && docker compose up seed      # Neo4j seeded with the Relate docs graph
    DO_NOT_TRACK=1 uv run python bench/spike.py               # needs .tools/relate-1.4.0/relate (scripts/install_relate.sh)

The pinned questions here are the spike's working Cypher; the core flow fixes the final set.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import relate

from dryrun import NEO4J_IMAGE, RELATE_VERSION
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
    jdump,
    kind_counts,
    merge_keys,
    qname,
    snapshot,
)
from dryrun.ddmin import ddmin
from dryrun.neo4j_http import Neo4j, read_env
from dryrun.pushgap import classify, summary

ROOT = Path(__file__).resolve().parents[1]
RELATE = ROOT / ".tools" / f"relate-{RELATE_VERSION}" / "relate"
ENV_FILE = Path.home() / ".config" / "dryrun" / "neo4j.env"
SCOPE = ROOT / "bench" / "scopes" / "spike-slice.cypher"

# Two real Flag name groups that touch the `push` command: each name is carried by a push-scoped and a pull-scoped node.
GROUP_NAMES = ["--allow-plaintext", "--query"]

PINNED = {
    "flags-of-push": "MATCH (:Command {id:'push'})-[:HAS_FLAG]->(f:Flag) WHERE f.superseded_by IS NULL "
                     "OPTIONAL MATCH (p:Page)-[:DOCUMENTS]->(f) WITH f, p ORDER BY p.id "
                     "RETURN f.id AS flag, f.flag AS name, collect(p.id) AS pages ORDER BY flag",
    "undocumented-flags": "MATCH (f:Flag) WHERE NOT EXISTS { MATCH (:Page)-[:DOCUMENTS]->(f) } "
                          "RETURN f.id AS flag ORDER BY flag",
}
# Asked on Neo4j only (their scopes are outside this slice): they must not move when the approved write lands.
PINNED_OUTSIDE = {
    "orphan-pages": "MATCH (p:Page) WHERE NOT EXISTS { MATCH (:Index)-[:LISTS]->(p) } AND NOT EXISTS "
                    "{ MATCH (:Page)-[:LINKS_TO]->(p) } RETURN p.id AS page ORDER BY page",
    "see-also-resolves": "MATCH (t:Term) WHERE t.see IS NOT NULL AND NOT EXISTS { MATCH (p:Page) WHERE p.id = t.see } "
                         "RETURN t.id AS term, t.see AS see ORDER BY term",
    "prereq-push-guide": "MATCH (p:Page)-[:PREREQUISITE_OF*1..3]->(:Page {id:'guides/neo4j/push-to-neo4j'}) "
                         "RETURN DISTINCT p.id AS page ORDER BY page",
    "term-pages-store": "MATCH (p:Page)-[:USES_TERM]->(:Term {id:'store'}) RETURN p.id AS page ORDER BY page",
    "capabilities-unverified": "MATCH (c:Capability) WHERE NOT EXISTS { MATCH (c)-[:VERIFIED_BY]->() } "
                               "RETURN c.id AS cap ORDER BY cap",
    "lock-file-sections": "MATCH (s:Section) WHERE s.text CONTAINS '.cypherlite.lock' OR s.text CONTAINS "
                          "'.cypherlite.writer' RETURN s.id AS section ORDER BY section",
}

# The agent's first write: a MERGE that moves a duplicate flag's links onto the survivor and deletes the duplicate.
W_FIRST = """MATCH (old:Flag {id: $old}) MATCH (new:Flag {id: $new}) WITH old, new
OPTIONAL MATCH (p:Page)-[d:DOCUMENTS]->(old)
FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | MERGE (p)-[:DOCUMENTS]->(new)) DELETE d
WITH DISTINCT old, new OPTIONAL MATCH (c:Command)-[h:HAS_FLAG]->(old)
FOREACH (_ IN CASE WHEN c IS NULL THEN [] ELSE [1] END | MERGE (c)-[:HAS_FLAG]->(new)) DELETE h
WITH DISTINCT old DETACH DELETE old"""

# The additive revision: the same links onto the survivor, the duplicate marked superseded, nothing deleted.
W_REV = """MATCH (old:Flag {id: $old}) MATCH (new:Flag {id: $new}) WITH old, new
OPTIONAL MATCH (p:Page)-[:DOCUMENTS]->(old)
FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | MERGE (p)-[:DOCUMENTS]->(new))
WITH DISTINCT old, new OPTIONAL MATCH (c:Command)-[:HAS_FLAG]->(old)
FOREACH (_ IN CASE WHEN c IS NULL THEN [] ELSE [1] END | MERGE (c)-[:HAS_FLAG]->(new))
WITH DISTINCT old, new SET old.superseded_by = new.id"""


def log(*a: Any) -> None:
    print(*a, flush=True)


def canon_rows(rows: list[list[Any]]) -> list[str]:
    return sorted(jdump(r) for r in rows)


def ask_relate(conn: Any, qs: dict[str, str]) -> dict[str, list[str]]:
    return {k: canon_rows([list(r.values()) for r in conn.execute(q).fetchall()]) for k, q in qs.items()}


def ask_neo4j(db: Neo4j, qs: dict[str, str]) -> dict[str, list[str]]:
    return {k: canon_rows(db.query(q).values) for k, q in qs.items()}


def run_write(conn: Any, write: str, params: list[dict[str, str]]) -> dict[str, int]:
    total: dict[str, int] = {}
    for p in params:
        cur = conn.execute(write, p)
        cur.fetchall()
        stats = getattr(cur, "stats", None) or {}
        for k, v in dict(stats).items():
            total[k] = total.get(k, 0) + int(v)
    return total


def neo4j_snapshot(db: Neo4j) -> Snapshot:
    from dryrun.changeset import NodeRec, RelRec

    nodes = {e: NodeRec(tuple(sorted(lb)), p) for e, lb, p in
             db.query("MATCH (n) RETURN elementId(n), labels(n), properties(n)").values}
    rels = {e: RelRec(t, a, b, p) for e, t, a, b, p in db.query(
        "MATCH (a)-[r]->(b) RETURN elementId(r), type(r), elementId(a), elementId(b), properties(r)").values}
    return Snapshot(nodes, rels)


def canon_diff(before: tuple[list[str], list[str]], after: tuple[list[str], list[str]]) -> dict[str, list[str]]:
    from collections import Counter

    out: dict[str, list[str]] = {}
    for i, name in ((0, "nodes"), (1, "rels")):
        b, a = Counter(before[i]), Counter(after[i])
        out[f"{name}_added"] = sorted((a - b).elements())
        out[f"{name}_removed"] = sorted((b - a).elements())
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relate_cli(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DO_NOT_TRACK": "1"}
    p = subprocess.run([str(RELATE), *args], capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"relate {' '.join(args[:2])} exited {p.returncode}: {p.stderr.strip()[:800]}")
    return p


def push(store: Path, scope: Path | None, dry: bool) -> tuple[dict[str, Any], float, int, str]:
    args = ["push", "--to", str(ENV_FILE), "--database", str(store), "--rel-mode", "keyed", "--nodes-update", "add",
            "--rels-update", "add", "--unkeyed-labels", "skip", "--json"]
    if scope is not None:
        args[5:5] = ["--query", str(scope)]
    if dry:
        args.append("--dry-run")
    t0 = time.perf_counter()
    p = relate_cli(*args, check=False)
    secs = time.perf_counter() - t0
    try:
        report = json.loads(p.stdout)
    except json.JSONDecodeError:
        report = {"raw_stdout": p.stdout[-2000:]}
    return report, secs, p.returncode, p.stderr[-2000:]


def report_totals(rep: dict[str, Any]) -> dict[str, int]:
    tot = {"created": 0, "updated": 0, "skipped": 0}
    for e in rep.get("entities", []):
        tot["created"] += int(e.get("created", 0))
        tot["updated"] += int(e.get("updated", 0))
        sk = e.get("skipped", 0)
        tot["skipped"] += sum(int(v) for v in sk.values()) if isinstance(sk, dict) else int(sk or 0)
    return tot


def scope_for(changes: list[Change], s1: Snapshot, keyer: Keyer) -> str:
    """Push scope for the carried changes: touched keyed nodes by key, created/updated relationships by endpoint keys."""
    by_label: dict[tuple[str, str], set[str]] = {}
    rels: dict[tuple[str, str, str, str, str, str], set[tuple[str, str]]] = {}

    def key_parts(eid: str) -> tuple[str, str, Any]:
        rec = s1.nodes[eid]
        for label in rec.labels:
            ks = keyer.keys.get(label)
            if ks and len(ks) == 1 and ks[0] in rec.props:
                return label, ks[0], rec.props[ks[0]]
        raise ValueError(f"node {eid} has no single-property merge key")

    for c in changes:
        if c.kind in ("NodeCreate", "PropSet", "LabelAdd"):
            label, prop, val = key_parts(c.eid)
            by_label.setdefault((label, prop), set()).add(json.dumps(val))
        elif c.kind in ("RelCreate", "RelPropSet"):
            la, pa, va = key_parts(c.start or "")
            lb, pb, vb = key_parts(c.end or "")
            rels.setdefault((la, pa, c.rtype or "", lb, pb, ""), set()).add((json.dumps(va), json.dumps(vb)))
    stmts = []
    for (label, prop), vals in sorted(by_label.items()):
        stmts.append(f"MATCH (n:{qname(label)}) WHERE n.{qname(prop)} IN [{', '.join(sorted(vals))}] RETURN n")
    for (la, pa, t, lb, pb, _), pairs in sorted(rels.items()):
        rows = ", ".join(f"[{a}, {b}]" for a, b in sorted(pairs))
        stmts.append(f"UNWIND [{rows}] AS k MATCH (a:{qname(la)} {{{qname(pa)}: k[0]}})-[r:{qname(t)}]->"
                     f"(b:{qname(lb)} {{{qname(pb)}: k[1]}}) RETURN a, r, b")
    return ";\n".join(stmts) + "\n"


def compose(*args: str) -> str:
    p = subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"docker compose {' '.join(args)}: {p.stderr[-600:]}")
    return p.stdout + p.stderr


def reset_neo4j() -> dict[str, Any]:
    t0 = time.perf_counter()
    compose("down", "-v")
    compose("up", "-d", "neo4j")
    out = compose("up", "seed")
    lines = [ln.split("|", 1)[-1].strip() for ln in out.splitlines() if "dryrun-seed" in ln and "|" in ln]
    return {"seconds": round(time.perf_counter() - t0, 1), "seed_output": lines}


def machine() -> dict[str, Any]:
    def sh(*cmd: str) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception as e:  # noqa: BLE001
            return f"n/a ({e})"

    image_id = sh("docker", "inspect", "dryrun-neo4j", "--format", "{{.Image}}")
    return {
        "os": f"{platform.system()} {platform.release()} ({platform.mac_ver()[0] or platform.version()})",
        "cpu": sh("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(),
        "ram_bytes": sh("sysctl", "-n", "hw.memsize"),
        "python": sys.version.split()[0],
        "docker_engine": sh("docker", "version", "--format", "{{.Server.Version}} ({{.Server.Os}}/{{.Server.Arch}})"),
        "docker_context": sh("docker", "context", "show"),
        "neo4j_image": NEO4J_IMAGE,
        "neo4j_image_id": image_id,
        "neo4j_server": "",
        "relate_cli": relate_cli("--version").stdout.strip().splitlines()[0],
        "relate_db": getattr(relate, "__version__", "?"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--work", default="/tmp/dryrun-spike-run")
    ap.add_argument("--out", default=str(ROOT / "evidence"))
    ap.add_argument("--skip-reset", action="store_true", help="skip the delete/parallel window (needs two Neo4j resets)")
    a = ap.parse_args()
    os.environ["DO_NOT_TRACK"] = "1"
    work = Path(a.work)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    R: dict[str, Any] = {"started": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    R["machine"] = machine()
    read_env(ENV_FILE)  # fail early on missing credentials
    db = Neo4j(read_env(ENV_FILE))
    R["machine"]["neo4j_server"] = jdump(db.query(
        "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition").values)
    R["neo4j_counts_seed"] = {"nodes": db.query("MATCH (n) RETURN count(n)").scalar(),
                              "rels": db.query("MATCH ()-[r]->() RETURN count(r)").scalar(),
                              "constraints": len(db.query("SHOW CONSTRAINTS YIELD name RETURN name").values)}
    log("neo4j", R["neo4j_counts_seed"])

    # ---- 1. pull -------------------------------------------------------------------------------------------------
    slice_rl = work / "slice.rl"
    t0 = time.perf_counter()
    p = relate_cli("pull", "--from", str(ENV_FILE), "--query", str(SCOPE), "--database", str(slice_rl))
    pull_s = time.perf_counter() - t0
    n_neo = db.query("CALL { MATCH (f:Flag) RETURN f AS n UNION MATCH (c:Command) RETURN c AS n UNION "
                     "MATCH (p:Page)-[:DOCUMENTS]->(:Flag) RETURN p AS n } RETURN count(n)").scalar()
    r_neo = db.query("CALL { MATCH (:Command)-[r:HAS_FLAG]->(:Flag) RETURN r UNION "
                     "MATCH (:Page)-[r:DOCUMENTS]->(:Flag) RETURN r } RETURN count(r)").scalar()
    ro = relate.connect(database=str(slice_rl), read_only=True)
    n_sl, r_sl = counts(ro)
    keys = merge_keys(ro)
    ro.close()
    R["pull"] = {"seconds": round(pull_s, 3), "stdout": p.stdout.strip(), "slice_bytes": slice_rl.stat().st_size,
                 "slice_sha256": sha(slice_rl), "slice": {"nodes": n_sl, "rels": r_sl},
                 "neo4j_same_query": {"nodes": n_neo, "rels": r_neo}, "constraints_in_slice": len(keys),
                 "counts_match": (n_sl, r_sl) == (n_neo, r_neo), "scope": SCOPE.read_text()}
    log("pull", {k: R["pull"][k] for k in ("seconds", "slice", "neo4j_same_query", "constraints_in_slice")})
    keyer = Keyer(keys)

    # groups and survivors (rule: most DOCUMENTS, tie -> lowest id), read from Neo4j
    params: list[dict[str, str]] = []
    for name in GROUP_NAMES:
        rows = db.query("MATCH (f:Flag {flag: $n}) RETURN f.id, count { MATCH (:Page)-[:DOCUMENTS]->(f) } "
                        "ORDER BY f.id", {"n": name}).values
        surv = sorted(rows, key=lambda r: (-r[1], r[0]))[0][0]
        for fid, _ in rows:
            if fid != surv:
                params.append({"old": fid, "new": surv})
    R["write_params"] = params
    log("params", params)

    # ---- 2. rehearse (scratch copy, one transaction, rollback) -------------------------------------------------
    scratch = work / "scratch.rl"
    shutil.copyfile(slice_rl, scratch)
    conn = relate.connect(database=str(scratch))
    base_counts = counts(conn)
    pre_answers = ask_relate(conn, PINNED)
    s0 = snapshot(conn)
    canon0 = canonical(s0, keyer)

    def rehearse(name: str, write: str) -> dict[str, Any]:
        conn.autocommit = False
        t = time.perf_counter()
        try:
            stats = run_write(conn, write, params)
            s1 = snapshot(conn)
            post = ask_relate(conn, PINNED)
        finally:
            conn.rollback()
            conn.autocommit = True
        secs = time.perf_counter() - t
        restored = counts(conn) == base_counts and canonical(snapshot(conn), keyer) == canon0
        changes = diff(s0, s1, keyer)
        kc = kind_counts(changes)
        counter_check = {kind: {"change_set": kc.get(kind, 0), "counter": stats.get(ctr, 0)}
                         for kind, ctr in COUNTER_OF.items() if kc.get(kind, 0) or stats.get(ctr, 0)}
        flipped = [q for q in PINNED if pre_answers[q] != post[q]]
        verdicts = classify(changes, s0, s1, keyer)
        return {"name": name, "seconds": round(secs, 4), "counters": stats, "counter_check": counter_check,
                "counter_check_ok": all(v["change_set"] == v["counter"] for v in counter_check.values()),
                "rollback_restored": restored, "changes": changes, "s1": s1, "kind_counts": kc,
                "flipped": flipped, "post": post, "verdicts": verdicts, "push_gap": summary(verdicts)}

    first = rehearse("first write (MERGE + DELETE)", W_FIRST)
    rev = rehearse("revised write (additive)", W_REV)
    for r in (first, rev):
        log(r["name"], r["kind_counts"], "flipped", r["flipped"], r["push_gap"], "restored", r["rollback_restored"],
            "counters ok", r["counter_check_ok"])

    # ---- 3. hand check: the expected change set, derived independently on Neo4j -------------------------------
    def expected(write_deletes: bool) -> dict[str, list[str]]:
        exp: dict[str, set[str]] = {"RelCreate": set(), "RelDelete": set(), "NodeDelete": set(), "PropSet": set()}
        for pr in params:
            for (pid,) in db.query("MATCH (p:Page)-[:DOCUMENTS]->(:Flag {id:$old}) WHERE NOT (p)-[:DOCUMENTS]->"
                                   "(:Flag {id:$new}) RETURN p.id", pr).values:
                exp["RelCreate"].add(f'DOCUMENTS(Page{jdump({"id": pid})})->(Flag{jdump({"id": pr["new"]})})')
            for (cid,) in db.query("MATCH (c:Command)-[:HAS_FLAG]->(:Flag {id:$old}) WHERE NOT (c)-[:HAS_FLAG]->"
                                   "(:Flag {id:$new}) RETURN c.id", pr).values:
                exp["RelCreate"].add(f'HAS_FLAG(Command{jdump({"id": cid})})->(Flag{jdump({"id": pr["new"]})})')
            if write_deletes:
                exp["NodeDelete"].add(f'Flag{jdump({"id": pr["old"]})}')
                for t, la, a_, lb, b_ in db.query(
                        "MATCH (a)-[r]->(b) WHERE (a:Flag AND a.id = $old) OR (b:Flag AND b.id = $old) "
                        "RETURN type(r), labels(a)[0], a.id, labels(b)[0], b.id", pr).values:
                    exp["RelDelete"].add(f'{t}({la}{jdump({"id": a_})})->({lb}{jdump({"id": b_})})')
            else:
                exp["PropSet"].add(f'Flag{jdump({"id": pr["old"]})}.superseded_by')
        return {k: sorted(v) for k, v in exp.items() if v}

    def got(changes: list[Change]) -> dict[str, list[str]]:
        g: dict[str, set[str]] = {}
        for c in changes:
            g.setdefault(c.kind, set()).add(c.key + (f".{c.prop}" if c.kind == "PropSet" else ""))
        return {k: sorted(v) for k, v in g.items()}

    R["hand_check"] = {}
    for tag, r, dels in (("first", first, True), ("revised", rev, False)):
        e, g_ = expected(dels), got(r["changes"])
        R["hand_check"][tag] = {"expected": e, "change_set": g_, "equal": e == g_}
        log("hand check", tag, e == g_)

    # ---- 4. replay check, trials, reduction --------------------------------------------------------------------
    def apply_and_ask(changes: list[Change], subset: list[int], qs: dict[str, str]) -> dict[str, list[str]]:
        conn.autocommit = False
        try:
            apply_a(conn, changes, subset)
            return ask_relate(conn, qs)
        finally:
            conn.rollback()
            conn.autocommit = True

    def replay_ok(r: dict[str, Any]) -> bool:
        ch = r["changes"]
        conn.autocommit = False
        try:
            apply_a(conn, ch, range(len(ch)))
            ok = canonical(snapshot(conn), keyer) == canonical(r["s1"], keyer)
        finally:
            conn.rollback()
            conn.autocommit = True
        return ok and counts(conn) == base_counts

    R["replay_check"] = {"first": replay_ok(first), "revised": replay_ok(rev)}
    log("replay", R["replay_check"])

    rng = random.Random(a.seed)
    ch = first["changes"]
    times: list[float] = []
    bad_restore = 0
    t_all = time.perf_counter()
    for _ in range(a.trials):
        k = rng.randint(1, len(ch))
        sub = closure_a(rng.sample(range(len(ch)), k), ch)
        t = time.perf_counter()
        conn.autocommit = False
        try:
            apply_a(conn, ch, sub)
            ask_relate(conn, PINNED)
        finally:
            conn.rollback()
            conn.autocommit = True
        if counts(conn) != base_counts:
            bad_restore += 1
        times.append((time.perf_counter() - t) * 1000)
    wall = time.perf_counter() - t_all
    times.sort()
    R["trials"] = {"n": a.trials, "seed": a.seed, "change_set_size": len(ch), "wall_s": round(wall, 3),
                   "trials_per_s": round(a.trials / wall, 1),
                   "p50_ms": round(statistics.median(times), 2), "p95_ms": round(times[int(0.95 * len(times)) - 1], 2),
                   "max_ms": round(times[-1], 2), "counts_restored": a.trials - bad_restore,
                   "what": "subset apply (closure_a) -> ask both in-slice pinned questions -> rollback -> count check"}
    log("trials", R["trials"])

    R["reductions"] = []
    for tag, r in (("first", first), ("revised", rev)):
        chs = r["changes"]
        for q in r["flipped"]:
            def flips(sub: list[int], chs: list[Change] = chs, q: str = q) -> bool:
                return apply_and_ask(chs, sub, {q: PINNED[q]})[q] != pre_answers[q]
            red = ddmin(len(chs), flips, lambda s, chs=chs: closure_a(s, chs))
            R["reductions"].append({"write": tag, "question": q, "change_set": len(chs), "kept": len(red.kept),
                                    "kept_changes": [chs[i].describe() for i in red.kept], "tests": red.tests,
                                    "seconds": round(red.seconds, 3), "one_minimal": red.one_minimal,
                                    "required_by_closure": [chs[i].describe() for i in red.required_by_closure]})
            log("ddmin", tag, q, len(chs), "->", len(red.kept), f"{red.seconds:.2f}s", "1-minimal", red.one_minimal)
    if counts(conn) != base_counts:
        raise SystemExit("scratch store counts changed after the reductions")
    conn.close()

    # ---- 5. no approval step in the spike -> drift check -> push --dry-run -> push -> parity -> re-push ----------------------
    approved = work / "approved.rl"
    shutil.copyfile(slice_rl, approved)
    ac = relate.connect(database=str(approved))
    run_write(ac, W_REV, params)
    approved_answers = ask_relate(ac, PINNED)
    ac.close()
    carried = [v.change for v in rev["verdicts"] if v.carried]
    assert len(carried) == len(rev["changes"]), "the revised write must have an empty push gap"
    scope = work / "push-scope.cypher"
    scope.write_text(scope_for(carried, rev["s1"], keyer))

    drift_answers_ok = ask_neo4j(db, PINNED) == pre_answers
    neo_before = neo4j_snapshot(db)
    canon_before = canonical(neo_before, keyer)
    outside_before = ask_neo4j(db, PINNED_OUTSIDE)

    plan, plan_s, plan_rc, plan_err = push(approved, scope, dry=True)
    rep, push_s, push_rc, push_err = push(approved, scope, dry=False)
    neo_after = neo4j_snapshot(db)
    canon_after = canonical(neo_after, keyer)
    landed = canon_diff(canon_before, canon_after)
    expected_landed = canon_diff(canon0, canonical(rev["s1"], keyer))
    parity = {q: ask_neo4j(db, {q: PINNED[q]})[q] == approved_answers[q] for q in PINNED}
    outside_after = ask_neo4j(db, PINNED_OUTSIDE)
    outside_same = {q: outside_before[q] == outside_after[q] for q in PINNED_OUTSIDE}
    rep2, push2_s, push2_rc, push2_err = push(approved, scope, dry=False)
    canon_after2 = canonical(neo4j_snapshot(db), keyer)
    R["push"] = {
        "approved_by": "none: the spike has no approval step (dryrun approve is not built yet)",
        "scope": scope.read_text(),
        "drift_check_pinned_equal_pre": drift_answers_ok,
        "dry_run": {"rc": plan_rc, "seconds": round(plan_s, 3), "totals": report_totals(plan), "report": plan,
                    "stderr": plan_err},
        "push": {"rc": push_rc, "seconds": round(push_s, 3), "totals": report_totals(rep), "report": rep,
                 "stderr": push_err},
        "whole_graph": {"landed": landed, "expected": expected_landed, "exact": landed == expected_landed,
                        "changes_landed": sum(len(v) for v in landed.values())},
        "parity": parity, "parity_ok": all(parity.values()),
        "outside_slice_unchanged": outside_same,
        "repush": {"rc": push2_rc, "seconds": round(push2_s, 3), "totals": report_totals(rep2), "report": rep2,
                   "stderr": push2_err, "neo4j_unchanged": canon_after2 == canon_after,
                   "noop": canon_after2 == canon_after and report_totals(rep2)["created"] == 0},
    }
    log("push", R["push"]["push"]["rc"], R["push"]["push"]["totals"], "exact", landed == expected_landed,
        "parity", parity, "outside unchanged", all(outside_same.values()), "re-push", R["push"]["repush"]["totals"],
        "noop", R["push"]["repush"]["noop"])

    # ---- 6. second window: a rehearsed delete pushed (must not propagate) + a parallel relationship ---------------
    if not a.skip_reset:
        R["reset_1"] = reset_neo4j()
        hold = work / "hold.rl"
        shutil.copyfile(slice_rl, hold)
        hc = relate.connect(database=str(hold))
        run_write(hc, W_FIRST, params)
        hc.close()
        olds = [pr["old"] for pr in params]
        q_old = ("MATCH (f:Flag) WHERE f.id IN $ids RETURN f.id, count { MATCH (f)--() } AS degree ORDER BY f.id")
        before_old = db.query(q_old, {"ids": olds}).values
        canon_b = canonical(neo4j_snapshot(db), keyer)
        rep_h, h_s, h_rc, h_err = push(hold, None, dry=False)   # the WHOLE store, the widest push there is
        after_old = db.query(q_old, {"ids": olds}).values
        landed_h = canon_diff(canon_b, canonical(neo4j_snapshot(db), keyer))
        R["delete_check"] = {
            "write": "first write (MERGE + DELETE) committed on a copy of the slice, then the whole store pushed",
            "push": {"rc": h_rc, "seconds": round(h_s, 3), "totals": report_totals(rep_h), "report": rep_h,
                     "stderr": h_err},
            "deleted_flags_on_neo4j_before": before_old, "deleted_flags_on_neo4j_after": after_old,
            "not_propagated": before_old == after_old and len(after_old) == len(olds),
            "landed_on_neo4j": {k: len(v) for k, v in landed_h.items()},
            "landed_detail": landed_h,
        }
        log("delete check", R["delete_check"]["not_propagated"], before_old, after_old, R["delete_check"]["landed_on_neo4j"])

        # parallel relationship (P7): a page pair with exactly one LINKS_TO on Neo4j gets a second one locally
        pair = db.query("MATCH (a:Page)-[r:LINKS_TO]->(b:Page) WITH a, b, count(r) AS n WHERE n = 1 "
                        "RETURN a.id, b.id ORDER BY a.id, b.id LIMIT 1").values[0]
        par_rl = work / "parallel.rl"
        stmt = (f"MATCH (a:Page {{id: {json.dumps(pair[0])}}})-[r:LINKS_TO]->(b:Page {{id: {json.dumps(pair[1])}}}) "
                "RETURN a, r, b")
        relate_cli("pull", "--from", str(ENV_FILE), "--query", stmt, "--database", str(par_rl))
        pc = relate.connect(database=str(par_rl))
        props_before = [list(x.values()) for x in pc.execute(
            "MATCH (:Page)-[r:LINKS_TO]->(:Page) RETURN properties(r)").fetchall()]
        pc.execute("MATCH (a:Page {id: $a}), (b:Page {id: $b}) CREATE (a)-[:LINKS_TO {anchor: 'dryrun-parallel'}]->(b)",
                   {"a": pair[0], "b": pair[1]})
        local_n = pc.execute("MATCH (:Page {id: $a})-[r:LINKS_TO]->(:Page {id: $b}) RETURN count(r) AS c",
                             {"a": pair[0], "b": pair[1]}).fetchall()[0]["c"]
        pc.close()
        q_pair = "MATCH (:Page {id: $a})-[r:LINKS_TO]->(:Page {id: $b}) RETURN properties(r) ORDER BY r.anchor"
        neo_pair_before = db.query(q_pair, {"a": pair[0], "b": pair[1]}).values
        rep_p, p_s, p_rc, p_err = push(par_rl, None, dry=False)
        neo_pair_after = db.query(q_pair, {"a": pair[0], "b": pair[1]}).values
        R["parallel_check"] = {"pair": pair, "local_links_to_after_create": local_n, "local_props_before": props_before,
                               "neo4j_before": neo_pair_before, "neo4j_after": neo_pair_after,
                               "push": {"rc": p_rc, "totals": report_totals(rep_p), "report": rep_p, "stderr": p_err},
                               "collapsed": local_n == 2 and len(neo_pair_after) == 1}
        log("parallel", R["parallel_check"]["collapsed"], neo_pair_before, "->", neo_pair_after)
        R["reset_2"] = reset_neo4j()
    db.close()

    # ---- verdict ----------------------------------------------------------------------------------------------
    g = {
        "pull_counts_match": R["pull"]["counts_match"],
        "diff_correct_hand_checked": R["hand_check"]["first"]["equal"] and R["hand_check"]["revised"]["equal"],
        "counts_restored_every_rollback": R["trials"]["counts_restored"] == a.trials
                                          and first["rollback_restored"] and rev["rollback_restored"],
        "trials_per_s_ge_50": R["trials"]["trials_per_s"] >= 50,
        "push_lands_with_parity": R["push"]["push"]["rc"] == 0 and R["push"]["parity_ok"]
                                  and R["push"]["whole_graph"]["exact"],
        "repush_noop": R["push"]["repush"]["noop"],
    }
    R["gate"] = g
    R["verdict"] = "GO" if all(g.values()) else (
        "FALLBACK GO candidate" if all(v for k, v in g.items() if k not in ("push_lands_with_parity", "repush_noop"))
        else "NO-GO candidate")
    R["finished"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    for r in (first, rev):
        r["changes"] = [c.to_json() for c in r["changes"]]
        r["verdicts"] = [{"change": v.change.describe(), "carried": v.carried, "reason": v.reason} for v in r["verdicts"]]
        r["post"] = {q: v for q, v in r["post"].items()}
        del r["s1"]
    R["rehearsals"] = {"first": first, "revised": rev}
    R["pre_answers"] = pre_answers
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    day = dt.date.today().isoformat()
    path = out / f"spike-{day}.json"
    path.write_text(json.dumps(R, indent=1, sort_keys=False, default=str) + "\n")
    log("verdict", R["verdict"], g, "->", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
