"""Cuts single pages out of a material, so the AI helper sees exactly what the student sees."""
import base64
import io
import logging
import os
import shutil
import tempfile
from pathlib import Path

from django.conf import settings

log = logging.getLogger(__name__)
CACHE = Path(tempfile.gettempdir()) / "soma-pages"
CACHE_LIMIT = 300 * 1024 * 1024
SEND_LIMIT = 12 * 1024 * 1024


def _local(f):
    """A copy on this machine. Saves Supabase downloads when many people read the same notes."""
    CACHE.mkdir(exist_ok=True)
    p = CACHE / f"{f.pk}-{Path(f.file.name).name}"
    if p.exists():
        os.utime(p)
        return p
    part = p.with_suffix(f".{os.getpid()}.{id(f)}.part")
    with f.file.open("rb") as src, open(part, "wb") as dst:
        shutil.copyfileobj(src, dst)
    part.replace(p)
    kept = sorted((x for x in CACHE.iterdir() if x.suffix != ".part"), key=lambda x: x.stat().st_mtime, reverse=True)
    total = 0
    for x in kept:
        total += x.stat().st_size
        if total > CACHE_LIMIT and x != p:
            x.unlink(missing_ok=True)
    return p


def _reader(path):
    from pypdf import PdfReader

    r = PdfReader(str(path))
    if r.is_encrypted:
        r.decrypt("")
    return r


def page_map(material):
    """[(file, page number inside it), ...], numbered the way the reader numbers pages."""
    out = []
    for f in material.files.all():
        if not f.pages:
            f.pages = len(_reader(_local(f)).pages) if f.mime == "application/pdf" else 1
            f.save(update_fields=["pages"])
        out += [(f, n) for n in range(f.pages)]
    return out


def blocks(total):
    """[(first, last), ...] page ranges between checkpoints. A short tail joins the block before it."""
    size = settings.CHECK_EVERY
    if not total:
        return []
    n = max(1, total // size + (total % size > 2))
    return [(i * size + 1, total if i == n - 1 else (i + 1) * size) for i in range(n)]


def _part(mime, data):
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode()}}


def page_parts(material, first, last):
    """Pages first..last (counting from 1) as pieces of a Gemini request."""
    from pypdf import PdfWriter

    parts, groups, size = [], [], 0
    for f, n in page_map(material)[first - 1:last]:
        if groups and groups[-1][0].pk == f.pk:
            groups[-1][1].append(n)
        else:
            groups.append((f, [n]))
    for f, nums in groups:
        path = _local(f)
        if f.mime != "application/pdf":
            data = path.read_bytes()
        else:
            reader, w, buf = _reader(path), PdfWriter(), io.BytesIO()
            for n in nums:
                w.add_page(reader.pages[n])
            w.write(buf)
            data = buf.getvalue()
            if size + len(data) > SEND_LIMIT:  # heavy scans: fall back to whatever text is inside
                text = "\n\n".join(reader.pages[n].extract_text() or "" for n in nums)
                parts.append({"text": f"Text of the pages:\n{text[:30000]}"})
                continue
        size += len(data)
        if size <= SEND_LIMIT:
            parts.append(_part(f.mime, data))
    return parts
