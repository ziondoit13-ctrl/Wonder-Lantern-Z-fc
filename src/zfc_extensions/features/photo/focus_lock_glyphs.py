"""Build-time rectangle-run glyph atlas for focus distance readout on Nikon Z fc."""
import math
import struct

from . import font_raster as art
from ...platform.fonts import HANS_FONT

TEXT_PX = 24
HEIGHT = 24
EM, ASCENT = art.EM_SIZE, art.ASCENT
S = art.SAMPLES
CHARS = '0123456789.m'


def _char(image, ch):
    glyph, advance = art._glyph(image, HANS_FONT, ch)
    scale = TEXT_PX / EM * S
    pen = 1 * S
    polys = [[(pen + x * scale, (ASCENT - y) * scale - 1 * S) for x, y in art._flatten(c)] for c in glyph.contours]
    w = int(advance * TEXT_PX / EM + 2.999)
    if ch == '.':
        xs = [x for poly in polys for x, _ in poly]
        shift = min(xs) - 1 * S
        polys = [[(x - shift, y) for x, y in poly] for poly in polys]
        w = int((max(xs) - shift) / S + 2.999)
    return w, art._edges(polys)


def _ring(cx, cy, rx, ry, t, steps=40):
    outer = [(cx + (rx + t / 2) * math.cos(2 * math.pi * k / steps), cy + (ry + t / 2) * math.sin(2 * math.pi * k / steps))
             for k in range(steps)]
    inner = [(cx + (rx - t / 2) * math.cos(-2 * math.pi * k / steps), cy + (ry - t / 2) * math.sin(-2 * math.pi * k / steps))
             for k in range(steps)]
    return [outer, inner]


def _infinity():
    w, t = 24, 2.2 * S
    polys = _ring(7 * S, 12 * S, 5.2 * S, 4.2 * S, t) + _ring(17 * S, 12 * S, 5.2 * S, 4.2 * S, t)
    return w, art._edges(polys)


def _flower():
    w = 20
    s = S
    head = [(4 * s, 4 * s), (7 * s, 8 * s), (10 * s, 3 * s), (13 * s, 8 * s), (16 * s, 4 * s),
            (16 * s, 10 * s), (14.5 * s, 13 * s), (10 * s, 14.5 * s), (5.5 * s, 13 * s), (4 * s, 10 * s)]
    stem = [(9.2 * s, 14 * s), (10.8 * s, 14 * s), (10.8 * s, 22 * s), (9.2 * s, 22 * s)]
    left = [(9.5 * s, 21 * s), (4 * s, 15.5 * s), (5.5 * s, 15.5 * s), (9.5 * s, 18.5 * s)]
    right = [(10.5 * s, 21 * s), (16 * s, 15.5 * s), (14.5 * s, 15.5 * s), (10.5 * s, 18.5 * s)]
    return w, art._edges([head, stem, left[::-1], right])


def _mask(edges, width, height):
    cover = art._fill(edges, width, height)
    return [c * 2 >= S * S for c in cover]


def _runs(mask, width, height):
    out = []
    for y in range(height):
        x = 0
        while x < width:
            if mask[y * width + x]:
                x0 = x
                while x < width and mask[y * width + x]:
                    x += 1
                out.append((x0, y, x - x0))
            else:
                x += 1
    rects = []
    for x0, y, n in out:
        for r in rects:
            if r[0] == x0 and r[2] == n and r[1] + r[3] == y:
                r[3] += 1
                break
        else:
            rects.append([x0, y, n, 1])
    return [tuple(r) for r in rects]


def glyphs(image):
    out = []
    for item in list(CHARS) + ['inf', 'flower']:
        w, edges = _infinity() if item == 'inf' else _flower() if item == 'flower' else _char(image, item)
        bw = w + 2
        m = _mask(edges, bw, HEIGHT)
        edge = [not m[y * bw + x] and any(0 <= x + dx < bw and 0 <= y + dy < HEIGHT and m[(y + dy) * bw + x + dx]
                                          for dx in (-1, 0, 1) for dy in (-1, 0, 1))
                for y in range(HEIGHT) for x in range(bw)]
        out.append((w, _runs(edge, bw, HEIGHT), _runs(m, bw, HEIGHT)))
    return out


def place(plan):
    table = []
    for w, dark, white in glyphs(plan.image):
        runs = b''.join(struct.pack('<BBBB', x, y, n, h) for x, y, n, h in dark + white)
        table.append(struct.pack('<IHHHH', plan.alloc(runs), len(white), len(dark), w, 0))
    return plan.alloc(b''.join(table))
