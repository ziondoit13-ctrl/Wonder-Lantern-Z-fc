"""Native Nikon Z fc C 1.81 shutter-sound routines: WAV load/validation, DAC playback hooks."""
from ...assembly import constant, invoke
from ...platform import profile as camera_profile
from ..menu.layout import *

_P = camera_profile.get()
MEMSET = _P.natives['memset']
MEMCPY_ARM = _P.exports['libc.memcpy_arm']
SET_PATH = _P.natives['set_path']
OPEN = _P.natives['open']
READ = _P.natives['read']
CLOSE = _P.natives['close']
FD_CLOSE = _P.natives['fd_close']
HEAP_ALLOC = _P.natives['pool_alloc']
HEAP_FREE = _P.natives['pool_free']
CACHE_CLEAN = _P.natives['cache_clean']
CACHE_CLEAN_INVALIDATE = _P.natives['cache_clean_invalidate']

# Verified Z fc C 1.81 audio engine & shutter-state symbols
AUDIO_STATE = 0xC21C0368
AUDIO_TABLE = 0x115E9BCC
AUDIO_CFG_SEND = 0x1006B540
AUDIO_DATA_SEND = 0x1006B6FE
AUDIO_CONFIG_RESUME = 0x1006BE37
AUDIO_DATA_RESUME = 0x1006BDE5
AUDIO_CB_FN = 0x101DB79F
AUDIO_STOP_FN = 0x101DB9CC
AUDIO_QUEUE_SEND = 0x10096D38
AUDIO_BUSY_FLAG = 0xC1889048
SETTING_QUERY = 0x10198112
KEY_MOVIE_MODE = 0x188C
KEY_SILENT_PHOTO = 0x46C            # Verified at Z fc 0x1010AD32 (SettingDataService_GearJudment.c:0x272)
SHOT_RETURN = 0x10072527            # Target of displaced `b 0x10072526` at 0x100725D2
WAV_BUF_SIZE = PCM_OFFSET - WAV_OFFSET
MAX_WAV = MAX_DATA + 44
if WAV_BUF_SIZE < MAX_WAV + 1 or PCM_OFFSET % 4:
    raise ValueError('WAV input needs an extra byte for the EOF probe and aligned stereo output')
if any(level % 25 or not 0 < level <= 375 for level in VOLUME_LEVELS) or len(VOLUME_LEVELS) > 8:
    raise ValueError('Volume levels must be multiples of 25% up to 375%')
VOLUME_QUARTERS = sum((level // 25) << (4 * code) for code, level in enumerate(VOLUME_LEVELS))


def volume_factor(state='r4'):
    """r3 = gain in quarters for the state's volume code (out of range = 100%); uses r1."""
    return f"""ldr r3,[{state},#{VOLUME}]; cmp r3,#{len(VOLUME_LEVELS) - 1}; bls volume_ok; movs r3,#0;
            volume_ok: lsls r3,r3,#2; {constant('r1', VOLUME_QUARTERS)} lsr r3,r1,r3; and r3,r3,#15;"""


def audio_code(addresses, path_table, anchor_table):
    codes = {}
    c = constant
    call = lambda name: invoke(addresses[name])
    native = lambda address: invoke(address, thumb=address != MEMCPY_ARM)

    def guard(else_label):
        return f"""{c('r0', AUDIO_STATE)} ldrb r1,[r0,#28]; cmp r1,#18; bne {else_label};
            ldr r1,[r0,#32]; {c('r2', addresses['complete'] | 1)} cmp r1,r2; bne {else_label};
            {call('get')} cmp r0,#0; beq {else_label}; ldr r1,[r0,#{LENGTH}]; cmp r1,#0; beq {else_label};"""

    codes['validate'] = f"""
            push {{r4,lr}}; cmp r1,#46; blo bad;
            {c('r2', MAX_WAV)} cmp r1,r2; bhi bad;
            ldr r2,[r0]; {c('r3', 0x46464952)} cmp r2,r3; bne bad;
            ldr r2,[r0,#4]; adds r2,#8; cmp r2,r1; bne bad;
            ldr r2,[r0,#8]; {c('r3', 0x45564157)} cmp r2,r3; bne bad;
            ldr r2,[r0,#12]; {c('r3', 0x20746d66)} cmp r2,r3; bne bad;
            ldr r2,[r0,#16]; cmp r2,#16; bne bad;
            ldr r2,[r0,#20]; {c('r3', 0x00010001)} cmp r2,r3; bne bad;
            ldr r2,[r0,#24]; {c('r3', 8000)} cmp r2,r3; bne bad;
            ldr r2,[r0,#28]; {c('r3', 16000)} cmp r2,r3; bne bad;
            ldr r2,[r0,#32]; {c('r3', 0x00100002)} cmp r2,r3; bne bad;
            ldr r2,[r0,#36]; {c('r3', 0x61746164)} cmp r2,r3; bne bad;
            ldr r4,[r0,#40]; cmp r4,#0; beq bad; tst r4,#1; bne bad;
            {c('r2', MAX_DATA)} cmp r4,r2; bhi bad;
            add r2,r4,#44; cmp r2,r1; bne bad; mov r0,r4; pop {{r4,pc}};
            bad: movs r0,#0; pop {{r4,pc}};
        """

    # Emit six stereo frames per mono sample. Build the interpolated
    # numerator by addition and preserve signed division before gain.
    stereo = """
            ssat r12,#16,r12,asr #2; bfi r12,r12,#16,#16;
            str r12,[r1],#4;
        """
    step = "adds r2,r2,r7; sdiv r12,r2,r6; mul r12,r12,r3;" + stereo
    codes['convert'] = f"""
            cmp r2,#2; blo bad; tst r2,#1; bne bad;
            movw r12,#{MAX_DATA}; cmp r2,r12; bhi bad;
            push {{r4-r7,lr}}; mov r4,r0; lsrs r5,r2,#1; movs r6,#6;
            add r0,r2,r2,lsl #1; lsls r0,r0,#2;
            outer: ldrsh r2,[r4],#2; movs r7,#0; subs r5,#1; beq last;
            ldrsh r7,[r4]; subs r7,r7,r2;
            last: mul r12,r2,r3; {stereo}
            muls r2,r6,r2; {step * 5}
            cmp r5,#0; bne outer; pop {{r4-r7,pc}};
            bad: movs r0,#0; bx lr;
        """

    codes['load'] = f"""
            push {{r4-r8,lr}}; sub sp,#64; mov r7,r0; {call('get')} mov r4,r0;
            cmp r4,#0; beq failed; cmp r7,#4; bhi failed;
            add r0,r4,#{BUSY}; movs r1,#0; movs r2,#1; {call('cas')} cmp r0,#1; bne busy;
            ldr r0,[r4,#112]; cmp r0,#0; blt fd_clear; {native(FD_CLOSE)}
            cmp r0,#0; bne close_failed; mvn r0,#0; str r0,[r4,#112];
            fd_clear: mov r0,sp; movs r1,#48; {native(MEMSET)}
            mvn r0,#0; str r0,[sp,#8]; {c('r0', path_table)} ldr r1,[r0,r7,lsl #2];
            mov r0,sp; {native(SET_PATH)} mov r0,sp; movs r1,#0; movs r2,#0; {native(OPEN)}
            {c('r1', SUCCESS)} cmp r0,r1; bne open_failed;
            ldr r8,[sp,#8]; movs r0,#0; str r0,[r4,#{WAV_READY}];
            add r0,r4,#{WAV_OFFSET}; {c('r1', WAV_BUF_SIZE)} {native(CACHE_CLEAN_INVALIDATE)}
            movs r5,#0;
            read_loop: {c('r2', MAX_WAV + 1)} subs r2,r2,r5; beq read_end;
            movs r0,#0; str r0,[sp,#48];
            mov r0,sp; add r1,r4,#{WAV_OFFSET}; add r1,r1,r5; add r3,sp,#48; {native(READ)}
            mov r6,r0; {c('r1', SUCCESS)} cmp r6,r1; bne read_end;
            ldr r0,[sp,#48]; cmp r0,#0; beq read_end;
            movw r1,#{MAX_WAV + 1}; subs r1,r1,r5; cmp r0,r1; bls read_ok;
            movs r6,#0; b read_end;
            read_ok: add r5,r5,r0; b read_loop;
            read_end: mov r0,sp; {native(CLOSE)} {c('r1', SUCCESS)} cmp r0,r1; beq closed;
            mov r0,r8; {native(FD_CLOSE)} cmp r0,#0; beq closed;
            str r8,[r4,#112]; b close_failed;
            closed: {c('r1', SUCCESS)} cmp r6,r1; bne read_failed;
            add r0,r4,#{WAV_OFFSET}; {c('r1', WAV_BUF_SIZE)} {native(CACHE_CLEAN_INVALIDATE)}
            add r0,r4,#{WAV_OFFSET}; mov r1,r5; {call('validate')} cmp r0,#0; beq invalid;
            mov r2,r0; {volume_factor()} add r0,r4,#{WAV_OFFSET + 44}; {c('r1', PCM_OFFSET)} add r1,r4,r1; {call('convert')}
            mov r5,r0; {c('r0', PCM_OFFSET)} add r0,r4,r0; mov r1,r5; {native(CACHE_CLEAN)}
            str r5,[r4,#{LENGTH}]; str r7,[r4,#{SELECTED}]; movs r0,#1; str r0,[r4,#{WAV_READY}]; movs r0,#0; str r0,[r4,#{RESULT}];
            dmb ish; str r0,[r4,#{BUSY}]; movs r0,#1; b done;
            open_failed: ldr r8,[sp,#8]; cmp r8,#0; blt missing;
            mov r0,sp; {native(CLOSE)} {c('r1', SUCCESS)} cmp r0,r1; beq missing;
            str r8,[r4,#112]; b close_failed;
            missing: movs r5,#1; b unlock;
            read_failed: movs r5,#2; b unlock;
            invalid: movs r5,#3; b unlock;
            close_failed: movs r5,#4;
            unlock: str r5,[r4,#{RESULT}]; movs r0,#0; dmb ish; str r0,[r4,#{BUSY}]; b done;
            busy: movs r0,#5; str r0,[r4,#{RESULT}];
            failed: movs r0,#0;
            done: add sp,#64; pop {{r4-r8,pc}};
        """

    codes['rescale'] = f"""
            push {{r4-r6,lr}}; {call('get')} mov r4,r0; cmp r4,#0; beq failed;
            ldr r0,[r4,#{LENGTH}]; cmp r0,#0; beq ok;
            ldr r0,[r4,#{WAV_READY}]; cmp r0,#1; bne reload;
            add r0,r4,#{BUSY}; movs r1,#0; movs r2,#1; {call('cas')} cmp r0,#1; bne busy;
            ldr r0,[r4,#{WAV_READY}]; cmp r0,#1; bne stale;
            add r0,r4,#{WAV_OFFSET}; ldr r1,[r0,#40]; adds r1,#44;
            {call('validate')} cmp r0,#0; beq stale;
            mov r2,r0; add r0,r2,r2,lsl #1; lsls r0,r0,#2;
            ldr r1,[r4,#{LENGTH}]; cmp r0,r1; bne stale;
            {volume_factor()} add r0,r4,#{WAV_OFFSET + 44}; {c('r1', PCM_OFFSET)} add r1,r4,r1; {call('convert')}
            mov r5,r0; {c('r0', PCM_OFFSET)} add r0,r4,r0; mov r1,r5; {native(CACHE_CLEAN)}
            movs r0,#0; dmb ish; str r0,[r4,#{BUSY}];
            ok: movs r0,#0; str r0,[r4,#{RESULT}]; movs r0,#1; pop {{r4-r6,pc}};
            stale: movs r0,#0; dmb ish; str r0,[r4,#{BUSY}];
            reload: ldr r0,[r4,#{SELECTED}]; {call('load')} pop {{r4-r6,pc}};
            busy: movs r0,#5; str r0,[r4,#{RESULT}];
            failed: movs r0,#0; pop {{r4-r6,pc}};
        """

    codes['start'] = f"""
            push {{r4-r8,lr}}; mov r4,r0;
            movs r0,#12; movs r1,#0; {native(HEAP_ALLOC)} mov r5,r0; cmp r5,#0; beq failure;
            movs r0,#36; movs r1,#0; {native(HEAP_ALLOC)} mov r6,r0; cmp r6,#0; beq free_job;
            mov r0,r6; movs r1,#36; {native(MEMSET)}
            movs r0,#1; str r0,[r6]; str r0,[r6,#24]; movs r0,#31; strb r0,[r6,#4];
            movs r0,#18; strb r0,[r6,#28]; {c('r0', addresses['complete'] | 1)} str r0,[r6,#32];
            str r6,[r5]; {c('r0', AUDIO_CB_FN)} str r0,[r5,#4]; movs r0,#0; str r0,[r5,#8];
            {c('r0', 0x0418001E)} mov r1,r5; {native(AUDIO_QUEUE_SEND)} cmp r0,#0; beq free_record;
            movs r0,#0; str r0,[r4,#{RESULT}]; movs r0,#1; pop {{r4-r8,pc}};
            free_record: mov r0,r6; {native(HEAP_FREE)}
            free_job: mov r0,r5; {native(HEAP_FREE)}
            failure: movs r0,#6; str r0,[r4,#{RESULT}]; movs r0,#0;
            str r0,[r4,#{PENDING}]; dmb ish; str r0,[r4,#{BUSY}]; pop {{r4-r8,pc}};
        """

    codes['stop'] = f"""
            push {{r4,lr}}; mov r4,r0;
            add r0,r4,#{BUSY}; movs r1,#3; movs r2,#4; {call('cas')} cmp r0,#1; bne done;
            {native(AUDIO_STOP_FN)} cmp r0,#0; bne done;
            movs r0,#3; dmb ish; str r0,[r4,#{BUSY}]; movs r0,#0;
            done: pop {{r4,pc}};
        """

    codes['trigger'] = f"""
            push {{r4-r6,lr}}; {call('ensure')} mov r4,r0; cmp r4,#0; beq no;
            ldr r0,[r4,#{ENABLED}]; cmp r0,#1; bne no;
            ldr r0,[r4,#{LENGTH}]; cmp r0,#0; beq no;
            {c('r0', KEY_MOVIE_MODE)} {native(SETTING_QUERY)} cmp r0,#0; bne no;
            {c('r0', KEY_SILENT_PHOTO)} {native(SETTING_QUERY)} cmp r0,#1; bne no;
            ldr r0,[r4,#{BUSY}]; cmp r0,#1; beq no;
            cmp r0,#0; bne pending;
            {c('r0', AUDIO_BUSY_FLAG)} ldrb r0,[r0]; cmp r0,#0; bne no;
            add r0,r4,#{BUSY}; movs r1,#0; movs r2,#2; {call('cas')} cmp r0,#1; bne no;
            mov r0,r4; {call('start')} b done;
            pending: cmp r0,#4; bhi no;
            movs r0,#1; str r0,[r4,#{PENDING}]; mov r0,r4; {call('stop')} b done;
            no: movs r0,#0; done: pop {{r4-r6,pc}};
        """

    codes['complete'] = f"""
            push {{r4-r6,lr}}; mov r5,r0; mov r6,r1; {call('get')} mov r4,r0;
            cmp r4,#0; beq done; {c('r0', 0x04180022)} cmp r5,r0; beq started;
            adds r0,#1; cmp r5,r0; bne done;
            ldr r0,[r6,#4]; cmp r0,#0; bne failed;
            ldr r0,[r4,#{PENDING}]; cmp r0,#1; bne idle;
            ldr r0,[r4,#{ENABLED}]; cmp r0,#1; bne idle;
            movs r0,#0; str r0,[r4,#{PENDING}]; movs r0,#2; str r0,[r4,#{BUSY}];
            mov r0,r4; {call('start')} b done;
            failed: movs r0,#7; str r0,[r4,#{RESULT}];
            idle: movs r0,#0; str r0,[r4,#{PENDING}]; dmb ish; str r0,[r4,#{BUSY}]; b done;
            started: ldr r0,[r6,#4]; cmp r0,#0; bne done;
            movs r0,#3; dmb ish; str r0,[r4,#{BUSY}];
            ldr r0,[r4,#{PENDING}]; cmp r0,#1; bne done; mov r0,r4; {call('stop')}
            done: movs r0,#1; pop {{r4-r6,pc}};
        """

    codes['config'] = f"""
            push {{r0-r4,lr}}; {guard('stock')}
            ldr r1,[r0,#{LENGTH}]; {c('r0', 0x01010502)} str r0,[sp]; str r1,[sp,#4];
            movs r0,#0; str r0,[sp,#8]; mov r0,sp; {native(AUDIO_CFG_SEND)}
            add sp,#4; pop {{r1-r4,pc}};
            stock: pop {{r0-r4,lr}}; push {{r1-r3,lr}}; {c('r2', AUDIO_STATE)} movs r3,#2;
            {c('r1', AUDIO_TABLE)} strb r3,[sp];
            .balign 4; ldr.w pc,[pc,#0]; .word {AUDIO_CONFIG_RESUME};
        """

    codes['data'] = f"""
            push {{r0-r4,lr}}; sub sp,#24; {guard('stock')}
            {c('r1', PCM_OFFSET)} add r1,r0,r1; str r1,[sp]; ldr r1,[r0,#{LENGTH}]; str r1,[sp,#4];
            movs r1,#1; str r1,[sp,#8]; movs r1,#0; str r1,[sp,#12]; str r1,[sp,#16]; str r1,[sp,#20];
            ldr r1,[sp,#24]; mov r0,sp; {native(AUDIO_DATA_SEND)}
            add sp,#28; pop {{r1-r4,pc}};
            stock: add sp,#24; pop {{r0-r4,lr}}; push {{r4-r6,lr}};
            {c('r4', AUDIO_STATE)} mov r6,r0; {c('r5', AUDIO_TABLE)}
            .balign 4; ldr.w pc,[pc,#0]; .word {AUDIO_DATA_RESUME};
        """

    # Z fc 0x100725CA (10B, mod4=2) displaces `ldr r0,[pc,#0x1b0]; mov r1,sp; adds r0,#3; blx r2; b 0x10072526`
    codes['shot'] = f"""
            {c('r0', 0x04190001)} mov r1,sp; adds r0,#3; blx r2;
            push {{r0-r3,r12,lr}}; mrs r0,apsr; push {{r0,r1}};
            {call('trigger')} pop {{r0,r1}}; msr apsr_nzcvq,r0;
            pop {{r0-r3,r12,lr}}; {c('lr', SHOT_RETURN)}
            .balign 4; ldr.w pc,[pc,#0]; .word {SHOT_RETURN};
        """
    return codes
