"""Legacy WL3L binary and integer reference tests, independent of the YF4 path."""
from pathlib import Path
import random
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from zfc_extensions.host import lut


class LegacyLut(unittest.TestCase):
    def test_u16_domain_and_header_fail_before_interpolation(self):
        args = (2, (0, 0, 0), (1, 1, 1), [0.0] * 24)
        good = lut.pack_binary(*args)
        for params in ((1, *args[1:]), (2, (0, 0, 0), (1e-7, 1, 1), [0.0]*24),
                       (*args[:3], [1.0]*25), (*args[:3], [float('nan')]*24)):
            with self.assertRaises(lut.CubeError):
                lut.pack_binary(*params)
        for broken in (good[:12], good[:-1], good + b'!', b'AAAA' + good[4:],
                       good[:8] + b'\x01' + good[9:], good[:16] + bytes(2) + good[18:]):
            for read in (lut.unpack_binary, lambda v: lut.trilinear_int(v, 0, 0, 0),
                         lambda v: lut.apply_frame_int(v, b'00', b'00', 2, 1, 2, 2)):
                with self.assertRaises(lut.CubeError):
                    read(broken)

    def test_cube_comments_and_validation(self):
        cube = lut.identity_cube(2)
        doc = '\ufeff#comment\n' + cube.replace('LUT_3D_SIZE 2', 'LUT_3D_SIZE 2 # size')
        parsed = lut.parse_cube(doc)
        self.assertEqual(parsed, lut.parse_cube(cube))
        for prefix in ('DOMAIN_MIN 0 0 0\nDOMAIN_MIN 0 0 0\n', 'DOMAIN_MAX inf 1 1\n'):
            with self.assertRaises(lut.CubeError):
                lut.parse_cube(prefix + cube)

    def test_pack_and_unpack_match_scalar_rounding(self):
        rng = random.Random(181)
        low, high = (0.05, 0.1, 0.15), (0.91, 0.95, 1.0)
        values = [rng.uniform(low[i % 3], high[i % 3]) for i in range(3**3 * 3)]
        fields = [round(v * 65535) for v in low + high]
        quant = [round((v - low[i % 3]) / (high[i % 3] - low[i % 3]) * 65535)
                 for i, v in enumerate(values)]
        packed = lut.pack_binary(3, low, high, values)
        self.assertEqual(packed, struct.pack('<4s9H81H', b'WL3L', 1, 3, 0, *fields, *quant))
        parsed = lut.unpack_binary(packed)
        self.assertEqual(lut.pack_binary(3, parsed['domain_min'], parsed['domain_max'], parsed['table']), packed)

    def test_fixed_point_blocks_match_scalar_including_odd_pairs(self):
        rng = random.Random(181)
        for size, w, h in ((2, 1, 1), (3, 2, 5), (17, 19, 7), (5, 257, 256)):
            block = lut.pack_binary(size, (.05, .1, .15), (.98, .94, .9),
                                    [rng.random() for _ in range(3*size**3)])
            sy, sc = w + 3, w + 5
            y, uv = rng.randbytes((h + 2)*sy), rng.randbytes((h + 2)*sc)
            base_y, base_c = bytearray(b'\xaa'*len(y)), bytearray(b'\xcc'*len(uv))
            a, b = lut.apply_frame_int(block, y, uv, w, h, sy, sc, 2, 1, base_y, base_c)
            # Compare both sides of the strip boundary without a slow full
            # Python per-pixel loop on the large sample.
            for row in sorted({1, max(1, h - 1), h}):
                for x in range(2, w + 2, 2):
                    i, j = row*sy + x, row*sc + x
                    first = lut.lut_effect_int(block, y[i], uv[j], uv[j+1])
                    self.assertEqual(a[i], first[0])
                    second = first
                    if x + 1 < w + 2:
                        second = lut.lut_effect_int(block, y[i+1], uv[j], uv[j+1])
                        self.assertEqual(a[i+1], second[0])
                    self.assertEqual(b[j:j+2], bytes((first[k] + second[k]) >> 1 for k in (1, 2)))
                self.assertEqual(a[(row+1)*sy-1], 0xaa)
                self.assertEqual(b[(row+1)*sc-1], 0xcc)
            self.assertEqual(a[:sy], base_y[:sy])
            self.assertEqual(b[:sc], base_c[:sc])
            self.assertEqual(base_y, bytearray(b'\xaa'*len(y)))
            self.assertEqual(base_c, bytearray(b'\xcc'*len(uv)))
            with self.assertRaises(lut.CubeError):
                lut.apply_frame_int(block, y, uv, w, h, sy, w - 1)


if __name__ == '__main__':
    unittest.main()
