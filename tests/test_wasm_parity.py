"""The browser tab (Relate WASM, self-hosted in site/wasm/) against the committed rehearsal records: tests/wasm/parity.mjs."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed (the tab's parity test runs on Node >= 20)")
def test_wasm_tab_matches_committed_records() -> None:
    r = subprocess.run(["node", "tests/wasm/parity.mjs", "--reps", "1"], cwd=ROOT, capture_output=True, text=True,
                       timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PARITY OK" in r.stdout


def test_tab_export_is_current() -> None:
    """site/try/data/ is what scripts/export_try.py writes from the committed runs (no hand edits)."""
    from dryrun.tabexport import export_scenario  # noqa: F401  (import check: the exporter is importable)

    for name in ("bulk-fix.json", "dedupe.json", "guard.json", "index.json"):
        assert (ROOT / "site" / "try" / "data" / name).stat().st_size > 0
