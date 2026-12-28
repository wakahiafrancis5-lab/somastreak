// The live line to the server: nudges, challenges and "something changed" arrive here the moment they happen.
(() => {
  const box = document.getElementById("notes");
  const post = (url, data = {}, beacon) => {
    const f = new FormData();
    f.set("csrfmiddlewaretoken", window.csrf);
    for (const k in data) f.set(k, data[k]);
    return beacon ? navigator.sendBeacon(url, f) : fetch(url, { method: "POST", body: f });
  };

  // ---------- messages on screen ----------
  const waiting = [], shown = new Set();
  function show() {
    if (document.hidden) return; // kept until they look
    while (waiting.length) {
      const n = waiting.shift();
      const card = document.createElement("div"), a = document.createElement("a"), x = document.createElement("button");
      card.className = "note";
      a.href = n.url && n.url.startsWith("/") && !n.url.startsWith("//") ? n.url : "/home/";
      a.append(Object.assign(document.createElement("b"), { textContent: n.title }), Object.assign(document.createElement("span"), { textContent: n.body }));
      x.type = "button"; x.textContent = "✕"; x.setAttribute("aria-label", "Dismiss");
      const gone = () => { card.remove(); if (!box.children.length) box.hidePopover?.(); };
      x.onclick = gone;
      card.append(a, x);
      box.append(card);
      try { box.hidePopover(); } catch {}
      try { box.showPopover(); } catch {} // draws above open quizzes too
      setTimeout(gone, 12000);
      try { navigator.vibrate?.([70, 50, 70]); } catch {}
      if (n.nudge) post(`/nudges/${n.nudge}/seen/`).catch(() => {});
    }
  }
  function news(n) {
    if (n.t === "refresh") return window.refreshLists();
    if (n.t !== "note") return;
    if (n.nudge) { if (shown.has(n.nudge)) return; shown.add(n.nudge); }
    waiting.push(n);
    show();
  }

  // ---------- the socket ----------
  let ws, tries = 0, timer;
  function connect() {
    clearTimeout(timer);
    if (ws && ws.readyState < 2) return;
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/`);
    const mine = ws;
    ws.onopen = () => { if (tries) window.refreshLists(); tries = 0; };
    ws.onmessage = (e) => { try { news(JSON.parse(e.data)); } catch {} };
    ws.onclose = () => {
      if (mine !== ws) return;
      timer = setTimeout(connect, Math.min(30000, 1000 * 2 ** tries++) * (0.7 + Math.random() * 0.6));
    };
  }
  connect();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { tries = Math.max(tries, 1); connect(); show(); window.refreshLists(); } });
  addEventListener("online", connect);
  addEventListener("pageshow", (e) => e.persisted && connect());

  // ---------- phone notifications ----------
  const cards = [...document.querySelectorAll("[data-push]")];
  const can = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const iphone = /iPhone|iPad/.test(navigator.userAgent) && !navigator.standalone;
  const store = (k, v) => { try { return v === undefined ? localStorage[k] : (localStorage[k] = v); } catch {} };
  const bytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (s.length % 4)) % 4)), (c) => c.charCodeAt(0));

  async function subscribe() {
    const reg = await navigator.serviceWorker.register("/sw.js");
    await navigator.serviceWorker.ready;
    const { key } = await (await fetch("/push/key/")).json();
    let sub = await reg.pushManager.getSubscription();
    if (sub?.options?.applicationServerKey) {
      const have = new Uint8Array(sub.options.applicationServerKey), want = bytes(key);
      if (have.length !== want.length || have.some((b, i) => b !== want[i])) { await sub.unsubscribe(); sub = null; }
    }
    sub ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
    const r = await post("/push/on/", { device: JSON.stringify(sub) });
    if (!r.ok) throw r.status;
  }
  function draw() {
    for (const c of cards) {
      const text = c.querySelector("[data-push-text]"), btn = c.querySelector("[data-push-btn]"), offer = c.dataset.push === "offer";
      const state = can ? Notification.permission : "none";
      c.hidden = offer ? state === "granted" || state === "denied" || (!can && !iphone) || store("pushNo") === "1" : false;
      btn.hidden = state !== "default";
      btn.textContent = "Turn on";
      text.textContent = state === "granted" ? "On. Nudges, challenges and bets reach this phone even when the app is closed."
        : state === "denied" ? "Blocked in your browser. Allow notifications for this site in the browser's settings, then come back."
        : can ? "Get nudges and challenges on this phone even when the app is closed."
        : iphone ? "On iPhone, first tap Share, then Add to Home Screen, and open the app from there. Then turn notifications on here."
        : "This browser can't show notifications. Try Chrome.";
    }
  }
  for (const c of cards) {
    c.querySelector("[data-push-btn]").onclick = async (e) => {
      e.target.disabled = true;
      try {
        if ((await Notification.requestPermission()) === "granted") { await subscribe(); window.toast("Notifications are on. No more excuses."); }
      } catch (err) { console.warn(err); window.toast("Couldn't turn them on. Try again.", "error"); }
      e.target.disabled = false;
      draw();
    };
    const no = c.querySelector("[data-push-no]");
    if (no) no.onclick = () => { store("pushNo", "1"); c.hidden = true; };
  }
  draw();
  if (can && Notification.permission === "granted") {
    let fresh; // once per visit is enough
    try { fresh = !sessionStorage.push; sessionStorage.push = "1"; } catch { fresh = true; }
    if (fresh) subscribe().catch((e) => console.warn(e));
  }
  // Logging out on a shared phone stops this student's notifications there.
  document.querySelectorAll("[data-logout]").forEach((f) => f.addEventListener("submit", async (e) => {
    if (!can || f.dataset.sent) return;
    e.preventDefault();
    f.dataset.sent = "1";
    try {
      sessionStorage.removeItem("push");
      const sub = await Promise.race([navigator.serviceWorker.getRegistration().then((r) => r?.pushManager.getSubscription()), new Promise((r) => setTimeout(r, 1500))]);
      if (sub) await post("/push/off/", { endpoint: sub.endpoint });
    } catch {}
    f.submit();
  }));
})();
