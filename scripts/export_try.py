"""Export the committed runs for the browser tab: site/try/data/<scenario>.json (run from the repo root).

    DO_NOT_TRACK=1 uv run python scripts/export_try.py

Fails, writing nothing, if the export does not reproduce the committed rehearsal records (see src/dryrun/tabexport.py).
"""
import json
import sys
from pathlib import Path

from dryrun import cypher
from dryrun.tabexport import export_scenario

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
SCENARIOS = {
    "bulk-fix": (RUNS / "cypherlite", [
        {"id": "cypherlite-first", "title": "the bulk text fix", "run": RUNS / "cypherlite"}]),
    "dedupe": (RUNS / "demo", [
        {"id": "demo-first", "title": "first write: merge, then delete", "run": RUNS / "demo-hold"},
        {"id": "demo-revised", "title": "revised write: additive", "run": RUNS / "demo"}]),
}


def main() -> int:
    out_dir = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else ROOT / "site" / "try" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    index = []
    for name, (run, writes) in SCENARIOS.items():
        data = export_scenario(run, writes)
        path = out_dir / f"{name}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        index.append({"id": name, "file": f"data/{name}.json", "nodes": data["slice"]["nodes"],
                      "rels": data["slice"]["rels"], "writes": [w["id"] for w in data["writes"]]})
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        print(f"{shown}: {data['slice']['nodes']} nodes / {data['slice']['rels']} rels, "
              f"{path.stat().st_size / 1e6:.2f} MB, writes " +
              ", ".join(f"{w['id']} ({len(w['changes'])} changes, checks {all(w['checks'].values())})"
                        for w in data["writes"]))
    rules = [[pat, why, "im"] for pat, why in cypher._REFUSE_CLAUSES] + [[pat, why, "i"] for pat, why in cypher._REFUSE_FUNCS]
    (out_dir / "guard.json").write_text(json.dumps(rules, indent=1) + "\n", encoding="utf-8")
    (out_dir / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
