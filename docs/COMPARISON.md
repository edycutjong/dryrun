# Where Dry run sits among its neighbours

Several entries in the Relate by Neo4j hackathon check a change before it lands. This page says what each nearby entry
does, in its own words from its Devpost page, and where the boundary with Dry run is. It describes, it does not rank. Read
on 2026-12-07; each project may have changed since.

**Dry run in one line:** it runs an agent's actual Cypher write on a pulled copy of a Neo4j graph, in a Relate transaction
that is rolled back, re-asks the queries the team pinned, says which changes `relate push` can carry back, and after an
approved push re-asks those queries on Neo4j itself.

| Entry | What it does (its own tagline) | Boundary with Dry run |
|---|---|---|
| [Knock-On](https://devpost.com/software/knock-on-bpxqle) | "See what a spreadsheet edit knocks on before you, or your AI agent, make it: workbooks as Relate graphs, …" | Gates an edit to a spreadsheet input on which cells it reaches (it also rehearses what-ifs in a rolled-back transaction). Dry run runs a Cypher write against a Neo4j graph and carries the approved result back with `relate push`. |
| [BlastRadius](https://devpost.com/software/blastradius-9ehlof) | "Catch broken API calls before you merge" | Applies a source edit to a code graph inside a rolled-back Relate transaction and checks invariants before merge. Dry run rehearses a Cypher write the same way, against pinned query answers, then carries the approved result to Neo4j with `relate push`. |
| [Unwind](https://devpost.com/software/unwind-mhgynx) | "When one AI agent goes bad, Unwind undoes its writes to your shared database, and every write other agents built on them, …" | Acts after a bad write has landed, and undoes it. Dry run acts before a write reaches Neo4j and never undoes a landed write. |
| [Spillikin](https://devpost.com/software/spillikin) | "Pull one column without moving the rest: column-level blast radius for SQL, …" | Predicts what a SQL column change reaches, without running the change. Dry run executes the write on a copy and diffs the answers. |
| [Release Check](https://devpost.com/software/release-check) | "Graph-native release gates on one Relate (.rl) file. …" | Gates a release on CI, ADR and SARIF facts (with a what-if in a rolled-back transaction). Dry run gates a single database write. |
| [Midair](https://devpost.com/software/midair) | "Parallel coding agents each pass their own tests, git merges them cleanly, and main still breaks. …" | Catches collisions between parallel code changes before merge. Dry run checks one data write at a time and assumes one writer between pull and push. |

**What only Dry run does among these entries:** the round trip. It uses `relate pull` to copy the slice a write can reach out of Neo4j, and
`relate push` to put the approved state back. It reports changes push cannot carry (it never deletes on the remote) as a
second verdict axis, and checks parity on Neo4j after the push.

**The sibling entry.** [Witness](https://devpost.com/software/witness-why-does-this-query-return-this-row) is a separate
entry by the same author. Witness explains a query answer: which relationships it needs. Dry run guards a write: which
changes would flip an answer, and whether push can carry them. Both use the same reduction technique (ddmin); no code
under `src/` is shared ([`DISCLOSURE.md`](DISCLOSURE.md)).
