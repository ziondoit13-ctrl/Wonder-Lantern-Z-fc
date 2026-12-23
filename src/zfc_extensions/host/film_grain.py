"""Host reference for the film grain added to the JPEG encoder input (Wonder Lantern Z5 FILM A52, MIT)."""

STYLE_OFF, STYLE_FUJI400, STYLE_HP5 = range(3)
STYLES = ('OFF', 'FUJI400', 'HP5')
STRENGTHS = 6
DEFAULT_STRENGTH = 3
STRENGTH_ORDER = tuple((DEFAULT_STRENGTH - 1 + i) % STRENGTHS + 1 for i in range(STRENGTHS))

EDGE = 256
FIELD_BYTES = EDGE * EDGE
LUT_BYTES = 1024
FILTERS = {STYLE_FUJI400: (34, 17, -2, 14), STYLE_HP5: (30, 12, -4, 16)}
GAINS = {STYLE_FUJI400: (0, 77, 118, 156, 182, 151, 109, 64, 0),
         STYLE_HP5: (0, 102, 128, 174, 187, 169, 139, 77, 0)}
FIELDS_OFFSET = 0
LUTS_OFFSET = 2 * FIELD_BYTES
DATA_BYTES = LUTS_OFFSET + 2 * STRENGTHS * 2 * LUT_BYTES
SEED_ROW = 0x9E3779B1
SEED_COLUMN = 0x85EBCA6B
M32 = 0xFFFFFFFF


def hash32(value):
    value &= M32
    value ^= value >> 16
    value = (value * 0x7FEB352D) & M32
    value ^= value >> 15
    value = (value * 0x846CA68B) & M32
    return value ^ (value >> 16)


def field(style):
    """Build a periodic 256x256 field using the same unsigned mixer as the payload."""
    import numpy as np

    k1, k2, k3, scale = FILTERS[style]
    hashes = hash32(np.arange(FIELD_BYTES, dtype=np.uint32))
    white = (hashes & 255).astype(np.int32) - ((hashes >> 8) & 255).astype(np.int32)

    def filtered(pixels, axis):
        result = pixels * 64
        for distance, k in enumerate((k1, k2, k3), 1):
            result += k * (np.roll(pixels, distance, axis) + np.roll(pixels, -distance, axis))
        return result

    horizontal = (filtered(white.reshape(EDGE, EDGE), 1) + 32) >> 6
    levels = (filtered(horizontal, 0) * scale + 8192) >> 14
    return (np.clip(levels, -31, 31) + 32).astype(np.uint8).tobytes()


def steps(style, strength, preview):
    gain = GAINS[style]
    out = []
    for y in range(256):
        k, f = y >> 5, y & 31
        q8 = (gain[k] * (32 - f) + gain[k + 1] * f + 16) >> 5
        scaled = q8 * (strength + 1)
        out.append((scaled * 5 + 256) >> 9 if preview else (scaled + 32) >> 6)
    return out


def lut(style, strength, preview):
    tone = steps(style, strength, preview)
    return bytes(tone[s >> 2] for s in range(LUT_BYTES))


def lut_offset(style, strength, preview):
    return LUTS_OFFSET + (((style - 1) * STRENGTHS + strength - 1) * 2 + bool(preview)) * LUT_BYTES


def field_offset(style):
    return FIELDS_OFFSET + (style - 1) * FIELD_BYTES


_BLOB = None


def data_blob():
    global _BLOB
    if _BLOB is None:
        parts = [field(STYLE_FUJI400), field(STYLE_HP5)]
        for style in (STYLE_FUJI400, STYLE_HP5):
            for strength in range(1, STRENGTHS + 1):
                parts += [lut(style, strength, False), lut(style, strength, True)]
        _BLOB = b''.join(parts)
        if len(_BLOB) != DATA_BYTES:
            raise AssertionError('film grain table layout')
    return _BLOB


def _sat(v):
    return 0 if v < 0 else 255 if v > 255 else v


def grain_word(v, noise, table):
    total = sum((v >> s) & 255 for s in (0, 8, 16, 24))
    step = table[total]
    out = 0
    for s in (0, 8, 16, 24):
        level = (noise >> s) & 255
        delta = ((level - 32) * step + 8) >> 4
        out |= _sat(((v >> s) & 255) + delta) << s
    return out


def phase(seed, y, x_word):
    return hash32(seed ^ (((y >> 8) * SEED_ROW) & M32) ^ ((x_word * SEED_COLUMN) & M32))


def grain_plane(plane, stride, width, height, style, strength, preview, seed, data=None):
    """Return a grained copy, preserving row padding and the original plane."""
    import numpy as np

    if style == STYLE_OFF:
        return bytes(plane)
    if style not in FILTERS or not 1 <= strength <= STRENGTHS:
        raise ValueError('invalid grain style or strength')
    if width <= 0 or width % 4 or height <= 0 or stride < width or len(plane) < (height - 1) * stride + width:
        raise ValueError('invalid film grain plane')
    if data is None:
        data = data_blob()
    if len(data) != DATA_BYTES:
        raise ValueError('invalid film grain data length')
    tiles = np.frombuffer(data, np.uint8, FIELD_BYTES, field_offset(style)).reshape(EDGE, 64, 4)
    table = np.frombuffer(data, np.uint8, LUT_BYTES, lut_offset(style, strength, preview))
    out = bytearray(plane)
    words = width // 4
    pixels = np.ndarray((height, words, 4), np.uint8, buffer=out, strides=(stride, 4, 1))
    x = np.arange(words, dtype=np.int32)
    # Each 256x256 tile shares a phase. Only materialize 64 rows of noise at a time.
    for page in range(0, height, EDGE):
        phases = np.array([phase(seed | 1, page, col) for col in range(0, words, 64)], np.uint32)
        offsets = phases[x >> 6]
        tx = (x + (offsets & 56).astype(np.int32)) & 63
        shift = ((offsets >> 8) & 255).astype(np.int32)
        for start in range(page, min(height, page + EDGE), 64):
            stop = min(height, start + 64)
            ty = (np.arange(start, stop, dtype=np.int32)[:, None] + shift) & 255
            noise = tiles[ty, tx].astype(np.int32) - 32
            block = pixels[start:stop]
            step = table[block.sum(axis=2, dtype=np.uint16)]
            delta = (noise * step[:, :, None] + 8) >> 4
            block[:] = np.clip(block + delta, 0, 255)
    return bytes(out)
