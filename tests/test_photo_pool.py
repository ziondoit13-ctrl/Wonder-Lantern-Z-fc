"""Deterministic interleavings of LUT capture, pool queries and display changes."""
import struct
import unittest

from unicorn import UC_HOOK_CODE

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.assembly import assemble, constant as c, invoke as n
from zfc_extensions.features.aspect import mask
from zfc_extensions.features.photo import photo_lut as arm

GET, KERNEL, CACHE, LOG = 0x10010000, 0x10011000, 0x10012000, 0x10013000
EMPTY, TEARDOWN, RELEASE = CODE + 0x3000, CODE + 0x3100, CODE + 4
STATE, ARGS, CTX, INFO, DESC = DATA, DATA + 128, DATA + 256, DATA + 2048, DATA + 3072
POPUP, MIPU, TRIGGER = DATA + 4096, DATA + 8192, DATA + 12288
TABLE, WRAPPER, POOL = 0x90000000, DATA + 16384, 2
Y, UV = 0x94000000, 0x94000100


class CapturePool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A synchronous interruption of the caller at the same instruction is
        # enough to exercise both lock paths. Neither gate may poll for the JPEG.
        interrupt = (
            'interrupt:push {r4-r6,lr};' + c('r4', TRIGGER) +
            'ldm r4,{r4,r5,r6};cmp r4,#0;beq resumed;'
            'mov r0,r6;blx r4;cmp r5,#0;beq resumed;mov r0,r6;blx r5;'
            'resumed:pop {r4-r6,pc};'
        )
        cls.capture = assemble(
            'b.w photo_lut_hook;b.w plut_release_pool;b.w plut_popup_tick;'
            + arm._hook_asm(GET, 0, parallel=True, log_append=LOG)
            + arm._pool_and_load_asm(MIPU)
            + arm._popup_asm(POPUP, POPUP + 256)
            + 'plut_check_pages:' + c('r3', TABLE) + 'cmp r0,r3;bne frame_page;'
            + 'push {r4,lr};bl interrupt;movs r0,#0;pop {r4,pc};frame_page:movs r0,#2;bx lr;'
            + 'plut_cache_range:push {r4,lr};' + n(CACHE) + 'pop {r4,pc};'
            + 'plut_open_slot:push {r4,lr};bl interrupt;mvn r0,#0;pop {r4,pc};'
            + 'lut_select_kernel:push {r4,lr};mov r4,r0;bl interrupt;mov r0,r4;'
            + n(KERNEL) + 'pop {r4,pc};' + interrupt, CODE, 0x3000)
        cls.gates = [(addr, assemble(make(GET, 0, RELEASE), addr, arm.TEARDOWN_GATE_BYTES))
                     for addr, make in ((EMPTY, arm._is_empty_gate_asm), (TEARDOWN, arm._teardown_gate_asm))]

    def setUp(self):
        self.events = []
        self.active = True
        t = self.t = Thumb(self.capture)
        for addr, code in self.gates:
            t.uc.mem_write(addr, code)
        for addr in (arm.POOL_IS_EMPTY_RESUME, arm.POOL_TEARDOWN_RESUME):
            # Only model the matching epilogue after the displaced stock prologue.
            t.uc.mem_write(addr, assemble('pop {r4-r6,pc};', addr, 4))
        for addr in (mask.SNAPSHOT, mask.VIDEO_MODE_A):
            t.uc.mem_map(addr & ~4095, 4096)
        t.put(arm.VG_UI_PHASE, 1)
        t.put(mask.PHOTO_BACKEND, 1)
        t.put(mask.SNAPSHOT, 1)
        t.put(arm.MS_CLOCK, 150)
        t.put(STATE, 1)
        self.lease()
        t.put(ARGS, DESC)
        t.put(CTX + arm.INFO_FIELD, INFO)
        t.put(INFO + arm.KIND_OFFSET, arm.KIND_JPEG)
        t.uc.mem_write(DESC, struct.pack('<BxHH4xHH6xII', 1, 32, 32, 32, 8, Y, UV))
        t.stub(GET, lambda *_: STATE)
        t.stub(0x100CC56C, lambda index, *_: self.events.append(('stock', index)))
        t.stub(arm.POOL_INACTIVE, self.inactive)
        t.stub(arm.POOL_FREE, self.free)
        t.stub(KERNEL, self.kernel)
        t.stub(CACHE, self.cache)
        t.stub(LOG, self.log)

    def lease(self, slot=1):
        self.t.put(STATE + arm.ST_LOADED_SLOT, slot, TABLE, WRAPPER, POOL)

    def inactive(self, index, *_):
        return int(index != POOL or not self.active)

    def free(self, wrapper, pool, *_):
        self.assertTrue(self.active)
        self.assertNotEqual(self.t.word(STATE + arm.ST_BUSY), 0)
        self.assertEqual(self.t.word(STATE + arm.ST_WRAPPER), 0)
        self.events.append(('free', wrapper, pool))

    def kernel(self, descriptor, *_):
        self.assertEqual(self.t.word(descriptor + 24), TABLE)
        self.assertEqual(self.t.word(STATE + arm.ST_WRAPPER), WRAPPER)
        self.events.append(('kernel', self.t.word(POPUP)))
        return 2

    def cache(self, ptr, size, operation, *_):
        self.assertEqual(self.t.word(STATE + arm.ST_TABLE), TABLE)
        self.assertEqual(size, 256)
        self.events.append(('clean' if operation == arm.CACHE_CLEAN | 1 else 'prepare', ptr))

    def log(self, count, descriptor, result, *_):
        self.assertEqual(self.t.word(POPUP), 0)
        self.assertEqual(self.t.word(STATE + arm.ST_BUSY), 0)
        if result == arm.R_OK:
            self.assertEqual(self.t.word(descriptor + 60), 2)
        self.events.append(('log', count, result))

    def frame(self, first=0, second=0, pool=POOL, site=arm.SITE_MAIN):
        self.t.put(TRIGGER, first | 1 if first else 0, second | 1 if second else 0, pool)
        self.t.run(ARGS, CTX, site, limit=2500)
        self.assertEqual(self.t.word(STATE + arm.ST_BUSY), 0)
        self.assertEqual(self.t.word(POPUP), 0)

    def assert_released(self):
        for field in (arm.ST_LOADED_SLOT, arm.ST_TABLE, arm.ST_WRAPPER, arm.ST_BUSY):
            self.assertEqual(self.t.word(STATE + field), 0, f'state + {field}')

    def test_idle_gates_release_before_stock_only_for_the_matching_pool(self):
        for gate in (EMPTY, TEARDOWN):
            self.lease()
            self.events.clear()
            for idx in (POOL + 1, POOL, POOL):
                self.t.run(idx, entry=gate, limit=250)
            self.assertEqual(self.events, [('stock', POOL + 1), ('free', WRAPPER, POOL),
                                           ('stock', POOL), ('stock', POOL)])
            self.assert_released()

    def test_queries_while_processing_release_once_after_both_cache_cleans(self):
        for count, pair in enumerate(((EMPTY, TEARDOWN), (TEARDOWN, EMPTY), (TEARDOWN, 0), (EMPTY, 0)), 1):
            with self.subTest(pair=pair):
                self.lease()
                self.events.clear()
                self.frame(*pair)
                self.assertEqual(self.events, [('prepare', Y), ('prepare', UV)]
                                 + [('stock', POOL)] * (2 if pair[1] else 1)
                                 + [('kernel', 301), ('clean', Y), ('clean', UV),
                                    ('free', WRAPPER, POOL), ('log', count, arm.R_OK)])
                self.assert_released()

    def test_eye_leaves_and_returns_inside_capture_without_late_popup_or_lost_release(self):
        # Yield during a hot transform or a failed slot open, with a pool query
        # on either side of the switch. Visit the real progress callback on
        # each output, without stubbing a successful display operation.
        t = self.t
        switch = CODE + 0x3200
        tick = CODE + 8
        outputs = ((4, 2), (1, 2), (1, 1), (4, 1), (4, 2))
        source = 'push {r4,lr};'
        for backend, active in outputs:
            source += (c('r0', mask.PHOTO_BACKEND) + f'movs r1,#{backend};strb r1,[r0];'
                       + c('r0', mask.SNAPSHOT) + f'movs r1,#{active};str r1,[r0];' + n(tick))
        t.uc.mem_write(switch, assemble(source + 'pop {r4,pc};', switch, 512))
        t.put(arm.VG_TARGET, arm.VG_OSD_TARGET)
        t.put(mask.PHOTO_BACKEND, 4)
        t.put(mask.SNAPSHOT, 2)
        for address in (arm.VG_GETI, arm.VG_SETI, arm.VG_IMAGE, arm.VG_RECT, arm.VG_MEMCPY):
            t.stub(address, lambda *args: self.fail('unexpected display operation for EVF capture'))
        for slot, expected in ((1, arm.R_OK), (2, arm.R_FS_OPEN)):
            for first, second in ((EMPTY, switch), (switch, TEARDOWN)):
                with self.subTest(slot=slot, first=first):
                    self.events.clear()
                    self.lease(slot)
                    self.frame(first, second)
                    self.assertEqual(self.events[-1][2], expected)
                    self.assertEqual(self.events.count(('free', WRAPPER, POOL)), 1)
                    self.assertEqual(('kernel', 0) in self.events, expected == arm.R_OK)
                    self.assertEqual((t.word(mask.PHOTO_BACKEND), t.word(mask.SNAPSHOT)), (4, 2))
                    self.assert_released()

    def test_unrelated_pool_keeps_hot_table_and_evf_suppresses_progress(self):
        self.t.put(mask.PHOTO_BACKEND, 4)
        self.t.put(mask.SNAPSHOT, 2)
        self.frame(TEARDOWN, EMPTY, pool=POOL + 1)
        self.assertIn(('kernel', 0), self.events)
        self.assertEqual(self.t.word(STATE + arm.ST_WRAPPER), WRAPPER)
        self.assertEqual(self.t.word(STATE + arm.ST_LOADED_SLOT), 1)
        self.assertEqual(self.events[-1], ('log', 1, arm.R_OK))

    def test_preview_honours_pending_release_without_logging_or_starting_progress(self):
        self.frame(EMPTY, site=arm.SITE_PREV_A)
        self.assertIn(('kernel', 0), self.events)
        self.assertEqual(self.events[-1], ('free', WRAPPER, POOL))
        self.assertEqual(self.t.word(STATE + arm.ST_COUNT), 0)
        self.assert_released()

    def test_open_failure_cancels_progress_and_does_not_double_free(self):
        self.lease(slot=2)
        self.frame(TEARDOWN, EMPTY)
        self.assertEqual(self.events, [('stock', POOL), ('stock', POOL), ('free', WRAPPER, POOL),
                                       ('log', 0, arm.R_FS_OPEN)])
        self.assert_released()

    def test_pool_change_during_page_validation_stops_retrying_an_invalid_lease(self):
        self.t.put(STATE + arm.ST_LOADED_SLOT, 0, 0, 0, 0)
        self.t.put(WRAPPER, 0, WRAPPER + 8, TABLE, arm.YF4_PAYLOAD_BYTES)
        self.t.stub(arm.POOL_AVAIL, lambda *_: 1)
        self.t.stub(arm.POOL_ALLOC, lambda *_: WRAPPER)
        self.frame(TEARDOWN)
        self.assertEqual(self.events, [('stock', POOL), ('free', WRAPPER, POOL),
                                       ('log', 0, arm.R_POOL_PAGE)])
        self.assert_released()

    def test_request_between_exclusive_load_and_unlock_is_not_overwritten(self):
        # Model a successful simultaneous 1 -> 3 on another CPU at the last
        # possible moment. STREX must fail and re-read the pending request.
        op = assemble('strex r12,r2,[r3];', CODE, 4)
        self.assertEqual(self.capture.count(op), 1)
        pc = CODE + self.capture.index(op)
        def request(*_):
            self.assertEqual(self.t.word(STATE + arm.ST_BUSY), 1)
            self.t.put(STATE + arm.ST_BUSY, arm.RELEASE_PENDING)
        self.t.uc.hook_add(UC_HOOK_CODE, request, begin=pc, end=pc)
        self.frame()
        self.assertEqual(self.events[-2:], [('free', WRAPPER, POOL), ('log', 1, arm.R_OK)])
        self.assert_released()

    def test_already_deactivated_pool_drops_references_without_freeing_stale_wrapper(self):
        self.active = False
        self.frame(TEARDOWN)
        self.assertNotIn(('free', WRAPPER, POOL), self.events)
        self.assert_released()



class CaptureLog(unittest.TestCase):
    def setUp(self):
        from test_plan import make_plan
        from zfc_extensions.features.photo import photo_lut_log

        p = make_plan(CODE)
        source = {0x100C55D6: bytes.fromhex('2022092100f2fbfe'),
                  0x100C561E: bytes.fromhex('aa686b4600f22aff')}
        p.image.read.side_effect = lambda addr, size: source[addr][:size]
        self.entry = photo_lut_log.add(p, arm.FS_OPEN, arm.FS_CLOSE, arm.CACHE_CLEAN)
        self.t = t = Thumb(bytes(p.tail))
        t.put(DESC + 48, 1, 500, 250, 2)
        self.data, self.opens, self.closes = bytearray(), 0, []
        self.fault = ''
        t.stub(arm.FS_OPEN, self.open)
        t.stub(arm.FS_CLOSE, lambda fd, *_: self.closes.append(fd))
        t.stub(arm.CACHE_CLEAN, lambda *_: 0)
        # A second logging attempt in the middle of every short native append
        # must neither recurse nor open another file. The outer call continues.
        write = p.profile.natives['fd_write']
        interrupt = ('push {r0-r4,lr};movs r0,#0;movs r2,#7;' + n(self.entry)
                     + 'pop {r0-r4,lr};' + c('r12', LOG | 1) + 'bx r12;')
        t.uc.mem_write(write, assemble(interrupt, write, 64))
        t.stub(LOG, self.write)

    def open(self, ptr, *_):
        self.assertEqual(bytes(self.t.uc.mem_read(ptr, 14)), b'A:\\ZFC\\WL.LOG\0')
        self.opens += 1
        return -1 if self.fault == 'open' else 8

    def write(self, fd, src, size, out):
        self.assertEqual(fd, 8)
        if self.fault == 'write':
            return -1
        count = min(size, 17)
        self.data += self.t.uc.mem_read(src, count)
        self.t.put(out, count)

    def test_overlapping_appends_are_skipped_and_the_next_record_is_intact(self):
        self.t.run(1, DESC, arm.R_OK, entry=self.entry, limit=5000)
        self.t.run(0, DESC, arm.R_FS_OPEN, entry=self.entry, limit=5000)
        self.assertEqual(self.opens, 2)
        self.assertEqual(self.closes, [8, 8])
        self.assertEqual(self.data, b'LUT N=1 CORE=2 LUT_MS=250 LOAD_MS=500 POP_MS=1 RC=1\r\n'
                                    b'LUT N=0 CORE=0 LUT_MS=0 LOAD_MS=0 POP_MS=0 RC=7\r\n')

    def test_failed_log_open_and_write_cannot_block_future_diagnostics(self):
        for self.fault in ('open', 'write', ''):
            self.t.run(3, DESC, arm.R_OK, entry=self.entry, limit=5000)
        self.assertEqual(self.opens, 3)
        self.assertEqual(self.closes, [8, 8])
        self.assertEqual(self.data, b'LUT N=3 CORE=2 LUT_MS=250 LOAD_MS=500 POP_MS=1 RC=1\r\n')


if __name__ == '__main__':
    unittest.main()
