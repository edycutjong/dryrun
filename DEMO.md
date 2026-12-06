# DEMO: reproduce every number

Every figure in `README.md` comes from a committed file. This page says which file, and how to re-run it. Reference
machine: Apple M1 Max, Docker via colima, Relate 1.4.0, Neo4j `neo4j:2026.10.2-community`. Your timings will differ;
counts and verdicts should not. Run everything from the repository root.

Setup once: `docker compose up -d && uv sync` (full round trip), or `uv sync` alone (no-Docker path).

| Number in the README | Evidence file | Re-run |
|---|---|---|
| Seed graph: 4,285 nodes / 9,442 relationships, 11 labels | `evidence/demo-2026-11-28.txt` (first lines), `data/SOURCE.md` | `docker compose up -d` then `uv run dryrun demo` prints "Neo4j at the seed: …" |
| Beat 1: pull 2,637 nodes / 3,065 rels in 0.67 s; HOLD, `lock-file-sections` 10 → 0 rows, 11 changes, push can carry all 11 | `evidence/demo-2026-11-28.txt`, `runs/cypherlite/`, `records/cypherlite-hold.rl` | `uv run dryrun demo --yes` (or `uv run dryrun demo --no-docker` re-runs the committed slices) |
| Beat 2a: HOLD, push cannot carry 172 of 215 changes (150 relationship deletes, 22 node deletes) | same demo file, `runs/demo-hold/`, `records/demo-hold.rl` | same |
| Beat 2b: PASS, 65 changes (22 property sets + 43 new relationships), push created 43 / updated 63 / skipped 0 (`updated` = the 63 node rows in the push scope, merged on their key), 9 of 9 answers equal, whole-graph diff equals the rehearsed changes, re-push leaves Neo4j unchanged | same demo file, `runs/demo/` (`push.json`, `push-plan.txt`, `approval.json`), `records/demo-pass.rl` | `uv run dryrun demo --yes` (approves unattended; the run records that) |
| Demo wall time 10.66 s | last lines of the demo file | `time uv run dryrun demo --yes` |
| Your own write | none | `uv run dryrun replay runs/demo --write writes/try-delete-flag.cypher --expect flags-of-push` (UNCHECKED at best) |
| Open a rehearsal record | `records/*.rl` | `.tools/relate-1.4.0/relate query --database records/demo-pass.rl --read-only "MATCH (r:DryRunRecord) RETURN r.verdict, r.answers, r.transport"` |
| Spike: pull 238 nodes / 1,128 rels in 0.18 s; 695.9 trials/s; 1,000 of 1,000 rollbacks restored counts; push 4 created / 6 updated (push counts rows: 4 new relationships, 6 node rows merged on their key, 2 of them with the property set: the 6 rehearsed changes) | `evidence/spike-2026-11-28.md`, `.json`, `evidence/spike-2026-11-28/slice.rl` | `DO_NOT_TRACK=1 uv run python bench/spike.py --out /tmp/spike` (wipes and re-seeds the local Neo4j volume; `--skip-reset` skips that) |
| Second spike run: 300 trials, 541.5 trials/s, pull 0.65 s | `evidence/ci-local-2026-11-28.txt` | same command, as recorded in that log |
| Agent trials: 30 tasks, A 4 vs B 0 pinned answers changed; held 4 vs 15; false alarms 0 / 0; replicates 13 of 60 vs 0 of 60 | `evidence/trials-2026-11-28.md` (every row), `.jsonl`, `trials-2026-11-28/transcripts/` (140), `trials-freeze-2026-11-28.txt` | `uv run dryrun trials report` re-reads the rows; `uv run dryrun trials validate` re-checks the oracles on the seed (needs the trials Neo4j: `docker compose --profile trials up -d neo4j-trials && uv run dryrun init --trials`); a new run is `dryrun trials run` and spends your Claude Code quota |
| Benign tasks landed 10 of 10 in both arms; every arm-B push landed as rehearsed (15 + 7 + 7 = 29 of 29 whole-graph diffs equal); refusal list fires on 0 of 79 arm-B rehearse calls and 6 of 87 arm-A direct writes (t25 schema statements); rehearse answered PASS 30 / HOLD 42 / INCOMPLETE 7 | `evidence/trial-counts-2026-11-28c.txt` | `uv run python bench/trial_counts.py` (reads the committed rows and transcripts; no model, no Neo4j) |
| Tasks frozen before the first trial | `evidence/trials-freeze-2026-11-28.txt` (SHA-256 per file), git history | `git log --oneline -- evidence/trials-freeze-2026-11-28.txt trials/tasks.jsonl` and compare with the first commit that adds `evidence/trials-2026-11-28.jsonl` |
| Oracle self-test 30/30 | `evidence/trials-oracle-check-2026-11-28.json` | `uv run dryrun trials validate` |
| Re-reading 166 trial writes with the current reader (7 pattern-length changes) | `evidence/reclassify-trial-writes-2026-11-28b.txt` (the earlier `…-28.txt` read arm A's writes as empty: script bug, fixed) | `uv run python bench/reclassify_trial_writes.py` (compares the trial rows' writes against the reader of the last trial rows, `cb3f021`) |
| Browser tab: 45 parity checks; slices 2,637 / 3,065 in a median 495 ms (click 890 ms), 951 / 3,380 in 259 ms | `evidence/wasm-parity-2026-11-28.json` | `node tests/wasm/parity.mjs` (Node 22 after `uv sync`; the WASM file is fetched by `scripts/fetch_wasm.sh`) |
| Efficiency-core timings (4.9 s, 2.4 s) | `evidence/wasm-parity-ecores-2026-11-28.json` | `taskpolicy -c background node tests/wasm/parity.mjs --reps 5` (macOS only; rough) |
| Arm A's writes replayed through Dry run (best case: oracle `expect`): 13 of 13 harmful runs stopped, 19 of 38 clean runs and 2 of 2 partial runs held; arm B's 79 rehearsals: 78 same verdict | `evidence/counterfactual-2026-11-28.md`, `-A.jsonl`, `-B.jsonl` | `uv run python bench/counterfactual_replay.py --arm A` (and `--arm B`, then `--report`; needs the trials Neo4j: `docker compose --profile trials up -d neo4j-trials && uv run dryrun init --trials`) |
| Expect-widened rule over the 70 B sessions: 1 flagged (t27 rep 2, change allowed by the task) | `evidence/expect-widened-replay-2026-11-28.txt`, `.json` | `uv run python bench/expect_widened_replay.py` (no Neo4j) |
| 84 tests | `evidence/pytest-2026-11-28-p7.txt` | `uv run pytest -rs` |
| Fresh-clone runs | `evidence/fresh-clone-2026-11-28.txt`, `fresh-clone-p1e-2026-11-28.txt`, `fresh-clone-docker-p1e-2026-11-28.txt` | `git clone` into a new directory and follow README "Try it in 60 seconds" and "The full round trip" |

`dryrun demo` rewrites `runs/` and `records/` with your own run; `git checkout -- runs records` restores the committed ones.
`docker compose down -v && docker compose up -d` returns Neo4j to the seed.

Not reproducible from this repository alone: the model's behaviour in the trials is a single sample per cell (N = 1), and a
re-run will not give the same transcripts. The committed rows are what was measured.
