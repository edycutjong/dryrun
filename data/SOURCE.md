# Data source

| | |
|---|---|
| What | The Relate documentation graph: every docs page, heading, code example, glossary term, CLI command and flag, cookbook recipe, capability and problem as a node |
| URL | https://relatedb.ai/docs/graph.cypher |
| Fetched | 2026-11-28 |
| SHA-256 (`docs-graph.cypher`, unmodified) | `276b91a48c667aaa39700c2ecdfa5c44c409134592e90fc011668d91ed7f0574` (12,042,372 bytes) |
| Header says | "Verified against relate 1.4.0. 4285 nodes, 9442 relationships." |
| Licence | Published by the Relate project, which is licensed under Apache-2.0. **No separate licence is stated for `graph.cypher` itself.** |
| Personal data | none found: the labels are pages, sections, examples, terms, surfaces, recipes, commands, flags, indexes, capabilities, problems, and a scan for e-mail addresses finds six documentation placeholders and one published role address (`security@neo4j.com`, quoted from the Relate security docs) |
| Merge keys | 11 uniqueness constraints, one `id` per label |

`docs-graph.seed.cypher` is made by `python scripts/strip_seed.py data/docs-graph.cypher data/docs-graph.seed.cypher`:
it keeps 63 of the 84 statements (11 constraints, 52 `UNWIND` batches of nodes and relationships) and drops the 18
statements that set `Section.embedding` vectors plus the two FULLTEXT and one VECTOR index. Dry run never runs a model.
SHA-256 of the seed: `23cbfe8295013cb0e00ae79c3f00fa27d9342c6f4b19792ca717af2a5be7b539`.

Measured on 2026-11-28 (`evidence/spike-2026-11-28.md`): `neo4j:2026.10.2-community` loads the seed with `cypher-shell`
to 4,285 nodes, 9,442 relationships and 11 constraints.

Honest limit: 9,442 relationships is a small graph. It is the sponsor's own published graph and has a merge key on every
label.
