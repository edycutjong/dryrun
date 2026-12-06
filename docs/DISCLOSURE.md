# Disclosure: reused code, and what was built for Dry run

Dry run and Witness are separate entries by the same author. Shared: seven files (build and CI configuration, and the licence text; the table below), copied
(never imported) from a fixed Witness commit, plus two techniques re-implemented from scratch; all are listed below. None
of the copied files decides a verdict, runs a rehearsal or scores a trial. Different: the product, the
dataset, the judged core, every number, the name and the design. Dry run does not depend on Witness.

No Dry run or Witness code predates the contest (it opened 2026-11-11); Witness's first commit is dated 2026-11-15.

## Files adapted from Witness

| File in this repo | Origin (repo@commit:path) | Written (Witness git log) | Licence | What changed |
|---|---|---|---|---|
| `.github/actions/setup-relate/action.yml` | `edycutjong/witness@8ad2141:.github/actions/setup-relate/action.yml` | 2026-11-24..27 | Apache-2.0 | default Relate version 1.0.1 → 1.4.0 |
| `.github/workflows/ci.yml` | `edycutjong/witness@8ad2141:.github/workflows/ci.yml` | 2026-11-15..27 | Apache-2.0 | kept: structure, pinned action SHAs, the ruff/mypy steps and the gitleaks job (verbatim); dropped: the Python matrix, coverage gate, end-to-end, performance and deploy-gate stages; rewritten for uv: the `dependency-audit` (pip-audit) and `build` jobs; new: the `roundtrip` job (Docker Neo4j) |
| `.github/dependabot.yml` | `edycutjong/witness@8ad2141:.github/dependabot.yml` | 2026-11-24 | Apache-2.0 | monthly grouped updates kept; ecosystem `uv` → `pip` with version PRs off, one action directory, a different comment on majors |
| `.github/workflows/codeql.yml` | `edycutjong/witness@8ad2141:.github/workflows/codeql.yml` | 2026-11-24..27 | Apache-2.0 | Python-only job → a matrix over python, javascript-typescript and actions; permissions block; different action SHA and cron |
| `.gitignore` | `edycutjong/witness@8ad2141:.gitignore` | 2026-11-15..24 | Apache-2.0 | most entries kept; `.tools/`, `/runs/` and `!.env.example` added; `out/` and `/export/` dropped |
| `pyproject.toml` | `edycutjong/witness@8ad2141:pyproject.toml` | 2026-11-15..27 | Apache-2.0 | kept: the skeleton (hatch, pytest and ruff blocks); name, description, dependencies (`relate-db==1.4.0`, `httpx`), scripts, `line-length` and `target-version`, requires-python, dev dependencies and pytest markers are Dry run's; the ruff `select` list is kept; the coverage config, per-file ruff ignores and `extend-exclude` dropped |
| `LICENSE` | `edycutjong/witness@8ad2141:LICENSE` | 2026-11-15 | Apache-2.0 | none: the verbatim Apache License 2.0 text |

`.gitignore`, `pyproject.toml` and the four `.github/` files name their origin in their first comment line. `LICENSE` is
the standard licence text and carries no comment.

## Techniques reused, code not copied

- **ddmin with a 1-minimal re-check:** Witness reduces a query's answer to the relationships it needs
  (`src/witness/reduce.py`). Dry run's `src/dryrun/ddmin.py` is a new implementation that reduces a write's change set.
- **The rolled-back-transaction trial loop:** Witness's spike timed 1,000 rollback trials. Dry run's
  `bench/spike.py` and `src/dryrun/changeset.py` are new code: they replay a subset of a write's changes, re-ask the
  pinned questions, and roll back.

`scripts/install_relate.sh` runs the same install checks as the adapted action (both follow the Relate CI guide); it
is new code, not copied. `NOTICE` and `.gitleaksignore` follow the same format as Witness's; their content is new. The
GitHub community files (`.github/CODE_OF_CONDUCT.md`, `CONTRIBUTING.md`, `SECURITY.md`, `PULL_REQUEST_TEMPLATE.md`,
`ISSUE_TEMPLATE/*`) follow the same templates as Witness's, so headings and
boilerplate lines match; their project text is Dry run's. `.github/workflows/release.yml` (automatic semantic versioning from commit messages, added 2026-12-06) and `.github/workflows/gitleaks.yml` (weekly full-history scan) follow `edycutjong/witness@188a234` (same author, Apache-2.0) and name it in their first line; the release workflow's version-writing and site-regeneration steps are Dry run's. `.github/workflows/dependency-review.yml` and `.github/workflows/live.yml` are new. `site/.gitignore` is one line (`.vercel`), identical to
Witness's. No file under `src/`, `tests/`, `trials/`, `bench/`, `scripts/` or `data/` was copied: a line-by-line
comparison with `witness@8ad2141` finds no shared run longer than an import block.
Everything else was written for Dry run from 2026-11-28.

## Third-party material

- `data/docs-graph.cypher`: the Relate documentation graph, published by the Relate project (`data/SOURCE.md`).
- Relate (`relate-db` 1.4.0 and the Relate CLI 1.4.0): Apache-2.0.
- `@relate/relate-wasm` 1.4.0 in `site/wasm/`, unmodified from the npm registry: Apache-2.0.
- Fonts in `site/assets/fonts/` (Saira Extra Condensed, Commissioner, Commit Mono, from `@fontsource` 5.3.0): OFL-1.1.
- Neo4j Community Edition, Docker image `neo4j:2026.10.2-community`: GPL-3.0. It runs as a separate container; it is
  not redistributed in this repo.
