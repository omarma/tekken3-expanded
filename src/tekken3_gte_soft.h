/* The GTE in software: what the floors drawn by the mod share to project a
 * point as the console does, bit for bit. The registers of a perspective
 * transformation, and the GTE's division (the unsigned Newton-Raphson
 * reciprocal with its 257-entry table), which RTPS divides H by the depth
 * with.
 *
 * Each file keeps its own RTPS: they do not give the same outputs (one the
 * 16.16 point or a "not precise" mark, the other the values before the
 * clamps).
 *
 * The table is filled by tekken3_gte_unr_fill, once, before the first
 * division; each file that includes this header has its own copy. */
#ifndef TEKKEN3_GTE_SOFT_H
#define TEKKEN3_GTE_SOFT_H
#include <stdint.h>

/* Rotation matrix (4.12), translation, screen offsets (16.16), projection
 * plane distance. */
typedef struct { int32_t r[3][3]; int32_t t[3]; int32_t ofx, ofy; uint32_t h; } Tekken3Gte;

static uint8_t tekken3_gte_unr[0x101];

static inline void tekken3_gte_unr_fill(void) {
    for (int i = 0; i < 0x101; i++) {
        int v = (0x40000 / (i + 0x100) + 1) / 2 - 0x101;
        tekken3_gte_unr[i] = (uint8_t)(v < 0 ? 0 : v);
    }
}

/* H / SZ3 as RTPS computes it: 0x1FFFF on overflow. */
static inline uint32_t tekken3_gte_divide(uint32_t h, uint32_t sz3) {
    if (h >= sz3 * 2u) return 0x1FFFF;
    int z = 0;
    while (z < 15 && !(sz3 << z & 0x8000u)) z++;
    uint64_t n = (uint64_t)h << z;
    int64_t d = (int64_t)(sz3 << z);
    int64_t u = tekken3_gte_unr[(d - 0x7FC0) >> 7] + 0x101;
    d = (0x2000080 - d * u) >> 8;
    d = (0x0000080 + d * u) >> 8;
    uint64_t q = (n * (uint64_t)d + 0x8000) >> 16;
    return q > 0x1FFFF ? 0x1FFFF : (uint32_t)q;
}
#endif
