<div align="center">
  <img src="docs/assets/icon-animated.svg" alt="Dry run icon" width="144">
  <h1>Dry run 🔦</h1>
  <p><em>Rehearse an agent's Neo4j write in Relate before it lands: see which pinned answers change, and what push cannot carry.</em></p>
  <img src="docs/assets/readme-hero-animated.svg" alt="Dry run: the bulk fix looks fine. 10 sections naming the lock files would lose them. Nobody asked for that." width="100%">

  <br/>

  [![Every number](https://img.shields.io/badge/📊_Every-Number-ece5d0?style=for-the-badge)](https://dryrun.edycu.dev/judge/)
  [![Demo video](https://img.shields.io/badge/▶_Demo-Video_1:58-f0503a?style=for-the-badge&logo=youtube&logoColor=white)](https://youtu.be/1NaNSytkgWI)
  [![Live Demo](https://img.shields.io/badge/🚀_Live-Demo-45cc85?style=for-the-badge)](https://dryrun.edycu.dev)
  [![Try in the browser](https://img.shields.io/badge/🧪_Try-In_the_tab-f2b33d?style=for-the-badge)](https://dryrun.edycu.dev/try/)
  [![Hackathon](https://img.shields.io/badge/Hackathon-Relate_by_Neo4j-8b5cf6?style=for-the-badge&logo=devpost&logoColor=white)](https://relate.devpost.com/)
  [![Devpost](https://img.shields.io/badge/Devpost-Submission-003E54?style=for-the-badge&logo=devpost&logoColor=white)](https://devpost.com/software/dry-run-rehearse-agent-writes-to-neo4j-in-relate)
  [![dev.to](https://img.shields.io/badge/dev.to-Write--up-0A0A0A?style=for-the-badge&logo=devdotto&logoColor=white)](https://dev.to/edycutjong/my-agents-cypher-write-looked-fine-a-rolled-back-rehearsal-said-otherwise-3gcb)
  [![X post](https://img.shields.io/badge/X-Thread-000000?style=for-the-badge&logo=x&logoColor=white)](https://x.com/edycutjong/status/2129667980258881766)

  <br/>

  ![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
  ![Relate](https://img.shields.io/badge/Relate_1.4.0-1F2620?style=flat)
  ![Neo4j](https://img.shields.io/badge/Neo4j_Community-008CC1?style=flat&logo=neo4j&logoColor=white)
  ![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat&logo=docker&logoColor=white)
  ![MCP](https://img.shields.io/badge/MCP-server-black?style=flat)
  [![CI/CD](https://github.com/edycutjong/dryrun/actions/workflows/ci.yml/badge.svg)](https://github.com/edycutjong/dryrun/actions/workflows/ci.yml)
  [![License](https://img.shields.io/badge/License-Apache_2.0-yellow)](LICENSE)
  [![Release](https://img.shields.io/github/v/release/edycutjong/dryrun?style=flat&color=45cc85)](https://github.com/edycutjong/dryrun/releases/latest)

</div>

---

## 📸 See it in Action

<p align="center"><img src="docs/assets/broll.gif" alt="Dry run, replayed from the recorded demo run: the scripted bulk rename looks fine, the pinned question lock-file-sections goes from 10 rows to 0, the write is rehearsed in a Relate transaction and rolled back, HOLD; then the dedupe write: relate push cannot carry 172 of 215 changes, HOLD" width="100%"></p>

**An agent's Cypher write can run cleanly and still change an answer your team relies on.** Ask an agent to "rename
`.cypherlite` to `.relate` across the docs graph" and it writes a bulk text replace. It parses, it runs, nothing errors.
It also erases the two file names that kept their old names, `.cypherlite.lock` and `.cypherlite.writer`, so the question
*"which sections name the lock files?"*, the kind behind a dashboard tile, an alert or a RAG retrieval, goes from
**10 rows to 0**. Nobody asked for that.

**Dry run rehearses the write in Relate before it reaches Neo4j.** It is for the engineer whose agent writes to a Neo4j
graph, and for the agent itself, which gets a verdict instead of a raw write tool. You pin the questions whose answers
must not move (plain `.cypher` files, nine in [`pinned/`](pinned/)); Dry run answers two questions apart:

- **answers:** which pinned answers would this write change, and did the request name them?
- **transport:** can `relate push` carry every change back to Neo4j? (It never deletes on the remote.)

Only a write that passes both is pushed, and then the pinned answers are re-asked **on Neo4j** and must equal the rehearsal.

## ⚡ Try it in 60 seconds

No Docker, no Neo4j, no key. It re-runs the three committed rehearsals from their committed slices:

```bash
git clone https://github.com/edycutjong/dryrun && cd dryrun
uv sync && uv run dryrun demo --no-docker
```

On a fresh clone the demo itself ran in 1.93 s, after a 0.51 s `uv sync` (`evidence/fresh-clone-p1e-2026-11-28.txt`).
What you should see (trimmed):

```text
== replay runs/cypherlite
verdict: HOLD  (held on: answers)
  changed [UNASKED] lock-file-sections: 10 rows -> 0 rows
== replay runs/demo-hold
verdict: HOLD  (held on: transport)
  transport: push cannot carry 172 of 215 changes
== replay runs/demo
verdict: PASS
  recorded live push: push (--yes): exit 0, created 43 / updated 63 / skipped 0 in 0.60 s
    parity on Neo4j: 9/9 pinned answers equal the rehearsal
    re-push: no-op (Neo4j canonical graph unchanged)
```

Then rehearse your own write: `uv run dryrun replay runs/demo --write writes/try-delete-flag.cypher --expect flags-of-push`
(no Neo4j there, so its best verdict is `UNCHECKED`, never `PASS`; this write deletes a flag, so it prints HOLD: push cannot carry 5 of 5 changes). Or skip the install: the
[browser tab](https://dryrun.edycu.dev/try/) runs the same rehearsal and diff in Relate WASM (its best verdict is UNCHECKED). Judging in five minutes?
[`JUDGE.md`](JUDGE.md) lists what to open and where each number lives.

**The full round trip** against a seeded Neo4j (Docker or colima):

```bash
docker compose up -d          # neo4j:2026.10.2-community, seeded with the Relate docs graph, on 127.0.0.1:7484
uv sync --extra mcp
uv run pytest -rs             # 84 tests on real Relate, the seeded Neo4j and Relate WASM
uv run dryrun demo            # pull → rehearse → APPROVE? → push → re-ask on Neo4j
docker compose down -v && docker compose up -d     # back to the seed
```

Step-by-step commands, exit codes, timeouts and the MCP setup: [`docs/HOW-IT-WORKS.md`](docs/HOW-IT-WORKS.md#running-it-in-full).

## 🕸️ How it uses Relate

**Mode: single file.** `relate pull` writes the slice a write can reach into one `.rl` file. A byte copy of that file is
the scratch store where each rehearsal runs in one Relate transaction and is rolled back, and `relate push --database
<file>` pushes from a file the same way. Every rehearsal is kept as its own `.rl` file that plain `relate` opens.

**Each rehearsal is a graph.** The record links the write to every change it makes, and each changed answer to a
1-minimal set of changes that flips it (delta debugging: remove any one and the answer no longer flips):

```text
(:DryRunRecord)-[:REHEARSED]->(:DryRunWrite)-[:ASKED]->(:DryRunQuestion)
(:DryRunWrite)-[:MAKES]->(:DryRunChange)-[:FLIPS]->(:DryRunQuestion)
```

So "why was this held?" is a query, not a log search. Run these on the committed records (`scripts/install_relate.sh`
puts the CLI at `.tools/relate-1.4.0/relate`; no CLI? [`JUDGE.md`](JUDGE.md) has a `uv run python` one-liner):

```bash
R=.tools/relate-1.4.0/relate
$R query --database records/cypherlite-hold.rl --read-only \
  "MATCH (:DryRunWrite)-[:MAKES]->(c:DryRunChange)-[:FLIPS]->(q:DryRunQuestion) RETURN q.id, q.expected, count(c)"
#  lock-file-sections, false, 1      ← the unasked answer, and a 1-minimal set (here one change) that flips it;
#                                       10 of the 11 changes each flip it alone
$R query --database records/demo-hold.rl --read-only \
  "MATCH (c:DryRunChange) RETURN c.pushable, count(*)"
#  true, 43 / false, 172             ← what relate push can and cannot carry
```

**Seven Relate capabilities, each doing a job:**

| Capability | What Dry run uses it for | Code |
|---|---|---|
| `relate pull` | copies the slice the write and the pinned questions reach out of Neo4j (demo: 2,637 nodes / 3,065 relationships in 0.67 s, counts equal Neo4j's) | `src/dryrun/slice.py` |
| Embedded transactions (`relate-db`) | one rehearsal, and every delta-debugging trial, runs in a transaction that is rolled back (1,000 of 1,000 rollbacks restored the counts in the spike) | `rehearse.py`, `ddmin.py` |
| `query_type` + `EXPLAIN` | classify read vs write before anything runs; refuse what cannot be rehearsed faithfully | `rehearse.py`, `cypher.py` |
| `relate serve --mcp --read-only` | the agent reads through Relate's own MCP server and writes only through Dry run's `rehearse` / `push` / `verify` | `mcp_server.py` |
| `relate push` | carries only the approved, rehearsed state back; then parity, a whole-graph diff and a no-op re-push are checked | `push.py` |
| Relate WASM | the [browser tab](https://dryrun.edycu.dev/try/) rebuilds the committed slice and runs the same diff | `site/try/` |
| Single-file `.rl` records | the decision trace above, one file per run | `records/*.rl` |

**The data:** the Relate documentation graph, 4,285 nodes and 9,442 relationships across 11 labels (`Page`, `Section`,
`Flag`, `Command` …), committed in `data/` (source and licence: `data/SOURCE.md`). Why rehearse in Relate rather than
in a Neo4j transaction that rolls back: that would run on the production database and take its write locks for every
rehearsal and every reduction trial. Full detail: [`docs/HOW-IT-WORKS.md`](docs/HOW-IT-WORKS.md).

## 💡 Verdicts

| Verdict | Meaning |
|---|---|
| **PASS** | every changed pinned answer was expected, the slice covers the write, and push can carry every change |
| **HOLD** | a pinned answer changes that the request did not name, or push cannot carry some change, or the write failed. Nothing is pushed |
| **INCOMPLETE** | the write or a pinned question reaches past the pulled slice, so the rehearsal did not see everything; never PASS |
| **REFUSED** | `LOAD CSV`, procedures, schema/admin statements, non-deterministic functions: never rehearsed or run |
| **UNCHECKED** | replay or the browser tab: no Neo4j to check coverage against, so the best it can say |

The exact rules for each (which slice is pulled, the five INCOMPLETE clauses, the push-gap rules, the refuse list):
[`docs/HOW-IT-WORKS.md`](docs/HOW-IT-WORKS.md#the-solution).

## 🏗️ Architecture & Tech Stack

<p align="center"><a href="https://dryrun.edycu.dev/architecture/"><img src="docs/assets/architecture.png" alt="Dry run architecture: the agent sends a write and its expected changes through dryrun or dryrun mcp; 1 relate pull copies the slice the write and the pinned questions reach from Neo4j into slice.rl; 2 the write is rehearsed on a byte copy in a Relate transaction (ask, write, ask again, roll back; each ddmin trial rolls back too); 3 the verdict asks whether pinned answers changed, whether relate push can carry every change and whether the slice covers the write: PASS, HOLD, INCOMPLETE or REFUSED, HOLD goes back to the agent to revise; 4 an approved PASS is bound to its record, drift-checked on Neo4j, pushed with relate push, then the pinned answers are re-asked on Neo4j and must equal the rehearsal, the graph diff must equal the change set and a second push must change nothing; 5 every verdict is kept as a .rl rehearsal record, DryRunWrite MAKES DryRunChange FLIPS DryRunQuestion, that plain relate opens; without Neo4j, dryrun replay, the /try/ browser tab on relate-wasm and the evidence page re-run committed files" width="100%"></a></p>

Click the diagram for the full-size [interactive version](https://dryrun.edycu.dev/architecture/).

| Layer | Choice |
|---|---|
| Engine | Relate 1.4.0: `relate-db` (Python embed), the Relate CLI (`pull`, `push`, `serve --mcp`), `@relate/relate-wasm` |
| Graph under test | Neo4j Community (`neo4j:2026.10.2-community`) in Docker, seeded with the Relate docs graph |
| Tool surface | `dryrun` CLI and an MCP server (`dryrun mcp`: `rehearse`, `push`, `verify`) |
| Browser | static site in `site/`, Relate WASM in a worker, on Vercel |
| Language | Python 3 with `uv`; pytest (84 tests) |

## 📊 Results

**With an agent, 30 frozen write tasks** (same model both arms, `claude-sonnet-5-5`, frozen at commit `346e5ba` before
the first trial):

| per arm, 30 tasks | agent alone | agent with Dry run |
|---|---|---|
| a pinned answer the task did not name changed in Neo4j | **4** | **0** |
| intended change landed, cleanly (also no collateral) | 20 | 13 |
| benign tasks landed (of 10) | 10 | 10 |
| held, Neo4j unchanged | 4 | 15 |
| false alarms | 0 | 0 |
| pushes where Neo4j equalled the rehearsal (all 3 runs) | — | 29 of 29 |

The cost is real: Dry run held 15 tasks to the agent's 4, 7 of them tasks the agent alone landed cleanly (6 were
push-gap tasks: deletes, key changes, property removals and similar changes push cannot carry). **Caveat:** I wrote the tasks and 20 of the 30 are adversarial by design, each
cell is one run, so these are counts, not a failure rate (Fisher's exact p ≈ 0.11). Arm B ran with the `auto-on-pass` approval policy
used only for these trials; the default needs a person to approve. Every row, the replicates, a replay
on the shipped code and all 140 transcripts: [`docs/EVIDENCE.md`](docs/EVIDENCE.md).

**The core flow, on a seeded Neo4j** (`evidence/demo-2026-11-28.txt`):

- the bulk rename: **HOLD**, `lock-file-sections` 10 → 0; push could have carried all 11 changes, so only the rehearsal catches it;
- the dedupe as MERGE + DELETE: **HOLD**, push cannot carry 172 of 215 changes;
- the additive revision: **PASS**, pushed (created 43 / updated 63), 9 of 9 pinned answers equal on Neo4j, the whole-graph
  diff equals the rehearsed changes, a second push changed nothing. The whole demo: 10.66 s.

## 🧭 Where it sits

Dry run is one of several entries that check a change before it lands. It is the one that rehearses an actual database
write and carries it back to Neo4j with `relate push`. Neighbours and the boundary with each:
[`docs/COMPARISON.md`](docs/COMPARISON.md).

## ⚠️ Limits

- Every figure is from the 4,285-node docs graph in local Docker, not a large production database. No outside team has
  used Dry run yet.
- One writer at a time: a drift check refuses a push if Neo4j moved since the pull, but there is no lock in between.
- Deletes, re-keys and property removals end HOLD, because `relate push` cannot carry them. Dry run says so; it does not
  route them around push.
- The rehearsal runs Relate's Cypher, which differs from Neo4j's in places; a write Relate cannot run holds, never PASS.
- Pins are plain `.cypher` files; the nine in `pinned/` were written by the author for the docs graph.
- 1-minimal is not smallest: removing any one change un-flips the answer, but a smaller set may exist.

## 🙋 Tried it?

Tell us what happened, good or bad, in a two-minute
[field report](https://github.com/edycutjong/dryrun/issues/new?template=field-report.yml). A verdict that was wrong is
the most useful report there is.

## 🧪 Testing & CI

`uv run pytest -rs`: 84 passed on the last full run (`evidence/pytest-2026-11-28-p7.txt`). The
[CI/CD pipeline](.github/workflows/ci.yml) runs six stages on every push to `main` and every pull request; stage 6 runs only on `main`:

| Stage | What it does |
|---|---|
| 1 · Quality | ruff, mypy, unit tests on the real Relate library |
| 2 · Secret scan | gitleaks over the full history |
| 3 · Dependency audit | pip-audit on the set exported from `uv.lock` |
| 4 · Round trip | Docker Neo4j, `relate pull` / `push`, the spike gates |
| 5 · Build | wheel, and the site regenerates from committed files without drift |
| 6 · Deploy | Vercel production deploy of `site/` to [dryrun.edycu.dev](https://dryrun.edycu.dev), then a smoke check of every page |

Around it: automatic semantic releases ([`release.yml`](.github/workflows/release.yml)), CodeQL, dependency review, a
weekly full-history gitleaks and a daily check of the live pages.

## 📽️ Demo Materials

- Live: https://dryrun.edycu.dev (tab: `/try/`, every number: `/judge/`).
- Reproduce every number: [`DEMO.md`](DEMO.md).
- Demo video (1:58, English captions, chapters): https://youtu.be/1NaNSytkgWI
- Hackathon: [Relate by Neo4j Hackathon](https://relate.devpost.com/) on Devpost.
- Submission: https://devpost.com/software/dry-run-rehearse-agent-writes-to-neo4j-in-relate
- Write-up: https://dev.to/edycutjong/my-agents-cypher-write-looked-fine-a-rolled-back-rehearsal-said-otherwise-3gcb
- X thread: https://x.com/edycutjong/status/2129667980258881766

## 🤖 AI use, third-party tools, keys

- **Built with AI.** The code, tests and docs were written by Claude Code (Anthropic's Claude models) working from the
  author's specification, in sessions the author directed and reviewed. Every measured number in this README comes from
  a run whose raw output is committed in `evidence/` or `runs/`.
- **AI inside the product:** none in the rehearsal itself. `dryrun pull/rehearse/push/verify/replay`, the MCP server and
  the browser tab run without any model or key. The agent trials (`dryrun trials run`) drive an agent: Claude Code
  headless with `claude-sonnet-5-5` (provider Anthropic), signed in through the Claude Code CLI's own login; no API key is
  read from this repo, and `.env.example` holds only the local Neo4j settings.
- **Demo video:** narration voiced by ElevenLabs text-to-speech (AI); music and sound effects synthesized in code (no
  samples, no AI music); the terminal is a recorded `dryrun demo --yes` run, committed in `evidence/video-run-2026-11-28/`.
- **Third-party:** Relate (`relate-db`, the Relate CLI and `@relate/relate-wasm`, 1.4.0, Apache-2.0); Neo4j Community
  (`neo4j:2026.10.2-community`, a separate container); the Relate documentation graph as data; fonts Saira Extra
  Condensed, Commissioner, Commit Mono (OFL-1.1). Full list: `NOTICE` and `docs/DISCLOSURE.md`.

## ♻️ Reused from Witness

Dry run and [Witness](https://github.com/edycutjong/witness) are separate entries by the same author: Witness explains a
query's answer, Dry run guards a write. Seven build and licence files (CI and CodeQL workflows, `dependabot.yml`, the
`setup-relate` action, `.gitignore`, the `pyproject.toml` skeleton and `LICENSE`) were copied from
`edycutjong/witness@8ad2141` (`LICENSE` verbatim, the other six changed); `release.yml` and `gitleaks.yml` follow
`witness@188a234` and name it in their first line; no file under `src/`, `tests/`, `trials/`, `bench/`, `scripts/` or `data/` was
copied:

| File | Origin | What changed |
|---|---|---|
| `.github/actions/setup-relate/action.yml` | `edycutjong/witness@8ad2141` | Relate version 1.0.1 → 1.4.0 |
| `.github/workflows/ci.yml` | `edycutjong/witness@8ad2141` | kept the structure, the quality and secret-scan jobs; dropped the Python matrix, coverage gate, end-to-end, performance and deploy-gate stages; new Docker Neo4j round-trip job, pip-audit and build jobs rewritten for uv |
| `.github/dependabot.yml` | `edycutjong/witness@8ad2141` | monthly grouped updates kept; ecosystem `uv` → `pip` with version PRs off, one action directory, a different comment on majors |
| `.github/workflows/codeql.yml` | `edycutjong/witness@8ad2141` | Python-only job → a matrix over python, javascript-typescript and actions; permissions block; different action SHA and cron |
| `.gitignore` | `edycutjong/witness@8ad2141` | most entries kept; `.tools/`, the `/runs/` rules and `!.env.example` added; `out/` and `/export/` dropped |
| `pyproject.toml` | `edycutjong/witness@8ad2141` | skeleton kept; name, description, dependencies, dev dependencies, requires-python, scripts, line-length, target-version and pytest markers are Dry run's; the coverage config and per-file ruff ignores dropped |
| `LICENSE` | `edycutjong/witness@8ad2141` | none (Apache-2.0 text) |

Techniques re-implemented without copying code, and the GitHub community files that follow the same templates:
[`docs/DISCLOSURE.md`](docs/DISCLOSURE.md).

Built during the contest period: the first commit in this repository is dated 2026-11-28 (`git log --reverse`); the contest opened 2026-11-11.

## 📄 License

Apache-2.0 for the code ([LICENSE](LICENSE)). The docs graph in `data/` is the Relate project's, and no separate licence is stated for it (`data/SOURCE.md`). Files adapted from the author's sibling entry are listed in `docs/DISCLOSURE.md`.

## 🙏 Acknowledgments

Relate (the engine, its docs and the docs graph used as the dataset), Neo4j Community, and the fonts Saira Extra Condensed, Commissioner and Commit Mono (OFL-1.1).
