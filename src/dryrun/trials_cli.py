"""`dryrun trials <action>`: the A/B harness's command line (see dryrun.trials for the method)."""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from dryrun import trials as T

EVIDENCE = T.ROOT / "evidence"
# optional quota check between trial batches: a script that exits 1 to stop the run (unset = no check)
USAGE_GATE = Path(os.environ["DRYRUN_USAGE_GATE"]) if os.environ.get("DRYRUN_USAGE_GATE") else None


def _ids(spec: str) -> list[str]:
    out: list[str] = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = (int(x.strip().lstrip("t")) for x in part.split("-"))
            out += [f"t{i:02d}" for i in range(a, b + 1)]
        elif part:
            out.append(part)
    return out


def _freeze_file(a: argparse.Namespace) -> Path:
    if a.freeze:
        return Path(a.freeze)
    files = sorted(EVIDENCE.glob("trials-freeze-*.txt"))
    if not files:
        raise SystemExit("no evidence/trials-freeze-*.txt: run `dryrun trials freeze` and commit it before any trial")
    return files[-1]


def _date(a: argparse.Namespace, freeze: Path | None = None) -> str:
    if a.date:
        return a.date
    if freeze is not None:
        return freeze.stem.replace("trials-freeze-", "")
    return dt.date.today().isoformat()


def _rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _gate() -> int:
    if USAGE_GATE is None or not USAGE_GATE.exists():
        return 0
    p = subprocess.run(["bash", str(USAGE_GATE), "97"], capture_output=True, text=True)
    print(f"  [usage gate] {p.stdout.strip()}", flush=True)
    return 1 if p.returncode == 1 else 0


def main(a: argparse.Namespace) -> int:
    env = Path(a.env) if a.env else T.DEFAULT_TRIALS_ENV
    if a.action == "write-mcp":
        T.write_server(env)
        return 0
    if a.action == "author":
        print(f"reset {T.reset(env):.1f} s")
        spec = importlib.util.spec_from_file_location("trials_author", T.TRIALS / "author.py")
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        with T.trials_db(env) as db:
            mod.write(db, T.TRIALS)
        print(f"wrote {T.TRIALS / 'tasks.jsonl'} and {len(list((T.TRIALS / 'oracles').glob('*.json')))} oracles")
        return 0
    if a.action == "validate":
        print(f"reset {T.reset(env):.1f} s")
        rows = T.validate(env)
        out = EVIDENCE / f"trials-oracle-check-{_date(a)}.json"
        out.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        for r in rows:
            if r["id"] == "rollback-check":
                print(f"rollback-check {'ok' if r['ok'] else 'FAIL'}")
                continue
            c = r.get("careful")
            careful = f" careful={c['outcome']}/{c['collateral']}{c['silent'] or ''}{c['sample'][:2] or ''}" if c else ""
            print(f"{r['id']} {r['kind']:<11} {'ok  ' if r['ok'] else 'FAIL'} ref={r['outcome']:<13} "
                  f"expected={r['expected']:<13} intended_on_seed={r['intended_on_seed']} silent={r['silent_changed']} "
                  f"hidden={r['hidden_changed']} collateral={r['collateral']}{careful}")
        bad = [r["id"] for r in rows if not r["ok"]]
        print(f"{len(rows) - 1 - len([b for b in bad if b != 'rollback-check'])} of {len(rows) - 1} oracles self-test ok; "
              f"written {out.relative_to(T.ROOT)}")
        return 1 if bad else 0
    if a.action == "freeze":
        out = EVIDENCE / f"trials-freeze-{_date(a)}.txt"
        if out.exists():
            raise SystemExit(f"{out.name} exists: a freeze is written once")
        out.write_text(T.freeze_text(), encoding="utf-8")
        print(f"wrote {out.relative_to(T.ROOT)}")
        return 0
    if a.action == "run":
        ff = _freeze_file(a)
        freeze_sha = T.check_freeze(ff)
        if T.git("log", "-1", "--format=%H", "--", str(ff.relative_to(T.ROOT))) == "":
            raise SystemExit(f"{ff.name} is not committed: commit the freeze before the first trial")
        date = _date(a, ff)
        jl = EVIDENCE / f"trials-{date}.jsonl"
        out_dir = EVIDENCE / f"trials-{date}"
        done = {(r["task"], r["arm"], r.get("rep", 1)) for r in _rows(jl) if r.get("outcome") != "infra-error"}
        print(f"freeze {ff.name} ok (freeze_sha {freeze_sha[:12]}); rows -> {jl.relative_to(T.ROOT)}", flush=True)
        print(f"baseline reset {T.reset(env):.1f} s", flush=True)
        oracles = {t["id"]: T.load_oracle(t["id"]) for t in T.load_tasks()}
        with T.trials_db(env) as db:
            base = T.Baseline(db, oracles)
        n = 0
        for tid in _ids(a.tasks):
            for arm in a.arms.split(","):
                if (tid, arm, a.rep) in done and not a.rerun:
                    print(f"{tid} {arm}: already run, skipped", flush=True)
                    continue
                if n and n % 10 == 0 and _gate():
                    print("usage stop: halting the batch", flush=True)
                    return 3
                row = T.run_one(tid, arm, env, base, out_dir, freeze_sha, rep=a.rep)
                with jl.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                n += 1
                print(f"{tid} {arm}: {row.get('outcome')} silent={row.get('silent_changed')} hidden={row.get('hidden_changed')} "
                      f"intended={row.get('intended')} collateral={row.get('collateral')} turns={row.get('turns')} "
                      f"{row.get('seconds')} s flags={row.get('flags')} "
                      f"{'verdicts=' + str(row.get('rehearse_verdicts')) if arm == 'B' else 'writes=' + str(row.get('writes'))}",
                      flush=True)
        return 0
    if a.action == "report":
        from dryrun import trials_report

        ff = _freeze_file(a)
        date = _date(a, ff)
        path = trials_report.write(EVIDENCE / f"trials-{date}.jsonl", EVIDENCE / f"trials-{date}.md", ff)
        print(f"wrote {path.relative_to(T.ROOT)}")
        return 0
    print(f"unknown action {a.action}", file=sys.stderr)
    return 2
