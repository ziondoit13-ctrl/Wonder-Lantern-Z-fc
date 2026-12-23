# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""Host reference and offline .cube -> .YF4 pre-expander for in-camera Photo LUT.

Ports the 64 MiB full-domain YUV pre-expanded 3D LUT format from WonderLantern
Z6-Testflight (lut_yuv_preexpand_v1) to Nikon Z fc C 1.81:
  - File layout: 512-byte header + 67,108,864-byte payload (256^3 uint32 LE).
  - Table index: (Cr << 16) | (Cb << 8) | Y  (Y fastest for NV16 cache locality).
  - Entry value: outY | (outCb << 8) | (outCr << 16)  (top byte 0).

Both Z6-Testflight .YF4 files and files produced by this module share the exact
same 512 + 64 MiB binary payload layout and are directly interchangeable.
"""
from pathlib import Path
import hashlib
import math
import struct
from tempfile import NamedTemporaryFile

YF4_HEADER_BYTES = 512
YF4_ENTRIES = 256 * 256 * 256
YF4_PAYLOAD_BYTES = YF4_ENTRIES * 4
YF4_FILE_BYTES = YF4_HEADER_BYTES + YF4_PAYLOAD_BYTES
YF4_MAGIC = 0x3446595A  # 'ZYF4'
MIPU_BLOCK_OFFSET = 0x60
MIPU_BLOCK_BYTES = 144
MIPU_MAGIC = 0x3130504D  # 'MP01'
MIPU_FLAG_VALID = 1
MIPU_FLAG_BW = 2
HSL_BLOCK_OFFSET = MIPU_BLOCK_OFFSET + MIPU_BLOCK_BYTES  # 0xF0 (240)
HSL_SECTORS = 32
HSL_BLOCK_BYTES = 8 + HSL_SECTORS * 8                    # 264 bytes (0xF0..0x1F7)
HSL_MAGIC = 0x31305348                                   # 'HS01'
HSL_FLAG_VALID = 1
MIPU_TOTAL_BYTES = MIPU_BLOCK_BYTES + HSL_BLOCK_BYTES    # 408 bytes

# Verified on-device via CAL_HSL_SEC / CAL_HSL_EF (2026-12-07):
# EXPEED 6 indexes the 32 HSL sectors by (Cr >= 0)<<4 | (Cb >= 0)<<3 | sub(atan2(|Cr|, |Cb|)).
# Map CCW hue index h=0..31 (atan2(Cr, Cb) in [0, 2*pi)) -> hardware sector k=0..31.
HSL_HUE_TO_HW = (
    24, 25, 26, 27, 28, 29, 30, 31,   # Q0:   0.. 90 deg (Cb >= 0, Cr >= 0)
    23, 22, 21, 20, 19, 18, 17, 16,   # Q1:  90..180 deg (Cb <  0, Cr >= 0)
     0,  1,  2,  3,  4,  5,  6,  7,   # Q2: 180..270 deg (Cb <  0, Cr <  0)
    15, 14, 13, 12, 11, 10,  9,  8,   # Q3: 270..360 deg (Cb >= 0, Cr <  0)
)
HSL_EF_GAIN = 1.25       # Measured dY = 1.25 * (E*Cb + F*Cr) / 256 on Z30 hardware
# Verified on-device via CAL_TONE + CAL_JOINT_V2 (2026-12-07):
# EXPEED 6 TONE_LUT sits before stock Y2C_GAIN (ROM A6 ~1.8x midtone chroma boost),
# amplifying per-channel TONE_LUT chroma splits while leaving CMAT and pure luma 1.0x.
STOCK_Y2C_BOOST = 1.8

LUT_SLOTS = 16
SLOTS = ('OFF',) + tuple(f'LUT {i:02d}' for i in range(1, LUT_SLOTS + 1))
# 1..16 -> A:\ZFC\LUT\LUT01.YF4 .. LUT16.YF4 (1..9 fall back to legacy LUT1..LUT9.YF4)
LUT_NAME_BYTES = 32


def slot_filename(slot):
    """Canonical .YF4 filename for a 1-based LUT slot (LUT01.YF4 .. LUT16.YF4)."""
    return f'LUT{int(slot):02d}.YF4'


def legacy_slot_filename(slot):
    """Legacy single-digit filename for slots 1..9 (LUT1.YF4 .. LUT9.YF4), or None."""
    idx = int(slot)
    return f'LUT{idx}.YF4' if 1 <= idx <= 9 else None


def _nearest16(v):
    return (v + 32768) // 65536 if v >= 0 else -((-v + 32767) // 65536)


def _clamp8(v):
    return 0 if v < 0 else (255 if v > 255 else v)


def _floor256(v):
    return v // 256 if v >= 0 else -((-v + 255) // 256)


def _blend(a, b, f):
    return (a * (255 - f) + b * f + 127) // 255


def parse_cube_text(text):
    """Parse a standard 3D .cube document (size 2..65) into (size, rows)."""
    rows = []
    size = None
    domain_min = [0.0, 0.0, 0.0]
    domain_max = [1.0, 1.0, 1.0]
    domains = set()
    for raw_line in text.removeprefix('\ufeff').splitlines():
        line = raw_line.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        key = parts[0]
        if key == 'TITLE':
            continue
        if key == 'LUT_3D_SIZE':
            if size is not None or len(parts) != 2:
                raise ValueError('Bad or duplicate LUT_3D_SIZE')
            size = int(parts[1])
            if not 2 <= size <= 65:
                raise ValueError(f'Unsupported LUT_3D_SIZE: {size} (expected 2..65)')
            continue
        if key in ('DOMAIN_MIN', 'DOMAIN_MAX'):
            if len(parts) != 4 or key in domains:
                raise ValueError(f'Bad or duplicate {key}')
            domains.add(key)
            triple = [float(x) for x in parts[1:]]
            if key == 'DOMAIN_MIN':
                domain_min = triple
            else:
                domain_max = triple
            continue
        if len(parts) != 3 or key.startswith('LUT_'):
            raise ValueError(f'Unsupported .cube line: {line}')
        row = (float(parts[0]), float(parts[1]), float(parts[2]))
        if not (math.isfinite(row[0]) and math.isfinite(row[1]) and math.isfinite(row[2])):
            raise ValueError(f'Non-finite .cube entry: {line}')
        rows.append(row)
        if len(rows) > 65 ** 3:
            raise ValueError('Too many .cube entries')
    if size is None:
        raise ValueError('Missing LUT_3D_SIZE')
    if len(rows) != size ** 3:
        raise ValueError(f'Expected {size ** 3} entries, got {len(rows)}')
    if domain_min != [0.0, 0.0, 0.0] or domain_max != [1.0, 1.0, 1.0]:
        raise ValueError(f'Unsupported domain [{domain_min}, {domain_max}] (expected [0,1]^3)')
    return size, rows


def read_cube(path):
    """Parse a standard 3D .cube file (size 2..65) into (size, rows)."""
    return parse_cube_text(Path(path).read_text(encoding='utf-8-sig'))


def trilinear_cube_numpy(cube_4d, coords):
    """Evaluate a (N, N, N, 3) float64 cube (indexed [b, g, r, c]) at coords (..., 3) in [0, 1]."""
    import numpy as np
    n = cube_4d.shape[0]
    v = np.clip(coords, 0.0, 1.0) * (n - 1)
    a = np.minimum(v.astype(np.int32), n - 2)
    f = v - a
    out = np.zeros_like(v, dtype=np.float64)
    for dz in (0, 1):
        wz = f[..., 2] if dz else (1.0 - f[..., 2])
        iz = a[..., 2] + dz
        for dy in (0, 1):
            wy = f[..., 1] if dy else (1.0 - f[..., 1])
            iy = a[..., 1] + dy
            wyz = wy * wz
            for dx in (0, 1):
                wx = f[..., 0] if dx else (1.0 - f[..., 0])
                out += cube_4d[iz, iy, a[..., 0] + dx] * (wx * wyz)[..., None]
    return out


def resample_to_65_u16(size, rows):
    """Resample a 17^3/33^3/65^3 .cube to a (65, 65, 65, 3) uint16 grid (matches Z6 prepare_looks.py)."""
    import numpy as np
    if not 2 <= size <= 65:
        raise ValueError('Expected a .cube size from 2 to 65')
    t = np.asarray(rows, dtype=np.float64).reshape(size, size, size, 3)
    if not np.isfinite(t).all():
        raise ValueError('Non-finite .cube entries')
    if size == 65:
        return np.floor(np.clip(t, 0.0, 1.0) * 65535.0 + 0.5).astype(np.uint16)

    # All three axes have the same 65 coordinates. Avoid materializing
    # three full meshes and eight RGB volumes. Keep the original corner
    # accumulation order so values on a u16 rounding boundary stay exact.
    pos = np.arange(65) * ((size - 1) / 64.0)
    lo = np.minimum(pos.astype(np.intp), size - 2)
    frac = pos - lo
    axis = ((lo, 1.0 - frac), (lo + 1, frac))
    cube = np.ascontiguousarray(t.transpose(0, 3, 1, 2))
    result = np.empty((65, 65, 65, 3), dtype=np.uint16)
    for start in range(0, 65, 4):
        slab = slice(start, start + 4)
        values = np.zeros((len(pos[slab]), 3, 65, 65))
        for iz, wz in axis:
            z = cube[iz[slab]]
            for iy, wy in axis:
                yz = z.take(iy, axis=2)
                wyz = wz[slab, None] * wy
                for ix, wx in axis:
                    values += yz.take(ix, axis=3) * (wyz[..., None] * wx)[:, None, :, :]
        np.clip(values, 0.0, 1.0, out=values)
        result[slab] = np.floor(values * 65535.0 + 0.5).transpose(0, 2, 3, 1)
    return result


def _expand_rgb(grid, low, weight):
    """Map each possible 8-bit RGB colour to one packed Y/Cb/Cr value."""
    import numpy as np

    def blend(a, b, f):
        # Preserve the three separate roundings in R, G, B order. The largest
        # numerator is 65535 * 255 + 127, well within a signed 32-bit lane.
        return (a * (255 - f) + b * f + 127) // 255

    # Keep output channels in separate planes. Reuse the R interpolation
    # across all G and B samples and retain just two expanded G planes.
    cube = np.ascontiguousarray(np.moveaxis(grid, -1, 1), dtype=np.int32)
    red = blend(cube.take(low, axis=-1), cube.take(low + 1, axis=-1), weight)
    rgb = np.empty((256, 256, 256), dtype='<u4')
    previous = None
    for k, plane in enumerate(red):
        current = blend(plane[:, low], plane[:, low + 1], weight[:, None])
        if previous is not None:
            for i in range((k - 1) * 4, k * 4):
                r, g, b = (blend(previous, current, weight[i]) + 128) // 257
                y = (77 * r + 150 * g + 29 * b) >> 8
                cb = (128 + ((-43 * r - 85 * g + 128 * b) >> 8)) & 255
                cr = (128 + ((128 * r - 107 * g - 20 * b) >> 8)) & 255
                rgb[i] = y | (cb << 8) | (cr << 16)
        previous = current
    return rgb.reshape(-1)


def generate_yf4_payload(grid65_u16):
    """Generate a bit-exact 64 MiB Y-fastest table from the 65^3 RGB grid."""
    return _yf4_array(grid65_u16).tobytes()


def _yf4_array(grid65_u16):
    """Little-endian 32-bit entries for hashing and file writes without a copy."""
    import numpy as np
    if grid65_u16.shape != (65, 65, 65, 3) or grid65_u16.dtype != np.uint16:
        raise ValueError('Expected (65, 65, 65, 3) uint16 grid')

    channel = np.arange(256, dtype=np.int32)
    low = channel // 4
    weight = low + 64 * (channel % 4)
    rgb = _expand_rgb(grid65_u16, low, weight)

    # Output [Cr, Cb, Y]. R only depends on Cr and Y, B on Cb and Y.
    # Signed arithmetic right shift rounds down, including negative values.
    y = channel[None, :]
    chroma = (channel - 128)[:, None]
    red = np.clip(y + ((91881 * chroma + 32768) >> 16), 0, 255)
    blue = np.clip(y + ((116130 * chroma + 32768) >> 16), 0, 255) << 16
    out = np.empty((256, 256, 256), dtype='<u4')
    for cr in range(256):
        dg = (-22554 * chroma - 46802 * (cr - 128) + 32768) >> 16
        green = np.clip(y + dg, 0, 255)
        out[cr] = rgb[blue | (green << 8) | red[cr]]
    return out


def _tone_input(rgb_lin, cmat_6, gamma):
    import numpy as np
    a01, a02, a10, a12, a20, a21 = cmat_6
    M = np.array([
        [1.0 - a01 - a02, a01, a02],
        [a10, 1.0 - a10 - a12, a12],
        [a20, a21, 1.0 - a20 - a21],
    ], dtype=np.float64)
    cm = np.clip(np.einsum('ij,...j->...i', M, rgb_lin), 0.0, 1.0)
    return np.power(cm, 1.0 / gamma)


def _mipu_stage12_ycc(rgb_lin, tones_f, cmat_6, gamma=2.2, stock_y2c=STOCK_Y2C_BOOST):
    """EXPEED 6 MIPU stages 1-2 (CMAT -> TONE -> post-TONE stock Y2C) returning (y, cb, cr)."""
    return _tone_to_ycc(_tone_input(rgb_lin, cmat_6, gamma), tones_f, stock_y2c)


def _tone_to_ycc(x, tones_f, stock_y2c=STOCK_Y2C_BOOST):
    import numpy as np
    gam = x * 16.0
    out = np.empty_like(x)
    for ch in range(3):
        lo = np.minimum(15, gam[..., ch].astype(np.int32))
        fr = gam[..., ch] - lo
        out[..., ch] = tones_f[ch, lo] * (1.0 - fr) + tones_f[ch, lo + 1] * fr
    y = 0.299 * out[..., 0] + 0.587 * out[..., 1] + 0.114 * out[..., 2]
    cb_t = -0.168736 * out[..., 0] - 0.331264 * out[..., 1] + 0.5 * out[..., 2]
    cr_t = 0.5 * out[..., 0] - 0.418688 * out[..., 1] - 0.081312 * out[..., 2]
    if stock_y2c != 1.0:
        cb_pre = -0.168736 * x[..., 0] - 0.331264 * x[..., 1] + 0.5 * x[..., 2]
        cr_pre = 0.5 * x[..., 0] - 0.418688 * x[..., 1] - 0.081312 * x[..., 2]
        cb = cb_pre + stock_y2c * (cb_t - cb_pre)
        cr = cr_pre + stock_y2c * (cr_t - cr_pre)
    else:
        cb, cr = cb_t, cr_t
    return y, cb, cr


def _mipu_forward(rgb_lin, tones_f, cmat_6, y2c_5, gamma=2.2, stock_y2c=STOCK_Y2C_BOOST):
    """Exact differentiable forward simulation of the EXPEED 6 MIPU 3-stage pipeline."""
    ycc = _mipu_stage12_ycc(rgb_lin, tones_f, cmat_6, gamma=gamma, stock_y2c=stock_y2c)
    return _y2c_rgb(ycc, y2c_5)


_Y2C_ANCHORS = (0.125, 0.25, 0.5, 0.75, 0.875)


def _y2c_rgb(ycc, gains=None):
    import numpy as np
    y, cb, cr = ycc
    if gains is not None:
        # np.interp extends both ends with the nearest anchor.
        scale = np.interp(y, _Y2C_ANCHORS, gains)
        cb = cb * scale
        cr = cr * scale
    r2 = np.clip(y + 1.402 * cr, 0.0, 1.0)
    g2 = np.clip(y - 0.344136 * cb - 0.714136 * cr, 0.0, 1.0)
    b2 = np.clip(y + 1.772 * cb, 0.0, 1.0)
    return np.stack((r2, g2, b2), axis=-1)


def photo_weight(rgb_in):
    """Photo-statistics weight of an sRGB input: natural chroma and mid-tones over neon corners."""
    import numpy as np
    in_chroma = np.max(rgb_in, axis=-1) - np.min(rgb_in, axis=-1)
    in_luma = 0.299 * rgb_in[..., 0] + 0.587 * rgb_in[..., 1] + 0.114 * rgb_in[..., 2]
    return (1.0 / (0.20 + in_chroma * in_chroma)) * (0.4 + 0.6 * np.sin(np.pi * np.clip(in_luma, 0.05, 0.95)))


def compile_grid65_to_mipu_legacy(grid65_u16):
    """Compile a (65, 65, 65, 3) uint16 3D LUT into EXPEED 6 MIPU hardware tables.

    Uses perceptual photo-gamut-weighted Gauss-Newton / coordinate optimization
    against the exact EXPEED 6 MIPU forward model:
      1. Exact 3-channel 17-point TONE_LUT_R/G/B along the neutral diagonal cl[k,k,k].
      2. Jointly optimized linear-space 3x3 CMAT (row-sum strictly 1024) and
         5-anchor Y2C_GAIN (12.5/25/50/75/87.5% luma) minimizing weighted RGB + chroma error.
    """
    import numpy as np
    cl = grid65_u16[::4, ::4, ::4].astype(np.float64) / 65535.0  # (17, 17, 17, 3) indexed [b, g, r, c]

    # 1. Pure monochrome check
    max_chroma = float(np.max(np.abs(cl[..., 0] - cl[..., 1]) + np.abs(cl[..., 1] - cl[..., 2])))
    is_bw = max_chroma < 0.04

    # 2. 3-channel 17-point TONE_LUT along neutral diagonal cl[k, k, k],
    #    pre-compensated for downstream stock Y2C chroma amplification so grey-axis tints match.
    diag = np.array([cl[k, k, k] for k in range(17)], dtype=np.float64)
    if not is_bw and STOCK_Y2C_BOOST != 1.0:
        yd = 0.299 * diag[:, 0] + 0.587 * diag[:, 1] + 0.114 * diag[:, 2]
        cbd = (-0.168736 * diag[:, 0] - 0.331264 * diag[:, 1] + 0.5 * diag[:, 2]) / STOCK_Y2C_BOOST
        crd = (0.5 * diag[:, 0] - 0.418688 * diag[:, 1] - 0.081312 * diag[:, 2]) / STOCK_Y2C_BOOST
        diag = np.clip(np.stack((yd + 1.402 * crd, yd - 0.344136 * cbd - 0.714136 * crd, yd + 1.772 * cbd), -1), 0.0, 1.0)
    tones = []
    for ch in range(3):
        curve = []
        prev = 0
        for k in range(17):
            v = int(round(float(np.clip(diag[k, ch], 0.0, 1.0)) * 4096.0))
            if v < prev:
                v = prev
            if v > 4096:
                v = 4096
            curve.append(v)
            prev = v
        tones.append(curve)

    if is_bw:
        return dict(
            flags=MIPU_FLAG_VALID | MIPU_FLAG_BW,
            cmat=[1024, 0, 0, 0, 1024, 0, 0, 0, 1024],
            tone_r=tones[0], tone_g=tones[1], tone_b=tones[2],
            y2c=[0, 0, 0, 0, 0],
        )

    # 3. Subsample 9x9x9 grid (stride 2 of 17^3 = 729 points) with photo-gamut weights
    xs = np.linspace(0.0, 1.0, 9)
    B, G, R = np.meshgrid(xs, xs, xs, indexing='ij')
    rgb_in = np.stack((R, G, B), axis=-1)
    rgb_lin = np.power(rgb_in, 2.2)
    tgt = cl[::2, ::2, ::2]
    tones_f = np.asarray(tones, dtype=np.float64) / 4096.0

    # Perceptual weight: prioritize natural photo chroma & mid-tones over extreme neon corners
    w = photo_weight(rgb_in)
    w = (w / np.sum(w))[..., None]

    # Target YCbCr for closed-form optimal Y2C update at each iteration
    cb_t = -0.168736 * tgt[..., 0] - 0.331264 * tgt[..., 1] + 0.5 * tgt[..., 2]
    cr_t = 0.5 * tgt[..., 0] - 0.418688 * tgt[..., 1] - 0.081312 * tgt[..., 2]
    w2d = w[..., 0]

    def fit_y2c(ycc):
        pred = _y2c_rgb(ycc)
        y_p = 0.299 * pred[..., 0] + 0.587 * pred[..., 1] + 0.114 * pred[..., 2]
        cb_p = -0.168736 * pred[..., 0] - 0.331264 * pred[..., 1] + 0.5 * pred[..., 2]
        cr_p = 0.5 * pred[..., 0] - 0.418688 * pred[..., 1] - 0.081312 * pred[..., 2]
        out_y2c = []
        for anc in _Y2C_ANCHORS:
            bw_m = np.exp(-0.5 * ((y_p - anc) / 0.14) ** 2) * w2d
            den = float(np.sum(bw_m * (cb_p * cb_p + cr_p * cr_p)))
            num = float(np.sum(bw_m * (cb_p * cb_t + cr_p * cr_t)))
            ratio = max(0.0, min(2.2, num / den)) if den > 1e-7 else 1.0
            out_y2c.append(ratio)
        return out_y2c

    def evaluate(cmat_6):
        ycc = _mipu_stage12_ycc(rgb_lin, tones_f, cmat_6)
        gains = fit_y2c(ycc)
        diff = _y2c_rgb(ycc, gains) - tgt
        return gains, float(np.sum(w * (diff * diff)))

    # Coordinate pattern search over 6 CMAT off-diagonal terms with closed-form Y2C re-fit
    cmat_6 = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    y2c_5, best_loss = evaluate(cmat_6)
    for step in (0.16, 0.08, 0.04, 0.02, 0.01, 0.005):
        for _ in range(3):
            improved = False
            for idx_p in range(6):
                for delta in (step, -step):
                    cand = list(cmat_6)
                    cand[idx_p] = max(-0.85, min(0.85, cand[idx_p] + delta))
                    # Keep diagonal entries reasonable (> 0.15)
                    a01, a02, a10, a12, a20, a21 = cand
                    if min(1.0 - a01 - a02, 1.0 - a10 - a12, 1.0 - a20 - a21) < 0.15:
                        continue
                    cand_y2c, l_val = evaluate(cand)
                    if l_val < best_loss - 1e-7:
                        cmat_6, y2c_5, best_loss = cand, cand_y2c, l_val
                        improved = True
            if not improved:
                break

    a01, a02, a10, a12, a20, a21 = cmat_6
    rows_f = [
        [1.0 - a01 - a02, a01, a02],
        [a10, 1.0 - a10 - a12, a12],
        [a20, a21, 1.0 - a20 - a21],
    ]
    cmat = []
    for r in range(3):
        row = [max(-4096, min(4095, int(round(v * 1024.0)))) for v in rows_f[r]]
        row[r] = max(-4096, min(4095, row[r] + (1024 - sum(row))))
        cmat.extend(row)
    y2c = [max(0, min(2560, int(round(v * 1024.0)))) for v in y2c_5]

    return dict(
        flags=MIPU_FLAG_VALID,
        cmat=cmat,
        tone_r=tones[0], tone_g=tones[1], tone_b=tones[2],
        y2c=y2c,
    )


def pack_mipu_block(compiled):
    """Pack a compiled MIPU dict into the 144-byte 'MP01' header block."""
    buf = struct.pack(
        '<2I9hh17H17H17H5H2H',
        MIPU_MAGIC,
        compiled['flags'],
        *compiled['cmat'],
        0,
        *compiled['tone_r'],
        *compiled['tone_g'],
        *compiled['tone_b'],
        *compiled['y2c'],
        0, 0,
    )
    assert len(buf) == MIPU_BLOCK_BYTES
    return buf


def pack_hs01_block(hs01):
    """Pack a compiled 32-sector HSL dict into the 264-byte 'HS01' header block."""
    if not hs01 or not (hs01.get('flags', 0) & HSL_FLAG_VALID):
        return b'\0' * HSL_BLOCK_BYTES
    vals = []
    for a, b, e, f in hs01['sectors']:
        vals.extend((int(a), int(b), int(e), int(f)))
    buf = struct.pack('<2I128h', HSL_MAGIC, int(hs01['flags']), *vals)
    assert len(buf) == HSL_BLOCK_BYTES
    return buf


def build_yf4_from_cube_text(cube_text, out_path, title=None, source='<cube>'):
    """Convert a .cube document string to a 64 MiB + 512 B .YF4 file ready for A:\\ZFC\\LUT\\."""
    size, rows = parse_cube_text(cube_text)
    grid65 = resample_to_65_u16(size, rows)
    payload = memoryview(_yf4_array(grid65)).cast('B')
    if len(payload) != YF4_PAYLOAD_BYTES:
        raise ValueError('Unexpected YF4 payload size')
    mipu, hs01 = compile_grid65_to_preview(grid65)
    mipu_blob = pack_mipu_block(mipu)
    hs01_blob = pack_hs01_block(hs01)
    digest = hashlib.sha256(payload).digest()
    label = (title or Path(source).stem).encode('ascii', 'replace')[:32].ljust(32, b'\0')
    header = bytearray(YF4_HEADER_BYTES)
    struct.pack_into('<4I', header, 0, YF4_MAGIC, 1, YF4_HEADER_BYTES, YF4_PAYLOAD_BYTES)
    header[16:48] = digest
    header[48:80] = label
    header[MIPU_BLOCK_OFFSET:MIPU_BLOCK_OFFSET + MIPU_BLOCK_BYTES] = mipu_blob
    header[HSL_BLOCK_OFFSET:HSL_BLOCK_OFFSET + HSL_BLOCK_BYTES] = hs01_blob
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # A failed write (for example a full SD card) must preserve the previous LUT.
    temp = NamedTemporaryFile(dir=out_path.parent, prefix='.yf4-', suffix='.tmp', delete=False)
    try:
        with temp:
            if temp.write(header) != len(header) or temp.write(payload) != len(payload):
                raise OSError(f'Incomplete write to {out_path}')
        Path(temp.name).replace(out_path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return dict(source=str(source), output=str(out_path), source_size=size,
                bytes=YF4_FILE_BYTES, payload_sha256=digest.hex(), mipu=mipu, hs01=hs01)


def build_yf4_file(cube_path, out_path, title=None):
    """Convert a .cube file to a 64 MiB + 512 B .YF4 file ready for A:\\ZFC\\LUT\\."""
    if Path(cube_path).resolve() == Path(out_path).resolve():
        raise ValueError('Input .cube and output .YF4 paths must differ')
    text = Path(cube_path).read_text(encoding='utf-8-sig')
    return build_yf4_from_cube_text(text, out_path, title=title or Path(cube_path).stem, source=str(cube_path))


def _apply_dense_table(y_plane, uv_plane, width, height, y_stride, uv_stride, fmt, table, vu):
    """Fast path for byte planes and a flat, buffer-backed 32-bit table."""
    try:
        raw = memoryview(table)
    except TypeError:
        return False
    import numpy as np
    if raw.ndim != 1:
        raise ValueError('YF4 table must be flat')
    if raw.itemsize == 1 and raw.c_contiguous:
        if raw.nbytes != YF4_PAYLOAD_BYTES:
            raise ValueError('Expected the 64 MiB YF4 payload without its header')
        lut = np.frombuffer(raw, dtype='<u4')
    else:
        lut = np.asarray(raw)
    if lut.size != YF4_ENTRIES or lut.dtype.kind not in 'iu' or lut.itemsize != 4:
        raise ValueError('YF4 table must contain 2^24 uint32 entries')
    if lut.dtype.kind == 'i':
        lut = lut.view(lut.dtype.str.replace('i', 'u'))
    # Plain lists are supported by the scalar reference. Convert them for
    # dense lookups too, so raw byte tables are always read as 32-bit words.
    y_buf = bytearray(y_plane) if isinstance(y_plane, list) else y_plane
    uv_buf = bytearray(uv_plane) if isinstance(uv_plane, list) else uv_plane

    # The second axis is one luma row for NV16 and two for NV12. Limit
    # temporaries to a strip so full-resolution frames fit on modest hosts.
    rows = height // fmt
    y = np.ndarray((rows, fmt, width // 2, 2), dtype=np.uint8, buffer=y_buf,
                   strides=(fmt * y_stride, y_stride, 2, 1))
    uv = np.ndarray((rows, width // 2, 2), dtype=np.uint8, buffer=uv_buf,
                    strides=(uv_stride, 2, 1))
    if np.shares_memory(lut, y) or np.shares_memory(lut, uv):
        raise ValueError('YF4 table must not overlap the output planes')
    for row in range(0, rows, 32):
        block = y[row:row + 32]
        pairs = uv[row:row + 32]
        index = ((pairs[..., vu].astype(np.uint32) << 8)
                 | (pairs[..., 1 - vu].astype(np.uint32) << 16))
        pixels = lut[index[:, None, :, None] | block]
        block[:] = pixels & 255
        # Separate the chroma bytes by 16 bits so sums cannot carry between
        # them. Round once per 2x1 or 2x2 block, exactly like the ARM kernel.
        chroma = ((pixels >> 8) & 255) | (pixels & 0xff0000)
        total = chroma[:, 0, :, 0] + chroma[:, 0, :, 1]
        if fmt == 2:
            total += chroma[:, 1, :, 0] + chroma[:, 1, :, 1]
        average = (total + fmt * 0x10001) >> fmt
        pairs[..., vu] = average & 255
        pairs[..., 1 - vu] = (average >> 16) & 255
    if y_buf is not y_plane:
        y_plane[:] = y_buf
    if uv_buf is not uv_plane:
        uv_plane[:] = uv_buf
    return True


def apply_yf4_plane(y_plane, uv_plane, width, height, y_stride, uv_stride, fmt, table, vu=0):
    """Exact pixel contract for the ARM Thumb-2 kernel (NV16 fmt=1 and NV12 fmt=2).

    `table` is a flat uint32 array, a raw 64 MiB payload, or a callable/dict for small tests,
    indexed by (Cr << 16) | (Cb << 8) | Y, returning outY | (outCb << 8) | (outCr << 16).
    Mutates `y_plane` and `uv_plane` (bytearrays) in place.
    """
    from .planes import writable_planes

    if vu not in (0, 1):
        raise ValueError('vu must be 0 or 1')
    if not writable_planes(y_plane, uv_plane, width, height, y_stride, uv_stride, fmt):
        raise ValueError('Expected non-overlapping writable NV16 or NV12 planes with sufficient stride and data')
    if not callable(table) and _apply_dense_table(
            y_plane, uv_plane, width, height, y_stride, uv_stride, fmt, table, vu):
        return

    lookup = table if callable(table) else table.__getitem__

    if fmt == 1:
        for row in range(height):
            yo = row * y_stride
            uo = row * uv_stride
            for x in range(0, width, 2):
                y0 = y_plane[yo + x]
                y1 = y_plane[yo + x + 1]
                cb = uv_plane[uo + x + vu]
                cr = uv_plane[uo + x + 1 - vu]
                idx = (cr << 16) | (cb << 8)
                a = lookup(idx | y0)
                b = a if y0 == y1 else lookup(idx | y1)
                y_plane[yo + x] = a & 0xFF
                y_plane[yo + x + 1] = b & 0xFF
                uv_plane[uo + x + vu] = (((a >> 8) & 0xFF) + ((b >> 8) & 0xFF) + 1) >> 1
                uv_plane[uo + x + 1 - vu] = (((a >> 16) & 0xFF) + ((b >> 16) & 0xFF) + 1) >> 1
    else:
        for row in range(0, height, 2):
            yo0 = row * y_stride
            yo1 = (row + 1) * y_stride
            uo = (row >> 1) * uv_stride
            for x in range(0, width, 2):
                cb = uv_plane[uo + x + vu]
                cr = uv_plane[uo + x + 1 - vu]
                idx = (cr << 16) | (cb << 8)
                a0 = lookup(idx | y_plane[yo0 + x])
                a1 = lookup(idx | y_plane[yo0 + x + 1])
                b0 = lookup(idx | y_plane[yo1 + x])
                b1 = lookup(idx | y_plane[yo1 + x + 1])
                y_plane[yo0 + x] = a0 & 0xFF
                y_plane[yo0 + x + 1] = a1 & 0xFF
                y_plane[yo1 + x] = b0 & 0xFF
                y_plane[yo1 + x + 1] = b1 & 0xFF
                uv_plane[uo + x + vu] = (
                    ((a0 >> 8) & 0xFF) + ((a1 >> 8) & 0xFF)
                    + ((b0 >> 8) & 0xFF) + ((b1 >> 8) & 0xFF) + 2
                ) >> 2
                uv_plane[uo + x + 1 - vu] = (
                    ((a0 >> 16) & 0xFF) + ((a1 >> 16) & 0xFF)
                    + ((b0 >> 16) & 0xFF) + ((b1 >> 16) & 0xFF) + 2
                ) >> 2


def _srgb_to_lab(rgb):
    import numpy as np
    rgb = np.clip(rgb, 0.0, 1.0)
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack((116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])), axis=-1)


def _mipu_quantize(params):
    """Parameters (6 matrix terms, 3x17 curve points, 5 chroma gains) -> the MP01 fields."""
    a01, a02, a10, a12, a20, a21 = params[:6]
    rows_f = [[1.0 - a01 - a02, a01, a02], [a10, 1.0 - a10 - a12, a12], [a20, a21, 1.0 - a20 - a21]]
    cmat = []
    for r in range(3):
        row = [max(-4096, min(4095, int(round(v * 1024.0)))) for v in rows_f[r]]
        row[r] = max(-4096, min(4095, row[r] + (1024 - sum(row))))
        cmat.extend(row)
    tones = []
    for ch in range(3):
        curve, prev = [], 0
        for v in params[6 + 17 * ch:6 + 17 * (ch + 1)]:
            q = min(4096, max(prev, int(round(float(v) * 4096.0))))
            curve.append(q)
            prev = q
        tones.append(curve)
    y2c = [max(0, min(2560, int(round(float(v) * 1024.0)))) for v in params[57:62]]
    return dict(flags=MIPU_FLAG_VALID, cmat=cmat, tone_r=tones[0], tone_g=tones[1], tone_b=tones[2], y2c=y2c)


def _mipu_params(compiled):
    import numpy as np
    m = np.asarray(compiled['cmat'], dtype=np.float64).reshape(3, 3) / 1024.0
    tones = [v / 4096.0 for key in ('tone_r', 'tone_g', 'tone_b') for v in compiled[key]]
    return np.array([m[0, 1], m[0, 2], m[1, 0], m[1, 2], m[2, 0], m[2, 1]] + tones
                    + [v / 1024.0 for v in compiled['y2c']], dtype=np.float64)


def _project(params):
    """Keep the parameters within safe camera hardware limits: curves in [0, 1] and rising,
    matrix off-diagonals in [-0.45, 0.45] with diagonals in [0.45, 1.45] (so our_cmat *
    stock_cmat avoids 13-bit overflow and severe linear-RGB negative clipping), chroma gains
    in [0, 2.5]."""
    import numpy as np
    p = params.copy()
    p[:6] = np.clip(p[:6], -0.45, 0.45)
    for r, (i, j) in enumerate(((0, 1), (2, 3), (4, 5))):
        diag = 1.0 - p[i] - p[j]
        if diag < 0.45:
            excess = 0.45 - diag
            p[i] -= excess / 2
            p[j] -= excess / 2
        elif diag > 1.45:
            excess = diag - 1.45
            p[i] += excess / 2
            p[j] += excess / 2
    for ch in range(3):
        k = slice(6 + 17 * ch, 6 + 17 * (ch + 1))
        p[k] = np.maximum.accumulate(np.clip(p[k], 0.0, 1.0))
    p[57:62] = np.clip(p[57:62], 0.0, 2.5)
    return p


def _fit_bw_cmat(grid65_u16, legacy):
    """Fit a linear RGB channel-mixer CMAT for color-filtered B&W LUTs (e.g. red-filter Tri-X).

    Neutral Rec.601 B&W LUTs keep the exact legacy identity CMAT; only LUTs whose channel
    weights differ meaningfully from standard luma (lowering weighted Lab MSE by >= 25%)
    switch to the fitted channel-mixer CMAT.
    """
    import numpy as np
    xs = np.linspace(0.0, 1.0, 17)
    B, G, R = np.meshgrid(xs, xs, xs, indexing='ij')
    rgb_in = np.stack((R, G, B), axis=-1).reshape(-1, 3)
    rgb_lin = np.power(rgb_in, 2.2)
    tgt = grid65_u16[::4, ::4, ::4].astype(np.float64).reshape(-1, 3) / 65535.0
    tgt_lab = _srgb_to_lab(tgt)
    w = photo_weight(rgb_in)
    sw = np.sqrt(w / np.mean(w))

    tones_f = np.asarray([legacy['tone_r'], legacy['tone_g'], legacy['tone_b']], dtype=np.float64) / 4096.0
    base_pred = _mipu_forward(rgb_lin, tones_f, [0.0] * 6, [0.0] * 5)
    base_cost = float(np.sum(((_srgb_to_lab(base_pred) - tgt_lab) * sw[:, None]) ** 2))
    if base_cost < 1e-6:
        return legacy

    cl17 = grid65_u16[::4, ::4, ::4].astype(np.float64) / 65535.0
    diag = np.mean([cl17[k, k, k] for k in range(17)], axis=1)
    yt = np.mean(tgt, axis=1)
    lin_t = np.power(np.interp(yt, diag, xs), 2.2)
    A = np.column_stack([rgb_lin[:, 0] - rgb_lin[:, 2], rgb_lin[:, 1] - rgb_lin[:, 2]]) * sw[:, None]
    b = (lin_t - rgb_lin[:, 2]) * sw
    sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    w_r, w_g = float(sol[0]), float(sol[1])
    w_b = 1.0 - w_r - w_g
    # Clamp weights so every quantized diagonal stays >= 0.15 * 1024 and row sum == 1024.
    ws = np.clip(np.array([w_r, w_g, w_b], dtype=np.float64), 0.16, 0.68)
    ws = ws / np.sum(ws)
    q = [int(round(float(v) * 1024.0)) for v in ws]
    q[int(np.argmax(ws))] += 1024 - sum(q)
    cand = dict(legacy, cmat=q * 3)
    m = np.asarray(cand['cmat'], dtype=np.float64).reshape(3, 3) / 1024.0
    cmat_6 = [m[0, 1], m[0, 2], m[1, 0], m[1, 2], m[2, 0], m[2, 1]]
    cand_pred = _mipu_forward(rgb_lin, tones_f, cmat_6, [0.0] * 5)
    cand_cost = float(np.sum(((_srgb_to_lab(cand_pred) - tgt_lab) * sw[:, None]) ** 2))
    return cand if cand_cost < base_cost * 0.75 else legacy


def _lm_refine_mipu(rgb_lin, target_lab, sw, start, sectors=None, iterations=40, cmat_reg=6.0):
    """Levenberg-Marquardt refinement of all 62 MP01 parameters (optionally through fixed HS01)."""
    import numpy as np
    smooth = 0.5

    def through_hsl(x, tones):
        ycc = _tone_to_ycc(x, tones)
        return ycc if sectors is None else _hsl_ycc(ycc, sectors)

    def colors(ycc, gains):
        return (_srgb_to_lab(_y2c_rgb(ycc, gains)) - target_lab) * sw[:, None]

    def curvature(t):
        return (t[:, 2:] - 2 * t[:, 1:-1] + t[:, :-2]) * (100.0 * smooth)

    def residuals(p):
        tones = p[6:57].reshape(3, 17)
        x = _tone_input(rgb_lin, p[:6], 2.2)
        pred = colors(through_hsl(x, tones), p[57:])
        return np.concatenate((pred.ravel(), curvature(tones).ravel(), p[:6] * cmat_reg))

    p = _project(start)
    r = residuals(p)
    c, lam, eps = float(r @ r), 1e-3, 1e-4
    n = rgb_lin.shape[0]
    samples = np.arange(n)
    for _ in range(iterations):
        jac = np.zeros((r.size, p.size))
        for k in range(6):
            q = p.copy()
            q[k] += eps
            jac[:, k] = (residuals(q) - r) / eps

        # Both the tone and gain curves are linearly interpolated. Each
        # pixel sees only one even and one odd node per curve. Perturb all
        # nodes of the same parity at once and scatter to their own columns.
        tones = p[6:57].reshape(3, 17)
        gains = p[57:]
        x = _tone_input(rgb_lin, p[:6], 2.2)
        left = np.minimum((x * 16).astype(np.int32), 15)
        pixels = jac[:3 * n].reshape(n, 3, -1)
        base = r[:3 * n].reshape(n, 3)
        # Compute the three-node curvature differences separately.
        bends = curvature(tones[:, :, None] + eps * np.eye(17))
        for channel in range(3):
            first = 6 + 17 * channel
            bend = 3 * n + 15 * channel
            rows = slice(bend, bend + 15)
            jac[rows, first:first + 17] = (bends[channel] - r[rows, None]) / eps
            for parity in (0, 1):
                q = tones.copy()
                q[channel, parity::2] += eps
                diff = (colors(through_hsl(x, q), gains) - base) / eps
                lo = left[:, channel]
                pixels[samples, :, first + lo + ((lo + parity) & 1)] = diff

        ycc = through_hsl(x, tones)
        lo = np.clip(np.searchsorted(_Y2C_ANCHORS, ycc[0], side='right') - 1, 0, 3)
        for parity in (0, 1):
            q = gains.copy()
            q[parity::2] += eps
            diff = (colors(ycc, q) - base) / eps
            pixels[samples, :, 57 + lo + ((lo + parity) & 1)] = diff
        jtj, jtr = jac.T @ jac, jac.T @ r
        improved = False
        for _ in range(8):
            step = np.linalg.solve(jtj + lam * np.diag(np.diag(jtj) + 1e-9), -jtr)
            cand = _project(p + step)
            trial = residuals(cand)
            cc = float(trial @ trial)
            if cc < c:
                p, r, c = cand, trial, cc
                lam, improved = max(lam / 3, 1e-7), True
                break
            lam *= 4
        if not improved or lam > 1e6:
            break
    return p


def compile_grid65_to_mipu(grid65_u16, iterations=40):
    """Compile a (65, 65, 65, 3) uint16 3D LUT into EXPEED 6 MIPU hardware tables.

    Starts from compile_grid65_to_mipu_legacy (curves along the grey diagonal, a pattern
    search for the matrix, closed-form chroma gains) and refines all 62 parameters together
    with Levenberg-Marquardt on the perceptual error: Lab differences between the hardware
    model (_mipu_forward) and the LUT at its 17^3 nodes, weighted by photo_weight, plus a
    light curvature penalty on the curves and CMAT off-diagonal regularization.
    """
    import numpy as np
    legacy = compile_grid65_to_mipu_legacy(grid65_u16)
    if legacy['flags'] & MIPU_FLAG_BW:
        return _fit_bw_cmat(grid65_u16, legacy)
    xs = np.linspace(0.0, 1.0, 17)
    B, G, R = np.meshgrid(xs, xs, xs, indexing='ij')
    rgb_in = np.stack((R, G, B), axis=-1).reshape(-1, 3)
    rgb_lin = np.power(rgb_in, 2.2)
    target = _srgb_to_lab(grid65_u16[::4, ::4, ::4].astype(np.float64).reshape(-1, 3) / 65535.0)
    sw = np.sqrt(photo_weight(rgb_in) / np.mean(photo_weight(rgb_in)))

    start = _mipu_params(legacy)
    p = _lm_refine_mipu(rgb_lin, target, sw, start, sectors=None, iterations=iterations)
    refined = _mipu_quantize(p)

    def lab_mse(compiled):
        q = _mipu_params(compiled)
        pred = _srgb_to_lab(_mipu_forward(rgb_lin, q[6:57].reshape(3, 17), list(q[:6]), list(q[57:62])))
        return float(np.sum(((pred - target) * sw[:, None]) ** 2))

    return refined if lab_mse(refined) < lab_mse(legacy) else legacy


def _mipu_forward_hsl(rgb_lin, tones_f, cmat_6, y2c_5, sectors_q8, gamma=2.2, stock_y2c=STOCK_Y2C_BOOST):
    """Forward simulation of EXPEED 6 MIPU 4-stage pipeline: CMAT -> TONE -> stock Y2C -> 32-sector HSL -> Y2C."""
    ycc = _mipu_stage12_ycc(rgb_lin, tones_f, cmat_6, gamma=gamma, stock_y2c=stock_y2c)
    return _y2c_rgb(_hsl_ycc(ycc, sectors_q8), y2c_5)


def _hsl_ycc(ycc, sectors_q8):
    import numpy as np
    y, cb, cr = ycc
    sec = np.asarray(sectors_q8, dtype=np.float64) / 256.0
    hw_map = np.asarray(HSL_HUE_TO_HW, dtype=np.int32)
    ang = np.arctan2(cr, cb) % (2.0 * np.pi)
    hf = ang * (HSL_SECTORS / (2.0 * np.pi))
    h0 = np.floor(hf).astype(np.int32) % HSL_SECTORS
    h1 = (h0 + 1) % HSL_SECTORS
    fr = hf - np.floor(hf)
    k0, k1 = hw_map[h0], hw_map[h1]
    a = sec[k0, 0] * (1.0 - fr) + sec[k1, 0] * fr
    b = sec[k0, 1] * (1.0 - fr) + sec[k1, 1] * fr
    e = sec[k0, 2] * (1.0 - fr) + sec[k1, 2] * fr
    f = sec[k0, 3] * (1.0 - fr) + sec[k1, 3] * fr
    y2 = y + HSL_EF_GAIN * (e * cb + f * cr)
    cb2 = a * cb + b * cr
    cr2 = -b * cb + a * cr

    return y2, cb2, cr2


def _solve_hs01_sectors(rgb_lin, tgt, sw, p, reg_s=0.35, reg_id=0.04, reg_ef_s=0.5, reg_ef_0=0.08):
    """Closed-form circularly-smooth linear least-squares for 32-sector HS01 (a, b, e, f) in Q8."""
    import numpy as np
    cmat_6, tones_f, y2c_5 = list(p[:6]), p[6:57].reshape(3, 17), list(p[57:62])
    y, cb, cr = _mipu_stage12_ycc(rgb_lin, tones_f, cmat_6)
    anchors_x = np.array([0.0, 0.125, 0.25, 0.5, 0.75, 0.875, 1.0])
    anchors_y = np.array([y2c_5[0], y2c_5[0], y2c_5[1], y2c_5[2], y2c_5[3], y2c_5[4], y2c_5[4]])
    y2c_s = np.interp(y, anchors_x, anchors_y)

    yt = 0.299 * tgt[:, 0] + 0.587 * tgt[:, 1] + 0.114 * tgt[:, 2]
    cbt = -0.168736 * tgt[:, 0] - 0.331264 * tgt[:, 1] + 0.5 * tgt[:, 2]
    crt = 0.5 * tgt[:, 0] - 0.418688 * tgt[:, 1] - 0.081312 * tgt[:, 2]

    ang = np.arctan2(cr, cb) % (2.0 * np.pi)
    hf = ang * (HSL_SECTORS / (2.0 * np.pi))
    h0 = np.floor(hf).astype(np.int32) % HSL_SECTORS
    h1 = (h0 + 1) % HSL_SECTORS
    fr = hf - np.floor(hf)
    N = len(y)
    Phi = np.zeros((N, HSL_SECTORS), dtype=np.float64)
    idx_n = np.arange(N)
    Phi[idx_n, h0] += (1.0 - fr)
    Phi[idx_n, h1] += fr

    D1 = np.zeros((HSL_SECTORS, HSL_SECTORS), dtype=np.float64)
    for k in range(HSL_SECTORS):
        D1[k, k] = -1.0
        D1[k, (k + 1) % HSL_SECTORS] = 1.0
    S = D1.T @ D1
    I32 = np.eye(HSL_SECTORS)
    Z32 = np.zeros((HSL_SECTORS, HSL_SECTORS))

    A_cb = np.hstack([Phi * (y2c_s * cb * sw)[:, None], Phi * (y2c_s * cr * sw)[:, None]])
    A_cr = np.hstack([Phi * (y2c_s * cr * sw)[:, None], Phi * (-y2c_s * cb * sw)[:, None]])
    A_ab = np.vstack([A_cb, A_cr])
    b_ab = np.concatenate([cbt * sw, crt * sw])
    H_ab = A_ab.T @ A_ab + np.block([[reg_s * S + reg_id * I32, Z32], [Z32, reg_s * S + reg_id * I32]])
    rhs_ab = A_ab.T @ b_ab + np.concatenate([np.full(HSL_SECTORS, reg_id), np.zeros(HSL_SECTORS)])
    sol_ab = np.linalg.solve(H_ab, rhs_ab)
    a_32 = np.clip(sol_ab[:HSL_SECTORS], 0.25, 2.0)
    b_32 = np.clip(sol_ab[HSL_SECTORS:], -1.0, 1.0)

    A_ef = np.hstack([Phi * (HSL_EF_GAIN * cb * sw)[:, None], Phi * (HSL_EF_GAIN * cr * sw)[:, None]])
    b_ef = (yt - y) * sw
    H_ef = A_ef.T @ A_ef + np.block([[reg_ef_s * S + reg_ef_0 * I32, Z32], [Z32, reg_ef_s * S + reg_ef_0 * I32]])
    sol_ef = np.linalg.solve(H_ef, A_ef.T @ b_ef)
    e_32 = np.clip(sol_ef[:HSL_SECTORS], -0.75, 0.75)
    f_32 = np.clip(sol_ef[HSL_SECTORS:], -0.75, 0.75)

    hw_sectors = [(256, 0, 0, 0)] * HSL_SECTORS
    for h in range(HSL_SECTORS):
        hw_sectors[HSL_HUE_TO_HW[h]] = (
            max(64, min(512, int(round(float(a_32[h]) * 256.0)))),
            max(-256, min(256, int(round(float(b_32[h]) * 256.0)))),
            max(-192, min(192, int(round(float(e_32[h]) * 256.0)))),
            max(-192, min(192, int(round(float(f_32[h]) * 256.0)))),
        )
    return hw_sectors


def compile_hs01(grid65_u16, compiled):
    """Fit a 32-sector per-hue YCbCr grading block ('HS01') on top of compiled MP01.

    Solves closed-form circularly-smooth linear least-squares for per-hue chroma
    rotation+saturation (a, b) and per-hue luminance shift (e, f) in Q8 (256 = 1.0).
    Only enables HS01 if the quantized 32-sector table strictly lowers perceptual Lab
    error over MP01 alone; B&W LUTs and identity LUTs stay disabled (flags=0).
    """
    import numpy as np
    identity = [(256, 0, 0, 0)] * HSL_SECTORS
    if compiled.get('flags', 0) & MIPU_FLAG_BW:
        return dict(flags=0, sectors=identity)

    xs = np.linspace(0.0, 1.0, 17)
    B, G, R = np.meshgrid(xs, xs, xs, indexing='ij')
    rgb_in = np.stack((R, G, B), axis=-1).reshape(-1, 3)
    rgb_lin = np.power(rgb_in, 2.2)
    tgt = grid65_u16[::4, ::4, ::4].astype(np.float64).reshape(-1, 3) / 65535.0
    tgt_lab = _srgb_to_lab(tgt)
    w = photo_weight(rgb_in)
    sw = np.sqrt(w / np.mean(w))

    p = _mipu_params(compiled)
    cmat_6, tones_f, y2c_5 = list(p[:6]), p[6:57].reshape(3, 17), list(p[57:62])
    base_pred = _mipu_forward(rgb_lin, tones_f, cmat_6, y2c_5)
    base_cost = float(np.sum(((_srgb_to_lab(base_pred) - tgt_lab) * sw[:, None]) ** 2))

    sectors = _solve_hs01_sectors(rgb_lin, tgt, sw, p)
    hsl_pred = _mipu_forward_hsl(rgb_lin, tones_f, cmat_6, y2c_5, sectors)
    hsl_cost = float(np.sum(((_srgb_to_lab(hsl_pred) - tgt_lab) * sw[:, None]) ** 2))
    if hsl_cost < base_cost * 0.98:
        return dict(flags=HSL_FLAG_VALID, sectors=sectors)
    return dict(flags=0, sectors=identity)


def compile_grid65_to_preview(grid65_u16):
    """Jointly compile MP01 + HS01 hardware preview tables via alternating optimization.

    Round 1 fits MP01 (with safe CMAT bounds + regularization) and solves 32-sector HS01;
    Round 2 re-optimizes MP01 through the 4-stage pipeline with HS01 active, then re-solves
    HS01. Lets per-hue film shifts live in HS01 instead of distorting the global linear CMAT.
    """
    import numpy as np
    identity = [(256, 0, 0, 0)] * HSL_SECTORS
    legacy = compile_grid65_to_mipu_legacy(grid65_u16)
    if legacy['flags'] & MIPU_FLAG_BW:
        return _fit_bw_cmat(grid65_u16, legacy), dict(flags=0, sectors=identity)

    xs = np.linspace(0.0, 1.0, 17)
    B, G, R = np.meshgrid(xs, xs, xs, indexing='ij')
    rgb_in = np.stack((R, G, B), axis=-1).reshape(-1, 3)
    rgb_lin = np.power(rgb_in, 2.2)
    tgt = grid65_u16[::4, ::4, ::4].astype(np.float64).reshape(-1, 3) / 65535.0
    tgt_lab = _srgb_to_lab(tgt)
    w = photo_weight(rgb_in)
    sw = np.sqrt(w / np.mean(w))

    start = _mipu_params(legacy)
    p1 = _lm_refine_mipu(rgb_lin, tgt_lab, sw, start, sectors=None, iterations=18, cmat_reg=6.0)
    mp1 = _mipu_quantize(p1)
    q1 = _mipu_params(mp1)
    cost_mp1 = float(np.sum(((_srgb_to_lab(_mipu_forward(
        rgb_lin, q1[6:57].reshape(3, 17), list(q1[:6]), list(q1[57:62]))) - tgt_lab) * sw[:, None]) ** 2))
    cost_leg = float(np.sum(((_srgb_to_lab(_mipu_forward(
        rgb_lin, start[6:57].reshape(3, 17), list(start[:6]), list(start[57:62]))) - tgt_lab) * sw[:, None]) ** 2))
    best_mp_only = mp1 if cost_mp1 < cost_leg else legacy
    best_mp_cost = min(cost_mp1, cost_leg)

    sectors1 = _solve_hs01_sectors(rgb_lin, tgt, sw, p1)
    p2 = _lm_refine_mipu(rgb_lin, tgt_lab, sw, p1, sectors=sectors1, iterations=18, cmat_reg=6.0)
    sectors2 = _solve_hs01_sectors(rgb_lin, tgt, sw, p2)
    mp2 = _mipu_quantize(p2)
    q2 = _mipu_params(mp2)
    cost_joint = float(np.sum(((_srgb_to_lab(_mipu_forward_hsl(
        rgb_lin, q2[6:57].reshape(3, 17), list(q2[:6]), list(q2[57:62]), sectors2)) - tgt_lab) * sw[:, None]) ** 2))

    if cost_joint < best_mp_cost * 0.98:
        return mp2, dict(flags=HSL_FLAG_VALID, sectors=sectors2)
    return best_mp_only, dict(flags=0, sectors=identity)
