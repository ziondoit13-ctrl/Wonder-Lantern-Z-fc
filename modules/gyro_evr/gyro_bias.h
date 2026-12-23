/* A:\WL-GYROZ.CFG: WGZ1, three bias values in mdps and the complemented XOR. */
#define GZ_MAGIC 0x315A4757u
#define GZ_SUCCESS 0x04370080u
#define GZ_MAX 50000             /* mdps: sanity limit only */
typedef void (*gz_init_fn)(void *st, const char *path);
typedef uint32_t (*gz_open_fn)(void *st, uint32_t mode, uint32_t zero);
typedef uint32_t (*gz_read_fn)(void *st, void *buf, uint32_t len, uint32_t *done);
typedef uint32_t (*gz_close_fn)(void *st);
#define GZ_INIT  ((gz_init_fn)0x103370AFu)
#define GZ_OPEN  ((gz_open_fn)0x103370B3u)
#define GZ_READ  ((gz_read_fn)0x10337225u)
#define GZ_CLOSE ((gz_close_fn)0x1033713Fu)
#define GZ_WRITE_RAW ((fs_write_fn)0x102C647Bu)
static const char GZ_PATH[] = "A:\\WL-GYROZ.CFG";

static void gz_start(uint32_t *st)
{
    for (int i = 0; i < 12; i++) st[i] = 0;
    st[2] = 0xFFFFFFFFu;
    GZ_INIT(st, GZ_PATH);
}

static int gz_load(int32_t b[3])
{
    uint32_t st[12], rec[6] = {0}, n = 0;
    gz_start(st);
    if (GZ_OPEN(st, 0, 0) != GZ_SUCCESS) return 0;
    uint32_t r = GZ_READ(st, rec, 21, &n);
    GZ_CLOSE(st);
    if (r != GZ_SUCCESS || n != 20 || rec[0] != GZ_MAGIC) return 0;
    if (rec[4] != ~(rec[0] ^ rec[1] ^ rec[2] ^ rec[3])) return 0;
    for (int i = 0; i < 3; i++) {
        b[i] = (int32_t)rec[1 + i];
        if (b[i] > GZ_MAX || b[i] < -GZ_MAX) return 0;
    }
    return 1;
}

static int gz_save(const int32_t b[3])
{
    uint32_t st[12], rec[5], done = 0;
    rec[0] = GZ_MAGIC; rec[1] = (uint32_t)b[0]; rec[2] = (uint32_t)b[1]; rec[3] = (uint32_t)b[2];
    rec[4] = ~(rec[0] ^ rec[1] ^ rec[2] ^ rec[3]);
    gz_start(st);
    if (GZ_OPEN(st, 0x301, 0) != GZ_SUCCESS) return 0;
    int32_t w = GZ_WRITE_RAW((int32_t)st[2], rec, 20, &done);
    uint32_t c = GZ_CLOSE(st);
    return w == 0 && done == 20 && c == GZ_SUCCESS;
}
