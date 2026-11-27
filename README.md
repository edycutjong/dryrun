# Dry run

**For the engineer whose agent writes Cypher to a production Neo4j graph, and for the agent.** Dry run is designed to
run before the write lands. It will:

1. pull the slice of the graph the write can touch into Relate (`relate pull`);
2. rehearse the write in a Relate transaction that is rolled back;
3. show which of the team's pinned questions would change their answers, and which changes `relate push` could not carry;
4. push only the approved, rehearsed state, then re-ask the pinned questions on Neo4j.

**Status: in development.** The round trip is proven end to end on real data by a script (`bench/spike.py`). That spike
uses a hand-scoped slice and eight hard-coded pinned questions: two inside the slice, and six outside it that are
checked on Neo4j only. The `dryrun` commands (slice selection, the team's pinned
questions, approve, push) are being built.

## The round trip, measured (2026-11-28)

The figures below are from one run. Source: `evidence/spike-2026-11-28.md`, with raw rows in `evidence/spike-2026-11-28.json`. The run used the Relate docs
graph in a local Docker Neo4j (`neo4j:2026.10.2-community`), Relate 1.4.0, on an Apple M1 Max.

- **Pull.** `relate pull` of a hand-scoped slice (every `Flag` and `Command` node, plus the pages that document flags)
  copied 238 nodes and 1,128 relationships in 0.18 s. Neo4j counts the same 238 / 1,128 for the same query.
- **Rehearse.** An agent-style dedupe write (MERGE, then DELETE) was rehearsed in a Relate transaction. It made
  19 changes and changed 1 of the 2 pinned answers. Push cannot apply 15 of the 19 changes: they are deletes. The
  additive revision made 6 changes, and push can apply all 6.
- **Trials.** 1,000 rehearsal trials (apply a subset of the changes → ask → roll back) over the 19-change write ran at
  695.9 trials/s. Node and relationship counts were restored after 1,000 of 1,000 rollbacks.
- **Push.** The spike has no approval step yet: it pushed the additive revision without asking.
  - exactly the 6 rehearsed changes landed, checked by a canonical diff of the whole Neo4j graph;
  - both in-slice pinned answers on Neo4j equal the rehearsal's, and 6 pinned questions outside the slice did not change;
  - a re-push created 0 and left Neo4j's graph unchanged (its report still counts 10 identical `SET` updates).
- **Delete.** In one case, a rehearsed delete was committed to a copy of the slice and the whole copy was pushed with
  `--nodes-update add --rels-update add` (the flags every push in the spike uses). The delete did not propagate.

A second run (`evidence/ci-local-2026-11-28.txt`, 300 trials, no reset windows) also passed every gate, at 541.5 trials/s
with a 0.65 s pull.

## Use case

A coding agent edits a production-style Neo4j graph with Cypher. Dry run rehearses that write in a rolled-back Relate
transaction before it lands. The relationships that matter are the ones the write can touch and the team's pinned
questions read. In the spike these are `HAS_FLAG` (Command → Flag) and `DOCUMENTS` (Page → Flag) in the Relate docs graph.

## How it uses Relate

- **Mode:** single file.
- **Why this mode:** `relate pull` writes the slice into one `.rl` file. A byte copy of that file is the scratch store
  where each rehearsal runs in one transaction and is rolled back. `relate push --database <file>` pushes from a file
  the same way. A judge can open the committed file with plain `relate`.
- **What the graph models:** the Relate documentation graph: 4,285 nodes and 9,442 relationships across 11 labels
  (`Page`, `Section`, `Example`, `Term`, `Surface`, `CookbookRecipe`, `Command`, `Flag`, `Index`, `Capability`,
  `Problem`), with relationships such as `HAS_FLAG` and `DOCUMENTS`. Source and licence: `data/SOURCE.md`. The committed
  slice holds `Command` (14), `Flag` (108) and `Page` (116) nodes, with `HAS_FLAG` (73) and `DOCUMENTS` (1,055)
  relationships (counted with `relate query --read-only`).
- **Rehearsal records:** for now, the spike's JSON and Markdown in `evidence/`. Single-file `.rl` rehearsal records are
  being built.

## Setup and run

**Without Docker.** Read the committed slice with plain Relate. The file is opened read-only, so its bytes do not change:

```bash
bash scripts/install_relate.sh     # Relate CLI 1.4.0 into .tools/ (signature- and SHA-256-checked)
DO_NOT_TRACK=1 .tools/relate-1.4.0/relate query --database evidence/spike-2026-11-28/slice.rl --read-only \
  "MATCH (:Command {id:'push'})-[:HAS_FLAG]->(f:Flag) RETURN count(f) AS push_flags"     # 16
```

**With Docker** (Neo4j on 127.0.0.1:7484, seeded with the docs graph):

```bash
docker compose up -d neo4j && docker compose up seed
bash scripts/install_relate.sh
mkdir -p ~/.config/dryrun && (umask 077; printf 'NEO4J_URI=http://127.0.0.1:7484\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=dryrun-local-demo\n' > ~/.config/dryrun/neo4j.env)
uv run pytest -rs                                                        # real Relate; the Neo4j tests run when it is up
DO_NOT_TRACK=1 uv run python bench/spike.py --out /tmp/spike             # the measured round trip
uv run python bench/spike_report.py /tmp/spike/spike-$(date +%F).json    # renders the .md beside the JSON
```

`bench/spike.py` writes to the local Neo4j:

- it pushes the approved write;
- it then wipes and re-seeds the Neo4j volume twice (`docker compose down -v`) for the delete and parallel-relationship
  checks. Pass `--skip-reset` to skip those checks.

Without `--out`, it writes `evidence/spike-<date>.json` and overwrites that day's committed file.

## Where the data lives

- `evidence/spike-2026-11-28/slice.rl`: the slice `relate pull` produced in the measured run (238 nodes, 1,128 relationships).
- `data/docs-graph.seed.cypher`: what `docker compose up seed` loads into Neo4j.

## Licence and reuse

GitHub Actions jobs do not start on this account (a payment failure), so CI shows red on GitHub. The same steps were run
locally; the log is `evidence/ci-local-2026-11-28.txt`.


The code is licensed under Apache-2.0. The docs graph in `data/` is the Relate project's, and no separate licence is
stated for it (`data/SOURCE.md`). Files adapted from the author's sibling entry are listed in `docs/DISCLOSURE.md`.
