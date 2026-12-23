"""Feed switch messages and a wrapping millisecond timer to the actual Thumb handler."""
import unittest

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.assembly import assemble
from zfc_extensions.features.photo import iso_double_click as iso

STATE, EVENT = DATA, DATA + 256
FETCH, CREATE = 0x10013000, 0x10013020


class FnGesture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = assemble(iso.gesture_source(FETCH, CREATE), CODE, 384)

    def setUp(self):
        self.t = t = Thumb(self.code)
        self.writes, self.locked, self.setting = [], 0, 0
        t.stub(FETCH, lambda *_: STATE)
        t.stub(iso.LOCKED, lambda *_: self.locked)
        t.stub(iso.GET, lambda *_: self.setting)
        t.stub(iso.SET, lambda key, val, *_: self.writes.append((key, val)))

    def event(self, ms, down, dial=0, other=0):
        t = self.t
        t.put(iso.MS_CLOCK, ms)
        t.put(EVENT + iso.DOWN, iso.BTN_MASK if down else 0)
        t.put(EVENT + iso.CHANGED, iso.BTN_MASK | other)
        t.put(EVENT + iso.DIALS[0], dial)
        t.run(EVENT)

    def tap(self, ms, duration=80):
        self.event(ms, True)
        self.event(ms + duration, False)

    def test_first_to_second_press_500ms_inclusive(self):
        self.tap(3500)
        self.tap(4000)
        self.assertEqual(self.writes, [(iso.PHOTO_AUTO_ISO, 1)])
        self.tap(5000)
        self.tap(5501)
        self.assertEqual(len(self.writes), 1)
        self.tap(5800)
        self.assertEqual(len(self.writes), 2)

    def test_long_presses_and_repeated_down_are_not_two_taps(self):
        self.tap(3000, 301)
        self.tap(3400)
        self.tap(5000)
        self.tap(5400, 301)
        self.event(6600, True)
        self.event(6700, True)
        self.event(6800, False)
        self.assertEqual(self.writes, [])

    def test_dial_or_other_button_cancels_second_tap(self):
        self.tap(4000)
        self.event(4200, True)
        self.event(4240, True, dial=1)
        self.event(4270, False)
        self.tap(5000)
        self.event(5100, True, other=1)
        self.event(5150, False)
        self.assertEqual(self.writes, [])

    def test_disabled_or_locked_and_outside_capture(self):
        self.t.put(STATE, 1)
        self.tap(3200)
        self.tap(3500)
        self.t.put(STATE, 0)
        self.locked = 1
        self.tap(4500)
        self.tap(4750)
        self.locked = 0
        self.t.put(iso.UI_STATE, 2)
        self.tap(5500)
        self.t.put(iso.UI_STATE, 0)
        self.tap(5750)
        self.assertEqual(self.writes, [])

    def test_movie_and_timer_rollover(self):
        self.setting = 1
        self.t.put(iso.SHOOT_STATE + 0x40, 1)
        self.tap(0xffffff80)
        self.tap(0x70)
        self.assertEqual(self.writes, [(iso.MOVIE_AUTO_ISO, 0)])


if __name__ == '__main__':
    unittest.main()
