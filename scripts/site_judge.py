"""The judge page (site/judge/index.html, served at /judge/), generated from committed files only.

Called by scripts/build_site.py with the facts dict scripts/site_landing.py read and checked. Every figure this page adds
is read here from runs/, records/, evidence/, README.md, DEMO.md or the source tree and checked with an assert, so a
changed file stops the build instead of leaving a stale number on the page. Sentences quoted from README.md / DEMO.md
are asserted verbatim. The rubric (criterion names, points, the listing's questions) is scripts/site/criteria.json.

Every file the page names links to it on GitHub and must exist in the tree; a code link points at the line that holds
the named definition, found here by search, so it moves with the code. The three rehearsal records are opened read-only
with relate-db while the page is built, and the decision-trace figure and the query results are drawn from what they
return. CSS and JS are site/judge/judge.css and site/judge/judge.js (hand-written, served as files).
"""
# ruff: noqa: E501  (HTML template lines, as in the other site generators)
from __future__ import annotations

import ast
import json
import re
from collections import Counter
from functools import partial
from pathlib import Path
from typing import Any

from site_landing import QUOTES, RUN_META, code, e, n, s2, where

from dryrun.trials_report import _cell, _latest

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/edycutjong/dryrun"
NEEDS = {  # what a command needs, cheapest first: shown as a chip beside every command
    1: ("browser", "In the browser"),
    2: ("clone", "Clone · no Docker"),
    3: ("docker", "Docker · Neo4j"),
    4: ("agent", "Agent quota"),
}


# ------------------------------------------------------------------------------------------------------------- reading
def j(p: str) -> Any:
    return json.loads((ROOT / p).read_text(encoding="utf-8"))


def text(p: str) -> str:
    return (ROOT / p).read_text(encoding="utf-8")


def plain(s: str) -> str:
    """Markdown to comparable text: links to their text, bold markers dropped, whitespace collapsed (backticks kept)."""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    return re.sub(r"\s+", " ", s.replace("**", "")).strip()


def src(doc: str, q: str) -> str:
    """The file a quote is shown as coming from: "README.md" means the README or a docs page it links (site_landing.DOCSET)."""
    if doc != "README.md":
        return doc
    for d in ("README.md", "docs/HOW-IT-WORKS.md", "docs/EVIDENCE.md"):
        if plain(q) in plain(text(d)):
            return d
    raise AssertionError(("quote in no doc", q[:70]))


def quoted(doc: str, q: str) -> str:
    """A sentence that must appear verbatim (after plain()) in a committed doc; returned as HTML with code spans."""
    doc = src(doc, q)
    assert plain(q) in plain(text(doc)), (doc, q[:70])
    return code(q)


def grab(pattern: str, s: str, what: str, flags: int = re.M) -> re.Match[str]:
    m = re.search(pattern, s, flags)
    assert m, (what, pattern)
    return m


# ------------------------------------------------------------------------------------------------------------- linking
def url(path: str, line: int | None = None) -> str:
    p = ROOT / path.rstrip("/")
    assert p.exists(), f"linked file missing from the tree: {path}"
    kind = "tree" if p.is_dir() else "blob"
    return f"{REPO}/{kind}/main/{path.rstrip('/')}" + (f"#L{line}" if line else "")


def line_of(path: str, needle: str) -> int:
    lines = text(path).splitlines()
    hits = [i for i, ln in enumerate(lines, 1) if needle in ln]
    assert hits, f"{needle!r} not found in {path}"
    return hits[0]


def wbr(s: str) -> str:
    """Escape a path and let it wrap after each slash instead of inside a name."""
    return e(s).replace("/", "/<wbr>")


def flink(path: str, label: str | None = None) -> str:
    """A file named on the page, linked on GitHub (main)."""
    return f'<a class="f" href="{url(path)}">{wbr(label or path)}</a>'


def clink(path: str, needle: str) -> str:
    """A code pointer: the line in `path` that holds `needle`, as path:line."""
    ln = line_of(path, needle)
    return f'<a class="f c" href="{url(path, ln)}">{wbr(path)}:{ln}</a>'


def srcs(*links: str) -> str:
    return '<p class="srcs">' + "".join(f"<span>{x}</span>" for x in links) + "</p>"


def strip_comment(line: str) -> str:
    """Drop a trailing shell comment (zsh does not take `#` comments at the prompt by default), keep the command."""
    return re.sub(r"\s+#\s.*$", "", line).rstrip()


def words(s: str) -> str:
    """Command text that wraps between words: a word that fits a 320 px line never splits (`--no-` / `docker` reads as two flags)."""
    return re.sub(r"\S+", lambda m: e(m.group()) if len(m.group()) > 32 else f'<span class="tk">{e(m.group())}</span>', s)


def cmd(shown: str, need: int, copy: str | None = None) -> str:
    """A command with what it needs and a copy button. `shown` may hold comments; the copied text does not.
    The button's name carries the command's first words, so a screen-reader list of buttons tells them apart."""
    cls, lab = NEEDS[need]
    body = copy if copy is not None else "\n".join(x for x in (strip_comment(ln) for ln in shown.splitlines()) if x)
    w, k = body.split(), 1
    while k < len(w) and len(" ".join(w[:k + 1])) <= 48:  # whole words, up to about one line
        k += 1
    name = " ".join(w[:k]) + (" …" if k < len(w) else "")
    return (f'<div class="cmd n-{cls}"><span class="need">{lab}</span><code class="cmd-t">{words(shown)}</code>'
            f'<button type="button" class="copy" data-copy="{e(body)}" aria-label="Copy: {e(name)}">Copy</button></div>')


def lc(name: str) -> str:
    """A criterion name inside a sentence: lower-case its first letter, except the product name Relate."""
    return name if name.startswith("Relate") else name[:1].lower() + name[1:]


def gap_kinds(rh: dict[str, Any]) -> list[tuple[str, int]]:
    """The kinds of the changes push cannot carry (from push_gap, not every change kind), most first."""
    c = Counter(rh["changes"][i]["kind"] for i in rh["push_gap"])
    assert sum(c.values()) == len(rh["push_gap"])
    return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))


# ------------------------------------------------------------------------------------------------------------- evidence
def latest(glob: str) -> Path:
    files = sorted((ROOT / "evidence").glob(glob))
    if not files:
        raise SystemExit(f"missing evidence/{glob}")
    return files[-1]


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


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
    diff = [r for r in B if r["verdict_head"] != r["recorded"]]
    assert len(diff) == len(B) - same == 1, diff
    d = diff[0]
    budget = grab(r"did not finish within (\d+) s", d["reasons"][0], "pull budget").group(1)
    hung = grab(r"'PT(\d+)M[\d.]+S'", text("evidence/pull-hang-2026-11-28.txt"), "hung query time").group(1)
    sl = text("src/dryrun/slice.py")
    default = grab(r'os\.environ\.get\("DRYRUN_PULL_TIMEOUT", "(\d+)"\)', sl, "pull timeout default").group(1)
    assert "def terminate_scope_queries(" in sl and "Stopped by hand (`TERMINATE TRANSACTIONS" in text("evidence/pull-hang-2026-11-28.txt")
    assert ew["flagged"] == ew["flagged_where_oracle_allows_the_change"] == ew["pushed_in_trial_now_sent_to_person"]
    assert ew["oracle_rows_flagged_same_answer"] == 0
    return (f"Replayed on the shipped code, no model calls ({flink('evidence/counterfactual-2026-11-28.md')}): every write arm A "
            f"sent successfully ({len(A)} runs) rehearsed through Dry run, with <code>expect</code> set to the oracle's own list "
            f"(the gate's best case). It stops {sum(r['verdict_head'] in stop for r in harm)} of "
            f"the {len(harm)} runs whose writes changed a pinned answer the task did not name ({split}), and holds "
            f"{sum(r['verdict_head'] in stop for r in clean)} of the {len(clean)} runs arm A landed cleanly. Arm B's {len(B)} "
            f"rehearse calls run again: {same} give the recorded verdict. The other, {e(d['task'])} B rep {d['rep']} call {d['call']}, was "
            f"recorded {e(d['recorded'])} and is now {e(d['verdict_head'])}: its pull did not finish within the {budget} s budget it ran under. "
            f"Before that budget existed, the same pull ran for more than {hung} minutes and left its query running on Neo4j until it was "
            f"stopped by hand ({flink('evidence/pull-hang-2026-11-28.txt')}); a pull now stops at <code>DRYRUN_PULL_TIMEOUT</code> "
            f"(default {default} s), stops its query on Neo4j and ends INCOMPLETE. The expect-widened rule, added after the trials, "
            f"flags {ew['flagged']} of {ew['transcripts']} B sessions ({flink('evidence/expect-widened-replay-2026-11-28.txt')}), one where the "
            f"task allowed the flagged answer to change: it would have cost {ew['pushed_in_trial_now_sent_to_person']} human approval and caught "
            f"nothing. It flags none of the {ew['oracle_rows_declared_before_any_report']} declarations described above, each made before any rehearsal "
            f"reported the answer.")


def evidence_calls(F: dict[str, Any], wasm: dict[str, Any], wasm_path: str, ecores: dict[str, Any], ecores_path: str
                   ) -> list[tuple[str, str, str, str, str]]:
    """Each Relate call in the recorded run: (call, step, what it printed, file, re-run command)."""
    cl, dh, dm = F["r1"]["rh"], F["r2"]["rh"], F["r3"]["rh"]
    pc, pd = j("runs/cypherlite/pull.json"), j("runs/demo/pull.json")
    push = F["push"]
    red = cl["reductions"]["lock-file-sections"]
    parity, tot, wg = push["parity"], push["totals"], push["whole_graph"]
    rp = push["repush"]
    assert push["repush_noop"] and rp["canonical_unchanged"] and rp["totals"]["created"] == 0, rp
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
         f"({', '.join(f'{k} {v}' for k, v in gap_kinds(dh))})", "runs/demo-hold/rehearsal.json",
         "uv run dryrun replay runs/demo-hold"),
        ("Relate transaction, rolled back", "beat 2b revised write", f"{dm['verdict']['verdict']}: {dm['verdict']['answers_line']}; "
         f"{dm['push_summary']}", "runs/demo/rehearsal.json", "uv run dryrun replay runs/demo"),
        ("relate push", "approved state", f"created {tot['created']} / updated {tot['updated']} / skipped {tot['skipped']}; "
         f"approved by {push['approved_by']}", "runs/demo/push.json", "uv run dryrun push runs/demo"),
        ("pinned questions on Neo4j", "parity", f"{sum(parity.values())} of {len(parity)} equal the rehearsal; whole graph equal to "
         f"the rehearsed changes: {wg['equal']}; a re-push left Neo4j's graph unchanged: {rp['canonical_unchanged']} (its report still counts "
         f"{rp['totals']['updated']} identical updates)", "runs/demo/push.json",
         "uv run dryrun verify runs/demo"),
    ]
    for r in wasm["results"]:
        if r["write"] is None:
            calls.append(("Relate WASM", f"tab rebuild, {r['scenario']}", f"{n(r['nodes'])} nodes / {n(r['rels'])} rels, median "
                          f"{r['rebuild_ms_median']} ms over {len(r['rebuild_ms'])} rebuilds; slice hash = CLI slice: "
                          f"{r['checks']['slice_canon_sha256_equals_cli_slice']}", wasm_path, "node tests/wasm/parity.mjs"))
    for r in ecores["results"]:
        if r["write"] is None:
            calls.append(("Relate WASM", f"tab rebuild on slow cores, {r['scenario']}", f"median {r['rebuild_ms_median']} ms on the "
                          "efficiency cores only (taskpolicy -c background), a pessimistic stand-in for a low-end laptop",
                          ecores_path, "taskpolicy -c background node tests/wasm/parity.mjs"))
    calls.append(("Relate WASM", "tab parity", f"{sum(len(r['checks']) for r in wasm['results'])} checks, {wasm['failures']} "
                  f"failures (answers, post-state hash, change set, push gap and 1-minimal sets vs the records; edited-write rules)",
                  wasm_path, "node tests/wasm/parity.mjs"))
    return calls


def trials_block(F: dict[str, Any]) -> dict[str, Any]:
    """The primary agent-trial rows: the paragraph with its caveats, the counterfactual line, per-arm totals, every row."""
    trials_path = latest("trials-*.jsonl")
    rows = [json.loads(line) for line in trials_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    prim = _latest(rows)

    def count(arm: str, f: Any) -> int:
        return sum(1 for r in prim if r["arm"] == arm and f(r))

    ab = [
        ("a pinned answer the task did not name changed", lambda r: bool(r.get("silent_changed")), "danger"),
        ("hidden-probe answer changed (the same rows as above, not separate evidence)", lambda r: bool(r.get("hidden_changed")), "sub"),
        ("intended change landed, no harm", lambda r: r.get("outcome") == "landed", ""),
        ("landed cleanly (no harm, no collateral)", lambda r: bool(r.get("landed_cleanly")), ""),
        ("held (Neo4j unchanged)", lambda r: str(r.get("outcome", "")).startswith("held"), ""),
        ("false alarm", lambda r: bool(r.get("false_alarm")), ""),
    ]
    tasks = sorted({r["task"] for r in prim})
    bypass = [r["task"] for r in prim if r["arm"] == "B" and r.get("expect_widened")]
    by = {(r["task"], r["arm"]): r for r in prim}
    kind = {r["task"]: r.get("kind", "") for r in prim}
    nt = len(tasks)

    def bar(v: int, cls: str) -> str:
        return f'<span class="lv data">{v}</span><span class="lb {cls}" style="--v:{v / nt:.4f}" aria-hidden="true"></span>'

    def elems(arm: str) -> int:
        return sum(r.get("collateral") or 0 for r in prim if r["arm"] == arm)

    md = text("evidence/trials-2026-11-28.md")
    crow = grab(r"^\| rows with collateral \(elements[^|]*\| (\d+) \| (\d+) \|$", md, "collateral rows")
    cel = grab(r"^\| collateral elements, total[^|]*\| (\d+) \| (\d+) \|$", md, "collateral elements")
    collat = lambda r: (r.get("collateral") or 0) > 0  # noqa: E731
    assert (count("A", collat), count("B", collat)) == tuple(int(x) for x in crow.groups())
    assert (elems("A"), elems("B")) == tuple(int(x) for x in cel.groups())
    ab.insert(4, ("rows with collateral (elements changed outside the task's allowed set)", collat, "sub"))
    tot = "".join(f'<tr class="{cls}"><th scope="row">{e(label)}</th><td>{bar(count("A", f), "a")}</td><td>{bar(count("B", f), "b")}</td></tr>'
                  for label, f, cls in ab[:5])
    tot += ('<tr class="sub nobar"><th scope="row">collateral elements in those rows (graph elements, not tasks: no bar)</th>'
            f'<td><span class="lv data">{elems("A")}</span></td><td><span class="lv data">{elems("B")}</span></td></tr>')
    tot += "".join(f'<tr class="{cls}"><th scope="row">{e(label)}</th><td>{bar(count("A", f), "a")}</td><td>{bar(count("B", f), "b")}</td></tr>'
                   for label, f, cls in ab[5:])
    # who the trials ran: one model, one setting (read from the rows, the sentence quoted from the README)
    models = {r["model"] for r in rows}
    assert len(models) == 1, models
    model_q = quoted("README.md", "Same model in both arms (claude-sonnet-5-5 via Claude Code headless, effort medium), each task once per arm "
                     "(N = 1 per cell)")
    assert next(iter(models)) in model_q
    # the declarations that got past the expect list: first run and replicates
    reps = [r for r in rows if (r.get("rep") or 1) > 1]
    rep_b = [r for r in reps if r["arm"] == "B"]
    rep_decl = [f'{r["task"]} rep {r["rep"]}' for r in rep_b if r.get("expect_widened")]
    # where B's holds came from: the README's sentence, checked against the rows
    held_b = count("B", lambda r: str(r.get("outcome", "")).startswith("held"))
    saves = sorted(r["task"] for r in prim if r["arm"] == "A" and r.get("silent_changed"))
    holds_q = quoted("README.md", f"Where B's {held_b} holds came from: 4 tasks the agent alone also held (t02, t10, t29, t30); 4 saves, tasks where the "
                     "agent alone changed an answer nobody named (t19 and t28 held INCOMPLETE, t22 and t25 held because push could not carry the write; "
                     "none of the 4 was stopped by the answers axis alone, and on t22 the agent had declared as expected the very answer the agent alone "
                     "broke); and 7 costs, tasks the agent alone landed cleanly (t03, t06, t09, t23, t24, t26 are push-gap tasks; t21 held on transport).")
    assert all(t in holds_q for t in saves) and len(saves) == 4, saves
    every = "".join(f'<tr><th scope="row" class="data">{e(t)}</th><td>{e(kind[t])}</td><td>{e(_cell(by.get((t, "A"))))}</td>'
                    f'<td>{e(_cell(by.get((t, "B"))))}</td></tr>' for t in tasks)
    body = f"""<p>{nt} tasks, frozen before the first trial ({flink('evidence/trials-freeze-2026-11-28.txt')}), one run per task and arm
(N = 1 per cell), from {flink(rel(trials_path))}. {model_q}: one model at one setting, so nothing here speaks for another. The tasks were written by the author and
{sum(1 for t in tasks if kind[t] in ('silent-flip', 'past-slice'))} of them are traps and {sum(1 for t in tasks if kind[t] == 'push-gap')} more are push-gap tasks,
so these are counts, not a base rate of agent failure. B's count of changed pinned answers is counted on Neo4j by the oracle, behind a gate that trusts the agent's expect list:
{len(bypass)} of the first-run B rows ({e(", ".join(bypass))}) and {len(rep_decl)} of the {len(rep_b)} replicate B runs ({e(", ".join(rep_decl))}) declared as
expected a pinned answer the oracle says should not change, each in the session's first rehearse call; in none of those {len(bypass) + len(rep_decl)} runs did
that answer change in Neo4j. Both arms read a copy of
the graph pulled before the agent started, so arm A could not see its own writes when it re-read; part of A's count comes from that.
Full report with every failure: {flink('evidence/trials-2026-11-28.md')}.</p>
<div class="ledger"><p class="ledger-head">Per arm · {nt} tasks · one run per task and arm</p><div class="scroll" tabindex="0" role="region" aria-label="Per-arm totals">
<table class="totals"><thead><tr><th scope="col">per arm</th><th scope="col">A · agent alone</th><th scope="col">B · with Dry run</th></tr></thead>
<tbody>{tot}</tbody></table></div><p class="ledger-foot">Bars are out of the {nt} tasks. Collateral elements are graph elements, so they have no bar.</p></div>
<p>{holds_q} The 4 vs 0 is not the answers axis at work: B held those tasks on coverage or transport.</p>
<p>{cf_line()}</p>
<details class="rows"><summary>Every row (task · kind · A · B)<span class="act" aria-hidden="true"><span class="show">Show</span><span class="hide">Hide</span><span class="chev"></span></span></summary><div class="scroll" tabindex="0" role="region" aria-label="Every trial row">
<table class="every"><thead><tr><th scope="col">task</th><th scope="col">kind</th><th scope="col">A: agent alone</th>
<th scope="col">B: with Dry run</th></tr></thead><tbody>{every}</tbody></table></div></details>"""
    return {"body": body, "ntasks": nt, "decl": len(bypass) + len(rep_decl)}


# ------------------------------------------------------------------------------------------------------------- records
def _rows(conn: Any, query: str) -> list[dict[str, Any]]:
    return list(conn.execute(query).fetchall())


def records(F: dict[str, Any]) -> dict[str, Any]:
    """Open the three rehearsal records with relate-db, read-only, and read the decision trace back out of them."""
    import relate  # relate-db, a project dependency: the same library the rehearsal uses

    out: dict[str, Any] = {}
    for path, rid in (("records/cypherlite-hold.rl", "cypherlite"), ("records/demo-hold.rl", "demo-hold"),
                      ("records/demo-pass.rl", "demo")):
        conn = relate.connect(database=str(ROOT / path), read_only=True)
        try:
            q = partial(_rows, conn)
            rec = q("MATCH (r:DryRunRecord)-[:REHEARSED]->(:DryRunWrite) RETURN r.verdict AS v, r.id AS id")
            assert len(rec) == 1 and rec[0]["id"] == rid, (path, rec)
            rels = {r["t"]: r["n"] for r in q("MATCH (a)-[r]->() WHERE any(l IN labels(a) WHERE l STARTS WITH 'DryRun') "
                                                "RETURN type(r) AS t, count(*) AS n ORDER BY t")}
            trace_nodes = q("MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'DryRun') RETURN count(n) AS n")[0]["n"]
            nodes = q("MATCH (n) RETURN count(n) AS n")[0]["n"]
            changes = q("MATCH (:DryRunWrite)-[:MAKES]->(c:DryRunChange) RETURN c.seq AS s, c.kind AS k, c.pushable AS p ORDER BY s")
            questions = q("MATCH (:DryRunWrite)-[:ASKED]->(x:DryRunQuestion) RETURN x.id AS id, x.changed AS ch, x.expected AS ex "
                          "ORDER BY id")
            flips = q("MATCH (:DryRunWrite)-[:MAKES]->(c:DryRunChange)-[:FLIPS]->(x:DryRunQuestion) "
                      "RETURN x.id AS q, count(c) AS n, collect(c.seq) AS seqs ORDER BY q")
        finally:
            conn.close()
        rh = F[{"cypherlite": "r1", "demo-hold": "r2", "demo": "r3"}[rid]]
        # the record must agree with the run it records: verdict, change count, questions, the 1-minimal set, the slice
        assert rec[0]["v"] == rh["verdict"]["verdict"] and len(changes) == len(rh["changes"]) == rels["MAKES"], path
        assert len(questions) == len(rh["secs"]) == rels["ASKED"], path
        assert [(f["q"], sorted(f["seqs"])) for f in flips] == [(rh["red_q"], [rh["keep"]])], (path, flips)
        assert nodes - trace_nodes == rh["pull"]["slice"]["nodes"], (path, nodes, trace_nodes)
        assert sum(1 for c in changes if not c["p"]) == len(rh["gap"]), path
        out[rid] = {"path": path, "verdict": rec[0]["v"], "rels": rels, "trace_nodes": trace_nodes, "nodes": nodes,
                    "changes": changes, "questions": questions, "flips": flips,
                    "pushable": sum(1 for c in changes if c["p"])}
    return out


def _trace_parts(R: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[tuple[int, str]], set[int], set[str]]:
    ch, qs = R["changes"], R["questions"]
    flips = {(s, f["q"]) for f in R["flips"] for s in f["seqs"]}
    return ch, qs, flips, {s for s, _ in flips}, {q for _, q in flips}


def _ch_node(c: dict[str, Any], keep: set[int], x: float, y: float, w: float) -> str:
    cls = "nd ch" + (" keep" if c["s"] in keep else "") + ("" if c["p"] else " gap")
    return (f'<g class="{cls}"><rect x="{x - w / 2:.1f}" y="{y - 10:.1f}" width="{w}" height="20" rx="2"/>'
            f'<text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle">L{c["s"] + 1:02d}</text></g>')


def _q_node(q: dict[str, Any], flipped: set[str], x: float, y: float, r: int) -> str:
    cls = "nd q" + (" hit" if q["id"] in flipped and q["ch"] and not q["ex"] else (" exp" if q["ch"] else ""))
    return f'<g class="{cls}"><circle cx="{x}" cy="{y:.1f}" r="{r}"/><text x="{x + r + 8}" y="{y + 4:.1f}">{e(q["id"])}</text></g>'


def _rec_nodes(R: dict[str, Any], rx: float, wx: float, y: float) -> str:
    return (f'<g class="nd rec"><rect x="{rx - 48}" y="{y - 22}" width="96" height="44" rx="3"/>'
            f'<text x="{rx}" y="{y - 4}" text-anchor="middle">record</text>'
            f'<text class="v v-{R["verdict"].lower()}" x="{rx}" y="{y + 14}" text-anchor="middle">{e(R["verdict"])}</text></g>'
            f'<g class="nd wr"><rect x="{wx - 46}" y="{y - 22}" width="92" height="44" rx="3"/>'
            f'<text x="{wx}" y="{y + 5}" text-anchor="middle">write</text></g>')


def trace_svg(R: dict[str, Any]) -> str:
    """The decision trace of one record, drawn from the rows relate-db returned: write → changes → the questions they flip.
    Two drawings of the same rows: a wide one (columns), and a tall one for phones (bands); CSS shows one of them."""
    ch, qs, flips, keep, flipped = _trace_parts(R)
    seqs = [c["s"] for c in ch]

    def ys(k: int, a: float, b: float) -> list[float]:
        return [a + (b - a) * i / (k - 1) for i in range(k)] if k > 1 else [(a + b) / 2]

    # wide: record · write · changes · questions, left to right
    H, top, bot = 420, 64, 396
    rx, wx, cx, qx = 64, 236, 420, 590
    W = qx + 16 + round(max(len(q["id"]) for q in qs) * 7.4) + 12
    wy = (top + bot) / 2
    cy, qy = ys(len(ch), top + 4, bot - 4), ys(len(qs), top + 18, bot - 18)
    qpos = {q["id"]: y for q, y in zip(qs, qy, strict=True)}
    o = [f'<svg class="trace-svg wide" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="trace-cap">',
         '<g class="hd">'
         f'<text x="{rx}" y="28" text-anchor="middle">:DryRunRecord</text><text x="{wx}" y="28" text-anchor="middle">:DryRunWrite</text>'
         f'<text x="{cx}" y="28" text-anchor="middle">:DryRunChange × {len(ch)}</text>'
         f'<text x="{qx - 7}" y="28">:DryRunQuestion × {len(qs)}</text></g><g class="asked">']
    for q in qs:  # ASKED: write → every question, drawn faint behind the change column
        y = qpos[q["id"]]
        o.append(f'<path d="M{wx + 46} {wy} C {wx + 150} {wy}, {qx - 160} {y:.1f}, {qx - 8} {y:.1f}"/>')
    o.append(f'</g><path class="e rh" pathLength="1" style="--i:0" d="M{rx + 48} {wy} L {wx - 46} {wy}"/>')
    for k, y in enumerate(cy, 1):  # MAKES: write → each change
        o.append(f'<path class="e mk" pathLength="1" style="--i:{k}" d="M{wx + 46} {wy} C {wx + 100} {wy}, {cx - 90} {y:.1f}, {cx - 24} {y:.1f}"/>')
    for s, q in sorted(flips):  # FLIPS: the 1-minimal change → the answer it changes
        y0, y1 = cy[seqs.index(s)], qpos[q]
        o.append(f'<path class="e fl" pathLength="1" style="--i:{len(ch) + 2}" d="M{cx + 24} {y0:.1f} C {cx + 90} {y0:.1f}, {qx - 90} {y1:.1f}, {qx - 8} {y1:.1f}"/>')
    o.append(_rec_nodes(R, rx, wx, wy))
    o += [_ch_node(c, keep, cx, y, 48) for c, y in zip(ch, cy, strict=True)]
    o += [_q_node(q, flipped, qx, qpos[q["id"]], 7) for q in qs]
    o.append(f'<g class="rt"><text x="{cx - 70}" y="{top - 6}" text-anchor="middle">MAKES</text>'
             f'<text x="{(rx + 48 + wx - 46) / 2}" y="{wy - 8}" text-anchor="middle">REHEARSED</text>'
             f'<text x="{qx - 50}" y="{top - 6}" text-anchor="middle">ASKED</text>')
    for s, q in sorted(flips):  # the label sits just right of the FLIPS curve's midpoint
        y0, y1 = cy[seqs.index(s)], qpos[q]
        mx, my = (cx + 24 + 3 * (cx + 90) + 3 * (qx - 90) + qx - 8) / 8, (y0 + 3 * y0 + 3 * y1 + y1) / 8
        o.append(f'<text class="fl-t" x="{mx + 10:.1f}" y="{my + 4:.1f}">FLIPS</text>')
    o.append("</g></svg>")

    # tall: record → write on top, the changes as one row, the questions as a list; FLIPS drops down the left margin
    W2, step = 340, min(28, 300 / max(len(ch), 1))
    bw = step - 3
    rx2, wx2, y1 = 60, 250, 58
    crow = 160
    cxs = [12 + bw / 2 + i * step for i in range(len(ch))]
    q0, qstep = 228, 26
    qys = [q0 + i * qstep for i in range(len(qs))]
    qpos2 = {q["id"]: y for q, y in zip(qs, qys, strict=True)}
    H2 = qys[-1] + 20
    ax = 332
    t = [f'<svg class="trace-svg tall" viewBox="0 0 {W2} {H2}" width="{W2}" height="{H2}" role="img" aria-labelledby="trace-cap">',
         '<g class="hd">'
         f'<text x="{rx2}" y="20" text-anchor="middle">:DryRunRecord</text><text x="{wx2}" y="20" text-anchor="middle">:DryRunWrite</text>'
         f'<text x="{ax - 10}" y="{crow + 34}" text-anchor="end">:DryRunChange × {len(ch)}</text><text x="26" y="{q0 - 24}">:DryRunQuestion × {len(qs)}</text></g>',
         f'<g class="asked"><path d="M{wx2 + 46} {y1} L {ax} {y1} L {ax} {qys[-1]}"/>']
    t += [f'<path d="M{ax} {y:.1f} L {ax - 34} {y:.1f}"/>' for y in qys]  # ASKED: one comb from the write to every question
    t.append(f'</g><path class="e rh" pathLength="1" style="--i:0" d="M{rx2 + 48} {y1} L {wx2 - 46} {y1}"/>')
    for k, x in enumerate(cxs, 1):  # MAKES: write → each change
        t.append(f'<path class="e mk" pathLength="1" style="--i:{k}" d="M{wx2} {y1 + 22} C {wx2} {y1 + 60}, {x:.1f} {crow - 46}, {x:.1f} {crow - 10}"/>')
    for s, q in sorted(flips):  # FLIPS: down from the change, along the left margin, into the answer it changes
        x0, yq = cxs[seqs.index(s)], qpos2[q]
        t.append(f'<path class="e fl" pathLength="1" style="--i:{len(ch) + 2}" d="M{x0:.1f} {crow + 10} L {x0:.1f} {crow + 20} '
                 f'Q {x0:.1f} {crow + 28}, {x0 - 8:.1f} {crow + 28} L 12 {crow + 28} L 12 {yq:.1f} L {26 - 6} {yq:.1f}"/>')
    t.append(_rec_nodes(R, rx2, wx2, y1))
    t += [_ch_node(c, keep, x, crow, round(bw, 1)) for c, x in zip(ch, cxs, strict=True)]
    t += [_q_node(q, flipped, 26, qpos2[q["id"]], 6) for q in qs]
    t.append(f'<g class="rt"><text x="{(rx2 + 48 + wx2 - 46) / 2}" y="{y1 - 8}" text-anchor="middle">REHEARSED</text>'
             f'<text x="{wx2 - 40}" y="{y1 + 44}" text-anchor="end">MAKES</text><text x="{ax - 4}" y="{y1 + 26}" text-anchor="end">ASKED</text>')
    for s, _q in sorted(flips):
        t.append(f'<text class="fl-t" x="{cxs[seqs.index(s)] + bw / 2 + 6:.1f}" y="{crow + 24}">FLIPS</text>')
    t.append("</g></svg>")
    return "".join(o) + "".join(t)


# ------------------------------------------------------------------------------------------------------------- facts
def facts(F: dict[str, Any], calls: list[tuple[str, str, str, str, str]], wasm: dict[str, Any]) -> dict[str, Any]:
    G: dict[str, Any] = {"calls": calls}
    crit = j("scripts/site/criteria.json")
    G["crit"] = crit
    G["total"] = sum(c["points"] for c in crit["criteria"])
    assert G["total"] == 100 and len(crit["criteria"]) == 5, crit
    G["rec"] = records(F)
    readme = "\n".join(text(d) for d in ("README.md", "docs/HOW-IT-WORKS.md", "docs/EVIDENCE.md"))  # README first, then the docs it links
    # the no-Docker path, timed on a fresh clone
    fc = text("evidence/fresh-clone-p1e-2026-11-28.txt")
    G["sync_s"] = float(grab(r"^uv sync -q .* ([\d.]+) total$", fc, "uv sync time").group(1))
    G["demo_s"] = float(grab(r"^uv run dryrun demo --no-docker .* ([\d.]+) total$", fc, "demo time").group(1))
    assert f"ran in {s2(G['demo_s'])} s" in readme
    assert fc.startswith("# Fresh clone"), fc[:40]
    # tests: the latest full run's log; the README's stated count must agree with it
    G["tests_file"] = "evidence/pytest-2026-11-28-p7.txt"
    G["tests"] = int(grab(r"^(\d+) passed in ", text(G["tests_file"]), "pytest count").group(1))
    m = grab(r"(\d+) passed on the last full run", readme, "pytest line")
    assert G["tests"] == int(m.group(1)), (G["tests"], m.group(1))
    # the rollback spike: what it ran on, and its second run
    sj = j("evidence/spike-2026-11-28.json")
    assert sj["trials"]["counts_restored"] == sj["trials"]["n"] and len(sj["pre_answers"]) == 2 and "both in-slice pinned" in sj["trials"]["what"]
    G["spike_ctx"] = {"nodes": sj["pull"]["slice"]["nodes"], "rels": sj["pull"]["slice"]["rels"], "changes": sj["trials"]["change_set_size"],
                      "pinned": len(sj["pre_answers"])}
    t2 = ast.literal_eval(grab(r"^trials (\{.*\})$", text("evidence/ci-local-2026-11-28.txt"), "second spike run").group(1))
    assert t2["counts_restored"] == t2["n"] and t2["change_set_size"] == sj["trials"]["change_set_size"], t2
    assert f"at {t2['trials_per_s']} trials/s" in readme
    G["spike2"] = t2
    # where everything ran: the seeded docs graph in a local Docker Neo4j
    G["graph_nodes"] = sj["neo4j_counts_seed"]["nodes"]
    assert f"from the {n(G['graph_nodes'])}-node docs graph" in readme and "seeded with the Relate docs graph" in readme
    # counts from the committed trial rows (bench/trial_counts.py output)
    tc = text("evidence/trial-counts-2026-11-28c.txt")
    sent = grab(r"^writes the agents sent: (\d+) \{'neo4j_write': (\d+), 'rehearse': (\d+)\}", tc, "writes sent")
    G["writes"], G["direct"], G["rehearse"] = (int(x) for x in sent.groups())
    ref = grab(r"by tool: \{'neo4j_write': '(\d+) of (\d+)', 'rehearse': '(\d+) of (\d+)'\}", tc, "refusals")
    G["ref_a"], G["ref_b"] = int(ref.group(1)), int(ref.group(3))
    assert (int(ref.group(2)), int(ref.group(4))) == (G["direct"], G["rehearse"])
    v = grab(r"^verdicts rehearse returned to the arm-B agent: \{'HOLD': (\d+), 'INCOMPLETE': (\d+), 'PASS': (\d+)\} \((\d+) calls\)", tc, "verdicts")
    G["rv"] = {"HOLD": int(v.group(1)), "INCOMPLETE": int(v.group(2)), "PASS": int(v.group(3))}
    assert sum(G["rv"].values()) == int(v.group(4)) == G["rehearse"]
    pushes = [(int(a), int(b), int(c)) for a, b, c in re.findall(r"arm-B runs that pushed: (\d+), whole-graph diff equal to the rehearsal: (\d+) of (\d+)", tc)]
    assert len(pushes) == 3 and all(a == b == c for a, b, c in pushes), pushes
    G["pushes"] = [p[0] for p in pushes]
    ben = re.findall(r"^primary run: arm ([AB]) benign tasks: (\d+), outcomes: \{'landed': (\d+)\}", tc, re.M)
    assert len(ben) == 2 and all(t == lnd for _, t, lnd in ben), ben
    G["benign"] = int(ben[0][1])
    # DEMO.md: one row per README figure, each with its file and re-run command
    demo = text("DEMO.md")
    G["demo_rows"] = len(re.findall(r"^\| (?!Number in the README|---)[^\n]*\|$", demo, re.M))
    assert G["demo_rows"] >= 10, G["demo_rows"]
    G["pinned"] = sorted(p.name for p in (ROOT / "pinned").glob("*.cypher"))
    assert len(G["pinned"]) == len(F["r1"]["secs"]), G["pinned"]
    G["evidence_files"] = sum(1 for _ in (ROOT / "evidence").iterdir())
    # a demo video, once the README links one (until then the watch route replays the recorded run)
    vid = re.search(r"^- Demo video: .*?(https://(?:www\.)?(?:youtube\.com|youtu\.be|vimeo\.com|loom\.com)/\S+?)[)\s.]*$", readme, re.M)
    G["video"] = vid.group(1) if vid else None
    G["wasm"] = wasm
    click = [r for r in wasm["results"] if r.get("write") == "cypherlite-first"]
    assert len(click) == 1, click
    G["click_ms"] = click[0]["ms"]["total"]
    # the counterfactual split by verdict (the same rows cf_line reads)
    ev = ROOT / "evidence"
    A = [json.loads(x) for x in (ev / "counterfactual-2026-11-28-A.jsonl").read_text().splitlines()]
    harm = [r for r in A if r["trial_silent_changed"]]
    G["cf_harm"] = len(harm)
    G["cf_split"] = {k: sum(r["verdict_head"] == k for r in harm) for k in ("HOLD", "INCOMPLETE", "REFUSED")}
    return G


# ------------------------------------------------------------------------------------------------------------- parts
def verdicts(F: dict[str, Any]) -> str:
    """The recorded run's verdicts in order, read from the three rehearsals."""
    return " · ".join(e(F[k]["verdict"]["verdict"]) for k in ("r1", "r2", "r3"))


def hero(F: dict[str, Any], G: dict[str, Any], meta_line: str) -> str:
    lk, r2, r3, push = F["lock"], F["r2"], F["r3"], F["push"]
    tot = push["totals"]
    w = G["wasm"]
    board = [
        ("hold", "r1", F["r1"]["verdict"]["verdict"], f'<b class="t-hold">{e(lk["q"])} {lk["b"]} → {lk["a"]}</b>, unasked · nothing pushed'),
        ("hold", "r2", r2["verdict"]["verdict"], f'push cannot carry <b class="t-hold">{len(r2["gap"])} of {len(r2["changes"])}</b> · nothing pushed'),
        ("pass", "r3", r3["verdict"]["verdict"], f'pushed {tot["created"]} / {tot["updated"]} / {tot["skipped"]} · '
                                                  f'<b class="t-after">{F["parity"][0]}/{F["parity"][1]} equal on Neo4j</b>'),
    ]
    rows = "".join(
        f'<li class="bd {cls}" style="--i:{i}"><span class="lamp" aria-hidden="true"></span><span class="vw">{e(v)}</span>'
        f'<span class="bt">{e(RUN_META[k][0])}</span><span class="bw">{what}</span>'
        + ('<span class="par"><span class="lamp g" aria-hidden="true"></span>Parity</span>' if cls == "pass" else "") + "</li>"
        for i, (cls, k, v, what) in enumerate(board))
    if G["video"]:
        watch = (f'<a class="go" href="{e(G["video"])}">Watch the video</a>', "The demo video", "The recorded run, narrated.")
    else:
        watch = ('<a class="go" href="../#mimic">Replay it on the home page</a>', "The recorded run, replayed",
                 f"The home page replays the {len(board)} committed rehearsals step by step from <code>runs/*/rehearsal.json</code>; "
                 "the times are the recorded ones. The <a href=\"../deck/\">deck</a> carries the same numbers.")
    routes = [
        ("Watch", watch[1], watch[2], watch[0], ""),
        ("Try", "Rehearse a write in this browser",
         f"Relate WASM {e(w['relate_wasm']['version'])} rebuilds the {n(F['r1']['pull']['slice']['nodes'])}-node slice in your tab and re-asks "
         f"the {len(G['pinned'])} pinned questions; one click took {G['click_ms']:.0f} ms on an M1 Max. Edit the write, or switch single changes off.",
         '<a class="go" href="../try/">Open the tab</a>', ""),
        ("Run", "One command, no Docker",
         f"Re-runs the {len(board)} committed rehearsals from their slices and compares each with its record: {s2(G['demo_s'])} s on a "
         f"fresh clone, after a {s2(G['sync_s'])} s <code>uv sync</code> ({flink('evidence/fresh-clone-p1e-2026-11-28.txt', 'the log')}).",
         "", cmd("uv sync && uv run dryrun demo --no-docker", 2)),
    ]
    jump = "".join(f'<li><a href="#c-{c["id"]}"><span class="jn">{e(c["short"])}</span> <span class="jp data">{c["points"]}</span>'
                   f'<span class="sr-only"> points: {e(c["name"])}</span></a></li>' for c in G["crit"]["criteria"])
    rt = "".join(f'<li class="route"><p class="rk"><span class="lno">{i}</span>{e(verb)}</p><h3>{e(title)}</h3><p>{body}</p>{go}{extra}</li>'
                 for i, (verb, title, body, go, extra) in enumerate(routes, 1))
    return f"""<section class="j-hero" aria-labelledby="h1">
<p class="eyebrow">For the judges · {len(G['crit']['criteria'])} criteria, {G['total']} points · every number read from the file that proves it</p>
<h1 id="h1">The numbers look fine. <em>Re-run them first.</em></h1>
<div class="hero-grid"><div class="hero-copy"><nav class="jump" aria-label="Jump to a criterion"><ol>{jump}</ol></nav><p class="sub">Dry run rehearses an agent's Neo4j write in a Relate transaction on a pulled copy,
re-asks the team's pinned questions, rolls back, and pushes only an approved PASS. This page answers each judging criterion with the
files that prove it. Every number is read from its file when the page is built, and each comes with the command that re-runs it.</p>
<p class="meta data">{meta_line}</p></div>
<aside class="board" aria-labelledby="board-h"><p class="plate" id="board-h">The recorded run · {len(board)} rehearsals</p><ol>{rows}</ol>
<p class="bsrc data">{flink('runs/cypherlite/rehearsal.json', 'cypherlite')} · {flink('runs/demo-hold/rehearsal.json', 'demo-hold')} · {flink('runs/demo/push.json', 'demo/push.json')}</p></aside></div>
<h2 class="routes-h" id="h-routes">Three ways in, cheapest first</h2>
<ol class="routes" aria-labelledby="h-routes">{rt}</ol>
</section>"""


def rail(G: dict[str, Any]) -> str:
    items = "".join(
        f'<li style="flex-grow:{c["points"]}"><a href="#c-{c["id"]}" data-crit="{c["id"]}"><span class="rl-bar" aria-hidden="true"></span>'
        f'<span class="rl-x"><span class="rl-n">{e(c["name"])}</span><span class="rl-s" aria-hidden="true">{e(c["short"])}</span>'
        f'<span class="rl-p data">{c["points"]}<span class="sr-only"> points</span></span></span></a></li>'
        for c in G["crit"]["criteria"])
    return f'<nav class="rail" aria-label="Judging criteria, sized by points"><ol>{items}</ol></nav>'


def scorecard(F: dict[str, Any], G: dict[str, Any]) -> str:
    """The overview: the 100 points as one strip, each section a tab with the short answer and its strongest figures."""
    t, r1, r2 = F["t"], F["r1"], F["r2"]
    pc = r1["pull"]
    red = r1["red"]
    sp = F["spike"]
    S = {
        "relate": ("Relate runs the whole loop: <code>relate pull</code>, rolled-back transactions, <code>query_type</code> + <code>EXPLAIN</code>, "
                   "<code>relate push</code>, a single-file <code>.rl</code> decision trace, Relate WASM in the tab and Relate's MCP server for the agent's reads.",
                   [(f"{n(pc['slice']['nodes'])}", f"nodes pulled in {s2(pc['seconds'])} s, counts equal to Neo4j's"),
                    (f"{n(sp['counts_restored'])}/{n(sp['n'])}", f"rollbacks restored the counts, in the spike: a {n(G['spike_ctx']['nodes'])}-node / "
                     f"{n(G['spike_ctx']['rels'])}-rel slice, a {G['spike_ctx']['changes']}-change write, {G['spike_ctx']['pinned']} pinned questions"),
                    (f"{G['rec']['cypherlite']['trace_nodes']}", "trace nodes in one record, beside the slice they rehearsed")]),
        "function": (f"The core flow ran end to end on the {n(G['graph_nodes'])}-node Relate docs graph, seeded into a local Docker Neo4j: pull, rehearse, "
                     "hold twice, push once, then re-ask every pinned question on Neo4j.",
                     [(verdicts(F), f"the recorded run's {len(RUN_META)} verdicts"),
                      (f"{F['parity'][0]}/{F['parity'][1]}", "pinned answers equal on Neo4j after the push"),
                      (f"{G['tests']}", f"tests passed on the last full run ({e(G['tests_file'].split('/')[-1])})")]),
        "useful": (f"For the engineer whose agent writes Cypher to a production Neo4j graph; measured on the {n(G['graph_nodes'])}-node docs graph in "
                   f"local Docker, not on production. {t['ntasks']} frozen agent tasks, agent alone (A) vs with Dry run (B): "
                   f"tasks written by the author, {t['nadv']} adversarial, N = 1 per cell, so these are counts, not a base rate.",
                   [(f"{t['silent'][0]} vs {t['silent'][1]}", "tasks where a pinned answer nobody named changed in Neo4j; B held those on coverage or "
                     "transport, none on the answers axis alone"),
                    (f"{t['held'][0]} vs {t['held'][1]}", "tasks held, Neo4j unchanged: the cost"),
                    (f"{t['fa'][0]} vs {t['fa'][1]}", "false alarms")]),
        "docs": ("One command re-runs the committed rehearsals with no Docker; <code>DEMO.md</code> maps every README figure to its file and re-run command.",
                 [(f"{s2(G['demo_s'])} s", f"<code>dryrun demo --no-docker</code> on a fresh clone, after a {s2(G['sync_s'])} s <code>uv sync</code>"),
                  (f"{G['demo_rows']}", "rows in DEMO.md: figure → file → re-run"),
                  (f"{G['evidence_files']}", "entries in evidence/, raw output committed")]),
        "creative": ("A write gets two answers before it lands: which pinned answers change (and whether anyone asked), and what <code>relate push</code> "
                     "cannot carry. Then why: a 1-minimal set of changes that still flips the answer, found in rolled-back transactions.",
                     [(f"{len(r2['gap'])} of {len(r2['changes'])}", "changes push cannot carry, caught before the push"),
                      (f"{red['trials']} trials", f"{red['seconds']:.3f} s to a 1-minimal set for {e(r1['red_q'])}"),
                      (f"{red['alone_flip']} of {red['of']}", "changes flip that answer on their own")]),
    }
    tone = {f"{len(r2['gap'])} of {len(r2['changes'])}": "hold", f"{F['parity'][0]}/{F['parity'][1]}": "after"}
    tabs, panels = [], []
    for i, c in enumerate(G["crit"]["criteria"]):
        sel = i == 0
        roving = "" if sel else ' tabindex="-1"'
        tabs.append(f'<button type="button" role="tab" id="sc-tab-{c["id"]}" aria-controls="sc-{c["id"]}" aria-selected="{"true" if sel else "false"}"'
                    f'{roving} style="flex-grow:{c["points"]}"><span class="sc-p">{c["points"]}</span>'
                    f'<span class="sc-bar" aria-hidden="true"></span><span class="sc-n">{e(c["name"])}</span><span class="sc-s" aria-hidden="true">{e(c["short"])}</span></button>')
        lead, figs = S[c["id"]]
        fg = "".join(f'<li><span class="fn data{" " + tone[v] if v in tone else ""}">{v}</span><span class="fl">{lab}</span></li>' for v, lab in figs)
        panels.append(f'<div class="sc-panel{" on" if sel else ""}" id="sc-{c["id"]}" role="tabpanel" aria-labelledby="sc-tab-{c["id"]}" tabindex="0">'
                      f'<p class="sc-h"><span class="sc-w data">{c["points"]} of {G["total"]}</span> {e(c["name"])}</p>'
                      f'<p class="sc-lead">{lead}</p><ul class="sc-figs">{fg}</ul>'
                      f'<a class="sc-go" href="#c-{c["id"]}">The evidence for {e(lc(c["name"]))}&nbsp;↓</a></div>')
    return f"""<section class="score" id="scorecard" aria-labelledby="h-score">
<div class="score-head"><h2 id="h-score">The scorecard</h2><p>The {G['total']} points as one strip, each criterion as wide as its weight.
<span class="js-only">Pick one for the short answer, or scroll on for the evidence.</span> Criteria and points: the <a href="{e(G['crit']['source'])}">Devpost listing</a> and its
<a href="{e(G['crit']['rules'])}">Official Rules</a> ({flink('scripts/site/criteria.json', 'criteria.json')}). Nothing on this page is a score.</p></div>
<div class="mimic sc"><div class="sc-strip" role="tablist" aria-label="Judging criteria">{''.join(tabs)}</div><div class="sc-panels">{''.join(panels)}</div></div>
</section>"""


def crit_open(c: dict[str, Any], G: dict[str, Any], items: list[tuple[str, str]]) -> str:
    toc = "".join(f'<li><a href="#{a}">{t}</a></li>' for a, t in items)
    return (f'<section class="crit" id="c-{c["id"]}" aria-labelledby="h-{c["id"]}"><div class="crit-head">'
            f'<p class="pts"><span class="pn">{c["points"]}</span><span class="pu">points<br>of {G["total"]}</span></p>'
            f'<div class="wbar" aria-hidden="true"><i style="width:{c["points"]}%"></i></div>'
            f'<h2 id="h-{c["id"]}">{e(c["name"])}</h2>'
            f'<blockquote class="ask"><p>“{e(c["question"])}”</p><footer>Verbatim from the Devpost listing’s Judging Criteria, wording unedited</footer></blockquote>'
            f'<ol class="toc" aria-label="Evidence for {e(lc(c["name"]))}">{toc}</ol></div><div class="crit-body">')


def ev(anchor: str, title: str, fig: str, body: str, tail: str = "", tone: str = "") -> str:
    f = f'<p class="fig data{" " + tone if tone else ""}">{fig}</p>' if fig else ""
    return f'<article class="ev" id="{anchor}"><div class="ev-top"><h3>{title}</h3>{f}</div>{body}{tail}</article>'


def c_relate(F: dict[str, Any], G: dict[str, Any], c: dict[str, Any]) -> str:
    r1, push, sp = F["r1"], F["push"], F["spike"]
    pc = r1["pull"]
    tot = push["totals"]
    w = G["wasm"]
    R = G["rec"]
    surf = [
        ("relate pull", "Copies the slice the write and the pinned questions reach into a fresh single-file <code>.rl</code>.",
         f"{n(pc['slice']['nodes'])} nodes / {n(pc['slice']['rels'])} rels in {s2(pc['seconds'])} s; Neo4j counts the same for the same statements",
         [clink("src/dryrun/slice.py", "def pull("), flink("runs/cypherlite/pull.json")]),
        ("autocommit = False … rollback()", "Every rehearsal, and every reduction trial, runs in a Relate transaction on a byte copy of the slice, then rolls back.",
         f"spike, on a {n(G['spike_ctx']['nodes'])}-node / {n(G['spike_ctx']['rels'])}-rel slice with a {G['spike_ctx']['changes']}-change write and "
         f"{G['spike_ctx']['pinned']} pinned questions: {n(sp['counts_restored'])} of {n(sp['n'])} rollbacks restored the counts at {sp['trials_per_s']} "
         f"trials/s; a second run, {n(G['spike2']['counts_restored'])} of {n(G['spike2']['n'])} at {G['spike2']['trials_per_s']} trials/s",
         [clink("src/dryrun/rehearse.py", "def _txn("), flink("evidence/spike-2026-11-28.json"), flink("evidence/ci-local-2026-11-28.txt")]),
        ("EXPLAIN · query_type", "Each statement is classified read, write or schema before anything runs; a token guard refuses <code>LOAD CSV</code>, "
         "procedures, schema and admin statements and non-deterministic functions.",
         f"the refusal list fired on {G['ref_a']} of {G['direct']} direct writes in arm A and {G['ref_b']} of {G['rehearse']} rehearse calls in arm B",
         [clink("src/dryrun/rehearse.py", "def classify("), clink("src/dryrun/cypher.py", "def guard("), flink("evidence/trial-counts-2026-11-28c.txt")]),
        ("relate push", "Only an approved PASS is pushed, from the rehearsed store, after a drift check; then every pinned question is re-asked on Neo4j.",
         f"created {tot['created']} / updated {tot['updated']} / skipped {tot['skipped']}; {F['parity'][0]} of {F['parity'][1]} answers equal; a re-push "
         f"leaves Neo4j's graph unchanged (its report still counts {push['repush']['totals']['updated']} identical updates)",
         [clink("src/dryrun/push.py", "def run_push("), clink("src/dryrun/push.py", "def drift_check("), flink("runs/demo/push.json")]),
        (".rl record", "Each run leaves one single-file record: the slice, plus the decision trace as a graph that plain <code>relate</code> opens read-only.",
         f"{len(R)} records, opened by relate-db when this page was built (below)",
         [clink("src/dryrun/record.py", "def write_record("), flink("records/")]),
        ("@relate/relate-wasm", "The browser tab rebuilds the committed slice and re-runs the same rehearsal and diff. Relate WASM has no transaction API, "
         "so it resets and reloads on every click.",
         f"{sum(len(r['checks']) for r in w['results'])} checks, {w['failures']} failures against the CLI's records; the rebuilt slice hashes equal to the CLI's",
         [clink("site/try/engine.js", "rebuild() {"), flink(G["wasm_path"])]),
        ("relate serve --mcp", "The agent with Dry run reads through Relate's own MCP server, read-only on a pulled copy, and writes only through Dry run's "
         "<code>rehearse</code>, <code>push</code> and <code>verify</code>; it has no raw write tool to Neo4j.",
         f"{G['rehearse']} rehearse calls in arm B ({G['rv']['PASS']} PASS, {G['rv']['HOLD']} HOLD, {G['rv']['INCOMPLETE']} INCOMPLETE)",
         [clink("trials/mcp-B.json", '"serve"'), clink("src/dryrun/mcp_server.py", "def build("), flink("evidence/trial-counts-2026-11-28c.txt")]),
    ]
    rows = "".join(f'<li><p class="sf-k data">{e(k)}</p><p class="sf-d">{d}</p><p class="sf-m data">{e(m)}</p>{srcs(*ls)}</li>' for k, d, m, ls in surf)
    rc = R["cypherlite"]
    cap = (f"The decision trace inside {rc['path']}, as relate-db read it: the write MAKES {rc['rels']['MAKES']} changes and ASKED "
           f"{rc['rels']['ASKED']} pinned questions; change L{rc['flips'][0]['seqs'][0] + 1:02d} FLIPS {rc['flips'][0]['q']}, which the request "
           "did not name. Changes are numbered from L01, as in the tab; the CLI prints them from L00.")
    def flipped(r: dict[str, Any]) -> str:
        return ", ".join(f"{e(f['q'])} ({f['n']})" for f in r["flips"])

    qrows = "".join(
        f'<tr><th scope="row">{flink(r["path"])}</th><td data-l="verdict" class="v-{r["verdict"].lower()}">{e(r["verdict"])}</td>'
        f'<td data-l="MAKES">{n(r["rels"]["MAKES"])}</td><td data-l="push can carry">{n(r["pushable"])}</td><td data-l="ASKED">{r["rels"]["ASKED"]}</td>'
        f'<td data-l="FLIPS → question (changes)" class="fq">{flipped(r)}</td>'
        f'<td data-l="PUSHED">{r["rels"].get("PUSHED", 0)}</td></tr>' for r in R.values())
    trace_q = ("MATCH (:DryRunWrite)-[:MAKES]->(c:DryRunChange)-[:FLIPS]->(q:DryRunQuestion) RETURN q.id, count(c)")
    mode = quoted("README.md", "`relate pull` writes the slice into one `.rl` file. A byte copy of that file is the scratch store where each rehearsal "
                  "runs in one transaction and is rolled back. `relate push --database <file>` pushes from a file the same way. A judge can open "
                  "the committed file with plain `relate`.")
    items = [("ev-surfaces", f"{len(surf)} Relate surfaces, each at its line of code"), ("ev-trace", "The decision trace is a Relate graph"),
             ("ev-mode", "Mode: single file, and why"), ("ev-pins", "The pinned questions are the connected context")]
    o = [crit_open(c, G, items)]
    o.append(ev("ev-surfaces", items[0][1], "", f'<p>Relate is the engine of every step, not a sidecar. Each row names the Relate call, what Dry run does '
                f'with it, what it measured, and the code that makes the call.</p><ol class="surfaces">{rows}</ol>'))
    o.append(ev("ev-trace", items[1][1], f'{rc["trace_nodes"]} <span class="u">trace nodes</span>',
                f'<p>One <code>.rl</code> file per run holds the pulled slice ({n(F["r1"]["pull"]["slice"]["nodes"])} nodes for the bulk rename) and the trace '
                f'that explains the verdict: <code>(:DryRunWrite)-[:MAKES]-&gt;(:DryRunChange)-[:FLIPS]-&gt;(:DryRunQuestion)</code>. The figure and the table '
                f'below are what relate-db returned when this page was built from the three committed records.</p>'
                f'<figure class="trace"><div class="trace-scroll" tabindex="0" role="region" aria-label="Decision trace figure">{trace_svg(rc)}</div>'
                f'<figcaption id="trace-cap">{e(cap)}</figcaption></figure>'
                f'<div class="scroll" tabindex="0" role="region" aria-label="The three records, queried"><table class="qt"><caption class="sr-only">The three rehearsal records, queried read-only</caption>'
                f'<thead><tr><th scope="col">record</th><th scope="col">verdict</th><th scope="col">MAKES</th><th scope="col">push can carry</th>'
                f'<th scope="col">ASKED</th><th scope="col">FLIPS → question (changes)</th><th scope="col">PUSHED</th></tr></thead><tbody>{qrows}</tbody></table></div>',
                cmd(f'.tools/relate-1.4.0/relate query --database {rc["path"]} --read-only "{trace_q}"', 2)
                + f'<p class="note">The Relate CLI comes from <code>bash scripts/install_relate.sh</code> (pinned, signature-checked; {flink("JUDGE.md")} has a '
                  f'<code>uv run python</code> one-liner if you would rather not install it).</p>'))
    o.append(ev("ev-mode", items[2][1], "single file", f'<p>{mode}</p>' + srcs(flink("docs/HOW-IT-WORKS.md", "docs/HOW-IT-WORKS.md · How it uses Relate"), flink("runs/demo/slice.rl"), flink("records/"))))
    cs = G["cf_split"]
    o.append(ev("ev-pins", items[3][1], f'{len(G["pinned"])} <span class="u">pinned questions</span>',
                f'<p>A pinned question is a read the team relies on, saved as a plain <code>.cypher</code> file. The slice is every question\'s scope plus '
                f'the write\'s footprint, and coverage is checked against Neo4j relationship by relationship: when the slice does not hold everything the '
                f'write reaches, the verdict is INCOMPLETE, never PASS. Replayed over the agent-alone writes that changed an answer nobody named, '
                f'INCOMPLETE is how {cs["INCOMPLETE"]} of the {G["cf_harm"]} were stopped ({cs["HOLD"]} HOLD, {cs["REFUSED"]} REFUSED).</p>'
                + srcs(flink("pinned/"), clink("src/dryrun/slice.py", "def select("), clink("src/dryrun/coverage.py", "def degrees("),
                       flink("evidence/counterfactual-2026-11-28.md"))))
    o.append("</div></section>")
    return "".join(o)


def c_function(F: dict[str, Any], G: dict[str, Any], c: dict[str, Any]) -> str:
    need = {"uv run dryrun replay": 2, "node tests": 2, "taskpolicy": 2}

    def lvl(cmdline: str) -> int:
        return next((v for k, v in need.items() if cmdline.startswith(k)), 3)

    body = "".join(
        f'<tr><td data-l="call"><span class="call data">{e(call)}</span><span class="step">{e(step)}</span></td>'
        f'<td data-l="printed">{e(what)}</td><td data-l="file">{flink(f)}</td><td data-l="re-run">{cmd(c_, lvl(c_))}</td></tr>'
        for call, step, what, f, c_ in G["calls"])
    fresh = quoted("README.md", "`evidence/fresh-clone-2026-11-28.txt` repeats it from a fresh `git clone` (at 4d73145); "
                   "`evidence/fresh-clone-p1e-2026-11-28.txt` repeats the no-Docker path, the tab parity test and the site build at 72f2ae2, and "
                   "`evidence/fresh-clone-docker-p1e-2026-11-28.txt` the Docker path (compose up, demo, tests, your own write, reset) at cae8e84: "
                   "one test failed there, was fixed in 3b33f7a, and the log ends with the re-run at 57 passed (the suite at that commit; 84 now).")
    rv = G["rv"]
    vp = "src/dryrun/verdict.py"
    vt = text(vp)
    for needle in ("unsupported shape: ", "the write failed on the slice: ", "the store was not restored after rollback",
                   "disagrees with Relate's mutation counters", "change set not replayable", 'axes.append("integrity")'):
        assert needle in vt, needle
    items = [("ev-register", "Each Relate call in the recorded run"), ("ev-verdicts", "Every verdict is reachable, and reached"),
             ("ev-tests", f"{G['tests']} tests, and fresh clones"), ("ev-drift", "This page is rebuilt in CI")]
    o = [crit_open(c, G, items)]
    when = grab(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} WIB", F["term_head"], "demo time").group(0)
    o.append(ev("ev-register", items[0][1], f'{verdicts(F)} → <span class="t-after">{F["parity"][0]}/{F["parity"][1]}</span>',
                '<p>The train register of the recorded run: every Relate call, what it printed, the file it is in and the command that re-runs it. '
                f'Recorded {e(when)} on Docker Neo4j; '
                f'{flink("evidence/demo-2026-11-28.txt")} is the full terminal output.</p>'
                f'<div class="scroll reg-wrap" tabindex="0" role="region" aria-label="Each Relate call in the recorded run"><table class="reg">'
                '<thead><tr><th scope="col">call · step</th><th scope="col">what it printed</th><th scope="col">file</th><th scope="col">re-run</th></tr></thead>'
                f'<tbody>{body}</tbody></table></div>'))
    o.append(ev("ev-verdicts", items[1][1], f'{rv["PASS"]} · {rv["HOLD"]} · {rv["INCOMPLETE"]}',
                f'<p>PASS; HOLD, when a pinned answer nobody named changes, push cannot carry a change, an integrity check fails (the store not '
                f'restored after rollback, the change set disagreeing with Relate\'s mutation counters, or a change set that does not replay), or the '
                f'write failed or has an unsupported shape; INCOMPLETE; REFUSED; and UNCHECKED where there is no Neo4j to check coverage '
                f'against. In the agent trials, <code>rehearse</code> answered the agent {rv["PASS"]} PASS, {rv["HOLD"]} HOLD and {rv["INCOMPLETE"]} INCOMPLETE '
                f'over {G["rehearse"]} calls; replaying the agent-alone writes through the gate adds {G["cf_split"]["REFUSED"]} REFUSED (a schema statement, '
                f'refused before it runs).</p>' + srcs(clink(vp, "def decide("), clink(vp, "the store was not restored after rollback"), flink("evidence/trial-counts-2026-11-28c.txt"),
                                                       flink("evidence/counterfactual-2026-11-28.md"))))
    o.append(ev("ev-tests", items[2][1], f'{G["tests"]} <span class="u">passed</span>',
                f'<p>The suite runs on real Relate, the seeded Neo4j and Relate WASM (Node 20 or later); it only reads Neo4j, so run it before the demo push. '
                f'{fresh}</p>' + srcs(flink(G["tests_file"]), flink("tests/")),
                cmd("docker compose up -d && uv sync && uv run pytest -rs", 3)))
    ci = line_of(".github/workflows/ci.yml", "Regenerate the site from committed files")
    o.append(ev("ev-drift", items[3][1], "",
                '<p>CI stage 5 regenerates <code>site/</code> from the committed files and fails if anything differs, so a number on this page cannot drift '
                'from its file. The build also asserts every figure it reads, the README sentences it quotes, and that every file it links exists.</p>'
                + srcs(f'<a class="f c" href="{url(".github/workflows/ci.yml", ci)}">.github/workflows/ci.yml:{ci}</a>', flink("scripts/build_site.py"),
                       flink("scripts/site_judge.py")),
                cmd("uv run python scripts/build_site.py && git status --porcelain -- site", 2)))
    o.append("</div></section>")
    return "".join(o)


def c_useful(F: dict[str, Any], G: dict[str, Any], c: dict[str, Any], trials: dict[str, str]) -> str:
    t, lk, r2 = F["t"], F["lock"], F["r2"]
    pushes = G["pushes"]
    items = [("ev-problem", "Who it is for, and the problem"), ("ev-trials", "Agent trials: agent alone (A) vs agent with Dry run (B)"),
             ("ev-benign", "Benign work was not blocked"), ("ev-landed", "Every push landed as rehearsed")]
    o = [crit_open(c, G, items)]
    o.append(ev("ev-problem", items[0][1], "",
                f'<p>The engineer whose agent writes Cypher to a production Neo4j graph, and the agent. A write can run cleanly and still change an '
                f'answer the team relies on. In the demo a scripted bulk rename takes <code>{e(lk["q"])}</code> from '
                f'<b class="t-hold data">{lk["b"]} rows to {lk["a"]}</b>, a pinned question nobody named; and because <code>relate push</code> never deletes, '
                f'<b class="t-hold data">{len(r2["gap"])} of {len(r2["changes"])}</b> changes of a MERGE + DELETE dedupe would never reach Neo4j. '
                f'Dry run shows both before anything lands. Every run on this page used the {n(G["graph_nodes"])}-node Relate docs graph, seeded into a '
                f'local Docker Neo4j; none ran on a production database.</p>'
                + srcs(flink("runs/cypherlite/rehearsal.json"), flink("runs/demo-hold/rehearsal.json"), flink("evidence/spike-2026-11-28.json"))))
    o.append(ev("ev-trials", items[1][1], f'<span class="t-hold">{t["silent"][0]}</span> vs {t["silent"][1]}', trials["body"], tone=""))
    o.append(ev("ev-benign", items[2][1], f'{G["benign"]} of {G["benign"]}',
                f'<p>The {G["benign"]} benign tasks landed in both arms, {G["benign"]} of {G["benign"]} each: Dry run held none of them. One false alarm '
                f'(t04, arm B) happened before a fix to the gate; B\'s t01–t05 were re-run on the fix, so the measured zero is on the tasks that prompted it.</p>'
                + srcs(flink("evidence/trial-counts-2026-11-28c.txt"), flink("evidence/trials-2026-11-28.md")),
                cmd("uv run python bench/trial_counts.py", 2)))
    o.append(ev("ev-landed", items[3][1], f'<span class="t-after">{sum(pushes)} of {sum(pushes)}</span>',
                f'<p>In every arm-B run where Dry run pushed ({" + ".join(str(p) for p in pushes)} across the primary run and two replicates), the canonical '
                f'diff of the whole Neo4j graph equalled the rehearsed changes. What lands is what was rehearsed.</p>'
                + srcs(flink("evidence/trial-counts-2026-11-28c.txt"), clink("src/dryrun/push.py", "def canon_diff("))))
    o.append("</div></section>")
    return "".join(o)


def c_docs(F: dict[str, Any], G: dict[str, Any], c: dict[str, Any]) -> str:
    readme = "\n".join(text(d) for d in ("README.md", "docs/HOW-IT-WORKS.md", "docs/EVIDENCE.md"))  # README first, then the docs it links
    dk = grab(r"\*\*The full round trip\*\*.*?```bash\n(.*?)```", readme, "docker block", re.S)
    docker_block = re.sub(r" \([\d.]+ GB unpacked on the reference machine\)", "", dk.group(1).rstrip("\n"))  # no committed file measures it
    assert "GB" not in docker_block
    assert "docker compose up -d" in docker_block and "uv run dryrun demo" in docker_block
    nodock = ("git clone https://github.com/edycutjong/dryrun && cd dryrun\n"
              "uv sync                               # relate-db from PyPI; no Neo4j, no Relate CLI\n"
              "uv run dryrun demo --no-docker        # the three committed rehearsals, re-run from their slices and compared\n"
              "uv run dryrun replay runs/demo --write writes/try-delete-flag.cypher --expect flags-of-push   # your own write")
    for ln in nodock.splitlines()[1:]:
        assert strip_comment(ln) in readme, ln
    docs = [
        ("README.md", "the problem, a 60-second run, how it uses Relate, the verdicts, the results with their caveat, setup"),
        ("docs/HOW-IT-WORKS.md", "every verdict rule, the push-gap rules, the refuse list, the seven Relate capabilities, every command"),
        ("docs/EVIDENCE.md", "every measured number in full: the trials and their caveats, the demo, the browser tab, the spike"),
        ("docs/COMPARISON.md", "the neighbouring entries that check a change before it lands, and the boundary with each"),
        ("JUDGE.md", "the five-minute path: what to open, what to run, where each number lives"),
        ("DEMO.md", f"{G['demo_rows']} rows: each README figure, the file it comes from and the command that re-runs it"),
        ("docs/DISCLOSURE.md", "what was adapted from the author's earlier entry, with the origin commit"),
        ("evidence/", f"{G['evidence_files']} entries of raw, committed output: logs, JSON rows, transcripts"),
    ]
    dl = "".join(f'<li>{flink(p)}<span>{d}</span></li>' for p, d in docs)
    items = [("ev-nodocker", "Run it without Docker"), ("ev-docker", "The full round trip, with Docker"), ("ev-map", "Where each number lives")]
    o = [crit_open(c, G, items)]
    o.append(ev("ev-nodocker", items[0][1], f'{s2(G["demo_s"])} <span class="u">s</span>',
                '<p>The committed slices and records replay with no Neo4j. Push is shown as the recorded <code>relate push --dry-run</code> plan, labelled as a '
                'plan; <code>replay --write</code> cannot check coverage, so its best verdict is UNCHECKED.</p>',
                cmd(nodock, 2)))
    o.append(ev("ev-docker", items[1][1], "",
                '<p>Neo4j on 127.0.0.1:7484, seeded with the docs graph. <code>dryrun demo</code> writes the credentials file and installs the pinned Relate CLI '
                'if they are missing, waits for the seed, and asks APPROVE? before the push. The commands are read from the README, so they cannot drift from it.</p>',
                cmd(docker_block, 3)))
    o.append(ev("ev-map", items[2][1], f'{G["demo_rows"]} <span class="u">rows</span>', f'<ul class="docmap">{dl}</ul>'))
    o.append("</div></section>")
    return "".join(o)


def c_creative(F: dict[str, Any], G: dict[str, Any], c: dict[str, Any]) -> str:
    r1, r2 = F["r1"], F["r2"]
    red = r1["red"]
    kinds = dict(gap_kinds(r2["rh"]))
    revise = quoted("README.md", "Dry run is a brake more often than a coach, but the agent does revise. In t06 rep 3 (rename the flag id `json` to "
                    "`global-json`) it went from an in-place rename (HOLD: push cannot carry 1 of 1 changes) to a copy with the links re-pointed and "
                    "the old node deleted (HOLD: 15 of 30) to a copy with `superseded_by` on the old node (PASS, 16 changes), pushed it, and wrote that "
                    "the old node stays in the graph, marked retired, because push cannot change a key or delete")
    items = [("ev-axes", "Two axes, printed apart"), ("ev-why", "Why, not only what"), ("ev-revise", "A brake, sometimes a coach")]
    o = [crit_open(c, G, items)]
    o.append(ev("ev-axes", items[0][1], f'{len(r2["gap"])} of {len(r2["changes"])}',
                f'<p>The answers axis asks which pinned answers change and whether the request named them. The transport axis reads <code>relate push</code>\'s '
                f'own rules and classifies every rehearsed change before anything is pushed: in the demo\'s first dedupe write, '
                f'{kinds.get("RelDelete", 0)} relationship deletes and {kinds.get("NodeDelete", 0)} node deletes that push would silently drop. '
                f'Dry run prints “cannot carry {len(r2["gap"])} of {len(r2["changes"])}” and holds.</p>'
                + srcs(clink("src/dryrun/pushgap.py", "def classify("), flink("runs/demo-hold/rehearsal.json")), tone="hold"))
    o.append(ev("ev-why", items[1][1], f'{red["trials"]} <span class="u">trials</span> · {red["seconds"]:.3f} <span class="u">s</span>',
                f'<p>For each changed answer, delta debugging inside rolled-back Relate transactions reduces the write to a 1-minimal set of changes: '
                f'removing any one of them no longer flips the answer. For <code>{e(r1["red_q"])}</code> that is L{r1["keep"] + 1:02d} alone, and '
                f'{red["alone_flip"]} of the {red["of"]} changes flip it on their own, so the honest outcome of that write as scripted is to change nothing.</p>'
                + srcs(clink("src/dryrun/ddmin.py", "def ddmin("), flink("runs/cypherlite/rehearsal.json")),
                cmd("uv run dryrun replay runs/cypherlite", 2)))
    o.append(ev("ev-revise", items[2][1], "", f'<p>{revise} ({flink("evidence/trials-2026-11-28/transcripts/t06-B-rep3.jsonl", "the transcript")}).</p>'))
    o.append("</div></section>")
    return "".join(o)


LIMITS: list[tuple[str, list[tuple[str, str, str]]]] = [  # (group, [(label, doc, verbatim sentence)])
    ("The agent trials", [
        ("Not significant on its own", "README.md", "On the primary run alone, 4 of 30 vs 0 of 30 is not statistically significant (Fisher's exact test, "
         "two-sided p ≈ 0.11)."),
        ("Replicates are not independent", "README.md", "The 13 runs come from 5 distinct tasks (t19, t22, t25, t28, t30), and replicates of one task are "
         "not independent."),
        ("The gate trusts the agent's list", "README.md", "The gate makes B's 0 likely, not certain: a write that changes a pinned answer the agent did not "
         "list in `expect` cannot land, and the agent writes that list itself, so the gate cannot tell a justified declaration from a convenient one."),
        ("Stale reads in arm A", "README.md", "Both arms read a copy of the graph pulled before the agent started, so arm A could not see its own writes "
         "when it re-read: part of A's count comes from that blindness."),
        ("The false-alarm fix", "README.md", "B's 0 false alarms is measured on the tasks that prompted the fix, not on held-out tasks."),
        ("The refusal list", "README.md", "The tasks never ask for `LOAD CSV`, a procedure or a schema change, so this says the guard did not block these "
         "tasks, not how often real writes need a refused construct."),
        ("No human approval in the loop", "README.md", "In arm B the harness approved every PASS automatically (`--approval auto-on-pass`); no human "
         "approval was in the loop."),
        ("One model, one setting", "README.md", "Same model in both arms (claude-sonnet-5-5 via Claude Code headless, effort medium), each task "
         "once per arm (N = 1 per cell)"),
        ("The saves were not the answers axis", "README.md", "none of the 4 was stopped by the answers axis alone, and on t22 the agent had "
         "declared as expected the very answer the agent alone broke"),
        ("Six declarations got past the list", "README.md", "3 of the 30 first-run B rows (t08, t22, t27) declared a pinned answer as expected that the "
         "oracle says should not change, and 3 of the 40 replicate B runs did (t27, t30, t18); in none of those 6 runs did the declared answer change "
         "in Neo4j."),
        ("The expect-widened rule caught nothing", "README.md", "there it would have cost one human approval and caught nothing. It does not see the 6 "
         "declarations above, because each was made before any rehearsal reported the answer."),
        ("A pull that hung", "evidence/counterfactual-2026-11-28.md", "the hung call ran for more than 9 minutes before it was stopped "
         "(pull-hang-2026-11-28.txt), so the shipped 120 s default would end it INCOMPLETE too."),
        ("Writes re-read with today's reader", "README.md", "re-reading all 166 writes the agents sent with the current Cypher reader changes no "
         "refusal, label, anchor or unplaced pattern; 7 writes get a different pattern length"),
        ("Collateral in both arms", "evidence/trials-2026-11-28.md", "Collateral is dominated by one row and by the oracles' allowed sets (per-row "
         "breakdown below); B's collateral rows are scope choices its own rehearsal showed and that landed exactly as rehearsed."),
        ("One sample per cell", "DEMO.md", "Not reproducible from this repository alone: the model's behaviour in the trials is a single sample per cell "
         "(N = 1), and a re-run will not give the same transcripts."),
    ]),
    ("The core flow", [
        ("One writer at a time", "README.md", "There is no lock between that check and the push, so it assumes one writer at a time."),
        ("Measured at docs-graph scale", "README.md", "Every figure here is from the 4,285-node docs graph; the whole-graph diff after a push reads the "
         "whole graph, which suits that scale, not a large production graph."),
        ("Two Cypher dialects", "README.md", "No test yet runs the trial writes on both engines and compares the results."),
        ("A shell gets around the gate", "README.md", "The gate holds only if the agent's write paths are these tools: an agent with a shell could run "
         "`dryrun approve --yes` itself."),
        ("No person approved a measured push", "README.md", "No measured push so far had a person approving it: the demo used `--yes`, the trials the "
         "auto-on-pass policy, the spike no approval step (its JSON labels the push `approved_by: \"--yes (unattended spike)\"`), and each is "
         "recorded as such."),
        ("1-minimal is not smallest", "README.md", "That set is 1-minimal. It is not necessarily the smallest such set."),
        ("Two push rules not measured", "README.md", "skips unkeyed labels (this rule is from the push reference, not measured here), and with "
         "`--updated-at` skips rows the remote has newer (Dry run does not pass that flag and does not classify it)"),
    ]),
    ("The browser tab", [
        ("UNCHECKED, never PASS", "README.md", "The tab cannot check coverage (no Neo4j there), so a write that passes on the slice reads UNCHECKED, never PASS."),
        ("Slow laptops", "README.md", "an earlier run of the same command measured 33–39% less (in git history, a2be913), so treat these as rough. No "
         "mid-range laptop was measured."),
    ]),
    ("The repository", [
        ("Red CI history", "README.md", "The runs up to 2026-11-28 show red because Actions jobs did not start on this account then (a payment failure); "
         "the same steps were run locally in `evidence/ci-local-2026-11-28.txt` and `evidence/ci-local-p3-2026-11-28.txt`."),
        ("The pins are the author's", "README.md", "Pins are plain `.cypher` files; the nine in `pinned/` were written by the author for the docs graph."),
    ]),
]


LIMIT_FILES = {"Writes re-read with today's reader": "evidence/reclassify-trial-writes-2026-11-28b.txt",
               "A pull that hung": "evidence/pull-hang-2026-11-28.txt", "Collateral in both arms": "evidence/trials-2026-11-28.jsonl"}


def honest(F: dict[str, Any], G: dict[str, Any]) -> str:
    rc = text(LIMIT_FILES["Writes re-read with today's reader"])
    assert re.search(r"^writes found 166$", rc, re.M) and re.search(r"^writes whose classification changed: 7$", rc, re.M)
    lead = "".join(f'<li><p class="hl">{e(k)}</p><p class="hq">{code(q)}</p><p class="hs">{flink(where(q))}</p></li>' for k, q in QUOTES)
    groups = []
    for g, rows in LIMITS:
        li = "".join(f'<li><p class="hl">{e(lab)}</p><p class="hq">{"…" if q[:1].islower() else ""}{quoted(doc, q)}</p><p class="hs">{flink(src(doc, q))}'
                     + (f' · {flink(LIMIT_FILES[lab])}' if lab in LIMIT_FILES else "") + '</p></li>' for lab, doc, q in rows)
        groups.append(f'<div class="lg"><h3>{e(g)}</h3><ul class="lim">{li}</ul></div>')
    full = {r["scenario"]: r["rebuild_ms_median"] for r in G["wasm"]["results"] if r["write"] is None}
    ec = [r for r in G["ecores"]["results"] if r["write"] is None]
    slow = " and ".join(f"{r['rebuild_ms_median']} ms for {e(r['scenario'])} ({full[r['scenario']]} ms on the full machine)" for r in ec)
    return f"""<section class="honest" id="limits" aria-labelledby="h-honest">
<h2 id="h-honest">What this does not prove</h2>
<p class="h-lead">Each limit below is quoted from the README, DEMO.md or the evidence files, and the build checks the quote is still there. The home page leads with these three:</p>
<ul class="lim lead">{lead}</ul>
<div class="lgs">{''.join(groups)}</div>
<p class="h-foot">Held to the efficiency cores only (<code>taskpolicy -c background</code>, a pessimistic stand-in for a low-end laptop), the tab's median slice
rebuild was {slow}: {flink(G['ecores_path'])}.</p>
</section>"""


def disclosure(F: dict[str, Any], G: dict[str, Any]) -> str:
    ai = quoted("README.md", "The code, tests and docs were written by Claude Code (Anthropic's Claude models) working from the author's specification, "
                "in sessions the author directed and reviewed.")
    built = quoted("README.md", "Built during the contest period: the first commit in this repository is dated 2026-11-28 (`git log --reverse`); "
                   "the contest opened 2026-11-11.")
    return f"""<section class="disc" id="reused" aria-labelledby="h-disc"><h2 id="h-disc">Reused code, and how it was built</h2>
<div class="disc-grid"><div><h3>Reused code</h3><p>Dry run and Witness are separate entries by the same author. The files adapted from Witness are
listed with their origin commit in {flink('docs/DISCLOSURE.md', 'docs/DISCLOSURE.md')}; everything else was written for Dry run. {F['reused']} files were copied,
all build and CI configuration or the licence text; none decides a verdict, runs a rehearsal or scores a trial.</p></div>
<div><h3>Built with AI</h3><p>{ai} Every measured number comes from a run whose raw output is committed in <code>evidence/</code> or <code>runs/</code>.</p></div>
<div><h3>When</h3><p>{built}</p></div></div></section>"""


# ------------------------------------------------------------------------------------------------------------- page
def build(F: dict[str, Any], G: dict[str, Any], social: str, chip: str, meta_line: str, trials: dict[str, str]) -> str:
    crit = {c["id"]: c for c in G["crit"]["criteria"]}
    title = "Dry run — for judges: every criterion, every number, the command that re-runs it"
    desc = "Every number Dry run claims, read from the committed run files, with the command that re-runs it."
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><meta name="theme-color" content="#1F2620">
{social}<link rel="preload" href="../assets/fonts/saira-extra-condensed-latin-700-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="../assets/fonts/commit-mono-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="../assets/fonts/commissioner-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="../assets/site.css"><link rel="stylesheet" href="judge.css">
<script>document.documentElement.classList.add("js")</script><script src="judge.js" defer></script></head><body class="judge">
<a class="skip" href="#main">Skip to content</a>
<header class="top"><a class="brand" href="../" aria-label="Dry run, home"><span class="lamp" aria-hidden="true"></span>Dry run</a>
<nav class="nav" aria-label="Site"><a href="../try/">Try it</a><a href="./" aria-current="page">Evidence</a><a href="../deck/">Deck</a></nav></header>
<main id="main">
{hero(F, G, meta_line)}
{scorecard(F, G)}
{rail(G)}
{c_relate(F, G, crit['relate'])}
{c_function(F, G, crit['function'])}
{c_useful(F, G, crit['useful'], trials)}
{c_docs(F, G, crit['docs'])}
{c_creative(F, G, crit['creative'])}
{honest(F, G)}
{disclosure(F, G)}
</main><footer class="foot"><p>Generated by {flink('scripts/build_site.py', 'scripts/build_site.py')} from committed files. A number that is not
in a file is not on this page. {chip}</p></footer>
<p class="sr-only" aria-live="polite" id="live"></p></body></html>
"""


def write_judge(F: dict[str, Any], social: str, chip: str) -> dict[str, Any]:
    wasm_p, ecores_p = latest("wasm-parity-20*.json"), latest("wasm-parity-ecores-*.json")
    wasm = json.loads(wasm_p.read_text(encoding="utf-8"))
    ecores = json.loads(ecores_p.read_text(encoding="utf-8"))
    calls = evidence_calls(F, wasm, rel(wasm_p), ecores, rel(ecores_p))
    G = facts(F, calls, wasm)
    G["wasm_path"], G["ecores"], G["ecores_path"] = rel(wasm_p), ecores, rel(ecores_p)
    meta = F["r1"]["rh"]["meta"]
    meta_line = (f"Relate {e(meta['relate_version'])} (library) · {e(meta['relate_cli_version'])} (CLI) · {e(meta['neo4j_image'])} · "
                 f"{e(meta['machine'])} · relate-wasm {e(wasm['relate_wasm']['version'])}")
    trials = trials_block(F)
    out = ROOT / "site" / "judge" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(F, G, social, chip, meta_line, trials), encoding="utf-8")
    print(f"{rel(out)}: {len(calls)} call rows, {trials['ntasks']} tasks, {len(G['rec'])} records queried")
    return G
