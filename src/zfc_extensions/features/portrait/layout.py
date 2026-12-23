"""Portrait layout for photo live-view, i-menu, sliders and histogram on Nikon Z fc C 1.81.

Gated on PHOTO_BACKEND == 1 (rear LCD only; EVF == 4 automatically stays landscape).
Every ROM/RAM address and displaced hook window has been verified by Capstone
disassembly against Nikon Z fc C 1.81 (BASE = 0x10020000).
"""
import struct

from ...assembly import assemble, constant as c, invoke as n, jump

# Verified Z fc C 1.81 OpenVG renderer entries
RECT = 0x1046E370
CLEAR = 0x1046E8B2
FRAME = 0x1046E730
IMAGE = 0x1046EBD0
IMAGE2 = 0x1046F726
IMAGE3 = 0x1046FF56
TEXT_CALL = 0x1054E4C2
LOAD_MATRIX = 0x105097CE
CLEAR_INNER_RECT_RETURN = 0x1046E903

ORIENTATION = 0x10218AD6
TARGET = 0xC180877C
TARGET_READER = 0x103BD3AA
TARGET_LITERAL = 0x103BD448
OSD_TARGET = 2
VIEW_KIND = 0xC182CF20
VIEW_KIND_LITERAL = 0x1030E3B0
UI_SERVICE_PHASE = 0xC18233E4
PHOTO_BACKEND = 0xC181B270     # 1 = rear LCD, 4 = EVF (EVF stays landscape)
OVERLAY_BUSY = (0xC2016B20, 0xC2016B14)

REFRESH_REQUEST = 0x10323274
REFRESH_EXPECTED = bytes.fromhex('ca48032128f17afe')
REDRAW = 0x1044BF70
REDRAW_PREDICATE = 0x1044BA87
REDRAW_ALL = 0x1F
REDRAW_EXPECTED = bytes.fromhex('70b5c84d0e461446')
REDRAW_LITERAL, REDRAW_R5 = ((REDRAW + 2 + 4) & ~3) + 0x320, 0xC1823E10
REQ_MAGIC, REQ_CAPACITY = 0x31525657, 64
PERIODIC_CALLER = 0x1032327D

UI_STATE, UI_TABLE = 0xC182CF20, 0xC201A560
UPD_HELPER = 0x103024C4
EVT_MAGIC, EVT_CAPACITY = 0x31455657, 128
POSE_BYTE = 0xC1D41F18 + 0x90  # 0xC1D41FA8
ACTION_HALF, ACTION_RELEASE, ACTION_TURNED = 0x13, 0x00, 0x49
HOLD_UPDATES = 5
R_HOLD = 32
INJECT_HALF_PRESS = False

TRAVERSE, TRAVERSE_EXPECTED = 0x102BB95A, bytes.fromhex('2de9f843' '9c30' '8946' '0027')
TRV_MAGIC, TRV_CAPACITY = 0x31545657, 64
LIVE_CONTAINER, REDRAW_CALLBACK = 0xC2017CBC, 0x1044BAC1
LIVE_CONTAINER_LITERALS = (0x10323FCC, 0x10324418, 0x10324FC8, 0x103259D0, 0x10325DF4, 0x10326238)
MARK_ALL, REDRAW_NOW = 0x1044C1EA, 0x1044C1DC
MARK_ALL_EXPECTED = bytes.fromhex('6ff63bbc')
REDRAW_NOW_EXPECTED = bytes.fromhex('2d4a743a126a02b1002101f0c8be')
FULL_PAGE_REDRAW = 0x1030889A
FULL_PAGE_REDRAW_EXPECTED = bytes.fromhex('2de9f04f0026054687b043f1')
DRAW_BUSY = 0xC1823DD0
REPAINT_BY_FULL_REDRAW = True
REPAINT_BY_MARKING = False
REDRAW_IMMEDIATELY = False
MARK_RECORDED = True
BACKGROUND_DRAW = 0x1047BD53
PASS_GAP = 8
DRAW_SITE, DRAW_EXPECTED = 0x102BB990, bytes.fromhex('e26c12b149462046')
DRAW_CALL, DRAW_SKIP = 0x102BB998, 0x102BB99A
WID_CAPACITY = 256

EVENT_HOOKS = (
    ('action', 0x1030E1C8, '0146794802787948', f'mov r1,r0;ldr r0,={UI_STATE:#x};ldrb r2,[r0];ldr r0,={UI_TABLE:#x};'),
    ('update', 0x1030E1D8, '10b5f4f773f90028', 'push {r4,lr};CALL_UPD_HELPERcmp r0,#0;'),
    ('pair', 0x1030E1F6, '03466d4802786d4850f82200', f'mov r3,r0;ldr r0,={UI_STATE:#x};ldrb r2,[r0];ldr r0,={UI_TABLE:#x};ldr.w r0,[r0,r2,lsl #2];'),
    ('slot20', 0x1030E20A, '014668480278684850f82200', f'mov r1,r0;ldr r0,={UI_STATE:#x};ldrb r2,[r0];ldr r0,={UI_TABLE:#x};ldr.w r0,[r0,r2,lsl #2];'),
)
REPAINT_HOOK = False
LOG, LOG_MAGIC, LOG_CAPACITY = 112, 0x314C5657, 256

KINDS = dict(image=0, rect=1, clear=2, frame=3, text=5, image2=6, image3=7)

MENU_VIEW = 3
MENU_TOP, MENU_CELL_W, MENU_CELL_H, MENU_SPLIT = 280, 120, 72, 352
MENU_BACKDROP = (0, 280, 720, 146)
MENU_GRID_Y = 440
MENU_TITLE = (200, 280, -120, 150)
MENU_BAR = (428, 400, -340, 240)
MENU_MODE = 4

NAV_MOVE, NAV_MOVE_EXPECTED = 0x1051E8C8, bytes.fromhex('ec49' '0a78' '091d' '01ebc201')
CURSOR_GET_EXPECTED = bytes.fromhex('5f485c4990300078')
CURSOR_SET_EXPECTED = bytes.fromhex('2de9fc41c84c0546')
NAV_MOVE_RESUME = NAV_MOVE + len(NAV_MOVE_EXPECTED)
NAV_TABLE, NAV_BLOCK = 0xC1831560, 0xC201D390
CURSOR_GET, CURSOR_SET = 0x1042335E, 0x10423A3C
NAV_TURN = {1: 0x1023, 2: 0x0132}

MINI_MODE = 8
MINI_Y = 720 - 320
MINI_NUM, MINI_SHIFT = 683, 10
SLIDER_VIEWS = (11, 12, 13)
SLIDER_MODE = 16
SLIDER_DY = 188
SLIDER_LAYOUT = (
    (80, 190, 340, 406, -92, SLIDER_DY, 1),
    (190, 530, 340, 406, -120, SLIDER_DY, 1),
    (530, 640, 340, 406, -148, SLIDER_DY, 1),
    (100, 262, 406, 430, -127, SLIDER_DY, 1),
    (262, 380, 406, 430, -127, SLIDER_DY, 1),
    (430, 592, 406, 430, -185, SLIDER_DY, 1),
    (600, 720, 0, 60, -236, 0, 1),
)
SLIDER_BUTTONS = (
    ((93, 358, 80, 48), -92),
    ((203, 358, 314, 48), -120),
    ((547, 358, 80, 48), -148),
)
SLIDER_ROW_BOX = (93, 358, 534, 48)
SLIDER_CORNER = (636, 4, 80, 48)

HIST_BINS = 0xC2017890
HIST_DESC_TABLE = 0x107439D0
HIST_MASKS, HIST_MASK_COUNT = 0xC182A3F0, 9     # descriptor 0xC182A3EC + 4
HIST_SNAPSHOT = 0xC2016C84
HIST_SNAPSHOT_LITERAL = 0x10448184
HIST_DISP, HIST_PAGE = HIST_SNAPSHOT + 0x192, 2  # Z fc DISP byte is +0x192 (vs +0x196 on Z30!)
HIST_DUAL_PAGES = (2, 3, 5)
MS_CLOCK = 0xC18EBB60
HIST_X, HIST_Y, HIST_CW, HIST_H = 288, 550, 3, 72
HIST_LW = 1
HIST_W = 64 * HIST_CW
HIST_INTERVAL = 80
HIST_BG, HIST_BAR, HIST_LINE = 0x00000080, 0xE6E6E6FF, 0xFFFFFFFF
H_ON, H_DIRTY, H_MS, H_SAVED, H_ORI, H_COLOR, H_FN = 0, 4, 8, 12, 16, 20, 24
H_FULL, H_PART, H_OVERLAP, H_MASKS, H_BLEND, H_PREV = 28, 32, 36, 40, 76, 80
VG_SETI, VG_GETI, VG_BLEND_MODE, VG_BLEND_SRC = 0x1050989E, 0x10509914, 0x1104, 0x2000
LAYOUT_BITS = 4 | 8 | 16


def hist_bars(bins):
    peak = min(max(bins), sum(bins) >> 6)
    d = peak * 4
    out = []
    for i in range(64):
        s = sum(bins[4 * i:4 * i + 4]) * HIST_H
        out.append(0 if not d else min(HIST_H, s // d))
    return out


def hist_box(ori, px, py, w, h):
    return panel_box(ori, px, py, w, h)


def hist_prims(ori, bars, prev, full):
    out = []

    def prim(fn, px, py, w, h, colour):
        out.append((fn, hist_box(ori, px, py, w, h), colour))

    changed = bool(full)
    if full:
        prim('rect', HIST_X, HIST_Y, HIST_W, HIST_H, HIST_BG)
    for i, h in enumerate(bars):
        cx = HIST_X + i * HIST_CW
        if not full:
            if h == prev[i]:
                continue
            prim('rect', cx, HIST_Y, HIST_CW, HIST_H, HIST_BG)
            changed = True
        if h:
            prim('rect', cx, HIST_Y + HIST_H - h, HIST_CW, h, HIST_BAR)
    if changed:
        for i in (1, 2, 3):
            prim('rect', HIST_X + i * (HIST_W // 4), HIST_Y, HIST_LW, HIST_H, HIST_LINE)
        prim('rect', HIST_X, HIST_Y, HIST_W, HIST_LW, HIST_LINE)
        prim('rect', HIST_X, HIST_Y + HIST_H - HIST_LW, HIST_W, HIST_LW, HIST_LINE)
        prim('rect', HIST_X, HIST_Y, HIST_LW, HIST_H, HIST_LINE)
        prim('rect', HIST_X + HIST_W - HIST_LW, HIST_Y, HIST_LW, HIST_H, HIST_LINE)
    return out


CODE_DIR = {4: 0, 5: 1, 2: 2, 3: 3}
DIR_CODE = {v: k for k, v in CODE_DIR.items()}
CODE_TURN = {ori: sum(DIR_CODE[(turn >> (CODE_DIR[code] * 4)) & 15] << ((code - 2) * 4) for code in (2, 3, 4, 5))
             for ori, turn in NAV_TURN.items()}

TOUCH, TOUCH_EXPECTED = 0x104C01F0, bytes.fromhex('2de9f043' '93b0' '0646')
TOUCH_CALL, TOUCH_VIEW_LIMIT = 0x102F4D84, 0x12
TOUCH_CALL_EXPECTED = bytes.fromhex('1228' '03a8' '02d2' 'cbf134fa')
TOUCH_EVENT_COPY = 0x1044E1F8
T_NONE, T_MAPPED, T_CANCEL, T_MINI = 0, 1, 2, 3
LIVE_CONTROLS = (
    ('touch_shutter', (2, 128, 80, 48)),
    ('i_button', (660, 128, 58, 48)),
    ('hint_button', (306, 372, 106, 48)),
    ('shutter', (128, 430, 124, 48)),
    ('aperture', (266, 430, 104, 48)),
    ('iso', (436, 430, 153, 48)),
)
LIVE_CANCEL = tuple(box for name, box in LIVE_CONTROLS if name != 'hint_button') + ((195, 372, 328, 48),)
MENU_BAR_BOX = (400, 428, 320, 52)
TOUCH_END = 0x7FFF
TCH_MAGIC, TCH_CAPACITY = 0x31485657, 64


def scale_mini(v):
    return (v * MINI_NUM) >> MINI_SHIFT


def locate_mini(x, y, w, h):
    if w >= FULL_W and h >= FULL_H:
        return 0, x, y, w, h
    return 4, scale_mini(x), scale_mini(y) + MINI_Y, max(1, scale_mini(w)), max(1, scale_mini(h))


def touch_tables():
    live, menu, slider = [], [], []
    for (x, y, w, h), dx in SLIDER_BUTTONS:
        px, py = x + dx, y + SLIDER_DY
        slider.append((T_MAPPED, px, py, px + w, py + h, -dx, -SLIDER_DY))
    x, y, w, h = SLIDER_CORNER
    _, px, py, _, _ = locate_slider(x, y, w, h)
    slider.append((T_MAPPED, px, py, px + w, py + h, x - px, y - py))
    for name, (x, y, w, h) in LIVE_CONTROLS:
        if name in ('shutter', 'aperture', 'iso'):
            _, px, py, pw, ph = locate(x, y, w, h)
            slider.append((T_MAPPED, px, py, px + pw, py + ph, x - px, y - py))
    for x, y, w, h in (SLIDER_ROW_BOX, SLIDER_CORNER) + LIVE_CANCEL:
        slider.append((T_CANCEL, x, y, x + w, y + h, 0, 0))
    for _, (x, y, w, h) in LIVE_CONTROLS:
        _, px, py, pw, ph = locate(x, y, w, h)
        live.append((T_MAPPED, px, py, px + pw, py + ph, x - px, y - py))
    for x, y, w, h in LIVE_CANCEL:
        live.append((T_CANCEL, x, y, x + w, y + h, 0, 0))
    for slot in range(12):
        x, y = MENU_CELL_W * (slot % 6), MENU_TOP + MENU_CELL_H * (slot // 6)
        px, py = MENU_CELL_W * (slot & 3), MENU_GRID_Y + MENU_CELL_H * (slot >> 2)
        menu.append((T_MAPPED, px, py, px + MENU_CELL_W, py + MENU_CELL_H, x - px, y - py))
    x, y, w, h = MENU_BAR_BOX
    menu.append((T_MAPPED, x + MENU_BAR[2], y + MENU_BAR[3], x + MENU_BAR[2] + w, y + MENU_BAR[3] + h, -MENU_BAR[2], -MENU_BAR[3]))
    return live, menu, slider


def portrait_point(ori, X, Y):
    return (480 - Y, X) if ori == 2 else (Y, 720 - X)


def touch_press(mode, X, Y):
    ori = mode & 3
    px, py = portrait_point(ori, X, Y)
    if mode & MINI_MODE:
        return (T_MINI, 0, 0) if py >= MINI_Y else (T_CANCEL, 0, 0)
    live, menu, slider = touch_tables()
    for kind, a0, a1, a2, a3, ox, oy in (menu if mode & MENU_MODE else slider if mode & SLIDER_MODE else live):
        if kind == T_MAPPED and a0 <= px < a2 and a1 <= py < a3:
            return T_MAPPED, ox, oy
        if kind == T_CANCEL and a0 <= X < a2 and a1 <= Y < a3:
            return T_CANCEL, 0, 0
    return (T_CANCEL if mode & MENU_MODE else T_NONE), 0, 0


def touch_map(mode, state, ox, oy, event):
    e = bytearray(event)
    flag, kind = e[8], e[9]
    X, Y = struct.unpack_from('<2H', e, 0x12)
    ori = mode & 3
    if kind == 9 or not ori:
        return bytes(e), T_NONE, ox, oy
    if kind == 1 and flag == 1:
        state, ox, oy = touch_press(mode, X, Y)
    if state == T_CANCEL:
        e[8], e[9] = 0, 9
    elif state in (T_MAPPED, T_MINI):
        px, py = portrait_point(ori, X, Y)
        if state == T_MAPPED:
            nx, ny = px + ox, py + oy
        else:
            nx, ny = (px * 3) >> 1, ((py - MINI_Y) * 3) >> 1
        struct.pack_into('<2H', e, 0x12, max(0, min(719, nx)), max(0, min(479, ny)))
    if flag == 0 or kind == 3:
        state = T_NONE
    return bytes(e), state, ox, oy


def turn_code(ori, code):
    if 2 <= code <= 5:
        return (CODE_TURN[ori] >> ((code - 2) * 4)) & 15
    return code


HOOKS = (
    ('rect', RECT, '2de9f041044688b0', 'push.w {r4-r8,lr};mov r4,r0;sub sp,#0x20;'),
    ('clear', CLEAR, 'f0b589b00446002041f22116', 'push {r4-r7,lr};sub sp,#0x24;mov r4,r0;movs r0,#0;movw r6,#0x1121;'),
    ('frame', FRAME, '2de9f04f87b08a46', 'push.w {r4-r11,lr};sub sp,#0x1c;mov r10,r1;'),
    ('image', IMAGE, '2de9f04fb7b04ff0000a', 'push.w {r4-r11,lr};sub sp,#0xdc;mov.w r10,#0;'),
    ('image2', IMAGE2, '2de9f04fbdb00446406a', 'push.w {r4-r11,lr};sub sp,#0xf4;mov r4,r0;ldr r0,[r0,#0x24];'),
    ('image3', IMAGE3, '2de9f04faa4904464068', None),
)
TEXT_EXPECTED = bytes.fromhex('bbf784f9022141f22210')

SIZES = dict(portrait_f2fix=96, portrait_fix2f=96, portrait_focus=128, portrait_locate=768,
             portrait_rect=320, portrait_image=320, portrait_image3=320, portrait_text=448,
             portrait_hook=768, portrait_log=512, portrait_touch=640,
             portrait_hprim=128, portrait_hist=1536, portrait_hmask=192)
R_BYPASS = 12
R_MODE, R_PENDING, R_REPAINT, R_PASSES, R_FORCED = 16, 20, 24, 28, 32
R_KINDS, R_TARGETS, R_PHASES, R_BUSY, R_COPIES = 36, 40, 44, 48, 52
STUB_SIZE = 96

TOP_BAND, BOTTOM_BAND = 52, 428
LEFT_COLUMN, RIGHT_COLUMN = 120, 600
SHIFT_Y = 120
FULL_W, FULL_H = 600, 400
THIN = 3
AF_X0, AF_Y0, AF_X1, AF_Y1 = 68, 48, 652, 434
SPLIT_X, ROW = 360, 52

LAYOUT = (
    (0, 200, 0, 52, 0, 0, 2),
    (200, 490, 0, 52, -166, 0, 2),
    (490, 720, 0, 52, -506, 44, 2),
    (600, 720, 40, 90, -238, -44, 1),
    (350, 370, 68, 80, -120, 44, 1),
    (195, 525, 360, 428, -120, 187, 1),
    (0, 100, 428, 480, 0, 188, 2),
    (100, 262, 428, 480, -127, 240, 2),
    (262, 380, 428, 480, -127, 240, 2),
    (380, 430, 428, 480, -238, 188, 2),
    (430, 592, 428, 480, -185, 240, 2),
    (592, 720, 428, 480, -224, 188, 2),
)


def locate_slider(x, y, w, h):
    return locate(x, y, w, h, SLIDER_LAYOUT + LAYOUT)


def locate(x, y, w, h, rules=LAYOUT):
    if w >= FULL_W and h >= FULL_H:
        return 0, x, y, w, h
    cy = y + (h >> 1)
    cx = x + (w >> 1)
    for cx0, cx1, cy0, cy1, dx, dy, status in rules:
        if cx0 <= cx < cx1 and cy0 <= cy < cy1:
            return status, x + dx, y + dy, w, h
    if cy < TOP_BAND:
        return (2, x, y, w, h) if x < SPLIT_X else (2, x - 240, y + ROW, w, h)
    if cy >= BOTTOM_BAND:
        return (2, x, y + 240 - ROW, w, h) if x < SPLIT_X else (2, x - 240, y + 240, w, h)
    cx = x + (w >> 1)
    if cx < LEFT_COLUMN:
        return 1, x, y + SHIFT_Y, w, h
    if cx >= RIGHT_COLUMN:
        return 1, x - 240, y + SHIFT_Y, w, h
    return 1, x - 120, y + SHIFT_Y, w, h


def locate_menu(x, y, w, h):
    if w >= FULL_W and h >= FULL_H:
        return 0, x, y, w, h
    bx, by, bw, bh = MENU_BACKDROP
    if x == bx and w >= 700 and 260 <= y <= 300:
        return 1, 0, MENU_GRID_Y, 480, 3 * MENU_CELL_H
    cy = y + (h >> 1)
    if MENU_TOP <= cy < MENU_BAR[0]:
        row = 0 if cy < MENU_SPLIT else 1
        if w <= 2:
            col = 0 if x < 2 else (x + 2) // MENU_CELL_W - 1
        else:
            col = (x + (w >> 1)) // MENU_CELL_W if x + (w >> 1) >= 0 else 0
        col = max(0, min(5, col))
        slot = row * 6 + col
        return (1, x + MENU_CELL_W * ((slot & 3) - col),
                y + (MENU_GRID_Y - MENU_TOP) + MENU_CELL_H * ((slot >> 2) - row), w, h)
    if MENU_TITLE[0] <= cy < MENU_TITLE[1]:
        dx = -236 if x >= 600 else MENU_TITLE[2]
        return 1, x + dx, y + MENU_TITLE[3], w, h
    if cy >= MENU_BAR[0] and x >= MENU_BAR[1]:
        return 1, x + MENU_BAR[2], y + MENU_BAR[3], w, h
    return 3, x, y, w, h


def nav_target(ori, direction, slot):
    turned = (NAV_TURN[ori] >> (direction * 4)) & 15
    col, row = slot & 3, slot >> 2
    if turned == 0:
        row = (row + 2) % 3
    elif turned == 1:
        row = (row + 1) % 3
    elif turned == 2:
        col = (col + 1) & 3
    else:
        col = (col + 3) & 3
    return row * 4 + col


def panel_box(ori, px, py, pw, ph):
    if ori == 2:
        return py, px, ph, pw
    return 720 - py - ph, 480 - px - pw, ph, pw


def hist_page_test(reg, pages, yes):
    return ''.join(f'cmp {reg},#{page};beq {yes};' for page in pages)


def hist_sources(f, hst, pages=(HIST_PAGE,), hist_fn=None):
    code = {}
    bx = {ori: hist_box(ori, HIST_X, HIST_Y, HIST_W, HIST_H) for ori in (1, 2)}
    hist_check = (f"{n(hist_fn)}cmp r0,#0;bne on_page;b decided;on_page:movs r5,#1;"
                  if hist_fn is not None else
                  f"{c('r0', HIST_DISP)}ldrb r0,[r0];{hist_page_test('r0', pages, 'on_page')}b decided;on_page:movs r5,#1;")
    hmask_check = (f"{n(hist_fn)}cmp r0,#0;bne on_page;b decided;on_page:movs r5,#1;"
                   if hist_fn is not None else
                   f"{c('r1', HIST_DISP)}ldrb r1,[r1];{hist_page_test('r1', pages, 'on_page')}b decided;on_page:movs r5,#1;")
    code['portrait_hprim'] = f"""push {{r4-r6,lr}};sub sp,#32;ldr r5,[r4,#{H_ORI}];cmp r5,#2;bne grip1;
        str r1,[sp];str r0,[sp,#4];str r3,[sp,#8];str r2,[sp,#12];b colour;
        grip1:rsb r6,r1,#720;sub r6,r6,r3;str r6,[sp];rsb r6,r0,#480;sub r6,r6,r2;str r6,[sp,#4];str r3,[sp,#8];str r2,[sp,#12];
        colour:ldr r6,[r4,#{H_COLOR}];str r6,[sp,#16];movs r6,#0;str r6,[sp,#20];str r6,[sp,#24];str r6,[sp,#28];
        ldr r6,[r4,#{H_FN}];mov r0,sp;blx r6;add sp,#32;pop {{r4-r6,pc}};"""

    def prim(fn, x, y, w, h, colour):
        def load(reg, v):
            return f'movw {reg},#{v};' if isinstance(v, int) else f'mov {reg},{v};'
        return (f"{c('r0', colour)}str r0,[r4,#{H_COLOR}];{c('r0', f[fn] | 1)}str r0,[r4,#{H_FN}];"
                + load('r0', x) + load('r1', y) + load('r2', w) + load('r3', h) + n(f['portrait_hprim']))

    lw = HIST_LW
    lines = ''.join(prim('raw_rect', HIST_X + i * (HIST_W // 4), HIST_Y, lw, HIST_H, HIST_LINE) for i in (1, 2, 3))
    lines += prim('raw_rect', HIST_X, HIST_Y, HIST_W, lw, HIST_LINE) + prim('raw_rect', HIST_X, HIST_Y + HIST_H - lw, HIST_W, lw, HIST_LINE)
    lines += prim('raw_rect', HIST_X, HIST_Y, lw, HIST_H, HIST_LINE) + prim('raw_rect', HIST_X + HIST_W - lw, HIST_Y, lw, HIST_H, HIST_LINE)
    code['portrait_hist'] = f"""push {{r4-r11,lr}};sub sp,#76;ldr r9,[r0,#{R_MODE}];{c('r3', hst)}add r4,r0,r3;mov r10,r1;mov r11,r2;
        movs r5,#0;tst r9,#{LAYOUT_BITS};bne decided;ldr r0,[r4,#{H_SAVED}];cmp r0,#0;beq decided;
        {hist_check}
        decided:ldr r6,[r4,#{H_ON}];cmp r6,#0;beq fresh;cmp r5,#0;beq erase;cmp r6,r10;beq fresh;
        erase:str r6,[r4,#{H_ORI}];{c('r0', VG_BLEND_MODE)}{n(VG_GETI)}str r0,[r4,#{H_BLEND}];movw r0,#{VG_BLEND_MODE};movw r1,#{VG_BLEND_SRC};{n(VG_SETI)}{prim('raw_rect', HIST_X, HIST_Y, HIST_W, HIST_H, 0)}movw r0,#{VG_BLEND_MODE};ldr r1,[r4,#{H_BLEND}];{n(VG_SETI)}movs r0,#0;str r0,[r4,#{H_ON}];
        fresh:cmp r5,#0;beq done;
        cmp r10,#2;bne own1;movw r0,#{bx[2][0]};movw r1,#{bx[2][1]};b own;own1:movw r0,#{bx[1][0]};movw r1,#{bx[1][1]};
        own:ldm r11,{{r2,r3,r6,r7}};cmp r6,#0;ble clear_ok;cmp r7,#0;ble clear_ok;
        add r8,r0,#{HIST_H};cmp r2,r8;bge clear_ok;add r8,r2,r6;cmp r0,r8;bge clear_ok;
        add r8,r1,#{HIST_W};cmp r3,r8;bge clear_ok;add r8,r3,r7;cmp r1,r8;bge clear_ok;
        movs r0,#1;str r0,[r4,#{H_DIRTY}];ldr r0,[r4,#{H_OVERLAP}];adds r0,#1;str r0,[r4,#{H_OVERLAP}];b done;
        clear_ok:{c('r0', MS_CLOCK)}ldr r8,[r0];
        ldr r0,[r4,#{H_ON}];cmp r0,#0;beq go;ldr r0,[r4,#{H_DIRTY}];cmp r0,#0;bne go;
        ldr r0,[r4,#{H_MS}];sub r0,r8,r0;cmp r0,#{HIST_INTERVAL};blo done;
        go:str r8,[r4,#{H_MS}];
        {c('r0', HIST_BINS)}movs r1,#0;movs r2,#0;movs r3,#0;
        total:ldr r6,[r0,r3,lsl #2];add r1,r1,r6;cmp r6,r2;it hi;movhi r2,r6;adds r3,#1;cmp r3,#256;blo total;
        lsr r1,r1,#6;cmp r2,r1;it hi;movhi r2,r1;lsl r7,r2,#2;
        movs r5,#0;
        bar:add r1,r0,r5,lsl #4;ldm r1,{{r1,r2,r3,r6}};add r1,r1,r2;add r1,r1,r3;add r1,r1,r6;
        movs r2,#{HIST_H};mul r1,r1,r2;movs r6,#0;cmp r7,#0;beq stored;
        divide:cmp r6,#{HIST_H};bhs stored;cmp r1,r7;blo stored;sub r1,r1,r7;adds r6,#1;b divide;
        stored:strb r6,[sp,r5];adds r5,#1;cmp r5,#64;blo bar;
        ldr r0,[r4,#{H_ON}];movs r9,#1;cmp r0,#0;beq full_set;ldr r9,[r4,#{H_DIRTY}];
        full_set:str r10,[r4,#{H_ORI}];{c('r0', VG_BLEND_MODE)}{n(VG_GETI)}str r0,[r4,#{H_BLEND}];movw r0,#{VG_BLEND_MODE};movw r1,#{VG_BLEND_SRC};{n(VG_SETI)}movs r8,#0;cmp r9,#0;beq columns;movs r8,#1;
        ldr r0,[r4,#{H_FULL}];adds r0,#1;str r0,[r4,#{H_FULL}];
        {prim('raw_rect', HIST_X, HIST_Y, HIST_W, HIST_H, HIST_BG)}
        columns:movs r5,#0;
        column:ldrb r6,[sp,r5];cmp r9,#0;bne draw_bar;add r0,r4,#{H_PREV};ldrb r0,[r0,r5];cmp r0,r6;beq next_bar;
        movs r8,#1;movs r0,#{HIST_CW};mul r11,r5,r0;add r11,r11,#{HIST_X};
        {prim('raw_rect', 'r11', HIST_Y, HIST_CW, HIST_H, HIST_BG)}
        draw_bar:ldrb r6,[sp,r5];cmp r6,#0;beq next_bar;movs r0,#{HIST_CW};mul r11,r5,r0;add r11,r11,#{HIST_X};movw r7,#{HIST_Y + HIST_H};sub r7,r7,r6;
        {prim('raw_rect', 'r11', 'r7', HIST_CW, 'r6', HIST_BAR)}
        next_bar:ldrb r6,[sp,r5];add r0,r4,#{H_PREV};strb r6,[r0,r5];adds r5,#1;cmp r5,#64;blo column;
        cmp r8,#0;beq settled;cmp r9,#0;bne lines;ldr r0,[r4,#{H_PART}];adds r0,#1;str r0,[r4,#{H_PART}];
        lines:{lines}
        settled:movw r0,#{VG_BLEND_MODE};ldr r1,[r4,#{H_BLEND}];{n(VG_SETI)}str r10,[r4,#{H_ON}];movs r0,#0;str r0,[r4,#{H_DIRTY}];
        done:add sp,#76;pop {{r4-r11,pc}};"""
    code['portrait_hmask'] = f"""push {{r4-r6,lr}};{c('r1', hst)}add r4,r0,r1;movs r5,#0;
        ldr r1,[r0];cmp r1,#1;bne decided;ldr r1,[r0,#{R_MODE}];tst r1,#3;beq decided;tst r1,#{LAYOUT_BITS};bne decided;
        {hmask_check}
        decided:ldr r1,[r4,#{H_SAVED}];{c('r2', HIST_MASKS)}add r12,r4,#{H_MASKS};movs r3,#0;
        cmp r5,#0;beq restore;cmp r1,#0;bne out;
        save:ldr r6,[r2,r3,lsl #2];str r6,[r12,r3,lsl #2];movs r6,#0;str r6,[r2,r3,lsl #2];adds r3,#1;cmp r3,#{HIST_MASK_COUNT};blo save;
        movs r1,#1;str r1,[r4,#{H_SAVED}];b out;
        restore:cmp r1,#0;beq out;
        back:ldr r6,[r12,r3,lsl #2];str r6,[r2,r3,lsl #2];adds r3,#1;cmp r3,#{HIST_MASK_COUNT};blo back;
        movs r1,#0;str r1,[r4,#{H_SAVED}];
        out:pop {{r4-r6,pc}};"""
    return code


def sources(f, state_offset, runtime, layout, touch=None, slider_layout=None, hst=None, hist_pages=(HIST_PAGE,), hist_fn=None):
    if slider_layout is None:
        slider_layout = layout
    if runtime != R_MODE:
        raise ValueError('Runtime words moved')
    k = KINDS
    code = {}
    if touch is not None:
        code['portrait_touch'] = touch_source(f, state_offset, **touch)
    code['portrait_f2fix'] = '''
        ubfx r1,r0,#23,#8;sub r1,r1,#127;cmn r1,#8;blt zero;
        ubfx r2,r0,#0,#23;orr r2,r2,#0x800000;
        subs r3,r1,#15;bge left;rsbs r3,r3,#0;lsr r2,r2,r3;b sign;
        left:cmp r3,#8;bge zero;lsl r2,r2,r3;
        sign:cmp r0,#0;it lt;rsblt r2,r2,#0;mov r0,r2;bx lr;
        zero:movs r0,#0;bx lr;'''
    code['portrait_fix2f'] = '''
        cmp r0,#0;beq done;
        ands r3,r0,#0x80000000;it ne;rsbne r0,r0,#0;
        clz r1,r0;rsb r1,r1,#31;subs r2,r1,#23;blt small;
        lsr r0,r0,r2;b pack;
        small:rsbs r2,r2,#0;lsl r0,r0,r2;
        pack:bfc r0,#23,#9;add r1,r1,#119;orr r0,r0,r1,lsl #23;orr r0,r0,r3;
        done:bx lr;'''
    code['portrait_focus'] = f'''
        lsrs r2,r0,#24;ubfx r3,r0,#16,#8;ubfx r12,r0,#8,#8;
        cmp r2,#0xc0;blo green;cmp r3,#0x80;bhs green;cmp r12,#0x60;blo box;
        green:cmp r3,#0xc0;blo no;cmp r2,#0x40;bhs no;cmp r12,#0x40;bhs no;
        box:{c('r2', VIEW_KIND)}ldrb r2,[r2];cmp r2,#{MENU_VIEW};beq no;
        ldr r2,[r1];cmp r2,#{AF_X0};blt no;
        ldr r3,[r1,#8];add r2,r2,r3;movw r3,#{AF_X1};cmp r2,r3;bgt no;
        ldr r2,[r1,#4];cmp r2,#{AF_Y0};blt no;
        ldr r3,[r1,#12];add r2,r2,r3;movw r3,#{AF_Y1};cmp r2,r3;bgt no;
        movs r0,#1;bx lr;no:movs r0,#0;bx lr;'''
    code['portrait_locate'] = f'''push {{r4-r8,lr}};mov r12,r0;ldm r0,{{r0-r3}};
        movw r4,#{FULL_W};cmp r2,r4;blt sized;movw r4,#{FULL_H};cmp r3,r4;bge keep;
        sized:{c('r4', VIEW_KIND)}ldrb r4,[r4];cmp r4,#{MENU_VIEW};beq menu;
        {c('r6', layout)}sub r4,r4,#{SLIDER_VIEWS[0]};cmp r4,#{len(SLIDER_VIEWS) - 1};bhi rules;{c('r6', slider_layout)}
        rules:add r4,r0,r2,asr #1;add r5,r1,r3,asr #1;
        rule:ldrsh r7,[r6];movw r8,#0x7fff;cmp r7,r8;beq zones;
        cmp r4,r7;blt next;ldrsh r7,[r6,#2];cmp r4,r7;bge next;
        ldrsh r7,[r6,#4];cmp r5,r7;blt next;ldrsh r7,[r6,#6];cmp r5,r7;bge next;
        ldrsh r7,[r6,#8];add r0,r0,r7;ldrsh r7,[r6,#10];add r1,r1,r7;
        stm r12,{{r0-r3}};ldrsh r0,[r6,#12];pop {{r4-r8,pc}};
        next:adds r6,#16;b rule;
        zones:add r4,r1,r3,asr #1;cmp r4,#{TOP_BAND};blt top;
        movw r5,#{BOTTOM_BAND};cmp r4,r5;bge bottom;
        add r4,r0,r2,asr #1;cmp r4,#{LEFT_COLUMN};blt middle;
        movw r5,#{RIGHT_COLUMN};cmp r4,r5;bge right;
        sub r0,r0,#120;b middle;
        right:sub r0,r0,#240;
        middle:add r1,r1,#{SHIFT_Y};stm r12,{{r0-r3}};movs r0,#1;pop {{r4-r8,pc}};
        top:movw r5,#{SPLIT_X};cmp r0,r5;blt bar;sub r0,r0,#240;add r1,r1,#{ROW};b bar;
        bottom:movw r5,#{SPLIT_X};cmp r0,r5;blt lower;sub r0,r0,#240;add r1,r1,#240;b bar;
        lower:add r1,r1,#{240 - ROW};
        bar:stm r12,{{r0-r3}};movs r0,#2;pop {{r4-r8,pc}};
        keep:movs r0,#0;pop {{r4-r8,pc}};
        mini:movw r4,#{MINI_NUM};mul r0,r0,r4;asr r0,r0,#{MINI_SHIFT};mul r1,r1,r4;asr r1,r1,#{MINI_SHIFT};add r1,r1,#{MINI_Y};
        mul r2,r2,r4;asr r2,r2,#{MINI_SHIFT};cmp r2,#1;it lt;movlt r2,#1;
        mul r3,r3,r4;asr r3,r3,#{MINI_SHIFT};cmp r3,#1;it lt;movlt r3,#1;
        stm r12,{{r0-r3}};movs r0,#4;pop {{r4-r8,pc}};
        menu:{c('r4', NAV_TABLE)}ldrb r4,[r4];cmp r4,#0;bne mini;
        cmp r0,#{MENU_BACKDROP[0]};bne m_cy;movw r4,#700;cmp r2,r4;blt m_cy;
        movw r4,#260;cmp r1,r4;blt m_cy;movw r4,#300;cmp r1,r4;bgt m_cy;
        movs r0,#0;movw r1,#{MENU_GRID_Y};movw r2,#480;movw r3,#{3 * MENU_CELL_H};b m_store;
        m_cy:add r5,r1,r3,asr #1;
        movw r4,#{MENU_TOP};cmp r5,r4;blt m_title;movw r4,#{MENU_BAR[0]};cmp r5,r4;bge m_bar;
        movs r6,#0;movw r4,#{MENU_SPLIT};cmp r5,r4;it ge;movge r6,#1;
        cmp r2,#2;bgt m_cx;cmp r0,#2;blt m_col0;adds r4,r0,#2;mvn r8,#0;b m_div;
        m_cx:add r4,r0,r2,asr #1;movs r8,#0;
        m_div:movs r7,#0;
        m_loop:cmp r4,#{MENU_CELL_W};blt m_q;subs r4,#{MENU_CELL_W};adds r7,#1;b m_loop;
        m_q:add r7,r7,r8;cmp r7,#0;bge m_hi;
        m_col0:movs r7,#0;
        m_hi:cmp r7,#5;it gt;movgt r7,#5;
        add r4,r6,r6,lsl #1;add r4,r7,r4,lsl #1;
        and r5,r4,#3;sub r5,r5,r7;movs r8,#{MENU_CELL_W};mla r0,r5,r8,r0;
        lsr r5,r4,#2;sub r5,r5,r6;movs r8,#{MENU_CELL_H};mla r1,r5,r8,r1;add r1,r1,#{MENU_GRID_Y - MENU_TOP};b m_store;
        m_title:cmp r5,#{MENU_TITLE[0]};blt m_none;
        movw r4,#600;cmp r0,r4;blt m_title_dx;sub r0,r0,#236;b m_title_y;
        m_title_dx:sub r0,r0,#{-MENU_TITLE[2]};
        m_title_y:add r1,r1,#{MENU_TITLE[3]};b m_store;
        m_bar:movw r4,#{MENU_BAR[1]};cmp r0,r4;blt m_none;movw r4,#{-MENU_BAR[2]};sub r0,r0,r4;add r1,r1,#{MENU_BAR[3]};b m_store;
        m_none:movs r0,#3;pop {{r4-r8,pc}};
        m_store:stm r12,{{r0-r3}};movs r0,#1;pop {{r4-r8,pc}};'''
    code['portrait_rect'] = f'''push {{r4-r6,lr}};sub sp,#24;mov r4,r0;mov r5,r1;str r2,[sp,#16];
        cmp r2,#{k['clear']};bne not_thin;{c('r0', VIEW_KIND)}ldrb r0,[r0];cmp r0,#{MENU_VIEW};beq not_thin;
        ldr r0,[r4,#8];cmp r0,#{THIN};ble done;ldr r0,[r4,#12];cmp r0,#{THIN};ble done;
        not_thin:ldm r4,{{r0-r3}};rsb r1,r1,#480;sub r1,r1,r3;
        stm sp,{{r0-r3}};ldr r2,[sp,#16];cmp r2,#{k['rect']};bne locate;
        ldr r0,[r4,#16];mov r1,sp;{n(f['portrait_focus'])}cmp r0,#0;bne done;
        locate:mov r0,sp;{n(f['portrait_locate'])}cmp r0,#0;beq done;
        cmp r0,#3;bne moved;ldr r0,[sp,#16];cmp r0,#{k['clear']};bne done;movs r0,#0;str r0,[r4,#8];str r0,[r4,#12];b done;
        moved:mov r12,r0;
        ldm sp,{{r0-r3}};cmp r2,#480;ble placed;movs r0,#0;movw r2,#480;
        cmp r12,#2;bne placed;add r3,r3,#{ROW};
        placed:cmp r5,#2;bne other;str r1,[r4];str r0,[r4,#4];b sizes;
        other:rsb r6,r1,#720;sub r6,r6,r3;str r6,[r4];rsb r6,r0,#480;sub r6,r6,r2;str r6,[r4,#4];
        sizes:str r3,[r4,#8];str r2,[r4,#12];
        done:add sp,#24;pop {{r4-r6,pc}};'''
    code['portrait_image'] = f'''push {{r4-r7,lr}};sub sp,#20;mov r4,r0;mov r5,r1;
        ldrh r0,[r4,#0x40];cmp r0,#0;beq upright_source;movw r1,#360;cmp r0,r1;bne done;
        upright_source:
        ldrsh r0,[r4,#0x14];ldrsh r1,[r4,#0x10];sub r6,r0,r1;
        ldrsh r0,[r4,#0x16];ldrsh r1,[r4,#0x12];sub r7,r0,r1;
        cmp r6,#0;ble done;cmp r7,#0;ble done;
        cmp r2,#{k['image2']};bne size;movw r0,#700;cmp r6,r0;blt size;movw r0,#400;cmp r7,r0;bge done;
        size:ldr r0,[r4];cmp r0,#1;beq box;
        ldrsh r0,[r4,#0x1c];ldrsh r1,[r4,#0x18];sub r6,r0,r1;
        ldrsh r0,[r4,#0x1e];ldrsh r1,[r4,#0x1a];sub r7,r0,r1;
        cmp r6,#0;ble done;cmp r7,#0;ble done;
        box:ldrsh r0,[r4,#0x18];ldrsh r1,[r4,#0x1a];mov r2,r6;mov r3,r7;
        stm sp,{{r0-r3}};ldr r0,[r4,#0x20];mov r1,sp;{n(f['portrait_focus'])}cmp r0,#0;bne done;
        mov r0,sp;{n(f['portrait_locate'])}cmp r0,#0;beq done;cmp r0,#3;beq done;
        ldm sp,{{r0-r3}};movs r6,#0;str r6,[r4];
        cmp r5,#2;bne other;
        strh r1,[r4,#0x18];rsb r6,r0,#480;sub r7,r6,r2;strh r7,[r4,#0x1a];
        add r7,r1,r3;strh r7,[r4,#0x1c];strh r6,[r4,#0x1e];movs r6,#90;b angle;
        other:rsb r6,r1,#720;sub r7,r6,r3;strh r7,[r4,#0x18];strh r0,[r4,#0x1a];
        strh r6,[r4,#0x1c];add r7,r0,r2;strh r7,[r4,#0x1e];movw r6,#270;
        angle:strh r6,[r4,#0x40];
        done:add sp,#20;pop {{r4-r7,pc}};'''
    code['portrait_image3'] = f'''push {{r4-r6,lr}};sub sp,#0x60;mov r6,r0;ldr r4,[r6];cmp r4,#0;beq done;
        ldr r0,[r4,#0x18];asr r0,r0,#16;ldr r1,[r4,#0x1c];asr r1,r1,#16;
        ldr r2,[r4,#0x20];asr r2,r2,#16;sub r2,r2,r0;ldr r3,[r4,#0x24];asr r3,r3,#16;sub r3,r3,r1;
        cmp r2,#0;ble done;cmp r3,#0;ble done;
        stm sp,{{r0-r3}};mov r0,sp;{n(f['portrait_locate'])}cmp r0,#0;beq done;cmp r0,#3;beq done;
        movs r0,#0;mov r1,sp;movs r2,#23;
        wipe:str r0,[r1],#4;subs r2,#1;bne wipe;
        ldm r4,{{r0-r3}};stm sp,{{r0-r3}};ldr r0,[r4,#16];str r0,[sp,#16];ldr r0,[r4,#20];str r0,[sp,#20];
        mvn r0,#0;str r0,[sp,#0x20];
        ldr r0,[r4,#0x18];asr r0,r0,#16;strh r0,[sp,#0x18];ldr r0,[r4,#0x1c];asr r0,r0,#16;strh r0,[sp,#0x1a];
        ldr r0,[r4,#0x20];asr r0,r0,#16;strh r0,[sp,#0x1c];ldr r0,[r4,#0x24];asr r0,r0,#16;strh r0,[sp,#0x1e];
        ldr r0,[r4,#0x2c];str r0,[sp,#0x24];ldr r0,[r4,#0x28];str r0,[sp,#0x2c];
        ldrb r0,[r4,#0x30];strb r0,[sp,#0x44];ldrb r0,[r4,#0x31];strb r0,[sp,#0x45];
        ldr r0,[r4,#0x34];str r0,[sp,#0x48];ldr r0,[r4,#0x38];str r0,[sp,#0x4c];ldr r0,[r4,#0x3c];str r0,[sp,#0x50];
        mov r0,sp;{n(IMAGE)}movs r0,#0;str r0,[r6];
        done:add sp,#0x60;pop {{r4-r6,pc}};'''
    code['portrait_text'] = f'''push {{r4-r11,lr}};sub sp,#20;mov r4,r0;mov r5,r1;
        ldr r0,[r4,#4];lsls r0,r0,#1;bne done;ldr r0,[r4,#12];lsls r0,r0,#1;bne done;
        ldr r6,[r4];ldr r7,[r4,#16];
        mov r0,r6;{n(f['portrait_f2fix'])}asr r8,r0,#8;
        mov r0,r7;{n(f['portrait_f2fix'])}asr r9,r0,#8;cmp r9,#0;ble done;
        ldr r0,[r4,#24];{n(f['portrait_f2fix'])}mov r10,r0;
        ldr r0,[r4,#28];{n(f['portrait_f2fix'])}mov r11,r0;
        asr r0,r10,#8;asr r1,r11,#8;rsb r1,r1,#480;sub r1,r1,r9;mov r2,r8;mov r3,r9;
        stm sp,{{r0-r3}};mov r0,sp;{n(f['portrait_locate'])}cmp r0,#0;beq done;cmp r0,#3;beq done;str r0,[sp,#16];
        cmp r0,#4;bne sized;movw r8,#{MINI_NUM};
        mov r0,r6;{n(f['portrait_f2fix'])}mul r0,r0,r8;asr r0,r0,#{MINI_SHIFT};{n(f['portrait_fix2f'])}mov r6,r0;
        mov r0,r7;{n(f['portrait_f2fix'])}mul r0,r0,r8;asr r0,r0,#{MINI_SHIFT};{n(f['portrait_fix2f'])}mov r7,r0;
        sized:ldm sp,{{r0-r3}};and r12,r10,#255;add r8,r12,r0,lsl #8;add r1,r1,r3;lsl r9,r1,#8;
        cmp r5,#2;beq upright;
        eor r6,r6,#0x80000000;movw r0,#{720 << 8 & 0xFFFF};movt r0,#{720 << 8 >> 16};sub r9,r0,r9;
        movw r0,#{480 << 8 & 0xFFFF};movt r0,#{480 << 8 >> 16};sub r8,r0,r8;b store;
        upright:eor r7,r7,#0x80000000;
        store:mov r0,r9;{n(f['portrait_fix2f'])}mov r10,r0;mov r0,r8;{n(f['portrait_fix2f'])}mov r11,r0;
        movs r0,#0;str r0,[r4];str r6,[r4,#4];str r0,[r4,#8];str r7,[r4,#12];str r0,[r4,#16];str r0,[r4,#20];
        str r10,[r4,#24];str r11,[r4,#28];mov r0,#0x3f800000;str r0,[r4,#32];
        done:add sp,#20;pop {{r4-r11,pc}};'''
    f2 = n(f['portrait_f2fix'])
    code['portrait_log'] = f'''push {{r4-r8,lr}};sub sp,#16;mov r4,r0;mov r5,r1;mov r6,r2;
        add r7,r4,#{LOG};ldr r0,[r7,#8];cmp r0,#0;bne done;
        ldr r0,[r7];{c('r1', LOG_MAGIC)}cmp r0,r1;beq ready;str r1,[r7];movw r0,#{LOG_CAPACITY};str r0,[r7,#12];
        ready:cmp r5,#{k['rect']};beq rect;cmp r5,#{k['clear']};beq rect;cmp r5,#{k['frame']};beq frame;
        cmp r5,#{k['image3']};beq image3;cmp r5,#{k['text']};beq text;
        ldr r8,[r6];ldrsh r0,[r8,#0x18];ldrsh r1,[r8,#0x1a];ldrsh r2,[r8,#0x1c];sub r2,r2,r0;
        ldrsh r3,[r8,#0x1e];sub r3,r3,r1;b store;
        rect:ldr r8,[r6];ldm r8,{{r0-r3}};b flip;
        frame:ldm r6,{{r0-r3}};
        flip:rsb r1,r1,#480;sub r1,r1,r3;b store;
        image3:ldr r8,[r6];ldr r0,[r8,#0x18];asr r0,r0,#16;ldr r1,[r8,#0x1c];asr r1,r1,#16;
        ldr r2,[r8,#0x20];asr r2,r2,#16;sub r2,r2,r0;ldr r3,[r8,#0x24];asr r3,r3,#16;sub r3,r3,r1;b store;
        text:ldr r8,[r6];ldr r0,[r8,#24];{f2}asr r0,r0,#8;str r0,[sp];
        ldr r0,[r8,#28];{f2}asr r0,r0,#8;rsb r0,r0,#480;str r0,[sp,#4];
        ldr r0,[r8];{f2}asr r0,r0,#8;str r0,[sp,#8];ldr r0,[r8,#16];{f2}asr r0,r0,#8;str r0,[sp,#12];
        ldm sp,{{r0-r3}};
        store:ldr r12,[r7,#4];and lr,r12,#{LOG_CAPACITY - 1};add r12,r12,#1;str r12,[r7,#4];
        add lr,r7,lr,lsl #4;add lr,lr,#16;
        strb r5,[lr];{c('r12', TARGET)}ldrb r12,[r12];strb r12,[lr,#1];
        {c('r12', VIEW_KIND)}ldrb r12,[r12];strb r12,[lr,#2];{c('r12', UI_SERVICE_PHASE)}ldrb r12,[r12];strb r12,[lr,#3];
        strh r0,[lr,#4];strh r1,[lr,#6];strh r2,[lr,#8];strh r3,[lr,#10];ldr r8,[r6,#20];str r8,[lr,#12];
        done:add sp,#16;pop {{r4-r8,pc}};'''

    def bit(source, slot):
        return (f"{c('r1', source)}ldrb r0,[r1];cmp r0,#31;it hi;movhi r0,#31;movs r2,#1;lsl r2,r2,r0;"
                f"ldr r3,[r6,#{slot}];orr r3,r3,r2;str r3,[r6,#{slot}];")

    record = bit(VIEW_KIND, R_KINDS) + bit(TARGET, R_TARGETS) + bit(UI_SERVICE_PHASE, R_PHASES)
    if hst is None:
        hmask = hist_off = hist_draw = ''
    else:
        code.update(hist_sources(f, hst, hist_pages, hist_fn=hist_fn))
        hmask = f"mov r0,r6;{n(f['portrait_hmask'])}"
        hist_off = f"{c('r1', hst + H_ON)}str r0,[r6,r1];"
        hist_draw = f"mov r0,r6;mov r1,r7;ldr r2,[r5];{n(f['portrait_hist'])}"
    code['portrait_hook'] = f'''push {{r4-r8,lr}};mov r4,r0;mov r5,r1;
        {n(f['get'])}cmp r0,#0;beq out;{c('r1', state_offset)}add r6,r0,r1;
        {hmask}ldr r0,[r6];cmp r0,#1;bne out;
        ldr r0,[r6,#{R_BYPASS}];cmp r0,#0;bne out;
        {n(ORIENTATION)}mov r7,r0;movs r8,#0;
        cmp r7,#1;beq record;cmp r7,#2;bne gate;
        record:{record}
        {c('r1', OVERLAY_BUSY[0])}ldr r0,[r1];movs r2,#0;cmp r0,#0;it ne;movne r2,#1;
        {c('r1', OVERLAY_BUSY[1])}ldr r0,[r1];cmp r0,#0;it ne;orrne r2,r2,#2;
        {c('r1', VIEW_KIND)}ldrb r0,[r1];cmp r0,#0;it ne;lslne r2,r2,#2;
        ldr r3,[r6,#{R_BUSY}];orr r3,r3,r2;str r3,[r6,#{R_BUSY}];
        mov r0,r6;mov r1,r4;mov r2,r5;{n(f['portrait_log'])}
        cmp r4,#{k['image2']};bne gate;ldr r0,[r5];ldrh r1,[r0,#0x14];movw r2,#700;cmp r1,r2;blo gate;
        {c('r1', TARGET)}ldrb r0,[r1];cmp r0,#31;it hi;movhi r0,#31;movs r2,#1;lsl r2,r2,r0;
        ldr r3,[r6,#{R_COPIES}];orr r3,r3,r2;str r3,[r6,#{R_COPIES}];
        gate:{c('r1', UI_SERVICE_PHASE)}ldrb r0,[r1];cmp r0,#1;beq phase;cmp r0,#2;bne context;
        phase:{c('r1', VIEW_KIND)}ldrb r0,[r1];cmp r0,#0;beq view_ok;cmp r0,#{MENU_VIEW};beq view_ok;
        sub r0,r0,#{SLIDER_VIEWS[0]};cmp r0,#{len(SLIDER_VIEWS) - 1};bhi context;
        view_ok:{c('r1', PHOTO_BACKEND)}ldr r0,[r1];cmp r0,#1;bne context;
        {c('r1', OVERLAY_BUSY[0])}ldr r0,[r1];cmp r0,#0;bne context;
        {c('r1', OVERLAY_BUSY[1])}ldr r0,[r1];cmp r0,#0;bne context;movs r8,#1;
        context:movs r0,#0;cmp r8,#0;beq mode;cmp r7,#1;beq portrait;cmp r7,#2;bne mode;
        portrait:mov r0,r7;{c('r1', VIEW_KIND)}ldrb r1,[r1];cmp r1,#{MENU_VIEW};beq menu_bits;
        sub r1,r1,#{SLIDER_VIEWS[0]};cmp r1,#{len(SLIDER_VIEWS) - 1};it ls;orrls r0,r0,#{SLIDER_MODE};b mode;
        menu_bits:{c('r1', NAV_TABLE)}ldrb r1,[r1];cmp r1,#0;ite eq;orreq r0,r0,#{MENU_MODE};orrne r0,r0,#{MINI_MODE};
        mode:ldr r2,[r6,#{R_MODE}];cmp r0,r2;beq same;str r0,[r6,#{R_MODE}];
        movs r2,#1;str r2,[r6,#{R_PENDING}];str r2,[r6,#{R_REPAINT}];
        same:and r7,r0,#3;cmp r8,#0;bne live;movs r2,#0;str r2,[r6,#{R_PENDING}];b out;
        live:{c('r1', TARGET)}ldrb r0,[r1];cmp r0,#{OSD_TARGET};bne out;
        cmp r4,#{k['clear']};bne draw;ldr r0,[r6,#{R_PENDING}];cmp r0,#0;beq draw;
        movs r0,#0;str r0,[r6,#{R_PENDING}];{hist_off}ldr r1,[r5];str r0,[r1];str r0,[r1,#4];
        movw r0,#720;str r0,[r1,#8];movw r0,#480;str r0,[r1,#12];b out;
        draw:cmp r7,#0;beq out;
        cmp r4,#{k['rect']};bne not_rect;ldr r0,[r5,#20];{c('r1', CLEAR_INNER_RECT_RETURN)}cmp r0,r1;beq out;
        ldr r0,[r5];mov r1,r7;mov r2,r4;{n(f['portrait_rect'])}b out;
        not_rect:cmp r4,#{k['clear']};bne not_clear;ldr r0,[r5];mov r1,r7;mov r2,r4;{n(f['portrait_rect'])}{hist_draw}b out;
        not_clear:cmp r4,#{k['frame']};bne not_frame;mov r0,r5;mov r1,r7;mov r2,r4;{n(f['portrait_rect'])}b out;
        not_frame:cmp r4,#{k['image3']};bne not_image3;mov r0,r5;mov r1,r7;{n(f['portrait_image3'])}b out;
        not_image3:cmp r4,#{k['text']};bne image;ldr r0,[r5];mov r1,r7;{n(f['portrait_text'])}b out;
        image:ldr r0,[r5];mov r1,r7;mov r2,r4;{n(f['portrait_image'])}
        out:pop {{r4-r8,pc}};'''
    return code


def touch_source(f, state_offset, offset, magic, capacity, live, menu, slider):
    if capacity & (capacity - 1):
        raise ValueError('Touch ring capacity must be a power of two')
    return f'''push {{r3-r11,lr}};mov r4,r0;
        {n(f['get'])}cmp r0,#0;beq out;{c('r1', state_offset)}add r5,r0,r1;ldr r0,[r5];cmp r0,#1;bne out;
        {c('r1', offset)}add r6,r5,r1;
        ldr r11,[r5,#{R_MODE}];ands r10,r11,#3;bne upright;movs r0,#0;str r0,[r6,#8];b out;
        upright:sub sp,#8;ldrb r8,[r4,#8];ldrb r9,[r4,#9];
        ldrh r0,[r4,#0x12];strh r0,[sp];ldrh r1,[r4,#0x14];strh r1,[sp,#2];
        cmp r10,#2;bne grip1;rsb r2,r1,#480;mov r3,r0;b point;
        grip1:mov r2,r1;rsb r3,r0,#720;
        point:cmp r9,#9;beq reset;cmp r9,#1;bne follow;cmp r8,#1;bne follow;
        tst r11,#{MINI_MODE};beq tables;movs r7,#{T_MINI};cmp r3,#{MINI_Y};it lt;movlt r7,#{T_CANCEL};b decided;
        tables:tst r11,#{MENU_MODE};bne menu;tst r11,#{SLIDER_MODE};bne slider;{c('r12', live)}movs r7,#{T_NONE};b scan;
        slider:{c('r12', slider)}movs r7,#{T_NONE};b scan;
        menu:{c('r12', menu)}movs r7,#{T_CANCEL};
        scan:ldrsh lr,[r12];movw r0,#{TOUCH_END};cmp lr,r0;beq decided;
        cmp lr,#{T_MAPPED};bne landscape;
        ldrsh r0,[r12,#2];cmp r2,r0;blt next;ldrsh r0,[r12,#6];cmp r2,r0;bge next;
        ldrsh r0,[r12,#4];cmp r3,r0;blt next;ldrsh r0,[r12,#8];cmp r3,r0;bge next;
        ldrsh r0,[r12,#10];strh r0,[r6,#12];ldrsh r0,[r12,#12];strh r0,[r6,#14];movs r7,#{T_MAPPED};b decided;
        landscape:ldrh r1,[sp];ldrh lr,[sp,#2];
        ldrsh r0,[r12,#2];cmp r1,r0;blt next;ldrsh r0,[r12,#6];cmp r1,r0;bge next;
        ldrsh r0,[r12,#4];cmp lr,r0;blt next;ldrsh r0,[r12,#8];cmp lr,r0;bge next;
        movs r7,#{T_CANCEL};b decided;
        next:adds r12,#16;b scan;
        decided:str r7,[r6,#8];
        follow:ldr r7,[r6,#8];
        cmp r7,#{T_CANCEL};bne not_cancel;movs r0,#0;strb r0,[r4,#8];movs r0,#9;strb r0,[r4,#9];b finish;
        not_cancel:cmp r7,#{T_MAPPED};bne not_mapped;ldrsh r0,[r6,#12];add r0,r2,r0;ldrsh r1,[r6,#14];add r1,r3,r1;b store;
        not_mapped:cmp r7,#{T_MINI};bne finish;
        add r0,r2,r2,lsl #1;asr r0,r0,#1;sub r1,r3,#{MINI_Y};add r1,r1,r1,lsl #1;asr r1,r1,#1;
        store:cmp r0,#0;it lt;movlt r0,#0;movw r12,#719;cmp r0,r12;it gt;movgt r0,r12;
        cmp r1,#0;it lt;movlt r1,#0;movw r12,#479;cmp r1,r12;it gt;movgt r1,r12;
        strh r0,[r4,#0x12];strh r1,[r4,#0x14];
        finish:cmp r8,#0;beq reset;cmp r9,#3;bne record;
        reset:movs r0,#0;str r0,[r6,#8];
        record:{c('r0', magic)}str r0,[r6];ldr r0,[r6,#4];and r1,r0,#{capacity - 1};adds r0,#1;str r0,[r6,#4];
        add r1,r6,r1,lsl #4;adds r1,#16;
        ldrh r0,[sp];strh r0,[r1];ldrh r0,[sp,#2];strh r0,[r1,#2];
        ldrh r0,[r4,#0x12];strh r0,[r1,#4];ldrh r0,[r4,#0x14];strh r0,[r1,#6];
        strb r9,[r1,#8];strb r8,[r1,#9];{c('r0', VIEW_KIND)}ldrb r0,[r0];strb r0,[r1,#10];
        ldr r0,[r6,#8];strb r0,[r1,#11];str r11,[r1,#12];
        add sp,#8;
        out:pop {{r3-r11,pc}};'''


def call_hook(f, kind):
    return f'''push {{r0-r3,r12,lr}};mrs r0,apsr;push {{r0,r1}};movs r0,#{kind};add r1,sp,#8;
        {n(f['portrait_hook'])}pop {{r0,r1}};msr apsr_nzcvq,r0;pop {{r0-r3,r12,lr}};'''


def stub(f, kind, replay, resume, skip=False):
    tail = 'cbnz r0,stock;bx lr;stock:' if skip else ''
    return f'''{call_hook(f, kind)}{tail}{replay}ldr.w pc,={resume | 1};'''


def add(plan):
    control = plan.features['portrait_ui_control']
    if (control['log_offset'], control['log_capacity']) != (LOG, LOG_CAPACITY):
        raise ValueError('Draw log layout differs between the page and the hooks')
    if control['request_capacity'] != REQ_CAPACITY:
        raise ValueError('Request trace layout differs between the page and the hooks')
    f = {'get': int(plan.features['menu_framework']['functions']['get'], 16) & ~1}
    im = plan.image
    banner = getattr(plan, 'banner_hooks', None)
    if im.read(ORIENTATION, 8) != bytes.fromhex('ec48c16804200129'):
        raise ValueError('Unexpected native orientation getter')
    if im.read(TEXT_CALL, len(TEXT_EXPECTED)) != TEXT_EXPECTED:
        raise ValueError('Unexpected text matrix call')
    if im.words(TARGET_LITERAL, 1)[0] != TARGET or im.read(TARGET_READER, 8) != bytes.fromhex('274900204a680978'):
        raise ValueError('Unexpected render target reader')
    if im.words(VIEW_KIND_LITERAL, 1)[0] != VIEW_KIND:
        raise ValueError('Unexpected UI state byte')
    if (control['touch_capacity'], TCH_CAPACITY) != (TCH_CAPACITY, TCH_CAPACITY):
        raise ValueError('Touch ring layout differs between the page and the hooks')
    if (im.read(TOUCH, len(TOUCH_EXPECTED)) != TOUCH_EXPECTED
            or im.read(TOUCH_CALL - 6, len(TOUCH_CALL_EXPECTED)) != TOUCH_CALL_EXPECTED
            or im.read(TOUCH_EVENT_COPY, 10) != bytes.fromhex('10b50c46014685483c22')):
        raise ValueError('Unexpected shooting touch entry')
    for name, size in SIZES.items():
        f[name] = plan.alloc(bytes(size))
    for name, kind in (('raw_rect', 'rect'), ('raw_clear', 'clear')):
        _, site, expected, replay = next(h for h in HOOKS if h[0] == kind)
        f[name], _ = plan.assemble(f"{replay}ldr.w pc,={(site + len(bytes.fromhex(expected))) | 1};", 32)
    if (control['histogram_size'] < H_PREV + 64 or im.words(HIST_DESC_TABLE + 31 * 4, 1)[0] != HIST_MASKS - 4
            or im.words(HIST_SNAPSHOT_LITERAL, 1)[0] != HIST_SNAPSHOT):
        raise ValueError('Unexpected histogram widget or state layout')

    def rules(table):
        return b''.join(struct.pack('<8h', *rule, 0) for rule in table) + struct.pack('<8h', 0x7FFF, *[0] * 7)

    layout = plan.alloc(rules(LAYOUT))
    slider_layout = plan.alloc(rules(SLIDER_LAYOUT + LAYOUT))
    live_rows, menu_rows, slider_rows = touch_tables()

    def rows(table):
        return b''.join(struct.pack('<8h', *row, 0) for row in table) + struct.pack('<8h', TOUCH_END, *[0] * 7)

    touch = dict(offset=control['touch_offset'], magic=TCH_MAGIC, capacity=TCH_CAPACITY,
                 live=plan.alloc(rows(live_rows)), menu=plan.alloc(rows(menu_rows)), slider=plan.alloc(rows(slider_rows)))
    hist_fn = getattr(plan, 'cdisp_hist_on', None)
    hist_pages = HIST_DUAL_PAGES if 'liveview_dual' in plan.features else (HIST_PAGE,)
    for name, source in sources(f, control['state_offset'], control['runtime_offset'], layout, touch, slider_layout,
                                control['histogram_offset'], hist_pages, hist_fn=hist_fn).items():
        plan.put(f[name], assemble(source, f[name], SIZES[name]))
    hooks = []
    for name, site, expected, replay in HOOKS:
        expected = bytes.fromhex(expected)
        if replay is None:
            literal = im.words(((site + 6) & ~3) + 0x2A8, 1)[0]
            replay = f"push.w {{r4-r11,lr}};{c('r1', literal)}mov r4,r0;ldr r0,[r0,#4];"
        entry, _ = plan.assemble(stub(f, KINDS[name], replay, site + len(expected), skip=name == 'image3'), STUB_SIZE)
        plan.edit(site, jump(site, entry, len(expected)), f'Portrait UI: {name} entry', expected)
        hooks.append(dict(name=name, site=hex(site), entry=hex(entry | 1), window=len(expected)))
    entry, _ = plan.assemble(f'''{call_hook(f, KINDS['text'])}{n(LOAD_MATRIX)}movs r1,#2;movw r0,#0x1122;
        ldr.w pc,={(TEXT_CALL + len(TEXT_EXPECTED)) | 1};''', STUB_SIZE)
    plan.edit(TEXT_CALL, jump(TEXT_CALL, entry, len(TEXT_EXPECTED)), 'Portrait UI: text matrix', TEXT_EXPECTED)
    hooks.append(dict(name='text', site=hex(TEXT_CALL), entry=hex(entry | 1), window=len(TEXT_EXPECTED)))
    if im.read(REDRAW, len(REDRAW_EXPECTED)) != REDRAW_EXPECTED or im.words(REDRAW_LITERAL, 1)[0] != REDRAW_R5:
        raise ValueError('Unexpected redraw request prologue')
    requests = control['state_offset'] + control['request_offset']
    entry, _ = plan.assemble(f'''push {{r0-r3,r12,lr}};mrs r0,apsr;push {{r0,r1}};
        {n(f['get'])}cmp r0,#0;beq skip;{c('r1', control['state_offset'])}ldr r1,[r0,r1];cmp r1,#1;bne skip;
        {c('r1', requests)}add r12,r0,r1;{c('r3', REQ_MAGIC)}str r3,[r12];
        ldr r0,[sp,#28];{c('r1', PERIODIC_CALLER)}cmp r0,r1;bne keep;
        ldr r3,[r12,#8];adds r3,#1;str r3,[r12,#8];b skip;
        keep:
        ldr r3,[r12,#4];and r1,r3,#{REQ_CAPACITY - 1};adds r3,#1;str r3,[r12,#4];
        add r12,r12,r1,lsl #4;add r12,r12,#16;
        ldr r0,[sp,#28];str r0,[r12];ldr r0,[sp,#8];str r0,[r12,#4];
        ldr r0,[sp,#12];str r0,[r12,#8];ldr r0,[sp,#16];str r0,[r12,#12];
        skip:pop {{r0,r1}};msr apsr_nzcvq,r0;pop {{r0-r3,r12,lr}};
        push {{r4-r6,lr}};{c('r5', REDRAW_R5)}mov r6,r1;mov r4,r2;
        ldr.w pc,={(REDRAW + len(REDRAW_EXPECTED)) | 1};''', 192)
    plan.edit(REDRAW, jump(REDRAW, entry, len(REDRAW_EXPECTED)), 'Portrait UI: record redraw requests', REDRAW_EXPECTED)
    hooks.append(dict(name='request_trace', site=hex(REDRAW), entry=hex(entry | 1), window=len(REDRAW_EXPECTED)))
    if im.read(MARK_ALL, 4) != MARK_ALL_EXPECTED or im.read(REDRAW_NOW, len(REDRAW_NOW_EXPECTED)) != REDRAW_NOW_EXPECTED:
        raise ValueError('Unexpected widget refresh entries')
    if im.read(FULL_PAGE_REDRAW, len(FULL_PAGE_REDRAW_EXPECTED)) != FULL_PAGE_REDRAW_EXPECTED:
        raise ValueError('Unexpected full-page redraw entry')
    if sum(1 for a in LIVE_CONTAINER_LITERALS if im.words(a, 1)[0] == LIVE_CONTAINER) != len(LIVE_CONTAINER_LITERALS):
        raise ValueError('Live-view container literals moved')
    if control['event_capacity'] != EVT_CAPACITY:
        raise ValueError('Event trace layout differs between the page and the hooks')
    for number, (name, site, expected, replay) in enumerate(EVENT_HOOKS):
        expected = bytes.fromhex(expected)
        replay = replay.replace('CALL_UPD_HELPER', n(UPD_HELPER))
        if name == 'action':
            act = f'''
            ldr r1,[r2,#{R_MODE}];tst r1,#{MINI_MODE};bne mini_keys;tst r1,#{SLIDER_MODE};beq no_turn;
            {c('r0', VIEW_KIND)}ldrb r0,[r0];sub r0,r0,#{SLIDER_VIEWS[0]};cmp r0,#{len(SLIDER_VIEWS) - 1};bhi no_turn;b turn_keys;
            mini_keys:{c('r0', VIEW_KIND)}ldrb r0,[r0];cmp r0,#{MENU_VIEW};bne no_turn;
            {c('r0', NAV_TABLE)}ldrb r0,[r0];cmp r0,#0;beq no_turn;
            turn_keys:ldr r0,[sp,#8];subs r3,r0,#2;cmp r3,#3;bhi no_turn;
            and r1,r1,#3;movw r0,#{CODE_TURN[1]};cmp r1,#2;bne turn;movw r0,#{CODE_TURN[2]};
            turn:lsl r3,r3,#2;lsr r0,r0,r3;and r0,r0,#15;str r0,[sp,#8];
            no_turn:
            ldr r0,[sp,#8];cmp r0,#{ACTION_HALF};bne not_half;movs r1,#1;str r1,[r12,#8];b skip;
            not_half:cmp r0,#{ACTION_RELEASE};bne skip;str r0,[r12,#8];'''
            inject = ''
        elif name == 'update' and REPAINT_BY_FULL_REDRAW:
            act = f'''
            ldr r1,[r2,#{R_REPAINT}];cmp r1,#0;beq skip;
            ldr r1,[r12,#8];cmp r1,#0;bne skip;
            {c('r1', DRAW_BUSY)}ldr r1,[r1];cmp r1,#0;bne skip;
            {c('r1', UI_SERVICE_PHASE)}ldrb r1,[r1];cmp r1,#1;beq phase_ok;cmp r1,#2;bne skip;
            phase_ok:{c('r1', VIEW_KIND)}ldrb r1,[r1];cmp r1,#0;bne skip;
            {c('r1', PHOTO_BACKEND)}ldr r1,[r1];cmp r1,#1;bne skip;
            {c('r1', OVERLAY_BUSY[0])}ldr r1,[r1];cmp r1,#0;bne skip;
            {c('r1', OVERLAY_BUSY[1])}ldr r1,[r1];cmp r1,#0;bne skip;
            push {{r2,r12}};{n(UPD_HELPER)}pop {{r2,r12}};cmp r0,#0;beq skip;
            movs r1,#0;str r1,[r2,#{R_REPAINT}];
            ldr r1,[r12,#12];adds r1,#1;str r1,[r12,#12];
            movs r1,#1;str r1,[sp,#4];'''
            inject = f'''cmp r1,#0;beq plain;
            movs r0,#0;{n(FULL_PAGE_REDRAW)}
            plain:'''
        else:
            act = inject = ''
        entry, _ = plan.assemble(f'''push {{r0-r3,r12,lr}};mrs r0,apsr;movs r1,#0;push {{r0,r1}};
            {n(f['get'])}cmp r0,#0;beq skip;{c('r1', control['state_offset'])}add r2,r0,r1;ldr r1,[r2];cmp r1,#1;bne skip;
            {c('r1', control['event_offset'])}add r12,r2,r1;{c('r3', EVT_MAGIC)}str r3,[r12];
            ldr r3,[r12,#4];and r1,r3,#{EVT_CAPACITY - 1};adds r3,#1;str r3,[r12,#4];
            add r3,r12,r1,lsl #4;add r3,r3,#16;
            {c('r0', POSE_BYTE)}ldrb r0,[r0];lsl r0,r0,#8;orr r0,r0,#{number};str r0,[r3];
            ldr r0,[sp,#28];str r0,[r3,#4];ldr r0,[sp,#8];str r0,[r3,#8];ldr r0,[sp,#12];str r0,[r3,#12];
            {act}
            skip:pop {{r0,r1}};msr apsr_nzcvq,r0;{inject}pop {{r0-r3,r12,lr}};
            {replay}ldr.w pc,={(site + len(expected)) | 1};''', 768)
        plan.edit(site, jump(site, entry, len(expected)), f'Portrait UI: record UI event {name}', expected)
        hooks.append(dict(name=f'event_{name}', site=hex(site), entry=hex(entry | 1), window=len(expected)))
    if control['traversal_capacity'] != TRV_CAPACITY:
        raise ValueError('Traversal trace layout differs between the page and the hooks')
    if im.read(TRAVERSE, len(TRAVERSE_EXPECTED)) != TRAVERSE_EXPECTED:
        raise ValueError('Unexpected redraw traversal prologue')
    entry, _ = plan.assemble(f'''push {{r0-r3,r12,lr}};mrs r0,apsr;push {{r0,r1}};
        {n(f['get'])}cmp r0,#0;beq skip;{c('r1', control['state_offset'])}add r2,r0,r1;ldr r1,[r2];cmp r1,#1;bne skip;
        {c('r1', control['traversal_offset'])}add r12,r2,r1;{c('r3', TRV_MAGIC)}str r3,[r12];
        ldr r3,[r12,#4];and r1,r3,#{TRV_CAPACITY - 1};adds r3,#1;str r3,[r12,#4];
        add r3,r12,r1,lsl #4;add r3,r3,#16;
        ldr r0,[sp,#8];str r0,[r3];ldr r0,[sp,#12];str r0,[r3,#4];ldr r0,[sp,#28];str r0,[r3,#8];
        {c('r0', VIEW_KIND)}ldrb r1,[r0];{c('r0', POSE_BYTE)}ldrb r0,[r0];orr r1,r1,r0,lsl #8;str r1,[r3,#12];
        skip:pop {{r0,r1}};msr apsr_nzcvq,r0;pop {{r0-r3,r12,lr}};
        push.w {{r3-r9,lr}};adds r0,#0x9c;mov r9,r1;movs r7,#0;
        ldr.w pc,={(TRAVERSE + len(TRAVERSE_EXPECTED)) | 1};''', 256)
    plan.edit(TRAVERSE, jump(TRAVERSE, entry, len(TRAVERSE_EXPECTED)), 'Portrait UI: record redraw traversals', TRAVERSE_EXPECTED)
    hooks.append(dict(name='traversal_trace', site=hex(TRAVERSE), entry=hex(entry | 1), window=len(TRAVERSE_EXPECTED)))
    if MARK_RECORDED:
        if im.read(DRAW_SITE, len(DRAW_EXPECTED)) != DRAW_EXPECTED or control['widget_capacity'] != WID_CAPACITY:
            raise ValueError('Unexpected traversal draw call')
        banner_record = f"mov r0,r4;mov r1,r8;{n(banner['record'])}" if banner else ''
        entry, _ = plan.assemble(f'''push {{r0-r3,r12,lr}};mrs r0,apsr;push {{r0,r1}};{banner_record}
            ldr r0,[r4,#0x4c];cmp r0,#0;beq skip;{c('r0', LIVE_CONTAINER + 0x9C)}cmp r8,r0;bne skip;
            {n(f['get'])}cmp r0,#0;beq skip;{c('r1', control['state_offset'])}ldr r2,[r0,r1];cmp r2,#1;bne skip;
            {c('r1', control['state_offset'] + control['widget_offset'])}add r0,r0,r1;ldr r2,[r0];
            add r1,r0,#16;movs r3,#0;
            seek:cmp r3,r2;beq add;ldr r12,[r1,r3,lsl #3];cmp r12,r4;beq found;adds r3,#1;b seek;
            found:add r1,r1,r3,lsl #3;b stamp;
            add:cmp r2,#{WID_CAPACITY};bhs skip;add r1,r1,r2,lsl #3;str r4,[r1];adds r2,#1;str r2,[r0];
            stamp:ldr r3,[r0,#4];adds r3,#1;str r3,[r0,#4];str r3,[r1,#4];
            skip:pop {{r0,r1}};msr apsr_nzcvq,r0;pop {{r0-r3,r12,lr}};
            ldr r2,[r4,#0x4c];cbz r2,none;mov r1,r9;mov r0,r4;ldr.w pc,={DRAW_CALL | 1};
            none:ldr.w pc,={DRAW_SKIP | 1};''', 256)
        plan.edit(DRAW_SITE, jump(DRAW_SITE, entry, len(DRAW_EXPECTED)), 'Portrait UI: remember drawn live-view widgets', DRAW_EXPECTED)
        hooks.append(dict(name='draw_record', site=hex(DRAW_SITE), entry=hex(entry | 1), window=len(DRAW_EXPECTED)))
    if (im.read(NAV_MOVE, len(NAV_MOVE_EXPECTED)) != NAV_MOVE_EXPECTED
            or im.words(((NAV_MOVE + 4) & ~3) + 0x3B0, 1)[0] != NAV_TABLE
            or im.read(CURSOR_GET, len(CURSOR_GET_EXPECTED)) != CURSOR_GET_EXPECTED
            or im.read(CURSOR_SET, len(CURSOR_SET_EXPECTED)) != CURSOR_SET_EXPECTED):
        raise ValueError('Unexpected i-menu cursor functions')
    state = control['state_offset']
    flip = plan.features.get('imenu_page2', {}).get('functions', {}).get('imenu_flip')
    boundary = (
        f'add r6,r2,r3,lsl #2;mov r0,r6;{n(int(flip, 16) & ~1)}'
        'cmp r0,#0;mov r0,r6;beq set_cursor;str r0,[r7,#4];b handled;'
        if flip else 'b place;'
    )
    entry, _ = plan.assemble(f'''push {{r1-r7,lr}};mov r4,r0;cmp r4,#3;bhi stock;
        {n(f['get'])}cmp r0,#0;beq stock;{c('r1', state)}add r5,r0,r1;ldr r0,[r5];cmp r0,#1;bne stock;
        ldr r6,[r5,#{R_MODE}];tst r6,#{MENU_MODE};beq stock;and r6,r6,#3;
        {c('r0', VIEW_KIND)}ldrb r0,[r0];cmp r0,#{MENU_VIEW};bne stock;
        {c('r0', NAV_TABLE)}ldrb r0,[r0];cmp r0,#0;bne stock;
        {c('r7', NAV_BLOCK)}ldr r0,[r7];cmp r0,#12;bne stock;
        {n(CURSOR_GET)}cmp r0,#11;bhi stock;
        movw r1,#{NAV_TURN[1]};cmp r6,#2;bne turned;movw r1,#{NAV_TURN[2]};
        turned:lsl r2,r4,#2;lsr r1,r1,r2;and r1,r1,#15;
        and r2,r0,#3;lsr r3,r0,#2;
        cmp r1,#0;bne not_up;cmp r3,#0;beq top;subs r3,#1;b place;
        top:movs r3,#2;b boundary;
        not_up:cmp r1,#1;bne not_down;cmp r3,#2;beq bottom;adds r3,#1;b place;
        bottom:movs r3,#0;b boundary;
        not_down:cmp r1,#2;bne left;adds r2,#1;and r2,r2,#3;b place;
        left:adds r2,#3;and r2,r2,#3;b place;
        boundary:{boundary}
        place:add r0,r2,r3,lsl #2;
        set_cursor:str r0,[r7,#4];{n(CURSOR_SET)}
        handled:movs r0,#0;pop {{r1-r7,pc}};
        stock:mov r0,r4;pop {{r1-r7,lr}};
        {c('r1', NAV_TABLE)}ldrb r2,[r1];adds r1,r1,#4;add.w r1,r1,r2,lsl #3;
        ldr.w pc,={NAV_MOVE_RESUME | 1};''', 352)
    plan.edit(NAV_MOVE, jump(NAV_MOVE, entry, len(NAV_MOVE_EXPECTED)), 'Portrait UI: i-menu keys follow the screen', NAV_MOVE_EXPECTED)
    hooks.append(dict(name='menu_keys', site=hex(NAV_MOVE), entry=hex(entry | 1), window=len(NAV_MOVE_EXPECTED)))
    entry, _ = plan.assemble(f'''push {{r0-r3,r12,lr}};mrs r0,apsr;push {{r0,r1}};ldr r0,[sp,#8];{n(f['portrait_touch'])}
        pop {{r0,r1}};msr apsr_nzcvq,r0;pop {{r0-r3,r12,lr}};
        push.w {{r4-r9,lr}};sub sp,#0x4c;mov r6,r0;ldr.w pc,={(TOUCH + len(TOUCH_EXPECTED)) | 1};''', STUB_SIZE)
    plan.edit(TOUCH, jump(TOUCH, entry, len(TOUCH_EXPECTED)), 'Portrait UI: touch follows the portrait layout', TOUCH_EXPECTED)
    hooks.append(dict(name='touch', site=hex(TOUCH), entry=hex(entry | 1), window=len(TOUCH_EXPECTED)))
    plan.features['portrait_ui'] = dict(
        hooks=hooks, functions={k: hex(v | 1) for k, v in f.items()},
        orientation_getter=hex(ORIENTATION), render_target=hex(TARGET), osd_target=OSD_TARGET,
        context=dict(view_kind=hex(VIEW_KIND), view_kind_value=0, ui_service_phase=hex(UI_SERVICE_PHASE),
                     phases=[1, 2], photo_backend=hex(PHOTO_BACKEND), overlay_busy_zero=[hex(v) for v in OVERLAY_BUSY]),
        histogram=dict(bins=hex(HIST_BINS), masks=hex(HIST_MASKS), mask_count=HIST_MASK_COUNT, disp=hex(HIST_DISP),
                       pages=list(hist_pages), clock=hex(MS_CLOCK), box=[HIST_X, HIST_Y, HIST_W, HIST_H],
                       raw_rect=hex(f['raw_rect'] | 1), raw_clear=hex(f['raw_clear'] | 1)),
        touch=dict(site=hex(TOUCH), caller=hex(TOUCH_CALL), view_limit=hex(TOUCH_VIEW_LIMIT)),
        scope='Z fc rear LCD (PHOTO_BACKEND==1) photo live view, 4x3 i-menu, 2/3 setting pages, sliders, histogram and touch; EVF (PHOTO_BACKEND==4), menus, playback and movie stay landscape',
        default=0, inert_when_off=True, camera_verified=False,
    )
