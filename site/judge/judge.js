// Dry run judge page: copy buttons, the scorecard tabs, the criteria rail and the decision-trace draw.
// The page is complete without it: every panel, command and figure is in the HTML that scripts/site_judge.py writes.
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const live = $("#live");
  const say = (t) => {
    if (!live) return;
    live.textContent = "";
    setTimeout(() => { live.textContent = t; }, 40);
  };
  const still = matchMedia("(prefers-reduced-motion: reduce)");

  // copy: the button carries the command without its shell comments (zsh does not take them at the prompt by default)
  const fallbackCopy = (t) => {
    const ta = document.createElement("textarea");
    ta.value = t;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;top:0;left:0;opacity:0;pointer-events:none";
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    return ok;
  };
  for (const b of $$(".copy")) {
    b.addEventListener("click", async () => {
      const t = b.dataset.copy || "";
      let ok = false;
      try { await navigator.clipboard.writeText(t); ok = true; } catch { ok = fallbackCopy(t); }
      b.textContent = ok ? "Copied" : "Select";
      b.classList.toggle("done", ok);
      say(ok ? "Command copied" : "Copy is blocked here: select the command text instead");
      clearTimeout(b._t);
      b._t = setTimeout(() => { b.textContent = "Copy"; b.classList.remove("done"); }, 1800);
    });
  }

  // the scorecard: one tab per criterion (arrow keys, Home, End), one panel shown
  const tabs = $$('.sc-strip [role="tab"]');
  const select = (t, focus) => {
    for (const x of tabs) {
      const on = x === t;
      x.setAttribute("aria-selected", on ? "true" : "false");
      x.tabIndex = on ? 0 : -1;
      const panel = $("#" + x.getAttribute("aria-controls"));
      panel.classList.toggle("swap", on && !panel.classList.contains("on"));
      panel.classList.toggle("on", on);
    }
    if (focus) t.focus();
  };
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => select(t, false));
    t.addEventListener("keydown", (ev) => {
      const k = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[ev.key];
      if (k === undefined) return;
      ev.preventDefault();
      select(tabs[(k + tabs.length) % tabs.length], true);
    });
  });

  // the rail: light the criterion being read
  const rail = $(".rail");
  const links = $$(".rail a");
  const secs = links.map((a) => $(a.getAttribute("href")));
  let ticking = false;
  const spy = () => {
    ticking = false;
    const y = (rail ? rail.getBoundingClientRect().bottom : 0) + 48;
    let cur = null;
    for (const s of secs) {
      const r = s.getBoundingClientRect();
      if (r.top <= y && r.bottom > y) cur = s.id;
    }
    for (const a of links) {
      const on = a.getAttribute("href") === "#" + cur;
      a.classList.toggle("on", on);
      if (on) a.setAttribute("aria-current", "location"); else a.removeAttribute("aria-current");
    }
  };
  addEventListener("scroll", () => { if (!ticking) { ticking = true; requestAnimationFrame(spy); } }, { passive: true });
  addEventListener("resize", spy, { passive: true });
  spy();

  // the decision trace is drawn in the HTML. Once the reader scrolls, if it is still below the fold, it is wiped and draws
  // itself when it comes into view. A page that is never scrolled (print, a screenshot) keeps the drawn figure.
  const trace = $(".trace");
  if (trace && "IntersectionObserver" in window && !still.matches) {
    const arm = () => {
      removeEventListener("scroll", arm);
      if (trace.getBoundingClientRect().top <= innerHeight) return;
      trace.classList.add("armed");
      const io = new IntersectionObserver((es) => {
        if (es.some((x) => x.isIntersecting)) {
          trace.classList.remove("armed");
          io.disconnect();
        }
      }, { threshold: 0.3 });
      io.observe(trace);
    };
    addEventListener("scroll", arm, { passive: true });
  }
})();
