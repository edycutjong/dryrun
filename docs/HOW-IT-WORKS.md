# How Dry run works, in full

The README is the short version; this page keeps every rule, verdict condition and capability in full. Every measured number is in [`EVIDENCE.md`](EVIDENCE.md).

## The problem

A coding agent edits a production-style Neo4j graph with Cypher. The write can look right and still change an answer
nobody asked it to change. In the demo, "v1.2.0 renamed `.cypherlite` to `.relate`; fix the docs graph" as a bulk text
replace takes the pinned question `lock-file-sections` from 10 rows to 0, because the lock and writer files kept their old
names. And `relate push` carries only additive and replace changes, so a delete (or a key change or property removal) the
agent made on a local copy never reaches the remote graph.

## The solution

Rehearse first. Dry run answers two questions apart, and prints them apart:

- **answers axis:** which of the team's pinned questions change, and were they named in the request?
- **transport axis:** how many of the write's changes could `relate push` actually apply?

What the verdicts mean:

| Verdict | Meaning |
|---|---|
| **PASS** | a classified write, coverage of the slice complete, a non-empty change set, every changed pinned answer expected, replay and rollback checks pass, and push can carry every change |
| **HOLD** | a pinned answer changes that the request did not name, or push cannot carry some change (e.g. "push cannot carry 172 of 215 changes"), or the write failed or has an unsupported shape. Nothing is pushed |
| **INCOMPLETE** | the write or a pinned question reaches past the pulled slice (for example a boundary node whose degree in Neo4j exceeds its degree in the slice). It is never PASS, because the rehearsal did not see everything the write touches |
| **REFUSED** | the write is on the refuse list below, so it is never rehearsed or run |
| **UNCHECKED** | `replay`/the browser tab: the write passes on the slice, but there is no Neo4j to check coverage against, so the best verdict there is UNCHECKED, never PASS |

**Which slice is pulled, and when it is INCOMPLETE.** The pull statements are every pinned question's scope plus the
write's footprint (its labels, key-literal anchors and pattern length, read from the Cypher), in one `relate pull`
(`src/dryrun/slice.py`); the slice's node and relationship counts must equal Neo4j's for the same statements. The verdict
is INCOMPLETE (`src/dryrun/coverage.py`; clause 1 has a unit test in `tests/test_pull_timeout.py`; clauses 2–5 and the unplaced case each have a test in `tests/test_flow_neo4j.py`) when (1) a pinned answer on the
slice differs from Neo4j before the write; (2) a node the write can expand from, or a node its change set names, has fewer
relationships of a type the write names in the slice than in Neo4j; (3) a label the write binds without a key literal has
fewer nodes in the slice; (4) a key-literal anchor binds a different number of nodes; (5) a question's scope returns fewer
elements on the slice; or the reader cannot place a pattern of the write at all. A slice over 200,000 relationships or
50 MB is INCOMPLETE, never truncated.

**1-minimal, not "smallest".** For each changed answer Dry run reduces the write's change set with ddmin: removing any one
of the remaining changes no longer flips that answer. That set is 1-minimal. It is not necessarily the smallest such set.

**What push cannot carry.** `relate push` never deletes nodes or relationships on the remote, cannot remove properties under
`--nodes-update add`, can collapse parallel relationships under keyed relationship modes, skips unkeyed labels (this rule is from the push reference, not measured here), and with `--updated-at` skips rows the
remote has newer (Dry run does not pass that flag and does not classify it), and cannot change a merge key (a re-keyed node
is a new node to push). Dry run pushes with `--nodes-update add --rels-update add` so that a push never removes a property
that exists only on Neo4j; the price is that a property removal cannot be carried. Dry run classifies every rehearsed
change against these rules and reports "push cannot apply N of M changes" instead of routing a delete through push.
Before it pushes, it checks that Neo4j still matches the pull for everything the push will send and that the pinned
answers have not moved; if they have, it holds (`drift_check` in `src/dryrun/push.py`). There is no lock between that check
and the push, so it assumes one writer at a time. Every figure here is from the 4,285-node docs graph; the whole-graph
diff after a push reads the whole graph, which suits that scale, not a large production graph.

**What it refuses (a write's statement, before it runs).** `LOAD CSV`; `CALL { … } IN TRANSACTIONS`; `USE`; `CALL` of a
procedure (APOC and `db.*` differ between engines); schema and admin statements (`CREATE/DROP INDEX`, `CONSTRAINT`,
`DATABASE`, `USER`, `ROLE`, `SHOW`, `GRANT`, `ALTER` …); and non-deterministic functions (`rand()`, `uuid()`,
`timestamp()`, a temporal constructor with no argument, `.realtime()`/`.statement()`/`.transaction()`). A read is not
rehearsed as a write: `query_type` and `EXPLAIN` decide read versus write. The rehearsal runs the write in Relate's
Cypher, which differs from Neo4j's in places (Relate's "Differences from Neo4j" reference): a write Relate cannot parse
or run holds as an unsupported shape, never PASS, and Dry run does not translate between the two. No test yet runs the
trial writes on both engines and compares the results.

## How it uses Relate (the listing template, answered)

- **Use case:** rehearse an agent's Cypher write against the part of a Neo4j graph it can touch, before it lands, and
  report which pinned answers would change and which changes `relate push` could not carry.
- **Mode:** single file.
- **Why this mode:** `relate pull` writes the slice into one `.rl` file. A byte copy of that file is the scratch store
  where each rehearsal runs in one transaction and is rolled back. `relate push --database <file>` pushes from a file
  the same way. A judge can open the committed file with plain `relate`.
- **What the graph models:** the Relate documentation graph: 4,285 nodes and 9,442 relationships across 11 labels
  (`Page`, `Section`, `Example`, `Term`, `Surface`, `CookbookRecipe`, `Command`, `Flag`, `Index`, `Capability`,
  `Problem`), with relationships such as `HAS_FLAG` and `DOCUMENTS`. Source and licence: `data/SOURCE.md`. Each run pulls
  its own slice: `runs/demo/slice.rl` holds 951 nodes and 3,380 relationships (`runs/demo/pull.json`); the spike's
  hand-scoped slice, `evidence/spike-2026-11-28/slice.rl`, holds `Command` (14), `Flag` (108) and `Page` (116) nodes with
  `HAS_FLAG` (73) and `DOCUMENTS` (1,055) relationships.
- **Rehearsal records:** one single-file `.rl` per run (`records/*.rl`): a byte copy of the pulled slice plus
  `DryRun*` nodes for the write, the pinned questions before and after, every change with its push verdict, and a
  1-minimal set of changes that flips each changed answer, connected as a decision trace:
  `(:DryRunRecord)-[:REHEARSED]->(:DryRunWrite)-[:ASKED]->(:DryRunQuestion)` and
  `(:DryRunWrite)-[:MAKES]->(:DryRunChange)-[:FLIPS]->(:DryRunQuestion)` (`FLIPS` links the 1-minimal changes). Open one
  read-only: `.tools/relate-1.4.0/relate query --database records/demo-pass.rl --read-only "MATCH (r:DryRunRecord) RETURN r.verdict, r.answers, r.transport"`,
  or walk the trace: `.tools/relate-1.4.0/relate query --database records/cypherlite-hold.rl --read-only "MATCH (:DryRunWrite)-[:MAKES]->(c:DryRunChange)-[:FLIPS]->(q:DryRunQuestion) RETURN q.id, count(c)"`
  (`lock-file-sections`, 1). The trace covers the rehearsal; who approved and how it landed are in the run's
  `approval.json` and `push.json`. `scripts/install_relate.sh` puts the CLI at `.tools/relate-1.4.0/relate`, not on PATH:
  use that path. No Relate CLI? See [`JUDGE.md`](../JUDGE.md) for the install line and a `uv run python` one-liner.
- **Where the data lives:** `data/docs-graph.cypher` (the docs graph; `data/docs-graph.seed.cypher` is what the Neo4j seed
  loads), `runs/<run>/slice.rl` (each pulled slice), `records/*.rl` (one rehearsal record per run), all committed.

## Relate integration: seven capabilities

Relate is the engine. A Neo4j explicit transaction can also run a write, re-ask queries and roll back, but it does so on
the production database, taking Neo4j's write locks for each rehearsal and each reduction trial; Dry run runs every rehearsal and every
delta-debugging trial in a Relate transaction on a pulled copy, in-process, and only an approved PASS goes back through
`relate push`. (There is no measured speed comparison against Neo4j transactions.) Why push the state instead of re-running
the approved Cypher on Neo4j? Push carries what the rehearsal computed, so what lands is what was rehearsed (every arm-B
push in the trials: 29 of 29 whole-graph diffs equal); re-running the text would be a second, unrehearsed execution on a
live graph. The price is the push gap: deletes, re-keys, property removals and the other rows below end HOLD (6 of the 7
tasks Dry run held that the agent alone landed cleanly). Seven capabilities: six in the core flow, and Relate WASM, which re-runs the same checks in the browser tab:

1. **`relate pull`** copies the slice the write and the pinned questions reach (every question's scope plus the write's footprint) into a fresh single-file `.rl` (`src/dryrun/slice.py`); the demo
   (`runs/cypherlite/`) pulled 2,637 nodes / 3,065 relationships in 0.67 s, and Neo4j counts the same for the same statements.
2. **Embedded transactions** (`relate-db` with `autocommit = False` … `rollback()`) on a byte copy of the slice: one
   rehearsal, and every delta-reduction trial, runs in a transaction that is rolled back (`src/dryrun/rehearse.py`,
   `ddmin.py`, `changeset.py`). In the spike, node and relationship counts were restored after 1,000 of 1,000 rollbacks.
3. **`query_type` and `EXPLAIN`** classify a statement as read or write before anything runs (`classify` in `src/dryrun/rehearse.py`, with the token guard in `src/dryrun/cypher.py`).
4. **The MCP read/write split:** an agent in the "with" arm reads through Relate's own MCP server
   (`relate serve --database <pulled copy> --mcp stdio --read-only`) and writes only through Dry run's MCP tools
   `rehearse`, `push` (an approved PASS only) and `verify`; it never gets a raw write tool to Neo4j
   (`src/dryrun/mcp_server.py`, `trials/mcp-B.json`). The gate holds only if the agent's write paths are these tools: an
   agent with a shell could run `dryrun approve --yes` itself. In the trials Claude Code ran with its built-in tools off
   (`--tools ""`, `--strict-mcp-config`, one `--allowedTools` list per arm: `claude_cmd()` in `src/dryrun/trials.py`).
5. **`relate push`** of the approved state only, with the merge keys `relate pull` carried across (`src/dryrun/push.py`).
   `dryrun approve` accepts only a PASS and, without `--yes`, only from a person at a terminal; `dryrun push` refuses a run
   with no approval, an approval bound to another record, or a write changed since approval (`tests/test_core.py`,
   `tests/test_flow_neo4j.py`). No measured push so far had a person approving it: the demo used `--yes`, the trials the
   auto-on-pass policy, the spike no approval step (its JSON labels the push `approved_by: "--yes (unattended spike)"`), and each is recorded as such. After a push, the pinned questions are
   re-asked on Neo4j and a canonical diff of the whole Neo4j graph must equal exactly the rehearsed changes.
6. **Relate WASM** runs the same rehearsal and diff in the browser tab (`site/try/`).
7. **A single-file `.rl` rehearsal record** per run (`records/*.rl`) that plain `relate` opens read-only.

## Running it, in full

### Prerequisites

`uv` for the no-Docker path; Docker (or colima) for the full round trip against a seeded Neo4j. Every `relate` process runs with `DO_NOT_TRACK=1`.

### Installation and run

**Without Docker** (needs `uv`; `relate-db` comes from PyPI; no Neo4j, no Relate CLI).
It re-runs the three committed rehearsals from their committed slices and compares them with the recorded runs. Push is
shown as the recorded `relate push --dry-run` plan, labelled as a plan:

```bash
uv sync
uv run dryrun demo --no-docker
uv run dryrun replay runs/demo --write writes/try-delete-flag.cypher --expect flags-of-push   # rehearse your own write
```

`replay --write` cannot check coverage against Neo4j, so its best verdict is `UNCHECKED`, never `PASS`.

**With Docker, the full round trip** (Neo4j on 127.0.0.1:7484, seeded with the docs graph). `dryrun demo` writes the
credentials file if it is missing, installs the pinned Relate CLI if it is missing, and waits for the seed:

```bash
docker compose up -d          # the first run downloads neo4j:2026.10.2-community (1.07 GB unpacked on the reference machine)
uv sync --extra mcp           # --extra mcp adds the MCP server; plain `uv sync` is enough for the CLI
uv run pytest -rs             # 84 tests on real Relate, the seeded Neo4j and Relate WASM (Node ≥ 20); they only read Neo4j, so run them first
uv run dryrun demo            # asks APPROVE? before the push; --yes approves unattended and is recorded as such
docker compose down -v && docker compose up -d     # back to the seed
```

After a demo push the 6 tests that need the seed skip and say so; reset first to run them again. **Connect an agent:** an
MCP client config like [`trials/mcp-B.json`](../trials/mcp-B.json) starts Relate's read-only server on a pulled copy beside
`uv run dryrun mcp` (stdio: `rehearse`, `push`, `verify`). With the default `--approval human`, the agent's `push` goes
through only after a person runs `dryrun approve <run>`.

`dryrun demo` rewrites `runs/` and `records/` with your own run (`git checkout -- runs records` restores the committed
ones). Step by step: `dryrun pull --write W --out RUN`, `dryrun rehearse RUN [--expect ID…]` (exit 0 PASS, 3 HOLD,
4 INCOMPLETE, 5 REFUSED, 6 UNCHECKED from `replay --write`; 2 for a refused pull, approve or push; 8 when Neo4j does not answer; a write still running after `--write-timeout`, default 60 s,
ends HOLD; a pull still running after `DRYRUN_PULL_TIMEOUT`, default 120 s, ends INCOMPLETE and its queries are stopped on Neo4j), `dryrun approve RUN`, `dryrun push RUN`, `dryrun verify RUN` (exit 1 on a parity mismatch, with the rows on
each side in `RUN/parity-mismatch.json` and a `.rl` repro beside it). The last full run: `evidence/pytest-2026-11-28-p7.txt`. With colima, clone under your home directory: by default colima mounts only `$HOME` into its VM, and the
seed service's bind mounts may arrive empty otherwise.

The spike (`bench/spike.py`) still runs:

```bash
DO_NOT_TRACK=1 uv run python bench/spike.py --out /tmp/spike             # the measured round trip
uv run python bench/spike_report.py /tmp/spike/spike-$(date +%F).json    # renders the .md beside the JSON
```

`bench/spike.py` writes to the local Neo4j:

- it pushes the approved write;
- it then wipes and re-seeds the Neo4j volume twice (`docker compose down -v`) for the delete and parallel-relationship
  checks. Pass `--skip-reset` to skip those checks.

Without `--out`, it writes `evidence/spike-<date>.json` and overwrites that day's committed file.


## Project structure

- `runs/cypherlite/`, `runs/demo-hold/`, `runs/demo/`: each run's pulled `slice.rl`, the pull statements, coverage,
  rehearsal, and (for `runs/demo/`) the approval, push scope, push plan and push report.
- `records/cypherlite-hold.rl`, `records/demo-hold.rl`, `records/demo-pass.rl`: the rehearsal records.
- `evidence/spike-2026-11-28/slice.rl`: the slice `relate pull` produced in the measured run (238 nodes, 1,128 relationships).
- `data/docs-graph.seed.cypher`: what `docker compose up seed` loads into Neo4j.
- `src/dryrun/`: the core (`slice`, `rehearse`, `verdict`, `pushgap`, `ddmin`, `push`, `mcp_server`, `trials`).
- `trials/`: the 30 frozen tasks and oracles; `site/`: the browser tab and the evidence page.
