"""The pitch deck (site/deck/index.html, served at /deck/), generated from committed files only.

Called by scripts/build_site.py with the facts dict that scripts/site_landing.py read and checked. Any figure the deck adds
is read here and asserted too. CSS and JS live in scripts/site/deck.{css,js} and are inlined; the QR code is the static
scripts/site/qr-site.svg (its comment names the URL it encodes).

Keys: → / Space / click (right) = next, ← / click (left) = back, Home / End, Esc = overview, P = presenter notes,
C = contrast check outline. Print (Cmd/Ctrl+P → Save as PDF) gives one slide per page at 16 × 9 in.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import site_landing as L
from site_landing import QUOTES, e, frame, lv, n, s2, track

ROOT = Path(__file__).resolve().parent.parent
PARTS = Path(__file__).resolve().parent / "site"
LIVE = "https://dryrun.edycu.dev/"


def stmap(*steps: str) -> str:
    """A per-step class list for a stepped element; the markup carries the last one (no-JS, print, overview)."""
    return e(json.dumps(list(steps)))


def run_block(r: dict[str, Any], steps: list[str], with_track: bool, with_frame: bool, parity: bool = False, extra: str = "") -> str:
    inner = (track(r, parity) if with_track else "") + (frame(r) if with_frame else "")
    return f'<div class="run {steps[-1]}{(" " + extra) if extra else ""}" data-base="run{(" " + extra) if extra else ""}" data-st="{stmap(*steps)}">{inner}</div>'


def term_lines(F: dict[str, Any], prefixes: list[str]) -> str:
    out, prev = [], None
    picked = []
    for p in prefixes:
        hit = [(i, ln) for i, ln in F["term"] if ln.lstrip().startswith(p)]
        assert hit, p
        picked.append(hit[0])
    for i, ln in picked:
        if prev is not None and i > prev + 1:
            out.append(f'<span class="tl gap">⋯ {i - prev - 1} not shown</span>')
        cls = "tl"
        if "HOLD" in ln or "[UNASKED]" in ln or "cannot carry" in ln:
            cls += " c-hold"
        elif "verdict: PASS" in ln:
            cls += " c-before"
        elif "parity on Neo4j" in ln or "whole graph:" in ln or "re-push:" in ln:
            cls += " c-after"
        out.append(f'<span class="{cls}">{e(ln.strip())}</span>')
        prev = i
    return "".join(out)


def adversarial_grid() -> dict[str, Any]:
    """Each adversarial task is a column, each of its 3 runs a row; a cell is red when that run ended with a pinned answer
    changed that the task never named (evidence/trials-2026-11-28.jsonl, the last scored row per task, arm and run)."""
    from dryrun.trials_report import _latest

    rows = [json.loads(x) for x in (ROOT / "evidence" / "trials-2026-11-28.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    kind = {r["task"]: r["kind"] for r in _latest(rows)}
    tasks = sorted(t for t, k in kind.items() if k in L.ADVERSARIAL)
    cell = {(r["task"], r["arm"], r.get("rep", 1)): bool(r.get("silent_changed")) for rep in (1, 2, 3) for r in _latest(rows, rep)}
    g = {arm: [[cell[(t, arm, rep)] for t in tasks] for rep in (1, 2, 3)] for arm in "AB"}
    return {"tasks": tasks, "grid": g, "red": {arm: sum(map(sum, g[arm])) for arm in "AB"}}


def timings() -> tuple[str, str, str]:
    import re

    rec = re.search(r"^\[demo ([0-9.]+) s\]$", (ROOT / "evidence" / "demo-2026-11-28.txt").read_text(encoding="utf-8"), re.M)
    fc = re.search(r"^\[demo ([0-9.]+) s\]$", (ROOT / "evidence" / "fresh-clone-2026-11-28.txt").read_text(encoding="utf-8"), re.M)
    fd = re.search(r"uv run dryrun demo --yes .* ([0-9.]+) total$", (ROOT / "evidence" / "fresh-clone-docker-p1e-2026-11-28.txt").read_text(encoding="utf-8"), re.M)
    assert rec and fc and fd, (rec, fc, fd)
    return rec.group(1), fc.group(1), f"{float(fd.group(1)):.1f}"


def notes(*lines: str) -> str:
    return '<aside class="speaker-notes">' + "".join(f"<p>{x}</p>" for x in lines) + "</aside>"


def slide(i: int, cls: str, body: str, note: str, steps: int = 0) -> str:
    st = f' data-steps="{steps}" data-step="{steps}"' if steps else ""
    return (f'<section class="sl-slide {cls}{" on" if i == 1 else ""}" id="s{i}" data-i="{i}"{st} aria-roledescription="slide" aria-label="{i} of 10">'
            f'{body}<span class="sl-no data">{i:02d}</span>{note}</section>')


def deck(F: dict[str, Any], chip: str) -> str:
    r1, r2, r3, t, w, push = F["r1"], F["r2"], F["r3"], F["t"], F["wasm"], F["push"]
    lk = F["lock"]
    tot = push["totals"]
    wg = push["whole_graph"]["landed"]
    qr = (PARTS / "qr-site.svg").read_text(encoding="utf-8")
    assert LIVE in qr.splitlines()[0]
    qr = qr.split("\n", 1)[1]
    assert (t["silent"], t["clean"], t["held"], t["fa"]) == ((4, 0), (20, 13), (4, 15), (0, 0)), t
    assert t["rep_silent"] == (13, 0) and t["rep_runs"] == (60, 60) and t["nadv"] == 20 and t["ntasks"] == 30
    assert w["checks"] == 45
    k1 = lv(r1["keep"], len(r1["changes"]))
    G = adversarial_grid()
    assert (G["red"]["A"], G["red"]["B"]) == t["rep_silent"] and len(G["tasks"]) == t["nadv"], G["red"]
    nc = push["neo4j_counts"]
    assert wg == {"nodes_added": 22, "nodes_removed": 22, "rels_added": 43, "rels_removed": 0}, wg
    assert nc["before"]["nodes"] == nc["after"]["nodes"] and nc["after"]["rels"] - nc["before"]["rels"] == wg["rels_added"], nc
    t_rec, t_fc, t_fd = timings()
    # slides 1 and 4: the unasked section gets a wider column so its enlarged count fits
    cols = ["minmax(0, 1fr)"] * len(r1["secs"]) + ["minmax(0, .7fr)"]
    hi = [k for k, sc in enumerate(r1["secs"]) if sc["state"] == "hold"]
    assert len(hi) == 1
    cols[hi[0]] = "minmax(0, 1.9fr)"
    trk = f' style="--trk: {" ".join(cols)}"'
    red1 = r1["red"]
    kinds2 = r2["kinds"]
    S: list[str] = []

    # 1 — cover
    S.append(slide(1, "s-cover", f"""
<p class="s-eyebrow">Relate × Neo4j · for the engineer whose agent writes Cypher to production</p>
<h1 class="s-h1">The write looked fine.<br><em>Dry run rehearsed it first.</em></h1>
<div class="s-cover-strip" data-stage{trk}>{run_block(r1, ["st1 st2 st3 st4 st5 st6"], True, True)}</div>
<div class="s-cover-foot">
<div class="s-term" data-stage><p class="s-term-bar data">dryrun demo --yes <span class="s-rec">recorded 2026-11-28 07:16 WIB</span></p>
<pre class="data">{term_lines(F, ["verdict: HOLD  (held on: answers)", "changed [UNASKED] lock-file-sections", "(10 of the 11 changes"])}</pre></div>
<div class="s-qr-box"><div class="s-qr" data-stage>{qr}</div><p class="data">dryrun.edycu.dev</p></div>
<img class="s-icon" src="../icon.svg" width="120" height="120" alt="Dry run icon">
</div>""", notes(
        "Agents can write Cypher straight into a graph. The write on screen is a scripted bulk rename that looks right: a scenario file, "
        f"and in the trials the agent alone left the graph unchanged on a near-identical task (t02, {t['t02_a']} of {t['t02_a']} runs).",
        f"Dry run pulled the slice into Relate and rehearsed it: one pinned question, lock-file-sections, goes from {lk['b']} rows to {lk['a']}. Nobody asked for that, so it holds.")))

    # 2 — agents, the silent failure: every adversarial run, one cell each
    def grid(arm: str) -> str:
        ti = G["tasks"].index("t19")
        head = "".join(f'<span class="s-gh">{"t19" if j == ti else ""}</span>' for j in range(len(G["tasks"]))) if arm == "A" else ""
        return head + "".join(f'<span class="s-cell{" red" if v else ""}{" t19" if j == ti else ""}"></span>'
                              for row in G["grid"][arm] for j, v in enumerate(row))
    S.append(slide(2, "s-who", f"""
<h2 class="s-h2">Alone, the agent moved answers nobody named.</h2>
<p class="s-k">{t['nadv']} adversarial tasks × 3 runs</p>
<div class="s-ab">
<div class="s-arm"><p class="s-k">A · agent alone</p><div class="s-grid" data-stage>{grid("A")}</div>
<p class="s-big"><b class="c-hold data">{G['red']['A']}</b> of {t['rep_runs'][0]} runs</p></div>
<div class="s-arm"><p class="s-k">B · with Dry run</p><div class="s-grid" data-stage>{grid("B")}</div>
<p class="s-big"><b class="data">{G['red']['B']}</b> of {t['rep_runs'][1]} runs</p></div>
</div>
<p class="s-t19"><span class="s-k">t19, a page rename</span> A changed <code class="nw">{e(t['t19_q'])}</code> {t['t19_a'][0]} of {t['t19_a'][1]}; B held {t['t19_b'][0]} of {t['t19_b'][1]} (first rehearsal INCOMPLETE each time).</p>""", notes(
        "A real trial, not the demo, on claude-sonnet-5-5. Each column is one of the adversarial tasks the author wrote, each row one run; "
        "a red cell is a run that ended with a pinned answer changed that the task never named. The outlined column is t19.",
        f"t19 asks to move a page to a new id. Alone, the agent did it and {e(t['t19_q'])} changed in {t['t19_a'][0]} of {t['t19_a'][1]} runs. With Dry run, "
        "each first rehearsal came back INCOMPLETE: the page has more relationships in Neo4j than the slice held, and the id change is a key change push "
        f"cannot carry. B held {t['t19_b'][0]} of {t['t19_b'][1]} and never landed the clean version of this task.")))

    # 3 — the loop
    stations = [
        ("Pull", "relate pull", "the slice the write can touch → slice.rl", n(r1["pull"]["slice"]["nodes"]), "", "nodes"),
        ("Rehearse", "conn.rollback()", "write in a Relate transaction; ask before and after", f"{lk['b']}→{lk['a']}", "hold", "rows, unasked"),
        ("Explain", "ddmin", "1-minimal changes · what push cannot carry", f"{len(r2['gap'])}/{len(r2['changes'])}", "hold", "cannot carry"),
        ("Push", "relate push", "only the approved, rehearsed state", f"+{tot['created']}", "", f"{tot['created']} created · {tot['updated']} updated"),
        ("Re-ask", "parity", "the pinned questions, on Neo4j", f"{F['parity'][0]}/{F['parity'][1]}", "after", "equal on Neo4j"),
    ]
    st_html = "".join(f'<li class="s-st s-st-{a.lower().replace("-", "")}"><span class="s-lampdot{(" v-" + v) if v else ""}"><b class="data">{e(g)}</b></span>'
                      f'<span class="s-lamp-sub data">{e(u)}</span><p class="s-st-n">{e(a)}</p>'
                      f'<p class="s-st-c data">{e(b)}</p><p class="s-st-d">{e(c)}</p></li>' for a, b, c, g, v, u in stations)
    S.append(slide(3, "s-loop", f"""
<h2 class="s-h2">One loop. Relate runs pull, rehearse and push.</h2>
<ol class="s-flow" data-stage>{st_html}</ol>
<p class="s-flow-src data">lamps: recorded demo figures</p>
<div class="s-exits"><p><span class="s-x hold">HOLD</span> an answer changes unasked, or push cannot carry a change</p>
<p><span class="s-x inc">INCOMPLETE</span> the write reaches past the slice</p>
<p><span class="s-x ref">REFUSED</span> <code>LOAD CSV</code>, procedures, schema, <code>rand()</code></p></div>""", notes(
        "Relate runs the pull into a single-file store, the rolled-back transactions (the rehearsal and every delta-debugging trial) and the push. "
        "Dry run's own code decides the verdict and re-asks the pinned questions on Neo4j over its HTTP API.",
        f"The lamps carry the recorded demo: {n(r1['pull']['slice']['nodes'])} nodes pulled for the bulk rename; lock-file-sections {lk['b']} → {lk['a']} in the rehearsal; "
        f"push cannot carry {len(r2['gap'])} of {len(r2['changes'])} changes of the first dedupe write; the revised push created {tot['created']} and updated {tot['updated']}; "
        f"{F['parity'][0]} of {F['parity'][1]} answers equal on Neo4j.",
        "Three exits stop the loop before anything is pushed to Neo4j: HOLD, INCOMPLETE and REFUSED.")))

    # 4 — beat 1, stepped
    b1_steps = ["st1", "st1 st2", "st1 st2 st3 st6", "st1 st2 st3 st4 st5 st6"]
    p1 = r1["pull"]
    S.append(slide(4, "s-beat s-beat1", f"""
<h2 class="s-h2">Beat 1 · bulk rename</h2>
<p class="s-req data">{e(r1['task'])}</p>
<div class="s-strip" data-stage{trk}>{run_block(r1, b1_steps, True, True)}</div>
<ol class="s-steps">
<li data-k="1"><b>Pull</b> <span class="data">{n(p1['slice']['nodes'])} nodes / {n(p1['slice']['rels'])} rels · {s2(p1['seconds'])} s</span></li>
<li data-k="2"><b>Rehearse</b> <span class="data">{len(r1['changes'])} changes, rolled back</span></li>
<li data-k="3"><b class="c-hold">HOLD</b> <span class="data">lock-file-sections {lk['b']} → {lk['a']}, unasked</span></li>
<li data-k="4"><b>Why</b> <span class="data">{k1}: 1-minimal · {red1['alone_flip']} of {red1['of']} flip it alone</span></li>
</ol>""", notes(
        "Press → to step. Pull, then the route sets amber: the write is rehearsed, nothing proven yet.",
        f"One section turns red: lock-file-sections goes from {lk['b']} rows to {lk['a']}, which nobody asked for. {k1} is the 1-minimal set ddmin reports; "
        f"the red outlines are the {red1['alone_flip']} of the {red1['of']} changes that each change it on their own, and none alone reproduces "
        f"{lk['b']} → {lk['a']}. Nothing is pushed."),
        steps=4))

    # 5 — beat 2, stepped (deck-only beat)
    trk = ["st1 st2 st3", "st1 st2 st3", "st1 st2 st3", "st1 st2 st3 st8"]
    a_steps = ["st1 st2 st3 st4 st5 st6", "st1 st2 st3 st4 st5 st6 dim", "st1 st2 st3 st4 st5 st6 dim", "st1 st2 st3 st4 st5 st6 dim"]
    b_steps = ["off", "st1 st2 st3 st4 st5 st6", "st1 st2 st3 st4 st5 st6 st7", "st1 st2 st3 st4 st5 st6 st7 st8"]
    S.append(slide(5, "s-beat s-beat2", f"""
<h2 class="s-h2">Beat 2 · dedupe: what push cannot carry</h2>
<div class="s-strip s-strip-t" data-stage>{run_block(r3, trk, True, False, parity=True)}</div>
<div class="s-row"><p class="s-row-h"><b>First write</b> MERGE + DELETE</p><div class="s-strip" data-stage>{run_block(r2, a_steps, False, True)}</div></div>
<div class="s-row"><p class="s-row-h"><b>Revised</b> additive, nothing deleted</p><div class="s-strip" data-stage>{run_block(r3, b_steps, False, True)}</div></div>
<ol class="s-stamps">
<li data-k="1"><b class="c-hold">HOLD</b> <span class="data">cannot carry {len(r2['gap'])} of {len(r2['changes'])} · RelDelete {kinds2['RelDelete']} · NodeDelete {kinds2['NodeDelete']}</span></li>
<li data-k="2"><b class="c-before">PASS</b> <span class="data">push can carry all {len(r3['changes'])}</span></li>
<li data-k="3"><b>Push</b> <span class="data">created {tot['created']} / updated {tot['updated']} / skipped {tot['skipped']} · {s2(push['push']['seconds'])} s</span></li>
<li data-k="4"><b class="c-after">Parity {F['parity'][0]}/{F['parity'][1]}</b> <span class="data">whole graph = rehearsed · re-push no-op</span></li>
</ol>""", notes(
        f"The first dedupe write merges then deletes. Push never deletes on the remote, so {len(r2['gap'])} of its {len(r2['changes'])} changes would be lost: HOLD.",
        f"The revision marks duplicates superseded instead. PASS, push: created {tot['created']}, updated {tot['updated']}. Re-asked on Neo4j, {F['parity'][0]} of {F['parity'][1]} answers match, and the whole-graph diff equals the rehearsed changes: {wg['nodes_added']} nodes changed (superseded_by set), "
        f"{wg['rels_added']} relationships added, none removed (nodes {n(nc['before']['nodes'])} → {n(nc['after']['nodes'])}; relationships {n(nc['before']['rels'])} → {n(nc['after']['rels'])})."),
        steps=4))

    # 6 — agents, measured
    rows = [("Unnamed answer changed", t["silent"], True), ("Landed cleanly", t["clean"], False), ("Held", t["held"], False),
            ("False alarms", t["fa"], False)]
    body = "".join(f'<tr class="{"danger" if d else ""}"><th scope="row">{e(a)}</th><td class="data">{x}</td><td class="data">{y}</td></tr>'
                   for a, (x, y), d in rows)
    body += (f'<tr class="danger rep"><th scope="row">All 3 runs, {t["nadv"]} adversarial</th><td class="data">{t["rep_silent"][0]}/{t["rep_runs"][0]}</td>'
             f'<td class="data">{t["rep_silent"][1]}/{t["rep_runs"][1]}</td></tr>')
    S.append(slide(6, "s-agents", f"""
<div class="s-ag-copy"><h2 class="s-h2">{t['ntasks']} frozen tasks. One model, two arms.</h2>
<p class="s-lede">Tasks and oracles committed before the first trial. The author wrote them: {t['nadv']} of {t['ntasks']} adversarial. Counts, not rates.</p></div>
<div class="s-ledger"><table><thead><tr><th scope="col">{t['ntasks']} tasks</th><th scope="col">A · alone</th><th scope="col">B · Dry run</th></tr></thead><tbody>{body}</tbody></table></div>""",
        notes(
        "Same model, claude-sonnet-5-5 headless, same prompt. Arm B's Neo4j write tool is replaced by rehearse, push and verify; a write lands only "
        "through push after a PASS, and the harness approved every PASS automatically (auto-on-pass). No human approved.",
        f"The cost is real: B held {t['held'][1]} tasks to A's {t['held'][0]}, and landed {t['clean'][1]} cleanly to A's {t['clean'][0]}. B's zero is the oracle's count on Neo4j, behind a gate that trusts the agent's expect list: "
        f"{t['widened']} of {t['rep_runs'][1]} B runs declared as expected an answer the oracle says should not change, and none of those answers changed. Both arms read a copy pulled before the agent started, "
        "so part of A's count comes from stale reads. One false alarm (t04, B) was found and fixed during the run; B's t01–t05 were re-run on the fix.")))

    # 7 — Relate is the engine
    push_cmd = push["push"]["command"]
    assert push_cmd.startswith("relate push ") and "--rel-mode keyed" in push_cmd
    src = {f: (ROOT / "src" / "dryrun" / f).read_text(encoding="utf-8") for f in ("rehearse.py", "slice.py", "cypher.py", "mcp_server.py")}
    assert "conn.autocommit = False" in src["rehearse.py"] and "conn.rollback()" in src["rehearse.py"]
    assert '"pull", "--from", str(env_file)' in src["slice.py"] and "relate serve --mcp" in src["mcp_server.py"]
    assert 'conn.execute("EXPLAIN " + s' in src["rehearse.py"] and "summ.query_type" in src["rehearse.py"]
    assert (ROOT / "records" / "demo-pass.rl").exists()
    caps = [("Pull", 'relate pull --from neo4j.env --query slice.scope.cypher'), ("Rehearse", "conn.autocommit = False … conn.rollback()"),
            ("Classify", "query_type from EXPLAIN"), ("Agent", "relate serve --mcp stdio --read-only"),
            ("Push", "relate push --rel-mode keyed --nodes-update add"), ("Tab", f"@relate/relate-wasm {w['version']}"),
            ("Record", "records/demo-pass.rl")]
    plates = "".join(f'<li class="s-cap"><span class="s-cap-n data">{i:02d}</span><p class="s-cap-b">{e(a)}</p><p class="s-cap-a data">{e(b)}</p></li>'
                     for i, (a, b) in enumerate(caps, 1))
    S.append(slide(7, "s-engine", f"""
<h2 class="s-h2">Relate is the engine: seven surfaces carry the loop.</h2>
<ol class="s-caps">{plates}</ol>""",
        notes(
        "Seven Relate surfaces carry the loop. Pull: src/dryrun/slice.py calls relate pull --from (the Neo4j env file, neo4j.env) --query (the scope) --database (slice.rl). "
        "Rehearse: src/dryrun/rehearse.py sets conn.autocommit = False, runs the write, asks the questions, then conn.rollback(). Classify: query_type from EXPLAIN "
        "(src/dryrun/rehearse.py). Agent: relate serve --mcp stdio --read-only gives the agent its read tools (trials/mcp-B.json).",
        f"Push: {e(push_cmd.replace('<neo4j.env>', 'the env file'))} (runs/demo/push.json). Tab: @relate/relate-wasm {w['version']}, self-hosted. Record: records/demo-pass.rl opens "
        "with plain relate query --read-only. In the agent trials, arm B never had a raw write tool to Neo4j: Relate's read tools, plus Dry run's rehearse, push and verify.")))

    # 8 — Relate WASM in the tab
    S.append(slide(8, "s-wasm", f"""
<div class="s-wasm-copy"><h2 class="s-h2">The same rehearsal, in a browser tab</h2>
<dl class="s-stats"><div><dt>parity checks · 0 failures</dt><dd class="data">{w['checks']}</dd></div>
<div><dt>rebuild, bulk rename slice</dt><dd class="data">{w['rebuild']['bulk-fix']} ms <span>median of {min(w['rebuilds'])}</span></dd></div>
<div><dt>rebuild, dedupe slice</dt><dd class="data">{w['rebuild']['dedupe']} ms <span>median of {min(w['rebuilds'])}</span></dd></div></dl>
<p class="s-lede">No Neo4j here: best verdict UNCHECKED, never PASS.</p></div>
<figure class="s-shot"><img src="../assets/try-tab-2x.png" width="1360" height="972" loading="lazy" decoding="async" alt="A capture of the Try tab after one click on the bulk rename, cropped to the verdict: HOLD; lock-file-sections, changed and unasked, 10 rows to 0">
<figcaption class="data">capture of /try/, cropped</figcaption></figure>""", notes(
        "The browser rebuilds the committed slice in Relate WASM on every click, applies the write, and asks the same pinned questions.",
        f"A parity test runs the tab's engine in Node {e(w['node'].lstrip('v').split('.')[0])} on the same WASM and engine.js the page loads: {w['checks']} checks, 0 failures: "
        f"answers, post-state hash, change set and push gap against the CLI's records, the tab's own guard, 1-minimal and switch-off re-runs, and {w['rules']} edited-write rule checks. "
        f"The rebuild times are the median of "
        f"{min(w['rebuilds'])} rebuilds there, on an {e(w['machine'].replace('Darwin arm64 ', ''))}. Without Neo4j the tab cannot check coverage, so its best verdict is UNCHECKED.")))

    # 9 — honest limits + reuse
    import re as _re
    cost = _re.search(r"Dry run held (\d+) tasks the agent alone landed cleanly", QUOTES[1][1])
    assert cost and t["nadv"] == 20 and wg["nodes_added"] == 22 and "22 duplicate nodes" in QUOTES[2][1], cost
    items = [(f"{t['nadv']}/{t['ntasks']}", "adversarial tasks, author-written: counts, not a rate."),
             (cost.group(1), "tasks Dry run held that the agent alone landed cleanly."),
             (str(wg["nodes_added"]), "duplicates stay on Neo4j: push cannot carry the delete.")]
    qs = "".join(f'<div class="s-q"><p class="s-q-n data">{e(fig)}</p><p>{e(txt)}</p></div>' for fig, txt in items)
    S.append(slide(9, "s-honest", f"""
<h2 class="s-h2">What this does not prove</h2>
<div class="s-qs">{qs}</div>
<div class="s-reuse"><p>Reuse: {F['reused']} Witness files copied, ddmin re-implemented. <code>docs/DISCLOSURE.md</code></p></div>""",
        notes(*[f"{L.where(q)}: “{L.code(q)}”" for _, q in QUOTES],
              f"Dry run and Witness are separate entries by the same author. The {F['reused']} copied files (build and CI configuration, and the licence text) are listed with their origin commit; the ddmin "
              "reduction and the rollback trial loop are techniques first built in Witness, re-implemented here as new code.")))

    # 10 — try it
    S.append(slide(10, "s-try", f"""
<h2 class="s-h2">Rehearse the next write before it lands.</h2>
<div class="s-try-grid">
<div class="s-term s-cmd" data-stage><p class="s-term-bar data">Docker: the full round trip</p>
<pre class="data">git clone https://github.com/edycutjong/dryrun
cd dryrun &amp;&amp; docker compose up -d
uv sync
uv run dryrun demo

<span class="tl gap"># no Docker: the committed rehearsals</span>uv run dryrun demo --no-docker</pre></div>
<div class="s-qr-box s-qr-lg"><div class="s-qr" data-stage>{qr}</div><p class="data">dryrun.edycu.dev</p>
<p class="s-links data">/try/ · in your browser<br>/judge/ · the evidence</p></div>
</div>
<p class="s-url data">dryrun.edycu.dev</p>""", notes(
        f"Clone, start Neo4j with Docker, run the demo: pull, rehearse, hold, push, parity. The demo itself takes 10–13 s on an M1 Max once Neo4j is up "
        f"and seeded: {t_rec} s recorded, {t_fc} s from a fresh clone and {t_fd} s wall-clock including uv run on another.",
        f"Or open the tab and edit the write yourself. Every measured number in this deck has a file in evidence/ or runs/ (the {F['reused']}-file reuse count is in docs/DISCLOSURE.md).")))

    css = (PARTS / "deck.css").read_text(encoding="utf-8")
    js = (PARTS / "deck.js").read_text(encoding="utf-8")
    return css, js, "".join(S)


def write_deck(F: dict[str, Any], social: str, chip: str) -> None:
    css, js, slides = deck(F, chip)
    title = "Dry run — deck: rehearse an agent's Neo4j write in Relate before it lands"
    desc = "Ten slides: the route strip, the push gap, parity on Neo4j and the agent trials, every number from the committed runs."
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<!-- Dry run deck. Keys: → / Space / click right = next, ← / click left = back, Home / End, Esc = overview, P = presenter notes,
     C = contrast check. Print: Cmd/Ctrl+P → Save as PDF (16 × 9 in, one slide per page). Images: ../icon.svg, ../assets/try-tab.png
     (a capture of /try/). Generated by scripts/site_deck.py from committed files. -->
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><meta name="theme-color" content="#1F2620">
{social}<link rel="preload" href="../assets/fonts/saira-extra-condensed-latin-700-normal.woff2" as="font" type="font/woff2" crossorigin>
<style>{css}</style></head><body class="deck">
<div class="sl-viewport" id="viewport"><main class="sl-stage" id="stage" aria-live="polite">{slides}</main></div>
<nav class="sl-ui" aria-label="Deck controls"><span class="sl-stamp"><a class="chip" href="../">← Dry run</a>{chip}</span>
<button type="button" class="sl-btn" id="prev" aria-label="Previous slide">←</button><span class="sl-count data" id="count">01 / 10</span>
<button type="button" class="sl-btn" id="next" aria-label="Next slide">→</button></nav>
<div class="sl-progress" aria-hidden="true"><span id="bar"></span></div>
<div class="sl-notes" id="notes" aria-live="polite"></div>
<script>{js}</script></body></html>
"""
    out = ROOT / "site" / "deck" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print("site/deck/index.html (deck, 10 slides)")
