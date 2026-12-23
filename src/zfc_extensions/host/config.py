"""Host reader/writer for the unified Z fc camera settings file (ZFC/WL.CFG)."""
from operator import index
from pathlib import Path
import struct

CFG_REL_PATH = Path('ZFC') / 'WL.CFG'
CFG_CAMERA_PATH = 'A:\\ZFC\\WL.CFG'
CFG_FALLBACK_PATH = 'A:\\WL.CFG'

MAGIC = 0x46434C57  # 'WLCF'
HEADER_STRUCT = struct.Struct('<2I')
RECORD_STRUCT = struct.Struct('<6I')
HEADER_BYTES = HEADER_STRUCT.size
RECORD_BYTES = RECORD_STRUCT.size
MAX_RECORDS = 32
MAX_BYTES = HEADER_BYTES + MAX_RECORDS * RECORD_BYTES
BUF_BYTES = 800  # >= MAX_BYTES + 1, 8-byte aligned

KNOWN_TAGS = {
    0x31534C57: 'shutter-sound',
    0x32414C57: 'aspect-profiles',
    0x33475957: 'gyro-evr',
    0x314E4C57: 'nef-menu',
    0x31434657: 'af-frame-colour',
    0x31544457: 'date-stamp',
    0x31464C57: 'film-grain',
    0x4B464C57: 'fn-zebra',
    0x324D4957: 'imenu-page2',
    0x314D4957: 'imenu-page2 (page 1)',
    0x314C5057: 'photo-lut (v1)',
    0x324C5057: 'photo-lut',
    0x315A4C57: 'photo-zebra',
    0x31564C57: 'portrait-ui',
    0x31544C57: '3d-tracking',
    0x31424C57: 'bitrate-slowmo-uncap',
}


def record_checksum(tag, w0, w1, w2, w3):
    return (~(tag ^ w0 ^ w1 ^ w2 ^ w3)) & 0xFFFFFFFF


def _uint32(value):
    try:
        number = index(value)
    except TypeError:
        raise ValueError(f'Expected an integer config field, got {value!r}') from None
    if not 0 <= number <= 0xffffffff:
        raise ValueError(f'Config field is outside uint32 range: {number}')
    return number


def pack_config(records):
    if len(records) > MAX_RECORDS:
        raise ValueError(f'Too many config records: {len(records)} > {MAX_RECORDS}')
    parts = [HEADER_STRUCT.pack(MAGIC, len(records))]
    for tag, words in records.items():
        if len(words) != 4:
            raise ValueError(f'Record {tag:#x} must have 4 uint32 words')
        w0, w1, w2, w3 = map(_uint32, words)
        tag_u32 = _uint32(tag)
        parts.append(RECORD_STRUCT.pack(tag_u32, w0, w1, w2, w3, record_checksum(tag_u32, w0, w1, w2, w3)))
    return b''.join(parts)


def unpack_config(data):
    if len(data) < HEADER_BYTES:
        raise ValueError('Config file shorter than header')
    magic, count = HEADER_STRUCT.unpack_from(data, 0)
    if magic != MAGIC:
        raise ValueError(f'Unexpected config magic: {magic:#010x}')
    if count > MAX_RECORDS:
        raise ValueError(f'Config record count out of range: {count}')
    expected = HEADER_BYTES + count * RECORD_BYTES
    if len(data) != expected:
        raise ValueError(f'Config size mismatch: got {len(data)}, expected {expected}')
    out = {}
    for idx in range(count):
        tag, w0, w1, w2, w3, chk = RECORD_STRUCT.unpack_from(data, HEADER_BYTES + idx * RECORD_BYTES)
        if chk != record_checksum(tag, w0, w1, w2, w3):
            raise ValueError(f'Checksum mismatch for tag {tag:#010x}')
        if tag in out:
            raise ValueError(f'Duplicate config tag {tag:#010x}')
        out[tag] = (w0, w1, w2, w3)
    return out
