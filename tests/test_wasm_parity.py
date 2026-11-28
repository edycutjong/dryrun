"""The browser tab (Relate WASM, self-hosted in site/wasm/) against the committed rehearsal records: tests/wasm/parity.mjs."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed (the tab's parity test runs on Node >= 20)")
def test_wasm_tab_matches_committed_records() -> None:
    r = subprocess.run(["node", "tests/wasm/parity.mjs", "--reps", "1"], cwd=ROOT, capture_output=True, text=True,
                       timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PARITY OK" in r.stdout


def test_tab_export_is_current(tmp_path: Path) -> None:
    """site/try/data/ is byte-for-byte what scripts/export_try.py writes from the committed runs (no hand edits)."""
    st = subprocess.run(["git", "status", "--porcelain", "runs"], cwd=ROOT, capture_output=True, text=True)
    if st.returncode != 0 or st.stdout.strip():
        pytest.skip("runs/ holds a local run (dryrun demo rewrites it); the tab data is exported from the committed runs: "
                    "git checkout -- runs records")
    r = subprocess.run([sys.executable, "scripts/export_try.py", "--out", str(tmp_path)], cwd=ROOT, capture_output=True,
                       text=True, timeout=300, env={**os.environ, "DO_NOT_TRACK": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    for f in sorted(tmp_path.iterdir()):
        assert f.read_bytes() == (ROOT / "site" / "try" / "data" / f.name).read_bytes(), f"stale: site/try/data/{f.name}"


def test_tab_slice_hash_is_the_cli_content_hash() -> None:
    """The hash the tab prints for each slice equals the content hash `dryrun replay` prints for the same slice.rl."""
    import relate

    from dryrun.changeset import Keyer, merge_keys, snapshot
    from dryrun.rehearse import canon_hash

    for sc in json.loads((ROOT / "site" / "try" / "data" / "index.json").read_text()):
        data = json.loads((ROOT / "site" / "try" / sc["file"]).read_text())
        conn = relate.connect(database=str(ROOT / data["slice"]["from"]), read_only=True)
        try:
            assert canon_hash(snapshot(conn), Keyer(merge_keys(conn))) == data["slice"]["canon_sha256"]
        finally:
            conn.close()
