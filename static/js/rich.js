// Shows text with formulas ($...$), **bold** and lists. Everything else is escaped, so nothing in it can run.
(() => {
  const esc = (s) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const MATH = /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)/g;
  window.rich = (el, text, inline) => {
    const kept = [];
    let s = String(text || "").replace(/[\uE000\uE001]/g, "").replace(MATH, (all, a, b, c, d) => {
      const wide = a ?? b;
      try { kept.push(katex.renderToString((wide ?? c ?? d).trim(), { displayMode: wide != null && !inline, throwOnError: false, trust: false, maxSize: 20, maxExpand: 200 })); }
      catch { kept.push(esc(all)); }
      return `\uE000${kept.length - 1}\uE001`;
    });
    s = esc(s).replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>").replace(/`([^`\n]+)`/g, "<code>$1</code>");
    if (!inline) {
      const out = [];
      let list = "";
      for (const line of s.split("\n")) {
        const m = line.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.*)/);
        const want = m ? (m[1] ? "ul" : "ol") : "";
        if (want !== list && (want || line.trim())) { if (list) out.push(`</${list}>`); if (want) out.push(want === "ol" ? `<ol start="${m[2]}">` : "<ul>"); list = want; }
        if (m) out.push(`<li>${m[3]}</li>`);
        else if (line.trim()) out.push(`<p>${line.replace(/^#+\s*/, "")}</p>`);
      }
      if (list) out.push(`</${list}>`);
      s = out.join("");
    }
    el.innerHTML = s.replace(/\uE000(\d+)\uE001/g, (_, i) => kept[i]);
  };
  window.flagQuestion = async (btn) => {
    btn.disabled = true;
    const f = new FormData();
    f.set("csrfmiddlewaretoken", window.csrf);
    try { await fetch(btn.dataset.flag, { method: "POST", body: f }); btn.textContent = "Noted. If someone else agrees, it's gone."; }
    catch { btn.disabled = false; }
  };
})();
