"""Full YF4 golden output, independent sample math, preview fitting and host I/O."""
import hashlib
from pathlib import Path
import random
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from zfc_extensions.host import lut, photo_lut as p
from yf4 import build_slots, verify


def reference_pixel(grid, y, cb, cr):
    u, v = cb - 128, cr - 128
    r = p._clamp8(y + p._nearest16(91881 * v))
    g = p._clamp8(y + p._nearest16(-22554 * u - 46802 * v))
    b = p._clamp8(y + p._nearest16(116130 * u))
    (x, fx), (j, fj), (z, fz) = [divmod(val * 64, 255) for val in (r, g, b)]
    # The upper endpoint is the last node in the preceding interval.
    x, j, z = min(x, 63), min(j, 63), min(z, 63)
    fx, fj, fz = [255 if val == 255 else f for val, f in ((r, fx), (g, fj), (b, fz))]
    rgb = []
    for ch in range(3):
        rows = []
        for dz in (0, 1):
            cols = []
            for dj in (0, 1):
                a, b = grid[z + dz, j + dj, x:x + 2, ch]
                cols.append(p._blend(int(a), int(b), fx))
            rows.append(p._blend(*cols, fj))
        rgb.append((p._blend(*rows, fz) + 128) // 257)
    r, g, b = rgb
    return bytes(((77*r + 150*g + 29*b) // 256,
                  (128 + p._floor256(-43*r - 85*g + 128*b)) & 255,
                  (128 + p._floor256(128*r - 107*g - 20*b)) & 255, 0))


class HostLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b, g, r = np.indices((65, 65, 65), dtype=np.int32)
        grid = np.stack((910*r + 100*g, 970*g + 39*b, 830*b + 175*r), axis=-1)
        cls.grid = grid.astype(np.uint16)
        cls.payload = p.generate_yf4_payload(cls.grid)

    @classmethod
    def tearDownClass(cls):
        del cls.grid, cls.payload

    def test_all_entries_match_upstream(self):
        # Digest produced by upstream 94aeca2 on this deterministic nonlinear YUV mapping.
        self.assertEqual(len(self.payload), p.YF4_PAYLOAD_BYTES)
        self.assertEqual(hashlib.sha256(self.payload).hexdigest(),
                         '3e6dd98afecc7bc6265f80dd7eeb70e1d81b2c9f1f3bea77de2f70ebb7400c7e')

    def test_scalar_interpolation_and_clipping(self):
        grid = np.random.default_rng(181).integers(65536, size=self.grid.shape, dtype=np.uint16)
        payload = p.generate_yf4_payload(grid)
        rng = random.Random(64)
        boundary = (0, 1, 127, 128, 129, 254, 255)
        cases = [(y, u, v) for y in boundary for u in boundary for v in boundary]
        cases.extend(rng.randbytes(3) for _ in range(512))
        for y, cb, cr in cases:
            index = 4 * (y + (cb << 8) + (cr << 16))
            self.assertEqual(payload[index:index + 4], reference_pixel(grid, y, cb, cr), (y, cb, cr))

    def test_dense_vs_scalar_with_padding_and_final_short_row(self):
        rng = random.Random(181)
        width, height, ys, cs = 50, 70, 55, 59
        words = np.frombuffer(self.payload, '<u4')
        for fmt in (1, 2):
            for vu in (0, 1):
                y = rng.randbytes((height - 1) * ys + width)
                uv = rng.randbytes((height // fmt - 1) * cs + width)

                def run(table):
                    planes = bytearray(y), bytearray(uv)
                    p.apply_yf4_plane(*planes, width, height, ys, cs, fmt, table, vu)
                    return planes

                expected = run(lambda i: int(words[i]))
                for table in (self.payload, words, memoryview(words), words.view('<i4')):
                    self.assertEqual(run(table), expected)

    def test_adjacent_or_overlapping_views_and_lists(self):
        from zfc_extensions.host.date_stamp import stamp_frame
        orig = bytes(range(32))
        for table in (self.payload, lambda i: int(np.frombuffer(self.payload, '<u4')[i])):
            buf = bytearray(orig)
            for at in (0, 4, 15):
                with self.assertRaises(ValueError):
                    p.apply_yf4_plane(memoryview(buf)[:16], memoryview(buf)[at:], 4, 4, 4, 4, 1, table)
            self.assertEqual(buf, orig)
            p.apply_yf4_plane(memoryview(buf)[:16], memoryview(buf)[16:], 4, 4, 4, 4, 1, table)
            y, uv = list(orig[:16]), list(orig[16:])
            p.apply_yf4_plane(y, uv, 4, 4, 4, 4, 1, table)
            self.assertEqual(bytes(y + uv), buf)
        raw = bytearray(p.YF4_PAYLOAD_BYTES)
        with self.assertRaisesRegex(ValueError, 'table'):
            p.apply_yf4_plane(memoryview(raw)[:16], bytearray(16), 4, 4, 4, 4, 1, raw)
        for bad in (bytes(384 * 224), memoryview(raw)[8:]):
            self.assertFalse(stamp_frame(memoryview(raw)[:384 * 224], bad, 384, 224, 384, 384,
                                         1, (2024, 2, 29, 23, 59), 1))
        self.assertFalse(any(raw[:384 * 224]))

    def test_invalid_inputs_never_partially_mutate_planes(self):
        y, uv = bytearray(range(16)), bytearray(range(16))
        for params in ((3, 4, 4, 4, 1, self.payload), (4, 3, 4, 4, 2, self.payload),
                       (4, 4, 3, 4, 1, self.payload), (4, 4, 4, 5, 1, self.payload),
                       (4, 4, 4, 4, 1, b'short'), (4, 4, 4, 4, 1, self.payload, 2),
                       (4, 4, 4, 4, 1, np.zeros(11, np.uint32))):
            with self.assertRaises(ValueError):
                p.apply_yf4_plane(y, uv, *params)
        with self.assertRaises(ValueError):
            p.apply_yf4_plane(y, bytes(uv), 4, 4, 4, 4, 1, lambda idx: 0)
        self.assertEqual(y, bytearray(range(16)))
        self.assertEqual(uv, y)


class PreviewFitting(unittest.TestCase):
    def test_grid_resampling_matches_generic_trilinear_at_rounding_boundaries(self):
        rng = np.random.default_rng(181)
        dz, dy, dx = np.indices((65, 65, 65), dtype=np.float64) / 64
        coords = np.stack((dx, dy, dz), axis=-1)
        for n in (2, 17, 33, 64, 65):
            with self.subTest(size=n):
                grid = rng.uniform(-0.05, 1.05, (n, n, n, 3))
                grid[::2, ::2, ::2, 0] = 0.5 / 65535
                original = grid.copy()
                expanded = grid if n == 65 else p.trilinear_cube_numpy(grid, coords)
                expected = np.floor(np.clip(expanded, 0, 1) * 65535 + 0.5).astype(np.uint16)
                result = p.resample_to_65_u16(n, grid)
                self.assertTrue(result.flags.c_contiguous)
                np.testing.assert_array_equal(result, expected)
                np.testing.assert_array_equal(original, grid)
        with self.assertRaises(ValueError):
            p.resample_to_65_u16(2, np.full((8, 3), np.inf))

    def test_gain_interpolation_retains_both_endpoints_and_all_knots(self):
        knots = np.array([0.0, 0.125, 0.25, 0.5, 0.75, 0.875, 1.0])
        y = np.r_[-0.25, np.nextafter(knots, 0.0), knots, np.nextafter(knots, 1.0), 1.25]
        gains = [2.0, 0.75, 0.0, 1.5, 2.25]
        cb, cr = 0.2 - y * 0.3, y * 0.3 - 0.1
        scale = np.interp(np.clip(y, 0, 1), knots, [gains[0], *gains, gains[-1]])
        expected = p._y2c_rgb((y, cb * scale, cr * scale))
        np.testing.assert_array_equal(p._y2c_rgb((y, cb, cr), gains), expected)

    def test_grouped_jacobian_matches_individual_perturbations(self):
        rng = np.random.default_rng(181)
        rgb = rng.random((130, 3))
        rgb[:2] = [[0]*3, [1]*3]
        target = p._srgb_to_lab(rng.random(rgb.shape))
        sw = rng.random(len(rgb))
        start = np.r_[rng.uniform(-.1, .1, 6), np.tile(np.linspace(0, 1, 17), 3), np.ones(5)]
        for sectors in (None, rng.integers(-25, 257, size=(32, 4))):
            def residual(q):
                tones = q[6:57].reshape(3, 17)
                args = (rgb, tones, q[:6], q[57:])
                pred = p._mipu_forward(*args) if sectors is None else p._mipu_forward_hsl(*args, sectors)
                bend = (tones[:, 2:] - 2 * tones[:, 1:-1] + tones[:, :-2]).ravel() * 50
                return np.r_[((p._srgb_to_lab(pred) - target) * sw[:, None]).ravel(), bend, q[:6]*6]

            r = residual(start)
            jac = np.column_stack([(residual(start + d) - r) / 1e-4 for d in np.eye(62)*1e-4])
            jtj, jtr = jac.T @ jac, jac.T @ r
            with patch.object(np.linalg, 'solve', wraps=np.linalg.solve) as solve:
                p._lm_refine_mipu(rgb, target, sw, start, sectors=sectors, iterations=1)
            matrix, rhs = solve.call_args_list[0].args
            np.testing.assert_allclose(matrix, jtj + 1e-3*np.diag(np.diag(jtj) + 1e-9), rtol=1e-11, atol=1e-11)
            np.testing.assert_allclose(rhs, -jtr, rtol=1e-11, atol=1e-11)


class SlotBatch(unittest.TestCase):
    def test_parallel_order_hashes_and_slot_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, output = Path(tmp, 'first.cube'), Path(tmp, 'second.cube'), Path(tmp, 'ZFC/LUT')
            for path, value in ((a, '0 0 0'), (b, '1 1 1')):
                path.write_text('LUT_3D_SIZE 2\n' + (value + '\n')*8)
            for start, workers in ((0, 1), (16, 1), (1, 0)):
                with self.assertRaises(ValueError):
                    build_slots([a, b], output, start, workers)
            self.assertFalse(output.exists())
            results = build_slots([a, b], output, first_slot=15, jobs=2)
            self.assertEqual([x[:2] for x in results], [(a, output/'LUT15.YF4'), (b, output/'LUT16.YF4')])
            self.assertNotEqual(results[0][2], results[1][2])
            for src, dst, digest in results:
                self.assertEqual(verify(dst), digest)
                with dst.open('rb') as f:
                    self.assertEqual(f.read(80)[48:].rstrip(b'\0').decode(), src.stem)
            with self.assertRaises(FileExistsError):
                build_slots([b], output)
            self.assertEqual(sorted(output.iterdir()), [x[1] for x in results])

    def test_late_failure_never_publishes_partial_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, output = Path(tmp, 'valid.cube'), Path(tmp, 'bad.cube'), Path(tmp, 'LUT')
            a.write_text('LUT_3D_SIZE 2\n' + '0 0 0\n'*8)
            b.write_text('LUT_3D_SIZE 17\n0 0 0\n')
            with self.assertRaises(FileNotFoundError):
                build_slots([a, Path(tmp, 'missing')], output)
            with self.assertRaises(ValueError):
                build_slots([a, b], output, jobs=1)
            self.assertEqual(set(Path(tmp).iterdir()), {a, b})


class CubeFiles(unittest.TestCase):
    def test_bad_directives_or_nonfinite_entries(self):
        good = lut.identity_cube(2)
        self.assertEqual(p.parse_cube_text('\ufeff' + good)[0], 2)
        for bad in ('LUT_3D_SIZE', 'LUT_3D_SIZE 2 trailing', 'LUT_3D_SIZE 1',
                    'DOMAIN_MIN 0 0 0 extra\n' + good, 'DOMAIN_MAX 1 1 1\nDOMAIN_MAX 1 1 1\n' + good,
                    good.replace('0.000000', 'nan', 1), good.replace('0.000000', 'inf', 1)):
            with self.assertRaises(ValueError):
                p.parse_cube_text(bad)

    def test_round_trip_and_preserve_existing_file_on_error(self):
        # Grey input exercises the black-and-white fast path in the preview fitter.
        text = 'LUT_3D_SIZE 2\n' + '0 0 0\n1 1 1\n' * 4
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp, 'Grey.cube'), Path(tmp, 'LUT01.YF4')
            src.write_text(text, encoding='utf-8-sig')
            with self.assertRaises(ValueError):
                p.build_yf4_file(src, src)
            report = p.build_yf4_file(src, dst)
            with dst.open('rb') as stream:
                hdr = stream.read(512)
                digest = hashlib.file_digest(stream, 'sha256')
            self.assertEqual(struct.unpack_from('<4I', hdr), (p.YF4_MAGIC, 1, 512, p.YF4_PAYLOAD_BYTES))
            self.assertEqual(hdr[16:48], digest.digest())
            self.assertEqual(hdr[48:53], b'Grey\0')
            self.assertEqual(report['payload_sha256'], digest.hexdigest())
            self.assertEqual(dst.stat().st_size, p.YF4_FILE_BYTES)
            self.assertEqual(verify(dst), digest.hexdigest())
            with dst.open('r+b') as stream:
                stream.seek(-1, 2)
                stream.write(b'\x01')  # reserved high byte is always zero
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                verify(dst)
            with dst.open('r+b') as stream:
                stream.truncate(512)
            with self.assertRaisesRegex(ValueError, 'length'):
                verify(dst)
            dst.write_bytes(b'previous')
            with self.assertRaisesRegex(ValueError, 'header'):
                verify(dst)
            with patch.object(Path, 'replace', side_effect=OSError('device full')):
                with self.assertRaises(OSError):
                    p.build_yf4_file(src, dst)
            self.assertEqual(dst.read_bytes(), b'previous')
            self.assertEqual(set(Path(tmp).iterdir()), {src, dst})


if __name__ == '__main__':
    unittest.main()
