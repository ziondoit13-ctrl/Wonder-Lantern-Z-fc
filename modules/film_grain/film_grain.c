/* Film grain on the luma plane just before the stock JPEG encoder (Nikon Z fc C 1.81).
 *
 * Ported from Wonder Lantern Z30 / Z5 FILM (A52, MIT).
 * Built position-independent with no relocations; every ROM/RAM address below has
 * been verified by Capstone disassembly against Nikon Z fc C 1.81 (BASE = 0x10020000).
 */
#include <arm_acle.h>

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

struct call {
    const u32 *args;
    const u8 *ctx;
    u32 site;
    u32 *state;
    const u8 *data;
};

enum { ST_STYLE = 0, ST_FD = 1, ST_STRENGTH = 2, ST_CODE = 3, ST_MS = 4, ST_COUNT = 5,
       ST_PAR = 6, ST_CALLS = 7, ST_SIZE = 8, ST_SITE = 9, ST_TEXT = 10, ST_WORDS = 16 };
enum { R_OK = 1, R_DESCRIPTOR = 3, R_MODE = 4, R_TRANSLATION = 5, R_MEMORY = 6 };

/* Verified Z fc C 1.81 return addresses of the five capture-context encode calls (CALL_SITES + 5). */
#define SITE_MAIN    0x100A621Fu   /* 0x100A621A + 5: JPEG main image */
#define SITE_SECOND  0x100A638Du   /* 0x100A6388 + 5: full-size image embedded in NEF */
#define SITE_PREV_A  0x100A65C9u   /* 0x100A65C4 + 5 */
#define SITE_PREV_B  0x100A6737u   /* 0x100A6732 + 5 */
#define SITE_PREV_C  0x100A68D3u   /* 0x100A68CE + 5 */

/* Verified Z fc C 1.81 capture info offsets (KIND_OFFSET = 0x220, -8 vs Z30). */
#define INFO_FIELD         0x3A4u
#define MAIN_PLANE_FIELD   0x30Cu
#define SECOND_PLANE_FIELD 0x310u
#define OUT_BLOCK_FIELD    0x320u
#define PREV_B_DONE_OFFSET 0x14u
#define PREV_C_DONE_OFFSET 0x18u
#define KIND_OFFSET        0x220u
#define KIND_RAW_JPEG 0u
#define KIND_RAW      1u
#define KIND_JPEG     3u
#define MS_CLOCK     (*(volatile u32 *)0xC18EBB60u)
/* Verified Z fc C 1.81 Thumb cache maintenance routines (r0=addr, r1=len). */
#define CACHE_CLEAN_INVALIDATE ((void (*)(void *, u32))0x1020449Du)
#define CACHE_CLEAN            ((void (*)(void *, u32))0x1020442Du)

#define STRENGTHS     6u
#define FIELD_BYTES   65536u
#define LUT_BYTES     1024u
#define LUTS_OFFSET   (2u * FIELD_BYTES)
#define SEED_ROW      0x9E3779B1u
#define SEED_COLUMN   0x85EBCA6Bu

static inline __attribute__((always_inline)) u32 hash32(u32 v)
{
    v ^= v >> 16;
    v *= 0x7FEB352Du;
    v ^= v >> 15;
    v *= 0x846CA68Bu;
    return v ^ (v >> 16);
}

static inline __attribute__((always_inline)) u32 odd_bytes(u32 v)
{
    u32 out;
    __asm__("uxtb16 %0, %1, ror #8" : "=r"(out) : "r"(v));
    return out;
}

static inline __attribute__((always_inline)) u32 grain_word(u32 v, u32 n, const u8 *lut)
{
    u32 step = lut[__usad8(v, 0u)];
    /* For noise in 1..63 and step in 0..20, each 16-bit lane stays
       within 0..65535. Its high byte is 128 + ((noise - 32) * step + 8) / 16
       rounded down. Flip bit 7 to make a signed delta for QADD8. */
    u32 scaled = step << 4;
    u32 bias = 0x80808080u - step * 0x02000200u;
    u32 even = odd_bytes(__uxtb16(n) * scaled + bias);
    u32 odd = (odd_bytes(n) * scaled + bias) & 0xFF00FF00u;
    u32 delta = (even | odd) ^ 0x80808080u;
    return (u32)__qadd8((int)(v ^ 0x80808080u), (int)delta) ^ 0x80808080u;
}

static void grain_rows(u8 *luma, u32 pitch, u32 words, u32 rows, u32 seed,
                       const u8 *field, const u8 *lut, u32 maintain)
{
    u32 block[8];
    for (u32 y = 0; y < rows; ++y) {
        u32 *row = (u32 *)(luma + y * pitch);
        const u32 *tile = (const u32 *)field;
        u32 offset = 0u;
        if (maintain)
            CACHE_CLEAN_INVALIDATE(row, 4u * words);
        for (u32 x = 0; x < words; x += 8u) {
            if (!(x & 63u)) {
                u32 phase = hash32(seed ^ ((y >> 8) * SEED_ROW) ^ (x * SEED_COLUMN));
                tile = (const u32 *)(field + (((y + (phase >> 8)) & 255u) << 8));
                offset = phase & 56u;
            }
            const u32 *noise = tile + ((x + offset) & 63u);
            u32 *p = row + x;
            if (x + 8u <= words) {
                __asm__ volatile ("ldmia %0, {r2-r8, r12}\n\tstmia %1, {r2-r8, r12}"
                                  :: "r"(p), "r"(block) : "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r12", "memory");
                for (u32 i = 0; i < 8u; ++i)
                    block[i] = grain_word(block[i], noise[i], lut);
                __asm__ volatile ("ldmia %1, {r2-r8, r12}\n\tstmia %0, {r2-r8, r12}"
                                  :: "r"(p), "r"(block) : "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r12", "memory");
            } else {
                for (u32 i = 0; x + i < words; ++i)
                    p[i] = grain_word(p[i], noise[i], lut);
            }
        }
        if (maintain)
            CACHE_CLEAN(row, 4u * words);
    }
}

#include "../photo_plane.h"

static char *put_number(char *out, u32 value)
{
    char digits[10];
    u32 n = 0;
    do {
        digits[n++] = (char)('0' + value % 10u);
        value /= 10u;
    } while (value && n < 10u);
    while (n)
        *out++ = digits[--n];
    return out;
}

static void report(u32 *st, u32 code, u32 ms, u32 cached)
{
    char *text = (char *)(st + ST_TEXT), *out = text;
    st[ST_CODE] = code;
    if (code == R_OK) {
        st[ST_MS] = ms;
        st[ST_COUNT] += 1u;
        out = put_number(out, ms);
        *out++ = ' '; *out++ = 'm'; *out++ = 's'; *out++ = ' ';
        *out++ = cached ? 'c' : 'n';
        *out++ = ' '; *out++ = '#';
        out = put_number(out, st[ST_COUNT]);
    } else {
        *out++ = 's'; *out++ = 'k'; *out++ = 'i'; *out++ = 'p'; *out++ = ' ';
        out = put_number(out, code);
    }
    *out = 0;
}

__attribute__((section(".text.entry"))) u32 film_grain(const struct call *c)
{
    u32 *st = c->state;
    u32 style = st[ST_STYLE];
    if (style < 1u || style > 2u)
        return 0u;
    u32 code = st[ST_STRENGTH];
    u32 strength = (code < STRENGTHS ? code + 2u : 2u) % STRENGTHS + 1u;
    const u8 *info = *(const u8 *const *)(c->ctx + INFO_FIELD);
    if (!info)
        return 0u;
    u32 kind = info[KIND_OFFSET], site = c->site, preview = 0u, secondary_full = 0u;
    if (site == SITE_MAIN) {
        if (kind != KIND_JPEG && kind != KIND_RAW_JPEG)
            return 0u;
    } else if (site == SITE_SECOND) {
        if (kind == KIND_RAW_JPEG) {
            u32 second_p = *(const u32 *)(c->ctx + SECOND_PLANE_FIELD);
            u32 main_p = *(const u32 *)(c->ctx + MAIN_PLANE_FIELD);
            if (!second_p || second_p == main_p)
                return 0u;
            secondary_full = 1u;
        } else if (kind != KIND_RAW) {
            return 0u;
        }
    } else if (site == SITE_PREV_A) {
        if (kind != KIND_JPEG && kind != KIND_RAW_JPEG)
            return 0u;
        preview = 1u;
    } else if (site == SITE_PREV_B || site == SITE_PREV_C) {
        if (kind != KIND_JPEG && kind != KIND_RAW_JPEG && kind != KIND_RAW)
            return 0u;
        if (kind == KIND_RAW_JPEG) {
            const u8 *out = *(const u8 *const *)(c->ctx + OUT_BLOCK_FIELD);
            u32 done_off = (site == SITE_PREV_B) ? PREV_B_DONE_OFFSET : PREV_C_DONE_OFFSET;
            if (out && *(const u32 *)(out + done_off))
                return 0u;
        }
        preview = 1u;
    } else {
        return 0u;
    }
    u32 begin = MS_CLOCK;
    u32 calls = st[ST_CALLS] += 1u;
    const volatile u8 *d = (const volatile u8 *)c->args[0];
    u32 result = R_DESCRIPTOR, cached = 0u, par = 0u;
    if (d) {
        u32 format = d[0];
        u32 pitch = d[2] | (u32)d[3] << 8;
        u32 width = d[10] | (u32)d[11] << 8;
        u32 rows = d[12] | (u32)d[13] << 8;
        u32 yb = d[20] | (u32)d[21] << 8 | (u32)d[22] << 16 | (u32)d[23] << 24;
        u32 cb = d[24] | (u32)d[25] << 8 | (u32)d[26] << 16 | (u32)d[27] << 24;
        u32 end = yb + (rows - 1u) * pitch + width;
        if (!preview && !secondary_full) {
            st[ST_SIZE] = width | rows << 16;
            st[ST_SITE] = site;
        }
        if ((format == 1u || format == 2u) && width >= 16u && rows >= 8u && width <= 8192u && rows <= 8192u &&
            pitch >= width && yb && !((yb | pitch | width) & 3u) && end > yb &&
            separate_planes(d, format, rows, width, yb, end, cb)) {
            u32 pages = check_pages(yb, end, &par);
            if (!pages) {
                result = R_MODE;
            } else if (pages == 0x100u) {
                result = R_TRANSLATION;
            } else if (pages == 0x200u) {
                result = R_MEMORY;
            } else {
                cached = pages == 2u;
                u32 lut = LUTS_OFFSET + (((style - 1u) * STRENGTHS + strength - 1u) * 2u + preview) * LUT_BYTES;
                u32 seed = (MS_CLOCK ^ yb ^ (calls * SEED_ROW)) | 1u;
                grain_rows((u8 *)yb, pitch, width / 4u, rows, seed,
                           c->data + (style - 1u) * FIELD_BYTES, c->data + lut, cached);
                result = R_OK;
            }
        }
    }
    if (!preview && !secondary_full) {
        st[ST_PAR] = par;
        report(st, result, MS_CLOCK - begin, cached);
    }
    return result;
}
