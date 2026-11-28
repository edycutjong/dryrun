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
LIVE = "https://dryrun-phi.vercel.app/"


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
    red1 = r1["red"]
    kinds2 = r2["kinds"]
    S: list[str] = []

    # 1 — cover
    S.append(slide(1, "s-cover", f"""
<p class="s-eyebrow">Relate × Neo4j · for the engineer whose agent writes Cypher to production</p>
<h1 class="s-h1">The agent's write looked fine. <em>Dry run rehearsed it first.</em></h1>
<div class="s-cover-strip" data-stage>{run_block(r1, ["st1 st2 st3 st4 st5 st6"], True, True)}</div>
<div class="s-cover-foot">
<div class="s-term" data-stage><p class="s-term-bar data">$ uv run dryrun demo --yes <span class="s-rec">recorded 2026-11-28 07:16 WIB</span></p>
<pre class="data">{term_lines(F, ["verdict: HOLD  (held on: answers)", "changed [UNASKED] lock-file-sections", "(10 of the 11 changes"])}</pre></div>
<div class="s-qr-box"><div class="s-qr" data-stage>{qr}</div><p class="data">dryrun-phi.vercel.app</p></div>
<img class="s-icon" src="../icon.svg" width="120" height="120" alt="Dry run icon">
</div>""", notes(
        "Agents now write Cypher straight into production graphs. The write on screen is a bulk rename that looks right.",
        f"Dry run pulled the slice into Relate and rehearsed it: one pinned question, lock-file-sections, goes from {lk['b']} rows to {lk['a']}. Nobody asked for that, so it holds.")))

    # 2 — who benefits, the silent failure
    cells_a = "".join('<span class="s-lamp hold"></span>' for _ in range(t["t19_a"][1]))
    cells_b = "".join('<span class="s-lamp set"></span>' for _ in range(t["t19_b"][1]))
    S.append(slide(2, "s-who", f"""
<h2 class="s-h2">Some agent writes move answers nobody named.</h2>
<blockquote class="s-task"><p class="s-k">Agent task t19, verbatim</p><p>“{L.code(t['t19_task'])}”</p></blockquote>
<div class="s-ab">
<div class="s-arm"><p class="s-k">A · agent alone · <span class="data">claude-sonnet-5-5</span></p><div class="s-lamps" data-stage>{cells_a}</div>
<p class="s-big"><b class="c-hold data">{t['t19_a'][0]} of {t['t19_a'][1]}</b> runs changed <code>{e(t['t19_q'])}</code></p></div>
<div class="s-arm"><p class="s-k">B · with Dry run</p><div class="s-lamps" data-stage>{cells_b}</div>
<p class="s-big"><b class="data">held {t['t19_b'][0]} of {t['t19_b'][1]}</b>: rehearsed first</p></div>
</div>""", notes(
        "This is a real trial, not the demo: the same task, run three times per arm on the same model.",
        "Alone, the agent renamed the page and a pinned question changed every time. With Dry run, the rehearsal saw it and the write was held.")))

    # 3 — the loop
    stations = [
        ("Pull", "relate pull", "the slice the write can touch → slice.rl"),
        ("Rehearse", "conn.rollback()", "write in a Relate transaction; ask before and after"),
        ("Explain", "ddmin", "1-minimal changes · what push cannot carry"),
        ("Push", "relate push", "only the approved, rehearsed state"),
        ("Re-ask", "parity", "the pinned questions, on Neo4j"),
    ]
    st_html = "".join(f'<li class="s-st"><span class="s-lampdot"></span><p class="s-st-n">{e(a)}</p><p class="s-st-c data">{e(b)}</p>'
                      f'<p class="s-st-d">{e(c)}</p></li>' for a, b, c in stations)
    S.append(slide(3, "s-loop", f"""
<h2 class="s-h2">One loop. Relate runs every step.</h2>
<ol class="s-flow" data-stage>{st_html}</ol>
<div class="s-exits"><p><span class="s-x hold">HOLD</span> an answer changes unasked, or push cannot carry a change</p>
<p><span class="s-x inc">INCOMPLETE</span> the write reaches past the slice</p>
<p><span class="s-x ref">REFUSED</span> <code>LOAD CSV</code>, procedures, schema, <code>rand()</code></p></div>""", notes(
        "Every step is a Relate call: pull into a single-file store, a transaction that is rolled back, delta debugging inside more transactions, then push.",
        "Three exits stop the loop before Neo4j: HOLD, INCOMPLETE and REFUSED.")))

    # 4 — beat 1, stepped
    b1_steps = ["st1", "st1 st2", "st1 st2 st3 st6", "st1 st2 st3 st4 st5 st6"]
    p1 = r1["pull"]
    S.append(slide(4, "s-beat s-beat1", f"""
<h2 class="s-h2">Beat 1 · bulk rename</h2>
<p class="s-req data">{e(r1['task'])}</p>
<div class="s-strip" data-stage>{run_block(r1, b1_steps, True, True)}</div>
<ol class="s-steps">
<li data-k="1"><b>Pull</b> <span class="data">{n(p1['slice']['nodes'])} nodes / {n(p1['slice']['rels'])} rels · {s2(p1['seconds'])} s</span></li>
<li data-k="2"><b>Rehearse</b> <span class="data">{len(r1['changes'])} changes, rolled back</span></li>
<li data-k="3"><b class="c-hold">HOLD</b> <span class="data">lock-file-sections {lk['b']} → {lk['a']}, unasked</span></li>
<li data-k="4"><b>Why</b> <span class="data">{k1}: 1-minimal · {red1['alone_flip']} of {red1['of']} flip it alone</span></li>
</ol>""", notes(
        "Press → to step. Pull, then the route sets amber: the write is rehearsed, nothing proven yet.",
        f"One section turns red: lock-file-sections loses all {lk['b']} rows. Delta debugging names {k1}; {red1['alone_flip']} of the {red1['of']} changes would do it alone. Nothing is pushed."),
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
        f"The revision marks duplicates superseded instead. PASS, push: created {tot['created']}, updated {tot['updated']}. Re-asked on Neo4j, {F['parity'][0]} of {F['parity'][1]} answers match, and the graph diff is exactly nodes +{wg['nodes_added']}/-{wg['nodes_removed']}, rels +{wg['rels_added']}."),
        steps=4))

    # 6 — agents, measured
    rows = [("Unnamed answer changed", t["silent"], True), ("Landed cleanly", t["clean"], False), ("Held", t["held"], False),
            ("False alarms", t["fa"], False)]
    body = "".join(f'<tr class="{"danger" if d else ""}"><th scope="row">{e(a)}</th><td class="data">{x}</td><td class="data">{y}</td></tr>'
                   for a, (x, y), d in rows)
    body += (f'<tr class="danger rep"><th scope="row">Re-runs, adversarial ×3</th><td class="data">{t["rep_silent"][0]}/{t["rep_runs"][0]}</td>'
             f'<td class="data">{t["rep_silent"][1]}/{t["rep_runs"][1]}</td></tr>')
    S.append(slide(6, "s-agents", f"""
<div class="s-ag-copy"><h2 class="s-h2">{t['ntasks']} frozen tasks. One model, two arms.</h2>
<p class="s-lede">Tasks and oracles committed before the first trial. The author wrote them: {t['nadv']} of {t['ntasks']} adversarial. Counts, not rates.</p></div>
<div class="s-ledger"><table><thead><tr><th scope="col">{t['ntasks']} tasks</th><th scope="col">A · alone</th><th scope="col">B · Dry run</th></tr></thead><tbody>{body}</tbody></table></div>""",
        notes(
        "Same model, claude-sonnet-5-5 headless, same prompt. Arm B adds the rehearse tool; its writes land only through approve and push.",
        f"The cost is real: B held {t['held'][1]} tasks to A's {t['held'][0]}, and landed {t['clean'][1]} cleanly to A's {t['clean'][0]}. B's zero is enforced by its gate.")))

    # 7 — Relate is the engine
    caps = [("relate pull", "slice → .rl"), ("conn.autocommit = False", "rehearse, roll back"), ("query_type + EXPLAIN", "read or write"),
            ("relate serve --mcp", "read tools + rehearse"), ("relate push", "approved state"), ("relate-wasm", "diff in the tab"),
            (".rl record", "opens in relate")]
    plates = "".join(f'<li class="s-cap"><span class="s-cap-n data">{i:02d}</span><p class="s-cap-a data">{e(a)}</p><p class="s-cap-b">{e(b)}</p></li>'
                     for i, (a, b) in enumerate(caps, 1))
    S.append(slide(7, "s-engine", f"""
<h2 class="s-h2">Relate is the engine. Remove it and nothing runs.</h2>
<ol class="s-caps">{plates}</ol>
<p class="s-foot-line data">Relate {e(r1['rh']['meta']['relate_version'])} library · {e(r1['rh']['meta']['relate_cli_version'])} CLI · @relate/relate-wasm {e(w['version'])}</p>""",
        notes(
        "Seven Relate surfaces carry the loop: pull, embedded transactions, query classification, the MCP read tools, push, WASM, and the single-file record.",
        "In the agent trials, arm B never had a raw write tool to Neo4j: Relate's read tools plus rehearse.")))

    # 8 — Relate WASM in the tab
    S.append(slide(8, "s-wasm", f"""
<div class="s-wasm-copy"><h2 class="s-h2">The same rehearsal, in a browser tab</h2>
<dl class="s-stats"><div><dt>parity checks vs the CLI records</dt><dd class="data">{w['checks']} <span>· 0 failures</span></dd></div>
<div><dt>median rebuild, bulk rename slice</dt><dd class="data">{w['rebuild']['bulk-fix']} ms</dd></div>
<div><dt>median rebuild, dedupe slice</dt><dd class="data">{w['rebuild']['dedupe']} ms</dd></div></dl>
<p class="s-lede">No Neo4j here: best verdict UNCHECKED, never PASS.</p></div>
<figure class="s-shot"><img src="../assets/try-tab.png" width="680" height="560" loading="lazy" decoding="async" alt="A capture of the Try tab after one click on the bulk rename, cropped to the verdict: HOLD; lock-file-sections, changed and unasked, 10 rows to 0">
<figcaption class="data">capture of /try/, cropped</figcaption></figure>""", notes(
        "The browser rebuilds the committed slice in Relate WASM on every click, applies the write, and asks the same pinned questions.",
        f"A parity test compares the tab with the CLI records: {w['checks']} checks, 0 failures. Without Neo4j the tab cannot check coverage, so its best verdict is UNCHECKED.")))

    # 9 — honest limits + reuse
    frags = [("The A/B", "…the counts are not a base rate of agent failure."),
             ("The cost", "…Dry run held 7 tasks the agent alone landed cleanly…"),
             ("Undone", "The 22 duplicate nodes remain on Neo4j…")]
    for _, fr in frags:
        core = fr.strip("…").strip()
        assert any(core in L.norm(q) for _, q in QUOTES), fr
    qs = "".join(f'<div class="s-q"><p>{e(f)}</p></div>' for k, f in frags)
    S.append(slide(9, "s-honest", f"""
<h2 class="s-h2">What this does not prove</h2>
<div class="s-qs">{qs}</div><p class="s-src data">quoted from README.md</p>
<div class="s-reuse"><p class="s-k">Reuse</p><p>Same author, separate entries: {F['reused']} Witness files, listed in <code>docs/DISCLOSURE.md</code>.</p></div>""",
        notes(
        "Quotes from the README. The tasks were written by the author, most of them adversarial, so the numbers are counts.",
        "Dry run and Witness are separate entries by the same author; the copied plumbing files are listed with their origin commit. The loop itself is new.")))

    # 10 — try it
    S.append(slide(10, "s-try", f"""
<h2 class="s-h2">Rehearse the next write <em>before it lands.</em></h2>
<div class="s-try-grid">
<div class="s-term s-cmd" data-stage><p class="s-term-bar data">Docker: the full round trip</p>
<pre class="data">git clone https://github.com/edycutjong/dryrun
cd dryrun &amp;&amp; docker compose up -d
uv sync
uv run dryrun demo
<span class="tl gap"># no Docker: the committed rehearsals</span>
uv run dryrun demo --no-docker</pre></div>
<div class="s-qr-box s-qr-lg"><div class="s-qr" data-stage>{qr}</div><p class="data">dryrun-phi.vercel.app</p>
<p class="s-links data">/try/ · in your browser<br>/judge/ · every number, with its file</p></div>
</div>""", notes(
        "Clone, start Neo4j with Docker, run the demo: pull, rehearse, hold, push, parity, about ten seconds on a laptop.",
        "Or open the tab and edit the write yourself. Every number in this deck is on the evidence page with its file.")))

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
<nav class="sl-ui" aria-label="Deck controls"><span class="sl-stamp">{chip}</span>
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
