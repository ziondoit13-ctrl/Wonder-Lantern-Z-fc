/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 *
 * Soft focus (White Mist / Black Mist) on the luma plane before the stock JPEG
 * encoder (Z fc C 1.81).
 *
 * Algorithm ported bit-for-bit from WonderLantern Z5 soft_focus/soft_core.h
 * (B109-B110). Host reference: zfc_extensions.host.soft_focus.soft_plane.
 * Built position-independent with no relocations or GOT/PLT.
 */

#include <arm_acle.h>

typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef unsigned char u8;

struct call {
    const u32 *args;   /* stock encode argument block; args[0] = image descriptor */
    const u8 *ctx;     /* capture context (r4) */
    u32 site;          /* return address of the encode call (site + 5) */
    u32 *state;        /* this page's words in the extension menu state */
};

/* State words (features/photo/soft_focus_ui.py lays them out). */
enum {
    ST_STYLE = 0,      /* 0 OFF, 1 White Mist, 2 Black Mist */
    ST_FD = 1,         /* settings fd */
    ST_LEVEL = 2,      /* 0 Low, 1 Mid, 2 Strong */
    ST_CODE = 3,       /* last result code */
    ST_MS = 4,         /* last duration ms */
    ST_COUNT = 5,      /* applied count */
    ST_PAR = 6,        /* first page PAR */
    ST_CALLS = 7,      /* total capture calls */
    ST_SIZE = 8,       /* W | (H << 16) */
    ST_SITE = 9,       /* last main site */
    ST_WORDS = 16
};

enum { R_OK = 1, R_POOL = 2, R_DESCRIPTOR = 3, R_MODE = 4, R_TRANSLATION = 5, R_MEMORY = 6 };

#define SITE_MAIN    0x100A621Fu
#define SITE_SECOND  0x100A638Du
#define SITE_PREV_A  0x100A65C9u
#define SITE_PREV_B  0x100A6737u
#define SITE_PREV_C  0x100A68D3u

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

#define MS_CLOCK               (*(volatile u32 *)0xC18EBB60u)
#define RTOS_SLEEP             ((void (*)(u32))0x10217027u)
#define CACHE_CLEAN_INVALIDATE ((void (*)(void *, u32))0x1020449Du)
#define CACHE_CLEAN            ((void (*)(void *, u32))0x1020442Du)

#include "../photo_scratch.h"


#define SOFT_T_HI     176
#define SOFT_GRID_MAX 76800u    /* 320 x 240 u16 */
#define SOFT_SIDE_MAX 512u
#define SOFT_W_MAX    6144u
#define SOFT_MEM      0x29000u  /* 164 KiB */
#define SOFT_SPANS    (SOFT_SIDE_MAX + 2u)

typedef struct {
    u16 i, j, fraction, count;
} soft_span;

_Static_assert(SOFT_GRID_MAX * 2u + SOFT_SIDE_MAX * 6u + 256u + SOFT_SPANS * sizeof(soft_span)
               + 31u + SOFT_W_MAX <= SOFT_MEM, "soft focus scratch layout");

typedef struct {
    u16 *grid, *rv;
    u32 *acc;
    soft_span *spans;
    u8 *row, *levels;
    u32 lb, passes, s, n, gw, gh, mode, k;
} soft_ctx;

static inline void copy_words_in(u32 *dst, const volatile u32 *src, u32 words)
{
    u32 i = 0u;
    for (; i + 8u <= words; i += 8u) {
        const volatile u32 *s = src + i;
        u32 *d = dst + i;
        __asm__ volatile ("ldmia %0, {r2-r8, r12}\n\tstmia %1, {r2-r8, r12}"
                          :: "r"(s), "r"(d) : "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r12", "memory");
    }
    for (; i < words; ++i) dst[i] = src[i];
}

static inline void copy_words_out(volatile u32 *dst, const u32 *src, u32 words)
{
    u32 i = 0u;
    for (; i + 8u <= words; i += 8u) {
        const u32 *s = src + i;
        volatile u32 *d = dst + i;
        __asm__ volatile ("ldmia %0, {r2-r8, r12}\n\tstmia %1, {r2-r8, r12}"
                          :: "r"(s), "r"(d) : "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r12", "memory");
    }
    for (; i < words; ++i) dst[i] = src[i];
}

#include "../photo_plane.h"

static void soft_plan(u32 W, u32 *lb, u32 *passes, u32 *s, u32 *n)
{
    u32 l = 5u;
    while (l && (W >> l) < 150u) --l;
    u32 gw = W >> l, p = (gw * gw * 118u + (1u << 19)) >> 20;
    u32 B = 1u << l, st = B >> 3;
    if (!st) st = 1u;
    *lb = l; *passes = p ? p : 1u; *s = st; *n = B >= 8u ? 8u : B;
}

/* Work on full cells without per-sample bounds checks. Only the last
 * partial cell repeats its rightmost pixel. The row scratch is word aligned. */
static inline u32 soft_sample(const u8 *p, u32 step, const u8 *highlights)
{
    u32 sum = 0u;
    if (highlights) {
        #pragma GCC unroll 8
        for (u32 j = 0u; j < 8u; ++j)
            sum += highlights[p[j * step]];
    } else if (step == 1u) {
        const u32 *q = (const u32 *)p;
        sum = __usad8(q[0], 0u) + __usad8(q[1], 0u);
    } else {
        #pragma GCC unroll 8
        for (u32 j = 0u; j < 8u; ++j)
            sum += p[j * step];
    }
    return sum;
}

static void soft_acc(u32 *acc, const u8 *row, u32 W, u32 lb, u32 s, u32 n, const u8 *highlights)
{
    u32 full = W >> lb, g = 0u;
    if (n == 8u)
        for (; g < full; ++g)
            acc[g] += soft_sample(row + (g << lb) + (s >> 1), s, highlights);
    u32 gw = (W + (1u << lb) - 1u) >> lb;
    for (; g < gw; ++g) {
        u32 x = (g << lb) + (s >> 1), sum = 0u;
        for (u32 j = 0u; j < n; ++j, x += s) {
            u32 v = row[x < W ? x : W - 1u];
            sum += highlights ? highlights[v] : v;
        }
        acc[g] += sum;
    }
}

static u32 soft_cell(u32 *acc, u16 *grow, u32 gw, u32 n)
{
    u32 sh = 0u;
    while ((1u << sh) < n) ++sh;
    sh <<= 1;
    u32 any = 0u;
    for (u32 g = 0u; g < gw; ++g) {
        u32 value = (acc[g] << 4) >> sh;
        grow[g] = (u16)value;
        any |= value;
        acc[g] = 0u;
    }
    return any;
}

/* Keep the previous two original values in registers. This repeats the
 * edge sample and preserves the rounding after every horizontal and vertical pass. */
static inline __attribute__((always_inline)) void soft_blur_line(u16 *row, u32 count, u32 stride)
{
    u32 left = *row, mid = left;
    for (u32 i = 1u; i < count; ++i) {
        u32 right = row[stride];
        *row = (u16)((left + 2u * mid + right + 2u) >> 2);
        left = mid; mid = right;
        row += stride;
    }
    *row = (u16)((left + 3u * mid + 2u) >> 2);
}

static void soft_blur(u16 *g, u32 gw, u32 gh, u32 passes)
{
    for (u32 y = 0u; y < gh; ++y)
        for (u32 p = 0u; p < passes; ++p)
            soft_blur_line(g + y * gw, gw, 1u);
    for (u32 x = 0u; x < gw; ++x)
        for (u32 p = 0u; p < passes; ++p)
            soft_blur_line(g + x, gh, gw);
}

static u32 soft_coord(u32 v, u32 lb, u32 gn)
{
    s32 c = (s32)((((2u * v + 1u) << 7) >> lb)) - 128;
    if (c < 0) c = 0;
    u32 i = (u32)c >> 8, f = (u32)c & 255u;
    if (i >= gn - 1u) { i = gn - 1u; f = 0u; }
    return i | (f << 16);
}

static void soft_rowv(const u16 *g, u32 gw, u32 gh, u32 lb, u32 y, u16 *rv)
{
    u32 c = soft_coord(y, lb, gh), i = c & 0xFFFFu, f = c >> 16, j = i + 1u < gh ? i + 1u : gh - 1u;
    const u16 *a = g + i * gw, *b = g + j * gw;
    for (u32 x = 0u; x < gw; ++x) rv[x] = (u16)((a[x] * (256u - f) + b[x] * f) >> 8);
}

static inline __attribute__((always_inline)) void soft_run(u8 *p, u32 cnt, s32 acc, s32 dacc, u32 mode, s32 k)
{
    /* G is a rounded interpolation of Q4 luma in [0, 4080]. White
       mist is a convex blend, and for black mist k*G < 2^20, so neither
       expression can leave [0, 255]. Preserve the two rounding rules. */
    if (mode == 1u) {
        s32 keep = 4096 - 16 * k;
        for (u32 t = 0u; t < cnt; ++t, acc += dacc) {
            s32 G = acc >> 8;
            p[t] = (u8)((keep * p[t] + k * G + 2048) >> 12);
        }
    } else {
        if (!dacc && acc < 256) return;  /* No highlights in this run. */
        for (u32 t = 0u; t < cnt; ++t, acc += dacc) {
            s32 y = p[t], G = acc >> 8;
            p[t] = (u8)(y + ((k * G * (255 - y)) >> 20));
        }
    }
}

/* The horizontal interpolation intervals depend only on width. Build
 * once for all rows, including the clamped runs at the two borders. */
static u32 soft_spans(soft_span *out, u32 W, u32 gw, u32 lb)
{
    u32 st = 256u >> lb, sh = 8u - lb, n = 0u;
    for (u32 x = 0u; x < W;) {
        u32 c = soft_coord(x, lb, gw), i = c & 0xFFFFu, f = c >> 16, j = i + 1u;
        u32 cnt;
        if (j >= gw) { cnt = W - x; j = i; }
        else if (!f && (x + 1u >= W || soft_coord(x + 1u, lb, gw) == c)) {
            cnt = 1u;
            while (x + cnt < W && soft_coord(x + cnt, lb, gw) == c) ++cnt;
            j = i;
        } else {
            cnt = (256u - f + st - 1u) >> sh;
            if (cnt > W - x) cnt = W - x;
        }
        if (n >= SOFT_SPANS) return 0u;
        out[n++] = (soft_span){(u16)i, (u16)j, (u16)f, (u16)cnt};
        x += cnt;
    }
    return n;
}

static void soft_row(u8 *row, const u16 *rv, const soft_span *spans, u32 n, u32 mode, u32 k, u32 lb)
{
    s32 st = 256 >> lb;
    for (u32 x = 0u; x < n; ++x) {
        const soft_span *run = spans + x;
        s32 a = rv[run->i], d = (s32)rv[run->j] - a;
        soft_run(row, run->count, a * 256 + d * run->fraction + 128, d * st, mode, (s32)k);
        row += run->count;
    }
}

static u32 soft_k(u32 style, u32 level)
{
    if (style == 1u) {
        if (level == 0u) return 51u;
        if (level == 1u) return 90u;
        return 128u;
    }
    if (level == 0u) return 96u;
    if (level == 1u) return 160u;
    return 224u;
}

static void soft_layout(u8 *m, soft_ctx *x)
{
    x->grid = (u16 *)m;
    x->acc = (u32 *)(m + SOFT_GRID_MAX * 2u);
    x->levels = (u8 *)(x->acc + SOFT_SIDE_MAX);
    x->rv = (u16 *)(x->levels + 256u);
    x->spans = (soft_span *)(x->rv + SOFT_SIDE_MAX);
    x->row = (u8 *)(((u32)(x->spans + SOFT_SPANS) + 31u) & ~31u);
}

static u32 apply_soft(u8 *mem, u32 yb, u32 pitch, u32 W, u32 H, u32 style, u32 level, u32 cached)
{
    if (W > SOFT_W_MAX || !W || !H) return 0u;
    soft_ctx x;
    soft_layout(mem, &x);
    soft_plan(W, &x.lb, &x.passes, &x.s, &x.n);
    u32 B = 1u << x.lb;
    x.gw = (W + B - 1u) >> x.lb;
    x.gh = (H + B - 1u) >> x.lb;
    if (x.gw > SOFT_SIDE_MAX || x.gh > SOFT_SIDE_MAX || x.gw * x.gh > SOFT_GRID_MAX) return 0u;
    x.mode = style;
    x.k = soft_k(style, level);
    u32 words = ((W + 3u) & ~3u) >> 2;
    u32 row_bytes = words << 2;
    u32 yield_en = H >= 512u;
    u32 rows_seen = 0u, any = 0u;
    u8 *highlights = (u8 *)0;
    if (style == 2u) {
        /* Black mist samples the same 8-bit transfer function for the whole frame. */
        highlights = x.levels;
        for (u32 i = 0u; i < 256u; ++i)
            highlights[i] = (u8)(i > SOFT_T_HI ? ((i - SOFT_T_HI) * 826u) >> 8 : 0u);
    }

    for (u32 g = 0u; g < x.gw; ++g) x.acc[g] = 0u;
    for (u32 gy = 0u; gy < x.gh; ++gy) {
        for (u32 j = 0u; j < x.n; ++j) {
            u32 y = (gy << x.lb) + (x.s >> 1) + j * x.s;
            if (y >= H) y = H - 1u;
            u8 *plane_row = (u8 *)(yb + y * pitch);
            if (cached) CACHE_CLEAN_INVALIDATE(plane_row, row_bytes);
            copy_words_in((u32 *)x.row, (const volatile u32 *)plane_row, words);
            soft_acc(x.acc, x.row, W, x.lb, x.s, x.n, highlights);
            if (yield_en && (++rows_seen & 31u) == 0u) RTOS_SLEEP(1u);
        }
        any |= soft_cell(x.acc, x.grid + gy * x.gw, x.gw, x.n);
    }

    if (highlights && !any) {
        __asm__ volatile ("dsb sy" ::: "memory");
        return 1u;
    }
    soft_blur(x.grid, x.gw, x.gh, x.passes);
    u32 span_count = soft_spans(x.spans, W, x.gw, x.lb);
    if (!span_count) return 0u;

    for (u32 y = 0u; y < H; ++y) {
        u8 *plane_row = (u8 *)(yb + y * pitch);
        if (cached) CACHE_CLEAN_INVALIDATE(plane_row, row_bytes);
        copy_words_in((u32 *)x.row, (const volatile u32 *)plane_row, words);
        soft_rowv(x.grid, x.gw, x.gh, x.lb, y, x.rv);
        soft_row(x.row, x.rv, x.spans, span_count, x.mode, x.k, x.lb);
        copy_words_out((volatile u32 *)plane_row, (const u32 *)x.row, words);
        if (cached) CACHE_CLEAN(plane_row, row_bytes);
        if (yield_en && (y & 31u) == 31u) RTOS_SLEEP(1u);
    }
    __asm__ volatile ("dsb sy" ::: "memory");
    return 1u;
}

__attribute__((section(".text.entry"))) u32 soft_focus(const struct call *c)
{
    u32 *st = c->state;
    u32 style = st[ST_STYLE];
    if (style < 1u || style > 2u) return 0u;
    u32 level = st[ST_LEVEL];
    if (level > 2u) level = 1u;
    const u8 *info = *(const u8 *const *)(c->ctx + INFO_FIELD);
    if (!info) return 0u;
    u32 kind = info[KIND_OFFSET], site = c->site, preview = 0u, secondary_full = 0u;
    if (site == SITE_MAIN) {
        if (kind != KIND_JPEG && kind != KIND_RAW_JPEG) return 0u;
    } else if (site == SITE_SECOND) {
        if (kind == KIND_RAW_JPEG) {
            u32 second_p = *(const u32 *)(c->ctx + SECOND_PLANE_FIELD);
            u32 main_p = *(const u32 *)(c->ctx + MAIN_PLANE_FIELD);
            if (!second_p || second_p == main_p) return 0u;
            secondary_full = 1u;
        } else if (kind != KIND_RAW) {
            return 0u;
        }
    } else if (site == SITE_PREV_A) {
        if (kind != KIND_JPEG && kind != KIND_RAW_JPEG) return 0u;
        preview = 1u;
    } else if (site == SITE_PREV_B || site == SITE_PREV_C) {
        if (kind != KIND_JPEG && kind != KIND_RAW_JPEG && kind != KIND_RAW) return 0u;
        if (kind == KIND_RAW_JPEG) {
            const u8 *out = *(const u8 *const *)(c->ctx + OUT_BLOCK_FIELD);
            u32 done_off = (site == SITE_PREV_B) ? PREV_B_DONE_OFFSET : PREV_C_DONE_OFFSET;
            if (out && *(const u32 *)(out + done_off)) return 0u;
        }
        preview = 1u;
    } else {
        return 0u;
    }

    u32 begin = MS_CLOCK;
    st[ST_CALLS] += 1u;
    const volatile u8 *d = (const volatile u8 *)c->args[0];
    u32 result = R_DESCRIPTOR, par = 0u;
    if (d) {
        u32 format = d[0];
        u32 pitch = d[2] | ((u32)d[3] << 8);
        u32 width = d[10] | ((u32)d[11] << 8);
        u32 rows = d[12] | ((u32)d[13] << 8);
        u32 yb = d[20] | ((u32)d[21] << 8) | ((u32)d[22] << 16) | ((u32)d[23] << 24);
        u32 cb = d[24] | ((u32)d[25] << 8) | ((u32)d[26] << 16) | ((u32)d[27] << 24);
        u32 end = yb + (rows - 1u) * pitch + width;
        if (!preview && !secondary_full) {
            st[ST_SIZE] = width | (rows << 16);
            st[ST_SITE] = site;
        }
        if ((format == 1u || format == 2u) && width >= 16u && rows >= 8u &&
            width <= SOFT_W_MAX && rows <= 8192u && pitch >= width && yb &&
            !((yb | pitch | width) & 3u) && end > yb && separate_planes(d, format, rows, width, yb, end, cb)) {
            u32 pages = check_pages(yb, end, &par);
            if (!pages) {
                result = R_MODE;
            } else if (pages == 0x100u) {
                result = R_TRANSLATION;
            } else if (pages == 0x200u) {
                result = R_MEMORY;
            } else {
                u32 *wrap = (u32 *)0;
                u32 pool_idx = 0u;
                u8 *mem = pool_acquire(SOFT_MEM, &wrap, &pool_idx);
                if (!mem) {
                    result = R_POOL;
                } else {
                    if (apply_soft(mem, yb, pitch, width, rows, style, level, pages == 2u))
                        result = R_OK;
                    POOL_FREE(wrap, pool_idx);
                }
            }
        }
    }
    if (!preview && !secondary_full) {
        st[ST_PAR] = par;
        st[ST_CODE] = result;
        if (result == R_OK) {
            st[ST_MS] = MS_CLOCK - begin;
            st[ST_COUNT] += 1u;
        }
    }
    return result;
}
