# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""Pre-rendered 1:1 Nikon-style modal dialog sprite (256x48, 16-color indexed).

render(image) draws it at build time like the camera's own message boxes: a square black
box with a thin grey frame, a white hourglass and white text in the camera's own UI font
(photo/font_raster.py), anti-aliased over 13 white levels. English only, so one sprite
serves every menu language. The pre-rendered sprite below stays as the fallback when
the firmware image is not at hand.
"""
import base64
import struct
import zlib

# A dedicated read-only 48 KiB OpenVG image. Do not alias the mutable picker.
WIDTH, HEIGHT = 256, 48
POS_X, POS_Y = (720 - WIDTH) // 2, (480 - HEIGHT) // 2

# 16-entry palette: each u32 is Y | (Cb << 8) | (Cr << 16) | (Alpha << 24) in BT.601 studio swing.
PALETTE = (
    0x00808010, 0xB0808010, 0xFF80808A, 0xFF808040,
    0xF2808025, 0xF5808040, 0xF880805F, 0xFA80807E,
    0xFC80809D, 0xFE8080BA, 0xFF8080D2, 0xFF8080E2,
    0xF88D6650, 0xFC975276, 0xFFA04099, 0xFFA238B1,
)

_DATA_B64 = (
    'eNrtmL9um0AYwMkbxHmDNG/Q9g0KBhs3XnDVKqtbNfLqqV6ZykojEdaoisyKbcytHSN5yVwvzPbi'
    '0Qn5Djg4hM82CulVrT+hE3dw/O6+f3ecINQ4iiAItVccpSYcn77hKCdHx69FjnJ2dPqOJ//tyYF/'
    '4P81/CBMhQt/lfFbjB7db3TtZ/2l+Kwe5oCuTS6qtf/dY0yfZdP3EBEbV90cUU9Gk74TP502okYZ'
    'v+EkX+jt5X/rmH+etdwOQXwHiu8ZBiFFy+4lEVmW5V9b1vS5/GCOy4L2k1kDBQEFi6yhIRHgY1sA'
    'ztzE1zqfUacj7Rd/2PGCJYMP7ueQJg1Rz7fyoRfaO/4f22CEGZN/A2p01Rfkr8LFgjY/IC8o/qSZ'
    '4/9QwChSlfz78PciH/w5Pvhayteb4giGg+o7/L8UXwzn67z70XzTEDO+2cPtkR62+n85/kMYzot8'
    'PDfATlSK3zdwNurbldof58B2kY/jvwlM1SV61hyYeTyESvm/wvA9S/83SDVBybZlfQK+6EsQjpE2'
    'quW3WHx/SunfFj0FwOMmi+8rmG9Xov/ou7rtZvyujdGo7sms/O/j0rTL+9+MNf8GxQfTw81UxhGp'
    'bfR/L3p5UDr+HtjxR/Eh+iAZ3n5wYl1s0P/IIIMowQ/C84Cdfyg+NOuXYBODLMMFvokuO1dIIXzN'
    'keJrK3+9jNeAnXyc+sjKEBU0H7sCOACUhkj4OpLja/v6A7l/NduD78Xfidx/rG7k96foWhJLzf9+'
    'HoUgtd+i9hwN0e2R+4+om7bLvpzwRyX3YwX+arkAoRxAH2aigB6sRK4GWtr+JXKviTyOcvSz+Mn+'
    'r72zp9agKl9j/ihR97+8//9TfD7/f3dEWnz4h//vA///4vM+f+R9/sr7/FngfP7+BP/dM+4='
)


TEXT = 'Applying LUT...'
TEXT_PX = 26                 # maximum em height, limited by the measured glyph widths
BOX_ALPHA = 0xE0
FRAME_Y = 0xA0               # light grey frame, like the stock back button outline
AA_LEVELS = 13               # palette 3..15: white over the box, coverage 1/13..13/13
WHITE_Y = 0xEB
BLACK_Y = 0x10


def _ycc(y, alpha):
    return y | (0x80 << 8) | (0x80 << 16) | (alpha << 24)


def stock_palette():
    pal = [0, _ycc(BLACK_Y, BOX_ALPHA), _ycc(FRAME_Y, 0xFF)]
    for k in range(1, AA_LEVELS + 1):
        t = k / AA_LEVELS
        pal.append(_ycc(round(BLACK_Y + t * (WHITE_Y - BLACK_Y)), round(BOX_ALPHA + t * (0xFF - BOX_ALPHA))))
    return tuple(pal)


def _hourglass(x0, y0):
    """Outline hourglass (glass with a hole) and the sand heap, as polygons in pixels."""
    w, h, cap = 22, 32, 3
    cx = x0 + w / 2
    top, bot = y0 + cap, y0 + h - cap
    mid = y0 + h / 2
    neck, t = 2.0, 2.2
    outer = [(x0 + 1, top), (x0 + w - 1, top), (cx + neck + t / 2, mid), (x0 + w - 1, bot),
             (x0 + 1, bot), (cx - neck - t / 2, mid)]
    inner = [(x0 + 1 + t, top), (cx - neck + 0.3, mid), (x0 + 1 + t, bot), (x0 + w - 1 - t, bot),
             (cx + neck - 0.3, mid), (x0 + w - 1 - t, top)]
    caps = [[(x0 - 1, y0), (x0 + w + 1, y0), (x0 + w + 1, top), (x0 - 1, top)],
            [(x0 - 1, bot), (x0 + w + 1, bot), (x0 + w + 1, y0 + h), (x0 - 1, y0 + h)]]
    sand = [(cx, bot - 7), (x0 + w - 3.5, bot), (x0 + 3.5, bot)]
    trickle = [(cx - 0.8, mid), (cx + 0.8, mid), (cx + 0.8, bot - 6), (cx - 0.8, bot - 6)]
    return [outer, inner] + caps + [sand, trickle]


def render(image):
    """(sprite bytes, palette tuple) for the dialog drawn with the camera's font from IMAGE."""
    from ...platform.fonts import HANS_FONT
    from . import font_raster as art
    S = art.SAMPLES
    side, space = 0.06 * art.EM_SIZE, 0.28 * art.EM_SIZE
    glyphs, pen = [], 0.0
    for ch in TEXT:
        glyph, _advance = art._glyph(image, HANS_FONT, ch)
        xs = [x for contour in glyph.contours for x, _y, _on in contour]
        if not xs:
            pen += space
            continue
        lo, hi = min(xs), max(xs)
        glyphs.append((pen + side - lo, glyph))
        pen += hi - lo + 2 * side
    icon_w, gap = 22, 14
    scale = min(TEXT_PX / art.EM_SIZE, (WIDTH - icon_w - gap - 24) / max(pen, 1))
    text_w = pen * scale
    left = (WIDTH - (icon_w + gap + text_w)) / 2
    text_x = left + icon_w + gap
    baseline = HEIGHT / 2 + 0.36 * art.EM_SIZE * scale
    polys = []
    for gx, glyph in glyphs:
        for contour in glyph.contours:
            pts = art._flatten(contour)
            if pts:
                polys.append([((text_x + (gx + x) * scale) * S, (baseline - y * scale) * S) for x, y in pts])
    for poly in _hourglass(round(left), round(HEIGHT / 2 - 16)):
        polys.append([(x * S, y * S) for x, y in poly])
    cover = art._fill(art._edges(polys), WIDTH, HEIGHT)
    full = S * S
    idx = bytearray(WIDTH * HEIGHT)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            edge = min(x, y, WIDTH - 1 - x, HEIGHT - 1 - y)
            corner = (x in (0, WIDTH - 1)) and (y in (0, HEIGHT - 1))
            if corner:
                v = 0
            elif edge < 2:
                v = 2
            else:
                level = round(min(cover[y * WIDTH + x], full) * AA_LEVELS / full)
                v = 2 + level if level else 1
            idx[y * WIDTH + x] = v
    out = bytearray(WIDTH * HEIGHT // 2)
    for i in range(0, WIDTH * HEIGHT, 2):
        out[i // 2] = idx[i] | (idx[i + 1] << 4)
    return bytes(out), stock_palette()


def palette_bytes(palette=PALETTE):
    return struct.pack(f"<{len(palette)}I", *palette)


def sprite_bytes():
    raw = zlib.decompress(base64.b64decode(_DATA_B64))
    assert len(raw) == (WIDTH * HEIGHT) // 2
    return raw


def sprite_and_palette(image=None):
    """(sprite bytes, palette bytes): stock-font render when IMAGE is given, fallback otherwise."""
    if image is None:
        return sprite_bytes(), palette_bytes()
    sprite, palette = render(image)
    return sprite, palette_bytes(palette)


def rgba_pixels(image=None):
    """Pre-render the indexed sprite into an immutable OpenVG RGBA8888 image."""
    sprite, palette = sprite_and_palette(image)
    colors = []
    for y, cb, cr, alpha in struct.iter_unpack('<4B', palette):
        if not alpha:
            colors.append(bytes(4))
            continue
        # BT.601 studio swing, with straight alpha as used by the ready badge.
        luma = (y - 16) * 298
        u, v = cb - 128, cr - 128
        rgb = (luma + 409 * v, luma - 100 * u - 208 * v, luma + 516 * u)
        colors.append(bytes(max(0, min(255, (value + 128) >> 8)) for value in rgb) + bytes([alpha]))
    pairs = [colors[i & 15] + colors[i >> 4] for i in range(256)]
    return b''.join(pairs[i] for i in sprite)
