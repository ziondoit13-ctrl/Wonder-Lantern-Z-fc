/* IMU metadata for Gyroflow (imu-embedding preset, docs/imu-embedding.md).
 *
 * While the stock movie writer has a clip open, every gyro and accel sample
 * (ICM-42605) and every recorded frame's time and focal length go into the clip
 * itself, as a Gyroflow protobuf metadata track (telemetry-parser gyroflow.proto:
 * 'meta' handler, 'gpmd' sample entry, "GyroflowTelemetry", one Main message per
 * video frame). No sidecar file. Always on, no menu row.
 *
 * Mutually exclusive with gyro-evr (one IMU, one IMU-task hook, one 32 KB built-in
 * module; build.py refuses both): the back end below is the part of gyro_evr.c v52
 * the recording needs (I2C, FIFO set-up, bias calibration and WL-GYROZ.CFG, shared
 * with gyro-evr), with its names; no e-VR hooks, no stabilizer. Built by
 * tools/build_imu_embedding.py.
 *
 * Clip start / end. The IMU task polls the movie writer state that the stock
 * MOVFS task keeps in RAM (research/imu_embedding/imu_embedding_movfs.py):
 *   S = *(0xC1810EE4) (0 until the writer initialises); S[0] open files,
 *   S[1] newest file id; ctx(id) = S + id * 0x88 + 0x3F0; ctx + 0x64 = path.
 * A clip opens only once the same newest path is seen on two IMU ticks in a row
 * (a reused writer slot still holds the previous path for a moment); it closes
 * when S[0] drops to 0 or another file becomes the newest (4 GB split: each part
 * gets its own track).
 *
 * Frames. imu_frame_hook() runs right after the stock per-frame routine
 * 0x102872F8 (stub in imu_embedding.py at 0x1015E6E4, entered only once this
 * module runs). A frame is the clip's when the routine moved the recorded-frame
 * counter REC_COUNT; the hook puts its u64 time (meta + 0x1758, the 0x101D8300 us
 * clock the gyro samples use too), count, focal length and exposure time (meta +
 * 0x2B00) candidates in a lock-free ring, which the IMU task empties.
 *
 * Gyro. While a clip is open, log_tick() drives the gyro: the FIFO read, packet
 * check and sample clock of gyro_evr.c v52 imu_tick() (16-byte FIFO reads), without
 * the stabilizer's idle decision. The raw samples (and the accelerometer, the stock
 * read of the same IMU tick) go to a temp file DSC_nnnn.~GY next to the clip while
 * it records (the IMU task can't write into a file the writer owns); the per-clip
 * bias (CAL_*) is applied when the track is built.
 *
 * Track. After the writer closes and renames the clip, embed_clip() builds one slot
 * per video frame (fixed SLOT bytes, padded): first / last row readout time
 * (microseconds from the clip's first frame: centre = one capture period + a delay
 * per frame size, -/+ half the readout, readout_centre()), number k+1, exposure time,
 * crop, focal length and the samples of [centre - T/2, centre + T/2);
 * slot 0 also holds the Header (camera, sensor, clip size / rates / readout,
 * imu_orientation "XYZ"). The stock file stays as it is; the slots go into an
 * mdat appended to it and the trak into a second moov after that (the camera's player
 * rejects any change to its moov); the temp file is removed. Diagnostics, only while
 * A:\WL-GLOG.ON is on the card: one report per clip, A:\WL-GLOG-DSC_nnnn.TXT ("WL-GLOG 3").
 * All card I/O goes through the stock file service
 * (0x102C88D0 requests) in the IMU task; the 2 KB gyro FIFO holds 1.28 s at
 * 200 Hz while a write blocks, and the embed runs only between clips.
 */
#include <stdint.h>

/* ---- back end: the gyro part of gyro_evr.c v52 ---------------------------------
 * The pieces of gyro_evr.c v52 the recording needs, with its names: I2C to the
 * ICM-42605 in the stock IMU task,
 * set-up / restore of the stock registers, the stock IMU task period, the bias
 * calibration (0.5 s windows, < 2 dps spread or the stillest of 3, then a ~3 s
 * EMA while still) and WL-GYROZ.CFG (same record, shared with gyro-evr). */
#include "zfc_research.h"

typedef void *(*pool_alloc_fn)(uint32_t size, uint32_t flags);
#define POOL_ALLOC ((pool_alloc_fn)0x1020DA75u)
typedef int32_t (*bus_fn)(uint32_t bus);
#define BUS_OPEN  ((bus_fn)0x101DCF31u)
#define BUS_CLOSE ((bus_fn)0x101DCF73u)
typedef int32_t (*bus_xfer_fn)(uint32_t bus, void *xfer);
#define BUS_XFER  ((bus_xfer_fn)0x101DCFADu)
#define IMU_ROOT  ((volatile uint8_t *)0xC1807DDCu)
typedef int32_t (*range_fn)(uint32_t addr, uint32_t len, uint32_t op, uint32_t scope);
#define RANGE_SERVICE ((range_fn)0x10035AACu)      /* ARM mode: even address */
#define IMU_HOOK_CELL ((volatile uint32_t *)0xC183661Cu)
typedef int32_t (*fs_write_fn)(int32_t fd, const void *buf, uint32_t len, uint32_t *done);
#define IMU_ADDR 0x68
enum { R_FIFO_CFG = 0x16, R_FIFO_COUNT = 0x2E, R_FIFO_DATA = 0x30, R_SPR = 0x4B,
       R_INTF0 = 0x4C, R_PWR = 0x4E, R_GCFG = 0x4F, R_FIFO_CFG1 = 0x5F, R_WHOAMI = 0x75 };
#define GYRO_CFG_200 0x47      /* +-500 dps, 200 Hz */
#define GYRO_CFG_100 0x48      /* +-500 dps, 100 Hz */
#define GYRO_LSB 65.5
#define TMP_BYTES 2048u
#define CHUNK 128u
#define CAL_US 500000u
#define CAL_TRIES 3u

struct xfer { uint8_t op, pad; uint16_t addr; const uint8_t *tx; uint8_t *rx; uint32_t tx_len, rx_len; };
static struct {
    uint8_t *tmp;
    uint32_t intf0, whoami, odr_us, gcfg, ntrans, io_us, empty_run, per_cfg, per_orig;
    volatile uint32_t busy_imu, paused, req_cfg;
    uint64_t t_last, backoff_until, imu_t, t_armed;
    uint64_t setup_at;                              /* a failed gyro set-up / restore is tried again from then */
    uint32_t setup_fails;                           /* imu_setup() calls a write of failed (since start-up) */
    double bias[3], bsq[3], best_var, best_bias[3];
    uint32_t biased, cal_n, cal_us, cal_tries, cal_var_x100;
} G;
static struct {
    uint32_t cfg;                                   /* 0 logging, 2 idle (stock registers), 1 the clip ended,
                                                       stock registers not back yet */
    uint32_t pwr_stock, gcfg_stock, fcfg_stock, fcfg1_stock;
    int32_t saved[3]; uint32_t have_saved, loaded;
} P;
struct context { uint32_t armed, pad; char text[40]; };

void *memcpy(void *d, const void *s, uint32_t n)
{ uint8_t *a = d; const uint8_t *b = s; while (n--) *a++ = *b++; return d; }
void *memset(void *d, int v, uint32_t n)
{ uint8_t *a = d; while (n--) *a++ = (uint8_t)v; return d; }

static uint32_t bus(void) { return *(volatile uint32_t *)(IMU_ROOT + 0x2C); }
static int imu_ok(void) { return IMU_ROOT[0] == 1 && bus() != 0; }
static int imu_read(uint8_t reg, uint8_t *dst, uint32_t n)
{
    uint32_t b = bus(); uint8_t r = reg;
    struct xfer x = { 1, 0, IMU_ADDR, &r, dst, 1, n };
    if (BUS_OPEN(b) != 0) return 0;
    int32_t e = BUS_XFER(b, &x); BUS_CLOSE(b); return e == 0;
}
static int imu_write(uint8_t reg, uint8_t v)
{
    uint32_t b = bus(); uint8_t d[2] = { reg, v };
    struct xfer x = { 1, 0, IMU_ADDR, d, 0, 2, 0 };
    if (BUS_OPEN(b) != 0) return 0;
    int32_t e = BUS_XFER(b, &x); BUS_CLOSE(b); return e == 0;
}
static uint32_t imu_reg(uint8_t reg) { uint8_t v = 0; return imu_read(reg, &v, 1) ? v : 0x100; }

/* 0: gyro 200 Hz, 8-byte FIFO packets, flushed; 2: the stock registers back. P.cfg
 * changes only when every write went in: a transient I2C error leaves it as it was,
 * and the caller tries again SETUP_RETRY_US later. */
#define SETUP_RETRY_US 100000u
static int imu_setup(uint32_t cfg)
{
    int ok;
    if (cfg == 2) {
        ok = imu_write(R_FIFO_CFG1, (uint8_t)P.fcfg1_stock) & imu_write(R_FIFO_CFG, (uint8_t)P.fcfg_stock) &
             imu_write(R_GCFG, (uint8_t)P.gcfg_stock) & imu_write(R_PWR, (uint8_t)P.pwr_stock);
    } else {
        ok = imu_write(R_GCFG, GYRO_CFG_200) & imu_write(R_FIFO_CFG1, 0x02) & imu_write(R_FIFO_CFG, 0x40) &
             imu_write(R_SPR, 0x02) & imu_write(R_PWR, (uint8_t)(P.pwr_stock | 0x0C));
        G.gcfg = GYRO_CFG_200; G.odr_us = 5000u;
    }
    G.t_last = 0;
    if (ok) P.cfg = cfg; else G.setup_fails++;
    return ok;
}

/* The stock IMU task sleeps cfg->period (cfg = [[IMU_ROOT+4]+0x1A8], +0x20) before
 * the hook: 10 ms while logging, the original value otherwise (gyro_evr.c). */
static void period_ctl(void)
{
    uint32_t b = *(volatile uint32_t *)(IMU_ROOT + 4);
    if (b < 0xC0000000u || b >= 0xD0000000u || (b & 3)) return;
    uint32_t cfg = *(volatile uint32_t *)(b + 0x1A8u);
    if (cfg < 0xC0000000u || cfg >= 0xD0000000u || (cfg & 3)) return;
    volatile uint32_t *per = (volatile uint32_t *)(cfg + 0x20u);
    if (G.per_cfg != cfg) {
        if (G.per_cfg && G.per_orig) *(volatile uint32_t *)(G.per_cfg + 0x20u) = G.per_orig;
        G.per_cfg = cfg; G.per_orig = *per;
    }
    if (G.per_orig < 30u || G.per_orig > 100u) return;
    uint32_t want = P.cfg != 2 ? 10u : G.per_orig;
    if (*per != want) {
        *per = want; barrier();
        if (*per != want) G.per_orig = 0;        /* not writable: leave it */
    }
}

/* gyro_evr.c integrate() without the angle: bias calibration and tracking only */
static void integrate(int16_t gx, int16_t gy, int16_t gz)
{
    double r[3] = { gx / GYRO_LSB, gy / GYRO_LSB, gz / GYRO_LSB };
    if (!G.biased) {
        for (int i = 0; i < 3; i++) { G.bias[i] += r[i]; G.bsq[i] += r[i] * r[i]; }
        G.cal_n++; G.cal_us += G.odr_us;
        if (G.cal_us >= CAL_US) {
            double m[3], vmax = 0;
            for (int i = 0; i < 3; i++) {
                m[i] = G.bias[i] / G.cal_n;
                double var = G.bsq[i] / G.cal_n - m[i] * m[i];
                if (var > vmax) vmax = var;
            }
            if (G.cal_tries == 0 || vmax < G.best_var) {
                G.best_var = vmax; for (int i = 0; i < 3; i++) G.best_bias[i] = m[i];
            }
            G.cal_tries++;
            if (vmax <= 4.0 || G.cal_tries >= CAL_TRIES) {
                for (int i = 0; i < 3; i++) G.bias[i] = G.best_bias[i];
                G.biased = 1; G.cal_var_x100 = (uint32_t)(G.best_var * 100.0);
            } else {
                for (int i = 0; i < 3; i++) G.bias[i] = G.bsq[i] = 0;
            }
            G.cal_n = 0; G.cal_us = 0;
        }
        return;
    }
    double d0 = r[0] - G.bias[0], d1 = r[1] - G.bias[1], d2 = r[2] - G.bias[2];
    double kb = (double)G.odr_us / 3000000.0;
    if (d0 * d0 < 9.0 && d1 * d1 < 9.0 && d2 * d2 < 9.0)
        for (int i = 0; i < 3; i++) G.bias[i] += (r[i] - G.bias[i]) * kb;
}


static int32_t mdps(double v) { return (int32_t)(v * 1000.0 + (v < 0 ? -0.5 : 0.5)); }

#include "gyro_bias.h"

/* the gyro just went idle: keep a trustworthy bias that moved by > 0.01 dps */
static void gz_keep(void)
{
    if (!G.biased) return;
    int32_t b[3] = { mdps(G.bias[0]), mdps(G.bias[1]), mdps(G.bias[2]) };
    for (int i = 0; i < 3; i++) if (b[i] > GZ_MAX || b[i] < -GZ_MAX) return;
    if (!P.loaded && G.cal_var_x100 > 400) return;
    if (P.have_saved) {
        int32_t d = 0;
        for (int i = 0; i < 3; i++) { int32_t e = b[i] - P.saved[i]; if (e < 0) e = -e; if (e > d) d = e; }
        if (d <= 10) return;
    }
    if (gz_save(b)) { for (int i = 0; i < 3; i++) P.saved[i] = b[i]; P.have_saved = 1; }
}

#include "gyroflow_embed.inc"

/* The stock IMU task period (gyro_evr.c period_ctl) at 10 ms while logging */
static void log_period(void)
{
    period_ctl();
    if (G.per_cfg && G.per_orig >= 30u && G.per_orig <= 100u) {
        volatile uint32_t *per = (volatile uint32_t *)(G.per_cfg + 0x20u);
        if (*per != 10u) *per = 10u;
    }
}

/* Is the gyro still set up as we left it? Something else in the camera may write
 * the ICM-42605. Compared: gyro power bits, GYRO_CONFIG0, FIFO_CONFIG, FIFO_CONFIG1;
 * the accelerometer bits stay stock's. A change is logged and the set-up redone. */
static int setup_check(uint64_t now)
{
    uint32_t pwr = log_reg(R_PWR), gcfg = log_reg(R_GCFG), f = log_reg(R_FIFO_CFG), f1 = log_reg(R_FIFO_CFG1);
    if ((pwr | gcfg | f | f1) > 0xFFu) return 1;            /* a read failed: no verdict */
    if ((pwr & 0x0Cu) == 0x0Cu && gcfg == G.gcfg && f == 0x40u && f1 == 0x02u) return 1;
    D.reconf++;
    diag(DE_RECONF, now, (int32_t)(pwr << 24 | gcfg << 16 | f << 8 | f1),
         (int32_t)(0x0C000000u | G.gcfg << 16 | 0x4002u));
    uint32_t g = G.gcfg;
    imu_setup(0);
    if (g != G.gcfg) { imu_write(R_GCFG, (uint8_t)g); G.gcfg = g; G.odr_us = g == GYRO_CFG_200 ? 5000u : 10000u; }
    return 0;
}

/* gyro_evr.c imu_tick() (v52) while a clip is recording, minus product_tick();
 * every integrated sample also goes to the clip's ring, and the frames whose
 * interval it covers become track samples. */
static void log_tick(uint32_t stock_result, uint64_t now)
{
    G.busy_imu = 1; barrier();
    uint32_t nvalid = 0, partial = 0, fifo_bytes = 0;
    if (D.last_tick) {
        uint32_t gap = (uint32_t)(now - D.last_tick);
        if (gap > D.max_tick_us) { D.max_tick_us = gap; D.max_tick_at = diag_t(now); }
        if (gap > DIAG_STALL_US) {
            uint32_t outside = D.exit_us && now > D.exit_us ? (uint32_t)(now - D.exit_us) : 0;
            D.stalls++; D.after_stall = 1;
            diag(DE_STALL, now, (int32_t)(gap / 1000u), (int32_t)(outside / 1000u));
        }
    }
    D.last_tick = now; D.ticks++;
    first_frame_check(now);
    /* the frames since the last tick go to the temp file before this tick's samples:
     * after a stall, a lens change of the stall comes before the samples of its time */
    frames_take();
    if (stock_result != 1) {                     /* stock's own read failed: leave the bus alone */
        D.stock_fail++;
        if (!D.stock_run++) diag(DE_STOCK, now, 0, 0);
        goto out;
    }
    D.stock_run = 0;
    acc_update();
    if (G.paused || now < G.backoff_until) goto out;
    uint8_t *tmp = G.tmp;
    uint64_t tcount; uint32_t got = 0;
    G.ntrans = 0; G.io_us = 0;
    if (P.cfg != 0) {
        /* the gyro is in its stock set-up (between clips): start it at 200 Hz; a write
         * that failed: again on a later tick */
        if (now >= G.setup_at) {
            if (imu_setup(0)) {
                imu_write(R_GCFG, (uint8_t)GYRO_CFG_200); imu_write(R_SPR, 0x02);
                G.gcfg = GYRO_CFG_200; G.odr_us = 5000u;
            } else G.setup_at = now + SETUP_RETRY_US;
        }
        log_period();
        goto out;
    }
    uint32_t rq = G.req_cfg;
    if (rq) {
        imu_write(R_GCFG, (uint8_t)rq); imu_write(R_SPR, 0x02);
        G.gcfg = rq; G.odr_us = rq == GYRO_CFG_100 ? 10000u : rq == GYRO_CFG_200 ? 5000u : 2000u;
        G.t_last = 0; G.req_cfg = 0;
        goto out;
    }
    log_period();
    if (++D.check_tick >= CHECK_TICKS) { D.check_tick = 0; if (!setup_check(now)) goto out; }
    {
        uint8_t c[2] = { 0, 0 };
        if (!log_read(R_FIFO_COUNT, c, 2)) {
            D.cntfail++; diag(DE_CNTFAIL, now, 0, 0);
            G.backoff_until = now + LOG_RETRY_US; goto out;
        }
        tcount = time_us();
        uint32_t count = (G.intf0 & 0x20) ? ((uint32_t)c[0] << 8 | c[1]) : ((uint32_t)c[1] << 8 | c[0]);
        if (G.intf0 & 0x40) count *= 8;
        uint32_t want = count & ~7u;
        fifo_bytes = count;
        if (want >= 2000u || want > TMP_BYTES) {
            /* full: stream-to-FIFO keeps the newest 255 packets; read them all and date them
             * back from now (gyro_evr flushes here and loses the whole 1.275 s) */
            D.overflow++; diag(DE_OVERFLOW, now, (int32_t)want, 0);
            if (want > (TMP_BYTES & ~7u)) want = TMP_BYTES & ~7u;
            G.t_last = 0;
        }
        while (got < want) {
            uint32_t n = want - got > LOG_CHUNK ? LOG_CHUNK : want - got;
            if (!log_read(R_FIFO_DATA, tmp + got, n)) {
                /* keep what was read (the oldest packets); the rest waits in the FIFO */
                D.datafail++; diag(DE_DATAFAIL, now, (int32_t)got, (int32_t)want);
                G.backoff_until = time_us() + LOG_RETRY_US; partial = 1;
                break;
            }
            got += n;
        }
    }
    for (uint32_t i = 0; i + 8 <= got; i += 8) {
        if (tmp[i] & 0x80) continue;
        if ((tmp[i] & 0xFC) != 0x20) {
            D.desync++; diag(DE_DESYNC, now, (int32_t)i, tmp[i]);
            imu_write(R_SPR, 0x02); G.t_last = 0; nvalid = 0; goto out;
        }
        nvalid++;
    }
    if (!nvalid) {
        if (D.after_stall) { D.after_stall = 0; diag(DE_AFTER, now, (int32_t)fifo_bytes, 0); }
        if (D.last_sample && now - D.last_sample > EMPTY_CHECK_US && !D.empty_checked) {
            D.empty_checked = 1; setup_check(now);
        }
        goto out;
    }
    D.empty_checked = 0;
    G.empty_run = 0;
    uint64_t first = G.t_last + G.odr_us;
    uint64_t ideal_first = tcount - (uint64_t)(nvalid - 1) * G.odr_us;
    int64_t err = (int64_t)(ideal_first - first);
    if (D.after_stall) {
        /* the FIFO after a pause: bytes waiting, and how far "now - packets" is from the
         * running sample clock */
        int64_t e = G.t_last ? err : 0;
        if (e > 0x7FFFFFFF) e = 0x7FFFFFFF;
        if (e < -0x7FFFFFFF) e = -0x7FFFFFFF;
        diag4(DE_AFTER, now, (int32_t)fifo_bytes, (int32_t)nvalid, (int32_t)e, 0);
        D.after_stall = 0;
    }
    if (partial && G.t_last) {
        /* the oldest packets of the FIFO: they follow the previous ones, not "now" */
    } else if (G.t_last == 0 || err > 20000 || err < -20000) first = ideal_first;
    else first = (uint64_t)((int64_t)first + err / 16);
    if (first <= G.t_last) {
        /* more packets than time since the last one: dated just after it (camera:
         * after pauses, 1 us steps) */
        uint64_t ov = G.t_last + 1u - first;
        D.clamps++;
        diag4(DE_CLAMP, now, (int32_t)(ov > 0x7FFFFFFFu ? 0x7FFFFFFFu : ov), (int32_t)nvalid, (int32_t)fifo_bytes,
              (int32_t)D.stalls);
        first = G.t_last + 1;
    }
    if (D.last_sample && first > D.last_sample + G.odr_us + 20000u) {
        uint32_t gap = (uint32_t)(first - D.last_sample - G.odr_us);
        D.gaps++; D.gap_ms += gap / 1000u;
        diag(DE_GAP, first, (int32_t)(gap / 1000u), (int32_t)nvalid);
    }
    uint32_t idx = 0;
    for (uint32_t i = 0; i + 8 <= got; i += 8) {
        const uint8_t *p = tmp + i;
        if ((p[0] & 0x80) || !(p[0] & 0x20)) continue;
        int16_t g[3];
        for (int k = 0; k < 3; k++) {
            uint8_t a = p[1 + 2 * k], b = p[2 + 2 * k];
            g[k] = (int16_t)((G.intf0 & 0x10) ? (a << 8 | b) : (b << 8 | a));
        }
        integrate(g[0], g[1], g[2]);
        G.t_last = first + (uint64_t)idx * G.odr_us;
        log_sample(G.t_last, g);
        idx++;
    }
    D.last_sample = G.t_last;
    G.imu_t = tcount;
out:
    /* card writes between batches, once enough text waits */
    if (L.open) {
        frames_take();
        if (L.used >= LOG_FLUSH_AT) log_flush();
    }
    D.exit_us = time_us();
    barrier(); G.busy_imu = 0;
}

/* L and E, zeroed, once (IMU task); 0 while the pool has no room */
static int state_alloc(void)
{
    if (Lp) return 1;
    uint32_t n = (sizeof(struct lstate) + 2u * sizeof(struct estate) + 7u) & ~7u;
    uint8_t *b = POOL_ALLOC(n, 0);
    if (!b) return 0;
    for (uint32_t i = 0; i < n; i++) b[i] = 0;
    Ep = (struct estate *)(b + ((sizeof(struct lstate) + 7u) & ~7u));
    Ecur = Ep; En = 0;
    Lp = (struct lstate *)b;
    L.fd = -1;
    return 1;
}

/* The frame ring, once (the IMU task; the frame hook only writes once it is set) */
static void frames_ring(void)
{
    if (FR.ring) return;
    struct fr *r = POOL_ALLOC(FR_RING * sizeof(struct fr), 0);
    if (!r) return;
    for (uint32_t i = 0; i < FR_RING * sizeof(struct fr) / 4u; i++) ((volatile uint32_t *)r)[i] = 0;
    FR.head = FR.tail = 0;
    __asm__ volatile("dmb" ::: "memory");
    FR.ring = r;
}

/* IMU-task hook */
static void imu_tick(uint32_t stock_result)
{
    uint64_t now = time_us();
    if (!state_alloc()) return;
    frames_ring();
    if (stock_result != 1) {                       /* stock's own read failed: leave the bus alone */
        if (L.open) log_tick(stock_result, now);   /* (only counted for the diagnostics) */
        return;
    }
    log_poll(now);
    if (L.open) { log_tick(stock_result, now); return; }
    if (P.cfg != 2) {                              /* the clip ended: stock registers and period */
        G.busy_imu = 1; barrier();
        if (P.cfg == 0) { gz_keep(); P.cfg = 1; }  /* the bias once per clip */
        /* until every register is back (a transient I2C error: again a little later) */
        if (now >= G.setup_at && !imu_setup(2)) G.setup_at = now + SETUP_RETRY_US;
        period_ctl();
        barrier(); G.busy_imu = 0;
    }
}

/* First run (evr_builtin autostart, IMU task): find the IMU, note its stock
 * registers, load the saved bias, install the hook. The gyro stays in its stock
 * set-up until a clip opens. Any doubt: the hook is not installed. */
static uint32_t arm(struct context *c)
{
    if (*(volatile uint32_t *)0x10219840u == 0xF7FF3020u) return 0;   /* IMU-task hook missing */
    if (!G.tmp) {
        uint8_t *p = POOL_ALLOC(TMP_BYTES, 0);
        if (!p) return 0;
        G.tmp = p;
    }
    if (!imu_ok()) return 0;
    G.whoami = imu_reg(R_WHOAMI);
    if (G.whoami != 0x42) return 0;
    G.intf0 = imu_reg(R_INTF0);
    P.pwr_stock = imu_reg(R_PWR); P.gcfg_stock = imu_reg(R_GCFG);
    P.fcfg_stock = imu_reg(R_FIFO_CFG); P.fcfg1_stock = imu_reg(R_FIFO_CFG1);
    if ((G.intf0 | P.pwr_stock | P.gcfg_stock | P.fcfg_stock | P.fcfg1_stock) > 0xFF) return 0;
    P.cfg = 2; G.odr_us = 5000u; G.gcfg = GYRO_CFG_200; G.t_armed = time_us();
    {
        int32_t b[3];
        if (gz_load(b)) {
            for (int i = 0; i < 3; i++) { G.bias[i] = b[i] / 1000.0; P.saved[i] = b[i]; }
            P.have_saved = 1; P.loaded = 1; G.biased = 1;
        }
    }
    barrier();
    *IMU_HOOK_CELL = (uint32_t)imu_tick;
    barrier();
    c->armed = 1;
    return 1;
}

static uint32_t module_run(const struct z30_module_api *api, void *vctx)
{
    (void)api;
    struct context *c = vctx;
    return c->armed ? 1 : arm(c);
}

__attribute__((section(".text.entry"), used))
uint32_t module_init(const struct z30_module_api *api, void *ctx)
{
    (void)ctx;
    if (api->version < 2 || api->size < 20) return 0;
    return api->set_run_handler(module_run);
}
