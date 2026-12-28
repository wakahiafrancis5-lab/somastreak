// Draws PDFs and photos as one long scroll. Pages render when near the screen and are freed when far away.
const me = document.getElementById("reader").dataset;
const box = document.getElementById("pages");
const loading = document.getElementById("loading");
const label = document.getElementById("pageno");
const pages = [];
let zoom = 1, current = 1;

const width = () => Math.min(box.clientWidth - 20, 860) * zoom;
function size(p) { p.el.style.width = width() + "px"; p.el.style.height = width() * p.ratio + "px"; }

async function render(p) {
  if (!p.pdf || p.busy || p.drawn === zoom) return;
  p.busy = true;
  const z = zoom;
  try {
    const page = await p.pdf.getPage(p.n);
    const v1 = page.getViewport({ scale: 1 });
    p.ratio = v1.height / v1.width; size(p);
    const v = page.getViewport({ scale: (width() / v1.width) * Math.min(devicePixelRatio || 1, 2) });
    const c = document.createElement("canvas");
    c.width = v.width; c.height = v.height;
    await page.render({ canvasContext: c.getContext("2d"), viewport: v }).promise;
    if (p.near) { p.el.replaceChildren(c); p.drawn = z; }
  } finally { p.busy = false; }
  if (p.near && p.drawn !== zoom) render(p);
}
function free(p) { if (p.pdf) { p.el.replaceChildren(); p.drawn = 0; } }

const near = new IntersectionObserver((es) => es.forEach((e) => {
  const p = pages[e.target.dataset.i];
  p.near = e.isIntersecting;
  p.near ? render(p) : free(p);
}), { rootMargin: "1200px 0px" });

function add(p) {
  p.el = document.createElement("div");
  p.el.className = "page";
  p.el.dataset.i = pages.length;
  pages.push(p);
  size(p);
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

try {
  let lib;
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
  addEventListener("scroll", track, { passive: true });
} catch (e) {
  console.error(e);
  loading.textContent = "This file won't open. Refresh once. If it still fails, report it below.";
}

window.goToPage = (n) => pages[n - 1]?.el.scrollIntoView({ behavior: "smooth" });
window.currentPage = () => current;
function relayout() { const c = pages[current - 1]; pages.forEach((p) => { size(p); if (p.near) render(p); }); c?.el.scrollIntoView(); }
document.getElementById("zin").onclick = () => { zoom = Math.min(3, zoom + 0.25); relayout(); };
document.getElementById("zout").onclick = () => { zoom = Math.max(0.5, zoom - 0.25); relayout(); };
let w = innerWidth, t;
addEventListener("resize", () => { if (innerWidth === w) return; w = innerWidth; clearTimeout(t); t = setTimeout(() => { pages.forEach((p) => (p.drawn = 0)); relayout(); }, 200); });
