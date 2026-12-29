"""
The reader's "Go to" button: guesses which page a student needs next, like the steam table for the problem they're on.

Instant guesses come from the page index: "Table A-4" on this page means the page that holds Table A-4, here or in
another document of the same course. The AI then adds pages the text doesn't name. Its answer is kept and shared.
"""
import json
import logging
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from live import notify

from . import ai, indexer, pages
from .models import Material, PageHint, PageIndex

log = logging.getLogger(__name__)
_one = threading.Lock()  # one document at a time, they can be big
STUCK = timedelta(minutes=8)
RETRY = timedelta(minutes=20)
SCAN_LIMIT = 90   # pages of a scanned document the AI will look through
SCAN_STEP = 30
LOOKUP = {"table", "tables", "chart", "charts", "diagram", "properties", "appendix", "constants", "conversion", "nomenclature", "data", "correlations"}


def signature(material):
    return ",".join(str(pk) for pk in material.files.values_list("pk", flat=True))


# ---------- the index ----------
def ensure(material):
    """Start indexing in the background if needed. Returns the index: its state may still be 'building'."""
    sig = signature(material)
    ix, _ = PageIndex.objects.get_or_create(material=material)
    age = timezone.now() - ix.updated
    if ix.sig == sig and (ix.state == "ready" or (ix.state == "building" and age < STUCK) or (ix.state == "failed" and age < RETRY)
                          or (ix.state == "scan" and (not ai.enabled() or age < RETRY))):
        return ix
    if PageIndex.objects.filter(pk=ix.pk, updated=ix.updated).update(state="building", sig=sig, updated=timezone.now()):
        def work():
            try:
                with _one:
                    _build(material, sig)
            except Exception:
                log.exception("Couldn't index material %s", material.pk)
                PageIndex.objects.filter(material=material).update(state="failed", updated=timezone.now())
            finally:
                connection.close()
        transaction.on_commit(lambda: notify._beside(work))
    ix.state = "building"
    return ix


def _texts(material):
    out = []
    for f in material.files.all():
        if f.mime != "application/pdf":
            out.append("")
            continue
        r = subprocess.run([sys.executable, str(Path(indexer.__file__)), str(pages._local(f))], capture_output=True, timeout=400)
        if r.returncode:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[-300:])
        out += json.loads(r.stdout)
    return out


def _build(material, sig):
    data = indexer.build(_texts(material))
    total, state = len(data["pages"]), "ready"
    if total and data["text"] < total * 0.3:  # a scan: only the AI can see what's on the pages
        state = "scan"
        if ai.enabled():
            try:
                for a in range(1, min(total, SCAN_LIMIT) + 1, SCAN_STEP):
                    b = min(a + SCAN_STEP - 1, total, SCAN_LIMIT)
                    for n, title in ai.describe_pages(pages.page_parts(material, a, b), b - a + 1):
                        e = data["pages"][a + n - 2]
                        if title and not e["h"]:
                            found = indexer.page_entry(title)
                            e.update(h=title[:110], c=e["c"] or found["c"], w=e["w"] or indexer.words(title))
                state = "ready"
            except ai.AIError as e:
                log.warning("Scan of material %s not described: %s", material.pk, e.kind)
    PageIndex.objects.filter(material=material, sig=sig).update(state=state, data=data, updated=timezone.now())


# ---------- guesses without AI ----------
def _hint(page, label, why, material=None, exact=False):
    return {"page": page, "label": label or f"Page {page}", "why": why, "exact": exact,
            "mid": material.pk if material else None, "doc": material.title if material else ""}


def _where(data):
    """{'table a-4': page} for one document. A contents page only counts when nothing better is found."""
    spots, weak = {}, {}
    for i, p in enumerate(data.get("pages", []), 1):
        for k, text in p["c"]:
            (weak if p.get("toc") else spots).setdefault(k, (i, text))
    return {**weak, **spots}


def _neighbours(material):
    return list(PageIndex.objects.filter(material__course=material.course_id, material__hidden=False, state="ready")
                .exclude(material=material).select_related("material")[:40])


def instant(material, data, page, others):
    rows = data.get("pages", [])
    if not 1 <= page <= len(rows):
        return []
    here, out = rows[page - 1], []
    mine = _where(data)
    for k in here["r"]:
        if k in mine and mine[k][0] != page:
            out.append(_hint(mine[k][0], mine[k][1], f"This page mentions {k.title()}", exact=True))
        elif k not in mine and k.split()[0] in ("table", "chart", "appendix", "fig"):
            for ix in others:
                spot = _where(ix.data).get(k)
                if spot:
                    out.append(_hint(spot[0], spot[1], f"This page mentions {k.title()}", ix.material, True))
                    break
    for n in here["p"]:  # "see page 5" means the number printed on the paper
        to = n + data.get("shift", 0)
        if 1 <= to <= len(rows) and to != page:
            out.append(_hint(to, rows[to - 1]["h"], f"This page says \"page {n}\"", exact=True))
    # Tables, charts and property pages that share words with this page
    want, scored = set(here["w"]), []
    for doc, d in [(None, data), *((ix.material, ix.data) for ix in others)]:
        for i, p in enumerate(d.get("pages", []), 1):
            if (doc is None and i == page) or p.get("toc"):
                continue
            title = set(indexer.words(p["h"])) | {w for w in p["h"].lower().split() if w in LOOKUP}
            if title & LOOKUP or any(c[0].split()[0] in ("table", "chart") for c in p["c"]):
                n = 3 * len(want & (title - LOOKUP)) + len(want & set(p["w"]))
                if n >= 4:
                    scored.append((-n, doc is not None, i, _hint(i, p["h"], "Shares terms with this page", doc)))
    scored.sort(key=lambda x: x[:3])
    return merge(out, [x[3] for x in scored[:3]])


def merge(*lists, most=6):
    seen, out = set(), []
    for h in (h for hs in lists for h in hs):
        if (h["mid"], h["page"]) not in seen:
            seen.add((h["mid"], h["page"]))
            out.append(h)
    return out[:most]


def search(material, data, q, others):
    """Pages that match typed words, best first. Every word has to be there."""
    ask = [w for w in q.lower().replace("–", "-").split() if w][:6]
    if not ask:
        return []
    found = []
    for doc, d in [(None, data), *((ix.material, ix.data) for ix in others)]:
        for i, p in enumerate(d.get("pages", []), 1):
            head = (p["h"] + " " + " ".join(c[1] for c in p["c"])).lower().replace("–", "-")
            body = " ".join(p["w"])
            if all(w in head or w in body for w in ask):
                found.append((-sum(w in head for w in ask), bool(p.get("toc")), doc is not None, i, _hint(i, p["h"], "", doc)))
    found.sort(key=lambda x: x[:4])
    return [x[4] for x in found[:8]]


# ---------- guesses with AI ----------
def left_today(user):
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return max(0, settings.GOTO_PER_DAY - PageHint.objects.filter(by=user, created__gte=start).count())


def cached(material, page, sig):
    h = PageHint.objects.filter(material=material, page=page, sig=sig).first()
    if not h:
        return None
    alive = set(Material.objects.filter(pk__in=[x["mid"] for x in h.data if x["mid"]], hidden=False).values_list("pk", flat=True))
    return [x for x in h.data if not x["mid"] or x["mid"] in alive]


def _outline(data, others):
    lines, size = [], 0
    for i, p in enumerate(data["pages"], 1):
        extra = "; ".join(c[1] for c in p["c"][:4] if c[1] != p["h"])
        x = f"0/{i}: {p['h']}{' | ' + extra if extra else ''}"[:200]
        size += len(x)
        if size > 45000:
            break
        lines.append(x)
    for d, ix in enumerate(others, 1):
        shown = [(i, p) for i, p in enumerate(ix.data.get("pages", []), 1)
                 if set(p["h"].lower().split()) & LOOKUP or any(c[0].split()[0] in ("table", "chart") for c in p["c"])][:15]
        if shown and size < 60000:
            lines.append(f"Document {d}, \"{ix.material.title}\":")
            for i, p in shown:
                x = f"{d}/{i}: {p['h']}"[:150]
                size += len(x)
                lines.append(x)
    return "\n".join(lines)


def with_ai(user, material, ix, page, others):
    parts = pages.page_parts(material, page, page)
    rows = ai.suggest_pages(parts, f"{material.course.code} {material.title}", page, _outline(ix.data, others))
    out = []
    for doc, n, label, why in rows:
        if doc == 0 and 1 <= n <= len(ix.data["pages"]) and n != page:
            out.append(_hint(n, label or ix.data["pages"][n - 1]["h"], why))
        elif 1 <= doc <= len(others) and 1 <= n <= len(others[doc - 1].data["pages"]):
            out.append(_hint(n, label, why, others[doc - 1].material))
    out = merge(out, most=5)
    PageHint.objects.update_or_create(material=material, page=page, defaults={"sig": ix.sig, "data": out, "by": user, "created": timezone.now()})
    return out
