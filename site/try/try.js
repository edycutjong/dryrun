// /try — the page controller. The engine (engine.js) runs inside worker.js on Relate WASM.
import { decide, guard, jdump } from "./engine.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (n) => Number(n).toLocaleString("en-US");
const TITLES = { "bulk-fix": "Bulk text fix", dedupe: "Dedupe flags" };

const S = { index: [], rules: [], data: {}, inWorker: new Set(), scenario: null, preset: null, on: new Set(), last: null, busy: false, seq: 0 };
const WATCHDOG_MS = 20000; // a runaway write: the worker is stopped and restarted, the verdict is HOLD (like --write-timeout)
let worker, pending = new Map(), started = new Map(), msgId = 0;

function startWorker() {
  worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
  worker.onmessage = (e) => {
    if (e.data.started) { const s = started.get(e.data.id); if (s) { started.delete(e.data.id); s(); } return; }
    const p = pending.get(e.data.id); if (p) { pending.delete(e.data.id); p(e.data); }
  };
  worker.onerror = (e) => status(`the engine failed to start: ${e.message || "worker error"}`, true);
  S.inWorker = new Set();
}
async function ensureLoaded(id) {
  if (S.inWorker.has(id)) return { ok: true };
  const res = await call({ type: "load", scenario: id, file: S.index.find((s) => s.id === id).file });
  if (res.ok) { S.inWorker.add(id); S.data[id] = res.data; }
  return res;
}
const call = (msg, onStart) => new Promise((resolve) => {
  const id = ++msgId; pending.set(id, resolve); if (onStart) started.set(id, onStart); worker.postMessage({ id, ...msg });
});
function restartWorker(reason) { // every waiting call gets an answer; nothing hangs on a dead worker
  worker.terminate();
  for (const resolve of pending.values()) resolve({ ok: false, error: reason, restarted: true });
  pending.clear(); started.clear(); startWorker();
}

function status(text, bad = false) { const el = $("status"); el.textContent = text; el.style.color = bad ? "var(--hold-text)" : ""; }

async function boot() {
  startWorker();
  const [index, rules, ver] = await Promise.all(["data/index.json", "data/guard.json", "../wasm/VERSION.json"]
    .map((u) => fetch(u).then((r) => { if (!r.ok) throw new Error(`${u}: HTTP ${r.status}`); return r.json(); })));
  S.index = index; S.rules = rules;
  $("wver").textContent = ver.version;
  const tabs = $("tabs");
  for (const sc of index) {
    const b = document.createElement("button");
    b.className = "btn"; b.type = "button"; b.id = `tab-${sc.id}`;
    b.innerHTML = `${esc(TITLES[sc.id] || sc.id)} <span class="data" style="font-size:12px;letter-spacing:0">${fmt(sc.nodes)} n · ${fmt(sc.rels)} r</span>`;
    b.addEventListener("click", () => selectScenario(sc.id));
    tabs.appendChild(b);
  }
  $("run").addEventListener("click", () => rehearse());
  $("allon").addEventListener("click", () => { const w = presetWrite(); if (!w) return; S.on = new Set(w.changes.map((_, i) => i)); renderPlates(); schedule(); });
  $("alloff").addEventListener("click", () => { if (!presetWrite()) return; S.on = new Set(); renderPlates(); schedule(); });
  $("write").addEventListener("input", () => { renderPresetButtons(); renderPlates(); renderNames(); });
  $("write").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !S.busy) rehearse(); });
  const want = new URLSearchParams(location.search).get("s");
  await selectScenario(index.some((s) => s.id === want) ? want : index[0].id);
}

async function selectScenario(id) {
  if (S.busy) return;
  if (!S.inWorker.has(id)) {
    status(`loading the ${TITLES[id] || id} slice…`); setBusy(true);
    const res = await ensureLoaded(id);
    setBusy(false);
    if (!res.ok) { status(`could not load the slice: ${res.error}`, true); return; } // stay on the current scenario
  }
  S.scenario = id;
  for (const sc of S.index) $(`tab-${sc.id}`).setAttribute("aria-pressed", String(sc.id === id));
  const d = S.data[id];
  S.last = null;
  renderStrip(null);
  selectPreset(d.writes[0].id, true);
}

function presetById(id) { return S.data[S.scenario].writes.find((w) => w.id === id); }
function presetWrite() { const w = presetById(S.preset); return w && $("write").value.trim() === w.statement.trim() ? w : null; }

function selectPreset(id, run = true) {
  if (S.busy) return;
  const w = presetById(id);
  S.preset = id;
  S.on = new Set(w.changes.map((_, i) => i));
  $("write").value = w.statement;
  $("task").innerHTML = `<b>Request:</b> “${esc(w.task)}” <span class="data" id="names"></span>`;
  renderNames();
  const p = w.params || {};
  const keys = Object.keys(p);
  $("params").innerHTML = keys.length
    ? `<details><summary>Parameters: ${keys.map((k) => `<code>$${esc(k)}</code> (${Array.isArray(p[k]) ? `${p[k].length} rows` : typeof p[k]})`).join(", ")} — from <code>writes/${esc(w.id)}.json</code>, also bound to an edited write</summary><pre>${esc(JSON.stringify(p, null, 1))}</pre></details>`
    : "No parameters.";
  renderPresetButtons();
  renderPlates();
  if (run) rehearse();
}

function renderNames() {
  const w = presetById(S.preset), el = $("names");
  if (!w || !el) return;
  el.textContent = !presetWrite() ? "· your edited write names no pinned question, so any changed answer counts as unasked"
    : w.expect.length ? `· names: ${w.expect.join(", ")}` : "· names no pinned question";
}

function renderPresetButtons() {
  const box = $("presets"); box.innerHTML = "";
  const exact = presetWrite();
  for (const w of S.data[S.scenario].writes) {
    const b = document.createElement("button");
    b.className = "btn"; b.type = "button"; b.textContent = w.title;
    b.setAttribute("aria-pressed", String(!!exact && exact.id === w.id));
    b.addEventListener("click", () => selectPreset(w.id));
    box.appendChild(b);
  }
}

function lever(n, total) { return "L" + String(n).padStart(String(total).length < 2 ? 2 : String(total).length, "0"); }

function closureOn(i, changes, on) { // switching i on switches on what it requires
  const st = [i];
  while (st.length) { const j = st.pop(); if (!on.has(j)) { on.add(j); st.push(...changes[j].requires); } }
}
function closureOff(i, changes, on) { // switching i off switches off what requires it
  const st = [i];
  while (st.length) {
    const j = st.pop();
    if (on.has(j)) { on.delete(j); changes.forEach((c, k) => { if (c.requires.includes(j)) st.push(k); }); }
  }
}

function describe(c) {
  if (c.describe) return c.describe;
  const clip = (v) => { const s = jdump(v); return s.length > 60 ? s.slice(0, 57) + "…" : s; };
  if (["PropSet", "KeyChange", "RelPropSet"].includes(c.kind)) return `${c.kind} ${c.key}.${c.prop}: ${clip(c.old)} -> ${clip(c.new)}`;
  if (["PropRemove", "RelPropRemove"].includes(c.kind)) return `${c.kind} ${c.key}.${c.prop} (was ${clip(c.old)})`;
  if (["LabelAdd", "LabelRemove"].includes(c.kind)) return `${c.kind} ${c.key} :${c.label}`;
  return `${c.kind} ${c.key}`;
}

function raisedSet() {
  const w = presetWrite(), out = new Map();
  if (!w || !S.last || !S.last.full) return out;
  for (const q of S.last.v.unasked) {
    const red = w.recorded.reductions?.[q];
    if (red?.kept) for (const i of red.kept) out.set(i, q);
  }
  return out;
}

function renderPlates() {
  const list = $("plates"); list.innerHTML = "";
  const w = presetWrite();
  const custom = !w;
  const changes = custom ? (S.last && S.last.custom && S.last.r ? S.last.r.changes.map((c, i) => ({ ...c, carried: S.last.r.gap[i].carried, reason: S.last.r.gap[i].reason, requires: [] })) : []) : w.changes;
  $("pcount").textContent = changes.length ? `${changes.length}${custom ? "" : ` · ${S.on.size} on`}` : "";
  $("allon").disabled = $("alloff").disabled = custom;
  $("platenote").textContent = custom
    ? (changes.length ? "Changes found by this tab's diff of your write. Switches need the merge-key statements dryrun exports for a preset, so they are off for an edited write." : "Rehearse your write to see its changes.")
    : "Switch a change off and the tab re-runs the write without it (each remaining change as its own merge-key statement).";
  const raised = raisedSet();
  const frag = document.createDocumentFragment();
  changes.forEach((c, i) => {
    const li = document.createElement("li");
    const on = custom || S.on.has(i);
    li.className = "plate" + (on ? "" : " off") + (raised.has(i) ? " raised" : "");
    const reqBy = !custom && !on ? "" : "";
    li.innerHTML = `<label class="switch"><input type="checkbox" ${on ? "checked" : ""} ${custom ? "disabled" : ""} aria-label="${esc(lever(i + 1, changes.length))} ${esc(c.kind)} on"><span></span></label>` +
      `<span class="no">${lever(i + 1, changes.length)}</span>` +
      `<span class="what">${c.carried ? "" : `<span class="bar">CANNOT CARRY</span>`}${esc(describe(c))}` +
      `<span class="why">${esc(c.reason)}${!custom && c.requires.length ? ` · <span class="req">requires ${c.requires.map((j) => lever(j + 1, changes.length)).join(", ")}</span>` : ""}${raised.has(i) ? ` · 1-minimal for ${esc(raised.get(i))} (recorded)` : ""}${reqBy}</span></span>`;
    if (!custom) li.querySelector("input").addEventListener("change", (e) => {
      if (e.target.checked) closureOn(i, changes, S.on); else closureOff(i, changes, S.on);
      renderPlates(); schedule();
    });
    frag.appendChild(li);
  });
  list.appendChild(frag);
}

let timer = null;
function schedule() { clearTimeout(timer); timer = setTimeout(() => (S.busy ? (S.rerun = true) : rehearse()), 220); }
function setBusy(b) { S.busy = b; $("run").disabled = b; }

async function rehearse() {
  if (!S.scenario) return;
  S.rerun = false; // this run reads the current switches; only changes made while it runs ask for another
  const d = S.data[S.scenario];
  const w = presetWrite();
  const text = $("write").value;
  const preset = presetById(S.preset);
  const params = preset.params || {};
  const full = !!w && S.on.size === w.changes.length;
  const label = w ? (full ? w.title : `${w.title}, ${S.on.size} of ${w.changes.length} changes`) : "edited write";
  const seq = ++S.seq;
  if (!w) {
    const refusals = guard(text, S.rules);
    if (refusals.length) {
      const v = decide({ kind: "WRITE", flipped: [], changes: [], gap: [] }, [], refusals);
      S.last = { r: null, v, full: false, custom: true };
      renderVerdict(v, null, w, false); renderStrip(null); logRow(label, 0, v.verdict, 0); renderPlates();
      setBusy(false);
      status("refused before running: nothing was applied");
      return;
    }
  }
  setBusy(true); status("rebuilding the slice in Relate WASM…");
  const args = w && !full
    ? { stmts: w.apply_order.filter((i) => S.on.has(i)).map((i) => w.changes[i].stmt) }
    : { statement: text, params };
  const loaded = await ensureLoaded(S.scenario);
  if (!loaded.ok) { setBusy(false); status(`could not load the slice: ${loaded.error}`, true); return; }
  let timer, fire;
  const res = await Promise.race([
    call({ type: "rehearse", scenario: S.scenario, args }, () => { timer = setTimeout(() => fire(), WATCHDOG_MS); }),
    new Promise((resolve) => { fire = () => resolve({ ok: false, timeout: true }); }),
  ]);
  clearTimeout(timer);
  if (res.timeout) {
    restartWorker("the engine was restarted after a write ran too long");
    if (seq !== S.seq) return;
    const v = { verdict: "HOLD", reasons: [`the write did not finish in ${WATCHDOG_MS / 1000} s in this tab; the engine was stopped and restarted (the CLI ends a runaway write the same way: --write-timeout)`], axes: ["write"], answers: "answers: not read", transport: "transport: not checked", unasked: [] };
    S.last = { r: null, v, full: false, custom: !w };
    setBusy(false); renderVerdict(v, null, w, false); renderStrip(null); logRow(label, 0, "HOLD", WATCHDOG_MS);
    status("stopped a write that ran too long", true);
    return;
  }
  if (seq !== S.seq) return; // a newer click superseded this one (it owns the busy state)
  setBusy(false);
  if (!res.ok) {
    if (res.trap) restartWorker("the engine trapped");
    const v = { verdict: "HOLD", reasons: [res.trap ? "the engine crashed on this write (a WebAssembly trap); it has been restarted"
      : `could not rehearse: ${res.error}`], axes: ["write"], answers: "answers: not read", transport: "transport: not checked", unasked: [] };
    S.last = { r: null, v, full: false, custom: !w };
    renderVerdict(v, null, w, false); renderStrip(null); logRow(label, 0, "HOLD", 0);
    status(res.trap ? "the engine crashed and was restarted" : `error: ${res.error}`, true);
    return;
  }
  const r = res.r;
  const expect = preset.expect;
  const v = decide(r, w ? expect : [], []);
  S.last = { r, v, full, custom: !w };
  renderVerdict(v, r, w, full);
  renderStrip(r, w ? expect : []);
  renderGap(r);
  renderPlates();
  logRow(label, r.changes.length, v.verdict, r.ms.total);
  status(`done in ${fmt(Math.round(r.ms.total))} ms`);
  if (S.rerun) { S.rerun = false; rehearse(); }
}

function renderVerdict(v, r, w, full) {
  const box = $("verdict");
  box.className = `verdict ${v.verdict}`;
  $("vword").textContent = v.verdict;
  $("vlines").innerHTML = (r ? [v.answers, v.transport, ...v.reasons] : v.reasons).map((x) => `<div>${esc(x)}</div>`).join("");
  const rec = w && full ? w.recorded.verdict : null;
  $("recorded").innerHTML = rec
    ? `Recorded live run (<code>${esc(w.recorded_from)}</code>, coverage checked against Neo4j): <b>${esc(rec.verdict)}</b> — ${esc(rec.answers_line)}; ${esc(rec.transport_line)}.`
    : w ? "The recorded verdict covers the whole preset write; with changes switched off, this is the tab's own rehearsal." : "An edited write: the tab's own rehearsal on the committed slice.";
  if (!r) { $("proof").textContent = ""; return; }
  const d = S.data[S.scenario];
  const sameSlice = r.sliceHash === d.slice.canon_sha256;
  const post = w && full ? (r.postHash === w.post_canon_sha256 ? `<span class="ok">= record</span>` : `<span class="bad">≠ record</span>`) : "";
  $("proof").innerHTML = `rebuilt ${fmt(d.slice.nodes)} nodes / ${fmt(d.slice.rels)} rels in ${fmt(Math.round(r.ms.rebuild))} ms · ` +
    `canonical slice hash ${r.sliceHash.slice(0, 12)}… ${sameSlice ? `<span class="ok">= dryrun's hash of ${esc(d.slice.from)}</span>` : `<span class="bad">≠ dryrun's hash of ${esc(d.slice.from)}</span>`} · ` +
    `write ${fmt(Math.round(r.ms.write))} ms` + (post ? ` · post-state ${r.postHash.slice(0, 12)}… ${post}` : "");
}

function renderStrip(r, expect = []) {
  const d = S.data[S.scenario];
  const strip = $("strip"); strip.innerHTML = "";
  const w = presetWrite();
  const rank = (q) => !r || !r.flipped.includes(q.id) ? 2 : expect.includes(q.id) ? 1 : 0;
  const qs = d.pinned.map((q, i) => [q, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([q]) => q);
  for (const q of qs) {
    const li = document.createElement("li");
    let cls = "idle", word = "not run";
    let body = "";
    if (r) {
      const changed = r.flipped.includes(q.id);
      if (!changed) { cls = "set"; word = "unchanged"; }
      else if (expect.includes(q.id)) { cls = "expected"; word = "expected"; }
      else { cls = "unasked"; word = "changed · unasked"; }
      if (changed) {
        const b = r.before[q.id], a = r.after[q.id];
        const bs = new Set(b), as = new Set(a);
        const rows = (xs, other, mark) => xs.length ? xs.map((x) => `<li class="${other.has(x) ? "same" : mark}">${other.has(x) ? "&nbsp; " : mark === "rm" ? "− " : "+ "}${esc(x)}</li>`).join("") : "<li class=\"same\">(no rows)</li>";
        let behind = "";
        const red = w && S.last?.full ? w.recorded.reductions?.[q.id] : null;
        if (red && red.kept?.length) {
          behind = `<div class="behind">Behind it: ${red.kept.map((i) => `<span class="lever">${lever(i + 1, w.changes.length)}</span>`).join("")} — ${esc(red.status)} (recorded, ${red.trials} Relate transactions)` +
            (red.alone_flip !== undefined ? `; ${red.alone_flip} of ${red.of} changes flip it alone` : "") + `.</div>`;
        }
        const alone = w ? (w.alone_flips[q.id] || []).filter((i) => S.on.has(i)) : [];
        const off = alone.length ? `<div class="behind"><button class="btn small" type="button" data-off="${esc(q.id)}">Switch off the ${alone.length} change${alone.length === 1 ? "" : "s"} that change it on ${alone.length === 1 ? "its" : "their"} own</button></div>` : "";
        body = `<details ${cls === "unasked" ? "open" : ""}><summary>${fmt(b.length)} → ${fmt(a.length)} rows · before / after</summary>` +
          `<div class="diff"><div><h3>Before</h3><ul>${rows(b, as, "rm")}</ul></div><div><h3>After</h3><ul>${rows(a, bs, "add")}</ul></div></div>${behind}${off}</details>`;
      }
    }
    li.className = `sec ${cls}`;
    li.innerHTML = `<div class="row"><span class="lampdot" aria-hidden="true"></span><span class="qid">${esc(q.id)}<span class="qwhy">${esc(q.why)}</span></span><span class="state">${esc(word)}</span></div>${body}`;
    const ob = li.querySelector("[data-off]");
    if (ob) ob.addEventListener("click", () => {
      for (const i of w.alone_flips[q.id]) closureOff(i, w.changes, S.on);
      renderPlates(); schedule();
    });
    strip.appendChild(li);
  }
  if (!r) $("gap").innerHTML = "";
}

function renderGap(r) {
  const bad = r.changes.map((c, i) => [c, r.gap[i]]).filter(([, g]) => !g.carried);
  if (!r.changes.length) { $("gap").innerHTML = ""; return; }
  if (!bad.length) { $("gap").innerHTML = `<p class="carry data">push can carry all ${fmt(r.changes.length)} changes (relate push --rel-mode keyed --nodes-update add)</p>`; return; }
  const by = new Map();
  for (const [c, g] of bad) { const k = `${c.kind}: ${g.reason}`; by.set(k, (by.get(k) || 0) + 1); }
  $("gap").innerHTML = `<div class="gap"><h3>Push cannot carry ${fmt(bad.length)} of ${fmt(r.changes.length)}</h3>` +
    `<ul>${[...by].map(([k, n]) => `<li><span class="data">${fmt(n)} ×</span> ${esc(k)}</li>`).join("")}</ul></div>`;
}

function logRow(label, n, verdict, ms) {
  const tr = document.createElement("tr");
  const t = new Date().toTimeString().slice(0, 8);
  tr.innerHTML = `<td>${t}</td><td>${esc(TITLES[S.scenario] || S.scenario)} · ${esc(label)}</td><td>${fmt(n)}</td><td class="v-${verdict}">${verdict}</td><td>${fmt(Math.round(ms))}</td>`;
  $("log").prepend(tr);
}

boot().catch((e) => status(`could not start: ${e.message}`, true));
