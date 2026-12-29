/*
 * Shows PDFs and photos as one long scroll.
 * Every page is drawn again at the size it's shown, so zooming stays sharp, and carries an invisible layer of
 * real text on top, so words can be selected and copied. Pages far from the screen are dropped to save memory.
 */
const me = document.getElementById("reader").dataset;
const box = document.getElementById("pages");
const loading = document.getElementById("loading");
const label = document.getElementById("pageno");
const pages = [];
const MIN = 0.5, MAX = 6;
const BASE_PIXELS = matchMedia("(pointer:coarse)").matches ? 4e6 : 8e6; // biggest whole-page drawing; beyond it only the part on screen is drawn fully sharp
let lib, zoom = 1, current = 1, pinching = false;

const width = () => Math.min(box.clientWidth - 20, 860) * zoom;
const sharp = () => Math.min(3, devicePixelRatio || 1) * Math.max(1, window.visualViewport?.scale || 1);
const layout = () => box.style.setProperty("--w", width() + "px");
const make = (cls, tag = "canvas") => Object.assign(document.createElement(tag), { className: cls });
const stopped = (e) => e?.name === "RenderingCancelledException";

// ---------- drawing ----------
async function draw(p) {
  if (!p.pdf || !p.near || pinching) return;
  const want = Math.round(width() * sharp());
  if (p.want === want) return;
  p.want = want;
  p.task?.cancel();
  try {
    const page = (p.page ??= await p.pdf.getPage(p.n));
    if (p.want !== want || !p.near) return;
    const v1 = page.getViewport({ scale: 1 });
    p.v1 = v1;
    p.el.style.aspectRatio = `${v1.width} / ${v1.height}`;
    const px = Math.min(want, Math.sqrt((BASE_PIXELS * v1.width) / v1.height));
    p.limited = px < want;
    const v = page.getViewport({ scale: px / v1.width });
    const c = make("base");
    c.width = Math.floor(v.width); c.height = Math.floor(v.height);
    p.task = page.render({ canvasContext: c.getContext("2d", { alpha: false }), viewport: v });
    await p.task.promise;
    if (p.want !== want || !p.near) return;
    p.el.querySelector(".base")?.remove();
    p.el.prepend(c); // the old drawing stays until the new one is ready, so nothing flashes
    text(p);
    if (p.limited) detailSoon(); else dropDetail(p);
  } catch (e) {
    if (stopped(e)) return;
    p.want = 0;
    console.warn(e);
  }
}

// When a page is zoomed so far that one drawing would be huge, draw just the part on screen at full sharpness.
let detailT;
function detailSoon() { clearTimeout(detailT); detailT = setTimeout(() => pages.forEach((p) => p.near && p.limited && detail(p)), 130); }
function dropDetail(p) { p.detailTask?.cancel(); p.detailTask = p.area = null; p.el.querySelector(".detail")?.remove(); }
async function detail(p) {
  if (pinching || !p.page) return;
  const r = p.el.getBoundingClientRect(), k = sharp();
  const seen = { l: Math.max(0, -r.left), t: Math.max(0, -r.top), r: Math.min(r.width, innerWidth - r.left), b: Math.min(r.height, innerHeight - r.top) };
  if (seen.r <= seen.l || seen.b <= seen.t) return dropDetail(p);
  const a = p.area;
  if (a && a.w === Math.round(r.width) && a.k === k && a.l <= seen.l + 1 && a.t <= seen.t + 1 && a.r >= seen.r - 1 && a.b >= seen.b - 1) return;
  const mx = (seen.r - seen.l) * 0.2, my = (seen.b - seen.t) * 0.25;
  const area = { l: Math.max(0, seen.l - mx), t: Math.max(0, seen.t - my), r: Math.min(r.width, seen.r + mx), b: Math.min(r.height, seen.b + my), w: Math.round(r.width), k };
  p.detailTask?.cancel();
  p.area = area;
  const c = make("detail");
  c.width = Math.ceil((area.r - area.l) * k); c.height = Math.ceil((area.b - area.t) * k);
  Object.assign(c.style, { left: (100 * area.l) / r.width + "%", top: (100 * area.t) / r.height + "%", width: (100 * (area.r - area.l)) / r.width + "%", height: (100 * (area.b - area.t)) / r.height + "%" });
  try {
    p.detailTask = p.page.render({ canvasContext: c.getContext("2d", { alpha: false }), viewport: p.page.getViewport({ scale: (r.width * k) / p.v1.width }), transform: [1, 0, 0, 1, -area.l * k, -area.t * k] });
    await p.detailTask.promise;
    if (p.area !== area) return;
    p.el.querySelector(".detail")?.remove();
    p.el.querySelector(".base")?.after(c);
  } catch (e) { if (!stopped(e)) { p.area = null; console.warn(e); } }
}

// ---------- selectable text ----------
async function text(p) {
  p.el.style.setProperty("--scale-factor", p.el.clientWidth / p.v1.width);
  if (p.text) return;
  const layer = (p.text = make("textLayer", "div"));
  try {
    await new lib.TextLayer({ textContentSource: p.page.streamTextContent({ includeMarkedContent: true, disableNormalization: true }), container: layer, viewport: p.v1 }).render();
    if (p.text !== layer) return;
    layer.append(make("endOfContent", "div"));
    p.el.append(layer);
  } catch (e) { p.text = null; console.warn(e); }
}
// Keeps a selection from jumping to the whole page when the finger or mouse passes between lines.
box.addEventListener("pointerdown", (e) => e.target.closest(".textLayer")?.classList.add("selecting"));
for (const e of ["pointerup", "pointercancel"]) addEventListener(e, () => box.querySelectorAll(".selecting").forEach((x) => x.classList.remove("selecting")));

function free(p) {
  if (!p.pdf) return;
  p.task?.cancel(); p.detailTask?.cancel();
  p.el.replaceChildren();
  p.want = 0; p.text = p.area = null; p.limited = false;
  p.page?.cleanup();
}

const near = new IntersectionObserver((es) => es.forEach((e) => {
  const p = pages[e.target.dataset.i];
  p.near = e.isIntersecting;
  p.near ? draw(p) : free(p);
}), { rootMargin: "1200px 0px" });

function add(p) {
  p.el = make("page", "div");
  p.el.dataset.i = pages.length;
  p.el.style.aspectRatio = `1 / ${p.ratio}`;
  pages.push(p);
  box.append(p.el);
  near.observe(p.el);
}
function track() {
  const mid = innerHeight * 0.45;
  let i = pages.findIndex((p) => p.el.getBoundingClientRect().bottom > mid);
  if (i < 0) i = pages.length - 1;
  if (i < 0) return;
  current = i + 1;
  label.textContent = `${current}/${pages.length}`;
  window.studyPage(current, pages.length);
}

// ---------- zoom ----------
let settleT;
function settle() {
  clearTimeout(settleT);
  settleT = setTimeout(() => { if (!pinching) { pages.forEach((p) => p.near && draw(p)); detailSoon(); } }, 120);
}
/** Zoom so that whatever is under the point (x, y) stays under it. */
function zoomTo(z, x = innerWidth / 2, y = innerHeight / 2) {
  z = Math.min(MAX, Math.max(MIN, z));
  if (Math.abs(z - 1) < 0.04) z = 1;
  if (z === zoom || !pages.length) return;
  let p = pages.find((q) => q.el.getBoundingClientRect().bottom > y) || pages.at(-1);
  const a = p.el.getBoundingClientRect(), fx = (x - a.left) / a.width, fy = (y - a.top) / a.height;
  zoom = z;
  layout();
  const b = p.el.getBoundingClientRect();
  box.scrollLeft += b.left + fx * b.width - x;
  scrollBy({ top: p.el.getBoundingClientRect().top + fy * b.height - y, behavior: "instant" });
  settle();
}

let pinch = null, frame = 0;
const spread = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
box.addEventListener("touchstart", (e) => {
  if (e.touches.length !== 2) return;
  e.preventDefault();
  pinching = true;
  box.classList.add("pinching");
  pinch = { d: spread(e.touches), z: zoom, x: (e.touches[0].clientX + e.touches[1].clientX) / 2, y: (e.touches[0].clientY + e.touches[1].clientY) / 2 };
}, { passive: false });
box.addEventListener("touchmove", (e) => {
  if (!pinch || e.touches.length !== 2) return;
  if (e.cancelable) e.preventDefault();
  const x = (e.touches[0].clientX + e.touches[1].clientX) / 2, y = (e.touches[0].clientY + e.touches[1].clientY) / 2, z = (pinch.z * spread(e.touches)) / pinch.d;
  cancelAnimationFrame(frame);
  frame = requestAnimationFrame(() => {
    if (!pinch) return;
    zoomTo(z, x, y);
    box.scrollLeft -= x - pinch.x; // two fingers can also drag
    scrollBy({ top: pinch.y - y, behavior: "instant" });
    pinch.x = x; pinch.y = y;
  });
}, { passive: false });
function unpinch(e) {
  if (!pinch || e.touches.length > 1) return;
  pinch = null; pinching = false;
  box.classList.remove("pinching");
  settle();
}
box.addEventListener("touchend", unpinch);
box.addEventListener("touchcancel", unpinch);
addEventListener("gesturestart", (e) => e.preventDefault()); // Safari's own zoom would only stretch the picture

let tap = { t: 0 };
box.addEventListener("touchend", (e) => {
  const c = e.changedTouches[0], now = Date.now();
  if (e.touches.length || !getSelection().isCollapsed) return;
  if (now - tap.t < 300 && Math.hypot(c.clientX - tap.x, c.clientY - tap.y) < 30) { e.preventDefault(); zoomTo(zoom > 1.05 ? 1 : 2.2, c.clientX, c.clientY); tap = { t: 0 }; }
  else tap = { t: now, x: c.clientX, y: c.clientY };
}, { passive: false });
box.addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return; // trackpad pinch and Ctrl+wheel
  e.preventDefault();
  zoomTo(zoom * Math.exp(-Math.max(-60, Math.min(60, e.deltaY)) / 180), e.clientX, e.clientY);
}, { passive: false });
document.getElementById("zin").onclick = () => zoomTo(zoom * 1.25);
document.getElementById("zout").onclick = () => zoomTo(zoom / 1.25);
box.addEventListener("scroll", detailSoon, { passive: true });
window.visualViewport?.addEventListener("resize", settle);

let shown = [innerWidth, devicePixelRatio];
addEventListener("resize", () => {
  if (innerWidth === shown[0] && devicePixelRatio === shown[1]) return; // the phone's address bar moving
  shown = [innerWidth, devicePixelRatio];
  const c = current;
  layout(); settle();
  pages[c - 1]?.el.scrollIntoView();
});

// ---------- opening ----------
layout();
try {
  for (const f of document.querySelectorAll("[data-file]")) {
    if (f.dataset.mime === "application/pdf") {
      lib ??= await import(me.pdf);
      lib.GlobalWorkerOptions.workerSrc = me.worker;
      const pdf = await lib.getDocument({ url: f.dataset.file, standardFontDataUrl: me.fonts, isEvalSupported: false }).promise;
      const first = (await pdf.getPage(1)).getViewport({ scale: 1 });
      for (let n = 1; n <= pdf.numPages; n++) add({ pdf, n, ratio: first.height / first.width });
    } else {
      const img = new Image();
      img.alt = `Page ${pages.length + 1}`;
      img.src = f.dataset.file;
      await img.decode();
      const p = { ratio: img.naturalHeight / img.naturalWidth };
      add(p);
      p.el.append(img);
    }
  }
  loading.remove();
  dispatchEvent(new Event("pagesready"));
  if (+me.page > 1 && pages[me.page - 1]) pages[me.page - 1].el.scrollIntoView();
  track();
  addEventListener("scroll", () => { track(); detailSoon(); }, { passive: true });
} catch (e) {
  console.error(e);
  loading.textContent = "This file won't open. Refresh once. If it still fails, report it below.";
}

// Remembering an exact spot (page, height on the page, zoom) and returning to it.
window.readerPlace = () => {
  const r = pages[current - 1].el.getBoundingClientRect();
  return { page: current, f: (innerHeight * 0.45 - r.top) / r.height, x: box.scrollLeft, z: zoom };
};
let target = null;
window.goToPlace = (p) => {
  const q = pages[Math.min(pages.length, Math.max(1, p.page)) - 1];
  if (!q) return;
  if (p.z) { zoom = p.z; layout(); }
  const put = () => {
    if (p.f == null) q.el.scrollIntoView({ block: "start", behavior: "instant" });
    else { const r = q.el.getBoundingClientRect(); scrollBy({ top: r.top + p.f * r.height - innerHeight * 0.45, behavior: "instant" }); }
    box.scrollLeft = p.x || 0;
  };
  put(); settle(); track();
  // Pages of another shape find their true height once drawn, which can push the target. Correct for that.
  target = put;
  for (const ms of [350, 900, 1800]) setTimeout(() => target === put && put(), ms);
};
for (const e of ["pointerdown", "wheel", "keydown", "touchstart"]) addEventListener(e, () => (target = null), { passive: true, capture: true });
window.goToPage = (n) => pages[n - 1]?.el.scrollIntoView({ behavior: "smooth" });
window.currentPage = () => current;
