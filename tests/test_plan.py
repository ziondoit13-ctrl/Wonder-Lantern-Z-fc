"""Check address-dependent generation near reclaimed-pool boundaries without firmware."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from zfc_extensions import card
from zfc_extensions.assembly import assemble
from zfc_extensions.features.connect import mtp_fast
from zfc_extensions.features.photo import long_exposure, focal_length, photo_lut_log
from zfc_extensions.features.video import rotation
from zfc_extensions.plan import Plan
from zfc_extensions.platform.zfc_181 import BASE


def make_plan(tail=None):
    with patch('zfc_extensions.plan.StockImage') as stock:
        image = stock.return_value
        image.data = bytes(32768 + 2)
        image.rom.side_effect = lambda addr, size: addr
        image.read.side_effect = lambda addr, size: bytes(size)
        return Plan(image.data, tail_base=tail, card=tail is not None)


class Placement(unittest.TestCase):
    def test_generated_bytes_match_the_actual_small_and_large_destinations(self):
        for free, size in ((64, 16), (8192, 11328), (64, 64), (64, 65)):
            with self.subTest(free=free, size=size):
                p = make_plan()
                p.reclaim(BASE, BASE + free, 'first')
                expected = BASE if size <= free else p.tail_base
                entry, code = p.emit(lambda address, count: struct.pack('<I', address) + bytes(count - 4), size)
                self.assertEqual(entry, expected)
                self.assertEqual(code[:4], struct.pack('<I', expected))
                pool = p.pools[0]['buf']
                target, other = (pool, p.tail) if size <= free else (p.tail, pool)
                self.assertEqual(target[:size], code)
                self.assertEqual(len(target) % 4, 0)
                self.assertEqual(other, b'')

    def test_assembly_retries_at_the_second_pool_and_keeps_small_gaps_available(self):
        p = make_plan()
        self.assertEqual(p.address, p.tail_base)
        p.reclaim(BASE, BASE + 4, 'tiny')
        with self.assertRaisesRegex(ValueError, 'emit'):
            _ = p.address
        p.reclaim(BASE + 256, BASE + 512, 'other')
        source = 'ldr r0,=0x12345678; bx lr;'
        entry, code = p.assemble(source, 32)
        self.assertEqual(entry, BASE + 256)
        self.assertEqual(code, assemble(source, entry, 32))
        self.assertEqual(p.pools[1]['buf'], code)
        self.assertEqual(p.alloc(b'tiny'), BASE)
        self.assertEqual(p.tail, b'')

    def test_alignment_is_charged_to_the_selected_pool_only(self):
        p = make_plan()
        p.reclaim(BASE + 4, BASE + 268, 'nearly full')
        p.alloc(b'A')
        p.tail.extend(b'abcd')
        entry = p.alloc(bytes(20), alignment=256)
        self.assertEqual(entry, p.tail_base + 256)
        self.assertEqual(p.pools[0]['buf'], b'A\0\0\0')
        self.assertEqual(len(p.tail), 276)
        self.assertEqual(p.alloc(b'B', alignment=256), BASE + 256)
        self.assertEqual(len(p.pools[0]['buf']), 256)
        with self.assertRaises(ValueError):
            p.reclaim(BASE + 267, BASE + 288, 'padding overlap')
        with self.assertRaises(ValueError):
            make_plan(0xFFFFFFFC).alloc(bytes(8))
        for alignment in (0, 2, 12):
            with self.assertRaises(ValueError):
                p.alloc(b'A', alignment=alignment)
        with self.assertRaises(ValueError):
            p.reclaim(BASE - 1, BASE + 4, 'negative pad')
        with self.assertRaises(ValueError):
            p.reclaim(p.stock_end - 4, p.stock_end + 1, 'past end')

    def test_bad_table_offsets_and_failure_leave_destinations_untouched(self):
        p = make_plan()
        for offset, data in ((-1, b'a'), (6, b'abc'), (0, b''), (20, b'a')):
            with self.assertRaises(ValueError):
                p.copy_table(BASE, 8, [(offset, data, None)])
        with self.assertRaises(ValueError):
            p.copy_table(BASE, 8, [(0, b'abc', b'XYZ')])
        with self.assertRaises(ValueError):
            p.assemble('movs r0,#1; bx lr;', 2)
        self.assertEqual(p.tail, b'')
        self.assertEqual(p.copy_table(BASE, 8, [(6, b'ab', bytes(2))]), p.stock_end)
        self.assertEqual(p.tail, bytes(6) + b'ab')

    def test_real_feature_wrappers_can_be_relocated_at_all_card_link_bases(self):
        def build(base):
            p = make_plan(base)
            ex = p.profile.exports
            values = [ex[key] for key in ('prop.read_flag', 'mtp.prop_list_object', 'lv.focal_gate_call',
                                           'video.mux_configure', 'video.matrix_copy')]
            records = {a.address: a.stock for a in values}
            records[ex['video.orientation'] & ~1] = rotation.ORIENTATION_PREFIX
            records[ex['video.stock_matrix']] = rotation.EXPECTED_MATRIX
            records[0x100C55D6] = bytes.fromhex('2022092100f2fbfe')
            records[0x100C561E] = bytes.fromhex('aa686b4600f22aff')
            p.image.read.side_effect = lambda addr, size: records[addr][:size]
            for feature in (long_exposure, mtp_fast, focal_length, rotation):
                feature.add(p)
            log = photo_lut_log.add(p, 0x10030000, 0x10040000, 0x10050000)
            self.assertTrue(base <= log < base + len(p.tail))
            self.assertEqual(len(p.edits), 5)
            return p

        a, b, c = [build(base) for base in (card.LINK_BASE,) + card.CHECK_BASES]
        delta = card.CHECK_BASES[0] - card.LINK_BASE
        moved = card.CHECK_BASES[1] - card.LINK_BASE
        for src, second, third in [(a.tail, b.tail, c.tail)] + [
            (i.replacement, j.replacement, k.replacement) for i, j, k in zip(a.edits, b.edits, c.edits)
        ]:
            relocs = card.find_relocs(src, second, delta, 'wrappers')
            self.assertEqual(card.relocate(src, relocs, moved), third)


if __name__ == '__main__':
    unittest.main()
