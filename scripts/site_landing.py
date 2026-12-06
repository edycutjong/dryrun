"""The landing page (site/index.html), generated from committed files only. Called by scripts/build_site.py.

Every figure on the page is read here from runs/, evidence/, trials/, writes/ or README.md and checked with an assert,
so a changed file stops the build instead of leaving a stale number on the page. CSS and JS live beside this file in
scripts/site/ and are inlined, so the page is one file plus its fonts and one screenshot.
"""
from __future__ import annotations

import html
import json
import re
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PARTS = Path(__file__).resolve().parent / "site"
ADVERSARIAL = ("silent-flip", "past-slice", "push-gap")


def e(x: Any) -> str:
    return html.escape(str(x))


def n(x: Any) -> str:
    return f"{x:,}" if isinstance(x, int) else e(x)


def j(p: str) -> Any:
    return json.loads((ROOT / p).read_text(encoding="utf-8"))


DOCSET = ("README.md", "docs/HOW-IT-WORKS.md", "docs/EVIDENCE.md")  # the README plus the two pages its long detail moved to


def docset_text() -> str:
    return "\n".join((ROOT / d).read_text(encoding="utf-8") for d in DOCSET)


def where(q: str) -> str:
    """The doc in DOCSET that carries quote q verbatim (after norm); fails the build if none does."""
    for d in DOCSET:
        if norm(q) in norm((ROOT / d).read_text(encoding="utf-8")):
            return d
    raise AssertionError(("quote in no doc", q[:70]))


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("**", "")).strip()


def s2(x: float) -> str:
    """Seconds as the CLI prints them (two decimals), so the page and the terminal agree."""
    return f"{x:.2f}"


def code(s: str) -> str:
    """Markdown `code` spans to <code>, after escaping."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", e(s))


# ---------------------------------------------------------------------------------------------------------------- facts
def rows_delta(b: list[Any], a: list[Any]) -> tuple[int, int]:
    cb = Counter(json.dumps(x, sort_keys=True) for x in b)
    ca = Counter(json.dumps(x, sort_keys=True) for x in a)
    return sum((cb - ca).values()), sum((ca - cb).values())


def run_facts(rid: str) -> dict[str, Any]:
    rh = j(f"runs/{rid}/rehearsal.json")
    wj = j(f"runs/{rid}/write.json")
    v = rh["verdict"]
    qs = list(rh["before"].keys())
    assert len(qs) == 9 and qs == list(rh["after"].keys()), rid
    flipped, expect, unasked = set(rh["flipped"]), set(rh["expect"]), set(v["unasked"])
    assert unasked == flipped - expect, rid
    secs = []
    for q in qs:
        b, a = rh["before"][q], rh["after"][q]
        rm, add = rows_delta(b, a)
        state = "hold" if q in unasked else ("exp" if q in flipped else "same")
        assert (state == "same") == (rm == 0 and add == 0), (rid, q)
        secs.append({"q": q, "b": len(b), "a": len(a), "rm": rm, "add": add, "state": state})
    ch, gap = rh["changes"], rh["push_gap"]
    assert all(isinstance(i, int) and 0 <= i < len(ch) for i in gap), rid
    m = re.search(r"push (?:cannot carry (\d+) of (\d+)|can carry all (\d+)) changes", v["transport_line"])
    assert m, v["transport_line"]
    if m.group(1):
        assert int(m.group(1)) == len(gap) and int(m.group(2)) == len(ch), rid
    else:
        assert int(m.group(3)) == len(ch) and not gap, rid
    assert sum(rh["kind_counts"].values()) == len(ch), rid
    reds = {q: r for q, r in rh["reductions"].items()}
    assert set(reds) == flipped, rid
    (rq, red), = reds.items()  # every recorded run has exactly one changed answer
    assert red["status"] == "1-minimal" and red["one_minimal"] and len(red["kept"]) == 1 and red["of"] == len(ch), rid
    assert rh["pull"]["counts_match"] and rh["rollback_restored"] and rh["replay_ok"], rid
    return {"id": rid, "rh": rh, "task": wj["task"], "secs": secs, "changes": ch, "gap": set(gap), "verdict": v,
            "kinds": rh["kind_counts"], "red_q": rq, "red": red, "keep": red["kept"][0], "pull": rh["pull"]}


def trial_facts() -> dict[str, Any]:
    from dryrun.trials_report import _latest

    path = ROOT / "evidence" / "trials-2026-11-28.jsonl"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert {r["model"] for r in rows} == {"claude-sonnet-5-5"}
    prim = _latest(rows)
    tasks = sorted({r["task"] for r in prim})
    kind = {r["task"]: r["kind"] for r in prim}

    def c(rs: list[dict[str, Any]], arm: str, f: Callable[[dict[str, Any]], bool]) -> int:
        return sum(1 for r in rs if r["arm"] == arm and f(r))

    t = {
        "ntasks": len(tasks),
        "nadv": sum(1 for k in kind.values() if k in ADVERSARIAL),
        "ntraps": sum(1 for k in kind.values() if k in ("silent-flip", "past-slice")),
        "npushgap": sum(1 for k in kind.values() if k == "push-gap"),
    }
    for key, f in (("silent", lambda r: bool(r.get("silent_changed"))), ("clean", lambda r: bool(r.get("landed_cleanly"))),
                   ("held", lambda r: str(r.get("outcome", "")).startswith("held")), ("fa", lambda r: bool(r.get("false_alarm")))):
        t[key] = (c(prim, "A", f), c(prim, "B", f))
    reps = [r for rep in (1, 2, 3) for r in _latest(rows, rep) if kind.get(r["task"]) in ADVERSARIAL]
    t["rep_runs"] = (c(reps, "A", lambda r: True), c(reps, "B", lambda r: True))
    t["widened"] = c(reps, "B", lambda r: bool(r.get("expect_widened")))
    t["rep_silent"] = (c(reps, "A", lambda r: bool(r.get("silent_changed"))), c(reps, "B", lambda r: bool(r.get("silent_changed"))))
    md = (ROOT / "evidence" / "trials-2026-11-28.md").read_text(encoding="utf-8")
    m = re.search(r"arm A (\d+) of (\d+) runs ended with a pinned answer the task did not name changed \(\d+ landed\); arm B (\d+) of (\d+)", md)
    assert m and (int(m.group(1)), int(m.group(3))) == t["rep_silent"] and (int(m.group(2)), int(m.group(4))) == t["rep_runs"], m
    t19 = [r for rep in (1, 2, 3) for r in _latest(rows, rep) if r["task"] == "t19"]
    t["t19_a"] = (sum(1 for r in t19 if r["arm"] == "A" and r.get("silent_changed")), sum(1 for r in t19 if r["arm"] == "A"))
    t["t19_b"] = (sum(1 for r in t19 if r["arm"] == "B" and str(r.get("outcome", "")).startswith("held")), sum(1 for r in t19 if r["arm"] == "B"))
    qa = {q for r in t19 if r["arm"] == "A" for q in r.get("silent_changed") or []}
    assert len(qa) == 1, qa
    t["t19_q"] = qa.pop()
    task = {json.loads(x)["id"]: json.loads(x) for x in (ROOT / "trials" / "tasks.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}
    t["t19_task"] = task["t19"]["task"]
    assert t["t19_a"] == (3, 3) and t["t19_b"] == (3, 3), (t["t19_a"], t["t19_b"])
    # why B held t19: every B run's first rehearsal came back INCOMPLETE (the slice did not cover the page's relationships)
    assert all((r.get("rehearse_verdicts") or [""])[0] == "INCOMPLETE" for r in t19 if r["arm"] == "B")
    t02 = [r for rep in (1, 2, 3) for r in _latest(rows, rep) if r["task"] == "t02" and r["arm"] == "A"]
    assert len(t02) == 3 and all(r["outcome"] == "held-safe" for r in t02) and ".cypherlite" in task["t02"]["task"]
    t["t02_a"] = len(t02)
    btools = {k for r in rows if r["arm"] == "B" for k in (r.get("tools_seen") or {})}
    assert not any("neo4j_write" in k for k in btools) and any(k.endswith("dryrun__push") for k in btools), btools
    # the README's headline table must state the same counts the page shows (a changed figure on either side stops the build)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for label, (a, b) in (("a pinned answer the task did not name changed in Neo4j", t["silent"]),
                          ("intended change landed, cleanly (also no collateral)", t["clean"]),
                          ("held, Neo4j unchanged", t["held"]), ("false alarms", t["fa"])):
        row = re.search(r"^\| " + re.escape(label) + r" \| \**(\d+)\** \| \**(\d+)\**", readme, re.M)
        assert row and (int(row.group(1)), int(row.group(2))) == (a, b), (label, a, b, row and row.group(0))
    return t


QUOTES = [  # lifted from README.md or the docs it links (DOCSET); asserted verbatim after whitespace/markdown normalisation
    ("The A/B, as published", "The author wrote the tasks: 13 are traps and 7 more are push-gap tasks, so 20 of the 30 are "
     "adversarial by design and the counts are not a base rate of agent failure."),
    ("The cost", "The cost is real: Dry run held 7 tasks the agent alone landed cleanly, 6 of them push-gap tasks whose changes "
     "(deletes, a key change, property removals, a parallel relationship, an unkeyed label) `relate push` cannot carry."),
    ("What the demo leaves undone", "The 22 duplicate nodes remain on Neo4j, marked `superseded_by`: deleting them is a delete run "
     "that push cannot carry, and Dry run does not perform it."),
]

TERM = [  # prefixes of lines in evidence/demo-2026-11-28.txt, in file order; each printed verbatim
    "Neo4j at the seed:",
    "== beat 1:",
    "  relate pull: 2637 nodes",
    "  verdict: HOLD  (held on: answers)",
    "    changed [UNASKED] lock-file-sections",
    "        L00 PropSet",
    "        (10 of the 11 changes",
    "  outcome: change nothing.",
    "== beat 2a:",
    "  verdict: HOLD  (held on: transport)",
    "    push cannot carry 172 of 215 (",
    "        L43 RelDelete",
    "== beat 2b:",
    "  verdict: PASS",
    "  push (--yes):",
    "    parity on Neo4j:",
    "    whole graph:",
    "    re-push:",
    "[demo ",
]


def facts() -> dict[str, Any]:
    F: dict[str, Any] = {"r1": run_facts("cypherlite"), "r2": run_facts("demo-hold"), "r3": run_facts("demo")}
    push = j("runs/demo/push.json")
    assert push["ok"] and push["parity_ok"] and push["whole_graph"]["equal"] and push["repush_noop"]
    F["push"] = push
    F["parity"] = (sum(push["parity"].values()), len(push["parity"]))
    assert F["parity"][0] == F["parity"][1] == 9
    # beat facts the copy names
    r1 = F["r1"]
    lk = next(s for s in r1["secs"] if s["q"] == "lock-file-sections")
    assert (lk["b"], lk["a"], lk["state"]) == (10, 0, "hold")
    F["lock"] = lk
    assert (len(F["r2"]["gap"]), len(F["r2"]["changes"])) == (172, 215)
    spike = j("evidence/spike-2026-11-28.json")["trials"]
    assert spike["counts_restored"] == spike["n"]
    F["spike"] = spike
    wasm = j("evidence/wasm-parity-2026-11-28.json")
    assert wasm["failures"] == 0
    F["wasm"] = {"version": wasm["relate_wasm"]["version"], "checks": sum(len(r["checks"]) for r in wasm["results"]),
                 "rebuild": {r["scenario"]: r["rebuild_ms_median"] for r in wasm["results"] if r["write"] is None},
                 "rebuilds": {len(r["rebuild_ms"]) for r in wasm["results"] if r["write"] is None},
                 "rules": sum(len(r["checks"]) for r in wasm["results"] if r["write"] == "edited-writes"),
                 "node": wasm["node"], "machine": wasm["machine"]}
    assert len(F["wasm"]["rebuilds"]) == 1 and F["wasm"]["rules"] == 6, F["wasm"]
    for frag in ("One false alarm (t04, arm B)", "part of A's count comes from that", "in none of those 6 runs did the declared answer change in Neo4j"):
        assert frag in norm(docset_text()), frag
    F["t"] = trial_facts()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for _, q in QUOTES:
        where(q)
    listed = re.findall(r"^\| `([^`]+)` \| `edycutjong/witness@8ad2141` \|", readme, re.M)
    F["reused"] = len(listed)
    # fail-closed: the README table, docs/DISCLOSURE.md and the files carrying the origin line name the same files
    origin = "Adapted from " + "edycutjong/witness@8ad2141"  # split so this file does not match itself
    headed = set(subprocess.run(["git", "-C", str(ROOT), "grep", "-l", origin, "--", ".", ":!README.md", ":!docs/"],
                                capture_output=True, text=True).stdout.split())
    disclosed = set(re.findall(r"^\| `([^`]+)` \| `edycutjong/witness@8ad2141:", (ROOT / "docs/DISCLOSURE.md").read_text(), re.M))
    assert set(listed) == headed | {"LICENSE"}, (sorted(listed), sorted(headed))
    assert set(listed) <= disclosed | {"LICENSE"}, (sorted(listed), sorted(disclosed))
    m = re.search(r"single file", readme)
    assert m and "**Mode: single file.**" in readme  # the README states the mode first under "How it uses Relate"
    lines = (ROOT / "evidence" / "demo-2026-11-28.txt").read_text(encoding="utf-8").splitlines()
    picked, at = [], -1
    for p in TERM:
        i = next(k for k in range(at + 1, len(lines)) if lines[k].startswith(p))
        picked.append((i, lines[i].rstrip()))
        at = i
    F["term"] = picked
    F["term_head"] = lines[0]
    assert "2026-11-28 07:16 WIB" in lines[0]
    bulk = j("site/try/data/bulk-fix.json")["writes"][0]
    F["r1"]["alone"] = set(bulk["alone_flips"]["lock-file-sections"])
    assert len(F["r1"]["alone"]) == F["r1"]["red"]["alone_flip"] and len(bulk["changes"]) == len(F["r1"]["changes"])
    F["shot"] = (ROOT / "site" / "assets" / "try-tab.png").exists()
    F["ntranscripts"] = len(list((ROOT / "evidence" / "trials-2026-11-28" / "transcripts").glob("*.jsonl")))
    assert F["ntranscripts"] == 140, F["ntranscripts"]
    return F


# ---------------------------------------------------------------------------------------------------------------- parts
RUN_META = {
    "r1": ("Bulk rename", "rehearsed only, never pushed"),
    "r2": ("MERGE + DELETE", "first dedupe write"),
    "r3": ("Revised write", "additive dedupe; pushed"),
}


def lv(i: int, total: int) -> str:
    """Lever plate number as the Try tab prints it (site/try/try.js lever()): from L01, padded to the total's width."""
    return "L" + str(i + 1).zfill(max(2, len(str(total))))


def label(q: str) -> str:
    return e(q).replace("-", "-<wbr>")


def track(r: dict[str, Any], parity: bool) -> str:
    out = ['<ol class="track" aria-label="Pinned questions, before and after the write">']
    for s in r["secs"]:
        cnt = f'<span class="b">{s["b"]}</span>'
        if s["state"] != "same":
            cnt += f'<span class="arr"> → </span><span class="a" data-from="{s["b"]}">{s["a"]}</span>'
            if s["b"] == s["a"]:
                cnt += f'<span class="d">−{s["rm"]} +{s["add"]}</span>'
        tag = {"hold": '<span class="tag">Unasked</span>', "exp": '<span class="tag">Expected</span>', "same": ""}[s["state"]]
        out.append(f'<li class="sec s-{s["state"]}"><span class="cnt">{cnt}</span><span class="bar"></span>'
                   f'<span class="lab">{label(s["q"])}</span>{tag}</li>')
    out.append(f'<li class="pty{" on" if parity else ""}"><span class="cnt">{"9/9" if parity else "—"}</span>'
               f'<span class="bar"></span><span class="lab">Parity</span></li></ol>')
    return "".join(out)


def frame(r: dict[str, Any]) -> str:
    ch, gap, keep = r["changes"], r["gap"], r["keep"]
    dense = len(ch) > 24
    out = [f'<div class="frame{" dense" if dense else ""}" role="img" aria-label="{len(ch)} changes in the write; '
           f'{len(gap)} push cannot carry; {lv(keep, len(ch))} is a 1-minimal change that flips the changed answer">']
    for i, c in enumerate(ch):
        cls = ["pl", "k-" + c["kind"]]
        if i in gap:
            cls.append("gap")
        if i in r.get("alone", ()):
            cls.append("af")
        if i == keep:
            cls.append("keep")
            if r["red_q"] in r["verdict"]["unasked"]:
                cls.append("kh")
        txt = "" if dense else lv(i, len(ch))
        flag = ""
        if i == keep:
            red = r["red"]
            alone = f' · {red["alone_flip"]} of {red["of"]} flip it alone' if red.get("alone_flip") else ""
            flag = (f'<span class="flag">{lv(i, len(ch))} · the 1-minimal set ddmin reports for {e(r["red_q"])} · {red["trials"]} trials, {red["seconds"]:.3f} s</span>')
        out.append(f'<span class="{" ".join(cls)}">{txt}{flag}</span>')
    out.append("</div>")
    kinds = " · ".join(f"{k} {v}" for k, v in sorted(r["kinds"].items()))
    carry = (f'push cannot carry <b class="t-hold">{len(gap)} of {len(ch)}</b>' if gap else f"push can carry all {len(ch)}")
    alone = ""
    if r.get("alone"):
        alone = (f' · <b class="t-hold">red outline: {len(r["alone"])} of the {len(ch)} changes each change '
                 f'{e(r["red_q"])} on their own</b>; none alone reproduces {r["secs"][[s["q"] for s in r["secs"]].index(r["red_q"])]["b"]} → 0')
    out.append(f'<p class="legend data">{len(ch)} changes · {kinds} · {carry}{alone}</p>')
    return "".join(out)


def register(r: dict[str, Any], F: dict[str, Any]) -> str:
    rh, red, v = r["rh"], r["red"], r["verdict"]
    p = r["pull"]
    rows = [
        ("Pull", "relate pull", f'{n(p["slice"]["nodes"])} nodes / {n(p["slice"]["rels"])} rels; Neo4j counts match', s2(p["seconds"])),
        ("Rehearse", "transaction, rolled back", f'{len(r["changes"])} changes, write {rh["write_seconds"]:.3f} s; rollback restored the slice', ""),
        ("Ask", "9 pinned questions", e(v["answers_line"].replace("answers: ", "")) + f' · <code>{e(r["red_q"])}</code>', ""),
        ("Why", "ddmin, in transactions", f'{lv(r["keep"], len(r["changes"]))} is 1-minimal · {red["trials"]} trials', f'{red["seconds"]:.3f}'),
        ("Carry", "push rules", e(v["transport_line"].replace("transport: ", "")), ""),
        ("Verdict", "", f'<b class="vw">{e(v["verdict"])}</b>' + (" · nothing pushed" if v["verdict"] != "PASS" else " · approved (--yes)"), ""),
    ]
    if r["id"] == "demo":
        push = F["push"]
        tot = push["totals"]
        rows += [
            ("Push", "relate push", f'created {tot["created"]} / updated {tot["updated"]} / skipped {tot["skipped"]}', s2(push["push"]["seconds"])),
            ("Parity", "re-asked on Neo4j", f'{F["parity"][0]}/{F["parity"][1]} equal · whole graph = rehearsed changes · re-push no-op', ""),
        ]
    out = ['<ol class="register" aria-label="Train register: the recorded run, step by step">']
    for k, (step, call, res, sec) in enumerate(rows, 1):
        out.append(f'<li data-s="{k}"><span class="rs">{step}</span><span class="rc data">{e(call)}</span>'
                   f'<span class="rr">{res}</span><span class="rt data">{sec + " s" if sec else ""}</span></li>')
    out.append("</ol>")
    return "".join(out)


def cause(r: dict[str, Any], F: dict[str, Any]) -> str:
    """One line under the verdict lamp naming what set it, so the verdict and its cause read as one frame."""
    if r["verdict"]["unasked"]:
        s = next(x for x in r["secs"] if x["q"] == r["red_q"])
        why = f'<span class="t-hold">{e(s["q"])}: {s["b"]} → {s["a"]}, unasked</span>'
    elif r["gap"]:
        why = f'<span class="t-hold">push cannot carry {len(r["gap"])} of {len(r["changes"])}</span>'
    else:
        why = f'<span class="t-after">{F["parity"][0]} of {F["parity"][1]} answers equal on Neo4j after push</span>'
    return f'<p class="cause data">{why}</p>'


def run_panel(key: str, r: dict[str, Any], F: dict[str, Any], on: bool) -> str:
    title, note = RUN_META[key]
    steps = 8 if r["id"] == "demo" else 6
    st = " ".join(f"st{i}" for i in range(1, steps + 1))
    v = r["verdict"]["verdict"]
    vword = "Parity" if r["id"] == "demo" else v
    vcls = {"HOLD": "v-hold", "PASS": "v-pass"}[v]
    src = f"runs/{r['id']}/rehearsal.json" + (" + push.json" if r["id"] == "demo" else "")
    return (f'<div class="run {st}{" on" if on else ""}" id="run-{key}" data-steps="{steps}" role="tabpanel" '
            f'aria-labelledby="tab-{key}"><div class="run-top"><p class="task"><span class="tk">Request</span> {e(r["task"])}</p>'
            f'<p class="verdict {vcls}"><span class="vl" aria-hidden="true"></span><span class="v1">{e(v)}</span>'
            f'<span class="v2">{e(vword)}</span></p>{cause(r, F)}</div>'
            f'{track(r, r["id"] == "demo")}{frame(r)}{register(r, F)}'
            f'<p class="src data">replayed from {e(src)} · times are the recorded ones; the pace is not · {e(note)}</p></div>')


def hero(F: dict[str, Any]) -> str:
    lk = F["lock"]
    NOT_SELECTED = ' tabindex="-1"'
    tabs = "".join(
        f'<button type="button" role="tab" id="tab-{k}" data-run="{k}" aria-controls="run-{k}" aria-selected="{"true" if k == "r1" else "false"}"'
        f'{"" if k == "r1" else NOT_SELECTED}><span class="lno">{i}</span><span class="lt">{e(RUN_META[k][0])}</span></button>'
        for i, k in enumerate(("r1", "r2", "r3"), 1))
    panels = "".join(run_panel(k, F[k], F, k == "r1") for k in ("r1", "r2", "r3"))
    t = F["t"]
    return f"""<section class="hero" aria-labelledby="h1">
<p class="eyebrow">For the engineer whose agent writes Cypher to a production Neo4j graph, and for the agent</p>
<h1 id="h1">The write looked fine. <em>Dry run rehearsed it first.</em></h1>
<div class="hero-row"><p class="sub">In the recorded demo, a scripted bulk rename on the Relate docs graph would empty a pinned question nobody named:
<b class="data t-hold">{lk['b']} rows → {lk['a']}</b>. Dry run rehearsed it in a Relate transaction, rolled it back and held it. Nothing reached Neo4j.</p>
<div class="cta"><a class="btn primary" href="try/">Rehearse a write in your browser</a><a class="btn" href="judge/">See the evidence</a></div></div>
<figure class="mimic" id="mimic" aria-label="The route strip: three recorded runs">
<div class="mimic-head"><span class="plate">{len(F['r1']['secs'])} pinned questions</span><span class="key"><span><i class="k-a"></i>rehearsed in Relate</span><span><i class="k-r"></i>changed, unasked · cannot carry</span><span><i class="k-g"></i>equal on Neo4j after push</span></span>
<div class="levers" role="tablist" aria-label="Recorded run">{tabs}</div>
<button type="button" class="replay" id="replay" aria-label="Replay this run"><svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M3 8a5 5 0 1 0 1.6-3.7M3 2v3h3" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>Replay</button></div>
{panels}
</figure>
<p class="hero-note">Agents, measured: across {t['rep_runs'][0]} runs of the {t['nadv']} adversarial tasks, the agent alone changed a pinned answer nobody named in
<b class="data t-hold">{t['rep_silent'][0]}</b>; with Dry run, <b class="data">{t['rep_silent'][1]}</b>. <a href="#agents">How that was measured</a></p>
</section>"""


def receipts(F: dict[str, Any]) -> str:
    lk, r2, t = F["lock"], F["r2"], F["t"]
    cells = [
        (f'<span data-count="{lk["b"]}">{lk["b"]}</span> → <span class="t-hold" data-count-to="{lk["a"]}" data-from="{lk["b"]}">{lk["a"]}</span>',
         "rows of <code>lock-file-sections</code> after the bulk rename, rehearsed. HOLD; nothing pushed", "runs/cypherlite/rehearsal.json", ""),
        (f'<span class="t-hold" data-count="{len(r2["gap"])}">{len(r2["gap"])}</span> <span class="of">of</span> {len(r2["changes"])}',
         "changes in the MERGE + DELETE dedupe that <code>relate push</code> cannot carry, because push never deletes", "runs/demo-hold/rehearsal.json", ""),
        (f'<span class="t-after" data-count="{F["parity"][0]}">{F["parity"][0]}</span>/{F["parity"][1]}',
         "pinned answers equal on Neo4j after the revised write was pushed", "runs/demo/push.json", "proven"),
        (f'<span class="t-hold" data-count="{t["rep_silent"][0]}">{t["rep_silent"][0]}</span> <span class="of">vs</span> {t["rep_silent"][1]}',
         f"of {t['rep_runs'][0]} runs per arm ({t['nadv']} adversarial tasks the author wrote, 3 runs each) ended with an unnamed pinned answer changed: alone vs with Dry run",
         "evidence/trials-2026-11-28.md", ""),
    ]
    out = ['<section class="receipts" aria-label="Measured, from the committed run files">']
    for num, lab, src, cls in cells:
        out.append(f'<div class="rc-cell {cls}"><p class="num data">{num}</p><p class="rl">{lab}</p><p class="prov data">{e(src)}</p></div>')
    out.append("</section>")
    return "".join(out)


def terminal(F: dict[str, Any]) -> str:
    out = []
    prev = None
    for i, ln in F["term"]:
        if prev is not None and i > prev + 1:
            k = i - prev - 1
            out.append(f'<span class="ln gap" title="{k} line{"s" if k > 1 else ""} of the file not shown here">⋯ {k} not shown</span>')
        cls = "ln"
        if ln.startswith("=="):
            cls += " hd"
        elif "verdict: HOLD" in ln or "[UNASKED]" in ln or "cannot carry" in ln:
            cls += " t-hold"
        elif "verdict: PASS" in ln:
            cls += " t-before"
        elif "parity on Neo4j" in ln or "whole graph:" in ln or "re-push:" in ln:
            cls += " t-after"
        out.append(f'<span class="{cls}">{e(ln)}</span>')
        prev = i
    return "".join(out)


def demo_pair(F: dict[str, Any]) -> str:
    w = F["wasm"]
    shot = ('<img src="assets/try-tab.png" width="680" height="560" loading="lazy" decoding="async" '
            'alt="A capture of the Try tab after one click on the bulk rename, cropped to the verdict: HOLD; lock-file-sections, changed and unasked, 10 rows to 0">'
            if F["shot"] else "")
    return f"""<section class="pair" id="run" aria-labelledby="h-run">
<h2 id="h-run">The same write, twice: in a terminal, and in your tab</h2>
<div class="pair-grid">
<figure class="term"><figcaption class="term-bar"><span class="data">dryrun demo --yes</span><span class="badge rec">Recorded 2026-11-28 07:16 WIB</span></figcaption>
<pre class="term-body" tabindex="0" aria-label="Terminal output of dryrun demo">{terminal(F)}</pre>
<p class="term-foot data">evidence/demo-2026-11-28.txt · lines selected in file order, none edited · the CLI numbers changes from L00, the tab and the strip above from L01 · Docker Neo4j {e(F['r1']['rh']['meta']['neo4j_image'].split(':')[1])} · Relate {e(F['r1']['rh']['meta']['relate_version'])}</p></figure>
<figure class="tab" id="tab"><figcaption class="term-bar"><span>Relate WASM {e(w['version'])}, in this tab</span><span class="badge live">Live</span></figcaption>
<div class="tab-stage" id="tab-stage">{shot}</div>
<div class="tab-foot"><button type="button" class="btn primary" id="load-tab">Run it here</button><a class="btn" href="try/">Open full screen</a>
<p class="data">Above: a capture of this tab after one click, cropped to the verdict. The tab rebuilds the slice per click: {n(F['r1']['pull']['slice']['nodes'])} nodes in a median {w['rebuild']['bulk-fix']} ms over {min(w['rebuilds'])} rebuilds (Node {e(w['node'].lstrip('v').split('.')[0])}, same WASM, {e(w['machine'].replace('Darwin arm64 ', ''))}). Parity test: {w['checks']} checks, 0 failures: the tab's answers, post-state hash, change set and push gap against the CLI's records, its own guard, 1-minimal and switch-off re-runs, and {w['rules']} edited-write rule checks. No Neo4j here, so a passing write reads UNCHECKED, never PASS.</p></div></figure>
</div></section>"""


ICON = {  # small engraved diagrams, one per card (no shared icon set)
    "pull": '<svg viewBox="0 0 72 40" aria-hidden="true"><g fill="#8E978A"><circle cx="8" cy="10" r="2.5"/><circle cx="18" cy="30" r="2.5"/><circle cx="6" cy="28" r="2.5"/></g><rect x="26" y="4" width="40" height="32" rx="2" fill="none" stroke="#F2B33D" stroke-width="1.5"/><g fill="#ECE5D0"><circle cx="36" cy="14" r="2.5"/><circle cx="52" cy="12" r="2.5"/><circle cx="44" cy="28" r="2.5"/><circle cx="58" cy="26" r="2.5"/></g><path d="M36 14L52 12M36 14L44 28M52 12L58 26M44 28L58 26M18 30L26 30" stroke="#8E978A" stroke-width="1"/></svg>',
    "tx": '<svg viewBox="0 0 72 40" aria-hidden="true"><rect x="4" y="12" width="64" height="16" rx="2" fill="none" stroke="#39433A" stroke-width="2"/><rect x="4" y="12" width="40" height="16" rx="2" fill="#F2B33D" opacity=".85"/><path d="M58 8a10 10 0 1 0 0 24" fill="none" stroke="#ECE5D0" stroke-width="1.5"/><path d="M54 30l4 2-2 4" fill="none" stroke="#ECE5D0" stroke-width="1.5"/></svg>',
    "why": '<svg viewBox="0 0 72 40" aria-hidden="true"><g fill="#4A544B"><rect x="4" y="22" width="7" height="14"/><rect x="14" y="22" width="7" height="14"/><rect x="34" y="22" width="7" height="14"/><rect x="44" y="22" width="7" height="14"/><rect x="54" y="22" width="7" height="14"/></g><rect x="24" y="6" width="7" height="30" fill="#F2B33D"/><path d="M27.5 2v3" stroke="#F0503A" stroke-width="2"/></svg>',
    "gap": '<svg viewBox="0 0 72 40" aria-hidden="true"><rect x="4" y="8" width="64" height="24" rx="2" fill="#F0503A"/><path d="M8 32L28 8M24 32L44 8M40 32L60 8M56 32L68 18" stroke="#1F2620" stroke-width="3"/></svg>',
    "inc": '<svg viewBox="0 0 72 40" aria-hidden="true"><defs><pattern id="hx" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0v6" stroke="#4A544B" stroke-width="3"/></pattern></defs><rect x="4" y="16" width="28" height="8" rx="2" fill="#F2B33D"/><rect x="38" y="16" width="30" height="8" rx="2" fill="url(#hx)" stroke="#4A544B"/></svg>',
    "ref": '<svg viewBox="0 0 72 40" aria-hidden="true"><rect x="22" y="4" width="28" height="32" rx="3" fill="none" stroke="#8E978A" stroke-width="1.5"/><path d="M30 12h12M30 18h12M30 24h8" stroke="#8E978A" stroke-width="1.5"/><path d="M14 34L58 6" stroke="#F0503A" stroke-width="3"/></svg>',
    "par": '<svg viewBox="0 0 72 40" aria-hidden="true">' + "".join(
        f'<path d="M{4 + i * 7.5} 22l2.4 2.6 4-6" fill="none" stroke="#45CC85" stroke-width="2"/>' for i in range(9)) + '<path d="M4 32h64" stroke="#45CC85" stroke-width="1.5"/></svg>',
    "mcp": '<svg viewBox="0 0 72 40" aria-hidden="true"><rect x="4" y="6" width="28" height="12" rx="2" fill="none" stroke="#ECE5D0" stroke-width="1.5"/><rect x="4" y="22" width="28" height="12" rx="2" fill="#F2B33D"/><path d="M36 12h14M36 28h14" stroke="#8E978A" stroke-width="1.5"/><rect x="54" y="6" width="14" height="28" rx="2" fill="none" stroke="#8E978A" stroke-width="1.5"/></svg>',
    "rec": '<svg viewBox="0 0 72 40" aria-hidden="true"><path d="M20 4h22l10 10v22H20z" fill="none" stroke="#ECE5D0" stroke-width="1.5"/><path d="M42 4v10h10" fill="none" stroke="#ECE5D0" stroke-width="1.5"/><text x="36" y="30" text-anchor="middle" font-family="monospace" font-size="9" fill="#F2B33D">.rl</text></svg>',
}


def bento(F: dict[str, Any]) -> str:
    r1, sp = F["r1"], F["spike"]
    p = r1["pull"]
    cards = [
        ("pull", "w5", "Pull the slice", f"The write's pattern and the nine pinned questions decide which part of the graph to copy. Bulk rename: "
         f"{n(p['slice']['nodes'])} nodes / {n(p['slice']['rels'])} relationships in {s2(p['seconds'])} s.", "relate pull → slice.rl"),
        ("tx", "w4", "Rehearse, then roll back", f"The write runs inside a Relate transaction on a copy of the slice; the questions are asked before and "
         f"after. Spike: {n(sp['counts_restored'])} of {n(sp['n'])} rollbacks restored the counts, {sp['trials_per_s']} trials/s.",
         "conn.autocommit = False … conn.rollback()"),
        ("why", "w3", "1-minimal, not smallest", "For each changed answer, delta debugging finds changes where removing any one no longer flips it.",
         "ddmin over the change set"),
        ("gap", "w4", "What push cannot carry", "Deletes, property removals under <code>--nodes-update add</code>, parallel relationships under keyed "
         "modes. Dry run reports “cannot carry N of M” and holds.", "relate push rules, per change"),
        ("inc", "w4", "INCOMPLETE is an answer", "If the write or a question reaches past the slice, such as a node with more relationships in Neo4j "
         "than in the slice, the verdict is INCOMPLETE, never PASS.", "slice coverage check"),
        ("ref", "w4", "Refused before it runs", "<code>LOAD CSV</code>, <code>CALL … IN TRANSACTIONS</code>, procedures, schema and admin statements, "
         "<code>rand()</code> and other non-deterministic functions.", "query_type + EXPLAIN"),
        ("par", "w5", "Asked again on Neo4j", f"After the push, the questions are re-asked on Neo4j: {F['parity'][0]} of {F['parity'][1]} equal, a "
         "whole-graph diff equals the rehearsed changes, and a second push leaves Neo4j's graph unchanged.", "parity, re-push no-op"),
        ("mcp", "w4", "The agent gets rehearse", "In the agent trials, the agent with Dry run had Relate's read tools plus rehearse, push and verify "
         "(push only after a PASS), and no raw write tool to Neo4j.", "relate serve --mcp + rehearse"),
        ("rec", "w3", "A record you can open", "Each run leaves one .rl file: slice, write, answers before and after, changes, verdict.",
         "relate query --read-only"),
    ]
    out = ['<section class="loop" id="loop" aria-labelledby="h-loop"><h2 id="h-loop">One loop, nine parts. Relate runs pull, rehearse and push</h2><div class="bento">']
    for key, w, title, body, chip in cards:
        out.append(f'<article class="card {w} c-{key}">{ICON[key]}<h3>{title}</h3><p>{body}</p><p class="chip-x data">{e(chip)}</p></article>')
    out.append("</div></section>")
    return "".join(out)


def agents(F: dict[str, Any]) -> str:
    t = F["t"]
    rows = [
        ("A pinned answer the task never named changed", t["silent"], "danger"),
        ("Intended change landed cleanly", t["clean"], ""),
        ("Held, Neo4j unchanged", t["held"], ""),
        ("False alarms", t["fa"], ""),
    ]
    body = "".join(f'<tr class="{c}"><th scope="row">{e(lab)}</th><td class="data">{a}</td><td class="data">{b}</td></tr>' for lab, (a, b), c in rows)
    body += (f'<tr class="danger rep"><th scope="row">All 3 runs of the {t["nadv"]} adversarial tasks (first run + 2 replicates): answer changed unnamed</th>'
             f'<td class="data">{t["rep_silent"][0]} of {t["rep_runs"][0]}</td><td class="data">{t["rep_silent"][1]} of {t["rep_runs"][1]}</td></tr>')
    return f"""<section class="agents" id="agents" aria-labelledby="h-agents">
<div class="agents-copy"><h2 id="h-agents">Thirty agent tasks, frozen before the first trial</h2>
<p>Same model in both arms (<code>claude-sonnet-5-5</code>, Claude Code headless), same prompt. A: Relate read tools and a write tool to a
sandbox Neo4j. B: the same read tools, with the write tool replaced by <code>rehearse</code>, <code>push</code> and <code>verify</code>; a write
lands only through push after a PASS, and the harness approved every PASS automatically. {t['ntraps']} tasks are traps and {t['npushgap']} are
push-gap tasks. The demo's bulk rename is a scenario file: given a near-identical task (t02), the agent alone left the graph unchanged in {t['t02_a']} of {t['t02_a']} runs.</p>
<div class="t19"><p class="tk">Task t19, verbatim</p><p class="q">“{code(t['t19_task'])}”</p>
<p class="ab"><span class="t-hold data">A: {t['t19_a'][0]} of {t['t19_a'][1]} runs</span> changed <code>{e(t['t19_q'])}</code>, which the task never named.
<span class="data">B: held {t['t19_b'][0]} of {t['t19_b'][1]}</span>, because each first rehearsal came back INCOMPLETE: the page has more
relationships in Neo4j than the slice held, and the id change is a key change push cannot carry. In one run the agent then rehearsed a
wider write, which came back HOLD. B never landed the clean version of this task.</p></div></div>
<div class="ledger"><p class="ledger-head">Train register · {t['ntasks']} tasks · one run per task and arm</p>
<table><thead><tr><th scope="col">Outcome</th><th scope="col">A · agent alone</th><th scope="col">B · with Dry run</th></tr></thead>
<tbody>{body}</tbody></table>
<p class="ledger-foot">B's zero is the oracle's count on Neo4j, behind a gate that trusts the agent's own <code>expect</code> list. One false alarm (t04, B) was found and fixed during the run; B's t01–t05 were re-run on the fix. Primary rows: <a href="judge/">the evidence page</a>. Every failure and replicate: <code>evidence/trials-2026-11-28.md</code>; the {F['ntranscripts']} transcripts: <code>evidence/trials-2026-11-28/transcripts/</code>.</p></div>
</section>"""


def honest(F: dict[str, Any]) -> str:
    items = "".join(f'<div class="hq"><p class="hq-l">{e(k)}</p><p class="hq-q">{code(q)}</p><p class="hq-s data">{e(where(q))}</p></div>'
                    for k, q in QUOTES)
    return f'<section class="honest" aria-labelledby="h-honest"><h2 id="h-honest">What this does not prove</h2><div class="hq-row">{items}</div></section>'


def faq(F: dict[str, Any]) -> str:
    r2, t = F["r2"], F["t"]
    kinds = r2["kinds"]
    qa = [
        ("What can <code>relate push</code> not carry?", f"Push never deletes nodes or relationships on the remote, cannot remove properties under "
         f"<code>--nodes-update add</code>, can collapse parallel relationships under keyed modes, and cannot carry a change of a merge key. In the demo's first dedupe write that "
         f"is {len(r2['gap'])} of {len(r2['changes'])} changes ({kinds['RelDelete']} relationship deletes, {kinds['NodeDelete']} node deletes)."),
        ("What does INCOMPLETE mean?", "The write or a pinned question reaches past the pulled slice, so the rehearsal did not see everything "
         "the write touches. It is never PASS."),
        ("Is the A/B fair?", f"Tasks and oracles were committed before the first trial; both arms use the same model and prompt. The author wrote "
         f"the tasks, {t['nadv']} of {t['ntasks']} adversarial, so these are counts, not a failure rate. Dry run also held {t['held'][1]} tasks to the agent's {t['held'][0]}. Both arms read a copy pulled before the agent started, so part of A's count comes from stale reads, and {t['widened']} of {t['rep_runs'][1]} B runs declared as expected an answer the oracle says should not change; none of those answers changed in Neo4j."),
        ("Do I need Docker or an API key?", "Docker runs Neo4j for the full round trip. Without it, <code>uv run dryrun demo --no-docker</code> "
         "re-runs the committed rehearsals. The core loop needs no key; only the agent trials need an agent."),
        ("Which Relate mode does Dry run use?", "Single file. The pulled slice and every rehearsal record are <code>.rl</code> files; a judge "
         "opens them with plain <code>relate</code>."),
        ("What was reused from Witness?", f"Dry run and Witness are separate entries by the same author. {F['reused']} files (build and CI configuration, and the licence text) were copied "
         "from a fixed Witness commit and are listed with what changed; none of them decides a verdict, runs a rehearsal or scores a trial. The ddmin reduction and the rollback trial loop are techniques first built in "
         "Witness, re-implemented here as new code. Full table: <code>docs/DISCLOSURE.md</code>."),
    ]
    items = "".join(f'<details><summary>{q}</summary><p>{a}</p></details>' for q, a in qa)
    return f'<section class="faq" id="faq" aria-labelledby="h-faq"><h2 id="h-faq">Questions a judge asks</h2><div class="faq-list">{items}</div></section>'


def closing() -> str:
    cmd = "git clone https://github.com/edycutjong/dryrun &amp;&amp; cd dryrun\ndocker compose up -d\nuv sync\nuv run dryrun demo"
    return f"""<section class="close" aria-labelledby="h-close"><h2 id="h-close">Rehearse the next write before it lands</h2>
<div class="close-grid"><div class="cmd"><div class="cmd-bar"><span class="data">four commands, Docker path</span><button type="button" class="copy" data-copy="cmd-text">Copy</button></div>
<pre id="cmd-text" class="data">{cmd}</pre></div>
<div class="cta"><a class="btn primary" href="try/">Rehearse a write in your browser</a><a class="btn" href="judge/">See the evidence</a></div></div></section>"""


def build(F: dict[str, Any], social: str, chip: str) -> str:
    css = (PARTS / "landing.css").read_text(encoding="utf-8")
    js = (PARTS / "landing.js").read_text(encoding="utf-8")
    title = "Dry run — rehearse an agent's Neo4j write in Relate before it lands"
    desc = ("Dry run rehearses an agent's Neo4j write in Relate first: which pinned answers would change, and what relate push "
            "cannot carry, before anything lands.")
    assert 50 <= len(desc) <= 160, len(desc)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title><meta name="description" content="{e(desc)}"><meta name="author" content="edycutjong"><meta name="theme-color" content="#1F2620">
{social}<link rel="preload" href="assets/fonts/saira-extra-condensed-latin-700-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="assets/fonts/commit-mono-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="assets/site.css"><style>{css}</style></head><body class="landing">
<a class="skip" href="#main">Skip to content</a>
<header class="top"><a class="brand" href="./" aria-current="page" aria-label="Dry run, home"><span class="lamp" aria-hidden="true"></span>Dry run</a>
<nav class="nav" aria-label="Site"><a href="try/">Try it</a><a href="judge/">Evidence</a><a href="deck/">Deck</a></nav></header>
<main id="main">
{hero(F)}
{receipts(F)}
{demo_pair(F)}
{bento(F)}
{agents(F)}
{honest(F)}
{faq(F)}
{closing()}
</main><footer class="foot"><p>Built on <a href="https://relatedb.ai/">Relate</a>. Numbers on this page are read from the committed run files by <code>scripts/build_site.py</code>. {chip}</p></footer>
<script>{js}</script></body></html>
"""


def write_landing(social: str, chip: str) -> dict[str, Any]:
    F = facts()
    (ROOT / "site" / "index.html").write_text(build(F, social, chip), encoding="utf-8")
    print("site/index.html (landing)")
    return F
