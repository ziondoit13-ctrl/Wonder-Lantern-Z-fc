"""Run the Z fc shutter sound reader and the 8-to-48-kHz PCM converter."""
import random
import struct
import sys
import unittest

from unicorn import UC_HOOK_CODE

from thumb_fixture import CODE, DATA, Thumb
from zfc_extensions.assembly import assemble
from zfc_extensions.features.menu import layout
from zfc_extensions.features.sound import audio, shutter_sound

STATE = 0x30000000
WAV = STATE + layout.WAV_OFFSET
PCM = STATE + layout.PCM_OFFSET
FN = {key: CODE + i * 1024 for i, key in enumerate((*shutter_sound.SIZES, 'get', 'cas', 'ensure'))}


def wave(samples):
    n = 2 * len(samples)
    return struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 36 + n, b'WAVE', b'fmt ', 16, 1, 1,
                       8000, 16000, 2, 16, b'data', n) + struct.pack(f'<{len(samples)}h', *samples)


def reference(samples, gain):
    result = bytearray()
    for i, a in enumerate(samples):
        b = samples[min(i + 1, len(samples) - 1)]
        for frac in range(6):
            # SDIV truncates towards zero, while the gain shift rounds down.
            interpolated = int((a * (6 - frac) + b * frac) / 6)
            out = min(32767, max(-32768, interpolated * gain // 4))
            result.extend(struct.pack('<hh', out, out))
    return result


def machine():
    t = Thumb(b'')
    for name, source in audio.audio_code(FN, DATA, 0).items():
        raw = assemble(source, FN[name], shutter_sound.SIZES[name])
        t.uc.mem_write(FN[name], raw)
    t.uc.mem_map(STATE, 0x40000)
    t.put(STATE + 112, -1)
    t.stub(FN['get'], lambda *_: STATE)

    def cas(address, old, new, _):
        if t.word(address) != old:
            return 0
        t.put(address, new)
        return 1

    t.stub(FN['cas'], cas)
    return t


def read_card(t, data, cap=512, overcount=False):
    position = 0
    closed = []

    def read(_, dest, n, out):
        nonlocal position
        chunk = data[position:position + min(n, cap)]
        t.uc.mem_write(dest, chunk)
        t.put(out, n + 1 if overcount else len(chunk))
        position += len(chunk)
        return layout.SUCCESS

    def close(*_):
        closed.append(True)
        return layout.SUCCESS

    for addr in (audio.SET_PATH, audio.MEMSET, audio.CACHE_CLEAN, audio.CACHE_CLEAN_INVALIDATE):
        t.stub(addr, lambda *_: 0)
    t.stub(audio.OPEN, lambda *_: layout.SUCCESS)
    t.stub(audio.READ, read)
    t.stub(audio.CLOSE, close)
    return closed


class ShutterSound(unittest.TestCase):
    def test_wave_header_format_and_duration_limits(self):
        t = machine()
        for count in (0, 1, layout.MAX_DATA//2, layout.MAX_DATA//2 + 1):
            blob = wave([1234]*count)
            t.uc.mem_write(WAV, blob)
            n = t.run(WAV, len(blob), entry=FN['validate'])
            self.assertEqual(n, count*2 if 0 < count <= layout.MAX_DATA//2 else 0)
        blob = wave([0, 1])
        for i in range(44):
            bad = bytearray(blob)
            bad[i] ^= 1
            t.uc.mem_write(WAV, bytes(bad))
            self.assertEqual(t.run(WAV, len(bad), entry=FN['validate']), 0)

    def test_interpolation_gain_stereo_and_saturation(self):
        t = machine()
        rng = random.Random(181)
        cases = ([-1], [32767, -32768, -1, 0, 1, 32767],
                 [rng.randrange(-32768, 32768) for _ in range(511)])
        for samples in cases:
            t.uc.mem_write(WAV, wave(samples))
            for gain in (1, 2, 3, 4, 6, 8, 15):
                expected = reference(samples, gain)
                t.uc.mem_write(PCM + len(expected), b'guard')
                n = t.run(WAV + 44, PCM, len(samples)*2, gain, entry=FN['convert'])
                self.assertEqual(n, len(expected))
                self.assertEqual(t.uc.mem_read(PCM, n+5), expected + b'guard')

    def test_maximum_sound_and_volume_update_use_cached_samples(self):
        samples = [-32768, 32767] * (layout.MAX_DATA // 4)
        t = machine()
        closed = read_card(t, wave(samples), cap=127)
        self.assertEqual(t.run(3, entry=FN['load'], limit=1_000_000), 1)
        self.assertEqual(t.word(STATE + layout.SELECTED), 3)
        self.assertEqual(t.word(STATE + layout.BUSY), 0)
        self.assertEqual(t.word(STATE + layout.LENGTH), layout.MAX_DATA * 12)
        self.assertEqual(t.uc.mem_read(PCM, layout.MAX_DATA * 12), reference(samples, 4))
        t.put(STATE + layout.VOLUME, 2)
        self.assertEqual(t.run(entry=FN['rescale'], limit=1_000_000), 1)
        self.assertEqual(t.uc.mem_read(PCM, layout.MAX_DATA * 12), reference(samples, 8))
        self.assertEqual(closed, [True])
        self.assertEqual(t.word(STATE + layout.BUSY), 0)

    def test_invalid_cached_header_requires_reload(self):
        t = machine()
        samples = [0, -32768, 32767, 181]
        closed = read_card(t, wave(samples))
        self.assertEqual(t.run(1, entry=FN['load']), 1)
        t.put(WAV + 24, 16000)  # Same byte count, now the wrong sample rate.
        t.put(STATE + layout.VOLUME, 2)
        self.assertEqual(t.run(entry=FN['rescale']), 0)  # The mock card now returns EOF.
        self.assertEqual(closed, [True, True])
        self.assertEqual(t.word(STATE + layout.BUSY), 0)
        self.assertEqual(t.uc.mem_read(PCM, len(samples)*24), reference(samples, 4))

    def test_invalid_reads_never_overrun_buffers(self):
        for mode in ('count', 'extra', 'empty', 'truncated'):
            with self.subTest(mode=mode):
                t = machine()
                blob = wave([1] * (layout.MAX_DATA//2))
                if mode == 'extra':
                    blob += b'x'
                if mode == 'truncated':
                    blob = blob[:-1]
                if mode == 'empty':
                    blob = b''
                closed = read_card(t, blob, overcount=mode == 'count')
                t.uc.mem_write(PCM, b'preserved')
                self.assertEqual(t.run(1, entry=FN['load']), 0)
                self.assertEqual(t.word(STATE + layout.RESULT), 2 if mode == 'count' else 3)
                self.assertEqual(t.word(STATE + layout.BUSY), 0)
                self.assertEqual(t.uc.mem_read(PCM, 9), b'preserved')
                self.assertEqual(closed, [True])

    def test_invalid_lengths_never_convert(self):
        for n in (0, 1, 3, layout.MAX_DATA + 2):
            with self.subTest(n=n):
                t = machine()
                t.uc.mem_write(PCM, b'preserved')
                self.assertEqual(t.run(WAV + 44, PCM, n, 4, entry=FN['convert'], limit=2500), 0)
                self.assertEqual(t.uc.mem_read(PCM, 9), b'preserved')


def counts():
    t = machine()
    samples = [32767, -32768] * 1024
    t.uc.mem_write(WAV, wave(samples))
    count = 0

    def tick(*_):
        nonlocal count
        count += 1

    t.uc.hook_add(UC_HOOK_CODE, tick)
    t.run(WAV + 44, PCM, len(samples)*2, 8, entry=FN['convert'])
    assert t.uc.mem_read(PCM, len(samples)*24) == reference(samples, 8)
    print(f'{len(samples)} mono samples -> stereo PCM: {count} instructions')


if __name__ == '__main__':
    if '--counts' in sys.argv:
        counts()
    else:
        unittest.main()
