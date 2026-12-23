"""Experimental C 1.81 peer-task dispatch for the existing Photo LUT kernels."""

from ...assembly import constant as c, invoke as n

CREATE, START, EXIT = 0x10035FDC, 0x10036444, 0x100360E4
SMP_REGISTRY, CPU_COUNT = 0xC2A2EC10, 0xC18EBAFC
CREATE_WRAPPER = 0x10216F52
JOB_BYTES = 80
TASK_ATTR = 0x20001        # Stock system task with an explicitly assigned processor.
TASK_PRIORITY = 28
TASK_STACK_BYTES = 0x1000


def verify_stock(image):
    for address, call_code in ((CREATE, 0x80010100), (START, 0x80030200), (EXIT, 0x80040000)):
        if (image.read(address + 16, 4) != bytes.fromhex('060000ef')
                or image.words(address + 32, 1)[0] != call_code):
            raise ValueError(f'Unexpected Z fc task syscall at {address:#x}')
    if image.read(0x10216FB4, 12) != bytes.fromhex('0199022041f4003101910b90'):
        raise ValueError(f'Unexpected processor assignment in Z fc task factory {CREATE_WRAPPER:#x}')


def assembly(job, cache_clean, sleep):
    """Job: token, CPU0/CPU1 task IDs, kernel, format, then a copied descriptor at +32.

    The token compares generation and state atomically. A delayed worker cannot
    claim a later frame. Only the owner of the bottom half can write its planes.
    The caller uses descriptor offsets 36/40 as its post-transform clean spans.
    They stay full-frame until the peer has finished both of its cache cleans.
    """
    return f'''
    lut_parallel:
        push {{r4-r11,lr}}; sub sp,#4;
        mov r4,r0; mov r5,r1; mov r6,r2; str r3,[sp];
        ldr r0,[r4,#8]; cmp r0,#1024; blo single;
        ldr r0,[r4,#12]; cmp r0,#512; blo single;
        lsrs r8,r0,#1; bic r8,r8,#127;
        ldrd r0,r1,[r4]; orrs r0,r1; tst r0,#63; bne single;
        {c('r0', CPU_COUNT)} ldr r0,[r0]; cmp r0,#2; bne single;
        {c('r0', SMP_REGISTRY)} ldr r1,[r0]; cmp r1,#1; bne single;
        ldr r1,[r0,#4]; cmp r1,#1; bne single;
        ldr r1,[r0,#20]; cmp r1,#3; bne single;
        mrc p15,#0,r0,c1,c0,#1;
        tst r0,#64; beq single;
        mrc p15,#0,r0,c0,c0,#5;
        and r0,r0,#3; cmp r0,#1; bhi single;
        eor r11,r0,#1;
        {c('r7', job)}
        mov r0,r7; movs r1,#{JOB_BYTES}; bl lut_shared_range; cmp r0,#0; beq single;
        ldr r0,[r4]; ldr r1,[r4,#36]; bl lut_shared_range; cmp r0,#0; beq single;
        ldr r0,[r4,#4]; ldr r1,[r4,#40]; bl lut_shared_range; cmp r0,#0; beq single;
        ldr r0,[r4,#24]; ldr r1,[sp]; bl lut_shared_range; cmp r0,#0; beq single;
        add r9,r7,r11,lsl #2; adds r9,#4;
        ldr r0,[r9]; cmp r0,#0; bgt peer_ready;
        mov r0,r7; movs r1,#1; lsl r1,r1,r11; bl lut_create_peer;
        cmp r0,#0; ble single; str r0,[r9];
    peer_ready:
        mov r0,r4; add r1,r7,#32; movs r2,#12;
    copy_desc:
        ldr r3,[r0],#4; str r3,[r1],#4; subs r2,#1; bne copy_desc;
        str r5,[r7,#12]; str r6,[r7,#16];
        add r3,r7,#32;
        ldr r0,[r4]; ldr r1,[r4,#16]; mla r0,r1,r8,r0; str r0,[r3];
        mov r2,r8; cmp r6,#2; it eq; lsreq r2,r2,#1;
        ldr r0,[r4,#4]; ldr r1,[r4,#20]; mla r0,r1,r2,r0; str r0,[r3,#4];
        ldr r0,[r4,#12]; subs r0,r0,r8; str r0,[r3,#12];
        ldr r0,[r3,#28]; orr r0,r0,#2; str r0,[r3,#28];
        ldr r10,[r7]; bic r10,r10,#3; adds r10,#5;
        dmb sy; str r10,[r7]; dmb sy;
        ldr r0,[r9]; mov r1,r10; {n(START, thumb=False)}
        cmp r0,#0; blt start_failed;
        str r8,[r4,#12]; ldr r0,[r4,#28]; orr r0,r0,#2; str r0,[r4,#28];
        mov r0,r4; blx r5;
    join:
        ldrex r0,[r7]; cmp r0,r10; bne join_peer;
        subs r1,r10,#1; strex r2,r1,[r7]; cmp r2,#0; bne join;
        dmb sy; add r0,r7,#32; blx r5; b one_core;
    join_peer:
        clrex; adds r1,r10,#2; cmp r0,r1; beq parallel_done;
        movs r0,#1; {n(sleep)} b join;
    parallel_done:
        dmb sy;
        ldr r0,[r4,#8]; ldr r1,[r4,#16]; subs r2,r8,#1;
        mla r1,r2,r1,r0; str r1,[r4,#36];
        subs r2,r6,#1; lsr r8,r8,r2;
        ldr r1,[r4,#20]; subs r2,r8,#1;
        mla r1,r2,r1,r0; str r1,[r4,#40];
        movs r0,#2; b done;
    start_failed:
        subs r0,r10,#1; str r0,[r7]; dmb sy;
    single:
        mov r0,r4; blx r5;
    one_core:
        movs r0,#1;
    done:
        add sp,#4; pop {{r4-r11,pc}};

    lut_shared_range:
        cbz r1,not_shared; adds r1,r0,r1; bcs not_shared;
    shared_page:
        mcr p15,#0,r0,c7,c8,#0;
        isb sy;
        mrc p15,#0,r2,c7,c4,#0;
        tst r2,#1; bne not_shared;
        tst r2,#0x800; bne not_shared;
        tst r2,#0x80; beq not_shared;
        tst r2,#2; beq next_shared_4k;
        and r0,r0,#0xff000000; adds r0,r0,#0x01000000; b shared_next;
    next_shared_4k:
        lsr r0,r0,#12; lsl r0,r0,#12; adds r0,r0,#0x1000;
    shared_next:
        bcs shared_yes; cmp r0,r1; blo shared_page;
    shared_yes:
        movs r0,#1; bx lr;
    not_shared:
        movs r0,#0; bx lr;

    lut_create_peer:
        push {{r4-r6,lr}}; sub sp,#56; mov r4,r0; mov r5,r1;
        movs r0,#0; mov r1,sp; movs r2,#14;
    clear_packet:
        str r0,[r1],#4; subs r2,#1; bne clear_packet;
        str r4,[sp]; {c('r0', TASK_ATTR)} str r0,[sp,#4];
        adr.w r0,lut_peer_entry; orr r0,r0,#1; str r0,[sp,#8];
        movs r0,#{TASK_PRIORITY}; str r0,[sp,#12];
        movw r0,#{TASK_STACK_BYTES}; str r0,[sp,#16]; str r5,[sp,#44];
        mov r0,sp; {n(CREATE, thumb=False)}
        add sp,#56; pop {{r4-r6,pc}};

    .balign 2;
    lut_peer_entry:
        push {{r4-r8,lr}}; mov r4,r1; mov r5,r0;
    peer_claim:
        ldrex r0,[r4]; cmp r0,r5; bne peer_canceled;
        adds r0,r5,#1; strex r1,r0,[r4]; cmp r1,#0; bne peer_claim;
        dmb sy;
        add r6,r4,#32; mov r0,r6; ldr r1,[r4,#12]; blx r1;
        ldr r0,[r6,#28]; tst r0,#1; beq peer_done;
        ldr r7,[r6,#12]; ldr r8,[r6,#8];
        ldr r0,[r6]; ldr r1,[r6,#16]; subs r2,r7,#1; mla r1,r2,r1,r8;
        {c('r2', cache_clean | 1)} bl plut_cache_range;
        ldr r0,[r4,#16]; cmp r0,#2; it eq; lsreq r7,r7,#1;
        ldr r0,[r6,#4]; ldr r1,[r6,#20]; subs r2,r7,#1; mla r1,r2,r1,r8;
        {c('r2', cache_clean | 1)} bl plut_cache_range;
    peer_done:
        dsb sy; adds r0,r5,#2; str r0,[r4]; dmb sy; b peer_exit;
    peer_canceled:
        clrex;
    peer_exit:
        pop {{r4-r8,lr}};
        {n(EXIT, thumb=False)}
    unexpected_exit_return:
        movw r0,#1000; {n(sleep)} b unexpected_exit_return;
    '''
