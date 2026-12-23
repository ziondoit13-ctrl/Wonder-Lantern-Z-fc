"""Card builds: 48x48 ready checkmark badge on Nikon Z fc photo live view."""
import struct

from ...assembly import assemble, constant as c, invoke as n, jump
from ...platform.zfc_181 import BASE
from . import ready_banner_image as art

SHOW_MS = 1200
PIXEL_ALIGN = 256
TOP = 64
ARMED, SHOWING, ERASE, DONE = 1, 2, 3, 4


def badge():
    width, height, pixels = art.badge()
    if width % 16 or height % 8:
        raise ValueError('Banner buffers must be 16 x 8 aligned')
    return width, height, pixels


def descriptor(pixels, width, height, x, y):
    d = bytearray(0x5C)
    struct.pack_into('<3I', d, 0, 1, 0, pixels)
    struct.pack_into('<4h', d, 0x10, 0, 0, width, height)
    struct.pack_into('<4h', d, 0x18, x, y, x + width, y + height)
    d[0x20] = 0xFF
    struct.pack_into('<h', d, 0x40, 360)
    struct.pack_into('<2I', d, 0x4C, width, height)
    return bytes(d)


def add(plan, count):
    if not getattr(plan, 'card', False):
        raise ValueError('The ready banner exists only in SD card builds')
    prof = plan.profile
    anc = prof.exports['osd.image_draw']
    site, expected = anc.address, anc.stock
    if any(edit.offset == site - BASE for edit in plan.edits):
        raise ValueError('The ready banner and battery-percent use the same draw call')
    image_fn = prof.natives['vg_image']
    rect_fn = prof.natives['vg_rect']
    vg_geti = prof.natives['vg_geti']
    vg_seti = prof.natives['vg_seti']
    memcpy_arm = prof.natives['memcpy']
    ms_clock = prof.data['ms_clock']
    target = prof.data['draw_target']
    osd_target = prof.data['osd_target']
    view_kind = prof.data['view_kind']
    ui_phase = prof.data['ui_service_phase']
    busy0, busy1 = prof.data['overlay_busy']
    vg_blend = prof.data['vg_blend']
    vg_blend_src = prof.data['vg_blend_src']

    width, height, pixels = badge()
    x = (720 - width) // 2
    if plan.tail_base % PIXEL_ALIGN:
        raise ValueError('The tail base is not aligned for the banner pixels')
    pixel = plan.alloc(pixels, alignment=PIXEL_ALIGN)
    template = plan.alloc(descriptor(pixel, width, height, x, TOP))
    state = plan.alloc(bytes(64))

    start = plan.alloc(bytes(96))
    plan.put(start, assemble(f'''
        push {{r4,lr}};
        {c('r4', state)}{c('r0', ms_clock)}ldr r0,[r0];str r0,[r4,#4];
        dmb ish;movs r0,#{ARMED};str r0,[r4];
        movs r0,#1;pop {{r4,pc}};
    ''', start, 96))
    plan.on_load(start)

    count_call = f'''ldr r0,[r4,#12];adds r0,#1;str r0,[r4,#12];
        {c('r0', target)}ldrb r0,[r0];strb r0,[r4,#16];{c('r0', view_kind)}ldrb r0,[r0];strb r0,[r4,#17];
        {c('r0', ui_phase)}ldrb r0,[r0];strb r0,[r4,#18];movs r1,#0;
        {c('r0', busy0)}ldr r0,[r0];cbz r0,b0_z;orrs r1,#1;b0_z:
        {c('r0', busy1)}ldr r0,[r0];cbz r0,b1_z;orrs r1,#2;b1_z:strb r1,[r4,#19];'''
    count_draw = 'ldr r0,[r4,#20];adds r0,#1;str r0,[r4,#20];'

    draw = plan.alloc(bytes(768))
    pre_image = getattr(plan, 'overlay_pre_image', None)
    pre_image_code = (f'''push {{r0, r1, r2, r3}};
        {n(pre_image)}
        cmp r0, #0;
        pop {{r0, r1, r2, r3}};
        bne after_image;''' if pre_image else '')
    overlay_extras = ''.join(n(cb) for cb in getattr(plan, 'overlay_draw_extras', ()))
    plan.put(draw, assemble(f'''
        {pre_image_code}
        {n(image_fn)}
        after_image:
        push {{r4-r7}};sub sp,#0x60;
        {c('r4', state)}{count_call}ldr r6,[r4];
        cmp r6,#{ARMED};blo out;cmp r6,#{ERASE};bhi out;
        {c('r0', target)}ldrb r0,[r0];cmp r0,#{osd_target};bne away;
        {c('r0', view_kind)}ldrb r0,[r0];cmp r0,#0;bne away;
        {c('r0', ui_phase)}ldrb r0,[r0];cmp r0,#1;beq phase_ok;cmp r0,#2;bne away;
        phase_ok:
        {c('r0', busy0)}ldr r0,[r0];cmp r0,#0;bne away;
        {c('r0', busy1)}ldr r0,[r0];cmp r0,#0;bne away;
        {c('r0', ms_clock)}ldr r5,[r0];ldr r7,[r4,#4];subs r7,r5,r7;
        cmp r6,#{ERASE};beq erase;
        cmp r6,#{SHOWING};beq showing;
        str r5,[r4,#4];movs r7,#0;movs r6,#{SHOWING};str r6,[r4];
        showing:
        movw r0,#{SHOW_MS};cmp r7,r0;bhs erase;
        mov r0,sp;{c('r1', template)}movs r2,#0x5C;{n(memcpy_arm, thumb=False)}
        mov r0,sp;{n(image_fn)}
        {count_draw}b out;
        erase:
        movw r0,#{vg_blend};{n(vg_geti)}mov r6,r0;
        movw r0,#{vg_blend};movw r1,#{vg_blend_src};{n(vg_seti)}
        movw r0,#{x};str r0,[sp];movw r0,#{480 - TOP - height};str r0,[sp,#4];
        movw r0,#{width};str r0,[sp,#8];movs r0,#{height};str r0,[sp,#12];
        movs r0,#0;str r0,[sp,#16];str r0,[sp,#20];str r0,[sp,#24];
        mov r0,sp;{n(rect_fn)}
        movw r0,#{vg_blend};mov r1,r6;{n(vg_seti)}
        movs r0,#{DONE};str r0,[r4];b out;
        away:
        cmp r6,#{SHOWING};bne out;movs r0,#{ERASE};str r0,[r4];
        out:
        add sp,#0x60;pop {{r4-r7}};
        {overlay_extras}
        add sp,#0x5c;pop {{pc}};
    ''', draw, 768))
    plan.edit(site, jump(site, draw, len(expected)), 'Ready banner on the Z fc live view', expected)
    plan.features['ready_banner'] = dict(
        site=hex(site), draw=hex(draw | 1), on_load=hex(start | 1), state=hex(state),
        template=hex(template), pixels=hex(pixel), size=[width, height],
        box=[x, TOP, width, height], features=count, show_ms=SHOW_MS,
    )
