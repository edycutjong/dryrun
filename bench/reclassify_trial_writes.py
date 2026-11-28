"""Re-read every write the trial agents sent (both arms) with the Cypher reader of an older commit and of HEAD.

Prints each write whose footprint (labels, anchors, pattern length, unplaced), refusals or statement split differ, then
the count. Used to check that a reader fix does not change what the published trial rows measured.

    python bench/reclassify_trial_writes.py [old-commit]    # default cb3f021, the code of the last trial rows
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dryrun import cypher as new  # noqa: E402

KEYS = {lb: ("id",) for lb in "Capability Command CookbookRecipe Example Flag Index Page Problem Section Surface Term".split()}


def old_reader(commit: str) -> Any:
    path = Path(tempfile.mkdtemp()) / "cypher_old.py"
    path.write_text(subprocess.check_output(["git", "-C", str(ROOT), "show", f"{commit}:src/dryrun/cypher.py"], text=True))
    spec = importlib.util.spec_from_file_location("cypher_old", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cypher_old"] = mod
    spec.loader.exec_module(mod)
    return mod


def writes() -> list[tuple[str, str, str, dict[str, Any]]]:
    out = []
    for f in sorted((ROOT / "evidence/trials-2026-11-28/transcripts").rglob("*.jsonl")):
        for line in f.read_text(errors="ignore").splitlines():
            try:
                msg = json.loads(line).get("message") or {}
            except ValueError:
                continue
            for c in msg.get("content") or [] if isinstance(msg, dict) else []:
                name = c.get("name", "") if isinstance(c, dict) else ""
                if c.get("type") == "tool_use" and ("rehearse" in name or "write" in name):
                    inp = c.get("input") or {}
                    text = inp.get("write") or inp.get("statement") or inp.get("query") or inp.get("cypher") or ""
                    out.append((f.name, name, text, inp.get("params") or {}))
    return out


def view(mod: Any, w: str, p: dict[str, Any]) -> tuple[Any, ...]:
    fp = mod.footprint(w, p, KEYS)
    return (sorted(fp.labels), [(a.label, a.key) for a in fp.anchors], fp.length, sorted(fp.unplaced), mod.guard(w)[0],
            mod.split_statements(w))


def main() -> int:
    old = old_reader(sys.argv[1] if len(sys.argv) > 1 else "cb3f021")
    ws = writes()
    print("writes found", len(ws))
    changed = 0
    for fname, tool, w, p in ws:
        a, b = view(old, w, p), view(new, w, p)
        if a != b:
            changed += 1
            print("DIFF", fname, tool, " ".join(w.split())[:160], "\n  old", a, "\n  new", b)
    print("writes whose classification changed:", changed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
