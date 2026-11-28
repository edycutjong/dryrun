(() => {
  "use strict";
  const d = document;
  d.documentElement.classList.add("js");
  const RM = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const seen = (el, ratio, fn) => {
    if (!el) return;
    if (!("IntersectionObserver" in window)) { fn(); return; }
    const io = new IntersectionObserver((es) => { if (es.some((x) => x.isIntersecting)) { io.disconnect(); fn(); } }, { threshold: ratio });
    io.observe(el);
  };

  /* ---- the route strip: markup is the settled run; play() re-arms it and replays the recorded steps ---- */
  const mimic = d.getElementById("mimic");
  if (mimic) {
    const tabs = [...mimic.querySelectorAll("[role=tab]")];
    const AT = [0, 0, 420, 1000, 1700, 2300, 2900, 3900, 4800];
    let timers = [], auto = true, cur = "r1";
    const runEl = (id) => d.getElementById("run-" + id);
    const steps = (r) => +r.dataset.steps;
    const clear = () => { timers.forEach(clearTimeout); timers = []; };
    const settle = (r) => {
      for (let i = 1; i <= steps(r); i++) r.classList.add("st" + i);
      r.classList.remove("armed");
      r.querySelectorAll(".cnt .a[data-from]").forEach((a) => { a.textContent = a.dataset.to || a.textContent; });
    };
    const show = (id) => {
      cur = id;
      mimic.querySelectorAll(".run").forEach((r) => r.classList.toggle("on", r.id === "run-" + id));
      tabs.forEach((t) => { const on = t.dataset.run === id; t.setAttribute("aria-selected", on ? "true" : "false"); t.tabIndex = on ? 0 : -1; });
    };
    const roll = (r) => {
      r.querySelectorAll(".s-hold .cnt .a[data-from]").forEach((a) => {
        const from = +a.dataset.from, to = +(a.dataset.to = a.dataset.to || a.textContent);
        if (from === to) return;
        const t0 = performance.now(), dur = 650;
        const tick = (t) => { const k = Math.min(1, (t - t0) / dur); a.textContent = Math.round(from + (to - from) * k); if (k < 1) requestAnimationFrame(tick); };
        requestAnimationFrame(tick);
      });
    };
    const play = (id, then) => {
      clear(); show(id);
      const r = runEl(id);
      if (RM) { settle(r); return; }
      for (let i = 1; i <= 8; i++) r.classList.remove("st" + i);
      r.querySelectorAll(".s-hold .cnt .a[data-from]").forEach((a) => { a.dataset.to = a.dataset.to || a.textContent; a.textContent = a.dataset.from; });
      void r.offsetWidth;
      r.classList.add("armed", "st1");
      for (let i = 2; i <= steps(r); i++) timers.push(setTimeout(() => { r.classList.add("st" + i); if (i === 3) r.querySelectorAll(".s-hold .cnt .a[data-from]").forEach((x) => { x.textContent = x.dataset.to; }); }, AT[i]));
      timers.push(setTimeout(() => { settle(r); if (then) then(); }, AT[steps(r)] + 700));
    };
    // Run 1 plays once and rests on its HOLD (the red section is the moment); runs 2 and 3 play when asked.
    const cue = () => { const t2 = tabs.find((t) => t.dataset.run === "r2"); if (auto && t2) t2.classList.add("cue"); };
    const stopAuto = () => { auto = false; tabs.forEach((t) => t.classList.remove("cue")); };
    tabs.forEach((t, k) => {
      t.addEventListener("click", () => { stopAuto(); play(t.dataset.run); });
      t.addEventListener("keydown", (ev) => {
        const m = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
        if (!m) return;
        ev.preventDefault(); stopAuto();
        const nx = tabs[(k + m + tabs.length) % tabs.length];
        nx.focus(); play(nx.dataset.run);
      });
    });
    const rp = d.getElementById("replay");
    if (rp) rp.addEventListener("click", () => { stopAuto(); play(cur); });
    if (RM) { show("r1"); } else { seen(mimic, 0.35, () => play("r1", cue)); }
  }

  /* ---- receipts: count-ups from an already-visible final number ---- */
  if (!RM) {
    d.querySelectorAll(".receipts [data-count], .receipts [data-count-to]").forEach((el) => {
      const to = +(el.dataset.count ?? el.dataset.countTo), from = el.dataset.from !== undefined ? +el.dataset.from : 0;
      seen(el, 0.6, () => {
        const t0 = performance.now(), dur = 900;
        const tick = (t) => { const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3); el.textContent = Math.round(from + (to - from) * e); if (k < 1) requestAnimationFrame(tick); };
        requestAnimationFrame(tick);
      });
    });
  }

  /* ---- terminal replay: lines appear in file order once the terminal is on screen ---- */
  const term = d.querySelector(".term-body");
  if (term && !RM) {
    seen(term, 0.3, () => {
      const lines = [...term.querySelectorAll(".ln")];
      term.classList.add("armed");
      lines.slice(0, 2).forEach((l) => l.classList.add("on"));
      lines.slice(2).forEach((l, i) => setTimeout(() => {
        l.classList.add("on");
        if (i === lines.length - 3) setTimeout(() => term.classList.remove("armed"), 400);
      }, 140 * (i + 1)));
    });
  }

  /* ---- the live tab: Relate WASM loads only when asked ---- */
  const load = d.getElementById("load-tab");
  if (load) load.addEventListener("click", () => {
    const stage = d.getElementById("tab-stage");
    const f = d.createElement("iframe");
    f.src = "try/?embed=1";
    f.title = "Dry run Try tab: Relate WASM running in this page";
    f.loading = "eager";
    stage.replaceChildren(f);
    d.getElementById("tab").classList.add("live");
    load.textContent = "Running in this tab";
    load.disabled = true;
  });

  /* ---- copy buttons ---- */
  d.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    const src = d.getElementById(b.dataset.copy);
    try { await navigator.clipboard.writeText(src.textContent); b.textContent = "Copied"; }
    catch { b.textContent = "Select and copy"; }
    setTimeout(() => { b.textContent = "Copy"; }, 1800);
  }));

  /* ---- print: open every answer ---- */
  addEventListener("beforeprint", () => d.querySelectorAll("details").forEach((x) => { x.open = true; }));
})();
