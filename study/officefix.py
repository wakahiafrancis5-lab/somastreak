"""Finds formula pictures inside PowerPoint and Word files and swaps them for redrawn ones. See metafile.py."""
import io
import logging
import struct
import zipfile
import zlib

from .metafile import redraw

log = logging.getLogger(__name__)


def redraw_formulas(path, kind):
    """Changes the file in place. If anything goes wrong the file is left as it was."""
    try:
        if kind in ("pptx", "docx"):
            return _zip(path)
        if kind == "ppt":
            return _ppt(path)
    except Exception:
        log.exception("Formula pictures were left as they are")
    return 0


def _zip(path):
    changed = {}
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            if "/media/" in i.filename and i.filename.lower().endswith((".wmf", ".emf")) and i.file_size < 400_000:
                new = redraw(z.read(i))
                if new:
                    changed[i.filename] = new
        if not changed:
            return 0
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
            for i in z.infolist():
                # The name stays the same, so nothing that points to the picture has to change.
                o.writestr(i.filename, changed.get(i.filename) or z.read(i))
    path.write_bytes(out.getvalue())
    return len(changed)


# ---------- the old binary PowerPoint format ----------
def _ppt(path):
    import olefile

    with olefile.OleFileIO(str(path)) as ole:
        if not ole.exists("Pictures") or not ole.exists("PowerPoint Document"):
            return 0
        pics = ole.openstream("Pictures").read()
        doc = bytearray(ole.openstream("PowerPoint Document").read())
        out, moved, count, p = bytearray(), {}, 0, 0
        while p + 8 <= len(pics):
            info, kind, size = struct.unpack_from("<HHI", pics, p)
            if not 0xF018 <= kind <= 0xF117 or p + 8 + size > len(pics):
                break
            body, new = pics[p + 8:p + 8 + size], None
            uid = body[:16]
            if kind in (0xF01A, 0xF01B):
                new = _blip(info, kind, body)
            count += bool(new)
            at = len(out)
            out += new or pics[p:p + 8 + size]
            moved[p] = (at, len(out) - at, uid, 8 + size)
            p += 8 + size
        if not count:
            return 0
        out += pics[p:]
        # Every picture has an entry in the document that says where it is. Point the entries at the new places.
        q = doc.find(b"\x07\xf0")
        while q != -1:
            start = q + 6  # after the 8-byte record header, which began 2 bytes before the match
            if q >= 2 and start + 36 <= len(doc) and doc[q - 2] & 0xF == 2:
                length, _, off = struct.unpack_from("<3I", doc, start + 20)
                known = moved.get(off)
                if known and (known[2] == bytes(doc[start + 2:start + 18]) or known[3] == length):
                    struct.pack_into("<I", doc, start + 20, known[1])
                    struct.pack_into("<I", doc, start + 28, known[0])
                    q = start + 34
            q = doc.find(b"\x07\xf0", q + 1)
        data = _rebuild(ole, {"Pictures": bytes(out), "PowerPoint Document": bytes(doc)})
    path.write_bytes(data)
    return count


def _blip(info, kind, body):
    ids = 32 if (info >> 4) in (0x3D5, 0x217) else 16
    box = struct.unpack_from("<4i", body, ids + 4)
    w, h, stored = struct.unpack_from("<iiI", body, ids + 20)
    packed = body[ids + 32]
    raw = body[ids + 34:ids + 34 + stored]
    if packed == 0:
        d = zlib.decompressobj()
        raw = d.decompress(raw, 2_000_000)
    new = redraw(raw, box if kind == 0xF01B else None, (w / 360, h / 360) if w > 0 and h > 0 else None)
    if not new:
        return None
    small = zlib.compress(new)
    body = body[:16] + struct.pack("<IiiiiiiIBB", len(new), 0, 0, *struct.unpack_from("<2i", new, 16), w, h, len(small), 0, 0xFE) + small
    return struct.pack("<HHI", 0x3D4 << 4, 0xF01A, len(body)) + body


def _rebuild(ole, replace):
    """Write the compound file again with some top-level streams replaced. The directory tree keeps its shape."""
    FREE, END, FATSECT, DIFSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFC
    root = ole.root
    streams = {}

    def walk(node, parts):
        for kid in node.kids:
            if kid.entry_type == 2:
                name = "/".join([*parts, kid.name])
                streams[kid.sid] = replace[name] if name in replace else ole.openstream([*parts, kid.name]).read()
            elif kid.entry_type == 1:
                walk(kid, [*parts, kid.name])

    walk(root, [])
    ole.directory_fp.seek(0)
    dirs = bytearray(ole.directory_fp.read())
    dirs = dirs[:len(dirs) // 128 * 128]
    while len(dirs) % 512:
        dirs += b"\0" * 68 + struct.pack("<3I", FREE, FREE, FREE) + b"\0" * 48
    sectors, fat, mini, minifat = [], [], bytearray(), []

    def add(data):
        if not data:
            return END
        first = len(sectors)
        n = -(-len(data) // 512)
        for i in range(n):
            sectors.append(data[i * 512:(i + 1) * 512].ljust(512, b"\0"))
            fat.append(first + i + 1 if i < n - 1 else END)
        return first

    def place(sid, start, size):
        struct.pack_into("<IQ", dirs, sid * 128 + 116, start, size)

    for sid in range(len(dirs) // 128):
        kind = dirs[sid * 128 + 66]
        if kind == 2:
            data = streams.get(sid, b"")
            if len(data) >= 4096:
                place(sid, add(data), len(data))
            elif data:
                first, n = len(mini) // 64, -(-len(data) // 64)
                mini += data.ljust(n * 64, b"\0")
                minifat.extend([*range(first + 1, first + n), END])
                place(sid, first, len(data))
            else:
                place(sid, END, 0)
    place(root.sid, add(bytes(mini)), len(mini))
    n_mini = len(minifat)
    minifat += [FREE] * (-len(minifat) % 128)
    mini_start = add(struct.pack(f"<{len(minifat)}I", *minifat)) if n_mini else END
    dir_start = add(bytes(dirs))
    n_fat = n_dif = 0
    while True:  # the table must also cover itself
        total = len(sectors) + n_fat + n_dif
        need, dif = -(-total // 128), max(0, -(-(n_fat - 109) // 127))
        if need <= n_fat and dif <= n_dif:
            break
        n_fat, n_dif = max(n_fat, need), max(n_dif, dif)
    fat_at = [len(sectors) + i for i in range(n_fat)]
    dif_at = [len(sectors) + n_fat + i for i in range(n_dif)]
    fat += [FATSECT] * n_fat + [DIFSECT] * n_dif
    fat += [FREE] * (n_fat * 128 - len(fat))
    for i in range(n_fat):
        sectors.append(struct.pack("<128I", *fat[i * 128:(i + 1) * 128]))
    rest = fat_at[109:]
    for i in range(n_dif):
        part = rest[i * 127:(i + 1) * 127]
        part += [FREE] * (127 - len(part))
        sectors.append(struct.pack("<128I", *part, dif_at[i + 1] if i + 1 < n_dif else END))
    head = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16
            + struct.pack("<5H6x", 0x3E, 3, 0xFFFE, 9, 6)
            + struct.pack("<9I", 0, n_fat, dir_start, 0, 4096, mini_start, -(-n_mini // 128), dif_at[0] if n_dif else END, n_dif)
            + struct.pack("<109I", *(fat_at[:109] + [FREE] * (109 - len(fat_at[:109])))))
    assert len(head) == 512
    return head + b"".join(sectors)
