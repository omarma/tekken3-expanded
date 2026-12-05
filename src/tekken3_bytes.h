/* Little-endian values in the bytes of a file or of a pack: the readers and
 * the writer that the mod's files each had a copy of.
 *
 * Every function is static inline and is the expression its copies were, so
 * a file that adopts one keeps its code. A 16-bit value has two readers
 * because the copies had two types, and the type reaches the code the
 * compiler emits: tekken3_rd16 gives an unsigned, tekken3_rd16h a uint16_t
 * (promoted to int in an expression). A signed 16-bit read is the caller's
 * (int16_t) conversion of either. */
#ifndef TEKKEN3_BYTES_H
#define TEKKEN3_BYTES_H
#include <stdint.h>

static inline unsigned tekken3_rd16(const unsigned char *p) { return p[0] | p[1] << 8; }
static inline uint16_t tekken3_rd16h(const unsigned char *p) { return (uint16_t)(p[0] | p[1] << 8); }
static inline uint32_t tekken3_rd32(const unsigned char *p) {
    return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24;
}
static inline void tekken3_wr16(unsigned char *p, unsigned v) {
    p[0] = (unsigned char)v;
    p[1] = (unsigned char)(v >> 8);
}
#endif
