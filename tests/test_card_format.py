"""Host and assembled loader checks using synthetic card records, no Nikon input."""
import binascii
import hashlib
import json
from dataclasses import replace
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions import card
from zfc_extensions.assembly import assemble
from zfc_extensions.features.card import loader
from zfc_extensions.patch import Edit, write_new_files
from zfc_extensions.platform import profile

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = 12345
BASES = (card.LINK_BASE,) + card.CHECK_BASES


def word(value):
    return struct.pack('<I', value)


def plan(base):
    # Two different relocation encodings plus an initialized RAM word.
    tail = word(base + 8) + assemble(f'movt r1, #{base >> 16};bx lr;nop;', base + 4, 8)
    return SimpleNamespace(
        tail=bytearray(tail), edits=[Edit(4, bytes(4), word(base + 4), 'hook')],
        ram_edits=[(card.RAM_LO, b'ABCD', b'EFGH', 'settings')], init_functions=[base + 8],
    )


def linked():
    resident = card.Resident(IDENTITY, bytes(16), {}, {})
    return card.link_plans(*(plan(base) for base in BASES), resident)[0]


def blob_with(body):
    return card.HEADER.pack(card.MAGIC, card.FORMAT, IDENTITY, card.LINK_BASE,
                            len(body), binascii.crc32(body)) + body


class CardFormat(unittest.TestCase):
    def test_three_independent_links_and_preflight(self):
        p = linked()
        self.assertEqual(p.relocs, [(0, card.ABS32), (4, card.MOVT)])
        self.assertEqual(p.init, [8])
        p.extra.append((card.META, 0, b'test'))
        blob = card.pack(p)
        self.assertEqual(card.pack(card.parse(blob)), blob)
        tail = 0xD0000000
        code = card.BASE + card.DRAM_ALIAS + 4
        writes = {}
        memory = {code: bytes(4), card.RAM_LO: b'bad!'}
        read = lambda addr, size: memory[addr]
        with self.assertRaisesRegex(ValueError, 'Memory differs'):
            card.load(blob, IDENTITY, tail, read, writes.__setitem__)
        self.assertEqual(writes, {})
        memory[card.RAM_LO] = b'ABCD'
        card.load(blob, IDENTITY, tail, read, writes.__setitem__)
        self.assertEqual(writes, {tail: bytes(plan(tail).tail), code: word(tail + 4), card.RAM_LO: b'EFGH'})

    def test_counts_and_metadata_must_agree_across_all_three_links(self):
        resident = card.Resident(IDENTITY, bytes(16), {}, {})
        for attr in ('edits', 'ram_edits', 'init_functions'):
            for index in range(3):
                with self.subTest(attr=attr, index=index):
                    plans = [plan(base) for base in BASES]
                    getattr(plans[index], attr).clear()
                    with self.assertRaisesRegex(ValueError, 'count differs'):
                        card.link_plans(*plans, resident)
        a, b, c = [plan(base) for base in BASES]
        c.edits[0] = replace(c.edits[0], offset=8)
        with self.assertRaisesRegex(ValueError, 'Edits differ'):
            card.link_plans(a, b, c, resident)
        c = plan(BASES[2])
        c.ram_edits[0] = (card.RAM_LO + 8,) + c.ram_edits[0][1:]
        with self.assertRaisesRegex(ValueError, 'RAM edits differ'):
            card.link_plans(a, b, c, resident)

    def test_parser_errors_are_explicit_before_loading(self):
        tail = card._section(card.TAIL, bytes(8))
        for section in (
            card._section(card.EDITS, b''),
            card._section(card.EDITS, word(1)),
            card._section(card.EDITS, word(1) + struct.pack('<IHH', card.BASE, 2, 1) + bytes(4)),
            card._section(card.RELOCS, word(1)), card._section(card.RELOCS, word(0)*2),
            card._section(card.INIT, word(8)), card._section(card.INIT, b'')*2,
            card._section(27, b'more'), bytes(4),
        ):
            with self.subTest(section=section), self.assertRaises(ValueError):
                card.parse(blob_with(tail + section))
        damaged = bytearray(card.pack(linked()))
        damaged[-1] ^= 1
        with self.assertRaisesRegex(ValueError, 'damaged'):
            card.parse(damaged)

    def test_pack_rejects_unrepresentable_records(self):
        p = linked()
        e = p.edits[0]
        for bad in (
            replace(p, link_base=card.LINK_BASE + 2),
            replace(p, link_base=-card.ALIGN),
            replace(p, resident_id=1 << 32),
            replace(p, link_base=0xffff0000, tail=bytes(65540)),
            replace(p, relocs=p.relocs[::-1]),
            replace(p, edits=[e, e]),
            replace(p, edits=[replace(e, replacement=b'')]),
            replace(p, edits=[replace(e, address=card.DRAM_END - 1)]),
            replace(p, relocs=[(0, card.ABS32), (2, card.MOVT)]),
            replace(p, extra=[(card.EDITS, 0, word(0))]),
        ):
            with self.assertRaises(ValueError):
                card.pack(bad)

    def test_tail_location_cannot_wrap_or_overwrite_an_edit(self):
        writes = {}
        blob = card.pack(linked())
        for base in (-card.ALIGN, 1 << 32, (card.BASE + card.DRAM_ALIAS), card.RAM_LO):
            with self.subTest(base=base), self.assertRaises(ValueError):
                card.load(blob, IDENTITY, base, lambda addr, size: bytes(size), writes.__setitem__)
        self.assertFalse(writes)

    def test_large_tail_uses_the_same_relocations(self):
        a, b = plan(BASES[0]), plan(BASES[1])
        delta = BASES[1] - BASES[0]
        for image in (a, b):
            image.tail = bytearray(16384) + image.tail
        self.assertEqual(card.find_relocs(a.tail, b.tail, delta), [(16384, 0), (16388, 1)])
        b.tail[300] = 1
        with self.assertRaises(ValueError):
            card.find_relocs(a.tail, b.tail, delta)

    def test_real_thumb_loader_reads_host_output(self):
        f = {name: CODE + i * 1024 for i, name in enumerate(loader.SIZES)}
        strings = {key: 0 for key in ('log_text', 'log', 'skip', 'paths')}
        table, info = DATA + 4096, DATA + 8192
        sources = loader.sources(f, IDENTITY, strings, info, table)
        t = Thumb(b'')
        for name, source in sources.items():
            t.uc.mem_write(f[name], assemble(source, f[name], loader.SIZES[name]))
        t.uc.mem_write(table, loader._crc_table())
        p = linked()
        body = card.pack(p)[card.HEADER.size:]
        t.uc.mem_write(DATA, body)
        self.assertEqual(t.run(DATA, len(body), entry=f['crc32']), binascii.crc32(body))
        self.assertEqual(t.run(DATA, DATA + len(body), info, entry=f['sections']), 0)
        size, rel, nrel, edits, nedit, end, init, ninit = struct.unpack('<8I', t.uc.mem_read(info, 32))
        self.assertEqual((size, nrel, nedit, ninit), (len(p.tail), 2, 2, 1))
        self.assertEqual(t.run(rel, nrel, size, entry=f['check_relocs']), 1)
        self.assertEqual(t.run(init, ninit, size, entry=f['check_init']), 1)
        t.uc.mem_map(card.BASE + card.DRAM_ALIAS, 4096)
        t.uc.mem_write(card.RAM_LO, b'ABCD')
        self.assertEqual(t.run(edits, nedit, end, entry=f['validate']), 0)
        t.uc.mem_write(card.RAM_LO, b'bad!')
        self.assertEqual(t.run(edits, nedit, end, entry=f['validate']), 9)
        t.run(DATA + 8, rel, nrel, BASES[2] - BASES[0], entry=f['apply_relocs'])
        self.assertEqual(t.uc.mem_read(DATA + 8, size), plan(BASES[2]).tail)


class OutputSafety(unittest.TestCase):
    def test_json_and_loader_must_agree_even_if_image_hash_matches(self):
        from test_plan import make_plan

        plan = make_plan()
        plan.image.read.side_effect = None
        plan.image.read.return_value = loader.IMU_STOCK
        plan.image.words.return_value = (0,)
        font = plan.alloc(bytes(24 * 4))
        table = plan.alloc(loader.pack_symbol_table([('cjk_font_table', font, 96)]))
        loader.add(plan, IDENTITY, cjk_font_table=font, symbol_table=table)
        image = plan.source[:-2] + plan.tail + bytes(2)
        symbols = dict(cjk_font_table=hex(font), symbol_table=hex(table),
                       loader_info=plan.features['card_loader']['info'])
        valid = dict(card_resident=True, sha256=hashlib.sha256(image).hexdigest(),
                     resident_id=hex(IDENTITY), resident_symbols=symbols, capabilities=card._capabilities())
        with tempfile.TemporaryDirectory() as tmp:
            binary, report = Path(tmp, 'eg.bin'), Path(tmp, 'eg.json')
            binary.write_bytes(image)
            report.write_text(json.dumps(valid))
            resident = card.load_resident(binary, report)
            self.assertEqual(resident.identity, IDENTITY)
            self.assertEqual(resident.symbols['cjk_font_table'], font)
            for bad in ([], {}, dict(valid, capabilities=1), dict(valid, resident_id='0x0'),
                        dict(valid, resident_id=None), dict(valid, resident_symbols={}),
                        dict(valid, capabilities=dict(valid['capabilities'], model='another model')),
                        *(dict(valid, resident_symbols=dict(symbols, **{k: '0x0'})) for k in symbols),
                        dict(valid, resident_symbols=dict(symbols, loader_info=hex(font)))):
                report.write_text(json.dumps(bad))
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    card.load_resident(binary, report)

    def test_missing_font_table_must_not_be_used_as_a_pointer(self):
        from zfc_extensions.features.menu import cjk_fonts

        plan = SimpleNamespace(card=True, resident={'cjk_font_table': 0})
        with self.assertRaisesRegex(ValueError, 'unified CJK'):
            cjk_fonts.add(plan, {})

    def test_incomplete_file_write_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            new = Path(tmp, 'partial')
            real_open = Path.open

            def short_write(path, *args):
                handle = real_open(path, *args)
                write = handle.write
                handle.write = lambda contents: write(contents[:-1])
                return handle

            with patch.object(Path, 'open', short_write), self.assertRaisesRegex(OSError, 'Incomplete'):
                write_new_files(((new, b'content'),))
            self.assertFalse(new.exists())

    def test_patch_only_never_creates_a_resident(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(card, 'build_resident') as build:
            folder = Path(tmp)
            for _ in range(2):
                with self.assertRaisesRegex(FileNotFoundError, 'patch-only'):
                    card.write_kit(b'', ['full'], folder, patch_only=True)
                (folder / profile.get().resident_name).touch()
            build.assert_not_called()

    def test_existing_reports_and_partial_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            old = folder / profile.get().card_dir / 'WL.PATCH.json'
            old.parent.mkdir()
            old.write_bytes(b'old')
            with self.assertRaises(FileExistsError):
                card.write_kit(b'', ['full'], folder)
            new = folder / 'new'
            with self.assertRaises(FileExistsError):
                write_new_files(((new, b'first'), (old, b'second')))
            self.assertEqual(old.read_bytes(), b'old')
            self.assertFalse(new.exists())

    def test_direct_cli_rejects_invalid_options_before_opening_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, 'new.BIN')
            for args, msg in ((['--patch-only'], 'require --card'), (['--universal'], 'require --card'),
                              (['--no-banner'], 'require --card'), ([], 'different paths')):
                result = subprocess.run(
                    [sys.executable, '-B', str(ROOT / 'patch.py'), '--source', 'missing.bin',
                     '--output', str(out if args else out.with_suffix('.json')), *args],
                    text=True, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(msg, result.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))


if __name__ == '__main__':
    unittest.main()
