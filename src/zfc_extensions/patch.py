"""Checked equal-length edits and aligned code append with fresh EG CRC-16."""
import binascii
import hashlib
from dataclasses import dataclass
from .platform.zfc_181 import sha256


@dataclass(frozen=True)
class Edit:
    offset: int
    expected: bytes
    replacement: bytes
    name: str


def apply_patch(source, edits, append, *, expected_sha256, base, capacity, zero_ranges=()):
    source = bytes(source)
    append = bytes(append)
    source_hash = sha256(source)
    if source_hash != expected_sha256:
        raise ValueError('Source SHA-256 mismatch')
    if len(source) < 4 or binascii.crc_hqx(source, 0):
        raise ValueError('Source CRC mismatch')
    start = len(source) - 2
    if append and (start % 4 or len(append) % 4):
        raise ValueError('Appended code must be aligned to four bytes')
    if len(source) + len(append) > capacity:
        raise ValueError('Payload exceeds region capacity')
    ordered = sorted(edits, key=lambda e: e.offset)
    ordered_zeros = sorted(zero_ranges, key=lambda z: z[0])
    spans = []
    for edit in ordered:
        if not edit.expected or len(edit.expected) != len(edit.replacement):
            raise ValueError('Edits must be nonempty and equal in length')
        if edit.offset < 0 or edit.offset + len(edit.expected) > start:
            raise ValueError('Edits overlap or cross the source payload boundary')
        if source[edit.offset:edit.offset + len(edit.expected)] != edit.expected:
            raise ValueError(f'Expected bytes mismatch at {edit.offset:#x}')
        spans.append((edit.offset, edit.offset + len(edit.expected)))
    for offset, size, _name in ordered_zeros:
        if size <= 0 or offset < 0 or offset + size > start:
            raise ValueError('Zero ranges must be nonempty and within the source payload')
        spans.append((offset, offset + size))
    spans.sort()
    end = 0
    for lo, hi in spans:
        if lo < end:
            raise ValueError('Edits overlap or cross the source payload boundary')
        end = hi
    output = bytearray(len(source) + len(append))
    body = memoryview(output)[:-2]
    body[:start] = memoryview(source)[:-2]
    body[start:] = append
    for edit in ordered:
        output[edit.offset:edit.offset + len(edit.expected)] = edit.replacement
    for offset, size, _name in ordered_zeros:
        output[offset:offset + size] = bytes(size)
    output[-2:] = binascii.crc_hqx(body, 0).to_bytes(2, 'big')
    if binascii.crc_hqx(output, 0):
        raise ValueError('Output CRC mismatch')

    normal_edits, reclaimed_writes = [], []
    for e in ordered:
        if e.name.startswith('reclaimed:'):
            reclaimed_writes.append({
                'name': e.name, 'offset': hex(e.offset), 'size': len(e.expected),
                'expected_sha256': hashlib.sha256(e.expected).hexdigest(),
                'replacement_sha256': hashlib.sha256(e.replacement).hexdigest(),
            })
        else:
            normal_edits.append({
                'name': e.name, 'offset': hex(e.offset), 'size': len(e.expected),
                'expected_hex': e.expected.hex(), 'replacement_hex': e.replacement.hex(),
            })
    report = {
        'source_sha256': source_hash, 'sha256': sha256(output),
        'size': len(output), 'crc_residue': 0,
        'append_address': hex(base + start), 'append_length': len(append),
        'offset_space': 'decoded_eg_module',
        'edits': normal_edits,
    }
    if reclaimed_writes:
        report['reclaimed_writes'] = reclaimed_writes
    if ordered_zeros:
        report['zeroed_ranges'] = [
            {'name': name, 'offset': hex(offset), 'size': size}
            for offset, size, name in ordered_zeros
        ]
    return bytes(output), report


def write_new_files(files):
    """Create a build's artifacts exclusively and undo partial writes on failure."""
    created = []
    try:
        for path, content in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as output:
                created.append(path)
                if output.write(content) != len(content):
                    raise OSError(f'Incomplete write to {path}')
    except BaseException:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise
