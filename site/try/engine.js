// Dry run in the tab: the rehearsal loop on Relate WASM, without the DOM (the page and the Node parity test share it).
// Relate WASM has no transaction API, so every run rebuilds the slice from scratch: reset -> load -> ask -> write -> ask.
// Ports of src/dryrun/{canon,changeset,pushgap,verdict}.py; tests/wasm/parity.mjs checks them against the committed record.

export const ORDER = ["NodeCreate", "KeyChange", "PropSet", "PropRemove", "LabelAdd", "LabelRemove", "RelCreate",
  "RelPropSet", "RelPropRemove", "RelDelete", "NodeDelete"];

// Python json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False) for str/int/bool/null/list/dict.
export function jdump(v) {
  if (v === null || v === undefined) return "null";
  if (Array.isArray(v)) return "[" + v.map(jdump).join(",") + "]";
  if (typeof v === "object") {
    return "{" + Object.keys(v).sort(cmp).map((k) => JSON.stringify(k) + ":" + jdump(v[k])).join(",") + "}";
  }
  if (typeof v === "number" && !Number.isInteger(v)) return String(Number(v.toPrecision(12))); // canon.value: 12 significant digits
  return JSON.stringify(v);
}

// Python's str ordering (code points). Differs from JS `<` only between astral characters and U+E000..U+FFFF.
export function cmp(a, b) {
  if (a === b) return 0;
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    let x = a.charCodeAt(i), y = b.charCodeAt(i);
    if (x === y) continue;
    const sx = x >= 0xd800 && x <= 0xdfff, sy = y >= 0xd800 && y <= 0xdfff;
    if (sx !== sy) { if (sx) x += 0x10000; else y += 0x10000; }
    return x < y ? -1 : 1;
  }
  return a.length < b.length ? -1 : a.length > b.length ? 1 : 0;
}
const sortStr = (xs) => xs.slice().sort(cmp);

export async function sha256(text) {
  const buf = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function value(v) {
  if (typeof v === "number" && !Number.isInteger(v)) return Number(v.toPrecision(12));
  if (v === null || typeof v !== "object") return v;
  if (Array.isArray(v)) return v.map(value);
  if (v.kind === "node") return { node: sortStr(v.labels), props: value(v.properties) };
  if (v.kind === "relationship") return { rel: v.type, props: value(v.properties) };
  const o = {};
  for (const k of Object.keys(v)) o[k] = value(v[k]);
  return o;
}

export class Engine {
  constructor(RelateDb, data) {
    this.db = new RelateDb();
    this.data = data;
    this.keys = data.merge_keys; // label -> [props]
  }

  run(q, p) {
    const env = JSON.parse(this.db.execute(q, p && Object.keys(p).length ? JSON.stringify(p) : null));
    if (env.error) { const e = new Error(env.error); e.statement = q; throw e; }
    return env;
  }

  rows(env) { return env.rows.map((r) => env.columns.map((c) => r[c])); }

  rebuild() {
    const t = performance.now();
    this.db.reset();
    for (const s of this.data.slice.load) this.run(s.q, s.p);
    return performance.now() - t;
  }

  ask() {
    const out = {};
    for (const q of this.data.pinned) {
      out[q.id] = sortStr(this.rows(this.run(q.text)).map((r) => jdump(r.map(value))));
    }
    return out;
  }

  keyOf(rec) {
    for (const lb of rec.labels) {
      const ks = this.keys[lb];
      if (ks && ks.every((k) => k in rec.props)) {
        const m = {};
        for (const k of ks) m[k] = rec.props[k];
        return lb + jdump(m);
      }
    }
    return null;
  }

  ident(rec) { return this.keyOf(rec) ?? "~" + jdump({ labels: rec.labels, props: rec.props }); }

  snapshot() {
    const nodes = new Map(), rels = new Map();
    for (const [e, l, p] of this.rows(this.run("MATCH (n) RETURN elementId(n) AS e, labels(n) AS l, properties(n) AS p"))) {
      nodes.set(e, { labels: sortStr(l), props: p });
    }
    for (const [e, t, s, d, p] of this.rows(this.run(
      "MATCH (a)-[r]->(b) RETURN elementId(r) AS e, type(r) AS t, elementId(a) AS s, elementId(b) AS d, properties(r) AS p"))) {
      rels.set(e, { type: t, start: s, end: d, props: p });
    }
    return { nodes, rels };
  }

  async canonHash(snap) {
    const id = new Map([...snap.nodes].map(([e, r]) => [e, this.ident(r)]));
    const n = sortStr([...snap.nodes].map(([e, r]) => jdump([id.get(e), r.labels, r.props])));
    const r = sortStr([...snap.rels.values()].map((x) => jdump([x.type, id.get(x.start), id.get(x.end), x.props])));
    return sha256(n.join("\n") + "\n--\n" + r.join("\n"));
  }

  // changeset.diff: changes keyed by merge key, sorted by (kind order, key, prop, label)
  diff(s0, s1) {
    const out = [];
    const id = new Map();
    for (const [e, r] of s0.nodes) id.set(e, this.ident(r));
    for (const [e, r] of s1.nodes) id.set(e, this.ident(r));
    const props = (a, b, fn) => {
      for (const p of sortStr([...new Set([...Object.keys(a), ...Object.keys(b)])])) {
        const x = p in a ? jdump(a[p]) : undefined, y = p in b ? jdump(b[p]) : undefined;
        if (x !== y) fn(p, p in a ? a[p] : null, b[p], y === undefined);
      }
    };
    for (const [e, r] of s1.nodes) if (!s0.nodes.has(e)) out.push({ kind: "NodeCreate", eid: e, key: id.get(e), labels: r.labels, props: r.props });
    for (const [e, r] of s0.nodes) {
      if (!s1.nodes.has(e)) { out.push({ kind: "NodeDelete", eid: e, key: id.get(e), labels: r.labels, props: r.props }); continue; }
      const nw = s1.nodes.get(e);
      const keyprops = new Set(r.labels.flatMap((lb) => this.keys[lb] || []));
      props(r.props, nw.props, (p, old, nv, removed) => {
        const kind = removed ? "PropRemove" : keyprops.has(p) ? "KeyChange" : "PropSet";
        out.push({ kind, eid: e, key: id.get(e), prop: p, old, new: nv });
      });
      for (const lb of sortStr(nw.labels.filter((x) => !r.labels.includes(x)))) out.push({ kind: "LabelAdd", eid: e, key: id.get(e), label: lb });
      for (const lb of sortStr(r.labels.filter((x) => !nw.labels.includes(x)))) out.push({ kind: "LabelRemove", eid: e, key: id.get(e), label: lb });
    }
    const rkey = (x) => `${x.type}(${id.get(x.start)})->(${id.get(x.end)})`;
    for (const [e, x] of s1.rels) if (!s0.rels.has(e)) out.push({ kind: "RelCreate", eid: e, key: rkey(x), rtype: x.type, start: x.start, end: x.end, props: x.props });
    for (const [e, x] of s0.rels) {
      if (!s1.rels.has(e)) { out.push({ kind: "RelDelete", eid: e, key: rkey(x), rtype: x.type, start: x.start, end: x.end, props: x.props }); continue; }
      props(x.props, s1.rels.get(e).props, (p, old, nv, removed) =>
        out.push({ kind: removed ? "RelPropRemove" : "RelPropSet", eid: e, key: rkey(x), prop: p, old, new: nv, rtype: x.type, start: x.start, end: x.end }));
    }
    // content breaks ties (parallel relationships, identical unkeyed creates), as in changeset.diff
    const blank = (v) => (v && typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length ? null : v);
    const k = (c) => [ORDER.indexOf(c.kind), c.key, c.prop || "", c.label || "", jdump(blank(c.props) ?? null),
      jdump(c.new ?? null), jdump(c.old ?? null)];
    out.sort((a, b) => {
      const x = k(a), y = k(b);
      return x[0] - y[0] || cmp(x[1], y[1]) || cmp(x[2], y[2]) || cmp(x[3], y[3]) || cmp(x[4], y[4]) || cmp(x[5], y[5])
        || cmp(x[6], y[6]);
    });
    return out;
  }

  // pushgap.classify under --rel-mode keyed --nodes-update add --rels-update add --unkeyed-labels skip
  pushgap(changes, s0, s1) {
    const keyed = (e) => { const r = s1.nodes.get(e) || s0.nodes.get(e); return !!r && this.keyOf(r) !== null; };
    const par = new Map();
    for (const r of s1.rels.values()) { const t = `${r.type}|${r.start}|${r.end}`; par.set(t, (par.get(t) || 0) + 1); }
    return changes.map((c) => {
      switch (c.kind) {
        case "NodeCreate": {
          const ok = keyed(c.eid);
          const kl = c.labels.some((lb) => lb in this.keys);
          return [ok, ok ? "MERGE on the label's merge key" : kl ? "lacks a value for its label's merge key: the push aborts mid-batch" : "label has no merge key: skipped"];
        }
        case "NodeDelete": case "RelDelete": return [false, "push never deletes on the remote"];
        case "KeyChange": return [false, "merge-key property changed: push MERGEs a second node and the old one stays"];
        case "LabelAdd": if (c.label in this.keys && !this.keys[c.label].every((p) => p in ((s1.nodes.get(c.eid) || {}).props || {})))
          return [false, "the added label has a merge key the node has no value for: the push aborts mid-batch"];
          return keyed(c.eid) ? [true, "SET n += props on the keyed node"] : [false, "node has no merge key: skipped"];
        case "PropSet": return keyed(c.eid) ? [true, "SET n += props on the keyed node"] : [false, "node has no merge key: skipped"];
        case "PropRemove": return [false, "--nodes-update add keeps remote-only properties"];
        case "LabelRemove": return [false, "push generates no REMOVE of a label"];
        case "RelCreate": case "RelPropSet": {
          if (!(keyed(c.start) && keyed(c.end))) return [false, "an endpoint has no merge key: not written"];
          const rel = s1.rels.get(c.eid);
          const n = rel ? par.get(`${rel.type}|${rel.start}|${rel.end}`) || 0 : 0;
          return n > 1 ? [false, `${n} parallel ${c.rtype} between the same nodes collapse into one on the remote, with every copy's properties merged onto it (SET r += row.props)`]
            : [true, "keyed mode without a key: the one relationship of its type between the two nodes"];
        }
        case "RelPropRemove": return [false, "--rels-update add keeps remote-only properties"];
        default: return [false, `unknown change kind ${c.kind}`];
      }
    }).map(([carried, reason]) => ({ carried, reason }));
  }

  // One rehearsal: rebuild, ask, apply (the write as one statement, or the selected exported statements), snapshot, ask.
  async rehearse({ statement, params, stmts }) {
    const t0 = performance.now();
    const rebuildMs = this.rebuild();
    const s0 = this.snapshot();
    const sliceHash = await this.canonHash(s0);
    const before = this.ask();
    let stats = null, error = null, kind = "WRITE";
    const t1 = performance.now();
    try {
      if (stmts) { for (const s of stmts) this.run(s.q, s.p); }
      else {
        const env = this.run(statement, params);
        stats = env.stats;
      }
    } catch (e) { error = String(e.message || e); }
    const writeMs = performance.now() - t1;
    let after = before, changes = [], gap = [], flipped = [], postHash = null;
    try {
      const s1 = this.snapshot();
      after = this.ask();
      changes = this.diff(s0, s1);
      gap = this.pushgap(changes, s0, s1);
      flipped = this.data.pinned.map((q) => q.id).filter((id) => jdump(before[id]) !== jdump(after[id]));
      postHash = await this.canonHash(s1);
    } catch (e) {
      error = error || `reading the store after the write failed: ${e.message || e}`;
      after = before; changes = []; gap = []; flipped = [];
    }
    // a read only when the statement has no write clause (cypher.looks_like_write); a write that changed nothing is a HOLD
    if (!stmts && !error && changes.length === 0 && !looksLikeWrite(statement)) kind = "READ";
    return {
      kind, error, before, after, changes, gap, flipped, sliceHash, stats,
      postHash,
      ms: { rebuild: rebuildMs, write: writeMs, total: performance.now() - t0 },
    };
  }
}

// A subset of verdict.decide: REFUSED (guard, read), HOLD (write error, empty change set, unasked change, push gap),
// else UNCHECKED, because the tab has no Neo4j to check coverage against: never PASS. Not ported (they need the CLI's
// transaction and replay checks): rollback_restored, counter_check_ok, replay_ok and UNSUPPORTED.
export function decide(r, expect, refusals) {
  const unasked = r.flipped.filter((q) => !expect.includes(q));
  const n = r.changes.length, k = r.gap.filter((g) => !g.carried).length;
  const answers = `answers: ${r.flipped.length} changed (${unasked.length} unasked)`;
  const transport = k ? `transport: push cannot carry ${k} of ${n} changes` : n === 0 ? "transport: nothing to carry"
    : n === 1 ? "transport: push can carry the 1 change" : `transport: push can carry all ${n} changes`;
  const out = (verdict, reasons, axes) => ({ verdict, reasons, axes, answers, transport, unasked });
  if (refusals.length) return out("REFUSED", ["refused before running: " + refusals.join("; ")], []);
  if (r.kind === "READ") return out("REFUSED", ["a read, not a write: send it to the read path (relate serve --mcp read_cypher)"], []);
  if (r.error) return out("HOLD", ["the write failed on the slice: " + r.error], ["write"]);
  const reasons = [], axes = [];
  if (n === 0) { reasons.push("the write changed nothing on the slice: check its anchors"); axes.push("answers"); }
  if (unasked.length) { reasons.push(`${unasked.length} pinned answer(s) change that the request does not name: ${unasked.join(", ")}`); axes.push("answers"); }
  if (k) { reasons.push(`push cannot carry ${k} of ${n} changes; pushed, Neo4j would end in a state the rehearsal never showed`); axes.push("transport"); }
  if (reasons.length) return out("HOLD", reasons, [...new Set(axes)].sort());
  return out("UNCHECKED", ["passes on the slice; coverage against Neo4j is not checked in the tab (no Neo4j here)"], []);
}

// DR2 token guard: the same patterns as src/dryrun/cypher.py guard(), exported to data/guard.json by scripts/export_try.py.
// One pass, like cypher.py: a // inside a string literal is not a comment (URLs are common in this graph).
export function stripAndMask(text) {
  return text.replace(/'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|`[^`]*`|\/\/[^\n]*|\/\*[\s\S]*?\*\//g,
    (m) => (m[0] === "/" ? " " : m[0] === "`" ? m : "''"));
}
export function looksLikeWrite(text) {
  return /\b(CREATE|MERGE|SET|DELETE|REMOVE|DETACH|FOREACH)\b/i.test(stripAndMask(text));
}
export function guard(text, rules) {
  const t = stripAndMask(text);
  const out = new Set();
  for (const [pat, why, flags] of rules) if (new RegExp(pat, flags).test(t)) out.add(why);
  if (/;\s*\S/.test(t)) out.add("more than one statement (the tab applies a write as one statement)");
  return [...out].sort();
}
