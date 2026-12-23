#!/usr/bin/env python3
"""Convert .cube LUTs to 64 MiB Z fc YF4 v1 files or verify a completed file."""
import argparse
import hashlib
from pathlib import Path
import struct
import sys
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest='action')
    convert = commands.add_parser('convert', help='write a YF4 file from a 3D .cube')
    convert.add_argument('cube', type=Path)
    convert.add_argument('output', type=Path)
    convert.add_argument('--title', help='ASCII slot title (default is the source filename stem)')
    convert.add_argument('--replace', action='store_true', help='allow replacing an existing output')
    commands.add_parser('verify', help='check v1 header, length and payload digest').add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        start = time.perf_counter()
        if args.action == 'convert':
            if args.output.suffix.lower() != '.yf4':
                parser.error('output must have a .YF4 extension')
            if args.output.exists() and not args.replace:
                parser.error('output exists, use --replace to replace it')
            result = lut.build_yf4_file(args.cube, args.output, args.title)
            print(f"Wrote {args.output} from a {result['source_size']}³ grid in {time.perf_counter() - start:.3f} s")
        digest = verify(args.output)
        print(f'Verified {args.output}  SHA-256 {digest}')
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
