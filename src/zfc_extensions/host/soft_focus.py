# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""Host reference model for in-camera Soft Focus (White Mist / Black Mist).

Ported bit-for-bit from WonderLantern Z5 soft_focus/soft_core.h (B109-B110).
Every integer operation matches the ARM Thumb-2 C payload in modules/soft_focus.
"""

STYLE_OFF, STYLE_WHITE, STYLE_BLACK = 0, 1, 2
STYLES = ('OFF', 'White Mist', 'Black Mist')
LEVELS = ('Low', 'Mid', 'Strong')

SOFT_T_HI = 176
SOFT_GRID_MAX = 76800    # u16 grid entries: 320 x 240
SOFT_SIDE_MAX = 512      # max gw, gh
SOFT_W_MAX = 6144
SOFT_MEM_BYTES = 0x29000  # 164 KiB pool allocation

# Strength k (Q8) indexed by [style][level]: White (51/90/128), Black (96/160/224)
STRENGTH_K = {
    STYLE_WHITE: (51, 90, 128),
    STYLE_BLACK: (96, 160, 224),
}


def soft_plan(width):
    """Plane width -> (lb, passes, step, n) matching soft_core.h soft_plan."""
    lb = 5
    while lb and (width >> lb) < 150:
        lb -= 1
    gw = width >> lb
    passes = (gw * gw * 118 + (1 << 19)) >> 20
    if passes == 0:
        passes = 1
    cell = 1 << lb
    step = cell >> 3
    if step == 0:
        step = 1
    n = 8 if cell >= 8 else cell
    return lb, passes, step, n


def soft_acc(acc, row, width, lb, step, n, black):
    """Accumulate one sampled luma row into acc[gw]."""
    gw = (width + (1 << lb) - 1) >> lb
    for g in range(gw):
        x = (g << lb) + (step >> 1)
        total = 0
        for _ in range(n):
            v = row[x if x < width else width - 1]
            if black:
                v = ((v - SOFT_T_HI) * 826) >> 8
                if v < 0:
                    v = 0
                elif v > 255:
                    v = 255
            total += v
            x += step
        acc[g] += total


def soft_cell(acc, gw, n):
    """Convert accumulated grid row to Q4 u16 values and clear acc."""
    sh = 0
    while (1 << sh) < n:
        sh += 1
    sh <<= 1
    out = [0] * gw
    for g in range(gw):
        out[g] = ((acc[g] << 4) >> sh) & 0xFFFF
        acc[g] = 0
    return out


def soft_blur(grid, gw, gh, passes):
    """Separable [1 2 1] box blur (edges repeated) in place on flat grid[gh * gw]."""
    for y in range(gh):
        base = y * gw
        for _ in range(passes):
            tmp = grid[base:base + gw]
            for x in range(gw):
                a = tmp[x - 1 if x > 0 else 0]
                c = tmp[x + 1 if x + 1 < gw else gw - 1]
                grid[base + x] = ((a + 2 * tmp[x] + c + 2) >> 2) & 0xFFFF
    for x in range(gw):
        for _ in range(passes):
            tmp = [grid[y * gw + x] for y in range(gh)]
            for y in range(gh):
                a = tmp[y - 1 if y > 0 else 0]
                c = tmp[y + 1 if y + 1 < gh else gh - 1]
                grid[y * gw + x] = ((a + 2 * tmp[y] + c + 2) >> 2) & 0xFFFF


def soft_coord(v, lb, gn):
    """Bilinear grid index and 8-bit fraction packed as (i | (f << 16))."""
    c = (((2 * v + 1) << 7) >> lb) - 128
    if c < 0:
        c = 0
    i = c >> 8
    f = c & 255
    if i >= gn - 1:
        i = gn - 1
        f = 0
    return i | (f << 16)


def soft_rowv(grid, gw, gh, lb, y):
    """Vertical bilinear interpolation of the blur grid for image row y."""
    c = soft_coord(y, lb, gh)
    i = c & 0xFFFF
    f = c >> 16
    j = i + 1 if i + 1 < gh else gh - 1
    a_off = i * gw
    b_off = j * gw
    return [(grid[a_off + x] * (256 - f) + grid[b_off + x] * f) >> 8 for x in range(gw)]


def soft_run(row, start, cnt, acc, dacc, mode, k):
    """Mix one linear run of pixels in place."""
    if mode == STYLE_WHITE:
        for t in range(cnt):
            y = row[start + t]
            g_val = acc >> 8
            y += (k * (g_val - 16 * y) + 2048) >> 12
            if y < 0:
                y = 0
            elif y > 255:
                y = 255
            row[start + t] = y
            acc += dacc
    else:
        for t in range(cnt):
            y = row[start + t]
            g_val = acc >> 8
            y += (k * g_val * (255 - y)) >> 20
            if y > 255:
                y = 255
            row[start + t] = y
            acc += dacc


def soft_row(row, width, rv, xt, gw, mode, k, lb):
    """Mix one luma row in place using per-cell linear stepping."""
    st = 256 >> lb
    sh = 8 - lb
    x = 0
    while x < width:
        c = xt[x]
        i = c & 0xFFFF
        f = c >> 16
        j = i + 1 if i + 1 < gw else gw - 1
        a = rv[i]
        d = rv[j] - a
        if i + 1 >= gw:
            cnt = width - x
            d = 0
        elif f == 0 and (x + 1 >= width or xt[x + 1] == c):
            cnt = 1
            while x + cnt < width and xt[x + cnt] == c:
                cnt += 1
            d = 0
        else:
            cnt = (256 - f + st - 1) >> sh
            if cnt > width - x:
                cnt = width - x
        soft_run(row, x, cnt, a * 256 + d * f + 128, d * st, mode, k)
        x += cnt


def soft_plane(luma, width, height, pitch, style, level):
    """Apply Soft Focus in place. Keep the scalar helpers above as a pixel reference."""
    import numpy as np

    if style not in STRENGTH_K or not 0 <= level <= 2:
        return
    if width <= 0 or height <= 0 or width > SOFT_W_MAX or pitch < width:
        return
    if len(luma) < (height - 1) * pitch + width:
        return
    lb, passes, step, n = soft_plan(width)
    cell = 1 << lb
    gw = (width + cell - 1) >> lb
    gh = (height + cell - 1) >> lb
    if gw > SOFT_SIDE_MAX or gh > SOFT_SIDE_MAX or gw * gh > SOFT_GRID_MAX:
        return
    k = STRENGTH_K[style][level]
    pixels = np.ndarray((height, width), np.uint8, buffer=luma, strides=(pitch, 1))

    def samples(count, limit):
        coords = np.arange(count)[:, None] * cell + (step >> 1) + np.arange(n) * step
        return np.minimum(coords, limit - 1).ravel()

    # Keep the highlight threshold ahead of averaging, including repeated edge samples.
    values = pixels[np.ix_(samples(gh, height), samples(gw, width))].astype(np.int32)
    if style == STYLE_BLACK:
        values = np.clip(((values - SOFT_T_HI) * 826) >> 8, 0, 255)
        if not values.any():
            return
    total = values.reshape(gh, n, gw, n).sum(axis=(1, 3), dtype=np.int32)
    grid = (total << 4) // (n * n)
    del values
    # The order of the passes and the rounding after each axis are significant.
    for _ in range(passes):
        pad = np.pad(grid, ((0, 0), (1, 1)), mode='edge')
        grid = (pad[:, :-2] + 2 * grid + pad[:, 2:] + 2) >> 2
    for _ in range(passes):
        pad = np.pad(grid, ((1, 1), (0, 0)), mode='edge')
        grid = (pad[:-2] + 2 * grid + pad[2:] + 2) >> 2

    def coords(count, limit):
        pos = (((2 * np.arange(count, dtype=np.int32) + 1) << 7) >> lb) - 128
        pos = np.clip(pos, 0, (limit - 1) << 8)
        lo = pos >> 8
        return lo, np.minimum(lo + 1, limit - 1), pos & 255

    x0, x1, fx = coords(width, gw)
    # At a cell width of two, soft_row starts its first two-pixel run
    # at the clamped coordinate 0 and advances by half a cell.
    if lb == 1:
        fx[1] = 128
    y0, y1, fy = coords(height, gh)
    for start in range(0, height, 32):
        rows = slice(start, start + 32)
        f = fy[rows, None]
        rv = (grid[y0[rows]] * (256 - f) + grid[y1[rows]] * f) >> 8
        g = (rv[:, x0] * (256 - fx) + rv[:, x1] * fx + 128) >> 8
        y = pixels[rows].astype(np.int32)
        if style == STYLE_WHITE:
            y += (k * (g - 16 * y) + 2048) >> 12
        else:
            y += (k * g * (255 - y)) >> 20
        pixels[rows] = np.clip(y, 0, 255)
