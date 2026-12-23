"""Append timing for a completed capture. POP_MS measures notification, not painting."""

from ...assembly import constant as c, invoke as n

APPEND = 9
WRITE_MODE = 0x20
SUCCESS = 1


def add(plan, fs_open, fs_close, cache_clean):
    # Stock C 1.81 opens an existing file for append and writes without seeking.
    if (plan.image.read(0x100C55D6, 8) != bytes.fromhex('2022092100f2fbfe')
            or plan.image.read(0x100C561E, 8) != bytes.fromhex('aa686b4600f22aff')):
        raise ValueError('Unexpected Z fc file append calls')
    path = plan.alloc(b'A:\\ZFC\\WL.LOG\0')
    fmt = plan.alloc(b'LUT N=% CORE=% LUT_MS=% LOAD_MS=% POP_MS=% RC=%\r\n\0')
    # The image pool is already unlocked. If another task is still writing a
    # previous record, skip this diagnostic instead of interleaving FAT writes.
    busy = plan.alloc(bytes(4))
    write = plan.profile.natives['fd_write']
    code = f'''
        push {{r4-r11,lr}}; sub sp,#220;
        {c('r10', busy)}
        ldrex r3,[r10]; cmp r3,#0; bne occupied;
        movs r3,#1; strex r4,r3,[r10]; cmp r4,#0; bne out;
        dmb sy; str r0,[sp]; str r2,[sp,#20];
        cmp r2,#{SUCCESS}; bne error_record;
        ldr r0,[r1,#60]; str r0,[sp,#4];
        ldr r0,[r1,#56]; str r0,[sp,#8];
        ldr r0,[r1,#52]; str r0,[sp,#12];
        ldr r0,[r1,#48]; str r0,[sp,#16]; b format_record;
    error_record:
        movs r0,#0; str r0,[sp,#4]; str r0,[sp,#8]; str r0,[sp,#12]; str r0,[sp,#16];
    format_record:
        add r4,sp,#95; bic r4,r4,#63; mov r8,r4; mov r9,sp;
        {c('r10', fmt)}
    format_next:
        ldrb r0,[r10],#1; cmp r0,#0; beq line_ready;
        cmp r0,#37; beq format_num;
        strb r0,[r8],#1; b format_next;
    format_num:
        ldr r0,[r9],#4; bl decimal; b format_next;
    line_ready:
        sub r8,r8,r4; mov r0,r4; mov r1,r8; {n(cache_clean)}
        {c('r0', path)} movs r1,#{APPEND}; movs r2,#{WRITE_MODE}; {n(fs_open)}
        cmp r0,#0; blt done; mov r7,r0;
    append_bytes:
        movs r0,#0; str r0,[sp,#24];
        mov r0,r7; mov r1,r4; mov r2,r8; add r3,sp,#24; {n(write)}
        cmp r0,#0; bne close_file;
        ldr r0,[sp,#24]; cmp r0,#0; beq close_file; cmp r0,r8; bhi close_file;
        add r4,r4,r0; subs r8,r8,r0; bne append_bytes;
    close_file:
        mov r0,r7; {n(fs_close)}
    done:
        {c('r10', busy)} movs r0,#0; dmb sy; str r0,[r10]; b out;
    occupied:
        clrex;
    out:
        add sp,#220; pop {{r4-r11,pc}};
    decimal:
        push {{r4,lr}}; sub sp,#16; movs r2,#0; movs r3,#10;
    digit:
        udiv r1,r0,r3; mls r4,r1,r3,r0; adds r4,#48;
        mov r0,sp; strb r4,[r0,r2]; adds r2,#1; movs r0,r1; bne digit;
    reverse:
        subs r2,#1; mov r0,sp; ldrb r1,[r0,r2]; strb r1,[r8],#1;
        cmp r2,#0; bne reverse;
        add sp,#16; pop {{r4,pc}};
    '''
    entry, _ = plan.assemble(code, 768)
    return entry
