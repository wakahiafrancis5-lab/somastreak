"""
Lists what is on every page of a PDF: its heading, numbered tables, figures and equations, and what it refers to.

Runs as its own process (python indexer.py file.pdf) so that a 600-page textbook can't slow the site down.
Prints one JSON object per page.
"""
import json
import os
import re
import sys
from collections import Counter

LABEL = r"([A-Z]{0,2}[-–—.\s]?\d{1,3}(?:[-–—.]\d{1,3}){0,3}[A-Za-z]?)"
KINDS = r"(tables?|figures?|figs?\.?|charts?|examples?|equations?|eqns?\.?|eqs?\.?|appendix|appendices)"
NAMED = re.compile(rf"\b{KINDS}\s*[(\[]?\s*{LABEL}(?![\w%])", re.I)
APPENDIX = re.compile(r"\bappendix\s+([A-Z]|\d{1,2})\b", re.I)
PAGE = re.compile(r"\b(?:page|pg\.?|p\.)\s*(\d{1,4})\b", re.I)
SHORT = {"t": "table", "f": "fig", "c": "chart", "ex": "example", "e": "eq", "a": "appendix"}
COMMON = set("about above after again also another answer because been before being below between both could does during each "
             "every from given have having here into just like made make many more most much must need only other over same shall "
             "should shown some such than that their them then there these they this those through under using very well were what "
             "when where which while will with within would your find determine calculate assume following question example problem "
             "chapter section lecture table figure value values page".split())


def key(kind, label=""):
    k = kind.lower().rstrip(".s")
    name = "example" if k.startswith("ex") else SHORT.get(k[:1], k)
    return f"{name} {re.sub(r'[-–—.\s]+', '-', label.strip()).strip('-').lower()}".strip()


def words(text):
    return [w for w in re.findall(r"[a-z][a-z-]{3,}", text.lower()) if w not in COMMON]


def page_entry(text):
    text = text.replace("\x00", "")[:20000]
    lines = [" ".join(x.split()) for x in text.splitlines()]
    lines = [x for x in lines if x]
    defs, refs = [], []
    for x in lines:
        m = NAMED.match(x)
        # "Table A-4 Saturated water" on its own line is the table. "Table A-4 shows that..." is a sentence about it.
        about = m and re.match(r"\s*(?:,|and\b|or\b|is\b|are\b|shows?\b|gives?\b|lists?\b|at\b|to\b|we\b|for the\b|can\b|\))", x[m.end():], re.I)
        if m and not about and len(x) < 160:
            defs.append([key(m[1], m[2]), x[:110]])
        elif (a := APPENDIX.match(x)) and len(x) < 90:
            defs.append([key("appendix", a[1]), x[:110]])
        if (e := re.search(r"\((\d{1,3}(?:[-–.]\d{1,3}){1,2}[a-z]?)\)\s*$", x)) and re.search(r"[=≈<>∫+]", x):
            defs.append([key("eq", e[1]), x[:110]])
    for m in NAMED.finditer(text):
        refs.append(key(m[1], m[2]))
    refs += [key("appendix", m[1]) for m in APPENDIX.finditer(text)]
    nums = [int(x) for x in (lines[:2] + lines[-2:]) if x.isdigit() and int(x) < 3000]
    own = {d[0] for d in defs}
    return {"lines": lines[:6], "c": defs[:12], "r": [r for r in dict.fromkeys(refs) if r not in own][:15],
            "p": [int(x) for x in dict.fromkeys(PAGE.findall(text))][:6], "n": nums, "w": Counter(words(text)), "len": len(text.strip())}


def build(texts):
    raw = [page_entry(t) for t in texts]
    total = len(raw)
    seen = Counter(x for p in raw for x in set(p["lines"]))
    df = Counter(w for p in raw for w in p["w"])
    gap = Counter(i + 1 - n for i, p in enumerate(raw) for n in set(p["n"]))  # reader page minus printed page
    shift, votes = (gap.most_common(1) or [(0, 0)])[0]
    shift = shift if votes >= max(3, total * 0.4) else 0
    out = []
    for p in raw:
        # Skip running headers and bare numbers to find the page's own heading.
        head = [x for x in p["lines"] if not x.isdigit() and len(x) > 3 and (total < 6 or seen[x] <= total * 0.3)]
        caption = next((c[1] for c in p["c"] if c[0].split()[0] in ("table", "chart", "appendix")), "")
        tops = [w for w, _ in p["w"].most_common(80) if total < 6 or df[w] <= total * 0.4][:35]
        out.append({"h": (caption or (head[0] if head else ""))[:110], "c": p["c"], "r": p["r"], "p": p["p"], "w": tops,
                    "toc": len({c[0] for c in p["c"]}) >= 9})
    return {"shift": shift, "text": sum(p["len"] > 40 for p in raw), "pages": out}


def main(path):
    from pypdf import PdfReader

    if hasattr(os, "nice"):
        os.nice(10)
    r = PdfReader(path)
    if r.is_encrypted:
        r.decrypt("")
    texts = []
    for p in r.pages[:1500]:
        try:
            texts.append(p.extract_text() or "")
        except Exception:
            texts.append("")
    json.dump(texts, sys.stdout)


if __name__ == "__main__":
    main(sys.argv[1])
