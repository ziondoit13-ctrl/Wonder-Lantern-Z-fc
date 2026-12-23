"""Comprehensive build matrix, conflict validation, and Unicorn ARM CPU emulation tests
for all Wonder Lantern Z fc C 1.81 presets (including M4 C-payload modules)."""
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
from zfc_extensions.features.gyro import payload as gyro_evr_payload
from zfc_extensions.features.gyro import imu_embedding_payload
from zfc_extensions.features.modules import evr_hook, imu_hook
from zfc_extensions.features.photo import af_tracker_payload, film_grain_payload, focus_lock_payload
from zfc_extensions.platform import profile as camera_profile, zfc_181

from stock_fixture import load_eg

# Shared Z fc C 1.81 native addresses (Capstone-verified)
POOL_ALLOC = 0x1020DA74
POOL_FREE = 0x1020DA86
MEMCPY_ARM = 0x101989BC
BZERO = 0x1019890C
MEMSET = 0x10198924
RANGE_SERVICE = 0x10035AAC
BUS_OPEN = 0x101DCF30
BUS_CLOSE = 0x101DCF72
BUS_XFER = 0x101DCFAC
TIME_US = 0x101D6708
FS_OPEN_3 = 0x102C63D4
FS_CLOSE = 0x102C63FE
FS_READ = 0x102C644A
FS_WRITE = 0x102C647A
FS_SEEK = 0x102C64D6
FS_OPEN_2 = 0x102C650C
FS_REMOVE = 0x102C655A
GZ_INIT = 0x103370AE
GZ_OPEN = 0x103370B2
GZ_READ = 0x10337224
GZ_CLOSE = 0x1033713E
GET_PROPERTY = 0x1045D964  # Thumb at 0x1045D965

IMU_ROOT = 0xC1807DDC
POOL = 0xD0000000
STACK = 0xE0010000
RET_SENTINEL = 0xE0001000


class ModuleHarness:
    """Minimal Unicorn ARM Cortex-A7 harness for testing Z fc PIC C payloads in isolation."""

    def __init__(self, *, imu_chip_type=1, whoami=0x42, imu_hooked=True, evr_hooked=True):
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        # Map EG code space (small window around 0x10020000..0x10600000), RAM 0xC1800000..0xC2A80000,
        # pool 0xD0000000..0xD0800000, stack 0xE0000000..0xE0010000, LCD 0x20140000..0x20200000.
        uc.mem_map(0x10020000, 0x00600000)
        uc.mem_map(0xC1800000, 0x01280000)
        uc.mem_map(POOL, 0x00800000)
        uc.mem_map(0xE0000000, 0x00020000)
        uc.mem_map(0x20140000, 0x00100000)

        # Stock vs hooked ROM words checked by gyro_evr.c / imu_embedding.c arm()
        uc.mem_write(0x10219840, struct.pack('<I', 0xF8DF3020 if imu_hooked else 0xF7FF3020))
        uc.mem_write(0x100B93EC, struct.pack('<I', 0xF000F8DF if evr_hooked else 0xF2406B61))
        uc.mem_write(0x100B936C, struct.pack('<I', 0xF000F8DF if evr_hooked else 0x46686829))

        # Z fc ICM-42605 vs Accel-only hardware polarity: IMU_ROOT[0] == 1 -> ICM-42605!
        self.imu_bus_handle = 0xC1901234
        self.imu_ctx_ptr = 0xC1902000
        uc.mem_write(IMU_ROOT, struct.pack('<I', imu_chip_type))
        uc.mem_write(IMU_ROOT + 4, struct.pack('<I', self.imu_ctx_ptr))
        # [IMU_ROOT + 0x2C] holds the stock I2C bus handle (`bus()` reads *(u32*)(IMU_ROOT + 0x2C))
        uc.mem_write(IMU_ROOT + 0x2C, struct.pack('<I', self.imu_bus_handle))
        uc.mem_write(0xC18EBB60, struct.pack('<I', 5000))  # ms_clock

        self.whoami = whoami
        self.bus_opens = 0
        self.bus_xfers = []
        self.alloc_ptr = POOL + 0x10000
        self.allocs = []
        self.time_val = 100000
        self.files = {}
        self.open_fds = {}
        self.next_fd = 5
        self.prop_val = 0
        self.run_handler = 0
        self.says = []

        self.services = {
            POOL_ALLOC: self._alloc,
            POOL_FREE: lambda: 0,
            MEMCPY_ARM: self._memcpy,
            BZERO: self._bzero,
            MEMSET: self._memset,
            RANGE_SERVICE: lambda: 1,
            BUS_OPEN: self._bus_open,
            BUS_CLOSE: lambda: 0,
            BUS_XFER: self._bus_xfer,
            TIME_US: self._time_us,
            FS_OPEN_3: self._fs_open3,
            FS_OPEN_2: self._fs_open2,
            FS_CLOSE: self._fs_close,
            FS_READ: self._fs_read,
            FS_WRITE: self._fs_write,
            FS_SEEK: lambda: 0,
            FS_REMOVE: lambda: 0,
            GZ_INIT: lambda: 0,
            GZ_OPEN: lambda: -1,
            GZ_READ: lambda: -1,
            GZ_CLOSE: lambda: 0,
            GET_PROPERTY: lambda: self.prop_val,
        }
        # Also provide fake module API callback addresses at 0xE0002000..
        self.api_get_prop = 0xE0002000
        self.api_say = 0xE0002010
        self.api_set_run = 0xE0002020
        self.services[self.api_get_prop] = lambda: self.prop_val
        self.services[self.api_say] = self._api_say
        self.services[self.api_set_run] = self._api_set_run

        for addr in self.services:
            uc.hook_add(UC_HOOK_CODE, self._dispatch, begin=addr, end=addr)

    def r(self, reg):
        return self.uc.reg_read(reg)

    def _dispatch(self, uc, address, size, user):
        res = self.services[address]()
        uc.reg_write(UC_ARM_REG_R0, res & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def _alloc(self):
        sz = (self.r(UC_ARM_REG_R0) + 15) & ~15
        addr = self.alloc_ptr
        self.alloc_ptr += sz + 0x100
        self.allocs.append((addr, sz))
        return addr

    def _memcpy(self):
        dst, src, n = self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1), self.r(UC_ARM_REG_R2)
        self.uc.mem_write(dst, bytes(self.uc.mem_read(src, n)))
        return dst

    def _bzero(self):
        dst, n = self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1)
        self.uc.mem_write(dst, bytes(n))
        return 0

    def _memset(self):
        dst, n = self.r(UC_ARM_REG_R0), self.r(UC_ARM_REG_R1)
        self.uc.mem_write(dst, bytes(n))
        return 0

    def _bus_open(self):
        self.bus_opens += 1
        return 0

    def _bus_xfer(self):
        # BUS_XFER(bus, struct xfer *x): { u8 op, pad; u16 addr; u32 tx, rx, tx_len, rx_len; }
        x_ptr = self.r(UC_ARM_REG_R1)
        op, pad, addr, tx_buf, rx_buf, tx_len, rx_len = struct.unpack('<BBH4I', self.uc.mem_read(x_ptr, 20))
        tx = bytes(self.uc.mem_read(tx_buf, tx_len)) if tx_len else b''
        self.bus_xfers.append((addr, tx, rx_len))
        if rx_len > 0 and tx:
            reg = tx[0] & 0x7F
            if reg == 0x75:  # WHO_AM_I
                self.uc.mem_write(rx_buf, bytes([self.whoami]) + bytes(rx_len - 1))
            else:
                self.uc.mem_write(rx_buf, bytes(rx_len))
        return 0

    def _time_us(self):
        self.time_val += 1000
        return self.time_val

    def _read_cstr(self, addr):
        return bytes(self.uc.mem_read(addr, 64)).split(b'\0')[0].decode('ascii', 'replace')

    def _fs_open3(self):
        path = self._read_cstr(self.r(UC_ARM_REG_R0))
        flags = self.r(UC_ARM_REG_R1)
        if flags & 0x300:  # create/truncate write
            self.files[path] = b''
            fd = self.next_fd
            self.next_fd += 1
            self.open_fds[fd] = [path, 0]
            return fd
        if path not in self.files:
            return -1
        fd = self.next_fd
        self.next_fd += 1
        self.open_fds[fd] = [path, 0]
        return fd

    def _fs_open2(self):
        return self._fs_open3()

    def _fs_close(self):
        self.open_fds.pop(self.r(UC_ARM_REG_R0), None)
        return 0

    def _fs_read(self):
        fd, buf, sz, out = (self.r(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if fd not in self.open_fds:
            return -1
        path, pos = self.open_fds[fd]
        chunk = self.files[path][pos:pos + sz]
        self.open_fds[fd][1] += len(chunk)
        self.uc.mem_write(buf, chunk)
        if out:
            self.uc.mem_write(out, struct.pack('<I', len(chunk)))
        return 0

    def _fs_write(self):
        fd, buf, sz, out = (self.r(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if fd not in self.open_fds:
            return -1
        path, _ = self.open_fds[fd]
        self.files[path] += bytes(self.uc.mem_read(buf, sz))
        if out:
            self.uc.mem_write(out, struct.pack('<I', sz))
        return 0

    def _api_say(self):
        self.says.append(self._read_cstr(self.r(UC_ARM_REG_R0)))
        return 1

    def _api_set_run(self):
        self.run_handler = self.r(UC_ARM_REG_R0)
        return 1

    def build_api(self, addr):
        # struct z30_module_api: version=2, size=20, get_property, say, set_run_handler
        self.uc.mem_write(addr, struct.pack(
            '<5I', 2, 20, self.api_get_prop | 1, self.api_say | 1, self.api_set_run | 1
        ))
        return addr

    def call(self, fn_addr, r0=0, r1=0, r2=0, r3=0, count=500_000):
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, STACK - 0x40)
        uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R3, r3 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_LR, RET_SENTINEL | 1)
        uc.emu_start(fn_addr | 1, RET_SENTINEL, count=count)
        assert uc.reg_read(UC_ARM_REG_PC) == RET_SENTINEL, f'Did not return cleanly (PC={uc.reg_read(UC_ARM_REG_PC):#x})'
        return uc.reg_read(UC_ARM_REG_R0)


class TestStandaloneModules(unittest.TestCase):
    def test_01_preset_resolution_and_conflicts(self):
        # Full contains all 24 features
        _, full_feats = build_mod.resolve_presets(['full'])
        self.assertEqual(len(full_feats), 24)
        self.assertIn('custom-disp', full_feats)
        self.assertNotIn('liveview-dual', full_feats)
        self.assertNotIn('level-type-a', full_feats)
        self.assertIn('gyro-evr', full_feats)
        self.assertIn('nef-menu', full_feats)
        self.assertNotIn('imu-embedding', full_feats)

        # full + imu-embedding automatically replaces gyro-evr
        _, feats = build_mod.resolve_presets(['full', 'imu-embedding'])
        self.assertIn('imu-embedding', feats)
        self.assertNotIn('gyro-evr', feats)
        self.assertEqual(len(feats), 24)

        # full + nef-uncompressed / nef-compressed automatically replaces nef-menu
        for fixed in ('nef-uncompressed', 'nef-compressed'):
            _, feats = build_mod.resolve_presets(['full', fixed])
            self.assertIn(fixed, feats)
            self.assertNotIn('nef-menu', feats)
            self.assertEqual(len(feats), 24)

        # Mutually exclusive / missing dependency rejections
        for bad in (
            ['gyro-evr', 'imu-embedding'],
            ['custom-disp', 'liveview-dual'],
            ['custom-disp', 'level-type-a', 'focus-lock'],
            ['level-type-a'],
            ['nef-uncompressed', 'nef-compressed'],
            ['nef-menu', 'nef-uncompressed'],
            ['focus-lock', 'battery-percent'],
            [],
            ['nonexistent-preset'],
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    build_mod.resolve_presets(bad)

    def test_05_unicorn_gyro_evr_icm42605_polarity_guard(self):
        """Verify gyro_evr.c safely refuses accel-only Z fc (IMU_ROOT[0]==0) and arms on ICM-42605 (IMU_ROOT[0]==1)."""
        code = bytes(gyro_evr_payload.CODE)
        base = POOL + 0x1000
        ctx_addr = base + ((len(code) + 7) & ~7)
        api_addr = ctx_addr + 0x40

        # Case A: Accel-only unit (IMU_ROOT[0] == 0) -> MUST NOT touch I2C bus or install hooks!
        h0 = ModuleHarness(imu_chip_type=0, whoami=0x42)
        h0.uc.mem_write(base, code)
        h0.build_api(api_addr)
        self.assertEqual(h0.call(base, api_addr, ctx_addr), 1)
        self.assertNotEqual(h0.run_handler, 0)
        h0.call(h0.run_handler & ~1, api_addr, ctx_addr)
        self.assertEqual(h0.bus_opens, 0, 'Accel-only Z fc must never open gyro I2C bus!')
        self.assertEqual(h0.bus_xfers, [], 'Accel-only Z fc must perform zero I2C transfers!')
        self.assertEqual(struct.unpack('<I', h0.uc.mem_read(imu_hook.IMU_CELL, 4))[0], 0)
        self.assertEqual(struct.unpack('<I', h0.uc.mem_read(evr_hook.HOOK_CELL, 4))[0], 0)

        # Case B: ICM-42605 unit (IMU_ROOT[0] == 1, WHOAMI == 0x42) -> probes WHOAMI & installs IMU + EVR hooks!
        h1 = ModuleHarness(imu_chip_type=1, whoami=0x42)
        h1.uc.mem_write(base, code)
        h1.build_api(api_addr)
        self.assertEqual(h1.call(base, api_addr, ctx_addr), 1)
        h1.call(h1.run_handler & ~1, api_addr, ctx_addr)
        self.assertGreater(h1.bus_opens, 0)
        self.assertGreater(len(h1.bus_xfers), 0)
        self.assertNotEqual(struct.unpack('<I', h1.uc.mem_read(imu_hook.IMU_CELL, 4))[0], 0)
        self.assertNotEqual(struct.unpack('<I', h1.uc.mem_read(evr_hook.HOOK_CELL, 4))[0], 0)

    def test_06_unicorn_imu_embedding_icm42605_polarity_guard(self):
        """Verify imu_embedding.c safely refuses accel-only Z fc (IMU_ROOT[0]==0) and arms on ICM-42605 (IMU_ROOT[0]==1)."""
        code = bytes(imu_embedding_payload.CODE)
        base = POOL + 0x1000
        ctx_addr = base + ((len(code) + 7) & ~7)
        api_addr = ctx_addr + 0x40

        # Case A: Accel-only unit (IMU_ROOT[0] == 0)
        h0 = ModuleHarness(imu_chip_type=0, whoami=0x42)
        h0.uc.mem_write(base, code)
        h0.build_api(api_addr)
        self.assertEqual(h0.call(base, api_addr, ctx_addr), 1)
        res0 = h0.call(h0.run_handler & ~1, api_addr, ctx_addr)
        self.assertEqual(res0, 0)
        self.assertEqual(h0.bus_opens, 0)
        self.assertEqual(struct.unpack('<I', h0.uc.mem_read(imu_hook.IMU_CELL, 4))[0], 0)

        # Case B: ICM-42605 unit (IMU_ROOT[0] == 1, WHOAMI == 0x42)
        h1 = ModuleHarness(imu_chip_type=1, whoami=0x42)
        h1.uc.mem_write(base, code)
        h1.build_api(api_addr)
        self.assertEqual(h1.call(base, api_addr, ctx_addr), 1)
        res1 = h1.call(h1.run_handler & ~1, api_addr, ctx_addr)
        self.assertEqual(res1, 1)
        self.assertGreater(h1.bus_opens, 0)
        self.assertNotEqual(struct.unpack('<I', h1.uc.mem_read(imu_hook.IMU_CELL, 4))[0], 0)

    def test_07_unicorn_focus_lock_clamping_and_distance_text(self):
        """Verify focus_lock.c fl_state, fl_menu, fl_text, and fl_drive near/far clamping + 0x3FFF pass-through."""
        code = bytes(focus_lock_payload.CODE)
        base = POOL + 0x1000
        h = ModuleHarness()
        h.uc.mem_write(base, code)

        DIST, SERIAL, POS, SCALE, FOCAL = 0xC2502A70, 0xC2502B90, 0xC237FC88, 0xC237CF14, 0xC2016FF4
        # Attach fake Nikkor Z lens SN 20123456, 50.0mm
        h.uc.mem_write(SERIAL, struct.pack('<I', 20123456))
        h.uc.mem_write(FOCAL, struct.pack('<H', 500))  # 50.0mm (0.1mm units)

        # Defaults to ON (1) when WL-FOCUS.CFG is absent; verify toggle OFF (0) and back ON (1)
        self.assertEqual(h.call(base + 12), 1)  # fl_state() == 1 (default ON)
        self.assertEqual(h.call(base + 8, 0), 1)  # fl_menu(0): OFF
        self.assertEqual(h.call(base + 12), 0)
        self.assertEqual(h.call(base + 8, 1), 1)  # fl_menu(1): ON
        self.assertEqual(h.call(base + 12), 1)

        # Set near limit at 1.00 m (dist code = 20480 = 0x5000 -> 0.01 * 10^2 = 1.00 m), pos = +200, scale = 30
        h.uc.mem_write(DIST, struct.pack('<H', 20480))
        h.uc.mem_write(POS, struct.pack('<h', 200))
        h.uc.mem_write(SCALE, bytes([30]))
        self.assertEqual(h.call(base + 8, 2), 1)  # fl_menu(2): near = now

        # Set far limit at 10.0 m (dist code = 30720 = 0x7800 -> 0.01 * 10^3 = 10.0 m), pos = 0, scale = 80
        h.uc.mem_write(DIST, struct.pack('<H', 30720))
        h.uc.mem_write(POS, struct.pack('<h', 0))
        h.uc.mem_write(SCALE, bytes([80]))
        self.assertEqual(h.call(base + 8, 3), 1)  # fl_menu(3): far = now

        # Verify fl_text(2), fl_text(3), fl_text(6)
        near_txt = h._read_cstr(h.call(base + 16, 2))
        far_txt = h._read_cstr(h.call(base + 16, 3))
        lens_txt = h._read_cstr(h.call(base + 16, 6))
        self.assertEqual(near_txt, '1.00m')
        self.assertEqual(far_txt, '10.0m')
        self.assertEqual(lens_txt, 'SN 20123456 50mm')

        # Teach two distance/position points via fl_drive so interpolation knows the curve,
        # then test clamping of an out-of-range near target (+400 > near +200)!
        params = STACK - 0x200
        # Point 1: dist=20480, pos=200
        h.uc.mem_write(DIST, struct.pack('<H', 20480))
        h.uc.mem_write(POS, struct.pack('<h', 200))
        h.uc.mem_write(params, struct.pack('<iH', 100, 0x0100))
        h.call(base + 0, params, 0x48)
        # Point 2: dist=30720, pos=0
        h.uc.mem_write(DIST, struct.pack('<H', 30720))
        h.uc.mem_write(POS, struct.pack('<h', 0))
        h.uc.mem_write(params, struct.pack('<iH', 100, 0x0100))
        h.call(base + 0, params, 0x48)

        # Now request target +400 (way closer than near limit +200!) -> MUST be clamped <= 200!
        h.uc.mem_write(params, struct.pack('<iH', 400, 0x0100))
        h.call(base + 0, params, 0x48)
        clamped_near = struct.unpack('<i', h.uc.mem_read(params, 4))[0]
        self.assertLessEqual(clamped_near, 200)
        self.assertGreater(clamped_near, 0)

        # Request target -100 (way past far limit 0!) -> MUST be clamped >= 0!
        h.uc.mem_write(params, struct.pack('<iH', -100, 0x0100))
        h.call(base + 0, params, 0x48)
        clamped_far = struct.unpack('<i', h.uc.mem_read(params, 4))[0]
        self.assertGreaterEqual(clamped_far, 0)
        self.assertLess(clamped_far, 200)

        # Infinity-move speed 0x3FFF must NEVER be clamped!
        h.uc.mem_write(params, struct.pack('<iH', -128, 0x3FFF))
        h.call(base + 0, params, 0x48)
        self.assertEqual(struct.unpack('<i', h.uc.mem_read(params, 4))[0], -128)

    def test_08_unicorn_af_tracker_init_and_run(self):
        """Verify af_tracker.c PIC payload initializes cleanly and installs its tick handler."""
        code = bytes(af_tracker_payload.CODE)
        base = POOL + 0x1000
        ctx_addr = base + ((len(code) + 7) & ~7)
        api_addr = ctx_addr + 0x40
        h = ModuleHarness()
        h.uc.mem_write(base, code)
        h.build_api(api_addr)
        h.prop_val = 1  # AF-C tracking ON
        self.assertEqual(h.call(base, api_addr, ctx_addr), 1)
        self.assertNotEqual(h.run_handler, 0)
        h.call(h.run_handler & ~1, api_addr, ctx_addr)
        # af_tracker installs its tick function pointer in TRK_CELL (0xC18365FC)
        trk_cell = struct.unpack('<I', h.uc.mem_read(imu_hook.TRK_CELL, 4))[0]
        self.assertGreaterEqual(trk_cell, base)
        self.assertLess(trk_cell, base + len(code))

    def test_09_film_grain_payload_and_host_reference_integrity(self):
        """Verify compiled film_grain.c payload integrity and reference grain generator."""
        import hashlib
        from zfc_extensions.host import film_grain as ref_fg
        code = bytes(film_grain_payload.CODE)
        self.assertEqual(len(code), film_grain_payload.SIZE)
        self.assertEqual(hashlib.sha256(code).hexdigest(), film_grain_payload.SHA256)
        src = bytes((x * 7 + y * 13) & 0xFF for y in range(16) for x in range(32))
        out1 = ref_fg.grain_plane(src, 32, 32, 16, style=1, strength=4, preview=False, seed=0x12345678)
        out2 = ref_fg.grain_plane(src, 32, 32, 16, style=2, strength=6, preview=False, seed=0x12345678)
        self.assertEqual(len(out1), len(src))
        self.assertNotEqual(out1, src)
        self.assertNotEqual(out1, out2)


class TestZfcM4AndMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eg = load_eg()
        cls.prof = camera_profile.get()
        cls.resident = card.build_resident(cls.eg)
        cls.fns = {k: int(v, 16) for k, v in cls.resident.report['features']['card_loader']['functions'].items()}

    def test_02_card_builds_menu_tab_no_banner_and_decoupled_menu(self):
        # 2a. Full 24-feature --card --menu-tab
        patch, report = card.build_card(self.eg, ['full'], self.resident, menu_tab=True)
        blob = card.pack(patch)
        for chk in restore_check.verify_kit(self.eg, self.resident.image, self.resident.report, blob, self.resident.identity):
            self.assertTrue(chk.ok, f'full --menu-tab: {chk.problems}')
        self.assertEqual(report['enabled_features'], list(build_mod.FULL_FEATURES))
        self.assertIn('menu_tab', report['features'])
        self.assertIn('ready_banner', report['features'])

        # 2b. Full 24-feature --card --no-banner (exercises non-overlay focus-lock + level-type-a draw path!)
        patch_nb, report_nb = card.build_card(self.eg, ['full'], self.resident, ready_banner=False)
        blob_nb = card.pack(patch_nb)
        for chk in restore_check.verify_kit(self.eg, self.resident.image, self.resident.report, blob_nb, self.resident.identity):
            self.assertTrue(chk.ok, f'full --no-banner: {chk.problems}')
        self.assertNotIn('ready_banner', report_nb['features'])
        self.assertTrue(report_nb['features']['focus_lock']['level_type'])

        # 2c. Menu features WITHOUT shutter-sound: menu framework present, shutter_sound absent!
        patch_ns, report_ns = card.build_card(self.eg, ['aspect-profiles', 'photo-zebra', 'date-stamp'], self.resident)
        blob_ns = card.pack(patch_ns)
        for chk in restore_check.verify_kit(self.eg, self.resident.image, self.resident.report, blob_ns, self.resident.identity):
            self.assertTrue(chk.ok, f'no-sound menu: {chk.problems}')
        self.assertIn('menu_framework', report_ns['features'])
        self.assertNotIn('shutter_sound', report_ns['features'])

        # 2d. Non-menu features only: menu framework absent!
        patch_nm, report_nm = card.build_card(self.eg, ['m900', 'mtp-fast', 'wifi-5ghz', 'focal-length'], self.resident)
        blob_nm = card.pack(patch_nm)
        for chk in restore_check.verify_kit(self.eg, self.resident.image, self.resident.report, blob_nm, self.resident.identity):
            self.assertTrue(chk.ok, f'non-menu: {chk.problems}')
        self.assertNotIn('menu_framework', report_nm['features'])

    def test_03_direct_eg_builds_matrix(self):
        import binascii
        direct_combos = [
            (['full'], False),
            (['full'], True),
            (['full', 'imu-embedding'], False),
            (['gyro-evr'], False),
            (['imu-embedding'], False),
            (['af-tracker'], False),
            (['focus-lock'], False),
            (['focus-lock', 'level-type-a'], False),
        ]
        for presets, mtab in direct_combos:
            with self.subTest(presets=presets, menu_tab=mtab):
                out, report = build_mod.build(self.eg, presets, card=False, menu_tab=mtab)
                self.assertLessEqual(len(out), zfc_181.CAPACITY)
                # Verify Nikon EG CRC-16/XMODEM residue is zero!
                self.assertEqual(binascii.crc_hqx(out, 0), 0, f'Bad EG CRC-16 for {presets}')
                # Verify reverse-restore check on the stock body portion!
                chk = restore_check.check_resident(self.eg, out[:len(self.eg)], report)
                self.assertTrue(chk.ok, f'Direct EG restore_check failed for {presets}: {chk.problems}')
                if 'focus-lock' in report['enabled_features']:
                    # Direct EG uses IMU-task loader for WL-FOCUS.CFG
                    self.assertIn('imu_hook', report['features'])
                    self.assertIn('IMU task', report['features']['focus_lock']['settings_load'])

    def test_04_unicorn_full24_boot_and_imu_takeover(self):
        """Boot the FULL 24-feature --card --menu-tab ZFC/WL.PATCH in Unicorn and verify atomic IMU takeover!"""
        from test_zfc_card_loader import ZfcCamera, SENTINEL_SUCCESS, SENTINEL_FAILURE
        patch, report = card.build_card(self.eg, ['full'], self.resident, menu_tab=True)
        blob = card.pack(patch)
        cam = ZfcCamera(self.resident.image, self.fns, {'A:\\ZFC\\WL.PATCH': blob})
        # Add mocks for native services invoked by the 4 on_load callbacks (without duplicating existing hooks!)
        extra_services = {
            MEMCPY_ARM: lambda: (cam.uc.mem_write(cam.r(UC_ARM_REG_R0), bytes(cam.uc.mem_read(cam.r(UC_ARM_REG_R1), cam.r(UC_ARM_REG_R2)))) or cam.r(UC_ARM_REG_R0)),
            FS_OPEN_3: lambda: -1,
            FS_OPEN_2: lambda: -1,
            FS_CLOSE: lambda: 0,
            GET_PROPERTY: lambda: 0,
        }
        for addr, fn in extra_services.items():
            if addr not in cam.services:
                cam.services[addr] = fn
                cam.uc.hook_add(UC_HOOK_CODE, cam._service, begin=addr, end=addr)

        for _ in range(cl.START):
            self.assertEqual(cam.tick(), SENTINEL_SUCCESS)

        log = cam.files.get('A:\\ZFC\\WL.LOG', b'').decode('ascii')
        self.assertIn('WL.PATCH S=01', log, f'Full 24-feature load failed: {log!r}')
        self.assertIn('V=0205', log)

        # Mirror patched DRAM alias back into executable code space so 0x10219842 now runs WL.PATCH's imu_hook!
        cam.sync_dram_to_code()
        # Verify the u32 at 0x10219840 changed from stock 0xF7FF3020 to 0xF8DF3020 (checked by gyro_evr.c & imu_embedding.c!)
        word_9840 = struct.unpack('<I', cam.uc.mem_read(0x10219840, 4))[0]
        self.assertEqual(word_9840, 0xF8DF3020)

        # Execute post-takeover IMU tick (success path): must replay `ldr r0, [r4, #4]` and land at 0x1021984C!
        cam.accel = 1
        self.assertEqual(cam.tick(), SENTINEL_SUCCESS)
        self.assertEqual(cam.r(UC_ARM_REG_R0), cam.imu_ctx_ptr)
        self.assertEqual(cam.r(UC_ARM_REG_R4), self.prof.data['imu_root'])
        self.assertEqual(cam.r(UC_ARM_REG_R5), 0xCAFEBABE)

        # Execute post-takeover IMU tick (failure path): must land at 0x102197B6 with r4/r5 preserved!
        cam.accel = 0
        self.assertEqual(cam.tick(), SENTINEL_FAILURE)
        self.assertEqual(cam.r(UC_ARM_REG_R4), self.prof.data['imu_root'])
        self.assertEqual(cam.r(UC_ARM_REG_R5), 0xCAFEBABE)

    def test_10_all_blx_targets_valid_and_plut_opens_zfc_lut_on_real_rom(self):
        """Regression guard: every BLX target in Resident EG and Full24+MenuTab WL.PATCH must be a
        genuine Z fc stock function entry (exact ARM/Thumb mode), and photo-lut must call real FS_OPEN
        (0x102C63D4) with A:\\ZFC\\LUT\\LUT01.YF4 when executing against real stock Z fc ROM."""
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_ARM
        eg = self.eg
        BASE, CODE_END = zfc_181.BASE, 0x6E0000
        md_t, md_a = Cs(CS_ARCH_ARM, CS_MODE_THUMB), Cs(CS_ARCH_ARM, CS_MODE_ARM)

        # Build ground-truth stock ARM vs Thumb caller sets
        arm_callers, thumb_callers = set(), set()
        for off in range(0, CODE_END - 4, 2):
            h1, h2 = struct.unpack_from('<HH', eg, off)
            if (h1 & 0xF800) == 0xF000:
                if (h2 & 0xD000) == 0xD000:
                    S=(h1>>10)&1; J1=(h2>>13)&1; J2=(h2>>11)&1; I1=(~(J1^S))&1; I2=(~(J2^S))&1
                    imm=(S<<24)|(I1<<23)|(I2<<22)|((h1&0x3FF)<<12)|((h2&0x7FF)<<1)
                    if S: imm -= (1<<25)
                    tgt = (BASE + off + 4 + imm) & 0xFFFFFFFF
                    if BASE <= tgt < BASE + CODE_END: thumb_callers.add(tgt)
                elif (h2 & 0xD001) == 0xC000:
                    S=(h1>>10)&1; J1=(h2>>13)&1; J2=(h2>>11)&1; I1=(~(J1^S))&1; I2=(~(J2^S))&1
                    imm=(S<<24)|(I1<<23)|(I2<<22)|((h1&0x3FF)<<12)|((h2&0x7FE)<<1)
                    if S: imm -= (1<<25)
                    tgt = (((BASE + off + 4) & ~3) + imm) & 0xFFFFFFFF
                    if BASE <= tgt < BASE + CODE_END: arm_callers.add(tgt)
        for off in range(0, 0x40000, 4):
            w = struct.unpack_from('<I', eg, off)[0]
            if (w & 0x0F000000) == 0x0B000000 and (w >> 28) != 0xF:
                imm = (w & 0x00FFFFFF) << 2
                if imm & 0x02000000: imm -= 0x04000000
                tgt = (BASE + off + 8 + imm) & 0xFFFFFFFF
                if BASE <= tgt < BASE + CODE_END: arm_callers.add(tgt)

        def check_blx(label, blob, base_va):
            bad = []
            n = len(blob)
            seen = set()
            for off in range(0, n - 10, 2):
                h1, h2 = struct.unpack_from('<HH', blob, off)
                val = None
                if (h1 & 0xFBF0) == 0xF240:
                    rd = (h2 >> 8) & 0xF
                    lo = ((h1 & 0xF)<<12)|(((h1>>10)&1)<<11)|(((h2>>12)&7)<<8)|(h2&0xFF)
                    h3, h4 = struct.unpack_from('<HH', blob, off + 4)
                    if (h3 & 0xFBF0) == 0xF2C0 and ((h4 >> 8) & 0xF) == rd:
                        hi = ((h3 & 0xF)<<12)|(((h3>>10)&1)<<11)|(((h4>>12)&7)<<8)|(h4&0xFF)
                        cand = (hi << 16) | lo
                        for k in range(8, min(18, n - off - 2), 2):
                            hw = struct.unpack_from('<H', blob, off + k)[0]
                            if hw == (0x4780 | (rd << 3)):
                                val = cand; break
                            if hw == (0x4700 | (rd << 3)):
                                break
                elif h1 == 0xF8DF:
                    rd = (h2 >> 12) & 0xF
                    lit_off = (((base_va + off + 4) & ~3) + (h2 & 0xFFF)) - base_va
                    if rd != 15 and 0 <= lit_off <= n - 4:
                        if struct.unpack_from('<H', blob, off + 4)[0] == (0x4780 | (rd << 3)):
                            val = struct.unpack_from('<I', blob, lit_off)[0]
                if val is not None:
                    t, tb = val & ~1, val & 1
                    if BASE <= t < BASE + CODE_END and (t, tb) not in seen:
                        seen.add((t, tb))
                        if tb == 1 and t in arm_callers and t not in thumb_callers:
                            bad.append((hex(t), 'THUMB_CALL_TO_ARM'))
                        elif tb == 0 and t in thumb_callers and t not in arm_callers:
                            bad.append((hex(t), 'ARM_CALL_TO_THUMB'))
                        elif (tb == 1 and t not in thumb_callers) or (tb == 0 and t not in arm_callers):
                            ins = list((md_t if tb else md_a).disasm(eg[t - BASE:t - BASE + 8], t))
                            if not ins or ins[0].mnemonic not in ('push', 'push.w', 'mrc'):
                                bad.append((hex(t), f'NON_PROLOGUE: {ins[0].mnemonic if ins else "??"}'))
            self.assertEqual(bad, [], f'{label}: invalid BLX targets: {bad}')

        check_blx('Resident EG', self.resident.image[0x747980:0x748EA4], 0x10767980)
        patch, report = card.build_card(eg, ['full'], self.resident, menu_tab=True)
        check_blx('Full24+MenuTab WL.PATCH', patch.tail, card.LINK_BASE)

        # Execute plut_open_slot(1) against REAL stock Z fc ROM bytes and confirm FS_OPEN (0x102C63D4)
        entry = (int(report['features']['photo_lut']['hook'], 16) & ~1) + 36
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(BASE, 0x700000); uc.mem_write(BASE, eg[:0x700000])
        uc.mem_map(card.LINK_BASE, 0x200000); uc.mem_write(card.LINK_BASE, patch.tail)
        uc.mem_map(0xE0000000, 0x20000)
        opened = []
        def fs_open(u, a, s, _):
            opened.append(bytes(u.mem_read(u.reg_read(UC_ARM_REG_R0), 32)).split(b'\0')[0].decode())
            u.reg_write(UC_ARM_REG_R0, 0xFFFFFFFF); u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        uc.hook_add(UC_HOOK_CODE, fs_open, begin=FS_OPEN_3, end=FS_OPEN_3)
        uc.reg_write(UC_ARM_REG_SP, STACK - 0x40); uc.reg_write(UC_ARM_REG_R0, 1)
        uc.reg_write(UC_ARM_REG_LR, RET_SENTINEL | 1)
        uc.emu_start(entry | 1, RET_SENTINEL, count=5000)
        self.assertEqual(opened, ['A:\\ZFC\\LUT\\LUT01.YF4', 'A:\\ZFC\\LUT\\LUT1.YF4'])
        # Also confirm photo_lut uses 32-bit 4-arg FS_SEEK (0x102C64A8, op 0x0A), NEVER 64-bit 0x102C64D6!
        from zfc_extensions.features.photo import photo_lut as plut
        BASE = zfc_181.BASE
        self.assertEqual(plut.FS_SEEK, 0x102C64A8)
        plut_base = (int(report['features']['photo_lut']['hook'], 16) & ~1) - card.LINK_BASE
        plut_slice = patch.tail[plut_base:plut_base + report['features']['photo_lut']['core_bytes']]
        # Check movw/movt pairs inside photo_lut core for 0x102C64A9 (present) vs 0x102C64D7 (absent)
        def has_const(blob, target_val):
            lo, hi = target_val & 0xFFFF, target_val >> 16
            for off in range(0, len(blob) - 8, 2):
                h1, h2, h3, h4 = struct.unpack_from('<4H', blob, off)
                if (h1 & 0xFBF0) == 0xF240 and (h3 & 0xFBF0) == 0xF2C0 and ((h2 >> 8) & 0xF) == ((h4 >> 8) & 0xF):
                    vlo = ((h1 & 0xF)<<12)|(((h1>>10)&1)<<11)|(((h2>>12)&7)<<8)|(h2&0xFF)
                    vhi = ((h3 & 0xF)<<12)|(((h3>>10)&1)<<11)|(((h4>>12)&7)<<8)|(h4&0xFF)
                    if vlo == lo and vhi == hi:
                        return True
            return False
        self.assertTrue(has_const(plut_slice, 0x102C64A9), 'photo_lut core missing 32-bit FS_SEEK (0x102C64A8)!')
        self.assertFalse(has_const(plut_slice, 0x102C64D7), 'photo_lut core must NOT call 64-bit FS_SEEK (0x102C64D6)!')

    def test_11_photo_lut_ensure_loaded_unicorn(self):
        """Live Unicorn execution of plut_ensure_loaded(state, slot=1) against real Z fc ROM:
        verifies 4-arg 32-bit FS_SEEK (0x102C64A8), A:\\ZFC\\LUT\\LUT01.YF4 path, MP01 header
        extraction, 256-chunk stream, FS_CLOSE, and SP % 8 == 0 on EVERY native call."""
        from zfc_extensions.features.photo import photo_lut as plut
        BASE = zfc_181.BASE

        eg = self.eg
        patch, report = card.build_card(eg, ['full'], self.resident, menu_tab=True)
        plut_rep = report['features']['photo_lut']
        core_base = int(plut_rep['hook'], 16) & ~1
        ensure_loaded_entry = core_base + 8   # +8 in entry table = plut_ensure_loaded
        mipu_buf_addr = int(plut_rep['mipu_buf'], 16)

        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(BASE, 0x700000)
        uc.mem_write(BASE, eg[:0x700000])
        uc.mem_map(card.LINK_BASE, 0x200000)
        uc.mem_write(card.LINK_BASE, patch.tail)
        uc.mem_map(0xC1800000, 0x100000)   # MS_CLOCK (0xC18EBB60), VG_UI_PHASE, etc.
        uc.mem_map(0xE0000000, 0x40000)    # stack + mock state + pool wrapper
        # 64 MiB image-pool DRAM region (within POOL_DRAM_LO..HI = 0x8A600000..0xBF300000)
        pool_dram = 0x90000000
        uc.mem_map(pool_dram, plut.YF4_PAYLOAD_BYTES)

        state_addr = 0xE0010000
        wrapper_addr = 0xE0011000
        desc_addr = 0xE0011020
        uc.mem_write(desc_addr, struct.pack('<II', pool_dram, plut.YF4_PAYLOAD_BYTES))
        uc.mem_write(wrapper_addr, struct.pack('<II', 0, desc_addr))
        uc.mem_write(plut.MS_CLOCK, struct.pack('<I', 12345))

        sp_misaligned = []
        opened_paths = []
        seek_calls = []
        read_chunks = []
        closed_fds = []
        file_pos = [0]

        # Build a valid 512-byte YF4 header containing an MP01 MIPU preview block at +0x60
        hdr = bytearray(plut.YF4_HEADER_BYTES)
        struct.pack_into("<4I", hdr, 0, plut.YF4_MAGIC, 1, plut.YF4_HEADER_BYTES, plut.YF4_PAYLOAD_BYTES)
        uc.mem_write(state_addr + plut.ST_SLOT, struct.pack("<I", 1))
        struct.pack_into('<II', hdr, plut.MIPU_BLOCK_OFFSET, plut.MIPU_MAGIC, 0x12345678)

        def check_sp(u, name):
            sp = u.reg_read(UC_ARM_REG_SP)
            if sp % 8 != 0:
                sp_misaligned.append((name, hex(sp)))

        def ret(u, val):
            u.reg_write(UC_ARM_REG_R0, val & 0xFFFFFFFF)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        def mk_hook(name, fn):
            def _cb(u, a, s, _):
                check_sp(u, name)
                ret(u, fn(u))
            return _cb

        def on_pool_inactive(u):
            return 0 if u.reg_read(UC_ARM_REG_R0) == 3 else 1

        def on_pool_avail(u):
            return 1 if u.reg_read(UC_ARM_REG_R0) == 3 else 0

        def on_pool_alloc(u):
            return wrapper_addr if u.reg_read(UC_ARM_REG_R1) == 3 else 0

        def on_fs_open(u):
            p = bytes(u.mem_read(u.reg_read(UC_ARM_REG_R0), 64)).split(b'\0')[0].decode('ascii')
            opened_paths.append(p)
            file_pos[0] = 0
            return 7 if p == 'A:\\ZFC\\LUT\\LUT01.YF4' else -1

        def on_fs_seek(u):
            fd = u.reg_read(UC_ARM_REG_R0)
            off = u.reg_read(UC_ARM_REG_R1)
            whence = u.reg_read(UC_ARM_REG_R2)
            out_ptr = u.reg_read(UC_ARM_REG_R3)
            seek_calls.append((fd, off, whence))
            if whence == 2:
                file_pos[0] = plut.YF4_FILE_BYTES + off
            elif whence == 0:
                file_pos[0] = off
            if out_ptr:
                u.mem_write(out_ptr, struct.pack('<I', file_pos[0]))
            return 0

        def on_fs_read(u):
            fd = u.reg_read(UC_ARM_REG_R0)
            buf = u.reg_read(UC_ARM_REG_R1)
            sz = u.reg_read(UC_ARM_REG_R2)
            out_ptr = u.reg_read(UC_ARM_REG_R3)
            read_chunks.append((fd, sz))
            if file_pos[0] == 0 and sz == plut.YF4_HEADER_BYTES:
                u.mem_write(buf, bytes(hdr))
            file_pos[0] += sz
            if out_ptr:
                u.mem_write(out_ptr, struct.pack('<I', sz))
            return 0

        def on_fs_close(u):
            closed_fds.append(u.reg_read(UC_ARM_REG_R0))
            return 0

        hooks = {
            plut.POOL_INACTIVE: ('POOL_INACTIVE', on_pool_inactive),
            plut.POOL_AVAIL: ('POOL_AVAIL', on_pool_avail),
            plut.POOL_ALLOC: ('POOL_ALLOC', on_pool_alloc),
            plut.POOL_FREE: ('POOL_FREE', lambda u: 0),
            plut.FS_OPEN: ('FS_OPEN', on_fs_open),
            plut.FS_SEEK: ('FS_SEEK', on_fs_seek),
            plut.FS_READ: ('FS_READ', on_fs_read),
            plut.FS_CLOSE: ('FS_CLOSE', on_fs_close),
            plut.CACHE_CLEAN_INVALIDATE: ('CACHE_CI', lambda u: 0),
            plut.CACHE_CLEAN: ('CACHE_CL', lambda u: 0),
            plut.RTOS_SLEEP: ('RTOS_SLEEP', lambda u: 0),
        }
        for addr, (name, fn) in hooks.items():
            uc.hook_add(UC_HOOK_CODE, mk_hook(name, fn), begin=addr, end=addr)
        # Also fail immediately if anything accidentally calls 64-bit FS_SEEK (0x102C64D6)!
        bad_seek64 = []
        uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: (bad_seek64.append(hex(a)), u.emu_stop()),
                    begin=0x102C64D6, end=0x102C64D6)

        # Pass 1 (ST_TABLE == 0): exercises POOL_INACTIVE/POOL_AVAIL/POOL_ALLOC/POOL_FREE + SP % 8 == 0
        # (Unicorn does not emulate Cortex-A7 MMU SCTLR/PAR, so plut_check_pages returns R_POOL_PAGE=12).
        uc.reg_write(UC_ARM_REG_SP, 0xE003F000)
        uc.reg_write(UC_ARM_REG_R0, state_addr)
        uc.reg_write(UC_ARM_REG_R1, 1)  # slot 1
        uc.reg_write(UC_ARM_REG_LR, RET_SENTINEL | 1)
        uc.emu_start(ensure_loaded_entry | 1, RET_SENTINEL, count=200_000)
        self.assertEqual(uc.reg_read(UC_ARM_REG_PC), RET_SENTINEL)
        self.assertEqual(uc.reg_read(UC_ARM_REG_R0), plut.R_POOL_PAGE)
        self.assertEqual(sp_misaligned, [], f'AAPCS SP misaligned during pool scan: {sp_misaligned}')

        # Pass 2 (ST_TABLE pre-bound to 64 MiB DRAM buffer, ST_LOADED_SLOT=0): exercises full do_sd_load
        # -> plut_open_slot -> FS_OPEN -> 32-bit FS_SEEK(END/SET) -> FS_READ header/MP01 -> 256 chunks -> FS_CLOSE!
        uc.mem_write(state_addr + plut.ST_TABLE, struct.pack('<I', pool_dram))
        uc.mem_write(state_addr + plut.ST_LOADED_SLOT, struct.pack('<I', 0))
        uc.mem_write(state_addr + plut.ST_SHIFT, struct.pack('<I', 0))
        uc.reg_write(UC_ARM_REG_SP, 0xE003F000)
        uc.reg_write(UC_ARM_REG_R0, state_addr)
        uc.reg_write(UC_ARM_REG_R1, 1)  # slot 1
        uc.reg_write(UC_ARM_REG_LR, RET_SENTINEL | 1)
        uc.emu_start(ensure_loaded_entry | 1, RET_SENTINEL, count=500_000)

        self.assertEqual(bad_seek64, [], 'Must NEVER call 64-bit FS_SEEK!')
        self.assertEqual(uc.reg_read(UC_ARM_REG_PC), RET_SENTINEL)
        self.assertEqual(uc.reg_read(UC_ARM_REG_R0), 1, 'plut_ensure_loaded should return 1 (OK)')
        self.assertEqual(sp_misaligned, [], f'AAPCS SP misaligned during photo_lut: {sp_misaligned}')
        self.assertEqual(opened_paths, ['A:\\ZFC\\LUT\\LUT01.YF4'])
        self.assertEqual(seek_calls, [(7, 0, 2), (7, 0, 0)])
        self.assertEqual(len(read_chunks), 1 + plut.YF4_PAYLOAD_BYTES // plut.LOAD_CHUNK)
        self.assertEqual(closed_fds, [7])
        # Verify MP01 preview header copied to mipu_buf and ST_LOADED_SLOT == 1
        self.assertEqual(struct.unpack('<II', uc.mem_read(mipu_buf_addr, 8)), (plut.MIPU_MAGIC, 0x12345678))
        self.assertEqual(struct.unpack('<I', uc.mem_read(state_addr + plut.ST_LOADED_SLOT, 4))[0], 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
