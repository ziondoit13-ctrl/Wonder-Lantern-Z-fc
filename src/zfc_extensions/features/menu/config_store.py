"""Shared Thumb-2 unified config store (A:\\ZFC\\WL.CFG, fallback A:\\WL.CFG) for Nikon Z fc C 1.81."""
from ...assembly import constant, invoke
from ...host.config import (
    BUF_BYTES,
    CFG_CAMERA_PATH,
    CFG_FALLBACK_PATH,
    HEADER_BYTES,
    MAGIC,
    MAX_BYTES,
    MAX_RECORDS,
    RECORD_BYTES,
)
from ...platform import profile as camera_profile
from .layout import SUCCESS

_P = camera_profile.get()
MEMSET = _P.natives['memset']
SET_PATH = _P.natives['set_path']
OPEN = _P.natives['open']
READ = _P.natives['read']
CLOSE = _P.natives['close']
FD_CLOSE = _P.natives['fd_close']
FD_WRITE = _P.natives['fd_write']
CACHE_CLEAN = _P.natives['cache_clean']
CACHE_CLEAN_INVALIDATE = _P.natives['cache_clean_invalidate']
CREATE = _P.data['fs_create']

SIZES = dict(cfg_load_file=352, cfg_read=384, cfg_write=640)


def prepare(plan):
    return dict(
        primary=plan.alloc(CFG_CAMERA_PATH.encode('ascii') + b'\0'),
        fallback=plan.alloc(CFG_FALLBACK_PATH.encode('ascii') + b'\0'),
    )


def code(f, paths, buf_offset, lock_offset=None):
    c = constant
    n = invoke
    call = lambda name: invoke(f[name])
    if lock_offset is None:
        lock_offset = buf_offset + BUF_BYTES
    return {
        'cfg_load_file': f'''
            push {{r4-r8,lr}}; sub sp,#64; mov r4,r0; mov r5,r1;
            mov r0,sp; movs r1,#48; {n(MEMSET)}
            mvn r0,#0; str r0,[sp,#8]; mov r0,sp; mov r1,r4; {n(SET_PATH)}
            mov r0,sp; movs r1,#0; movs r2,#0; {n(OPEN)}
            {c('r1', SUCCESS)} cmp r0,r1; bne open_fail;
            mov r0,r5; {c('r1', BUF_BYTES)} {n(CACHE_CLEAN_INVALIDATE)}
            movs r6,#0;
            loop: {c('r2', MAX_BYTES + 1)} subs r2,r2,r6; beq read_done;
            movs r0,#0; str r0,[sp,#48];
            mov r7,r2; mov r0,sp; add r1,r5,r6; add r3,sp,#48; {n(READ)}
            {c('r1', SUCCESS)} cmp r0,r1; bne close_fail;
            ldr r0,[sp,#48]; cmp r0,#0; beq read_done;
            cmp r0,r7; bhi close_fail;
            add r6,r6,r0; b loop;
            read_done: mov r0,sp; {n(CLOSE)} {c('r1', SUCCESS)} cmp r0,r1; bne fail;
            mov r0,r5; {c('r1', BUF_BYTES)} {n(CACHE_CLEAN_INVALIDATE)}
            cmp r6,#{HEADER_BYTES}; blo fail;
            ldr r0,[r5]; {c('r1', MAGIC)} cmp r0,r1; bne fail;
            ldr r7,[r5,#4]; cmp r7,#{MAX_RECORDS}; bhi fail;
            add r0,r7,r7,lsl #1; lsls r0,r0,#3; adds r0,#{HEADER_BYTES}; cmp r6,r0; bne fail;
            mov r0,r7; b out;
            close_fail: mov r0,sp; {n(CLOSE)} b fail;
            open_fail: ldr r0,[sp,#8]; cmp r0,#0; blt fail; {n(FD_CLOSE)}
            fail: mvn r0,#0;
            out: add sp,#64; pop {{r4-r8,pc}};
        ''',
        'cfg_read': f'''
            push {{r4-r10,lr}}; mov r4,r0; mov r5,r1;
            {call('get')} cmp r0,#0; beq not_found_unlocked;
            {c('r1', buf_offset)} add r6,r0,r1;
            {c('r1', lock_offset)} add r9,r0,r1;
            mov r0,r9; movs r1,#0; movs r2,#1; {call('cas')} cmp r0,#1; bne not_found_unlocked;
            ldr r0,[r9,#4]; cmp r0,#1; bne load_sd;
            ldr r0,[r9,#8]; b scan;
            load_sd:
            {c('r0', paths['primary'])} mov r1,r6; {call('cfg_load_file')}
            cmp r0,#0; bge cache_ok;
            {c('r0', paths['fallback'])} mov r1,r6; {call('cfg_load_file')}
            cmp r0,#0; blt not_found;
            cache_ok: movs r1,#1; str r0,[r9,#8]; str r1,[r9,#4];
            scan: mov r7,r0; add r8,r6,#{HEADER_BYTES};
            loop: cmp r7,#0; beq not_found;
            ldr r0,[r8]; cmp r0,r4; bne next;
            ldr r1,[r8,#4]; eor r0,r0,r1;
            ldr r2,[r8,#8]; eor r0,r0,r2;
            ldr r3,[r8,#12]; eor r0,r0,r3;
            ldr r12,[r8,#16]; eor r0,r0,r12;
            mvn r0,r0; ldr r6,[r8,#20]; cmp r0,r6; bne not_found;
            str r1,[r5]; str r2,[r5,#4]; str r3,[r5,#8]; str r12,[r5,#12];
            movs r0,#0; dmb ish; str r0,[r9];
            movs r0,#1; pop {{r4-r10,pc}};
            next: add r8,r8,#{RECORD_BYTES}; subs r7,#1; bne loop;
            not_found: movs r0,#0; dmb ish; str r0,[r9];
            not_found_unlocked: movs r0,#0; pop {{r4-r10,pc}};
        ''',
        'cfg_write': f'''
            push {{r4-r10,lr}}; sub sp,#64; mov r4,r0; mov r5,r1;
            {call('get')} cmp r0,#0; beq fail_unlocked;
            {c('r1', buf_offset)} add r6,r0,r1;
            {c('r1', lock_offset)} add r10,r0,r1;
            mov r0,r10; movs r1,#0; movs r2,#1; {call('cas')} cmp r0,#1; bne fail_unlocked;
            ldr r0,[r10,#4]; cmp r0,#1; bne w_load_sd;
            ldr r0,[r10,#8]; b loaded;
            w_load_sd:
            {c('r0', paths['primary'])} mov r1,r6; {call('cfg_load_file')}
            cmp r0,#0; bge loaded;
            {c('r0', paths['fallback'])} mov r1,r6; {call('cfg_load_file')}
            cmp r0,#0; bge loaded;
            {c('r0', MAGIC)} str r0,[r6]; movs r0,#0; str r0,[r6,#4];
            loaded: mov r7,r0; add r8,r6,#{HEADER_BYTES}; mov r9,r7;
            find: cmp r9,#0; beq append;
            ldr r0,[r8]; cmp r0,r4; beq write_rec;
            add r8,r8,#{RECORD_BYTES}; subs r9,r9,#1; bne find;
            append: cmp r7,#{MAX_RECORDS}; bhs fail_inval;
            adds r7,#1; str r7,[r6,#4];
            write_rec: str r4,[r8];
            ldr r0,[r5]; str r0,[r8,#4]; eor r9,r4,r0;
            ldr r1,[r5,#4]; str r1,[r8,#8]; eor r9,r9,r1;
            ldr r2,[r5,#8]; str r2,[r8,#12]; eor r9,r9,r2;
            ldr r3,[r5,#12]; str r3,[r8,#16]; eor r9,r9,r3;
            mvn r9,r9; str r9,[r8,#20];
            add r9,r7,r7,lsl #1; lsls r9,r9,#3; adds r9,#{HEADER_BYTES};
            mov r0,sp; movs r1,#48; {n(MEMSET)}
            mvn r0,#0; str r0,[sp,#8]; mov r0,sp; {c('r1', paths['primary'])} {n(SET_PATH)}
            mov r0,sp; {c('r1', CREATE)} movs r2,#0; {n(OPEN)}
            {c('r1', SUCCESS)} cmp r0,r1; beq opened;
            ldr r0,[sp,#8]; cmp r0,#0; blt try_fb; {n(FD_CLOSE)}
            try_fb: mov r0,sp; movs r1,#48; {n(MEMSET)}
            mvn r0,#0; str r0,[sp,#8]; mov r0,sp; {c('r1', paths['fallback'])} {n(SET_PATH)}
            mov r0,sp; {c('r1', CREATE)} movs r2,#0; {n(OPEN)}
            {c('r1', SUCCESS)} cmp r0,r1; bne open_fail;
            opened: mov r0,r6; mov r1,r9; {n(CACHE_CLEAN)}
            movs r8,#0;
            write_more: movs r0,#0; str r0,[sp,#48];
            ldr r0,[sp,#8]; add r1,r6,r8; sub r2,r9,r8; add r3,sp,#48; {n(FD_WRITE)}
            mov r2,r0; cmp r2,#0; bne write_close;
            ldr r0,[sp,#48]; cmp r0,#0; beq write_close;
            sub r1,r9,r8; cmp r0,r1; bhi write_close;
            add r8,r8,r0; cmp r8,r9; blo write_more;
            write_close:
            push {{r2,r7}}; mov r0,sp; adds r0,#8; {n(CLOSE)} pop {{r2,r7}};
            {c('r1', SUCCESS)} cmp r0,r1; bne fail_inval;
            cmp r2,#0; bne fail_inval; cmp r8,r9; bne fail_inval;
            movs r1,#1; str r7,[r10,#8]; str r1,[r10,#4];
            movs r0,#1; b unlock;
            open_fail: ldr r0,[sp,#8]; cmp r0,#0; blt fail_inval; {n(FD_CLOSE)}
            fail_inval: movs r1,#0; str r1,[r10,#4];
            fail: movs r0,#0;
            unlock: movs r1,#0; dmb ish; str r1,[r10];
            out: add sp,#64; pop {{r4-r10,pc}};
            fail_unlocked: movs r0,#0; b out;
        ''',
    }
