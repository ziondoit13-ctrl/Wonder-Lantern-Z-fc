"""End-to-end Unicorn ARM CPU emulation & two-layer reverse-restore tests for Nikon Z fc C 1.81."""
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
    UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
)

from zfc_extensions import build as build_mod, card, restore_check
from zfc_extensions.features.card import loader as cl
from zfc_extensions.platform import profile as camera_profile, zfc_181

from stock_fixture import load_eg, stock_container

POOL = 0xD0000000
STACK = 0xE0010000
SUCCESS = cl.SUCCESS
SENTINEL_SUCCESS = cl.IMU_SUCCESS
SENTINEL_FAILURE = cl.FAILURE


class ZfcCamera:
    """Simulated Nikon Z fc C 1.81 in Unicorn ARM Cortex-A7 (Thumb-2 + ARM)."""

    def __init__(self, resident_image, functions, files, *, pool_fail=False, smp_ready=True, ui_phase=1, peer_ack=True):
        self.prof = camera_profile.get()
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(0x10000000, zfc_181.CAPACITY + 0x20000)
        uc.mem_write(zfc_181.BASE, resident_image[:-2])
        # Writable 7 MiB DRAM alias of 0x10000000..0x106FFFFF at 0xCC400000..0xCCB00000
        uc.mem_map(0xCC400000, 0x700000)
        uc.mem_write(0xCC400000 + 0x20000, resident_image[:card.DRAM_END - zfc_181.BASE])
        source, destination, length, _ = zfc_181.SCATTER
        uc.mem_map(card.RAM_LO, card.RAM_HI - card.RAM_LO)
        uc.mem_write(destination, resident_image[source - zfc_181.BASE:source - zfc_181.BASE + length])
        uc.mem_map(POOL, 0x800000)
        uc.mem_map(STACK - 0x10000, 0x10000)

        if ui_phase:
            uc.mem_write(cl.UI_SERVICE_PHASE, bytes([ui_phase]))
        if smp_ready:
            uc.mem_write(cl.SMP_REGISTRY, struct.pack('<2I', 1, 1))
            uc.mem_write(cl.SMP_REGISTRY + 20, struct.pack('<I', 3))
            uc.mem_write(cl.CPU_COUNT, struct.pack('<I', 2))
            uc.mem_write(cl.IPI_SLOT, struct.pack('<I', cl.IPI_HANDLER))
        # Put a distinctive non-zero pointer in [IMU_ROOT + 4] so we verify `ldr r0, [r4, #4]` replay!
        self.imu_ctx_ptr = 0xC1D41FAC
        uc.mem_write(self.prof.data['imu_root'] + 4, struct.pack('<I', self.imu_ctx_ptr))
        uc.mem_write(self.prof.data['ms_clock'], struct.pack('<I', 12345))

        self.files = dict(files)
        self.pool_fail = pool_fail
        self.peer_ack = peer_ack
        self.open_files, self.next_fd = {}, 3
        self.alloc_ptr = POOL + 0x1000
        self.allocations, self.freed, self.syncs, self.cache_ops = [], [], [], []
        self.ipi_locked, self.ipi_stops, self.ipi_wait_calls = False, 0, 0
        self.sp_misaligned = []
        self.accel = 1
        self.services = {
            cl.MEMSET: self.memset,
            cl.SET_PATH: self.set_path,
            cl.OPEN: self.open,
            cl.READ: self.read,
            cl.CLOSE: self.close,
            cl.FD_CLOSE: self.fd_close,
            cl.FD_WRITE: self.fd_write,
            cl.POOL_ALLOC: self.alloc,
            cl.POOL_FREE: self.free,
            cl.ACCEL_READ: lambda: self.accel,
            cl.CACHE_CI: self.cache_ci,
            cl.IPI_LOCK: self.ipi_lock,
            cl.IPI_CALL: self.ipi_call,
            cl.IPI_WAIT_DONE: self.ipi_wait_done,
            cl.IPI_UNLOCK: self.ipi_unlock,
        }
        for addr in self.services:
            uc.hook_add(UC_HOOK_CODE, self._service, begin=addr, end=addr)
        uc.hook_add(UC_HOOK_CODE, self._record_sync, begin=functions['sync'], end=functions['sync'])
        self.functions = functions

    def r(self, reg):
        return self.uc.reg_read(reg)

    def _service(self, uc, address, size, user):
        sp = uc.reg_read(UC_ARM_REG_SP)
        if sp % 8 != 0:
            self.sp_misaligned.append((hex(address), hex(sp), hex(uc.reg_read(UC_ARM_REG_LR))))
        result = self.services[address]()
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def _record_sync(self, uc, address, size, user):
        self.syncs.append((self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1)))

    def memset(self):
        self.uc.mem_write(self.r(UC_ARM_REG_R0), bytes(self.r(UC_ARM_REG_R1)))
        return 0

    def set_path(self):
        obj, path = self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1)
        self.uc.mem_write(obj + 32, struct.pack('<I', path))
        return SUCCESS

    def _path(self, obj):
        addr = struct.unpack('<I', self.uc.mem_read(obj + 32, 4))[0]
        return bytes(self.uc.mem_read(addr, 48)).split(b'\0')[0].decode('ascii')

    def open(self):
        obj, flags = self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1)
        path = self._path(obj)
        if flags == cl.CREATE:
            self.files[path] = b''
        elif path not in self.files:
            return 0x0437FFFF
        fd = self.next_fd
        self.next_fd += 1
        self.open_files[fd] = [path, 0]
        self.uc.mem_write(obj + 8, struct.pack('<i', fd))
        return SUCCESS

    def read(self):
        obj, buf, size, out = (self.r(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        fd = struct.unpack('<i', self.uc.mem_read(obj + 8, 4))[0]
        path, pos = self.open_files[fd]
        chunk = self.files[path][pos:pos + min(size, 4096)]
        self.open_files[fd][1] += len(chunk)
        self.uc.mem_write(buf, chunk)
        self.uc.mem_write(out, struct.pack('<I', len(chunk)))
        return SUCCESS

    def close(self):
        fd = struct.unpack('<i', self.uc.mem_read(self.r(UC_ARM_REG_R0) + 8, 4))[0]
        self.open_files.pop(fd)
        return SUCCESS

    def fd_close(self):
        self.open_files.pop(self.r(UC_ARM_REG_R0), None)
        return 0

    def fd_write(self):
        fd, buf, size, out = (self.r(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        data = bytes(self.uc.mem_read(buf, size))
        path, _ = self.open_files[fd]
        self.files[path] += data
        self.uc.mem_write(out, struct.pack('<I', size))
        return 0

    def alloc(self):
        pool_idx = self.r(UC_ARM_REG_R1)
        assert pool_idx == 0, f'POOL_ALLOC called with invalid pool index r1={pool_idx:#x} (must be 0)'
        if self.pool_fail:
            return 0
        size = (self.r(UC_ARM_REG_R0) + 15) & ~15
        addr = self.alloc_ptr
        self.alloc_ptr += size + 0x100
        self.allocations.append((addr, size))
        return addr

    def free(self):
        self.freed.append(self.r(UC_ARM_REG_R0))
        return 0

    def cache_ci(self):
        self.cache_ops.append((self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1)))
        return 0

    def ipi_lock(self):
        self.ipi_locked = True
        return 0

    def ipi_call(self):
        # Simulate peer core entering peer_park (or ignoring IPI when peer_ack=False)
        fn, ctx = self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1)
        assert (fn & ~1) == self.functions['peer_park']
        if self.peer_ack:
            self.uc.mem_write(ctx, struct.pack('<I', 1))
            self.ipi_stops += 1
        return 0

    def ipi_wait_done(self):
        self.ipi_wait_calls += 1
        return 0

    def ipi_unlock(self):
        self.ipi_locked = False
        return 0

    def tick(self):
        """Execute one IMU tick starting directly at Z fc's patched 0x10219842 hook site!"""
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
        uc.reg_write(UC_ARM_REG_R0, self.imu_ctx_ptr + 0x20)
        uc.reg_write(UC_ARM_REG_R4, self.prof.data['imu_root'])
        uc.reg_write(UC_ARM_REG_R5, 0xCAFEBABE)
        uc.reg_write(UC_ARM_REG_LR, 0xDEADBEEF)
        # Stop when reaching either IMU_SUCCESS (0x1021984C) or FAILURE (0x102197B6)
        # Run from cl.IMU_SITE | 1 until hitting either exit address!
        hit = []
        def stop_hook(u, addr, sz, _):
            if addr in (SENTINEL_SUCCESS, SENTINEL_FAILURE):
                hit.append(addr)
                u.emu_stop()
        h1 = uc.hook_add(UC_HOOK_CODE, stop_hook, begin=SENTINEL_SUCCESS, end=SENTINEL_SUCCESS)
        h2 = uc.hook_add(UC_HOOK_CODE, stop_hook, begin=SENTINEL_FAILURE, end=SENTINEL_FAILURE)
        try:
            uc.emu_start(cl.IMU_SITE | 1, 0, count=25_000_000)
        finally:
            uc.hook_del(h1)
            uc.hook_del(h2)
        assert hit, f'IMU tick did not reach success or failure (PC={uc.reg_read(UC_ARM_REG_PC):#x})'
        return hit[0]

    def sync_dram_to_code(self):
        """Mirror DRAM alias 0xCC400000+0x20000 back to 0x10020000 so Unicorn executes the patched code!"""
        dram = bytes(self.uc.mem_read(0xCC400000 + 0x20000, card.DRAM_END - zfc_181.BASE))
        self.uc.mem_write(zfc_181.BASE, dram)


class TestZfcWonderLantern(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eg = load_eg()
        cls.prof = camera_profile.get()
        cls.resident = card.build_resident(cls.eg)
        cls.fns = {k: int(v, 16) for k, v in cls.resident.report['features']['card_loader']['functions'].items()}

    def test_01_profile_verifies_cleanly(self):
        self.assertEqual(self.prof.verify(self.eg), [])

    def test_02_container_decode_matches_eg(self):
        container = stock_container()
        if not container.is_file():
            self.skipTest('stock container required for decode comparison')
        eg = zfc_181.extract_eg(container.read_bytes())
        self.assertEqual(eg, self.eg)

    def test_03_resident_restore_check(self):
        chk = restore_check.check_resident(self.eg, self.resident.image, self.resident.report)
        self.assertTrue(chk.ok, chk.problems)
        self.assertEqual(chk.ranges, 6)  # IMU loader hook + firmware banner + CJK font tables + reclaimed fonts

    def test_04_all_presets_build_and_restore_check(self):
        combos = [
            ['full'],
            ['full', 'nef-uncompressed'],
            ['full', 'nef-compressed'],
            ['full', 'imu-embedding'],
            ['m900'],
            ['wifi-5ghz'],
            ['mtp-fast'],
            ['video-rot'],
            ['bitrate-slowmo-uncap'],
            ['photo-zebra'],
            ['af-frame-colour'],
            ['focal-length'],
            ['gyro-evr'],
            ['imu-embedding'],
            ['af-tracker'],
            ['focus-lock'],
            ['focus-lock', 'level-type-a'],
            ['aspect-profiles', 'photo-zebra', 'date-stamp'],
            ['nef-uncompressed'],
            ['nef-compressed'],
            ['battery-percent'],
            ['m900', 'wifi-5ghz', 'battery-percent'],
        ]
        for presets in combos:
            with self.subTest(presets=presets):
                patch, report = card.build_card(self.eg, presets, self.resident)
                blob = card.pack(patch)
                checks = restore_check.verify_kit(
                    self.eg, self.resident.image, self.resident.report, blob, self.resident.identity,
                )
                for chk in checks:
                    self.assertTrue(chk.ok, f'{presets}: {chk.problems}')

    def test_05_unicorn_imu_failure_and_success_replay(self):
        cam = ZfcCamera(self.resident.image, self.fns, {})
        # Failure path: accel_read returns 0 -> must jump to 0x102197B6 and preserve r4/r5
        cam.accel = 0
        exit_addr = cam.tick()
        self.assertEqual(exit_addr, SENTINEL_FAILURE)
        self.assertEqual(cam.r(UC_ARM_REG_R4), self.prof.data['imu_root'])
        self.assertEqual(cam.r(UC_ARM_REG_R5), 0xCAFEBABE)
        # Success path: accel_read returns 1 -> must replay `ldr r0, [r4, #4]` and reach 0x1021984C!
        cam.accel = 1
        exit_addr = cam.tick()
        self.assertEqual(exit_addr, SENTINEL_SUCCESS)
        self.assertEqual(cam.r(UC_ARM_REG_R0), cam.imu_ctx_ptr)
        self.assertEqual(cam.r(UC_ARM_REG_R4), self.prof.data['imu_root'])
        self.assertEqual(cam.r(UC_ARM_REG_R5), 0xCAFEBABE)

    def test_06_unicorn_full_card_load_matches_reference_byte_for_byte(self):
        core = ['liveview-dual', 'm900', 'mtp-fast', 'video-rot', 'wifi-5ghz', 'focal-length']
        patch, report = card.build_card(self.eg, core, self.resident)
        blob = card.pack(patch)
        cam = ZfcCamera(self.resident.image, self.fns, {'A:\\ZFC\\WL.PATCH': blob})
        for _ in range(cl.START):
            self.assertEqual(cam.tick(), SENTINEL_SUCCESS)
        log = cam.files.get('A:\\ZFC\\WL.LOG', b'').decode('ascii')
        self.assertIn('WL.PATCH S=01', log, f'Unexpected WL.LOG: {log!r}')
        self.assertIn('V=0205', log)
        self.assertEqual(cam.sp_misaligned, [], f'AAPCS 8-byte SP alignment violated: {cam.sp_misaligned}')
        self.assertEqual(cam.ipi_stops, 1)
        self.assertFalse(cam.ipi_locked)
        # Temporary file buffer + 8-byte IPI handshake block must be freed; only permanent TAIL allocation remains
        self.assertEqual(len(cam.allocations), 3)
        self.assertLessEqual(cam.allocations[2][1], 16)
        self.assertEqual(set(cam.freed), {cam.allocations[0][0], cam.allocations[2][0]})

        # Extract actual tail base from loader CELL high 16 bits
        cell_val = struct.unpack('<I', cam.uc.mem_read(cl.CELL, 4))[0]
        self.assertTrue(cell_val & cl.DONE)
        self.assertEqual((cell_val >> 8) & 0xF, 1)
        tail_base = cell_val & 0xFFFF0000

        # Compare live Unicorn DRAM code + scatter RAM + TAIL byte-for-byte against reference loader!
        ref_mem = restore_check.Memory(self.resident.image, tail_bases=(tail_base,), profile=self.prof)
        _, ref_tail = card.load(blob, self.resident.identity, tail_base, ref_mem.read, ref_mem.write)
        # Mirror the 5 live runtime cells initialized by ZfcCamera / loader itself into ref_mem
        ref_mem.write(self.prof.data['imu_root'] + 4, struct.pack('<I', cam.imu_ctx_ptr))
        ref_mem.write(cl.UI_SERVICE_PHASE, bytes([1]))
        ref_mem.write(cl.CELL, struct.pack('<I', cell_val))
        ref_mem.write(cl.CPU_COUNT, struct.pack('<I', 2))
        ref_mem.write(self.prof.data['ms_clock'], struct.pack('<I', 12345))

        uc_code = bytes(cam.uc.mem_read(0xCC400000 + 0x20000, card.DRAM_END - zfc_181.BASE))
        uc_ram = bytes(cam.uc.mem_read(zfc_181.SCATTER[1], zfc_181.SCATTER[2]))
        uc_tail = bytes(cam.uc.mem_read(tail_base, len(ref_tail)))
        self.assertEqual(uc_code, bytes(ref_mem.code), 'Unicorn DRAM code differs from reference loader!')
        self.assertEqual(uc_ram, bytes(ref_mem.ram), 'Unicorn scatter RAM differs from reference loader!')

        # Account for ready_banner's on_load() writing ARMED (1) + ms_clock (12345) into its 64-byte state block
        rb_state_off = int(report['features']['ready_banner']['state'], 16) - card.LINK_BASE
        rb_state_live = uc_tail[rb_state_off:rb_state_off + 8]
        self.assertEqual(struct.unpack('<2I', rb_state_live), (1, 12345), 'ready_banner on_load did not arm state!')
        ref_tail_expected = bytearray(ref_tail)
        ref_tail_expected[rb_state_off:rb_state_off + 8] = rb_state_live
        self.assertEqual(uc_tail, bytes(ref_tail_expected), 'Unicorn relocated TAIL differs from reference loader!')

        # Now mirror patched DRAM into code space and EXECUTE patched Z fc hooks in Unicorn!
        cam.sync_dram_to_code()

        # 6a. Execute patched m900 hook (0x100F2D50): key 0x10C1 -> returns 1 and writes 1 to [r1]
        out_ptr = STACK - 0x100
        cam.uc.mem_write(out_ptr, struct.pack('<I', 0))
        cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
        cam.uc.reg_write(UC_ARM_REG_R0, 0x10C1)
        cam.uc.reg_write(UC_ARM_REG_R1, out_ptr)
        cam.uc.reg_write(UC_ARM_REG_LR, 0xE0001001)
        cam.uc.emu_start(0x100F2D51, 0xE0001000, count=200)
        self.assertEqual(cam.r(UC_ARM_REG_R0), 1)
        self.assertEqual(struct.unpack('<I', cam.uc.mem_read(out_ptr, 4))[0], 1)

        # 6b. Execute patched m900 hook with OTHER key (0x1234): must fall through to 0x100F2D58!
        cam.uc.mem_write(out_ptr, struct.pack('<I', 0x5555))
        cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
        cam.uc.reg_write(UC_ARM_REG_R0, 0x1234)
        cam.uc.reg_write(UC_ARM_REG_R1, out_ptr)
        cam.uc.reg_write(UC_ARM_REG_LR, 0xE0001001)
        cam.uc.emu_start(0x100F2D51, 0x100F2D58, count=200)
        self.assertEqual(cam.r(UC_ARM_REG_PC), 0x100F2D58)
        self.assertEqual(struct.unpack('<I', cam.uc.mem_read(out_ptr, 4))[0], 0)

        # 6c. Execute patched firmware_banner (0x104D0262): "01.81" + slot 1 -> "01.81+WL2.5" passed to resume!
        ver_str = STACK - 0x200
        slot_ctr = STACK - 0x180
        cam.uc.mem_write(ver_str, b'01.81\0')
        cam.uc.mem_write(slot_ctr, struct.pack('<H', 1))
        cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
        cam.uc.reg_write(UC_ARM_REG_R0, ver_str)
        cam.uc.reg_write(UC_ARM_REG_R1, 0xC1234567)  # non-null widget
        cam.uc.reg_write(UC_ARM_REG_R2, slot_ctr)
        cam.uc.reg_write(UC_ARM_REG_LR, 0xE0001001)
        cam.uc.emu_start(0x104D0263, 0x104D026C, count=500)
        self.assertEqual(cam.r(UC_ARM_REG_PC), 0x104D026C)
        shown = bytes(cam.uc.mem_read(cam.r(UC_ARM_REG_R7), 16)).split(b'\0')[0]
        self.assertEqual(shown, b'01.81+WL2.5')

        # 6d. Verify relocated RAM table in live Unicorn memory: Wi-Fi!
        wifi_ptr = struct.unpack('<I', cam.uc.mem_read(0x101F3184, 4))[0]
        self.assertGreaterEqual(wifi_ptr, tail_base)
        # Slot 0 is reserved (zeros); valid profiles 1..10 & 14..25 have ('US\0\0', -1)
        self.assertEqual(bytes(cam.uc.mem_read(wifi_ptr, 4)), b'\x00\x00\x00\x00')
        self.assertEqual(bytes(cam.uc.mem_read(wifi_ptr + 12, 4)), b'US\x00\x00')
        self.assertEqual(struct.unpack('<i', cam.uc.mem_read(wifi_ptr + 16, 4))[0], -1)

        # 6f. Execute patched focal-length hook (0x10329B2A) WITH REAL stock Z fc widget_gate (0x10325168)!
        ex = self.prof.exports
        table_addr = ex['lv.widget_table']
        desc_addr = struct.unpack('<I', cam.uc.mem_read(table_addr + 0x3B * 4, 4))[0]
        # Set up a valid RAM descriptor entry array at 0xC1F00000 with count=1 and show byte=0 (non-PZ lens)
        entries_addr = 0xC1F00000
        cam.uc.mem_write(entries_addr, bytes(64))
        cam.uc.mem_write(desc_addr + 0x2C, bytes([1]))
        cam.uc.mem_write(desc_addr + 0x30, struct.pack('<I', entries_addr))
        cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
        cam.uc.emu_start(0x10329B2B, 0x10329B34, count=500)
        self.assertEqual(cam.r(UC_ARM_REG_PC), 0x10329B34)
        self.assertEqual(cam.uc.mem_read(entries_addr + 1, 1)[0], 1)
        # With count=0 (widget disabled on screen), REAL widget_gate returns 0 -> branches to 0x10329B7A
        cam.uc.mem_write(desc_addr + 0x2C, bytes([0]))
        cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
        cam.uc.emu_start(0x10329B2B, 0x10329B7A, count=500)
        self.assertEqual(cam.r(UC_ARM_REG_PC), 0x10329B7A)

        # 6g. Execute patched video-rot hooks (configure + matrix_copy) in Unicorn!
        orient_fn = ex['video.orientation'] & ~1
        memcpy_arm = ex['libc.memcpy_arm']
        def fake_orient(u, a, s, _):
            u.reg_write(UC_ARM_REG_R0, 1)  # pose 1 -> 90 deg (ROT90_MATRIX)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        def fake_memcpy(u, a, s, _):
            dst, src, n = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)
            u.mem_write(dst, bytes(u.mem_read(src, n)))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        cfg_resume = ex['video.mux_configure'].address + len(ex['video.mux_configure'].stock)
        def fake_cfg_body(u, a, s, _):
            # Pretend stock body succeeded (return 0)
            u.reg_write(UC_ARM_REG_R0, 0)
            # Pop {r4-r8, lr} from `body:` stack frame
            sp = u.reg_read(UC_ARM_REG_SP)
            lr_val = struct.unpack('<I', u.mem_read(sp + 20, 4))[0]
            u.reg_write(UC_ARM_REG_SP, sp + 24)
            u.reg_write(UC_ARM_REG_PC, lr_val)
        h_or = cam.uc.hook_add(UC_HOOK_CODE, fake_orient, begin=orient_fn, end=orient_fn)
        h_mc = cam.uc.hook_add(UC_HOOK_CODE, fake_memcpy, begin=memcpy_arm, end=memcpy_arm)
        h_cb = cam.uc.hook_add(UC_HOOK_CODE, fake_cfg_body, begin=cfg_resume, end=cfg_resume)
        try:
            ctx = STACK - 0x400
            arg1 = STACK - 0x500
            cam.uc.mem_write(ctx, bytes(0x200))
            cam.uc.mem_write(arg1, struct.pack('<I', 0x11223344))
            cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
            cam.uc.reg_write(UC_ARM_REG_R0, ctx)
            cam.uc.reg_write(UC_ARM_REG_R1, arg1)
            cam.uc.reg_write(UC_ARM_REG_LR, 0xE0001001)
            cam.uc.emu_start(ex['video.mux_configure'].address | 1, 0xE0001000, count=500)
            self.assertEqual(cam.r(UC_ARM_REG_R0), 0)
            from zfc_extensions.features.video import rotation as vrot
            self.assertEqual(bytes(cam.uc.mem_read(ctx + vrot.VIDEO_MATRIX_OFFSET, 36)), vrot.ROT90_MATRIX)
            # Now run matrix_copy hook with r4 = ctx and verify matrix copied to [sp + 0x2c]
            copy_resume = ex['video.matrix_copy'].address + len(ex['video.matrix_copy'].stock)
            cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x100)
            cam.uc.reg_write(UC_ARM_REG_R4, ctx)
            cam.uc.reg_write(UC_ARM_REG_R2, 36)
            cam.uc.emu_start(ex['video.matrix_copy'].address | 1, copy_resume, count=500)
            self.assertEqual(bytes(cam.uc.mem_read(STACK - 0x100 + 0x2C, 36)), vrot.ROT90_MATRIX)
        finally:
            cam.uc.hook_del(h_or)
            cam.uc.hook_del(h_mc)
            cam.uc.hook_del(h_cb)

        # 6h. Execute patched mtp-fast hook (0x1059C608) in Unicorn!
        h2f = ex['mtp.handle_to_file'] & ~1
        acq = ex['mtp.record_acquire'] & ~1
        rel = ex['mtp.record_release'] & ~1
        builder_resume = ex['mtp.prop_list_object'].address + len(ex['mtp.prop_list_object'].stock)
        mtp_events = []
        def fake_h2f(u, a, s, _):
            mtp_events.append(('h2f', u.reg_read(UC_ARM_REG_R0)))
            u.reg_write(UC_ARM_REG_R0, 0xCAFE0001)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        def fake_acq(u, a, s, _):
            mtp_events.append(('acq', u.reg_read(UC_ARM_REG_R0)))
            u.reg_write(UC_ARM_REG_R0, 0xBEEF0002)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        def fake_rel(u, a, s, _):
            mtp_events.append(('rel', u.reg_read(UC_ARM_REG_R0)))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        def fake_builder_resume(u, a, s, _):
            # Displaced prologue pushed {r4-r8, sb, sl, fp, ip, lr} = 10 regs (40 bytes)
            mtp_events.append(('body', u.reg_read(UC_ARM_REG_R0)))
            sp = u.reg_read(UC_ARM_REG_SP)
            lr_val = struct.unpack('<I', u.mem_read(sp + 36, 4))[0]
            u.reg_write(UC_ARM_REG_SP, sp + 40)
            u.reg_write(UC_ARM_REG_R0, 0x42)
            u.reg_write(UC_ARM_REG_PC, lr_val)
        hs = [
            cam.uc.hook_add(UC_HOOK_CODE, fake_h2f, begin=h2f, end=h2f),
            cam.uc.hook_add(UC_HOOK_CODE, fake_acq, begin=acq, end=acq),
            cam.uc.hook_add(UC_HOOK_CODE, fake_rel, begin=rel, end=rel),
            cam.uc.hook_add(UC_HOOK_CODE, fake_builder_resume, begin=builder_resume, end=builder_resume),
        ]
        try:
            cam.uc.mem_write(ex['mtp.count_only'], struct.pack('<I', 0))
            cam.uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
            cam.uc.reg_write(UC_ARM_REG_R0, (3 << 27) | 0x123)  # file handle
            cam.uc.reg_write(UC_ARM_REG_R1, 1)
            cam.uc.reg_write(UC_ARM_REG_R2, 2)
            cam.uc.reg_write(UC_ARM_REG_LR, 0xE0001001)
            cam.uc.emu_start(ex['mtp.prop_list_object'].address | 1, 0xE0001000, count=500)
            self.assertEqual(cam.r(UC_ARM_REG_R0), 0x42)
            self.assertEqual(mtp_events, [
                ('h2f', (3 << 27) | 0x123), ('acq', 0xCAFE0001),
                ('body', (3 << 27) | 0x123), ('rel', 0xBEEF0002),
            ])
        finally:
            for h in hs:
                cam.uc.hook_del(h)

    def test_07_unicorn_fat32_fallback_and_safe_mode_and_corrupt_rejection(self):
        patch, _ = card.build_card(self.eg, ['m900', 'wifi-5ghz'], self.resident)
        blob = card.pack(patch)

        # 7a. FAT32 8.3 fallback A:\ZFC\WL~1.PAT
        cam_fat = ZfcCamera(self.resident.image, self.fns, {'A:\\ZFC\\WL~1.PAT': blob})
        for _ in range(cl.START):
            cam_fat.tick()
        self.assertIn('WL.PATCH S=01', cam_fat.files['A:\\ZFC\\WL.LOG'].decode('ascii'))

        # 7b. Safe-mode skip sentinel A:\ZFC\WL.SKIP -> S=0F, zero writes!
        orig_dram = self.resident.image[:card.DRAM_END - zfc_181.BASE]
        cam_skip = ZfcCamera(self.resident.image, self.fns, {'A:\\ZFC\\WL.SKIP': b'', 'A:\\ZFC\\WL.PATCH': blob})
        for _ in range(cl.START):
            cam_skip.tick()
        self.assertIn('WL.PATCH S=0F', cam_skip.files['A:\\ZFC\\WL.LOG'].decode('ascii'))
        self.assertEqual(bytes(cam_skip.uc.mem_read(0xCC400000 + 0x20000, len(orig_dram))), orig_dram)

        # 7c. Corrupted patch CRC -> S=07, zero writes, temp buffer freed!
        bad = bytearray(blob)
        bad[-1] ^= 0xFF
        cam_bad = ZfcCamera(self.resident.image, self.fns, {'A:\\ZFC\\WL.PATCH': bytes(bad)})
        for _ in range(cl.START):
            cam_bad.tick()
        self.assertIn('WL.PATCH S=07', cam_bad.files['A:\\ZFC\\WL.LOG'].decode('ascii'))
        self.assertEqual(bytes(cam_bad.uc.mem_read(0xCC400000 + 0x20000, len(orig_dram))), orig_dram)
        self.assertEqual(len(cam_bad.allocations), len(cam_bad.freed))

        # 7d. Wrong resident_id -> S=05, zero writes!
        wrong = bytearray(blob)
        struct.pack_into('<I', wrong, 8, 0x12345678)
        cam_id = ZfcCamera(self.resident.image, self.fns, {'A:\\ZFC\\WL.PATCH': bytes(wrong)})
        for _ in range(cl.START):
            cam_id.tick()
        self.assertIn('WL.PATCH S=05', cam_id.files['A:\\ZFC\\WL.LOG'].decode('ascii'))
        self.assertEqual(bytes(cam_id.uc.mem_read(0xCC400000 + 0x20000, len(orig_dram))), orig_dram)

    def test_08_unicorn_peer_timeout_releases_ipi_and_writes_log(self):
        """If peer core fails to acknowledge IPI, wait_peer must time out, release IPI lock,
        skip hanging IPI_WAIT_DONE, free patch/file buffers, keep only the 8-byte handshake
        cell live so a late peer wakeup cannot corrupt core 0's stack, write WL.LOG S=0B,
        and leave DRAM/RAM untouched."""
        patch, _ = card.build_card(self.eg, ['m900', 'wifi-5ghz'], self.resident)
        blob = card.pack(patch)
        orig_dram = self.resident.image[:card.DRAM_END - zfc_181.BASE]
        cam = ZfcCamera(self.resident.image, self.fns, {'A:\\ZFC\\WL.PATCH': blob}, peer_ack=False)
        for _ in range(cl.START):
            self.assertEqual(cam.tick(), SENTINEL_SUCCESS)
        log = cam.files.get('A:\\ZFC\\WL.LOG', b'').decode('ascii')
        self.assertIn('WL.PATCH S=0B', log, f'Expected S=0B timeout log, got: {log!r}')
        self.assertFalse(cam.ipi_locked, 'IPI lock was NOT released on wait_peer timeout!')
        self.assertEqual(cam.ipi_wait_calls, 0, 'Must not block on IPI_WAIT_DONE when peer never entered!')
        self.assertEqual(cam.sp_misaligned, [], f'AAPCS SP misaligned: {cam.sp_misaligned}')
        self.assertEqual(bytes(cam.uc.mem_read(0xCC400000 + 0x20000, len(orig_dram))), orig_dram)
        # Patch & file buffers freed; only the 8-byte peer_park handshake cell remains live
        # to protect core 0's stack against a late peer core wakeup.
        live = [(p, sz) for p, sz in cam.allocations if p not in cam.freed]
        self.assertEqual(len(live), 1, f'Unexpected unfreed buffers: {live}')
        self.assertLessEqual(live[0][1], 16)
        hs_ptr = live[0][0]
        # Verify release flag [hs_ptr + 4] == 1 and late peer_park(hs_ptr) exits immediately!
        self.assertEqual(struct.unpack('<II', cam.uc.mem_read(hs_ptr, 8)), (0, 1))
        cam.uc.reg_write(UC_ARM_REG_R0, hs_ptr)
        cam.uc.reg_write(UC_ARM_REG_LR, 0xE0001001)
        cam.uc.emu_start(self.fns['peer_park'] | 1, 0xE0001000, count=200)
        self.assertEqual(cam.r(UC_ARM_REG_PC), 0xE0001000)
        self.assertEqual(struct.unpack('<II', cam.uc.mem_read(hs_ptr, 8)), (0, 1))


if __name__ == '__main__':
    unittest.main(verbosity=2)
