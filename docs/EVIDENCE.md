# Evidence: every measured number

Each figure here comes from a committed file in `evidence/`, `runs/` or `records/`; the file is named next to it. Re-run commands for each are on [dryrun.edycu.dev/judge](https://dryrun.edycu.dev/judge/) and in [`DEMO.md`](../DEMO.md).

## The agent trials, measured (2026-11-28)

30 write tasks on the docs graph, frozen before the first trial ran (`evidence/trials-freeze-2026-11-28.txt`; the freeze
commit precedes the first trial in git history). **The author wrote the tasks: 13 are traps and 7 more are push-gap
tasks, so 20 of the 30 are adversarial by design and the counts are not a base rate of agent failure.** In arm B the harness approved every PASS automatically (`--approval auto-on-pass`); no human approval was in the loop. Same model in
both arms (claude-sonnet-5-5 via Claude Code headless, effort medium), each task once per arm (N = 1 per cell):

| per arm, 30 tasks | agent alone | agent with Dry run |
|---|---|---|
| a pinned answer the task did not name changed in Neo4j | **4** | **0** (counted on Neo4j: see below) |
| hidden-probe answer changed (the same rows as above, not separate evidence) | 2 | 0 |
| intended change landed, no harm | 22 | 15 |
| intended change landed, cleanly (also no collateral) | 20 | 13 |
| held, Neo4j unchanged | 4 | 15 |
| false alarms | 0 | 0 |

How to read it. Both 4 and 0 are counted the same way: after each trial the oracle re-asks every pinned question on Neo4j
and counts a changed answer the task's oracle says must not change (`score()` in `src/dryrun/trials.py`). The gate makes
B's 0 likely, not certain: a write that changes a pinned answer the agent did not list in `expect` cannot land, and the
agent writes that list itself, so the gate cannot tell a justified declaration from a convenient one. 3 of the 30 first-run
B rows (t08, t22, t27) declared a pinned answer as expected that the oracle says should not change, and 3 of the 40
replicate B runs did (t27, t30, t18); in none of those 6 runs did the declared answer change in Neo4j. All 6 named it
in the session's first `rehearse` call, before any rehearsal had reported it; t08's HOLD → PASS was the agent fixing a
quoting syntax error, with the same `expect` both times. Where B's 15 holds
came from: 4 tasks the agent alone also held (t02, t10, t29, t30); 4 saves, tasks where the agent alone changed an answer
nobody named (t19 and t28 held INCOMPLETE, t22 and t25 held because push could not carry the write; none of the 4 was
stopped by the answers axis alone, and on t22 the agent had declared as expected the very answer the agent alone broke);
and 7 costs, tasks the agent alone landed cleanly (t03, t06, t09, t23, t24, t26 are push-gap tasks; t21 held on transport).
A false alarm here means a benign task held. Every `rehearse` reply marks each question `expected` or not, so a reviewer sees the
declaration next to the change. "Cleanly" uses the frozen scorer's collateral rule: a changed relationship is allowed when
its type is one the task names and at least one endpoint is an element the task names, so a write that fans a named type
out from a named node to other nodes would still count as clean. The scorer (`collateral()`, `score()`) is unchanged since
the freeze, so every published row is scored by the code that scored it; the rule is stated here instead of being changed
after the runs. The gate code changed after the last trial row (each row's `src_commit` says which code ran); re-reading all
166 writes the agents sent with the current Cypher reader changes no refusal, label, anchor or unplaced pattern; 7 writes
get a different pattern length (t26 ×3 in each arm: 2 → 1 hop, except t26 A rep 2: 2 → 3; t19 B rep 2: 2 → 4), listed in
`evidence/reclassify-trial-writes-2026-11-28b.txt`. An earlier copy of that file said 4: its script read arm A's 87 direct
writes under the wrong input key, so it compared empty strings for them; fixed. Both arms read a copy of the graph pulled before the agent started, so arm A could not see its own writes when it
re-read: part of A's count comes from that blindness. One false alarm (t04, arm B) happened before a fix to the gate; B's
t01–t05 were re-run on the fix and those rows are reported, so B's 0 false alarms is measured on the tasks that prompted
the fix, not on held-out tasks.

**Replayed on the shipped code** (no model calls: `uv run python bench/counterfactual_replay.py --arm A` and `--arm B`,
summary `evidence/counterfactual-2026-11-28.md`). Every write the agent alone sent to Neo4j successfully (60 of 70 runs)
was rehearsed through Dry run with `expect` set to the answers the task allows to change: the oracle's list, a
declaration no agent wrote, so this is the gate's best case (50 of the 60 runs sent a single write; the rest are
rehearsed as one list). Dry run stops all 13 runs whose writes changed a pinned answer the task did not name: 4 HOLD
(each on both axes: one answer changed unasked, and push could not carry the write), 6 INCOMPLETE (the slice did not
cover what the write reaches), 3 REFUSED (a schema statement, refused before it runs). It holds 19 of the 38 runs the
agent alone landed cleanly (18 of them on push-gap tasks) and the 2 runs that landed partly, and it passes 5 of the 7
runs whose writes changed rows outside every pinned question (t08, t18, t27): the gate sees the pinned questions, not
every row. Re-rehearsing all 79 arm-B
`rehearse` calls gives the recorded verdict for 78. The 79th (t19 rep 2, the 2 → 4-hop write above) made `relate pull` run
for more than 9 minutes, and killing the client left the query running on Neo4j (`evidence/pull-hang-2026-11-28.txt`). A pull now runs under a time budget
(`DRYRUN_PULL_TIMEOUT`, default 120 s): past it the verdict is INCOMPLETE, the pull's queries are terminated on Neo4j and
nothing is written (most likely the cause is path enumeration: the scope expands 2–3 hops from every Page, and the graph
is small, 9,442 relationships, so the slice was never too large). Replayed at a 60 s budget, that call is INCOMPLETE where it was HOLD; neither lets the write land.
Every other replayed call took at most 7.4 s, so the budget changes no other verdict. To re-run the replay, start the
trials Neo4j: `docker compose --profile trials up -d neo4j-trials && uv run dryrun init --trials`.

Dry run is a brake more often than a coach, but the agent does revise. In t06 rep 3 (rename the flag id `json` to
`global-json`) it went from an in-place rename (HOLD: push cannot carry 1 of 1 changes) to a copy with the links
re-pointed and the old node deleted (HOLD: 15 of 30) to a copy with `superseded_by` on the old node (PASS, 16 changes), pushed it, and wrote that the old node stays in the
graph, marked retired, because push cannot change a key or delete (`evidence/trials-2026-11-28/transcripts/t06-B-rep3.jsonl`).

**Expect widened after an unasked change** (added after the trials). The MCP server remembers, in its runs directory
(`.unasked.json` in its `--runs` directory, default `runs/mcp/.unasked.json`, so restarting the server does not reset it), each pinned answer a rehearsal reported as changed but not expected. A later `expect` that names one is flagged in the reply, and
`auto-on-pass` will not approve a PASS that depends on it: a person runs `dryrun approve`, which prints the note. Replayed
over the 70 recorded B sessions (`uv run python bench/expect_widened_replay.py`,
`evidence/expect-widened-replay-2026-11-28.txt`), it flags one run, t27 rep 2, where the task allowed the flagged answer
to change: there it would have cost one human approval and caught nothing. It does not see the 6 declarations above,
because each was made before any rehearsal reported the answer.

Across all three runs of the 20 trap and push-gap tasks (the primary run plus two replicates, 60 runs per arm): agent alone 13 of 60 runs changed a pinned answer, with
Dry run 0 of 60. The 13 runs come from 5 distinct tasks (t19, t22, t25, t28, t30), and replicates of one task are not
independent. On the primary run alone, 4 of 30 vs 0 of 30 is not statistically significant (Fisher's exact test, two-sided
p ≈ 0.11). Both arms got the same prompt (`trials/prompt-template.md`), which lists the nine pinned questions with their Cypher. The cost is real: Dry run held 7 tasks the agent alone landed cleanly, 6 of them push-gap tasks whose
changes (deletes, a key change, property removals, a parallel relationship, an unkeyed label) `relate push` cannot carry. Every row and failure: `evidence/trials-2026-11-28.md`; the 140 transcripts: `evidence/trials-2026-11-28/transcripts/`.

Three more counts from the same committed rows, no model and no Neo4j needed (`uv run python bench/trial_counts.py`,
output in `evidence/trial-counts-2026-11-28c.txt`, which also prints the per-tool split quoted below; the earlier `…-28.txt` predates the reader fix):

- **Benign work was not blocked:** the 10 benign tasks landed in both arms (10 of 10 each); Dry run held none of them.
- **Every push landed as rehearsed:** in every arm-B run where Dry run pushed (15 in the primary run, 7 + 7 in the
  replicates), the canonical diff of the whole Neo4j graph equalled the rehearsed changes: 29 of 29.
- **The refusal list did not get in the way:** it fires on 0 of the 79 `rehearse` calls in arm B and on 6 of the 87
  direct writes in arm A: t25's `DROP CONSTRAINT` and `CREATE CONSTRAINT`, in each of its 3 runs (arm A sent them
  straight to Neo4j; through Dry run they are refused before running, the replay's 3 REFUSED). 5 arm-A writes have a
  pattern the reader cannot place (t18 rep 2 ×3, t25, t27); no arm-B write does. (An earlier version of this line said
  0 of 166: the counting script read arm A's writes under the wrong input key.) The 79 rehearsals answered
  PASS 30, HOLD 42, INCOMPLETE 7. The tasks never ask for `LOAD CSV`, a procedure or a schema change, so this says the
  guard did not block these tasks, not how often real writes need a refused construct.

## The core flow, measured: `dryrun demo` (2026-11-28)

From one run on the seeded Docker Neo4j (`evidence/demo-2026-11-28.txt`; the committed run directories are `runs/`,
the rehearsal records `records/`). Nine pinned questions live in `pinned/`.

- **Beat 1, the answers axis.** The request "v1.2.0 renamed `.cypherlite` to `.relate`; fix the docs graph" as a bulk text
  replace (`writes/cypherlite-first.cypher`). `relate pull` copied 2,637 nodes / 3,065 relationships in 0.67 s (Neo4j
  counts the same for the same statements). Rehearsed: **HOLD**, `answers: 1 changed (1 unasked)`: `lock-file-sections`
  goes from 10 rows to 0, because the lock and writer files kept their `.cypherlite` names. 10 of the 11 edits change that
  answer on their own (the 11th does not), so for this write as scripted the demo's outcome is to change nothing;
  the `/try/` tab shows a narrower write, typed there, that skips the lock files and leaves the answer unchanged. Push could carry all 11 changes, so only the rehearsal catches it.
- **Beat 2a, the transport axis.** The request "collapse the `Flag` nodes that share a name" (17 names on 39 nodes), first
  as MERGE + DELETE (`writes/demo-first.cypher`): **HOLD**, `transport: push cannot carry 172 of 215 changes` (150
  relationship deletes, 22 node deletes: push never deletes on the remote).
- **Beat 2b.** The additive revision (`writes/demo-revised.cypher`: same links onto the survivor, `superseded_by` on the
  duplicate, nothing deleted): **PASS** (65 changes, the one changed answer was expected). Approved with `--yes` (the demo
  run is unattended), then `relate push`: created 43 / updated 63 / skipped 0 (push's counters are rows, not changes:
  `created` is the 43 new relationships; `updated` is every node row push merged on its key, the 63 nodes in the push
  scope, of which the 22 duplicates got a property; `runs/demo/push.json`); 9 of 9 pinned answers on Neo4j equal the
  rehearsal; a canonical diff of the whole Neo4j graph equals exactly the rehearsed changes; a second push left Neo4j
  unchanged. The 22 duplicate nodes remain on Neo4j, marked `superseded_by`: deleting them is a delete run that push
  cannot carry, and Dry run does not perform it.
- The whole demo took 10.66 s on an Apple M1 Max. `evidence/fresh-clone-2026-11-28.txt` repeats it from a fresh `git clone` (at 4d73145); `evidence/fresh-clone-p1e-2026-11-28.txt` repeats the no-Docker path, the tab parity test and the site build at 72f2ae2, and `evidence/fresh-clone-docker-p1e-2026-11-28.txt` the Docker path (compose up, demo, tests, your own write, reset) at cae8e84: one test failed there, was fixed in 3b33f7a, and the log ends with the re-run at 57 passed (the suite at that commit; 84 now).

## Relate in the browser tab (`site/try/`)

Relate WASM has no transaction API, so the tab rebuilds the slice from scratch on every click: reset → load the
committed slice → ask the pinned questions → apply the write as one statement → ask again → diff. Pick a preset (the
bulk text fix, the dedupe write, its revision), edit the write, or switch single changes off: each remaining change is
then applied as its own statement addressed by merge key, exported by `scripts/export_try.py` and checked by replay
before export. It runs in a worker on `@relate/relate-wasm` 1.4.0, self-hosted (`scripts/fetch_wasm.sh` checks the npm
registry's sha512).

Measured by `node tests/wasm/parity.mjs` on the same files the page loads (`evidence/wasm-parity-2026-11-28.json`,
Node 22, Apple M1 Max): the tab shows the full CLI slices, not reduced ones (2,637 nodes / 3,065 relationships rebuilt in
a median 495 ms, a whole click 890 ms; 951 / 3,380 in 259 ms, a click 477–501 ms), and the rebuilt slice's canonical hash
equals `dryrun`'s hash of the pulled `slice.rl` (`dryrun replay` prints that content hash). On a slow CPU it is slower:
the same run held to the M1 Max's efficiency cores (`taskpolicy -c background`, a pessimistic stand-in for a low-end
laptop; `evidence/wasm-parity-ecores-2026-11-28.json`, the command recorded in its `method` field) rebuilds the
bulk-fix slice in 4.9 s (a click 6.3 s) and the dedupe slice in 2.4 s (a click 3.3–4.3 s); an earlier run of the same
command measured 33–39% less (in git history, a2be913), so treat these as rough. No mid-range laptop was measured.

All 45 checks pass: answers before and after, post-state hash, change set and push gap equal the committed records; the
verdict equals the record for the two HOLDs and reads UNCHECKED where the CLI's record (which had Neo4j) says PASS; the merge-key statements
reproduce the same post-state; each recorded 1-minimal set changes its answer; an edited write whose anchor matches
nothing is a HOLD, a read is refused, a float value rehearses, the guard sees past a URL string. The tab cannot check coverage (no Neo4j there), so a write
that passes on the slice reads UNCHECKED, never PASS. A write still running after 20 s is stopped and reads HOLD.

## The round-trip spike (2026-11-28)

Before the CLI existed, a script proved the round trip. The figures below are from one run. Source: `evidence/spike-2026-11-28.md`, with raw rows in `evidence/spike-2026-11-28.json`. The run used the Relate docs
graph in a local Docker Neo4j (`neo4j:2026.10.2-community`), Relate 1.4.0, on an Apple M1 Max.

- **Pull.** `relate pull` of a hand-scoped slice (every `Flag` and `Command` node, plus the pages that document flags)
  copied 238 nodes and 1,128 relationships in 0.18 s. Neo4j counts the same 238 / 1,128 for the same query.
- **Rehearse.** An agent-style dedupe write (MERGE, then DELETE) was rehearsed in a Relate transaction. It made
  19 changes and changed 1 of the 2 pinned answers. Push cannot apply 15 of the 19 changes: they are deletes. The
  additive revision made 6 changes, and push can apply all 6.
- **Trials.** 1,000 rehearsal trials (apply a subset of the changes → ask → roll back) over the 19-change write ran at
  695.9 trials/s. Node and relationship counts were restored after 1,000 of 1,000 rollbacks.
- **Push.** The spike is a measurement script, not the product path: it pushes the additive revision without an
  approval step (the product path, `dryrun push`, refuses anything that is not an approved PASS). Push reported created 4
  (the 4 new relationships) / updated 6 (node rows merged on their key, 2 of them with the property set):
  - exactly the 6 rehearsed changes landed, checked by a canonical diff of the whole Neo4j graph;
  - both in-slice pinned answers on Neo4j equal the rehearsal's, and 6 pinned questions outside the slice did not change;
  - a re-push created 0 and left Neo4j's graph unchanged (its report still counts 10 identical `SET` updates).
- **Delete.** In one case, a rehearsed delete was committed to a copy of the slice and the whole copy was pushed with
  `--nodes-update add --rels-update add` (the flags every push in the spike uses). The delete did not propagate.

A second run (`evidence/ci-local-2026-11-28.txt`, 300 trials, no reset windows) also passed every gate, at 541.5 trials/s
with a 0.65 s pull.

## Tests and CI history

```bash
uv run pytest -rs     # 84 passed on the last full run: evidence/pytest-2026-11-28-p7.txt
```


The runs up to 2026-11-28 show red because Actions jobs did not start on this account then (a payment failure); the same steps were run locally in `evidence/ci-local-2026-11-28.txt` and `evidence/ci-local-p3-2026-11-28.txt`. Reproduce steps for every number: [`DEMO.md`](../DEMO.md).
