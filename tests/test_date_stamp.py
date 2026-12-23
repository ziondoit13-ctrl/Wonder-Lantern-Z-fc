"""Exercise stamp placement, date validation, blank spaces and glow on actual ARM code."""
import random
import struct
import sys
import unittest

from unicorn import UC_HOOK_CODE

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.assembly import assemble
from zfc_extensions.features.photo import date_stamp as arm
from zfc_extensions.host import date_stamp as host

TABLE, INFO, DESC = DATA, DATA + 4096, DATA + 0x4000
Y, UV = 0x30000000, 0x31000000
DATE = (2024, 2, 29, 23, 59)


def draw(code, fmt, orientation, mode, style, *, corrupt=False, count=False, width=384, height=224):
    t = Thumb(code)
    ys, cs = width + 8, width + 16
    rng = random.Random(181)
    t.uc.mem_map(Y, 0x800000)
    t.uc.mem_map(UV, 0x800000)
    y = bytearray(rng.randbytes(ys * height))
    uv = bytearray(rng.randbytes(cs * (height // fmt)))
    t.uc.mem_write(Y, bytes(y))
    t.uc.mem_write(UV, bytes(uv))
    t.uc.mem_write(TABLE, host.font_table())
    if corrupt:
        t.uc.mem_write(TABLE + host.SPACE * 2, b'\xff\xff')
    t.uc.mem_write(INFO + arm.DATE_OFFSET, struct.pack('<H4B', *DATE))
    t.uc.mem_write(INFO + arm.ORIENTATION_OFFSET, bytes([orientation]))
    t.uc.mem_write(DESC, struct.pack('<BxHH4xHH6xII', fmt, ys, cs, width, height, Y, UV))
    for address in (arm.CACHE_CLEAN, arm.CACHE_INVALIDATE):
        t.stub(address, lambda *_: 0)
    instructions = 0

    def tick(*_):
        nonlocal instructions
        instructions += 1

    if count:
        t.uc.hook_add(UC_HOOK_CODE, tick)
    t.run(INFO, DESC, mode, style, limit=10_000_000)
    if not host.stamp_frame(y, uv, width, height, ys, cs, fmt, DATE, mode, style, orientation):
        raise AssertionError('reference failed to draw')
    if t.uc.mem_read(Y, len(y)) != y or t.uc.mem_read(UV, len(uv)) != uv:
        raise AssertionError('ARM stamp differs from host reference or modified row padding')
    return instructions


class DateStamp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = assemble(arm._draw(TABLE), CODE, 2048)

    def test_all_formats_orientations_and_styles(self):
        for mode in host.FORMATS:
            for fmt in (1, 2):
                for orientation in (0, 1, 2):
                    for glow in (0, host.GLOW_FLAG):
                        with self.subTest(mode=mode, fmt=fmt, orientation=orientation, glow=glow):
                            draw(self.code, fmt, orientation, mode, (mode + fmt + orientation) % 4 | glow)

    def test_spaces_never_paint(self):
        for fmt in (1, 2):
            draw(self.code, fmt, 1, host.MODE_DATE_TIME, host.GLOW_FLAG, corrupt=True)
        self.assertEqual(host.GLYPH_MASKS[host.SPACE], 0)

    def test_invalid_or_truncated_input_is_unchanged(self):
        y, uv = bytearray(384 * 224), bytearray(384 * 224)
        for date in (DATE[:3], (2020, 1, 1, -1, 1), (2020, 1, 1, 1, -1), (1999, 1, 1, 0, 0),
                     (2020, 13, 1, 0, 0), (2020, 1, 32, 0, 0), (2020, 1, 31, 24, 0)):
            self.assertFalse(host.valid_date(date))
            self.assertFalse(host.stamp_frame(y, uv, 384, 224, 384, 384, 1, date, host.MODE_DATE))
        self.assertFalse(host.stamp_frame(y, uv[:-1], 384, 224, 384, 384, 1, DATE, host.MODE_DATE))
        self.assertEqual(y, bytearray(len(y)))
        self.assertEqual(uv, y)


if __name__ == '__main__':
    if sys.argv[1:] == ['--counts']:
        code = assemble(arm._draw(TABLE), CODE, 2048)
        for fmt in (1, 2):
            for style in (0, host.GLOW_FLAG):
                print(fmt, style, draw(code, fmt, 0, host.MODE_DATE_TIME, style, count=True,
                                       width=1920, height=1080))
    else:
        unittest.main()
