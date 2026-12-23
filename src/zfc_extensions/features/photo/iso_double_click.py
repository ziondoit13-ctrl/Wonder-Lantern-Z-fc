"""Auto ISO on / off by a fast double-press of the body Fn button on Nikon Z fc C 1.81.

Verified Z fc C 1.81 addresses & keys:
- Switch dequeue: 0x102EEB92 (lock 0x1021A236 on 0xC20075FC + 0x20, return 0x102EEB9E)
- Trigger switch: Z fc has a physical ISO dial instead of an ISO button (table 0x1073FF08[36]
  is unmapped 0x01); uses body Fn button (group 0 mask 0x00004000, +0x04 down, +0x0C changed)
- Settings: Photo Auto ISO = 0x40C (lock check 0x104BB60C(0x16, 0)), Movie M Auto ISO = 0xB0A
- UI state = 0xC182CF20 (0 = shooting), shoot mode = 0xC2016C84 + 0x40 (0 = photo, else movie)
"""
import re

from ...assembly import assemble, constant as c, invoke as n, jump
from .iso_double_click_ui import PHASE, PRESS_MS, RELEASE_MS

DEQUEUE = 0x102EEB92
DEQUEUE_EXPECTED = bytes.fromhex('70b5' '0446' '7348' '2030' '2bf74cfb')
DEQUEUE_LITERAL, DEQUEUE_R0 = ((DEQUEUE + 4 + 4) & ~3) + 0x1CC, 0xC20075FC
DEQUEUE_LOCK, DEQUEUE_RETURN = 0x1021A236, 0x102EEB9E

# Nikon Z fc body Fn button (switch table 0x1073FF08[9]: group 0 mask 0x00004000, action 0x0B)
BTN_MASK = 0x00004000
DOWN, CHANGED = 0x04, 0x0C
DIALS = (0x54, 0x58, 0x5C, 0x60)
LAST_DOWN = 28
TAP_MS, PAIR_MS = 300, 500
MS_CLOCK = 0xC18EBB60
UI_SERVICE_PHASE = 0xC18233E4
CREATE_AFTER_MS = 3000
UI_STATE = 0xC182CF20
SHOOT_STATE = 0xC2016C84  # byte +0x40: 0 photo, else movie
GET, SET = 0x1045D964, 0x1045D970
LOCKED = 0x104BB60C
AUTO_ISO_ITEM = 0x16
PHOTO_AUTO_ISO, MOVIE_AUTO_ISO = 0x40C, 0xB0A


def gesture_source(get, choice):
    """Phase 1 waits for another press. Phase 2 commits only on a short release.

    Timings are unsigned differences between clock samples, including timer wrap.
    Any dial movement, other button or departure from the shooting UI cancels.
    """
    return f'''
        push {{r4-r8, lr}}; mov r4, r0;
        ldr r0, [r4]; cmp r0, #1; beq done;
        {n(get)} cmp r0, #0; bne have;
        {c('r0', MS_CLOCK)} ldr r0, [r0]; {c('r1', CREATE_AFTER_MS)} cmp r0, r1; blo done;
        {c('r0', UI_SERVICE_PHASE)} ldrb r0, [r0]; cmp r0, #0; beq done;
        {n(choice)} {n(get)} cmp r0, #0; beq done;
        have: mov r5, r0;
        ldr r0, [r5]; cmp r0, #0; bne done;
        ldr r7, [r4, #{DOWN}]; and r7, r7, #{BTN_MASK};
        ldr r8, [r5, #{LAST_DOWN}]; str r7, [r5, #{LAST_DOWN}];
        ldr r0, [r5, #{PHASE}]; orrs r0, r7; orrs r0, r8; beq done;
        {c('r0', MS_CLOCK)} ldr r6, [r0];
        {c('r0', UI_STATE)} ldrb r0, [r0]; cmp r0, #0; bne cancel;
        ldr r0, [r4, #{DIALS[0]}]; ldr r1, [r4, #{DIALS[1]}]; orrs r0, r1;
        ldr r1, [r4, #{DIALS[2]}]; orrs r0, r1; ldr r1, [r4, #{DIALS[3]}]; orrs r0, r1;
        ldr r1, [r4, #{CHANGED}]; bic r2, r1, #{BTN_MASK}; orrs r0, r2;
        bne cancel;
        cmp r7, #0; beq up;
        cmp r8, #0; bne done;
        ldr r0, [r5, #{PHASE}]; cmp r0, #1; bne first;
        ldr r0, [r5, #{PRESS_MS}]; subs r0, r6, r0; cmp r0, #{PAIR_MS}; bhi first;
        movs r0, #2; b remember;
        first: movs r0, #1;
        remember: str r0, [r5, #{PHASE}]; str r6, [r5, #{PRESS_MS}]; b done;
        up: cmp r8, #0; beq done;
        str r6, [r5, #{RELEASE_MS}];
        ldr r0, [r5, #{PRESS_MS}]; subs r0, r6, r0; cmp r0, #{TAP_MS}; bhi cancel;
        ldr r0, [r5, #{PHASE}]; cmp r0, #2; bne done;
        movs r0, #0; str r0, [r5, #{PHASE}];
        {c('r0', SHOOT_STATE)} ldrb r0, [r0, #0x40]; movw r7, #{MOVIE_AUTO_ISO}; cmp r0, #0; bne flip;
        movs r0, #{AUTO_ISO_ITEM}; movs r1, #0; {n(LOCKED)} cmp r0, #0; bne done;
        movw r7, #{PHOTO_AUTO_ISO};
        flip: mov r0, r7; {n(GET)} movs r1, #0; cmp r0, #1; bhi done; beq write; movs r1, #1;
        write:
        mov r0, r7; {n(SET)} b done;
        cancel: movs r0, #0; str r0, [r5, #{PHASE}];
        done: pop {{r4-r8, pc}};
    '''


def add(plan):
    get, choice = getattr(plan, 'isodbl_get', None), getattr(plan, 'isodbl_choice', None)
    if not get or not choice:
        raise ValueError('iso-double-click needs its menu page (the menu framework)')
    if plan.image.read(DEQUEUE, len(DEQUEUE_EXPECTED)) != DEQUEUE_EXPECTED:
        raise ValueError('Unexpected Z fc stock switch-message dequeue')
    if plan.image.words(DEQUEUE_LITERAL, 1)[0] != DEQUEUE_R0:
        raise ValueError('Z fc switch-message dequeue does not lock 0xC20075FC + 0x20')
    gesture = plan.alloc(bytes(384))
    plan.put(gesture, assemble(re.sub(r'/\*.*?\*/', '', gesture_source(get, choice), flags=re.S), gesture, 384))
    wrapper = plan.alloc(bytes(96))
    plan.put(wrapper, assemble(f'''
        push {{r4, lr}}; mov r4, r0; bl stock;
        cbnz r4, out; cbz r0, out;
        push {{r0, r1}}; {n(gesture)} pop {{r0, r1}};
        out: pop {{r4, pc}};
        stock: push {{r4, r5, r6, lr}}; mov r4, r0; {c('r0', DEQUEUE_R0)} adds r0, #0x20;
        {n(DEQUEUE_LOCK)} ldr.w pc, ={DEQUEUE_RETURN | 1};
    ''', wrapper, 96))
    plan.edit(DEQUEUE, jump(DEQUEUE, wrapper, len(DEQUEUE_EXPECTED)),
              'Fn double press: toggle Auto ISO from switch-message dequeue', DEQUEUE_EXPECTED)
    plan.features['iso_double_click'] = dict(
        dequeue_hook=hex(DEQUEUE), wrapper=hex(wrapper), gesture=hex(gesture),
        trigger_switch='Z fc Fn button: group 0 mask 0x00004000 (+0x04 down, +0x0C changed)',
        dials='+0x54..+0x60', tap_ms=TAP_MS, pair_ms=PAIR_MS,
        setting_ids=dict(photo=hex(PHOTO_AUTO_ISO), movie_m=hex(MOVIE_AUTO_ISO)),
        photo_lock_check=f'{LOCKED:#x}({AUTO_ISO_ITEM:#x}, 0)', shooting_screen_only=True,
        settings_file='ZFC/WL.CFG (tag WID1)', default='Enable (Fn x2)', camera_verified=False,
    )
    return wrapper
