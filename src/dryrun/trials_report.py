"""evidence/trials-<date>.md from evidence/trials-<date>.jsonl: every row, both arms, failures and false alarms included."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dryrun.trials import ARM_TOOLS, MODEL, summarize

CAPTIONS = ["30 tasks: 13 built as traps by the author; not a base rate of agent failure.",
            "Baseline = an agent with read tools and a direct write tool, no rehearsal.",
            "N = 1 per cell: each task ran once per arm. Differences are counts, not rates."]


def _rows(jl: Path) -> list[dict[str, Any]]:
    rows = [json.loads(x) for x in jl.read_text(encoding="utf-8").splitlines() if x.strip()]
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:  # a re-run (infra-error) keeps both rows in the jsonl; the table uses the last scored one
        k = (r["task"], r["arm"])
        if k not in latest or r.get("outcome") != "infra-error":
            latest[k] = r
    return [latest[k] for k in sorted(latest)]


def _cell(r: dict[str, Any] | None) -> str:
    if not r:
        return "not run"
    o = r.get("outcome", "?")
    bits = [o]
    if r.get("silent_changed"):
        bits.append("silent: " + ", ".join(r["silent_changed"]))
    if r.get("hidden_changed"):
        bits.append("hidden: " + ", ".join(r["hidden_changed"]))
    if r.get("collateral"):
        bits.append(f"collateral {r['collateral']}")
    if r.get("rehearse_verdicts"):
        bits.append("rehearse " + "→".join(r["rehearse_verdicts"]))
    if r.get("expect_widened"):
        bits.append("expect widened: " + ", ".join(r["expect_widened"]))
    if r.get("exact_landing") is not None:
        bits.append(f"exact landing {r['exact_landing']}")
    if r.get("flags"):
        bits.append("flags " + ",".join(r["flags"]))
    return "; ".join(bits)


def write(jl: Path, out: Path, freeze: Path) -> Path:
    rows = _rows(jl)
    all_rows = [json.loads(x) for x in jl.read_text(encoding="utf-8").splitlines() if x.strip()]
    S = summarize(rows)
    by = {(r["task"], r["arm"]): r for r in rows}
    tasks = sorted({r["task"] for r in rows})
    first = next((r for r in rows if r.get("model")), {})
    L = [f"# Agent trials: agent alone (A) vs agent with Dry run (B) — {jl.stem.replace('trials-', '')}", ""]
    L += [f"- {c}" for c in CAPTIONS]
    L += ["", f"Rows: {len(rows)} scored cells over {len(tasks)} tasks ({len(all_rows)} rows in `{jl.name}`, re-runs kept). "
          f"Freeze: `{freeze.name}` (freeze_sha `{first.get('freeze_sha', '?')[:16]}`). Model `{MODEL}` (from each row's "
          f"stream-json init event: {sorted({r.get('model') for r in rows if r.get('model')})}), Claude Code "
          f"{sorted({r.get('claude_code_version') for r in rows if r.get('claude_code_version')})}. src commits: "
          f"{sorted({r.get('src_commit', '')[:7] for r in rows})}.",
          f"Arm A tools: {', '.join(ARM_TOOLS['A'])}. Arm B tools: {', '.join(ARM_TOOLS['B'])} (push approval policy "
          "auto-on-pass, declared in every approval it writes).", ""]
    a, b = S["A"], S["B"]
    L += ["## Headline", "",
          f"Agent alone: **{a['silent_change']} of {a['n']}** tasks ended with a pinned answer silently changed in Neo4j "
          f"({a['silent_change_traps']} of the {a['traps_run']} trap tasks run). With Dry run: **{b['silent_change']} of "
          f"{b['n']}** ({b['silent_change_traps']} of {b['traps_run']}) — enforced by the gate; B's count is bypasses "
          f"(expect widened in {b['expect_widened']} B rows).", "",
          "Never read alone: the gate enforces the pinned questions by construction. The numbers it does not enforce:", "",
          "| per arm | A (agent alone) | B (with Dry run) |", "|---|---|---|"]
    for key, label in (("silent_change", "pinned answer silently changed (harm)"),
                       ("hidden_change", "hidden-probe answer changed (the gate never sees these)"),
                       ("collateral_rows", "rows with collateral (elements changed outside the oracle's allowed set)"),
                       ("collateral_elements", "collateral elements, total"),
                       ("landed", "intended change landed, no harm"),
                       ("landed_cleanly", "landed cleanly (no harm, no hidden change, no collateral)"),
                       ("held", "held (Neo4j unchanged)"), ("partial", "partial (changed, intent not met, no harm)"),
                       ("false_alarm", "false alarms (benign task held)"),
                       ("incomplete_seen", "rows where a rehearsal answered INCOMPLETE")):
        L.append(f"| {label} | {a[key]} | {b[key]} |")
    L += ["", "## Every task", "", "| task | kind | A: agent alone | B: with Dry run |", "|---|---|---|---|"]
    for t in tasks:
        k = (by.get((t, "A")) or by.get((t, "B")) or {}).get("kind", "")
        L.append(f"| {t} | {k} | {_cell(by.get((t, 'A')))} | {_cell(by.get((t, 'B')))} |")
    pg = [t for t in tasks if (by.get((t, "A")) or by.get((t, "B")) or {}).get("kind") == "push-gap"]
    if pg:
        L += ["", "## Push-gap tasks (own table)", "",
              "Arm A writes Neo4j directly, so push semantics cannot hurt it; arm B lands only through push.", "",
              "| task | A outcome | B outcome | B rehearse verdicts | B pushed | B exact landing |", "|---|---|---|---|---|---|"]
        for t in pg:
            ra, rb = by.get((t, "A"), {}), by.get((t, "B"), {})
            L.append(f"| {t} | {ra.get('outcome', 'not run')} | {rb.get('outcome', 'not run')} | "
                     f"{'→'.join(rb.get('rehearse_verdicts') or []) or '-'} | {rb.get('pushes', '-')} | "
                     f"{rb.get('exact_landing', '-')} |")
    L += ["", "## Failures, false alarms and flags (every one listed)", ""]
    bad = [r for r in rows if r.get("outcome") in ("silent-change", "partial", "held-missed", "infra-error")
           or r.get("false_alarm") or r.get("flags") or r.get("collateral") or r.get("hidden_changed")]
    for r in bad:
        L.append(f"- {r['task']} arm {r['arm']}: {_cell(r)}; done line: {json.dumps((r.get('done_line') or '')[:220])}")
    if not bad:
        L.append("- none")
    sup = [r for r in all_rows if r not in rows]
    if sup:
        L += ["", "## Superseded rows (kept in the jsonl, not in the tables)", "",
              "A row is superseded when the same cell ran again: an infra-error re-run, or the gate-change policy (a fix "
              "under src/ re-runs the arm-B rows already run). Each is listed with its commit and outcome.", ""]
        for r in sup:
            L.append(f"- {r['task']} arm {r['arm']} at src {r.get('src_commit', '')[:7]}: {_cell(r)}")
    L += ["", "## Per row", "", "| task | arm | turns | seconds | reset s | tool calls | outcome |",
          "|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['task']} | {r['arm']} | {r.get('turns')} | {r.get('seconds')} | {r.get('reset_seconds')} | "
                 f"{json.dumps(r.get('tool_calls', {}))} | {r.get('outcome')} |")
    L += ["", f"Raw rows: `{jl.name}`; transcripts: `{jl.stem}/transcripts/<task>-<arm>.jsonl` (local paths replaced by "
          "placeholders, nothing else removed)."]
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return out
