# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
"""Host-side 3D LUT core: .cube parsing, trilinear lookup, camera binary format.

The supported on-camera subset is 3D integer-size tables (2..65 per side),
shared domain via DOMAIN_MIN/MAX, RGB channels in .cube order (red fastest).
This is the legacy WL3L reference. The Z fc photo slots use YF4, implemented
in the separate photo_lut module.
"""
import math
import struct

BINARY_MAGIC = b'WL3L'
BINARY_HEADER = struct.Struct('<4s9H')
# Header: magic, version=1, size, reserved, domain_min r/g/b and domain_max
# r/g/b as u16 on a 0..65535 scale of [0,1]. Data follows: size**3 pixels,
# .cube order (red fastest), each pixel three little-endian u16 channels
# normalized into the domain.
BINARY_VERSION = 1
MAX_SIZE = 65
MIN_SIZE = 2


class CubeError(ValueError):
    """The .cube file is outside the supported subset or malformed."""


def parse_cube(text):
    """Parse a .cube document into (size, domain, table) or raise CubeError.

    table is a flat tuple of 3*size**3 floats in .cube order. Unrecognised
    directives and missing data are errors, matching the reject-don't-ignore
    subset rule.
    """
    size = None
    domain_min = (0.0, 0.0, 0.0)
    domain_max = (1.0, 1.0, 1.0)
    title = None
    values = []
    domains = set()
    for number, raw in enumerate(text.removeprefix('\ufeff').splitlines(), 1):
        line = raw.strip()
        if line[:5].upper() != 'TITLE':
            line = line.partition('#')[0].strip()
        if not line:
            continue
        parts = line.split()
        keyword = parts[0].upper()
        if keyword == 'TITLE':
            title = line[5:].strip().strip('"')
            continue
        if keyword == 'LUT_3D_SIZE':
            if len(parts) != 2 or size is not None:
                raise CubeError(f'line {number}: bad or duplicate LUT_3D_SIZE')
            try:
                size = int(parts[1])
            except ValueError:
                raise CubeError(f'line {number}: LUT_3D_SIZE is not an integer') from None
            if not MIN_SIZE <= size <= MAX_SIZE:
                raise CubeError(f'line {number}: LUT_3D_SIZE {size} outside {MIN_SIZE}..{MAX_SIZE}')
            continue
        if keyword == 'LUT_1D_SIZE':
            raise CubeError(f'line {number}: 1D LUT files are not supported')
        if keyword in ('DOMAIN_MIN', 'DOMAIN_MAX'):
            if keyword in domains:
                raise CubeError(f'line {number}: duplicate {keyword}')
            domains.add(keyword)
            if len(parts) != 4:
                raise CubeError(f'line {number}: {keyword} needs exactly three values')
            try:
                triple = tuple(float(part) for part in parts[1:])
            except ValueError:
                raise CubeError(f'line {number}: {keyword} value is not a number') from None
            if not all(map(math.isfinite, triple)):
                raise CubeError(f'line {number}: non-finite {keyword}')
            if keyword == 'DOMAIN_MIN':
                domain_min = triple
            else:
                domain_max = triple
            continue
        # Everything else must be a table row of exactly three numbers.
        try:
            values.append(tuple(float(part) for part in parts))
        except ValueError:
            raise CubeError(f'line {number}: unknown directive {parts[0]!r}') from None
        if len(values) > (size or MAX_SIZE) ** 3:
            raise CubeError(f'line {number}: too many table rows')
        if len(values[-1]) != 3:
            raise CubeError(f'line {number}: table rows need exactly three channels')
    if size is None:
        raise CubeError('missing LUT_3D_SIZE')
    if len(values) != size ** 3:
        raise CubeError(f'expected {size ** 3} table rows, found {len(values)}')
    if any(not (lo < hi) for lo, hi in zip(domain_min, domain_max)):
        raise CubeError('DOMAIN_MIN must be below DOMAIN_MAX on every axis')
    table = []
    for row in values:
        for channel, (lo, hi) in zip(row, zip(domain_min, domain_max)):
            if not lo - 1e-9 <= channel <= hi + 1e-9:
                raise CubeError(f'table value {channel} outside domain {lo}..{hi}')
        table.extend(row)
    return dict(size=size, domain_min=domain_min, domain_max=domain_max,
                title=title, table=tuple(table))


def trilinear(size, domain_min, domain_max, table, red, green, blue):
    """One RGB lookup through the table; input clamped to the domain.

    Coordinates map linearly from the domain onto node indices, then a
    trilinear interpolation runs inside the enclosing cell. Pure Python; the
    ARM core implements the same arithmetic in fixed point for on-camera use.
    """
    spans = tuple(hi - lo for lo, hi in zip(domain_min, domain_max))
    coords = []
    for value, lo, span in ((red, domain_min[0], spans[0]),
                            (green, domain_min[1], spans[1]),
                            (blue, domain_min[2], spans[2])):
        clamped = min(max(value, lo), lo + span)
        coords.append((clamped - lo) / span * (size - 1) if span else 0.0)
    out = []
    for channel in range(3):
        base = [min(int(coords[axis]), size - 2) for axis in range(3)]
        frac = [coords[axis] - base[axis] for axis in range(3)]
        total = 0.0
        for index in range(8):
            dx = base[0] + (index & 1)
            dy = base[1] + ((index >> 1) & 1)
            dz = base[2] + ((index >> 2) & 1)
            weight = ((frac[0] if index & 1 else 1.0 - frac[0])
                      * (frac[1] if index & 2 else 1.0 - frac[1])
                      * (frac[2] if index & 4 else 1.0 - frac[2]))
            total += table[(dx + size * (dy + size * dz)) * 3 + channel] * weight
        out.append(total)
    return tuple(out)


def pack_binary(size, domain_min, domain_max, table):
    """Pack the parsed table into the camera binary format.

    Domain endpoints are stored on a full 0..65535 scale of [0,1]; the camera
    maps incoming 8-bit RGB (x*257) into [domain_min, domain_max] with the
    same arithmetic the host reference uses here.
    """
    import numpy as np
    if not isinstance(size, int) or not MIN_SIZE <= size <= MAX_SIZE:
        raise CubeError(f'binary LUT size outside {MIN_SIZE}..{MAX_SIZE}')
    lo, hi = np.asarray(domain_min, dtype=np.float64), np.asarray(domain_max, dtype=np.float64)
    if lo.shape != (3,) or hi.shape != (3,):
        raise CubeError('binary LUT domain needs three axes')
    endpoints = np.concatenate((lo, hi))
    if not np.all((endpoints >= -1e-9) & (endpoints <= 1.0 + 1e-9)):
        raise CubeError('binary LUT domain endpoints must lie within [0, 1]')
    fields = np.rint(endpoints * 65535.0).astype(np.int32)
    if np.any(fields[:3] >= fields[3:]):
        raise CubeError('binary LUT domain is empty after 16-bit quantization')
    values = np.asarray(table, dtype=np.float64)
    if values.size != size ** 3 * 3 or not np.isfinite(values).all():
        raise CubeError('invalid binary LUT sample count or non-finite table value')
    normalized = (values.reshape(-1, 3) - lo) / (hi - lo)
    data = np.rint(np.clip(normalized, 0.0, 1.0) * 65535.0).astype('<u2')
    return BINARY_HEADER.pack(BINARY_MAGIC, BINARY_VERSION, size, 0, *fields) + data.tobytes()


def _validated_header(payload):
    if len(payload) < BINARY_HEADER.size:
        raise CubeError('truncated binary LUT header')
    fields = BINARY_HEADER.unpack_from(payload)
    if fields[0] != BINARY_MAGIC or fields[1] != BINARY_VERSION or fields[3]:
        raise CubeError('not a WL3L v1 binary LUT')
    size = fields[2]
    if not MIN_SIZE <= size <= MAX_SIZE:
        raise CubeError(f'binary LUT size {size} outside {MIN_SIZE}..{MAX_SIZE}')
    if any(lo >= hi for lo, hi in zip(fields[4:7], fields[7:10])):
        raise CubeError('binary LUT domain is empty')
    expected = BINARY_HEADER.size + size ** 3 * 6
    if len(payload) != expected:
        raise CubeError(f'binary LUT data length {len(payload)} != {expected}')
    return fields


def unpack_binary(payload):
    """Inverse of pack_binary, returning a parse_cube-shaped dict."""
    import numpy as np
    fields = _validated_header(payload)
    mins = tuple(v / 65535.0 for v in fields[4:7])
    maxs = tuple(v / 65535.0 for v in fields[7:10])
    raw = np.frombuffer(payload, dtype='<u2', offset=BINARY_HEADER.size).reshape(-1, 3)
    table = mins + raw / 65535.0 * (np.array(maxs) - mins)
    return dict(size=fields[2], domain_min=mins, domain_max=maxs,
                title=None, table=tuple(table.ravel().tolist()))


def identity_cube(size=17):
    """A reference identity table with the canonical domain."""
    rows = []
    for blue in range(size):
        for green in range(size):
            for red in range(size):
                rows.append((red / (size - 1), green / (size - 1), blue / (size - 1)))
    lines = [f'TITLE Identity {size}', f'LUT_3D_SIZE {size}', '']
    for row in rows:
        lines.append(' '.join(f'{value:.6f}' for value in row))
    return '\n'.join(lines) + '\n'


# BT.601 limited-range (JFIF) YCbCr <-> 8-bit RGB, the assumed camera plane
# contract pending the on-device controlled test. Cb first in the interleaved
# pair is also pending; both knobs live here so device trials tune one module.
Y_OFFSET, Y_SPAN = 16, 219
C_OFFSET, C_SPAN = 128, 224

# Integer fixed-point contract shared with the ARM core (tools/lut_core_asm.py):
# forward uses Q8.8 products of the float factors, reverse uses Q2.14 of the
# limited-range factors. The ARM core must match these bit for bit.
FWD_Y_SCALE = 1193      # (y-16) * 1193 >> 10
FWD_CR_R = 359          # 1.402 << 8
FWD_CB_G = 88           # 0.344136 << 8
FWD_CR_G = 183          # 0.714136 << 8
FWD_CB_B = 454          # 1.772 << 8
REV_Y_R, REV_Y_G, REV_Y_B = 4208, 8262, 1604      # limited-range rows, Q2.14
REV_CB_R, REV_CB_G, REV_CB_B = -2428, -4768, 7196
REV_CR_R, REV_CR_G, REV_CR_B = 7196, -6026, -1170


def clamp8(value):
    return max(0, min(255, value))


def ycbcr_to_rgb_int(y, cb, cr):
    """The exact integer forward conversion the ARM core performs."""
    ys = (y - Y_OFFSET) * FWD_Y_SCALE >> 10
    cb8, cr8 = cb - C_OFFSET, cr - C_OFFSET
    red = ys + ((cr8 * FWD_CR_R + 128) >> 8)
    green = ys - ((cb8 * FWD_CB_G + 128) >> 8) - ((cr8 * FWD_CR_G + 128) >> 8)
    blue = ys + ((cb8 * FWD_CB_B + 128) >> 8)
    return clamp8(red), clamp8(green), clamp8(blue)


def rgb_to_ycbcr_int(red, green, blue):
    """The exact integer reverse conversion the ARM core performs."""
    def channel(r_coeff, g_coeff, b_coeff, offset, low, high):
        value = offset + ((red * r_coeff + green * g_coeff + blue * b_coeff + 8192) >> 14)
        return max(low, min(high, value))
    y = channel(REV_Y_R, REV_Y_G, REV_Y_B, Y_OFFSET, Y_OFFSET, Y_OFFSET + Y_SPAN)
    cb = channel(REV_CB_R, REV_CB_G, REV_CB_B, C_OFFSET, 16, 240)
    cr = channel(REV_CR_R, REV_CR_G, REV_CR_B, C_OFFSET, 16, 240)
    return y, cb, cr


def trilinear_int(block_data, red, green, blue):
    """The exact fixed-point lookup the ARM core performs over a packed binary.

    block_data is a full WL3L payload. Returns three 0..255 integers.
    """
    fields = _validated_header(block_data)
    size = fields[2]
    mins = fields[4:7]
    maxs = fields[7:10]
    table_offset = BINARY_HEADER.size

    def axis(value8, lo, hi):
        coord = max(lo, min(hi, value8 * 257))
        span = hi - lo
        t = ((coord - lo) << 16) // span
        pos = t * (size - 1) >> 16
        base = min(pos, size - 2)
        # Both weights must stay inside u16: at an exact node position one
        # weight would be 0 or 65536, and a 65536 weight multiplied by another
        # 65536 weight overflows the 32-bit product the ARM core computes.
        hi_w = min(t * (size - 1) - (base << 16), 65535)
        lo_w = min(65536 - hi_w, 65535)
        return base, lo_w, hi_w

    base_r, wlo_r, whi_r = axis(red, mins[0], maxs[0])
    base_g, wlo_g, whi_g = axis(green, mins[1], maxs[1])
    base_b, wlo_b, whi_b = axis(blue, mins[2], maxs[2])
    row_y = size * 6
    row_z = size * row_y
    red_acc = green_acc = blue_acc = 0
    for index in range(8):
        dx = base_r + (index & 1)
        dy = base_g + ((index >> 1) & 1)
        dz = base_b + ((index >> 2) & 1)
        r, g, b = struct.unpack_from('<3H', block_data, table_offset + dx*6 + dy*row_y + dz*row_z)
        weight = (whi_r if index & 1 else wlo_r) * (whi_g if index & 2 else wlo_g) >> 16
        weight = weight * (whi_b if index & 4 else wlo_b) >> 16
        red_acc += r * weight >> 16
        green_acc += g * weight >> 16
        blue_acc += b * weight >> 16
    return clamp8(red_acc >> 8), clamp8(green_acc >> 8), clamp8(blue_acc >> 8)


def lut_effect_int(block_data, y, cb, cr):
    """Full pixel contract: forward conversion, LUT, reverse conversion."""
    return rgb_to_ycbcr_int(*trilinear_int(block_data, *ycbcr_to_rgb_int(y, cb, cr)))


def _wl3l_block(fields, table, y, c):
    """Vectorized fixed-point reference. Keep all three rounding steps per corner."""
    import numpy as np
    size = fields[2]
    ys = (y.astype(np.int32) - Y_OFFSET) * FWD_Y_SCALE >> 10
    chroma = c.astype(np.int32) - C_OFFSET
    cb = np.repeat(chroma[:, ::2], 2, axis=1)[:, :y.shape[1]]
    cr = np.repeat(chroma[:, 1::2], 2, axis=1)[:, :y.shape[1]]

    def axis(value, lo, hi):
        # 65535 << 16 and 65535 * 65535 both fit in unsigned 32 bits.
        coord = np.clip(value, 0, 255).astype(np.uint32) * 257
        t = ((np.clip(coord, lo, hi) - lo) << 16) // (hi - lo)
        scaled = t * (size - 1)
        base = np.minimum(scaled >> 16, size - 2)
        hi_w = np.minimum(scaled - (base << 16), 65535)
        return base, (np.minimum(65536 - hi_w, 65535), hi_w)

    ir, wr = axis(ys + ((cr * FWD_CR_R + 128) >> 8), fields[4], fields[7])
    ig, wg = axis(ys - ((cb * FWD_CB_G + 128) >> 8) - ((cr * FWD_CR_G + 128) >> 8), fields[5], fields[8])
    ib, wb = axis(ys + ((cb * FWD_CB_B + 128) >> 8), fields[6], fields[9])
    first = (ib * size + ig) * size + ir
    rgb = np.zeros((*y.shape, 3), dtype=np.uint32)
    for z in range(2):
        for g in range(2):
            for r in range(2):
                weight = ((wr[r] * wg[g]) >> 16) * wb[z] >> 16
                sample = table[first + (z * size + g) * size + r]
                rgb += sample * weight[..., None] >> 16
    red, green, blue = np.moveaxis(np.minimum(rgb >> 8, 255).astype(np.int32), -1, 0)

    def channel(r, g, b, offset, high):
        return np.clip(offset + ((red*r + green*g + blue*b + 8192) >> 14), 16, high)

    y = channel(REV_Y_R, REV_Y_G, REV_Y_B, Y_OFFSET, Y_OFFSET + Y_SPAN)
    c = np.empty_like(c)
    for i, values in enumerate((channel(REV_CB_R, REV_CB_G, REV_CB_B, C_OFFSET, 240),
                                channel(REV_CR_R, REV_CR_G, REV_CR_B, C_OFFSET, 240))):
        # An odd trailing pixel owns the last pair.
        c[:, i::2] = values[:, ::2]
        pairs = values.shape[1] // 2
        c[:, i:2*pairs:2] = (values[:, :2*pairs:2] + values[:, 1::2]) >> 1
    return y, c


def apply_frame_int(block_data, y_plane, c_plane, width, height, stride_y, stride_c,
                    x0=0, y0=0, base_y=None, base_c=None):
    """The exact frame contract the ARM core implements, as host reference.

    Processes chroma pairs: both pixels of a pair are converted independently
    and the output Cb/Cr pair is the floor average of the two results. An
    odd trailing pixel writes its own chroma to both bytes. The window starts
    at (x0, y0); base_y/base_c override the untouched-output bytes (the core
    leaves bytes outside the window at whatever the output planes held).
    Returns the new (y_plane, c_plane) as bytearrays.
    """
    import numpy as np
    fields = _validated_header(block_data)
    table = np.frombuffer(block_data, dtype='<u2', offset=BINARY_HEADER.size).reshape(-1, 3)
    if min(x0, y0, width, height) < 0:
        raise CubeError('negative frame window')
    y_out = bytearray(base_y if base_y is not None else y_plane)
    c_out = bytearray(base_c if base_c is not None else c_plane)
    if not width or not height:
        return y_out, c_out

    def window(buf, stride, n):
        if isinstance(buf, (list, tuple)):
            buf = bytes(buf)
        if x0 + n > stride or len(buf) < (y0 + height - 1) * stride + x0 + n:
            raise CubeError('frame window exceeds plane or pitch')
        return np.ndarray((height, n), np.uint8, buffer=buf, offset=y0*stride + x0, strides=(stride, 1))

    chroma_width = width + (width & 1)
    y_in, c_in = window(y_plane, stride_y, width), window(c_plane, stride_c, chroma_width)
    y_dst, c_dst = window(y_out, stride_y, width), window(c_out, stride_c, chroma_width)
    rows = max(1, 65536 // width)
    for start in range(0, height, rows):
        slab = slice(start, start + rows)
        y_dst[slab], c_dst[slab] = _wl3l_block(fields, table, y_in[slab], c_in[slab])
    return y_out, c_out


def ycbcr_to_rgb(y, cb, cr):
    """Limited-range BT.601 one pixel; inputs/outputs 0..255 integers."""
    ys = (y - Y_OFFSET) * (255 / Y_SPAN)
    cs = cb - C_OFFSET
    crs = cr - C_OFFSET
    red = ys + 1.402 * crs
    green = ys - 0.344136 * cs - 0.714136 * crs
    blue = ys + 1.772 * cs
    return tuple(max(0, min(255, round(value))) for value in (red, green, blue))


def rgb_to_ycbcr(red, green, blue):
    """Inverse of ycbcr_to_rgb; returns (y, cb, cr) 0..255 integers."""
    red_s, green_s, blue_s = red, green, blue
    y = Y_OFFSET + 0.256788 * red_s + 0.504129 * green_s + 0.097906 * blue_s
    cb = C_OFFSET - 0.148223 * red_s - 0.290993 * green_s + 0.439216 * blue_s
    cr = C_OFFSET + 0.439216 * red_s - 0.367788 * green_s - 0.071427 * blue_s
    return tuple(max(0, min(255, round(value))) for value in (y, cb, cr))
