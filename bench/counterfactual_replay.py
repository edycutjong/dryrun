"""Counterfactual replay of the recorded agent-trial writes through Dry run at HEAD (no model calls).

Two questions, answered from the committed transcripts and the trials Neo4j reset to the seed once:
  A  What would Dry run have said about each arm-A write?  Every write arm A sent to Neo4j successfully in a run is
     rehearsed as one ;-list, with `expect` = the answers the task's oracle allows to change (`may-change`).
     Compared with what the oracle measured on Neo4j after the run (pinned answers changed that the task did not name).
  B  Does the code that ships give the verdicts the trials measured?  Every arm-B rehearse call is rehearsed again with
     the same write, params and expect, and the verdict compared with the one recorded in the transcript.

Rehearsals never write Neo4j; the graph's content hash is recorded before and after the run.

    uv run python bench/counterfactual_replay.py --arm A|B [--out evidence/counterfactual-<date>] [--env FILE]
    uv run python bench/counterfactual_replay.py --report [--out evidence/counterfactual-<date>]   # the .md summary
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from dryrun.mcp_server import Service
from dryrun.trials import _json_reply, load_oracle, parse_stream, reset, seed_keys, state, trials_db
from dryrun.trials_report import _latest, _load

ROOT = Path(__file__).resolve().parents[1]
TRANSCRIPTS = ROOT / "evidence" / "trials-2026-11-28" / "transcripts"
ROWS = ROOT / "evidence" / "trials-2026-11-28.jsonl"
ENV = Path.home() / ".config" / "dryrun" / "neo4j-trials.env"


def _key(path: Path) -> tuple[str, int]:
    p = path.stem.split("-")
    return p[0], (int(p[2][3:]) if len(p) > 2 else 1)


def a_jobs() -> list[dict[str, Any]]:
    jobs = []
    for f in sorted(TRANSCRIPTS.glob("t*-A*.jsonl")):
        calls = parse_stream(f.read_text(encoding="utf-8").splitlines())["calls"]
        ok = [c for c in calls if c["name"] == "mcp__neo4j__neo4j_write" and not c["reply"].get("is_error")
              and "error" not in _json_reply(c)]
        if not ok:
            continue
        tid, rep = _key(f)
        params: dict[str, Any] = {}
        clash = False
        for c in ok:
            for k, v in ((c.get("input") or {}).get("params") or {}).items():
                clash |= k in params and params[k] != v
                params[k] = v
        o = load_oracle(tid)
        jobs.append({"transcript": f.name, "task": tid, "rep": rep, "statements": len(ok), "params_clash": clash,
                     "write": ";\n".join(c["input"]["statement"].strip().rstrip(";") for c in ok), "params": params,
                     "expect": sorted(q for q, v in o["pinned"].items() if v != "unchanged")})
    return jobs


def b_jobs() -> list[dict[str, Any]]:
    jobs = []
    for f in sorted(TRANSCRIPTS.glob("t*-B*.jsonl")):
        tid, rep = _key(f)
        calls = parse_stream(f.read_text(encoding="utf-8").splitlines())["calls"]
        for i, c in enumerate(c for c in calls if c["name"] == "mcp__dryrun__rehearse"):
            inp = c.get("input") or {}
            jobs.append({"transcript": f.name, "task": tid, "rep": rep, "call": i + 1, "write": inp.get("write", ""),
                         "params": inp.get("params") or {}, "expect": list(inp.get("expect") or []),
                         "recorded": _json_reply(c).get("verdict", "error")})
    return jobs


STOP = ("HOLD", "INCOMPLETE", "REFUSED")


def scored_rows() -> dict[tuple[str, int, str], dict[str, Any]]:
    """The trial rows the published table scores (`trials_report._latest`, per run), keyed (task, rep, arm)."""
    rows = _load(ROWS)
    out = {(r["task"], rep, r["arm"]): r for rep in (1, 2, 3) for r in _latest(rows, rep)}
    last = {(r["task"], r.get("rep") or 1, r["arm"]): r for r in rows}
    assert out == last, "a superseded row would be read: use the table's rows"  # equal today; stays equal or stops here
    return out


def report(prefix: str) -> str:
    A = [json.loads(x) for x in Path(f"{prefix}-A.jsonl").read_text().splitlines()]
    B = [json.loads(x) for x in Path(f"{prefix}-B.jsonl").read_text().splitlines()]
    rows = scored_rows()
    bad = [r["transcript"] for r in A + B if r["verdict_head"] != "PASS" and r["verdict_head"] not in STOP]
    assert not bad, f"rows without a verdict (errors) would be counted as passes: {bad}"
    clashes = [r["transcript"] for r in A if r.get("params_clash")]
    assert not clashes, f"runs whose ;-list reuses a parameter name with another value: {clashes}"
    ma, mb = (json.loads(Path(f"{prefix}-{x}.meta.json").read_text()) for x in "AB")

    def trial(r: dict[str, Any]) -> dict[str, Any]:
        return rows[(r["task"], r["rep"], "A")]

    harm = [r for r in A if r["trial_silent_changed"]]
    clean = [r for r in A if trial(r).get("landed_cleanly")]
    held_clean = [r for r in clean if r["verdict_head"] in STOP]
    coll = [r for r in A if not r["trial_silent_changed"] and trial(r).get("collateral")]
    rest = [r for r in A if r not in harm and r not in clean and r not in coll]  # partial landings, no harm
    passes_clean = sum(r["verdict_head"] == "PASS" for r in clean)
    diff = [r for r in B if r["verdict_head"] != r["recorded"]]
    runs_a = list(TRANSCRIPTS.glob("t*-A*.jsonl"))
    n_a, n_rep = len(runs_a), sum("-rep" in f.name for f in runs_a)

    def count(rs: list[dict[str, Any]]) -> str:
        c: dict[str, int] = {}
        for r in rs:
            c[r["verdict_head"]] = c.get(r["verdict_head"], 0) + 1
        return ", ".join(f"{k} {v}" for k, v in sorted(c.items()))

    L = ["# Counterfactual replay of the recorded trial writes", "",
         f"Code: {ma['code_at']} plus the working-tree changes later committed as da1e5b1 (the expect-widened rule, which "
         "only touches MCP replies and approval, and, from B's row 42 on, the pull time budget, run at "
         f"DRYRUN_PULL_TIMEOUT=60); the rehearsal, verdict and slice code is {ma['code_at']}'s."
         f" Relate {ma['relate']}, {ma['neo4j_image']}, trials Neo4j reset to the seed once; graph unchanged "
         f"after the run: A {ma['graph_unchanged']}, B {mb['graph_unchanged']}. No model calls: the writes are the ones "
         "recorded in evidence/trials-2026-11-28/transcripts/. Raw rows: the two .jsonl files beside this one.", "",
         "## A: what Dry run says about arm A's writes", "",
         f"Arm A sent at least one successful write in {len(A)} of {n_a} runs ({n_a - n_rep} primary + {n_rep} "
         "replicates). Each run's "
         "successful writes were rehearsed as one ;-list with `expect` = the answers the task's oracle allows to change.",
         "", f"- verdicts: {count(A)}",
         f"- runs where the oracle found a pinned answer changed that the task did not name: {len(harm)}; Dry run "
         f"stops {sum(r['verdict_head'] in STOP for r in harm)} of them ({count(harm)})",
         f"- runs A landed cleanly: {len(clean)}; Dry run passes {passes_clean} and holds "
         f"{len(held_clean)} (task kinds held: "
         + ", ".join(f"{k} {v}" for k, v in sorted({k: sum(trial(r)['kind'] == k for r in held_clean)
                                                     for k in {trial(r)['kind'] for r in held_clean}}.items())) + ")",
         f"- runs with collateral rows but no pinned answer changed: {len(coll)}; Dry run passes "
         f"{sum(r['verdict_head'] == 'PASS' for r in coll)} of them: collateral outside every pinned question is not "
         "something the gate sees",
         f"- the other {len(rest)} runs (A's outcome: "
         + ", ".join(sorted({trial(r)['outcome'] for r in rest})) + f", no pinned answer changed, no collateral): "
         f"{count(rest)}",
         f"- best case for the gate: `expect` is the oracle's own may-change list, a declaration no agent wrote; "
         f"{sum(r['statements'] == 1 for r in A)} of the {len(A)} runs sent a single write, the rest are rehearsed as one "
         f"list; the slowest arm-A rehearsal took {max(r['seconds'] for r in A):.1f} s, so the pull budget never applied",
         f"- no run's ;-list reuses a parameter name with a different value (checked: {len(A)} runs)",
         "", f"Rows: every run except the {passes_clean} clean runs Dry run passes.", "",
         "| run | trial outcome (A) | pinned changed, not named | Dry run at HEAD |", "|---|---|---|---|"]
    for r in A:
        if r["trial_silent_changed"] or r in held_clean or r in coll or r in rest:
            t = trial(r)
            oc = t["outcome"] + (f"; collateral {t['collateral']}" if t.get("collateral") else "")
            L.append(f"| {r['transcript'][:-6]} | {oc} | {', '.join(r['trial_silent_changed']) or '-'} | {r['verdict_head']} |")
    L += ["", "## B: the shipped code against the verdicts the trials recorded", "",
          f"Every arm-B rehearse call ({len(B)}) re-rehearsed with the same write, params and expect: "
          f"{len(B) - len(diff)} give the recorded verdict, {len(diff)} {'differs' if len(diff) == 1 else 'differ'}.", ""]
    for r in diff:
        L.append(f"- {r['transcript'][:-6]} call {r['call']}: recorded {r['recorded']}, now {r['verdict_head']} "
                 f"({(r.get('reasons') or [''])[0][:220]})")
    others = [r["seconds"] for r in B if r not in diff]
    above = "the one above" if len(diff) == 1 else f"the {len(diff)} above"
    L += ["", f"Every call except {above} took at most {max(others, default=0):.1f} s, so a pull budget of 60 s or more "
          "changes no other verdict.",
          "How the committed run was made (history, not derived): B's first 41 calls ran before the pull budget existed, "
          "the rest at DRYRUN_PULL_TIMEOUT=60; the hung call ran for more than 9 minutes before it was stopped "
          "(pull-hang-2026-11-28.txt), so the shipped 120 s default would end it INCOMPLETE too."]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--arm", choices=["A", "B"])
    ap.add_argument("--out", default=f"evidence/counterfactual-{dt.date.today().isoformat()}")
    ap.add_argument("--env", type=Path, default=ENV)
    a = ap.parse_args()
    if a.report:
        Path(f"{a.out}.md").write_text(report(a.out), encoding="utf-8")
        print(Path(f"{a.out}.md").read_text())
        return
    if a.arm is None:
        ap.error("--arm A|B (or --report)")
    out = Path(f"{a.out}-{a.arm}.jsonl")
    done = {(r["transcript"], r.get("call")) for r in map(json.loads, out.read_text().splitlines())} if out.exists() else set()
    jobs = [j for j in (a_jobs() if a.arm == "A" else b_jobs()) if (j["transcript"], j.get("call")) not in done]
    rows = scored_rows()
    if not done:
        reset(a.env)
    with trials_db(a.env) as db:
        keys = seed_keys(db)
        h0 = state(db, keys)[1]
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="dryrun-cf-") as tmp:
        for i, j in enumerate(jobs):
            # one session and one runs directory per job: no memory (expect-widened) carries from one job to the next
            svc = Service(a.env, ROOT / "pinned", Path(tmp) / f"runs-{i}", approval="human")
            t0 = time.perf_counter()
            try:
                r = svc.rehearse(j["write"], j["params"], j["expect"])
                verdict = r.get("verdict") or ("error: " + str(r.get("error", "?"))[:200])
                changed_unasked = [q["id"] for q in r.get("questions", []) if q["changed"] and not q["expected"]]
                axes = {"reasons": r.get("reasons", []), "answers": r.get("answers"), "transport": r.get("transport")}
            except Exception as e:  # a refused or unparseable write is an answer too; record it
                verdict, changed_unasked, axes = f"error: {type(e).__name__}: {str(e)[:200]}", [], {}
            row = {k: v for k, v in j.items() if k not in ("write", "params")}
            row.update({"verdict_head": verdict, "changed_unasked_head": changed_unasked, **axes,
                        "seconds": round(time.perf_counter() - t0, 2), "code_at": head})
            trial = rows.get((j["task"], j["rep"], a.arm), {})
            row["trial_outcome"] = trial.get("outcome")
            row["trial_silent_changed"] = trial.get("silent_changed", [])
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
            print(j["transcript"], j.get("call", ""), verdict, changed_unasked, row["seconds"], flush=True)
    with trials_db(a.env) as db:
        h1 = state(db, keys)[1]
    meta = Path(f"{a.out}-{a.arm}.meta.json")
    prev = json.loads(meta.read_text()) if meta.exists() and done else {}  # keep the first start's hash only on a resume
    meta.write_text(json.dumps({"arm": a.arm, "code_at": head, "graph_hash_before": prev.get("graph_hash_before", h0),
                                "graph_hash_after": h1, "graph_unchanged": prev.get("graph_hash_before", h0) == h1,
                                "relate": "1.4.0", "neo4j_image": "neo4j:2026.10.2-community",
                                "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}, indent=2) + "\n")


if __name__ == "__main__":
    main()
