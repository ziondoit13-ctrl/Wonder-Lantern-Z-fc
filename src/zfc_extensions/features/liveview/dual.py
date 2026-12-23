"""Histogram + horizon + full-information DISP page (liveview-dual) on Nikon Z fc C 1.81."""
import struct

from ...assembly import constant, jump
from . import full_info

GATE = 0x10447F4C
WIDGET_GATE = 0x1036DA16
HISTOGRAM = 0xC182A3EC
HISTOGRAM_TABLE = 0x107439D0
SNAPSHOT = 0xC2016C84

GATE_EXPECTED = bytes.fromhex('8d4810b5002490f89201022812d1')
GATE_YES = 0x10447F5A
GATE_NO = 0x10447F80

# WIDGET_GATE is 2-byte aligned (0x1036DA16), so extend to 10 bytes covering `movs r0, #0xc`.
WIDGET_EXPECTED = bytes.fromhex('90f89201022803d10c20')
WIDGET_YES = 0x1036DA20
WIDGET_NO = 0x1036DA26


def _gate_source(prologue, yes, no, extra_yes=''):
    pro = f'push {{r4, lr}}; movs r4, #0; {constant("r0", SNAPSHOT)}' if prologue else ''
    return f'''
        {pro}
        ldrb.w r0, [r0, #0x192];
        cmp r0, #2; beq accepted;
        cmp r0, #3; beq accepted;
        cmp r0, #5; beq accepted;
        ldr.w pc, ={no | 1:#x};
      accepted:
        {extra_yes}
        ldr.w pc, ={yes | 1:#x};
    '''


def add(plan):
    im = plan.image
    if im.words(HISTOGRAM_TABLE + 31 * 4, 1) != (HISTOGRAM,):
        raise ValueError('Unexpected Z fc histogram descriptor binding')
    if im.words(HISTOGRAM + 4, 9) != (0x444,) * 9:
        raise ValueError('Unexpected Z fc histogram visibility masks')

    hooks = []
    for site, expected, prologue, yes, no, extra_yes in (
        (GATE, GATE_EXPECTED, True, GATE_YES, GATE_NO, ''),
        (WIDGET_GATE, WIDGET_EXPECTED, False, WIDGET_YES, WIDGET_NO, 'movs r0, #0xc;'),
    ):
        entry, code = plan.assemble(_gate_source(prologue, yes, no, extra_yes), 96)
        plan.edit(site, jump(site, entry, len(expected)), 'Histogram DISP gate', expected)
        hooks.append(dict(site=hex(site), entry=hex(entry | 1), size=len(code),
                          resume_accept=hex(yes), resume_reject=hex(no)))

    mask_address = im.rom(HISTOGRAM + 4, 36)
    plan.edit(mask_address, struct.pack('<9I', *([0xCCC] * 9)),
              'Histogram visibility masks', struct.pack('<9I', *([0x444] * 9)))

    full_info_hooks = full_info.add(plan)
    plan.features['liveview_dual'] = dict(
        hooks=hooks,
        mask_rom_address=hex(mask_address),
        histogram_ram=hex(HISTOGRAM),
        snapshot=hex(SNAPSHOT),
        disp_offset='0x192',
        full_info_disp=full_info.FULL_INFO_DISP,
        full_info_hooks=full_info_hooks,
        camera_verified=False,
    )
