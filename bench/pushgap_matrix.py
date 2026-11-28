"""Measure push-gap rows live: one change per row, committed on its own copy of a pulled slice, pushed with Dry run's
flags and a keyed scope, then read back on Neo4j. Writes evidence/pushgap-matrix-<date>.json.

Needs the seeded Docker Neo4j and the pinned Relate CLI. It WRITES to that Neo4j (probe nodes and properties); reset
afterwards: docker compose down -v && docker compose up -d.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import relate

from dryrun import NEO4J_IMAGE, RELATE_VERSION
from dryrun.neo4j_http import DEFAULT_ENV, Neo4j, read_env
from dryrun.push import run_push, totals
from dryrun.tools import relate_cli, relate_cli_version

ROOT = Path(__file__).resolve().parents[1]
SLICE_Q = ("MATCH (t:Term) RETURN t; MATCH (c:Command {id: 'push'})-[r:HAS_FLAG]->(f:Flag) RETURN c, r, f; "
           "MATCH (p:Page {id: 'reference/cli/push'})-[r:DOCUMENTS]->(f:Flag {id: 'push-batch-size'}) RETURN p, r, f")

# row id, the change kind it exercises, the write, the push scope, the Neo4j read-back, what "carried" means
ROWS: list[dict[str, Any]] = [
    {"row": "NodeCreate-keyed", "write": "CREATE (:Term {id: 'dryrun-probe-term', term: 'probe'})",
     "scope": "MATCH (n:Term) WHERE n.id IN ['dryrun-probe-term'] RETURN n",
     "read": "MATCH (n:Term {id: 'dryrun-probe-term'}) RETURN count(n) AS v", "carried_if": 1},
    {"row": "LabelAdd-keyed", "write": "MATCH (f:Flag {id: 'push-batch-size'}) SET f:DryRunProbeLabel",
     "scope": "MATCH (n:Flag) WHERE n.id IN ['push-batch-size'] RETURN n",
     "read": "MATCH (n:Flag {id: 'push-batch-size'}) RETURN 'DryRunProbeLabel' IN labels(n) AS v", "carried_if": True},
    {"row": "RelPropSet-single", "write": "MATCH (:Command {id: 'push'})-[r:HAS_FLAG]->(:Flag {id: 'push-batch-size'}) "
                                          "SET r.dryrun_probe = 1",
     "scope": "UNWIND [['push', 'push-batch-size']] AS k MATCH (a:Command {id: k[0]})-[r:HAS_FLAG]->(b:Flag {id: k[1]}) "
              "RETURN a, r, b",
     "read": "MATCH (:Command {id: 'push'})-[r:HAS_FLAG]->(:Flag {id: 'push-batch-size'}) RETURN r.dryrun_probe AS v",
     "carried_if": 1},
    {"row": "PropRemove-keyed", "write": "MATCH (t:Term {id: 'store'}) REMOVE t.short",
     "scope": "MATCH (n:Term) WHERE n.id IN ['store'] RETURN n",
     "read": "MATCH (t:Term {id: 'store'}) RETURN t.short IS NULL AS v", "carried_if": True},
    {"row": "KeyChange", "write": "MATCH (t:Term {id: 'safe-mode'}) SET t.id = 'safe-mode-dryrun-probe'",
     "scope": "MATCH (n:Term) WHERE n.id IN ['safe-mode-dryrun-probe'] RETURN n",
     "read": "MATCH (t:Term) WHERE t.id IN ['safe-mode', 'safe-mode-dryrun-probe'] RETURN collect(t.id) AS v",
     "carried_if": ["safe-mode-dryrun-probe"]},
    {"row": "NodeCreate-missing-key", "write": "CREATE (:Term {term: 'dryrun-probe-nokey'})",
     "scope": "MATCH (n:Term) WHERE n.id IS NULL RETURN n",
     "read": "MATCH (t:Term {term: 'dryrun-probe-nokey'}) RETURN count(t) AS v", "carried_if": 1},
    {"row": "RelDelete", "write": "MATCH (:Page {id: 'reference/cli/push'})-[r:DOCUMENTS]->(:Flag {id: 'push-batch-size'}) "
                                  "DELETE r",
     "scope": "MATCH (n:Flag) WHERE n.id IN ['push-batch-size'] RETURN n",
     "read": "MATCH (:Page {id: 'reference/cli/push'})-[r:DOCUMENTS]->(:Flag {id: 'push-batch-size'}) RETURN count(r) AS v",
     "carried_if": 0},
]


def main() -> int:
    work = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/dryrun-pushgap-matrix")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    env = DEFAULT_ENV
    db = Neo4j(read_env(env))
    base = work / "slice.rl"
    p = relate_cli("pull", "--from", str(env), "--query", SLICE_Q, "--database", str(base))
    if p.returncode != 0:
        print(p.stderr)
        return 1
    out: dict[str, Any] = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                           "relate_db": getattr(relate, "__version__", RELATE_VERSION), "relate_cli": relate_cli_version(),
                           "neo4j_image": NEO4J_IMAGE, "pull": p.stdout.strip(),
                           "flags": "--rel-mode keyed --nodes-update add --rels-update add --unkeyed-labels skip", "rows": []}
    for row in ROWS:
        store = work / f"{row['row']}.rl"
        shutil.copyfile(base, store)
        c = relate.connect(database=str(store))
        c.execute(row["write"]).fetchall()
        c.close()
        before = db.query(row["read"]).scalar()
        scope = work / f"{row['row']}.scope.cypher"
        scope.write_text(row["scope"] + "\n", encoding="utf-8")
        res = run_push(env, store, scope, dry=False)
        after = db.query(row["read"]).scalar()
        carried = after == row["carried_if"]
        rec = {"row": row["row"], "write": row["write"], "scope": row["scope"], "neo4j_before": before,
               "neo4j_after": after, "carried": carried, "push_exit": res["exit"], "totals": totals(res["report"]),
               "stderr": res["stderr"].strip()[-400:]}
        out["rows"].append(rec)
        print(f"{row['row']:24} before={before!r:30} after={after!r:30} carried={carried} exit={res['exit']}")
    dst = ROOT / "evidence" / f"pushgap-matrix-{dt.date.today().isoformat()}.json"
    dst.write_text(json.dumps(out, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"wrote {dst.relative_to(ROOT)}; reset Neo4j now: docker compose down -v && docker compose up -d")
    return 0


if __name__ == "__main__":
    sys.exit(main())
