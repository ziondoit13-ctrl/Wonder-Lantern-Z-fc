"""Sixth DISP page (top info + histogram + virtual horizon) on Nikon Z fc C 1.81."""
from ...assembly import jump
from .full_info_windows import PREFIXES, WINDOWS

FULL_INFO_DISP = 5
HISTOGRAM_MASK = 0xC182A3F0
CYCLE_SITE = 0x1037159A
CYCLE_EXPECTED = bytes.fromhex('90f89201083d2c5c022c')
CYCLE_NATIVE_RET = 0x103715A5
CYCLE_FULL_INFO_DEST = 0x103715C9


def add(plan):
    hooks = []

    def hook(site, expected, source, name):
        entry, code = plan.assemble(source, 256)
        plan.edit(site, jump(site, entry, len(expected)), name, expected)
        hooks.append(dict(site=hex(site), entry=hex(entry | 1), size=len(code),
                          resume=hex(site + len(expected)), name=name))

    hook(CYCLE_SITE, CYCLE_EXPECTED, f'''
        ldrb.w r0, [r0, #0x192]; subs r5, #8;
        cmp r0, #3; beq full_info;
        cmp r0, #5; bne native;
        movs r0, #3;
      native:
        ldrb r4, [r5, r0]; cmp r4, #2;
        ldr.w pc, ={CYCLE_NATIVE_RET:#x};
      full_info:
        movs r4, #5;
        ldr.w pc, ={CYCLE_FULL_INFO_DEST:#x};
    ''', 'Insert full-information DISP page')

    for site, expected_hex, dest, mode, classifier, replay in WINDOWS:
        expected = bytes.fromhex(expected_hex)
        load_offset, prefix = PREFIXES.get(site, (0, ''))
        source = f'''
            {prefix};
            .byte {', '.join(str(x) for x in expected[load_offset:load_offset + 4])};
            push {{r12}}; mrs r12, APSR; push {{r12}};
            cmp {dest}, #5; bne unchanged;
            mov.w {dest}, #{mode};
        '''
        if classifier is not None:
            source += f'''
                cmp r{classifier}, #31; bne unchanged;
                movw r12, #{HISTOGRAM_MASK & 0xFFFF}; movt r12, #{HISTOGRAM_MASK >> 16}; ldr r12, [r12];
                cmp r12, #0; beq unchanged;
                movw r12, #0x111; orr.w r4, r4, r12;
            '''
        source += f'''
          unchanged:
            pop {{r12}}; msr APSR_nzcvq, r12; pop {{r12}};
            {replay};
            ldr.w pc, ={site + len(expected) | 1:#x};
        '''
        hook(site, expected, source, 'Full-information native display reader')
    return hooks
