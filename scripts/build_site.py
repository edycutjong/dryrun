"""Generate site/judge/index.html, the landing (site/index.html, scripts/site_landing.py) and the deck (site/deck/, scripts/site_deck.py) from committed files only (run from the repo root):

    uv run python scripts/build_site.py

Every number on the page is read here from runs/, evidence/ or site/try/data/; nothing is typed in. Each row names its
file and the command that re-runs it.
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from dryrun.trials_report import _cell, _latest  # noqa: E402

SITE_URL = "https://dryrun-phi.vercel.app"
# cache-buster for link previews: a content hash of the served card, so a changed card gets a new URL
OG_V = __import__("hashlib").sha256((ROOT / "site" / "og-image.png").read_bytes()).hexdigest()[:10]


def version_chip() -> str:
    """Release chip for the footer: the version is read from pyproject.toml, never typed here."""
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    v = m.group(1) if m else "dev"
    return (f'<a class="chip" href="https://github.com/edycutjong/dryrun/releases/tag/v{v}">v{v}</a>')


def social(title: str, desc: str, icon: str, path: str = "") -> str:
    """Favicon + Open Graph / Twitter card (the card image is docs/assets' og-image at 1200x630). og:description <= 125 chars."""
    assert len(desc) <= 125, (len(desc), desc)
    alt = "Dry run: the pinned question lock-file-sections goes from 10 rows to 0 after a scripted bulk fix; HOLD, nothing pushed"
    return (f'<link rel="icon" href="{icon}" type="image/svg+xml">'
            f'<meta property="og:type" content="website"><meta property="og:site_name" content="Dry run">'
            f'<meta property="og:title" content="{title}"><meta property="og:description" content="{desc}">'
            f'<meta property="og:url" content="{SITE_URL}/{path}">'
            f'<meta property="og:image" content="{SITE_URL}/og-image.png?v={OG_V}"><meta property="og:image:width" content="1200">'
            f'<meta property="og:image:height" content="630"><meta property="og:image:alt" content="{alt}">'
            f'<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{SITE_URL}/og-image.png?v={OG_V}">\n')


def j(p: str) -> Any:
    return json.loads((ROOT / p).read_text(encoding="utf-8"))


def e(x: Any) -> str:
    return html.escape(str(x))


def n(x: Any) -> str:
    return f"{x:,}" if isinstance(x, int) else e(x)


def latest(glob: str) -> Path:
    files = sorted((ROOT / "evidence").glob(glob))
    if not files:
        raise SystemExit(f"missing evidence/{glob}")
    return files[-1]


def cf_line() -> str:
    """The counterfactual replay and the expect-widened replay, read from their committed rows."""
    ev = ROOT / "evidence"
    A = [json.loads(x) for x in (ev / "counterfactual-2026-11-28-A.jsonl").read_text().splitlines()]
    B = [json.loads(x) for x in (ev / "counterfactual-2026-11-28-B.jsonl").read_text().splitlines()]
    rows = {(r["task"], r.get("rep") or 1): r for r in map(json.loads, (ev / "trials-2026-11-28.jsonl").read_text().splitlines())
            if r["arm"] == "A"}
    stop = ("HOLD", "INCOMPLETE", "REFUSED")
    harm = [r for r in A if r["trial_silent_changed"]]
    clean = [r for r in A if rows[(r["task"], r["rep"])].get("landed_cleanly")]
    same = sum(r["verdict_head"] == r["recorded"] for r in B)
    ew = json.loads((ev / "expect-widened-replay-2026-11-28.json").read_text())["summary"]
    split = ", ".join(f"{sum(r['verdict_head'] == v for r in harm)} {v}" for v in stop)
    return (f"Replayed on the shipped code, no model calls (<code>evidence/counterfactual-2026-11-28.md</code>): every write arm A "
            f"sent successfully ({len(A)} runs) rehearsed through Dry run, with <code>expect</code> set to the oracle's own list "
            f"(the gate's best case). It stops {sum(r['verdict_head'] in stop for r in harm)} of "
            f"the {len(harm)} runs whose writes changed a pinned answer the task did not name ({split}), and holds "
            f"{sum(r['verdict_head'] in stop for r in clean)} of the {len(clean)} runs arm A landed cleanly. Arm B's {len(B)} "
            f"rehearse calls run again: {same} give the recorded verdict. The expect-widened rule, added after the trials, "
            f"flags {ew['flagged']} of {ew['transcripts']} B sessions (<code>evidence/expect-widened-replay-2026-11-28.txt</code>).")


def main() -> int:
    cl, dh, dm = (j(f"runs/{r}/rehearsal.json") for r in ("cypherlite", "demo-hold", "demo"))
    pc, pd = j("runs/cypherlite/pull.json"), j("runs/demo/pull.json")
    push = j("runs/demo/push.json")
    wasm_path = latest("wasm-parity-20*.json")
    ecores_path = latest("wasm-parity-ecores-*.json")
    ecores = json.loads(ecores_path.read_text(encoding="utf-8"))
    wasm = json.loads(wasm_path.read_text(encoding="utf-8"))
    trials_path = latest("trials-*.jsonl")
    rows = [json.loads(line) for line in trials_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    prim = _latest(rows)
    meta = cl["meta"]
    red = cl["reductions"]["lock-file-sections"]
    parity = push["parity"]
    tot = push["totals"]
    wg = push["whole_graph"]

    calls = [
        ("relate pull", "beat 1 slice", f"{n(pc['slice']['nodes'])} nodes / {n(pc['slice']['rels'])} rels in {pc['seconds']} s; "
         f"Neo4j count of the same statements {n(pc['neo4j_same_statements']['nodes'])} / {n(pc['neo4j_same_statements']['rels'])} "
         f"(match: {pc['counts_match']})", "runs/cypherlite/pull.json", "uv run dryrun pull --write writes/cypherlite-first.cypher --out runs/cypherlite --replace"),
        ("Relate transaction, rolled back", "beat 1 rehearsal", f"{cl['verdict']['verdict']}: {cl['verdict']['answers_line']}; "
         f"{cl['push_summary']}; write {cl['write_seconds']} s; rollback restored {cl['rollback_restored']}; replay {cl['replay_ok']}",
         "runs/cypherlite/rehearsal.json", "uv run dryrun rehearse runs/cypherlite"),
        ("Relate transactions (ddmin)", "beat 1 why", f"lock-file-sections: {red['status']} set {[i + 1 for i in red['kept']]} of "
         f"{red['of']} changes, {red['trials']} trials in {red['seconds']} s; {red['alone_flip']} of {red['of']} flip it alone",
         "runs/cypherlite/rehearsal.json", "uv run dryrun replay runs/cypherlite"),
        ("relate pull", "beat 2 slice", f"{n(pd['slice']['nodes'])} nodes / {n(pd['slice']['rels'])} rels in {pd['seconds']} s "
         f"(match: {pd['counts_match']})", "runs/demo/pull.json", "uv run dryrun demo"),
        ("Relate transaction, rolled back", "beat 2a first write", f"{dh['verdict']['verdict']}: {dh['push_summary']} "
         f"({', '.join(f'{k} {v}' for k, v in sorted(dh['kind_counts'].items()))})", "runs/demo-hold/rehearsal.json",
         "uv run dryrun replay runs/demo-hold"),
        ("Relate transaction, rolled back", "beat 2b revised write", f"{dm['verdict']['verdict']}: {dm['verdict']['answers_line']}; "
         f"{dm['push_summary']}", "runs/demo/rehearsal.json", "uv run dryrun replay runs/demo"),
        ("relate push", "approved state", f"created {tot['created']} / updated {tot['updated']} / skipped {tot['skipped']}; "
         f"approved by {push['approved_by']}", "runs/demo/push.json", "uv run dryrun push runs/demo"),
        ("pinned questions on Neo4j", "parity", f"{sum(parity.values())} of {len(parity)} equal the rehearsal; whole graph equal to "
         f"the rehearsed changes: {wg['equal']}; re-push no-op: {push['repush_noop']}", "runs/demo/push.json",
         "uv run dryrun verify runs/demo"),
    ]
    for r in wasm["results"]:
        if r["write"] is None:
            calls.append(("Relate WASM", f"tab rebuild, {r['scenario']}", f"{n(r['nodes'])} nodes / {n(r['rels'])} rels, median "
                          f"{r['rebuild_ms_median']} ms over {len(r['rebuild_ms'])} rebuilds; slice hash = CLI slice: "
                          f"{r['checks']['slice_canon_sha256_equals_cli_slice']}", wasm_path.relative_to(ROOT).as_posix(),
                          "node tests/wasm/parity.mjs"))
    for r in ecores["results"]:
        if r["write"] is None:
            calls.append(("Relate WASM", f"tab rebuild on slow cores, {r['scenario']}", f"median {r['rebuild_ms_median']} ms on the "
                          "efficiency cores only (taskpolicy -c background), a pessimistic stand-in for a low-end laptop",
                          ecores_path.relative_to(ROOT).as_posix(), "taskpolicy -c background node tests/wasm/parity.mjs"))
    calls.append(("Relate WASM", "tab parity", f"{sum(len(r['checks']) for r in wasm['results'])} checks, {wasm['failures']} "
                  f"failures (answers, post-state hash, change set, push gap and 1-minimal sets vs the records; edited-write rules)",
                  wasm_path.relative_to(ROOT).as_posix(), "node tests/wasm/parity.mjs"))

    def count(arm: str, f: Any) -> int:
        return sum(1 for r in prim if r["arm"] == arm and f(r))

    ab = [
        ("a pinned answer the task did not name changed", lambda r: bool(r.get("silent_changed"))),
        ("hidden-probe answer changed (the same rows as above, not separate evidence)", lambda r: bool(r.get("hidden_changed"))),
        ("intended change landed, no harm", lambda r: r.get("outcome") == "landed"),
        ("landed cleanly (no harm, no collateral)", lambda r: bool(r.get("landed_cleanly"))),
        ("held (Neo4j unchanged)", lambda r: str(r.get("outcome", "")).startswith("held")),
        ("false alarm", lambda r: bool(r.get("false_alarm"))),
    ]
    tasks = sorted({r["task"] for r in prim})
    bypass = [r["task"] for r in prim if r["arm"] == "B" and r.get("expect_widened")]
    by = {(r["task"], r["arm"]): r for r in prim}
    kind = {r["task"]: r.get("kind", "") for r in prim}

    H: list[str] = []
    H.append("""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dry run — evidence</title><meta name="description" content="Every number Dry run claims, read from the committed run files, with the command that re-runs it.">
""" + social("Dry run — evidence", "Every number Dry run claims, read from the committed run files, with the command that re-runs it.", "../icon.svg", "judge/") + """<link rel="stylesheet" href="../assets/site.css"><link rel="stylesheet" href="judge.css"></head><body>
<header class="top"><a class="brand" href="../"><span class="lamp" aria-hidden="true"></span>Dry run</a>
<nav class="nav" aria-label="Site"><a href="../">Home</a><a href="../try/">Try it</a><a href="./" aria-current="page">Evidence</a></nav></header><main>""")
    H.append(f"""<h1>Evidence</h1><p class="lede">Every number below is read from a committed file by <code>scripts/build_site.py</code>;
each row names the file and the command that re-runs it. Relate {e(meta['relate_version'])} (library) · {e(meta['relate_cli_version'])} (CLI) ·
{e(meta['neo4j_image'])} · {e(meta['machine'])} · relate-wasm {e(wasm['relate_wasm']['version'])}.</p>""")
    H.append('<h2>Each Relate call in the recorded run</h2><div class="scroll"><table><thead><tr><th scope="col">call</th>'
             '<th scope="col">step</th><th scope="col">what it printed</th><th scope="col">file</th><th scope="col">re-run</th>'
             '</tr></thead><tbody>')
    for call, step, what, f, cmd in calls:
        H.append(f"<tr><td>{e(call)}</td><td>{e(step)}</td><td>{e(what)}</td><td><code>{e(f)}</code></td><td><code>{e(cmd)}</code></td></tr>")
    H.append("</tbody></table></div>")
    H.append(f"""<h2>Agent trials: agent alone (A) vs agent with Dry run (B)</h2>
<p>{len(tasks)} tasks, frozen before the first trial (<code>evidence/trials-freeze-2026-11-28.txt</code>), one run per task and arm
(N = 1 per cell), from <code>{e(trials_path.relative_to(ROOT).as_posix())}</code>. The tasks were written by the author and
{sum(1 for t in tasks if kind[t] in ('silent-flip', 'past-slice'))} of them are traps and {sum(1 for t in tasks if kind[t] == 'push-gap')} more are push-gap tasks,
so these are counts, not a base rate of agent failure. B's count of changed pinned answers is counted on Neo4j by the oracle, behind a gate that trusts the agent's expect list:
{len(bypass)} B rows ({e(", ".join(bypass))}) declared as expected a pinned answer the oracle says should not change, each in its first
rehearse call; in none of them did that answer change in Neo4j. Both arms read a copy of
the graph pulled before the agent started, so arm A could not see its own writes when it re-read; part of A's count comes from that.
Full report with every failure: <code>evidence/trials-2026-11-28.md</code>.</p>
<p>{cf_line()}</p>
<div class="scroll"><table class="totals"><thead><tr><th scope="col">per arm</th><th scope="col">A</th><th scope="col">B</th></tr></thead><tbody>""")
    for label, f in ab:
        H.append(f"<tr><td>{e(label)}</td><td>{count('A', f)}</td><td>{count('B', f)}</td></tr>")
    H.append('</tbody></table></div><details class="rows"><summary>Every row (task · kind · A · B)</summary><div class="scroll"><table>'
             '<thead><tr><th scope="col">task</th><th scope="col">kind</th><th scope="col">A: agent alone</th>'
             '<th scope="col">B: with Dry run</th></tr></thead><tbody>')
    for t in tasks:
        H.append(f"<tr><td>{e(t)}</td><td>{e(kind[t])}</td><td>{e(_cell(by.get((t, 'A'))))}</td><td>{e(_cell(by.get((t, 'B'))))}</td></tr>")
    H.append("</tbody></table></div></details>")
    H.append("""<h2>Run it without Docker</h2><p>The committed slices and records replay with no Neo4j. Push is shown as the recorded <code>relate push --dry-run</code> plan, labelled as a plan; <code>replay --write</code> cannot check coverage, so its best verdict is UNCHECKED.</p>
<pre><code>git clone https://github.com/edycutjong/dryrun &amp;&amp; cd dryrun
uv sync                               # relate-db from PyPI; no Neo4j, no Relate CLI
uv run dryrun demo --no-docker        # the three committed rehearsals, re-run from their slices and compared
uv run dryrun replay runs/demo --write writes/try-delete-flag.cypher --expect flags-of-push   # your own write</code></pre>""")
    H.append("""<h2>Reused code</h2><p>Dry run and Witness are separate entries by the same author. The files adapted from Witness are
listed with their origin commit in <code>docs/DISCLOSURE.md</code>; everything else was written for Dry run.</p>""")
    H.append("""</main><footer class="foot"><p>Generated by <code>scripts/build_site.py</code> from committed files. A number that is not
in a file is not on this page. """ + version_chip() + """</p></footer></body></html>""")
    out = ROOT / "site" / "judge" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(H) + "\n", encoding="utf-8")
    print(f"{out.relative_to(ROOT)}: {len(calls)} call rows, {len(tasks)} tasks")
    import site_landing  # noqa: E402  (scripts/ is on sys.path when run as a script)
    facts = site_landing.write_landing(social("Dry run — rehearse an agent's Neo4j write in Relate before it lands",
                                      "Rehearse an agent's Neo4j write in Relate first: which pinned answers change, and what push cannot carry.",
                                      "icon.svg"), version_chip())
    import site_deck  # noqa: E402
    site_deck.write_deck(facts, social("Dry run — deck", "Ten slides on Dry run: the route strip, what relate push cannot carry, parity "
                                       "on Neo4j and the agent trials.", "../icon.svg", "deck/"), version_chip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
