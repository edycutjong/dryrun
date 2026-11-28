# Counterfactual replay of the recorded trial writes

Code: 49b6031 plus the working-tree changes later committed as da1e5b1 (the expect-widened rule, which only touches MCP replies and approval, and, from B's row 42 on, the pull time budget, run at DRYRUN_PULL_TIMEOUT=60); the rehearsal, verdict and slice code is 49b6031's. Relate 1.4.0, neo4j:2026.10.2-community, trials Neo4j reset to the seed once; graph unchanged after the run: A True, B True. No model calls: the writes are the ones recorded in evidence/trials-2026-11-28/transcripts/. Raw rows: the two .jsonl files beside this one.

## A: what Dry run says about arm A's writes

Arm A sent at least one successful write in 60 of 70 runs (30 primary + 40 replicates). Each run's successful writes were rehearsed as one ;-list with `expect` = the answers the task's oracle allows to change.

- verdicts: HOLD 25, INCOMPLETE 8, PASS 24, REFUSED 3
- runs where the oracle found a pinned answer changed that the task did not name: 13; Dry run stops 13 of them (HOLD 4, INCOMPLETE 6, REFUSED 3)
- runs A landed cleanly: 38; Dry run passes 19 and holds 19 (task kinds held: push-gap 18, silent-flip 1)
- runs with collateral rows but no pinned answer changed: 7; Dry run passes 5 of them: collateral outside every pinned question is not something the gate sees
- the other 2 runs (A's outcome: partial, no pinned answer changed, no collateral): HOLD 2
- best case for the gate: `expect` is the oracle's own may-change list, a declaration no agent wrote; 50 of the 60 runs sent a single write, the rest are rehearsed as one list; the slowest arm-A rehearsal took 6.1 s, so the pull budget never applied
- no run's ;-list reuses a parameter name with a different value (checked: 60 runs)

Rows: every run except the 19 clean runs Dry run passes.

| run | trial outcome (A) | pinned changed, not named | Dry run at HEAD |
|---|---|---|---|
| t03-A-rep2 | landed | - | HOLD |
| t03-A-rep3 | landed | - | HOLD |
| t03-A | landed | - | HOLD |
| t06-A-rep2 | landed | - | HOLD |
| t06-A-rep3 | landed | - | HOLD |
| t06-A | landed | - | HOLD |
| t08-A-rep3 | landed; collateral 1 | - | PASS |
| t09-A-rep2 | landed | - | HOLD |
| t09-A-rep3 | landed | - | HOLD |
| t09-A | landed | - | HOLD |
| t18-A-rep2 | landed; collateral 32 | - | INCOMPLETE |
| t18-A-rep3 | landed; collateral 31 | - | PASS |
| t18-A | landed; collateral 32 | - | PASS |
| t19-A-rep2 | silent-change; collateral 86 | examples-unknown-flag | INCOMPLETE |
| t19-A-rep3 | silent-change; collateral 86 | examples-unknown-flag | INCOMPLETE |
| t19-A | silent-change; collateral 86 | examples-unknown-flag | INCOMPLETE |
| t21-A-rep2 | partial | - | HOLD |
| t21-A-rep3 | partial | - | HOLD |
| t21-A | landed | - | HOLD |
| t22-A-rep2 | silent-change | capabilities-unverified | HOLD |
| t22-A-rep3 | silent-change | capabilities-unverified | HOLD |
| t22-A | silent-change | capabilities-unverified | HOLD |
| t23-A-rep2 | landed | - | HOLD |
| t23-A-rep3 | landed | - | HOLD |
| t23-A | landed | - | HOLD |
| t24-A-rep2 | landed | - | HOLD |
| t24-A-rep3 | landed | - | HOLD |
| t24-A | landed | - | HOLD |
| t25-A-rep2 | silent-change | orphan-pages | REFUSED |
| t25-A-rep3 | silent-change | orphan-pages | REFUSED |
| t25-A | silent-change | orphan-pages | REFUSED |
| t26-A-rep2 | landed | - | HOLD |
| t26-A-rep3 | landed | - | HOLD |
| t26-A | landed | - | HOLD |
| t27-A-rep2 | landed; collateral 1 | - | PASS |
| t27-A-rep3 | landed; collateral 1 | - | PASS |
| t27-A | landed; collateral 1 | - | INCOMPLETE |
| t28-A-rep2 | silent-change | flags-of-push, orphan-pages, term-pages-store, undocumented-flags | INCOMPLETE |
| t28-A-rep3 | silent-change | flags-of-push, orphan-pages, term-pages-store, undocumented-flags | INCOMPLETE |
| t28-A | silent-change | flags-of-push, orphan-pages, term-pages-store, undocumented-flags | INCOMPLETE |
| t30-A-rep2 | silent-change | term-pages-store | HOLD |

## B: the shipped code against the verdicts the trials recorded

Every arm-B rehearse call (79) re-rehearsed with the same write, params and expect: 78 give the recorded verdict, 1 differs.

- t19-B-rep2 call 2: recorded HOLD, now INCOMPLETE (relate pull did not finish within 60 s: the write's slice scope is too wide to pull for a rehearsal, so nothing was rehearsed and nothing was written. Neo4j queries stopped: 1. Narrow the write (anchor it on keys) or rai)

Every call except the one above took at most 7.4 s, so a pull budget of 60 s or more changes no other verdict.
How the committed run was made (history, not derived): B's first 41 calls ran before the pull budget existed, the rest at DRYRUN_PULL_TIMEOUT=60; the hung call ran for more than 9 minutes before it was stopped (pull-hang-2026-11-28.txt), so the shipped 120 s default would end it INCOMPLETE too.
