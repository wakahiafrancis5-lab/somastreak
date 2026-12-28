(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];

  window.csrf = document.body.dataset.csrf;

  // Pop-ups: goals, quests, badges and levels, one at a time.
  const party = $("dialog.party");
  const queue = [];
  const calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
  function confetti() {
    if (calm) return;
    const box = document.createElement("div");
    box.className = "confetti";
    const colors = ["#ffc21a", "#ff6b5e", "#2fb573", "#3d8bff", "#ff8fc7"];
    for (let i = 0; i < 70; i++) {
      const p = document.createElement("i");
      p.style.cssText = `left:${Math.random() * 100}%;background:${colors[i % 5]};--x:${Math.random() * 160 - 80}px;` +
        `animation-duration:${1.6 + Math.random() * 1.8}s;animation-delay:${Math.random() * 0.5}s`;
      box.append(p);
    }
    party.append(box); // inside the dialog so it draws above the backdrop
    setTimeout(() => box.remove(), 4200);
  }
  function next() {
    if (party.open || !queue.length) return;
    const e = queue.shift();
    $("#party-t").textContent = e.title;
    $("#party-p").textContent = e.text;
    party.showModal();
    if (e.type !== "quest") confetti();
  }
  function toast(text, cls = "") {
    const t = document.createElement("div");
    t.className = "toast " + cls;
    t.textContent = text;
    $(".toasts").append(t);
    setTimeout(() => t.remove(), 4500);
  }
  $("button", party).onclick = () => party.close();
  party.addEventListener("close", () => setTimeout(next, 150));
  window.celebrate = (events) => {
    for (const e of events || []) e.type === "quest" ? toast(`✅ ${e.title}: ${e.text}`) : queue.push(e);
    next();
  };
  window.toast = toast;
  window.celebrate(JSON.parse($("#events").textContent) || []);
  $$(".toasts .toast").forEach((t, i) => setTimeout(() => t.remove(), 4800 + i * 1200));

  document.addEventListener("click", async (ev) => {
    if (ev.target.closest("[data-theme-toggle]")) {
      const r = document.documentElement;
      r.dataset.theme = r.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.theme = r.dataset.theme; } catch {}
    }
    const c = ev.target.closest("[data-copy]");
    if (c) {
      try { await navigator.clipboard.writeText(c.dataset.copy); toast("Link copied. Go recruit."); }
      catch { prompt("Copy this link:", c.dataset.copy); }
    }
  });
  document.addEventListener("submit", (ev) => {
    const f = ev.target;
    if (f.dataset.confirm && !confirm(f.dataset.confirm)) return ev.preventDefault();
    if ("once" in f.dataset) {
      const b = $("button", f);
      setTimeout(() => { b.disabled = true; b.textContent = f.dataset.once || "One moment…"; });
    }
  });
  $$("[data-end]").forEach((e) => (e.scrollLeft = e.scrollWidth));

  // Tell the room you're here, but only while the app is really on screen.
  const ping = document.body.dataset.ping;
  if (ping) {
    const here = () => document.hidden || fetch(ping).catch(() => {});
    setInterval(here, 60000);
    document.addEventListener("visibilitychange", here);
  }

  // Live lists refresh themselves while you look at them.
  $$("[data-refresh]").forEach((el) => {
    setInterval(async () => {
      if (document.hidden || el.contains(document.activeElement) || $("details[open]", el)) return;
      try {
        const r = await fetch(location.href, { headers: { "X-Refresh": "1" } });
        if (!r.ok) return;
        const fresh = new DOMParser().parseFromString(await r.text(), "text/html").getElementById(el.id);
        if (fresh) el.innerHTML = fresh.innerHTML;
      } catch {}
    }, el.dataset.refresh * 1000);
  });
})();
