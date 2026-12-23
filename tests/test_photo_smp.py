"""Deterministic scheduling of the actual SMP Thumb code around stubbed OS calls."""
import struct
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

from thumb_fixture import CODE, DATA, RET, Thumb
from zfc_extensions.assembly import assemble, constant
from zfc_extensions.features.photo import photo_lut_smp as smp

DESC, JOB, KERNEL, CLEAN = DATA, DATA + 256, 0x10012000, 0x10012020
Y, UV, TABLE = 0x90000000, 0x91000000, 0x92000000
WIDTH, HEIGHT, YS, CS = 1024, 1080, 1056, 1088


def spans(rows, fmt):
    return (rows - 1) * YS + WIDTH, (rows // fmt - 1) * CS + WIDTH


class PeerDispatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = smp.assembly(JOB, CLEAN, 0x10012040)
        # Stub only the physical CPU/translation queries and camera native services.
        source = source.replace('mrc p15,#0,r0,c1,c0,#1;', 'movs r0,#64;')
        source = source.replace('mrc p15,#0,r0,c0,c0,#5;', 'movs r0,#0;')
        source = source.replace('lut_shared_range:', 'lut_shared_range:movs r0,#1;bx lr;')
        cls.code = assemble('b.w lut_parallel;b.w lut_peer_entry;' + source +
                            'plut_cache_range:' + constant('r12', CLEAN | 1) + 'bx r12;', CODE, 2048)

    def dispatch(self, fmt, mode, cached=1):
        t = Thumb(self.code)
        t.uc.mem_map(smp.SMP_REGISTRY & ~4095, 4096)
        t.put(smp.CPU_COUNT, 1 if mode == 'single' else 2)
        t.put(smp.SMP_REGISTRY, 1, 1, 0, 0, 0, 3)
        t.put(JOB, 0, 41, 42)
        t.put(DESC, Y, UV, WIDTH, HEIGHT, YS, CS, TABLE, cached, 0, *spans(HEIGHT, fmt), 2)
        frames, cleaned = [], []
        t.stub(KERNEL, lambda ptr, *_: frames.append(struct.unpack('<12I', t.uc.mem_read(ptr, 48))))
        t.stub(CLEAN, lambda ptr, size, *_: cleaned.append((ptr, size)))

        # Run the peer immediately (or delay it until after cancellation). Switch
        # back to the caller at the real task exit, with the stack restored.
        resume = RET | 1

        def start(uc, *_):
            nonlocal resume
            self.assertEqual(uc.reg_read(UC_ARM_REG_R0), 42)
            resume = uc.reg_read(UC_ARM_REG_LR)
            if mode == 'peer':
                uc.reg_write(UC_ARM_REG_R0, uc.reg_read(UC_ARM_REG_R1))
                uc.reg_write(UC_ARM_REG_R1, JOB)
                uc.reg_write(UC_ARM_REG_PC, (CODE + 4) | 1)
            else:
                uc.reg_write(UC_ARM_REG_R0, 0xffffffff if mode == 'failed' else 0)
                uc.reg_write(UC_ARM_REG_PC, resume)

        def peer_exit(uc, *_):
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, resume)

        for addr, fn in ((smp.START, start), (smp.EXIT, peer_exit)):
            t.uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)

        result = t.run(DESC, KERNEL | 1, fmt, 64 << 20)
        if mode == 'delayed':
            resume = RET | 1
            t.run(5, JOB, entry=CODE + 4)
        return result, sorted(frames), cleaned, (t.word(DESC + 36), t.word(DESC + 40))

    def test_completed_peer_owns_only_the_bottom_rows(self):
        for fmt in (1, 2):
            with self.subTest(fmt=fmt):
                result, frames, cleaned, post = self.dispatch(fmt, 'peer')
                self.assertEqual(result, 2)
                self.assertEqual([f[3] for f in frames], [512, 568])
                self.assertEqual(frames[0][:2], (Y, UV))
                bottom = (Y + YS * 512, UV + CS * (512 // fmt))
                self.assertEqual(frames[1][:2], bottom)
                self.assertEqual(cleaned, list(zip(bottom, spans(568, fmt))))
                self.assertEqual(post, spans(512, fmt))

    def test_fallback_always_cleans_the_complete_frame(self):
        for fmt in (1, 2):
            for mode in ('failed', 'single', 'delayed'):
                with self.subTest(fmt=fmt, mode=mode):
                    result, frames, cleaned, post = self.dispatch(fmt, mode)
                    self.assertEqual(result, 1)
                    self.assertEqual([f[3] for f in frames], [512, 568] if mode == 'delayed' else [HEIGHT])
                    self.assertEqual(cleaned, [])
                    self.assertEqual(post, spans(HEIGHT, fmt))

    def test_uncached_peer_does_not_clean(self):
        result, frames, cleaned, _ = self.dispatch(1, 'peer', cached=0)
        self.assertEqual(result, 2)
        self.assertEqual(len(frames), 2)
        self.assertEqual(cleaned, [])


if __name__ == '__main__':
    unittest.main()
