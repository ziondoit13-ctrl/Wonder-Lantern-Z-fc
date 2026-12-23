"""Custom DISP runtime hooks (per-DISP 0..3 customization) on Nikon Z fc C 1.81."""
from ...assembly import assemble, constant as c, invoke as n, jump
from .dual import (
    GATE, GATE_EXPECTED, GATE_NO, GATE_YES, HISTOGRAM, HISTOGRAM_TABLE,
    SNAPSHOT, WIDGET_EXPECTED, WIDGET_GATE, WIDGET_NO, WIDGET_YES,
)
from .full_info_windows import PREFIXES, WINDOWS


def add(plan):
    cdisp_get = getattr(plan, 'cdisp_get', None)
    hist_for_disp = getattr(plan, 'cdisp_hist_for_disp', None)
    hist_on = getattr(plan, 'cdisp_hist_on', None)
    if not (cdisp_get and hist_for_disp and hist_on):
        raise ValueError('custom-disp runtime requires its menu page (the menu framework)')

    im = plan.image
    if im.words(HISTOGRAM_TABLE + 31 * 4, 1) != (HISTOGRAM,):
        raise ValueError('Unexpected Z fc histogram descriptor binding')
    if im.words(HISTOGRAM + 4, 9) != (0x444,) * 9:
        raise ValueError('Unexpected Z fc histogram visibility masks')

    # 1. map_info(r0 = actual_disp) -> 0 (Detail) or 1 (Simple) when enabled & disp<=3 (8B SP aligned).
    map_info = plan.alloc(bytes(80))
    plan.put(map_info, assemble(f'''
        mrs r12, APSR;
        push {{r1-r4, r12, lr}};
        mov r4, r0;
        {n(cdisp_get)}
        cbz r0, keep;
        ldr r1, [r0]; cmp r1, #1; bne keep;
        cmp r4, #3; bhi keep;
        add r1, r0, #4; ldrb r1, [r1, r4];
        tst r1, #8; ite ne; movne r0, #0; moveq r0, #1;
        b out;
      keep:
        mov r0, r4;
      out:
        pop {{r1-r4, r12, lr}};
        msr APSR_nzcvq, r12;
        bx lr;
    ''', map_info, 80))

    # 2. map_level(r0 = actual_disp) -> 3 (Level ON) or 0 (Level OFF) when enabled & disp<=3 (8B SP aligned).
    map_level = plan.alloc(bytes(80))
    plan.put(map_level, assemble(f'''
        mrs r12, APSR;
        push {{r1-r4, r12, lr}};
        mov r4, r0;
        {n(cdisp_get)}
        cbz r0, keep;
        ldr r1, [r0]; cmp r1, #1; bne keep;
        cmp r4, #3; bhi keep;
        add r1, r0, #4; ldrb r1, [r1, r4];
        tst r1, #3; ite ne; movne r0, #3; moveq r0, #0;
        b out;
      keep:
        mov r0, r4;
      out:
        pop {{r1-r4, r12, lr}};
        msr APSR_nzcvq, r12;
        bx lr;
    ''', map_level, 80))

    # 3. map_class(r0 = actual_disp, r1 = group_id, r2 = r4_mask) -> (mapped_disp, updated_r4_mask) (8B SP aligned).
    map_class = plan.alloc(bytes(128))
    plan.put(map_class, assemble(f'''
        mrs r12, APSR;
        push {{r2-r7, r12, lr}};
        mov r4, r0; mov r5, r1; mov r6, r2;
        {n(cdisp_get)}
        cbz r0, keep;
        ldr r1, [r0]; cmp r1, #1; bne keep;
        cmp r4, #3; bhi keep;
        add r1, r0, #4; ldrb r2, [r1, r4];
        tst r2, #8; ite ne; movne r0, #0; moveq r0, #1;
        mov r1, r6;
        cmp r5, #31; bne out;
        cbz r1, out;
        tst r2, #4; beq hide_hist;
        movw r3, #0x333; orr r1, r1, r3; b out;
      hide_hist:
        movw r3, #0xFFF; bic r1, r1, r3; b out;
      keep:
        mov r0, r4; mov r1, r6;
      out:
        pop {{r2-r7, r12, lr}};
        msr APSR_nzcvq, r12;
        bx lr;
    ''', map_class, 128))

    # Hook Z fc histogram sampling gate (0x10447F4C) and widget gate (0x1036DA16).
    gate_hooks = []
    for site, expected, prologue, yes, no, extra_yes in (
        (GATE, GATE_EXPECTED, True, GATE_YES, GATE_NO, ''),
        (WIDGET_GATE, WIDGET_EXPECTED, False, WIDGET_YES, WIDGET_NO, 'movs r0, #0xc;'),
    ):
        if im.read(site, len(expected)) != expected:
            raise ValueError(f'Unexpected Z fc histogram gate at {site:#x}')
        if prologue:
            src = f'''
                push {{r4, lr}};
                movs r4, #0;
                {n(hist_on)}
                cmp r0, #0; bne accepted;
                ldr.w pc, ={no | 1};
              accepted:
                {extra_yes}
                ldr.w pc, ={yes | 1};
            '''
        else:
            src = f'''
                ldrb.w r0, [r0, #0x192];
                push {{r1-r4, r12, lr}};
                {n(hist_for_disp)}
                cmp r0, #0;
                pop {{r1-r4, r12, lr}};
                bne accepted;
                ldr.w pc, ={no | 1};
              accepted:
                {extra_yes}
                ldr.w pc, ={yes | 1};
            '''
        entry, code = plan.assemble(src, 96)
        plan.edit(site, jump(site, entry, len(expected)), 'Custom DISP: histogram gate', expected)
        gate_hooks.append(dict(site=hex(site), entry=hex(entry | 1), size=len(code),
                               resume_accept=hex(yes), resume_reject=hex(no)))

    # Hook all 38 Z fc presentation DISP readers from full_info_windows.py.
    disp_hooks = []
    for site, expected_hex, dest, mode, classifier, replay in WINDOWS:
        expected = bytes.fromhex(expected_hex)
        if im.read(site, len(expected)) != expected:
            raise ValueError(f'Unexpected Z fc Custom DISP window at {site:#x}')
        load_offset, prefix = PREFIXES.get(site, (0, ''))
        load_bytes = '.byte ' + ', '.join(str(x) for x in expected[load_offset:load_offset + 4]) + ';'

        if classifier is not None:
            if dest != 'r0':
                raise ValueError(f'Unexpected classifier dest register {dest} at {site:#x}')
            translate = f'''
                push {{r1, r2, r3, r5, r12, lr}};
                mov r1, r{classifier};
                mov r2, r4;
                {n(map_class)}
                mov r4, r1;
                pop {{r1, r2, r3, r5, r12, lr}};
            '''
        else:
            helper = map_level if mode == 3 else map_info
            if dest == 'r0':
                translate = f'''
                    push {{r1, r2, r3, r4, r12, lr}};
                    {n(helper)}
                    pop {{r1, r2, r3, r4, r12, lr}};
                '''
            elif dest == 'r1':
                translate = f'''
                    push {{r0, r2, r3, r4, r12, lr}};
                    mov r0, r1;
                    {n(helper)}
                    mov r1, r0;
                    pop {{r0, r2, r3, r4, r12, lr}};
                '''
            elif dest == 'r6':
                translate = f'''
                    push {{r0, r1, r2, r3, r12, lr}};
                    mov r0, r6;
                    {n(helper)}
                    mov r6, r0;
                    pop {{r0, r1, r2, r3, r12, lr}};
                '''
            else:
                raise ValueError(f'Unsupported dest register {dest} at {site:#x}')

        source = f'''
            {prefix};
            {load_bytes}
            {translate}
            {replay};
            ldr.w pc, ={site + len(expected) | 1};
        '''
        entry, code = plan.assemble(source, 160)
        plan.edit(site, jump(site, entry, len(expected)), 'Custom DISP: display reader', expected)
        disp_hooks.append(dict(site=hex(site), entry=hex(entry | 1), size=len(code),
                               dest=dest, mode=mode, classifier=classifier))

    plan.features['custom_disp'] = dict(
        helpers=dict(map_info=hex(map_info | 1), map_level=hex(map_level | 1), map_class=hex(map_class | 1)),
        gate_hooks=gate_hooks,
        disp_hooks=disp_hooks,
        disp_hook_count=len(disp_hooks),
        snapshot=hex(SNAPSHOT),
        disp_offset='0x192',
        camera_verified=False,
    )
    return plan.features['custom_disp']
