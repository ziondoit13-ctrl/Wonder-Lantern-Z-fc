"""Wonder Lantern Z fc: SD-card patch packager, 3-base relocator, and reference loader."""
import binascii
import hashlib
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .features.card import firmware_banner, loader as card_loader
from .plan import Plan
from .patch import write_new_files
from .platform import profile as camera_profile
from .platform.zfc_181 import BASE, SCATTER

MAGIC = b'WLCP'
FORMAT = card_loader.FORMAT
LINK_BASE = 0x20000000
CHECK_BASES = (0x31230000, 0x42460000)
ALIGN = 0x10000
DRAM_END = card_loader.CODE_HI
DRAM_ALIAS = card_loader.ALIAS
RAM_LO, RAM_HI = card_loader.RAM_LO, card_loader.RAM_HI
ABS32, MOVT = 0, 1
HEADER = struct.Struct('<4sIIIII')
SECTION = struct.Struct('<HHI')
TAIL, RELOCS, EDITS, INIT = card_loader.SECTIONS
META = 5
META_MAGIC = b'WLMD'
META_VERSION = 1
META_STRUCT = struct.Struct('<4sHHHBB I 24s32s24s')
REQUIRED = 1

BANNER = (f'Wonder Lantern Z fc - resident card loader v{card_loader.VERSION}\n'.encode('ascii') +
          b'Ported from Wonder Lantern Z30 for Nikon Z fc C 1.81\n'
          b'MIT License\0')


@dataclass
class CardEdit:
    address: int
    expected: bytes
    replacement: bytes
    relocs: list
    name: str = ''


@dataclass
class CardPatch:
    resident_id: int
    tail: bytes
    relocs: list
    edits: list = field(default_factory=list)
    init: list = field(default_factory=list)
    link_base: int = LINK_BASE
    extra: list = field(default_factory=list)


@dataclass
class Resident:
    identity: int
    image: bytes
    symbols: dict
    capabilities: dict
    report: dict = field(default_factory=dict)


def runtime_address(offset, size):
    address = BASE + offset
    source, destination, length, _ = SCATTER
    if source <= address and address + size <= source + length:
        return destination + address - source
    if BASE <= address and address + size <= DRAM_END:
        return address
    raise ValueError(f'Edit at {address:#x} lies in EG memory the camera cannot write (> {DRAM_END:#x})')


def _movt_imm(h1, h2):
    return ((h1 & 15) << 12) | (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 255)


def _set_movt_imm(h1, h2, imm):
    h1 = (h1 & ~0x040F) | ((imm >> 12) & 15) | (((imm >> 11) & 1) << 10)
    h2 = (h2 & ~0x70FF) | (((imm >> 8) & 7) << 12) | (imm & 255)
    return h1, h2


def relocate(data, relocs, delta):
    if delta % ALIGN:
        raise ValueError('Relocation delta must be a multiple of 64 KiB')
    out = bytearray(data)
    for offset, kind in relocs:
        if kind == ABS32:
            word, = struct.unpack_from('<I', out, offset)
            struct.pack_into('<I', out, offset, (word + delta) & 0xFFFFFFFF)
        elif kind == MOVT:
            h1, h2 = struct.unpack_from('<HH', out, offset)
            struct.pack_into('<HH', out, offset, *_set_movt_imm(h1, h2, (_movt_imm(h1, h2) + (delta >> 16)) & 0xFFFF))
        else:
            raise ValueError('Unknown relocation kind')
    return bytes(out)


def _is_movt(h1):
    return h1 & 0xFBF0 == 0xF2C0


def find_relocs(a, b, delta, where='tail'):
    if len(a) != len(b):
        raise ValueError(f'{where}: size differs between links')
    if a == b:
        return []
    # A large linked tail is mostly identical. Scan its difference mask in C
    # and keep the same instruction-aware checks at every changed halfword.
    if len(a) >= 4096:
        import numpy as np
        diff = (np.frombuffer(a, dtype=np.uint8) != np.frombuffer(b, dtype=np.uint8)).tobytes()
    else:
        diff = bytes(x != y for x, y in zip(a, b))
    relocs, end = [], 0
    while (i := diff.find(b'\x01', end)) >= 0:
        for k in (i & ~1, (i & ~1) - 2):
            if k < end or k + 4 > len(a) or a[k:i] != b[k:i]:
                continue
            if relocate(a[k:k + 4], [(0, ABS32)], delta) == b[k:k + 4]:
                relocs.append((k, ABS32))
                break
            h1, h2 = struct.unpack_from('<HH', a, k)
            if _is_movt(h1) and relocate(a[k:k + 4], [(0, MOVT)], delta) == b[k:k + 4]:
                relocs.append((k, MOVT))
                break
        else:
            raise ValueError(f'{where}+{i:#x}: address dependence is neither ABS32 nor MOVT')
        end = k + 4
    return relocs


def _resident_plan(source, identity, *, with_banner=True, unified_cjk=True):
    plan = Plan(source)
    functions = {}
    cjk_table = 0
    sym_entries = []
    if unified_cjk:
        from .features.menu import cjk_fonts
        cjk_table = cjk_fonts.add(plan, functions, common=True)
        font_info = plan.features['cjk_fonts']
        sym_entries.extend([
            ('cjk_font_table', cjk_table, 24 * 4),
            ('cjk_unified_font', int(font_info['unified_font'], 16), font_info['unified_size']),
        ])
    banner = plan.alloc(BANNER)
    sym_entries.append(('banner', banner, len(BANNER)))
    symbol_table = plan.alloc(card_loader.pack_symbol_table(sym_entries))
    loader_f = card_loader.add(plan, identity, cjk_font_table=cjk_table, symbol_table=symbol_table, debug_cell=0)
    if with_banner:
        firmware_banner.add(plan)
    symbols = dict(
        cjk_font_table=cjk_table,
        banner=banner,
        symbol_table=symbol_table,
        loader_info=int(plan.features['card_loader']['info'], 16),
    )
    return plan, symbols, loader_f


def _capabilities():
    prof = camera_profile.get()
    p = card_loader.paths(prof)
    return dict(
        format=FORMAT, loader_version=card_loader.VERSION, host_firmware=prof.firmware,
        model=prof.model, card_dir=prof.card_dir, resident_name=prof.resident_name,
        sections=list(card_loader.SECTIONS),
        init_abi=card_loader.INIT_ABI, info_fields=list(card_loader.INFO_FIELDS),
        universal_patch=True, unified_cjk=True,
        safe_mode_skip=p.SKIP_PATH[:-1].decode(),
        code=[hex(prof.code[0]), hex(prof.code[1])],
        ram=[hex(prof.ram[0]), hex(prof.ram[1])],
    )


def build_resident(source, *, with_banner=True, unified_cjk=True):
    plan, _, _ = _resident_plan(source, 0, with_banner=with_banner, unified_cjk=unified_cjk)
    identity = binascii.crc32(
        bytes(plan.tail)
        + b''.join(struct.pack('<I', p['start']) + bytes(p['buf']) for p in plan.pools)
        + b''.join(struct.pack('<I', e.offset) + e.replacement for e in plan.edits))
    plan, symbols, _ = _resident_plan(source, identity, with_banner=with_banner, unified_cjk=unified_cjk)
    image, report = plan.finish()
    capabilities = _capabilities()
    capabilities['unified_cjk'] = bool(unified_cjk)
    report.update(card_resident=True, resident_id=hex(identity), banner=BANNER[:-1].decode(),
                  resident_symbols={k: hex(v) for k, v in symbols.items()},
                  capabilities=capabilities)
    return Resident(identity, image, symbols, capabilities, report)


def _resident_info(image, symbols):
    """Cross-check the ABI table actually used by the resident loader."""
    from .platform.fonts import FONT_COUNT

    def offset(address, size):
        pos = address - BASE
        if pos < 0 or pos % 4 or pos + size > len(image) - 2:
            raise ValueError(f'Resident symbol at {address:#x} is outside the aligned EG body')
        return pos

    fmt = struct.Struct(f'<{len(card_loader.INFO_FIELDS)}I')
    pos = offset(symbols['loader_info'], fmt.size)
    info = dict(zip(card_loader.INFO_FIELDS, fmt.unpack_from(image, pos)))
    if info['abi'] != card_loader.INIT_ABI or info['size'] < fmt.size:
        raise ValueError('Incompatible resident loader ABI')
    if info['symbols'] != symbols['symbol_table'] or info['cjk_font_table'] != symbols['cjk_font_table']:
        raise ValueError('Resident symbol addresses do not match the EG loader')
    offset(info['symbols'], 4)
    if info['cjk_font_table']:
        offset(info['cjk_font_table'], 4 * FONT_COUNT)
    return info


def load_resident(image_path, report_path):
    report = json.loads(Path(report_path).read_text(encoding='utf-8'))
    if not isinstance(report, dict) or report.get('card_resident') is not True:
        raise ValueError(f'{report_path} is not a resident EG report')
    capabilities = report.get('capabilities')
    if not isinstance(capabilities, dict) or capabilities.get('format') != FORMAT:
        raise ValueError('Resident EG has an incompatible loader format')
    expected = _capabilities()
    for key in ('model', 'host_firmware', 'init_abi'):
        if key in capabilities and capabilities[key] != expected[key]:
            raise ValueError(f'Incompatible resident {key}')
    try:
        identity = int(report['resident_id'], 16)
        symbols = {k: int(v, 16) for k, v in report['resident_symbols'].items()}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f'{report_path} has an invalid resident ID or symbol table') from exc
    if not {'cjk_font_table', 'symbol_table', 'loader_info'} <= symbols.keys():
        raise ValueError(f'{report_path} is missing required resident symbols')
    image = Path(image_path).read_bytes()
    if hashlib.sha256(image).hexdigest() != report.get('sha256'):
        raise ValueError(f'{image_path} does not match {report_path}')
    if _resident_info(image, symbols)['resident_id'] != identity:
        raise ValueError('Resident ID does not match the EG loader')
    return Resident(identity, image, symbols, capabilities, report)


def _check_overlaps(edits):
    end = 0
    for edit in sorted(edits, key=lambda e: e.address):
        if edit.address < end:
            raise ValueError(f'{edit.name}: overlaps another edit')
        end = edit.address + len(edit.expected)


def link_plans(first, second, third, resident, universal=False, name='tail'):
    for attr in ('edits', 'ram_edits', 'init_functions'):
        if len({len(getattr(plan, attr)) for plan in (first, second, third)}) != 1:
            raise ValueError(f'{attr} count differs between links')
    delta = CHECK_BASES[0] - LINK_BASE
    moved = CHECK_BASES[1] - LINK_BASE
    tail_relocs = find_relocs(first.tail, second.tail, delta, name)
    edits = []
    for edit, other, check in zip(first.edits, second.edits, third.edits):
        if any((e.offset, e.expected, e.name) != (edit.offset, edit.expected, edit.name) for e in (other, check)):
            raise ValueError('Edits differ between links')
        if not edit.expected or len(edit.expected) != len(edit.replacement):
            raise ValueError(f'{edit.name}: invalid edit size')
        relocs = find_relocs(edit.replacement, other.replacement, delta, edit.name)
        start, expected = edit.offset, edit.expected
        if resident.image[start:start + len(expected)] != expected:
            takeover = (start == card_loader.IMU_SITE - BASE and len(expected) == len(card_loader.IMU_STOCK))
            if not takeover:
                raise ValueError(f'{edit.name}: the resident firmware changed these bytes at {BASE + start:#x}')
            expected = resident.image[start:start + len(expected)]
        edits.append(CardEdit(runtime_address(edit.offset, len(expected)), expected,
                              edit.replacement, relocs, edit.name))
    for item, other, check in zip(first.ram_edits, second.ram_edits, third.ram_edits):
        address, expected, replacement, what = item
        if not expected or len(expected) != len(replacement):
            raise ValueError(f'{what}: invalid RAM edit size')
        if any(e[:2] != (address, expected) or e[3] != what for e in (other, check)):
            raise ValueError('RAM edits differ between links')
        edits.append(CardEdit(address, expected, replacement,
                              find_relocs(replacement, other[2], delta, what), what))
    init = []
    for a, b, c in zip(first.init_functions, second.init_functions, third.init_functions):
        offset = (a & ~1) - LINK_BASE
        if (b & ~1) - CHECK_BASES[0] != offset or (c & ~1) - CHECK_BASES[1] != offset:
            raise ValueError('Load-time functions differ between links')
        if offset % 2 or not 0 <= offset < len(first.tail):
            raise ValueError('Load-time function outside the tail')
        init.append(offset)
    if relocate(first.tail, tail_relocs, delta) != second.tail:
        raise ValueError('Tail relocations do not reproduce the second link')
    if relocate(first.tail, tail_relocs, moved) != third.tail:
        raise ValueError('Tail relocations do not reproduce the third link')
    third_edits = [e.replacement for e in third.edits] + [r[2] for r in third.ram_edits]
    for edit, other in zip(edits, third_edits):
        if relocate(edit.replacement, edit.relocs, moved) != other:
            raise ValueError(f'{edit.name}: relocations do not reproduce the third link')
    _check_overlaps(edits)
    patch = CardPatch(0 if universal else resident.identity, bytes(first.tail), tail_relocs, edits, init)
    return patch, dict(
        tail_bytes=len(patch.tail), tail_relocs=len(tail_relocs),
        edits=len(edits), ram_edits=len(first.ram_edits), init_functions=len(init),
        edit_relocs=sum(len(e.relocs) for e in edits), universal=bool(universal),
    )


def _words(values):
    return b''.join(struct.pack('<I', v) for v in values)


def _reloc_words(relocs):
    return _words((kind << 28) | offset for offset, kind in relocs)


def _section(kind, payload, flags=REQUIRED):
    if len(payload) % 4:
        raise ValueError('Section payloads are word aligned')
    return SECTION.pack(kind, flags, len(payload)) + payload


def _validate_relocs(relocs, limit):
    end = 0
    for offset, kind in relocs:
        if kind not in (ABS32, MOVT) or offset % 2 or offset < end or offset + 4 > limit:
            raise ValueError('Bad, unsorted or overlapping relocation')
        end = offset + 4


def _validate_patch(patch):
    if not 0 <= patch.resident_id <= 0xFFFFFFFF:
        raise ValueError('Resident identifier must be a 32-bit word')
    if not 0 <= patch.link_base <= 0xFFFFFFFF or patch.link_base + len(patch.tail) > 1 << 32:
        raise ValueError('Linked tail exceeds 32-bit address space')
    if patch.link_base % ALIGN:
        raise ValueError('Link base must be 64 KiB aligned')
    if any(o % 2 or not 0 <= o < len(patch.tail) for o in patch.init):
        raise ValueError('Bad load-time function offset')
    _validate_relocs(patch.relocs, len(patch.tail))
    _check_overlaps(patch.edits)
    for edit in patch.edits:
        size = len(edit.expected)
        if not 0 < size <= 0xffff or size != len(edit.replacement):
            raise ValueError('Edit data must be nonempty, equal in length and fit the card format')
        target_address(edit.address, size)
        _validate_relocs(edit.relocs, size)


def pack(patch):
    _validate_patch(patch)
    if len(patch.tail) % 4:
        raise ValueError('Tail must be word aligned')
    edits = bytearray(struct.pack('<I', len(patch.edits)))
    for edit in patch.edits:
        size = len(edit.expected)
        edits += struct.pack('<IHH', edit.address, size, len(edit.relocs))
        edits += edit.expected + edit.replacement + bytes((-2 * size) % 4)
        edits += _reloc_words(edit.relocs)
    body = _section(TAIL, patch.tail) + _section(RELOCS, _reloc_words(patch.relocs)) + _section(EDITS, bytes(edits))
    if patch.init:
        body += _section(INIT, _words(patch.init))
    for kind, flags, payload in patch.extra:
        if kind in card_loader.SECTIONS:
            raise ValueError(f'Duplicate section {kind}')
        body += _section(kind, payload, flags)
    if len(body) > card_loader.MAX_BODY:
        raise ValueError('Card patch exceeds loader capacity')
    return HEADER.pack(MAGIC, FORMAT, patch.resident_id, patch.link_base, len(body), binascii.crc32(body)) + body


def _relocs(data, offset, count):
    if offset + count * 4 > len(data):
        raise ValueError('Truncated relocation records')
    relocs = []
    for i in range(count):
        word, = struct.unpack_from('<I', data, offset + 4 * i)
        reloc = (word & 0x0FFFFFFF, word >> 28)
        relocs.append(reloc)
    return relocs, offset + 4 * count


def _edits(payload):
    if len(payload) < 4:
        raise ValueError('Truncated edit count')
    count, = struct.unpack_from('<I', payload, 0)
    at, edits = 4, []
    for _ in range(count):
        if at + 8 > len(payload):
            raise ValueError('Truncated edit record')
        address, length, nrel = struct.unpack_from('<IHH', payload, at)
        at += 8
        expected = payload[at:at + length]
        replacement = payload[at + length:at + 2 * length]
        at += 2 * length + (-2 * length) % 4
        if not length or len(replacement) != length or at > len(payload):
            raise ValueError('Bad edit record')
        relocs, at = _relocs(payload, at, nrel)
        edits.append(CardEdit(address, bytes(expected), bytes(replacement), relocs))
    if at != len(payload):
        raise ValueError('Trailing edit data')
    return edits


def parse(blob, known=card_loader.SECTIONS):
    if len(blob) < HEADER.size:
        raise ValueError('Truncated card patch')
    magic, fmt, ident, link, size, crc = HEADER.unpack_from(blob)
    if magic != MAGIC or fmt != FORMAT:
        raise ValueError('Not a card patch of this format')
    if size > card_loader.MAX_BODY:
        raise ValueError('Card patch exceeds loader capacity')
    body = blob[HEADER.size:]
    if len(body) != size or binascii.crc32(body) != crc:
        raise ValueError('Card patch damaged')
    at, sections, seen = 0, [], set()
    while at < len(body):
        if at + SECTION.size > len(body):
            raise ValueError('Truncated section')
        kind, flags, length = SECTION.unpack_from(body, at)
        payload = body[at + SECTION.size:at + SECTION.size + length]
        if length % 4 or len(payload) != length:
            raise ValueError('Bad section length')
        if kind in card_loader.SECTIONS:
            if kind in seen:
                raise ValueError(f'Duplicate section {kind}')
            seen.add(kind)
        sections.append((kind, flags, payload))
        at += SECTION.size + length
    if not sections or sections[0][0] != TAIL:
        raise ValueError('The tail section must come first')
    patch = CardPatch(ident, bytes(sections[0][2]), [], link_base=link)
    for kind, flags, payload in sections[1:]:
        if kind == RELOCS and kind in known:
            patch.relocs, _ = _relocs(payload, 0, len(payload) // 4)
        elif kind == EDITS and kind in known:
            patch.edits = _edits(payload)
        elif kind == INIT and kind in known:
            patch.init = list(struct.unpack(f'<{len(payload) // 4}I', payload))
        elif kind == TAIL or flags & REQUIRED:
            raise ValueError(f'Section {kind} needs a newer resident loader')
        else:
            patch.extra.append((kind, flags, bytes(payload)))
    _validate_patch(patch)
    return patch


def target_address(address, size):
    if BASE <= address and address + size <= DRAM_END:
        return address + DRAM_ALIAS
    if RAM_LO <= address and address + size <= RAM_HI:
        return address
    raise ValueError(f'Target {address:#x}..{address + size:#x} is outside writable memory')


def load(blob, resident_id, tail_base, read_mem, write_mem):
    """Reference loader with additional host-side layout checks before any write."""
    patch = parse(blob)
    if patch.resident_id not in (0, resident_id):
        raise ValueError('Wrong resident firmware id')
    if tail_base % ALIGN:
        raise ValueError('Tail base must be 64 KiB aligned')
    if not 0 <= tail_base <= 0xFFFFFFFF or tail_base + len(patch.tail) > 1 << 32:
        raise ValueError('Loaded tail exceeds 32-bit address space')
    delta = (tail_base - patch.link_base) & 0xFFFFFFFF
    # Preflight every edit before writing a single byte
    plans = []
    for edit in patch.edits:
        dst = target_address(edit.address, len(edit.expected))
        if patch.tail and dst < tail_base + len(patch.tail) and tail_base < dst + len(edit.expected):
            raise ValueError('Edit overlaps the loaded card tail')
        actual = read_mem(dst, len(edit.expected))
        if actual != edit.expected:
            raise ValueError(f'Memory differs at {edit.address:#x}: expected {edit.expected.hex()}, got {actual.hex()}')
        plans.append((dst, relocate(edit.replacement, edit.relocs, delta)))
    relocated_tail = relocate(patch.tail, patch.relocs, delta)
    write_mem(tail_base, relocated_tail)
    for dst, data in plans:
        write_mem(dst, data)
    return patch, relocated_tail


def build_card(source, preset, resident, *, ready_banner=True, universal=False, menu_tab=False):
    from .build import build
    links, reports = {}, {}
    for base in (LINK_BASE,) + CHECK_BASES:
        plan, rep = build(source, preset, card=True, tail_base=base, resident=resident.symbols,
                          ready_banner=ready_banner, menu_tab=menu_tab, resident_id=resident.identity)
        links[base], reports[base] = plan, rep
    first, second, third = (links[b] for b in (LINK_BASE,) + CHECK_BASES)
    report = reports[LINK_BASE]
    patch, summary = link_plans(first, second, third, resident, universal)
    report.update(card=summary)
    return patch, report


def write_kit(source, preset, output_dir, *, patch_only=False, ready_banner=True, universal=False,
              with_banner=True, menu_tab=False):
    from . import restore_check
    prof = camera_profile.get()
    out = Path(output_dir)
    res_bin = out / prof.resident_name
    res_json = out / (Path(prof.resident_name).stem + '.json')
    patch_dir = out / prof.card_dir
    patch_file = patch_dir / 'WL.PATCH'
    patch_json = patch_dir / 'WL.PATCH.json'
    for path in (patch_file, patch_json) + (() if patch_only else (res_bin, res_json)):
        if path.exists():
            raise FileExistsError(f'Refusing to overwrite existing {path}')
    if patch_only:
        for path in (res_bin, res_json):
            if not path.is_file():
                raise FileNotFoundError(f'--patch-only requires an existing resident image and report, missing {path}')
        resident = load_resident(res_bin, res_json)
    else:
        resident = build_resident(source, with_banner=with_banner)
    patch, report = build_card(source, preset, resident, ready_banner=ready_banner, universal=universal,
                               menu_tab=menu_tab)
    blob = pack(patch)
    # Mandatory two-layer reverse-restore verification BEFORE writing any files!
    checks = restore_check.verify_kit(source, resident.image, resident.report, blob, resident.identity)
    bad = [r for r in checks if not r.ok]
    if bad:
        raise ValueError('Reverse-restore check failed: ' + '; '.join(p for r in bad for p in r.problems))
    report['patch_sha256'] = hashlib.sha256(blob).hexdigest()
    report['patch_bytes'] = len(blob)
    report['restore_check'] = [r.describe() for r in checks]
    files = []
    if not patch_only:
        files.extend(((res_json, json.dumps(resident.report, indent=2).encode()), (res_bin, resident.image)))
    files.extend(((patch_json, json.dumps(report, indent=2).encode()), (patch_file, blob)))
    write_new_files(files)
    return resident, patch, report, checks
