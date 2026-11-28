"""`dryrun demo`: two measured beats on one flow.

Beat 1 (answers axis): the `.cypherlite` bulk text fix, rehearsed only. Expected HOLD: a pinned answer changes that the
request does not name. Never pushed. Beat 2 (transport axis): the dedupe request. The first write (MERGE + DELETE) is
expected to HOLD because push cannot carry deletes; the additive revision is expected to PASS, then approve → relate push
→ parity on Neo4j → whole-graph check → re-push no-op. Whatever happens is printed; exit 1 when it differs from that.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

SEED_NODES, SEED_RELS = 4285, 9442  # data/SOURCE.md: the stripped Relate docs graph


def _say(s: str = "") -> None:
    print(s, flush=True)


def _wait_for_seed(env_file: Path, timeout: float = 240) -> tuple[int, int]:
    from dryrun.neo4j_http import Neo4j, read_env

    t0, last, same = time.time(), (-1, -1), 0
    while time.time() - t0 < timeout:
        try:
            with Neo4j(read_env(env_file), timeout=5) as db:
                cur = (int(db.query("MATCH (n) RETURN count(n)").scalar()),
                       int(db.query("MATCH ()-[r]->() RETURN count(r)").scalar()))
            if cur == (SEED_NODES, SEED_RELS):
                return cur
            same = same + 1 if cur == last and cur[0] > 0 else 0
            last = cur
            if same >= 4:  # stable for ~12 s but not the seed: a finished seed plus an earlier push
                return cur
        except Exception:  # noqa: BLE001 - not up yet
            pass
        time.sleep(3)
    return last


def _beat(name: str, run: Path, write: Path, a: argparse.Namespace, record: Path, env_file: Path) -> dict[str, Any]:
    from dryrun import pipeline

    text, spec = pipeline.load_write(write)
    if run.exists():
        shutil.rmtree(run)
    pipeline.prepare(run, text, spec, Path(a.pinned))
    _say(f"  write: {write}  (expect: {', '.join(spec.get('expect', [])) or 'nothing'})")
    with pipeline.neo4j(env_file) as db:
        P = pipeline.do_pull(run, db, env_file)
        _say(f"  relate pull: {P['slice']['nodes']} nodes / {P['slice']['rels']} relationships in {P['seconds']:.2f} s "
             f"(Neo4j, same statements: {P['neo4j_same_statements']['nodes']} / {P['neo4j_same_statements']['rels']}; "
             f"counts {'match' if P['counts_match'] else 'DIFFER'})")
        out = pipeline.do_rehearse(run, db, record_name=record)
    _say("  " + pipeline.summary(out).replace("\n", "\n  "))
    return out


def run(a: argparse.Namespace) -> int:
    from dryrun import pipeline
    from dryrun.cli import _env, push_lines
    from dryrun.tools import ROOT, relate_bin

    runs, records, writes = Path(a.runs), Path(a.records), Path(a.writes)
    if a.no_docker:
        from dryrun.cli import cmd_replay

        rc = 0
        for r in ("cypherlite", "demo-hold", "demo"):
            ns = argparse.Namespace(run=str(runs / r), write=None, work=None, expect=None, trial_cap=2000, trial_timeout=5.0,
                                    write_timeout=60.0)
            _say(f"== replay {runs / r}")
            rc |= cmd_replay(ns)
        return rc

    env_file = _env(a)
    if not env_file.exists():
        from dryrun.cli import cmd_init

        cmd_init(argparse.Namespace(env=str(env_file), force=False))
    if relate_bin() is None:
        _say("installing the pinned Relate CLI (signature + SHA-256 checked) into .tools/ …")
        subprocess.run(["bash", str(ROOT / "scripts" / "install_relate.sh")], check=True)
    _say("waiting for the seeded Neo4j (docker compose up) …")
    seed_n, seed_r = _wait_for_seed(env_file)
    if seed_n <= 0:
        _say("Neo4j is empty: the seed did not load. Check `docker compose logs seed` (colima shares only your home "
             "directory with its VM by default: clone the repo under $HOME, or add a colima mount).")
        return 2
    if (seed_n, seed_r) != (SEED_NODES, SEED_RELS):
        _say(f"Neo4j holds {seed_n} nodes / {seed_r} relationships, not the seed's "
             f"{SEED_NODES} / {SEED_RELS} (a previous demo push landed, "
             "or the seed is still loading). Reset: docker compose down -v && docker compose up -d")
        return 2
    _say(f"Neo4j at the seed: {seed_n} nodes / {seed_r} relationships\n")

    ok = True
    _say("== beat 1: the .cypherlite bulk fix (rehearsed only, never pushed)")
    b1 = _beat("cypherlite", runs / "cypherlite", writes / "cypherlite-first.cypher", a, records / "cypherlite-hold.rl",
               env_file)
    ok &= b1["verdict"]["verdict"] == "HOLD" and "answers" in b1["verdict"]["axes"]
    _say("  outcome: change nothing. The lock and writer files kept their names; the write would erase them from the "
         "graph's answer.\n")

    _say("== beat 2a: the dedupe request, first write (MERGE + DELETE)")
    b2 = _beat("demo-hold", runs / "demo-hold", writes / "demo-first.cypher", a, records / "demo-hold.rl", env_file)
    ok &= b2["verdict"]["verdict"] == "HOLD" and "transport" in b2["verdict"]["axes"]
    if "transport" in b2["verdict"]["axes"] and "answers" not in b2["verdict"]["axes"]:
        _say("  the write does what was asked on the slice; the round trip is lossy; the list above is what would be lost.")
    _say("")

    _say("== beat 2b: the additive revision")
    b3 = _beat("demo", runs / "demo", writes / "demo-revised.cypher", a, records / "demo-pass.rl", env_file)
    if b3["verdict"]["verdict"] != "PASS":
        _say("  not a PASS: nothing is pushed.")
        return 1
    try:
        ap = pipeline.do_approve(runs / "demo", a.yes)
    except PermissionError as e:
        _say(f"  not approved ({e}): nothing is pushed.")
        return 1
    _say(f"  approved by {ap['approved_by']}")
    with pipeline.neo4j(env_file) as db:
        P = pipeline.do_push(runs / "demo", db, env_file)
        left = int(db.query("MATCH (f:Flag) WHERE f.superseded_by IS NOT NULL RETURN count(f)").scalar())
    _say("  " + push_lines(P).replace("\n", "\n  "))
    shutil.copyfile(runs / "demo" / "record.rl", records / "demo-pass.rl")
    _say(f"  task status: {left} duplicate-named Flag nodes remain on Neo4j, marked superseded_by; deleting them is a "
         "separate delete run that push cannot carry, and Dry run does not perform it.")
    ok &= bool(P.get("ok"))
    _say(f"\nrecords: {records}/cypherlite-hold.rl, demo-hold.rl, demo-pass.rl (open read-only: relate query --database "
         f"{records}/demo-pass.rl --read-only \"MATCH (r:DryRunRecord) RETURN r.verdict, r.answers, r.transport\")")
    _say("demo: " + ("as expected" if ok else "DIFFERS from the expected outcome (see above)"))
    return 0 if ok else 1
