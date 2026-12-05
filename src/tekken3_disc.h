/* Files of the game's disc read on the host, outside the emulated drive: the
 * game's table of files and the reader that two of the mod's files each had
 * a copy of.
 *
 * The functions are static inline and are what the copies were, so a file
 * that adopts them keeps its code. */
#ifndef TEKKEN3_DISC_H
#define TEKKEN3_DISC_H
#include <stdint.h>
#include <stdlib.h>
#include "cdrom.h"
#include "mod_plugins.h"

/* A file's number gives its entry (halfwords at FILE_ENTRY), an entry its
 * first sector counted from TEKKEN3.BNS and its size (two words at
 * FILE_TABLE). The game keeps the position of TEKKEN3.BNS on the disc as
 * minute, second, sector in BCD. FILE_SIZE_MAX: nothing bigger is read. */
enum {
    TEKKEN3_DISC_FILE_ENTRY = 0x80098574u,
    TEKKEN3_DISC_FILE_TABLE = 0x80024400u,
    TEKKEN3_DISC_BNS_POSITION = 0x800A05E0u
};
enum { TEKKEN3_DISC_FILE_SIZE_MAX = 1 << 20 };

static inline unsigned tekken3_bcd(uint8_t b) { return (b >> 4) * 10 + (b & 15); }

/* A file's bytes from the disc image, in a buffer the caller frees, its
 * length in `size`. NULL when the game has not found TEKKEN3.BNS yet, when
 * the file is empty or too big, or when a sector cannot be read. */
static inline uint8_t *tekken3_disc_file(unsigned file, uint32_t *size) {
    unsigned entry = psx_mod_read_half(TEKKEN3_DISC_FILE_ENTRY + 2 * file);
    uint32_t bns = (tekken3_bcd(psx_mod_read_byte(TEKKEN3_DISC_BNS_POSITION)) * 60 +
                    tekken3_bcd(psx_mod_read_byte(TEKKEN3_DISC_BNS_POSITION + 1))) * 75 +
                   tekken3_bcd(psx_mod_read_byte(TEKKEN3_DISC_BNS_POSITION + 2));
    if (bns < 150) return NULL;
    uint32_t lba = bns - 150 + psx_mod_read_word(TEKKEN3_DISC_FILE_TABLE + 8 * entry);
    uint32_t n = psx_mod_read_word(TEKKEN3_DISC_FILE_TABLE + 8 * entry + 4);
    uint8_t *b = n && n <= TEKKEN3_DISC_FILE_SIZE_MAX ? malloc((n + 2047) & ~2047u) : NULL;
    for (uint32_t s = 0; b && s * 2048 < n; s++)
        if (!cdrom_host_read_sector(lba + s, b + s * 2048)) { free(b); b = NULL; }
    if (b) *size = n;
    return b;
}
#endif
