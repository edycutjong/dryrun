"""Render evidence/spike-<date>.md from the raw evidence/spike-<date>.json (every figure comes from the JSON).

    uv run python bench/spike_report.py evidence/spike-2026-11-28.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def yn(b: bool) -> str:
    return "yes" if b else "**no**"


def main(path: str) -> int:
    R = json.loads(Path(path).read_text())
    m, pl, tr, pu = R["machine"], R["pull"], R["trials"], R["push"]
    first, rev = R["rehearsals"]["first"], R["rehearsals"]["revised"]
    L: list[str] = []
    w = L.append
    w(f"# Round-trip spike — {R['started'][:10]}\n")
    w(f"Raw rows: `{Path(path).name}` (same run). Script: `bench/spike.py` (`DO_NOT_TRACK=1 uv run python bench/spike.py "
      f"--trials {tr['n']}`), started {R['started']}, finished {R['finished']}.\n")
    w(f"**Verdict: {R['verdict']}**\n")
    w("| Gate | Result |\n|---|---|")
    for k, v in R["gate"].items():
        w(f"| {k.replace('_', ' ')} | {yn(v)} |")
    w("\n## Environment\n")
    w("| | |\n|---|---|")
    for k in ("relate_cli", "relate_db", "neo4j_image", "neo4j_image_id", "neo4j_server", "docker_engine",
              "docker_context", "os", "cpu", "ram_bytes", "python"):
        w(f"| {k} | `{m.get(k)}` |")
    s = R["neo4j_counts_seed"]
    w(f"\nNeo4j seeded with the Relate docs graph (`data/docs-graph.seed.cypher`): {s['nodes']} nodes, {s['rels']} "
      f"relationships, {s['constraints']} uniqueness constraints.")
    for tag in ("reset_1", "reset_2"):
        if tag in R:
            w(f"{tag.replace('_', ' ')}: `docker compose down -v` + up + seed in {R[tag]['seconds']} s — "
              f"{'; '.join(R[tag]['seed_output'])}.")
    w("\n## 1. Pull\n")
    w(f"`relate pull --from neo4j.env --query bench/scopes/spike-slice.cypher --database slice.rl` → {pl['seconds']} s; "
      f"`{pl['stdout']}`.\n")
    w(f"| | slice (.rl) | Neo4j, same query |\n|---|---|---|\n| nodes | {pl['slice']['nodes']} | "
      f"{pl['neo4j_same_query']['nodes']} |\n| relationships | {pl['slice']['rels']} | {pl['neo4j_same_query']['rels']} |")
    w(f"\nConstraints in the slice: {pl['constraints_in_slice']}. Slice file: {pl['slice_bytes']} bytes, SHA-256 "
      f"`{pl['slice_sha256'][:16]}…`. Counts match: {yn(pl['counts_match'])}.\n")
    w("## 2. Rehearsal (scratch byte copy, one Relate transaction, `rollback()`)\n")
    w(f"Write parameters (two real `Flag` name groups that touch `push`; survivor = most `DOCUMENTS`, tie → lowest id): "
      f"`{json.dumps(R['write_params'])}`.\n")
    w("| Write | Change set | Counters agree | Rollback restored | Pinned answers changed | Push gap | ms |")
    w("|---|---|---|---|---|---|---|")
    for r in (first, rev):
        kc = ", ".join(f"{k} {v}" for k, v in r["kind_counts"].items())
        w(f"| {r['name']} | {kc} | {yn(r['counter_check_ok'])} | {yn(r['rollback_restored'])} | "
          f"{', '.join(r['flipped']) or 'none'} | {r['push_gap']} | {r['seconds'] * 1000:.1f} |")
    w("\n**Hand check** (the expected change set derived independently by Cypher on Neo4j, compared key by key):")
    for tag, hc in R["hand_check"].items():
        w(f"- {tag}: equal {yn(hc['equal'])}")
        for kind, keys in hc["expected"].items():
            w(f"  - {kind} ({len(keys)}): " + "; ".join(f"`{k}`" for k in keys))
    w(f"\nReplay check (every change replayed by element id on the pre-state reproduces the post-state): "
      f"first {yn(R['replay_check']['first'])}, revised {yn(R['replay_check']['revised'])}.\n")
    w("Push-gap verdicts, first write:")
    for v in first["verdicts"]:
        w(f"- {'carried' if v['carried'] else '**not carried**'}: `{v['change']}` — {v['reason']}")
    w("\n## 3. Trials\n")
    w(f"{tr['n']} trials over the first write's {tr['change_set_size']} changes ({tr['what']}), seed {tr['seed']}: "
      f"**{tr['trials_per_s']} trials/s** ({tr['wall_s']} s wall), p50 {tr['p50_ms']} ms, p95 {tr['p95_ms']} ms, "
      f"max {tr['max_ms']} ms. Node/relationship counts restored after {tr['counts_restored']}/{tr['n']} rollbacks.\n")
    w("## 4. Reduction (ddmin over the change set, 1-minimal re-check)\n")
    w("| Write | Question | Changes | Kept | Tests | Seconds | 1-minimal | Kept changes |\n|---|---|---|---|---|---|---|---|")
    for d in R["reductions"]:
        w(f"| {d['write']} | {d['question']} | {d['change_set']} | {d['kept']} | {d['tests']} | {d['seconds']} | "
          f"{yn(d['one_minimal'])} | " + "; ".join(f"`{k}`" for k in d["kept_changes"]) + " |")
    w("\n1-minimal means: removing any one kept change (and re-closing) no longer changes the answer. It is not a claim "
      "that no smaller set exists.\n")
    w("## 5. Approve → push → parity → re-push\n")
    w("Approval: none. The spike has no approval step; it pushes the revised write without asking (the `dryrun approve` "
      "step is not built yet). Drift check (pinned answers on Neo4j equal the slice's pre-write answers): "
      f"{yn(pu['drift_check_pinned_equal_pre'])}.\n")
    w("Push scope (generated):\n```cypher\n" + pu["scope"].strip() + "\n```")
    for tag in ("dry_run", "push", "repush"):
        p = pu[tag]
        t = p["totals"]
        w(f"- `{tag}`: exit {p['rc']}, {p['seconds']} s, report totals created {t['created']} / updated {t['updated']} / "
          f"skipped {t['skipped']}")
    wg = pu["whole_graph"]
    w(f"\nWhole-graph check (canonical export of all of Neo4j before vs after, diffed by merge key): exactly the approved "
      f"change set landed: {yn(wg['exact'])} ({wg['changes_landed']} canonical lines changed: "
      + ", ".join(f"{k} {len(v)}" for k, v in wg["landed"].items()) + ").")
    w("Parity (pinned answers on Neo4j after push = the rehearsal's post-state): "
      + ", ".join(f"{q} {yn(v)}" for q, v in pu["parity"].items()) + ".")
    w("Pinned questions outside the slice, asked on Neo4j before and after the push, unchanged: "
      + ", ".join(f"{q} {yn(v)}" for q, v in pu["outside_slice_unchanged"].items()) + ".")
    rp = pu["repush"]
    w(f"Re-push: created {rp['totals']['created']}, Neo4j canonical graph unchanged {yn(rp['neo4j_unchanged'])} → no-op "
      f"{yn(rp['noop'])}. (The report still counts {rp['totals']['updated']} rows as updated: push re-sends "
      "`SET n += row.props` with identical values.)\n")
    if "delete_check" in R:
        d = R["delete_check"]
        t = d["push"]["totals"]
        w("## 6. A rehearsed delete, pushed\n")
        w(f"{d['write']}. Push exit {d['push']['rc']}, {d['push']['seconds']} s, created {t['created']} / updated "
          f"{t['updated']} / skipped {t['skipped']}.")
        w(f"Deleted `Flag` nodes on Neo4j (id, degree) before: `{d['deleted_flags_on_neo4j_before']}`, after: "
          f"`{d['deleted_flags_on_neo4j_after']}` → delete not propagated: {yn(d['not_propagated'])}. What landed on "
          f"Neo4j: `{d['landed_on_neo4j']}` (the 4 created relationships; nothing removed).\n")
    if "parallel_check" in R:
        p = R["parallel_check"]
        w("## 7. A parallel relationship, pushed\n")
        w(f"Page pair `{p['pair']}` holds one `LINKS_TO` on Neo4j. The pulled pair got a second `LINKS_TO` "
          f"(`{{anchor: 'dryrun-parallel'}}`) locally ({p['local_links_to_after_create']} locally). After a whole-store "
          f"push, Neo4j holds `{p['neo4j_after']}` (before: `{p['neo4j_before']}`): collapsed into one "
          f"{yn(p['collapsed'])}; the parallel copy's properties were merged onto the existing relationship "
          f"(`SET r += row.props` under keyed mode without a relationship key).\n")
    out = Path(path).with_suffix(".md")
    out.write_text("\n".join(L) + "\n")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
