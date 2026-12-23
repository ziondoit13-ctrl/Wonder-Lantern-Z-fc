/* SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
 * Nikon Z fc C 1.81 synchronous raw file service, op 8 and op 9.
 * Callers handle any DMA cache maintenance for the full range.
 */
#ifndef WL_FILE_IO_H
#define WL_FILE_IO_H
#include <stdint.h>

typedef int32_t (*wl_read_fn)(int32_t, void *, uint32_t, uint32_t *);
typedef int32_t (*wl_write_fn)(int32_t, const void *, uint32_t, uint32_t *);
#define WL_FS_READ  ((wl_read_fn)0x102C644Bu)
#define WL_FS_WRITE ((wl_write_fn)0x102C647Bu)

static inline int wl_read_exact(int32_t fd, void *buf, uint32_t n)
{
    uint8_t *p = buf;
    while (n) {
        uint32_t got = 0;
        if (WL_FS_READ(fd, p, n, &got) < 0 || !got || got > n) return 0;
        p += got;
        n -= got;
    }
    return 1;
}

/* Even a failed write may have advanced the file. Preserve its valid count
 * so a movie append can mark exactly the unfinished tail as free. */
static inline int wl_write_all(int32_t fd, const void *buf, uint32_t n, uint32_t *written)
{
    const uint8_t *p = buf;
    uint32_t total = 0;
    int32_t rc = 0;
    while (total < n) {
        uint32_t done = 0;
        rc = WL_FS_WRITE(fd, p + total, n - total, &done);
        if (!done || done > n - total) break;
        total += done;
        if (rc) break;
    }
    if (written) *written = total;
    return !rc && total == n;
}
#endif
