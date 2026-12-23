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

    def test_photo_ui_and_release_gates_relocate_with_and_without_banner(self):
        from zfc_extensions.features.card import ready_banner
        from zfc_extensions.features.photo import date_stamp, photo_lut as lut, photo_lut_smp as smp

        def build(base, banner):
            p = make_plan(base)
            p.overlay_available = banner
            p.features['menu_framework'] = {'functions': {'get': '0x10030001', 'ensure': '0x10040001'}}
            p.features['photo_lut_control'] = {
                'functions': {'plut_get': '0x10050001'}, 'state_offset': 0x162c,
                'ram_offset': None if p.card else 0x1740,
            }
            # Model only the public profile's call sites and a fallback font.
            # No camera image, native execution, container or loader is involved.
            image = p.profile.exports['osd.image_draw']
            records = {addr: date_stamp._thumb_bl(addr, date_stamp.ENCODE_GATEWAY)
                       for addr in date_stamp.CALL_SITES}
            records.update({
                image.address: image.stock, date_stamp.GATE[0]: date_stamp.GATE[1],
                lut.POOL_IS_EMPTY: lut.POOL_IS_EMPTY_EXPECTED, lut.POOL_TEARDOWN: lut.POOL_TEARDOWN_EXPECTED,
                lut.MIPU_APPLY: lut.MIPU_APPLY_EXPECTED,
                0x10216FB4: bytes.fromhex('0199022041f4003101910b90'),
                0x100C55D6: bytes.fromhex('2022092100f2fbfe'), 0x100C561E: bytes.fromhex('aa686b4600f22aff'),
            })
            ids = {smp.CREATE: 0x80010100, smp.START: 0x80030200, smp.EXIT: 0x80040000}
            records.update({addr + 16: bytes.fromhex('060000ef') for addr in ids})
            p.image.read.side_effect = lambda addr, size: records[addr][:size]
            p.image.words.side_effect = lambda addr, size: [ids[addr - 32]]
            art = lut.popup_art
            with patch.object(lut.hud_art, 'build_font_bitmap', return_value=bytes(95 * 48)), \
                    patch.object(art, 'render', return_value=(art.sprite_bytes(), art.PALETTE)) as render:
                lut.add(p)
                self.assertEqual(render.call_count, int(banner))
            info = p.features['photo_lut']
            self.assertLessEqual(info['core_bytes'], lut.CORE_BYTES)
            self.assertEqual(bool(int(info['popup_state'], 16)), banner)
            if banner:
                self.assertEqual(info['popup_renderer'], 'LCD OpenVG callback')
                self.assertIn(int(info['hud_tick'], 16) & ~1, p.overlay_draw_extras)
                ready_banner.add(p, 1)
            else:
                self.assertEqual(info['popup_renderer'], 'disabled')
            if not p.card:
                self.assertIn(int(info['hud_tick'], 16) & ~1, p.imu_extras)
            return p

        build(None, False)
        for banner in (True, False):
            with self.subTest(banner=banner):
                a, b, c = [build(base, banner) for base in (card.LINK_BASE,) + card.CHECK_BASES]
                self.assertEqual(len(a.edits), 4 + int(banner))
                for src, second, third in [(a.tail, b.tail, c.tail)] + [
                    (i.replacement, j.replacement, k.replacement)
                    for i, j, k in zip(a.edits, b.edits, c.edits, strict=True)
                ]:
                    relocs = card.find_relocs(src, second, b.tail_base - a.tail_base, 'photo')
                    self.assertEqual(card.relocate(src, relocs, c.tail_base - a.tail_base), third)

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
