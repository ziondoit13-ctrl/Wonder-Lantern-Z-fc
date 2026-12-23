"""Compare actual assembled Thumb-2 kernels to the scalar pixel contract without firmware."""
import random
import struct
import sys
import unittest
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from zfc_extensions.features.photo import photo_lut as arm
from zfc_extensions.host import photo_lut as host

CODE, STOP, DESC, STACK = 0x20000000, 0x20003F00, 0x20004000, 0x20008000
Y, UV, TABLE = 0x30000000, 0x30010000, 0x40000000


def build_core(card=True):
    # Only the entry table, format/size selector, serial dispatch and pixel
    # kernels execute. External functions and menu data must never be touched.
    return arm.build_core(CODE, *(0x21000000 + i * 1024 for i in range(11)),
                          card, 0x21012000, ram_offset=None if card else 12000,
                          popup_state=0x21020000 if card else 0, popup_desc=0x21021000 if card else 0,
                          smp_job=0x21040000 if card else 0, log_append=0x21050000 if card else 0)


def blend(a, b, strength):
    mid = (a + b + 1) // 2
    return (b, (mid + b + 1) // 2, mid, (mid + a + 1) // 2)[strength]


def run_frame(code, fmt, shift, strength, width, height=4, *, count=False):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(CODE, STACK - CODE)
    uc.mem_write(CODE, code)
    uc.mem_map(Y, 0x20000)
    uc.mem_map(TABLE, host.YF4_PAYLOAD_BYTES >> (2 * shift))
    ys, cs = (width + 7) & ~3, (width + 11) & ~3
    rng = random.Random(181)
    y = bytearray(rng.randbytes(ys * height + 16))
    uv = bytearray(rng.randbytes(cs * (height // fmt) + 16))
    # Extreme colours, adjacent equal lumas, and odd values in all channels.
    y[:2] = uv[:2] = b'\0\0'
    y[ys:ys + 2] = uv[cs:cs + 2] = b'\xff\xff'
    uc.mem_write(Y, bytes(y))
    uc.mem_write(UV, bytes(uv))
    original = bytes(y + uv)

    def lookup(index):
        cb, cr = (index >> 8) & 255, index >> 16
        key = (index & 255) | ((cb >> shift) << 8) | ((cr >> shift) << (16 - shift))
        # Sparse, deterministic, non-identity table. Only fill accessed cells.
        word = (key * 0x72AB9D + 0xFF017B) & 0xffffff
        uc.mem_write(TABLE + 4 * key, struct.pack('<I', word))
        return word

    host.apply_yf4_plane(y, uv, width, height, ys, cs, fmt, lookup)
    expected = bytes(blend(a, b, strength) for a, b in zip(original, y + uv))
    uc.mem_write(DESC, struct.pack('<12I', Y, UV, width, height, ys, cs, TABLE, 2, 0, 0, 0, strength))
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(UC_ARM_REG_R0, DESC)
    uc.reg_write(UC_ARM_REG_R1, shift)
    uc.reg_write(UC_ARM_REG_R2, fmt)
    instructions = 0

    def tick(*_):
        nonlocal instructions
        instructions += 1

    if count:
        uc.hook_add(UC_HOOK_CODE, tick)
    uc.emu_start((CODE + arm.ENTRY_APPLY) | 1, STOP, count=2_000_000)
    if uc.reg_read(UC_ARM_REG_PC) != STOP or uc.reg_read(UC_ARM_REG_SP) != STACK:
        raise AssertionError('kernel failed to return or unbalanced the stack')
    return expected, bytes(uc.mem_read(Y, len(y)) + uc.mem_read(UV, len(uv))), instructions


class PhotoKernels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = build_core()

    def test_flash_core_fits(self):
        self.assertLessEqual(len(build_core(card=False)), arm.CORE_BYTES)

    def test_nv16_nv12_all_tables_and_strengths(self):
        for fmt in (1, 2):
            for shift in arm.TABLE_SHIFTS:
                for strength in range(4):
                    for width in (2, 30, 32, 66):
                        with self.subTest(fmt=fmt, shift=shift, strength=strength, width=width):
                            expected, actual, _ = run_frame(self.code, fmt, shift, strength, width)
                            self.assertEqual(expected, actual)


def counts():
    code = build_core()
    print(f'Photo LUT card core {len(code)} bytes')
    for fmt in (1, 2):
        for shift in arm.TABLE_SHIFTS:
            row = []
            for strength in range(4):
                expected, actual, instructions = run_frame(code, fmt, shift, strength, 512, 8, count=True)
                if expected != actual:
                    raise ValueError('kernel mismatch')
                row.append(instructions)
            print(f'NV{16 if fmt == 1 else 12} {64 >> (2 * shift):2} MiB 512x8 100/75/50/25%  {row}')


if __name__ == '__main__':
    if sys.argv[1:] == ['--counts']:
        counts()
    else:
        unittest.main()
