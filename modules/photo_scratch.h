/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * Nikon Z fc C 1.81 image-pool allocation for the soft focus and F5 kernels.
 * The caller defines u8 and u32. Both kernels require word-aligned scratch.
 */
#ifndef WL_PHOTO_SCRATCH_H
#define WL_PHOTO_SCRATCH_H

#define POOL_INACTIVE ((u32 (*)(u32))0x100CC1CFu)
#define POOL_ALLOC    ((u32 *(*)(u32, u32, u32))0x100CC1EFu)
#define POOL_FREE     ((u32 (*)(u32 *, u32))0x100CC265u)
#define POOL_AVAIL    ((u32 (*)(u32, u32))0x100CC319u)
#define POOL_DRAM_LO  0x8A600000u
#define POOL_DRAM_HI  0xBF300000u

static inline u32 pool_candidate(u32 i)
{
    if (i == 0u) return 0x10u;
    if (i == 1u) return 0x00u;
    if (i == 2u) return 0x11u;
    return 0x2Cu;
}

static u8 *pool_acquire(u32 bytes, u32 **out_wrapper, u32 *out_idx)
{
    for (u32 i = 0u; i < 4u; ++i) {
        u32 idx = pool_candidate(i);
        if (POOL_INACTIVE(idx) != 0u) continue;
        if (POOL_AVAIL(idx, bytes) == 0u) continue;
        u32 *wrap = POOL_ALLOC(0u, idx, bytes);
        if (!wrap) continue;
        u32 *desc = (u32 *)wrap[1];
        if (!desc) { POOL_FREE(wrap, idx); continue; }
        u32 base = desc[0], sz = desc[1];
        if ((base & 3u) || base < POOL_DRAM_LO || base >= POOL_DRAM_HI ||
            sz < bytes || bytes > POOL_DRAM_HI - base) {
            POOL_FREE(wrap, idx);
            continue;
        }
        *out_wrapper = wrap;
        *out_idx = idx;
        return (u8 *)base;
    }
    return (u8 *)0;
}

#endif
