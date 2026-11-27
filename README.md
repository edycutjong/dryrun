# Dry run

**For the engineer whose agent writes Cypher to a production Neo4j graph, and for the agent:** before the write lands,
Dry run pulls the slice it can touch into Relate (`relate pull`), rehearses the write in a rolled-back Relate transaction,
shows which of the team's pinned questions would change their answers and which changes `relate push` could not carry,
then pushes only the approved, rehearsed state and re-asks the pinned questions on Neo4j.

Status: in development. The round trip is proven end to end on real data; the `dryrun` commands are being built.

## The round trip, measured (2026-11-28)

`evidence/spike-2026-11-28.md` (raw rows: `evidence/spike-2026-11-28.json`), on the Relate docs graph in
`neo4j:2026.10.2-community`, with Relate 1.4.0:

- `relate pull` of the write's slice: 238 nodes and 1,128 relationships in 0.18 s; Neo4j counts the same 238 / 1,128.
- An agent-style dedupe write (MERGE, then DELETE) rehearsed in a Relate transaction: 19 changes, 1 pinned answer changed,
  push cannot apply 15 of 19 (the deletes). Its additive revision: 6 changes, push can apply all 6.
- 1,000 rehearsal trials (subset apply → ask → rollback): 695.9 trials/s, counts restored after 1,000 / 1,000 rollbacks.
- Push of the approved state: exactly the 6 approved changes landed on Neo4j, pinned answers equal the rehearsal's,
  re-push changed nothing, and a rehearsed delete pushed with the whole store did not propagate.

## Run it

```bash
docker compose up -d neo4j && docker compose up seed     # Neo4j on 127.0.0.1:7484, seeded with the docs graph
bash scripts/install_relate.sh                           # Relate CLI 1.4.0 into .tools/ (signature-checked)
mkdir -p ~/.config/dryrun && (umask 077; printf 'NEO4J_URI=http://127.0.0.1:7484\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=dryrun-local-demo\n' > ~/.config/dryrun/neo4j.env)
DO_NOT_TRACK=1 uv run python bench/spike.py              # the measured round trip
uv run pytest -rs                                        # tests against real Relate (and Neo4j when it is up)
```

## Relate mode

**Mode:** single file. The pulled slice and every rehearsal record are `.rl` files; rehearsals run on a scratch byte copy.
**Path to the persistent store:** `evidence/spike-2026-11-28/slice.rl` (the spike's pulled slice).

Reused code is disclosed in `docs/DISCLOSURE.md`. Licence: Apache-2.0.
