// Checkpoints and the AI helper inside the reader.
(() => {
  const $ = (id) => document.getElementById(id);
  const box = $("check"), body = $("checkbody"), askBox = $("ask");
  const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  async function post(url, data = {}) {
    const f = new FormData();
    f.set("csrfmiddlewaretoken", window.csrf);
    for (const k in data) f.set(k, data[k]);
    const r = await fetch(url, { method: "POST", body: f });
    if (!r.ok) throw r.status;
    return r.json();
  }

  // ---------- checkpoints ----------
  let block = null, midway = false, asked = false;
  const cooking = new Set(), offered = new Set();
  const url = (n, end = "") => `${box.dataset.base}${n}/${end}`;
  function chip(n, icon) {
    const c = document.querySelector(`[data-check="${n}"]`);
    if (c) c.textContent = c.textContent.replace(/^\S+/, icon);
  }
  function buttons(...list) {
    const row = make("div", "stack tight");
    for (const [text, cls, fn] of list) { const b = make("button", `btn wide ${cls}`, text); b.type = "button"; b.onclick = fn; row.append(b); }
    return row;
  }
  function heading(text) { const h = make("h2", "", text); h.id = "check-t"; return h; }

  async function openCheck(n, again) {
    if (box.open || askBox?.open) return;
    block = n; midway = asked = false;
    body.replaceChildren(heading(again ? "Digging up the old ones…" : "Finding questions you haven't had…"), make("p", "mute", "If I have to write new ones, it can take half a minute."),
      buttons(["Close", "ghost", () => box.close()]));
    box.showModal();
    let d;
    try {
      for (let i = 0; i < 20; i++) {
        d = await post(url(n), again ? { again: 1 } : {});
        if (d.state !== "cooking" || !box.open || block !== n) break;
        await wait(4000);
      }
    } catch { d = { state: "none" }; }
    if (!box.open || block !== n) return;
    if (d.state !== "ready" && d.had) { // nothing new, and never a repeat unless they ask for one
      body.replaceChildren(heading(`You've finished all ${d.had} questions here`),
        make("p", "mute", d.state === "limit" ? "You've used up today's new questions. I'll write more tomorrow." : "I have no new ones for these pages right now. Try again in a few minutes."),
        buttons(["Keep reading", "", () => box.close()], ["Go over old ones", "ghost", () => { box.close(); openCheck(n, true); }]));
      return;
    }
    if (d.state !== "ready") {
      body.replaceChildren(heading("No questions for these pages yet"), make("p", "mute", "Either they're too simple to ask about, or my brain is resting. Try again later."),
        buttons(["Keep reading", "", () => box.close()]));
      return;
    }
    asked = true;
    body.replaceChildren(make("p", "small mute", `Checkpoint, pages ${d.a} to ${d.b}`), heading(d.intro),
      buttons([`Bring it on (${d.questions.length})`, "", () => question(d, 0)], ["Not now", "ghost", run]));
  }
  function question(d, i) {
    midway = true;
    const q = d.questions[i], h = heading(""), list = make("div"), fb = make("div", "stack tight");
    window.rich(h, q.text, true);
    fb.hidden = true; fb.setAttribute("aria-live", "polite");
    for (const [k, v] of q.options) {
      const b = make("button", "choice");
      b.type = "button"; b.dataset.k = k;
      window.rich(b, v, true);
      b.onclick = async () => {
        const all = [...list.children];
        all.forEach((x) => (x.disabled = true));
        let a;
        try { a = await post(box.dataset.answer.replace("/0/", `/${q.id}/`), { pick: k, checkpoint: d.id }); }
        catch { all.forEach((x) => (x.disabled = false)); return window.toast("Couldn't check that. Try again.", "error"); }
        if (!a.ok) b.classList.add("wrong");
        all.find((x) => x.dataset.k === a.correct).classList.add("right");
        const why = make("p"), flag = make("button", "link", "This question is wrong");
        window.rich(why, a.why, true);
        flag.type = "button"; flag.dataset.flag = box.dataset.flag.replace("/0/", `/${q.id}/`);
        flag.onclick = () => window.flagQuestion(flag);
        const more = i + 1 < d.questions.length;
        if (a.result) { midway = asked = false; chip(a.result.block, a.result.passed ? "✅" : "😬"); }
        fb.replaceChildren(make("h3", "", a.ok ? "Correct." : "Not quite."), why,
          buttons([more ? "Next" : "How did I do?", "green", () => (more ? question(d, i + 1) : a.result ? result(a) : box.close())]), flag);
        fb.hidden = false;
        fb.querySelector("button").focus();
      };
      list.append(b);
    }
    const quit = make("button", "link", "Run away"); quit.type = "button"; quit.onclick = run;
    body.replaceChildren(make("p", "small mute", `Question ${i + 1} of ${d.questions.length}${q.ai ? ", written by AI" : ""}`), h, list, fb, quit);
    box.scrollTop = 0;
  }
  function result(a) {
    const r = a.result;
    body.replaceChildren(make("p", "disp", `${r.score}/${r.total}`), heading(r.text),
      r.passed ? buttons(["Keep reading", "green", () => box.close()], ["Give me different ones", "ghost", () => { box.close(); openCheck(r.block); }])
        : buttons([`Read pages ${r.a} to ${r.b} again`, "", () => { box.close(); window.goToPage(r.a); }], ["Try other questions", "ghost", () => { box.close(); openCheck(r.block); }]));
    body.firstChild.style.fontSize = "3rem";
    window.celebrate(a.events);
  }
  async function run() {
    const n = block;
    midway = asked = false;
    box.close();
    chip(n, "🏃");
    try { window.korongoSays((await post(url(n, "run/"))).text); } catch {}
  }
  box?.addEventListener("cancel", (e) => { if (asked || midway) { e.preventDefault(); run(); } });

  window.onBeat = (d) => {
    if (d.read != null) $("readcount").textContent = d.read;
    if (d.cook != null && !cooking.has(d.cook)) { cooking.add(d.cook); post(url(d.cook, "cook/")).catch(() => {}); }
    if (d.due != null && !offered.has(d.due) && !document.querySelector("dialog[open]")) { offered.add(d.due); openCheck(d.due); }
  };
  // The block that holds the page on screen. Must match blocks() in study/pages.py.
  const EVERY = +document.getElementById("study").dataset.every;
  const blockCount = (total) => Math.max(1, Math.floor(total / EVERY) + (total % EVERY > 2 ? 1 : 0));
  addEventListener("pagesready", () => {
    const total = document.querySelectorAll(".page").length;
    $("pagecount").textContent = total;
    if (!$("checks") || !total) return;
    const met = JSON.parse($("checkstate").textContent), count = blockCount(total);
    for (let n = 0; n < count; n++) {
      const b = make("button", "btn ghost sm", `${met[n] ? "✅" : n in met ? "🏃" : "🎯"} ${n * EVERY + 1}–${n === count - 1 ? total : (n + 1) * EVERY}`);
      b.type = "button"; b.dataset.check = n; b.onclick = () => openCheck(n);
      $("checks").append(b);
    }
  });
  $("quizme")?.addEventListener("click", () => {
    const count = blockCount(document.querySelectorAll(".page").length);
    openCheck(Math.min(count - 1, Math.floor((window.currentPage() - 1) / EVERY)));
  });

  // ---------- ask Korongo ----------
  if (!askBox) return;
  const chat = $("chat"), form = $("askform"), left = $("asksleft");
  let loaded = false, busy = false;
  function bubble(cls, text, plain) {
    const b = make("div", `msg ${cls}`);
    plain ? (b.textContent = text) : window.rich(b, text);
    chat.append(b);
    b.scrollIntoView({ block: cls === "me" ? "end" : "start" });
    return b;
  }
  async function ask(q) {
    if (busy || !q.trim()) return;
    busy = true;
    $("chips").hidden = true;
    bubble("me", q, true);
    const b = bubble("him", "Thinking… with one eye closed.", true);
    try {
      const d = await post(askBox.dataset.url, { q, page: window.currentPage() });
      d.answer ? window.rich(b, d.answer) : (b.textContent = d.error);
      left.textContent = d.left;
    } catch { b.textContent = "I couldn't hear you. Check your internet and ask again."; form.q.value = q; }
    b.scrollIntoView({ block: "start" });
    busy = false;
  }
  $("askopen").onclick = async () => {
    askBox.showModal();
    if (loaded) return;
    loaded = true;
    try { const d = await (await fetch(askBox.dataset.url)).json(); d.log.forEach((x) => { bubble("me", x.q, true); bubble("him", x.a); }); } catch { loaded = false; }
  };
  askBox.querySelector("[data-close]").onclick = () => askBox.close();
  form.onsubmit = (e) => { e.preventDefault(); if (busy) return; const q = form.q.value; form.q.value = ""; ask(q); };
  $("chips").querySelectorAll("button").forEach((b) => (b.onclick = () => ask(b.textContent)));
})();
