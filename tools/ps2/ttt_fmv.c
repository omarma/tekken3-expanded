/* ttt_fmv.c: Tekken Tag Tournament's PS2 movie (MPEG-2 video) into Tekken
 * 3's movie format, for tools/ps2/ttt_fmv.py, which reads the disc, decodes
 * the sound, resamples it and puts the sectors together.
 *
 *   ttt_fmv decode IN.m2v OUT.yuv
 *       the movie's pictures in display order, YUV 4:2:0 (studio range), for
 *       checking the decoder against another one.
 *   ttt_fmv video IN.m2v OUT.frames SRC_NUM SRC_DEN FPS W H BUDGETS
 *       the movie at FPS frames a second (the nearest picture to each
 *       instant), scaled to W x H, each frame encoded for the PlayStation's
 *       MDEC (the bitstream of Tekken 3's own movies, version 3) in at most
 *       its budget of bytes (BUDGETS: a text file, one number a frame; the
 *       count of frames is the number of lines). OUT: a u32 size, then the
 *       frame, for each frame.
 *   ttt_fmv xa IN.pcm OUT.xa
 *       16-bit stereo at 37 800 Hz into CD-ROM XA ADPCM, 4-bit stereo: 2 304
 *       bytes (18 sound groups) a sector.
 *
 * The MPEG-2 decoder reads what the movie uses: frame pictures, frame
 * prediction and frame DCT only (frame_pred_frame_dct), 4:2:0, no
 * alternate scan; anything else stops it with a message. Nothing it reads
 * or writes goes into the repository.
 *
 * The VLC tables are the standard's (ISO/IEC 13818-2, annex B). */
#define _CRT_SECURE_NO_WARNINGS
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PI 3.14159265358979323846

static void die(const char *m) { fprintf(stderr, "ttt_fmv: %s\n", m); exit(1); }

static uint8_t *read_file(const char *path, size_t *n) {
    FILE *f = fopen(path, "rb");
    if (!f) die("cannot open the input");
    fseek(f, 0, SEEK_END); long size = ftell(f); fseek(f, 0, SEEK_SET);
    uint8_t *b = malloc((size_t)size + 8);
    if (!b || fread(b, 1, (size_t)size, f) != (size_t)size) die("cannot read the input");
    memset(b + size, 0, 8);
    fclose(f);
    *n = (size_t)size;
    return b;
}

/* ---- Bits, most significant first ---------------------------------------- */

typedef struct { const uint8_t *p; size_t n; size_t pos; } Bits;

static uint32_t peek(Bits *b, int n) {          /* n <= 25 */
    size_t at = b->pos >> 3;
    uint32_t w = 0;
    for (int i = 0; i < 4; i++) w = (w << 8) | (at + i < b->n ? b->p[at + i] : 0);
    return (w << (b->pos & 7)) >> (32 - n);
}
static void skip(Bits *b, int n) { b->pos += n; }
static uint32_t get(Bits *b, int n) { uint32_t v = n ? peek(b, n) : 0; b->pos += n; return v; }
static int more(Bits *b) { return b->pos < b->n * 8; }
static void align(Bits *b) { b->pos = (b->pos + 7) & ~(size_t)7; }
/* The next start code (00 00 01 xx): its xx, the reader past it; -1 at the end. */
static int next_start(Bits *b) {
    align(b);
    size_t i = b->pos >> 3;
    while (i + 3 < b->n && !(b->p[i] == 0 && b->p[i + 1] == 0 && b->p[i + 2] == 1)) i++;
    if (i + 3 >= b->n) { b->pos = b->n * 8; return -1; }
    b->pos = (i + 4) * 8;
    return b->p[i + 3];
}

/* ---- VLC tables ------------------------------------------------------------ */

typedef struct { int16_t value; uint8_t len; } Vlc;
typedef struct { Vlc *t; int bits; } Table;

static Table table_make(const uint16_t (*codes)[2], int count, int bits, const int *values) {
    Table t = { calloc((size_t)1 << bits, sizeof(Vlc)), bits };
    for (int i = 0; i < count; i++) {
        int len = codes[i][1], fill = 1 << (bits - len);
        for (int k = 0; k < fill; k++) {
            Vlc *v = &t.t[(codes[i][0] << (bits - len)) | k];
            v->value = (int16_t)(values ? values[i] : i);
            v->len = (uint8_t)len;
        }
    }
    return t;
}
static int vlc(Bits *b, const Table *t) {
    Vlc v = t->t[peek(b, t->bits)];
    if (!v.len) die("bad variable-length code in the movie");
    skip(b, v.len);
    return v.value;
}

static const uint16_t DC_LUM[12][2] = {{0x4,3},{0x0,2},{0x1,2},{0x5,3},{0x6,3},{0xe,4},{0x1e,5},{0x3e,6},{0x7e,7},{0xfe,8},{0x1fe,9},{0x1ff,9}};
static const uint16_t DC_CHROMA[12][2] = {{0x0,2},{0x1,2},{0x2,2},{0x6,3},{0xe,4},{0x1e,5},{0x3e,6},{0x7e,7},{0xfe,8},{0x1fe,9},{0x3fe,10},{0x3ff,10}};
/* B-14 and B-15: 111 run / level pairs, then escape and end of block. */
static const uint16_t AC_ONE[113][2] = {
    {0x3,2},{0x4,4},{0x5,5},{0x6,7},{0x26,8},{0x21,8},{0xa,10},{0x1d,12},{0x18,12},{0x13,12},{0x10,12},{0x1a,13},{0x19,13},{0x18,13},{0x17,13},{0x1f,14},
    {0x1e,14},{0x1d,14},{0x1c,14},{0x1b,14},{0x1a,14},{0x19,14},{0x18,14},{0x17,14},{0x16,14},{0x15,14},{0x14,14},{0x13,14},{0x12,14},{0x11,14},{0x10,14},{0x18,15},
    {0x17,15},{0x16,15},{0x15,15},{0x14,15},{0x13,15},{0x12,15},{0x11,15},{0x10,15},{0x3,3},{0x6,6},{0x25,8},{0xc,10},{0x1b,12},{0x16,13},{0x15,13},{0x1f,15},
    {0x1e,15},{0x1d,15},{0x1c,15},{0x1b,15},{0x1a,15},{0x19,15},{0x13,16},{0x12,16},{0x11,16},{0x10,16},{0x5,4},{0x4,7},{0xb,10},{0x14,12},{0x14,13},{0x7,5},
    {0x24,8},{0x1c,12},{0x13,13},{0x6,5},{0xf,10},{0x12,12},{0x7,6},{0x9,10},{0x12,13},{0x5,6},{0x1e,12},{0x14,16},{0x4,6},{0x15,12},{0x7,7},{0x11,12},
    {0x5,7},{0x11,13},{0x27,8},{0x10,13},{0x23,8},{0x1a,16},{0x22,8},{0x19,16},{0x20,8},{0x18,16},{0xe,10},{0x17,16},{0xd,10},{0x16,16},{0x8,10},{0x15,16},
    {0x1f,12},{0x1a,12},{0x19,12},{0x17,12},{0x16,12},{0x1f,13},{0x1e,13},{0x1d,13},{0x1c,13},{0x1b,13},{0x1f,16},{0x1e,16},{0x1d,16},{0x1c,16},{0x1b,16},
    {0x1,6},{0x2,2}};
static const uint16_t AC_TWO[113][2] = {
    {0x02,2},{0x06,3},{0x07,4},{0x1c,5},{0x1d,5},{0x05,6},{0x04,6},{0x7b,7},{0x7c,7},{0x23,8},{0x22,8},{0xfa,8},{0xfb,8},{0xfe,8},{0xff,8},{0x1f,14},
    {0x1e,14},{0x1d,14},{0x1c,14},{0x1b,14},{0x1a,14},{0x19,14},{0x18,14},{0x17,14},{0x16,14},{0x15,14},{0x14,14},{0x13,14},{0x12,14},{0x11,14},{0x10,14},{0x18,15},
    {0x17,15},{0x16,15},{0x15,15},{0x14,15},{0x13,15},{0x12,15},{0x11,15},{0x10,15},{0x02,3},{0x06,5},{0x79,7},{0x27,8},{0x20,8},{0x16,13},{0x15,13},{0x1f,15},
    {0x1e,15},{0x1d,15},{0x1c,15},{0x1b,15},{0x1a,15},{0x19,15},{0x13,16},{0x12,16},{0x11,16},{0x10,16},{0x05,5},{0x07,7},{0xfc,8},{0x0c,10},{0x14,13},{0x07,5},
    {0x26,8},{0x1c,12},{0x13,13},{0x06,6},{0xfd,8},{0x12,12},{0x07,6},{0x04,9},{0x12,13},{0x06,7},{0x1e,12},{0x14,16},{0x04,7},{0x15,12},{0x05,7},{0x11,12},
    {0x78,7},{0x11,13},{0x7a,7},{0x10,13},{0x21,8},{0x1a,16},{0x25,8},{0x19,16},{0x24,8},{0x18,16},{0x05,9},{0x17,16},{0x07,9},{0x16,16},{0x0d,10},{0x15,16},
    {0x1f,12},{0x1a,12},{0x19,12},{0x17,12},{0x16,12},{0x1f,13},{0x1e,13},{0x1d,13},{0x1c,13},{0x1b,13},{0x1f,16},{0x1e,16},{0x1d,16},{0x1c,16},{0x1b,16},
    {0x01,6},{0x06,4}};
static const int8_t RUN[111] = {
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,2,2,2,2,2,3,3,3,3,4,4,4,5,5,5,6,6,6,7,7,8,8,
    9,9,10,10,11,11,12,12,13,13,14,14,15,15,16,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31};
static const int8_t LEVEL[111] = {
    1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,
    1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,1,2,3,4,5,1,2,3,4,1,2,3,1,2,3,1,2,3,1,2,1,2,
    1,2,1,2,1,2,1,2,1,2,1,2,1,2,1,2,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1};
enum { AC_ESCAPE = 111, AC_EOB = 112 };
static const uint16_t MB_INCR[35][2] = {
    {0x1,1},{0x3,3},{0x2,3},{0x3,4},{0x2,4},{0x3,5},{0x2,5},{0x7,7},{0x6,7},{0xb,8},{0xa,8},{0x9,8},{0x8,8},{0x7,8},{0x6,8},{0x17,10},
    {0x16,10},{0x15,10},{0x14,10},{0x13,10},{0x12,10},{0x23,11},{0x22,11},{0x21,11},{0x20,11},{0x1f,11},{0x1e,11},{0x1d,11},{0x1c,11},{0x1b,11},{0x1a,11},{0x19,11},
    {0x18,11},{0x8,11},{0xf,11}};
enum { INCR_ESCAPE = 33, INCR_STUFFING = 34 };
static const uint16_t CBP[64][2] = {
    {0x1,9},{0xb,5},{0x9,5},{0xd,6},{0xd,4},{0x17,7},{0x13,7},{0x1f,8},{0xc,4},{0x16,7},{0x12,7},{0x1e,8},{0x13,5},{0x1b,8},{0x17,8},{0x13,8},
    {0xb,4},{0x15,7},{0x11,7},{0x1d,8},{0x11,5},{0x19,8},{0x15,8},{0x11,8},{0xf,6},{0xf,8},{0xd,8},{0x3,9},{0xf,5},{0xb,8},{0x7,8},{0x7,9},
    {0xa,4},{0x14,7},{0x10,7},{0x1c,8},{0xe,6},{0xe,8},{0xc,8},{0x2,9},{0x10,5},{0x18,8},{0x14,8},{0x10,8},{0xe,5},{0xa,8},{0x6,8},{0x6,9},
    {0x12,5},{0x1a,8},{0x16,8},{0x12,8},{0xd,5},{0x9,8},{0x5,8},{0x5,9},{0xc,5},{0x8,8},{0x4,8},{0x4,9},{0x7,3},{0xa,5},{0x8,5},{0xc,6}};
static const uint16_t MOTION[17][2] = {
    {0x1,1},{0x1,2},{0x1,3},{0x1,4},{0x3,6},{0x5,7},{0x4,7},{0x3,7},{0xb,9},{0xa,9},{0x9,9},{0x11,10},{0x10,10},{0xf,10},{0xe,10},{0xd,10},{0xc,10}};
enum { MB_INTRA = 1, MB_PATTERN = 2, MB_BACKWARD = 4, MB_FORWARD = 8, MB_QUANT = 16 };
static const uint16_t MB_I[2][2] = {{1,1},{1,2}};
static const int MB_I_TYPES[2] = {MB_INTRA, MB_QUANT | MB_INTRA};
static const uint16_t MB_P[7][2] = {{3,5},{1,2},{1,3},{1,1},{1,6},{1,5},{2,5}};
static const int MB_P_TYPES[7] = {MB_INTRA, MB_PATTERN, MB_FORWARD, MB_FORWARD | MB_PATTERN, MB_QUANT | MB_INTRA,
                                  MB_QUANT | MB_PATTERN, MB_QUANT | MB_FORWARD | MB_PATTERN};
static const uint16_t MB_B[11][2] = {{3,5},{2,3},{3,3},{2,4},{3,4},{2,2},{3,2},{1,6},{2,6},{3,6},{2,5}};
static const int MB_B_TYPES[11] = {MB_INTRA, MB_BACKWARD, MB_BACKWARD | MB_PATTERN, MB_FORWARD, MB_FORWARD | MB_PATTERN,
                                   MB_FORWARD | MB_BACKWARD, MB_FORWARD | MB_BACKWARD | MB_PATTERN, MB_QUANT | MB_INTRA,
                                   MB_QUANT | MB_BACKWARD | MB_PATTERN, MB_QUANT | MB_FORWARD | MB_PATTERN,
                                   MB_QUANT | MB_FORWARD | MB_BACKWARD | MB_PATTERN};

static Table t_dc_lum, t_dc_chroma, t_ac_one, t_ac_two, t_incr, t_cbp, t_motion, t_mb[4];

static void tables(void) {
    t_dc_lum = table_make(DC_LUM, 12, 9, NULL);
    t_dc_chroma = table_make(DC_CHROMA, 12, 10, NULL);
    t_ac_one = table_make(AC_ONE, 113, 16, NULL);
    t_ac_two = table_make(AC_TWO, 113, 16, NULL);
    t_incr = table_make(MB_INCR, 35, 11, NULL);
    t_cbp = table_make(CBP, 64, 9, NULL);
    t_motion = table_make(MOTION, 17, 10, NULL);
    t_mb[1] = table_make(MB_I, 2, 2, MB_I_TYPES);
    t_mb[2] = table_make(MB_P, 7, 6, MB_P_TYPES);
    t_mb[3] = table_make(MB_B, 11, 6, MB_B_TYPES);
}

/* Scan position -> natural index (zigzag). */
static const uint8_t ZIGZAG[64] = {
    0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,7,14,21,28,
    35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,39,46,53,60,61,54,47,55,62,63};
static const uint8_t DEFAULT_INTRA[64] = {
    8,16,19,22,26,27,29,34,16,16,22,24,27,29,34,37,19,22,26,27,29,34,34,38,22,22,26,27,29,34,37,40,
    22,26,27,29,32,35,40,48,26,27,29,32,35,40,48,58,26,27,29,34,38,46,56,69,27,29,35,38,46,56,69,83};
static const uint8_t NONLINEAR_Q[32] = {0,1,2,3,4,5,6,7,8,10,12,14,16,18,20,22,24,28,32,36,40,44,48,52,56,64,72,80,88,96,104,112};

/* ---- IDCT / FDCT (separable, double) --------------------------------------- */

static double COS[8][8];        /* COS[k][x] = c(k) cos((2x+1) k pi / 16) */
static void cos_init(void) {
    for (int k = 0; k < 8; k++)
        for (int x = 0; x < 8; x++)
            COS[k][x] = (k ? sqrt(2.0 / 8) : sqrt(1.0 / 8)) * cos((2 * x + 1) * k * PI / 16);
}
static void idct(const int *in, double *out) {
    double t[64];
    for (int v = 0; v < 8; v++)
        for (int x = 0; x < 8; x++) {
            double s = 0;
            for (int u = 0; u < 8; u++) s += COS[u][x] * in[v * 8 + u];
            t[v * 8 + x] = s;
        }
    for (int x = 0; x < 8; x++)
        for (int y = 0; y < 8; y++) {
            double s = 0;
            for (int v = 0; v < 8; v++) s += COS[v][y] * t[v * 8 + x];
            out[y * 8 + x] = s;
        }
}
static void fdct(const double *in, double *out) {
    double t[64];
    for (int y = 0; y < 8; y++)
        for (int u = 0; u < 8; u++) {
            double s = 0;
            for (int x = 0; x < 8; x++) s += COS[u][x] * in[y * 8 + x];
            t[y * 8 + u] = s;
        }
    for (int u = 0; u < 8; u++)
        for (int v = 0; v < 8; v++) {
            double s = 0;
            for (int y = 0; y < 8; y++) s += COS[v][y] * t[y * 8 + u];
            out[v * 8 + u] = s;
        }
}
static uint8_t clamp8(double v) { return v <= 0 ? 0 : v >= 255 ? 255 : (uint8_t)(v + 0.5); }

/* ---- MPEG-2 decoder ---------------------------------------------------------- */

typedef struct { uint8_t *plane[3]; } Picture;     /* Y, Cb, Cr */

typedef struct {
    int w, h, mbw, mbh;
    uint8_t intra_q[64], inter_q[64];
    int type, f_code[2][2], dc_precision, intra_vlc, q_scale_type;
    int qscale, dc_pred[3], pmv[2][2];
    int last_type, last_mv[2][2];                   /* a B picture's skipped macroblocks */
    Picture *past, *future, *cur;
    void (*emit)(const Picture *, void *);
    void *ctx;
} Decoder;

static Picture *picture_new(int w, int h) {
    Picture *p = malloc(sizeof *p);
    p->plane[0] = malloc((size_t)w * h);
    p->plane[1] = malloc((size_t)w * h / 4);
    p->plane[2] = malloc((size_t)w * h / 4);
    return p;
}

static int quant_scale(Decoder *d, int code) { return d->q_scale_type ? NONLINEAR_Q[code] : 2 * code; }

/* One block's coefficients, dequantized (natural order). */
static void block(Decoder *d, Bits *b, int intra, int comp, int *f) {
    memset(f, 0, 64 * sizeof *f);
    int i, sum;
    const Table *ac;
    if (intra) {
        int size = vlc(b, comp ? &t_dc_chroma : &t_dc_lum), diff = 0;
        if (size) {
            diff = (int)get(b, size);
            if (!(diff >> (size - 1))) diff -= (1 << size) - 1;
        }
        d->dc_pred[comp] += diff;
        f[0] = d->dc_pred[comp] * (8 >> d->dc_precision);
        sum = f[0];
        i = 0;
        ac = d->intra_vlc ? &t_ac_two : &t_ac_one;
    } else {
        sum = 0;
        i = -1;
        ac = &t_ac_one;
        if (peek(b, 1)) {               /* first coefficient: '1s' is run 0, level 1 */
            skip(b, 1);
            int level = get(b, 1) ? -1 : 1;
            i = 0;
            int j = ZIGZAG[0];
            int v = ((2 * level + (level > 0 ? 1 : -1)) * d->inter_q[j] * d->qscale) / 32;
            f[j] = v; sum += v;
        }
    }
    for (;;) {
        int code = vlc(b, ac), run, level;
        if (code == AC_EOB) break;
        if (code == AC_ESCAPE) {
            run = (int)get(b, 6);
            level = (int)get(b, 12);
            if (level & 0x800) level -= 4096;
        } else {
            run = RUN[code];
            level = get(b, 1) ? -LEVEL[code] : LEVEL[code];
        }
        i += run + 1;
        if (i > 63) die("a block of the movie overflows");
        int j = ZIGZAG[i], v;
        if (intra) v = (level * d->intra_q[j] * d->qscale) / 16;
        else v = ((2 * level + (level > 0 ? 1 : -1)) * d->inter_q[j] * d->qscale) / 32;
        if (v > 2047) v = 2047;
        if (v < -2048) v = -2048;
        f[j] = v; sum += v;
    }
    if (!(sum & 1)) f[63] ^= 1;         /* mismatch control */
}

static void put_block(uint8_t *plane, int stride, int x, int y, const int *f, int add) {
    double o[64];
    idct(f, o);
    for (int r = 0; r < 8; r++)
        for (int c = 0; c < 8; c++) {
            uint8_t *p = plane + (size_t)(y + r) * stride + x + c;
            *p = clamp8(o[r * 8 + c] + (add ? *p : 0));
        }
}

/* Prediction of a block (luma 16 x 16 or chroma 8 x 8) from `ref` with a
 * half-pel vector, into `out`. */
static void predict(const uint8_t *ref, int stride, int pw, int ph, int x, int y, int size, int mvx, int mvy, uint8_t *out) {
    int ix = x + (mvx >> 1), iy = y + (mvy >> 1), hx = mvx & 1, hy = mvy & 1;
    for (int r = 0; r < size; r++)
        for (int c = 0; c < size; c++) {
            int x0 = ix + c, y0 = iy + r, x1 = x0 + hx, y1 = y0 + hy;
            if (x0 < 0) x0 = 0; if (x0 >= pw) x0 = pw - 1; if (x1 < 0) x1 = 0; if (x1 >= pw) x1 = pw - 1;
            if (y0 < 0) y0 = 0; if (y0 >= ph) y0 = ph - 1; if (y1 < 0) y1 = 0; if (y1 >= ph) y1 = ph - 1;
            int a = ref[y0 * stride + x0], bb = ref[y0 * stride + x1], cc = ref[y1 * stride + x0], dd = ref[y1 * stride + x1], v;
            if (hx && hy) v = (a + bb + cc + dd + 2) >> 2;
            else if (hx) v = (a + bb + 1) >> 1;
            else if (hy) v = (a + cc + 1) >> 1;
            else v = a;
            out[r * size + c] = (uint8_t)v;
        }
}

/* The motion-compensated macroblock (type: MB_FORWARD / MB_BACKWARD, vectors
 * mv[direction][x, y]) written into the current picture. */
static void compensate(Decoder *d, int mx, int my, int type, int mv[2][2]) {
    for (int p = 0; p < 3; p++) {
        int size = p ? 8 : 16, w = p ? d->w / 2 : d->w, h = p ? d->h / 2 : d->h;
        uint8_t fw[256], bw[256];
        int x = mx * size, y = my * size;
        for (int s = 0; s < 2; s++) {
            if (!(type & (s ? MB_BACKWARD : MB_FORWARD))) continue;
            Picture *ref = s ? d->future : d->past;
            if (!ref) ref = s ? d->past : d->future;    /* an open GOP at the start: the picture there is */
            if (!ref) die("a prediction without any reference picture");
            int vx = mv[s][0], vy = mv[s][1];
            if (p) { vx /= 2; vy /= 2; }
            predict(ref->plane[p], w, w, h, x, y, size, vx, vy, s ? bw : fw);
        }
        uint8_t *dst = d->cur->plane[p];
        for (int r = 0; r < size; r++)
            for (int c = 0; c < size; c++) {
                int v;
                if ((type & MB_FORWARD) && (type & MB_BACKWARD)) v = (fw[r * size + c] + bw[r * size + c] + 1) >> 1;
                else v = (type & MB_FORWARD) ? fw[r * size + c] : bw[r * size + c];
                dst[(size_t)(y + r) * w + x + c] = (uint8_t)v;
            }
    }
}

static int motion_delta(Bits *b, int f_code) {
    int code = vlc(b, &t_motion);
    if (code && get(b, 1)) code = -code;
    int rsize = f_code - 1;
    if (!rsize || !code) return code;
    int residual = (int)get(b, rsize), delta = ((abs(code) - 1) << rsize) + residual + 1;
    return code < 0 ? -delta : delta;
}
static void motion_vector(Decoder *d, Bits *b, int s) {
    for (int r = 0; r < 2; r++) {
        int f_code = d->f_code[s][r], range = 32 << (f_code - 1);
        int v = d->pmv[s][r] + motion_delta(b, f_code);
        if (v >= range / 2) v -= range;
        if (v < -range / 2) v += range;
        d->pmv[s][r] = v;
    }
}

static void macroblock_blocks(Decoder *d, Bits *b, int mx, int my, int intra, int cbp) {
    int f[64];
    for (int k = 0; k < 6; k++) {
        if (!intra && !(cbp & (32 >> k))) continue;
        int comp = k < 4 ? 0 : k - 3;
        block(d, b, intra, comp, f);
        if (k < 4) put_block(d->cur->plane[0], d->w, mx * 16 + (k & 1) * 8, my * 16 + (k >> 1) * 8, f, !intra);
        else put_block(d->cur->plane[comp], d->w / 2, mx * 8, my * 8, f, !intra);
    }
}

static void dc_reset(Decoder *d) { d->dc_pred[0] = d->dc_pred[1] = d->dc_pred[2] = 1 << (7 + d->dc_precision); }

static void slice(Decoder *d, Bits *b, int code) {
    int row = code - 1;
    d->qscale = quant_scale(d, (int)get(b, 5));
    if (peek(b, 1)) { skip(b, 9); while (get(b, 1)) skip(b, 8); }
    else skip(b, 1);
    dc_reset(d);
    memset(d->pmv, 0, sizeof d->pmv);
    int address = row * d->mbw - 1, first = 1;
    while (more(b) && peek(b, 23) != 0) {
        int incr = 0;
        for (;;) {
            int v = vlc(b, &t_incr);
            if (v == INCR_STUFFING) continue;
            if (v == INCR_ESCAPE) { incr += 33; continue; }
            incr += v + 1;
            break;
        }
        if (!first) {
            for (int k = 1; k < incr; k++) {        /* skipped macroblocks */
                int a = address + k, mx = a % d->mbw, my = a / d->mbw;
                if (d->type == 2) {
                    int zero[2][2] = {{0, 0}, {0, 0}};
                    memset(d->pmv, 0, sizeof d->pmv);
                    compensate(d, mx, my, MB_FORWARD, zero);
                } else compensate(d, mx, my, d->last_type, d->last_mv);
                dc_reset(d);
            }
        }
        address += incr;
        first = 0;
        if (address >= d->mbw * d->mbh) die("a macroblock out of the picture");
        int mx = address % d->mbw, my = address / d->mbw;
        int type = vlc(b, &t_mb[d->type]);
        if (type & MB_QUANT) d->qscale = quant_scale(d, (int)get(b, 5));
        if (type & MB_INTRA) {
            memset(d->pmv, 0, sizeof d->pmv);
            macroblock_blocks(d, b, mx, my, 1, 63);
            continue;
        }
        dc_reset(d);
        int mv[2][2] = {{0, 0}, {0, 0}};
        if (type & MB_FORWARD) { motion_vector(d, b, 0); mv[0][0] = d->pmv[0][0]; mv[0][1] = d->pmv[0][1]; }
        if (type & MB_BACKWARD) { motion_vector(d, b, 1); mv[1][0] = d->pmv[1][0]; mv[1][1] = d->pmv[1][1]; }
        int pred = type & (MB_FORWARD | MB_BACKWARD);
        if (d->type == 2 && !(type & MB_FORWARD)) { memset(d->pmv, 0, sizeof d->pmv); pred = MB_FORWARD; }
        compensate(d, mx, my, pred, mv);
        d->last_type = pred;
        memcpy(d->last_mv, mv, sizeof mv);
        int cbp = (type & MB_PATTERN) ? vlc(b, &t_cbp) : 0;
        macroblock_blocks(d, b, mx, my, 0, cbp);
    }
}

static void picture_free(Picture *p) {
    if (p) { free(p->plane[0]); free(p->plane[1]); free(p->plane[2]); free(p); }
}
/* A B picture is shown as soon as it is decoded; an I or P picture once the
 * next I or P picture starts (the B pictures between them came before). */
static void picture_end(Decoder *d) {
    if (!d->cur) return;
    if (d->type == 3) { d->emit(d->cur, d->ctx); picture_free(d->cur); }
    else d->future = d->cur;
    d->cur = NULL;
}
/* An I or P picture starts: the last one becomes the past reference (the
 * one a P picture predicts from), after it is shown. */
static void anchor_start(Decoder *d) {
    if (d->future) d->emit(d->future, d->ctx);
    picture_free(d->past);
    d->past = d->future;
    d->future = NULL;
}

static void decode(const uint8_t *data, size_t n, void (*emit)(const Picture *, void *), void *ctx) {
    Decoder d = {0};
    d.emit = emit; d.ctx = ctx;
    memcpy(d.intra_q, DEFAULT_INTRA, 64);
    memset(d.inter_q, 16, 64);
    Bits b = {data, n, 0};
    int code, seen = 0;
    while ((code = next_start(&b)) >= 0) {
        if (code == 0xB3) {                         /* sequence header */
            d.w = (int)get(&b, 12); d.h = (int)get(&b, 12);
            skip(&b, 4 + 4 + 18 + 1 + 10 + 1);
            if (get(&b, 1)) for (int i = 0; i < 64; i++) d.intra_q[ZIGZAG[i]] = (uint8_t)get(&b, 8);
            else memcpy(d.intra_q, DEFAULT_INTRA, 64);
            if (get(&b, 1)) for (int i = 0; i < 64; i++) d.inter_q[ZIGZAG[i]] = (uint8_t)get(&b, 8);
            else memset(d.inter_q, 16, 64);
            d.mbw = (d.w + 15) / 16; d.mbh = (d.h + 15) / 16;
            if (d.w % 16 || d.h % 16) die("the movie's size is not a multiple of 16");
            seen = 1;
        } else if (code == 0xB5) {                  /* extension */
            int id = (int)get(&b, 4);
            if (id == 1) {
                skip(&b, 8 + 1);
                if (get(&b, 2) != 1) die("the movie is not 4:2:0");
            } else if (id == 8) {
                d.f_code[0][0] = (int)get(&b, 4); d.f_code[0][1] = (int)get(&b, 4);
                d.f_code[1][0] = (int)get(&b, 4); d.f_code[1][1] = (int)get(&b, 4);
                d.dc_precision = (int)get(&b, 2);
                int structure = (int)get(&b, 2);
                skip(&b, 1);
                int frame_dct = (int)get(&b, 1);
                skip(&b, 1);
                d.q_scale_type = (int)get(&b, 1);
                d.intra_vlc = (int)get(&b, 1);
                int alternate = (int)get(&b, 1);
                if (structure != 3 || !frame_dct || alternate) die("the movie has field pictures or field DCT, not read here");
            } else if (id == 3) die("the movie changes its quantizer matrices, not read here");
        } else if (code == 0x00) {                  /* picture header */
            if (!seen) die("a picture before the sequence header");
            picture_end(&d);
            skip(&b, 10);
            d.type = (int)get(&b, 3);
            if (d.type < 1 || d.type > 3) die("a picture type not read here");
            if (d.type != 3) anchor_start(&d);
            d.cur = picture_new(d.w, d.h);
            memset(d.cur->plane[0], 0, (size_t)d.w * d.h);
            memset(d.cur->plane[1], 128, (size_t)d.w * d.h / 4);
            memset(d.cur->plane[2], 128, (size_t)d.w * d.h / 4);
        } else if (code >= 0x01 && code <= 0xAF) {
            if (d.cur) slice(&d, &b, code);
        }
    }
    picture_end(&d);
    if (d.future) d.emit(d.future, d.ctx);
}

/* ---- decode: pictures to a file ------------------------------------------- */

typedef struct { FILE *f; int w, h, count; } DumpCtx;
static int pic_w, pic_h;
static void dump(const Picture *p, void *ctx) {
    DumpCtx *c = ctx;
    fwrite(p->plane[0], 1, (size_t)pic_w * pic_h, c->f);
    fwrite(p->plane[1], 1, (size_t)pic_w * pic_h / 4, c->f);
    fwrite(p->plane[2], 1, (size_t)pic_w * pic_h / 4, c->f);
    c->count++;
}

/* ---- MDEC version 3 encoder -------------------------------------------------- */

/* The PlayStation's intra matrix (the MPEG one, 2 for the DC). */
static const uint8_t PSX_Q[64] = {
    2,16,19,22,26,27,29,34,16,16,22,24,27,29,34,37,19,22,26,27,29,34,34,38,22,22,26,27,29,34,37,40,
    22,26,27,29,32,35,40,48,26,27,29,32,35,40,48,58,26,27,29,34,38,46,56,69,27,29,35,38,46,56,69,83};

typedef struct { uint8_t *buf; size_t cap, bits; } Out;
static void put(Out *o, uint32_t v, int n) {
    for (int i = n - 1; i >= 0; i--) {
        size_t word = o->bits >> 4, bit = 15 - (o->bits & 15);
        /* over the budget: nothing written, the size still counted */
        if (word * 2 + 2 <= o->cap && ((v >> i) & 1)) o->buf[word * 2 + (bit >> 3)] |= (uint8_t)(1u << (bit & 7));
        o->bits++;
    }
}
/* The MPEG-1 code of (run, level), 0 when it has none (escape). */
static uint16_t ac_code[64][41], ac_len[64][41];
static void ac_codes(void) {
    for (int i = 0; i < 111; i++) { ac_code[RUN[i]][LEVEL[i]] = AC_ONE[i][0]; ac_len[RUN[i]][LEVEL[i]] = (uint16_t)AC_ONE[i][1]; }
}
static void put_dc(Out *o, int comp, int diff) {
    int a = abs(diff), size = 0;
    while (a >> size) size++;
    const uint16_t (*t)[2] = comp ? DC_CHROMA : DC_LUM;
    put(o, t[size][0], t[size][1]);
    if (size) put(o, (uint32_t)(diff > 0 ? diff : diff + (1 << size) - 1), size);
}

typedef struct { int w, h; double (*blocks)[64]; int count; } Frame;  /* DCT coefficients, MDEC block order */

/* A frame's YCbCr (full range, centred: Y - 128, Cb, Cr) into its DCT blocks:
 * macroblocks column by column, each Cr, Cb, Y top left, top right, bottom
 * left, bottom right. */
static void frame_blocks(Frame *fr, const double *y, const double *cb, const double *cr) {
    int k = 0, w = fr->w;
    double in[64];
    for (int mx = 0; mx < fr->w / 16; mx++)
        for (int my = 0; my < fr->h / 16; my++) {
            for (int c = 0; c < 2; c++) {
                const double *p = c ? cb : cr;
                for (int r = 0; r < 8; r++) for (int x = 0; x < 8; x++) in[r * 8 + x] = p[(my * 8 + r) * (w / 2) + mx * 8 + x];
                fdct(in, fr->blocks[k++]);
            }
            for (int q = 0; q < 4; q++) {
                for (int r = 0; r < 8; r++) for (int x = 0; x < 8; x++)
                    in[r * 8 + x] = y[(my * 16 + (q >> 1) * 8 + r) * w + mx * 16 + (q & 1) * 8 + x];
                fdct(in, fr->blocks[k++]);
            }
        }
}

/* The frame's bitstream at quantizer q into `buf` (cap bytes); its size in
 * bytes (whole 32-bit words), even when over cap. */
static size_t frame_encode(const Frame *fr, int q, uint8_t *buf, size_t cap) {
    Out o = {buf + 8, cap > 8 ? cap - 8 : 0, 0};
    memset(buf, 0, cap);
    int last[3] = {0, 0, 0};
    size_t rle = 0;
    for (int k = 0; k < fr->count; k++) {
        const double *f = fr->blocks[k];
        int m = k % 6, comp = m == 0 ? 2 : m == 1 ? 1 : 0;
        int dc = (int)lround(f[0] / 8.0);           /* the block's mean, 4 units of the MDEC's DC */
        if (dc > 127) dc = 127;
        if (dc < -128) dc = -128;
        put_dc(&o, comp, dc - last[comp]);
        last[comp] = dc;
        rle++;
        int run = 0;
        for (int i = 1; i < 64; i++) {
            int j = ZIGZAG[i];
            double x = f[j] * 8.0 / (q * PSX_Q[j]);
            int level = (int)(fabs(x) + 0.5 - 0.1);  /* rounding, slightly towards zero */
            if (!level) { run++; continue; }
            if (level > 511) level = 511;
            if (x < 0) level = -level;
            int a = abs(level);
            if (a <= 40 && ac_len[run][a]) {
                put(&o, ac_code[run][a], ac_len[run][a]);
                put(&o, level < 0, 1);
            } else {
                put(&o, 1, 6);                       /* escape */
                put(&o, (uint32_t)run, 6);
                put(&o, (uint32_t)level & 0x3FF, 10);
            }
            rle++;
            run = 0;
        }
        put(&o, 2, 2);                               /* end of block */
        rle++;
    }
    put(&o, 0x3FF, 10);                              /* end of the frame */
    size_t bytes = 8 + ((o.bits + 31) / 32) * 4;
    size_t words = ((rle + 1) / 2 + 31) / 32 * 32;
    if (cap >= 8) {
        buf[0] = (uint8_t)words; buf[1] = (uint8_t)(words >> 8);
        buf[2] = 0x00; buf[3] = 0x38;
        buf[4] = (uint8_t)q; buf[5] = 0;
        buf[6] = 3; buf[7] = 0;
    }
    return bytes;
}

typedef struct {
    FILE *out;
    double src_rate, fps;
    int w, h, count, done, index;
    size_t *budgets;
    Frame frame;
    double *y, *cb, *cr;
    uint8_t *buf;
    int qmin, qmax, qsum;
} VideoCtx;

/* A decoded picture (studio range) into the frame's planes, scaled to w x h
 * (box filter), in full range. */
static void picture_scale(VideoCtx *c, const Picture *p) {
    int sx = pic_w / c->w, sy = pic_h / c->h;
    for (int pl = 0; pl < 3; pl++) {
        int ow = pl ? c->w / 2 : c->w, oh = pl ? c->h / 2 : c->h, iw = pl ? pic_w / 2 : pic_w;
        double *dst = pl == 0 ? c->y : pl == 1 ? c->cb : c->cr;
        for (int r = 0; r < oh; r++)
            for (int x = 0; x < ow; x++) {
                double s = 0;
                for (int a = 0; a < sy; a++) for (int bb = 0; bb < sx; bb++) s += p->plane[pl][(size_t)(r * sy + a) * iw + x * sx + bb];
                s /= sx * sy;
                dst[r * ow + x] = pl ? (s - 128) * 255.0 / 224.0 : (s - 16) * 255.0 / 219.0 - 128;
            }
    }
}

static void video_picture(const Picture *p, void *ctx) {
    VideoCtx *c = ctx;
    int index = c->index++;
    int prepared = 0;
    while (c->done < c->count && (int)floor(c->done * c->src_rate / c->fps + 0.5) == index) {
        if (!prepared) { picture_scale(c, p); frame_blocks(&c->frame, c->y, c->cb, c->cr); prepared = 1; }
        size_t budget = c->budgets[c->done], size = 0;
        int q = 1;
        for (; q < 64; q++) if ((size = frame_encode(&c->frame, q, c->buf, budget)) <= budget) break;
        if (q == 64) die("a frame does not fit its sectors even at the coarsest quantizer");
        uint32_t n = (uint32_t)size;
        fwrite(&n, 4, 1, c->out);
        fwrite(c->buf, 1, size, c->out);
        if (q < c->qmin) c->qmin = q;
        if (q > c->qmax) c->qmax = q;
        c->qsum += q;
        c->done++;
    }
}

/* ---- XA ADPCM encoder -------------------------------------------------------- */

static const int K0[4] = {0, 60, 115, 98}, K1[4] = {0, 0, -52, -55};

/* 28 samples of a channel (state s[0] = last, s[1] = the one before) into
 * nibbles; the parameter byte (filter << 4 | shift). */
static int xa_unit(const int16_t *x, int step, int *s, uint8_t *nib) {
    double best = 1e300;
    int best_param = 0, best_s1 = 0, best_s2 = 0;
    uint8_t out[28];
    for (int f = 0; f < 4; f++)
        for (int shift = 0; shift <= 12; shift++) {
            int s1 = s[0], s2 = s[1];
            double err = 0;
            for (int i = 0; i < 28; i++) {
                int pred = (s1 * K0[f] + s2 * K1[f] + 32) >> 6;
                int target = x[i * step] - pred;
                /* the nibble whose (n << 12) >> shift is nearest */
                double scaled = (double)target * (1 << shift) / 4096.0;
                int n = (int)lround(scaled);
                if (n > 7) n = 7;
                if (n < -8) n = -8;
                int v = (n * 4096 >> shift) + pred;
                if (v > 32767) v = 32767;
                if (v < -32768) v = -32768;
                double e = (double)(x[i * step] - v);
                err += e * e;
                out[i] = (uint8_t)(n & 15);
                s2 = s1; s1 = v;
            }
            if (err < best) {
                best = err; best_param = f << 4 | shift; best_s1 = s1; best_s2 = s2;
                memcpy(nib, out, 28);
            }
        }
    s[0] = best_s1; s[1] = best_s2;
    return best_param;
}

static void xa(const char *in, const char *outp) {
    size_t n;
    uint8_t *raw = read_file(in, &n);
    size_t samples = n / 4;                          /* stereo frames */
    const int16_t *pcm = (const int16_t *)raw;
    size_t sectors = (samples + 2015) / 2016;
    int16_t *padded = calloc(sectors * 2016 * 2, sizeof *padded);
    memcpy(padded, pcm, samples * 4);
    FILE *f = fopen(outp, "wb");
    if (!f) die("cannot write the XA output");
    int state[2][2] = {{0, 0}, {0, 0}};
    for (size_t s = 0; s < sectors; s++) {
        uint8_t sector[2304] = {0};
        for (int g = 0; g < 18; g++) {
            uint8_t *grp = sector + g * 128;
            for (int u = 0; u < 8; u++) {
                int ch = u & 1;
                size_t first = s * 2016 + (size_t)g * 112 + (size_t)(u >> 1) * 28;
                uint8_t nib[28];
                int param = xa_unit(padded + first * 2 + ch, 2, state[ch], nib);
                grp[4 + u] = (uint8_t)param;
                for (int i = 0; i < 28; i++) grp[16 + i * 4 + (u >> 1)] |= (uint8_t)(nib[i] << (4 * (u & 1)));
            }
            memcpy(grp, grp + 4, 4);                  /* the copies of the parameters */
            memcpy(grp + 12, grp + 8, 4);
        }
        fwrite(sector, 1, sizeof sector, f);
    }
    fclose(f);
    fprintf(stderr, "ttt_fmv: %zu XA sectors\n", sectors);
}

int main(int argc, char **argv) {
    cos_init();
    tables();
    ac_codes();
    if (argc == 4 && !strcmp(argv[1], "xa")) { xa(argv[2], argv[3]); return 0; }
    if (argc == 4 && !strcmp(argv[1], "decode")) {
        size_t n;
        uint8_t *data = read_file(argv[2], &n);
        /* the size, for the dump, from the sequence header */
        for (size_t i = 0; i + 7 < n; i++)
            if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1 && data[i + 3] == 0xB3) {
                pic_w = data[i + 4] << 4 | data[i + 5] >> 4; pic_h = (data[i + 5] & 15) << 8 | data[i + 6]; break;
            }
        DumpCtx c = {fopen(argv[3], "wb"), 0, 0, 0};
        if (!c.f) die("cannot write the output");
        decode(data, n, dump, &c);
        fclose(c.f);
        fprintf(stderr, "ttt_fmv: %d pictures of %d x %d\n", c.count, pic_w, pic_h);
        return 0;
    }
    if (argc == 10 && !strcmp(argv[1], "video")) {
        size_t n;
        uint8_t *data = read_file(argv[2], &n);
        for (size_t i = 0; i + 7 < n; i++)
            if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1 && data[i + 3] == 0xB3) {
                pic_w = data[i + 4] << 4 | data[i + 5] >> 4; pic_h = (data[i + 5] & 15) << 8 | data[i + 6]; break;
            }
        VideoCtx c = {0};
        c.out = fopen(argv[3], "wb");
        if (!c.out) die("cannot write the output");
        c.src_rate = atof(argv[4]) / atof(argv[5]);
        c.fps = atof(argv[6]);
        c.w = atoi(argv[7]); c.h = atoi(argv[8]);
        if (!pic_w || pic_w % c.w || pic_h % c.h || c.w % 16 || c.h % 16) die("the size asked does not divide the movie's");
        FILE *bf = fopen(argv[9], "r");
        if (!bf) die("cannot read the budgets");
        size_t cap = 0, b;
        while (fscanf(bf, "%zu", &b) == 1) {
            c.budgets = realloc(c.budgets, (cap + 1) * sizeof *c.budgets);
            c.budgets[cap++] = b;
        }
        fclose(bf);
        c.count = (int)cap;
        c.frame.w = c.w; c.frame.h = c.h; c.frame.count = c.w / 16 * c.h / 16 * 6;
        c.frame.blocks = malloc(sizeof *c.frame.blocks * c.frame.count);
        c.y = malloc(sizeof(double) * c.w * c.h);
        c.cb = malloc(sizeof(double) * c.w * c.h / 4);
        c.cr = malloc(sizeof(double) * c.w * c.h / 4);
        size_t most = 0;
        for (int i = 0; i < c.count; i++) if (c.budgets[i] > most) most = c.budgets[i];
        c.buf = malloc(most + 64);
        c.qmin = 99;
        decode(data, n, video_picture, &c);
        fclose(c.out);
        if (c.done < c.count) { fprintf(stderr, "ttt_fmv: %d frames of %d (the movie is shorter)\n", c.done, c.count); return 1; }
        fprintf(stderr, "ttt_fmv: %d frames, quantizer %d to %d (mean %.2f)\n", c.done, c.qmin, c.qmax, (double)c.qsum / c.done);
        return 0;
    }
    fprintf(stderr, "usage: ttt_fmv decode IN.m2v OUT.yuv | video IN.m2v OUT.frames SRC_NUM SRC_DEN FPS W H BUDGETS | xa IN.pcm OUT.xa\n");
    return 2;
}
