"""WL.CFG host interchange and ARM persistence with a simulated slow SD card."""
import unittest

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.assembly import assemble
from zfc_extensions.features.menu import config_store as arm
from zfc_extensions.host import config as host

TAG, WORDS = 0x31444957, (0, 1, 2, 0xffffffff)
STATE, RECORD, BUF, LOCK = DATA, DATA + 64, 512, 512 + host.BUF_BYTES
FUNCS = dict(get=0x10010000, cas=0x10010020, cfg_load_file=CODE, cfg_read=CODE + 512, cfg_write=CODE + 1024)


class Config(unittest.TestCase):
    def test_duplicate_tags_and_invalid_unsigned_fields(self):
        one = host.pack_config({TAG: WORDS})
        self.assertEqual(host.unpack_config(one), {TAG: WORDS})
        duplicate = host.HEADER_STRUCT.pack(host.MAGIC, 2) + one[host.HEADER_BYTES:] * 2
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            host.unpack_config(duplicate)
        for bad in ({TAG + 2**32: WORDS}, {-1: WORDS}, {TAG: (0, 1, 2, 2**32)}):
            with self.assertRaises(ValueError):
                host.pack_config(bad)
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            host.unpack_config(one[:-1] + bytes([one[-1] ^ 1]))


class ArmConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        paths = dict(primary=DATA + 4096, fallback=DATA + 4128)
        cls.code = {name: assemble(src, FUNCS[name], arm.SIZES[name])
                    for name, src in arm.code(FUNCS, paths, BUF, LOCK).items()}

    def setUp(self):
        self.t = t = Thumb(b'')
        for name, code in self.code.items():
            t.uc.mem_write(FUNCS[name], code)
        t.stub(FUNCS['get'], lambda *_: STATE)
        t.stub(FUNCS['cas'], self.cas)
        t.stub(arm.MEMSET, lambda addr, size, *_: t.uc.mem_write(addr, bytes(size)))
        t.stub(arm.SET_PATH, lambda *_: 0)
        t.stub(arm.CACHE_CLEAN_INVALIDATE, lambda *_: 0)
        t.stub(arm.CACHE_CLEAN, lambda *_: 0)
        t.stub(arm.OPEN, self.open)
        t.stub(arm.CLOSE, self.close)
        t.stub(arm.READ, self.read)
        t.stub(arm.FD_WRITE, self.write)
        self.file = bytearray(host.pack_config({TAG: WORDS}))
        self.pos = self.opens = self.closes = 0
        self.chunk = 11
        self.read_too_much = False

    def cas(self, addr, expected, value, _):
        if self.t.word(addr) != expected:
            return 0
        self.t.put(addr, value)
        return 1

    def open(self, obj, mode, *_):
        self.opens += 1
        self.pos = 0
        self.t.put(obj + 8, 17)
        if mode == arm.CREATE:
            self.file.clear()
        return arm.SUCCESS

    def close(self, *_):
        self.closes += 1
        return arm.SUCCESS

    def read(self, obj, buf, requested, count):
        self.assertLessEqual(requested, host.MAX_BYTES + 1)
        data = bytes(self.file[self.pos:self.pos + min(7, requested)])
        self.t.uc.mem_write(buf, data)
        self.pos += len(data)
        self.t.put(count, requested + 1 if self.read_too_much else len(data))
        return arm.SUCCESS

    def write(self, fd, buf, requested, count):
        self.assertEqual(fd, 17)
        amount = min(requested, self.chunk)
        self.file.extend(self.t.uc.mem_read(buf, amount))
        self.t.put(count, amount)
        return 0

    def test_partial_reads_and_writes_then_cached_read(self):
        self.assertEqual(self.t.run(TAG, RECORD, entry=FUNCS['cfg_read']), 1)
        self.assertEqual(self.t.word(RECORD + 12), WORDS[-1])
        self.assertEqual(self.t.run(TAG + 1, RECORD, entry=FUNCS['cfg_write']), 1)
        self.assertEqual(host.unpack_config(self.file), {TAG: WORDS, TAG + 1: WORDS})
        self.assertEqual(self.t.run(TAG + 1, RECORD, entry=FUNCS['cfg_read']), 1)
        self.assertEqual((self.opens, self.closes), (2, 2))
        self.assertEqual(self.t.word(STATE + LOCK), 0)

    def test_zero_progress_closes_and_invalidates(self):
        self.chunk = 0
        self.assertEqual(self.t.run(TAG, RECORD, entry=FUNCS['cfg_write']), 0)
        self.assertEqual((self.opens, self.closes), (2, 2))
        self.assertEqual(self.t.word(STATE + LOCK), 0)
        self.assertEqual(self.t.word(STATE + LOCK + 4), 0)

    def test_impossible_byte_count_fails_without_retrying_forever(self):
        self.read_too_much = True
        self.assertEqual(self.t.run(TAG, RECORD, entry=FUNCS['cfg_read'], limit=5000), 0)
        self.assertEqual((self.opens, self.closes), (2, 2))
        self.assertEqual(self.t.word(STATE + LOCK), 0)


if __name__ == '__main__':
    unittest.main()
