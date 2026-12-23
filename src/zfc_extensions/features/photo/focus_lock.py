"""Focus limit per lens and focus distance readout on Nikon Z fc C 1.81 (Capstone-verified)."""
from ...assembly import assemble, constant as c, invoke as n, jump
from ..research.lensdrv_hook import SITES, stock as drive_stock, BUFFER
from .focus_lock_payload import CODE, SHA256, SIZE
from ...platform.zfc_181 import BASE

STATE_CELL = 0xC1836610       # +0x18 of page-0 record 0xC18365F8
DRIVE, DRAW, MENU, STATE, TEXT, LEVEL = 0, 4, 8, 12, 16, 20
MS_CLOCK = 0xC18EBB60
UI_SERVICE_PHASE = 0xC18233E4
LOAD_AFTER_MS = 3000


def prepare(plan):
    code = bytes(CODE)
    if len(code) != SIZE or len(code) % 4:
        raise ValueError('Focus limit payload is truncated')
    entries = plan.alloc(code, alignment=8)
    plan.focus_lock_entries = entries
    if not getattr(plan, 'card', False):
        loader = plan.alloc(bytes(64))
        plan.put(loader, assemble(f'''
            push {{r4, lr}};
            {c('r0', MS_CLOCK)} ldr r0, [r0]; {c('r1', LOAD_AFTER_MS)} cmp r0, r1; blo done;
            {c('r0', UI_SERVICE_PHASE)} ldrb r0, [r0]; cbz r0, done;
            ldr.w r3, ={(entries + STATE) | 1}; blx r3;
            done: pop {{r4, pc}};
        ''', loader, 64))
        plan.imu_extras = list(getattr(plan, 'imu_extras', ())) + [loader]
        plan.focus_lock_loader = loader
    return entries


def add(plan, readout=True):
    entries = getattr(plan, 'focus_lock_entries', None) or prepare(plan)
    if plan.image.words(STATE_CELL, 1) != (0,):
        raise ValueError('Focus limit state cell is not zero in stock data')
    prof = plan.profile
    draw_site = prof.exports['osd.image_draw'].address
    overlay = getattr(plan, 'overlay_available', False)
    if readout and not overlay and any(edit.offset == draw_site - BASE for edit in plan.edits):
        raise ValueError('focus-lock and battery-percent / the ready banner use the same draw call')
    site = SITES[0x48]
    if plan.image.read(site, 12) != drive_stock(0x48, site):
        raise ValueError('Unexpected stock bytes at the Z fc lens drive command 0x48 builder')
    drive = plan.alloc(bytes(64))
    plan.put(drive, assemble(f'''
        push {{r0, r1, r2, r3, r12, lr}};
        movs r1, #0x48;
        ldr.w r3, ={(entries + DRIVE) | 1}; blx r3;
        pop {{r0, r1, r2, r3, r12, lr}};
        push.w {{r4, r5, r6, r7, r8, lr}};
        mov r4, r0;
        movs r0, #0x48;
        ldr.w r12, ={BUFFER | 1}; blx r12;
        ldr.w pc, ={(site + 12) | 1};
    ''', drive, 64))
    plan.edit(site, jump(site, drive, 12), 'Focus limit: lens drive command 0x48', drive_stock(0x48, site))
    draw = None
    if readout:
        draw = add_readout(plan, entries)
    if getattr(plan, 'card', False):
        start = plan.alloc(bytes(24))
        plan.put(start, assemble(f'''push {{r4, lr}}; ldr.w r3, ={(entries + STATE) | 1}; blx r3;
            movs r0, #1; pop {{r4, pc}};''', start, 24))
        plan.on_load(start)
    elif not readout:
        raise ValueError('focus-lock without the readout needs a card build (its on-load call reads the settings)')
    plan.features['focus_lock'] = dict(
        payload_sha256=SHA256, payload_bytes=SIZE, source='modules/focus_lock/focus_lock.c',
        entries=hex(entries), state_cell=hex(STATE_CELL), drive_site=hex(site), drive_stub=hex(drive),
        draw_site=hex(draw_site) if draw else None, draw_stub=hex(draw) if draw else None,
        level_type=bool(draw and getattr(plan, 'level_get', None)),
        readout=bool(draw), settings_file='WL-FOCUS.CFG',
        settings_load=(hex(plan.focus_lock_loader) + ' (IMU task, 3 s after boot)') if getattr(plan, 'focus_lock_loader', None) else 'card loader on-load call',
        lens_data=dict(distance='0xC2502A70 u16', serial='0xC2502B90 u32',
                       position='0xC237FC88 s16', scale='0xC237CF14 u8', focal='0xC2016FF4 u16'),
        camera_verified=False)


def add_readout(plan, entries):
    prof = plan.profile
    anc = prof.exports['osd.image_draw']
    draw_site, draw_expected = anc.address, anc.stock
    image_fn = prof.natives['vg_image']
    if plan.image.read(draw_site, len(draw_expected)) != draw_expected:
        raise ValueError('Unexpected stock bytes at the Z fc image draw call')
    from .focus_lock_glyphs import place
    atlas = place(plan)
    level_get = getattr(plan, 'level_get', None)
    choice = (f'''ldr.w r3, ={level_get | 1}; blx r3; cbz r0, nochoice; ldr r0, [r0];
        nochoice: mov r1, r0;''') if level_get else 'movs r1, #0;'
    portrait_ctrl = plan.features.get('portrait_ui_control')
    if portrait_ctrl:
        p_get = int(portrait_ctrl['functions']['portrait_get'], 16) & ~1
        bypass_on = f'push {{r0, r1}}; {n(p_get)} cbz r0, fl_byp_on; movs r1, #1; str r1, [r0, #12]; fl_byp_on: pop {{r0, r1}};'
        bypass_off = f'push {{r0, r1}}; {n(p_get)} cbz r0, fl_byp_off; movs r1, #0; str r1, [r0, #12]; fl_byp_off: pop {{r0, r1}};'
    else:
        bypass_on = bypass_off = ''
    if getattr(plan, 'overlay_available', False):
        level_choice = (f'''{n(level_get)} cbz r0, nochoice; ldr r0, [r0];
            nochoice: mov r1, r0;''') if level_get else 'movs r1, #0;'
        level_hook = plan.alloc(bytes(128))
        plan.put(level_hook, assemble(f'''
            push {{r4, lr}};
            mov r4, r0;
            {level_choice}
            {bypass_on}
            mov r0, r4; {n(entries + LEVEL)}
            {bypass_off}
            pop {{r4, pc}};
        ''', level_hook, 128))
        plan.overlay_pre_image = level_hook
        draw_hook = plan.alloc(bytes(48))
        plan.put(draw_hook, assemble(f'''
            push {{r4, lr}};
            {c('r0', atlas)} {n(entries + DRAW)}
            pop {{r4, pc}};
        ''', draw_hook, 48))
        plan.overlay_draw_extras = list(getattr(plan, 'overlay_draw_extras', ())) + [draw_hook]
        return draw_hook
    draw = plan.alloc(bytes(160))
    plan.put(draw, assemble(f'''
        push {{r0, r1, r2, r3}};
        {choice}
        {bypass_on}
        ldr r0, [sp]; ldr.w r3, ={(entries + LEVEL) | 1}; blx r3;
        {bypass_off}
        cmp r0, #0;
        pop {{r0, r1, r2, r3}};
        bne skip;
        {n(image_fn)}
        b drawn;
        skip: movs r0, #0;
        drawn: push {{r0, r1}};
        ldr.w r0, ={atlas}; ldr.w r3, ={(entries + DRAW) | 1}; blx r3;
        pop {{r0, r1}};
        add sp, #0x5c; pop {{pc}};
    ''', draw, 160))
    plan.edit(draw_site, jump(draw_site, draw, len(draw_expected)), 'Focus limit: distance readout', draw_expected)
    return draw
