"""Film-style JPEG date stamp for Nikon Z fc C 1.81 (5 formats, 4 colors, optional glow, portrait rotation)."""
import struct

from ...assembly import assemble, constant as c, invoke as n, jump
from ...host import date_stamp as host
from ...platform import profile as camera_profile

_P = camera_profile.get()
_ENC = _P.anchor('jpeg_encode')
ENCODE_GATEWAY = _ENC.address       # 0x10096F7E
GATE = (ENCODE_GATEWAY, _ENC.stock, 'Date stamp gate at Z fc JPEG encode gateway')
RESUME = ENCODE_GATEWAY + len(_ENC.stock)
CALL_SITES = _P.data['jpeg_encode_calls']  # (0x100A621A, 0x100A6388, 0x100A65C4, 0x100A6732, 0x100A68CE)
INFO_FIELD = 0x3A4
# Verified on Z fc C 1.81 (-8 bytes vs Z30): shot-time latch @ 0x101D4398 (+0x261C), EXIF orient @ 0x102D1EAC (+0x260D)
DATE_OFFSET = 0x261C
ORIENTATION_OFFSET = 0x260D
COLOR_FIELD = 8
CACHE_INVALIDATE = 0x10204468       # Verified Thumb mcr p15,0,r2,c7,c6,1
CACHE_CLEAN = _P.natives['cache_clean']  # 0x1020442C

F_YB, F_CB, F_YS, F_CS, F_FMT, F_X0, F_Y0, F_TW, F_TH = 0, 4, 8, 12, 16, 20, 24, 28, 32
F_TEXT = 36
F_LUMA, F_CHROMA_B, F_CHROMA_R = 52, 53, 54
F_END = 56
F_OX, F_OY, F_GROW = 60, 64, 68
F_PASS, F_COLOR = 72, 76
F_BORDER = 80
F_DW, F_DH, F_ORIENT = 88, 92, 96
FRAME = 104


def _thumb_bl(site, target):
    offset = target - (site + 4)
    s = (offset >> 24) & 1
    j1 = (~((offset >> 23) ^ s)) & 1
    j2 = (~((offset >> 22) ^ s)) & 1
    return struct.pack('<2H', 0xF000 | (s << 10) | ((offset >> 12) & 0x3FF),
                       0xD000 | (j1 << 13) | (j2 << 11) | ((offset >> 1) & 0x7FF))


def _text():
    return (f'text_loop:ldrb r0,[r3],#1;cmp r0,#{host.TOKEN_END};beq text_done;'
            f'cmp r0,#{host.TOKEN_SPACE};bne not_space;movs r0,#{host.SPACE};strb r0,[r7],#1;b text_loop;'
            f'not_space:cmp r0,#{host.TOKEN_COLON};bne not_colon;movs r0,#{host.COLON};strb r0,[r7],#1;b text_loop;'
            f'not_colon:cmp r0,#{host.YEAR};bne field;movs r0,#{host.APOSTROPHE};strb r0,[r7],#1;'
            f'ldrh r0,[r5];subw r0,r0,#2000;bl stamp_two;b text_loop;'
            f'field:ldrb r0,[r5,r0];bl stamp_two;b text_loop;'
            f'text_done:')


def _cache_rows():
    return (f'stamp_rows:push {{r3-r7,lr}};mov r4,r0;'
            f'ldr r5,[r11,#{F_Y0}];ldr r6,[r11,#{F_TH}];adds r6,r6,r5;'
            f'rows_y:cmp r5,r6;bhs rows_y_done;'
            f'ldr r0,[r11,#{F_YB}];ldr r1,[r11,#{F_YS}];mla r0,r1,r5,r0;'
            f'ldr r1,[r11,#{F_X0}];adds r0,r0,r1;ldr r1,[r11,#{F_TW}];blx r4;'
            f'adds r5,#1;b rows_y;'
            f'rows_y_done:ldr r5,[r11,#{F_Y0}];ldr r0,[r11,#{F_FMT}];cmp r0,#2;bne rows_c;'
            f'lsrs r5,r5,#1;adds r6,#1;lsrs r6,r6,#1;'
            f'rows_c:cmp r5,r6;bhs rows_done;'
            f'ldr r0,[r11,#{F_CB}];ldr r1,[r11,#{F_CS}];mla r0,r1,r5,r0;'
            f'ldr r1,[r11,#{F_X0}];adds r0,r0,r1;ldr r1,[r11,#{F_TW}];adds r1,#1;bic r1,r1,#1;blx r4;'
            f'adds r5,#1;b rows_c;'
            f'rows_done:pop {{r3-r7,pc}};')


def _rect():
    return (f'stamp_rect:push {{r4-r10,lr}};mov r4,r0;mov r5,r1;mov r6,r2;mov r7,r3;'
            f'ldr r8,[r11,#{F_YS}];ldr r9,[r11,#{F_YB}];mla r9,r8,r5,r9;add r9,r9,r4;'
            f'mov r10,r7;ldrb r1,[r11,#{F_LUMA}];'
            f'luma_row:movs r0,#0;'
            f'luma_col:strb r1,[r9,r0];adds r0,#1;cmp r0,r6;blo luma_col;'
            f'add r9,r9,r8;subs r10,#1;bne luma_row;'
            f'adds r6,r6,r4;adds r6,#1;bic r6,r6,#1;bic r4,r4,#1;subs r6,r6,r4;'
            # NV12 shares one chroma row per pair. Cover [floor(y/2), ceil((y+h)/2)) once.
            f'ldr r8,[r11,#{F_CS}];ldr r9,[r11,#{F_CB}];ldr r10,[r11,#{F_FMT}];'
            f'cmp r10,#2;bne chroma_addr;adds r7,r7,r5;adds r7,#1;lsrs r7,r7,#1;lsrs r5,r5,#1;subs r7,r7,r5;'
            f'chroma_addr:mla r9,r5,r8,r9;add r9,r9,r4;'
            f'ldrb r1,[r11,#{F_CHROMA_B}];ldrb r3,[r11,#{F_CHROMA_R}];'
            f'chroma_row:movs r0,#0;'
            f'chroma_col:strb r1,[r9,r0];adds r0,#1;strb r3,[r9,r0];adds r0,#1;cmp r0,r6;blo chroma_col;'
            f'add r9,r9,r8;subs r7,#1;bne chroma_row;'
            f'pop {{r4-r10,pc}};')


def _place():
    return (f'stamp_place:push {{r4,lr}};ldr r12,[r11,#{F_ORIENT}];'
            f'cmp r12,#{host.ORIENT_CW};beq place_cw;cmp r12,#{host.ORIENT_CCW};beq place_ccw;'
            f'ldr r12,[r11,#{F_X0}];add r0,r0,r12;ldr r12,[r11,#{F_Y0}];add r1,r1,r12;pop {{r4,pc}};'
            f'place_cw:ldr r4,[r11,#{F_DW}];subs r4,r4,r0;subs r4,r4,r2;'
            f'ldr r12,[r11,#{F_X0}];add r0,r1,r12;ldr r12,[r11,#{F_Y0}];add r1,r4,r12;b place_swap;'
            f'place_ccw:ldr r4,[r11,#{F_DH}];subs r4,r4,r1;subs r4,r4,r3;'
            f'ldr r12,[r11,#{F_Y0}];add r1,r0,r12;ldr r12,[r11,#{F_X0}];add r0,r4,r12;'
            f'place_swap:mov r4,r2;mov r2,r3;mov r3,r4;pop {{r4,pc}};')


def _lighten():
    return (f'stamp_lighten:push {{r4-r10,lr}};mov r4,r0;mov r5,r1;mov r6,r2;mov r7,r3;'
            f'ldr r8,[r11,#{F_YS}];ldr r9,[r11,#{F_YB}];mla r9,r8,r5,r9;add r9,r9,r4;'
            f'ldr r10,[r11,#{F_FMT}];'
            # Keep this pass's three constant bytes in registers for the entire rectangle.
            f'ldrb r3,[r11,#{F_LUMA}];ldrb r12,[r11,#{F_CHROMA_B}];ldrb lr,[r11,#{F_CHROMA_R}];'
            f'light_row:mov r0,r5;cmp r10,#2;bne light_addr;lsrs r0,r0,#1;'
            f'light_addr:ldr r1,[r11,#{F_CS}];ldr r2,[r11,#{F_CB}];mla r2,r0,r1,r2;movs r0,#0;'
            f'light_col:ldrb r1,[r9,r0];cmp r1,r3;bhs light_next;'
            f'strb r3,[r9,r0];adds r1,r0,r4;bic r1,r1,#1;add r1,r1,r2;'
            f'strb r12,[r1];strb lr,[r1,#1];'
            f'light_next:adds r0,#1;cmp r0,r6;blo light_col;'
            f'add r9,r9,r8;adds r5,#1;subs r7,#1;bne light_row;'
            f'pop {{r4-r10,pc}};')


def _draw(table):
    return (
        f'stamp_draw:push {{r4-r11,lr}};sub sp,#{FRAME + 4};mov r11,sp;'
        f'mov r4,r1;mov r6,r2;movw r1,#{DATE_OFFSET};adds r5,r0,r1;'
        + c('r9', table)
        + f'cmp r3,#{host.STYLE_MAX};bhi stamp_out;'
        f'movs r0,#{len(host.PASS_GROWTH) - 1};movs r1,#0;tst r3,#{host.GLOW_FLAG};beq style_set;'
        f'movs r0,#0;movs r1,#{host.PASS_GROWTH[0]};'
        f'style_set:str r0,[r11,#{F_PASS}];str r1,[r11,#{F_BORDER}];and r3,r3,#{host.GLOW_FLAG - 1};'
        f'movs r0,#{host.COLOR_BYTES};mul r3,r3,r0;add r3,r3,r9;'
        f'add r3,r3,#{host.TABLE_COLORS};str r3,[r11,#{F_COLOR}];'
        f'ldrb r0,[r4];cmp r0,#1;beq format_ok;cmp r0,#2;bne stamp_out;'
        f'format_ok:str r0,[r11,#{F_FMT}];'
        f'ldrh r0,[r4,#0xA];cmp r0,#0;beq stamp_out;tst r0,#1;bne stamp_out;'
        f'ldrh r1,[r4,#0xC];cmp r1,#0;beq stamp_out;'
        f'ldr r2,[r11,#{F_FMT}];cmp r2,#2;bne rows_valid;tst r1,#1;bne stamp_out;rows_valid:'
        f'ldrh r2,[r4,#2];cmp r2,r0;blo stamp_out;str r2,[r11,#{F_YS}];'
        f'ldrh r2,[r4,#4];cmp r2,r0;blo stamp_out;str r2,[r11,#{F_CS}];'
        f'ldr r2,[r4,#0x14];cmp r2,#0;beq stamp_out;str r2,[r11,#{F_YB}];'
        f'ldr r2,[r4,#0x18];cmp r2,#0;beq stamp_out;str r2,[r11,#{F_CB}];'
        f'ldrh r0,[r5];subw r0,r0,#2000;cmp r0,#99;bhi stamp_out;'
        f'ldrb r0,[r5,#2];subs r0,#1;cmp r0,#11;bhi stamp_out;'
        f'ldrb r0,[r5,#3];subs r0,#1;cmp r0,#30;bhi stamp_out;'
        f'ldrb r0,[r5,#4];cmp r0,#23;bhi stamp_out;'
        f'ldrb r0,[r5,#5];cmp r0,#59;bhi stamp_out;'
        f'ldrb r0,[r5,#-{DATE_OFFSET - ORIENTATION_OFFSET}];cmp r0,#{host.ORIENT_CW};it hi;movhi r0,#0;'
        f'str r0,[r11,#{F_ORIENT}];'
        f'add r7,r11,#{F_TEXT};subs r3,r6,#1;movs r0,#{host.FORMAT_BYTES};mul r3,r3,r0;add r3,r3,r9;'
        f'add r3,r3,#{host.TABLE_FORMATS};'
        + _text()
        + f'add r6,r11,#{F_TEXT};subs r6,r7,r6;'
        + f'ldrh r8,[r4,#0xA];movw r0,#{host.MIN_SCALE};cmp r8,r0;it lo;movlo r8,r0;'
        f'add r2,r11,#{F_TEXT};add r3,r9,#{host.TABLE_ADVANCES};movs r0,#0;movs r1,#0;'
        f'width_loop:ldrb r10,[r2,r1];ldrb r10,[r3,r10];add r0,r0,r10;adds r1,#1;cmp r1,r6;blo width_loop;'
        f'subs r0,#{host.TRAILING_GAP};mul r0,r0,r8;movw r1,#{host.SCALE_DIVISOR};udiv r0,r0,r1;'
        f'ldr r2,[r11,#{F_BORDER}];mul r2,r2,r8;udiv r2,r2,r1;add r0,r0,r2,lsl #1;str r0,[r11,#{F_DW}];'
        f'movs r0,#{host.GLYPH_HEIGHT};mul r0,r0,r8;movw r1,#{host.SCALE_DIVISOR};udiv r0,r0,r1;'
        f'ldr r2,[r11,#{F_BORDER}];mul r2,r2,r8;udiv r2,r2,r1;add r0,r0,r2,lsl #1;str r0,[r11,#{F_DH}];'
        f'ldr r0,[r11,#{F_DW}];ldr r1,[r11,#{F_DH}];ldr r2,[r11,#{F_ORIENT}];cmp r2,#0;beq box_set;'
        f'mov r12,r0;mov r0,r1;mov r1,r12;'
        f'box_set:str r0,[r11,#{F_TW}];str r1,[r11,#{F_TH}];'
        f'ldrh r3,[r4,#0xA];movs r12,#{host.MARGIN_X_DIVISOR};udiv r12,r3,r12;'
        f'cmp r2,#{host.ORIENT_CCW};beq x_set;subs r12,r3,r12;subs r12,r12,r0;'
        f'x_set:cmp r12,#0;blt stamp_out;add r2,r12,r0;cmp r2,r3;bgt stamp_out;'
        f'bic r12,r12,#1;str r12,[r11,#{F_X0}];'
        f'ldr r2,[r11,#{F_ORIENT}];ldrh r3,[r4,#0xC];movs r12,#{host.MARGIN_Y_DIVISOR};udiv r12,r3,r12;'
        f'cmp r2,#{host.ORIENT_CW};beq y_set;subs r12,r3,r12;subs r12,r12,r1;'
        f'y_set:cmp r12,#0;blt stamp_out;add r2,r12,r1;cmp r2,r3;bgt stamp_out;'
        f'bic r12,r12,#1;str r12,[r11,#{F_Y0}];'
        + c('r0', CACHE_INVALIDATE | 1) + 'bl stamp_rows;'
        + c('r0', host.TABLE_PRIMITIVES + host.PRIMITIVE_BYTES * len(host.PRIMITIVES))
        + f'add r0,r0,r9;str r0,[r11,#{F_END}];'
        f'pass_loop:ldr r0,[r11,#{F_PASS}];cmp r0,#{len(host.PASS_GROWTH)};bhs passes_done;'
        f'ldr r1,[r11,#{F_COLOR}];add r2,r0,r0,lsl #1;add r1,r1,r2;'
        f'ldrb r2,[r1];strb r2,[r11,#{F_LUMA}];ldrb r2,[r1,#1];strb r2,[r11,#{F_CHROMA_B}];'
        f'ldrb r2,[r1,#2];strb r2,[r11,#{F_CHROMA_R}];'
        f'add r1,r9,#{host.TABLE_GROWTH};ldrb r1,[r1,r0];mul r1,r1,r8;movw r3,#{host.SCALE_DIVISOR};udiv r1,r1,r3;'
        f'ldr r2,[r11,#{F_BORDER}];mul r2,r2,r8;udiv r2,r2,r3;subs r2,r2,r1;'
        f'str r2,[r11,#{F_OX}];str r2,[r11,#{F_OY}];lsls r1,r1,#1;str r1,[r11,#{F_GROW}];'
        f'movs r5,#0;movs r4,#0;'
        f'glyph_loop:cmp r4,r6;bhs glyphs_done;'
        f'add r0,r11,#{F_TEXT};ldrb r7,[r0,r4];'
        # A separator advances the cursor without ever reading a glyph mask.
        f'cmp r7,#{host.SPACE};beq prim_done;'
        f'lsls r0,r7,#1;ldrh r10,[r9,r0];'
        f'mov r3,r9;add r3,r3,#{host.TABLE_PRIMITIVES};'
        f'prim_loop:ldr r0,[r11,#{F_END}];cmp r3,r0;bhs prim_done;'
        f'ldrb r0,[r3];lsr r0,r10,r0;tst r0,#1;beq prim_next;push {{r3,r12}};'
        f'ldrb r0,[r3,#1];adds r0,r0,r5;ldrb r1,[r3,#3];adds r1,r1,r0;mul r0,r0,r8;mul r1,r1,r8;'
        f'movw r12,#{host.SCALE_DIVISOR};udiv r0,r0,r12;udiv r1,r1,r12;subs r2,r1,r0;'
        f'ldr r1,[r11,#{F_OX}];adds r0,r0,r1;'
        f'ldrb r1,[r3,#2];ldrb r3,[r3,#4];adds r3,r3,r1;mul r1,r1,r8;mul r3,r3,r8;'
        f'udiv r1,r1,r12;udiv r3,r3,r12;subs r3,r3,r1;ldr r12,[r11,#{F_OY}];add r1,r1,r12;'
        f'cmp r2,#0;beq prim_skip;cmp r3,#0;beq prim_skip;'
        f'ldr r12,[r11,#{F_GROW}];add r2,r2,r12;add r3,r3,r12;bl stamp_place;'
        f'ldr r12,[r11,#{F_PASS}];cmp r12,#{len(host.PASS_GROWTH) - 1};beq prim_opaque;'
        f'bl stamp_lighten;b prim_skip;prim_opaque:bl stamp_rect;'
        f'prim_skip:pop {{r3,r12}};'
        f'prim_next:adds r3,#{host.PRIMITIVE_BYTES};b prim_loop;'
        f'prim_done:add r0,r9,#{host.TABLE_ADVANCES};ldrb r0,[r0,r7];adds r5,r5,r0;'
        f'adds r4,#1;b glyph_loop;'
        f'glyphs_done:ldr r0,[r11,#{F_PASS}];adds r0,#1;str r0,[r11,#{F_PASS}];b pass_loop;'
        f'passes_done:' + c('r0', CACHE_CLEAN | 1) + 'bl stamp_rows;'
        f'stamp_out:add sp,#{FRAME + 4};pop {{r4-r11,pc}};'
        f'stamp_two:movs r1,#10;udiv r2,r0,r1;mls r0,r2,r1,r0;strb r2,[r7],#1;strb r0,[r7],#1;bx lr;'
        + _cache_rows() + _rect() + _lighten() + _place())


def _gate(get, state_offset, grain=None, lut=None, pre_hooks=()):
    sites = ''.join(c('r1', site + 5) + 'cmp r5,r1;beq gate_hit;' for site in CALL_SITES)
    if pre_hooks:
        before = ''.join(f'ldr r0,[sp];mov r1,r4;mov r2,r5;{n(h)}' for h in pre_hooks)
    else:
        before = ''
        if lut:
            from .photo_lut import gate_call as lut_gate_call
            before += lut_gate_call(lut)
        if grain:
            from .film_grain import gate_call
            before += gate_call(grain)
    return (
        f'push {{r0-r3,r5,lr}};mov r5,lr;{sites}b gate_out;'
        f'gate_hit:{before}{n(get)}cmp r0,#0;beq gate_out;'
        + c('r1', state_offset)
        + f'ldr r2,[r0,r1];adds r1,#{COLOR_FIELD};ldr r3,[r0,r1];subs r1,r2,#1;cmp r1,#{len(host.FORMATS) - 1};bhi gate_out;'
        f'ldr r0,[sp];ldr r1,[r0];cmp r1,#0;beq gate_out;'
        f'ldr.w r0,[r4,#{INFO_FIELD}];cmp r0,#0;beq gate_out;bl stamp_draw;'
        f'gate_out:pop {{r0-r3,r5,lr}};push.w {{r4-r8,lr}};movs r6,#1;mov r5,r0;movs r1,#0;'
        f'.balign 4;ldr.w pc,[pc,#0];.word {RESUME | 1};')


def build_core(address, table, get, state_offset, grain=None, lut=None, pre_hooks=()):
    return assemble(_gate(get, state_offset, grain, lut, pre_hooks) + _draw(table), address, 2048)


def add(plan):
    for site in CALL_SITES:
        if plan.image.read(site, 4) != _thumb_bl(site, ENCODE_GATEWAY):
            raise ValueError(f'Unexpected stock Z fc JPEG encode call at {site:#x}')
    control = plan.features['date_stamp_control']
    get = int(plan.features['menu_framework']['functions']['get'], 16)
    table = plan.alloc(host.font_table())
    entry = plan.address
    grain = plan.features.get('film_grain')
    grain_hook = int(grain['hook'], 16) if grain and 'gate_entry' not in grain else None
    plut = plan.features.get('photo_lut')
    plut_hook = int(plut['hook'], 16) if plut and 'gate_entry' not in plut else None
    pre_hooks = tuple(getattr(plan, 'jpeg_encode_hooks', ()))
    code = build_core(entry, table, get, control['state_offset'], grain_hook, plut_hook, pre_hooks)
    plan.alloc(code)
    address, expected, name = GATE
    plan.edit(address, jump(address, entry, len(expected)), name, expected)
    plan.features['date_stamp'] = dict(
        gate=hex(address), gate_entry=hex(entry | 1), resume=hex(RESUME | 1),
        code_bytes=len(code), font_table=hex(table),
        call_sites=[hex(site) for site in CALL_SITES],
        date_offset=hex(DATE_OFFSET), orientation_offset=hex(ORIENTATION_OFFSET),
        camera_verified=False,
    )
