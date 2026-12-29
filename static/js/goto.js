// "Go to": guesses the page you need, takes you there, and keeps a one-tap way back to where you were.
(() => {
  const $ = (id) => document.getElementById(id);
  const box = $("goto"), list = $("gotolist"), form = $("gotoform"), recent = $("gotorecent");
  const me = { mid: +box.dataset.mid, title: box.dataset.title };
  const url = (mid) => box.dataset.read.replace("/0/", `/${mid}/`);
  const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const mem = (k, v) => { try { if (v === undefined) return JSON.parse(sessionStorage[k] || "null"); v === null ? sessionStorage.removeItem(k) : (sessionStorage[k] = JSON.stringify(v)); } catch { return null; } };
  const total = () => document.querySelectorAll(".page").length;
  let page = 1, turn = 0, shift = 0, guesses = [];

  // ---------- moving ----------
  function here() { return { ...me, at: Date.now(), place: window.readerPlace() }; }
  function travel(to) { // to = {mid, title, place}
    const from = here();
    box.close();
    if (to.mid && to.mid !== me.mid) {
      mem("trail", from);
      mem("landing", { mid: to.mid, place: to.place });
      location.href = url(to.mid);
      return;
    }
    if (to.place.page === from.place.page && to.place.f == null) return;
    mem("trail", from);
    window.goToPlace(to.place);
    const old = (mem("recent" + me.mid) || []).filter((n) => n !== to.place.page);
    mem("recent" + me.mid, [to.place.page, ...old].slice(0, 5));
    trail();
  }
  // Tap it to flip between the two places: problem, table, problem, table.
  function trail() {
    const t = mem("trail"), ok = t && Date.now() - t.at < 3 * 3600e3 && !(t.mid === me.mid && t.place.page > total());
    $("trail").hidden = !ok;
    if (ok) $("trailgo").textContent = `↩ Page ${t.place.page}${t.mid === me.mid ? "" : ` of ${t.title}`}`;
  }
  $("trailgo").onclick = () => { const t = mem("trail"); if (t) travel(t); };
  $("trailx").onclick = () => { mem("trail", null); trail(); };
  addEventListener("pagesready", () => setTimeout(() => {
    const l = mem("landing");
    if (l && l.mid === me.mid) { mem("landing", null); window.goToPlace(l.place); }
    trail();
  }));

  // ---------- suggestions ----------
  function jump(h) {
    const b = make("button", "jump");
    b.type = "button";
    b.append(make("i", "", h.page), make("b", "", h.label));
    const why = [h.doc ? `In ${h.doc}` : "", h.why].filter(Boolean).join(". ");
    if (why) b.append(make("span", "", why));
    b.onclick = () => travel({ mid: h.mid, title: h.doc, place: { page: h.page, z: 1 } });
    return b;
  }
  const same = (a, b) => a.page === b.page && (a.mid || null) === (b.mid || null);
  function show(hints, note) {
    list.replaceChildren(...hints.map(jump));
    if (note) list.append(make("p", "small mute", note));
  }
  async function get(params) {
    const r = await fetch(`${box.dataset.url}?${new URLSearchParams(params)}`);
    if (!r.ok || r.redirected) throw r.status;
    return r.json();
  }
  async function suggest() {
    const mine = ++turn, on = () => mine === turn && box.open;
    guesses = [];
    show([], "Working out where you're headed…");
    try {
      let d = await get({ page });
      for (let i = 0; d.state === "building" && i < 40 && on(); i++) {
        if (i === 1) show([], "First time anyone uses this here, so I'm listing what's on every page. You can type a page number meanwhile.");
        await new Promise((r) => setTimeout(r, 2000));
        d = await get({ page });
      }
      if (!on()) return;
      if (d.state !== "ready") return show([], "I can't read what's on these pages, so no guesses. Type a page number.");
      shift = d.shift; guesses = d.hints;
      if (!d.ask) return show(guesses, guesses.length ? "" : "No idea where you're off to. Type a page number or a few words.");
      show(guesses, "Korongo is thinking of more…");
      const f = new FormData();
      f.set("csrfmiddlewaretoken", window.csrf); f.set("page", page);
      const r = await fetch(box.dataset.url, { method: "POST", body: f });
      const more = r.ok ? (await r.json()).hints : [];
      if (!on() && mine !== turn) return;
      const sure = guesses.filter((h) => h.exact).map((h) => more.find((x) => x.why && same(x, h)) || h), rest = guesses.filter((h) => !h.exact);
      const all = [];
      for (const h of [...sure, ...more, ...rest]) if (!all.some((x) => same(x, h))) all.push(h);
      guesses = all.slice(0, 6);
      if (!form.q.value.trim()) show(guesses, guesses.length ? "" : "No good guess for this page. Type a page number or a few words.");
    } catch { if (on()) show([], "No connection, so no guesses. A page number still works."); }
  }
  function open() {
    if (document.querySelector("dialog[open]") || !total()) return;
    page = window.currentPage();
    form.q.value = "";
    const seen = (mem("recent" + me.mid) || []).filter((n) => n !== page);
    recent.replaceChildren(...seen.map((n) => { const b = make("button", "btn ghost sm", `Page ${n}`); b.type = "button"; b.onclick = () => travel({ mid: me.mid, place: { page: n, z: 1 } }); return b; }));
    if (seen.length) recent.prepend(make("span", "small mute", "Recent:"));
    box.showModal();
    $("goto-t").focus?.();
    suggest();
  }
  $("gotoopen").onclick = $("pageno").onclick = open;
  box.querySelector("[data-close]").onclick = () => box.close();
  box.addEventListener("click", (e) => e.target === box && box.close());

  // ---------- typing ----------
  let wait, top = null;
  const numbered = (n) => {
    const out = [];
    if (n >= 1 && n <= total()) out.push({ page: n, label: `Page ${n}`, why: "" });
    if (shift && n + shift >= 1 && n + shift <= total()) out.push({ page: n + shift, label: `The page printed as ${n}`, why: `Page ${n + shift} in this reader` });
    return out;
  };
  form.q.addEventListener("input", () => {
    clearTimeout(wait);
    const q = form.q.value.trim(), mine = ++turn;
    top = null;
    if (!q) return guesses.length ? show(guesses) : suggest();
    if (/^\d+$/.test(q)) {
      const hits = numbered(+q);
      top = hits[0];
      return show(hits, hits.length ? "" : `This document has ${total()} pages.`);
    }
    wait = setTimeout(async () => {
      try {
        const d = await get({ page, q });
        if (mine !== turn) return;
        const hits = d.hints || [];
        top = hits[0];
        show(hits, hits.length ? "" : d.state === "building" ? "Still listing the pages. Try again in a moment." : "Nothing found with those words.");
      } catch { if (mine === turn) show([], "No connection. A page number still works."); }
    }, 220);
  });
  form.onsubmit = (e) => {
    e.preventDefault();
    if (top) travel({ mid: top.mid, title: top.doc, place: { page: top.page, z: 1 } });
  };
})();
