(() => {
  "use strict";
  const d = document, body = d.body;
  const stage = d.getElementById("stage");
  const slides = [...d.querySelectorAll(".sl-slide")];
  const count = d.getElementById("count"), bar = d.getElementById("bar"), notesEl = d.getElementById("notes");
  const N = slides.length;
  let i = 0;

  const pad = (x) => String(x).padStart(2, "0");
  const steps = (sl) => +(sl.dataset.steps || 0);

  /* fit: scale the 1920×1080 stage to the root's client box (innerWidth lies on zoomed-out phones) */
  function fit() {
    if (body.classList.contains("overview")) return;
    const cw = d.documentElement.clientWidth;
    const ch = d.documentElement.clientHeight * (body.classList.contains("presenter") ? 0.8 : 1);
    const s = Math.min(cw / 1920, ch / 1080);
    stage.style.transform = `translate(-50%, -50%) scale(${s})`;
  }

  /* steps: every stepped element carries its class list per step in data-st; the markup holds the last step */
  function applyStep(sl, k) {
    sl.dataset.step = k;
    sl.querySelectorAll("[data-st]").forEach((el) => {
      const m = JSON.parse(el.dataset.st);
      el.className = el.dataset.base + " " + m[Math.min(k, m.length) - 1];
    });
    sl.querySelectorAll(".s-steps li, .s-stamps li").forEach((li) => {
      const n = +li.dataset.k;
      li.classList.toggle("done", n < k);
      li.classList.toggle("now", n === k);
    });
  }
  const finalAll = () => slides.forEach((sl) => { if (steps(sl)) applyStep(sl, steps(sl)); });

  function go(n, k, fromHash) {
    n = Math.max(0, Math.min(N - 1, n));
    slides.forEach((s, j) => { s.classList.toggle("on", j === n); s.setAttribute("aria-hidden", j === n ? "false" : "true"); });
    i = n;
    const sl = slides[n];
    if (steps(sl)) applyStep(sl, k === "last" ? steps(sl) : (k || 1));
    count.textContent = `${pad(n + 1)} / ${pad(N)}`;
    bar.style.width = `${((n + 1) / N) * 100}%`;
    const aside = sl.querySelector(".speaker-notes");
    notesEl.innerHTML = aside ? aside.innerHTML : "";
    if (!fromHash && location.hash !== `#${n + 1}`) history.replaceState(null, "", `#${n + 1}`);
  }
  function next() {
    const sl = slides[i], k = +(sl.dataset.step || 0);
    if (steps(sl) && k < steps(sl)) applyStep(sl, k + 1); else if (i < N - 1) go(i + 1, 1);
  }
  function prev() {
    const sl = slides[i], k = +(sl.dataset.step || 0);
    if (steps(sl) && k > 1) applyStep(sl, k - 1); else if (i > 0) go(i - 1, "last");
  }
  function overview(on) {
    body.classList.toggle("overview", on);
    if (on) { finalAll(); stage.style.transform = ""; slides[i].scrollIntoView({ block: "center" }); }
    else { go(i, steps(slides[i]) ? "last" : 1); fit(); }
  }

  d.addEventListener("keydown", (ev) => {
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    const k = ev.key;
    if (body.classList.contains("overview")) {
      if (k === "Escape" || k === "Enter") { ev.preventDefault(); overview(false); }
      return;
    }
    if (k === "ArrowRight" || k === "PageDown" || k === " ") { ev.preventDefault(); next(); }
    else if (k === "ArrowLeft" || k === "PageUp") { ev.preventDefault(); prev(); }
    else if (k === "Home") { ev.preventDefault(); go(0, 1); }
    else if (k === "End") { ev.preventDefault(); go(N - 1, "last"); }
    else if (k === "Escape") { ev.preventDefault(); overview(true); }
    else if (k === "p" || k === "P" || k === "n" || k === "N") { body.classList.toggle("presenter"); fit(); }
    else if (k === "c" || k === "C") { body.classList.toggle("debug-contrast"); }
  });
  d.getElementById("next").addEventListener("click", next);
  d.getElementById("prev").addEventListener("click", prev);
  d.getElementById("viewport").addEventListener("click", (ev) => {
    if (ev.target.closest("a, button")) return;
    if (body.classList.contains("overview")) {
      const sl = ev.target.closest(".sl-slide");
      if (sl) { i = slides.indexOf(sl); overview(false); }
      return;
    }
    if (ev.clientX < d.documentElement.clientWidth * 0.3) prev(); else next();
  });
  let tx = null;
  d.addEventListener("touchstart", (ev) => { tx = ev.touches[0].clientX; }, { passive: true });
  d.addEventListener("touchend", (ev) => {
    if (tx === null) return;
    const dx = ev.changedTouches[0].clientX - tx; tx = null;
    if (Math.abs(dx) > 40) { if (dx < 0) next(); else prev(); }
  });
  let idle;
  d.addEventListener("mousemove", () => { body.classList.remove("idle"); clearTimeout(idle); if (body.classList.contains("presenter")) idle = setTimeout(() => body.classList.add("idle"), 2000); });
  addEventListener("resize", fit);
  addEventListener("hashchange", () => { const h = parseInt(location.hash.slice(1), 10); if (h >= 1 && h <= N && h - 1 !== i) go(h - 1, 1, true); });
  addEventListener("beforeprint", finalAll);

  finalAll();
  const h0 = parseInt(location.hash.slice(1), 10);
  go(h0 >= 1 && h0 <= N ? h0 - 1 : 0, 1, true);
  fit();
})();
