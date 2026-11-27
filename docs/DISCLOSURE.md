# Disclosure: what existed before the contest, and what was built during it

Dry run and Witness are separate entries by the same author. Shared: a few plumbing files, copied (never imported) from a
fixed Witness commit and named below. Different: the product, the dataset, the judged core, every number, the name and
the design. Dry run does not depend on Witness.

## Reused from Witness

| File in this repo | Origin (repo@commit:path) | Written | Licence | What changed |
|---|---|---|---|---|
| `.github/actions/setup-relate/action.yml` | `edycutjong/witness@8ad2141:.github/actions/setup-relate/action.yml` | 2026-11-15..27 | Apache-2.0 | default Relate version 1.0.1 → 1.4.0 |
| `.github/workflows/ci.yml` | `edycutjong/witness@8ad2141:.github/workflows/ci.yml` | 2026-11-15..27 | Apache-2.0 | structure and pinned action SHAs kept; jobs rewritten for Dry run (Docker Neo4j round trip) |

Each adapted file names its origin in its first comment line. Everything else was written for Dry run from 2026-11-28.

## Third-party material

- `data/docs-graph.cypher`: the Relate documentation graph, published by the Relate project (`data/SOURCE.md`).
- Relate (`relate-db` 1.4.0 and the Relate CLI 1.4.0), Apache-2.0. Neo4j Community `neo4j:2026.10.2-community` (Docker image).
