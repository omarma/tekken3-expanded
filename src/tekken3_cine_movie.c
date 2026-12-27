/* The Arcade's ending movies of the trigger table (movie=, src/
 * tekken3_cine_trigger.c): a movie of Tekken 3's own format the game plays
 * with its own player in place of the ending movie it chose (a guest gets
 * entry 0 of the ending overlay's table, Tekken 3's opening). First one:
 * Unknown's TTT ending (tools/ps2/ttt_fmv.py, from the player's TTT disc).
 *
 * The ending overlay's player, ending_movie_play (0x800FDC78, its argument
 * the entry of the play table, kept in s2), first calls cd_disc_kind_get
 * (0x8006AD18, 3 for this disc: the tables at 0x800B91AC, 16 bytes an
 * entry: u8 movie, s16 width, u16 height, s16 frames, u8 volume, u16
 * flags, s32 extra; the movies' positions at 0x800B8D58, 16 bytes: start
 * and end in sectors from TEKKEN3.XAS). The movie's entries are rewritten
 * there, before the player reads them: our size and frames, our volume,
 * no fade, the end at start + our sectors. The game then reads its movie
 * from where that entry starts, and the disc's sectors there are ours
 * (cdrom_set_sector_source): our file, sector by sector, its position
 * written in each header. Everything goes back as the movie ends (the
 * credits, phase 3 of state 19) or the state is left.
 *
 * The movie file: 2 352-byte sectors (sync, header, subheader, data), the
 * weave of Tekken 3's endings: 7 video sectors (STR version 3, frames of
 * 6 or 7 sectors, 20 a second) then 1 XA sound sector (4-bit stereo,
 * 37 800 Hz), file 1 channel 1, read at twice the CD speed. Without the
 * file (no TTT disc at the setup) there is no trigger, and nothing changes. */
#include "mod_plugins.h"
#include "tekken3_game.h"
#include "psx_runtime.h"
#include "cdrom.h"
#include "tekken3_cine.h"
#include "tekken3_disc.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOG_MODULE "Cine movie"
#include "tekken3_log.h"

enum {
    PLAY_RETURN = 0x800FDC98u,      /* ending_movie_play, after its call of cd_disc_kind_get */
    PLAY_CALL = 0x800FDC90u,        /* that call (jal cd_disc_kind_get): the overlay is the ending's */
    PLAY_TABLE = 0x800B91ACu,
    MOVIE_TABLE = 0x800B8D58u,
    MOVIE_START = 0x801143F8u,      /* ending_movie_ctl +0: the movie's start (minute, second, sector in BCD) */
};
enum {
    JAL_DISC_KIND = 0x0C01AB46,     /* the word at PLAY_CALL */
    DISC_T3 = 3,
    PLAY_ENTRIES = 25,
    MOVIE_ENTRIES = 23,
    STATE_ENDING = 19,
    SECTOR = 2352,
    /* The TTT movie is mastered louder than Tekken 3's endings, which play
     * at 0x7F (-7.2 LUFS against -10.8 for the loudest of them, -13.6 for
     * their median): 4 dB down. The volume is linear. */
    MOVIE_VOLUME = 0x50
};

static uint8_t *movie;              /* the movie's sectors while it plays */
static uint32_t movie_sectors;
static volatile int64_t movie_base = -1;    /* the disc sector of its first, -1 not known yet */
static uint8_t saved_play[16], saved_movie[16];
static uint32_t play_at, movie_at;
static int patched;

static uint8_t to_bcd(unsigned n) { return (uint8_t)((n / 10) << 4 | n % 10); }

/* cdrom_set_sector_source: the movie's sectors where the game reads it. */
static int movie_source(uint32_t lba, uint8_t *raw) {
    if (!movie) return 0;
    if (movie_base < 0) {
        uint8_t m = psx_mod_read_byte(MOVIE_START), s = psx_mod_read_byte(MOVIE_START + 1), f = psx_mod_read_byte(MOVIE_START + 2);
        unsigned msf = (tekken3_bcd(m) * 60 + tekken3_bcd(s)) * 75 + tekken3_bcd(f);
        if (msf < 150) return 0;
        movie_base = msf - 150;
    }
    if ((int64_t)lba < movie_base || (int64_t)lba >= movie_base + movie_sectors) return 0;
    memcpy(raw, movie + (size_t)(lba - movie_base) * SECTOR, SECTOR);
    unsigned msf = lba + 150;
    raw[12] = to_bcd(msf / 75 / 60); raw[13] = to_bcd(msf / 75 % 60); raw[14] = to_bcd(msf % 75);
    return 1;
}

static void restore(void) {
    if (patched) {
        for (int i = 0; i < 16; i++) {
            psx_mod_write_byte(play_at + i, saved_play[i]);
            psx_mod_write_byte(movie_at + i, saved_movie[i]);
        }
        patched = 0;
    }
    if (movie) {
        cdrom_set_sector_source(NULL);
        free(movie); movie = NULL;
        LOG_INFO("over, the game's tables back");
    }
}

static uint8_t *read_movie(const char *path, uint32_t *sectors) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = size > 0 && size % SECTOR == 0 ? malloc((size_t)size) : NULL;
    if (b && fread(b, 1, (size_t)size, f) != (size_t)size) { free(b); b = NULL; }
    fclose(f);
    if (b) *sectors = (uint32_t)(size / SECTOR);
    return b;
}

/* ending_movie_play(entry) is about to read the tables: the Arcade's ending
 * of a player with a movie trigger takes the entry. */
static void prepare(unsigned entry) {
    restore();
    unsigned human = psx_mod_read_word(TEKKEN3_HUMAN_MASK);
    if (psx_mod_read_byte(TEKKEN3_MODE) != TEKKEN3_MODE_ARCADE || (human != 1 && human != 2) || entry >= PLAY_ENTRIES) return;
    unsigned who = psx_mod_read_half(TEKKEN3_FIGHTER_IDS + 2 * (human - 1));
    int frames, width, height;
    const char *path = tekken3_cine_trigger_movie(who, &frames, &width, &height);
    if (!path) return;
    uint32_t sectors = 0;
    uint8_t *data = read_movie(path, &sectors);
    if (!data) { LOG_WARNING("%s cannot be read, the game's ending movie", path); return; }
    play_at = PLAY_TABLE + 16 * entry;
    unsigned file = psx_mod_read_byte(play_at);
    if (file >= MOVIE_ENTRIES) { free(data); return; }
    movie_at = MOVIE_TABLE + 16 * file;
    for (int i = 0; i < 16; i++) { saved_play[i] = psx_mod_read_byte(play_at + i); saved_movie[i] = psx_mod_read_byte(movie_at + i); }
    patched = 1;
    psx_mod_write_half(play_at + 2, (uint16_t)width);
    psx_mod_write_half(play_at + 4, (uint16_t)height);
    psx_mod_write_half(play_at + 6, (uint16_t)frames);
    psx_mod_write_byte(play_at + 8, MOVIE_VOLUME);
    psx_mod_write_half(play_at + 0xA, 0);
    psx_mod_write_word(movie_at + 4, psx_mod_read_word(movie_at) + sectors);
    /* The start the player writes tells where the movie is; until then the
     * old one must not. */
    for (int i = 0; i < 4; i++) psx_mod_write_byte(MOVIE_START + i, 0);
    movie = data; movie_sectors = sectors; movie_base = -1;
    cdrom_set_sector_source(movie_source);
    LOG_INFO("arcade-end, player %u (%u): %s, %u sectors, %d frames, %d x %d, in place of entry %u",
            human, who, path, sectors, frames, width, height, entry);
}

extern void __real_func_8006AD18(CPUState *cpu);
void __wrap_func_8006AD18(CPUState *cpu) {
    uint32_t ret = cpu->gpr[31];
    int entered = cpu->pc == 0 || cpu->pc == 0x8006ad18;
    __real_func_8006AD18(cpu);
    if (entered && ret == PLAY_RETURN && cpu->gpr[2] == DISC_T3 && psx_mod_read_word(PLAY_CALL) == JAL_DISC_KIND)
        prepare(cpu->gpr[18]);
}

/* Every frame (src/tekken3_cine_hooks.c): the movie over (the credits) or
 * the ending left. */
void tekken3_cine_movie_tick(unsigned state) {
    if (!movie && !patched) return;
    if (state != STATE_ENDING || tekken3_phase() >= 3) restore();
}
