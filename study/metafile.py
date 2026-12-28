"""
Redraws the small pictures that PowerPoint and Word keep for every Equation Editor or MathType formula.

LibreOffice draws the letters in those pictures (WMF or EMF) with whatever font it has and often gets their
width wrong, so formulas come out squashed and overlapping. Here every letter becomes an exact outline, at
the size and position the file asks for. Anything this module does not fully understand is left untouched.
"""
import math
import os
import struct
from functools import lru_cache
from pathlib import Path


class Unsupported(Exception):
    """This picture uses something we don't draw. Keep the original."""


# Windows "Symbol" font: code -> (Unicode, advance width, then the box the glyph fills: x0, y0, x1, y1), in 1/1000 em.
SYMBOL = {
    0x20: (0x0020, 250, 0, 0, 0, 0), 0x21: (0x0021, 333, 128, -17, 240, 672), 0x22: (0x2200, 713, 31, 0, 681, 705),
    0x23: (0x0023, 500, 20, -16, 481, 673), 0x24: (0x2203, 549, 25, 0, 478, 707), 0x25: (0x0025, 833, 63, -36, 771, 655),
    0x26: (0x0026, 778, 41, -18, 750, 661), 0x27: (0x220B, 439, 48, -17, 414, 500), 0x28: (0x0028, 333, 53, -191, 300, 673),
    0x29: (0x0029, 333, 30, -191, 277, 673), 0x2A: (0x2217, 500, 65, 134, 427, 551), 0x2B: (0x002B, 549, 10, 0, 539, 533),
    0x2C: (0x002C, 250, 56, -152, 194, 104), 0x2D: (0x2212, 549, 11, 233, 535, 288), 0x2E: (0x002E, 250, 69, -17, 181, 95),
    0x2F: (0x002F, 278, 0, -18, 254, 646), 0x30: (0x0030, 500, 23, -17, 471, 685), 0x31: (0x0031, 500, 117, 0, 390, 673),
    0x32: (0x0032, 500, 25, 0, 475, 686), 0x33: (0x0033, 500, 39, -17, 435, 685), 0x34: (0x0034, 500, 16, 0, 469, 685),
    0x35: (0x0035, 500, 29, -17, 443, 685), 0x36: (0x0036, 500, 36, -17, 467, 685), 0x37: (0x0037, 500, 24, -16, 448, 673),
    0x38: (0x0038, 500, 54, -18, 440, 685), 0x39: (0x0039, 500, 31, -18, 460, 685), 0x3A: (0x003A, 278, 81, -17, 193, 460),
    0x3B: (0x003B, 278, 83, -152, 221, 460), 0x3C: (0x003C, 549, 26, 0, 523, 522), 0x3D: (0x003D, 549, 11, 141, 537, 390),
    0x3E: (0x003E, 549, 26, 0, 523, 522), 0x3F: (0x003F, 444, 70, -17, 412, 686), 0x40: (0x2245, 549, 11, 0, 537, 475),
    0x41: (0x0391, 722, 4, 0, 684, 673), 0x42: (0x0392, 667, 29, 0, 592, 673), 0x43: (0x03A7, 722, -9, 0, 704, 673),
    0x44: (0x2206, 612, 6, 0, 608, 688), 0x45: (0x0395, 611, 32, 0, 617, 673), 0x46: (0x03A6, 763, 26, 0, 741, 673),
    0x47: (0x0393, 603, 24, 0, 609, 673), 0x48: (0x0397, 722, 39, 0, 729, 673), 0x49: (0x0399, 333, 32, 0, 316, 673),
    0x4A: (0x03D1, 631, 18, -18, 623, 689), 0x4B: (0x039A, 722, 35, 0, 722, 673), 0x4C: (0x039B, 686, 6, 0, 680, 688),
    0x4D: (0x039C, 889, 28, 0, 887, 673), 0x4E: (0x039D, 722, 29, -8, 720, 673), 0x4F: (0x039F, 722, 41, -17, 715, 685),
    0x50: (0x03A0, 768, 25, 0, 745, 673), 0x51: (0x0398, 741, 41, -17, 715, 685), 0x52: (0x03A1, 556, 28, 0, 563, 673),
    0x53: (0x03A3, 592, 5, 0, 589, 673), 0x54: (0x03A4, 611, 33, 0, 607, 673), 0x55: (0x03A5, 690, -8, 0, 694, 673),
    0x56: (0x03C2, 439, 40, -233, 436, 500), 0x57: (0x2126, 768, 34, 0, 736, 688), 0x58: (0x039E, 645, 40, 0, 599, 673),
    0x59: (0x03A8, 795, 15, 0, 781, 684), 0x5A: (0x0396, 611, 44, 0, 636, 673), 0x5B: (0x005B, 333, 86, -155, 299, 674),
    0x5C: (0x2234, 863, 163, 0, 701, 478), 0x5D: (0x005D, 333, 33, -155, 246, 674), 0x5E: (0x22A5, 658, 15, 0, 652, 674),
    0x5F: (0x005F, 500, -2, -252, 502, -206), 0x60: (0x203E, 500, 480, 881, 1090, 917), 0x61: (0x03B1, 631, 41, -18, 622, 500),
    0x62: (0x03B2, 549, 61, -223, 515, 741), 0x63: (0x03C7, 549, 12, -231, 522, 499), 0x64: (0x03B4, 494, 40, -19, 481, 740),
    0x65: (0x03B5, 439, 22, -19, 427, 502), 0x66: (0x03C6, 521, 27, -224, 490, 671), 0x67: (0x03B3, 411, 5, -225, 484, 499),
    0x68: (0x03B7, 603, 0, -202, 527, 514), 0x69: (0x03B9, 329, 0, -17, 301, 503), 0x6A: (0x03D5, 603, 36, -224, 587, 499),
    0x6B: (0x03BA, 549, 33, 0, 558, 501), 0x6C: (0x03BB, 549, 24, -17, 548, 739), 0x6D: (0x03BC, 576, 33, -223, 567, 500),
    0x6E: (0x03BD, 521, -9, -16, 475, 507), 0x6F: (0x03BF, 549, 35, -19, 501, 499), 0x70: (0x03C0, 549, 10, -19, 530, 487),
    0x71: (0x03B8, 521, 43, -17, 485, 690), 0x72: (0x03C1, 549, 50, -230, 490, 499), 0x73: (0x03C3, 603, 30, -21, 588, 500),
    0x74: (0x03C4, 439, 10, -19, 418, 500), 0x75: (0x03C5, 576, 7, -18, 535, 507), 0x76: (0x03D6, 713, 12, -18, 671, 583),
    0x77: (0x03C9, 686, 42, -17, 684, 500), 0x78: (0x03BE, 493, 27, -224, 469, 766), 0x79: (0x03C8, 686, 12, -228, 701, 500),
    0x7A: (0x03B6, 494, 60, -225, 467, 756), 0x7B: (0x007B, 480, 58, -183, 397, 673), 0x7C: (0x007C, 200, 65, -177, 135, 673),
    0x7D: (0x007D, 480, 79, -183, 418, 673), 0x7E: (0x223C, 549, 17, 203, 529, 307), 0xA1: (0x03D2, 620, -2, 0, 610, 685),
    0xA2: (0x2032, 247, 27, 459, 228, 735), 0xA3: (0x2264, 549, 29, 0, 526, 639), 0xA4: (0x2044, 167, -180, -12, 340, 677),
    0xA5: (0x221E, 713, 26, 124, 688, 404), 0xA6: (0x0192, 500, 2, -193, 494, 686), 0xA7: (0x2663, 753, 86, -26, 660, 533),
    0xA8: (0x2666, 753, 142, -36, 600, 550), 0xA9: (0x2665, 753, 117, -33, 631, 532), 0xAA: (0x2660, 753, 113, -36, 629, 548),
    0xAB: (0x2194, 1042, 24, -15, 1024, 511), 0xAC: (0x2190, 987, 32, -15, 942, 511), 0xAD: (0x2191, 603, 45, 0, 571, 910),
    0xAE: (0x2192, 987, 49, -15, 959, 511), 0xAF: (0x2193, 603, 45, -22, 571, 888), 0xB0: (0x00B0, 400, 50, 385, 350, 685),
    0xB1: (0x00B1, 549, 10, 0, 539, 645), 0xB2: (0x2033, 411, 20, 459, 413, 737), 0xB3: (0x2265, 549, 29, 0, 526, 639),
    0xB4: (0x00D7, 549, 17, 8, 533, 524), 0xB5: (0x221D, 713, 27, 123, 639, 404), 0xB6: (0x2202, 494, 26, -20, 462, 746),
    0xB7: (0x2022, 460, 50, 113, 410, 473), 0xB8: (0x00F7, 549, 10, 71, 536, 456), 0xB9: (0x2260, 549, 15, -25, 540, 549),
    0xBA: (0x2261, 549, 14, 82, 538, 443), 0xBB: (0x2248, 549, 14, 135, 527, 394), 0xBC: (0x2026, 1000, 111, -17, 889, 95),
    0xBD: (0x23D0, 603, 280, -120, 336, 1010), 0xBE: (0x23AF, 1000, -60, 220, 1050, 276), 0xBF: (0x21B5, 658, 15, -16, 602, 629),
    0xC0: (0x2135, 823, 175, -18, 661, 658), 0xC1: (0x2111, 686, 10, -53, 578, 740), 0xC2: (0x211C, 795, 26, -15, 759, 734),
    0xC3: (0x2118, 987, 159, -211, 870, 573), 0xC4: (0x2297, 768, 43, -17, 733, 673), 0xC5: (0x2295, 768, 43, -15, 733, 675),
    0xC6: (0x2205, 823, 39, -24, 781, 719), 0xC7: (0x2229, 768, 40, 0, 732, 509), 0xC8: (0x222A, 768, 40, -17, 732, 492),
    0xC9: (0x2283, 713, 20, 0, 673, 470), 0xCA: (0x2287, 713, 20, -125, 673, 470), 0xCB: (0x2284, 713, 36, -70, 690, 540),
    0xCC: (0x2282, 713, 37, 0, 690, 470), 0xCD: (0x2286, 713, 37, -125, 690, 470), 0xCE: (0x2208, 713, 45, 0, 505, 468),
    0xCF: (0x2209, 713, 45, -58, 505, 555), 0xD0: (0x2220, 768, 26, 0, 738, 673), 0xD1: (0x2207, 713, 36, -19, 681, 718),
    0xD2: (0x00AE, 790, 50, -17, 740, 673), 0xD3: (0x00A9, 790, 51, -15, 741, 675), 0xD4: (0x2122, 890, 18, 293, 855, 673),
    0xD5: (0x220F, 823, 25, -101, 803, 751), 0xD6: (0x221A, 549, 10, -38, 515, 917), 0xD7: (0x22C5, 250, 69, 210, 169, 310),
    0xD8: (0x00AC, 713, 15, 0, 680, 288), 0xD9: (0x2227, 603, 23, 0, 583, 454), 0xDA: (0x2228, 603, 30, 0, 578, 477),
    0xDB: (0x21D4, 1042, 27, -20, 1023, 510), 0xDC: (0x21D0, 987, 30, -15, 939, 513), 0xDD: (0x21D1, 603, 39, 2, 567, 911),
    0xDE: (0x21D2, 987, 45, -20, 954, 508), 0xDF: (0x21D3, 603, 44, -19, 572, 890), 0xE0: (0x25CA, 494, 18, 0, 466, 745),
    0xE1: (0x2329, 329, 25, -198, 306, 746), 0xE2: (0x00AE, 790, 50, -20, 740, 670), 0xE3: (0x00A9, 790, 49, -15, 739, 675),
    0xE4: (0x2122, 786, 5, 293, 725, 673), 0xE5: (0x2211, 713, 14, -108, 695, 752), 0xE6: (0x239B, 384, 40, -293, 436, 926),
    0xE7: (0x239C, 384, 40, -85, 92, 925), 0xE8: (0x239D, 384, 40, -293, 436, 926), 0xE9: (0x23A1, 384, 0, -80, 341, 926),
    0xEA: (0x23A2, 384, 0, -79, 55, 925), 0xEB: (0x23A3, 384, 0, -80, 340, 926), 0xEC: (0x23A7, 494, 201, -75, 439, 926),
    0xED: (0x23A8, 494, 14, -85, 255, 935), 0xEE: (0x23A9, 494, 201, -70, 439, 926), 0xEF: (0x23AA, 494, 201, -80, 255, 935),
    0xF1: (0x232A, 329, 21, -198, 302, 746), 0xF2: (0x222B, 274, 2, -107, 291, 916), 0xF3: (0x2320, 686, 332, -83, 715, 921),
    0xF4: (0x23AE, 686, 332, -88, 415, 975), 0xF5: (0x2321, 686, 39, -81, 415, 921), 0xF6: (0x239E, 384, 54, -293, 450, 926),
    0xF7: (0x239F, 384, 398, -85, 450, 925), 0xF8: (0x23A0, 384, 54, -293, 450, 926), 0xF9: (0x23A4, 384, 22, -80, 360, 926),
    0xFA: (0x23A5, 384, 305, -79, 360, 925), 0xFB: (0x23A6, 384, 20, -80, 360, 926), 0xFC: (0x23AB, 494, 17, -75, 255, 926),
    0xFD: (0x23AC, 494, 201, -85, 442, 935), 0xFE: (0x23AD, 494, 17, -70, 255, 926),
}

# MathType's "MT Extra" font: only the shapes that Unicode fonts have too.
MT_EXTRA = {
    0x20: 0x20, 0x23: 0x60, 0x24: 0x2C6, 0x25: 0x2DC, 0x26: 0x2D9, 0x28: 0x2323, 0x29: 0x2322, 0x3A: 0x223C, 0x3B: 0x2243,
    0x3C: 0x22B2, 0x3D: 0x226A, 0x3E: 0x22B3, 0x3F: 0x226B, 0x40: 0x225C, 0x41: 0x2259, 0x42: 0x2250, 0x43: 0x2210,
    0x49: 0x2229, 0x4A: 0x2127, 0x4B: 0x2026, 0x4C: 0x22EF, 0x4D: 0x22EE, 0x4E: 0x22F0, 0x4F: 0x22F1, 0x50: 0x2225,
    0x51: 0x2235, 0x52: 0x2221, 0x53: 0x2222, 0x55: 0x222A, 0x56: 0x25B3, 0x57: 0x25A1, 0x5A: 0x2197, 0x5B: 0x2199,
    0x5D: 0x2198, 0x5E: 0x2196, 0x60: 0x2035, 0x61: 0x21A6, 0x62: 0x2195, 0x63: 0x21D5, 0x64: 0x25CB, 0x65: 0x2299,
    0x66: 0x227B, 0x68: 0x210F, 0x6C: 0x2113, 0x6D: 0x2213, 0x6F: 0x2218, 0x70: 0x227A, 0x72: 0x20D7,
}
SYMBOL_FONTS = {"symbol", "mt symbol", "symbolmt", "symbol mt"}
LOOKALIKE = {0x2206: 0x394, 0x2126: 0x3A9, 0x3D5: 0x3C6, 0x203E: 0xAF, 0x2329: 0x27E8, 0x232A: 0x27E9}


# ---------- fonts ----------
def _font_dirs():
    pf = [os.environ.get("ProgramFiles", r"C:\Program Files"), r"C:\Program Files (x86)"]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path("/usr/lib/libreoffice/share/fonts"),
            Path("/opt/libreoffice/share/fonts"), *(Path(p) / "LibreOffice/share/fonts" for p in pf)]


@lru_cache(None)
def _files():
    found = {}
    for d in _font_dirs():
        if d.is_dir():
            for p in d.rglob("*.ttf"):
                found.setdefault(p.stem.lower(), p)
    return found


@lru_cache(None)
def _font(stem):
    from fontTools.ttLib import TTFont

    p = _files().get(stem.lower())
    if not p:
        return None
    f = TTFont(p, lazy=True)
    os2 = f["OS/2"]
    return {"glyphs": f.getGlyphSet(), "cmap": f.getBestCmap(), "em": f["head"].unitsPerEm, "up": os2.usWinAscent,
            "down": os2.usWinDescent, "avg": os2.xAvgCharWidth}


def _face(name, bold, italic):
    """Fonts with the same letter widths as the Microsoft ones, then broad fallbacks."""
    n = name.lower()
    style = {(0, 0): "Regular", (1, 0): "Bold", (0, 1): "Italic", (1, 1): "BoldItalic"}[(int(bold), int(italic))]
    sans = any(k in n for k in ("arial", "helvetica", "tahoma", "verdana", "calibri", "sans", "segoe"))
    family = "LiberationMono" if "courier" in n else "LiberationSans" if sans else "LiberationSerif"
    stems = [f"{family}-{style}", "LiberationSerif-Regular", "DejaVuSerif", "DejaVuSans"]
    fonts = [f for f in map(_font, stems) if f]
    if len(fonts) < 2:
        raise Unsupported("fonts are not installed")
    return fonts


@lru_cache(4096)
def _outline(stem_fonts_key, char):
    """(contours in em units, advance in em units) for a Unicode character."""
    from fontTools.pens.basePen import BasePen

    class Flat(BasePen):
        """Curves become short straight steps, fine enough to look smooth at any zoom."""

        def __init__(self, gs):
            super().__init__(gs)
            self.out, self.cur = [], []

        def _moveTo(self, p):
            self.cur = [p]

        def _lineTo(self, p):
            self.cur.append(p)

        def _curveToOne(self, a, b, c):
            p0 = self.cur[-1]
            for i in range(1, 9):
                t, u = i / 8, 1 - i / 8
                self.cur.append(tuple(u**3 * p0[k] + 3 * u * u * t * a[k] + 3 * u * t * t * b[k] + t**3 * c[k] for k in (0, 1)))

        def _qCurveToOne(self, a, c):
            p0 = self.cur[-1]
            for i in range(1, 6):
                t, u = i / 5, 1 - i / 5
                self.cur.append(tuple(u * u * p0[k] + 2 * u * t * a[k] + t * t * c[k] for k in (0, 1)))

        def _closePath(self):
            if len(self.cur) > 2:
                self.out.append(self.cur)
            self.cur = []

        _endPath = _closePath

    for font in _face(*stem_fonts_key):
        g = font["cmap"].get(char)
        if g:
            pen = Flat(font["glyphs"])
            font["glyphs"][g].draw(pen)
            em = font["em"]
            return [[(x / em, y / em) for x, y in c] for c in pen.out], font["glyphs"][g].width / em
    raise Unsupported(f"no glyph for U+{char:04X}")


def _fit(contours, box):
    """Stretch an outline to fill a box. Bracket pieces must meet exactly, so their size can't be left to chance."""
    pts = [p for c in contours for p in c]
    if not pts:
        return contours
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    x1, y1 = max(p[0] for p in pts), max(p[1] for p in pts)
    sx, sy = (box[2] - box[0]) / ((x1 - x0) or 1), (box[3] - box[1]) / ((y1 - y0) or 1)
    return [[(box[0] + (x - x0) * sx, box[1] + (y - y0) * sy) for x, y in c] for c in contours]


def _glyph(font, code):
    name = font["name"].lower()
    key = (font["name"], font["bold"], font["italic"])
    if code >= 0xF000 and code <= 0xF0FF:
        code -= 0xF000
    if name in SYMBOL_FONTS and code < 0x100:
        if code == 0xA0:
            code = 0x20
        if code not in SYMBOL:
            raise Unsupported(f"Symbol {code:#x}")
        uni, width, *box = SYMBOL[code]
        greek = 0x370 <= uni <= 0x3FF or uni in (0x2206, 0x2126)
        shapes, _ = _outline(("Times New Roman", key[1], key[2] and greek), LOOKALIKE.get(uni, uni))
        if not greek:
            shapes = _fit(shapes, [v / 1000 for v in box])
        return shapes, width / 1000
    if name.startswith("mt extra"):
        uni = MT_EXTRA.get(code) if code < 0x100 else code
        if not uni:
            raise Unsupported(f"MT Extra {code:#x}")
        if uni == 0x20D7:  # vector arrow, sits above the letter
            return _fit(_outline(("Times New Roman", False, False), 0x2192)[0], (0.03, 0.55, 0.45, 0.72)), 0.48
        return _outline(("Times New Roman", False, False), uni)
    if any(k in name for k in ("fences", "wingdings", "webdings", "marlett", "euclid", "mt tiger", "zapf")) or font["charset"] == 2:
        raise Unsupported(f"font {font['name']}")
    return _outline(key, LOOKALIKE.get(code, code))


# ---------- a small GDI ----------
class Canvas:
    """Follows the drawing state and collects filled shapes in frame coordinates (0..1 on both axes)."""

    def __init__(self, frame):
        self.s = {"wo": (0, 0), "we": (1, 1), "vo": (0.0, 0.0), "ve": (1.0, 1.0), "m": (1, 0, 0, 1, 0, 0), "pos": (0, 0),
                  "font": None, "pen": (0, 1, 0), "brush": None, "color": 0, "align": 0, "extra": 0}
        self.frame, self.stack, self.shapes, self.letters = frame, [], [], 0

    def save(self):
        self.stack.append(dict(self.s))

    def restore(self, n):
        n = len(self.stack) + n if n < 0 else n - 1
        if not 0 <= n < len(self.stack):
            raise Unsupported("bad restore")
        self.s = self.stack[n]
        del self.stack[n:]

    def scale(self):
        s = self.s
        if not s["we"][0] or not s["we"][1]:
            raise Unsupported("empty window")
        return s["ve"][0] / s["we"][0], s["ve"][1] / s["we"][1]

    def at(self, x, y):
        s, (kx, ky), f = self.s, self.scale(), self.frame
        a, b, c, d, e, g = s["m"]
        x, y = a * x + c * y + e, b * x + d * y + g
        return (((x - s["wo"][0]) * kx + s["vo"][0] - f[0]) / f[2], ((y - s["wo"][1]) * ky + s["vo"][1] - f[1]) / f[3])

    def fill(self, contours, color):
        contours = [[self.at(*p) for p in c] for c in contours]
        if any(not (-20 < v < 20) for c in contours for p in c for v in p):
            raise Unsupported("drawing far outside its frame")
        if contours:
            self.shapes.append((color & 0xFFFFFF, contours))

    def line(self, pts):
        style, width, color = self.s["pen"]
        if style & 0xF == 5:
            return
        if style & 0xF not in (0, 6):
            raise Unsupported("dashed line")
        kx, ky = self.scale()
        # A pen of width 0 or 1 means "as thin as the screen allows". Draw that as a fine but visible line.
        # Width is measured in the picture's own units, so lines keep the thickness they have in the slide.
        hair = max(self.frame[2] / abs(kx), self.frame[3] / abs(ky)) / 400
        w = max(width, min(hair, self.hair_limit(ky)) if width <= 1 else 0) / 2
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = math.hypot(x1 - x0, y1 - y0)
            if not n:
                continue
            ux, uy = (x1 - x0) / n * w, (y1 - y0) / n * w
            ex, ey = (ux, uy) if len(pts) > 2 or width > 1 else (0, 0)
            self.fill([[(x0 - ex - uy, y0 - ey + ux), (x1 + ex - uy, y1 + ey + ux), (x1 + ex + uy, y1 + ey - ux),
                        (x0 - ex + uy, y0 - ey - ux)]], color)

    def hair_limit(self, ky):
        f = self.s["font"]
        return abs(f["h"]) / 18 if f else 1e9

    def polygon(self, polys):
        if self.s["brush"] is not None:
            self.fill(polys, self.s["brush"])
        for p in polys:
            self.line([*p, p[0]])

    def text(self, x, y, codes, dx):
        f, s = self.s["font"], self.s
        if not f:
            raise Unsupported("text without a font")
        if s["align"] & 1:
            x, y = s["pos"]
        base = _face("Times New Roman" if f["name"].lower() in SYMBOL_FONTS or f["name"].lower().startswith("mt extra")
                     else f["name"], f["bold"], f["italic"])[0]
        up, down = base["up"] / base["em"], base["down"] / base["em"]
        em = -f["h"] if f["h"] < 0 else f["h"] / (up + down) if f["h"] else 12
        wide = f["w"] / (em * base["avg"] / base["em"]) if f["w"] else 1
        glyphs = [_glyph(f, c) for c in codes]
        if not dx:
            dx = [g[1] * em * wide + s["extra"] for g in glyphs]
        total = sum(dx)
        cos, sin = math.cos(math.radians(f["turn"] / 10)), math.sin(math.radians(f["turn"] / 10))
        # y grows downwards unless the page is flipped
        flip = -1 if self.scale()[1] * s["m"][3] < 0 else 1
        across = {0: 0, 2: -total, 6: -total / 2}.get(s["align"] & 6, 0)
        drop = {0: up * em, 8: -down * em, 24: 0}.get(s["align"] & 24, 0)
        pen = across
        for (shapes, _), step in zip(glyphs, dx):
            out = []
            for c in shapes:
                q = []
                for gx, gy in c:
                    u, v = pen + gx * em * wide, drop - gy * em
                    q.append((x + u * cos + v * sin, y + flip * (-u * sin + v * cos)))
                out.append(q)
            if out:
                self.fill(out, s["color"])
                self.letters += 1
            pen += step
        if s["align"] & 1:
            s["pos"] = (x + total * cos, y - flip * total * sin)


class Slots(list):
    def put(self, v, i=None):
        if i is None:
            i = next((k for k, s in enumerate(self) if s is None), len(self))
        while len(self) <= i:
            self.append(None)
        self[i] = v


def _select(cv, obj):
    kind, v = obj
    if kind in ("font", "pen", "brush"):
        cv.s[kind] = v


def _ellipse(l, t, r, b):  # noqa: E741
    cx, cy, rx, ry = (l + r) / 2, (t + b) / 2, (r - l) / 2, (b - t) / 2
    return [(cx + rx * math.cos(i * math.pi / 24), cy + ry * math.sin(i * math.pi / 24)) for i in range(48)]


def _pie(l, t, r, b, start, end):  # noqa: E741
    """A slice, drawn anticlockwise on screen from one radius to the other."""
    cx, cy, rx, ry = (l + r) / 2, (t + b) / 2, (r - l) / 2 or 1, (b - t) / 2 or 1
    a0, a1 = (math.atan2(-(y - cy) / ry, (x - cx) / rx) for x, y in (start, end))
    if a1 <= a0:
        a1 += 2 * math.pi
    return [(cx, cy)] + [(cx + rx * math.cos(a0 + (a1 - a0) * i / 40), cy - ry * math.sin(a0 + (a1 - a0) * i / 40)) for i in range(41)]


def _box(l, t, r, b):  # noqa: E741
    return [(l, t), (r, t), (r, b), (l, b)]


# Records that change nothing we draw: palettes, background, clipping, comments and so on.
WMF_SKIP = {0x102, 0x104, 0x105, 0x106, 0x107, 0x201, 0x20A, 0x231, 0x234, 0x35, 0x37, 0x139, 0x416, 0x415, 0x12C, 0x149, 0x626, 0x436, 0x103, 0x220}


def draw_wmf(data, box=None):
    """box is the frame in the picture's own units, when the container knows it."""
    if data[:4] == b"\xd7\xcd\xc6\x9a":
        box = struct.unpack_from("<4h", data, 6)
        data = data[22:]
    cv, objs, p, framed = Canvas((0, 0, 1, 1)), Slots(), 18, False

    def frame(x, y, w, h):
        cv.frame, cv.s["ve"], cv.s["vo"] = (0, 0, abs(w), abs(h)), (float(w), float(h)), (0.0, 0.0)
        cv.s["wo"], cv.s["we"] = (x, y), (w, h)

    if box and box[2] != box[0] and box[3] != box[1]:
        frame(box[0], box[1], box[2] - box[0], box[3] - box[1])
        framed = True
    first_ext = True
    while p + 6 <= len(data):
        size, f = struct.unpack_from("<IH", data, p)
        if size < 3 or f == 0:
            break
        a = data[p + 6:p + 2 * size]
        w = struct.unpack(f"<{len(a) // 2}h", a[:len(a) // 2 * 2])
        p += 2 * size
        s = cv.s
        if f in WMF_SKIP:
            continue
        if f == 0x20B:
            s["wo"] = (w[1], w[0])
        elif f == 0x20C:
            s["we"] = (w[1], w[0])
            if first_ext:  # the first window is the whole picture
                if not framed:
                    cv.frame = (0, 0, abs(w[1]), abs(w[0]))
                s["ve"] = (math.copysign(cv.frame[2], w[1]), math.copysign(cv.frame[3], w[0]))
                first_ext, framed = False, True
        elif f == 0x20F:
            s["wo"] = (s["wo"][0] + w[1], s["wo"][1] + w[0])
        elif f == 0x211:
            s["vo"] = (s["vo"][0] + w[1], s["vo"][1] + w[0])
        elif f in (0x410, 0x412):
            yd, yn, xd, xn = w[:4]
            if not xd or not yd:
                raise Unsupported("bad scale")
            k = "we" if f == 0x410 else "ve"
            s[k] = (s[k][0] * xn / xd, s[k][1] * yn / yd)
        elif f == 0x1E:
            cv.save()
        elif f == 0x127:
            cv.restore(w[0])
        elif f == 0x2FB:
            objs.put(("font", {"h": w[0], "w": abs(w[1]), "turn": w[2], "bold": w[4] >= 600, "italic": bool(a[10]),
                               "charset": a[13], "name": a[18:].split(b"\0")[0].decode("latin1")}))
        elif f == 0x2FA:
            objs.put(("pen", (w[0], abs(w[1]), struct.unpack_from("<I", a, 6)[0])))
        elif f == 0x2FC:
            objs.put(("brush", None if w[0] == 1 else struct.unpack_from("<I", a, 2)[0]))
        elif f in (0xF7, 0x6FF, 0x142, 0x1F9):
            objs.put(("other", None))
        elif f == 0x12D:
            if w[0] >= len(objs) or objs[w[0]] is None:
                raise Unsupported("missing object")
            _select(cv, objs[w[0]])
        elif f == 0x1F0:
            if w[0] < len(objs):
                objs[w[0]] = None
        elif f == 0x209:
            s["color"] = struct.unpack_from("<I", a)[0]
        elif f == 0x12E:
            s["align"] = w[0]
        elif f == 0x108:
            s["extra"] = w[0]
        elif f == 0x214:
            s["pos"] = (w[1], w[0])
        elif f == 0x213:
            cv.line([s["pos"], (w[1], w[0])])
            s["pos"] = (w[1], w[0])
        elif f == 0x325:
            cv.line(list(zip(w[1:1 + 2 * w[0]:2], w[2:2 + 2 * w[0]:2])))
        elif f == 0x324:
            cv.polygon([list(zip(w[1:1 + 2 * w[0]:2], w[2:2 + 2 * w[0]:2]))])
        elif f == 0x538:
            n, polys, q = w[0], [], 1 + w[0]
            for c in w[1:1 + n]:
                polys.append(list(zip(w[q:q + 2 * c:2], w[q + 1:q + 1 + 2 * c:2])))
                q += 2 * c
            cv.polygon(polys)
        elif f == 0x61D:  # solid block, used for fraction bars
            rop, (h, wd, y, x) = struct.unpack_from("<I", a)[0], w[2:6]
            if rop not in (0xF00021, 0x42) or (rop == 0xF00021 and s["brush"] is None):
                raise Unsupported("block operation")
            cv.fill([_box(x, y, x + wd, y + h)], 0 if rop == 0x42 else s["brush"])
        elif f == 0x41B:
            cv.polygon([_box(w[3], w[2], w[1], w[0])])
        elif f == 0x418:
            cv.polygon([_ellipse(w[3], w[2], w[1], w[0])])
        elif f == 0x81A:
            cv.polygon([_pie(w[7], w[6], w[5], w[4], (w[3], w[2]), (w[1], w[0]))])
        elif f == 0xA32:
            y, x, n, opt = w[:4]
            q = 8 + (8 if opt & 6 else 0)
            txt = a[q:q + n]
            q += n + (n & 1)
            dx = list(struct.unpack_from(f"<{n}h", a, q)) if len(a) >= q + 2 * n and n else None
            cv.text(x, y, _codes(txt, s["font"]), dx)
        elif f == 0x521:
            n = w[0]
            cv.text(w[-1], w[-2], _codes(a[2:2 + n], s["font"]), None)
        else:
            raise Unsupported(f"WMF record {f:#x}")
    return cv


def _codes(raw, font):
    if font and (font["name"].lower() in SYMBOL_FONTS or font["name"].lower().startswith("mt extra") or font["charset"] == 2):
        return list(raw)
    return [ord(c) for c in raw.decode("cp1252", "replace") if c != "\0"] if raw else []


EMF_SKIP = {13, 16, 17, 18, 19, 20, 21, 23, 25, 28, 29, 30, 48, 49, 50, 51, 52, 58, 65, 66, 67, 68, 69, 70, 73, 75, 98, 99, 115}


def draw_emf(data):
    if len(data) < 88 or data[40:44] != b" EMF":
        raise Unsupported("not an EMF")
    fr = struct.unpack_from("<4i", data, 24)
    px, py, mx, my = struct.unpack_from("<4i", data, 72)
    if not (px and py and mx and my) or fr[2] <= fr[0] or fr[3] <= fr[1]:
        raise Unsupported("odd header")
    dx_, dy_ = px / (mx * 100), py / (my * 100)
    cv = Canvas((fr[0] * dx_, fr[1] * dy_, (fr[2] - fr[0]) * dx_, (fr[3] - fr[1]) * dy_))
    objs, p, mode = {}, 0, 1

    def pts16(o, n):
        v = struct.unpack_from(f"<{2 * n}h", a, o)
        return list(zip(v[::2], v[1::2]))

    def pts32(o, n):
        v = struct.unpack_from(f"<{2 * n}i", a, o)
        return list(zip(v[::2], v[1::2]))

    while p + 8 <= len(data):
        t, size = struct.unpack_from("<II", data, p)
        if size < 8 or t == 14:
            break
        a = data[p + 8:p + size]
        p += size
        s = cv.s
        if t == 17:
            mode = struct.unpack_from("<I", a)[0]
            if mode not in (1, 7, 8):
                raise Unsupported("map mode")
        elif t == 1 or t in EMF_SKIP:
            continue
        elif t in (9, 10, 11, 12):
            v = struct.unpack_from("<2i", a)
            if mode != 1 or t in (10, 12):
                s[{9: "we", 10: "wo", 11: "ve", 12: "vo"}[t]] = v
        elif t in (31, 32):
            xn, xd, yn, yd = struct.unpack_from("<4i", a)
            k = "ve" if t == 31 else "we"
            s[k] = (s[k][0] * xn / (xd or 1), s[k][1] * yn / (yd or 1))
        elif t == 33:
            cv.save()
        elif t == 34:
            cv.restore(struct.unpack_from("<i", a)[0])
        elif t in (35, 36):
            m = struct.unpack_from("<6f", a)
            how = struct.unpack_from("<I", a, 24)[0] if t == 36 else 4
            o = s["m"]
            mul = lambda q, r: (q[0] * r[0] + q[1] * r[2], q[0] * r[1] + q[1] * r[3], q[2] * r[0] + q[3] * r[2],  # noqa: E731
                                q[2] * r[1] + q[3] * r[3], q[4] * r[0] + q[5] * r[2] + r[4], q[4] * r[1] + q[5] * r[3] + r[5])
            s["m"] = (1, 0, 0, 1, 0, 0) if how == 1 else mul(m, o) if how == 2 else mul(o, m) if how == 3 else m
        elif t == 82:
            i, h, w, esc, _, wt = struct.unpack_from("<I5i", a)
            objs[i] = ("font", {"h": h, "w": abs(w), "turn": esc, "bold": wt >= 600, "italic": bool(a[24]), "charset": a[27],
                                "name": a[32:96].decode("utf-16le", "ignore").split("\0")[0]})
        elif t == 38:
            i, st, w, _, c = struct.unpack_from("<IIiiI", a)
            objs[i] = ("pen", (st, abs(w), c))
        elif t == 95:
            i, _, _, _, _, st, w, bs, c = struct.unpack_from("<9I", a)
            objs[i] = ("pen", (st & 0xF, w if st & 0x10000 else 1, c))
        elif t == 39:
            i, st, c = struct.unpack_from("<3I", a)
            objs[i] = ("brush", None if st == 1 else c)
        elif t == 37:
            i = struct.unpack_from("<I", a)[0]
            if i & 0x80000000:
                stock = {0: ("brush", 0xFFFFFF), 1: ("brush", 0xC0C0C0), 2: ("brush", 0x808080), 3: ("brush", 0x404040),
                         4: ("brush", 0), 5: ("brush", None), 6: ("pen", (0, 1, 0xFFFFFF)), 7: ("pen", (0, 1, 0)), 8: ("pen", (5, 0, 0))}
                _select(cv, stock.get(i & 0xFF, ("other", None)))
            elif i in objs:
                _select(cv, objs[i])
            else:
                raise Unsupported("missing object")
        elif t == 40:
            objs.pop(struct.unpack_from("<I", a)[0], None)
        elif t == 24:
            s["color"] = struct.unpack_from("<I", a)[0]
        elif t == 22:
            s["align"] = struct.unpack_from("<I", a)[0]
        elif t == 27:
            s["pos"] = struct.unpack_from("<2i", a)
        elif t == 54:
            q = struct.unpack_from("<2i", a)
            cv.line([s["pos"], q])
            s["pos"] = q
        elif t in (3, 4, 86, 87):
            n = struct.unpack_from("<I", a, 16)[0]
            pts = (pts32 if t < 5 else pts16)(20, n)
            cv.polygon([pts]) if t in (3, 86) else cv.line(pts)
        elif t in (7, 8, 90, 91):
            k = struct.unpack_from("<I", a, 16)[0]
            counts, o, polys = struct.unpack_from(f"<{k}I", a, 24), 24 + 4 * k, []
            for n in counts:
                polys.append((pts32 if t < 9 else pts16)(o, n))
                o += n * (8 if t < 9 else 4)
            if t in (8, 91):
                cv.polygon(polys)
            else:
                for q in polys:
                    cv.line(q)
        elif t == 43:
            cv.polygon([_box(*struct.unpack_from("<4i", a))])
        elif t == 42:
            cv.polygon([_ellipse(*struct.unpack_from("<4i", a))])
        elif t in (83, 84):
            x, y, n, o, opt = struct.unpack_from("<iiIII", a, 28)
            od = struct.unpack_from("<I", a, 64)[0]
            if opt & 0x10:
                raise Unsupported("glyph numbers")
            if n:
                raw = a[o - 8:o - 8 + n * (2 if t == 84 else 1)]
                codes = list(struct.unpack(f"<{n}H", raw)) if t == 84 else _codes(raw, s["font"])
                dx = None
                if od:
                    step = 2 if opt & 0x2000 else 1
                    dx = list(struct.unpack_from(f"<{n * step}i", a, od - 8))[::step]
                cv.text(x, y, codes, dx)
        elif t == 108:
            x, y, n, opt = struct.unpack_from("<iiII", a)
            o = 28 + (0 if opt & 0x100 else 16)
            codes = list(a[o:o + n]) if opt & 0x200 else list(struct.unpack_from(f"<{n}H", a, o))
            cv.text(x, y, codes, None)
        else:
            raise Unsupported(f"EMF record {t}")
    return cv


def _keep_inside(cv):
    """Some re-saved pictures claim a frame that their contents don't fit. Squeeze the contents back into it."""
    for axis in (0, 1):
        vals = [p[axis] for _, cs in cv.shapes for c in cs for p in c]
        lo, hi = min(0, *vals), max(1, *vals)
        if lo < -0.35 or hi > 1.35:
            k = hi - lo
            for i, (color, cs) in enumerate(cv.shapes):
                cv.shapes[i] = (color, [[((x - lo) / k, y) if axis == 0 else (x, (y - lo) / k) for x, y in c] for c in cs])


# ---------- output ----------
def to_emf(cv, width, height):
    """Write the shapes as an EMF of plain polygons. width and height are in 1/100 mm. No fonts involved."""
    n = 30000
    big = max(width, height)
    W, H = max(1, round(n * width / big)), max(1, round(n * height / big))
    recs, color = [], None

    def rec(t, body=b""):
        recs.append(struct.pack("<II", t, 8 + len(body)) + body)

    dev, mm = (n * 2, n * 2), (max(1, round(big * 2 / 100)),) * 2
    rec(17, struct.pack("<I", 8))
    rec(10, struct.pack("<2i", 0, 0))
    rec(9, struct.pack("<2i", W, H))
    rec(12, struct.pack("<2i", 0, 0))
    # Page pixels are tied to millimetres through the header, so work out the frame in those pixels.
    vw, vh = round(width / 100 * dev[0] / mm[0]), round(height / 100 * dev[1] / mm[1])
    rec(11, struct.pack("<2i", max(1, vw), max(1, vh)))
    rec(19, struct.pack("<I", 1))
    rec(37, struct.pack("<I", 0x80000008))
    for c, contours in cv.shapes:
        if c != color:
            if color is not None:
                rec(37, struct.pack("<I", 0x80000004))
                rec(40, struct.pack("<I", 1))
            rec(39, struct.pack("<4I", 1, 0, c, 0))
            rec(37, struct.pack("<I", 1))
            color = c
        pts = [[(round(x * W), round(y * H)) for x, y in q] for q in contours]
        flat = [v for q in pts for xy in q for v in xy]
        xs, ys = flat[::2], flat[1::2]
        total = len(xs)
        wide = min(flat) < -32768 or max(flat) > 32767
        rec(8 if wide else 91, struct.pack("<4i2I", min(xs), min(ys), max(xs), max(ys), len(pts), total)
            + struct.pack(f"<{len(pts)}I", *map(len, pts)) + struct.pack(f"<{2 * total}{'i' if wide else 'h'}", *flat))
    rec(14, struct.pack("<3I", 0, 16, 20))
    body = b"".join(recs)
    head = struct.pack("<II4i4iIIIIHHIII2i2i", 1, 88, 0, 0, vw, vh, 0, 0, round(width), round(height), 0x464D4520, 0x10000,
                       88 + len(body), len(recs) + 1, 2, 0, 0, 0, 0, *dev, *mm)
    return head + body


def redraw(data, box=None, size=None):
    """
    Returns a font-free EMF, or None when the picture has no text or can't be drawn faithfully.
    size is (width, height) in 1/100 mm; without it, the picture's own size is used.
    """
    try:
        if len(data) > 400_000:
            return None
        if data[:4] == b"\x01\0\0\0" and data[40:44] == b" EMF":
            cv = draw_emf(data)
            fr = struct.unpack_from("<4i", data, 24)
            size = size or (fr[2] - fr[0], fr[3] - fr[1])
        elif data[:4] == b"\xd7\xcd\xc6\x9a" or data[:4] in (b"\x01\0\x09\0", b"\x02\0\x09\0"):
            cv = draw_wmf(data, box)
            if not size and data[:4] == b"\xd7\xcd\xc6\x9a":
                l, t, r, b, inch = struct.unpack_from("<4hH", data, 6)  # noqa: E741
                size = (abs(r - l) * 2540 / (inch or 1440), abs(b - t) * 2540 / (inch or 1440))
            size = size or (cv.frame[2] * 2540 / 1440, cv.frame[3] * 2540 / 1440)
        else:
            return None
        if not cv.letters or size[0] < 1 or size[1] < 1:
            return None
        _keep_inside(cv)
        return to_emf(cv, *size)
    except Exception:  # damaged or exotic: the original picture is still there, so nothing is lost
        return None
