"""Check the three image effects against their actual Cortex-A7 C kernels.

The optional ARM toolchain is used only in a temporary directory. Each small
entry point calls an existing pure pixel kernel with synthetic planes, keeping
camera OS, DMA and memory allocation outside the comparison.
"""
import hashlib
from pathlib import Path
import struct
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

from unicorn import UC_HOOK_CODE

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.host import film_grain as grain, skin_soften as skin, soft_focus as soft
from zfc_extensions.features.photo import film_grain_payload, skin_soften_payload, soft_focus_payload

ROOT = Path(__file__).resolve().parents[1]
PLANE, SCRATCH, ARG = 0x30000000, 0x31000000, DATA + 256
GCC = shutil.which('arm-none-eabi-gcc')
OBJCOPY = shutil.which('arm-none-eabi-objcopy')
ENTRIES = {
    'skin_soften': '''return f5_region((u8 *)a[0], a[1], a[2], a[3], (const f5_ell *)a[4],
                             a[5], a[6], a[7], (u8 *)a[8]);''',
    'soft_focus': '''return apply_soft((u8 *)a[0], a[1], a[2], a[3], a[4], a[5], a[6], 0);''',
    'film_grain': '''grain_rows((u8 *)a[0], a[1], a[2], a[3], a[4],
                             (const u8 *)a[5], (const u8 *)a[6], 0);
                     return 1;''',
}


def compile_kernel(name, entry=None):
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        source, script, elf, raw = [tmp / f'effect.{ext}' for ext in ('c', 'ld', 'elf', 'bin')]
        source.write_text(f'#include "{name}.c"\n'
                          '__attribute__((section(".test"))) u32 run(const u32 *a) {\n'
                          + (entry or ENTRIES[name]) + '\n}\n', encoding='utf-8')
        script.write_text('ENTRY(run)\nSECTIONS { . = ' + hex(CODE) + '; '
                          '.text : { *(.test) *(.text*) *(.rodata*) } }\n', encoding='utf-8')
        subprocess.run([GCC, '-mthumb', '-mcpu=cortex-a7', '-mfloat-abi=soft', '-O2', '-std=c11',
                        '-ffreestanding', '-fno-builtin', '-ffunction-sections', '-fPIE',
                        '-fno-jump-tables', '-nostdlib', '-Wl,--gc-sections', '-T', str(script),
                        '-I', str(ROOT / 'modules' / name), str(source), '-o', str(elf)], check=True)
        subprocess.run([OBJCOPY, '-j', '.text', '-O', 'binary', str(elf), str(raw)], check=True)
        return raw.read_bytes()


def samples(pitch, height, smooth=False):
    rng = random.Random(181)
    if smooth:
        buf = bytearray(rng.randrange(100, 121) for _ in range(pitch * height))
        if smooth == 'mixed':
            for y in range(height):
                start = y * pitch + (y * 3) % (pitch - 8)
                buf[start:start + 8] = b'\xff\x00' * 4
        return buf
    return bytearray(rng.randbytes(pitch * height))


def run(code, src, args, *, extra=b'', ell=None, count=False):
    t = Thumb(code)
    t.uc.mem_map(PLANE, 0x400000)
    scratch_bytes = len(extra) if extra else skin.F5_SCRATCH if ell is not None else soft.SOFT_MEM_BYTES
    t.uc.mem_map(SCRATCH, (scratch_bytes + 4095) & ~4095)
    t.stub(0x10217026, lambda *_: 0)  # Yield in large Soft Focus frames.
    t.uc.mem_write(PLANE, bytes(src))
    if extra:
        t.uc.mem_write(SCRATCH, extra)
    if ell is not None:
        t.put(ARG, *(ell[k] for k in ('x0', 'x1', 'y0', 'y1', 's', 'u0', 't', 'v0')))
    t.put(DATA, *args)
    instructions = 0

    def tick(*_):
        nonlocal instructions
        instructions += 1

    if count:
        t.uc.hook_add(UC_HOOK_CODE, tick)
    result = t.run(DATA, limit=50_000_000)
    return t.uc.mem_read(PLANE, len(src)), result, instructions


def compare_skin(code, w, h, level, smooth, count=False, *, box=None):
    pitch = w + 12
    src = samples(pitch, h, smooth)
    passes, threshold, k = skin.LEVEL_PARAMS[level]
    box = box or (2, w - 3, 3, h - 1)
    pk = skin.f5_pick(w, h, *box, skin.F5_BUDGET)
    base = pk['top'] * pitch + pk['left']
    args = (PLANE + base, pitch, pk['w'], pk['h'], ARG, passes, threshold, k, SCRATCH)
    arm, changed, instructions = run(code, src, args, ell=pk['ell'], count=count)
    expected = skin.f5_region(src, base, pitch, pk['w'], pk['h'], pk['ell'], passes, threshold, k)
    if changed != expected or src != arm:
        raise AssertionError(f'F5 pixel mismatch, ARM changed {changed}, host {expected}')
    return changed, instructions


def compare_soft(code, w, h, style, level=2, smooth=False, count=False):
    pitch = w + 4
    src = samples(pitch, h, smooth)
    arm, result, instructions = run(code, src, (SCRATCH, PLANE, pitch, w, h, style, level), count=count)
    soft.soft_plane(src, w, h, pitch, style, level)
    if result != 1 or src != arm:
        raise AssertionError('Soft Focus pixel mismatch')
    return instructions


def compare_grain(code, w, h, style, strength, preview, count=False):
    seed = 0x12345678
    data = grain.data_blob()
    pitch = w + 12
    src = samples(pitch, h)
    args = (PLANE, pitch, w // 4, h, seed | 1, SCRATCH + grain.field_offset(style),
            SCRATCH + grain.lut_offset(style, strength, preview))
    arm, _, instructions = run(code, src, args, extra=data, count=count)
    if grain.grain_plane(src, pitch, w, h, style, strength, preview, seed) != arm:
        raise AssertionError('Film grain pixel mismatch')
    return instructions


class HostEffects(unittest.TestCase):
    # Whole-plane hashes from the original scalar references at 94aeca2,
    # including padding. Also run on systems without an ARM toolchain.
    def test_grain_all_strengths_and_tile_seams(self):
        self.assertEqual(hashlib.sha256(grain.data_blob()).hexdigest(),
                         '6c4a68d54ca9f53240096379555ae4fb7a6494d287c301e77dd130e2408d7958')
        src = samples(284, 259)
        digest = hashlib.sha256()
        for style in (1, 2):
            for strength in range(1, 7):
                for preview in (False, True):
                    out = grain.grain_plane(src, 284, 276, 259, style, strength, preview, 0x12345678)
                    digest.update(out)
        self.assertEqual(digest.hexdigest(), '4caf357b8ecd7079431539fda25b36127cdc194aad41c5941a5b6d1c09f0998d')
        self.assertEqual(src, samples(284, 259))

    def test_mist_all_grid_steps_and_partial_cells(self):
        digest = hashlib.sha256()
        for w in (48, 301, 603, 1201, 2415, 4819):
            for style in (1, 2):
                for level in range(3):
                    buf = samples(w + 7, 33)
                    soft.soft_plane(buf, w, 33, w + 7, style, level)
                    digest.update(buf)
        self.assertEqual(digest.hexdigest(), 'ed255fd6a36bc457f394ef813dec13fd7209f13cd5a3a9e03b32168cefee8fe8')

    def test_sequential_faces_rounding_and_clipped_boxes(self):
        digest = hashlib.sha256()
        counts = []
        for w, h in ((52, 35), (96, 64), (324, 181)):
            for level in range(1, 4):
                buf = samples(w + 12, h, True)
                faces = [(w // 2, h // 2, w - 4, h - 2), (w // 3, h // 3, 12, 15)]
                done, changed = skin.skin_soften_plane(buf, w, h, w + 12, level, w, h, faces)
                self.assertEqual(done, 2)
                counts.append(changed)
                digest.update(buf)
        self.assertEqual(counts, [436, 524, 628, 1501, 1717, 2132, 15134, 17519, 20745])
        self.assertEqual(digest.hexdigest(), '2d34a6c289cf3d200d4dea9d87f060f739d5a4d9014706034335b7b01d268f1b')
        faces = [(0, 2, 10, 12), (95, 63, 10, 12)]
        self.assertEqual(skin.map_face_boxes(96, 64, faces, 192, 128), [(0, 10, 0, 16), (180, 192, 114, 128)])

    def test_disabled_or_malformed_plane_never_partially_written(self):
        src = samples(32, 16)
        self.assertEqual(grain.grain_plane(src, 32, 32, 16, 0, 0, False, 0), src)
        with self.assertRaises(ValueError):
            grain.grain_plane(src, 32, 32, 16, 1, 0, False, 0)
        with self.assertRaises(ValueError):
            grain.grain_plane(src, 32, 32, 16, 1, 1, False, 0, b'')
        for w, h, pitch in ((32, 16, 28), (32, 17, 32), (32, 16, 33)):
            with self.assertRaises(ValueError):
                grain.grain_plane(src, pitch, w, h, 1, 2, True, 0)
            soft.soft_plane(src, w, h, pitch, 1, 1)
            self.assertEqual(skin.skin_soften_plane(src, w, h, pitch, 3, w, h, [(15, 8, 18, 12)]), (0, 0))
        self.assertEqual(src, samples(32, 16))


class Payloads(unittest.TestCase):
    def test_payloads_and_descriptor_guards(self):
        for module in (film_grain_payload, skin_soften_payload, soft_focus_payload):
            with self.subTest(module=module.__name__):
                self.assertEqual(len(module.CODE), module.SIZE)
                self.assertEqual(hashlib.sha256(module.CODE).hexdigest(), module.SHA256)
                t = Thumb(module.CODE)
                state, ctx, info, desc = DATA + 512, DATA + 1024, DATA + 2048, DATA + 3072
                t.put(DATA, ARG, ctx, 0x100A621F, state, SCRATCH)
                t.put(state, 1)
                t.put(ctx + 0x3A4, info)
                t.put(info + 0x220, 3)
                t.put(ARG, desc)
                for fmt, rows, uv in ((1, 8, PLANE), (1, 8, PLANE - 4), (2, 9, PLANE + 1024)):
                    t.uc.mem_write(desc, struct.pack('<BxHH4xHH6xII', fmt, 32, 32, 32, rows, PLANE, uv))
                    self.assertEqual(t.run(DATA), 3, 'invalid plane should return R_DESCRIPTOR')


@unittest.skipUnless(GCC and OBJCOPY, 'optional arm-none-eabi-gcc and objcopy required for C pixel tests')
class ArmEffects(unittest.TestCase):
    def test_skin_rows_and_edges(self):
        code = compile_kernel('skin_soften')
        for size in ((52, 35), (96, 64)):
            for level in skin.LEVEL_PARAMS:
                for smooth in (True, False, 'mixed'):
                    with self.subTest(size=size, level=level, smooth=smooth):
                        changed, _ = compare_skin(code, *size, level, smooth)
                        if smooth:
                            self.assertGreater(changed, 0)

    def test_skin_clipped_and_narrow_regions(self):
        code = compile_kernel('skin_soften')
        for w, h in ((4, 4), (8, 35), (12, 81), (128, 19), (1024, 33), (72, 513)):
            for smooth in (True, 'mixed'):
                with self.subTest(width=w, height=h, smooth=smooth):
                    compare_skin(code, w, h, 3, smooth, box=(0, w, 0, h))

    def test_pool_releases_unusable_scratch_before_retrying(self):
        code = compile_kernel('soft_focus', """
            u32 *wrap = 0, idx = 0;
            u8 *base = pool_acquire(a[0], &wrap, &idx);
            return (u32)base;""")
        t = Thumb(code)
        t.put(DATA, soft.SOFT_MEM_BYTES)
        pool, freed = [], []
        for i, (base, size) in enumerate(((0x8a600001, soft.SOFT_MEM_BYTES),
                                          (0x8a600000, soft.SOFT_MEM_BYTES - 1),
                                          (0xbf2fff00, soft.SOFT_MEM_BYTES),
                                          (0x8a600000, soft.SOFT_MEM_BYTES))):
            ptr = DATA + 512 + i * 32
            t.put(ptr, 0, ptr + 8, base, size)
            pool.append(ptr)
        ptrs = pool.copy()
        t.stub(0x100cc1ce, lambda *_: 0)
        t.stub(0x100cc318, lambda *_: 1)
        t.stub(0x100cc1ee, lambda *_: pool.pop(0))
        t.stub(0x100cc264, lambda ptr, *_: freed.append(ptr))
        self.assertEqual(t.run(DATA), 0x8a600000)
        self.assertEqual(freed, ptrs[:3])

    def test_soft_interpolation_and_clamped_borders(self):
        code = compile_kernel('soft_focus')
        for w, h in ((68, 49), (296, 11), (300, 1024), (304, 51), (596, 13), (600, 11), (608, 55),
                     (1200, 9), (1212, 33), (2400, 21), (2412, 21), (4804, 17), (6144, 33)):
            for style in (soft.STYLE_WHITE, soft.STYLE_BLACK):
                with self.subTest(width=w, style=style):
                    compare_soft(code, w, h, style)
        for level in (0, 1, 2):
            for style in (soft.STYLE_WHITE, soft.STYLE_BLACK):
                compare_soft(code, 324, 55, style, level, smooth=True)

    def test_grain_bursts_partial_tiles_and_seed(self):
        code = compile_kernel('film_grain')
        for style in (1, 2):
            for w, h in ((20, 8), (276, 260), (8192, 8)):
                for strength, preview in ((1, True), (6, False)):
                    with self.subTest(style=style, width=w, strength=strength):
                        compare_grain(code, w, h, style, strength, preview)

    def test_grain_packed_lanes_and_saturation(self):
        data = grain.data_blob()
        self.assertEqual((min(data[:grain.LUTS_OFFSET]), max(data[:grain.LUTS_OFFSET])), (1, 63))
        self.assertEqual(max(data[grain.LUTS_OFFSET:]), 20)
        code = compile_kernel('film_grain', """
            u32 *dst = (u32 *)a[0];
            const u32 *noise = (const u32 *)a[1];
            const u8 *lut = (const u8 *)(noise + a[2]);
            for (u32 i = 0; i < a[2]; ++i) dst[i] = grain_word(dst[i], noise[i], lut);
            return 1;""")
        pixels = bytes(range(256)) * 63
        noise = b''.join(bytes((i, 64 - i, i, 64 - i)) * 64 for i in range(1, 64))
        args = PLANE, SCRATCH, len(pixels) // 4
        for step in range(21):
            arm, _, _ = run(code, pixels, args, extra=noise + bytes([step]) * 1024)
            ref = bytes(min(255, max(0, y + (((n - 32) * step + 8) >> 4))) for y, n in zip(pixels, noise))
            self.assertEqual(arm, ref, f'grain step {step}')


if __name__ == '__main__':
    if sys.argv[1:] == ['--counts']:
        kernel = compile_kernel('film_grain')
        n = compare_grain(kernel, 1920, 12, 2, 6, False, count=True)
        print(f'Grain 1920x12 instructions={n}')
        kernel = compile_kernel('skin_soften')
        for smooth in (True, False, 'mixed'):
            changed, n = compare_skin(kernel, 96, 64, 3, smooth, count=True)
            print(f'F5 96x64 smooth={smooth} changed={changed} instructions={n}')
        kernel = compile_kernel('soft_focus')
        for style, smooth in ((1, False), (2, False), (2, True)):
            n = compare_soft(kernel, 1212, 32, style, smooth=smooth, count=True)
            print(f'Soft 1212x32 style={style} smooth={smooth} instructions={n}')
    else:
        unittest.main()
