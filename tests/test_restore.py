"""Check both the declared changes and their independent reversal on synthetic data."""
import binascii
import hashlib
import random
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from zfc_extensions.patch import Edit, apply_patch
from zfc_extensions.restore_check import Range, check_layer, check_resident


class LayerCheck(unittest.TestCase):
    def test_counts_and_bounded_diagnostics(self):
        orig = b'\x00' * 8192
        modified = b'\xFF' * len(orig)
        ranges = [Range(0x4001, orig[1:4097]), Range(0x5001, orig[4097:-2])]
        result = check_layer('data', orig, modified, ranges, start=0x4000, limit=2)
        self.assertEqual(result.changed, 8192)
        self.assertEqual(result.problems, [
            'undeclared write at 0x4000: 0x00 -> 0xff',
            'undeclared write at 0x5ffe: 0x00 -> 0xff',
            '... 1 more undeclared bytes',
            'restoring declared edits does not match layer below (first at 0x4000)',
        ])

    def test_nested_overlap_bounds_and_wrong_underlying_bytes(self):
        ranges = [Range(2, b'xx'), Range(3, b'x'), Range(0, b'x'*5), Range(7, b'x'),
                  Range(-1, b'x'), Range(5, b'!'), Range(5, b'')]
        result = check_layer('data', b'x'*6, b'x'*6, ranges)
        errors = '\n'.join(result.problems)
        self.assertEqual(errors.count('overlaps'), 2)
        self.assertEqual(errors.count('outside'), 2)
        self.assertIn('empty', errors)
        self.assertIn('expects bytes', errors)
        self.assertIn('first at 0x5', errors)
        self.assertNotIn('undeclared', errors)
        self.assertFalse(check_layer('sizes', b'1', b'', []).ok)

    def test_randomized_sparse_changes(self):
        rng = random.Random(181)
        for _ in range(100):
            src = rng.randbytes(1000)
            dst = bytearray(src)
            offsets = rng.sample(range(len(src)), 45)
            for i in offsets:
                dst[i] ^= 255
            ranges = [Range(i, src[i:i+1]) for i in offsets[:-4]]
            result = check_layer('random', src, dst, ranges)
            self.assertEqual(result.changed, len(offsets))
            self.assertEqual(len(result.problems), 5)
            for i, message in zip(sorted(offsets[-4:]), result.problems):
                self.assertIn(f'undeclared write at {i:#x}:', message)


class ResidentCheck(unittest.TestCase):
    def setUp(self):
        body = bytes(range(64))
        self.stock = body + binascii.crc_hqx(body, 0).to_bytes(2, 'big')
        self.params = dict(expected_sha256=hashlib.sha256(self.stock).hexdigest(),
                           base=0x10020000, capacity=70, zero_ranges=[(16, 4, 'unused')])
        self.edits = [Edit(4, body[4:8], b'1234', 'normal'), Edit(8, body[8:16], b'a'*8, 'reclaimed:data')]
        self.image, self.report = apply_patch(self.stock, self.edits, b'TAIL', **self.params)

    def test_integrity_and_total_capacity_including_crc(self):
        self.assertTrue(check_resident(self.stock, self.image, self.report).ok)
        self.assertEqual(self.image[4:20], b'1234aaaaaaaa\0\0\0\0')
        self.assertEqual(self.image[-6:-2], b'TAIL')
        self.assertEqual(binascii.crc_hqx(self.image, 0), 0)
        self.params['capacity'] -= 1
        with self.assertRaisesRegex(ValueError, 'capacity'):
            apply_patch(self.stock, self.edits, b'TAIL', **self.params)

    def test_corruption_in_any_region_fails(self):
        for index, reason in ((5, 'replacement bytes'), (11, 'recorded hash'), (16, 'not zeroed'),
                              (22, 'undeclared write'), (64, 'SHA-256'), (-1, 'CRC')):
            with self.subTest(index=index):
                changed = bytearray(self.image)
                changed[index] ^= 1
                result = check_resident(self.stock, changed, self.report)
                self.assertIn(reason, '\n'.join(result.problems))
        self.assertFalse(check_resident(self.stock, self.image[:-1], self.report).ok)

    def test_incorrect_original_crc_and_declared_size(self):
        altered = self.stock[:-1] + bytes([self.stock[-1] ^ 1])
        self.params['expected_sha256'] = hashlib.sha256(altered).hexdigest()
        with self.assertRaisesRegex(ValueError, 'CRC'):
            apply_patch(altered, self.edits, b'TAIL', **self.params)
        self.report['reclaimed_writes'][0]['size'] = len(self.stock)
        self.assertFalse(check_resident(self.stock, self.image, self.report).ok)


if __name__ == '__main__':
    unittest.main()
