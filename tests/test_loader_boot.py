"""Exercise the full resident loader with a synthetic IMU hook and an in-memory SD card."""
import binascii
from functools import lru_cache
import random
import struct
import sys
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R2, UC_ARM_REG_R3

from test_plan import make_plan
from test_zfc_card_loader import ZfcCamera
from thumb_fixture import DATA, Thumb
from zfc_extensions import card
from zfc_extensions.features.card import loader as cl


IDENTITY = 0x1234ABCD
PATH, SFN, PAT, LOG, SKIP = [name[:-1].decode() for name in (cl.PATH, cl.PATH_SFN, cl.PATH_PAT, cl.LOG_PATH, cl.SKIP_PATH)]
CODE = card.BASE + 0x100
RAM = card.RAM_LO + 0x1000
BASE = 0x11000000


def word(n):
    return struct.pack('<I', n)


@lru_cache(maxsize=1)
def resident():
    plan = make_plan()
    plan.tail_base = BASE
    plan.image.read.side_effect = None
    plan.image.read.return_value = cl.IMU_STOCK
    plan.image.words.return_value = (0,)
    functions = cl.add(plan, IDENTITY)
    hook, = plan.edits
    return functions, hook.replacement, bytes(plan.tail)


def camera(files, **kwargs):
    fns, hook, code = resident()
    cam = ZfcCamera(bytes(34), fns, files, **kwargs)
    cam.uc.mem_write(BASE, code)
    cam.uc.mem_write(cl.IMU_SITE, hook)
    return cam


def sample(length=84):
    # Four-byte Thumb function returns success, followed by a relocatable address.
    tail = b'\x01\x20\x70\x47' + word(card.LINK_BASE + 20) + random.Random(181).randbytes(length - 8)
    edits = [
        card.CardEdit(CODE, bytes(4), word(card.LINK_BASE + 16), [(0, card.ABS32)]),
        card.CardEdit(RAM, bytes(3), b'RAM', []),
    ]
    return card.pack(card.CardPatch(IDENTITY, tail, [(4, card.ABS32)], edits, [0]))


def checked_body(body):
    return card.HEADER.pack(card.MAGIC, card.FORMAT, IDENTITY, card.LINK_BASE,
                            len(body), binascii.crc32(body)) + body


def start(cam, ticks=cl.START):
    for _ in range(ticks):
        if cam.tick() != cl.IMU_SUCCESS or cam.r(UC_ARM_REG_R0) != cam.imu_ctx_ptr:
            raise AssertionError('original IMU result was not replayed')
    cell, = struct.unpack('<I', cam.uc.mem_read(cl.CELL, 4))
    return (cell >> 8) & 0x7f, cell & 0xffff0000


def counts(length=65536):
    blob = sample(length)
    cam = camera({PATH: blob})
    n = crc = 0

    def count(uc, pc, size, unused):
        nonlocal n, crc
        n += 1
        if cam.functions['crc32'] <= pc < cam.functions['crc32'] + cl.SIZES['crc32']:
            crc += 1

    cam.uc.hook_add(UC_HOOK_CODE, count)
    status, base = start(cam)
    if status != 1 or not base or cam.uc.mem_read(base + 8, length - 8) != card.parse(blob).tail[8:]:
        raise AssertionError('load mismatch')
    print(f'Boot tail={length} bytes body={len(blob)-card.HEADER.size} instructions={n} CRC={crc}')


class LoaderBoot(unittest.TestCase):
    def test_sd_paths_tail_copy_remainders_and_initialization(self):
        for i, size in enumerate((32, 36, 40, 44, 48, 52, 56, 60, 4096, 16404)):
            path = (PATH, SFN, PAT)[i % 3]
            with self.subTest(path=path, size=size):
                blob = sample(size)
                cam = camera({path: blob})
                status, base = start(cam)
                self.assertEqual(status, 1)
                self.assertIn(b'WL.PATCH S=01', cam.files[LOG])
                self.assertNotEqual(base, 0)
                expected = {}
                card.load(blob, IDENTITY, base, lambda addr, size: bytes(size), expected.__setitem__)
                for addr, data in expected.items():
                    self.assertEqual(cam.uc.mem_read(addr, len(data)), data)
                self.assertEqual(cam.ipi_stops, 1)
                self.assertFalse(cam.ipi_locked)
                self.assertEqual(cam.sp_misaligned, [])
                self.assertFalse(cam.open_files)
                self.assertEqual(set(cam.freed), {cam.allocations[0][0], cam.allocations[2][0]})
                start(cam)
                self.assertEqual(cam.ipi_stops, 1, 'must not reload on the next tick')

    def test_skip_bad_crc_wrong_resident_and_fail_before_write(self):
        blob = sample()
        broken = blob[:-1] + bytes([blob[-1] ^ 1])
        wrong = blob[:8] + word(7) + blob[12:]
        for files, opts, result in (
            ({PATH: blob, SKIP: b''}, {}, 15), ({PATH: broken}, {}, 7), ({PATH: wrong}, {}, 5),
            ({PATH: blob}, {'pool_fail': True}, 6), ({PATH: blob}, {'smp_ready': False}, 11),
            ({PATH: blob + b'!'}, {}, 4),
        ):
            with self.subTest(status=result):
                cam = camera(files, **opts)
                self.assertEqual(start(cam), (result, 0))
                self.assertFalse(cam.open_files)
                self.assertFalse(cam.ipi_locked)
                self.assertEqual(cam.sp_misaligned, [])
                self.assertEqual(cam.uc.mem_read(CODE + card.DRAM_ALIAS, 4), bytes(4))
                self.assertEqual(cam.uc.mem_read(RAM, 3), bytes(3))
                self.assertEqual(set(cam.freed), {addr for addr, _ in cam.allocations})

    def test_malformed_sections_rejected_even_with_correct_crc(self):
        tail = card._section(card.TAIL, bytes(16))
        for section in (
            card._section(card.EDITS, word(0) + word(1)),
            card._section(card.EDITS, word(0)) * 2,
            card._section(card.RELOCS, b'') * 2,
            card._section(card.INIT, b'') * 2,
            card._section(card.RELOCS, word(2) + word(4)),
            card._section(card.RELOCS, word(8) + word(4)),
            card._section(card.RELOCS, word(4) + word(4)),
        ):
            with self.subTest(section=section):
                blob = checked_body(tail + section)
                with self.assertRaises(ValueError):
                    card.parse(blob)
                cam = camera({PATH: blob})
                self.assertEqual(start(cam), (8, 0))
                self.assertFalse(cam.open_files)
                self.assertEqual(cam.ipi_stops, 0)
                self.assertEqual(set(cam.freed), {addr for addr, _ in cam.allocations})

    def test_short_log_writes_complete_or_stop_on_invalid_count(self):
        def partial():
            nonlocal calls
            calls += 1
            if mode == 'short':
                cam.uc.reg_write(UC_ARM_REG_R2, min(3, cam.r(UC_ARM_REG_R2)))
                return cam.fd_write()
            if mode == 'error':
                return 1
            if mode == 'overcount':
                cam.uc.mem_write(cam.r(UC_ARM_REG_R3), word(cam.r(UC_ARM_REG_R2) + 1))
            return 0

        for mode in ('short', 'zero', 'overcount', 'error'):
            with self.subTest(mode=mode):
                cam = camera({SKIP: b''})
                calls = 0
                cam.services[cl.FD_WRITE] = partial
                self.assertEqual(start(cam), (15, 0))
                self.assertFalse(cam.open_files)
                if mode == 'short':
                    self.assertGreater(calls, 1)
                    self.assertTrue(cam.files[LOG].startswith(b'WL.PATCH S=0F'))
                    self.assertTrue(cam.files[LOG].endswith(b'F=00000000\r\n'))
                else:
                    self.assertEqual(calls, 1)

    def test_peer_timeout_never_applies_edits(self):
        cam = camera({PATH: sample()}, peer_ack=False)
        self.assertEqual(start(cam), (11, 0))
        self.assertFalse(cam.ipi_locked)
        self.assertEqual(cam.uc.mem_read(CODE + card.DRAM_ALIAS, 4), bytes(4))
        self.assertEqual(cam.uc.mem_read(RAM, 3), bytes(3))
        # An unacknowledged peer may still access its tiny shared flag later.
        self.assertEqual(set(cam.freed), {addr for addr, _ in cam.allocations[:2]})

    def test_zero_length_read_retries_without_leaks(self):
        cam = camera({PATH: sample()})
        cam.services[cl.READ] = lambda: cl.SUCCESS
        self.assertEqual(start(cam), (0, 0))
        self.assertNotIn(LOG, cam.files)
        self.assertFalse(cam.open_files)
        cam.services[cl.READ] = cam.read
        self.assertEqual(start(cam, cl.EVERY)[0], 1)

    def test_crc_matches_standard_over_arbitrary_alignments(self):
        fns, _, blob = resident()
        crc = fns['crc32']
        t = Thumb(b'')
        t.uc.mem_map(BASE, 0x10000)
        t.uc.mem_write(BASE, blob)
        for offset in range(4):
            for size in (*range(32), 64, 113, 1025, 4097):
                data = random.Random(181 + size + offset).randbytes(size)
                t.uc.mem_write(DATA + offset, data)
                self.assertEqual(t.run(DATA + offset, size, entry=crc), binascii.crc32(data), (offset, size))


if __name__ == '__main__':
    if sys.argv[1:] == ['--counts']:
        counts()
    else:
        unittest.main()
