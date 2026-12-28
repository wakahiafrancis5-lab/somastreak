/*
 * The study clock. It only decides WHEN to ping; the server decides how much time counts.
 * Paused when: tab hidden, page closed, no scroll/tap/key for data-idle seconds, or offline.
 */
(() => {
  const cfg = document.getElementById("study").dataset;
  const lines = JSON.parse(document.getElementById("lines").textContent);
  const el = document.getElementById("timer");
  const bar = document.getElementById("goalbar");
  const txt = document.getElementById("goaltxt");
  const say = document.getElementById("say");
  const title = document.title;
  const goal = +cfg.goal;
  const BEAT = cfg.beat * 1000, IDLE = cfg.idle * 1000;

  let base = +cfg.seconds;      // seconds confirmed by the server
  let since = 0;                // when the current unconfirmed stretch began
  let running = false, sent = 0, lastMove = Date.now(), stretch = 0, halfSaid = base >= goal / 2;
  let page = 0, pages = 0, seq = 0, sayT;
  let seen = {}, seenAt = 0;    // seconds each page was on screen since the last ping

  // Works through every line in random order before any repeats, even across page loads.
  function any(a) {
    let used = [];
    try { used = JSON.parse(localStorage.heard || "[]"); } catch {}
    let left = a.filter((x) => !used.includes(x));
    if (!left.length) { const last = used.findLast?.((x) => a.includes(x)); used = used.filter((x) => !a.includes(x)); left = a.filter((x) => x !== last); }
    const pick = left[Math.floor(Math.random() * left.length)];
    try { localStorage.heard = JSON.stringify([...used, pick].slice(-60)); } catch {}
    return pick;
  }
  function speak(text) {
    say.querySelector("p").textContent = text;
    say.classList.add("on");
    clearTimeout(sayT);
    sayT = setTimeout(() => say.classList.remove("on"), 6000);
  }
  const shown = () => Math.floor(base + (running ? (Date.now() - since) / 1000 : 0));
  function draw() {
    const s = shown();
    el.textContent = `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    el.classList.toggle("paused", !running);
    if (bar) bar.style.width = Math.min(100, (100 * s) / goal) + "%";
    if (txt) {
      const left = Math.ceil((goal - s) / 60);
      txt.textContent = !running ? "Paused" : left > 0 ? `${left} min to go` : "Goal done 🔥";
    }
  }
  function look() {
    const now = Date.now();
    if (running && page && seenAt) seen[page] = (seen[page] || 0) + (now - seenAt) / 1000;
    seenAt = now;
  }
  function body(extra) {
    look();
    const f = new FormData();
    f.set("csrfmiddlewaretoken", window.csrf);
    f.set("material", cfg.material);
    if (pages) { f.set("page", page); f.set("pages", pages); f.set("seen", JSON.stringify(seen)); }
    for (const k in extra) f.set(k, extra[k]);
    seen = {};
    return f;
  }
  async function beat(extra = {}) {
    const mine = ++seq, at = Date.now();
    sent = at;
    try {
      const r = await fetch(cfg.url, { method: "POST", body: body(extra), signal: AbortSignal.timeout?.(12000) });
      if (r.redirected || r.status === 403) return location.reload();
      if (!r.ok) throw 0;
      const d = await r.json();
      if (mine !== seq) return;
      base = d.seconds; since = at;
      if (!halfSaid && base >= goal / 2 && !d.done) { halfSaid = true; speak(any(lines.half)); }
      window.celebrate(d.events);
      window.onBeat?.(d);
    } catch {
      if (mine === seq && Date.now() - since > 40000 && running) {
        running = false;
        window.toast("No internet. The timer is paused until you're back online.", "error");
      }
    }
    draw();
  }
  function start(line) {
    if (running || document.hidden) return;
    running = true; seenAt = Date.now(); since = lastMove = stretch = Date.now();
    document.title = title;
    beat({ start: 1 });
    if (line) speak(line);
  }
  function stop() {
    if (!running) return;
    base = shown(); seq++;
    const last = body({ stop: 1 });
    running = false;
    navigator.sendBeacon(cfg.url, last);
    draw();
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { stop(); document.title = any(lines.titles); }
    else start(any(lines.back));
  });
  addEventListener("pagehide", stop);
  addEventListener("pageshow", (e) => e.persisted && start(any(lines.back)));
  addEventListener("online", () => start(any(lines.back)));
  for (const e of ["scroll", "pointerdown", "pointermove", "keydown", "touchmove", "wheel"])
    addEventListener(e, () => { lastMove = Date.now(); if (!running && navigator.onLine) start(any(lines.back)); },
      { passive: true, capture: true });

  setInterval(() => {
    if (running) {
      const now = Date.now();
      if (now - lastMove > IDLE) { stop(); speak(any(lines.idle)); }
      else if (now - sent >= BEAT) beat();
      if (now - stretch > 25 * 60000) { stretch = now; speak(any(lines.break)); }
    }
    draw();
  }, 1000);

  window.studyPage = (p, n) => { if (p !== page) look(); page = p; pages = n; };
  window.korongoSays = speak;
  draw();
  start(any(lines.start));
})();
