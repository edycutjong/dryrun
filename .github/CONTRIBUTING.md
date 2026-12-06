# Contributing to Dry run

Thanks for looking. Issues and small pull requests are welcome.

## Getting started

```bash
git clone https://github.com/edycutjong/dryrun && cd dryrun
uv sync                      # Python 3.10+; relate-db is pinned in pyproject.toml
uv run pytest -rs            # tests that need Docker Neo4j skip with a printed reason
bash scripts/install_relate.sh && docker compose up -d && uv run dryrun init && uv run pytest -rs -m neo4j   # the real round trip
```

## Before you open a PR

- `uv run ruff check .` and `uv run mypy src --ignore-missing-imports` are clean.
- `uv run pytest -rs` passes. A change to the rehearsal, push-gap or verdict logic comes with a test that runs against
  real Relate, not a mock.
- If you change `scripts/build_site.py` or anything it reads, run it and commit the regenerated `site/` files.
- Write commit messages as `type: summary` (Angular convention). `fix:`/`perf:` release a patch, `feat:` a minor version,
  `feat!:` or a `BREAKING CHANGE:` footer a major one; `docs:`, `chore:`, `ci:`, `test:`, `refactor:` release nothing.
  `release.yml` tags after CI passes on `main` and pushes a `chore(release)` commit, so `git pull --rebase` before pushing.
- Do not commit secrets. `.env.example` holds the only credentials in the tree (a loopback-only demo password).
- Numbers in docs come from committed files under `evidence/` or `runs/`; do not type a number the repo cannot reproduce.

## Reporting bugs and requesting features

Use the issue templates. A bug report with a small `.rl` or `.cypher` repro is the most useful thing you can send.
Security problems go through [SECURITY.md](SECURITY.md), not a public issue.
