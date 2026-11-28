// The engine runs in a worker so the page stays responsive while Relate WASM rebuilds the slice.
import init, { RelateDb } from "../wasm/relate.js";
import { isWasmTrap } from "../wasm/trap.js";
import { Engine } from "./engine.js";

const ready = init();
const engines = {};

// One job at a time: rehearse() awaits (hashing), and two interleaved jobs would share one store.
let queue = Promise.resolve();
self.onmessage = (e) => { queue = queue.then(() => handle(e)); };

async function handle(e) {
  const { id, type, scenario, file, args } = e.data;
  try {
    await ready;
    if (type === "load") {
      const t = performance.now();
      const res = await fetch(file);
      if (!res.ok) throw new Error(`${file}: HTTP ${res.status}`);
      const data = await res.json();
      engines[scenario] = new Engine(RelateDb, data);
      const fetchMs = performance.now() - t;
      const { load, ...sliceMeta } = data.slice;
      self.postMessage({ id, ok: true, data: { ...data, slice: { ...sliceMeta, statements: load.length } }, fetchMs });
    } else if (type === "rehearse") {
      self.postMessage({ id, started: true }); // the page starts its watchdog now, not while the job waits in the queue
      const r = await engines[scenario].rehearse(args);
      self.postMessage({ id, ok: true, r });
    }
  } catch (err) {
    self.postMessage({ id, ok: false, error: String(err && err.message ? err.message : err), trap: isWasmTrap(err) });
  }
}
