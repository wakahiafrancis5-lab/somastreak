/*
 * Posts many files, one request each, so a bad connection only costs you one file and can be retried.
 * Big photos are shrunk here first: less data to send, less storage used, and no GPS tags left inside.
 */
(() => {
  const $ = (id) => document.getElementById(id);
  const form = $("up"), list = $("files"), join = $("join"), err = $("uperr"), go = $("go");
  const input = form.querySelector("[type=file]");
  const code = $("id_code"), title = $("id_course_title");
  const known = Object.fromEntries(JSON.parse($("known").textContent).map((c) => [c.code, c.title]));
  const MAXMB = +form.dataset.mb, MAX = +form.dataset.max;
  const items = [];
  let busy = false;

  input.required = false;
  const tidy = (s) => s.toUpperCase().trim().replace(/^([A-Z]+)[\s\-_./:]*(\d+[A-Z]?):?$/, "$1 $2");
  function fail(msg) { err.textContent = msg || ""; err.hidden = !msg; }

  // Typing a code we know fills in the title.
  let auto = title.value;
  function shelf() {
    const c = tidy(code.value), t = known[c], w = $("where");
    if (t) { title.value = auto = t; w.textContent = `📚 Goes to the ${c} ${t} shelf`; }
    else {
      if (title.value === auto) title.value = auto = "";
      w.textContent = "✨ New course. You're opening its shelf.";
    }
    title.readOnly = !!t;
    w.hidden = !/^[A-Z]{2,8} \d{1,5}[A-Z]?$/.test(c);
  }
  code.addEventListener("input", shelf);
  code.addEventListener("change", () => { code.value = tidy(code.value); shelf(); });
  if (code.value) shelf();

  const isPhoto = (f) => f.type.startsWith("image/") || /\.(jpe?g|png|webp|heic)$/i.test(f.name);
  function guess(n) {
    if (/past|paper|exam|main|supp/i.test(n)) return "paper";
    if (/\bcat\b|assign|quiz|test/i.test(n)) return "cat";
    if (/slide|ppt|lecture/i.test(n)) return "slides";
    if (/book|edition/i.test(n)) return "book";
    return "notes";
  }
  function add(file) {
    if (items.some((i) => i.file.name === file.name && i.file.size === file.size)) return;
    if (items.length >= MAX) return fail(`${MAX} files at a time. Post these, then do the rest.`);
    const photo = isPhoto(file);
    const office = /\.(pptx?|ppsx|docx?|odp|odt)$/i.test(file.name);
    if (!photo && !office && !/\.pdf$/i.test(file.name) && file.type !== "application/pdf")
      return fail(`${file.name} is not a PDF, PowerPoint, Word file or photo.`);
    if (!photo && file.size > MAXMB * 1048576) return fail(`${file.name} is over ${MAXMB} MB. Compress it or split it.`);
    const el = document.createElement("div");
    el.className = "file";
    const name = document.createElement("input");
    name.maxLength = 140;
    name.value = file.name.replace(/\.[^.]+$/, "").replace(/[_]+/g, " ").trim();
    name.setAttribute("aria-label", "Title for " + file.name);
    const kind = document.createElement("select");
    kind.setAttribute("aria-label", "Type");
    kind.append($("kinds").content.cloneNode(true));
    kind.value = guess(name.value);
    if (kind.value === "notes" && /\.(ppt|pptx|ppsx|odp)$/i.test(file.name)) kind.value = "slides";
    const x = document.createElement("button");
    x.type = "button"; x.className = "ico"; x.textContent = "✕"; x.setAttribute("aria-label", "Remove " + file.name);
    const note = document.createElement("span");
    note.className = "note small mute";
    note.textContent = `${photo ? "Photo" : office ? "Will become a PDF" : "PDF"}, ${(file.size / 1048576).toFixed(1)} MB`;
    el.append(name, kind, x, note);
    list.append(el);
    const it = { file, photo, office, el, name, kind, note, x, done: false };
    x.onclick = () => { items.splice(items.indexOf(it), 1); el.remove(); refresh(); };
    items.push(it);
  }
  function refresh() {
    const left = items.filter((i) => !i.done);
    const photos = left.filter((i) => i.photo);
    $("joinbox").hidden = photos.length < 2;
    $("joinmark").textContent = join.checked ? "✅" : "⬜";
    photos.forEach((p, n) => {
      const page = join.checked && photos.length > 1 && n > 0;
      p.name.hidden = p.kind.hidden = page;
      p.note.textContent = page ? `Page ${n + 1}: ${p.file.name}` : `Photo, ${(p.file.size / 1048576).toFixed(1)} MB`;
    });
    const n = left.length;
    go.textContent = n ? `Post ${n} file${n > 1 ? "s" : ""}` : "Post";
  }
  input.addEventListener("change", () => {
    fail("");
    [...input.files].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).forEach(add);
    input.value = "";
    refresh();
  });
  join.addEventListener("change", refresh);
  $("rep").addEventListener("change", () => ($("repmark").textContent = $("rep").checked ? "✅" : "⬜"));

  async function shrink(file) {
    try {
      const b = await createImageBitmap(file, { imageOrientation: "from-image" });
      const k = Math.min(1, 1800 / Math.max(b.width, b.height));
      const c = document.createElement("canvas");
      c.width = Math.round(b.width * k); c.height = Math.round(b.height * k);
      const g = c.getContext("2d");
      g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height);
      g.drawImage(b, 0, 0, c.width, c.height);
      const out = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.82));
      return out ? new File([out], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" }) : file;
    } catch { return file; }
  }
  function send(group, tell) {
    return new Promise(async (ok) => {
      const f = new FormData();
      f.set("csrfmiddlewaretoken", window.csrf);
      f.set("code", code.value);
      f.set("course_title", title.value);
      const t = group[0].name.value.trim().toLowerCase();
      if (group.length > 1) f.set("join", "1");
      else if ($("rep").checked && !replaced.has(t)) f.set("replace", "1");
      for (const i of group) {
        f.append("files", i.photo ? await shrink(i.file) : i.file);
        f.append("titles", i.name.value);
        f.append("kinds", i.kind.value);
      }
      const r = new XMLHttpRequest();
      r.open("POST", form.action || location.href);
      r.setRequestHeader("Accept", "application/json");
      r.upload.onprogress = (e) => e.lengthComputable && tell(e.loaded / e.total);
      r.onerror = () => ok({ error: "No connection. Tap Post to try this one again." });
      r.onload = () => {
        try { ok(JSON.parse(r.responseText)); }
        catch { ok({ error: r.status === 413 ? "Too big for the server." : "Something went wrong. Tap Post to try again." }); }
      };
      r.send(f);
    });
  }

  const replaced = new Set(); // two files with one title in the same post must not replace each other
  const added = [], skipped = [], updated = [];
  let where;
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    fail("");
    const left = items.filter((i) => !i.done);
    if (!left.length) return fail("Choose at least one file.");
    if (!title.value.trim()) { title.focus(); return fail("Add the course title too."); }
    const photos = left.filter((i) => i.photo);
    const together = join.checked && photos.length > 1;
    const groups = left.filter((i) => !(together && i.photo)).map((i) => [i]);
    if (together) groups.push(photos);
    busy = go.disabled = true;
    let bad = 0;
    for (const [n, g] of groups.entries()) {
      go.textContent = `Posting ${n + 1} of ${groups.length}…`;
      const bar = document.createElement("div");
      bar.className = "bar"; bar.innerHTML = "<i style='width:0'></i>";
      g[0].el.append(bar);
      g.forEach((i) => { i.x.hidden = true; i.el.classList.remove("bad"); });
      const d = await send(g, (p) => {
        bar.firstChild.style.width = p * 100 + "%";
        if (p >= 1 && g[0].office) { g[0].note.textContent = "Turning it into a PDF. Big slides take a minute…"; go.textContent = `Converting ${n + 1} of ${groups.length}…`; }
      });
      bar.remove();
      for (const i of g) {
        i.done = !d.error; i.x.hidden = i.done;
        i.el.classList.add(d.error ? "bad" : "ok");
      }
      g[0].note.textContent = d.error || (d.added.length ? "Posted ✅" : d.updated.length ? "Refreshed with a clearer copy ✅" : "Already on the shelf, skipped");
      if (d.error) bad++;
      else { g.forEach((i) => replaced.add(i.name.value.trim().toLowerCase())); added.push(...d.added); skipped.push(...d.skipped); updated.push(...d.updated); where = d; }
    }
    busy = go.disabled = false;
    if (bad) { refresh(); return fail(`${bad} didn't go through. The rest are posted. Fix or remove the red ones, then tap Post again.`); }
    form.hidden = true;
    const box = $("result");
    box.hidden = false;
    box.querySelector("h1").textContent = added.length ? `${added.length} posted to ${where.shelf}` : updated.length ? `${updated.length} refreshed in ${where.shelf}` : "We already had those";
    box.querySelector("p").textContent = added.length ? where.say : updated.length ? "Same notes, clearer copy. Everyone keeps their place." : "Someone beat you to it. Got anything else?";
    if (skipped.length && added.length) {
      const ul = box.querySelector("ul");
      ul.hidden = false;
      ul.append(...skipped.map((s) => Object.assign(document.createElement("li"), { textContent: `${s}: already there, skipped` })));
    }
    $("shelf").href = where.url;
    $("shelf").focus();
  });
  addEventListener("beforeunload", (e) => busy && e.preventDefault());
})();
