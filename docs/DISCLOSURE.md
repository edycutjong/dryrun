# Disclosure: reused code, and what was built for Dry run

Dry run and Witness are separate entries by the same author. Shared: a few plumbing files, copied (never imported) from a
fixed Witness commit, plus two techniques re-implemented from scratch; all are listed below. Different: the product, the
dataset, the judged core, every number, the name and the design. Dry run does not depend on Witness.

Nothing here predates the contest (it opened 2026-11-11); Witness's first commit is dated 2026-11-15.

## Files adapted from Witness

| File in this repo | Origin (repo@commit:path) | Written (Witness git log) | Licence | What changed |
|---|---|---|---|---|
| `.github/actions/setup-relate/action.yml` | `edycutjong/witness@8ad2141:.github/actions/setup-relate/action.yml` | 2026-11-24..27 | Apache-2.0 | default Relate version 1.0.1 → 1.4.0 |
| `.github/workflows/ci.yml` | `edycutjong/witness@8ad2141:.github/workflows/ci.yml` | 2026-11-15..27 | Apache-2.0 | kept: structure and pinned action SHAs; jobs rewritten for Dry run (the Docker Neo4j round trip) |
| `.gitignore` | `edycutjong/witness@8ad2141:.gitignore` | 2026-11-15..24 | Apache-2.0 | most entries kept; `.tools/`, `/runs/` and `!.env.example` added |
| `pyproject.toml` | `edycutjong/witness@8ad2141:pyproject.toml` | 2026-11-15..27 | Apache-2.0 | kept: the skeleton (hatch, pytest and ruff blocks); name, description, dependencies (`relate-db==1.4.0`, `httpx`), scripts and lint settings are Dry run's |
| `LICENSE` | `edycutjong/witness@8ad2141:LICENSE` | 2026-11-15 | Apache-2.0 | none: the verbatim Apache License 2.0 text |

`.gitignore`, `pyproject.toml` and the two `.github/` files name their origin in their first comment line. `LICENSE` is
the standard licence text and carries no comment.

## Techniques reused, code not copied

- **ddmin with a 1-minimal re-check:** Witness reduces a query's answer to the relationships it needs
  (`src/witness/reduce.py`). Dry run's `src/dryrun/ddmin.py` is a new implementation that reduces a write's change set.
- **The rolled-back-transaction trial loop:** Witness's spike timed 1,000 rollback trials. Dry run's
  `bench/spike.py` and `src/dryrun/changeset.py` are new code: they replay a subset of a write's changes, re-ask the
  pinned questions, and roll back.

Everything else was written for Dry run from 2026-11-28.

## Third-party material

- `data/docs-graph.cypher`: the Relate documentation graph, published by the Relate project (`data/SOURCE.md`).
- Relate (`relate-db` 1.4.0 and the Relate CLI 1.4.0): Apache-2.0.
- Neo4j Community Edition, Docker image `neo4j:2026.10.2-community`: GPL-3.0. It runs as a separate container; it is
  not redistributed in this repo.
