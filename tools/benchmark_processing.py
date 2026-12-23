"""Offline timings for deterministic, synthetic Z fc inputs. No firmware or SD card required."""
import argparse
import hashlib
from pathlib import Path
import random
import statistics
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from zfc_extensions import restore_check
from zfc_extensions.host import photo_lut
from zfc_extensions.platform.zfc_181 import STOCK_SIZE


def measure(label, repeat, run, digest):
    samples, hashes = [], set()
    for _ in range(repeat):
        start = time.perf_counter()
        result = run()
        samples.append(time.perf_counter() - start)
        hashes.add(digest(result))
    if len(hashes) != 1:
        raise RuntimeError(f'{label} returned inconsistent results')
    print(f'{label:24} {statistics.median(samples) * 1000:10.2f} ms   {hashes.pop()}', flush=True)
    return result


def sha(data):
    return hashlib.sha256(data).hexdigest()


def measure_effects(repeat):
    from zfc_extensions.host import film_grain as grain, soft_focus as soft, skin_soften as skin

    w, h = 1920, 1080
    rng = random.Random(181)
    src = rng.randbytes(w * h)
    grain_data = grain.data_blob()
    measure('Grain 1920x1080', repeat,
            lambda: grain.grain_plane(src, w, w, h, 2, 6, False, 181, grain_data), sha)

    def mist():
        out = bytearray(src)
        soft.soft_plane(out, w, h, w, soft.STYLE_WHITE, 2)
        return out

    measure('Soft 1920x1080', repeat, mist, sha)
    # A low-contrast region with occasional hard edges.
    face = src.translate(bytes([0, 255] + [100 + i % 21 for i in range(254)]))

    def portrait():
        out = bytearray(face)
        done, changed = skin.skin_soften_plane(out, w, h, w, 3, w, h, [(960, 540, 480, 540)])
        if done != 1 or not changed:
            raise RuntimeError('Skin effect skipped')
        return out

    measure('F5 face 480x540', repeat, portrait, sha)


def measure_file(repeat):
    """Include source parsing, grid resampling, both preview blocks and disk writes."""
    with tempfile.TemporaryDirectory() as folder:
        cube = Path(folder, 'check_17.cube')
        table = Path(folder, 'LUT01.YF4')
        b, g, r = np.indices((17, 17, 17), dtype=np.float64) / 16
        rows = np.stack((0.9*r + 0.1*g, 0.97*g + 0.03*b, 0.8*b + 0.2*r), axis=-1)
        cube.write_text('LUT_3D_SIZE 17\n' + ''.join('%.10f %.10f %.10f\n' % tuple(row)
                                                    for row in rows.reshape(-1, 3)), encoding='ascii')

        def file_digest(result):
            with Path(result['output']).open('rb') as f:
                return hashlib.file_digest(f, 'sha256').hexdigest()

        measure('17^3 .cube to YF4', repeat, lambda: photo_lut.build_yf4_file(cube, table), file_digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--preview', action='store_true', help='also time the MP01 + HS01 fit')
    parser.add_argument('--effects', action='store_true', help='also time film grain, soft focus and skin softening')
    parser.add_argument('--convert', action='store_true', help='time conversion from a .cube file to a YF4 file')
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    print(f'Python {sys.version.split()[0]} / NumPy {np.__version__} / median of {args.repeat}')
    if args.convert:
        measure_file(args.repeat)
    if args.effects:
        measure_effects(args.repeat)
    rng = random.Random(181)
    original = rng.randbytes(STOCK_SIZE - 2)
    modified = bytearray(original)
    ranges = []
    for offset in range(10_000, len(original) - 32, 200_000):
        ranges.append(restore_check.Range(offset, original[offset:offset + 32], 'test'))
        modified[offset:offset + 32] = bytes(32)
    modified = bytes(modified)

    def verify(original=original, modified=modified):
        result = restore_check.check_layer('synthetic', original, modified, ranges)
        if not result.ok:
            raise RuntimeError(result.problems)
        return result.changed

    measure('restore 35 MB', args.repeat, verify, str)
    del verify, original, modified

    b, g, r = np.indices((65, 65, 65), dtype=np.int32)
    grid = np.stack((910*r + 100*g, 970*g + 39*b, 830*b + 175*r), axis=-1).astype(np.uint16)
    del b, g, r
    if args.preview:
        measure('MP01 + HS01', args.repeat, lambda: photo_lut.compile_grid65_to_preview(grid),
                lambda p: sha(photo_lut.pack_mipu_block(p[0]) + photo_lut.pack_hs01_block(p[1])))
    payload = measure('YF4 64 MiB', args.repeat, lambda: photo_lut.generate_yf4_payload(grid), sha)
    table = memoryview(payload).cast('I') if sys.byteorder == 'little' else np.frombuffer(payload, dtype='<u4')
    width, height = 1920, 1080
    y = rng.randbytes(width * height)
    for fmt in (1, 2):
        uv = rng.randbytes(width * height // fmt)

        def frame():
            y_out, uv_out = bytearray(y), bytearray(uv)
            photo_lut.apply_yf4_plane(y_out, uv_out, width, height, width, width, fmt, table)
            return y_out, uv_out

        measure(f'NV{16 if fmt == 1 else 12} {width}x{height}', args.repeat, frame,
                lambda planes: sha(planes[0] + planes[1]))


if __name__ == '__main__':
    main()
