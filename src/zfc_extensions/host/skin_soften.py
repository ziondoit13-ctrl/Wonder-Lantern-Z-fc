# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host reference model for in-camera Portrait Skin Softening (F5).

Ported bit-for-bit from WonderLantern Z5 skin_softening/f5_core.h (B84).
4x4 block means -> multi-pass 4-neighbour edge-preserving smoothing ->
bilinearly upsampled delta weighted by a feathered ellipse and pixel gradient gate.
"""

LEVELS = ('OFF', 'Low', 'Mid', 'Strong')

# Level -> (passes, thr, k) matching Z5 f5_soften.inc
LEVEL_PARAMS = {
    1: (2, 18, 160),   # Low
    2: (2, 23, 216),   # Mid
    3: (3, 27, 256),   # Strong
}

F5_BLOCK = 4
F5_MAX_W = 1024
F5_SCRATCH = 0x4000
F5_HALO = 16
F5_MS_PER_MPX = 474
F5_BUDGET = 255_000_000
F5_MAX_FACES = 4


def _div24(n):
    return (n * 43691) >> 20


def f5_scratch_bytes(w, passes):
    cw = (((w + 3) >> 2) + 3) & ~3
    fw = (w + 3) & ~3
    return (2 * passes + 3) * cw + passes * 3 * cw + 4 * cw + 4 * fw + fw + 3 * fw


def f5_same_ratio(w, h, other_w, other_h):
    """Check aspect ratio agreement within 2%."""
    a = w * other_h
    b = h * other_w
    return 50 * abs(a - b) < b


def f5_pick(width, height, x0, x1, y0, y1, budget):
    """Select the largest scale in 100..75% fitting F5_MAX_W and budget."""
    if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0 or x1 > width or y1 > height or (width & 3):
        return None
    for scale in range(100, 74, -1):
        bw = ((x1 - x0) * scale) // 100
        bh = ((y1 - y0) * scale) // 100
        x = (x0 + x1 - bw) >> 1
        y = (y0 + y1 - bh) >> 1
        left = (x - F5_HALO) & ~3 if x - F5_HALO > 0 else 0
        top = y - F5_HALO if y - F5_HALO > 0 else 0
        right = (x + bw + F5_HALO + 3) & ~3
        bottom = y + bh + F5_HALO
        if right > width:
            right = width
        if bottom > height:
            bottom = height
        w = right - left
        h = bottom - top
        if w > F5_MAX_W or w < 4 or h < 4 or bw < 4 or bh < 4:
            continue
        cost = w * h * F5_MS_PER_MPX
        if cost > budget:
            continue
        s = (1 << 25) // bw
        t = (1 << 25) // bh
        ell = dict(
            x0=x - left, x1=x - left + bw,
            y0=y - top, y1=y - top + bh,
            s=s, u0=-(((bw - 1) * s) >> 1),
            t=t, v0=-(((bh - 1) * t) >> 1),
        )
        return dict(left=left, top=top, w=w, h=h, scale=scale, cost=cost, ell=ell)
    return None


def f5_region(luma, base, pitch, w, h, ell, passes, thr, k):
    """Apply F5 skin softening in place to one face region of luma. Returns changed pixel count."""
    if w < 4 or h < 4 or w > F5_MAX_W or (w & 3) or (pitch & 3) or (base & 3):
        return 0
    if passes < 1 or passes > 3 or f5_scratch_bytes(w, passes) > F5_SCRATCH:
        return 0

    if base < 0 or pitch < w or base + (h - 1) * pitch + w > len(luma):
        return 0
    import numpy as np

    plane = np.ndarray((h, w), np.uint8, buffer=luma, offset=base, strides=(pitch, 1))
    raw = plane.astype(np.int32)
    # Replicate the last row when a 4x4 cell extends below the face region.
    sh, sw = (h + 3) >> 2, w >> 2
    padded = np.pad(raw, ((0, (-h) % 4), (0, 0)), mode='edge')
    total = padded.reshape(sh, 4, sw, 4).sum(axis=(1, 3), dtype=np.int32)
    orig = (total + 8) >> 4
    cur = orig
    for _ in range(passes):
        pad = np.pad(cur, 1, mode='edge')
        acc = np.zeros_like(cur)
        for nb in (pad[:-2, 1:-1], pad[2:, 1:-1], pad[1:-1, :-2], pad[1:-1, 2:]):
            diff = nb - cur
            acc += np.where(np.abs(diff) <= thr, diff, 0)
        cur = cur + np.sign(acc) * ((np.abs(acc) + 2) >> 2)
    delta = cur - orig

    # Only interior pixels are candidates. Each forward difference is used
    # by up to nine of them, so compute it just once on the original pixels.
    x0, x1 = max(1, ell['x0']), min(w - 1, ell['x1'])
    y0, y1 = max(1, ell['y0']), min(h - 1, ell['y1'])
    if x1 <= x0 or y1 <= y0 or not delta.any():
        return 0
    grad = np.maximum(np.abs(np.diff(raw, axis=0, append=raw[-1:])),
                      np.abs(np.diff(raw, axis=1, append=raw[:, -1:])))
    horiz = np.maximum(np.maximum(grad[:, :-2], grad[:, 1:-1]), grad[:, 2:])
    edge = np.maximum(np.maximum(horiz[:-2], horiz[1:-1]), horiz[2:])
    gate = np.clip(44 - edge[y0-1:y1-1, x0-1:x1-1], 0, 24)
    if not gate.any():
        return 0

    xs, ys = np.arange(x0, x1, dtype=np.int32), np.arange(y0, y1, dtype=np.int32)
    u = (ell['u0'] + (xs - ell['x0']) * ell['s']) >> 12
    v = (ell['v0'] + (ys - ell['y0']) * ell['t']) >> 12
    r2 = (u * u + (v * v)[:, None]) >> 12
    alpha = np.clip(((4096 - r2) * 8000) >> 16, 0, 255)
    op = _div24(alpha * gate + 12)

    def coords(index, limit):
        q = 2 * index + 1 - F5_BLOCK + 8
        base = (q >> 3) - 1
        return np.maximum(base, 0), np.minimum(base + 1, limit - 1), q & 7

    left, right, fx = coords(xs, sw)
    top, bottom, fy = coords(ys, sh)
    horizontal = delta[:, left] * (8 - fx) + delta[:, right] * fx
    lin = horizontal[top] * (8 - fy[:, None]) + horizontal[bottom] * fy[:, None]
    # Both signed interpolation and the strength adjustment round away from zero.
    mag = (np.abs(lin) + 32) >> 6
    adj = np.sign(lin) * ((mag * op * k + 32768) >> 16)
    region = raw[y0:y1, x0:x1]
    out = np.clip(region + adj, 0, 255)
    plane[y0:y1, x0:x1] = out
    return int(np.count_nonzero(out != region))


def map_face_boxes(gw, gh, faces, width, height):
    """Map detector-grid faces [(cx, cy, w, h), ...] to image coordinates [(x0, x1, y0, y1), ...]."""
    if gw <= 0 or gh <= 0 or gw > 4096 or gh > 4096:
        return []
    if not f5_same_ratio(width, height, gw, gh):
        return []
    out = []
    for cx, cy, fw, fh in faces[:F5_MAX_FACES]:
        if fw <= 0 or fh <= 0 or cx < 0 or cy < 0 or cx >= gw or cy >= gh:
            continue
        # Clip both ends independently, as in map_boxes in the C payload.
        left, top = cx - (fw >> 1), cy - (fh >> 1)
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(gw, left + fw), min(gh, top + fh)
        ix0 = (x0 * width) // gw
        ix1 = min(width, (x1 * width + gw - 1) // gw)
        iy0 = (y0 * height) // gh
        iy1 = min(height, (y1 * height + gh - 1) // gh)
        if ix1 - ix0 < 4 or iy1 - iy0 < 4:
            continue
        out.append((ix0, ix1, iy0, iy1))
    return out


def skin_soften_plane(luma, width, height, pitch, level, gw, gh, faces):
    """Apply F5 skin softening to all detected human faces on a luma plane."""
    if level not in LEVEL_PARAMS or width <= 0 or height <= 0 or pitch < width or (pitch & 3):
        return 0, 0
    if len(luma) < (height - 1) * pitch + width:
        return 0, 0
    passes, thr, k = LEVEL_PARAMS[level]
    boxes = map_face_boxes(gw, gh, faces, width, height)
    budget = F5_BUDGET
    changed = 0
    done = 0
    for x0, x1, y0, y1 in boxes:
        pk = f5_pick(width, height, x0, x1, y0, y1, budget)
        if pk is None:
            continue
        base = pk['top'] * pitch + pk['left']
        changed += f5_region(luma, base, pitch, pk['w'], pk['h'], pk['ell'], passes, thr, k)
        budget -= pk['cost']
        done += 1
    return done, changed
