"""Independent two-layer reverse-restore check for Nikon Z fc builds.

Layer 1 (resident): Stock Z_fc_0181.bin EG -> EG198581.BIN
Layer 2 (card):     Resident EG code (DRAM alias) & scatter RAM -> after loading ZFC/WL.PATCH
"""
import binascii
from dataclasses import dataclass, field
import hashlib

from . import card
from .platform import profile as camera_profile


@dataclass
class Range:
    start: int
    expected: bytes
    owner: str = ''


@dataclass
class Result:
    layer: str
    ranges: int = 0
    changed: int = 0
    problems: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.problems

    def describe(self):
        state = 'OK' if self.ok else f'{len(self.problems)} problem(s)'
        return f'{self.layer}: {self.ranges} declared edits, {self.changed} bytes changed: {state}'


def check_layer(layer, original, modified, ranges, start=0, limit=20):
    result = Result(layer, ranges=len(ranges))
    if len(original) != len(modified):
        result.problems.append(f'{layer}: sizes differ ({len(original)} / {len(modified)})')
        return result
    import numpy as np
    # One byte per offset, even on a wholly different image. Never allocate an
    # unbounded array of mismatch offsets just to print the first few.
    before = np.frombuffer(original, dtype=np.uint8)
    changed = before != np.frombuffer(modified, dtype=np.uint8)
    result.changed = int(np.count_nonzero(changed))
    restored = bytearray(modified)
    last_end = 0
    for r in sorted(ranges, key=lambda r: r.start):
        lo = r.start - start
        hi = lo + len(r.expected)
        if lo < 0 or hi > len(original):
            result.problems.append(f'{r.owner} edit at {r.start:#x} is outside checked window')
            continue
        if hi == lo:
            result.problems.append(f'{r.owner} edit at {r.start:#x} is empty')
            continue
        if lo < last_end:
            result.problems.append(f'{r.owner} edit at {r.start:#x} overlaps another declared edit')
        last_end = max(last_end, hi)
        if original[lo:hi] != r.expected:
            result.problems.append(f'{r.owner} edit at {r.start:#x} expects bytes the layer below does not hold')
        changed[lo:hi] = False
        restored[lo:hi] = r.expected
    undeclared = int(np.count_nonzero(changed))
    pos = 0
    for _ in range(min(undeclared, limit)):
        pos += int(changed[pos:].argmax())
        result.problems.append(f'undeclared write at {start + pos:#x}: {original[pos]:#04x} -> {modified[pos]:#04x}')
        pos += 1
    if undeclared > limit:
        result.problems.append(f'... {undeclared - limit} more undeclared bytes')
    del changed
    if restored != original:
        bad = int((before != np.frombuffer(restored, dtype=np.uint8)).argmax())
        result.problems.append(f'restoring declared edits does not match layer below (first at {start + bad:#x})')
    return result


def check_resident(stock, resident_image, report):
    """Validate the output itself as well as reversing the declared body edits."""
    ranges, problems = [], []
    size = len(stock) - 2
    if 'size' in report and report['size'] != len(resident_image):
        problems.append('resident size does not match report')
    if 'sha256' in report and hashlib.sha256(resident_image).hexdigest() != report['sha256']:
        problems.append('resident SHA-256 does not match report')
    if 'source_sha256' in report and hashlib.sha256(stock).hexdigest() != report['source_sha256']:
        problems.append('stock SHA-256 does not match report')
    if 'crc_residue' in report and (report['crc_residue'] != 0 or binascii.crc_hqx(resident_image, 0)):
        problems.append('resident CRC mismatch')
    for e in report.get('edits', []):
        offset = int(e['offset'], 16)
        expected = bytes.fromhex(e['expected_hex'])
        owner = f"resident {e['name']}"
        ranges.append(Range(offset, expected, owner))
        if e.get('size', len(expected)) != len(expected):
            problems.append(f'{owner}: invalid size at {offset:#x}')
        if 'replacement_hex' in e:
            replacement = bytes.fromhex(e['replacement_hex'])
            if len(replacement) != len(expected) or resident_image[offset:offset + len(expected)] != replacement:
                problems.append(f'{owner}: replacement bytes at {offset:#x} do not match report')
    for key in ('reclaimed_writes', 'zeroed_ranges'):
        for e in report.get(key, []):
            offset, length = int(e['offset'], 16), e['size']
            owner = f"resident {e['name']}"
            if offset < 0 or length <= 0 or offset + length > size:
                problems.append(f'{owner}: invalid range at {offset:#x}')
                continue
            expected = stock[offset:offset + length]
            actual = resident_image[offset:offset + length]
            if key == 'zeroed_ranges':
                if actual != bytes(length):
                    problems.append(f'{owner}: bytes at {offset:#x} were not zeroed')
            else:
                if hashlib.sha256(expected).hexdigest() != e['expected_sha256']:
                    problems.append(f'{owner}: stock bytes at {offset:#x} do not match recorded hash')
                if hashlib.sha256(actual).hexdigest() != e['replacement_sha256']:
                    problems.append(f'{owner}: replacement bytes at {offset:#x} do not match recorded hash')
            ranges.append(Range(offset, expected, owner))
    res = check_layer('resident', memoryview(stock)[:size], memoryview(resident_image)[:size], ranges)
    res.problems[:0] = problems
    return res


class Memory:
    def __init__(self, resident_image, tail_bases=(), profile=None):
        prof = profile or camera_profile.get()
        self.code_lo = prof.base + prof.alias
        self.code = bytearray(resident_image[:prof.code[1] - prof.base])
        source, destination, length, _ = prof.scatter
        self.ram_lo = destination
        self.ram = bytearray(resident_image[source - prof.base:source - prof.base + length])
        self.tails = {base: bytearray() for base in tail_bases}

    def _where(self, address, size):
        if self.code_lo <= address and address + size <= self.code_lo + len(self.code):
            return self.code, address - self.code_lo
        if self.ram_lo <= address and address + size <= self.ram_lo + len(self.ram):
            return self.ram, address - self.ram_lo
        raise ValueError(f'Access at {address:#x}..{address + size:#x} outside resident memory')

    def read(self, address, size):
        buf, off = self._where(address, size)
        return bytes(buf[off:off + size])

    def write(self, address, data):
        if address in self.tails:
            self.tails[address] = bytearray(data)
            return
        buf, off = self._where(address, len(data))
        buf[off:off + len(data)] = data


def verify_kit(stock, resident_image, resident_report, patch_blob, resident_id):
    prof = camera_profile.get()
    try:
        res_check = check_resident(stock, resident_image, resident_report)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Invalid resident edit or memory range in the JSON report') from exc
    tail_base = 0xD0000000
    mem = Memory(resident_image, tail_bases=(tail_base,), profile=prof)
    orig_code = bytes(mem.code)
    orig_ram = bytes(mem.ram)
    patch, _ = card.load(patch_blob, resident_id, tail_base, mem.read, mem.write)
    code_ranges, ram_ranges = [], []
    for edit in patch.edits:
        if prof.code[0] <= edit.address < prof.code[1]:
            code_ranges.append(Range(edit.address, edit.expected, edit.name))
        else:
            ram_ranges.append(Range(edit.address, edit.expected, edit.name))
    code_check = check_layer('card:code', orig_code, mem.code, code_ranges, start=prof.base)
    ram_check = check_layer('card:ram', orig_ram, mem.ram, ram_ranges, start=prof.scatter[1])
    return [res_check, code_check, ram_check]
