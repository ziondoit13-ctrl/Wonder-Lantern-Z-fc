"""Second page of 12 cells for the Nikon Z fc C 1.81 photo i-menu (with f1 customization and native dial strips).

All ROM/RAM addresses, setting keys (0x1039..0x1044), dial action codes (0x44..0x47),
f1 pages (0x14D / 0x14E, 34 rows, terminator 0x31B), and dynamic carrier descriptors
have been verified by Capstone disassembly against Nikon Z fc C 1.81 (BASE = 0x10020000).
"""
from importlib.resources import files
import struct

from ...assembly import assemble, constant as c, invoke as n, jump
from ...platform import profile as camera_profile
from ..menu import images
from ..menu.slots import BLOCKS
from ..menu.text import TextResources
from ..sound.settings import CLOSE, FD_CLOSE, MEMSET, OPEN, READ, SET_PATH, SUCCESS
from .photo_lut import (
    ENTRY_NAME, ENTRY_NEXT, ENTRY_PICKER, ENTRY_PICKER_ON, ENTRY_PREVIEW,
    VG_BLEND, VG_BLEND_SRC, VG_GETI, VG_IMAGE, VG_RECT, VG_SETI,
)

_P = camera_profile.get()
MEMCPY_ARM = _P.natives['memcpy']

GET, SET = 0x1045D964, 0x1045D970
FIRST_KEY, SLOTS = 0x1039, 12           # Z fc CustomizeImenuStill_*: 0x1039..0x1044
CURSOR_KEY = 0x3D0A                     # remembered photo i-menu cell
# Photo i-menu (view kind 3)
IMENU = 0xC182CCE4                      # +1 sub-state (0 photo grid, 0x30 movie grid)
IMENU_LITERAL = 0x103EBF40
NAV_STATE = 0xC1831560                  # 0 while the grid navigates
NAV_BLOCK = 0xC201D390                  # +0 cell count
CURRENT = 0x1042335E                    # current cell
ITEM_INDEX_OF = 0x1042349E              # (cell) -> item index
GRID_SUBSTATE = 0x103F0B38              # 0 photo / 0x30 movie
REBUILD = 0x103EAC28                    # (sub-state) rebuild i-menu screen
UP = (0x103EBB80, bytes.fromhex('ef4810b500244078'))
DOWN = (0x103EBBA0, bytes.fromhex('10b537f0dcfbe649'))
BUILD = (0x104245B8, bytes.fromhex('a06850f8250039f0d1f9'))
# f1 grid (page 0x14D) and item list (page 0x14E, 34 rows)
F1_CELL = 0xC18324EC
F1_CELL_LITERAL = 0x103CFDFC
F1_MOVE = 0x103CA9B4
F1_ICONS = 0x103CAB76
ACTIVE_PAGE = 0x104584D2
LOOKUP = 0x103CA82E
F1_READS = {
    'imenu_f1_icons': (0x103CAB98, bytes.fromhex('a88892f0e3fefff746fe')),
    'imenu_f1_title': (0x103CA968, bytes.fromhex('808892f0fbfffff75eff')),
    'imenu_f1_mark': (0x103CAC00, bytes.fromhex('808892f0affefff712fe')),
}
PAGES, PAGE_COUNT, F1_PAGE = 0xC18365F8, 942, 0x14D
F1_UP = (0x103CFA0C, bytes.fromhex('0022fb48911ffaf7cfbf'))
F1_DOWN = (0x103CFA16, bytes.fromhex('0022f8480621faf7cabf'))
LIST_PAGE, LIST_ROWS = 0x14E, 34
EVENT_TERMINATOR = 0x31B
DEFAULTS_TABLE = 0x107508FC
LIST = (
    (0x103CFA34, 0x07), (0x103CFA60, 0x15), (0x103CFA8C, 0x16), (0x103CFB10, 0x0B),
    (0x103CFB68, 0x24), (0x103CFB94, 0x1F), (0x103CFBC0, 0x06), (0x103CFBEC, 0x00),
    (0x103CFC18, 0x19), (0x103CFC44, 0x13), (0x103CFC70, 0x1B), (0x103CFC9C, 0x0E),
    (0x103CFCC8, 0x0D), (0x103CFD20, 0x0F), (0x103CFD4C, 0x01), (0x103CFD78, 0x23),
    (0x103CFDA4, 0x03), (0x103CFDD0, 0x1D), (0x103CFE08, 0x11), (0x103CFE32, 0x28),
    (0x103CFE5C, 0x29), (0x103CFE86, 0x2A), (0x103CFEB0, 0x21), (0x103CFEDA, 0x20),
    (0x103CFF04, 0x08), (0x103CFF2E, 0x0C), (0x103CFF58, 0x09), (0x103CFF82, 0x1A),
    (0x103CFFAC, 0x22), (0x103CFFD6, 0x1E), (0x103D0000, 0x05), (0x103D002A, 0x04),
    (0x103D0054, 0x26), (0x103D36E2, 0x31),
)

EXTENSIONS = (
    dict(key='aspect', code=0x50, label='Photo aspect', slot=BLOCKS['imenu'][0], placeholder=0x0C),
    dict(key='grain', code=0x51, label='Film grain', translations=('胶片颗粒', '膠片顆粒'),
         slot=BLOCKS['imenu2'][0], placeholder=0x21),
    dict(key='plut', code=0x52, label='Photo LUT', slot=BLOCKS['imenu3'][0], placeholder=0x09),
    dict(key='stamp', code=0x53, label='Date stamp', slot=BLOCKS['imenu4'][0], placeholder=0x1A),
    dict(key='soft', code=0x54, label='Soft focus', slot=BLOCKS['soft_root'][0], placeholder=0x06),
    dict(key='skin', code=0x55, label='Skin softening', slot=BLOCKS['skin_root'][0], placeholder=0x13),
)
FIRST_EXTENSION = 0x50
NO_ROW = 0x248E
LIST_ROW_TEMPLATE = 33
TITLE_CONTROL = 0x819
FIND_CONTROL = 0x1044C1D4
WIDGET_SET = 0x1044C686
WIDGET_SET_KEEP = 0x1044C68A
LANGUAGE_KEY, SIMPLIFIED, TRADITIONAL = 0x1400, 26, 27
GRID_INIT, LIST_INIT = 0x103CAAF2, 0x103CABB4
OK = (0x103EBC1E, bytes.fromhex('2de9fe4337f09cfb0546'))

SUB_DESCRIPTORS = 0xC18733FC
DESCRIPTOR_WORDS = 8
SETTING_GET = (0x10217612, bytes.fromhex('10b50446fff7e5ff0028'))
SETTING_GET_CHECK = 0x102175E4
SETTING_SET = (0x102177A4, bytes.fromhex('2de9f0414ff00007'))
TITLE_TABLE, TITLE_ROWS = 0xC1845530, 38
CELL_IMAGES = 0x1141D6C8
STOCK_TITLE_KIND = 1
PHOTO_KEYS = 0x1074F9AC
GENERIC_HANDLER = 0x104254D1
SCATTER_RAM, SCATTER_BYTES = 0xC1800000, 0xF8E58

# 12 verified Z fc C 1.81 carriers (first 10 have GENERIC_HANDLER)
CARRIER_POOL = (
    # (code, index, kind, setting)
    (0x0C, 0x22, 0x34, 0x1024),  # Exposure delay mode (GEN)
    (0x1A, 0x24, 0x36, 0x102B),  # Apply settings to live view (GEN)
    (0x06, 0x0B, 0x16, 0x042B),  # Long exposure NR (GEN)
    (0x13, 0x0E, 0x1A, 0x042D),  # Active D-Lighting (GEN)
    (0x19, 0x0D, 0x19, 0x042C),  # High ISO NR (GEN)
    (0x0F, 0x14, 0x21, 0x0551),  # Flash mode (GEN)
    (0x21, 0x1D, 0x2E, 0x046C),  # Silent photography (GEN)
    (0x16, 0x02, 0x06, 0x0408),  # Image size (P1 fallback, GEN)
    (0x1B, 0x0F, 0x1B, 0x0518),  # Picture Control (P1 fallback, GEN)
    (0x00, 0x0C, 0x17, 0x0517),  # Quality / WB (P1 fallback, GEN)
    (0x09, 0x23, 0x35, 0x1101),  # Shutter type (non-GEN)
    (0x0E, 0x12, 0x1F, 0x054F),  # Flash compensation (non-GEN)
)
CARRIER_REC_BYTES = 40
EXT_REC_BYTES = 32
BORROWS = dict(
    stamp=dict(carrier=0x1A, kind=0x36, setting=0x102B, index=0x24, vkey=0xFE01,
               images=tuple(str(k) for k in range(6))),
    aspect=dict(carrier=0x0C, kind=0x34, setting=0x1024, index=0x22, vkey=0xFE02,
                images=tuple(str(k) for k in range(7))),
    grain=dict(carrier=0x21, kind=0x2E, setting=0x046C, index=0x1D, vkey=0xFE03,
               images=('0', '1', '2')),
    plut=dict(carrier=0x09, kind=0x35, setting=0x1101, index=0x23, vkey=0xFE04,
              images=tuple(str(k) for k in range(17))),
    soft=dict(carrier=0x06, kind=0x16, setting=0x042B, index=0x0B, vkey=0xFE05,
              images=('0', '1', '2', '3', '4', '5', '6')),
    skin=dict(carrier=0x13, kind=0x1A, setting=0x042D, index=0x0E, vkey=0xFE06,
              images=('0', '1', '2', '3')),
)

# Native State-2 horizontal dial-strip dispatcher (Z fc dial actions: 0x44..0x47!)
STRIP_DISPATCH = (0x103EC37A, bytes.fromhex('36f0f0ff37f08ef80446'))
STRIP_DISPATCH_DONE = 0x103EC3F0
STRIP_MOVE = (0x103EB630, bytes.fromhex('202c39d006dc092c36d0'))
STRIP_MOVE_DONE = 0x103EB776
STRIP_EXIT = (0x103EC43E, bytes.fromhex('70b500212c205af010f9'))
STRIP_EXIT_FN = 0x10446668
STRIP_ENTER = 0x103E9B1A
STRIP_OBJ = 0xC201A47C
STRIP_TOP = 0xC2019C50
STRIP_BIND = 0x10425EDC
STRIP_CUR_IDX = 0x10425F0C
STRIP_SET_TYPE = 0x103EC4DC
STRIP_SET_CBS = 0x103F0EE2
STRIP_CB2_STOCK = 0x103ECA63
STRIP_SET_ITEMS = 0x103EC53C
STRIP_SET_ITEMS_2ROW = 0x103EC558
STRIP_REFRESH = 0x10486FEE
STRIP_REFRESH_DIM = 0x10486A32
STRIP_ORIENT = 0x10487936
STRIP_DISP_SEL = 0x1048793C
STRIP_CONT_GET = 0x10487930
STRIP_TITLE_PREP = 0x103EB592
STRIP_TITLE_CREATE = 0x103EC636
STRIP_DISP_MODE = 0x10458A2A
STRIP_LCD_ACTIVE = 0x103EB360
STRIP_CONT_REPAINT = 0x1044C1DC
STRIP_REPAINT_CB = 0x1044BAC1
STRIP_CONSUME = 0x103EC5AC
STRIP_ITEMS = ('aspect', 'grain', 'plut', 'soft', 'skin', 'stamp')
DIAL_FIRST = 0x44                       # Z fc dial actions: 0x44/0x45 rear, 0x46/0x47 front
GRAIN_STYLES = 3
SOFT_MODES = 7
SKIN_LEVELS = 4
STAMP_FORMATS = 6
STAMP_STYLES = 8
STAMP_STYLE_MAX = STAMP_STYLES - 1
STAMP_STYLE_FIELD = 8                   # date_stamp_ui.COLOR_FIELD
from ...host.photo_lut import SLOTS as _PLUT_SLOTS
LUT_SLOTS = len(_PLUT_SLOTS)

LEFT = (0x103EBA30, bytes.fromhex('274810b500244078'))
RIGHT = (0x103EBB62, bytes.fromhex('f74810b540782a2806d0'))
RIGHT_SPECIAL = 0x103EBB7A
# AVAIL is 2-mod-4 on Z fc, so window is 12 bytes (including ldrh.w r4, [r0, r5, lsl #1]).
AVAIL = (0x104244F2, bytes.fromhex('f8b505464248703030f81540'))
PANEL = 0xC201D638
PANEL_CELLS = 0xC201D83C
UNAVAILABLE = 0x198
ASPECT_PROFILES = 7
DIALS = (
    (0x103EBD5E, bytes.fromhex('10b500243af034f828b1'), -1),
    (0x103EBD78, bytes.fromhex('10b500243af027f8'), 1),
    (0x103EBD92, bytes.fromhex('10b500243af01af828b1'), 1),
    (0x103EBDAC, bytes.fromhex('10b500243af00df8'), -1),
)
DIAL_ALLOWED = 0x10425DCE
# Z fc grid draw loop: ldr.w r0,[fp,#0x6c]; mov r7,fp; ldr.w r1,[fp,#4]
DRAW = (0x1043032E, bytes.fromhex('dbf86c005f46dbf80410'))

MAGIC = 0x324D4957   # WIM2
MAGIC1 = 0x314D4957  # WIM1
RECORD = 20
PAGE, CODES, TITLE_KIND, STAMP_LAST, LENT, OVERRIDES, BADGE = 0, 4, 16, 20, 24, 28, 40
LENT_CARRIER, STRIP_EXT, EXT_DESCS = 44, 52, 56
BADGE_BOX = 56 + 6 * 48
STRIP_DIRTY = BADGE_BOX + 8                   # 352: dirty bits (0=plut, 1=grain, 2=soft, 3=skin) flushed on exit
STRIP_TW = STRIP_DIRTY + 4                    # 356: widest LUT strip title width since strip opened
STRIP_CNT = STRIP_TW + 4                      # 360: active bottom-row count in LUT strip (1..17)
STRIP_VALS = STRIP_CNT + 4                    # 364: u8[17] slot numbers in LUT strip (padded to 20 bytes)
STRIP_BOT_IDS = STRIP_VALS + 20               # 384: u16[17] image IDs in LUT strip (padded to 36 bytes)
STATE_BYTES = STRIP_BOT_IDS + 36              # 420 bytes
STATE_SIZES = dict(imenu_state=64, imenu_save=320, imenu_save1=320, imenu_restore=640)
SIZES = dict(
    imenu_get=128, imenu_build=160, imenu_lookup=64, imenu_labels=512,
    imenu_choose_ext=128, imenu_ok=512, imenu_ok_stock=32, imenu_setting_get=640, imenu_setting_set=1024,
    imenu_lend=1024, imenu_draw=288, imenu_repoint=64, imenu_cell_step=64,
    imenu_dial0=96, imenu_dial1=96, imenu_dial2=96, imenu_dial3=96,
    imenu_f1_icons=64, imenu_f1_title=256, imenu_f1_mark=64,
    imenu_up_stock=32, imenu_down_stock=32, imenu_up=384, imenu_down=384, imenu_flip=192,
    imenu_f1_up=160, imenu_f1_down=160, imenu_choose=320,
    imenu_avail=128, imenu_avail_stock=48, imenu_left=320, imenu_right=320,
    imenu_left_stock=32, imenu_right_stock=48, imenu_badge=416,
    imenu_badge_erase=256, imenu_badge_clear=224, imenu_strip_title=320,
    imenu_plut_title=96, imenu_plut_text=416,
    imenu_strip_dispatch=1920, imenu_strip_move=192, imenu_strip_exit=288,
    imenu_strip_dial_step=512,
    imenu_strip_cb0=1024, imenu_strip_cb1=768, imenu_strip_cb3=256, imenu_strip_cb4=256,
)
BADGE_X, BADGE_Y, BADGE_W, BADGE_H = 644, 234, 64, 32
VIEW_KIND, TARGET, OSD_TARGET, MENU_VIEW = 0xC182CF20, 0xC180877C, 2, 3
UI_SERVICE_PHASE = 0xC18233E4
PLUT_TITLE_SLOT = BLOCKS['plut_name'][0]
VG_CLEAR = 0x1046E8B2
CLEAR_SITE = (0x103BC234, bytes.fromhex('6846b2f03cfba561'))
THUNK = 24
CODE_LIMIT = 96


def built_items(**present):
    return [item for item in EXTENSIONS if present.get(item['key'])]


def icon_file(key):
    return files('zfc_extensions.platform').joinpath(f'imenu_icon_{key}.png').read_bytes()


def badge_pixels(image, page):
    from .photo_lut_hud import CHAR_COUNT, FIRST_CHAR, GLYPH_BYTES, GLYPH_H, GLYPH_STEP, GLYPH_W, build_font_bitmap
    font = build_font_bitmap(image)
    background, foreground = (0xFF282828, 0xFFFFFFFF) if page == 1 else (0xFF00D2FF, 0xFF101010)
    edge = 0xFFD0D0D0
    pixels = [background] * (BADGE_W * BADGE_H)
    for x in range(BADGE_W):
        pixels[x] = pixels[(BADGE_H - 1) * BADGE_W + x] = edge
    for y in range(BADGE_H):
        pixels[y * BADGE_W] = pixels[y * BADGE_W + BADGE_W - 1] = edge
    text = f'{page}/2'
    left = (BADGE_W - (len(text) - 1) * GLYPH_STEP - GLYPH_W) // 2
    top = (BADGE_H - GLYPH_H) // 2
    for k, char in enumerate(text):
        index = ord(char) - FIRST_CHAR
        if not 0 <= index < CHAR_COUNT:
            continue
        glyph = font[index * GLYPH_BYTES:(index + 1) * GLYPH_BYTES]
        for y in range(GLYPH_H):
            bits = glyph[y * 2] | glyph[y * 2 + 1] << 8
            for x in range(GLYPH_W):
                if bits & 0x8000 >> x:
                    pixels[(top + y) * BADGE_W + left + k * GLYPH_STEP + x] = foreground
    return struct.pack(f'<{len(pixels)}I', *pixels)


def allowed_codes():
    return sorted({code for _, code in LIST})


def stock_defaults(im):
    return [im.words(DEFAULTS_TABLE + i * 12 + 8, 1)[0] for i in range(SLOTS)]


def page2_defaults(im):
    taken = set(stock_defaults(im)) | {b['carrier'] for b in BORROWS.values()}
    return [code for _, code in LIST if code not in taken][:SLOTS]


def check_stock(im):
    for site, stock in (UP, DOWN, OK, BUILD, DRAW, F1_UP, F1_DOWN, SETTING_GET, SETTING_SET, LEFT, RIGHT, AVAIL,
                        STRIP_DISPATCH, STRIP_MOVE, STRIP_EXIT, CLEAR_SITE,
                        *F1_READS.values(), *((site, stock) for site, stock, _ in DIALS)):
        if im.read(site, len(stock)) != stock:
            raise ValueError(f'Unexpected stock Z fc i-menu code at {site:#x}')
    if (im.words(IMENU_LITERAL, 1)[0] != IMENU
            or im.words(((AVAIL[0] + 8) & ~3) + 0x108, 1)[0] != PANEL_CELLS):
        raise ValueError('Unexpected Z fc i-menu key or availability literal')
    if im.words(F1_CELL_LITERAL, 1)[0] != F1_CELL:
        raise ValueError('Unexpected Z fc f1 grid literal')
    for i in range(SLOTS):
        if im.words(DEFAULTS_TABLE + i * 12 + 4, 1)[0] != FIRST_KEY + i:
            raise ValueError('Unexpected Z fc f1 cell keys')
    if max(allowed_codes()) > 63 or len(page2_defaults(im)) != SLOTS:
        raise ValueError('Unexpected Z fc i-menu item codes')
    for callback, code in LIST:
        body = im.read(callback, 48)
        if not any(body[k:k + 2] == bytes([code, 0x21]) for k in range(0, 46, 2)):
            raise ValueError(f'Unexpected Z fc f1 list callback {callback:#x}')


def control_ids(plan, count):
    im = plan.image
    used = set()
    for index in range(PAGE_COUNT):
        page = im.words(PAGES + index * 44, 11)
        if not any(page):
            continue
        meta = im.words(page[10], 7)
        for row in range(meta[5] & 65535):
            used.add(struct.unpack('<H', im.read(meta[3] + row * 28 + 24, 2))[0])
    framework = plan.features['menu_framework']
    for cat in framework.get('menu_categories', ()):
        used.add(cat['control_id'])
    for steps in framework.get('menu_paths', {}).values():
        for step in steps:
            used.add(step['control_id'])
    used.update(int(r['control_id'], 16) for r in plan.features.get('fn_zebra', {}).get('rows', ()))
    ids = [i for i in range(0x2DF0, 0x2D00, -1) if i not in used][:count]
    if len(ids) != count:
        raise ValueError('No free control IDs for the Z fc i-menu item rows')
    return ids


def bitmap(codes):
    value = 0
    for code in codes:
        value |= 1 << code
    if value >> CODE_LIMIT:
        raise ValueError('Item code beyond the bitmap')
    return struct.pack('<3I', value & 0xFFFFFFFF, (value >> 32) & 0xFFFFFFFF, value >> 64)


def prepare_state(plan, f, offset, items=()):
    im = plan.image
    check_stock(im)
    s = {name: plan.alloc(bytes(size)) for name, size in STATE_SIZES.items()}
    path = plan.alloc(b'A:\\WL-IMENU.CFG\0')
    defaults = plan.alloc(bytes(page2_defaults(im)))
    allowed = plan.alloc(bitmap(allowed_codes() + [item['code'] for item in items]))
    allowed1 = plan.alloc(bitmap([item['code'] for item in items]))
    init_file = f'''mov r0,sp;movs r1,#48;{n(MEMSET)}
        mvn r0,#0;str r0,[sp,#8];mov r0,sp;{c('r1', path)}{n(SET_PATH)}'''
    codes = {}
    codes['imenu_state'] = f'''push {{r4,lr}};{n(f['get'])}cmp r0,#0;beq done;
        {c('r1', offset)}add r0,r0,r1;done:pop {{r4,pc}};'''
    for name, magic, field in (('imenu_save', MAGIC, CODES), ('imenu_save1', MAGIC1, OVERRIDES)):
        codes[name] = f'''push {{r4,lr}};sub sp,#24;{n(s['imenu_state'])}mov r4,r0;cmp r4,#0;beq fail;
            ldr r0,[r4,#{field}];str r0,[sp];ldr r0,[r4,#{field + 4}];str r0,[sp,#4];
            ldr r0,[r4,#{field + 8}];str r0,[sp,#8];movs r0,#0;str r0,[sp,#12];
            {c('r0', magic)}mov r1,sp;{n(f['cfg_write'])}b done;
            fail:movs r0,#0;done:add sp,#24;pop {{r4,pc}};'''
    codes['imenu_restore'] = f'''push {{r4-r6,lr}};sub sp,#80;{n(s['imenu_state'])}mov r4,r0;cmp r4,#0;beq out;
        movs r0,#0;str r0,[r4,#{OVERRIDES}];str r0,[r4,#{OVERRIDES + 4}];str r0,[r4,#{OVERRIDES + 8}];
        movs r0,#0;str r0,[r4,#{PAGE}];{c('r1', defaults)}ldm r1,{{r0,r2,r3}};
        str r0,[r4,#{CODES}];str r2,[r4,#{CODES + 4}];str r3,[r4,#{CODES + 8}];
        {c('r0', MAGIC)}add r1,sp,#52;{n(f['cfg_read'])}cmp r0,#1;beq validate;
        {init_file}
        mov r0,sp;movs r1,#0;movs r2,#0;{n(OPEN)}{c('r1', SUCCESS)}cmp r0,r1;bne unopened;
        movs r0,#0;str r0,[sp,#40];mov r0,sp;add r1,sp,#48;movs r2,#{RECORD + 1};add r3,sp,#40;{n(READ)}mov r5,r0;
        mov r0,sp;{n(CLOSE)}{c('r1', SUCCESS)}cmp r0,r1;bne done;cmp r5,r1;bne done;
        ldr r0,[sp,#40];cmp r0,#{RECORD};bne done;
        ldr r0,[sp,#48];{c('r1', MAGIC)}cmp r0,r1;bne done;
        ldr r1,[sp,#52];eor r0,r0,r1;ldr r1,[sp,#56];eor r0,r0,r1;ldr r1,[sp,#60];eor r0,r0,r1;mvn r0,r0;
        ldr r1,[sp,#64];cmp r0,r1;bne done;
        validate:movs r5,#0;{c('r6', allowed)}
        check:add r0,sp,#52;ldrb r0,[r0,r5];cmp r0,#{CODE_LIMIT - 1};bhi done;
        lsrs r1,r0,#5;ldr r1,[r6,r1,lsl #2];and r0,r0,#31;lsrs r1,r1,r0;lsls r1,r1,#31;beq done;
        adds r5,#1;cmp r5,#{SLOTS};bne check;
        ldr r0,[sp,#52];str r0,[r4,#{CODES}];ldr r0,[sp,#56];str r0,[r4,#{CODES + 4}];ldr r0,[sp,#60];str r0,[r4,#{CODES + 8}];
        b done;
        unopened:ldr r0,[sp,#8];cmp r0,#0;blt done;{n(FD_CLOSE)}
        done:{c('r0', MAGIC1)}add r1,sp,#52;{n(f['cfg_read'])}cmp r0,#1;bne out;
        movs r5,#0;{c('r6', allowed1)}
        check1:add r0,sp,#52;ldrb r0,[r0,r5];cmp r0,#0;beq next1;cmp r0,#{CODE_LIMIT - 1};bhi out;
        lsrs r1,r0,#5;ldr r1,[r6,r1,lsl #2];and r0,r0,#31;lsrs r1,r1,r0;lsls r1,r1,#31;beq out;
        next1:adds r5,#1;cmp r5,#{SLOTS};bne check1;
        ldr r0,[sp,#52];str r0,[r4,#{OVERRIDES}];ldr r0,[sp,#56];str r0,[r4,#{OVERRIDES + 4}];ldr r0,[sp,#60];str r0,[r4,#{OVERRIDES + 8}];
        out:movs r0,#0;add sp,#80;pop {{r4-r6,pc}};'''
    for name, source in codes.items():
        plan.put(s[name], assemble(source, s[name], STATE_SIZES[name]))
    plan.features['imenu_page2_state'] = dict(
        state_offset=offset, settings_file='ZFC/WL.CFG', legacy_settings_file='WL-IMENU.CFG',
        record_bytes=RECORD, magic=hex(MAGIC), page1_magic=hex(MAGIC1),
        page2_defaults=[hex(x) for x in page2_defaults(im)], items=[item['key'] for item in items],
        functions={k: hex(v | 1) for k, v in s.items()},
    )
    return dict(key='imenu', offset=offset, allocation_size=offset + STATE_BYTES,
                restore=(s['imenu_restore'],), functions=s)


def add(plan):
    im = plan.image
    check_stock(im)
    state = {k: int(v, 16) & ~1 for k, v in plan.features['imenu_page2_state']['functions'].items()}
    ensure = int(plan.features['menu_framework']['functions']['ensure'], 16) & ~1
    f = {name: plan.alloc(bytes(size)) for name, size in SIZES.items()}
    fn = lambda name: n(f[name] if name in f else state[name])
    back = lambda address: f'ldr.w pc,={address | 1};'
    framework = plan.features['menu_framework']['functions']
    text, text_ascii, text_bind = (int(framework[k], 16) & ~1 for k in ('text', 'text_ascii', 'text_bind'))
    present = set(plan.features['imenu_page2_state']['items'])
    items = [item for item in EXTENSIONS if item['key'] in present]
    resources = TextResources(plan)
    records = [resources.alloc(item['label'], item.get('translations')) for item in items]
    first = images.register(plan, [(icon_file(item['key']), images.MASK) for item in items]) if items else 0
    item_images = [first + k for k in range(len(items))]
    ids = control_ids(plan, len(items))
    entries = plan.alloc(b''.join(struct.pack('<4I', item['code'], item['slot'], image, (NO_ROW << 16) | ident)
                                  for item, image, ident in zip(items, item_images, ids))
                         or struct.pack('<4I', 0xFFFFFFFF, 0, 0, 0))
    placeholders = plan.alloc(bytes(item['placeholder'] for item in EXTENSIONS))
    obj = im.words(PAGES + LIST_PAGE * 44, 11)
    list_header, list_source = obj[10], im.rom(obj[10])
    header = im.words(list_source, 7)
    if header[5] & 0xFFFF != LIST_ROWS:
        raise ValueError('Unexpected Z fc f1 item list rows')
    controls = im.read(header[3], LIST_ROWS * 28)
    for page, init in ((F1_PAGE, GRID_INIT), (LIST_PAGE, LIST_INIT)):
        if im.words(im.words(PAGES + page * 44 + 16, 1)[0], 1)[0] != init | 1:
            raise ValueError('Unexpected Z fc f1 page init record')
    rows_bytes = (LIST_ROWS + len(items)) * 28
    ascii_table, unicode_table = plan.alloc(bytes(rows_bytes)), plan.alloc(bytes(rows_bytes))

    providers = dict(
        stamp=plan.features.get('date_stamp_control'), aspect=plan.features.get('aspect_profiles'),
        grain=plan.features.get('film_grain_control'), plut=plan.features.get('photo_lut_control'),
        soft=plan.features.get('soft_focus_control'), skin=plan.features.get('skin_soften_control'),
    )
    scatter = im.read(SCATTER_RAM, SCATTER_BYTES)
    carriers = []
    for c_code, c_idx, c_kind, c_set in CARRIER_POOL:
        slot_addr = SUB_DESCRIPTORS + c_kind * 4
        stock_desc = im.words(slot_addr, 1)[0]
        dw = list(im.words(stock_desc, DESCRIPTOR_WORDS))
        if dw[:3] != [c_kind, c_set, c_set]:
            raise ValueError(f'Unexpected Z fc carrier {c_code:#x} sub-page descriptor')
        opts = im.words(dw[3], 4)
        if opts[2:] != (c_kind, c_set):
            raise ValueError(f'Unexpected Z fc carrier {c_code:#x} options')
        t_entry = next(TITLE_TABLE + k * 20 for k in range(TITLE_ROWS)
                       if im.words(TITLE_TABLE + k * 20, 1)[0] == c_idx)
        st = im.words(t_entry, 3)
        if st[1] != STOCK_TITLE_KIND:
            raise ValueError(f'Unexpected Z fc carrier {c_code:#x} title')
        tbl, cnt = next(im.words(CELL_IMAGES + k * 12 + 4, 2) for k in range(38)
                        if im.words(CELL_IMAGES + k * 12, 1)[0] == c_idx)
        sig, refs = im.read(tbl, cnt * 20), []
        for copy in range(SCATTER_RAM, SCATTER_RAM + SCATTER_BYTES - len(sig), 4):
            if scatter[copy - SCATTER_RAM:copy - SCATTER_RAM + len(sig)] != sig:
                continue
            for ref in range(SCATTER_RAM, SCATTER_RAM + SCATTER_BYTES - 8, 4):
                if struct.unpack_from('<2I', scatter, ref - SCATTER_RAM) == (copy, cnt):
                    refs.append((ref, copy, cnt))
        if not refs or tbl not in {copy for _, copy, _ in refs}:
            raise ValueError(f'Unexpected Z fc carrier {c_code:#x} image widgets')
        refs_addr = plan.alloc(b''.join(struct.pack('<3I', *r) for r in refs))
        carriers.append(dict(
            code=c_code, index=c_idx, kind=c_kind, slot_address=slot_addr,
            stock_descriptor=stock_desc, title_entry=t_entry, stock_title=st,
            refs=refs_addr, ref_count=len(refs),
            flags=1 if dw[5] == GENERIC_HANDLER else 0,
        ))
    carrier_tbl = plan.alloc(b''.join(
        struct.pack('<10I', cr['code'], cr['index'], cr['kind'], cr['slot_address'],
                    cr['stock_descriptor'], cr['title_entry'], cr['stock_title'][2],
                    cr['refs'], cr['ref_count'], cr['flags'])
        for cr in carriers))
    carrier_by_code = {cr['code']: cr for cr in carriers}

    borrows = []
    ext_recs = [struct.pack('<8I', 0, 0, 0, 0, 0, 0, 0, 0)] * len(EXTENSIONS)
    for item in (item for item in items if item['key'] in BORROWS and providers[item['key']]):
        ext_idx = item['code'] - FIRST_EXTENSION
        b = dict(BORROWS[item['key']], key=item['key'], code=item['code'], slot=item['slot'],
                 bit=1 << ext_idx, ext_idx=ext_idx)
        cr = carrier_by_code[b['carrier']]
        b.update(slot_address=cr['slot_address'], stock_descriptor=cr['stock_descriptor'],
                 title_entry=cr['title_entry'], stock_title=cr['stock_title'],
                 refs=cr['refs'], ref_count=cr['ref_count'])
        values = LUT_SLOTS if item['key'] == 'plut' else len(b['images'])
        b['option_table'] = plan.alloc(b''.join(struct.pack('<2I', k, k) for k in range(values)))
        names = [f"{item['key']}_{suffix}" for suffix in b['images']]
        b['images'] = images.register(plan, [(icon_file(name), images.MASK) for name in names])
        b['cell_images'] = plan.alloc(b''.join(struct.pack('<5I', k, 0, b['images'] + min(k, len(names) - 1), 0, 0)
                                               for k in range(values)))
        b['count'] = values
        b['strip_ids'] = plan.alloc(struct.pack(f'<{values}H', *(b['images'] + min(k, len(names) - 1) for k in range(values))))
        if item['key'] == 'grain':
            lv_first = images.register(plan, [(icon_file(f'grain_lv_{k}'), images.MASK) for k in range(6)])
            b['bot_ids'] = plan.alloc(struct.pack('<6H', *(lv_first + k for k in range(6))))
            b['top_ids'] = b['strip_ids']
        elif item['key'] == 'soft':
            st_first = images.register(plan, [(icon_file(f'soft_st_{k}'), images.MASK) for k in range(3)])
            lv_first = images.register(plan, [(icon_file(f'soft_lv_{k}'), images.MASK) for k in range(3)])
            b['top_ids'] = plan.alloc(struct.pack('<3H', *(st_first + k for k in range(3))))
            b['bot_ids'] = plan.alloc(struct.pack('<3H', *(lv_first + k for k in range(3))))
        elif item['key'] == 'plut':
            str_first = images.register(plan, [(icon_file(f'plut_str_{k}'), images.MASK) for k in range(4)])
            b['top_ids'] = plan.alloc(struct.pack('<4H', *(str_first + k for k in range(4))))
            b['bot_ids'] = b['strip_ids']
        elif item['key'] == 'stamp':
            st_first = images.register(plan, [(icon_file(f'stamp_st_{k}'), images.MASK) for k in range(STAMP_STYLES)])
            b['top_ids'] = plan.alloc(struct.pack(f'<{STAMP_STYLES}H', *(st_first + k for k in range(STAMP_STYLES))))
            b['bot_ids'] = b['strip_ids']
        handler = GENERIC_HANDLER if b.get('sub_page') else (f['imenu_strip_dial_step'] | 1)
        need_gen = 1 if b.get('sub_page') else 0
        title_slot = (PLUT_TITLE_SLOT if item['key'] == 'plut' and 'core_cell' in providers['plut']
                      else b['slot'])
        ext_recs[ext_idx] = struct.pack('<8I', b['code'], title_slot, b['vkey'], b['cell_images'],
                                        b['count'], b['option_table'], handler, need_gen)
        borrows.append(b)
    ext_tbl = plan.alloc(b''.join(ext_recs))
    by_key = {b['key']: b for b in borrows}
    plut_control = providers.get('plut') or {}
    plut_core_cell = int(plut_control['core_cell'], 16) if 'plut' in by_key and 'core_cell' in plut_control else 0

    restore_descriptor = (f"cmp r5,#0;bne lent;ldr r0,[r4,#8];{c('r1', PHOTO_KEYS)}cmp r0,r1;bne lent;{fn('imenu_lend')}lent:"
                          if borrows else '')
    codes = {}
    codes['imenu_get'] = f'''push {{r4-r6,lr}};mov r4,r0;movw r1,#{FIRST_KEY};subs r5,r4,r1;cmp r5,#{SLOTS - 1};bhi stock;
        {fn('imenu_state')}cmp r0,#0;beq stock;ldr r1,[r0,#{PAGE}];cmp r1,#1;bne page1;
        adds r0,#{CODES};ldrb r0,[r0,r5];pop {{r4-r6,pc}};
        page1:adds r0,#{OVERRIDES};ldrb r0,[r0,r5];cmp r0,#0;beq stock;pop {{r4-r6,pc}};
        stock:mov r0,r4;{n(GET)}pop {{r4-r6,pc}};'''
    codes['imenu_build'] = f'''{restore_descriptor}ldr r0,[r4,#8];ldr.w r0,[r0,r5,lsl #2];{fn('imenu_get')}
        subs r1,r0,#{FIRST_EXTENSION};cmp r1,#{len(EXTENSIONS) - 1};bhi go;
        push {{r1}};{fn('imenu_state')}pop {{r1}};cmp r0,#0;beq fb;
        adds r0,#{LENT_CARRIER};ldrb r2,[r0,r1];cmp r2,#0;beq fb;
        subs r2,#1;movs r3,#{CARRIER_REC_BYTES};mul r2,r2,r3;{c('r0', carrier_tbl)}ldr r0,[r0,r2];b go;
        fb:{c('r2', placeholders)}ldrb r0,[r2,r1];
        go:{back(BUILD[0] + 10)}'''
    codes['imenu_lookup'] = f'''push {{r4,lr}};mov r4,r0;{c('r1', entries)}movs r2,#{max(len(items), 1)};
        loop:ldr r3,[r1];cmp r3,r4;beq found;adds r1,#16;subs r2,#1;bne loop;
        mov r0,r4;pop {{r4,lr}};{back(LOOKUP)}
        found:mov r0,r1;pop {{r4,pc}};'''
    for name in ('imenu_f1_icons', 'imenu_f1_mark'):
        site = F1_READS[name][0]
        reg = 'r5' if name == 'imenu_f1_icons' else 'r0'
        codes[name] = f'''ldrh r0,[{reg},#4];{fn('imenu_get')}{fn('imenu_lookup')}{back(site + 10)}'''
    codes['imenu_f1_title'] = f'''push {{r0,r1}};{fn('imenu_labels')}pop {{r0,r1}};ldrh r0,[r0,#4];{fn('imenu_get')}{fn('imenu_lookup')}mov r6,r0;
        movw r0,#{TITLE_CONTROL};ldr r1,[r5,#12];{n(FIND_CONTROL)}cmp r0,#0;beq done;mov r4,r0;
        {c('r2', entries)}cmp r6,r2;blo stock;adds r2,#{16 * len(items)};cmp r6,r2;bhs stock;
        ldr r5,[r4,#12];cmp r5,#2;beq bind;cmp r5,#3;beq bind;
        {fn('imenu_state')}cmp r0,#0;beq bind;str r5,[r0,#{TITLE_KIND}];
        bind:mov r0,r4;ldr r1,[r6,#4];{n(text_bind)}b done;
        stock:ldr r2,[r4,#12];cmp r2,#2;beq reset;cmp r2,#3;bne plain;
        reset:{fn('imenu_state')}cmp r0,#0;beq plain;ldr r5,[r0,#{TITLE_KIND}];cmp r5,#0;beq plain;
        mov r0,r4;movs r1,#0;movs r2,#0;{n(WIDGET_SET)}mov r0,r4;ldr r1,[r6,#4];mov r2,r5;{n(WIDGET_SET)}b done;
        plain:mov r0,r4;ldr r1,[r6,#4];{n(WIDGET_SET_KEEP)}
        done:pop {{r4-r6,pc}};'''
    put_labels = ''.join(f"{c('r0', record)}movs r1,#{item['slot']};movs r2,#0;{n(text)}"
                         for item, record in zip(items, records))
    codes['imenu_labels'] = f'''push {{r4,lr}};{put_labels}
        {c('r0', LANGUAGE_KEY)}{n(GET)}cmp r0,#{SIMPLIFIED};beq uni;cmp r0,#{TRADITIONAL};beq uni;
        {c('r1', ascii_table)}b put;uni:{c('r1', unicode_table)}
        put:{c('r4', list_header)}str r1,[r4,#12];
        movs r1,#{LIST_ROWS + len(items)};strh r1,[r4,#20];pop {{r4,pc}};'''
    codes['imenu_choose_ext'] = f'''push {{r4,lr}};mov r4,r1;
        {fn('imenu_state')}cmp r0,#0;beq ret;
        {c('r2', F1_CELL)}ldrsh.w r2,[r2];cmp r2,#{SLOTS - 1};it hi;movhi r2,#0;
        ldr r1,[r0,#{PAGE}];cmp r1,#1;bne page1;
        adds r0,#{CODES};strb r4,[r0,r2];dmb ish;{fn('imenu_save')}b ret;
        page1:adds r0,#{OVERRIDES};strb r4,[r0,r2];dmb ish;{fn('imenu_save1')}
        ret:movs r0,#1;pop {{r4,pc}};'''
    codes['imenu_up_stock'] = f'''{c('r0', IMENU)}push {{r4,lr}};movs r4,#0;ldrb r0,[r0,#1];{back(UP[0] + 8)}'''
    codes['imenu_down_stock'] = f'''push {{r4,lr}};{n(CURRENT)}{c('r1', IMENU)}{back(DOWN[0] + 8)}'''
    # Both grid layouts use the same photo-page state and rebuild operation.
    codes['imenu_flip'] = f'''push {{r4,lr}};mov r4,r0;cmp r4,#{SLOTS - 1};bhi out;
        {c('r0', IMENU)}ldrb r0,[r0,#1];cbnz r0,out;
        {c('r0', NAV_STATE)}ldrb r0,[r0];cbnz r0,out;
        {c('r0', NAV_BLOCK)}ldr r0,[r0];cmp r0,#{SLOTS};bne out;
        {n(ensure)}{fn('imenu_state')}cbz r0,out;
        ldr r1,[r0,#{PAGE}];eor r1,r1,#1;str r1,[r0,#{PAGE}];dmb ish;
        {c('r0', CURSOR_KEY)}mov r1,r4;{n(SET)}
        {fn('imenu_labels')}{n(GRID_SUBSTATE)}{n(REBUILD)}movs r0,#1;pop {{r4,pc}};
        out:movs r0,#0;pop {{r4,pc}};'''
    for name, edge, step in (('imenu_up', 'bhs', 'adds r0,r5,#6'), ('imenu_down', 'blo', 'subs r0,r5,#6')):
        codes[name] = f'''push {{r4-r7,lr}};sub sp,#4;
            {c('r0', IMENU)}ldrb r0,[r0,#1];cmp r0,#0;bne plain;
            {n(CURRENT)}mov r5,r0;{fn(name + '_stock')}mov r6,r0;
            {c('r0', IMENU)}ldrb r0,[r0,#1];cmp r0,#0;bne out;
            {c('r0', NAV_STATE)}ldrb r0,[r0];cmp r0,#0;bne out;
            {c('r0', NAV_BLOCK)}ldr r0,[r0];cmp r0,#{SLOTS};bne out;
            cmp r5,#{SLOTS - 1};bhi out;cmp r5,#6;{edge} out;
            {n(CURRENT)}cmp r0,r5;bne out;
            {step};{fn('imenu_flip')}cbz r0,out;movs r6,#0;
            out:mov r0,r6;add sp,#4;pop {{r4-r7,pc}};
            plain:add sp,#4;pop {{r4-r7,lr}};{back(f[name + '_stock'])}'''
    for name, edge, flip, stay in (('imenu_f1_up', 'bhs', 'movs r1,#6', 'mvn r1,#5'),
                                   ('imenu_f1_down', 'blo', 'mvn r1,#5', 'movs r1,#6')):
        codes[name] = f'''push {{r4-r6,lr}};{c('r4', F1_CELL)}ldrsh.w r5,[r4];cmp r5,#{SLOTS - 1};bhi stock;cmp r5,#6;{edge} stock;
            {n(ensure)}{fn('imenu_state')}cmp r0,#0;beq stock;
            ldr r1,[r0,#{PAGE}];eor r1,r1,#1;str r1,[r0,#{PAGE}];dmb ish;
            {n(ACTIVE_PAGE)}{n(F1_ICONS)}
            mov r0,r4;{flip};movs r2,#0;pop {{r4-r6,lr}};{back(F1_MOVE)}
            stock:mov r0,r4;{stay};movs r2,#0;pop {{r4-r6,lr}};{back(F1_MOVE)}'''
    codes['imenu_choose'] = f'''push {{r4-r7,lr}};sub sp,#4;mov r4,r1;mov r5,r12;mov r7,r0;
        {fn('imenu_state')}cmp r0,#0;beq plain;ldr r1,[r0,#{PAGE}];cmp r1,#1;beq page2;
        {c('r2', F1_CELL)}ldrsh.w r2,[r2];cmp r2,#{SLOTS - 1};bhi plain;
        adds r0,#{OVERRIDES};ldrb r1,[r0,r2];cmp r1,#0;beq plain;movs r1,#0;strb r1,[r0,r2];dmb ish;{fn('imenu_save1')}
        b plain;
        page2:
        {c('r6', F1_CELL)}ldrsh.w r6,[r6];cmp r6,#{SLOTS - 1};it hi;movhi r6,#0;
        movw r0,#{FIRST_KEY};add r0,r6;{n(GET)}str r0,[sp];
        mov r0,r7;blx r5;mov r7,r0;
        movw r0,#{FIRST_KEY};add r0,r6;ldr r1,[sp];{n(SET)}
        {fn('imenu_state')}cmp r0,#0;beq ret;adds r0,#{CODES};strb r4,[r0,r6];dmb ish;{fn('imenu_save')}
        ret:mov r0,r7;add sp,#4;pop {{r4-r7,pc}};
        plain:mov r0,r7;mov r12,r5;add sp,#4;pop {{r4-r7,lr}};bx r12;'''
    plut_lend_text = ''
    if 'plut' in by_key and plut_core_cell:
        plut_get_fn = int(providers['plut']['functions']['plut_get'], 16) & ~1
        plut_lend_text = (f"ldr r0,[r7,#{LENT}];tst r0,#{by_key['plut']['bit']};beq lend_out;"
                          f"{n(plut_get_fn)}movs r1,#0;cmp r0,#0;beq pl_txt;ldr r1,[r0];"
                          f"pl_txt:mov r0,r1;{fn('imenu_plut_text')}")
    if borrows:
        n_car = len(carriers)
        codes['imenu_lend'] = f'''push {{r4-r11,lr}};sub sp,#12;{fn('imenu_state')}mov r7,r0;cmp r7,#0;beq lend_out;
            {fn('imenu_labels')}
            movs r4,#0;
            rst_lp:add r0,r7,#{LENT_CARRIER};ldrb r1,[r0,r4];cmp r1,#0;beq rst_nx;
            movs r2,#0;strb r2,[r0,r4];subs r1,#1;movs r2,#{CARRIER_REC_BYTES};mul r1,r1,r2;
            {c('r8', carrier_tbl)}add r8,r8,r1;
            ldr r0,[r8,#12];ldr r1,[r8,#16];str r1,[r0];
            ldr r0,[r8,#20];movs r1,#{STOCK_TITLE_KIND};ldr r2,[r8,#24];str r1,[r0,#4];str r2,[r0,#8];
            ldr r0,[r8,#28];ldr r1,[r8,#32];movs r2,#0;movs r3,#0;{fn('imenu_repoint')}
            rst_nx:adds r4,#1;cmp r4,#{len(EXTENSIONS)};blo rst_lp;
            movs r0,#0;str r0,[r7,#{LENT}];
            movs r5,#0;movs r6,#0;movs r4,#0;
            sc_lp:movw r0,#{FIRST_KEY};add r0,r4;{fn('imenu_get')}mov r2,r0;
            subs r1,r2,#{FIRST_EXTENSION};cmp r1,#{len(EXTENSIONS) - 1};bhi sc_st;
            lsls r0,r1,#5;{c('r3', ext_tbl)}ldr r0,[r3,r0];cmp r0,#0;beq sc_nx;
            movs r0,#1;lsls r0,r0,r1;orr r5,r5,r0;b sc_nx;
            sc_st:movs r1,#0;{c('r3', carrier_tbl)}
            sc_cl:ldr r0,[r3];cmp r0,r2;beq sc_hit;adds r3,#{CARRIER_REC_BYTES};adds r1,#1;cmp r1,#{n_car};blo sc_cl;b sc_nx;
            sc_hit:movs r0,#1;lsls r0,r0,r1;orr r6,r6,r0;
            sc_nx:adds r4,#1;cmp r4,#{SLOTS};blo sc_lp;
            cmp r5,#0;beq lend_done;
            {c('r0', LANGUAGE_KEY)}{n(GET)}movs r1,#2;cmp r0,#{SIMPLIFIED};it eq;moveq r1,#3;
            cmp r0,#{TRADITIONAL};it eq;moveq r1,#3;str r1,[sp,#8];
            movs r4,#0;
            as_lp:movs r0,#1;lsls r0,r0,r4;tst r5,r0;beq as_nx;
            lsls r1,r4,#5;{c('r9', ext_tbl)}add r9,r9,r1;
            movs r10,#0;
            as_ci:movs r0,#1;lsls r0,r0,r10;tst r6,r0;bne as_cin;
            movs r1,#{CARRIER_REC_BYTES};mul r1,r10,r1;{c('r8', carrier_tbl)}add r8,r8,r1;
            ldr r0,[r9,#28];cmp r0,#0;beq as_ok;ldr r1,[r8,#36];tst r1,#1;beq as_cin;
            as_ok:movs r0,#1;lsls r0,r0,r10;orr r6,r6,r0;
            ldr r0,[r7,#{LENT}];movs r1,#1;lsls r1,r1,r4;orr r0,r0,r1;str r0,[r7,#{LENT}];
            add r0,r7,#{LENT_CARRIER};add r1,r10,#1;strb r1,[r0,r4];
            movs r1,#48;mul r1,r4,r1;add r11,r7,#{EXT_DESCS};add r11,r11,r1;
            ldr r0,[r8,#16];movs r1,#0;
            as_cp:ldr r2,[r0,r1];str r2,[r11,r1];adds r1,#4;cmp r1,#32;blo as_cp;
            ldr r0,[r8,#8];str r0,[r11,#0];
            ldr r1,[r9,#8];str r1,[r11,#4];str r1,[r11,#8];
            add r2,r11,#32;str r2,[r11,#12];
            ldr r3,[r9,#20];str r3,[r2,#0];
            ldr r3,[r9,#16];str r3,[r2,#4];
            str r0,[r2,#8];str r1,[r2,#12];
            ldr r3,[r9,#24];str r3,[r11,#20];
            movs r3,#0;str r3,[r11,#28];
            ldr r0,[r8,#12];str r11,[r0];
            ldr r0,[r8,#20];ldr r1,[sp,#8];ldr r2,[r9,#4];str r1,[r0,#4];str r2,[r0,#8];
            ldr r0,[r8,#28];ldr r1,[r8,#32];ldr r2,[r9,#12];ldr r3,[r9,#16];{fn('imenu_repoint')}
            b as_nx;
            as_cin:add r10,r10,#1;cmp r10,#{n_car};blo as_ci;
            as_nx:adds r4,#1;cmp r4,#{len(EXTENSIONS)};blo as_lp;
            lend_done:dmb ish;{plut_lend_text}
            lend_out:add sp,#12;pop {{r4-r11,pc}};'''
    else:
        codes['imenu_lend'] = 'bx lr;'
    codes['imenu_repoint'] = '''push {r4-r6,lr};cmp r1,#0;beq done;
        loop:ldr r4,[r0];cmp r2,#0;bne mine;ldr r5,[r0,#4];ldr r6,[r0,#8];b put;
        mine:mov r5,r2;mov r6,r3;put:str r5,[r4];str r6,[r4,#4];adds r0,#12;subs r1,#1;bne loop;
        done:pop {r4-r6,pc};'''
    # Z fc DRAW loop: r4 = cell index (r2 was clobbered by the stock table loop), so query ITEM_INDEX_OF(r4).
    draw_tail = f"ldr.w r0,[fp,#0x6c];mov r7,fp;ldr.w r1,[fp,#4];{back(DRAW[0] + 10)}"
    if borrows:
        codes['imenu_draw'] = f'''cmp r5,#0;beq go;push {{r0-r4,r6-r7,lr}};
            mov r0,r4;{n(ITEM_INDEX_OF)}mov r6,r0;{fn('imenu_state')}
            cmp r0,#0;beq dr_done;mov r7,r0;movs r4,#0;
            dr_lp:add r0,r7,#{LENT_CARRIER};ldrb r1,[r0,r4];cmp r1,#0;beq dr_nx;
            subs r1,#1;movs r2,#{CARRIER_REC_BYTES};mul r1,r1,r2;{c('r0', carrier_tbl)}add r0,r0,r1;
            ldr r1,[r0,#4];cmp r1,r6;bne dr_nx;
            lsls r1,r4,#5;{c('r0', ext_tbl)}add r0,r0,r1;ldr r1,[r0,#12];str r1,[r5,#4];ldr r1,[r0,#16];str r1,[r5,#8];b dr_done;
            dr_nx:adds r4,#1;cmp r4,#{len(EXTENSIONS)};blo dr_lp;
            dr_done:pop {{r0-r4,r6-r7,lr}};
            go:{draw_tail}'''
    else:
        codes['imenu_draw'] = draw_tail

    stamp_b = by_key.get('stamp')
    stripped = [b for b in borrows if b['key'] in STRIP_ITEMS]
    fns = {key: {k: int(v, 16) & ~1 for k, v in providers[key]['functions'].items()} for key in by_key}
    strip_ok_case = (
        ''.join(f"cmp r4,#{b['code']};beq open_strip;" for b in stripped)
        + (f"b no_strip;open_strip:{n(ensure)}{c('r1', IMENU)}movs r0,#0;str r0,[r1,#0x3c];"
           f"movs r0,#2;{n(STRIP_ENTER)}movs r0,#0;pop {{r4-r6,pc}};no_strip:" if stripped else '')
    )
    codes['imenu_cell_step'] = 'movs r0,#0;bx lr;'
    for number, (site, stock, _delta) in enumerate(DIALS):
        replay = (f"push {{r4,lr}};movs r4,#0;{n(DIAL_ALLOWED)}" +
                  (f"cmp r0,#0;bne cont;{back(site + 0x16)}cont:" if len(stock) == 10 else ''))
        codes[f'imenu_dial{number}'] = f'''{replay}{back(site + len(stock))}'''
    codes['imenu_ok'] = f'''push {{r4-r6,lr}};
        {c('r0', IMENU)}ldrb r0,[r0,#1];cmp r0,#0;bne stock_ok;
        {n(CURRENT)}cmp r0,#{SLOTS - 1};bhi stock_ok;movw r1,#{FIRST_KEY};add r0,r1;{fn('imenu_get')}mov r4,r0;
        {strip_ok_case}
        stock_ok:pop {{r4-r6,lr}};{back(f['imenu_ok_stock'])}'''

    get_cases = set_cases = ''
    if stamp_b:
        stamp = fns['stamp']
        # Format (0 OFF, 1..5); writing selects it and saves, as the date stamp page does.
        get_cases += f'''movw r12,#{stamp_b['vkey']};cmp r0,r12;bne g_stamp;
            push {{r4,lr}};{n(stamp['stamp_get'])}cmp r0,#0;beq g_stamp_got;ldr r0,[r0];
            cmp r0,#{STAMP_FORMATS - 1};it hi;movhi r0,#0;
            g_stamp_got:pop {{r4,pc}};g_stamp:'''
        set_cases += f'''movw r12,#{stamp_b['vkey']};cmp r2,r12;bne s_stamp;
            push {{r4-r6,lr}};mov r6,r1;cmp r6,#{STAMP_FORMATS - 1};bhi s_stamp_done;{n(ensure)}{n(stamp['stamp_get'])}
            cmp r0,#0;beq s_stamp_done;str r6,[r0];dmb ish;{n(stamp['stamp_save'])}
            s_stamp_done:movs r0,#1;pop {{r4-r6,pc}};s_stamp:'''
    if 'aspect' in by_key:
        get_cases += f'''movw r12,#{by_key['aspect']['vkey']};cmp r0,r12;bne g_aspect;
            push {{r4,lr}};{n(fns['aspect']['aspect_get'])}cmp r0,#0;beq g_aspect_got;ldr r0,[r0];
            g_aspect_got:pop {{r4,pc}};g_aspect:'''
        set_cases += f'''movw r12,#{by_key['aspect']['vkey']};cmp r2,r12;bne s_aspect;
            push {{r4,lr}};mov r4,r1;{n(ensure)}mov r0,r4;{n(fns['aspect']['aspect_select'])}movs r0,#1;pop {{r4,pc}};s_aspect:'''
    if 'grain' in by_key:
        get_cases += f'''movw r12,#{by_key['grain']['vkey']};cmp r0,r12;bne g_grain;
            push {{r4,lr}};{n(fns['grain']['grain_get'])}cmp r0,#0;beq g_grain_got;ldr r0,[r0];
            g_grain_got:pop {{r4,pc}};g_grain:'''
        set_cases += f'''movw r12,#{by_key['grain']['vkey']};cmp r2,r12;bne s_grain;
            push {{r4-r6,lr}};mov r6,r1;cmp r6,#{GRAIN_STYLES - 1};bhi s_grain_done;{n(ensure)}{n(fns['grain']['grain_get'])}
            cmp r0,#0;beq s_grain_done;str r6,[r0];dmb ish;{n(fns['grain']['grain_save'])}
            s_grain_done:movs r0,#1;pop {{r4-r6,pc}};s_grain:'''
    if 'plut' in by_key:
        get_cases += f'''movw r12,#{by_key['plut']['vkey']};cmp r0,r12;bne g_plut;
            push {{r4,lr}};{n(fns['plut']['plut_get'])}cmp r0,#0;beq g_plut_got;ldr r0,[r0];
            g_plut_got:pop {{r4,pc}};g_plut:'''
        set_cases += f'''movw r12,#{by_key['plut']['vkey']};cmp r2,r12;bne s_plut;
            push {{r4,lr}};mov r4,r1;{n(ensure)}mov r0,r4;{n(fns['plut']['plut_select'])}mov r0,r4;{fn('imenu_plut_title')}movs r0,#1;pop {{r4,pc}};s_plut:'''
    if 'soft' in by_key:
        get_cases += f'''movw r12,#{by_key['soft']['vkey']};cmp r0,r12;bne g_soft;
            push {{r4,lr}};{n(fns['soft']['soft_get'])}cmp r0,#0;beq g_soft_got;
            ldr r1,[r0];ldr r2,[r0,#8];cmp r2,#2;it hi;movhi r2,#1;
            movs r0,#0;cmp r1,#1;it eq;addeq r0,r2,#1;cmp r1,#2;it eq;addeq r0,r2,#4;
            g_soft_got:pop {{r4,pc}};g_soft:'''
        set_cases += f'''movw r12,#{by_key['soft']['vkey']};cmp r2,r12;bne s_soft;
            push {{r4-r6,lr}};mov r6,r1;cmp r6,#{SOFT_MODES - 1};bhi s_soft_done;{n(ensure)}{n(fns['soft']['soft_get'])}
            cmp r0,#0;beq s_soft_done;
            cmp r6,#0;beq s_sf_off;cmp r6,#3;bhi s_sf_blk;
            movs r1,#1;subs r2,r6,#1;b s_sf_st;
            s_sf_blk:movs r1,#2;subs r2,r6,#4;b s_sf_st;
            s_sf_off:movs r1,#0;ldr r2,[r0,#8];
            s_sf_st:str r1,[r0];str r2,[r0,#8];dmb ish;{n(fns['soft']['soft_save'])}
            s_soft_done:movs r0,#1;pop {{r4-r6,pc}};s_soft:'''
    if 'skin' in by_key:
        get_cases += f'''movw r12,#{by_key['skin']['vkey']};cmp r0,r12;bne g_skin;
            push {{r4,lr}};{n(fns['skin']['skin_get'])}cmp r0,#0;beq g_skin_got;ldr r0,[r0];
            g_skin_got:pop {{r4,pc}};g_skin:'''
        set_cases += f'''movw r12,#{by_key['skin']['vkey']};cmp r2,r12;bne s_skin;
            push {{r4-r6,lr}};mov r6,r1;cmp r6,#{SKIN_LEVELS - 1};bhi s_skin_done;{n(ensure)}{n(fns['skin']['skin_get'])}
            cmp r0,#0;beq s_skin_done;str r6,[r0];dmb ish;{n(fns['skin']['skin_save'])}
            s_skin_done:movs r0,#1;pop {{r4-r6,pc}};s_skin:'''
    codes['imenu_setting_get'] = f'''{get_cases}push {{r4,lr}};mov r4,r0;{n(SETTING_GET_CHECK)}cmp r0,#0;{back(SETTING_GET[0] + 10)}'''
    codes['imenu_setting_set'] = f'''uxth r2,r0;{set_cases}push.w {{r4-r8,lr}};mov.w r7,#0;{back(SETTING_SET[0] + 8)}'''
    codes['imenu_ok_stock'] = f'''push.w {{r1-r9,lr}};{n(CURRENT)}mov r5,r0;{back(OK[0] + 10)}'''
    codes['imenu_avail_stock'] = f'''push {{r3-r7,lr}};mov r5,r0;{c('r0', PANEL_CELLS)}adds r0,#0x70;ldrh.w r4,[r0,r5,lsl #1];{back(AVAIL[0] + 12)}'''
    codes['imenu_avail'] = f'''push {{r4,lr}};mov r4,r0;{fn('imenu_avail_stock')}
        {c('r0', PANEL)}ldrb r0,[r0];cmp r0,#1;bhi done;cmp r4,#{SLOTS - 1};bhi done;
        movw r0,#{FIRST_KEY};add r0,r4;{fn('imenu_get')}cmp r0,#{FIRST_EXTENSION};blo done;
        {c('r1', PANEL)}add r1,r1,r4,lsl #3;movs r0,#0;str.w r0,[r1,#{UNAVAILABLE}];
        done:pop {{r4,pc}};'''

    overlay = getattr(plan, 'overlay_available', False)
    if overlay:
        from ..card.ready_banner import PIXEL_ALIGN, descriptor as vg_descriptor
        badge_descriptors = []
        for page in (1, 2):
            pixels = plan.alloc(badge_pixels(im, page), alignment=PIXEL_ALIGN)
            badge_descriptors.append(plan.alloc(vg_descriptor(pixels, BADGE_W, BADGE_H, BADGE_X, BADGE_Y)))
        portrait_ctrl = plan.features.get('portrait_ui_control')
        if portrait_ctrl:
            p_get = int(portrait_ctrl['functions']['portrait_get'], 16) & ~1
            bypass_on = f'{n(p_get)}mov r5,r0;cbz r0,byp_on;ldr r1,[r5,#12];str r1,[sp,#0x20];movs r1,#1;str r1,[r5,#12];byp_on:'
            bypass_off = f'cbz r5,byp_off;ldr r1,[sp,#0x20];str r1,[r5,#12];byp_off:'
        else:
            bypass_on = bypass_off = ''
        codes['imenu_badge_erase'] = f'''push {{r4-r6,lr}};sub sp,#0x28;mov r4,r0;
            ldrsh.w r0,[r4,#{BADGE_BOX}];ldrsh.w r1,[r4,#{BADGE_BOX + 2}];
            ldrsh.w r2,[r4,#{BADGE_BOX + 4}];ldrsh.w r3,[r4,#{BADGE_BOX + 6}];
            subs r2,r2,r0;ble er_zero;subs r1,r3,r1;ble er_zero;rsb r3,r3,#480;
            str r0,[sp];str r3,[sp,#4];str r2,[sp,#8];str r1,[sp,#12];
            movs r0,#0;str r0,[sp,#16];str r0,[sp,#20];str r0,[sp,#24];
            movw r0,#{VG_BLEND};{n(VG_GETI)}mov r6,r0;
            movw r0,#{VG_BLEND};movw r1,#{VG_BLEND_SRC};{n(VG_SETI)}
            {bypass_on}
            mov r0,sp;{n(VG_RECT)}
            {bypass_off}
            movw r0,#{VG_BLEND};mov r1,r6;{n(VG_SETI)}
            er_zero:movs r0,#0;str r0,[r4,#{BADGE}];
            add sp,#0x28;pop {{r4-r6,pc}};'''
        codes['imenu_badge'] = f'''push {{r4-r6,lr}};sub sp,#0x60;
            {c('r0', TARGET)}ldrb r0,[r0];cmp r0,#{OSD_TARGET};bne out;
            {c('r0', UI_SERVICE_PHASE)}ldrb r0,[r0];cmp r0,#1;beq bd_ph_ok;cmp r0,#2;bne out;
            bd_ph_ok:{fn('imenu_state')}mov r4,r0;cmp r0,#0;beq out;
            {c('r0', VIEW_KIND)}ldrb r0,[r0];cmp r0,#{MENU_VIEW};bne hide;
            {c('r0', IMENU)}ldrh r0,[r0];cmp r0,#0;bne hide;
            {c('r0', NAV_STATE)}ldrb r0,[r0];cmp r0,#0;bne hide;
            ldr r0,[r4,#{PAGE}];cmp r0,#1;beq two;{c('r1', badge_descriptors[0])}b draw;two:{c('r1', badge_descriptors[1])}
            draw:mov r0,sp;movs r2,#0x5c;{n(MEMCPY_ARM, thumb=False)}mov r0,sp;{n(VG_IMAGE)}
            ldr r0,[r4,#{BADGE}];cmp r0,#0;beq save_box;
            ldrd r0,r1,[sp,#0x18];ldrd r2,r3,[r4,#{BADGE_BOX}];
            cmp r0,r2;bne erase_old;cmp r1,r3;beq mark_on;
            erase_old:mov r0,r4;{fn('imenu_badge_erase')}
            save_box:ldrd r0,r1,[sp,#0x18];strd r0,r1,[r4,#{BADGE_BOX}];
            mark_on:movs r0,#1;str r0,[r4,#{BADGE}];b out;
            hide:ldr r0,[r4,#{BADGE}];cmp r0,#0;beq out;
            mov r0,r4;{fn('imenu_badge_erase')}
            out:add sp,#0x60;pop {{r4-r6,pc}};'''
        codes['imenu_badge_clear'] = f'''mov r0,sp;{n(VG_CLEAR)}
            push {{r0-r4,lr}};
            {c('r0', TARGET)}ldrb r0,[r0];cmp r0,#{OSD_TARGET};bne cl_out;
            {c('r0', UI_SERVICE_PHASE)}ldrb r0,[r0];cmp r0,#1;beq cl_ph_ok;cmp r0,#2;bne cl_out;
            cl_ph_ok:{fn('imenu_state')}mov r4,r0;cmp r0,#0;beq cl_out;
            ldr r0,[r4,#{BADGE}];cmp r0,#0;beq cl_out;
            {c('r0', VIEW_KIND)}ldrb r0,[r0];cmp r0,#{MENU_VIEW};bne cl_hide;
            {c('r0', IMENU)}ldrh r0,[r0];cmp r0,#0;bne cl_hide;
            {c('r0', NAV_STATE)}ldrb r0,[r0];cmp r0,#0;beq cl_out;
            cl_hide:mov r0,r4;{fn('imenu_badge_erase')}
            cl_out:pop {{r0-r4,lr}};
            str r5,[r4,#0x18];{back(CLEAR_SITE[0] + len(CLEAR_SITE[1]))}'''
        plan.overlay_draw_extras = list(getattr(plan, 'overlay_draw_extras', ())) + [f['imenu_badge']]

    codes['imenu_strip_title'] = f'''push {{r4-r10,lr}};mov r6,r0;
        {n(STRIP_DISP_MODE)}mov r9,r0;
        movs r0,#0;{n(STRIP_TITLE_PREP)}
        {c('r10', IMENU)}movs r7,#0;
        st_loop:lsls r0,r7,#1;{n(STRIP_DISP_SEL)}{n(STRIP_CONT_GET)}mov r8,r0;cmp r8,#0;beq st_next;
        ldr r0,[r10,#0x94];cmp r0,#1;beq st_port;
        cmp r7,#0;ite eq;ldreq r0,[r10,#0x14];ldrne r0,[r10,#0x18];b st_find;
        st_port:movw r0,#0x911;
        st_find:mov r1,r8;{n(FIND_CONTROL)}cmp r0,#0;beq st_next;mov r4,r0;
        movs r1,#0;movs r2,#0;{n(WIDGET_SET)}
        mov r0,r4;mov r1,r6;{n(text_bind)}
        movs r1,#1;str r1,[r4,#0x28];str r1,[r4,#0x44];
        cmp r7,#0;bne st_p1;
        cmp r9,#1;beq st_paint;{n(STRIP_LCD_ACTIVE)}cmp r0,#0;beq st_next;b st_paint;
        st_p1:cmp r9,#4;bne st_next;
        st_paint:mov r0,r8;{c('r1', STRIP_REPAINT_CB)}{n(STRIP_CONT_REPAINT)}
        st_next:adds r7,#1;cmp r7,#2;blo st_loop;
        cmp r9,#1;bne st_done;movs r0,#0;{n(STRIP_DISP_SEL)}
        st_done:pop {{r4-r10,pc}};'''
    if 'plut' in by_key:
        plut_fallback_slot = by_key['plut']['slot']
        if plut_core_cell:
            codes['imenu_plut_title'] = f'''push {{r4,lr}};mov r4,r0;{fn('imenu_plut_text')}
                cmp r0,#0;beq pt_fb;movw r0,#{PLUT_TITLE_SLOT};{fn('imenu_strip_title')}pop {{r4,pc}};
                pt_fb:movs r0,#{plut_fallback_slot};{fn('imenu_strip_title')}pop {{r4,pc}};'''
            codes['imenu_plut_text'] = f'''push {{r4-r8,lr}};sub sp,#64;mov r4,r0;
                cmp r4,#{LUT_SLOTS - 1};it hi;movhi r4,#0;
                {c('r5', plut_core_cell)}ldr r5,[r5];cmp r5,#0;beq pt_no;
                mov r0,sp;cmp r4,#0;bne pt_slot;
                {c('r1', int.from_bytes(b'LUT:', 'little'))}str r1,[r0,#0];
                {c('r1', int.from_bytes(b' OFF', 'little'))}str r1,[r0,#4];
                movs r1,#0;strb r1,[r0,#8];movs r6,#8;b pt_pad;
                pt_slot:movs r1,#10;udiv r2,r4,r1;mls r3,r2,r1,r4;
                adds r2,#48;strb r2,[r0,#0];adds r3,#48;strb r3,[r0,#1];
                movs r1,#32;strb r1,[r0,#2];movs r1,#0;strb r1,[r0,#3];
                mov r0,r4;add r12,r5,#{ENTRY_NAME + 1};blx r12;
                add r1,sp,#3;movs r2,#0;
                pt_cp:ldrb r3,[r0,r2];strb r3,[r1,r2];cmp r3,#0;beq pt_len;
                adds r2,#1;cmp r2,#16;blo pt_cp;movs r3,#0;strb r3,[r1,r2];
                pt_len:adds r6,r2,#3;
                pt_pad:mov r0,sp;
                {c('r1', IMENU)}ldrb r1,[r1,#0];cmp r1,#2;bne pt_put;
                {fn('imenu_state')}cmp r0,#0;beq pt_raw;mov r7,r0;
                ldr r8,[r7,#{STRIP_TW}];cmp r6,r8;bhi pt_grow;
                cmp r8,r6;beq pt_raw;cmp r8,#24;bhi pt_raw;
                subs r1,r8,r6;lsrs r2,r1,#1;subs r3,r1,r2;
                add r0,sp,#24;mov r1,r0;movs r5,#32;
                pt_pl:cmp r2,#0;beq pt_pm;strb r5,[r1],#1;subs r2,#1;b pt_pl;
                pt_pm:mov r2,sp;mov r4,r6;
                pt_pmc:cmp r4,#0;beq pt_pr;ldrb r12,[r2],#1;strb r12,[r1],#1;subs r4,#1;b pt_pmc;
                pt_pr:cmp r3,#0;beq pt_pz;strb r5,[r1],#1;subs r3,#1;b pt_pr;
                pt_pz:movs r5,#0;strb r5,[r1];b pt_put;
                pt_grow:str r6,[r7,#{STRIP_TW}];
                pt_raw:mov r0,sp;
                pt_put:movw r1,#{PLUT_TITLE_SLOT};movs r2,#0;{n(text_ascii)}
                movs r0,#1;b pt_done;
                pt_no:movs r0,#0;
                pt_done:add sp,#64;pop {{r4-r8,pc}};'''
        else:
            codes['imenu_plut_title'] = f'''push {{r4,lr}};movs r0,#{plut_fallback_slot};{fn('imenu_strip_title')}pop {{r4,pc}};'''
            codes['imenu_plut_text'] = 'movs r0,#0;bx lr;'
    else:
        codes['imenu_plut_title'] = 'bx lr;'
        codes['imenu_plut_text'] = 'movs r0,#0;bx lr;'

    # Z fc dial action codes: rear = DIAL_FIRST/DIAL_FIRST+1 (0x44/0x45), front = 0x46/0x47.
    rear0, rear1, front0, front1 = DIAL_FIRST, DIAL_FIRST + 1, DIAL_FIRST + 2, DIAL_FIRST + 3
    ds_cases = ''
    if 'aspect' in by_key:
        ds_cases += f"cmp r5,#{by_key['aspect']['code']};beq ds_ok;"
    if 'skin' in by_key:
        ds_cases += f"cmp r5,#{by_key['skin']['code']};beq ds_ok;"
    if 'grain' in by_key:
        ds_cases += (f"cmp r5,#{by_key['grain']['code']};bne ds_ng;"
                     f"cmp r4,#{front0};beq ds_ok;cmp r4,#{front1};beq ds_ok;"
                     f"{n(fns['grain']['grain_get'])}cmp r0,#0;beq ds_no;ldr r0,[r0];cmp r0,#0;bne ds_ok;b ds_no;ds_ng:")
    if 'soft' in by_key:
        ds_cases += (f"cmp r5,#{by_key['soft']['code']};bne ds_ns;"
                     f"cmp r4,#{front0};beq ds_ok;cmp r4,#{front1};beq ds_ok;"
                     f"{n(fns['soft']['soft_get'])}cmp r0,#0;beq ds_no;ldr r0,[r0];cmp r0,#0;bne ds_ok;b ds_no;ds_ns:")
    if 'plut' in by_key:
        ds_cases += (f"cmp r5,#{by_key['plut']['code']};bne ds_np;"
                     f"cmp r4,#{rear0};beq ds_p_bot;cmp r4,#{rear1};beq ds_p_bot;"
                     f"{n(fns['plut']['plut_get'])}cmp r0,#0;beq ds_no;ldr r0,[r0];cmp r0,#0;bne ds_ok;b ds_no;"
                     f"ds_p_bot:ldr r0,[r7,#{STRIP_CNT}];cmp r0,#2;bhs ds_ok;b ds_no;ds_np:")
    if 'stamp' in by_key:
        ds_cases += (f"cmp r5,#{by_key['stamp']['code']};bne ds_nd;"
                     f"cmp r4,#{rear0};beq ds_ok;cmp r4,#{rear1};beq ds_ok;"
                     f"{n(fns['stamp']['stamp_get'])}cmp r0,#0;beq ds_no;ldr r0,[r0];cmp r0,#0;bne ds_ok;b ds_no;ds_nd:")
    codes['imenu_strip_dial_step'] = f'''push {{r3-r7,lr}};mov r4,r1;ldr r6,[sp,#24];movs r0,#0;str r0,[r6];
        subs r0,r4,#{DIAL_FIRST};cmp r0,#3;bhi ds_no;
        {fn('imenu_state')}cmp r0,#0;beq ds_no;mov r7,r0;ldr r5,[r7,#{STRIP_EXT}];
        {ds_cases}
        ds_no:movs r0,#0;pop {{r3-r7,pc}};
        ds_ok:movs r0,#1;str r0,[r6];pop {{r3-r7,pc}};'''

    cb0_cases = ''
    if 'aspect' in by_key:
        cb0_cases += (f"cmp r6,#{by_key['aspect']['code']};bne c0_na;"
                      f"cmp r4,#{ASPECT_PROFILES - 1};bhi c0_out;"
                      f"{n(fns['aspect']['aspect_get'])}cmp r0,#0;beq c0_out;ldr r1,[r0];cmp r1,r4;beq c0_out;"
                      f"{n(ensure)}mov r0,r4;{n(fns['aspect']['aspect_select'])}b c0_out;c0_na:")
    if 'skin' in by_key:
        cb0_cases += (f"cmp r6,#{by_key['skin']['code']};bne c0_nk;"
                      f"cmp r4,#{SKIN_LEVELS - 1};bhi c0_out;"
                      f"{n(fns['skin']['skin_get'])}cmp r0,#0;beq c0_out;ldr r1,[r0];cmp r1,r4;beq c0_out;"
                      f"str r4,[r0];dmb ish;"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#8;str r0,[r7,#{STRIP_DIRTY}];b c0_out;c0_nk:")
    if 'stamp' in by_key:
        cb0_cases += (f"cmp r6,#{by_key['stamp']['code']};bne c0_nd;"
                      f"cmp r4,#{STAMP_FORMATS - 1};bhi c0_out;{n(ensure)}{n(fns['stamp']['stamp_get'])}cmp r0,#0;beq c0_out;mov r5,r0;"
                      f"ldr r1,[r5];cmp r1,r4;beq c0_out;str r4,[r5];dmb ish;"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#16;str r0,[r7,#{STRIP_DIRTY}];"
                      f"{n(STRIP_REFRESH_DIM)}b c0_out;c0_nd:")
    if 'grain' in by_key:
        cb0_cases += (f"cmp r6,#{by_key['grain']['code']};bne c0_ng;"
                      f"cmp r4,#5;bhi c0_out;{n(fns['grain']['grain_get'])}cmp r0,#0;beq c0_out;mov r5,r0;"
                      f"ldr r1,[r5];cmp r1,#0;beq c0_out;"
                      f"adds r2,r4,#4;cmp r2,#6;it hs;subhs r2,r2,#6;"
                      f"ldr r1,[r5,#8];cmp r1,r2;beq c0_out;str r2,[r5,#8];dmb ish;"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#2;str r0,[r7,#{STRIP_DIRTY}];b c0_out;c0_ng:")
    if 'soft' in by_key:
        cb0_cases += (f"cmp r6,#{by_key['soft']['code']};bne c0_ns;"
                      f"cmp r4,#2;bhi c0_out;{n(fns['soft']['soft_get'])}cmp r0,#0;beq c0_out;mov r5,r0;"
                      f"ldr r1,[r5];cmp r1,#0;beq c0_out;"
                      f"ldr r1,[r5,#8];cmp r1,r4;beq c0_out;str r4,[r5,#8];dmb ish;"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#4;str r0,[r7,#{STRIP_DIRTY}];b c0_out;c0_ns:")
    if 'plut' in by_key:
        plut_prev_cb0 = (
            f"{c('r3', plut_core_cell)}ldr r3,[r3];cmp r3,#0;beq c0_p_ok;"
            f"adds r3,#{ENTRY_PREVIEW + 1};mov r0,r5;mov r1,r4;movs r2,#1;blx r3;c0_p_ok:"
            if plut_core_cell else ''
        )
        cb0_cases += (f"cmp r6,#{by_key['plut']['code']};bne c0_np;"
                      f"ldr r1,[r7,#{STRIP_CNT}];cmp r4,r1;bhs c0_out;"
                      f"add r1,r7,#{STRIP_VALS};ldrb r4,[r1,r4];"
                      f"{n(fns['plut']['plut_get'])}cmp r0,#0;beq c0_out;mov r5,r0;"
                      f"ldr r1,[r5];cmp r1,r4;beq c0_p_title;"
                      f"str r4,[r5];dmb ish;{plut_prev_cb0}"
                      f"cmp r4,#0;bne c0_p_dirty;movs r0,#0;str r0,[r5,#24];"
                      f"c0_p_dirty:ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#1;str r0,[r7,#{STRIP_DIRTY}];"
                      f"{n(STRIP_REFRESH_DIM)}"
                      f"c0_p_title:mov r0,r4;{fn('imenu_plut_title')}b c0_out;c0_np:")
    codes['imenu_strip_cb0'] = f'''push {{r3-r7,lr}};mov r4,r0;
        {fn('imenu_state')}cmp r0,#0;beq c0_out;mov r7,r0;ldr r6,[r7,#{STRIP_EXT}];
        {cb0_cases}
        c0_out:pop {{r3-r7,pc}};'''

    cb1_cases = ''
    if 'grain' in by_key:
        cb1_cases += (f"cmp r6,#{by_key['grain']['code']};bne c1_ng;"
                      f"cmp r4,#2;bhi c1_out;{n(fns['grain']['grain_get'])}cmp r0,#0;beq c1_out;mov r5,r0;"
                      f"{c('r1', STRIP_TOP)}movs r2,#6;"
                      f"c1_gl:str r4,[r1,#8];adds r1,#20;subs r2,#1;bne c1_gl;"
                      f"ldr r1,[r5];cmp r1,r4;beq c1_out;str r4,[r5];dmb ish;"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#2;str r0,[r7,#{STRIP_DIRTY}];"
                      f"{n(STRIP_REFRESH_DIM)}b c1_out;c1_ng:")
    if 'soft' in by_key:
        cb1_cases += (f"cmp r6,#{by_key['soft']['code']};bne c1_ns;"
                      f"cmp r4,#2;bhi c1_out;{n(fns['soft']['soft_get'])}cmp r0,#0;beq c1_out;mov r5,r0;"
                      f"{c('r1', STRIP_TOP)}movs r2,#3;"
                      f"c1_sl:str r4,[r1,#8];adds r1,#20;subs r2,#1;bne c1_sl;"
                      f"ldr r1,[r5];cmp r1,r4;beq c1_out;str r4,[r5];dmb ish;"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#4;str r0,[r7,#{STRIP_DIRTY}];"
                      f"{n(STRIP_REFRESH_DIM)}b c1_out;c1_ns:")
    if 'stamp' in by_key:
        cb1_cases += (f"cmp r6,#{by_key['stamp']['code']};bne c1_nd;"
                      f"cmp r4,#{STAMP_STYLE_MAX};bhi c1_out;{n(ensure)}{n(fns['stamp']['stamp_get'])}cmp r0,#0;beq c1_out;mov r5,r0;"
                      f"{c('r1', STRIP_TOP)}movs r2,#{STAMP_FORMATS};"
                      f"c1_dl:str r4,[r1,#8];adds r1,#20;subs r2,#1;bne c1_dl;"
                      f"ldr r1,[r5,#{STAMP_STYLE_FIELD}];cmp r1,r4;beq c1_out;str r4,[r5,#{STAMP_STYLE_FIELD}];dmb ish;"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#16;str r0,[r7,#{STRIP_DIRTY}];b c1_out;c1_nd:")
    if 'plut' in by_key:
        plut_prev_cb1 = (
            f"{c('r3', plut_core_cell)}ldr r3,[r3];cmp r3,#0;beq c1_p_ok;"
            f"adds r3,#{ENTRY_PREVIEW + 1};mov r0,r5;ldr r1,[r5];movs r2,#1;blx r3;c1_p_ok:"
            if plut_core_cell else ''
        )
        cb1_cases += (f"cmp r6,#{by_key['plut']['code']};bne c1_np;"
                      f"cmp r4,#3;bhi c1_out;{n(fns['plut']['plut_get'])}cmp r0,#0;beq c1_out;mov r5,r0;"
                      f"ldr r2,[r7,#{STRIP_CNT}];cmp r2,#0;beq c1_out;{c('r1', STRIP_TOP)}"
                      f"c1_pl:str r4,[r1,#8];adds r1,#20;subs r2,#1;bne c1_pl;"
                      f"ldr r1,[r5,#64];cmp r1,r4;beq c1_out;"
                      f"str r4,[r5,#64];dmb ish;{plut_prev_cb1}"
                      f"ldr r0,[r7,#{STRIP_DIRTY}];orr r0,r0,#1;str r0,[r7,#{STRIP_DIRTY}];b c1_out;c1_np:")
    codes['imenu_strip_cb1'] = f'''push {{r3-r7,lr}};mov r4,r1;
        {fn('imenu_state')}cmp r0,#0;beq c1_out;mov r7,r0;ldr r6,[r7,#{STRIP_EXT}];
        {cb1_cases}
        c1_out:pop {{r3-r7,pc}};'''

    cb3_cases = ''
    if 'grain' in by_key:
        cb3_cases += (f"cmp r4,#{by_key['grain']['code']};bne c3_ng;"
                      f"{n(fns['grain']['grain_get'])}cmp r0,#0;beq c3_dim;ldr r0,[r0];cmp r0,#0;beq c3_dim;b c3_ok;c3_ng:")
    if 'soft' in by_key:
        cb3_cases += (f"cmp r4,#{by_key['soft']['code']};bne c3_ns;"
                      f"{n(fns['soft']['soft_get'])}cmp r0,#0;beq c3_dim;ldr r0,[r0];cmp r0,#0;beq c3_dim;b c3_ok;c3_ns:")
    codes['imenu_strip_cb3'] = f'''push {{r4,lr}};{fn('imenu_state')}cmp r0,#0;beq c3_ok;ldr r4,[r0,#{STRIP_EXT}];
        {cb3_cases}
        c3_ok:movs r0,#0;pop {{r4,pc}};
        c3_dim:movs r0,#1;pop {{r4,pc}};'''

    cb4_cases = ''
    if 'plut' in by_key:
        cb4_cases += (f"cmp r4,#{by_key['plut']['code']};bne c4_np;"
                      f"{n(fns['plut']['plut_get'])}cmp r0,#0;beq c4_dim;ldr r0,[r0];cmp r0,#0;beq c4_dim;b c4_ok;c4_np:")
    if 'stamp' in by_key:
        cb4_cases += (f"cmp r4,#{by_key['stamp']['code']};bne c4_nd;"
                      f"{n(fns['stamp']['stamp_get'])}cmp r0,#0;beq c4_dim;ldr r0,[r0];cmp r0,#0;beq c4_dim;b c4_ok;c4_nd:")
    codes['imenu_strip_cb4'] = f'''push {{r4,lr}};{fn('imenu_state')}cmp r0,#0;beq c4_ok;ldr r4,[r0,#{STRIP_EXT}];
        {cb4_cases}
        c4_ok:movs r0,#0;pop {{r4,pc}};
        c4_dim:movs r0,#1;pop {{r4,pc}};'''

    sd_check = ''.join(f"cmp r6,#{b['code']};beq sd_mine;" for b in stripped)
    sd_branches = ''
    if 'aspect' in by_key:
        b = by_key['aspect']
        sd_branches += f'''cmp r6,#{b['code']};bne sd_na;
            movs r0,#0;{n(fns['aspect']['aspect_get'])}cmp r0,#0;it ne;ldrne r0,[r0];
            {c('r1', IMENU + 0x80)}movs r2,#1;movs r3,#0;strd r0,r2,[r1,#4];str r3,[r1,#12];
            movs r0,#4;{n(STRIP_SET_TYPE)}
            {c('r0', f['imenu_strip_cb0'] | 1)}movs r1,#0;movs r2,#0;movs r3,#0;str r1,[sp];{n(STRIP_SET_CBS)}
            movs r0,#{b['count']};{c('r1', b['strip_ids'])}movs r2,#0;movs r3,#0;{n(STRIP_SET_ITEMS)}
            movs r7,#{b['slot']};b sd_finish;sd_na:'''
    if 'skin' in by_key:
        b = by_key['skin']
        sd_branches += f'''cmp r6,#{b['code']};bne sd_nk;
            movs r0,#0;{n(fns['skin']['skin_get'])}cmp r0,#0;it ne;ldrne r0,[r0];
            {c('r1', IMENU + 0x80)}movs r2,#1;movs r3,#0;strd r0,r2,[r1,#4];str r3,[r1,#12];
            movs r0,#4;{n(STRIP_SET_TYPE)}
            {c('r0', f['imenu_strip_cb0'] | 1)}movs r1,#0;movs r2,#0;movs r3,#0;str r1,[sp];{n(STRIP_SET_CBS)}
            movs r0,#{b['count']};{c('r1', b['strip_ids'])}movs r2,#0;movs r3,#0;{n(STRIP_SET_ITEMS)}
            movs r7,#{b['slot']};b sd_finish;sd_nk:'''
    if 'stamp' in by_key:
        b = by_key['stamp']
        sd_branches += f'''cmp r6,#{b['code']};bne sd_nd;
            movs r7,#0;movs r8,#0;{n(fns['stamp']['stamp_get'])}cmp r0,#0;beq sd_d0;
            ldr r8,[r0];cmp r8,#{STAMP_FORMATS - 1};it hi;movhi r8,#0;
            ldr r7,[r0,#{STAMP_STYLE_FIELD}];cmp r7,#{STAMP_STYLE_MAX};it hi;movhi r7,#0;
            sd_d0:{c('r1', IMENU + 0x80)}movs r2,#1;movs r3,#1;strd r8,r2,[r1,#4];str r3,[r1,#12];
            movs r0,#3;{n(STRIP_SET_TYPE)}
            {c('r0', f['imenu_strip_cb4'] | 1)}str r0,[sp];
            {c('r0', f['imenu_strip_cb0'] | 1)}{c('r1', f['imenu_strip_cb1'] | 1)}{c('r2', STRIP_CB2_STOCK)}{c('r3', f['imenu_strip_cb3'] | 1)}{n(STRIP_SET_CBS)}
            {c('r0', STRIP_TOP)}movs r1,#{STAMP_FORMATS};movs r2,#{STAMP_STYLES};movs r3,#1;{c('r8', b['top_ids'])}
            sd_dl:str r2,[r0,#0];strb r3,[r0,#4];str r7,[r0,#8];str r3,[r0,#12];str r8,[r0,#16];adds r0,#20;subs r1,#1;bne sd_dl;
            movs r0,#0;str r0,[sp];movs r0,#{STAMP_FORMATS};movs r1,#1;{c('r2', b['bot_ids'])}{c('r3', STRIP_TOP)}{n(STRIP_SET_ITEMS_2ROW)}
            movs r7,#{b['slot']};b sd_finish;sd_nd:'''
    if 'grain' in by_key:
        b = by_key['grain']
        sd_branches += f'''cmp r6,#{b['code']};bne sd_ng;
            movs r7,#0;movs r8,#2;{n(fns['grain']['grain_get'])}cmp r0,#0;beq sd_g0;
            ldr r7,[r0];cmp r7,#2;it hi;movhi r7,#0;
            ldr r8,[r0,#8];cmp r8,#5;it hi;movhi r8,#0;adds r8,#2;cmp r8,#6;it hs;subhs r8,r8,#6;
            sd_g0:{c('r1', IMENU + 0x80)}movs r2,#0;movs r3,#1;strd r8,r2,[r1,#4];str r3,[r1,#12];
            movs r0,#3;{n(STRIP_SET_TYPE)}
            {c('r0', f['imenu_strip_cb4'] | 1)}str r0,[sp];
            {c('r0', f['imenu_strip_cb0'] | 1)}{c('r1', f['imenu_strip_cb1'] | 1)}{c('r2', STRIP_CB2_STOCK)}{c('r3', f['imenu_strip_cb3'] | 1)}{n(STRIP_SET_CBS)}
            {c('r0', STRIP_TOP)}movs r1,#6;movs r2,#3;movs r3,#1;{c('r8', b['top_ids'])}
            sd_gl:str r2,[r0,#0];strb r3,[r0,#4];str r7,[r0,#8];str r3,[r0,#12];str r8,[r0,#16];adds r0,#20;subs r1,#1;bne sd_gl;
            movs r0,#0;str r0,[sp];movs r0,#6;movs r1,#1;{c('r2', b['bot_ids'])}{c('r3', STRIP_TOP)}{n(STRIP_SET_ITEMS_2ROW)}
            movs r7,#{b['slot']};b sd_finish;sd_ng:'''
    if 'soft' in by_key:
        b = by_key['soft']
        sd_branches += f'''cmp r6,#{b['code']};bne sd_ns;
            movs r7,#0;movs r8,#1;{n(fns['soft']['soft_get'])}cmp r0,#0;beq sd_s0;
            ldr r7,[r0];cmp r7,#2;it hi;movhi r7,#0;
            ldr r8,[r0,#8];cmp r8,#2;it hi;movhi r8,#1;
            sd_s0:{c('r1', IMENU + 0x80)}movs r2,#0;movs r3,#1;strd r8,r2,[r1,#4];str r3,[r1,#12];
            movs r0,#3;{n(STRIP_SET_TYPE)}
            {c('r0', f['imenu_strip_cb4'] | 1)}str r0,[sp];
            {c('r0', f['imenu_strip_cb0'] | 1)}{c('r1', f['imenu_strip_cb1'] | 1)}{c('r2', STRIP_CB2_STOCK)}{c('r3', f['imenu_strip_cb3'] | 1)}{n(STRIP_SET_CBS)}
            {c('r0', STRIP_TOP)}movs r1,#3;movs r2,#3;movs r3,#1;{c('r8', b['top_ids'])}
            sd_sl:str r2,[r0,#0];strb r3,[r0,#4];str r7,[r0,#8];str r3,[r0,#12];str r8,[r0,#16];adds r0,#20;subs r1,#1;bne sd_sl;
            movs r0,#0;str r0,[sp];movs r0,#3;movs r1,#1;{c('r2', b['bot_ids'])}{c('r3', STRIP_TOP)}{n(STRIP_SET_ITEMS_2ROW)}
            movs r7,#{b['slot']};b sd_finish;sd_ns:'''
    if 'plut' in by_key:
        b = by_key['plut']
        sd_branches += f'''cmp r6,#{b['code']};bne sd_np;
            movs r7,#0;movs r8,#0;{n(fns['plut']['plut_get'])}cmp r0,#0;beq sd_p_ls;
            ldr r8,[r0];cmp r8,#{LUT_SLOTS - 1};it hi;movhi r8,#0;
            ldr r7,[r0,#64];cmp r7,#3;it hi;movhi r7,#0;
            sd_p_ls:add r0,r9,#{STRIP_VALS};{n(fns['plut']['plut_list'])}
            cmp r0,#0;bne sd_p_cnt;movs r0,#1;movs r1,#0;strb r1,[r9,#{STRIP_VALS}];
            sd_p_cnt:str r0,[r9,#{STRIP_CNT}];mov r5,r0;
            movs r0,#0;movs r1,#0;add r2,r9,#{STRIP_VALS};add r3,r9,#{STRIP_BOT_IDS};{c('r12', b['bot_ids'])}
            sd_p_map:ldrb r10,[r2,r0];cmp r10,r8;it eq;moveq r1,r0;
            ldrh r10,[r12,r10,lsl #1];strh r10,[r3,r0,lsl #1];
            adds r0,#1;cmp r0,r5;blo sd_p_map;
            ldrb r10,[r2,r1];str r10,[sp,#4];
            {c('r0', IMENU + 0x80)}movs r2,#1;movs r3,#0;strd r1,r2,[r0,#4];str r3,[r0,#12];
            movs r0,#3;{n(STRIP_SET_TYPE)}
            {c('r0', f['imenu_strip_cb4'] | 1)}str r0,[sp];
            {c('r0', f['imenu_strip_cb0'] | 1)}{c('r1', f['imenu_strip_cb1'] | 1)}{c('r2', STRIP_CB2_STOCK)}{c('r3', f['imenu_strip_cb3'] | 1)}{n(STRIP_SET_CBS)}
            {c('r0', STRIP_TOP)}mov r1,r5;movs r2,#4;movs r3,#1;movs r10,#0;{c('r8', b['top_ids'])}
            sd_pl:str r2,[r0,#0];strb r3,[r0,#4];str r7,[r0,#8];str r10,[r0,#12];str r8,[r0,#16];adds r0,#20;subs r1,#1;bne sd_pl;
            movs r0,#0;str r0,[sp];mov r0,r5;movs r1,#1;add r2,r9,#{STRIP_BOT_IDS};{c('r3', STRIP_TOP)}{n(STRIP_SET_ITEMS_2ROW)}
            movs r7,#{b['slot']};b sd_finish;sd_np:'''
    plut_finish_title = (
        f"cmp r6,#{by_key['plut']['code']};bne sd_t_std;ldr r0,[sp,#4];{fn('imenu_plut_title')}b sd_t_done;sd_t_std:"
        if 'plut' in by_key else ''
    )
    codes['imenu_strip_dispatch'] = f'''push {{r5-r10,lr}};sub sp,#12;
        {n(CURRENT)}cmp r0,#{SLOTS - 1};bhi sd_stock;
        movw r1,#{FIRST_KEY};add r0,r1;{fn('imenu_get')}mov r6,r0;
        {sd_check}b sd_stock;
        sd_mine:{fn('imenu_state')}cmp r0,#0;beq sd_stock;mov r9,r0;
        str r6,[r9,#{STRIP_EXT}];movs r0,#0;str r0,[r9,#{STRIP_TW}];
        {c('r0', IMENU)}ldr r4,[r0,#0x3c];
        {c('r0', STRIP_OBJ + 0x18)}{c('r1', IMENU + 0x90)}{n(STRIP_BIND)}
        {sd_branches}
        b sd_stock;
        sd_finish:{c('r0', STRIP_OBJ)}{n(STRIP_REFRESH)}
        movs r0,#0;{n(STRIP_DISP_SEL)}movs r0,#0;{n(STRIP_TITLE_CREATE)}
        movs r0,#2;{n(STRIP_DISP_SEL)}movs r0,#0;{n(STRIP_TITLE_CREATE)}
        {plut_finish_title}
        mov r0,r7;{fn('imenu_strip_title')}
        sd_t_done:mov r0,r4;{n(STRIP_CONSUME)}
        add sp,#12;pop {{r5-r10,lr}};{back(STRIP_DISPATCH_DONE)}
        sd_stock:{n(CURRENT)}{n(ITEM_INDEX_OF)}mov r4,r0;
        add sp,#12;pop {{r5-r10,lr}};{back(STRIP_DISPATCH[0] + 10)}'''

    if 'plut' in by_key:
        codes['imenu_strip_move'] = f'''push {{r0-r3,r12,lr}};
            {fn('imenu_state')}cmp r0,#0;beq sm_done;
            ldr r1,[r0,#{STRIP_EXT}];cmp r1,#{by_key['plut']['code']};bne sm_done;
            ldr r1,[r0,#{STRIP_CNT}];cmp r7,r1;bhs sm_zero;
            add r1,r0,#{STRIP_VALS};ldrb r0,[r1,r7];b sm_go;
            sm_zero:movs r0,#0;
            sm_go:{fn('imenu_plut_title')}
            pop {{r0-r3,r12,lr}};{back(STRIP_MOVE_DONE)}
            sm_done:pop {{r0-r3,r12,lr}};
            cmp r4,#0x20;beq sm_live;bgt sm_gt;cmp r4,#9;beq sm_live;
            {back(STRIP_MOVE[0] + 10)}
            sm_gt:{back(0x103EB644)}
            sm_live:{back(0x103EB6A8)}'''
    else:
        codes['imenu_strip_move'] = (f'cmp r4,#0x20;beq sm_live;bgt sm_gt;cmp r4,#9;beq sm_live;'
                                     f'{back(STRIP_MOVE[0] + 10)}'
                                     f'sm_gt:{back(0x103EB644)}sm_live:{back(0x103EB6A8)}')

    flush_cases = ''
    if 'plut' in by_key:
        flush_cases += f"tst r5,#1;beq se_np;{n(fns['plut']['plut_save'])}se_np:"
    if 'grain' in by_key:
        flush_cases += f"tst r5,#2;beq se_ng;{n(fns['grain']['grain_save'])}se_ng:"
    if 'soft' in by_key:
        flush_cases += f"tst r5,#4;beq se_ns;{n(fns['soft']['soft_save'])}se_ns:"
    if 'skin' in by_key:
        flush_cases += f"tst r5,#8;beq se_nk;{n(fns['skin']['skin_save'])}se_nk:"
    if 'stamp' in by_key:
        flush_cases += f"tst r5,#16;beq se_nd;{n(fns['stamp']['stamp_save'])}se_nd:"
    codes['imenu_strip_exit'] = f'''push {{r0-r5,r12,lr}};
        {fn('imenu_state')}cmp r0,#0;beq se_done;mov r4,r0;
        movs r1,#0;str r1,[r4,#{STRIP_EXT}];str r1,[r4,#{STRIP_TW}];
        ldr r5,[r4,#{STRIP_DIRTY}];cmp r5,#0;beq se_done;
        str r1,[r4,#{STRIP_DIRTY}];dmb ish;
        {flush_cases}
        se_done:pop {{r0-r5,r12,lr}};
        push {{r4-r6,lr}};movs r1,#0;movs r0,#0x2c;{n(STRIP_EXIT_FN)}{back(STRIP_EXIT[0] + 10)}'''

    for name, source in codes.items():
        plan.put(f[name], assemble(source, f[name], SIZES[name]))

    dispatch = list(im.words(header[4], LIST_ROWS))
    thunks, copies = [], []
    for row, (callback, code) in enumerate(LIST):
        thunk = plan.alloc(bytes(THUNK))
        plan.put(thunk, assemble(f'''movs r1,#{code};{c('r12', callback | 1)}{back(f['imenu_choose'])}''', thunk, THUNK))
        thunks.append(thunk)
        events, replaced = [], 0
        for k in range(32):
            quad = list(im.words(dispatch[row] + k * 16, 4))
            if quad[1] == callback | 1:
                quad[1] = thunk | 1
                replaced += 1
            events += quad
            if quad[0] == EVENT_TERMINATOR:
                break
        else:
            raise ValueError('Missing stock Z fc event terminator')
        if replaced != 3:
            raise ValueError(f'Z fc f1 list row {row}: expected stock callback on 3 events, got {replaced}')
        copies.append(plan.alloc(struct.pack(f'<{len(events)}I', *events)))
    template = controls[LIST_ROW_TEMPLATE * 28:(LIST_ROW_TEMPLATE + 1) * 28]
    rows = {0x1201: b'', 0x3001: b''}
    template_callback = LIST[LIST_ROW_TEMPLATE][0] | 1
    template_events = []
    for k in range(32):
        quad = list(im.words(dispatch[LIST_ROW_TEMPLATE] + k * 16, 4))
        template_events.append(quad)
        if quad[0] == EVENT_TERMINATOR:
            break
    for item, ident, image in zip(items, ids, item_images):
        thunk = plan.alloc(bytes(THUNK))
        plan.put(thunk, assemble(f"movs r1,#{item['code']};{back(f['imenu_choose_ext'])}", thunk, THUNK))
        thunks.append(thunk)
        for flags in rows:
            row = bytearray(template)
            struct.pack_into('<I', row, 0, item['slot'])
            struct.pack_into('<I', row, 16, flags)
            struct.pack_into('<2I', row, 20, image, ident)
            rows[flags] += bytes(row)
        events = [w for quad in template_events for w in
                  ([quad[0], thunk | 1, *quad[2:]] if quad[1] == template_callback else quad)]
        copies.append(plan.alloc(struct.pack(f'<{len(events)}I', *events)))
    plan.put(ascii_table, controls + rows[0x1201])
    plan.put(unicode_table, controls + rows[0x3001])
    table = plan.alloc(struct.pack(f'<{len(copies)}I', *copies))
    plan.edit(list_source + 12, struct.pack('<I', ascii_table), 'i menu page 2: f1 item list rows', struct.pack('<I', header[3]))
    plan.edit(list_source + 16, struct.pack('<I', table), 'i menu page 2: f1 item list events', struct.pack('<I', header[4]))

    for name, (site, stock) in (('imenu_build', BUILD), *F1_READS.items()):
        plan.edit(site, jump(site, f[name], len(stock)), f'i menu page 2: {name}', stock)
    for name, (site, stock) in (('imenu_up', UP), ('imenu_down', DOWN), ('imenu_ok', OK),
                                ('imenu_setting_get', SETTING_GET), ('imenu_setting_set', SETTING_SET),
                                ('imenu_draw', DRAW), ('imenu_strip_dispatch', STRIP_DISPATCH),
                                ('imenu_strip_move', STRIP_MOVE), ('imenu_strip_exit', STRIP_EXIT),
                                *((f'imenu_dial{k}', (site, stock)) for k, (site, stock, _) in enumerate(DIALS)),
                                ('imenu_f1_up', F1_UP), ('imenu_f1_down', F1_DOWN), ('imenu_avail', AVAIL),
                                *((('imenu_badge_clear', CLEAR_SITE),) if overlay else ())):
        plan.edit(site, jump(site, f[name], len(stock)), f'i menu page 2: {name}', stock)

    plan.features['imenu_page2'] = dict(
        slots=[hex(FIRST_KEY), hex(FIRST_KEY + SLOTS - 1)], cursor_key=hex(CURSOR_KEY),
        list_events=hex(table), thunks=[hex(t | 1) for t in thunks],
        items=[dict(key=item['key'], code=hex(item['code']), slot=item['slot'], image=hex(image),
                    control_id=hex(ident), placeholder=hex(item['placeholder']))
               for item, image, ident in zip(items, item_images, ids)],
        lookup_entries=hex(entries),
        carrier_pool=[hex(cr['code']) for cr in carriers],
        borrows={b['key']: dict(carrier=hex(b['carrier']), kind=hex(b['kind']), vkey=hex(b['vkey']),
                                bit=b['bit'], ext_idx=b['ext_idx'])
                 for b in borrows},
        functions={k: hex(v | 1) for k, v in f.items()},
        dial_actions=f'{DIAL_FIRST:#x}..{DIAL_FIRST + 3:#x}',
        badge=(dict(box=[BADGE_X, BADGE_Y, BADGE_W, BADGE_H], text=['1/2', '2/2']) if overlay else None),
        camera_verified=False,
    )
