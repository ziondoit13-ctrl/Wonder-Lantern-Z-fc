#!/usr/bin/env python3
"""Convert .cube LUTs to 64 MiB Z fc YF4 v1 files or verify a completed file."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import os
from pathlib import Path
import struct
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from zfc_extensions.host import photo_lut as lut


def verify(path):
    with path.open('rb') as src:
        header = src.read(lut.YF4_HEADER_BYTES)
        if len(header) != lut.YF4_HEADER_BYTES or struct.unpack_from('<4I', header) != (
                lut.YF4_MAGIC, 1, lut.YF4_HEADER_BYTES, lut.YF4_PAYLOAD_BYTES):
            raise ValueError('Expected a 512-byte ZYF4 v1 header for a 64 MiB table')
        digest = hashlib.sha256()
        length = 0
        while block := src.read(1 << 20):
            digest.update(block)
            length += len(block)
        if length != lut.YF4_PAYLOAD_BYTES:
            raise ValueError(f'Incorrect payload length ({length} bytes)')
        if digest.digest() != header[16:48]:
            raise ValueError('YF4 payload SHA-256 mismatch')
        return digest.hexdigest()


def _limit_blas():
    # Each worker fits many small 62x62 systems. Keep explicit user settings.
    for name in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
        os.environ.setdefault(name, '1')


def _convert_slot(pair):
    source, destination = pair
    report = lut.build_yf4_file(source, destination)
    digest = verify(destination)
    if digest != report['payload_sha256']:
        raise ValueError(f'{destination.name} changed after conversion')
    return digest


def build_slots(cubes, output, first_slot=1, jobs=2):
    """Publish a new slot directory only after every table has passed verification."""
    output = Path(output)
    cubes = [Path(cube) for cube in cubes]
    if not cubes or first_slot < 1 or first_slot + len(cubes) - 1 > lut.LUT_SLOTS:
        raise ValueError(f'Batch must fit slots 1..{lut.LUT_SLOTS}')
    if jobs < 1:
        raise ValueError('jobs must be positive')
    if os.path.lexists(output):
        raise FileExistsError(f'Choose a new batch output directory, {output} already exists')
    for cube in cubes:
        if not cube.is_file():
            raise FileNotFoundError(f'Input file missing at {cube}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.yf4-batch-') as tmp:
        staged = Path(tmp) / 'LUT'
        staged.mkdir()
        pairs = [(cube, staged / lut.slot_filename(slot))
                 for slot, cube in enumerate(cubes, start=first_slot)]
        workers = min(jobs, len(pairs))
        if workers == 1:
            digests = list(map(_convert_slot, pairs))
        else:
            with ProcessPoolExecutor(max_workers=workers, initializer=_limit_blas) as executor:
                digests = list(executor.map(_convert_slot, pairs))
        if os.path.lexists(output):
            raise FileExistsError(f'Output was created during conversion at {output}')
        staged.rename(output)
        return [(src, output / dst.name, digest) for (src, dst), digest in zip(pairs, digests)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest='action')
    convert = commands.add_parser('convert', help='write a YF4 file from a 3D .cube')
    convert.add_argument('cube', type=Path)
    convert.add_argument('output', type=Path)
    convert.add_argument('--title', help='ASCII slot title (default is the source filename stem)')
    convert.add_argument('--replace', action='store_true', help='allow replacing an existing output')
    batch = commands.add_parser('batch', help='convert in order to slots in a new directory')
    batch.add_argument('cubes', nargs='+', type=Path, help='.cube files in slot order')
    batch.add_argument('--output', required=True, type=Path, help='new directory for LUT01.YF4, LUT02.YF4, ...')
    batch.add_argument('--start-slot', type=int, default=1, help='first slot (default 1)')
    batch.add_argument('--jobs', type=int, default=2, help='parallel conversions (default 2, use 1 for low memory)')
    commands.add_parser('verify', help='check v1 header, length and payload digest').add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        start = time.perf_counter()
        if args.action == 'batch':
            results = build_slots(args.cubes, args.output, args.start_slot, args.jobs)
            for src, dst, digest in results:
                print(f'{src} -> {dst}  payload SHA-256 {digest}')
            print(f'Verified {len(results)} files in {time.perf_counter() - start:.3f} s')
            return
        if args.action == 'convert':
            if args.output.suffix.lower() != '.yf4':
                parser.error('output must have a .YF4 extension')
            if args.output.exists() and not args.replace:
                parser.error('output exists, use --replace to replace it')
            result = lut.build_yf4_file(args.cube, args.output, args.title)
            print(f"Wrote {args.output} from a {result['source_size']}³ grid in {time.perf_counter() - start:.3f} s")
        digest = verify(args.output)
        print(f'Verified {args.output}  payload SHA-256 {digest}')
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
