/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Copyright (c) 2026 Wonder Lantern Z30 contributors
 * Shared Z fc C 1.81 luma-plane checks for film grain, soft focus and portrait softening.
 * The caller defines u8 and u32 and checks the Y dimensions and stride first.
 */
#ifndef WL_PHOTO_PLANE_H
#define WL_PHOTO_PLANE_H

static inline u32 separate_planes(const volatile u8 *d, u32 format, u32 rows, u32 width,
                                  u32 yb, u32 end, u32 cb)
{
    if (format == 2u && (rows & 1u))
        return 0u;
    if (!cb)  /* Luma-only input. */
        return 1u;
    if (cb >= yb)
        return cb >= end;
    /* UV below Y is legal only when its entire active span ends before Y.
       The 16-bit pitches and the caller's 8192-row limit bound this product. */
    u32 cs = d[4] | ((u32)d[5] << 8);
    u32 chroma_rows = format == 2u ? rows >> 1 : rows;
    return cs >= width && (chroma_rows - 1u) * cs + width <= yb - cb;
}

static u32 translate(u32 va)
{
    u32 cpsr, par = va;
    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr));
    __asm__ volatile ("cpsid i" ::: "memory");
    __asm__ volatile ("mcr p15, 0, %0, c7, c8, 1\n\tisb\n\tmrc p15, 0, %0, c7, c4, 0" : "+r"(par) :: "memory");
    if (!(cpsr & 0x80u))
        __asm__ volatile ("cpsie i" ::: "memory");
    return par;
}

static u32 check_pages(u32 begin, u32 end, u32 *first)
{
    u32 cpsr, sctlr, ttbcr, kind = 1u;
    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr));
    if ((cpsr & 31u) != 0x13u && (cpsr & 31u) != 0x1Fu)
        return 0u;
    __asm__ volatile ("mrc p15, 0, %0, c1, c0, 0" : "=r"(sctlr));
    __asm__ volatile ("mrc p15, 0, %0, c2, c0, 2" : "=r"(ttbcr));
    if (!(sctlr & 1u) || (ttbcr & 0x80000000u))
        return 0u;
    u32 va = begin & ~0xFFFu;
    while (va < end) {
        u32 par = translate(va);
        if (va == (begin & ~0xFFFu))
            *first = par;
        u32 pa = (par & 2u) ? (par & 0xFF000000u) | (va & 0x00FFF000u) : par & 0xFFFFF000u;
        if ((par & 1u) || pa != va)
            return 0x100u;
        u32 inner = (par >> 4) & 7u, outer = (par >> 2) & 3u;
        if (inner == 1u || inner == 3u)
            return 0x200u;
        if (inner || outer)
            kind = 2u;
        /* A supersection shares attributes across 16 MiB. Stop before
           a final step across the 32-bit address-space boundary wraps. */
        u32 next = (par & 2u) ? (va & 0xFF000000u) + 0x01000000u : va + 0x1000u;
        if (next <= va)
            break;
        va = next;
    }
    return kind;
}

#endif
