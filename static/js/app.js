(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];

  window.csrf = document.body.dataset.csrf;

  // Pop-ups: goals, quests, badges and levels, one at a time.
  const party = $("dialog.party:not(#notice)");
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
    if (party.open || $("#notice[open]") || !queue.length) return;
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

  // Online means the app is on this screen right now. Say so while it is, and say goodbye the moment it isn't.
  const ping = document.body.dataset.ping;
  if (ping) {
    const tab = Math.random().toString(36).slice(2, 14);
    const note = (away) => {
      const f = new FormData();
      f.set("csrfmiddlewaretoken", window.csrf);
      f.set("tab", tab);
      if (away) f.set("away", "1");
      navigator.sendBeacon(ping, f); // still gets through while the page is closing
    };
    const check = () => note(document.hidden);
    if (!document.hidden) note();
    setInterval(() => document.hidden || note(), 20000);
    document.addEventListener("visibilitychange", check);
    addEventListener("pagehide", () => note(true));
    addEventListener("pageshow", (e) => e.persisted && check());
    addEventListener("online", check);
  }

  // Lists marked data-refresh update in place when the server says something changed (see live.js).
  let busy = false, again = false;
  window.refreshLists = async () => {
    const all = $$("[data-refresh]");
    if (!all.length || document.hidden) return;
    if (busy) { again = true; return; }
    busy = true;
    try {
      const r = await fetch(location.href, { headers: { "X-Refresh": "1" } });
      if (r.ok && !r.redirected) {
        const doc = new DOMParser().parseFromString(await r.text(), "text/html");
        for (const el of all) {
          const fresh = doc.getElementById(el.id);
          const inUse = (el.contains(document.activeElement) && document.activeElement.matches("input,select,button")) || $("details[open]", el);
          if (fresh && !inUse && fresh.innerHTML !== el.innerHTML) el.innerHTML = fresh.innerHTML;
        }
      }
    } catch {}
    setTimeout(() => { busy = false; if (again) { again = false; window.refreshLists(); } }, 700);
  };
  setInterval(() => window.refreshLists(), 30000); // safety net, for a phone that died or a lost connection
})();
