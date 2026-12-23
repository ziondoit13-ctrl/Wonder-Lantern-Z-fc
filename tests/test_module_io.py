"""Simulate SD I/O for the focus profiles, gyro calibration and movie recorder."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

from test_zfc_m4_and_matrix import (
    ModuleHarness, POOL, FS_READ, FS_WRITE, FS_CLOSE, FS_SEEK, FS_REMOVE, GZ_OPEN, GZ_CLOSE, TIME_US,
    focus_lock_payload,
)

ROOT = Path(__file__).resolve().parents[1]
BASE = POOL + 0x1000
FOCUS = r'A:\WL-FOCUS.CFG'
MOV = r'A:\1.MOV'
TEMP = r'A:\1.~GY'
BIAS = r'A:\WL-GYROZ.CFG'
GCC = shutil.which('arm-none-eabi-gcc')
OBJCOPY = shutil.which('arm-none-eabi-objcopy')


class Card(ModuleHarness):
    """The file service has per-descriptor positions, including on short I/O."""

    def __init__(self, *, read_cap=None, write_cap=None):
        super().__init__()
        self.read_cap, self.write_cap = read_cap, write_cap
        self.invalid_closes = []
        self.services.update({FS_SEEK: self.seek, FS_REMOVE: self.remove, FS_READ: self.read,
                              FS_WRITE: self.write, FS_CLOSE: self.close, TIME_US: self.time,
                              GZ_OPEN: self.gz_open, GZ_CLOSE: self.gz_close})

    def path(self):
        return self.open_fds[self.r(UC_ARM_REG_R0)][0]

    def time(self):
        self.uc.mem_write(self.r(UC_ARM_REG_R0), struct.pack('<Q', self._time_us()))
        return 0

    def gz_open(self):
        self.uc.mem_write(self.r(UC_ARM_REG_R0) + 8, struct.pack('<I', 42))
        self.open_fds[42] = [BIAS, 0]
        self.files[BIAS] = b''
        return 0x04370080

    def gz_close(self):
        self.open_fds.pop(42)
        return 0x04370080

    def close(self):
        fd = self.r(UC_ARM_REG_R0)
        if fd not in self.open_fds:
            self.invalid_closes.append(fd)
            return -1
        return self._fs_close()

    def seek(self):
        fd = self.r(UC_ARM_REG_R0)
        offset = self.r(UC_ARM_REG_R2) | self.r(UC_ARM_REG_R3) << 32
        whence, out = struct.unpack('<II', self.uc.mem_read(self.r(UC_ARM_REG_SP), 8))
        if whence == 2:
            offset += len(self.files[self.path()])
        self.open_fds[fd][1] = offset
        self.uc.mem_write(out, struct.pack('<Q', offset))
        return 1

    def remove(self):
        del self.files[self._read_cstr(self.r(UC_ARM_REG_R0))]
        return 0

    def read(self):
        if self.read_cap is not None:
            self.uc.reg_write(UC_ARM_REG_R2, min(self.r(UC_ARM_REG_R2), self.read_cap))
        return self._fs_read()

    def write(self):
        fd, buf, n, out = (self.r(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if self.write_cap is not None:
            n = min(n, self.write_cap)
        path, pos = self.open_fds[fd]
        payload = bytes(self.uc.mem_read(buf, n))
        current = self.files[path]
        self.files[path] = current[:pos] + payload + current[pos + n:]
        self.open_fds[fd][1] += n
        self.uc.mem_write(out, struct.pack('<I', n))
        return 0

    def overcount(self):
        self.uc.mem_write(self.r(UC_ARM_REG_R3), struct.pack('<I', self.r(UC_ARM_REG_R2) + 1))
        return 0


def focus(**kw):
    h = Card(**kw)
    h.uc.mem_write(BASE, focus_lock_payload.CODE)
    return h


class TestFocusFile(unittest.TestCase):
    def test_save_and_reload_across_short_writes_and_reads(self):
        normal = focus()
        self.assertEqual(normal.call(BASE + 8, 0), 1)
        h = focus(write_cap=13)
        self.assertEqual(h.call(BASE + 8, 0), 1)
        self.assertEqual(h.files[FOCUS], normal.files[FOCUS])
        self.assertFalse(h.open_fds)
        h = focus(read_cap=7)
        h.files[FOCUS] = normal.files[FOCUS]
        self.assertEqual(h.call(BASE + 12), 0)
        self.assertFalse(h.open_fds)

    def test_broken_config_never_installs_and_save_reports_failure(self):
        h = focus()
        self.assertEqual(h.call(BASE + 8, 0), 1)
        data = h.files[FOCUS]
        for broken in (data[:-1], bytes(len(data)), data[:-1] + bytes([data[-1] ^ 1])):
            h = focus(read_cap=5)
            h.files[FOCUS] = broken
            self.assertEqual(h.call(BASE + 12), 1)
            self.assertFalse(h.open_fds)
        for fail in ('no_progress', 'error', 'overcount', 'close'):
            h = focus()
            if fail == 'no_progress':
                h.write_cap = 0
            elif fail == 'close':
                h.services[FS_CLOSE] = lambda: h.close() - 1
            else:
                h.services[FS_WRITE] = h.overcount if fail == 'overcount' else lambda: -1
            self.assertEqual(h.call(BASE + 8, 0), 0)
            self.assertFalse(h.open_fds)


def box(kind, data):
    return struct.pack('>I4s', 8 + len(data), kind) + data


def movie(frames=3):
    """A small ISO BMFF fixture containing the fields the Z fc recorder uses."""
    header = bytearray(100)
    struct.pack_into('>II', header, 12, 1000, 100)
    struct.pack_into('>I', header, 96, 2)
    times = box(b'stts', struct.pack('>4I', 0, 1, frames, 1000))
    sizes = box(b'stsz', struct.pack('>3I', 0, 1, frames))
    media = box(b'mdhd', struct.pack('>4I', 0, 0, 0, 30000))
    media += box(b'hdlr', bytes(8) + b'vide')
    media += box(b'minf', box(b'stbl', times + sizes))
    moov = box(b'moov', box(b'mvhd', header) + box(b'trak', box(b'mdia', media)))
    return box(b'ftyp', b'qt  ' + bytes(4)) + moov + box(b'mdat', b'abc')


def recorder_module():
    """Expose the actual static recorder to the same Cortex-A7 simulator."""
    module = ROOT / 'modules' / 'gyro_evr'
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        script = (module / 'module.ld').read_text()
        (tmp / 'test.ld').write_text(script.replace('ENTRY(module_init)', 'ENTRY(run)')
                                     .replace('KEEP(*(.text.entry))', 'KEEP(*(.test))'))
        (tmp / 'test.c').write_text(r'''
#include "gyro_evr.c"
__attribute__((section(".test")))
uint32_t run(uint32_t test, uint32_t bytes)
{
    if (!state_alloc()) return -1;
    if (test == 1) {
        int32_t values[3] = {120, -200, 70};
        return gz_save(values);
    }
    L.buf = POOL_ALLOC(LOG_BUF + RD_BYTES, 0);
    L.rd = L.buf + LOG_BUF;
    L.t_first = 1000000; L.t_last = 1066667;
    L.frames_in = 3; L.n_first = 1; L.n_last = 3;
    L.focal_first = 500;
    str_cpy(L.vpath, "A:\\1.~OV", sizeof L.vpath);
    str_cpy(L.tpath, "A:\\1.~GY", sizeof L.tpath);
    L.dot = 4;
    if (test == 2) {
        L.fd = ZF_OPEN(L.tpath, ZO_CREATE, ATTR_ARCHIVE);
        L.used = RAW_BYTES;
        log_flush();
        L.used = RAW_BYTES;
    } else L.bytes = bytes;
    log_close(1100000);
    embed_run(1200000, 1);
    return E.result;
}
''')
        args = [GCC, '-mthumb', '-mcpu=cortex-a7', '-mfloat-abi=soft', '-Os', '-std=c11', '-DEVR_PRODUCT',
                '-ffreestanding', '-fno-builtin', '-fPIE', '-fno-jump-tables', '-ffunction-sections',
                '-nostdlib', '-Wl,--gc-sections', '-T', 'test.ld', '-I', str(module),
                'test.c', '-o', 'test.elf', '-lgcc']
        subprocess.run(args, check=True, cwd=tmp)
        subprocess.run([OBJCOPY, '-j', '.text', '-O', 'binary', 'test.elf', 'test.bin'], check=True, cwd=tmp)
        return (tmp / 'test.bin').read_bytes()


@unittest.skipUnless(GCC and OBJCOPY, 'optional ARM GNU toolchain required')
class TestRecorder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = recorder_module()
        cls.samples = b''.join(struct.pack('<Q6h', 1000000 + 5000 * i, i, 1, -2, 0, 0, 0) for i in range(28))

    def prepare(self, **kw):
        h = Card(**kw)
        h.uc.mem_write(BASE, self.code)
        h.files[MOV] = movie()
        h.files[TEMP] = self.samples
        return h

    def record(self, h, test=0):
        status = h.call(BASE, test, len(self.samples), count=3_000_000)
        self.assertFalse(h.invalid_closes)
        self.assertFalse(h.open_fds)
        self.assertEqual(h.files[MOV][:len(movie())], movie())
        return status

    def test_short_gyro_bias_writes_do_not_change_record(self):
        h = self.prepare(write_cap=3)
        self.assertEqual(self.record(h, 1), 1)
        magic = 0x315a4757
        self.assertEqual(h.files[BIAS], struct.pack('<I3iI', magic, 120, -200, 70,
                                                   ~(magic ^ 120 ^ -200 ^ 70) & 0xffffffff))

    def test_movie_round_trip_short_reads_writes_and_no_duplicate_track(self):
        normal = self.prepare()
        self.assertEqual(self.record(normal), 1)
        self.assertNotIn(TEMP, normal.files)
        tail = normal.files[MOV][len(movie()):]
        self.assertEqual(tail[:8], b'\0\0\0\1mdat')
        self.assertIn(b'moov', tail)
        self.assertIn(b'trak', tail)
        h = self.prepare(read_cap=7, write_cap=13)
        self.assertEqual(self.record(h), 1)
        self.assertEqual(h.files, normal.files)
        dup = self.prepare()
        dup.files[MOV] = h.files[MOV]
        self.assertEqual(self.record(dup), 4)  # EM_LAYOUT
        self.assertEqual(dup.files[MOV], h.files[MOV])

    def test_temp_failure_after_successful_flush_does_not_open_movie_for_update(self):
        for mode in ('fail', 'overcount', 'close'):
            with self.subTest(mode=mode):
                h = self.prepare()

                def finish():
                    if h.path() != TEMP or not h.files[TEMP] or mode == 'close':
                        return h.write()
                    return -1 if mode == 'fail' else h.overcount()

                h.services[FS_WRITE] = finish
                if mode == 'close':
                    h.services[FS_CLOSE] = lambda: h.close() - 1
                self.assertEqual(self.record(h, 2), 9)  # EM_TEMP
                self.assertEqual(h.files[MOV], movie())
                self.assertIn(TEMP, h.files)

    def test_truncated_or_unreadable_sample_file_never_becomes_a_good_track(self):
        for mode in ('short', 'io', 'overcount'):
            with self.subTest(mode=mode):
                h = self.prepare()
                if mode == 'short':
                    h.files[TEMP] = self.samples[:-1]
                else:
                    def fail():
                        if h.path() != TEMP:
                            return h.read()
                        return -1 if mode == 'io' else h.overcount()

                    h.services[FS_READ] = fail
                self.assertEqual(self.record(h), 9)
                self.assertIn(TEMP, h.files)
                tail = h.files[MOV][len(movie()):]
                if tail:
                    self.assertEqual(tail[:8], struct.pack('>I4s', len(tail), b'free'))

    def test_invalid_movie_fields_cannot_use_bytes_from_next_box(self):
        for kind, size in ((b'mvhd', 104), (b'hdlr', 16), (b'mdhd', 20), (b'stts', 20), (b'stsz', 16)):
            with self.subTest(kind=kind):
                h = self.prepare()
                buf = bytearray(movie())
                struct.pack_into('>I', buf, buf.index(kind) - 4, size)
                h.files[MOV] = bytes(buf)
                self.assertIn(h.call(BASE, 0, len(self.samples), count=3_000_000), (4, 5))
                self.assertEqual(h.files[MOV], bytes(buf))
                self.assertIn(TEMP, h.files)
                self.assertFalse(h.open_fds)

    def test_final_close_error_keeps_samples_and_never_closes_twice(self):
        h = self.prepare()

        def close():
            fail = h.path() == MOV
            return h.close() - int(fail)

        h.services[FS_CLOSE] = close
        self.assertEqual(self.record(h), 7)
        self.assertIn(TEMP, h.files)

    def test_failed_append_recovers_only_its_own_bytes(self):
        h = self.prepare()
        attempts = 0

        def fail_second_write():
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                h.uc.reg_write(UC_ARM_REG_R2, 9)
                h.write()
                return -1
            return h.write()

        h.services[FS_WRITE] = fail_second_write
        self.assertEqual(self.record(h), 7)  # EM_IO
        tail = h.files[MOV][len(movie()):]
        self.assertEqual(tail[:8], struct.pack('>I4s', 16 + 9, b'free'))
        self.assertEqual(len(tail), 16 + 9)
        self.assertIn(TEMP, h.files)


if __name__ == '__main__':
    unittest.main()
