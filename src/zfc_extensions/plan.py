"""Compose Z fc feature edits against stock C 1.81 EG and an aligned tail."""
from .assembly import assemble
from .patch import Edit, apply_patch
from .platform.zfc_181 import BASE, CAPACITY, STOCK_SHA256, StockImage


class Plan:
    def __init__(self, source, *, tail_base=None, card=False, resident=None, profile=None):
        from .platform import profile as camera_profile
        self.profile = profile or camera_profile.get()
        self.image = StockImage(source)
        self.source = self.image.data
        self.stock_end = BASE + len(self.source) - 2
        self.tail_base = self.stock_end if tail_base is None else tail_base
        if self.tail_base % 4:
            raise ValueError('Tail base must be aligned to four bytes')
        self.card = card
        self.resident = dict(resident or {})
        self.tail = bytearray()
        self.pools = []
        self.font_aliases = {}
        self.edits = []
        self.ram_edits = []
        self.init_functions = []
        self.features = {}

    def reclaim(self, start, end, name):
        """Register an unused stock ROM range [start, end) for reuse by alloc()."""
        if self.card or self.tail_base != self.stock_end:
            raise ValueError('Reclaimed ROM pools are only available in direct/resident EG builds')
        aligned_start = (start + 3) & ~3
        aligned_end = end & ~3
        if start < BASE or end > self.stock_end or aligned_start >= aligned_end:
            raise ValueError(f'Invalid reclaimed range {start:#x}..{end:#x}')
        for pool in self.pools:
            if not (end <= pool['raw_start'] or start >= pool['raw_end']):
                raise ValueError(f'Reclaimed range {name} overlaps {pool["name"]}')
        self.pools.append({'name': name, 'raw_start': start, 'raw_end': end,
                           'start': aligned_start, 'end': aligned_end, 'buf': bytearray()})

    @property
    def address(self):
        """The next word address for legacy tail-only users. Pool placement needs a size."""
        if self.pools:
            raise ValueError('Use emit() or assemble() to place code in a reclaimed pool')
        return self.tail_base + len(self.tail)

    def _place(self, generate, alignment):
        """Try each pool, then the tail. Only commit padding and bytes once both fit."""
        if alignment < 4 or alignment & (alignment - 1):
            raise ValueError('Alignment must be a power of two of at least four bytes')
        for pool in (*self.pools, None):
            buf = self.tail if pool is None else pool['buf']
            cursor = (self.tail_base if pool is None else pool['start']) + len(buf)
            address = (cursor + alignment - 1) & -alignment
            if pool is not None and address >= pool['end']:
                continue
            data = bytes(generate(address))
            size = (len(data) + 3) & ~3
            if pool is not None and address + size > pool['end']:
                continue
            if address + size > 1 << 32:
                raise ValueError('Allocation exceeds the 32-bit address space')
            buf.extend(bytes(address - cursor))
            buf.extend(data)
            buf.extend(bytes(size - len(data)))
            return address, data

    def alloc(self, data, *, alignment=4):
        """Place fixed bytes, including any alignment gap in the same region."""
        return self._place(lambda _: data, alignment)[0]

    def emit(self, encoder, *args, **kwargs):
        """Return (address, code). A pure encoder can be retried if a pool is too small."""
        return self._place(lambda address: encoder(address, *args, **kwargs), 4)

    def assemble(self, source, capacity):
        """Assemble Thumb code at the address that actually receives the bytes."""
        return self._place(lambda address: assemble(source, address, capacity), 4)

    def put(self, address, data):
        for pool in self.pools:
            offset = address - pool['start']
            if 0 <= offset and offset + len(data) <= len(pool['buf']):
                pool['buf'][offset:offset + len(data)] = data
                return
        offset = address - self.tail_base
        if offset < 0 or offset + len(data) > len(self.tail):
            raise ValueError('Write outside the owned code/data tail')
        self.tail[offset:offset + len(data)] = data

    def edit(self, address, replacement, name, expected=None):
        replacement = bytes(replacement)
        actual = self.image.read(address, len(replacement))
        if expected is not None and actual != expected:
            raise ValueError(f'Unexpected source instruction/data at {address:#x}: '
                             f'got {actual.hex()}, expected {expected.hex()}')
        self.edits.append(Edit(self.image.rom(address, len(replacement)) - BASE,
                               actual, replacement, name))

    def ram_edit(self, address, replacement, expected, name):
        if not self.card:
            raise ValueError(f'{name}: RAM edits exist only in SD card builds')
        replacement, expected = bytes(replacement), bytes(expected)
        if not replacement or len(replacement) != len(expected):
            raise ValueError(f'{name}: RAM edit sizes differ')
        self.ram_edits.append((address, expected, replacement, name))

    def on_load(self, function):
        if not self.card:
            raise ValueError('Load-time functions exist only in SD card builds')
        self.init_functions.append(function)

    def on_load_first(self, function):
        if not self.card:
            raise ValueError('Load-time functions exist only in SD card builds')
        self.init_functions.insert(0, function)

    def copy_table(self, address, size, patches=()):
        data = bytearray(self.image.read(address, size))
        for offset, replacement, expected in patches:
            replacement = bytes(replacement)
            if offset < 0 or not replacement or offset + len(replacement) > size:
                raise ValueError(f'Table patch outside {size}-byte table at {address:#x}')
            if expected is not None and data[offset:offset + len(replacement)] != expected:
                raise ValueError(f'Unexpected table data at {address + offset:#x}')
            data[offset:offset + len(replacement)] = replacement
        return self.alloc(bytes(data))

    def finish(self):
        if self.tail_base != self.stock_end:
            raise ValueError('A relocated tail cannot be written into the EG image')
        edits = list(self.edits)
        zero_ranges = []
        pool_summary = []
        for pool in self.pools:
            used = len(pool['buf'])
            if used:
                start = pool['start']
                edits.append(Edit(start - BASE, self.image.read(start, used),
                                  bytes(pool['buf']), f"reclaimed:{pool['name']}"))
            if pool['start'] > pool['raw_start']:
                zero_ranges.append((pool['raw_start'] - BASE, pool['start'] - pool['raw_start'],
                                    f"reclaimed-pad:{pool['name']}"))
            unused_start = pool['start'] + used
            if unused_start < pool['raw_end']:
                zero_ranges.append((unused_start - BASE, pool['raw_end'] - unused_start,
                                    f"reclaimed-unused:{pool['name']}"))
            pool_summary.append({
                'name': pool['name'],
                'start': hex(pool['raw_start']),
                'end': hex(pool['raw_end']),
                'capacity': pool['raw_end'] - pool['raw_start'],
                'used': used,
                'unused': (pool['raw_end'] - pool['raw_start']) - used,
            })
        output, report = apply_patch(
            self.source, edits, bytes(self.tail),
            expected_sha256=STOCK_SHA256, base=BASE, capacity=CAPACITY,
            zero_ranges=zero_ranges,
        )
        if pool_summary:
            report['reclaimed'] = {
                'total_capacity': sum(p['capacity'] for p in pool_summary),
                'total_used': sum(p['used'] for p in pool_summary),
                'total_unused': sum(p['unused'] for p in pool_summary),
                'pools': pool_summary,
            }
        report['features'] = self.features
        return output, report
