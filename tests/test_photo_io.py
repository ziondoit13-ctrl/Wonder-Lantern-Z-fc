"""Exercise the real LUT SD loader and image descriptor guards in isolation."""
import struct
import unittest

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.assembly import assemble, invoke
from zfc_extensions.features.photo import photo_lut as arm

STATE, CACHE, MIPU, HDR, SNAP = DATA, DATA + 0x1000, DATA + 0x3000, DATA + 0x4000, DATA + 0x5000
OFF, EMPTY, WRAPPER, BUFFER = DATA + 0x8000, DATA + 0x8010, DATA + 0x8100, 0x90000000
GET, ENSURE, PLUT_GET = 0x10010000, 0x10010020, 0x10010040
OPEN, SCAN, NEXT, LOAD, BOOT = (CODE + i * 4 for i in range(5))


class SlotIO(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (
            'b.w plut_open_slot;b.w plut_scan_slots;b.w plut_next_slot;b.w plut_ensure_loaded;b.w boot;'
            + arm._pool_and_load_asm(MIPU)
            + arm._slot_cache_and_hud_asm(MIPU, CACHE, HDR, OFF, EMPTY, 0, DATA + 0x8300,
                                          ENSURE, PLUT_GET, True, SNAP)
            + 'plut_popup_tick:bx lr;plut_check_pages:movs r0,#2;bx lr;boot:'
            + arm._boot_preview_asm(ENSURE, PLUT_GET, SCAN, CACHE, MIPU, SNAP)
        )
        cls.code = assemble(source, CODE, 8192)

    def setUp(self):
        t = self.t = Thumb(self.code)
        t.uc.mem_map(BUFFER, arm.YF4_PAYLOAD_BYTES)
        t.uc.mem_write(EMPTY, b'(Empty)\0')
        t.uc.mem_write(OFF, b'OFF\0')
        t.put(STATE, 1)
        t.put(WRAPPER, 0, WRAPPER + 8, BUFFER, arm.YF4_PAYLOAD_BYTES)
        self.paths, self.reads, self.closed, self.freed, self.seeks = [], [], [], [], []
        self.fault, self.pos = '', 0
        self.hdr = bytearray(arm.YF4_HEADER_BYTES)
        struct.pack_into('<4I', self.hdr, 0, arm.YF4_MAGIC, 1, arm.YF4_HEADER_BYTES, arm.YF4_PAYLOAD_BYTES)
        self.hdr[48:56] = b'Test    '
        struct.pack_into('<2I', self.hdr, arm.MIPU_BLOCK_OFFSET, arm.MIPU_MAGIC, 0xABCD)
        t.stub(arm.POOL_INACTIVE, lambda idx, *_: int(idx != 2))
        t.stub(arm.POOL_AVAIL, lambda *_: 1)
        t.stub(arm.POOL_ALLOC, lambda *_: WRAPPER)
        t.stub(arm.POOL_FREE, lambda ptr, idx, *_: self.freed.append((ptr, idx)))
        t.stub(arm.FS_OPEN, self.open)
        t.stub(arm.FS_SEEK, self.seek)
        t.stub(arm.FS_READ, self.read)
        t.stub(arm.FS_CLOSE, lambda fd, *_: self.closed.append(fd))
        t.stub(arm.CACHE_CLEAN_INVALIDATE, lambda *_: 0)
        t.stub(arm.RTOS_SLEEP, lambda *_: 0)
        t.stub(ENSURE, lambda *_: 1)
        t.stub(PLUT_GET, lambda *_: STATE)

    def open(self, ptr, *_):
        self.pos = 0
        path = bytes(self.t.uc.mem_read(ptr, 22)).split(b'\0')[0]
        self.paths.append(path)
        name = b'LUT1.YF4' if self.fault == 'legacy' else b'LUT01.YF4'
        return 7 if self.fault != 'open' and path == b'A:\\ZFC\\LUT\\' + name else -1

    def seek(self, fd, offset, whence, out):
        self.assertEqual(fd, 7)
        self.seeks.append((offset, whence))
        self.pos = offset + (arm.YF4_FILE_BYTES if whence == 2 else 0)
        if self.fault == 'size' or (self.fault == 'offset' and offset):
            self.pos -= 1
        self.t.put(out, self.pos)
        return -1 if self.fault == ('end' if whence else 'rewind') else 0

    def read(self, fd, ptr, size, out):
        self.assertEqual(fd, 7)
        self.reads.append(size)
        if self.pos == 0:
            self.assertEqual(size, arm.YF4_HEADER_BYTES)
            self.t.uc.mem_write(ptr, bytes(self.hdr))
            if self.fault == 'short header':
                size -= 1
        elif self.fault == 'short body':
            size -= 1
        if self.fault == 'reduced' and self.pos > 0:
            cr = (self.pos - arm.YF4_HEADER_BYTES) // arm.LOAD_CHUNK
            plane = b''.join(bytes([cb, cr, 0xFF, 0]) * 256 for cb in range(256))
            self.t.uc.mem_write(ptr, plane)
        if self.fault == 'switched' and self.pos == 0:
            self.t.put(STATE, 2)
            self.t.put(MIPU, arm.MIPU_MAGIC, 0x1234)
        self.pos += size
        self.t.put(out, size)

    def test_full_load_and_reuse(self):
        self.fault = 'legacy'
        for _ in range(2):
            self.assertEqual(self.t.run(STATE, 1, entry=LOAD), arm.R_OK)
        self.assertEqual(len(self.paths), 2)
        self.assertEqual(self.seeks, [(0, 2), (0, 0)])
        self.assertEqual(self.reads, [512] + [arm.LOAD_CHUNK] * 256)
        self.assertEqual(self.closed, [7])
        self.assertEqual(self.freed, [])
        self.assertEqual(self.t.word(STATE + arm.ST_LOADED_SLOT), 1)
        self.assertEqual(self.t.word(MIPU + 4), 0xABCD)

    def test_reduced_tables_sample_matching_chroma_rows(self):
        self.fault = 'reduced'
        for shift in (1, 2):
            with self.subTest(shift=shift):
                self.t.put(STATE + arm.ST_SHIFT, shift)
                self.t.put(STATE + arm.ST_LOADED_SLOT, 0, BUFFER)
                self.reads.clear()
                n = 256 >> shift
                self.assertEqual(self.t.run(STATE, 1, entry=LOAD, limit=5_000_000), arm.R_OK)
                self.assertEqual(self.reads, [512] + [arm.LOAD_CHUNK] * n)
                for cr in (0, 1, n - 1):
                    for cb in (0, 1, n - 1):
                        addr = BUFFER + 1024 * (cr * n + cb)
                        row = bytes([cb << shift, cr << shift, 0xFF, 0]) * 256
                        self.assertEqual(self.t.uc.mem_read(addr, 1024), row)
                self.assertEqual(self.t.word(MIPU + 4), 0xABCD)

    def test_successful_seek_to_wrong_reduced_plane_fails_before_copy(self):
        self.fault = 'offset'
        self.t.put(STATE + arm.ST_SHIFT, 1)
        self.t.put(STATE + arm.ST_LOADED_SLOT, 0, BUFFER, WRAPPER, 2)
        self.t.put(MIPU, arm.MIPU_MAGIC, 0xFF)
        self.assertEqual(self.t.run(STATE, 1, entry=LOAD), arm.R_FS_READ)
        self.assertEqual(self.reads, [512])
        self.assertEqual(self.closed, [7])
        self.assertEqual(self.freed, [(WRAPPER, 2)])
        self.assertEqual(self.t.word(MIPU + 4), 0xFF)

    def test_io_errors_release_pool_without_publishing(self):
        for fault, code in (('open', arm.R_FS_OPEN), ('size', arm.R_FS_SIZE), ('end', arm.R_FS_READ),
                            ('rewind', arm.R_FS_READ), ('short header', arm.R_FS_READ),
                            ('short body', arm.R_FS_READ)):
            with self.subTest(fault=fault):
                self.fault = fault
                self.freed.clear()
                self.closed.clear()
                self.t.put(MIPU, arm.MIPU_MAGIC, 0xFF)
                self.assertEqual(self.t.run(STATE, 1, entry=LOAD), code)
                self.assertEqual(self.closed, [] if fault == 'open' else [7])
                self.assertEqual(self.freed, [(WRAPPER, 2)])
                for offset in (arm.ST_TABLE, arm.ST_WRAPPER, arm.ST_LOADED_SLOT):
                    self.assertEqual(self.t.word(STATE + offset), 0)
                self.assertEqual(self.t.word(MIPU + 4), 0xFF)

    def test_invalid_header_rejected_before_payload_or_preview(self):
        for word in range(4):
            with self.subTest(word=word):
                self.hdr[word * 4] ^= 1
                self.reads.clear()
                try:
                    self.assertEqual(self.t.run(STATE, 1, entry=LOAD), arm.R_FS_SIZE)
                    self.assertEqual(self.t.run(1, entry=SCAN), 0)
                    self.assertEqual(self.reads, [512, 512])
                finally:
                    self.hdr[word * 4] ^= 1

    def test_loading_old_slot_does_not_overwrite_new_preview(self):
        self.fault = 'switched'
        self.assertEqual(self.t.run(STATE, 1, entry=LOAD), arm.R_OK)
        self.assertEqual(self.t.word(MIPU + 4), 0x1234)

    def test_boot_uses_scanned_header(self):
        self.assertEqual(self.t.run(entry=BOOT), 1)
        self.assertEqual(self.t.word(MIPU + 4), 0xABCD)
        self.assertEqual(self.t.word(SNAP + arm.SNAP_GEN), 1)
        self.assertEqual(self.t.word(SNAP + arm.STOCK_SNAP_BYTES + arm.SNAP_GEN), 1)
        self.assertEqual(self.reads, [512])
        self.assertEqual(self.closed, [7])
        self.assertEqual(self.t.uc.mem_read(CACHE + 8, 5), b'Test\0')

    def test_dial_skips_empty_slots_without_sd_access(self):
        self.assertEqual(self.t.run(0, -1, entry=NEXT), 16)  # not yet scanned
        self.assertEqual(self.t.run(0, entry=SCAN), 1)
        self.assertEqual(self.t.run(0, -1, entry=NEXT), 1)
        self.assertEqual(self.t.run(1, 1, entry=NEXT), 0)
        self.fault = 'open'
        self.assertEqual(self.t.run(1, entry=SCAN), 0)
        reads = len(self.paths)
        self.assertEqual(self.t.run(0, 1, entry=NEXT), 0)
        self.assertEqual(self.t.run(1, -1, entry=NEXT), 0)
        self.assertEqual(len(self.paths), reads)


class CaptureHook(unittest.TestCase):
    ARGS, CTX, INFO, DESC, RUN = DATA + 128, DATA + 256, DATA + 2048, DATA + 3072, 0x10032000

    @classmethod
    def setUpClass(cls):
        cls.code = assemble(
            arm._hook_asm(GET, 0, parallel=True) +
            'plut_capture_event:bx lr;plut_check_pages:movs r0,#1;bx lr;'
            'plut_release_pool:bx lr;plut_cache_range:bx lr;plut_ensure_loaded:movs r0,#1;bx lr;'
            'lut_select_kernel:push {r4,lr};' + invoke(cls.RUN) + 'pop {r4,pc};', CODE, 2048)

    def setUp(self):
        t = self.t = Thumb(self.code)
        self.frames = []
        t.stub(GET, lambda *_: STATE)
        t.stub(self.RUN, lambda desc, *_: self.frames.append(bytes(t.uc.mem_read(desc, 48))))
        t.put(STATE, 1)
        t.put(self.ARGS, self.DESC)
        t.put(self.CTX + arm.INFO_FIELD, self.INFO)
        t.put(self.INFO + arm.KIND_OFFSET, arm.KIND_JPEG)

    def frame(self, fmt=1, w=32, h=8, ys=32, cs=32, y=BUFFER, uv=BUFFER + 256, site=arm.SITE_MAIN):
        self.t.uc.mem_write(self.DESC, struct.pack('<BxHH4xHH6xII', fmt, ys, cs, w, h, y, uv))
        self.t.run(self.ARGS, self.CTX, site)
        return self.t.word(STATE + arm.ST_CODE)

    def test_bad_descriptor_cannot_reach_kernel_or_hold_busy(self):
        for kwargs in (dict(fmt=0), dict(w=31), dict(h=9, fmt=2), dict(ys=28), dict(cs=30),
                       dict(y=0), dict(y=BUFFER + 2), dict(uv=BUFFER), dict(uv=BUFFER - 4),
                       dict(uv=BUFFER + 252), dict(cs=34), dict(ys=34, uv=BUFFER + 512),
                       dict(y=0xffffff00), dict(uv=0xffffff00)):
            with self.subTest(kwargs=kwargs):
                self.frames.clear()
                self.assertEqual(self.frame(**kwargs), arm.R_DESCRIPTOR)
                self.assertEqual(self.t.word(STATE + arm.ST_BUSY), 0)
                self.assertEqual(self.frames, [])

    def test_adjacent_and_reverse_planes(self):
        for fmt in (1, 2):
            self.assertEqual(self.frame(fmt), arm.R_OK)
            self.assertEqual(self.frame(fmt, uv=BUFFER - 256 // fmt), arm.R_OK)
        self.assertEqual(len(self.frames), 4)
        self.assertEqual(self.t.word(STATE + arm.ST_BUSY), 0)

    def test_raw_jpeg_shared_second_plane_is_not_transformed_twice(self):
        self.t.put(self.INFO + arm.KIND_OFFSET, arm.KIND_RAW_JPEG)
        self.t.put(self.CTX + arm.MAIN_PLANE_FIELD, self.DESC, self.DESC)
        self.assertEqual(self.frame(), arm.R_OK)
        self.frame(site=arm.SITE_SECOND)
        self.t.put(self.CTX + arm.SECOND_PLANE_FIELD, 0)
        self.frame(site=arm.SITE_SECOND)
        self.assertEqual(len(self.frames), 1)


if __name__ == '__main__':
    unittest.main()
