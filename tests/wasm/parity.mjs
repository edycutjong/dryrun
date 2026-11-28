// Parity of the browser tab with the committed rehearsal records, on the same self-hosted Relate WASM build the page loads.
//   node tests/wasm/parity.mjs [--out evidence/wasm-parity-<date>.json] [--reps N]
// For every scenario in site/try/data/: the rebuilt slice hashes to the CLI slice's canonical hash; the pinned answers
// before equal the record; the write applied as one statement gives the recorded answers, post-state hash, change set and
// push gap; the exported merge-key statements reproduce the same post-state; each recorded 1-minimal set flips its answer.
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import os from "node:os";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const site = join(root, "site");
const { initSync, RelateDb } = await import(join(site, "wasm", "relate.js"));
const { Engine, decide, guard, jdump } = await import(join(site, "try", "engine.js"));
initSync({ module: readFileSync(join(site, "wasm", "relate_bg.wasm")) });

const args = process.argv.slice(2);
const outPath = args.includes("--out") ? args[args.indexOf("--out") + 1] : null;
const reps = args.includes("--reps") ? Number(args[args.indexOf("--reps") + 1]) : 3;
const method = args.includes("--method") ? args[args.indexOf("--method") + 1] : "node tests/wasm/parity.mjs";
const index = JSON.parse(readFileSync(join(site, "try", "data", "index.json"), "utf8"));
const rules = JSON.parse(readFileSync(join(site, "try", "data", "guard.json"), "utf8"));
const version = JSON.parse(readFileSync(join(site, "wasm", "VERSION.json"), "utf8"));

let failures = 0;
const results = [];
const check = (row, name, ok, detail = "") => {
  row.checks[name] = ok;
  if (!ok) { failures++; console.log(`FAIL ${row.scenario}/${row.write ?? "-"} ${name} ${detail}`); }
};
const median = (xs) => xs.slice().sort((a, b) => a - b)[Math.floor(xs.length / 2)];

function closure(sel, changes) {
  const on = new Set(sel);
  const stack = [...on];
  while (stack.length) for (const d of changes[stack.pop()].requires) if (!on.has(d)) { on.add(d); stack.push(d); }
  return on;
}

for (const sc of index) {
  const data = JSON.parse(readFileSync(join(site, "try", sc.file), "utf8"));
  const eng = new Engine(RelateDb, data);
  const rebuilds = [];
  for (let i = 0; i < reps; i++) rebuilds.push(eng.rebuild());
  const srow = { scenario: sc.id, write: null, checks: {}, rebuild_ms: rebuilds.map((x) => +x.toFixed(1)),
    rebuild_ms_median: +median(rebuilds).toFixed(1), nodes: data.slice.nodes, rels: data.slice.rels };
  const snap = eng.snapshot();
  check(srow, "slice_counts", snap.nodes.size === data.slice.nodes && snap.rels.size === data.slice.rels,
    `${snap.nodes.size}/${snap.rels.size}`);
  const h = await eng.canonHash(snap);
  check(srow, "slice_canon_sha256_equals_cli_slice", h === data.slice.canon_sha256, h);
  check(srow, "answers_before_equal_record", jdump(eng.ask()) === jdump(data.before));
  results.push(srow);

  for (const w of data.writes) {
    const row = { scenario: sc.id, write: w.id, checks: {}, changes: w.changes.length };
    check(row, "guard_passes_preset", guard(w.statement, rules).length === 0);
    const r = await eng.rehearse({ statement: w.statement, params: w.params });
    row.ms = { rebuild: +r.ms.rebuild.toFixed(1), write: +r.ms.write.toFixed(1), total: +r.ms.total.toFixed(1) };
    check(row, "no_error", !r.error, r.error ?? "");
    check(row, "answers_after_equal_record", jdump(r.after) === jdump(w.after));
    check(row, "post_canon_sha256_equals_record", r.postHash === w.post_canon_sha256, r.postHash);
    check(row, "change_set_equals_record", jdump(r.changes.map((c) => [c.kind, c.key, c.prop ?? null, c.label ?? null]))
      === jdump(w.changes.map((c) => [c.kind, c.key, c.prop ?? null, c.label ?? null])));
    check(row, "push_gap_equals_record", jdump(r.gap.map((g) => g.carried)) === jdump(w.changes.map((c) => c.carried)));
    check(row, "flipped_equals_record", jdump(r.flipped) === jdump(w.recorded.flipped));
    const v = decide(r, w.expect, []);
    const rec = w.recorded.verdict.verdict;
    // the tab never checks coverage: a recorded PASS shows as UNCHECKED here, a HOLD stays HOLD on the same axes
    check(row, "verdict_consistent_with_record", rec === "PASS" ? v.verdict === "UNCHECKED"
      : v.verdict === rec && jdump(v.axes) === jdump(w.recorded.verdict.axes), `${v.verdict} vs ${rec}`);
    row.verdict_tab = v.verdict; row.verdict_recorded = rec;

    const all = await eng.rehearse({ stmts: w.apply_order.map((i) => w.changes[i].stmt) });
    check(row, "merge_key_statements_reproduce_post_state", !all.error && all.postHash === w.post_canon_sha256, all.error ?? "");

    row.one_minimal = {};
    for (const [qid, red] of Object.entries(w.recorded.reductions || {})) {
      if (!red.kept || !red.kept.length) continue;
      const on = closure(red.kept, w.changes);
      const sub = await eng.rehearse({ stmts: w.apply_order.filter((i) => on.has(i)).map((i) => w.changes[i].stmt) });
      const flips = jdump(sub.after[qid]) !== jdump(data.before[qid]);
      row.one_minimal[qid] = { kept: red.kept.map((i) => i + 1), flips_in_tab: flips };
      check(row, `one_minimal_set_flips_${qid}`, !sub.error && flips, sub.error ?? "");
    }
    // the page's "switch off the changes that change it on their own" button: record whether the answer returns
    row.switch_off_alone = {};
    for (const [qid, alone] of Object.entries(w.alone_flips || {})) {
      const on = new Set(w.changes.map((_, i) => i));
      const drop = (i) => { const st = [i]; while (st.length) { const j = st.pop(); if (on.has(j)) { on.delete(j); w.changes.forEach((c, k) => { if (c.requires.includes(j)) st.push(k); }); } } };
      alone.forEach(drop);
      const sub = await eng.rehearse({ stmts: w.apply_order.filter((i) => on.has(i)).map((i) => w.changes[i].stmt) });
      row.switch_off_alone[qid] = { switched_off: w.changes.length - on.size, answer_returns: !sub.error && jdump(sub.after[qid]) === jdump(data.before[qid]) };
      check(row, `switch_off_alone_runs_${qid}`, !sub.error, sub.error ?? "");
    }
    results.push(row);
  }
}

// Tab behaviour on edited writes (no Python record to compare): the verdict the CLI rules give for the same shapes
{
  const data = JSON.parse(readFileSync(join(site, "try", "data", "dedupe.json"), "utf8"));
  const eng = new Engine(RelateDb, data);
  const row = { scenario: "dedupe", write: "edited-writes", checks: {} };
  const miss = await eng.rehearse({ statement: "MATCH (f:Flag {id: 'no-such-flag'}) SET f.note = 'x'", params: {} });
  const vm = decide(miss, [], []);
  check(row, "anchor_miss_is_hold_changed_nothing", vm.verdict === "HOLD" && vm.reasons[0].includes("changed nothing"), vm.verdict);
  const rd = await eng.rehearse({ statement: "MATCH (f:Flag) RETURN count(f) AS n", params: {} });
  check(row, "read_is_refused_as_read", decide(rd, [], []).verdict === "REFUSED" && rd.kind === "READ");
  const fl = await eng.rehearse({ statement: "MATCH (f:Flag {id: 'database'}) SET f.score = 1.5", params: {} });
  check(row, "float_write_rehearses", !fl.error && fl.changes.length === 1 && fl.changes[0].kind === "PropSet", fl.error ?? "");
  const rf = guard("LOAD CSV FROM 'file:///x.csv' AS r CREATE (:Flag {id: r[0]})", rules);
  check(row, "guard_refuses_load_csv", rf.length === 1 && rf[0].startsWith("LOAD CSV"));
  const url = guard("MATCH (p:Page {id: 'x'}) SET p.url = 'https://relatedb.ai/a', p.r = rand()", rules);
  check(row, "guard_sees_past_a_url_literal", url.some((x) => x.startsWith("rand()")), JSON.stringify(url));
  check(row, "guard_ignores_a_comment_marker_inside_a_string", guard("MATCH (p:Page) SET p.t = '// rand()'", rules).length === 0);
  results.push(row);
}

const report = {
  at: new Date().toISOString(), method, relate_wasm: version, node: process.version,
  machine: `${os.type()} ${os.arch()} ${os.cpus()[0]?.model ?? ""}`.trim(),
  failures, results,
};
if (outPath) writeFileSync(outPath, JSON.stringify(report, null, 2) + "\n");
for (const r of results) {
  const n = Object.values(r.checks).filter(Boolean).length, t = Object.keys(r.checks).length;
  console.log(`${failures ? "" : "ok  "}${r.scenario}/${r.write ?? "slice"}: ${n}/${t} checks` +
    (r.rebuild_ms_median !== undefined ? `, rebuild median ${r.rebuild_ms_median} ms (${r.nodes} nodes / ${r.rels} rels)` : "") +
    (r.ms ? `, rehearsal ${r.ms.total} ms, tab ${r.verdict_tab} / recorded ${r.verdict_recorded}` : ""));
}
console.log(failures ? `FAILED: ${failures}` : "PARITY OK");
process.exit(failures ? 1 : 0);
