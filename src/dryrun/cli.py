"""`dryrun` command line: demo · init · pull · rehearse · approve · push · verify · replay · mcp · trials."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

import httpx

from dryrun import NEO4J_IMAGE, RELATE_VERSION, __version__
from dryrun.neo4j_http import DEFAULT_ENV
from dryrun.slice import PullTimeout

ROOT = Path.cwd()


def _env(a: argparse.Namespace) -> Path:
    return Path(a.env).expanduser() if getattr(a, "env", None) else DEFAULT_ENV


def _print_json_or(a: argparse.Namespace, obj: dict, text: str) -> None:
    if getattr(a, "json", False):
        print(json.dumps({k: v for k, v in obj.items() if not k.startswith("_")}, indent=2, default=str))
    else:
        print(text)


def _need(run: Path, name: str, before: str) -> bool:
    """A missing run file is an answer, not a traceback: say which file and which step makes it (exit 2)."""
    if (run / name).exists():
        return True
    print(f"dryrun: {run / name} not found. Is the run directory right? `{before}` writes it.", file=sys.stderr)
    return False


def cmd_init(a: argparse.Namespace) -> int:
    """Write the local Neo4j credentials file for the compose demo (chmod 600; loopback only; never committed)."""
    env = _env(a)
    port = 7484
    if a.trials:  # the agent trials' sandbox Neo4j (docker compose --profile trials up -d neo4j-trials)
        from dryrun.trials import DEFAULT_TRIALS_ENV

        env, port = (Path(a.env) if a.env else DEFAULT_TRIALS_ENV), 7485
    if env.exists() and not a.force:
        print(f"{env} exists (use --force to overwrite)")
        return 0
    pw = os.environ.get("NEO4J_PASSWORD") or "dryrun-local-demo"
    env.parent.mkdir(parents=True, exist_ok=True)
    # The Relate CLI and the Neo4j driver read this file, so the password is stored as text by design. It is created
    # owner-only (0600) before any byte is written, so there is no window where another user can read it.
    fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)  # O_CREAT's mode does not apply to a file that already existed (--force)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"NEO4J_URI=http://127.0.0.1:{port}\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD={pw}\nNEO4J_DATABASE=neo4j\n")
    print(f"wrote {env} (chmod 600) for the docker compose Neo4j on 127.0.0.1:{port}")
    return 0


def cmd_pull(a: argparse.Namespace) -> int:
    from dryrun import pipeline

    run = Path(a.run)
    if (run / "slice.rl").exists() and not a.replace:
        print(f"dryrun: {run / 'slice.rl'} exists. A pull writes into a fresh store only; pass --replace to discard this run's "
              "slice and pull again, or choose a new --out.", file=sys.stderr)
        return 2
    text, spec = pipeline.load_write(Path(a.write))
    if a.expect:
        spec["expect"] = a.expect
    pipeline.prepare(run, text, spec, Path(a.pinned))
    with pipeline.neo4j(_env(a)) as db:
        P = pipeline.do_pull(run, db, _env(a), a.scope_add, a.max_slice)
    print(f"pulled {P['slice']['nodes']} nodes / {P['slice']['rels']} relationships in {P['seconds']:.2f} s into "
          f"{run / 'slice.rl'} ({P['bytes']:,} bytes); Neo4j, same statements: {P['neo4j_same_statements']['nodes']} / "
          f"{P['neo4j_same_statements']['rels']} -> counts {'match' if P['counts_match'] else 'DIFFER'}")
    print(f"  relate: {P['stdout']}")
    return 0 if P["counts_match"] else 1


def cmd_rehearse(a: argparse.Namespace) -> int:
    from dryrun import pipeline

    if not _need(Path(a.run), "write.json", "dryrun pull"):
        return 2
    run = Path(a.run)
    with pipeline.neo4j(_env(a)) as db:
        out = pipeline.do_rehearse(run, db, a.trial_cap, a.trial_timeout, a.expect or None,
                                   Path(a.record) if a.record else None, write_timeout=a.write_timeout)
    _print_json_or(a, out, pipeline.summary(out))
    return out["verdict"]["exit"]


def cmd_approve(a: argparse.Namespace) -> int:
    from dryrun import pipeline

    if not _need(Path(a.run), "rehearsal.json", "dryrun rehearse"):
        return 2
    try:
        ap = pipeline.do_approve(Path(a.run), a.yes)
    except PermissionError as e:
        print(f"not approved: {e}")
        return 2
    print(f"approved by {ap['approved_by']} at {ap['at']} (bound to record {ap['record_sha256'][:12]}…)")
    return 0


def push_lines(P: dict) -> str:
    if P.get("error") and "report" not in P:
        return f"push: not run ({P['error']})"
    t = P.get("totals", {})
    wg = P.get("whole_graph", {})
    par = P.get("parity", {})
    lines = [f"push ({P.get('approved_by')}): exit {P['push']['exit']}, created {t.get('created')} / updated "
             f"{t.get('updated')} / skipped {t.get('skipped')} in {P['push']['seconds']:.2f} s",
             f"  parity on Neo4j: {sum(par.values())}/{len(par)} pinned answers equal the rehearsal"
             + ("" if P.get("parity_ok") else f"  MISMATCH: {', '.join(P.get('parity_mismatch', {}))}"),
             f"  whole graph: {'exactly the rehearsed changes landed, nothing else' if wg.get('equal') else 'DIFFERS'} "
             f"(nodes +{wg.get('landed', {}).get('nodes_added')}/-{wg.get('landed', {}).get('nodes_removed')}, "
             f"rels +{wg.get('landed', {}).get('rels_added')}/-{wg.get('landed', {}).get('rels_removed')})",
             f"  re-push: {'no-op (Neo4j canonical graph unchanged)' if P.get('repush_noop') else 'CHANGED Neo4j'}"]
    if P.get("error"):
        lines.append(f"  error: {P['error']}")
    return "\n".join(lines)


def cmd_push(a: argparse.Namespace) -> int:
    from dryrun import pipeline

    if not _need(Path(a.run), "rehearsal.json", "dryrun rehearse"):
        return 2
    try:
        with pipeline.neo4j(_env(a)) as db:
            P = pipeline.do_push(Path(a.run), db, _env(a))
    except (PermissionError, RuntimeError, ValueError) as e:
        print(f"push refused: {e}")
        return 2
    _print_json_or(a, P, push_lines(P))
    return 0 if P.get("ok") else 1


def cmd_verify(a: argparse.Namespace) -> int:
    from dryrun import pipeline

    if not _need(Path(a.run), "rehearsal.json", "dryrun rehearse"):
        return 2
    with pipeline.neo4j(_env(a)) as db:
        V = pipeline.do_verify(Path(a.run), db)
    par = V["parity"]
    print(f"verify: {sum(par.values())}/{len(par)} pinned answers on Neo4j equal the {V['compared_with']}")
    for q, ok in sorted(par.items()):
        if not ok:
            print(f"  differs: {q}")
    if not V["parity_ok"]:
        print(f"  rows on each side: {V['mismatch']['json']}; repro store: {V['mismatch']['repro']} "
              f"(relate query --database {V['mismatch']['repro']} --read-only "
              "\"MATCH (m:DryRunParityMismatch) RETURN m.question, m.only_expected, m.only_neo4j\")")
    return 0 if V["parity_ok"] else 1


def cmd_replay(a: argparse.Namespace) -> int:
    """Re-run the rehearsal and diff from committed files: no Docker, no network, no Relate CLI."""
    from dryrun import pipeline

    src = Path(a.run)
    if not (src / "slice.rl").exists():
        print(f"{src}/slice.rl not found")
        return 2
    work = Path(a.work) if a.work else Path(os.environ.get("TMPDIR", "/tmp")) / f"dryrun-replay-{src.name}-{os.getpid()}"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(src, work, ignore=shutil.ignore_patterns("approval.json", "*.rl.*"))
    if a.write:
        text, spec = pipeline.load_write(Path(a.write))
        spec["expect"] = a.expect or spec.get("expect", [])
        pipeline.prepare(work, text, spec, src / "pinned")
        (work / "coverage.json").unlink(missing_ok=True)
    out = pipeline.do_rehearse(work, None, a.trial_cap, a.trial_timeout, a.expect or None,
                               write_timeout=a.write_timeout)
    print(f"replay of {src} (no Neo4j; the committed slice {out['slice_sha256'][:12]}… is opened read-only and copied)")
    print(f"  slice content hash (canonical, as the browser tab prints it): {out.get('slice_canon_sha256', '?')}")
    print(pipeline.summary(out))
    if not a.write and (src / "rehearsal.json").exists():
        rec = pipeline.load_json(src / "rehearsal.json")
        same_v = rec["verdict"]["verdict"] == out["verdict"]["verdict"]
        same_c = pipeline.change_ids(rec["changes"]) == pipeline.change_ids(out["changes"])
        print(f"  matches the recorded run ({rec['meta']['created_at']}): verdict {'same' if same_v else 'DIFFERENT'}, "
              f"change set {'same' if same_c else 'DIFFERENT'}")
        if (src / "push-plan.txt").exists():
            print(f"  push: recorded plan, not a push -> {src / 'push-plan.txt'}")
        if (src / "push.json").exists():
            print("  recorded live push: " + push_lines(pipeline.load_json(src / "push.json")).replace("\n", "\n  "))
        ok = same_v and same_c
        rc = 0 if ok else 1
    else:  # the judge's own write: the exit code is the verdict's (0 PASS, 3 HOLD, 4 INCOMPLETE, 5 REFUSED, 6 UNCHECKED)
        rc = int(out["verdict"]["exit"])
    shutil.rmtree(work, ignore_errors=True)
    return rc


def cmd_demo(a: argparse.Namespace) -> int:
    from dryrun import demo

    return demo.run(a)


def cmd_mcp(a: argparse.Namespace) -> int:
    from dryrun import mcp_server

    mcp_server.main(env_file=_env(a), pinned_dir=Path(a.pinned), runs_dir=Path(a.runs), approval=a.approval)
    return 0


def cmd_trials(a: argparse.Namespace) -> int:
    from dryrun import trials_cli

    return trials_cli.main(a)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dryrun", description="Rehearse an agent's Neo4j write in Relate before it lands.")
    p.add_argument("--version", action="version",
                   version=f"dryrun {__version__} (relate-db {RELATE_VERSION}, Neo4j image {NEO4J_IMAGE})")
    sub = p.add_subparsers(dest="cmd")

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--env", help=f"Neo4j credentials file (default {DEFAULT_ENV})")

    s = sub.add_parser("init", help="write the local Neo4j credentials file for the compose demo")
    common(s)
    s.add_argument("--force", action="store_true")
    s.add_argument("--trials", action="store_true", help="write the trials Neo4j's file instead (127.0.0.1:7485)")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("pull", help="select the slice for a write + pinned questions and relate pull it into RUN/slice.rl")
    common(s)
    s.add_argument("--write", required=True)
    s.add_argument("--pinned", default="pinned")
    s.add_argument("--out", dest="run", required=True)
    s.add_argument("--expect", nargs="*", default=None)
    s.add_argument("--scope-add", action="append", default=None)
    s.add_argument("--max-slice", type=int, default=200_000)
    s.add_argument("--replace", action="store_true", help="discard RUN's existing slice.rl and pull a fresh one")
    s.set_defaults(fn=cmd_pull)

    def reh_opts(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--expect", nargs="*", default=None)
        sp.add_argument("--trial-cap", type=int, default=2000)
        sp.add_argument("--trial-timeout", type=float, default=5.0)
        sp.add_argument("--write-timeout", type=float, default=60.0,
                        help="seconds the write may run on the slice before the rehearsal ends HOLD (default 60)")

    s = sub.add_parser("rehearse", help="classify, coverage-check and rehearse RUN's write; write the record")
    common(s)
    s.add_argument("run")
    reh_opts(s)
    s.add_argument("--json", action="store_true")
    s.add_argument("--record", help="also copy the record to this path")
    s.set_defaults(fn=cmd_rehearse)

    s = sub.add_parser("approve", help="a person approves a PASS (binds RUN/approval.json to the record's SHA-256)")
    s.add_argument("run")
    s.add_argument("--yes", action="store_true", help="unattended approval, recorded as approved by --yes")
    s.set_defaults(fn=cmd_approve)

    s = sub.add_parser("push", help="drift check -> relate push -> parity -> whole-graph check -> re-push")
    common(s)
    s.add_argument("run")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_push)

    s = sub.add_parser("verify", help="re-ask the pinned questions on Neo4j and compare with the record")
    common(s)
    s.add_argument("run")
    s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("replay", help="re-run a committed run without Docker (or rehearse your own --write on its slice)")
    s.add_argument("run")
    s.add_argument("--write")
    s.add_argument("--work")
    reh_opts(s)
    s.set_defaults(fn=cmd_replay)

    s = sub.add_parser("demo", help="beat 1 (.cypherlite fix, rehearsed only) then beat 2 (dedupe round trip)")
    common(s)
    s.add_argument("--yes", action="store_true", help="approve beat 2's PASS unattended (recorded as approved by --yes)")
    s.add_argument("--no-docker", action="store_true", help="replay the committed runs instead")
    s.add_argument("--runs", default="runs")
    s.add_argument("--records", default="records")
    s.add_argument("--pinned", default="pinned")
    s.add_argument("--writes", default="writes")
    s.set_defaults(fn=cmd_demo)

    s = sub.add_parser("mcp", help="stdio MCP server with the rehearse / push / verify tools")
    common(s)
    s.add_argument("--pinned", default="pinned")
    s.add_argument("--runs", default="runs/mcp")
    s.add_argument("--approval", choices=["human", "auto-on-pass"], default="human",
                   help="auto-on-pass is for the measured agent trials only; every approval it makes says so")
    s.set_defaults(fn=cmd_mcp)

    s = sub.add_parser("trials", help="the measured A/B: author | validate | freeze | run | report | write-mcp")
    s.add_argument("action", choices=["author", "validate", "freeze", "run", "report", "write-mcp"])
    s.add_argument("--env", help="trials Neo4j credentials (default ~/.config/dryrun/neo4j-trials.env)")
    s.add_argument("--tasks", default="t01-t10", help="ids or ranges, e.g. t01-t10,t15")
    s.add_argument("--arms", default="A,B")
    s.add_argument("--date", help="evidence date stamp (default today)")
    s.add_argument("--freeze", help="freeze file (default the newest evidence/trials-freeze-*.txt)")
    s.add_argument("--rerun", action="store_true", help="run rows that already exist again (both rows are kept)")
    s.add_argument("--rep", type=int, default=1, help="replicate number (1 = the pre-registered run; 2+ = labelled replicates)")
    s.set_defaults(fn=cmd_trials)
    return p


EXIT_UNREACHABLE = 8  # Neo4j did not answer


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    a = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if not getattr(a, "fn", None):
        parser.print_help()
        return 0
    t0 = time.perf_counter()
    try:
        rc = a.fn(a)
    except httpx.HTTPError as e:
        env = getattr(a, "env", None)
        after = ("If this happened during the push, the push may have landed: run `dryrun verify RUN` once Neo4j answers."
                 if a.cmd in ("push", "demo") else "Nothing was written to Neo4j.")
        print(f"dryrun: Neo4j did not answer ({type(e).__name__}: {e}). Start it with `docker compose up -d`, "
              "or point --env at the credentials "
              f"file of a running Neo4j{f' (used: {env})' if env else ''}. {after}", file=sys.stderr)
        return EXIT_UNREACHABLE
    except PullTimeout as e:
        print(f"dryrun: INCOMPLETE: {e}", file=sys.stderr)
        return 4
    except KeyError as e:
        if "NEO4J_" not in str(e):
            raise
        print(f"dryrun: Neo4j credentials missing ({e}). Run `dryrun init` (writes the local demo's credentials file), "
              "or pass --env with NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD.", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        if not str(e.filename or "").endswith((".json", ".rl", ".cypher")):
            raise  # a missing executable or other file: the traceback names it
        print(f"dryrun: {e.filename or e}: not found. Is the run directory right? A run needs `dryrun pull` first "
              "(rehearse), `dryrun rehearse` (approve, push, verify).", file=sys.stderr)
        return 2
    if os.environ.get("DRYRUN_TIMING"):
        print(f"[{a.cmd} {time.perf_counter() - t0:.2f} s]", file=sys.stderr)
    return int(rc or 0)
