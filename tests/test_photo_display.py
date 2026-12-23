"""Exercise the assembled LUT progress UI with no display registers or VRAM mapped."""
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.assembly import assemble, constant
from zfc_extensions.features.aspect import mask
from zfc_extensions.features.card.ready_banner import descriptor
from zfc_extensions.features.photo import font_raster, photo_lut as arm, photo_lut_popup as art
from zfc_extensions.features.portrait import layout


STATE, TEMPLATE, PIXELS = DATA, DATA + 256, DATA + 512
TICK = CODE + 4
BLEND_INITIAL = 0x2001


class CaptureDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Exercise the actual graphics callback, including dispatch through
        # plut_hud_tick. Leave the unrelated picker and Fn HUD inactive.
        src = ('b.w plut_capture_event;b.w plut_hud_tick;'
               + arm._popup_asm(STATE, TEMPLATE)
               + arm._slot_cache_and_hud_asm(0, 0, 0, 0, 0, 0, DATA + 0xf000, 0, 0, True, 0)
               + 'plut_release_pool:bx lr;')
        cls.code = assemble(src, CODE, 8192)
        cls.template = descriptor(PIXELS, art.WIDTH, art.HEIGHT, art.POS_X, art.POS_Y)

    def setUp(self):
        t = self.t = Thumb(self.code)
        for addr in (mask.SNAPSHOT, mask.VIDEO_MODE_A):
            t.uc.mem_map(addr & ~4095, 4096)
        t.uc.mem_write(TEMPLATE, self.template)
        t.put(arm.MS_CLOCK, 1000)
        t.put(arm.VG_UI_PHASE, 1)
        t.put(arm.VG_TARGET, arm.VG_OSD_TARGET)
        self.display(1, 1)
        self.calls = []
        self.blend = BLEND_INITIAL
        self.blend_writes = []
        self.on_copy = self.on_get = self.on_blend = None
        t.stub(arm.VG_MEMCPY, self.copy)
        t.stub(arm.VG_IMAGE, self.draw)
        t.stub(arm.VG_GETI, self.get_blend)
        t.stub(arm.VG_SETI, self.set_blend)
        t.stub(arm.VG_RECT, self.erase)

    def display(self, backend, active):
        self.t.put(mask.PHOTO_BACKEND, backend)
        self.t.put(mask.SNAPSHOT, active)

    def copy(self, dst, src, count, _):
        self.assertEqual((src, count), (TEMPLATE, 0x5c))
        self.t.uc.mem_write(dst, bytes(self.t.uc.mem_read(src, count)))
        if self.on_copy:
            self.on_copy()
        return dst

    def draw(self, ptr, *_):
        self.assertNotEqual(ptr, TEMPLATE)
        self.assertEqual(self.t.uc.mem_read(ptr, len(self.template)), self.template)
        self.calls.append('draw')
        # The portrait layer may adjust the stack descriptor in-place.
        self.t.put(ptr + 0x18, 0)
        return 1

    def get_blend(self, prop, *_):
        self.assertEqual(prop, arm.VG_BLEND)
        if self.on_get:
            self.on_get()
        return self.blend

    def set_blend(self, prop, mode, *_):
        self.assertEqual(prop, arm.VG_BLEND)
        self.blend_writes.append(mode)
        self.blend = mode
        if self.on_blend and mode == arm.VG_BLEND_SRC:
            self.on_blend()

    def erase(self, ptr, *_):
        self.assertEqual(self.blend, arm.VG_BLEND_SRC)
        self.assertEqual(struct.unpack('<7I', self.t.uc.mem_read(ptr, 28)),
                         (art.POS_X, 480 - art.POS_Y - art.HEIGHT, art.WIDTH, art.HEIGHT, 0, 0, 0))
        self.calls.append('erase')

    def tick(self, ms):
        self.t.put(arm.MS_CLOCK, ms)
        self.t.run(entry=TICK, limit=400)
        self.assertEqual(self.blend, BLEND_INITIAL)

    def test_capture_only_publishes_and_graphics_task_retires_once(self):
        self.t.run(arm.POP_START)
        self.assertEqual(self.calls, [])
        self.tick(1000)
        self.tick(1000 + arm.POPUP_MIN_REPAINT_MS - 1)
        self.assertEqual(self.calls, ['draw'])
        repaint = 1000 + arm.POPUP_MIN_REPAINT_MS
        self.tick(repaint)
        self.t.run(arm.POP_DONE)
        self.tick(repaint + arm.POPUP_HOLD_MS - 1)
        self.assertEqual(self.calls, ['draw', 'draw'])
        self.tick(repaint + arm.POPUP_HOLD_MS)
        self.tick(repaint + 5000)
        self.assertEqual(self.calls, ['draw', 'draw', 'erase'])

    def test_evf_shot_never_flashes_on_late_lcd_wakeup(self):
        for backend, active in ((4, 2), (4, 1), (1, 2), (1, 3), (0, 0), (1, 0), (0, 1)):
            with self.subTest(backend=backend, active=active):
                self.display(backend, active)
                self.t.run(arm.POP_START)
                self.assertEqual(self.t.word(STATE), 0)
                self.display(1, 1)
                self.tick(1100)
                self.t.run(arm.POP_DONE)
                self.tick(1400)
                self.assertEqual(self.calls, [])

    def test_auto_switch_during_evf_capture_and_return_to_viewfinder(self):
        # The display selector and the active flags can settle in either order.
        # Try every completion point, also when no stable LCD frame is delivered.
        evf, lcd = (4, 2), (1, 1)
        traces = (
            (evf, (1, 2), lcd, (4, 1), evf),
            (evf, (4, 1), lcd, (1, 2), evf),
            (evf, (4, 3), (1, 3), lcd, (1, 0), (0, 0), evf),
            (evf, (0, 2), (0, 0), (1, 0), (4, 0), evf),
            (evf, evf, evf),
        )
        for trace in traces:
            for completion in range(len(trace)):
                with self.subTest(trace=trace, completion=completion):
                    self.display(*evf)
                    self.t.run(arm.POP_START)
                    for step, output in enumerate(trace):
                        self.display(*output)
                        if step == completion:
                            self.t.run(arm.POP_DONE)
                        self.tick(1000 + 250 * step)
                        self.assertEqual((self.t.word(mask.PHOTO_BACKEND), self.t.word(mask.SNAPSHOT)), output)
                    self.display(*lcd)
                    self.tick(4000)
                    self.assertEqual(self.calls, [])
                    self.assertEqual(self.blend_writes, [])
                    self.assertEqual(self.t.word(STATE + 8), 0)
        # A fresh, genuinely LCD-only shot must still get its normal dialog.
        self.t.run(arm.POP_START)
        self.tick(4100)
        self.t.run(arm.POP_DONE)
        self.tick(4400)
        self.assertEqual(self.calls, ['draw', 'erase'])

    def test_switch_during_blend_query_never_changes_the_new_targets_blend(self):
        # The eye can return after an LCD draw, before the graphics service
        # returns the blend mode. Never apply that old mode to the next view.
        for addr, value in ((mask.PHOTO_BACKEND, 4), (mask.SNAPSHOT, 3),
                            (arm.VG_TARGET, 1), (arm.VG_VIEW_KIND, 3),
                            (arm.VG_BUSY0, 1), (arm.VG_UI_PHASE, 0), (STATE, 321)):
            with self.subTest(addr=hex(addr), value=value):
                self.calls.clear()
                self.blend_writes.clear()
                self.t.put(arm.MS_CLOCK, 1000)
                self.t.run(arm.POP_START)
                self.tick(1000)
                self.t.run(arm.POP_DONE)
                before = self.t.word(addr)
                self.on_get = lambda: self.t.put(addr, value)
                self.tick(1400)
                self.on_get = None
                self.t.put(addr, before)
                self.tick(1800)
                self.assertEqual(self.calls, ['draw'])
                self.assertEqual(self.blend_writes, [])
                self.assertEqual(self.t.word(STATE + 8), 0)

    def test_no_late_popup_after_a_shot_in_an_ineligible_view(self):
        for addr, value in ((arm.VG_UI_PHASE, 0), (arm.VG_UI_PHASE, 3), (arm.VG_VIEW_KIND, 3),
                            (arm.VG_BUSY0, 1), (arm.VG_BUSY1, 1), (mask.VIDEO_MODE_A, 1)):
            with self.subTest(addr=hex(addr), value=value):
                before = self.t.word(addr)
                self.t.put(addr, value)
                self.t.run(arm.POP_START)
                self.assertEqual(self.t.word(STATE), 0)
                self.t.put(addr, before)
                self.tick(1100)
                self.t.run(arm.POP_DONE)
                self.tick(1400)
                self.assertEqual(self.calls, [])

    def test_switch_while_visible_drops_old_box_and_accepts_the_next_shot(self):
        for index, (addr, value) in enumerate((
            (mask.PHOTO_BACKEND, 4), (mask.SNAPSHOT, 0), (mask.SNAPSHOT, 2), (mask.SNAPSHOT, 3),
            (arm.VG_UI_PHASE, 0), (arm.VG_UI_PHASE, 3), (arm.VG_VIEW_KIND, 3),
            (arm.VG_BUSY0, 1), (arm.VG_BUSY1, 1), (mask.VIDEO_MODE_A, 1),
        )):
            with self.subTest(addr=hex(addr), value=value):
                now = 2000 * (index + 1)
                self.calls.clear()
                self.t.put(arm.MS_CLOCK, now)
                self.t.run(arm.POP_START)
                self.tick(now)
                before = self.t.word(addr)
                self.t.put(addr, value)
                self.tick(now + 200)
                self.t.put(addr, before)
                self.tick(now + 400)
                self.t.run(arm.POP_DONE)
                self.tick(now + 600)
                self.assertEqual(self.calls, ['draw'])
                self.assertEqual(self.t.word(STATE + 8), 0)

    def test_target_switch_during_copy_or_clear_cannot_draw_on_another_display(self):
        self.on_copy = lambda: self.display(4, 2)
        self.t.run(arm.POP_START)
        self.tick(1000)
        self.assertEqual(self.calls, [])
        self.t.run(arm.POP_DONE)
        self.display(1, 1)
        self.on_copy = None
        self.t.put(arm.MS_CLOCK, 2000)
        self.t.run(arm.POP_START)
        self.tick(2000)
        self.on_blend = lambda: self.display(4, 2)
        self.t.run(arm.POP_DONE)
        self.tick(2200)
        self.assertEqual(self.calls, ['draw'])
        self.assertEqual(self.t.word(STATE + 8), 0)

    def test_unrelated_render_target_and_completion_during_copy(self):
        self.t.run(arm.POP_START)
        self.t.put(arm.VG_TARGET, 1)
        self.tick(1000)
        self.assertEqual(self.calls, [])
        self.t.put(arm.VG_TARGET, arm.VG_OSD_TARGET)
        self.on_copy = lambda: self.t.put(STATE, 0)
        self.tick(1001)
        self.tick(1400)
        self.assertEqual(self.calls, [])

    def test_new_shot_during_clear_does_not_erase_the_new_request(self):
        self.t.run(arm.POP_START)
        self.tick(1000)
        self.t.run(arm.POP_DONE)
        self.on_blend = lambda: self.t.put(STATE, 1200 * 2 + 1)
        self.tick(1200)
        self.on_blend = None
        self.tick(1201)
        self.t.run(arm.POP_DONE)
        self.tick(1400)
        self.assertEqual(self.calls, ['draw', 'draw', 'erase'])

    def test_orphaned_progress_expires_across_clock_wrap(self):
        now = 0xfffffff0
        self.t.put(arm.MS_CLOCK, now)
        self.t.put(arm.VG_UI_PHASE, 2)
        self.t.run(arm.POP_START)
        self.tick(now + 30)
        self.tick(now + arm.POPUP_WORK_TIMEOUT_MS)
        self.tick(now + arm.POPUP_WORK_TIMEOUT_MS + 1000)
        self.assertEqual(self.calls, ['draw', 'erase'])

    def test_live_view_and_still_callers_run_without_access_to_display_state(self):
        # Model every live-view caller and an ordinary still caller. The only
        # available memory is code, the test buffers and two service stubs.
        get, entry = 0x10010000, CODE + 0x2000
        handle, params, preview, snap = DATA, DATA + 256, DATA + 1024, DATA + 4096
        t = Thumb(arm._mipu_hook_asm(get, 0, preview, snap), arm.MIPU_HOOK_BYTES)
        t.uc.mem_unmap(0xc1800000, 0x900000)
        t.stub(get, lambda *_: DATA + 0x8000)
        # The return address selects a MIPU instance. Each synthetic site
        # returns to the harness after the extension's regular epilogue.
        caller = 'push {r4,lr};mov lr,r2;' + constant('r12', CODE | 1) + 'bx r12;'
        t.uc.mem_write(entry, assemble(caller, entry, 32))
        resume = arm.MIPU_APPLY_RESUME
        t.uc.mem_write(resume, assemble('movs r0,#0;pop.w {r4-r8,pc};', resume, 16))
        for site in (*arm.MIPU_LV_RETURN_SITES, arm.SITE_MAIN):
            addr = site & ~1
            t.uc.mem_write(addr, assemble('pop {r4,pc};', addr, 4))
            for instance in (0, 1):
                t.put(handle + 4, instance)
                self.assertEqual(t.run(handle, params, site, entry=entry, limit=500), 0)
        for instance in (0, 1):
            self.assertEqual(t.word(snap + instance * arm.STOCK_SNAP_BYTES + arm.SNAP_DIAG),
                             len(arm.MIPU_LV_RETURN_SITES))

    def test_build_without_graphics_callback_needs_no_display_state(self):
        t = Thumb('b.w plut_capture_event;b.w plut_popup_tick;' + arm._popup_asm(0, 0))
        t.run(arm.POP_START)
        t.run(entry=TICK)
        t.run(arm.POP_DONE)
        t.run(entry=TICK)

    def test_centered_dialog_and_clear_share_the_portrait_bounds(self):
        x, y, x1, y1 = struct.unpack_from('<4h', self.template, 0x18)
        self.assertEqual((x + x1, y + y1), (720, 480))
        clear = (art.POS_X, 480 - art.POS_Y - art.HEIGHT, art.WIDTH, art.HEIGHT)
        self.assertEqual((x, y, x1 - x, y1 - y), clear)
        status, *placement = layout.locate(*clear)
        self.assertEqual(status, 1)
        for orientation in (1, 2):
            self.assertEqual(layout.panel_box(orientation, *placement),
                             ((720 - art.HEIGHT) // 2, (480 - art.WIDTH) // 2, art.HEIGHT, art.WIDTH))

    def test_dialog_fits_a_wide_font_in_the_dedicated_48_kib_buffer(self):
        # Deliberately wide synthetic glyphs exercise the fitting step without a camera font.
        size = font_raster.EM_SIZE
        box = SimpleNamespace(contours=[[(0, 0, 1), (2 * size, 0, 1),
                                         (2 * size, size, 1), (0, size, 1)]])
        with mock.patch.object(font_raster, '_glyph', return_value=(box, size)):
            pixels = art.rgba_pixels(object())
        self.assertEqual(len(pixels), 48 * 1024)
        xs, ys = zip(*((i % art.WIDTH, i // art.WIDTH)
                       for i, r in enumerate(pixels[::4]) if r > 200))
        self.assertGreaterEqual(min(xs), 8)
        self.assertLess(max(xs), art.WIDTH - 8)
        self.assertGreaterEqual(min(ys), 4)
        self.assertLess(max(ys), art.HEIGHT - 4)

    def test_popup_pixels_are_straight_rgba_and_compatible_with_the_banner(self):
        self.assertEqual((art.WIDTH % 16, art.HEIGHT % 8), (0, 0))
        pixels = art.rgba_pixels()
        self.assertEqual(len(pixels), art.WIDTH * art.HEIGHT * 4)
        self.assertIn(0, pixels[3::4])
        self.assertIn(255, pixels[3::4])
        # Each byte encodes the left pixel in the low nibble. Include white,
        # translucent black, transparent and grey pixels in two pairs.
        with mock.patch.object(art, 'render', return_value=(b'\x1f\x20', art.stock_palette())):
            self.assertEqual(art.rgba_pixels(object()),
                             bytes([255, 255, 255, 255, 0, 0, 0, art.BOX_ALPHA,
                                    0, 0, 0, 0, 168, 168, 168, 255]))
        self.assertEqual(self.t.uc.mem_read(TEMPLATE, len(self.template)), self.template)


if __name__ == '__main__':
    unittest.main()
