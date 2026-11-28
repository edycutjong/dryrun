# For judges: five minutes

**Dry run** rehearses an agent's Neo4j write in a Relate transaction first, asks the same pinned questions before and
after, rolls back, and pushes only what you approve. Relate is the engine: `relate pull`, embedded transactions with
rollback, `query_type` + `EXPLAIN`, `relate push`, Relate WASM in the tab, and a single-file `.rl`
record per run.

| You want to | Do this |
|---|---|
| See it with no install | Open https://dryrun-phi.vercel.app, then the **Try it** tab (https://dryrun-phi.vercel.app/try/, Relate WASM rebuilds the slice in your browser and re-asks the pinned questions) and the **Evidence** page (https://dryrun-phi.vercel.app/judge/: every number, with the file and command that re-runs it) |
| Run it, no Docker | `uv sync && uv run dryrun demo --no-docker` replays the three committed rehearsals from their slices |
| Run the full round trip | `docker compose up -d && uv sync && uv run dryrun demo --yes` (real Neo4j: pull, rehearse, push, parity) |
| Open a rehearsal record in plain Relate | `relate query --database records/demo-pass.rl --read-only "MATCH (r:DryRunRecord) RETURN r.verdict"` (the Relate CLI: `bash scripts/install_relate.sh` puts the pinned, signature-checked 1.4.0 at `.tools/relate-1.4.0/relate`; `dryrun demo` runs it for you). Without the CLI, after `uv sync`: `uv run python -c "import relate; c = relate.connect(database='records/demo-pass.rl', read_only=True); print(c.execute('MATCH (r:DryRunRecord) RETURN r.verdict AS v').fetchall())"` |
| Check a number | `DEMO.md` maps each README figure to a committed file and its re-run command |
| Read what was reused | `docs/DISCLOSURE.md` (files adapted from the author's earlier entry Witness, with origin commit) |

**Relate mode:** single file. The pulled slice and every rehearsal record are `.rl` files in `runs/` and `records/`.

**The measured claim, with its limits:** 30 frozen agent tasks, agent alone vs agent with Dry run, N = 1 per cell,
tasks written by the author and weighted toward traps. Counts are in `evidence/trials-2026-11-28.md`, failures included.
Not a base rate of agent failure.
