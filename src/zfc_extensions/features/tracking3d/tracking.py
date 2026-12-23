"""3D tracking: tracking started with OK or a half-press hands over to the
detected person / animal (the fine subject box), as tracking started by touch
does, on Nikon Z fc C 1.81.

All Z fc C 1.81 ROM/RAM addresses and property keys (movie 0x554, photo 0xC1B;
TOUCH_FLAG 0xC18C7CB8 = 0xC18C7CA0 + 0x18) verified by Capstone disassembly.
"""
from ...assembly import constant, invoke, jump

ENTER_TRACKING_MODE = 0x1045219A
AF_WORKING = 0xC237FD80        # 1 while half-pressed / AF-ON
BOX_SHOWN = 0xC237FD84         # 1 in the tracking mode (screen 1)
ARMED_OFFSET = 12              # spare word of the 3D tracking state block

SITE = 0x101932CC
RETURN = 0x101932D4
STOCK = bytes.fromhex('70b5 0d46 1446 f022')
TRACKING = 0xC237FD88
TRACKER_LIVE = 0xC23AA65C      # base 0xC23AA620 + 0x3C
SUBJECTS = 0xC237EAE4
TOUCH_FLAG = 0xC18C7CB8        # 0xC18C7CA0 + 0x18 (verified at 0x10053E94/0x10053F02)
AF_DISPLAY = 0xC237CEB4        # stock AF display block
AREA_MODE = AF_DISPLAY + 0x44  # 0xC237CEF8: AF-area mode, 6 = auto area
AUTO_AREA = 6
DETECT_SELECT = AF_DISPLAY + 0x3FD  # non-zero -> photo key, else movie key
# Z fc C 1.81 auto-area sub-mode (0 plain, 1 people, 2 animals): movie 0x554, photo 0xC1B
DETECT_KEYS = (0x554, 0xC1B)
GET_SETTING = 0x1045D964       # stock settings getter (r0 = key)
PEOPLE, ANIMALS = 1, 2


def cave_source(choice, get, skin_latch=None):
    """r8 = state block pointer (3D tracking selection at +0, ARMED at +12); sp+0 = a zero byte for ENTER_TRACKING_MODE."""
    c = constant
    latch_call = invoke(skin_latch) if skin_latch else ''
    return f'''
        push {{r0-r8,r12,lr}};sub sp,#12;mov r6,r1;mov r7,r2;
        {latch_call}
        {invoke(choice)}mov r5,r0;cmp r5,#1;bne out;
        {invoke(get)}movs r8,r0;beq out;

        ldr r1,[r8,#{ARMED_OFFSET}];cmp r1,#0;beq handover;
        {c('r1', BOX_SHOWN)}ldr r1,[r1];cmp r1,#0;bne disarm;
        {c('r1', AF_WORKING)}ldr r1,[r1];cmp r1,#0;bne handover;
        {c('r1', TRACKING)}ldr r1,[r1];cmp r1,#0;bne handover;
        movs r1,#0;str r1,[r8,#{ARMED_OFFSET}];str r1,[sp];mov r0,sp;{invoke(ENTER_TRACKING_MODE)}b out;
        disarm:movs r1,#0;str r1,[r8,#{ARMED_OFFSET}];

        handover:
        {c('r1', TRACKING)}ldr r0,[r1];cmp r0,#1;bne out;
        {c('r1', TRACKER_LIVE)}ldr r0,[r1];cmp r0,#0;beq out;
        {c('r4', TOUCH_FLAG)}ldr r0,[r4];cmp r0,#0;bne out;
        {c('r1', SUBJECTS)}ldr r0,[r1];subs r0,#1;cmp r0,#4;bhi out;
        {c('r1', AREA_MODE)}ldrb r0,[r1];cmp r0,#{AUTO_AREA};bne out;
        {c('r1', DETECT_SELECT)}ldrb r1,[r1];{c('r0', DETECT_KEYS[0])}cmp r1,#0;beq detect_key;{c('r0', DETECT_KEYS[1])}
        detect_key:{invoke(GET_SETTING)}uxtb r0,r0;subs r0,#{PEOPLE};cmp r0,#{ANIMALS - PEOPLE};bhi out;
        {c('r4', TOUCH_FLAG)}
        movs r0,#1;str r0,[r4];dmb ish;
        {c('r1', AF_WORKING)}ldr r1,[r1];cmp r1,#0;beq out;
        movs r1,#1;str r1,[r8,#{ARMED_OFFSET}];
        out:add sp,#12;pop {{r0-r8,r12,lr}};
        push {{r4,r5,r6,lr}};mov r5,r1;mov r4,r2;movs r2,#0xF0;
        ldr.w pc,={RETURN | 1};
    '''


def add(plan):
    control = plan.features['tracking3d_control']
    choice = int(control['choice'], 16)
    get = int(control['functions']['trk3d_get'], 16)
    skin_latch = getattr(plan, 'skin_latch', None)
    entry, code = plan.assemble(cave_source(choice, get, skin_latch), 384)
    plan.edit(SITE, jump(SITE, entry, len(STOCK)), '3D tracking: detection result writer', STOCK)
    plan.features['tracking3d'] = dict(
        revision=7, site=hex(SITE), area_mode=hex(AREA_MODE),
        detection_keys=[hex(k) for k in DETECT_KEYS],
        requires='Auto-area AF (people) or (animals)',
        enter_tracking_mode=hex(ENTER_TRACKING_MODE),
        cave=hex(entry | 1), size=len(code), flag=hex(TOUCH_FLAG),
        settings_file='WL-3DTRK.CFG', default='off', camera_verified=False,
    )
