"""Resident SD card loader v2.5 for Nikon Z fc C 1.81 (A:\\ZFC\\WL.PATCH).

Hooks Z fc's stock IMU task at 0x10219842 (halfword-aligned, 10-byte window):
  0x10219842: bl 0x1021911c    ; accel_read
  0x10219846: cmp r0, #1
  0x10219848: bne 0x102197b6   ; imu_failure
  0x1021984A: ldr r0, [r4, #4] ; displaced 2-byte instruction, replayed on success
  0x1021984C: ...              ; imu_success

Supports exFAT (A:\\ZFC\\WL.PATCH), FAT32 8.3 fallbacks (WL~1.PAT / WL.PAT),
safe-mode skip sentinel (A:\\ZFC\\WL.SKIP), diagnostic log (A:\\ZFC\\WL.LOG),
CRC-32 + original-byte preflight, SMP IPI peer-core parking, DRAM alias
(0xCC400000) patching for 0x10020000..0x106FFFFF, main RAM patching, and
ABI v2 INFO service table for recursive .PAT loading.
"""
import struct
from types import SimpleNamespace

from ...assembly import assemble, constant, invoke, jump
from ...platform import profile as camera_profile

MAGIC = 0x50434C57          # 'WLCP'
FORMAT = 2
VERSION = '2.5'
VERSION_CODE = 0x0205
SECTIONS = (1, 2, 3, 4)     # TAIL, RELOCS, EDITS, INIT
INIT_ABI = 2
INFO_FIELDS = (
    'abi', 'size', 'sync', 'cell', 'pool_alloc', 'pool_free',
    'version_code', 'resident_id', 'cjk_font_table', 'crc32',
    'apply_edits', 'load_file', 'symbols', 'debug_cell',
)
MAX_BODY = 0x00800000       # 8 MiB
START, EVERY, LIMIT = 10, 10, 600
RETRY_UNTIL = 60
DONE = 0x8000
PEER_WAIT_SPINS = 0x00200000  # bounded peer-park wait (~15-50 ms on Cortex-A7; normal IPI < 5 us)
PEER_PARK_SPINS = 0x01000000  # bounded peer-side wait (~120-400 ms; prevents peer deadlock if caller stalls)

RESULTS = {
    1: 'loaded', 2: 'no file', 3: 'read failed', 4: 'bad file', 5: 'other resident firmware',
    6: 'no memory', 7: 'CRC mismatch', 8: 'bad structure', 9: 'memory differs from the patch',
    10: 'close failed', 11: 'cache sync failed (nothing written)',
    12: 'cache sync failed after writing (reboot)', 13: 'needs a newer resident loader',
    14: 'a load-time function reported failure', 15: 'skipped (safe mode)',
}
SIZES = dict(
    stub=80, load=384, load_file=960, read_all=96, crc32=112, check_relocs=64, target=96,
    validate=224, apply_relocs=192, peer_park=96, apply_edits=640, write_log=416, sync=160,
    sections=256, check_init=64, call_init=112,
)


def paths(profile):
    d = profile.card_dir
    return SimpleNamespace(
        PATH=f'A:\\{d}\\WL.PATCH\0'.encode('ascii'),
        PATH_SFN=f'A:\\{d}\\WL~1.PAT\0'.encode('ascii'),
        PATH_PAT=f'A:\\{d}\\WL.PAT\0'.encode('ascii'),
        SKIP_PATH=f'A:\\{d}\\WL.SKIP\0'.encode('ascii'),
        LOG_PATH=f'A:\\{d}\\WL.LOG\0'.encode('ascii'),
    )


def addresses(profile):
    n, d, imu = profile.natives, profile.data, profile.anchor('imu_tick')
    return SimpleNamespace(
        CELL=d['loader_cell'], UI_SERVICE_PHASE=d['ui_service_phase'],
        CODE_LO=profile.code[0], CODE_HI=profile.code[1], ALIAS=profile.alias,
        RAM_LO=profile.ram[0], RAM_HI=profile.ram[1],
        MEMSET=n['memset'], MEMCPY=n['memcpy'], SET_PATH=n['set_path'], OPEN=n['open'], READ=n['read'],
        CLOSE=n['close'], FD_CLOSE=n['fd_close'], FD_WRITE=n['fd_write'],
        POOL_ALLOC=n['pool_alloc'], POOL_FREE=n['pool_free'], CACHE_CI=n['cache_clean_invalidate'],
        SMP_REGISTRY=d['smp_registry'], CPU_COUNT=d['cpu_count'], IPI_SLOT=d['ipi_slot'],
        IPI_HANDLER=d['ipi_handler'], IPI_LOCK=n['ipi_lock'], IPI_UNLOCK=n['ipi_unlock'],
        IPI_CALL=n['ipi_call'], IPI_WAIT_DONE=n['ipi_wait_done'],
        ACCEL_READ=n['accel_read'], IMU_SITE=imu.address, IMU_STOCK=imu.stock,
        IMU_SUCCESS=d['imu_success'], FAILURE=d['imu_failure'],
        SUCCESS=d['fs_success'], CREATE=d['fs_create'],
    )


_DEFAULT_PROFILE = camera_profile.get()
_ZFC = addresses(_DEFAULT_PROFILE)
_PATHS = paths(_DEFAULT_PROFILE)
PATH, PATH_SFN, PATH_PAT, SKIP_PATH, LOG_PATH = (
    _PATHS.PATH, _PATHS.PATH_SFN, _PATHS.PATH_PAT, _PATHS.SKIP_PATH, _PATHS.LOG_PATH
)
CELL, UI_SERVICE_PHASE = _ZFC.CELL, _ZFC.UI_SERVICE_PHASE
CODE_LO, CODE_HI, ALIAS, RAM_LO, RAM_HI = _ZFC.CODE_LO, _ZFC.CODE_HI, _ZFC.ALIAS, _ZFC.RAM_LO, _ZFC.RAM_HI
MEMSET, MEMCPY = _ZFC.MEMSET, _ZFC.MEMCPY
SET_PATH, OPEN, READ, CLOSE = _ZFC.SET_PATH, _ZFC.OPEN, _ZFC.READ, _ZFC.CLOSE
FD_CLOSE, FD_WRITE = _ZFC.FD_CLOSE, _ZFC.FD_WRITE
POOL_ALLOC, POOL_FREE, CACHE_CI = _ZFC.POOL_ALLOC, _ZFC.POOL_FREE, _ZFC.CACHE_CI
SMP_REGISTRY, CPU_COUNT, IPI_SLOT, IPI_HANDLER = _ZFC.SMP_REGISTRY, _ZFC.CPU_COUNT, _ZFC.IPI_SLOT, _ZFC.IPI_HANDLER
IPI_LOCK, IPI_UNLOCK, IPI_CALL, IPI_WAIT_DONE = _ZFC.IPI_LOCK, _ZFC.IPI_UNLOCK, _ZFC.IPI_CALL, _ZFC.IPI_WAIT_DONE
IMU_SITE, IMU_STOCK, IMU_SUCCESS, FAILURE = _ZFC.IMU_SITE, _ZFC.IMU_STOCK, _ZFC.IMU_SUCCESS, _ZFC.FAILURE
ACCEL_READ, SUCCESS, CREATE = _ZFC.ACCEL_READ, _ZFC.SUCCESS, _ZFC.CREATE


def _n(address, thumb=True):
    return invoke(address, thumb=thumb)


def fnv1a_32(name):
    h = 0x811C9DC5
    for b in name.encode('ascii'):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def pack_symbol_table(entries):
    rows = [(fnv1a_32(name), addr, size) for name, addr, size in entries]
    if len({h for h, _, _ in rows}) != len(rows):
        raise ValueError('Resident symbol hash collision')
    return struct.pack('<I', len(rows)) + b''.join(struct.pack('<3I', *row) for row in rows)


def _crc_table():
    table = []
    for index in range(256):
        value = index
        for _ in range(8):
            value = (value >> 1) ^ 0xEDB88320 if value & 1 else value >> 1
        table.append(value)
    return struct.pack('<256I', *table)


def sources(f, resident_id, strings, info, table, a=_ZFC):
    c, call = constant, lambda name: invoke(f[name])
    # Notice Z fc's halfword-aligned IMU_SITE (0x10219842, 10 bytes) displaces `ldr r0, [r4, #4]` (60 68)
    # right after `bne imu_failure`. Replay it on the success path before jumping to IMU_SUCCESS!
    replay_success = 'ldr r0,[r4,#4];' if len(a.IMU_STOCK) == 10 else ''
    code = {}
    code['stub'] = f'''
        push {{r4,r5}}; ldr.w r12,={a.ACCEL_READ | 1}; blx r12; mov r4,r0;
        cmp r4,#1; bne stock;
        movw r3,#{a.CELL & 0xFFFF}; movt r3,#{a.CELL >> 16}; ldr r3,[r3]; tst r3,#{DONE}; bne stock;
        ldr.w r12,={f['load'] | 1}; blx r12;
        stock: mov r0,r4; pop {{r4,r5}}; cmp r0,#1; bne failed;
        {replay_success}
        ldr.w pc,={a.IMU_SUCCESS | 1};
        failed: ldr.w pc,={a.FAILURE | 1};
    '''
    code['read_all'] = f'''
        push {{r4-r8,lr}}; sub sp,#8; mov r4,r0; mov r5,r1; mov r6,r2;
        more: cmp r6,#0; beq good; movs r0,#0; str r0,[sp];
        mov r0,r4; mov r1,r5; mov r2,r6; mov r3,sp; {_n(a.READ)}
        {c('r1', a.SUCCESS)} cmp r0,r1; bne bad; ldr r0,[sp]; cmp r0,#0; beq bad;
        cmp r0,r6; bhi bad; add r5,r5,r0; sub r6,r6,r0; b more;
        good: movs r0,#1; b done;
        bad: movs r0,#0; done: add sp,#8; pop {{r4-r8,pc}};
    '''
    # The card body is word-aligned. Fold one little-endian word into the
    # accumulator at once and advance the same CRC table four times.
    # The exported helper also accepts arbitrary buffers and odd byte counts.
    crc_step = 'uxtb r3,r2; ldr r3,[r4,r3,lsl #2]; eor r2,r3,r2,lsr #8;'
    code['crc32'] = f'''
        push {{r4,lr}}; mvn r2,#0; {c('r4', table)}
        tst r0,#3; bne tail; cmp r1,#4; blo tail;
        words: ldr r3,[r0],#4; eors r2,r3; {crc_step * 4}
        subs r1,#4; cmp r1,#4; bhs words;
        tail: cmp r1,#0; beq done;
        byte: ldrb r3,[r0],#1; eors r2,r3; {crc_step} subs r1,#1; bne byte;
        done: mvn r0,r2; pop {{r4,pc}};
    '''
    code['check_relocs'] = '''
        push {r4-r6,lr}; movs r5,#0;
        loop: cmp r1,#0; beq good; ldr r3,[r0],#4; lsrs r4,r3,#28; cmp r4,#1; bhi bad;
        bic r3,r3,#0xF0000000; tst r3,#1; bne bad; cmp r3,r5; blo bad;
        adds r5,r3,#4; cmp r5,r2; bhi bad;
        subs r1,#1; b loop;
        good: movs r0,#1; pop {r4-r6,pc};
        bad: movs r0,#0; pop {r4-r6,pc};
    '''
    code['target'] = f'''
        adds r2,r0,r1; bcs bad;
        {c('r3', a.CODE_LO)} cmp r0,r3; blo ram; {c('r3', a.CODE_HI)} cmp r2,r3; bhi ram;
        {c('r3', a.ALIAS)} add r0,r0,r3; bx lr;
        ram: {c('r3', a.RAM_LO)} cmp r0,r3; blo bad; {c('r3', a.RAM_HI)} cmp r2,r3; bhi bad; bx lr;
        bad: movs r0,#0; bx lr;
    '''
    code['sections'] = '''
        push {r4-r10,lr}; mov r4,r0; mov r5,r1; mov r6,r2;
        movs r0,#0; movs r1,#8; mov r2,r6;
        clear: str r0,[r2],#4; subs r1,#1; bne clear;
        add r0,r4,#8; cmp r0,r5; bhi bad; ldrh r0,[r4]; cmp r0,#1; bne bad;
        ldr r1,[r4,#4]; tst r1,#3; bne bad; add r0,r4,#8; adds r0,r0,r1; bcs bad; cmp r0,r5; bhi bad;
        str r1,[r6]; mov r4,r0;
        loop: cmp r4,r5; beq good; add r0,r4,#8; cmp r0,r5; bhi bad;
        ldrh r7,[r4]; ldrh r8,[r4,#2]; ldr r9,[r4,#4]; tst r9,#3; bne bad;
        add r0,r4,#8; adds r10,r0,r9; bcs bad; cmp r10,r5; bhi bad;
        cmp r7,#2; bne not_relocs; ldr r2,[r6,#4]; cmp r2,#0; bne bad;
        str r0,[r6,#4]; lsrs r2,r9,#2; str r2,[r6,#8]; b next;
        not_relocs: cmp r7,#3; bne not_edits; ldr r2,[r6,#12]; cmp r2,#0; bne bad; cmp r9,#4; blo bad;
        ldr r2,[r0]; str r2,[r6,#16]; adds r2,r0,#4; str r2,[r6,#12]; str r10,[r6,#20]; b next;
        not_edits: cmp r7,#4; bne unknown; ldr r2,[r6,#24]; cmp r2,#0; bne bad;
        str r0,[r6,#24]; lsrs r2,r9,#2; str r2,[r6,#28]; b next;
        unknown: cmp r7,#1; beq bad; tst r8,#1; bne newer;
        next: mov r4,r10; b loop;
        good: movs r0,#0; pop {r4-r10,pc};
        bad: movs r0,#8; pop {r4-r10,pc};
        newer: movs r0,#13; pop {r4-r10,pc};
    '''
    code['check_init'] = '''
        loop: cmp r1,#0; beq good; ldr r3,[r0],#4; tst r3,#1; bne bad; cmp r3,r2; bhs bad;
        subs r1,#1; b loop;
        good: movs r0,#1; bx lr;
        bad: movs r0,#0; bx lr;
    '''
    code['call_init'] = f'''
        push {{r4-r10,lr}}; mov r4,r0; mov r5,r1; mov r6,r2; mov r7,r3; movs r8,#0; movs r9,#0;
        loop: cmp r5,#0; beq done; ldr r10,[r4],#4; add r3,r10,r6; orr r3,r3,#1;
        {c('r0', info)} mov r1,r6; mov r2,r7; blx r3; cmp r0,#1; beq next;
        cmp r8,#0; bne next; mov r8,#14; mov r9,r10;
        next: subs r5,#1; b loop;
        done: mov r0,r8; mov r1,r9; pop {{r4-r10,pc}};
    '''
    code['validate'] = f'''
        push {{r4-r10,lr}}; mov r4,r0; mov r5,r1; mov r6,r2; movs r7,#0;
        loop: cmp r5,#0; beq good;
        add r0,r4,#8; cmp r0,r6; bhi bad; ldr r7,[r4]; ldrh r8,[r4,#4]; ldrh r9,[r4,#6];
        cmp r8,#0; beq bad;
        lsl r0,r8,#1; adds r0,#3; bic r0,r0,#3; adds r0,#8; add r10,r4,r0;
        add r0,r10,r9,lsl #2; cmp r0,r6; bhi bad; cmp r0,r4; bls bad;
        mov r0,r10; mov r1,r9; mov r2,r8; {call('check_relocs')} cmp r0,#1; bne bad;
        mov r0,r7; mov r1,r8; {call('target')} cmp r0,#0; beq bad;
        add r1,r4,#8; mov r2,r8;
        compare: ldrb r3,[r0],#1; ldrb r12,[r1],#1; cmp r3,r12; bne differs; subs r2,#1; bne compare;
        add r4,r10,r9,lsl #2; subs r5,#1; b loop;
        good: cmp r4,r6; bne bad; movs r0,#0; movs r1,#0; pop {{r4-r10,pc}};
        bad: movs r0,#8; mov r1,r7; pop {{r4-r10,pc}};
        differs: movs r0,#9; mov r1,r7; pop {{r4-r10,pc}};
    '''
    code['apply_relocs'] = '''
        push {r4-r9,lr}; mov r4,r0; mov r5,r1; mov r6,r2; mov r7,r3;
        loop: cmp r6,#0; beq done; ldr r0,[r5],#4; lsrs r1,r0,#28; bic r0,r0,#0xF0000000; add r8,r4,r0;
        cmp r1,#0; bne movt;
        ldrh r0,[r8]; ldrh r1,[r8,#2]; orr r0,r0,r1,lsl #16; add r0,r0,r7;
        strh r0,[r8]; lsrs r0,r0,#16; strh r0,[r8,#2]; b next;
        movt: ldrh r0,[r8]; ldrh r1,[r8,#2];
        uxtb r2,r1; ubfx r3,r1,#12,#3; bfi r2,r3,#8,#3; ubfx r3,r0,#10,#1; bfi r2,r3,#11,#1;
        ubfx r3,r0,#0,#4; bfi r2,r3,#12,#4;
        add r2,r2,r7,lsr #16; uxth r2,r2;
        ubfx r3,r2,#12,#4; bfi r0,r3,#0,#4; ubfx r3,r2,#11,#1; bfi r0,r3,#10,#1;
        ubfx r3,r2,#8,#3; bfi r1,r3,#12,#3; bfi r1,r2,#0,#8;
        strh r0,[r8]; strh r1,[r8,#2];
        next: subs r6,#1; b loop;
        done: dsb sy; pop {r4-r9,pc};
    '''
    code['sync'] = f'''
        cmp r0,#0; beq bad; cmp r1,#0; beq bad;
        {c('r2', MAX_BODY)} cmp r1,r2; bhi bad;
        adds r2,r0,r1; bcs bad;
        bic r0,r0,#31;
        clean: mcr p15,#0,r0,c7,c10,#1; adds r0,#32; cmp r0,r2; blo clean;
        dsb sy; movs r0,#0;
        mcr p15,#0,r0,c7,c1,#0;
        mcr p15,#0,r0,c7,c1,#6;
        dsb sy; isb sy; movs r0,#1; bx lr;
        bad: movs r0,#0; bx lr;
    '''
    code['peer_park'] = f'''
        ldr r1,[r0,#4]; cmp r1,#0; bne park_exit;
        movs r1,#1; str r1,[r0]; dsb sy;
        {c('r2', PEER_PARK_SPINS)}
        wait: ldr r1,[r0,#4]; cmp r1,#0; bne park_exit;
        subs r2,#1; bne wait;
        park_exit:
        dmb sy; movs r1,#0;
        mcr p15,#0,r1,c7,c5,#0;
        mcr p15,#0,r1,c7,c5,#6;
        dsb sy; isb sy; bx lr;
    '''
    code['apply_edits'] = f'''
        push {{r4-r11,lr}}; sub sp,#20;
        str r0,[sp,#8]; str r1,[sp,#12];
        mov r4,r0; mov r5,r1; mov r6,r2;
        reloc_loop: cmp r5,#0; beq preflight;
        ldr r7,[r4]; ldrh r8,[r4,#4]; ldrh r9,[r4,#6];
        lsl r0,r8,#1; adds r0,#3; bic r0,r0,#3; adds r0,#8; add r10,r4,r0;
        add r0,r4,#8; add r0,r0,r8; mov r1,r10; mov r2,r9; mov r3,r6; {call('apply_relocs')}
        add r4,r10,r9,lsl #2; subs r5,#1; b reloc_loop;
        preflight: ldr r5,[sp,#12]; cmp r5,#0; beq ok;
        {c('r0', a.SMP_REGISTRY)} ldr r1,[r0]; cmp r1,#1; bne preflight_fail;
        ldr r1,[r0,#4]; cmp r1,#1; bne preflight_fail;
        ldr r1,[r0,#20]; cmp r1,#3; bne preflight_fail;
        {c('r0', a.CPU_COUNT)} ldr r1,[r0]; cmp r1,#2; bne preflight_fail;
        {c('r0', a.IPI_SLOT)} ldr r1,[r0]; {c('r2', a.IPI_HANDLER)} cmp r1,r2; bne preflight_fail;
        movs r0,#8; movs r1,#0; {_n(a.POOL_ALLOC)} cmp r0,#0; beq preflight_fail;
        str r0,[sp,#16]; movs r1,#0; str r1,[r0]; str r1,[r0,#4]; dsb sy;
        {invoke(a.IPI_LOCK, thumb=False)}
        {c('r0', f['peer_park'] | 1)} ldr r1,[sp,#16]; movs r2,#0; movs r3,#0;
        {invoke(a.IPI_CALL, thumb=False)}
        ldr r2,[sp,#16]; {c('r1', PEER_WAIT_SPINS)}
        wait_peer: ldr r0,[r2]; cmp r0,#0; bne peer_ready;
        subs r1,#1; bne wait_peer;
        movs r0,#1; str r0,[r2,#4]; dsb sy;
        ldr r0,[r2]; cmp r0,#0; beq timeout_no_ack;
        {invoke(a.IPI_WAIT_DONE, thumb=False)}
        {invoke(a.IPI_UNLOCK, thumb=False)}
        ldr r0,[sp,#16]; {_n(a.POOL_FREE)}
        b preflight_fail;
        timeout_no_ack:
        {invoke(a.IPI_UNLOCK, thumb=False)}
        b preflight_fail;
        peer_ready:
        dmb sy;
        ldr r4,[sp,#8]; ldr r5,[sp,#12];
        write_loop: cmp r5,#0; beq finish_sync;
        ldr r7,[r4]; ldrh r8,[r4,#4]; ldrh r9,[r4,#6];
        lsl r0,r8,#1; adds r0,#3; bic r0,r0,#3; adds r0,#8; add r10,r4,r0;
        mov r0,r7; mov r1,r8; {call('target')} mov r11,r0;
        add r1,r4,#8; add r1,r1,r8; mov r2,r8;
        orr r3,r0,r1; orr r3,r3,r2; tst r3,#1; bne bytes;
        halves: ldrh r3,[r1],#2; strh r3,[r0],#2; subs r2,#2; bne halves; b copied;
        bytes: ldrb r3,[r1],#1; strb r3,[r0],#1; subs r2,#1; bne bytes;
        copied:
        {c('r3', a.CODE_HI)} cmp r7,r3; bhs next_edit;
        bic r0,r11,#31; add r1,r11,r8;
        clean: mcr p15,#0,r0,c7,c10,#1; adds r0,#32; cmp r0,r1; blo clean;
        next_edit: add r4,r10,r9,lsl #2; subs r5,#1; b write_loop;
        finish_sync: dsb sy;
        movs r0,#0;
        mcr p15,#0,r0,c7,c5,#0;
        mcr p15,#0,r0,c7,c5,#6;
        dsb sy; isb sy;
        ldr r2,[sp,#16]; movs r0,#1; str r0,[r2,#4]; dsb sy;
        {invoke(a.IPI_WAIT_DONE, thumb=False)}
        {invoke(a.IPI_UNLOCK, thumb=False)}
        ldr r0,[sp,#16]; {_n(a.POOL_FREE)}
        ok: movs r0,#0; add sp,#20; pop {{r4-r11,pc}};
        preflight_fail: movs r0,#11; add sp,#20; pop {{r4-r11,pc}};
    '''
    code['write_log'] = f'''
        push {{r4-r9,lr}}; sub sp,#164; mov r4,r0; mov r9,r1;
        add r8,sp,#56; {c('r0', strings['log_text'])}
        copy: ldrb r1,[r0],#1; cbz r1,copied; strb r1,[r8],#1; b copy;
        copied: mov r0,r4; movs r2,#4; bl hex; movs r0,#66; bl label;
        ldr r0,[r9,#0]; movs r2,#28; bl hex; movs r0,#84; bl label;
        ldr r0,[r9,#4]; movs r2,#28; bl hex; movs r0,#69; bl label;
        ldr r0,[r9,#8]; movs r2,#28; bl hex; movs r0,#75; bl label;
        {c('r0', a.CELL)} ldr r0,[r0]; ubfx r0,r0,#0,#12; movs r2,#12; bl hex; movs r0,#86; bl label;
        movw r0,#{VERSION_CODE}; movs r2,#12; bl hex; movs r0,#82; bl label;
        {c('r0', resident_id)} movs r2,#28; bl hex; movs r0,#70; bl label;
        ldr r0,[r9,#12]; movs r2,#28; bl hex;
        movs r1,#13; strb r1,[r8],#1; movs r1,#10; strb r1,[r8],#1;
        mov r0,sp; movs r1,#48; {_n(a.MEMSET)} mvn r0,#0; str r0,[sp,#8];
        mov r0,sp; {c('r1', strings['log'])} {_n(a.SET_PATH)}
        mov r0,sp; {c('r1', a.CREATE)} movs r2,#0; {_n(a.OPEN)} {c('r1', a.SUCCESS)} cmp r0,r1; bne closefd;
        add r7,sp,#56;
        write_more: movs r0,#0; str r0,[sp,#48]; ldr r0,[sp,#8]; mov r1,r7;
        sub r2,r8,r7; add r3,sp,#48; {_n(a.FD_WRITE)}
        cmp r0,#0; bne log_close; ldr r0,[sp,#48]; cmp r0,#0; beq log_close;
        sub r1,r8,r7; cmp r0,r1; bhi log_close; add r7,r7,r0; cmp r7,r8; blo write_more;
        log_close: mov r0,sp; {_n(a.CLOSE)} b done;
        closefd: ldr r0,[sp,#8]; cmp r0,#0; blt done; {_n(a.FD_CLOSE)}
        done: add sp,#164; pop {{r4-r9,pc}};
        label: movs r1,#32; strb r1,[r8],#1; strb r0,[r8],#1; movs r1,#61; strb r1,[r8],#1; bx lr;
        hex: lsr.w r1,r0,r2; and r1,r1,#15; cmp r1,#10; blo digit; adds r1,#7; digit: adds r1,#48;
        strb r1,[r8],#1; subs r2,#4; bpl hex; bx lr;
    '''
    code['load_file'] = f'''
        push {{r4-r11,lr}}; sub sp,#140;
        str r1,[sp,#124]; movs r2,#0; str r2,[sp,#76]; str r2,[sp,#80]; str r2,[sp,#84]; str r2,[sp,#128];
        cmp r1,#0; beq skip_clr;
        str r2,[r1,#0]; str r2,[r1,#4]; str r2,[r1,#8]; str r2,[r1,#12];
        skip_clr:
        mov r4,r0;
        mov r0,sp; movs r1,#48; {_n(a.MEMSET)} mvn r0,#0; str r0,[sp,#8];
        mov r0,sp; mov r1,r4; {_n(a.SET_PATH)}
        mov r0,sp; movs r1,#0; movs r2,#0; {_n(a.OPEN)} {c('r1', a.SUCCESS)} cmp r0,r1; beq opened;
        ldr r0,[sp,#8]; cmp r0,#0; blt not_found; {_n(a.FD_CLOSE)}
        not_found: movs r10,#2; b ret_out;
        opened:
        mov r10,#3; mov r0,sp; add r1,sp,#48; movs r2,#24; {call('read_all')} cmp r0,#1; bne close_fail;
        mov r10,#4; ldr r0,[sp,#48]; {c('r1', MAGIC)} cmp r0,r1; bne close_fail;
        ldr r0,[sp,#52]; cmp r0,#{FORMAT}; bne close_fail;
        mov r10,#5; ldr r0,[sp,#56]; cbz r0,id_ok; {c('r1', resident_id)} cmp r0,r1; bne close_fail;
        id_ok:
        mov r10,#4; ldr r5,[sp,#64]; cmp r5,#8; blo close_fail; {c('r1', MAX_BODY)} cmp r5,r1; bhi close_fail;
        tst r5,#3; bne close_fail; ldr r0,[sp,#60]; lsls r1,r0,#16; bne close_fail;
        mov r10,#6; mov r0,r5; movs r1,#0; {_n(a.POOL_ALLOC)} cmp r0,#0; beq close_fail;
        str r0,[sp,#76]; mov r4,r0;
        mov r0,r4; mov r1,r5; {_n(a.CACHE_CI)}
        mov r10,#3; mov r0,sp; mov r1,r4; mov r2,r5; {call('read_all')} mov r6,r0;
        mov r0,r4; mov r1,r5; {_n(a.CACHE_CI)} cmp r6,#1; bne close_fail;
        movs r0,#0; str r0,[sp,#72]; mov r0,sp; add r1,sp,#88; movs r2,#1; add r3,sp,#72; {_n(a.READ)}
        {c('r1', a.SUCCESS)} cmp r0,r1; bne close_fail; mov r10,#4; ldr r0,[sp,#72]; cmp r0,#0; bne close_fail;
        mov r10,#10; mov r0,sp; {_n(a.CLOSE)} {c('r1', a.SUCCESS)} cmp r0,r1; bne fail;
        mov r10,#7; mov r0,r4; mov r1,r5; {call('crc32')} ldr r1,[sp,#68]; cmp r0,r1; bne fail;
        mov r0,r4; add r1,r4,r5; add r2,sp,#92; {call('sections')} mov r10,r0; cmp r0,#0; bne fail;
        mov r10,#8; ldr r6,[sp,#92]; ldr r7,[sp,#96]; ldr r8,[sp,#100];
        mov r0,r7; mov r1,r8; mov r2,r6; {call('check_relocs')} cmp r0,#1; bne fail;
        ldr r0,[sp,#116]; ldr r1,[sp,#120]; mov r2,r6; {call('check_init')} cmp r0,#1; bne fail;
        ldr r9,[sp,#104]; mov r0,r9; ldr r1,[sp,#108]; ldr r2,[sp,#112]; {call('validate')}
        mov r10,r0; str r1,[sp,#128]; cmp r0,#0; bne fail;
        mov r10,#6; {c('r0', 0x10000)} add r0,r0,r6; movs r1,#0; {_n(a.POOL_ALLOC)} cmp r0,#0; beq fail;
        str r0,[sp,#80]; {c('r1', 0xFFFF)} add r11,r0,r1; bfc r11,#0,#16; str r11,[sp,#84];
        cmp r6,#0; beq skip_copy;
        mov r0,r11; add r1,r4,#8; mov r2,r6;
        cmp r2,#32; blo cp_tail;
        push {{r4-r10,lr}};
        cp_block: ldmia r1!,{{r3-r10}}; stmia r0!,{{r3-r10}}; subs r2,#32; cmp r2,#32; bhs cp_block;
        pop {{r4-r10,lr}}; cmp r2,#0; beq skip_copy;
        cp_tail: ldr r3,[r1],#4; str r3,[r0],#4; subs r2,#4; bne cp_tail;
        skip_copy:
        ldr r3,[sp,#60]; sub r3,r11,r3; mov r0,r11; mov r1,r7; mov r2,r8; {call('apply_relocs')}
        cmp r6,#0; beq skip_sync;
        mov r10,#11; mov r0,r11; mov r1,r6; {call('sync')} cmp r0,#1; bne fail;
        skip_sync:
        ldr r2,[sp,#60]; sub r2,r11,r2; mov r0,r9; ldr r1,[sp,#108]; {call('apply_edits')} mov r10,r0;
        cmp r10,#11; beq fail;
        ldr r0,[sp,#116]; ldr r1,[sp,#120]; mov r2,r11; mov r3,r6; {call('call_init')}
        cmp r0,#0; beq init_ok; mov r10,r0; str r1,[sp,#128]; b done_keep;
        init_ok: mov r10,#1;
        done_keep:
        ldr r0,[sp,#76]; cmp r0,#0; beq fill_diag; {_n(a.POOL_FREE)}
        fill_diag:
        ldr r1,[sp,#124]; cmp r1,#0; beq ret_out;
        str r11,[r1,#0]; str r6,[r1,#4]; ldr r0,[sp,#108]; str r0,[r1,#8]; ldr r0,[sp,#128]; str r0,[r1,#12];
        b ret_out;
        close_fail: mov r0,sp; {_n(a.CLOSE)}
        fail:
        ldr r0,[sp,#80]; cmp r0,#0; beq free_temp; {_n(a.POOL_FREE)}
        free_temp:
        ldr r0,[sp,#76]; cmp r0,#0; beq fail_diag; {_n(a.POOL_FREE)}
        fail_diag:
        ldr r1,[sp,#124]; cmp r1,#0; beq ret_out;
        ldr r0,[sp,#128]; str r0,[r1,#12];
        ret_out: mov r0,r10; add sp,#140; pop {{r4-r11,pc}};
    '''
    code['load'] = f'''
        push {{r4-r7,lr}}; sub sp,#68;
        {c('r7', a.CELL)} ldr r0,[r7]; tst r0,#{DONE}; bne out;
        adds r0,#1; str r0,[r7]; ubfx r1,r0,#0,#12;
        cmp r1,#{START}; blo out; cmp r1,#{LIMIT}; bhs give_up;
        cmp r1,#{RETRY_UNTIL}; bhs cadence;
        {c('r2', a.UI_SERVICE_PHASE)} ldrb r2,[r2]; cmp r2,#1; beq cadence; cmp r2,#2; bne out;
        cadence: sub r1,r1,#{START}; movs r2,#{EVERY}; udiv r3,r1,r2; mls r3,r3,r2,r1; cmp r3,#0; bne out;
        movs r0,#0; str r0,[sp,#48]; str r0,[sp,#52]; str r0,[sp,#56]; str r0,[sp,#60];
        mov r0,sp; movs r1,#48; {_n(a.MEMSET)} mvn r0,#0; str r0,[sp,#8];
        mov r0,sp; {c('r1', strings['skip'])} {_n(a.SET_PATH)}
        mov r0,sp; movs r1,#0; movs r2,#0; {_n(a.OPEN)} {c('r1', a.SUCCESS)} cmp r0,r1; beq safe_skip;
        ldr r0,[sp,#8]; cmp r0,#0; blt try_patches; {_n(a.FD_CLOSE)}
        try_patches:
        movs r4,#0; {c('r5', strings['paths'])}
        next_path:
        ldr r0,[r5,r4,lsl #2]; add r1,sp,#48; {call('load_file')} mov r6,r0;
        cmp r6,#2; bne got_result;
        adds r4,#1; cmp r4,#3; blo next_path; b out;
        got_result:
        cmp r6,#3; bne finish_log;
        ldr r0,[r7]; ubfx r0,r0,#0,#12; cmp r0,#{RETRY_UNTIL}; blo out;
        finish_log:
        mov r0,r6; add r1,sp,#48; {call('write_log')}
        ldr r1,[sp,#48]; orr r0,r1,#{DONE}; orr r0,r0,r6,lsl #8; str r0,[r7]; b out;
        safe_skip:
        mov r0,sp; {_n(a.CLOSE)}
        movs r6,#15; b finish_log;
        give_up: mov r0,#{DONE | (2 << 8)}; str r0,[r7];
        out: add sp,#68; pop {{r4-r7,pc}};
    '''
    return code


def add(plan, resident_id, *, cjk_font_table=0, symbol_table=0, debug_cell=0):
    a = addresses(plan.profile)
    p = paths(plan.profile)
    if plan.image.read(a.IMU_SITE, len(a.IMU_STOCK)) != a.IMU_STOCK:
        raise ValueError('Unexpected stock bytes at the Z fc IMU hook site')
    if plan.image.words(a.CELL, 1) != (0,):
        raise ValueError('Card loader cell is not zero in stock data')
    strings = dict(
        path=plan.alloc(p.PATH), path_sfn=plan.alloc(p.PATH_SFN), path_pat=plan.alloc(p.PATH_PAT),
        skip=plan.alloc(p.SKIP_PATH), log=plan.alloc(p.LOG_PATH), log_text=plan.alloc(b'WL.PATCH S=\0'),
    )
    strings['paths'] = plan.alloc(struct.pack('<3I', strings['path'], strings['path_sfn'], strings['path_pat']))
    table = plan.alloc(_crc_table())
    f = {name: plan.alloc(bytes(size)) for name, size in SIZES.items()}
    info = plan.alloc(struct.pack(
        f'<{len(INFO_FIELDS)}I',
        INIT_ABI, 4 * len(INFO_FIELDS), f['sync'] | 1, a.CELL, a.POOL_ALLOC | 1, a.POOL_FREE | 1,
        VERSION_CODE, resident_id, cjk_font_table, f['crc32'] | 1,
        f['apply_edits'] | 1, f['load_file'] | 1, symbol_table, debug_cell,
    ))
    for name, source in sources(f, resident_id, strings, info, table, a).items():
        plan.put(f[name], assemble(source, f[name], SIZES[name]))
    plan.edit(a.IMU_SITE, jump(a.IMU_SITE, f['stub'], len(a.IMU_STOCK)),
              'card-loader IMU trigger', expected=a.IMU_STOCK)
    plan.features['card_loader'] = dict(
        site=hex(a.IMU_SITE), cell=hex(a.CELL), path=p.PATH[:-1].decode(),
        fallback_paths=[p.PATH_SFN[:-1].decode(), p.PATH_PAT[:-1].decode()],
        skip_path=p.SKIP_PATH[:-1].decode(),
        log=p.LOG_PATH[:-1].decode(), resident_id=hex(resident_id),
        format=FORMAT, version=VERSION, version_code=hex(VERSION_CODE),
        init_abi=INIT_ABI, info=hex(info), info_fields=list(INFO_FIELDS),
        symbol_table=hex(symbol_table),
        functions={k: hex(v) for k, v in f.items()},
    )
    return f
