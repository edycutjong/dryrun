## Summary

<!-- What changed and why, in a sentence or two. -->

## Changes

-

## Checklist

- [ ] `uv run ruff check .` and `uv run mypy src --ignore-missing-imports` are clean
- [ ] `uv run pytest -rs` passes (Neo4j tests: see CONTRIBUTING for the install, `docker compose up -d` and `dryrun init` steps, then `-m neo4j`)
- [ ] Regenerated `site/` if `scripts/build_site.py` or its inputs changed
- [ ] No secrets, no figures the repo cannot reproduce

## Related issues

<!-- Closes # -->
